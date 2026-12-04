from pathlib import Path
import yaml

ROOT = Path(__file__).parents[1]


def test_status_calls_do_not_run_release_acceptance_probes():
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
    assert enabled == []


def test_runtime_release_preserves_existing_authentication_routes():
    paths = [
        ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-api.yaml',
        ROOT / 'releases/agent-runtime-exact-catalog-runtime-manager/resources.yaml',
    ]
    for path in paths:
        deployment = next(d for d in yaml.safe_load_all(path.read_text()) if d and d.get('kind') == 'Deployment')
        runtime = next(c for c in deployment['spec']['template']['spec']['containers'] if c['name'] == 'runtime')
        env = {e['name']: e.get('value') for e in runtime['env']}
        if path.name == 'tenant-api.yaml':
            bindings = {e['name']: e for e in runtime['env']}
            for name, key in [('DOUBAO_APP_SECRET', 'app-secret'), ('DOUBAO_TOKEN_ENCRYPTION_KEY', 'token-encryption-key')]:
                assert bindings[name]['valueFrom']['secretKeyRef'] == {'name':'tenant-doubao-auth', 'key':key, 'optional':False}
            assert env['AUTH_DISCOVERY_URL'] == 'http://supabase-identity-auth.supabase-identity.svc:9999/.well-known/oauth-authorization-server'
            assert env['DEX_USERINFO_URL'] == 'https://api.re8ch.com/auth/userinfo'
            assert env['SUPABASE_USER_URL'] == 'http://supabase-identity-auth.supabase-identity.svc:9999/user'
            assert env['STALWART_AUTHORIZATION_URL'] == 'https://auth.re8ch.com/authorize'
            assert env['STALWART_TOKEN_URL'] == 'https://auth.re8ch.com/token'
        else:
            assert env['AUTH_DISCOVERY_URL'] == 'https://db-rw.re8ch.com/auth/v1/.well-known/oauth-authorization-server'
            assert env['DEX_USERINFO_URL'] == 'https://db-rw.re8ch.com/auth/v1/oauth/userinfo'
            assert env['SUPABASE_USER_URL'] == 'https://db-rw.re8ch.com/auth/v1/user'
            assert env['STALWART_AUTHORIZATION_URL'] == 'https://db-rw.re8ch.com/auth/v1/oauth/authorize'
            assert env['STALWART_TOKEN_URL'] == 'https://db-rw.re8ch.com/auth/v1/oauth/token'
