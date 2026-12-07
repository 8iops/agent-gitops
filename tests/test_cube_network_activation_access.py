"""Admission and workload authority are exact, separate from CA maintenance."""
import json
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'operations/releases/cube-network-activation-exact-release-access.yaml'


def objects():return list(yaml.safe_load_all(PATH.read_text()))


def test_workload_identity_has_only_exact_pod_and_intent_state_access():
    docs=objects();role=next(d for d in docs if d['kind']=='Role' and d['metadata']['name']=='cube-network-agent-activation')
    assert role['rules']==[{'apiGroups':[''],'resources':['pods'],'resourceNames':['cube-recovery-node-27fls'],'verbs':['get','patch']},{'apiGroups':[''],'resources':['configmaps'],'resourceNames':['agent-runtime-cube-network-activation-state'],'verbs':['get','patch']}]
    binding=next(d for d in docs if d['kind']=='RoleBinding' and d['metadata']['name']==role['metadata']['name'])
    assert binding['subjects']==[{'kind':'ServiceAccount','name':'cube-network-agent-activation','namespace':'cube-trial'}]
    assert binding['roleRef']=={'apiGroup':'rbac.authorization.k8s.io','kind':'Role','name':'cube-network-agent-activation'}
    for d in docs:
        if d['kind']=='Role':
            for rule in d['rules']:
                assert not set(rule['verbs']) & {'delete','list','watch','bind','escalate'}
                assert 'secrets' not in rule['resources'] and 'pods/exec' not in rule['resources']
                assert '*' not in rule['resources'] and '*' not in rule['verbs']


def test_delivery_writes_only_reviewed_job_code_and_accepted_state():
    role=next(d for d in objects() if d['kind']=='Role' and d['metadata']['name']=='agent-runtime-exact-cube-network-activation')
    assert role['rules']==[{'apiGroups':[''],'resources':['configmaps'],'resourceNames':['ssa-state-agent-runtime-exact-cube-network-activation','cube-network-agent-activation-code-1a166319','cube-network-agent-activation-code-1a166319-r2','cube-network-agent-activation-code-1a166319-r3'],'verbs':['get','patch','update']},{'apiGroups':[''],'resources':['configmaps'],'verbs':['create']},{'apiGroups':['batch'],'resources':['jobs'],'resourceNames':['cube-network-agent-activation-1a166319','cube-network-agent-activation-1a166319-r2','cube-network-agent-activation-1a166319-r3'],'verbs':['get','patch']},{'apiGroups':['batch'],'resources':['jobs'],'verbs':['create']}]
    binding=next(d for d in objects() if d['kind']=='RoleBinding' and d['metadata']['name']==role['metadata']['name'])
    assert binding['subjects']==[{'apiGroup':'rbac.authorization.k8s.io','kind':'Group','name':'re8ch:release-executor:agent-runtime'}]
    state=next(d for d in objects() if d['kind']=='ConfigMap' and d['metadata']['name']=='agent-runtime-cube-network-activation-state')
    assert not state.get('data') and not state.get('binaryData')


def test_code_is_exact_reviewed_program_and_existing_configmaps_remain_admitted():
    policy=next(d for d in objects() if d['kind']=='ValidatingAdmissionPolicy')
    assert policy['spec']['failurePolicy']=='Fail'
    expression=policy['spec']['validations'][1]['expression']
    value=json.loads(expression.split('object.data == ',1)[1].split(' && (!has(object.binaryData)',1)[0])
    assert value=={'activate.py':(ROOT/'operations/cube-recovery/network-activation/activate.py').read_text()}
    names=policy['spec']['validations'][0]['expression']
    for d in yaml.safe_load_all((ROOT/'releases/agent-runtime-domain-cube-trial/resources.yaml').read_text()):
        if d and d.get('kind')=='ConfigMap':assert d['metadata']['name'] in names
    assert 'ssa-state-agent-runtime-domain-cube-trial' in names
    assert next(d for d in objects() if d['kind']=='ValidatingAdmissionPolicyBinding')['spec']['validationActions']==['Deny']


def test_legacy_exemption_is_resource_and_name_exact_not_a_name_bypass():
    legacy=next(d for d in yaml.safe_load_all((ROOT/'operations/releases/cube-egress-maintenance-exact-release-access.yaml').read_text()) if d['kind']=='ValidatingAdmissionPolicy')
    condition=legacy['spec']['matchConditions'][0]['expression']
    assert "request.resource.group == 'batch' && request.resource.resource == 'jobs' && object.metadata.name == 'cube-network-agent-activation-1a166319'" in condition
    assert "request.resource.group == '' && request.resource.resource == 'configmaps' && object.metadata.name == 'cube-network-agent-activation-code-1a166319'" in condition
    assert '!(object.metadata.name in' not in condition
    assert all('patch' not in rule['expression'] for rule in legacy['spec']['validations'] if 'exact original Cube Pod' in rule.get('message',''))
