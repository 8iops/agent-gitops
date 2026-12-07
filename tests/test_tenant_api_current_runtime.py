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
    assert container["image"] == "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:1ba3c3b8d4947991a0593f02bc7a5e10863ba5f136c2668a5d5ca3576016d5ee"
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
