import datetime as dt
from pathlib import Path
import sys
import urllib.error
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
import event_pump as pump
import model_relay as relay


def test_rest_survives_restart_without_consuming_other_channels(monkeypatch, tmp_path):
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'CHANNEL', 'example')
    monkeypatch.setattr(pump.time, 'time', lambda: 100)
    for seconds in [None, 0, -1, 86401, True, '11']:
        pump.schedule_rest({'rest_seconds': seconds})
        assert not pump.resting()
    pump.schedule_rest({'rest_seconds': 60})
    assert pump.resting()
    monkeypatch.setattr(pump, 'CHANNEL', 'other')
    assert not pump.resting()
    monkeypatch.setattr(pump, 'CHANNEL', 'example')
    monkeypatch.setattr(pump.time, 'time', lambda: 160)
    assert not pump.resting()
    assert not list(tmp_path.iterdir())


def test_gateway_throttle_blocks_replay_and_readmits_after_delay(monkeypatch):
    monkeypatch.setenv('RE8CH_MODEL_ENDPOINT_FILE', '/unused')
    expiry = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    monkeypatch.setattr(relay, 'credential', lambda: ('fixture', expiry, 'fixture'))
    monkeypatch.setattr(relay, 'lease', lambda *_: ('fixture', expiry))
    gateway = relay.Relay()
    gateway.transport = Mock()
    gateway.transport.open.side_effect = urllib.error.HTTPError(
        relay.UPSTREAM, 429, 'busy', {'Retry-After': '12'}, None)
    for now, calls, delay in [(100, 1, '12'), (110, 1, '2'), (112, 2, '12')]:
        monkeypatch.setattr(relay.time, 'monotonic', lambda: now)
        with pytest.raises(urllib.error.HTTPError) as caught:
            gateway.request(b'{"model":"gpt-6.1-sol"}')
        assert caught.value.code == 429
        assert caught.value.headers['Retry-After'] == delay
        assert gateway.transport.open.call_count == calls
    assert relay.retry_seconds('malformed', 8) == 8
    assert relay.retry_seconds('0', 8) == 1


def test_idle_discovery_never_self_admits(monkeypatch, tmp_path):
    import json
    owner = sorted(pump.OWNERS)[0]
    monkeypatch.setenv('AGENT_TOWN_IDLE_SOURCE', owner)
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'CHANNEL', 'example')
    monkeypatch.setattr(pump, 'TASK', '')
    monkeypatch.setattr(pump, 'AGENT', sorted(pump.CANONICAL_AGENTS)[0])
    lookup = Mock(side_effect=['a'*40, 'a'*40, 'b'*40])
    monkeypatch.setattr(pump, 'source_revision', lookup)
    monkeypatch.setattr(pump, 'rpc', Mock(side_effect=AssertionError))
    monkeypatch.setattr(pump, 'execute', Mock(side_effect=AssertionError))
    for now, count, observed in [(1, 1, 1), (2, 1, 1), (3601, 2, 1), (7201, 3, 7201)]:
        monkeypatch.setattr(pump.time, 'time', lambda: now)
        pump.explore_idle()
        state = json.loads(next(tmp_path.glob('*.discovery')).read_text())
        assert lookup.call_count == count
        assert state['observed_at'] == observed
        assert state['status'] == 'awaiting-admission'
    monkeypatch.setenv('AGENT_TOWN_IDLE_SOURCE', 'other/repo')
    with pytest.raises(ValueError):
        pump.explore_idle()
    monkeypatch.setattr(pump, 'TASK', 'restricted')
    pump.explore_idle()
    assert lookup.call_count == 3


@pytest.mark.parametrize('agent', ['centurion-aurora', 'town-test-courier'])
def test_managed_queue_health_is_not_guest_presence(monkeypatch, tmp_path, agent):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'managed-cube')
    monkeypatch.setattr(pump, 'AGENT', agent)
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    rpc = Mock()
    monkeypatch.setattr(pump, 'rpc', rpc)
    task = {'taskRef': 'sample', 'sourceUrl': 'https://example.org'}
    for pending, degraded in [(None, False), (task, False), (task, True)]:
        (tmp_path / 'queue-ready.json').unlink(missing_ok=True)
        pump.heartbeat(pending, degraded)
        assert pump.healthy()
    rpc.assert_not_called()


def test_ownership_never_implies_progress(monkeypatch, tmp_path):
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'local-pod')
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    rpc = Mock()
    monkeypatch.setattr(pump, 'rpc', rpc)
    task = {'taskRef': 'sample', 'sourceUrl': 'https://example.org'}
    pump.heartbeat(task)
    pump.heartbeat(task)
    pump.heartbeat()
    payloads = [call.args[1] for call in rpc.call_args_list]
    assert [p['p_reported_state'] for p in payloads] == ['waiting', 'waiting', 'idle']
    assert all(p['p_activity_category'] == 'none' and p['p_sandbox_state'] == 'unknown'
               for p in payloads)


def test_rest_skips_new_work_but_inspects_uncertain_submit(monkeypatch, tmp_path):
    monkeypatch.setattr(pump, 'STATE', tmp_path)
    monkeypatch.setattr(pump, 'CHANNEL', 'example')
    monkeypatch.setattr(pump, 'TASK', '')
    monkeypatch.setattr(pump, 'AGENT', sorted(pump.CANONICAL_AGENTS)[0])
    monkeypatch.setenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'managed-cube')
    monkeypatch.setattr(pump, 'managed_credentials', lambda: None)
    monkeypatch.setattr(pump, 'explore_idle', Mock(side_effect=AssertionError))
    pump.schedule_rest({'rest_seconds': 200})
    old = dict(taskRef='old', sourceUpdatedAt='stamp', sourceRepo='example/project',
               sourceUrl='https://github.com/example/project/issues/1',
               state='in_progress', labels=['executor:managed-cube'], claimedBy=pump.AGENT,
               claimRevision=1, claimExpiresAt=(dt.datetime.now(dt.timezone.utc) +
                                              dt.timedelta(minutes=10)).isoformat())
    new = dict(old, taskRef='new', state='open')
    def rpc(name, payload):
        if name == 'agent_bulletin_for_agent':
            return [new, old]
        pytest.fail(f'unexpected managed RPC: {name}')
    monkeypatch.setattr(pump, 'rpc', rpc)
    assert not pump.cycle()
    event = pump.event_id(pump.AGENT, 'old', 'stamp')
    pump.atomic(tmp_path / (event + '.json'), {
        'native_submit_started': True, 'envelope': {'event_id': event}})
    monkeypatch.setattr(pump.time, 'sleep', lambda _: None)
    def inspect(action, task, envelope):
        assert action == 'status' and task == old
        raise ValueError('status only')
    monkeypatch.setattr(pump, 'native_event', inspect)
    with pytest.raises(ValueError, match='status only'):
        pump.cycle()
    assert pump.resting()
