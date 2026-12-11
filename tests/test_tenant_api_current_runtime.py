import json
from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
PATCH = ROOT / "clusters/re8ch/tenant-api-current-runtime-patch.yaml"
EXACT = ROOT / "releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml"


def test_tenant_api_uses_reviewed_image_and_runtime_discovery_registry():
    config = yaml.safe_load(PATCH.read_text())
    deployment = next(
        item for item in yaml.safe_load_all(EXACT.read_text())
        if item and item.get("kind") == "Deployment" and item["metadata"]["name"] == "tenant-api"
    )
    container = next(
        item for item in deployment["spec"]["template"]["spec"]["containers"]
        if item["name"] == "runtime"
    )
    pod_spec = deployment["spec"]["template"]["spec"]
    assert pod_spec["imagePullSecrets"] == [{"name": "harbor-registry-pull"}]
    assert container["image"] == "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:caf86b583aeb64e9b33d6bda18178df6bc6ef857ee9b7325cd05522a83d01e3a"
    # Intentionally omitted during the no-force SSA manager handoff. The live
    # value remains owned by the retired exact manager while this release
    # adopts the reviewed runtime image.
    assert "SENTRY_RELEASE" not in {item["name"] for item in container["env"]}
    assert deployment["spec"]["template"]["metadata"]["annotations"] == {
        "re8ch.com/platform-modules-sha256": "5f1415d45bafad5005e714bfe43933771a4a403e86379b2db3ba3892d4902d67"
    }
    env = {item["name"]: item for item in container["env"]}
    for name in ("GITHUB_SOURCE_REPOSITORIES", "GITHUB_SOURCE_GOVERNANCE_FALLBACK_REPOSITORY"):
        assert env[name] == {"name": name, "value": "re8ch/mobile-device-remote-operations"}
    assert env["SOURCE_CREDENTIAL_REVOKE_CLIENT"]["value"] == "system:serviceaccount:tenant-infrastructure:harbor-supply-chain"
    assert env["NATIVE_SERVICE_MCP_ENABLED"]["value"] == "true"
    assert env["KUBERNETES_SERVICE_HOST"]["valueFrom"]["fieldRef"] == {
        "apiVersion": "v1", "fieldPath": "status.hostIP",
    }
    assert container["resources"] == {
        "limits": {"cpu": "1", "memory": "512Mi"},
        "requests": {"cpu": "50m", "memory": "128Mi"},
    }
    assert pod_spec["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"][0]["matchExpressions"][0] == {
        "key": "kubernetes.io/hostname", "operator": "In", "values": ["r640"],
    }
    pod_affinity = pod_spec["affinity"]["podAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"][0]
    assert pod_affinity == {
        "labelSelector": {"matchLabels": {"app": "admin-api"}},
        "topologyKey": "kubernetes.io/hostname",
    }
    for name in (
        "GITHUB_DELIVERY_APP_ID", "GITHUB_DELIVERY_PRIVATE_KEY",
        "GITHUB_SECURITY_APP_ID", "GITHUB_SECURITY_PRIVATE_KEY",
        "GITHUB_COLLABORATION_APP_ID", "GITHUB_COLLABORATION_PRIVATE_KEY",
        "GITHUB_DEVELOPER_AI_APP_ID", "GITHUB_DEVELOPER_AI_PRIVATE_KEY",
        "GITHUB_IDENTITY_APP_ID", "GITHUB_IDENTITY_PRIVATE_KEY",
        "GITHUB_BILLING_APP_ID", "GITHUB_BILLING_PRIVATE_KEY",
    ):
        assert "optional" not in env[name]["valueFrom"]["secretKeyRef"]
    assert env["MCP_CATALOG_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "name": "mcp-catalog-database", "key": "MCP_CATALOG_DATABASE_URL", "optional": False,
    }

    registry = json.loads(config["data"]["modules.json"])
    assert set(registry["backends"]) == {
        "grafana", "native", "ops_admin", "pg_billing", "pg_identity", "pg_re8ch", "ssh", "tenant_admin",
    }
    assert registry["backends"]["ops_admin"] == {
        "namespace": "toolhive-system",
        "secret": "ops-mcp-admin-upstream",
        "secretKey": "x-ops-token",
        "header": "X-Ops-Token",
        "url": "http://mcp-ops-admin-vmcp-internal.toolhive-system.svc.cluster.local:8088/mcp",
    }
    assert all("allowed" not in backend for backend in registry["backends"].values())
    assert not {"cloud", "infra", "admin"} & set(registry["backends"])


def test_source_cleanup_network_allowance_is_same_namespace_and_exact_port():
    policy = yaml.safe_load((EXACT.parent / "tenant-api-network-policy.yaml").read_text())
    assert policy["metadata"] == {"name": "tenant-api", "namespace": "tenant-infrastructure"}
    assert policy["spec"]["podSelector"] == {"matchLabels": {"app": "tenant-api"}}
    assert policy["spec"]["policyTypes"] == ["Ingress"]
    assert policy["spec"]["ingress"][-1] == {
        "from": [{"podSelector": {"matchLabels": {"app": "harbor-supply-chain"}}}],
        "ports": [{"port": 19448, "protocol": "TCP"}],
    }
    contract = yaml.safe_load((ROOT / "contracts/agent-runtime-exact-tenant-api-manager.yaml").read_text())
    authorization = contract["spec"]["authorization"]
    assert authorization["requireExisting"] is True
    assert authorization["forceConflictObjects"] == [
        "apps/Deployment/tenant-infrastructure/tenant-api",
        "gateway.networking.k8s.io/HTTPRoute/tenant-infrastructure/tenant-native-mcp",
        "networking.k8s.io/NetworkPolicy/tenant-infrastructure/tenant-api",
    ]
    assert contract["spec"]["lifecycle"]["prune"] is False
    assert "networking.k8s.io/NetworkPolicy" in authorization["resources"]
    old = list(yaml.safe_load_all((ROOT / "releases/agent-runtime-domain-tenant-infrastructure/resources.yaml").read_text()))
    assert not any(item["kind"] == "NetworkPolicy" and item["metadata"]["name"] == "tenant-api" for item in old if item)
    access = list(yaml.safe_load_all((ROOT / "operations/releases/tenant-api-exact-release-access.yaml").read_text()))
    role = next(item for item in access if item["kind"] == "Role")
    assert next(rule for rule in role["rules"] if rule["resources"] == ["networkpolicies"]) == {
        "apiGroups": ["networking.k8s.io"], "resources": ["networkpolicies"],
        "resourceNames": ["tenant-api"], "verbs": ["get", "patch", "update"],
    }
