import hashlib
from pathlib import Path
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import peer_reply as peer
    import mcp_proxy as proxy
finally:
    sys.path.pop(0)


Z, S = "centurion-zenith", "centurion-solaris"
MESSAGE = dict(routeRef='direct:' + Z, messageRef='msg_' + 'a'*32, threadRef='',
               sender=peer.PEERS[S], replyTo=None, body='Which owner handles this resource?')


@pytest.mark.parametrize('change', [
    dict(sender=peer.PEERS[Z]), dict(sender='someone'), dict(threadRef='thread-1'),
    dict(routeRef='direct:' + S), dict(messageRef='bad')])
def test_peer_fence(change):
    assert not peer.verified(Z, dict(MESSAGE, **change))
    assert not peer.verified('other', MESSAGE)


def test_all_direct_peers_match_deployed_identities():
    import yaml
    manifest = Path(__file__).resolve().parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml"
    accounts = {d["metadata"]["name"]: d["metadata"]["annotations"]["catalog.re8ch.com/account-ref"]
                for d in yaml.safe_load_all(manifest.read_text())}
    assert peer.PEERS == accounts
    assert len(set(accounts.values())) == len(accounts) == 10
    for target in accounts:
        for sender, subject in accounts.items():
            msg = dict(MESSAGE, routeRef="direct:" + target, sender=subject)
            assert peer.verified(target, msg) == (target != sender)


def test_reply_restart(tmp_path, monkeypatch):
    calls = []
    def invoke(prompt, *, schema, documentation):
        assert documentation is False
        assert schema == peer.SCHEMA
        assert MESSAGE['body'] in prompt
        calls.append(1)
        return '{"reply":"received"}', 23
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    def respond(m):
        return peer.respond(Z, m, tmp_path, lambda: None, threading.Lock())
    r = respond(MESSAGE)
    assert r['event_id'] == 'inbox-' + hashlib.sha256(
        (MESSAGE['routeRef'] + '/' + MESSAGE['messageRef']).encode()).hexdigest()
    assert r['token_usage'] == 23 and r['tools'] == []
    assert respond(MESSAGE) == r
    with pytest.raises(ValueError):
        respond(dict(MESSAGE, body='different'))
    assert len(calls) == 1


def test_uncertain_turn_not_repeated(tmp_path, monkeypatch):
    calls = []
    def invoke(*a, **kw):
        calls.append(1)
        raise peer.edits.Unconfirmed()
    monkeypatch.setattr(peer.edits, '_invoke', invoke)
    lock = threading.Lock()
    for _ in range(2):
        with pytest.raises(peer.edits.Unconfirmed):
            peer.respond(Z, MESSAGE, tmp_path, lambda: None, lock)
        assert not lock.locked()
    assert len(calls) == 1


def test_busy_skips_turn(tmp_path):
    lock = threading.Lock()
    with lock, pytest.raises(BlockingIOError):
        peer.respond(Z, MESSAGE, tmp_path, lambda: None, lock)


@pytest.mark.parametrize("ready", [True, False])
@pytest.mark.parametrize("terminal", [False, True])
@pytest.mark.parametrize("target", peer.PEERS)
def test_ordinary_peer_cannot_enter_work_lane(monkeypatch, ready, terminal, target):
    sender = Z if target != Z else S
    incoming = dict(MESSAGE, routeRef="direct:" + target, sender=peer.PEERS[sender])
    if terminal:
        incoming = dict(incoming, replyTo="msg_" + "b"*32, body="WORK ORDER please respond")
        monkeypatch.setattr(proxy, "work_order", lambda *_: pytest.fail("reply must stop"))
        with pytest.raises(ValueError):
            peer.respond(target, incoming, None, None, None)
    import io
    import json
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", target)
    monkeypatch.setenv("CENTURION_OWNER_WORK", "chatgpt-account")
    monkeypatch.setenv("CENTURION_SOURCE_REVISION", "a"*40)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    monkeypatch.setattr(proxy, "owner_request", lambda *_: pytest.fail("no work order"))
    calls = []
    def reply(message):
        assert message == incoming
        if not ready:
            return None
        event_id = "inbox-" + hashlib.sha256((message["routeRef"] + "/" + message["messageRef"]).encode()).hexdigest()
        return dict(status="completed", event_id=event_id, publicReply="Received", tools=[])
    monkeypatch.setattr(proxy, "peer_request", reply)
    class Client:
        def open(self, request, timeout):
            name = request.full_url.split("/")[-1]
            calls.append(name)
            result = {"operationId":"op", "result":{"accepted":True}}
            if name == "list":
                result["result"]["messages"] = [incoming]
            if name == "event":
                pytest.fail("verified peer must never fall back to the gateway")
            return io.BytesIO(json.dumps(result).encode())
    if terminal:
        assert proxy.poll_inbox(Client()) == "received"
        assert calls == ["list", "ack"]
        return
    assert proxy.poll_inbox(Client()) == ("delivered" if ready else "deferred")
    assert calls.count("ack") == int(ready)
