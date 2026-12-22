import json
from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
PATCH = ROOT / "clusters/re8ch/tenant-api-current-runtime-patch.yaml"


def test_runtime_discovery_registry():
    config = yaml.safe_load(PATCH.read_text())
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
