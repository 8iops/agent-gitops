from pathlib import Path
import yaml

ROOT = Path(__file__).parents[1]


def test_public_registry_is_read_only_and_never_matches_internal_worker_apis():
    route, dns = yaml.safe_load_all((ROOT / "releases/agent-runtime-exact-workload-images/resources.yaml").read_text())
    assert route["spec"]["hostnames"] == [dns["spec"]["rules"][0]["host"]] == ["workload-images.service.re8ch.com"]
    assert dns["spec"]["ingressClassName"] == "external-dns-only"
    rule, = route["spec"]["rules"]
    assert set(rule) == {"matches", "backendRefs"}
    assert rule["backendRefs"] == [{"name": "harbor-supply-chain", "port": 80}]
    assert rule["matches"] == [
        {"method": method, "path": {"type": kind, "value": path}}
        for method in ("GET", "HEAD")
        for kind, path in (("Exact", "/v2/"), ("PathPrefix", "/v2/re8ch/workloads/"))
    ]
