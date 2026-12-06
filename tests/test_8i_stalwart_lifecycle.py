import importlib.util
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('lifecycle',ROOT/'operations/8i-lifecycle/inventory.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

def test_revoke_retains_customer_data_and_never_invents_objects():
    value=module.inventory()
    assert value['retainCustomerData']
    ids=[x['identity'] for x in value['objects']]
    assert len(ids)==len(set(ids))
    assert all('/mail-system/' in x for x in ids)
    assert any('/StatefulSet/' in x for x in ids)
    for obj in value['objects']:
        kind=obj['identity'].split('/')[1]
        if kind in module.RETAIN:
            assert obj['revokeAction']=='retain'
        if obj['revokeAction']=='stop':
            assert kind in module.STOP and not obj['dataProtected']
    assert 'grants no authority' in value['execution']

def test_lifecycle_inventory_is_deterministic_and_source_bound():
    assert module.inventory()==module.inventory()
    assert len(module.inventory()['sourceSHA256'])==64
