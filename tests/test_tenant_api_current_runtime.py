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
    assert container["image"] == "ghcr.io/re8ch/service-backend-tenant-mcp@sha256:ea7c49e57ea831b58ce58ebf47d84d17373ae15e644898687c5a642c6a3dc0f3"
    release = next(item for item in container["env"] if item["name"] == "SENTRY_RELEASE")
    assert release["value"] == "tenant-mcp@5ff0f4b6b04f6d17d23537d3c9417163541d306e"
    env = {item["name"]: item for item in container["env"]}
    assert env["MCP_CATALOG_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "name": "mcp-catalog-database", "key": "MCP_CATALOG_DATABASE_URL", "optional": False,
    }

    registry = json.loads(config["data"]["modules.json"])
    assert set(registry["backends"]) == {
        "grafana", "native", "pg_billing", "pg_identity", "pg_re8ch", "ssh", "tenant_admin",
    }
    assert all("allowed" not in backend for backend in registry["backends"].values())
    assert not {"cloud", "infra", "admin"} & set(registry["backends"])
