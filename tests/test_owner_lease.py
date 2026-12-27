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
               AGENT_TOWN_COLLEAGUE_EXPIRES_AT="2027-01-26T19:11:33Z",
               CENTURION_OWNER_RENEW_UNTIL="2027-03-27T19:11:33Z")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    clock = SimpleNamespace(now=owner.timestamp(env["AGENT_TOWN_COLLEAGUE_EXPIRES_AT"]))
    monkeypatch.setattr(owner, "time", SimpleNamespace(time=lambda: clock.now, monotonic=lambda: clock.now))
    monkeypatch.setattr(owner, "probe", Mock())
    bridge = SimpleNamespace(LOCK=threading.Lock(), chatgpt_account_ready=Mock(), inference_window=Mock())
    lease = owner.Lease(bridge)
    lease.home = tmp_path
    return lease, clock


@pytest.mark.parametrize("key,value", [
    ("AGENT_TOWN_AGENT_REF", "centurion-other"), ("CENTURION_NATIVE", "0"),
    ("CENTURION_OWNER_EDITS", "0"), ("CENTURION_MODEL_SOURCE", "litellm"),
    ("CODEX_HOME", "/elsewhere"), ("CENTURION_OWNER_RENEW_UNTIL", "2027-03-28T19:11:33Z"),
    ("CENTURION_OWNER_RENEW_UNTIL", "2027-03-10T19:11:33"),
    ("CENTURION_OWNER_RENEW_UNTIL", "2027-01-26T19:11:33Z"),
    ("AGENT_TOWN_COLLEAGUE_EXPIRES_AT", ""),
])
def test_scope_and_bounds(setup, monkeypatch, key, value):
    lease, _ = setup
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        owner.Lease(lease.bridge)


def test_only_expiring_edits_renew_once_per_day_and_never_past_ceiling(setup):
    lease, clock = setup
    clock.now = lease.cutoff - 3600
    lease()
    lease.bridge.inference_window.assert_called_once_with(lease.home)
    owner.probe.assert_not_called()
    clock.now = lease.cutoff + 2
    lease()
    lease()
    owner.probe.assert_called_once()
    assert lease.valid_until == clock.now + owner.DAY
    clock.now = lease.ceiling - 500
    lease()
    assert lease.valid_until == lease.ceiling and owner.probe.call_count == 2
    clock.now = lease.ceiling
    with pytest.raises(ValueError):
        lease()
    with pytest.raises(ValueError):
        owner.Lease(lease.bridge)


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
    clock.now += 3599
    with pytest.raises(ValueError):
        lease()
    owner.probe.assert_called_once()
    assert not lease.bridge.LOCK.locked() and lease.valid_until == lease.cutoff
    clock.now += 2
    owner.probe.side_effect = None
    lease()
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
