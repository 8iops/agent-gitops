import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT=Path(__file__).parents[1]
WORKFLOW=yaml.safe_load((ROOT/'.github/workflows/static-release.yml').read_text())
CONTRACT='contracts/agent-runtime-domain-api-conformance-system.yaml'
PAIR=['cilium.io/CiliumNetworkPolicy/api-conformance-system/api-conformance-controller',
      'conformance.re8ch.com/APIConformanceTarget/api-conformance-system/identity-public-denial-contract']
BASE=ROOT/'operations/releases'
sys.path.insert(0,str(BASE))
import force_selection


def contract():return yaml.safe_load((ROOT/CONTRACT).read_text())


def environment(tmp_path, single='', multiple='', enabled='true'):
    return {**os.environ,'CONTRACT':CONTRACT,'FORCE_TAKEOVER':enabled,'REVIEWED_FORCE_OBJECT':single,
            'REVIEWED_FORCE_OBJECTS':multiple,'RUNNER_TEMP':str(tmp_path),'PYTHONDONTWRITEBYTECODE':'1'}


def validate(tmp_path, single='', multiple='', enabled='true'):
    script=next(s['run'] for s in WORKFLOW['jobs']['validate']['steps'] if s.get('name')=='Validate exact force selection')
    return subprocess.run(['bash','-euo','pipefail','-c',script],cwd=ROOT,
        env=environment(tmp_path,single,multiple,enabled),capture_output=True,text=True)


def test_validate_keeps_legacy_single_and_blank_contract_allowlist_behavior(tmp_path):
    assert validate(tmp_path,single=PAIR[0]).returncode==0
    assert validate(tmp_path,enabled='false').returncode==0
    assert validate(tmp_path,single=PAIR[0],enabled='false').returncode!=0
    allowed=contract()['spec']['authorization']['forceConflictObjects']
    assert len(allowed)==11
    assert force_selection.select(contract(),True)==sorted(allowed)
    empty=contract();empty['spec']['authorization']['forceConflictObjects']=[]
    assert force_selection.select(empty,True)==[]  # Existing blank-input behavior only.


@pytest.mark.parametrize('value',['[]','null','{}','"object"','true','1','[1]','[null]','[{}]','[["object"]]',
    '[',json.dumps([PAIR[0],PAIR[0]]),json.dumps(['core/Secret/api-conformance-system/unreviewed']),
    json.dumps(['$(touch never-executed)'])])
def test_array_is_explicit_nonempty_unique_allowlisted_and_data_only(tmp_path,value):
    assert validate(tmp_path,multiple=value).returncode!=0
    assert not (ROOT/'never-executed').exists()


def test_single_and_array_are_exclusive_and_array_requires_force(tmp_path):
    pair=json.dumps(PAIR)
    assert validate(tmp_path,multiple=pair).returncode==0
    assert validate(tmp_path,single=PAIR[0],multiple=pair).returncode!=0
    assert validate(tmp_path,multiple=pair,enabled='false').returncode!=0
    for x in ([],None,True):
        with pytest.raises(ValueError):force_selection.select(contract(),True,multiple=x)


@pytest.mark.parametrize('kind',['Namespace','CephCluster','Deployment'])
def test_global_and_contract_protected_objects_are_rejected_even_if_allowlisted(kind):
    c=contract();identity='core/'+kind+'/api-conformance-system/reviewed'
    c['spec']['authorization']['forceConflictObjects']=[identity]
    if kind=='Deployment':c['spec']['lifecycle']['protectedKinds'].append(kind)
    with pytest.raises(ValueError,match='protected'):
        force_selection.select(c,True,multiple=json.dumps([identity]))


def native_request_snippets():
    snippets=[]
    for job in WORKFLOW['jobs'].values():
        for step in job.get('steps',[]):
            body=step.get('run','')
            if 'request_args=(request --contract' not in body:continue
            start=body.index('request_args=(request --contract')
            end=body.index('python operations/releases/operation_materialize.py "${request_args[@]}"',start)
            end+=len('python operations/releases/operation_materialize.py "${request_args[@]}"')
            snippet=body[start:end].replace('${{ inputs.force_takeover }}','true').replace('${{ inputs.reset_blocked }}','false')
            assert snippet.count('operations/releases/force_selection.py')==1
            snippets.append(snippet)
    assert len(snippets)==2
    return snippets


@pytest.mark.parametrize('path',[0,1],ids=['server-dry-run','execute'])
@pytest.mark.parametrize('multiple',[json.dumps(PAIR),'[]'])
def test_actual_native_shell_materializes_only_subset_and_propagates_helper_failure(tmp_path,path,multiple):
    c=contract();metadata=tmp_path/'pulled';metadata.mkdir()
    (metadata/'bundle-metadata.json').write_text(json.dumps({'payloadDigest':'sha256:'+'b'*64,
        'inventoryDigest':c['spec']['inventory']['digest']}))
    script='set -euo pipefail\nroot="$RUNNER_TEMP/executor-state"\n'+native_request_snippets()[path]
    env={**environment(tmp_path,multiple=multiple),'OCI_REFERENCE':'oci://ghcr.io/8iops/agent-gitops-release/'+c['metadata']['name'],
        'OCI_DIGEST':'sha256:'+'a'*64,'GITHUB_REPOSITORY':'8iops/agent-gitops','GITHUB_REF':'refs/heads/main',
        'GITHUB_SHA':'c'*40,'GITHUB_RUN_ID':'123'}
    result=subprocess.run(['bash','-c',script],cwd=ROOT,env=env,capture_output=True,text=True)
    operation=tmp_path/'operation.json'
    if multiple=='[]':
        assert result.returncode!=0 and not operation.exists()
    else:
        assert result.returncode==0,result.stderr
        value=json.loads(operation.read_text())
        assert value['action']=='force-reconcile' and value['forceConflictObjects']==sorted(PAIR)
        assert len(value['forceConflictObjects'])==2
        assert value['bundle']['digest']=='sha256:'+'a'*64


def test_all_three_workflow_paths_share_the_same_selection_helper():
    text=(ROOT/'.github/workflows/static-release.yml').read_text()
    assert text.count('python operations/releases/force_selection.py --contract "$CONTRACT" --enabled')==3
    assert 'for value in ([selected] if selected else allowed)' not in text
    assert 'REVIEWED_FORCE_OBJECTS: ${{ inputs.force_objects }}' in text
    assert 'done < <(' not in '\n'.join(native_request_snippets())  # Errors cannot be swallowed by process substitution.
