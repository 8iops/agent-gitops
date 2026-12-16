import importlib.util
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('event_pump', ROOT/'runtime/agent-town/event_pump.py')
pump = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pump)

def task(**changes):
    value = {'taskRef':'pilot:storage:78', 'sourceRepo':'strata-silica/storage-gitops', 'sourceUrl':'https://github.com/strata-silica/storage-gitops/issues/78#issuecomment-7468982378', 'sourceUpdatedAt':'2026-12-07T00:00:00Z', 'title':'Review current evaluator', 'summary':'Queued summary', 'labels':['scope:source-review'], 'state':'open', 'claimRevision':0}
    return {**value, **changes}

def test_comment_context_is_exact_and_cannot_borrow_another_issue(monkeypatch):
    value = task()
    def github(path):
        if '/commits/' in path:
            return {'sha':'a'*40}
        return {'issue_url':'https://api.github.com/repos/strata-silica/storage-gitops/issues/78', 'html_url':value['sourceUrl'], 'body':'Exact comment body; not the issue body'}
    monkeypatch.setattr(pump, 'public_github', github)
    monkeypatch.setattr(pump, 'source_revision', lambda owner: 'a'*40)
    envelope = pump.source_envelope(value)
    assert 'Exact comment body; not the issue body' in envelope['task_context']
    assert envelope['source_revision'] == 'a'*40
    monkeypatch.setattr(pump, 'public_github', lambda path: {'issue_url':'https://api.github.com/repos/strata-silica/storage-gitops/issues/79','html_url':value['sourceUrl']})
    with pytest.raises(ValueError):
        pump.source_envelope(value)

def test_source_assessment_cannot_complete_runtime_incident():
    receipt = {'status':'completed','task_result':'NO_ACTION'}
    assert pump.result_action(task(), receipt) == 'complete'
    assert pump.result_action(task(labels=[]), receipt) == 'block'
    assert pump.result_action(task(), {'status':'completed','task_result':'UNKNOWN'}) == 'block'

def test_foreign_lease_never_invokes_model(tmp_path, monkeypatch):
    monkeypatch.setattr(pump,'CHANNEL','pilot')
    monkeypatch.setattr(pump,'STATE',tmp_path)
    claimed = task(state='in_progress',claimedBy='centurion-pulsar',claimExpiresAt='2099-01-01T00:00:00Z')
    calls=[]
    monkeypatch.setattr(pump,'rpc',lambda name,payload: calls.append(name) or ([claimed] if name=='agent_bulletin_for_agent' else {}))
    monkeypatch.setattr(pump,'execute',lambda envelope: pytest.fail('foreign lease reached model'))
    assert pump.cycle() is False
    assert 'claim_agent_channel_task' not in calls

def test_result_cas_failure_retains_accepted_event_for_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(pump,'CHANNEL','pilot')
    monkeypatch.setattr(pump,'STATE',tmp_path)
    original=task()
    calls=[]
    def rpc(name,payload):
        calls.append((name,payload))
        if name=='agent_bulletin_for_agent': return [dict(original)]
        if name=='claim_agent_channel_task': return {'state':'claimed','claimedBy':pump.AGENT,'claimRevision':1}
        if name=='transition_agent_channel_task':
            assert payload['p_expected_revision'] in (1,2)
            if payload['p_action']=='start':return {'state':'in_progress','claimRevision':2}
            raise RuntimeError('revision changed: another holder won')
        return {}
    monkeypatch.setattr(pump,'rpc',rpc)
    envelope={'event_id':pump.event_id(pump.AGENT,original['taskRef'],original['sourceUpdatedAt']),'task_ref':original['taskRef'],'source_revision':'a'*40}
    monkeypatch.setattr(pump,'source_envelope',lambda task: dict(envelope))
    monkeypatch.setattr(pump,'execute',lambda event: {'event_id':event['event_id'],'source_revision':event['source_revision'],'status':'completed','task_result':'NO_ACTION','thread_id':'official-thread','report_sha256':'b'*64})
    with pytest.raises(RuntimeError):pump.cycle()
    import json
    checkpoint=json.loads(next(tmp_path.glob('*.json')).read_text())
    assert checkpoint['envelope']==envelope and checkpoint['receipt']['thread_id']=='official-thread'
    assert not checkpoint.get('result_applied')
    assert not any(name in {'register_agent_child_run','claim_agent_child_dispatch'} for name,_ in calls)


def test_duplicate_worker_requires_exclusive_state_ownership(tmp_path, monkeypatch):
    monkeypatch.setattr(pump,'STATE',tmp_path)
    first=pump.worker_lock()
    try:
        with pytest.raises(BlockingIOError):pump.worker_lock()
    finally:
        first.close()
    recovered=pump.worker_lock()
    recovered.close()


def test_issue_intake_uses_persisted_event_without_anonymous_rest_dependency(monkeypatch):
    monkeypatch.setattr(pump, 'public_github', lambda path: pytest.fail('Issue REST is unnecessary'))
    monkeypatch.setattr(pump, 'source_revision', lambda owner: 'a'*40)
    envelope=pump.source_envelope(task(sourceUrl='https://github.com/strata-silica/storage-gitops/issues/78'))
    assert 'Queued summary' in envelope['task_context']
    assert 'do not claim full Issue text' in envelope['task_context']


def test_queue_health_requires_recent_success_for_this_agent_and_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(pump,'STATE',tmp_path)
    monkeypatch.setattr(pump,'CHANNEL','pilot')
    monkeypatch.setattr(pump.time,'time',lambda:1000)
    assert not pump.healthy()
    pump.atomic(tmp_path/'queue-ready.json',{'observed_at':999,'agent':pump.AGENT,'channel':'pilot'})
    assert pump.healthy()
    monkeypatch.setattr(pump.time,'time',lambda:1200)
    assert not pump.healthy()

def test_managed_pump_skips_hosted_checkpoint_and_claims_only_cube(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'managed-cube')
    monkeypatch.setattr(pump, 'CHANNEL', 'pilot')
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'TASK', '')
    monkeypatch.setattr(pump, 'managed_credentials', lambda: None)
    hosted = task(state='claimed', claimedBy=pump.AGENT)
    old = tmp_path / (pump.event_id(pump.AGENT, hosted['taskRef'], hosted['sourceUpdatedAt']) + '.json')
    old.write_text('must not read or overwrite')
    cube = task(taskRef='pilot:cube:1', labels=['scope:source-review', 'executor:managed-cube'])
    mixed = [hosted, task(labels=None), task(labels='executor:managed-cube'),
             task(labels=['executor:managed-cube', 'executor:arc']), cube]
    claims = []

    def rpc(name, payload):
        if name == 'agent_bulletin_for_agent':
            return mixed
        if name == 'claim_agent_channel_task':
            claims.append(payload['p_task_ref'])
            return {'claimedBy': 'another-worker'}
        pytest.fail('unexpected transition')

    monkeypatch.setattr(pump, 'rpc', rpc)
    with pytest.raises(ValueError, match='lease is not owned'):
        pump.cycle()
    assert claims == [cube['taskRef']]
    assert old.read_text() == 'must not read or overwrite'


def test_short_managed_lease_renews_before_manifest(monkeypatch):
    calls = []

    def rpc(name, payload):
        assert name == 'transition_agent_channel_task'
        calls.append((payload['p_action'], payload['p_expected_revision']))
        return {'claimRevision': 12}

    monkeypatch.setattr(pump, 'rpc', rpc)
    now = pump.dt.datetime.now(pump.dt.timezone.utc)
    short = task(claimRevision=11, claimExpiresAt=(now + pump.dt.timedelta(seconds=30)).isoformat())
    pump.prepare_admission(short, {'native_submit_started': True})
    pump.prepare_admission(task(claimExpiresAt='2099-01-01T00:00:00Z'), {})
    assert not calls
    pump.prepare_admission(short, {})
    assert calls == [('renew', 11)]
    assert short['claimRevision'] == 12


def test_renewal_denial_stops_first_submission(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'managed-cube')
    monkeypatch.setattr(pump, 'CHANNEL', 'pilot')
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'TASK', '')
    monkeypatch.setattr(pump, 'managed_credentials', lambda: None)
    monkeypatch.setattr(pump, 'source_envelope', lambda _: {})
    monkeypatch.setattr(pump, 'execute_managed', lambda *_: pytest.fail('unexpected submit'))
    expires = pump.dt.datetime.now(pump.dt.timezone.utc) + pump.dt.timedelta(seconds=90)
    current = task(state='in_progress', claimedBy=pump.AGENT, claimRevision=5,
                   claimExpiresAt=expires.isoformat(), labels=['executor:managed-cube'])

    def rpc(name, payload):
        if name == 'agent_bulletin_for_agent':
            return [current]
        if name == 'record_agent_heartbeat':
            return {}
        assert payload['p_action'] == 'renew'
        raise ValueError('revision changed')

    monkeypatch.setattr(pump, 'rpc', rpc)
    with pytest.raises(ValueError, match='revision changed'):
        pump.cycle()


@pytest.mark.parametrize('agent', ['town-test-courier', 'town-test-host', 'town-test-scout'])
def test_guest_claim_isolated_by_channel_and_source(agent, tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'managed-cube')
    monkeypatch.setattr(pump, 'AGENT', agent)
    monkeypatch.setattr(pump, 'CHANNEL', agent)
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'TASK', '')
    monkeypatch.setattr(pump, 'managed_credentials', lambda: None)
    url = 'https://github.com/8iops/agent-gitops/issues/999'
    valid = task(channelRef=agent, sourceRepo='8iops/agent-gitops', sourceUrl=url+'#issuecomment-123',
                 taskRef=agent+':999', labels=['executor:managed-cube'])
    assert pump.guest_source(dict(valid, sourceUrl=url))
    claims = []

    def rpc(name, payload):
        assert payload['p_agent_ref'] == agent
        if name == 'agent_bulletin_for_agent':
            assert payload['p_channel_ref'] == agent
            return [dict(valid, taskRef='foreign', channelRef='production'),
                    dict(valid, taskRef='other', sourceRepo='example/other'),
                    dict(valid, taskRef='wrong-issue', sourceUrl=url+'0'),
                    dict(valid, taskRef='hosted', labels=['executor:arc']), valid]
        assert name == 'claim_agent_channel_task'
        claims.append(payload['p_task_ref'])
        return {'claimedBy': 'another-worker'}

    monkeypatch.setattr(pump, 'rpc', rpc)
    with pytest.raises(ValueError, match='lease is not owned'):
        pump.cycle()
    assert claims == [valid['taskRef']]
    monkeypatch.setattr(pump, 'rpc', lambda name, _: [valid] if name == 'agent_bulletin_for_agent'
                        else {'claimedBy': agent, 'sourceUrl': url+'0'})
    with pytest.raises(ValueError, match='source changed'):
        pump.cycle()


@pytest.mark.parametrize('agent,channel,transport', [
    ('town-test-host', 'town-test-host', 'local-pod'),
    ('town-test-host', 'town-test-scout', 'managed-cube'),
    ('town-test-host', 'production', 'managed-cube'),
    ('centurion-aurora', 'town-test-host', 'managed-cube'),
    ('town-test-other', 'town-test-other', 'managed-cube'),
])
def test_reject_misrouted_pump_before_credentials(agent, channel, transport, monkeypatch):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', transport)
    monkeypatch.setattr(pump, 'AGENT', agent)
    monkeypatch.setattr(pump, 'CHANNEL', channel)
    monkeypatch.setattr(pump, 'managed_credentials', lambda: pytest.fail('credential access'))
    monkeypatch.setattr(pump, 'rpc', lambda *_: pytest.fail('queue access'))
    with pytest.raises(ValueError):
        pump.cycle()
