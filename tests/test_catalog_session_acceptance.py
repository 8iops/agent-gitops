from pathlib import Path
import yaml

ROOT = Path(__file__).parents[1]


def test_acceptance_is_enabled_only_on_existing_consumer_entry():
    source = [d for d in yaml.safe_load_all((ROOT / 'clusters/re8ch/tenant-runtime-authority-resources.yaml').read_text()) if d]
    exact = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml').read_text())
    catalog = [d for d in yaml.safe_load_all((ROOT / 'releases/agent-runtime-exact-catalog-runtime-manager/resources.yaml').read_text()) if d]
    deployments = [d for d in source + [exact] + catalog if d.get('kind') == 'Deployment']
    enabled = []
    for deployment in deployments:
        runtime = next((c for c in deployment['spec']['template']['spec']['containers'] if c['name'] == 'runtime'), None)
        if not runtime:
            continue
        env = {e['name']: e.get('value') for e in runtime.get('env', [])}
        if env.get('CATALOG_SESSION_ACCEPTANCE') == 'true':
            enabled.append(deployment['metadata']['name'])
            assert env['PUBLIC_MCP_URL'] == 'https://tools.service.re8ch.com/tenant-native/mcp'
    assert enabled == ['tenant-api', 'tenant-api']
