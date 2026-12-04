"""Persist only one claimed operation's health, inside the existing writer fence."""
import argparse
import json
from pathlib import Path

from operation_materialize import state_configmap_name
from ssa_executor import Executor
from unified_bundle import canonical, digest, validate_schema


def require(value):
    if not value:
        raise ValueError('observed result checkpoint binding differs')


def persist(root, contract, executor=None):
    executor = executor or Executor()
    operation = json.loads((root / 'operation.json').read_text())
    before = json.loads((root / 'apply-result.json').read_text())
    result = json.loads((root / 'result.json').read_text())
    observation = json.loads((root / 'observation.json').read_text())
    validate_schema(operation, 'release-operation.schema.json')
    for value in (before, result):
        validate_schema(value, 'release-operation-result.schema.json')
    # Observation must never replace an unsuccessful/uncertain application receipt.
    if before['outcome'] not in {'applied', 'healthy'}:
        require(before == result)
        return False
    release = operation['releaseId']
    require(contract['metadata']['name'] == release)
    expected_state = json.loads((root / 'executor-state/state' / (release + '.json')).read_text())
    validate_schema(expected_state, 'release-accepted-state.schema.json')
    require(before['operationId'] == expected_state['lastOperationId'] == operation['operationId'])
    require(before['releaseId'] == result['releaseId'] == expected_state['releaseId'] == release)
    require(before['requestDigest'] == expected_state['requestDigest'] == digest(canonical(operation)))
    require(before['approvedDigest'] == before['observedDigest'] == expected_state['appliedDigest'] == operation['bundle']['digest'])
    require(before['inventoryDigest'] == expected_state['inventoryDigest'] == operation['inventoryDigest'])
    require(expected_state['payloadDigest'] == operation['bundle']['payloadDigest'] and not expected_state['blocked'])
    require({k: v for k, v in before.items() if k != 'health'} == {k: v for k, v in result.items() if k != 'health'})
    health = dict(observation['health'])
    if health['status'] == 'degraded':
        health['status'] = 'unhealthy'
    require(observation['releaseId'] == release and observation['digest'] == before['observedDigest'] and result['health'] == health)
    original = json.loads((root / 'state-cm.json').read_text())
    namespace = contract['spec']['target']['namespace']
    name = state_configmap_name(release)
    argv = ['kubectl', 'get', 'configmap', name, '-n', namespace, '-o', 'json']
    current = json.loads(executor.command(argv).stdout)
    m = current['metadata']
    require(m['name'] == name and m['namespace'] == namespace and m.get('uid') == original['metadata'].get('uid') and bool(m.get('uid')) and bool(m.get('resourceVersion')))
    require(json.loads(current['data']['accepted-state.json']) == expected_state)
    saved = json.loads(current['data']['last-result.json'])
    if saved == result:
        return False
    require(saved == before)
    # Merge patch changes one data key; UID/RV are API preconditions, no retry.
    patch = {'metadata': {'uid': m['uid'], 'resourceVersion': m['resourceVersion']},
             'data': {'last-result.json': canonical(result).decode()}}
    executor.command(['kubectl', 'patch', 'configmap', name, '-n', namespace, '--type', 'merge', '--patch-file', '/dev/stdin'], input=json.dumps(patch))
    return True


if __name__ == '__main__':
    import yaml
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--contract', type=Path, required=True)
    args = parser.parse_args()
    persist(args.root, yaml.safe_load(args.contract.read_text()))
