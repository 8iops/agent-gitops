from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "clusters/re8ch/tenant-runtime-authority-resources.yaml"
EXACT_TENANT_API = ROOT / "releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml"
EXACT_TENANT_CONTROL = ROOT / "releases/agent-runtime-exact-tenant-api-manager/tenant-control-controller.yaml"


def objects():
    return [item for item in yaml.safe_load_all(SOURCE.read_text()) if item]


def deployment(name):
    return next(item for item in objects() if item["kind"] == "Deployment" and item["metadata"]["name"] == name)


def test_tenant_api_uses_native_resource_and_bound_issuer():
    container = deployment("tenant-api")["spec"]["template"]["spec"]["containers"][0]
    env = {item["name"]: item for item in container["env"]}
    assert env["PUBLIC_MCP_URL"]["value"].endswith("/tenant-native/mcp")
    assert env["PUBLIC_RESOURCE_METADATA_URL"]["value"].endswith(
        "/.well-known/oauth-protected-resource/tenant-native/mcp"
    )
    assert env["INVOCATION_TOKEN_ISSUER"]["value"] == "https://tools.service.re8ch.com/invocation"
    assert env["TENANT_CLAIM_SERVICE_TOKEN"]["valueFrom"]["secretKeyRef"] == {
        "name": "tenant-claim-internal-auth",
        "key": "TENANT_CLAIM_SERVICE_TOKEN",
        "optional": False,
    }


def test_exact_tenant_api_release_keeps_native_resource_parity():
    exact = yaml.safe_load(EXACT_TENANT_API.read_text())
    container = exact["spec"]["template"]["spec"]["containers"][0]
    env = {item["name"]: item for item in container["env"]}
    assert env["PUBLIC_MCP_URL"]["value"] == "https://tools.service.re8ch.com/tenant-native/mcp"
    assert env["PUBLIC_RESOURCE_METADATA_URL"]["value"] == (
        "https://tools.service.re8ch.com/.well-known/oauth-protected-resource/tenant-native/mcp"
    )


def test_exact_tenant_control_uses_bounded_snapshot_image():
    exact = yaml.safe_load(EXACT_TENANT_CONTROL.read_text())
    container = exact["spec"]["template"]["spec"]["containers"][0]
    assert container["name"] == "controller"
    assert container["image"] == (
        "registry.re8ch.com/image/re8ch-ai-operations@sha256:"
        "c405d550bbb548e8e4e6985ec6089686e46c14fe41f54eb95d06ca226dae0399"
    )


def test_issuer_reads_only_managed_secret_refs_and_binding_authority():
    pod = deployment("tenant-control-controller")["spec"]["template"]["spec"]
    container = pod["containers"][0]
    env = {item["name"]: item for item in container["env"]}
    assert env["BINDING_AUTHORITY_URL"]["value"].endswith("/rpc/resolve_tool_invocation")
    assert {item["secretRef"]["name"] for item in container["envFrom"]} >= {
        "tenant-invocation-authority"
    }
    volume = next(item for item in pod["volumes"] if item["name"] == "invocation-signing")
    assert volume["secret"] == {"secretName": "tenant-invocation-signing", "optional": True}


def test_native_mcp_handoff_retains_metadata_without_legacy_plugin_routes():
    route = next(item for item in objects() if item["kind"] == "HTTPRoute" and item["metadata"]["name"] == "tenant-native-mcp")
    paths = {match["path"]["value"] for rule in route["spec"]["rules"] for match in rule["matches"]}
    assert "/tenant-native/mcp" not in paths
    assert "/.well-known/oauth-protected-resource/tenant-native/mcp" in paths
    assert "/tenant-plugin/mcp" not in paths
    assert "/.well-known/oauth-protected-resource/tenant-plugin/mcp" not in paths
