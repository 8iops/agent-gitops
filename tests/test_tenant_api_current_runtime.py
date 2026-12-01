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
    assert "imagePullSecrets" not in deployment["spec"]["template"]["spec"]
    assert container["image"] == "ghcr.io/re8ch/service-backend-tenant-mcp@sha256:9564158bacea66e3b93a421b23de87bf229e7ed6f394c03d0f55ed1f5cb4166a"
    release = next(item for item in container["env"] if item["name"] == "SENTRY_RELEASE")
    assert release["value"] == "tenant-mcp@a0d11e8a96d98e85e01b6c9140a1622a110c0ad8"
    assert deployment["spec"]["template"]["metadata"]["annotations"] == {
        "re8ch.com/platform-modules-sha256": "5f1415d45bafad5005e714bfe43933771a4a403e86379b2db3ba3892d4902d67"
    }
    env = {item["name"]: item for item in container["env"]}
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
