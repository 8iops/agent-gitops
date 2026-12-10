from pathlib import Path
import subprocess

import yaml


ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "clusters/re8ch/tenant-runtime-authority-resources.yaml"
EXACT = ROOT / "releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml"


def tenant_runtime_environment(path):
    deployment = next(
        item
        for item in yaml.safe_load_all(path.read_text())
        if item and item.get("kind") == "Deployment" and item["metadata"]["name"] == "tenant-api"
    )
    runtime = next(item for item in deployment["spec"]["template"]["spec"]["containers"] if item["name"] == "runtime")
    return runtime, {item["name"]: item.get("value") for item in runtime["env"]}


def test_tenant_stalwart_uses_reviewed_live_adoption():
    for path in (SOURCE, EXACT):
        runtime, env = tenant_runtime_environment(path)
        # The authority-transfer snapshot remains historical; only the current
        # exact runtime follows the newly verified binary artifact.
        expected_image = (
            "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:4fec7cc81d95b9413f2df249c90a6d41c8b444e65305263a9265dfe305801344"
            if path == EXACT else
            "registry.re8ch.com/image/re8ch-tenant-mcp@sha256:6db2690e02df2837621205d3cad46c9cf86981f55b40a51b6f4491fb834dffa9"
        )
        assert runtime["image"] == expected_image
        assert env["LITELLM_GATEWAY_URL"] == "https://litellm.service.re8ch.com/v1"
        assert env["STALWART_URL"] == "https://id.re8ch.com"
        if path == EXACT:
            assert env["STALWART_CONNECT_URL"] == "http://stalwart.mail-system.svc.cluster.local:8080"
            assert env["STALWART_CLIENT_ID"] == "stalwart-webui"
            assert env["STALWART_AUTHORIZATION_URL"] == "https://auth.re8ch.com/authorize"
            assert env["STALWART_TOKEN_URL"] == "https://auth.re8ch.com/token"
        else:
            assert "STALWART_CONNECT_URL" not in env
            assert env["STALWART_CLIENT_ID"] == "stalwart-webui"
            assert env["STALWART_AUTHORIZATION_URL"] == "https://auth.re8ch.com/authorize"
            assert env["STALWART_TOKEN_URL"] == "https://auth.re8ch.com/token"
        for name in ("STALWART_URL", "STALWART_AUTHORIZATION_URL", "STALWART_TOKEN_URL"):
            assert ".svc" not in env[name] and ".cluster.local" not in env[name]

    _, exact_env = tenant_runtime_environment(EXACT)
    assert not any(name.startswith("STALWART_TOOL_") for name in exact_env)


def test_tenant_provider_admin_uses_publicedge():
    rendered = subprocess.check_output(
        ["kubectl", "kustomize", str(ROOT / "clusters/re8ch")], text=True
    )
    deployment = next(
        item
        for item in yaml.safe_load_all(rendered)
        if item and item.get("kind") == "Deployment"
        and item["metadata"]["name"] == "tenant-provider-reconciler"
    )
    container = next(
        item for item in deployment["spec"]["template"]["spec"]["containers"]
        if item["name"] == "reconciler"
    )
    assert container["image"] == "registry.re8ch.com/image/re8ch-ai-operations@sha256:cd47325ab6f192e7d2d0960e709cac3048b5920d8fb1212d4384967f979ac655"
    env = {item["name"]: item.get("value") for item in container["env"]}
    assert env["STALWART_URL"] == "https://id.re8ch.com"
    assert ".svc" not in env["STALWART_URL"] and ".cluster.local" not in env["STALWART_URL"]


def test_all_exact_tenant_consumers_omit_retired_shadow_service():
    for path in (
        ROOT / "releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml",
        ROOT / "releases/agent-runtime-exact-catalog-runtime-manager/resources.yaml",
    ):
        text = path.read_text()
        assert "STALWART_TOOL_" not in text
        assert "mcp-stalwart-agent-tools-shadow" not in text
