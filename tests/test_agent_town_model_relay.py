import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import urllib.error

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime/agent-town'))
SPEC = importlib.util.spec_from_file_location('model_relay', ROOT / 'runtime/agent-town/model_relay.py')
module = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(module)
USER = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
RUNTIME = '11111111-2222-3333-4444-555555555555'
AUTH = '22222222-3333-4444-5555-666666666666'


def custody(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'credential', lambda: module._credential(owner_uid=os.geteuid()))
    now = dt.datetime.now(dt.timezone.utc)
    value = {'apiKey': 'scoped-test-credential-never-print', 'expiresAt': (now + dt.timedelta(hours=1)).isoformat(),
             'runtimeUID': RUNTIME, 'userId': USER, 'organizationRef': 're8ch',
             'custodyRef': 'credential://agent-model/' + RUNTIME, 'authorizationId': AUTH}
    model = tmp_path / 'model.json'; model.write_text(json.dumps(value)); model.chmod(0o600)
    meta = {'runtimeUID': RUNTIME, 'userId': USER, 'organizationRef': 're8ch',
            'custodyRef': 'credential://agent-session/' + RUNTIME, 'expiresAt': (now + dt.timedelta(minutes=30)).isoformat(),
            'managedScope': {'authorizationId': AUTH, 'runtimeUID': RUNTIME, 'userId': USER, 'version': 3}}
    session = tmp_path / 'session.json'; session.write_text(json.dumps(meta)); session.chmod(0o600)
    for key, val in {'RE8CH_AGENT_RUNTIME_UID': RUNTIME, 'RE8CH_AGENT_USER_ID': USER,
                     'RE8CH_MODEL_CREDENTIAL_FILE': str(model), 'RE8CH_AGENT_SESSION_FILE': str(session),
                     'AGENT_TOWN_COLLEAGUE_EXPIRES_AT': (now + dt.timedelta(hours=2)).isoformat()}.items():
        monkeypatch.setenv(key, val)
    return model, value, session, meta


def test_model_admission_uses_same_grant_and_live_session_metadata(tmp_path, monkeypatch):
    model, value, session, meta = custody(tmp_path, monkeypatch)
    assert module.credential()[0] == value['apiKey']
    meta['managedScope']['version'] = 8; session.write_text(json.dumps(meta))
    assert module.credential()[0] == value['apiKey']
    meta['managedScope']['authorizationId'] = RUNTIME; session.write_text(json.dumps(meta))
    with pytest.raises(ValueError): module.credential()
    meta['managedScope']['authorizationId'] = AUTH
    meta['expiresAt'] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)).isoformat(); session.write_text(json.dumps(meta))
    with pytest.raises(ValueError): module.credential()
    session.unlink()
    with pytest.raises(OSError): module.credential()


def test_model_credential_cannot_extend_cutoff_or_weaken_private_file(tmp_path, monkeypatch):
    model, value, _, _ = custody(tmp_path, monkeypatch)
    value['expiresAt'] = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)).isoformat(); model.write_text(json.dumps(value))
    with pytest.raises(ValueError): module.credential()
    model, value, _, _ = custody(tmp_path, monkeypatch); model.chmod(0o644)
    with pytest.raises(ValueError): module.credential()
    model.chmod(0o600); alias = tmp_path / 'alias'; alias.symlink_to(model); monkeypatch.setenv('RE8CH_MODEL_CREDENTIAL_FILE', str(alias))
    with pytest.raises(OSError): module.credential()


def test_model_402_stops_new_admissions_without_retry_or_key_fallback(monkeypatch):
    monkeypatch.setenv('RE8CH_MODEL_ENDPOINT_FILE', '/private/model-endpoint.json')
    monkeypatch.setattr(module, 'lease', lambda *a: ({}, dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=90)))
    monkeypatch.setattr(module, 'credential', lambda: ('scoped-test-credential-never-print', dt.datetime.now(dt.timezone.utc)+dt.timedelta(minutes=30), AUTH))
    relay = module.Relay(); calls = []
    class Transport:
        def open(self, request, **kwargs):
            calls.append(request)
            raise urllib.error.HTTPError(module.UPSTREAM, 402, 'budget', {}, io.BytesIO(b''))
    relay.transport = Transport()
    body = json.dumps({'model': relay.model, 'store': False, 'input': 'bounded task'}).encode()
    with pytest.raises(urllib.error.HTTPError): relay.request(body)
    with pytest.raises(ValueError): relay.request(body)
    assert len(calls) == 1 and calls[0].full_url == module.UPSTREAM
    assert calls[0].get_header('Authorization') == 'Bearer scoped-test-credential-never-print'


@pytest.mark.parametrize('value', [{'model': 'other', 'store': False}, {'model': 'ruiqi/gpt-6.1-sol', 'store': True}])
def test_model_relay_rejects_unselected_route_or_response_storage(monkeypatch, value):
    monkeypatch.setenv('RE8CH_MODEL_ENDPOINT_FILE', '/private/model-endpoint.json')
    monkeypatch.setattr(module, 'lease', lambda *a: ({}, dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=90))); monkeypatch.setattr(module, 'credential', lambda: ('synthetic', dt.datetime.now(dt.timezone.utc)+dt.timedelta(minutes=30), AUTH))
    with pytest.raises(ValueError): module.Relay().request(json.dumps(value).encode())


def test_model_authority_rejects_nonroot_launch():
    if os.geteuid() != 0:
        with pytest.raises(ValueError): module.credential()


def test_model_request_captures_original_grant_and_native_dial_deadline(monkeypatch):
    from email.message import Message
    now = dt.datetime.now(dt.timezone.utc); grant = now + dt.timedelta(seconds=40); dial = now + dt.timedelta(seconds=15)
    monkeypatch.setenv('RE8CH_MODEL_ENDPOINT_FILE', '/private/model-endpoint.json')
    monkeypatch.setattr(module, 'lease', lambda *a: ({}, now + dt.timedelta(seconds=90)))
    monkeypatch.setattr(module, 'credential', lambda: ('synthetic-model-key', grant, AUTH))
    relay = module.Relay(); seen = []
    class Response:
        controlled_expires_at = dial
        headers = Message()
        headers['Content-Type'] = 'application/json'
    class Transport:
        def open(self, request, **kwargs): seen.append(request); return Response()
    relay.transport = Transport()
    _, _, deadline, authorization = relay.request(json.dumps({'model': relay.model}).encode())
    assert seen[0].controlled_admission_deadline == grant and deadline == dial and authorization == AUTH
    assert json.loads(seen[0].data)['store'] is False


def test_official_model_id_maps_only_to_its_selected_organization_route(monkeypatch):
    from email.message import Message
    now=dt.datetime.now(dt.timezone.utc)
    monkeypatch.setenv('RE8CH_MODEL_ENDPOINT_FILE','/private/model-endpoint.json')
    monkeypatch.setattr(module,'lease',lambda *a:({},now+dt.timedelta(seconds=90)))
    monkeypatch.setattr(module,'credential',lambda:('synthetic-model-key',now+dt.timedelta(seconds=60),AUTH))
    relay=module.Relay();requests=[]
    class Response:
        headers=Message();headers['Content-Type']='application/json'
    class Transport:
        def open(self,request,**kwargs):requests.append(request);return Response()
    relay.transport=Transport()
    relay.request(json.dumps({'model':'gpt-6.1-sol'}).encode())
    assert json.loads(requests[0].data)['model']=='ruiqi/gpt-6.1-sol'
    with pytest.raises(ValueError):relay.request(json.dumps({'model':'gpt-6.2-astra'}).encode())


@pytest.mark.parametrize('upstream,returned', [(404, 404), (402, 402), (500, 502)])
def test_response_relay_preserves_upstream_not_found_without_body_or_retry(upstream, returned):
    calls = []

    class Relay:
        def request(self, body):
            calls.append(body)
            raise urllib.error.HTTPError(module.UPSTREAM, upstream, 'private detail',
                                         {'X-Debug': 'private'}, io.BytesIO(b'private payload'))

    wire = io.BytesIO()

    class Connection:
        def makefile(self, mode, *args):
            return io.BytesIO(b'POST /v1/responses HTTP/1.0\r\nContent-Type: application/json\r\n'
                              b'Content-Length: 2\r\n\r\n{}')

        def sendall(self, data):
            wire.write(data)

    module.handler(Relay())(Connection(), ('localhost', 0), None)
    headers, body = wire.getvalue().split(b'\r\n\r\n', 1)
    assert int(headers.split()[1]) == returned
    assert b'private' not in wire.getvalue()
    assert calls == [b'{}']
    error = json.loads(body)['error']
    assert error.get('code') == ('model_upstream_not_found' if upstream == 404 else None)


@pytest.mark.parametrize('detail,code,direct', [
    ('No credits remaining', 'insufficient_quota', True),
    ('No credits remaining', 'insufficient_quota', False),
    ('credit_balance_exhausted', 'insufficient_quota', True),
    ('HTTP 429 rate limited', 'rate_limit_exceeded', False),
    ('invalid request', 'server_error', False),
    (None, None, False),
])
def test_partial_stream_boundary(monkeypatch, detail, code, direct):
    from email.message import Message
    import threading
    monkeypatch.setenv('CENTURION_NATIVE', '1')
    monkeypatch.setenv('CENTURION_MODEL_SOURCE', 'litellm' if direct else 'gateway')
    prefix = b'data: {"type":"response.output_text.delta","delta":"no credits remaining","sequence_number":7}\n\n'
    tail = b'data: {"type":"response.completed"}\n\ndata: [DONE]\n\n'
    error = b'data: {"error":\r\ndata: {"message":"' + str(detail).encode() + b' Bearer PRIVATE_FIXTURE"}}\r\n\r\n'
    stream = io.BytesIO(prefix + (error if detail else b'') + tail)
    stream.status = 200
    stream.headers = Message()
    stream.headers['Content-Type'] = 'text/event-stream'
    wire = io.BytesIO()

    class FakeRelay:
        exhausted = threading.Event()

        def admission(self):
            return 'dummy-key', dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1), AUTH

        def request(self, body):
            return stream, *self.admission()

    class Connection:
        def makefile(self, mode, *args):
            return io.BytesIO(b'POST /v1/responses HTTP/1.0\r\nContent-Type: application/json\r\n'
                              b'Content-Length: 2\r\n\r\n{}')

        def sendall(self, data):
            wire.write(data)

    module.handler(FakeRelay())(Connection(), ('localhost', 0), None)
    body = wire.getvalue().split(b'\r\n\r\n', 1)[1]
    assert stream.closed and body.startswith(prefix)
    assert FakeRelay.exhausted.is_set() == (code == 'insufficient_quota' and not direct)
    if not detail:
        assert body == prefix + tail
        return
    assert b'PRIVATE_FIXTURE' not in body and b'response.completed' not in body
    event, data, end = body[len(prefix):].split(b'\n', 2)
    assert event == b'event: response.failed' and end == b'\n'
    failure = json.loads(data.removeprefix(b'data: '))
    assert failure['type'] == 'response.failed' and failure['response']['status'] == 'failed'
    assert failure['response']['error']['code'] == code
    assert failure['sequence_number'] == 8


def test_bare_policy_error_keeps_recognized_code_without_provider_details():
    failure = module.stream_failure({'error': {'code': 'misalignment_policy_violation',
                                               'message': 'PRIVATE_FIXTURE'}})
    assert failure['code'] == 'misalignment_policy_violation'
    assert 'PRIVATE_FIXTURE' not in json.dumps(failure)
    typed = {'type': 'error', 'error': {'code': 'misalignment_policy_violation',
                                      'message': 'terminal policy error'}}
    assert module.stream_failure(typed) is None
