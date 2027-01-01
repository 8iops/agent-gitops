"""Single-agent loopback Responses relay; model credentials stay root-private."""
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
import math
from email.utils import parsedate_to_datetime
import urllib.error
import urllib.request
import uuid

from controlled_endpoint import FixedHTTPSHandler, MODEL_HOST, lease

UPSTREAM = 'https://litellm.service.re8ch.com/v1/responses'
MAX_BODY = 8 * 1024 * 1024
MAX_EVENT = 16 * 1024 * 1024
MODEL_NAME = re.compile(r'[A-Za-z0-9_.:/-]{1,64}')
UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')


def credential():
    if os.geteuid() != 0:
        raise ValueError('root model authority required')
    return _credential(owner_uid=0)


def _credential(owner_uid=0):
    uid, user = os.getenv('RE8CH_AGENT_RUNTIME_UID', ''), os.getenv('RE8CH_AGENT_USER_ID', '')
    if not UUID.fullmatch(uid) or not UUID.fullmatch(user):
        raise ValueError('exact model custody identity required')
    path = os.getenv('RE8CH_MODEL_CREDENTIAL_FILE', '')
    if not Path(path).is_absolute():
        raise ValueError('private model custody file required')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner_uid or stat.S_IMODE(info.st_mode) not in (0o400, 0o600):
            raise ValueError('private model custody owner or mode differs')
        raw = file.read(32769)
    if len(raw) > 32768:
        raise ValueError('model custody exceeds boundary')
    session_file = os.getenv('RE8CH_AGENT_SESSION_FILE', '/root/.re8ch/session.json')
    if not Path(session_file).is_absolute():
        raise ValueError('fixed private session metadata required')
    fd = os.open(session_file, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner_uid or stat.S_IMODE(info.st_mode) not in (0o400, 0o600):
            raise ValueError('session metadata custody differs')
        session_raw = file.read(32769)
    if len(session_raw) > 32768:
        raise ValueError('session metadata exceeds boundary')
    return validate_binding(raw, session_raw, uid, user)


def validate_binding(raw, session_raw, uid, user):
    v = json.loads(raw)
    if set(v) != {'apiKey', 'expiresAt', 'runtimeUID', 'userId', 'organizationRef', 'custodyRef', 'authorizationId'} or v['runtimeUID'] != uid or v['userId'] != user or v['organizationRef'] != 're8ch' or v['custodyRef'] != 'credential://agent-model/' + uid:
        raise ValueError('model custody binding differs')
    if not isinstance(v['authorizationId'], str) or not UUID.fullmatch(v['authorizationId']):
        raise ValueError('immutable model authorization required')
    metadata = json.loads(session_raw)
    scope = metadata.get('managedScope') or {}
    session_expiry = dt.datetime.fromisoformat(metadata['expiresAt'].replace('Z', '+00:00'))
    if (metadata.get('runtimeUID') != uid or metadata.get('userId') != user
            or metadata.get('organizationRef') != 're8ch' or metadata.get('custodyRef') != 'credential://agent-session/' + uid
            or scope.get('authorizationId') != v['authorizationId'] or scope.get('runtimeUID') != uid or scope.get('userId') != user
            or session_expiry.tzinfo is None or session_expiry <= dt.datetime.now(dt.timezone.utc)):
        raise ValueError('active own session metadata required for model admission')
    # Never access the UserHub session/token field or forward it to the model.
    key = v['apiKey']
    if not isinstance(key, str) or not 16 <= len(key) <= 16384 or any(c.isspace() for c in key):
        raise ValueError('scoped model credential required')
    expiry = dt.datetime.fromisoformat(v['expiresAt'].replace('Z', '+00:00'))
    cutoff = dt.datetime.fromisoformat(os.environ['AGENT_TOWN_COLLEAGUE_EXPIRES_AT'].replace('Z', '+00:00'))
    now = dt.datetime.now(dt.timezone.utc)
    if expiry.tzinfo is None or cutoff.tzinfo is None or expiry > cutoff or min(expiry, cutoff) <= now:
        raise ValueError('model grant expired or exceeds inference cutoff')
    return key, min(expiry, session_expiry, cutoff), v['authorizationId']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def retry_seconds(header, fallback):
    value = (header or '').strip()
    if re.fullmatch(r'[0-9]{1,10}', value):
        return max(1, int(value))
    try:
        deadline = parsedate_to_datetime(value)
        if deadline.tzinfo:
            return max(1, math.ceil(deadline.timestamp() - time.time()))
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return fallback


class Served:
    """Counts answers by the deployment the gateway names, for this process only."""
    def __init__(self):
        self.lock, self.boot, self.models = threading.Lock(), uuid.uuid4().hex, {}

    def add(self, name):
        # Without the header the deployment is unknown. Never guess it from the route.
        name = name if isinstance(name, str) and MODEL_NAME.fullmatch(name) else 'unknown'
        with self.lock:
            if name in self.models or len(self.models) < 16:
                self.models[name] = self.models.get(name, 0) + 1

    def snapshot(self):
        with self.lock:
            return dict(boot=self.boot, models=dict(self.models))


SERVED = Served()


def direct_service():
    return os.getenv("CENTURION_NATIVE") == "1" and os.getenv("CENTURION_MODEL_SOURCE") == "litellm"


class Relay:
    def __init__(self):
        self.endpoint_file = os.environ['RE8CH_MODEL_ENDPOINT_FILE']
        self.model = os.environ.get('AGENT_TOWN_MODEL_ROUTE', os.environ.get('AGENT_TOWN_MODEL', 'ruiqi/gpt-6.1-sol'))
        if self.model not in {'ruiqi/gpt-5.6-sol', 'ruiqi/gpt-6.1-sol', 'ruiqi/gpt-6.2-sol', 'ruiqi/gpt-6.2-astra'}:
            raise ValueError('selected organization model route required')
        self.transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(), FixedHTTPSHandler(MODEL_HOST, self.endpoint_file))
        self.exhausted = threading.Event()
        self.lock = threading.Lock()
        self.retry_at = 0
        self.backoff = 1

    def admission(self):
        _, native_expiry = lease(self.endpoint_file, MODEL_HOST)
        key, credential_expiry, authorization = credential()
        return key, min(native_expiry, credential_expiry), authorization

    def request(self, body):
        if self.exhausted.is_set():
            raise ValueError('model budget admission stopped')
        with self.lock:
            remaining = math.ceil(self.retry_at - time.monotonic())
            if remaining > 0:
                raise urllib.error.HTTPError(UPSTREAM, 429, 'rate limited',
                                             {'Retry-After': str(remaining)}, None)
        key, admission, authorization = self.admission()
        value = json.loads(body)
        if not isinstance(value, dict) or value.get('model') not in (self.model, self.model.removeprefix('ruiqi/')) or ('store' in value and value['store'] is not False):
            raise ValueError('selected Responses model and store:false required')
        value['model'] = self.model
        value['store'] = False
        body = json.dumps(value, separators=(',', ':')).encode()
        request = urllib.request.Request(UPSTREAM, data=body, method='POST', headers={
            'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream', 'Accept-Encoding': 'identity'})
        request.controlled_admission_deadline = admission
        try:
            response = self.transport.open(request, timeout=120)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                with self.lock:
                    delay = retry_seconds((e.headers or {}).get('Retry-After'), self.backoff)
                    self.retry_at = max(self.retry_at, time.monotonic() + delay)
                    self.backoff = min(60, self.backoff * 2)
                    e.hdrs = {'Retry-After': str(delay)}
            if e.code == 402 and not direct_service():
                self.exhausted.set()
            e.close()
            raise
        if response.headers.get_content_type() not in ('application/json', 'text/event-stream'):
            response.close(); raise ValueError('unsupported model response')
        with self.lock:
            self.backoff = 1
        SERVED.add(response.headers.get('x-litellm-model-name'))
        return response, key, min(admission, getattr(response, 'controlled_expires_at', admission)), authorization


def stream_payload(event):
    payload = b'\n'.join(line[5:].lstrip(b' ') for line in event.split(b'\n')
                         if line.startswith(b'data:'))
    if not payload.strip().startswith(b'{'):
        return None
    try:
        return json.loads(payload)
    except (ValueError, RecursionError):
        return None


def stream_failure(value):
    """Interpret error envelopes only, never model output or quoted text."""
    if not isinstance(value, dict) or value.get('type') not in (None, 'error') or not value.get('error'):
        return None
    detail = json.dumps(value['error']).lower()
    if re.search(r'\bno[ _]+credits[ _]+remaining\b|insufficient_quota|credit_balance_exhausted|budget_?(?:exceeded|exhausted)|'
                 r'insufficient (?:credits|balance)|payment[ _]required|(?:http|status(?:_code)?)[^0-9]{0,12}402', detail):
        return dict(code='insufficient_quota', message='Provider credit or budget exhausted (insufficient_quota).')
    if re.search(r'\b429\b|rate[ _]limit', detail):
        return dict(code='rate_limit_exceeded', message='Provider rate limited.')
    # Existing typed Responses errors keep their established protocol and semantics.
    # For a bare error, preserve known terminal/provider-policy codes, not raw text.
    if value.get('type') == 'error':
        return None
    code = value['error'].get('code') if isinstance(value['error'], dict) else None
    if isinstance(code, str) and code in {
        'invalid_prompt', 'misalignment_policy_violation', 'content_filter',
        'policy_capacity_unavailable', 'server_is_overloaded', 'usage_not_included',
    }:
        return dict(code=code, message='Provider request did not complete.')
    return dict(code='server_error', message='Provider stream failed.')


def handler(relay):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def error(self, status, *, upstream_missing=False, retry_after=None):
            detail = {'message': 'model relay admission unavailable', 'type': 'model_relay_boundary'}
            if upstream_missing:
                detail.update(code='model_upstream_not_found', message='model upstream returned 404')
            body = json.dumps({'error': detail}).encode()
            self.send_response(status); self.send_header('Content-Type', 'application/json')
            if status == 429:
                self.send_header('Retry-After', str(retry_seconds(retry_after, 1)))
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path != '/served':
                self.error(404); return
            body = json.dumps(SERVED.snapshot()).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_POST(self):
            response = None
            try:
                if self.path != '/v1/responses' or self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json':
                    self.error(400); return
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= MAX_BODY:
                    self.error(413); return
                body = self.rfile.read(size)
                if len(body) != size:
                    self.error(400); return
                response, key, deadline, authorization = relay.request(body)
            except urllib.error.HTTPError as e:
                self.error(e.code if e.code in (400, 401, 402, 403, 404, 429) else 502,
                           upstream_missing=e.code == 404, retry_after=(e.headers or {}).get('Retry-After'))
                return
            except Exception:
                self.error(503); return
            try:
                is_sse = response.headers.get_content_type() == 'text/event-stream'
                self.send_response(response.status)
                self.send_header('Content-Type', response.headers.get('Content-Type'))
                self.send_header('Connection', 'close'); self.end_headers(); self.close_connection = True
                if not is_sse:
                    raw = response.read(MAX_EVENT + 1)
                    _, _, current_authorization = relay.admission()
                    if dt.datetime.now(dt.timezone.utc) >= deadline or current_authorization != authorization: raise ValueError('original model admission ended')
                    if len(raw) > MAX_EVENT: raise ValueError('model response exceeds boundary')
                    self.wfile.write(raw.replace(key.encode(), b'[credential withheld]')); return
                event = bytearray()
                last_sequence = -1
                while True:
                    line = response.readline(MAX_EVENT + 1)
                    if not line:
                        if event: raise ValueError('incomplete model event')
                        break
                    event.extend(line)
                    if len(event) > MAX_EVENT: raise ValueError('model event exceeds boundary')
                    if line in (b'\n', b'\r\n'):
                        _, _, current_authorization = relay.admission()
                        if dt.datetime.now(dt.timezone.utc) >= deadline or current_authorization != authorization: raise ValueError('original model admission ended')
                        payload = stream_payload(event)
                        sequence = payload.get('sequence_number') if isinstance(payload, dict) else None
                        error = stream_failure(payload)
                        if error:
                            if error['code'] == 'insufficient_quota' and not direct_service():
                                relay.exhausted.set()
                            # Codex 0.174 accepts a minimal response.error envelope;
                            # keep sequence numbers monotonic without inventing a response ID.
                            next_sequence = max(last_sequence + 1, sequence if type(sequence) is int and 0 <= sequence < 2**31 else 0)
                            failure = dict(type='response.failed', sequence_number=next_sequence,
                                           response=dict(status='failed', error=error))
                            self.wfile.write(b'event: response.failed\ndata: ' + json.dumps(failure).encode() + b'\n\n')
                            self.wfile.flush()
                            return
                        if type(sequence) is int and 0 <= sequence < 2**31:
                            last_sequence = max(last_sequence, sequence)
                        self.wfile.write(bytes(event).replace(key.encode(), b'[credential withheld]'))
                        self.wfile.flush(); event.clear()
            except Exception:
                self.close_connection = True
            finally:
                response.close()
    return Handler


if __name__ == '__main__':
    if os.getenv('RE8CH_RELAY_UNIX') == '1':
        from private_relay import serve_root
        serve_root('model', handler(Relay()))
    else:
        ThreadingHTTPServer(('127.0.0.1', 8767), handler(Relay())).serve_forever()
