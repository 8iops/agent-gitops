import json
import base64
import subprocess
import threading
import time
from pathlib import Path
import yaml
import pytest
from test_ssa_release_executor import prepare,executor,Runner,NOW
import select_accepted_releases as selector
import refresh_kubeconfig


def fixture(tmp_path):
    value,op,bundle=prepare(tmp_path)
    root=tmp_path/'state'
    executor.Executor(runner=Runner(),now=lambda:NOW).reconcile(value,op,bundle,root,False)
    state=executor.Store(root,'demo').state();state['bundleReference']='oci://ghcr.io/8iops/agent-gitops-release/demo'
    path=tmp_path/'contract.yaml';path.write_text(yaml.safe_dump(value))
    entry={'release-id':'demo','namespace':'demo','contract':'contract.yaml'}
    cm={'metadata':{'name':'ssa-state-demo','namespace':'demo'},'data':{'accepted-state.json':json.dumps(state)}}
    return entry,cm,state


@pytest.mark.parametrize('fault',[None,'missing','empty','blocked','suspended','unhealthy','foreign','malformed','read-error','timeout'])
def test_selection_reads_only_exact_state_and_never_selects_invalid_acceptance(tmp_path,fault):
    entry,cm,state=fixture(tmp_path)
    if fault in ['blocked','suspended']:state[fault]=True
    elif fault=='unhealthy':state['healthyDigest']='sha256:'+'0'*64
    elif fault=='foreign':state['bundleReference']='oci://attacker.invalid/demo'
    elif fault=='malformed':state={'healthyDigest':'invalid'}
    cm['data']['accepted-state.json']=json.dumps(state)
    if fault=='empty':cm['data']={}
    calls=[]
    def runner(argv,**kwargs):
        calls.append(argv)
        if fault=='timeout':raise subprocess.TimeoutExpired(['kubectl','private'],10)
        return subprocess.CompletedProcess(argv,1 if fault=='read-error' else 0,'' if fault=='missing' else json.dumps(cm),'private diagnostics')
    selected,skipped,invalid=selector.select([entry],tmp_path,runner,sleeper=lambda _:None)
    expected=['kubectl','get','configmap','ssa-state-demo','--namespace','demo','--ignore-not-found','-o','json']
    assert calls==([expected]*3 if fault=='timeout' else [expected])
    if fault is None:assert selected==[entry] and not skipped and not invalid
    elif fault in ['foreign','malformed','read-error','timeout']:assert not selected and invalid and not skipped
    else:assert not selected and skipped and not invalid
    assert 'private' not in json.dumps([selected,skipped,invalid])


def test_invalid_selection_does_not_block_valid_release(tmp_path):
    entry,cm,_=fixture(tmp_path)
    broken={**entry,'release-id':'broken'}
    def runner(argv,**kwargs):
        return subprocess.CompletedProcess(argv,0,json.dumps(cm) if argv[3]=='ssa-state-demo' else '[]','')
    selected,_,invalid=selector.select([broken,entry],tmp_path,runner)
    assert selected==[entry] and invalid==[('broken','invalid-or-changed-acceptance')]


def test_selection_retries_only_transient_transport_failures(tmp_path):
    entry,cm,_=fixture(tmp_path);calls=[];delays=[]
    failures=['Unable to connect to the server: EOF','net/http: TLS handshake timeout']
    def runner(argv,**kwargs):
        calls.append(argv)
        if failures:return subprocess.CompletedProcess(argv,1,'',failures.pop(0))
        return subprocess.CompletedProcess(argv,0,json.dumps(cm),'')
    selected,skipped,invalid=selector.select([entry],tmp_path,runner,sleeper=delays.append)
    assert selected==[entry] and not skipped and not invalid
    assert len(calls)==3 and delays==[1,2]


def test_selection_does_not_retry_authorization_failure(tmp_path):
    entry,_,_=fixture(tmp_path);calls=[]
    def runner(argv,**kwargs):
        calls.append(argv);return subprocess.CompletedProcess(argv,1,'','forbidden')
    selected,skipped,invalid=selector.select([entry],tmp_path,runner,sleeper=lambda _:None)
    assert not selected and not skipped and invalid==[('demo','state-read-forbidden')]
    assert len(calls)==1


def test_empty_matrix_is_explicitly_skipped_and_execution_rechecks_state():
    root=Path(__file__).resolve().parents[1]
    text=(root/'.github/workflows/agent-runtime-reconcile.yml').read_text();workflow=yaml.safe_load(text)
    assert workflow['jobs']['reconcile']['if']=="needs.select.outputs.has-accepted == 'true'"
    assert 'SOPS_AGE_KEY' not in yaml.safe_dump(workflow['jobs']['select'])
    assert 'id-token' in workflow['jobs']['select']['permissions']
    acquire=next(step for step in workflow['jobs']['reconcile']['steps'] if step.get('name')=='Acquire exact OIDC identity and prove denials')
    assert acquire['env']['KUBE_API_CA_PEM']=='${{ secrets.KUBE_API_CA_PEM }}'
    assert '--certificate-authority=' in acquire['run'] and '--embed-certs=true' in acquire['run']
    assert any('accepted-bundle --configmap' in step.get('run','') for step in workflow['jobs']['reconcile']['steps'])
    assert workflow['jobs']['selection-status']['steps'][0]['run'].rstrip().endswith('exit 1')


def test_initialize_creates_private_fixed_config_without_output_or_overwrite(tmp_path,monkeypatch,capsys):
    path=tmp_path/'kubeconfig';monkeypatch.setenv('KUBECONFIG',str(path));monkeypatch.setenv('KUBE_API_CA_PEM','fixture-ca')
    monkeypatch.setattr(refresh_kubeconfig.Executor,'actions_kube_token',lambda self:'fixture-token')
    monkeypatch.setattr(refresh_kubeconfig, 'select', lambda *args: None)
    refresh_kubeconfig.initialize();value=yaml.safe_load(path.read_text())
    assert path.stat().st_mode&0o777==0o600
    assert value['clusters'][0]['cluster']['server']=='https://kube-api.service.re8ch.com'
    assert set(value['clusters'][0]['cluster'])=={'server','certificate-authority-data','tls-server-name'}
    assert value['clusters'][0]['cluster']['tls-server-name']=='kube-api.service.re8ch.com'
    assert base64.b64decode(value['clusters'][0]['cluster']['certificate-authority-data']).decode()=='fixture-ca'
    assert value['users'][0]['user']['token']=='fixture-token'
    assert capsys.readouterr()==('','')
    with pytest.raises(FileExistsError):refresh_kubeconfig.initialize()


def test_empty_selector_outputs_skip_flag(tmp_path,monkeypatch):
    import sys
    output=tmp_path/'output';summary=tmp_path/'summary'
    monkeypatch.setattr(selector,'replay_matrix',lambda:[])
    monkeypatch.setattr(selector,'scheduled_replay_matrix',lambda matrix:matrix)
    monkeypatch.setattr(sys,'argv',['selector','--github-output',str(output),'--summary',str(summary)])
    selector.main()
    assert 'matrix={"include":[]}\n' in output.read_text()
    assert 'has-accepted=false\n' in output.read_text()
    assert 'invalid=0\n' in output.read_text()


def test_default_selection_uses_scheduled_core_but_explicit_release_can_target_any(tmp_path,monkeypatch):
    core={'release-id':'agent-runtime-toolhive-operator','namespace':'toolhive-system','contract':'core.yaml'}
    generated={'release-id':'agent-runtime-domain-cube-trial','namespace':'cube-trial','contract':'generated.yaml'}
    monkeypatch.setattr(selector,'replay_matrix',lambda:[core,generated])
    monkeypatch.setattr(selector,'scheduled_replay_matrix',lambda matrix:[core])
    captured=[]
    monkeypatch.setattr(selector,'select',lambda matrix:(captured.append(matrix) or ([],[],[])))
    import sys
    output=tmp_path/'output';summary=tmp_path/'summary'
    monkeypatch.setattr(sys,'argv',['selector','--github-output',str(output),'--summary',str(summary)])
    selector.main()
    assert captured.pop()==[core]
    monkeypatch.setattr(sys,'argv',['selector','--release-id',generated['release-id'],'--github-output',str(output),'--summary',str(summary)])
    selector.main()
    assert captured.pop()==[generated]


def test_domain_outage_is_bounded_by_four_exact_reads(tmp_path):
    fixture(tmp_path)  # Each read now also requires an inspectable local contract.
    active=0;maximum=0;lock=threading.Lock()
    def runner(argv,**kwargs):
        nonlocal active,maximum
        with lock:active+=1;maximum=max(maximum,active)
        time.sleep(0.01)
        with lock:active-=1
        return subprocess.CompletedProcess(argv,0,'','')
    matrix=[{'release-id':f'demo-{i}','namespace':'demo','contract':'contract.yaml'} for i in range(8)]
    selected,skipped,invalid=selector.select(matrix,tmp_path,runner,sleeper=lambda _:None)
    assert maximum==4 and not selected and not invalid and len(skipped)==8


@pytest.mark.parametrize('failure', ['no', 'error', 'timeout', 'malformed'])
def test_named_patch_review_is_scoped_and_does_not_hide_other_releases(failure):
    entries = [{'release-id': name, 'namespace': 'test'} for name in ['first', 'second']]
    def runner(argv, **kwargs):
        assert argv[:4] == ['kubectl', 'auth', 'can-i', 'patch']
        assert argv[5:] == ['-n', 'test']
        if argv[4] == 'configmap/ssa-state-second':
            return subprocess.CompletedProcess(argv, 0, 'yes\n', '')
        assert argv[4] == 'configmap/ssa-state-first'
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(argv, 10)
        return subprocess.CompletedProcess(argv, int(failure != 'malformed'), failure, 'private')
    allowed, invalid = selector.check_state_patch(entries, runner)
    assert allowed == entries[1:]
    assert invalid == [('first', 'state-patch-denied' if failure == 'no' else 'state-patch-check-unavailable')]


def test_state_read_errors_are_redacted():
    assert selector.read_failure('private x509: private') == 'state-read-tls'
    assert selector.read_failure('Unauthorized private') == 'state-read-unauthenticated'
    assert selector.read_failure('private') == 'state-read-failed'
