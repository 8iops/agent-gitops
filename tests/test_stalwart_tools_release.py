from pathlib import Path

import yaml

from operations.releases.unified_bundle import compile_bundle


def test_stalwart_tools_use_only_their_own_release_and_projected_identity():
    root = Path(__file__).resolve().parents[1]
    name = "stalwart-agent-tools"
    rid = "agent-runtime-exact-" + name
    contract = yaml.safe_load((root / "contracts" / (rid + ".yaml")).read_text())
    payload = (root / "releases" / rid / "resources.yaml").read_bytes()
    _, manifest = compile_bundle(contract, payload)
    assert len(manifest["inventory"]) == 4
    account, deployment, service, route = yaml.safe_load_all(payload)
    assert all(o["metadata"] == {"namespace": "tenant-infrastructure", "name": name}
               for o in (account, deployment, service, route))
    pod = deployment["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == name and not pod["automountServiceAccountToken"]
    assert pod["volumes"][0]["projected"]["sources"][0]["serviceAccountToken"]["audience"] == "stalwart-binding-broker"
    assert pod["containers"][0]["image"].startswith("ghcr.io/8iops/stalwart-agent-tools@sha256:")
    assert b"secretKeyRef" not in payload and b"eighti-runtime" not in payload
    assert service["spec"]["selector"] == deployment["spec"]["selector"]["matchLabels"]
    assert route["spec"]["hostnames"] == ["tools.service.re8ch.com"]
    rule, = route["spec"]["rules"]
    assert rule["matches"] == [{"path": {"type": "Exact", "value": "/stalwart/mcp"}}]
    assert rule["filters"][0]["urlRewrite"]["path"]["replaceFullPath"] == "/mcp"
    assert rule["backendRefs"] == [{"name": name, "port": 8080}]
