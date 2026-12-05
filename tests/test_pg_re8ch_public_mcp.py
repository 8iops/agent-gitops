import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
RELEASE_ID = "agent-runtime-exact-pg-re8ch-mcp"
PUBLIC_URL = "https://pg-re8ch-mcp.service.re8ch.com/mcp"
METADATA_URL = "https://pg-re8ch-mcp.service.re8ch.com/.well-known/oauth-protected-resource/mcp"
IMAGE = "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:9d61353a1ecdfbadbf0618f65c68fcd0994a53421e2b6b535e9bce6f87e62e0b"


def documents(path):
    return [item for item in yaml.safe_load_all((ROOT / path).read_text()) if item]


def test_facade_uses_immutable_product_image_and_private_studio_backend():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    deployment = next(item for item in items if item["kind"] == "Deployment")
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == IMAGE
    assert deployment["spec"]["template"]["spec"]["imagePullSecrets"] == [{"name": "harbor-registry-pull"}]
    assert container["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
        "readOnlyRootFilesystem": True,
        "runAsNonRoot": True,
        "runAsUser": 100,
        "runAsGroup": 101,
    }
    assert container["livenessProbe"] == {
        "httpGet": {"path": "/livez", "port": "http"},
        "periodSeconds": 15,
        "timeoutSeconds": 3,
        "failureThreshold": 3,
    }
    assert container["readinessProbe"] == {
        "httpGet": {"path": "/readyz", "port": "http"},
        "periodSeconds": 5,
        "timeoutSeconds": 10,
        "failureThreshold": 3,
    }
    env = {item["name"]: item for item in container["env"]}
    assert env["PG_RE8CH_PUBLIC_MCP_URL"]["value"] == PUBLIC_URL
    assert env["PG_RE8CH_RESOURCE_METADATA_URL"]["value"] == METADATA_URL
    assert env["AUTH_DISCOVERY_URL"]["value"] == (
        "https://db-rw.re8ch.com/.well-known/oauth-authorization-server/auth/v1"
    )
    assert env["SUPABASE_USER_URL"]["value"] == "https://db-rw.re8ch.com/auth/v1/user"
    assert env["PLATFORM_MEMBERSHIP_URL"]["value"] == (
        "https://db-ro.re8ch.com/identity/rest/v1/rpc/my_tenant_runtime_memberships"
    )
    assert "PLATFORM_SESSION_URL" not in env
    for name in (
        "AUTH_DISCOVERY_URL",
        "SUPABASE_USER_URL",
        "PLATFORM_MEMBERSHIP_URL",
    ):
        assert ".svc" not in env[name]["value"]
    assert env["MCP_CATALOG_DATABASE_URL"]["valueFrom"]["secretKeyRef"]["name"] == "mcp-catalog-database"
    assert env["TENANT_CLAIM_SERVICE_TOKEN"]["valueFrom"]["secretKeyRef"]["name"] == "tenant-claim-internal-auth"
    modules = next(item for item in items if item["kind"] == "ConfigMap")
    registry = json.loads(modules["data"]["modules.json"])
    assert registry["version"] == 1
    backends = registry["backends"]
    assert set(backends) == {"pg_re8ch", "ops_admin"}
    assert backends["ops_admin"] == {
        "namespace": "toolhive-system",
        "secret": "ops-mcp-admin-upstream",
        "secretKey": "x-ops-token",
        "header": "X-Ops-Token",
        "url": "http://mcp-ops-admin-vmcp-internal.toolhive-system.svc.cluster.local:8088/mcp",
    }
    assert backends["pg_re8ch"] == {
        "url": "https://supabase.service.re8ch.com/api/mcp",
        "authMode": "basic",
        "namespace": "supabase-pg-re8ch",
        "secret": "supabase-pg-re8ch-secrets",
        "usernameSecretKey": "DASHBOARD_USERNAME",
        "passwordSecretKey": "DASHBOARD_PASSWORD",
    }
    assert ".svc" not in backends["pg_re8ch"]["url"]
    assert "Basic " not in yaml.safe_dump(items)


def test_publicedge_publishes_only_fixed_https_contract():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    routes = {item["metadata"]["name"]: item for item in items if item["kind"] == "HTTPRoute"}
    secure = routes["pg-re8ch-mcp-https"]
    assert secure["spec"]["hostnames"] == ["pg-re8ch-mcp.service.re8ch.com"]
    assert secure["spec"]["parentRefs"] == [{
        "name": "re8ch-gateway-canary",
        "namespace": "kube-system",
        "sectionName": "service-wildcard-https",
    }]
    paths = [rule["matches"][0]["path"]["value"] for rule in secure["spec"]["rules"]]
    assert paths == ["/mcp", "/.well-known/oauth-protected-resource/mcp"]
    public_objects = yaml.safe_dump([routes["pg-re8ch-mcp-https"], routes["pg-re8ch-mcp-http"]])
    assert ".svc" not in public_objects
    assert "basic" not in public_objects.lower()
    dns = next(item for item in items if item["kind"] == "Ingress")
    assert dns["metadata"]["labels"]["networking.re8ch.com/dns-authority"] == "public-edge"
    assert dns["metadata"]["annotations"]["external-dns.alpha.kubernetes.io/target"] == "tools.service.re8ch.com"
    assert dns["spec"]["ingressClassName"] == "external-dns-only"


def test_publicedge_gateway_identity_can_reach_only_the_facade_port():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    policy = next(
        item for item in items
        if item["kind"] == "CiliumNetworkPolicy"
        and item["metadata"]["name"] == "pg-re8ch-mcp-egress"
    )
    assert policy["spec"]["ingress"] == [{
        "fromEntities": ["ingress"],
        "toPorts": [{"ports": [{"port": "19448", "protocol": "TCP"}]}],
    }]


def test_facade_identity_egress_uses_only_public_identity_authorities():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    policy = next(
        item for item in items
        if item["kind"] == "CiliumNetworkPolicy"
        and item["metadata"]["name"] == "pg-re8ch-mcp-egress"
    )
    egress = policy["spec"]["egress"]
    identity_fqdns = next(
        rule for rule in egress
        if {target["matchName"] for target in rule.get("toFQDNs", [])}
        == {"api.re8ch.com", "db-rw.re8ch.com", "db-ro.re8ch.com"}
    )
    assert identity_fqdns["toPorts"] == [{
        "ports": [{"port": "443", "protocol": "TCP"}],
    }]
    internal_services = {
        (service["k8sService"]["namespace"], service["k8sService"]["serviceName"])
        for rule in egress
        for service in rule.get("toServices", [])
    }
    assert ("supabase-identity", "supabase-identity-auth") not in internal_services
    assert ("supabase-identity", "supabase-identity-rest-ro") not in internal_services
    assert ("tenant-infrastructure", "tenant-control-controller") in internal_services

    tenant_control = next(
        rule for rule in egress
        if any(
            service["k8sService"] == {
                "namespace": "tenant-infrastructure",
                "serviceName": "tenant-control-controller",
            }
            for service in rule.get("toServices", [])
        )
    )
    assert set(tenant_control) == {"toServices"}
    assert not any(
        rule.get("toEndpoints") == [{"matchLabels": {
            "k8s:app": "tenant-control-controller",
            "k8s:io.kubernetes.pod.namespace": "tenant-infrastructure",
        }}]
        for rule in egress
    )


def test_facade_matches_the_existing_tenant_identity_authority_boundary():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    deployment = next(item for item in items if item["kind"] == "Deployment")
    assert deployment["spec"]["template"]["metadata"]["labels"]["tenant-runtime"] == "true"

    domain = documents("releases/agent-runtime-domain-tenant-infrastructure/resources.yaml")
    policy = next(
        item for item in domain
        if item["kind"] == "NetworkPolicy"
        and item["metadata"]["name"] == "tenant-control-controller"
    )
    assert policy["spec"]["ingress"][0] == {
        "from": [{"podSelector": {"matchLabels": {"tenant-runtime": "true"}}}],
        "ports": [{"port": 19447, "protocol": "TCP"}],
    }

    exact = next(
        item for item in items
        if item["kind"] == "NetworkPolicy"
        and item["metadata"]["name"] == "tenant-control-controller-from-pg-re8ch-mcp"
    )
    assert exact["spec"] == {
        "podSelector": {"matchLabels": {"app": "tenant-control-controller"}},
        "policyTypes": ["Ingress"],
        "ingress": [{
            "from": [{"podSelector": {"matchLabels": {
                "app.kubernetes.io/name": "pg-re8ch-mcp",
            }}}],
            "ports": [{"port": 19447, "protocol": "TCP"}],
        }],
    }


def test_exact_release_is_name_bounded_and_bootstrap_access_is_external():
    contract = yaml.safe_load((ROOT / f"contracts/{RELEASE_ID}.yaml").read_text())
    auth = contract["spec"]["authorization"]
    assert auth["fieldManager"] == f"re8ch-release/{RELEASE_ID}"
    assert auth["forceConflictObjects"] == ["apps/Deployment/tenant-infrastructure/pg-re8ch-mcp"]
    assert set(auth["objectNames"]) == {
        "pg-re8ch-mcp", "pg-re8ch-mcp-dns-authority", "pg-re8ch-mcp-egress", "pg-re8ch-mcp-http",
        "pg-re8ch-mcp-https", "pg-re8ch-mcp-modules", "tenant-control-controller-from-pg-re8ch-mcp",
    }
    assert not (ROOT / "clusters/re8ch/pg-re8ch-mcp-exact-release-access.yaml").exists()
    domain = documents("releases/agent-runtime-domain-tenant-infrastructure/resources.yaml")
    assert not any(item["metadata"]["name"] == "ssa-state-agent-runtime-exact-pg-re8ch-mcp"
                   for item in domain)


def test_governed_migration_backend_has_exact_transport():
    items = documents(f"releases/{RELEASE_ID}/resources.yaml")
    policy = next(item for item in items if item["kind"] == "CiliumNetworkPolicy")
    rule = next(rule for rule in policy["spec"]["egress"] if any(
        service["k8sService"]["serviceName"] == "mcp-ops-admin-vmcp-internal"
        for service in rule.get("toServices", [])
    ))
    assert rule == {
        "toServices": [{"k8sService": {"serviceName": "mcp-ops-admin-vmcp-internal", "namespace": "toolhive-system"}}],
        "toPorts": [{"ports": [{"port": "8088", "protocol": "TCP"}]}],
    }


def test_governed_admin_ingress_admits_only_exact_migration_facade():
    items = documents('releases/agent-runtime-exact-pg-re8ch-admin-ingress/resources.yaml')
    assert len(items) == 1
    policy = items[0]
    assert policy['metadata'] == {'name':'ops-admin-from-pg-re8ch-mcp', 'namespace':'toolhive-system'}
    assert policy['spec'] == {
        'podSelector': {'matchLabels': {'app':'ops-admin-vmcp-internal', 'toolhive-name':'ops-admin-vmcp-internal'}},
        'policyTypes':['Ingress'],
        'ingress':[{'from':[{
            'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'tenant-infrastructure'}},
            'podSelector':{'matchLabels':{'app.kubernetes.io/name':'pg-re8ch-mcp'}},
        }], 'ports':[{'port':8088, 'protocol':'TCP'}]}],
    }


def test_pg_force_selector_rejects_every_other_inventory_object():
    import force_selection
    import pytest
    contract = documents(f'contracts/{RELEASE_ID}.yaml')[0]
    target = 'apps/Deployment/tenant-infrastructure/pg-re8ch-mcp'
    assert force_selection.select(contract, False) == []
    assert force_selection.select(contract, True, single=target) == [target]
    # Check the actual complete published inventory, not only a few examples.
    objects = documents(f'releases/{RELEASE_ID}/resources.yaml')
    from unified_bundle import object_identity
    other = [name for name in map(object_identity, objects) if name != target]
    assert len(other) == 10
    for name in other + ['core/Secret/tenant-infrastructure/harbor-registry-pull', 'core/PersistentVolumeClaim/tenant-infrastructure/anything']:
        with pytest.raises(ValueError):
            force_selection.select(contract, True, single=name)
    with pytest.raises(ValueError):
        force_selection.select(contract, False, single=target)


def test_pg_actual_workflow_request_force_is_exact_for_dryrun_and_execute(tmp_path):
    import os
    import subprocess
    from test_exact_force_selection import native_request_snippets
    contract = documents(f'contracts/{RELEASE_ID}.yaml')[0]
    target = 'apps/Deployment/tenant-infrastructure/pg-re8ch-mcp'
    for i, script in enumerate(native_request_snippets()):
        root = tmp_path/str(i);(root/'pulled').mkdir(parents=True)
        (root/'pulled/bundle-metadata.json').write_text(json.dumps({'payloadDigest':'sha256:'+'b'*64, 'inventoryDigest':contract['spec']['inventory']['digest']}))
        env = {**os.environ, 'RUNNER_TEMP':str(root),'CONTRACT':f'contracts/{RELEASE_ID}.yaml',
               'REVIEWED_FORCE_OBJECT':target,'REVIEWED_FORCE_OBJECTS':'','FORCE_TAKEOVER':'true',
               'OCI_REFERENCE':'oci://ghcr.io/8iops/agent-gitops-release/'+RELEASE_ID,'OCI_DIGEST':'sha256:'+'a'*64,
               'GITHUB_REPOSITORY':'8iops/agent-gitops','GITHUB_REF':'refs/heads/main','GITHUB_SHA':'c'*40,'GITHUB_RUN_ID':'123'}
        run = subprocess.run(['bash','-euo','pipefail','-c','root="$RUNNER_TEMP/executor-state"\n'+script],cwd=ROOT,env=env,capture_output=True,text=True)
        assert run.returncode == 0, run.stderr
        op = json.loads((root/'operation.json').read_text())
        assert op['action'] == 'force-reconcile' and op['forceConflictObjects'] == [target]
