from copy import deepcopy

import pytest
from recovery_preview import NEW, OLD, inspect, locked, plan, rollback


def node():
    containers = [dict(name='cubelet', image=locked('cubelet')), dict(name='network-agent', image=OLD)]
    states = [dict(name=c['name'], imageID=c['image'].replace(':v0.6.0@', '@'), ready=True,
                   state={'running': {}}, restartCount=0, containerID=c['name']) for c in containers]
    return dict(apiVersion='v1', kind='Pod', spec=dict(containers=containers),
                metadata=dict(name='cube-recovery-node-abcde', namespace='cube-trial',
                              uid='pod', resourceVersion='1', ownerReferences=[
                                  dict(controller=True, uid='owner', kind='DaemonSet', name='cube-recovery-node')]),
                status=dict(phase='Running', containerStatuses=states))


def upgraded():
    pod = node()
    original = deepcopy(pod)
    preview = plan(pod, inspect(pod, OLD))
    assert original == pod
    pod['metadata']['resourceVersion'] = '2'
    pod['spec']['containers'][1]['image'] = NEW
    pod['status']['containerStatuses'][1].update(imageID=NEW, containerID='new', restartCount=1)
    drain = dict(snapshot=inspect(pod, NEW), refreshFenced=True, quietSeconds=120, complete=True,
                 activeL7Entries=[], taps=['tap1','tap2'], inspectedTaps=['tap2','tap1'])
    return pod, preview, drain


def test_preview_only_exact_roundtrip():
    pod, preview, drain = upgraded()
    result = rollback(pod, preview, lambda: drain)
    assert result['afterSpec'] == preview['before']['spec']
    assert result['previewOnly'] and result['image'] == OLD
    assert pod['spec']['containers'][1]['image'] == NEW


@pytest.mark.parametrize('change', [
    lambda p: p['metadata'].update(uid='new'),
    lambda p: p['metadata'].update(resourceVersion='other'),
    lambda p: p['metadata'].update(deletionTimestamp='now'),
    lambda p: p['metadata']['ownerReferences'][0].update(uid='new'),
    lambda p: p['status']['containerStatuses'][0].update(restartCount=1),
    lambda p: p['status']['containerStatuses'][1].update(ready=False),
    lambda p: p['status']['containerStatuses'][1].update(imageID='different'),
    lambda p: p['spec'].update(ephemeralContainers=[dict(name='other')]),
    lambda p: p['spec'].update(hostNetwork=True),
    lambda p: p['spec']['containers'][1].update(command=['other']),
])
def test_reject_drift(change):
    pod = node()
    baseline = inspect(pod, OLD)
    change(pod)
    with pytest.raises(ValueError):
        plan(pod, baseline)
    pod, preview, drain = upgraded()
    change(pod)
    with pytest.raises(ValueError):
        rollback(pod, preview, lambda: drain)


@pytest.mark.parametrize('bad', [dict(snapshot={}), dict(refreshFenced=False), dict(quietSeconds=119),
                                 dict(activeL7Entries=['active']), dict(complete=False),
                                 dict(inspectedTaps=['tap1']), dict(taps=[], inspectedTaps=[])])
def test_no_rollback_without_complete_drain(bad):
    pod, preview, drain = upgraded()
    with pytest.raises(ValueError):
        rollback(pod, preview, lambda: dict(drain, **bad))
