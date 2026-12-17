"""The mail handover ledger must cover every object the town still writes for the mail server.

New mail-server objects may not be added to town contracts: each one goes to its
target owner instead (see docs/MAIL-HANDOVER.md).
"""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LEDGER = json.loads((ROOT / 'contracts/mail-handover.json').read_text())
OWNERS = set(LEDGER['targetOwners'])
STATES = set(LEDGER['states'])


def contract_identities():
    found = {}
    for entry in LEDGER['objects']:
        found.setdefault(entry['contract'], set())
    for contract in list(found):
        if not (ROOT / contract).exists():
            # A fully released contract is deleted; it must not still list live objects.
            assert all(e['state'] == 'released' for e in LEDGER['objects'] if e['contract'] == contract), contract
            del found[contract]
            continue
        spec = yaml.safe_load((ROOT / contract).read_text())['spec']
        release = ROOT / spec['source']['path']
        identities = set()
        for path in sorted(release.glob('*.yaml')):
            for doc in yaml.safe_load_all(path.read_text()):
                if not doc or doc.get('kind') == 'Kustomization':
                    continue
                api = doc['apiVersion']
                group = api.split('/')[0] if '/' in api else 'core'
                ns = doc['metadata'].get('namespace', spec['target']['namespace'])
                identities.add(f"{group}/{doc['kind']}/{ns}/{doc['metadata']['name']}")
        found[contract] = identities
    return found


def test_ledger_entries_are_well_formed_and_unique():
    seen = set()
    for entry in LEDGER['objects']:
        key = (entry['cluster'], entry['identity'])
        assert key not in seen, key
        seen.add(key)
        assert entry['targetOwner'] in OWNERS, entry
        assert entry['state'] in STATES, entry
        assert str(entry['phase']) in LEDGER['phases'], entry


def test_town_mail_contracts_are_frozen_to_the_ledger():
    for contract, identities in contract_identities().items():
        listed = {e['identity'] for e in LEDGER['objects']
                  if e['contract'] == contract and e['state'] != 'released'}
        assert identities == listed, (contract, sorted(identities ^ listed))


def test_released_objects_left_their_contract():
    for contract, identities in contract_identities().items():
        released = {e['identity'] for e in LEDGER['objects']
                    if e['contract'] == contract and e['state'] == 'released'}
        assert not released & identities, (contract, sorted(released & identities))


def test_consumer_side_stays_and_deleted_source_is_declared():
    for path in LEDGER['consumerSideKept'] + LEDGER['sourceToDelete']:
        assert (ROOT / path).exists(), path
    assert not set(LEDGER['consumerSideKept']) & set(LEDGER['sourceToDelete'])
