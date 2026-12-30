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


def test_only_loopback_broker_can_read_projected_bindings():
    root = Path(__file__).resolve().parents[1]
    source = root / "releases/agent-runtime-exact-stalwart-agent-tools/resources.yaml"
    _, deployment, _, _ = yaml.safe_load_all(source.read_bytes())
    pod = deployment["spec"]["template"]["spec"]
    assert pod["securityContext"]["fsGroup"] == pod["securityContext"]["runAsGroup"] == 65532
    provider, broker = pod["containers"]
    assert provider["image"] == broker["image"]
    assert provider["env"] == [{"name": "BINDING_BROKER_URL", "value": "http://127.0.0.1:18748/v1/collaboration/resolve"}]
    assert broker["command"] == ["/stalwart-binding-broker"] and not broker.get("ports")
    assert [m["name"] for m in provider["volumeMounts"]] == ["broker"]
    assert broker["volumeMounts"] == provider["volumeMounts"] + [
        {"name": "custody", "mountPath": "/var/run/stalwart-custody", "readOnly": True}]
    authority, grant = pod["volumes"][1]["projected"]["sources"]
    assert authority["configMap"]["name"] == "stalwart-agent-authority"
    assert grant == {"secret": {"name": "stalwart-agent-bindings", "optional": True,
                                "items": [{"key": "bindings.json", "path": "bindings.json"}]}}
