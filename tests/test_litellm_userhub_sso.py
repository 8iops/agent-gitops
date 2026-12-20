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


def test_centurion_auto_keeps_quality_order_and_existing_provider_slots():
    import hashlib
    docs = list(yaml.safe_load_all(RELEASE.read_text()))
    config = next(d for d in docs if d['kind'] == 'ConfigMap' and d['metadata']['name'] == 'litellm-config')
    raw = config['data']['config.yaml']
    entries = yaml.safe_load(raw)['model_list']
    routes = [m['litellm_params'] for m in entries if m['model_name'] == 'centurion-auto']
    assert routes == [
        {'model': 'openai/' + model, 'api_key': 'os.environ/OPENAI_API_KEY_' + slot,
         'order': order, 'timeout': 90}
        for order, model in enumerate(('gpt-6.3-astra', 'gpt-6.2-sol'), 1)
        for slot in ('PRIMARY', 'SECONDARY')
    ]
    deploy = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == 'litellm')
    annotations = deploy['spec']['template']['metadata']['annotations']
    assert annotations['re8ch.com/model-config-sha256'] == hashlib.sha256(raw.encode()).hexdigest()
