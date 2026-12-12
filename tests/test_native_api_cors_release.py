"""The route-only artifact must compile before dispatching a delivery."""
from pathlib import Path
import subprocess
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'operations/releases'))
from unified_bundle import compile_bundle


def test_native_cors_release_is_a_valid_single_route_bundle():
    contract = yaml.safe_load((ROOT / 'contracts/agent-runtime-exact-native-api-cors.yaml').read_text())
    rendered = subprocess.check_output(['kubectl', 'kustomize', str(ROOT / contract['spec']['source']['path'])])
    archive, manifest = compile_bundle(contract, rendered)
    objects = [item for item in yaml.safe_load_all(rendered) if item]
    assert archive
    assert manifest['inventory'] == ['gateway.networking.k8s.io/HTTPRoute/tenant-infrastructure/tenant-native-mcp']
    assert len(objects) == 1
    route = objects[0]
    rule = next(rule for rule in route['spec']['rules']
                if any(match.get('path', {}).get('value') == '/tenant-native/mcp'
                       for match in rule.get('matches', [])))
    cors = next(item['cors'] for item in rule['filters'] if item['type'] == 'CORS')
    assert cors['allowOrigins'] == ['https://biziops.github.io']
    assert not cors.get('allowCredentials', False)
    assert 'Mcp-Session-Id' in cors['exposeHeaders']
    assert rule['backendRefs'] == [{'name': 'tenant-api', 'port': 19449}]
