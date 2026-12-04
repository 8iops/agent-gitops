from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
RELEASE = ROOT / "releases/agent-runtime-domain-llm-gateway/resources.yaml"


def test_litellm_uses_userhub_gotrue_confidential_client():
    deployment = next(
        item
        for item in yaml.safe_load_all(RELEASE.read_text())
        if item and item.get("kind") == "Deployment" and item["metadata"]["name"] == "litellm"
    )
    container = next(item for item in deployment["spec"]["template"]["spec"]["containers"] if item["name"] == "litellm")
    env = {item["name"]: item for item in container["env"]}

    assert env["GENERIC_CLIENT_ID"]["valueFrom"]["secretKeyRef"] == {
        "key": "client-id",
        "name": "litellm-gotrue-sso",
    }
    assert env["GENERIC_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"] == {
        "key": "client-secret",
        "name": "litellm-gotrue-sso",
    }
    assert env["GENERIC_AUTHORIZATION_ENDPOINT"]["value"] == "https://db-rw.re8ch.com/auth/v1/oauth/authorize"
    assert env["GENERIC_TOKEN_ENDPOINT"]["value"] == "https://db-rw.re8ch.com/auth/v1/oauth/token"
    assert env["GENERIC_USERINFO_ENDPOINT"]["value"] == "https://db-rw.re8ch.com/auth/v1/user"
    assert env["GENERIC_CLIENT_USE_PKCE"]["value"] == "true"
    assert env["GENERIC_USER_ID_ATTRIBUTE"]["value"] == "sub"
    assert env["GENERIC_USER_EMAIL_ATTRIBUTE"]["value"] == "email"
    assert env["AUTO_REDIRECT_UI_LOGIN_TO_SSO"]["value"] == "true"
    assert "dex" not in RELEASE.read_text().lower()


def test_litellm_routes_openai_across_two_write_only_secret_slots():
    objects = [item for item in yaml.safe_load_all(RELEASE.read_text()) if item]
    deployment = next(
        item for item in objects
        if item.get("kind") == "Deployment" and item["metadata"]["name"] == "litellm"
    )
    config = next(
        item for item in objects
        if item.get("kind") == "ConfigMap" and item["metadata"]["name"] == "litellm-config"
    )
    container = next(item for item in deployment["spec"]["template"]["spec"]["containers"] if item["name"] == "litellm")
    env = {item["name"]: item for item in container["env"]}
    expected = ["OPENAI_API_KEY", "OPENAI_API_KEY_PRIMARY", "OPENAI_API_KEY_SECONDARY"]

    for name in expected:
        secret_name = "litellm-provider-credentials" if name == "OPENAI_API_KEY" else "litellm-openai-provider-credentials"
        assert env[name]["valueFrom"]["secretKeyRef"] == {
            "key": name,
            "name": secret_name,
            "optional": True,
        }

    model_config = yaml.safe_load(config["data"]["config.yaml"])
    openai = [item for item in model_config["model_list"] if item["model_name"] == "openai/*"]
    assert [item["litellm_params"]["api_key"] for item in openai] == [
        "os.environ/OPENAI_API_KEY",
        "os.environ/OPENAI_API_KEY_PRIMARY",
        "os.environ/OPENAI_API_KEY_SECONDARY",
    ]
    assert "kind: Secret" not in RELEASE.read_text()


def test_litellm_owns_the_provider_neutral_agent_routing_policy():
    objects = [item for item in yaml.safe_load_all(RELEASE.read_text()) if item]
    config = next(
        item
        for item in objects
        if item.get("kind") == "ConfigMap" and item["metadata"]["name"] == "litellm-config"
    )
    model_config = yaml.safe_load(config["data"]["config.yaml"])
    models = {
        item["model_name"]: item["litellm_params"]
        for item in model_config["model_list"]
    }

    assert models["agent-federation-primary"]["model"] == "deepseek/deepseek-v4-flash"
    assert models["agent-federation-fallback"]["model"] == "openai/kimi-k2.6"
    assert models["agent-federation-primary"]["api_key"] == "os.environ/DEEPSEEK_API_KEY"
    assert models["agent-federation-fallback"]["api_key"] == "os.environ/KIMI_API_KEY"

    router = model_config["router_settings"]
    assert router["model_group_alias"] == {
        "agent-federation-default": "agent-federation-primary",
    }
    assert router["fallbacks"] == [
        {"agent-federation-primary": ["agent-federation-fallback"]},
    ]
    assert router["num_retries"] == 1
    assert router["max_fallbacks"] == 1
    assert router["allowed_fails"] == 1
    assert router["cooldown_time"] == 300
