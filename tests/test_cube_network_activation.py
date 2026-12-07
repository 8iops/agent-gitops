import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('network_activate', ROOT/'operations/cube-recovery/network-activation/activate.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
BASE = {'podUID':'pod-one','ownerUID':'owner-one','cubeletID':'containerd://old-cubelet','cubeletRestarts':0,'cubeletImage':'fixed-cubelet','networkContainerID':'containerd://old-network'}


def pod():
    return {'metadata':{'name':module.POD,'namespace':module.NAMESPACE,'uid':BASE['podUID'],'resourceVersion':'10',
        'ownerReferences':[{'controller':True,'kind':'DaemonSet','name':'cube-recovery-node','uid':BASE['ownerUID']}]},
        'spec':{'containers':[{'name':'cubelet','image':BASE['cubeletImage']},{'name':'network-agent','image':module.OLD}]},
        'status':{'containerStatuses':[{'name':'cubelet','containerID':BASE['cubeletID'],'restartCount':0,'ready':True},
            {'name':'network-agent','containerID':BASE['networkContainerID'],'ready':True,'imageID':module.OLD,'state':{'running':{}}}]}}

BASE['podSpecSHA256']=module.hashlib.sha256(module.canonical(pod()['spec']).encode()).hexdigest()


class Fake:
    def __init__(self, lost=False):
        self.pod=pod();self.lost=lost;self.patches=[]
        self.state={'metadata':{'resourceVersion':'1'},'data':{'phase':'pending','baseline':json.dumps(BASE)}}
    def call(self,kind,name,patch=None,dry=False):
        if kind=='configmaps':
            if patch:
                assert patch[0]['value']==self.state['metadata']['resourceVersion']
                assert patch[1]['value']==self.state['data']
                self.state['data']=copy.deepcopy(patch[2]['value'])
                self.state['metadata']['resourceVersion']=str(int(self.state['metadata']['resourceVersion'])+1)
            return copy.deepcopy(self.state)
        if patch:
            result=copy.deepcopy(self.pod);result['spec']['containers'][1]['image']=module.NEW
            if dry:return result
            result['status']['containerStatuses'][1].update(imageID=module.NEW,containerID='containerd://new-network')
            self.patches.append(copy.deepcopy(patch));self.pod=result
            if self.lost:raise TimeoutError('response lost')
        return copy.deepcopy(self.pod)


def test_once_apply_and_completed_replay_never_patches_again():
    api=Fake();module.run(api)
    assert api.state['data']['phase']=='completed' and len(api.patches)==1
    assert api.patches[0][-1]=={'op':'replace','path':'/spec/containers/1/image','value':module.NEW}
    module.run(api);assert len(api.patches)==1


def test_unknown_committed_response_only_inspects_and_recovers():
    api=Fake(lost=True)
    module.run(api)
    assert len(api.patches)==1 and api.state['data']['phase']=='completed'


def test_unknown_uncommitted_response_never_redispatches(monkeypatch):
    ticks=iter([0,101]);monkeypatch.setattr(module.time,'monotonic',lambda:next(ticks))
    api=Fake();api.state['data'].update(phase='applying',targetImage=module.NEW)
    expected=copy.deepcopy(api.pod['spec']);expected['containers'][1]['image']=module.NEW
    api.state['data']['specSHA256']=module.hashlib.sha256(module.canonical(expected).encode()).hexdigest()
    with pytest.raises(AssertionError,match='never redispatch'):module.run(api)
    assert not api.patches


def test_terminating_pod_is_denied_and_optimized_python_fails_before_credentials():
    import subprocess,sys
    api=Fake();api.pod['metadata']['deletionTimestamp']='2026-12-07T00:00:00Z'
    with pytest.raises(AssertionError,match='terminating'):module.run(api)
    assert not api.patches
    result=subprocess.run([sys.executable,'-O',str(ROOT/'operations/cube-recovery/network-activation/activate.py')],capture_output=True,text=True)
    assert result.returncode!=0 and 'optimized Python is forbidden' in result.stderr


@pytest.mark.parametrize('changed',[{}, {'containerID':'containerd://replacement','imageID':'wrong-image'}])
def test_stale_ready_or_wrong_image_never_completes(changed,monkeypatch):
    api=Fake();api.pod['spec']['containers'][1]['image']=module.NEW
    api.pod['status']['containerStatuses'][1].update(changed)
    api.state['data'].update(phase='applying',targetImage=module.NEW,specSHA256=module.hashlib.sha256(module.canonical(api.pod['spec']).encode()).hexdigest())
    ticks=iter([0,101]);monkeypatch.setattr(module.time,'monotonic',lambda:next(ticks))
    with pytest.raises(AssertionError,match='health'):module.run(api)
    assert not api.patches and api.state['data']['phase']=='applying'


@pytest.mark.parametrize('mutation',[lambda p:p['metadata'].update(uid='other'),lambda p:p['metadata']['ownerReferences'][0].update(uid='other'),lambda p:p['status']['containerStatuses'][0].update(restartCount=1),lambda p:p['status']['containerStatuses'][0].update(containerID='new'),lambda p:p['spec']['containers'][1].update(image='arbitrary'),lambda p:p['spec'].update(hostNetwork=True)])
def test_identity_or_unreviewed_image_change_is_hard_denied(mutation):
    api=Fake();mutation(api.pod)
    with pytest.raises(AssertionError):module.run(api)
    assert not api.patches and api.state['data']['phase']=='pending'


def test_dryrun_mutation_outside_target_is_rejected():
    api=Fake();original=api.call
    def call(*args,**kwargs):
        result=original(*args,**kwargs)
        if kwargs.get('dry'):result['spec']['hostNetwork']=False
        return result
    api.call=call
    with pytest.raises(AssertionError,match='outside'):module.run(api)
    assert not api.patches


def test_exact_release_only_contains_code_and_one_nonretrying_job():
    import yaml
    documents=list(yaml.safe_load_all((ROOT/'releases/agent-runtime-exact-cube-network-activation/resources.yaml').read_text()))
    assert [x['kind'] for x in documents]==['ConfigMap','Job']
    assert documents[0]['data']['activate.py']==(ROOT/'operations/cube-recovery/network-activation/activate.py').read_text()
    job=documents[1]['spec'];assert job['backoffLimit']==0 and job['activeDeadlineSeconds']==180
    spec=job['template']['spec'];assert spec['serviceAccountName']=='cube-network-agent-activation' and spec['restartPolicy']=='Never'
    assert not spec.get('hostNetwork') and not any('hostPath' in x for x in spec['volumes'])
    container=spec['containers'][0]
    assert container['securityContext']=={'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']}}
    assert container['command']==['python3','-B','/activation/activate.py'] and '@sha256:' in container['image']
