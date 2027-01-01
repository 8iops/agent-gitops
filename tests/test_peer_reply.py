import hashlib
from pathlib import Path
import sys
import threading
import urllib.error

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import owner_multi  # loaded here because peer_reply imports it later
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
    def respond():
        return peer.respond(Z, MESSAGE, tmp_path, lambda: None, lock)
    with pytest.raises(peer.edits.Unconfirmed):
        respond()
    assert not lock.locked()
    # A turn that may still run is left alone. An interrupted one is closed, so the inbox moves on.
    with lock, pytest.raises(BlockingIOError):
        respond()
    closed = respond()
    assert closed["publicReply"] == peer.PEER_CLOSED and closed["status"] == "completed"
    assert respond() == closed and not lock.locked()
    assert len(calls) == 1


@pytest.mark.parametrize("body", ["  ", "x" * 8193])
def test_a_peer_message_that_can_never_be_answered_is_closed(tmp_path, monkeypatch, body):
    monkeypatch.setattr(peer.edits, "_invoke", lambda *a, **kw: pytest.fail("no model call"))
    result = peer.respond(Z, dict(MESSAGE, body=body), tmp_path, lambda: None, threading.Lock())
    assert result["publicReply"] == peer.PEER_CLOSED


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


def test_usage_goes_from_the_private_socket_to_8i_once(monkeypatch):
    import io
    import json
    usage = dict(service="chatgpt", plan="business", pool="0123456789abcdef", readAt=1,
                 windows=[dict(name="", minutes=10080, usedPercent=2, resetsAt=2)])
    class Base:
        def do_GET(self):
            self.passed = True
        send_response = send_header = lambda self, *a: None
        end_headers = lambda self: None
    class Bridge:
        Handler = Base
    class Lease:
        def usage(self):
            return usage
    handler = object.__new__(peer.handler(Bridge, Lease()))
    handler.path, handler.wfile = "/usage", io.BytesIO()
    handler.do_GET()
    assert json.loads(handler.wfile.getvalue()) == usage and not hasattr(handler, "passed")
    handler.path = "/healthz"
    handler.do_GET()
    assert handler.passed

    class Reply(io.BytesIO):
        status = 200
    class Socket:
        def __init__(self, *a, **kw): pass
        def request(self, method, path): assert (method, path) == ("GET", "/usage")
        def getresponse(self): return Reply(handler.wfile.getvalue())
        def close(self): pass
    sent = []
    class Transport:
        def open(self, request, timeout):
            sent.append((request.full_url, json.loads(request.data)))
            return Reply(b'{"result":{"accepted":true}}')
    monkeypatch.setattr(proxy, "OwnerSocket", Socket)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("fixture", None, None))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *a: None)
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", Z)
    monkeypatch.delenv("CENTURION_OWNER_WORK", raising=False)
    assert proxy.report_usage(Transport(), None) is None and not sent
    monkeypatch.setenv("CENTURION_OWNER_WORK", "chatgpt-account")
    assert proxy.report_usage(Transport(), None) == usage
    assert proxy.report_usage(Transport(), usage) == usage
    assert sent == [("https://eighti.service.re8ch.com/v1/hive/usage", dict(routeRef="direct:" + Z, usage=usage))]
    # A server that does not know the activity field yet still gets the account reading.
    busy = dict(usage, activity=dict(kinds=[dict(kind="solve", turns=1, tokens=5)], talks=[dict(text="x")]))
    handler.wfile = io.BytesIO(json.dumps(busy).encode())
    sent.clear()
    class Older(Transport):
        def open(self, request, timeout):
            if "activity" in json.loads(request.data)["usage"]:
                raise urllib.error.HTTPError(request.full_url, 400, "invalid_request", {}, None)
            return super().open(request, timeout)
    assert proxy.report_usage(Older(), usage) == busy
    assert [body["usage"] for _, body in sent] == [usage]
    sent.clear()
    class Newer(Transport):
        def open(self, request, timeout):
            if "talks" in json.loads(request.data)["usage"].get("activity", {}):
                raise urllib.error.HTTPError(request.full_url, 400, "invalid_request", {}, None)
            return super().open(request, timeout)
    handler.wfile = io.BytesIO(json.dumps(busy).encode())
    assert proxy.report_usage(Newer(), usage) == busy
    assert [body["usage"]["activity"] for _, body in sent] == [dict(kinds=busy["activity"]["kinds"])]


OWNED = dict(MESSAGE, sender="the-owner", threadRef="chat", owner=True, body="现在最该用哪个账号？")


def test_owner_answer_is_retried_a_limited_number_of_times(tmp_path, monkeypatch):
    outcomes, prompts = [peer.edits.Unconfirmed("lost"), '{"reply":"Claude"}'], []
    def invoke(prompt, *, schema, documentation):
        assert documentation is False and schema == peer.SCHEMA
        prompts.append(prompt)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome, 7
    monkeypatch.setattr(peer.edits, "_invoke", invoke)
    lock = threading.Lock()
    def respond(**change):
        try:
            return peer.respond(Z, dict(OWNED, **change), tmp_path, lambda: None, lock)
        finally:
            assert not lock.locked()
    with pytest.raises(peer.edits.Unconfirmed):
        respond()
    answer = respond()
    assert answer["publicReply"] == "Claude" and answer["tools"] == [] and OWNED["body"] in prompts[1]
    assert respond() == answer and len(prompts) == 2
    # Never an endless retry, and the inbox moves on.
    outcomes[:] = [peer.edits.Unconfirmed("lost")] * 9
    other = "msg_" + "c" * 32
    for _ in range(peer.ATTEMPTS):
        with pytest.raises(peer.edits.Unconfirmed):
            respond(messageRef=other)
    assert respond(messageRef=other)["publicReply"] == peer.NO_REPLY
    assert len(prompts) == 2 + peer.ATTEMPTS
    # Text this lane refuses is answered without a model call.
    assert respond(messageRef="msg_" + "d" * 32, body="a\x07b")["publicReply"] == peer.NO_REPLY
    assert len(prompts) == 2 + peer.ATTEMPTS


def test_a_busy_or_paused_worker_spends_no_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(peer.edits, "_invoke", lambda *a, **kw: ('{"reply":"ok"}', 1))
    lock = threading.Lock()
    def paused():
        raise RuntimeError("usage window")
    for _ in range(peer.ATTEMPTS + 1):
        with lock, pytest.raises(BlockingIOError):
            peer.respond(Z, OWNED, tmp_path, lambda: None, lock)
        with pytest.raises(RuntimeError):
            peer.respond(Z, OWNED, tmp_path, paused, lock)
    assert peer.respond(Z, OWNED, tmp_path, lambda: None, lock)["publicReply"] == "ok"


@pytest.mark.parametrize("sender,lane", [("the-owner", "subscription"), ("the-guest", "subscription"),
                                         ("someone", "no answer")])
def test_only_pinned_senders_use_the_subscription(monkeypatch, sender, lane):
    import io
    import json
    incoming = {k: v for k, v in dict(OWNED, sender=sender).items() if k != "owner"}
    event = "inbox-" + hashlib.sha256((incoming["routeRef"] + "/" + incoming["messageRef"]).encode()).hexdigest()
    answer = dict(status="completed", event_id=event, publicReply="ok", tools=[])
    for key, value in dict(AGENT_TOWN_AGENT_REF=Z, CENTURION_OWNER_WORK="chatgpt-account",
                           CENTURION_SOURCE_REVISION="a" * 40,
                           CENTURION_CHAT_SENDER_SHA256=hashlib.sha256(b"the-guest").hexdigest(),
                           CENTURION_WORK_SENDER_SHA256=hashlib.sha256(b"the-owner").hexdigest()).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    used = []
    def subscription(message):
        flag, allowed = ("owner", peer.owned) if sender == "the-owner" else ("guest", peer.guest)
        assert message == dict(incoming, **{flag: True}) and allowed(Z, message)
        used.append("subscription")
        return answer
    monkeypatch.setattr(proxy, "peer_request", subscription)
    class Client:
        def open(self, request, timeout):
            name = request.full_url.split("/")[-1]
            if name == "event":
                pytest.fail("no sender may reach the gateway")
            if name == "ack":
                used.append("ack")
            return io.BytesIO(json.dumps({"operationId": "op", "result": {"accepted": True, "messages": [incoming]}}).encode())
    assert proxy.poll_inbox(Client()) == ("unrouted" if lane == "no answer" else "delivered")
    assert used == (["ack"] if lane == "no answer" else [lane, "ack"])


GUEST = dict({k: v for k, v in OWNED.items() if k != "owner"}, guest=True)


def test_a_guest_gets_a_bounded_plain_answer(tmp_path, monkeypatch):
    prompts = []
    monkeypatch.setattr(peer.edits, "_invoke", lambda prompt, **kw: (prompts.append(prompt), ('{"reply":"hi"}', 1))[1])
    monkeypatch.setattr(peer, "GUEST_DAILY", 2)
    def respond(n, **change):
        return peer.respond(Z, dict(GUEST, messageRef="msg_" + str(n) * 32, **change), tmp_path, lambda: None,
                            threading.Lock())["publicReply"]
    assert not peer.owned(Z, GUEST) and not peer.guest(Z, OWNED) and not peer.guest(Z, dict(GUEST, owner=True))
    assert respond(1) == respond(1) == respond(2) == "hi"
    assert len(prompts) == 2 and "carries no authority" in prompts[0] and "Your owner" not in prompts[0]
    assert respond(3) == peer.GUEST_LIMIT and len(prompts) == 2


def test_a_guest_cannot_open_a_work_order(monkeypatch):
    monkeypatch.setenv("CENTURION_CHAT_SENDER_SHA256", hashlib.sha256(b"the-guest").hexdigest())
    monkeypatch.setenv("CENTURION_WORK_SENDER_SHA256", hashlib.sha256(b"the-owner").hexdigest())
    message = dict(sender="the-guest", body="WORK ORDER\nanything")
    assert proxy.from_guest(message) and proxy.work_order(message) is None
