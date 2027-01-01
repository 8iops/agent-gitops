import base64
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import http.client
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('agent_mcp_proxy', ROOT / 'runtime/agent-town/mcp_proxy.py')
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)
USER = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
RUNTIME = '11111111-2222-3333-4444-555555555555'


def encode(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip('=')


@pytest.fixture
def custody(tmp_path, monkeypatch):
    claims = {'sub': USER, 'iss': proxy.ISSUER, 'aud': 'authenticated', 'role': 'authenticated', 'exp': int(time.time()) + 600}
    value = {'session': {'access_token': encode({'alg': 'fixture'}) + '.' + encode(claims) + '.fixture', 'refresh_token': 'private-fixture-refresh'},
             'userId': USER, 'runtimeUID': RUNTIME, 'organizationRef': 're8ch',
             'custodyRef': 'credential://agent-session/' + RUNTIME,
             'expiresAt': (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10)).isoformat()}
    path = tmp_path / 'session.json'
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    for key, val in {'RE8CH_AGENT_USER_ID': USER, 'RE8CH_AGENT_RUNTIME_UID': RUNTIME,
                     'RE8CH_AGENT_CUSTODY_ORGANIZATION': 're8ch', 'RE8CH_MCP_ORGANIZATION': 'admin',
                     'RE8CH_AGENT_SESSION_FILE': str(path)}.items():
        monkeypatch.setenv(key, val)
    return path, value


def test_sealed_normal_session_binds_subject_runtime_lease_and_private_owner(custody, monkeypatch, tmp_path):
    path, value = custody
    assert proxy.sealed_session()[2] == 'admin'
    for field, wrong in [('userId', RUNTIME), ('runtimeUID', USER), ('organizationRef', 'admin'), ('custodyRef', 'credential://other')]:
        path.write_text(json.dumps({**value, field: wrong}))
        with pytest.raises(proxy.BoundaryError): proxy.sealed_session()
    path.write_text(json.dumps(value))
    path.chmod(0o644)
    with pytest.raises(proxy.BoundaryError): proxy.sealed_session()
    path.chmod(0o600)
    symbolic = tmp_path / 'alias'
    symbolic.symlink_to(path)
    monkeypatch.setenv('RE8CH_AGENT_SESSION_FILE', str(symbolic))
    with pytest.raises(OSError): proxy.sealed_session()


def test_expired_or_service_role_bearer_is_rejected(custody):
    path, value = custody
    for change in ({'exp': 1}, {'role': 'service_role'}, {'sub': RUNTIME}, {'iss': 'https://foreign.test'}):
        claims = {'sub': USER, 'iss': proxy.ISSUER, 'aud': 'authenticated', 'role': 'authenticated', 'exp': int(time.time()) + 600, **change}
        changed = {**value, 'session': {**value['session'], 'access_token': 'fixture.' + encode(claims) + '.fixture'}}
        path.write_text(json.dumps(changed))
        with pytest.raises(proxy.BoundaryError): proxy.sealed_session()
    path.write_text(json.dumps({**value, 'expiresAt': '2000-01-01T00:00:00Z'}))
    with pytest.raises(proxy.BoundaryError): proxy.sealed_session()


class Upstream(BaseHTTPRequestHandler):
    calls = []
    mode = 'ok'

    def log_message(self, *_): pass

    def do_GET(self):
        self.send_response(405)
        self.send_header('Allow', 'POST')
        self.end_headers()

    def do_POST(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        self.calls.append({'path': self.path, 'headers': self.headers, 'body': json.loads(raw)})
        if self.mode == 'redirect':
            self.send_response(307)
            self.send_header('Location', 'http://127.0.0.1:1/not-approved')
            self.end_headers()
            return
        if self.mode == 'denied':
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'not forwarded credential diagnostics')
            return
        if self.mode == 'gone':
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Mcp-Session-Id', self.headers['Authorization'] if self.mode == 'header-echo' else 'own-agent-session')
        self.send_header('Content-Type', 'text/event-stream' if self.mode == 'large-sse' else 'application/json')
        self.send_header('Set-Cookie', 'never-forward=this')
        self.end_headers()
        if self.mode == 'large-json':
            self.wfile.write(b'{"result":"' + b'x' * 2048 + b'"}')
            return
        if self.mode == 'large-sse':
            self.wfile.write(b'data: {"result":"' + b'x' * 2048 + b'"}\n\n')
            return
        result = {'jsonrpc': '2.0', 'id': 1, 'result': {'tools': [{'name': 'tenant_self_service_capabilities'}]}}
        if self.mode == 'catalog':
            if self.calls[-1]['body']['method'] == 'tools/list':
                result['result']['tools'] = [
                    {'name': 'oas_future_service', 'inputSchema': {'type': 'object'},
                     '_meta': {'re8ch.com/catalog': {'revision': 'v1'}}}]
                result['result']['nextCursor'] = 'more'
            else:
                result['result'] = {'content': [{'type': 'text', 'text': 'verified'}]}
        if self.mode == 'echo':
            result['result']['diagnostic'] = self.headers['Authorization']
        self.wfile.write(json.dumps(result).encode())


@pytest.fixture
def servers(custody, monkeypatch):
    Upstream.calls = []
    Upstream.mode = 'ok'
    upstream = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
    monkeypatch.setattr(proxy, 'UPSTREAM', f'http://127.0.0.1:{upstream.server_port}/tenant-native/mcp')
    scoped = proxy.Proxy()
    local = ThreadingHTTPServer(('127.0.0.1', 0), proxy.handler(scoped))
    for server in (upstream, local): threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{local.server_port}/mcp', scoped
    for server in (local, upstream): server.shutdown(); server.server_close()


def call(url, headers=None):
    request = urllib.request.Request(url, data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}).encode(),
                                     headers={'Content-Type': 'application/json', **(headers or {})})
    return urllib.request.urlopen(request, timeout=3)


def test_real_transport_attaches_only_own_bearer_and_pins_organization(custody, servers):
    _, value = custody
    url, _ = servers
    with call(url) as result:
        assert json.load(result)['result']['tools'][0]['name'] == 'tenant_self_service_capabilities'
        assert result.headers['Mcp-Session-Id'] == 'own-agent-session'
        assert 'Set-Cookie' not in result.headers
    forwarded = Upstream.calls[-1]
    assert forwarded['path'] == '/tenant-native/mcp'
    assert forwarded['headers']['Authorization'] == 'Bearer ' + value['session']['access_token']
    assert forwarded['headers']['X-RE8CH-Tenant'] == 'admin'
    with call(url, {'Mcp-Session-Id': 'own-agent-session'}) as result: assert result.status == 200
    for headers in ({'Authorization': 'Bearer foreign'}, {'X-RE8CH-Tenant': 'foreign'}, {'Origin': 'https://foreign.test'}, {'Mcp-Session-Id': 'foreign'}):
        before = len(Upstream.calls)
        with pytest.raises(urllib.error.HTTPError) as rejected: call(url, headers)
        assert rejected.value.code == (404 if 'Mcp-Session-Id' in headers else 403)
        assert len(Upstream.calls) == before


def test_fixed_tenant_binding_uses_same_identity_but_never_admin_transport_session(custody, servers):
    url, _ = servers
    with call(url) as result: assert result.status == 200
    tenant = url.replace('/mcp', '/mcp-tenant')
    before = len(Upstream.calls)
    with pytest.raises(urllib.error.HTTPError) as rejected:
        call(tenant, {'Mcp-Session-Id': 'own-agent-session'})
    assert rejected.value.code == 404
    assert len(Upstream.calls) == before
    with call(tenant) as result: assert result.status == 200
    assert Upstream.calls[-1]['headers']['X-RE8CH-Tenant'] == 're8ch'
    assert Upstream.calls[-1]['headers']['Authorization'] == 'Bearer ' + custody[1]['session']['access_token']
    with call(url, {'Mcp-Session-Id': 'own-agent-session'}) as result: assert result.status == 200
    assert Upstream.calls[-1]['headers']['X-RE8CH-Tenant'] == 'admin'
    for target, headers in [(tenant, {'X-RE8CH-Tenant': 'admin'}), (url + '?tenant=foreign', {})]:
        before = len(Upstream.calls)
        with pytest.raises(urllib.error.HTTPError) as rejected: call(target, headers)
        assert rejected.value.code == 403
        assert len(Upstream.calls) == before


def test_redirects_denials_and_accidental_bearer_echo_do_not_expose_credentials(custody, servers):
    url, _ = servers
    Upstream.mode = 'echo'
    with call(url) as result:
        body = result.read()
        assert custody[1]['session']['access_token'].encode() not in body
        assert b'[credential withheld]' in body
    for mode, status in [('redirect', 502), ('denied', 403)]:
        Upstream.mode = mode
        with pytest.raises(urllib.error.HTTPError) as rejected: call(url)
        assert rejected.value.code == status
        assert rejected.value.read() == b''


def test_transport_reloads_atomic_session_replacement_and_rejects_expiry(custody, servers):
    path, value = custody
    url, _ = servers
    with call(url) as result: assert result.status == 200
    path.write_text(json.dumps({**value, 'expiresAt': '2000-01-01T00:00:00Z'}))
    before = len(Upstream.calls)
    with pytest.raises(urllib.error.HTTPError) as rejected: call(url)
    assert rejected.value.code == 503
    assert len(Upstream.calls) == before


def test_sse_method_negotiation_preserves_405_and_post_still_works(servers):
    url, _ = servers
    with pytest.raises(urllib.error.HTTPError) as rejected:
        urllib.request.urlopen(url, timeout=3)
    assert rejected.value.code == 405
    assert rejected.value.headers['Allow'] == 'POST'
    with call(url) as result:
        assert result.status == 200


def test_expired_and_abandoned_transport_sessions_do_not_exhaust_proxy(servers):
    url, scoped = servers
    for _ in range(3):
        Upstream.mode = 'ok'
        with call(url) as result: assert result.status == 200
        Upstream.mode = 'gone'
        with pytest.raises(urllib.error.HTTPError) as rejected:
            call(url, {'Mcp-Session-Id': 'own-agent-session'})
        assert rejected.value.code == 404
        assert ('admin', 'own-agent-session') not in scoped.sessions
    scoped.sessions.update({f'abandoned-{n}': time.monotonic() - 901 for n in range(128)})
    Upstream.mode = 'ok'
    with call(url) as result: assert result.status == 200
    assert len(scoped.sessions) == 1


def test_contaminated_headers_and_oversized_json_never_commit_success(servers, monkeypatch):
    url, scoped = servers
    Upstream.mode = 'header-echo'
    with pytest.raises(urllib.error.HTTPError) as rejected: call(url)
    assert rejected.value.code == 503
    assert not scoped.sessions
    Upstream.mode = 'large-json'
    monkeypatch.setattr(proxy, 'MAX_RESPONSE', 1024)
    with pytest.raises(urllib.error.HTTPError) as rejected: call(url)
    assert rejected.value.code == 502
    assert rejected.value.read() == b''


def test_oversized_sse_event_interrupts_transport_instead_of_normal_eof(servers, monkeypatch):
    url, _ = servers
    Upstream.mode = 'large-sse'
    monkeypatch.setattr(proxy, 'MAX_RESPONSE', 1024)
    with pytest.raises((ConnectionResetError, http.client.IncompleteRead)):
        with call(url) as result:
            result.read()


def test_native_organization_selection_and_session_isolation(custody, servers, monkeypatch, tmp_path):
    url, scoped = servers
    tenant = url + '-tenant'
    assert proxy.NATIVE_UPSTREAM == 'https://tools.service.re8ch.com/tenant-plugin/mcp'
    monkeypatch.setattr(proxy, 'NATIVE_UPSTREAM', proxy.UPSTREAM.replace('tenant-native', 'tenant-plugin'))
    root = tmp_path / 'tools'
    generation = root / 'generation'
    generation.mkdir(parents=True)
    (root / '..data').symlink_to(generation)
    monkeypatch.setattr(proxy, 'NATIVE_ROOT', root)
    auth = '11111111-aaaa-bbbb-cccc-111111111111'
    for key, value in dict(CENTURION_NATIVE='1', AGENT_TOWN_TENANT_ONLY='1',
                           CENTURION_TOOL_ORGANIZATION='personal', AGENT_TOWN_AGENT_REF='centurion-aurora',
                           RE8CH_AUTHORIZATION_ID=auth).items():
        monkeypatch.setenv(key, value)
    data = dict(custody[1], agentRef='centurion-aurora',
                managedScope=dict(userId=USER, runtimeUID=RUNTIME, authorizationId=auth))
    path = generation / 'session.json'
    path.write_text(json.dumps(data))
    with call(tenant) as response:
        assert response.status == 200
    assert Upstream.calls[-1]['path'] == '/tenant-plugin/mcp'
    assert 'X-RE8CH-Tenant' not in Upstream.calls[-1]['headers']
    assert Upstream.calls[-1]['headers']['Authorization'] == 'Bearer ' + data['session']['access_token']
    monkeypatch.setenv('CENTURION_TOOL_ORGANIZATION', 're8ch')
    with pytest.raises(urllib.error.HTTPError) as exc:
        call(tenant, {'Mcp-Session-Id': 'own-agent-session'})
    assert exc.value.code == 404
    with call(tenant) as response:
        assert response.status == 200
    assert 'X-RE8CH-Tenant' not in Upstream.calls[-1]['headers']
    before = len(Upstream.calls)
    with pytest.raises(urllib.error.HTTPError):
        call(url)
    message = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
               'params': {'name': 'tenant_organization_context_select', 'arguments': {'tenantRef': 're8ch'}}}
    for target in ('re8ch', 'personal-' + USER):
        message['params']['arguments']['tenantRef'] = target
        for body in (message, [message]):
            response, _ = scoped.request('POST', json.dumps(body).encode(), {}, 're8ch')
            response.close()
            assert Upstream.calls[-1]['body'] == body
            assert 'X-RE8CH-Tenant' not in Upstream.calls[-1]['headers']
    assert len(Upstream.calls) == before + 4
    before = len(Upstream.calls)
    with pytest.raises(proxy.BoundaryError):
        scoped.request('POST', json.dumps(dict(message, Params=message['params'])).encode(), {}, 're8ch')
    for change in (dict(agentRef='other'), dict(managedScope={}), dict(userId=RUNTIME),
                   dict(session={'access_token': 'agent:identity'})):
        path.write_text(json.dumps({**data, **change}))
        with pytest.raises(urllib.error.HTTPError):
            call(tenant)
    path.write_text(json.dumps(data))
    for bad in ('admin', 'personal-' + RUNTIME, ''):
        monkeypatch.setenv('CENTURION_TOOL_ORGANIZATION', bad)
        with pytest.raises(urllib.error.HTTPError):
            call(tenant)
    assert len(Upstream.calls) == before


def test_private_device_login(tmp_path, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    key_id = '11111111-aaaa-bbbb-cccc-111111111111'
    challenge = f'userhub:centurion:re8ch:v1:{key_id}:{USER}:{RUNTIME}:22222222-aaaa-bbbb-cccc-111111111111'
    (tmp_path / 'device.seed').write_bytes(key.private_bytes_raw())
    calls = []

    def post(action, payload):
        calls.append(action)
        assert payload['keyId'] == key_id
        if action == 'challenge':
            return {'challenge': challenge}
        assert action == 'login' and payload['challenge'] == challenge
        key.public_key().verify(base64.urlsafe_b64decode(payload['signature'] + '=='), challenge.encode())
        return dict(scope='agent:identity', audience='centurion', accessToken='a' * 43,
                    expiresAt=(dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=250)).isoformat())

    monkeypatch.setattr(proxy, '_userhub', post)
    monkeypatch.setattr(proxy, '_device_lease', None)
    for _ in range(2):
        assert proxy.device_login(tmp_path, key_id, USER, RUNTIME) is None
    assert calls == ['challenge', 'login']
    with pytest.raises(proxy.BoundaryError):
        proxy.device_login(tmp_path, key_id, RUNTIME, USER)
    assert calls[-1] == 'challenge'
    assert proxy._device_lease is None


def test_password_login_bound_cached_and_no_device_downgrade(monkeypatch):
    import io
    monkeypatch.setenv("USERHUB_PASSWORD", "test-only")
    monkeypatch.delenv("CENTURION_DEVICE_KEY_ID", raising=False)
    monkeypatch.setattr(proxy, "_password_lease", None)
    expiry = int(time.time()) + 300
    claims = dict(sub=USER, iss=proxy.ISSUER, aud="authenticated", role="authenticated", exp=expiry)
    token = "test." + encode(claims) + ".stub"
    calls = []

    class Transport:
        def open(self, req, timeout):
            assert req.full_url == proxy.ISSUER + "/token?grant_type=password"
            calls.append(json.loads(req.data)["email"])
            return io.BytesIO(json.dumps(dict(user=dict(id=USER, email="eclipse@re8ch.com"),
                access_token=token, expires_at=expiry)).encode())

    monkeypatch.setattr(proxy.urllib.request, "build_opener", lambda *a: Transport())
    for _ in range(2):
        assert proxy.password_login("centurion-eclipse", USER) == token
    assert calls == ["eclipse@re8ch.com"]
    with pytest.raises(proxy.BoundaryError):
        proxy.password_login("centurion-aurora", USER)
    monkeypatch.setenv("CENTURION_DEVICE_KEY_ID", RUNTIME)
    with pytest.raises(proxy.BoundaryError):
        proxy.password_login("centurion-eclipse", USER)
    assert len(calls) == 2


def test_directory_route_is_separate_and_read_only(monkeypatch):
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    monkeypatch.setenv("CENTURION_TOOL_SERVICE", "eighti")
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("test-access", "", "re8ch"))
    instance = proxy.Proxy()
    seen = []
    def capture(req, timeout):
        seen.append(req.full_url)
        raise TimeoutError()
    monkeypatch.setattr(instance.transport, "open", capture)
    def call(name):
        instance.request("POST", json.dumps(dict(jsonrpc="2.0", method="tools/call", id=1,
            params=dict(name=name, arguments={}))).encode(), {}, "re8ch")
    with pytest.raises(proxy.BoundaryError):
        call("tenant_secret_upsert")
    with pytest.raises(TimeoutError):
        call("oas_list_catalog")
    assert seen == ["https://tools.service.re8ch.com/8iops/mcp"]


def test_initialize_only_unselected_membership():
    import io
    calls = []
    selected = None

    class Transport:
        def open(self, req, timeout):
            nonlocal selected
            calls.append(req.full_url.split("/")[-1])
            if calls[-1] == "select_active_organization":
                assert selected is None
                selected = "re8ch"
                return io.BytesIO(b"{}")
            rows = [dict(tenant_ref="re8ch", tenant_role="operator", is_active=selected=="re8ch")]
            if selected == "other":
                rows.append(dict(tenant_ref="other", is_active=True))
            return io.BytesIO(json.dumps(rows).encode())

    with pytest.raises(proxy.BoundaryError):
        proxy.require_re8ch(Transport(), "stub")
    proxy.require_re8ch(Transport(), "stub", True)
    assert selected == "re8ch"
    selected = "other"
    with pytest.raises(proxy.BoundaryError):
        proxy.require_re8ch(Transport(), "stub", True)
    assert calls.count("select_active_organization") == 1


def test_native_inbox_envelope(monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(ROOT / "runtime/agent-town"))
    import check_login
    good = {"operationId": "op_1", "result": {"messages": []}}
    assert check_login.valid_inbox(good)
    for value in (None, {}, good["result"], dict(good, error={"code":"denied"}),
                  dict(good, result={"messages":None}), dict(good, operationId="")):
        assert not check_login.valid_inbox(value)


@pytest.mark.parametrize("service", ["product", "eighti"])
def test_directory_allows_organization_selection_without_tenant_pin(monkeypatch, service):
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    monkeypatch.setenv("CENTURION_TOOL_SERVICE", service)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("test-access", "", "re8ch"))
    instance = proxy.Proxy()
    requests = []

    def capture(req, timeout):
        requests.append(req)
        raise TimeoutError()

    monkeypatch.setattr(instance.transport, "open", capture)
    for name in ("tenant_organization_context_list", "tenant_organization_context_select"):
        data = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name=name, arguments={}))
        with pytest.raises(TimeoutError):
            instance.request("POST", json.dumps(data).encode(), {}, "userhub")
        assert requests[-1].full_url == proxy.NATIVE_UPSTREAM
        assert "x-re8ch-tenant" not in dict((k.lower(), v) for k, v in requests[-1].header_items())


@pytest.mark.parametrize("outcome", ["idle", "deferred", "delivered", "blocked"])
def test_idle_inbox_and_receipt_order(monkeypatch, outcome):
    import io
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-eclipse")
    monkeypatch.setenv("CENTURION_SOURCE_REVISION", "a"*40)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    calls = []
    class Client:
        def open(self, request, timeout):
            calls.append(request.full_url.split("/")[-1])
            if calls[-1] == "report":
                state = json.loads(request.data)["state"]
                if outcome == "blocked" and state == "completed":
                    assert json.loads(request.data)["reply"] == "额度已耗尽"
                calls[-1] = state
                result = {"result": {"accepted": True}}
            elif calls[-1] == "record":
                data = json.loads(request.data)
                assert request.get_header("Authorization") == "Bearer private-bearer"
                assert data["sessionRef"] == "direct:centurion-eclipse"
                event = data["events"][0]
                assert len(data["events"]) == 1
                if outcome == "blocked":
                    assert (event["outcome"], event["errorClass"]) == ("error", "agent-blocked")
                elif outcome == "delivered":
                    assert (event["workRef"], event["outcome"], event["errorClass"]) == (
                        "github:pr:8iops/agent-gitops#7", "ok", "result-undeclared")
                else:
                    assert (event["workRef"], event["outcome"], event["errorClass"]) == (
                        None, "error", "turn-incomplete")
                result = {"result": {"accepted": 1}}
            elif calls[-1] == "event":
                assert request.get_header("Authorization") is None
                data = json.loads(request.data)
                assert data["task_ref"] == "centurion-inbox"
                result = {"event_id": data["event_id"], "status": "completed" if outcome == "delivered" else "failed",
                          "publicReply": "Opened https://github.com/8iops/agent-gitops/pull/7 ."}
                if outcome == "blocked":
                    result.update(status="completed", turn_status="failed", task_result="BLOCKED",
                                  provider_budget_stopped=True, publicReply="额度已耗尽")
            else:
                assert request.get_header("Authorization") == "Bearer private-bearer"
                messages = [] if outcome == "idle" else [dict(routeRef="direct:centurion-eclipse",
                    messageRef="msg_1", sender="user", threadRef="thread", body="hi")]
                result = {"operationId": "op", "result": {"messages": messages}}
            return io.BytesIO(json.dumps(result).encode())
    if outcome == "blocked":
        assert proxy.poll_inbox(Client()) == "delivered"
        assert calls == ["list", "working", "event", "completed", "ack", "record"]
        return
    assert proxy.poll_inbox(Client()) == outcome
    assert calls == {"idle": ["list", "idle"], "deferred": ["list", "working", "event", "deferred", "record"], "delivered": ["list", "working", "event", "completed", "ack", "record"]}[outcome]


@pytest.mark.parametrize("receipt, expected", [
    (dict(status="completed", task_result="READY"), ("ok", None)),
    (dict(status="completed", task_result="NO_ACTION"), ("ok", None)),
    (dict(status="completed", task_result="BLOCKED"), ("error", "agent-blocked")),
    (dict(status="completed", task_result="UNKNOWN"), ("ok", "result-undeclared")),
    (dict(status="completed"), ("ok", "result-undeclared")),
    (dict(status="failed", task_result="READY"), ("error", "turn-incomplete")),
])
def test_activity_outcome_never_invents_success(receipt, expected):
    assert proxy.turn_outcome(receipt) == expected


ORDER = ("WORK ORDER v1\nrepository: 8iops/agent-gitops\nrevision: " + "b"*40
         + "\nissue: https://github.com/8iops/agent-gitops/issues/7\n\nFix it.\n\nThen test.")


def test_work_order_needs_the_pinned_sender_and_exact_header(monkeypatch):
    import hashlib
    def parse(body=ORDER, sender="owner"):
        return proxy.work_order(dict(sender=sender, body=body))
    monkeypatch.delenv("CENTURION_WORK_SENDER_SHA256", raising=False)
    assert parse() is None
    monkeypatch.setenv("CENTURION_WORK_SENDER_SHA256", "")
    assert parse() is None
    monkeypatch.setenv("CENTURION_WORK_SENDER_SHA256", hashlib.sha256(b"owner").hexdigest())
    order = parse()
    assert (order["repository"], order["revision"], order["task"]) == ("8iops/agent-gitops", "b"*40, "Fix it.\n\nThen test.")
    assert parse(ORDER.replace("\n", "\r\n"))["task"] == order["task"]
    for sender in ("other", "", None):
        assert parse(sender=sender) is None
    assert parse("Please run this.\n" + ORDER) is None
    for bad in (ORDER.replace("b"*40, "main"), ORDER.replace("gitops/issues", "town/issues"),
                ORDER.split("\n\n")[0], ORDER.replace("v1", "v2")):
        assert parse(bad) is False


@pytest.mark.parametrize("failure", [None, "format", 503, 409, "timeout"])
def test_work_order_turn_restricts_tools_until_the_bridge_answers(monkeypatch, failure):
    import hashlib
    import io
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-zenith")
    monkeypatch.setenv("CENTURION_SOURCE_REVISION", "a"*40)
    monkeypatch.setenv("CENTURION_WORK_SENDER_SHA256", hashlib.sha256(b"owner").hexdigest())
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    monkeypatch.setattr(proxy, "WORKING", threading.Event())
    seen = {}

    class Client:
        def open(self, request, timeout):
            name = request.full_url.split("/")[-1]
            data = json.loads(request.data or b"{}")
            if name == "event":
                assert proxy.WORKING.is_set() and timeout == 900
                seen["event"] = data
                if failure == "timeout":
                    raise TimeoutError
                if failure:
                    raise urllib.error.HTTPError(request.full_url, failure, "", {}, None)
                result = dict(event_id=data["event_id"], status="completed", task_result="READY",
                              publicReply="done https://github.com/8iops/agent-gitops/pull/7")
            elif name == "record":
                seen["event_row"], = data["events"]
                result = {"result": {"accepted": 1}}
            elif name == "report":
                seen.setdefault("reports", []).append(data)
                result = {"result": {"accepted": True}}
            else:
                seen["last"] = name
                body = ORDER.replace("v1", "v2") if failure == "format" else ORDER
                result = {"operationId": "op", "result": {"messages": [dict(
                    routeRef="direct:centurion-zenith", messageRef="msg_1", sender="owner", threadRef="t", body=body)]}}
            return io.BytesIO(json.dumps(result).encode())

    if failure in (503, 409, "timeout"):
        with pytest.raises((urllib.error.HTTPError, TimeoutError)):
            proxy.poll_inbox(Client())
        assert proxy.WORKING.is_set() == (failure != 503)
        return
    outcome = proxy.poll_inbox(Client())
    assert not proxy.WORKING.is_set() and seen["last"] == "ack"
    if failure == "format":
        assert outcome == "rejected" and "event" not in seen
        assert seen["reports"][-1]["reply"] == proxy.WORK_HELP
        return
    assert outcome == "delivered"
    assert seen["event"]["task_ref"] == "centurion-work" and seen["event"]["source_revision"] == "b"*40
    assert seen["event"]["task_context"] == "Fix it.\n\nThen test."
    assert (seen["event_row"]["workRef"], seen["event_row"]["outcome"]) == ("workorder:msg_1", "ok")


def test_tool_calls_are_refused_during_a_work_order(servers, monkeypatch):
    url, _ = servers
    def body(method):
        return json.dumps(dict(jsonrpc="2.0", id=1, method=method)).encode()
    assert proxy.calls_tool(body("tools/call")) and proxy.calls_tool(b"not json")
    assert proxy.calls_tool(b"[" + body("tools/list") + b"," + body("tools/call") + b"]")
    assert not proxy.calls_tool(body("tools/list")) and not proxy.calls_tool(b"")
    monkeypatch.setattr(proxy, "WORKING", threading.Event())

    def ask():
        return urllib.request.urlopen(urllib.request.Request(
            url, data=body("tools/call"), headers={"Content-Type": "application/json"}), timeout=3)
    proxy.WORKING.set()
    with pytest.raises(urllib.error.HTTPError) as refused:
        ask()
    assert refused.value.code == 403 and not Upstream.calls
    with call(url) as result:
        assert result.status == 200
    proxy.WORKING.clear()
    with ask() as result:
        assert result.status == 200


def test_userhub_discovery_before_login(monkeypatch):
    monkeypatch.setattr(proxy, "sealed_session", lambda: pytest.fail("unexpected login"))
    msg = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
    tools = proxy.userhub_message(None, msg)["result"]["tools"]
    assert {x["name"] for x in tools} == {"tenant_organization_context_list",
        "userhub_device_key","tenant_organization_context_select", "eighti_inbox_count", "catalog_register_draft", "catalog_lifecycle"}


def test_device_enrollment_custody(tmp_path, monkeypatch):
    monkeypatch.setattr(proxy, 'DEVICE_ROOT', tmp_path)
    monkeypatch.setenv('RE8CH_AGENT_USER_ID', USER)
    monkeypatch.setenv('RE8CH_AGENT_RUNTIME_UID', RUNTIME)
    monkeypatch.setenv('USERHUB_PASSWORD', 'fixture')
    calls = []

    def rpc(params):
        calls.append(params)
        assert params['p_subject'] == USER and params['p_runtime'] == RUNTIME
        if params['p_action'] == 'revoke':
            return dict(state='revoked', keyId=USER)
        assert params['p_action'] == 'request'
        return dict(state='pending', keyId=USER, validUntil=params['p_until'])

    result = proxy.enrollment('request', rpc)
    assert 'seed' not in result and result == proxy.enrollment('request', rpc)
    assert len(calls) == 1
    raw = (tmp_path / 'keys.bin').read_bytes()
    assert b'seed' not in raw and USER.encode() not in raw
    monkeypatch.setenv('USERHUB_PASSWORD', 'changed')
    with pytest.raises(proxy.BoundaryError):
        proxy.enrollment('verify', rpc)
    monkeypatch.setenv('USERHUB_PREVIOUS_PASSWORD', 'fixture')
    assert result == proxy.enrollment('request', rpc)
    monkeypatch.delenv('USERHUB_PREVIOUS_PASSWORD')
    proofs = []
    monkeypatch.setattr(proxy, 'device_login', lambda *args, seed: proofs.append(seed))
    assert proxy.enrollment('verify', rpc)['state'] == 'verified'
    assert 'seed' not in proxy.enrollment('verify', rpc)
    assert len(proofs[0]) == 32 and proofs[0] == proofs[1]
    assert proxy.enrollment('revoke_active', rpc)['state'] == 'revoked'
    assert proxy.enrollment('verify', rpc)['state'] == 'missing'


def test_device_resubmit_only_after_expiry(monkeypatch):
    monkeypatch.setenv('RE8CH_AGENT_USER_ID', USER)
    monkeypatch.setenv('RE8CH_AGENT_RUNTIME_UID', RUNTIME)
    store = {'active': {'keyId': RUNTIME}}
    monkeypatch.setattr(proxy, 'load_keys', lambda binding: store.copy())
    monkeypatch.setattr(proxy, 'save_keys', lambda binding, data: store.update(data))
    calls = []

    def submit(params):
        assert params['p_action'] == 'request'
        calls.append(params)
        return dict(state='pending', keyId=USER, validUntil=params['p_until'])

    assert proxy.enrollment('resubmit', submit)['state'] == 'missing'
    first = proxy.enrollment('request', submit)
    assert proxy.enrollment('resubmit', submit) == first
    assert len(calls) == 1
    store['pending']['approveBefore'] = '2000-01-01T00:00:00+00:00'
    assert 'nextStep' in proxy.enrollment('request', submit)
    renewed = proxy.enrollment('resubmit', submit)
    assert len(calls) == 2 and 'seed' not in renewed
    assert renewed['publicKey'] == first['publicKey']
    assert store['active']['keyId'] == RUNTIME
    assert store['previous'][0]['keyId'] == USER


def test_project_draft(monkeypatch):
    import io
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-eclipse")
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    tenant = "personal"
    writes = []
    class Transport:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer private-bearer"
            if request.full_url.endswith("/my_tenant_runtime_contexts"):
                return io.BytesIO(json.dumps([dict(tenant_ref=tenant, is_active=True)]).encode())
            assert request.full_url == "https://db-rw.re8ch.com/catalog/v1/services"
            body = json.loads(request.data)
            writes.append(body)
            return io.BytesIO(json.dumps(dict(owner_tenant_ref=tenant, lifecycle="paused",
                service_ref=body["serviceRef"], endpoint_ref=body["endpointRef"])).encode())
    def call(**args):
        return proxy.userhub_call(Transport(), "catalog_register_draft", args)
    with pytest.raises(proxy.BoundaryError):
        call(slug="smoke")
    tenant = "re8ch"
    with pytest.raises(proxy.BoundaryError):
        call(slug="../other")
    with pytest.raises(proxy.BoundaryError):
        call(slug="smoke", tenant="admin")
    assert call(slug="smoke")["service_ref"] == "re8ch/eclipse/eclipse-smoke.v1"
    assert len(writes) == 1 and writes[0]["endpointRef"] == "https://eclipse-smoke.apps.re8ch.com"


def test_product_read_tools_and_denied_writes(monkeypatch):
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    monkeypatch.setenv("CENTURION_TOOL_SERVICE", "product")
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("test-access", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    instance = proxy.Proxy()
    def capture(req, timeout):
        assert req.full_url == proxy.PRODUCT_UPSTREAM
        raise TimeoutError()
    monkeypatch.setattr(instance.transport, "open", capture)
    for name in ("dynamic_skill_search", "dynamic_skill_load", "agent_session_describe",
                 "agent_directory_list", "dynamic_skill_submit", "unpublished"):
        data = dict(jsonrpc="2.0", method="tools/call", id=1, params=dict(name=name, arguments={}))
        with pytest.raises(proxy.ToolNotGranted if name in ("dynamic_skill_submit", "unpublished") else TimeoutError):
            instance.request("POST", json.dumps(data).encode(), {}, "re8ch")


def test_request_scoped_personal_draft(monkeypatch):
    import io
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-eclipse")
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    personal = "personal-00000000-0000-4000-8000-000000000001"
    rows = [dict(tenant_ref="re8ch", is_active=True)]
    class Transport:
        def open(self, request, timeout):
            if request.full_url.endswith("/my_tenant_runtime_contexts"):
                return io.BytesIO(json.dumps(rows).encode())
            assert request.full_url == "https://db-rw.re8ch.com/catalog/v1/services"
            body = json.loads(request.data)
            assert body["ownerTenantRef"] == personal
            assert body["serviceRef"] == personal + "/eclipse/eclipse-smoke.v1"
            return io.BytesIO(json.dumps(dict(owner_tenant_ref=personal, lifecycle="paused",
                service_ref=body["serviceRef"], endpoint_ref=body["endpointRef"])).encode())
    def call():
        return proxy.userhub_call(Transport(), "catalog_register_draft", dict(slug="smoke", scope="personal"))
    with pytest.raises(proxy.BoundaryError):
        call()
    rows.append(dict(tenant_ref=personal, is_active=False))
    assert call()["owner_tenant_ref"] == personal
    rows.append(rows[-1])
    with pytest.raises(proxy.BoundaryError):
        call()


def test_personal_catalog_lifecycle(monkeypatch):
    import io
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-eclipse")
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    personal = "personal-00000000-0000-4000-8000-000000000001"
    ref = personal + "/eclipse/eclipse-thread.v1"
    image = "registry.re8ch.com/team/eclipse/eclipse-thread.v1@sha256:" + "1" * 64
    active = False
    routes = []
    class Transport:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer private-bearer"
            if request.full_url.endswith("/my_tenant_runtime_contexts"):
                data = [dict(tenant_ref=personal, is_active=active)]
            else:
                assert request.full_url.startswith("https://db-rw.re8ch.com/catalog/v1/")
                routes.append((request.get_method(), request.full_url.split("/v1/")[1].split("?")[0]))
                if request.data:
                    assert json.loads(request.data)["serviceRef"] == ref
                data = dict(tenantRef=personal, namespaces=["ns"], tools=["runtime_image_build"],
                            nativeAccess=True, serviceRef=ref, namespace="ns", ready=True,
                            revision=dict(image=image, port=8080), operationId="op_" + "1"*32, state="ready",
                            imageRef=image, internalLog="private")
            return io.BytesIO(json.dumps(data).encode())
    def call(action, **args):
        reply = proxy.userhub_call(Transport(), "catalog_lifecycle",
                                   dict(slug="thread", scope="personal", action=action, **args))
        assert "private" not in json.dumps(reply)
        return reply
    with pytest.raises(proxy.BoundaryError):
        call("runtime")
    active = True
    assert call("runtime")["namespaces"] == ["ns"]
    call("prepare")
    assert call("registry") == {"ready": True}
    assert call("build", files={"Dockerfile": "FROM scratch"})["operationId"] == "op_" + "1"*32
    assert call("build_status", operationId="op_" + "1"*32)["imageRef"] == image
    call("deploy", namespace="ns", image=image, port=8080)
    call("update", namespace="ns", image=image, expectedImage=image, port=8080)
    call("rollback", namespace="ns", expectedImage=image)
    assert call("status", namespace="ns")["ready"]
    for action, args in [("build", {"files": {"../escape":"no"}}), ("build_status", {"operationId":"../x"}),
                         ("update", {"namespace":"ns","image":image,"port":8080}),
                         ("deploy", {"namespace":"ns","image":image.replace("eclipse/", "other/"),"port":8080}),
                         ("status", {"namespace":"ns","url":"https://invalid.example"})]:
        with pytest.raises(proxy.BoundaryError):
            call(action, **args)
    assert routes == [("GET","runtime"), ("POST","runtime"), ("POST","runtime/registry"), ("POST","builds"), ("GET","builds/op_" + "1"*32),
                      ("POST","workloads/deploy"), ("POST","workloads/update"),
                      ("POST","workloads/rollback"), ("POST","workloads/status")]
    call("deploy", runtime="managed", ttlSeconds=3600, image=image, port=8080)
    call("rollback", runtime="managed", expectedImage=image)
    with pytest.raises(proxy.BoundaryError):
        call("deploy", runtime="managed", ttlSeconds=3601, image=image, port=8080)

    shared = "workload-images.service.re8ch.com/re8ch/workloads/" + ref + "@sha256:" + "2"*64
    call("update", namespace="ns", image=shared, expectedImage=image, port=8080)
    call("rollback", namespace="ns", expectedImage=shared)
    for invalid in (shared.replace(personal, "other"), shared.split("@")[0]+":latest"):
        with pytest.raises(proxy.BoundaryError):
            call("rollback", namespace="ns", expectedImage=invalid)


def test_catalog_public_revision_and_endpoint_are_bound():
    import hashlib
    tenant = "personal-00000000-0000-4000-8000-000000000001"
    ref = tenant + "/eclipse/eclipse-thread.v1"
    name = "catalog-" + hashlib.sha256(ref.encode()).hexdigest()[:24]
    label = tenant + "-" + name
    endpoint = "https://" + label[:54].rstrip("-") + "-" + hashlib.sha256(label.encode()).hexdigest()[:8] + ".apps.re8ch.com"
    image = "workload-images.service.re8ch.com/re8ch/workloads/" + ref + "@sha256:" + "2"*64
    args = dict(slug="thread",scope="personal",action="expose",namespace="tenant-default",expectedImage=image)
    result = dict(serviceRef=ref, namespace="tenant-default", ready=True, applied=True,
                  endpoint=endpoint, name=name, revision=dict(image=image))
    def call(url, body):
        assert url=="https://db-rw.re8ch.com/catalog/v1/workloads/expose"
        assert body==dict(namespace="tenant-default",expectedImage=image,serviceRef=ref)
        return result
    assert proxy.catalog_lifecycle(call,ref,args)["endpoint"]==endpoint
    for change in (dict(name="foreign"),dict(endpoint="https://another.apps.re8ch.com"),
                   dict(ready=False),dict(revision=dict(image="other")),dict(applied=False)):
        with pytest.raises(proxy.BoundaryError):
            proxy.catalog_lifecycle(lambda *_: dict(result,**change),ref,args)
    with pytest.raises(proxy.BoundaryError):
        proxy.catalog_lifecycle(call,ref,dict(args,runtime="managed"))


def test_catalog_build_failure_redacts_arbitrary_detail():
    ref="org/demo/app"
    args=dict(action="build_status",operationId="op_"+"0"*32)
    for detail in ("verify","unsafe"):
        row=dict(serviceRef=ref,state="Failed",stage=detail,reason="RuntimeError",message="private")
        reply=proxy.catalog_lifecycle(lambda *_: row,ref,args)
        assert "private" not in json.dumps(reply) and "unsafe" not in json.dumps(reply)
        assert reply["reason"]=="RuntimeError"
        assert ("stage" in reply)==(detail=="verify")


def test_device_rotation_durable_before_retirement(tmp_path, monkeypatch):
    monkeypatch.setattr(proxy, 'DEVICE_ROOT', tmp_path)
    monkeypatch.setenv('RE8CH_AGENT_USER_ID', USER)
    monkeypatch.setenv('RE8CH_AGENT_RUNTIME_UID', RUNTIME)
    monkeypatch.setenv('USERHUB_PASSWORD', 'fixture')
    monkeypatch.setattr(proxy, 'device_login', lambda *args, seed: None)
    binding = f'centurion:v1:{USER}:{RUNTIME}'.encode()
    ids = iter([USER, RUNTIME])
    revoked = []

    def rpc(params):
        if params['p_action'] == 'request':
            return dict(state='pending', keyId=next(ids), validUntil=params['p_until'])
        assert params['p_action'] == 'revoke'
        stored = proxy.load_keys(binding)
        assert stored['active']['keyId'] == RUNTIME and stored['retiring'] == USER
        revoked.append(params['p_key'])
        if len(revoked) == 1:
            raise TimeoutError()
        return dict(state='revoked', keyId=USER)

    proxy.enrollment('request', rpc)
    proxy.enrollment('verify', rpc)
    proxy.enrollment('request', rpc)
    with monkeypatch.context() as patch:
        def fail_write(*args):
            raise OSError('disk full')
        patch.setattr(proxy, 'save_keys', fail_write)
        with pytest.raises(OSError):
            proxy.enrollment('verify', rpc)
    assert not revoked and proxy.load_keys(binding)['active']['keyId'] == USER
    with pytest.raises(TimeoutError):
        proxy.enrollment('verify', rpc)
    assert proxy.enrollment('verify', rpc)['keyId'] == RUNTIME
    assert revoked == [USER, USER]
    assert 'retiring' not in proxy.load_keys(binding)


def test_catalog_uses_caller_identity_and_direct_biziops_transport(servers, monkeypatch):
    url, instance = servers
    endpoint = url + '-catalog'
    monkeypatch.setenv('CENTURION_NATIVE', '1')
    monkeypatch.setenv('CENTURION_LOGIN_SOURCE', 'userhub')
    monkeypatch.setenv('CENTURION_TOOL_SERVICE', 'product')
    assert proxy.CATALOG_UPSTREAM == 'https://db-rw.re8ch.com/catalog/v1/mcp'
    monkeypatch.setattr(proxy, 'NATIVE_UPSTREAM', 'https://legacy.invalid/tenant-plugin/mcp')
    monkeypatch.setattr(proxy, 'CATALOG_UPSTREAM', proxy.UPSTREAM.replace('/tenant-native/mcp','/catalog/v1/mcp'))
    monkeypatch.setattr(proxy, 'sealed_session', lambda: ('fixture-user', '', 're8ch'))
    Upstream.mode = 'catalog'
    page = json.load(call(endpoint))['result']
    assert [tool['name'] for tool in page['tools']] == ['oas_future_service']
    assert page['nextCursor'] == 'more'
    assert ('catalog', 'own-agent-session') in instance.sessions
    assert ('re8ch', 'own-agent-session') not in instance.sessions
    def invoke(name):
        msg = dict(jsonrpc='2.0', id=2, method='tools/call', params=dict(name=name, arguments={'value': 2}))
        req = urllib.request.Request(endpoint, data=json.dumps(msg).encode(),
            headers={'Content-Type': 'application/json', 'Mcp-Session-Id': 'own-agent-session'})
        with urllib.request.urlopen(req, timeout=3) as response:
            return json.load(response)['result']
    assert invoke('oas_future_service')['content'][0]['text'] == 'verified'
    assert Upstream.calls[-1]['headers']['Authorization'] == 'Bearer fixture-user'
    assert 'X-RE8CH-Tenant' not in Upstream.calls[-1]['headers']
    assert Upstream.calls[-1]['body']['params']['arguments'] == {'value': 2}
    with pytest.raises(urllib.error.HTTPError) as exc:
        invoke('tenant_kubernetes_apply')
    assert exc.value.code == 403
    assert [request['path'] for request in Upstream.calls] == ['/catalog/v1/mcp'] * 2


def test_catalog_rejects_batch():
    with pytest.raises(proxy.ToolNotGranted):
        proxy.catalog_message(b'[{"jsonrpc":"2.0","method":"tools/list"}]')


@pytest.mark.parametrize("sender,body,expected", [
    ("owner", ORDER, "private"), ("someone", ORDER, "ordinary"),
    ("someone", "hello", "ordinary"), ("owner", "hello", "chat"), ("owner", ORDER.replace("v1", "v2"), "invalid"),
    ("owner", ORDER, "exhausted")
])
def test_private_subscription_is_only_for_the_owner(monkeypatch, sender, body, expected):
    import hashlib
    import io
    monkeypatch.setenv("CENTURION_OWNER_WORK", "chatgpt-account")
    monkeypatch.setenv("CENTURION_WORK_SENDER_SHA256", hashlib.sha256(b"owner").hexdigest())
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-zenith")
    monkeypatch.setenv("CENTURION_SOURCE_REVISION", "a"*40)
    monkeypatch.setattr(proxy, "sealed_session", lambda: ("private-bearer", "", "re8ch"))
    monkeypatch.setattr(proxy, "require_re8ch", lambda *_: None)
    monkeypatch.setattr(proxy, "WORKING", threading.Event())
    calls = []
    def private(event):
        assert proxy.WORKING.is_set()
        assert event["task_ref"] == "centurion-work"
        calls.append("private")
        if expected == "exhausted":
            raise urllib.error.HTTPError("owner-work", 429, "quota", {}, None)
        return dict(event_id=event["event_id"], status="completed", task_result="READY", publicReply="ok")
    monkeypatch.setattr(proxy, "owner_request", private)
    def chat(message):
        assert message["owner"] is True and not proxy.WORKING.is_set()
        calls.append("chat")
        ref = hashlib.sha256((message["routeRef"] + "/" + message["messageRef"]).encode()).hexdigest()
        return dict(event_id="inbox-" + ref, status="completed", publicReply="ok", tools=[])
    monkeypatch.setattr(proxy, "peer_request", chat)
    class Client:
        def open(self, request, timeout):
            name = request.full_url.split("/")[-1]
            calls.append(name)
            result = {"operationId": "op", "result": {"accepted": True}}
            if name == "event":
                event = json.loads(request.data)
                assert event["task_ref"] == "centurion-inbox"
                result = dict(event_id=event["event_id"], status="completed", publicReply="ok")
            elif name == "list":
                result["result"]["messages"] = [dict(routeRef="direct:centurion-zenith", messageRef="msg_1",
                                                      threadRef="t", sender=sender, body=body)]
            return io.BytesIO(json.dumps(result).encode())
    if expected == "exhausted":
        with pytest.raises(urllib.error.HTTPError) as err:
            proxy.poll_inbox(Client())
        assert err.value.code == 429 and "ack" not in calls
    else:
        assert proxy.poll_inbox(Client()) == ("rejected" if expected == "invalid" else "delivered")
        assert calls.count("ack") == 1
    assert calls.count("private") == int(expected in ("private", "exhausted"))
    assert calls.count("event") == int(expected == "ordinary")
    assert calls.count("chat") == int(expected == "chat")


@pytest.mark.parametrize("mode", ["chatgpt-account", "gateway"])
def test_owner_socket_uses_private_transport(tmp_path, monkeypatch, mode):
    import socketserver
    import tempfile
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "centurion-zenith")
    event = dict(task_ref="centurion-work", source_repository="8iops/agent-gitops", event_id="e")
    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            assert self.path == "/event"
            assert json.loads(self.rfile.read(int(self.headers["Content-Length"]))) == event
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(dict(event_id="e", model_auth=mode)).encode())
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        path = tmp + "/owner.sock"
        monkeypatch.setattr(proxy, "OWNER_WORK_SOCKET", path)
        with socketserver.UnixStreamServer(path, Receiver) as server:
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            if mode == "gateway":
                with pytest.raises(proxy.BoundaryError):
                    proxy.owner_request(event)
            else:
                assert proxy.owner_request(event)["event_id"] == "e"
            worker.join(2)
            assert not worker.is_alive()
    with pytest.raises(proxy.BoundaryError):
        proxy.owner_request(dict(event, task_ref="centurion-inbox"))


@pytest.mark.parametrize('method,code,count', [
    ('initialize',401,2), ('tools/list',401,2), ('tools/call',401,1), ('tools/list',403,1)])
def test_userhub_refresh_once(monkeypatch, method, code, count):
    from unittest.mock import Mock
    for key, value in [('NATIVE','1'), ('TOOL_SERVICE','product'), ('LOGIN_SOURCE','userhub')]:
        monkeypatch.setenv('CENTURION_'+key, value)
    monkeypatch.setattr(proxy, '_password_lease', ('agent',USER,0,'old'))
    monkeypatch.setattr(proxy, '_password_refresh_after', 0)
    monkeypatch.setattr(proxy, 'sealed_session', Mock(side_effect=[('old','','re8ch'), ('fresh','','re8ch')]))
    instance = proxy.Proxy()
    instance.transport.open = Mock(side_effect=urllib.error.HTTPError('local',code,'',{},None))
    data = json.dumps(dict(jsonrpc='2.0', id=1, method=method, params=dict(name='oas_example'))).encode()
    with pytest.raises(urllib.error.HTTPError):
        instance.request('POST',data,{},'catalog')
    assert instance.transport.open.call_count == count
    assert (proxy._password_lease is None) == (code == 401)
    if count == 2:
        assert instance.transport.open.call_args.args[0].get_header('Authorization') == 'Bearer fresh'
