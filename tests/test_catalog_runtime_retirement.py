from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
RELEASE = ROOT / "releases/agent-runtime-exact-catalog-runtime-manager/resources.yaml"
CONTRACT = ROOT / "contracts/agent-runtime-exact-catalog-runtime-manager.yaml"
ACCESS = ROOT / "operations/releases/catalog-runtime-exact-release-access.yaml"


def test_catalog_runtime_has_independent_identity_and_database_contract():
    objects = [item for item in yaml.safe_load_all(RELEASE.read_text()) if item]
    by_identity = {(item["kind"], item["metadata"]["name"]): item for item in objects}
    deployment = by_identity[("Deployment", "re8ch-catalog-runtime")]
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    runtime = next(c for c in deployment["spec"]["template"]["spec"]["containers"] if c["name"] == "runtime")
    # This independent PG writer must advance separately from tenant-api; its
    # historical authority snapshot remains unchanged. Binary source6b832b03
    # includes the additive-operation-schema compatibility fix (#4292).
    assert runtime["image"] == "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:9d61353a1ecdfbadbf0618f65c68fcd0994a53421e2b6b535e9bce6f87e62e0b"
    assert deployment["spec"]["template"]["spec"]["serviceAccountName"] == "re8ch-catalog-runtime"
    assert deployment["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "harbor-registry-pull"}]
    pod_spec = deployment["spec"]["template"]["spec"]
    expressions = pod_spec["affinity"]["nodeAffinity"][
        "requiredDuringSchedulingIgnoredDuringExecution"
    ]["nodeSelectorTerms"][0]["matchExpressions"]
    assert expressions == [
        {
            "key": "scheduling.re8ch.com/ceph-serving",
            "operator": "In",
            "values": ["true"],
        },
        {
            "key": "scheduling.re8ch.com/placement-general-reliable",
            "operator": "In",
            "values": ["true"],
        },
    ]
    assert "tolerations" not in pod_spec
    containers = deployment["spec"]["template"]["spec"]["containers"]
    assert [item["name"] for item in containers] == ["runtime"]
    env = {item["name"]: item for item in containers[0]["env"]}
    assert env["MCP_CATALOG_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "key": "MCP_CATALOG_DATABASE_URL",
        "name": "mcp-catalog-database",
        "optional": False,
    }
    assert env["AUTH_DISCOVERY_URL"]["value"].endswith("/.well-known/oauth-authorization-server")
    pvc = by_identity[("PersistentVolumeClaim", "re8ch-catalog-runtime-state-rbd")]
    assert pvc["spec"]["storageClassName"] == "rbd-r640"
    assert ("PersistentVolumeClaim", "re8ch-catalog-runtime-state") not in by_identity
    assert "tenant-api" not in {item["metadata"]["name"] for item in objects}


def test_catalog_runtime_release_is_create_capable_and_bounded():
    contract = yaml.safe_load(CONTRACT.read_text())
    auth = contract["spec"]["authorization"]
    assert auth["requireExisting"] is False
    assert auth["allowClusterScoped"] is False
    assert contract["spec"]["lifecycle"]["prune"] is True
    assert contract["spec"]["lifecycle"]["deletionAllowlist"] == [
        "core/PersistentVolumeClaim/tenant-infrastructure/re8ch-catalog-runtime-state"
    ]
    assert contract["spec"]["lifecycle"]["protectedDeletionAllowlist"] == [
        "core/PersistentVolumeClaim/tenant-infrastructure/re8ch-catalog-runtime-state"
    ]
    assert set(auth["objectNames"]) == {
        "catalog-runtime-mcp",
        "catalog-runtime-dns-authority",
        "catalog-runtime-gateway-ingress",
        "postgresql-provider-catalog-runtime",
        "re8ch-catalog-runtime",
        "re8ch-catalog-runtime-state",
        "re8ch-catalog-runtime-state-rbd",
    }


def test_catalog_runtime_exact_access_tracks_rbd_claim():
    objects = [item for item in yaml.safe_load_all(ACCESS.read_text()) if item]
    role = next(item for item in objects if item["kind"] == "Role")
    update_names = {
        name
        for rule in role["rules"]
        if "update" in rule.get("verbs", [])
        for name in rule.get("resourceNames", [])
    }
    assert "re8ch-catalog-runtime-state-rbd" in update_names
    assert "re8ch-catalog-runtime-state" in update_names
    delete_rules = [rule for rule in role["rules"] if "delete" in rule.get("verbs", [])]
    assert delete_rules == [{
        "apiGroups": [""],
        "resources": ["persistentvolumeclaims"],
        "resourceNames": ["re8ch-catalog-runtime-state"],
        "verbs": ["delete"],
    }]


def test_catalog_publication_reuses_publicedge_without_changing_aggregate():
    docs = list(yaml.safe_load_all((RELEASE.parent / 'publication.yaml').read_text()))
    route = next(x for x in docs if x['kind'] == 'HTTPRoute')
    dns = next(x for x in docs if x['kind'] == 'Ingress')
    assert route['spec']['hostnames'] == ['catalog-runtime.service.re8ch.com']
    assert route['spec']['parentRefs'][0]['sectionName'] == 'service-wildcard-https'
    for rule in route['spec']['rules']:
        assert rule['backendRefs'] == [{'name': 're8ch-catalog-runtime', 'port': 19448}]
    assert dns['spec']['ingressClassName'] == 'external-dns-only'
    assert dns['metadata']['annotations']['external-dns.alpha.kubernetes.io/target'] == 'tools.service.re8ch.com'
    assert all(x['kind'] != 'VirtualMCPServer' for x in docs)
