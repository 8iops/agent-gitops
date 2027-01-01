from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
try:
    import owner_lease as owner
finally:
    sys.path.pop(0)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    env = dict(AGENT_TOWN_AGENT_REF="centurion-solaris", CENTURION_NATIVE="1",
               CENTURION_OWNER_EDITS="1", CODEX_HOME="/owner",
               CENTURION_MODEL_SOURCE="chatgpt-account",
               CENTURION_OWNER_RENEWAL="daily")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    clock = SimpleNamespace(now=1800000000)
    monkeypatch.setattr(owner, "time", SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now))
    monkeypatch.setattr(owner, "probe", Mock())
    bridge = SimpleNamespace(LOCK=threading.Lock(), chatgpt_account_ready=Mock(), inference_window=Mock())
    lease = owner.Lease(bridge)
    lease.home = tmp_path
    return lease, clock


@pytest.mark.parametrize("key,value", [
    ("AGENT_TOWN_AGENT_REF", "centurion-other"), ("CENTURION_NATIVE", "0"),
    ("CENTURION_OWNER_EDITS", "0"), ("CENTURION_MODEL_SOURCE", "litellm"),
    ("CODEX_HOME", "/elsewhere"), ("CENTURION_OWNER_RENEWAL", "invalid"),
])
def test_scope_and_bounds(setup, monkeypatch, key, value):
    lease, _ = setup
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        owner.Lease(lease.bridge)


def test_rolling_renewal_survives_years_and_restart(setup):
    lease, clock = setup
    for i in range(4):
        with pytest.raises(ValueError):
            lease.deadline()
        lease()
        lease()
        assert owner.probe.call_count == i + 1
        assert lease.deadline() == clock.now + owner.DAY
        clock.now += 365 * owner.DAY
    restarted = owner.Lease(lease.bridge)
    restarted.home = lease.home
    restarted()
    assert restarted.deadline() == clock.now + owner.DAY


@pytest.mark.parametrize("flag,text", [
    ("owner-revoked", ""), ("provider-stop.json", "{}"),
    ("subscription-pause.json", '{"until": 2999999999}'),
    ("subscription-pause.json", '{"until": "invalid"}'),
])
def test_stop_flags_before_and_after_renewal(setup, flag, text):
    lease, _ = setup
    marker = lease.home / flag
    marker.write_text(text)
    with pytest.raises(ValueError):
        lease()
    owner.probe.assert_not_called()
    marker.unlink()
    lease()
    marker.write_text(text)
    with pytest.raises(ValueError):
        lease()


def test_no_parallel_credentials_no_repeat_invalid_login(setup):
    lease, clock = setup
    with lease.bridge.LOCK, pytest.raises(ValueError):
        lease()
    owner.probe.assert_not_called()
    owner.probe.side_effect = ValueError()
    with pytest.raises(ValueError):
        lease()
    # One lost connection costs a minute. An invalid login is asked ever more rarely, down to hourly.
    for attempt, wait in enumerate((60, 120, 240, 480, 960, 1920, 3600, 3600), 1):
        clock.now += wait - 1
        with pytest.raises(ValueError):
            lease()
        assert owner.probe.call_count == attempt
        clock.now += 1
        with pytest.raises(ValueError):
            lease()
        assert owner.probe.call_count == attempt + 1
    assert not lease.bridge.LOCK.locked() and lease.valid_until == 0
    clock.now += 3600
    owner.probe.side_effect = None
    lease()
    assert lease.wait == owner.FIRST_WAIT
    lease.bridge.chatgpt_account_ready.side_effect = ValueError()
    with pytest.raises(ValueError):
        lease()


@pytest.mark.parametrize("kind,rates", [
    ("apiKey", {"primary": {"usedPercent": 5}}),
    ("chatgpt", {"primary": {"usedPercent": 100}}),
    ("chatgpt", {"primary": {"usedPercent": 1}, "secondary": {"usedPercent": 100}}),
    ("chatgpt", {"primary": {"usedPercent": 5}, "rateLimitReachedType": "quota"}),
    ("chatgpt", {"primary": None}),
])
def test_untrusted_or_exhausted_plan(kind, rates):
    channel = Mock()
    channel.request.side_effect = [{}, {"account": {"type": kind}}, {"rateLimits": rates}]
    with pytest.raises(ValueError):
        owner.account_available(channel)


def test_read_only_no_turn():
    channel = Mock()
    channel.request.side_effect = [{}, {"account": {"type": "chatgpt"}},
                                   {"rateLimits": {"primary": {"usedPercent": 1}}}]
    owner.account_available(channel)
    assert [c.args[1] for c in channel.request.call_args_list] == [
        "initialize", "account/read", "account/rateLimits/read"]


RATES = dict(primary=dict(usedPercent=2, windowDurationMins=10080, resetsAt=1799370721),
             secondary=None, rateLimitReachedType=None)


def usage_channel(rates, kind="chatgpt"):
    channel = Mock()
    channel.request.side_effect = [
        {}, {"account": {"type": kind, "email": "Neo@Example.com", "planType": "business"}},
        {"rateLimits": rates, "accountId": "w-1"}]
    return channel


def test_usage_hides_the_account():
    usage = owner.account_usage(usage_channel(RATES))
    # The same account as in cli/8i/src/node_usage.rs.
    assert usage["pool"] == "354ac558abe2abed"
    assert usage["windows"] == [dict(minutes=10080, usedPercent=2, resetsAt=1799370721)]
    assert "example" not in str(usage).lower() and "w-1" not in str(usage)
    full = owner.account_usage(usage_channel(dict(RATES, rateLimitReachedType="primary")))
    assert full["reached"] is True
    for channel in (usage_channel(RATES, "apiKey"), usage_channel(dict(RATES, primary=None))):
        with pytest.raises(ValueError):
            owner.account_usage(channel)


def test_usage_is_cached_and_never_runs_beside_a_turn(setup):
    lease, clock = setup
    owner.probe.return_value = dict(readAt=1)
    with lease.bridge.LOCK:
        assert lease.usage() is None
    owner.probe.assert_not_called()
    # A subscription pause is when the reading matters most.
    (lease.home / "subscription-pause.json").write_text('{"until": 2999999999}')
    assert lease.usage() == lease.usage() == dict(readAt=1)
    owner.probe.assert_called_once_with(owner.account_usage)
    clock.now += owner.USAGE_AGE
    owner.probe.side_effect = ValueError()
    assert lease.usage() == dict(readAt=1) and not lease.bridge.LOCK.locked()
    assert lease.usage() and owner.probe.call_count == 2
    clock.now += owner.USAGE_AGE
    (lease.home / "owner-revoked").touch()
    lease.usage()
    assert owner.probe.call_count == 2
