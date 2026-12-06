"""Product release requirements are explicit, without claiming incomplete blocks work."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def test_product_blocks_and_external_identity_boundary():
    value=json.loads((ROOT/'product/capabilities.json').read_text())
    assert {x['id'] for x in value['blocks']}=={'workflows','catalog','agent-town','stalwart','product-management','identity-adapter','installation','lifecycle'}
    assert 'tenant-mcp executable' in value['forbiddenDependencies']
    assert 'OpenAPI' in value['deliveryStandard']['interface']
    assert 'Rust' in value['deliveryStandard']['cli']
    assert 'Schemathesis' in value['deliveryStandard']['testing']
    assert all(x['scope'] and x['state'] for x in value['blocks'])
    assert 'not a claim' in value['status']
