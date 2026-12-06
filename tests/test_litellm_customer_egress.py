"""Customer proxy values remain restricted; public runtime configuration uses references."""
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
KEYS = {'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY'}

def objects(path):
    return {(x['kind'], x['metadata']['name']): x for x in yaml.safe_load_all(path.read_text()) if x}

def test_customer_proxy_is_restricted_and_native_model_config_remains_public():
    canonical = objects(ROOT / 'clusters/re8ch/litellm-authority-resources.yaml')
    released = objects(ROOT / 'releases/agent-runtime-domain-llm-gateway/resources.yaml')
    cm = canonical['ConfigMap', 'litellm-config']
    assert set(cm['data']) == KEYS | {'config.yaml'}
    hashes = json.loads(cm['metadata']['annotations']['security.re8ch.com/restricted-data-sha256'])
    assert set(hashes) == KEYS
    assert all(len(value) == 64 for value in hashes.values())
    assert all(cm['data'][key].startswith('ENC[AES256_GCM,') for key in KEYS)
    assert cm['sops']['encrypted_regex'] == '^(HTTP_PROXY|HTTPS_PROXY|NO_PROXY)$'
    assert cm['data']['config.yaml'] == released['ConfigMap', 'litellm-config']['data']['config.yaml']
    model_config = yaml.safe_load(cm['data']['config.yaml'])
    assert model_config['general_settings']['store_model_in_db'] is True
    assert {'deepseek-v4-flash', 'kimi-k2-5'} <= {x['model_name'] for x in model_config['model_list']}
    assert released['ConfigMap', 'litellm-config']['_re8chSopsSource']

def test_litellm_uses_only_standard_proxy_references_without_new_runtime_scope():
    for path in [ROOT / 'clusters/re8ch/litellm-authority-resources.yaml', ROOT / 'releases/agent-runtime-domain-llm-gateway/resources.yaml']:
        docs = objects(path)
        pod = docs['Deployment', 'litellm']['spec']['template']['spec']
        env = next(c for c in pod['containers'] if c['name'] == 'litellm')['env']
        selected = [x for x in env if x['name'] in KEYS]
        assert len(selected) == 3
        assert all(x == {'name': x['name'], 'valueFrom': {'configMapKeyRef': {'name': 'litellm-config', 'key': x['name']}}} for x in selected)
        assert not any(x['name'] == 'AIOHTTP_TRUST_ENV' for x in env)
        assert not any(x['name'] in KEYS for c in docs['Deployment', 'litellm-postgresql']['spec']['template']['spec']['containers'] for x in c.get('env', []))
