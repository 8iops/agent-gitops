from pathlib import Path
import yaml

ROOT = Path(__file__).parents[1]


def test_legacy_native_route_inventory_until_reviewed_cutover():
    # Compatibility inventory only: this is not the target architecture or
    # permission to republish the shared core. Cutover includes accepted state.
    exact = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/tenant-native-mcp.yaml').read_text())
    source = next(d for d in yaml.safe_load_all((ROOT / 'clusters/re8ch/tenant-runtime-authority-resources.yaml').read_text()) if d and d.get('kind') == 'HTTPRoute' and d['metadata']['name'] == 'tenant-native-mcp')
    reviewed = next(yaml.safe_load_all((ROOT / 'releases/agent-runtime-exact-native-api-cors/resources.yaml').read_text()))
    assert exact == reviewed
    # The frozen transfer predates the approved CORS filter.
    import copy
    legacy = copy.deepcopy(exact)
    for rule in legacy['spec']['rules']:
        if 'filters' in rule:
            rule['filters'] = [f for f in rule['filters'] if f['type'] != 'CORS']
    assert legacy == source
    paths = {m['path']['value'] for r in exact['spec']['rules'] for m in r.get('matches', [])}
    assert '/tenant-native/mcp' in paths
    assert {'/tenant-self-service/mcp', '/collaboration/oauth/callback', '/.well-known/oauth-protected-resource/tenant-native/mcp', '/.well-known/openai-apps-challenge'} <= paths
    assert all(b['name'] == 'tenant-api' for r in exact['spec']['rules'] for b in r['backendRefs'])
    contract = yaml.safe_load((ROOT / 'contracts/agent-runtime-exact-tenant-api-manager.yaml').read_text())
    assert contract['spec']['lifecycle']['prune'] is False
    assert contract['spec']['authorization']['requireExisting'] is True
    assert 'gateway.networking.k8s.io/HTTPRoute' in contract['spec']['authorization']['resources']
    assert 'tenant-native-mcp' in contract['spec']['authorization']['objectNames']
    assert contract['spec']['authorization']['forceConflictObjects'] == [
        'apps/Deployment/tenant-infrastructure/tenant-api',
        'gateway.networking.k8s.io/HTTPRoute/tenant-infrastructure/tenant-native-mcp',
        'networking.k8s.io/NetworkPolicy/tenant-infrastructure/tenant-api',
    ]
