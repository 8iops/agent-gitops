"""Identity-scoped loopback MCP transport. Credential custody remains private."""
import base64
import hashlib
import http.client
import hmac
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from product.github_apps import owner_identity as worker_identity
from pathlib import Path
import re
import socket
import stat
import struct
import threading
import time
import urllib.error
import urllib.request
import urllib.parse

UPSTREAM = 'https://tools.service.re8ch.com/tenant-native/mcp'
# The native ToolHive session adapter drops tenant assertions. The published
# plugin endpoint sends them directly to tenant-api for every request.
NATIVE_UPSTREAM = 'https://tools.service.re8ch.com/tenant-plugin/mcp'
CATALOG_UPSTREAM = 'https://db-rw.re8ch.com/catalog/v1/mcp'
PRODUCT_UPSTREAM = 'https://eighti.service.re8ch.com/mcp'
EIGHTI_UPSTREAM = 'https://tools.service.re8ch.com/8iops/mcp'
ISSUER = 'https://db-rw.re8ch.com/auth/v1'
CONTEXT_PATHS = {'/mcp': 'admin', '/mcp-tenant': 're8ch'}
NATIVE_ROOT = Path('/tools')
MAX_BODY = 1024 * 1024
MAX_RESPONSE = 16 * 1024 * 1024
UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
METHODS = frozenset({'initialize', 'ping', 'tools/list', 'tools/call',
    'notifications/initialized', 'notifications/cancelled', 'resources/list',
    'resources/templates/list', 'resources/read', 'resources/subscribe',
    'resources/unsubscribe', 'prompts/list', 'prompts/get'})

class BoundaryError(ValueError):
    pass

class ToolNotGranted(BoundaryError):
    pass


DIRECTORY_READS = {
    "product": ("agent_directory_list", "agent_session_describe", "dynamic_skill_search", "dynamic_skill_load"),
    "eighti": ("oas_list_agents", "oas_list_catalog"),
}


class UnknownSession(BoundaryError):
    pass

class ResponseBoundaryError(BoundaryError):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# The UserHub proof does not replace the independently authorized tool bearer.
_device_lock = threading.Lock()
_device_lease = None


def _userhub(action, payload):
    url = 'https://api.re8ch.com/auth/v2/agent-session/key/' + action
    request = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={'Content-Type': 'application/json'})
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with transport.open(request, timeout=6) as response:
        raw = response.read(2049)
        if response.status != 200 or len(raw) > 2048:
            raise BoundaryError('invalid UserHub response')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise BoundaryError('invalid UserHub response')
    return result


def device_login(generation, key_id, user, uid, *, seed=None):
    global _device_lease
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not all(isinstance(v, str) and UUID.fullmatch(v) for v in (key_id, user, uid)):
        raise BoundaryError('invalid UserHub key binding')
    binding = (generation, key_id, user, uid)
    with _device_lock:
        if _device_lease and _device_lease[0] == binding and time.monotonic() < _device_lease[1]:
            return
        _device_lease = None
        if seed is None:
            with (generation / 'device.seed').open('rb') as stream:
                seed = stream.read(33)
        key = Ed25519PrivateKey.from_private_bytes(seed)
        start = time.monotonic()
        challenge = _userhub('challenge', {'keyId': key_id}).get('challenge')
        prefix = f'userhub:centurion:re8ch:v1:{key_id}:{user}:{uid}:'
        if (not isinstance(challenge, str) or not challenge.startswith(prefix)
                or not UUID.fullmatch(challenge[len(prefix):])):
            raise BoundaryError('UserHub challenge binding differs')
        signature = base64.urlsafe_b64encode(key.sign(challenge.encode())).rstrip(b'=').decode()
        session = _userhub('login', dict(keyId=key_id, challenge=challenge, signature=signature))
        token = session.get('accessToken')
        if (session.get('scope') != 'agent:identity' or session.get('audience') != 'centurion'
                or not isinstance(token, str) or not re.fullmatch('[a-zA-Z0-9_-]{43}', token)
                or not isinstance(session.get('expiresAt'), str)):
            raise BoundaryError('invalid UserHub identity lease')
        expiry = dt.datetime.fromisoformat(session['expiresAt'].replace('Z', '+00:00'))
        now = dt.datetime.now(dt.timezone.utc)
        if not expiry.tzinfo or not 10 < (expiry - now).total_seconds() <= 300:
            raise BoundaryError('invalid UserHub identity lifetime')
        # Never persist or forward the opaque identity token to MCP.
        _device_lease = binding, start + (expiry - now).total_seconds() - 10


_password_lock = threading.Lock()
_password_lease = None
_password_refresh_after = 0


def expire_rejected_lease(access):
    global _password_lease, _password_refresh_after
    with _password_lock:
        now = time.monotonic()
        if not _password_lease or _password_lease[3] != access or now < _password_refresh_after:
            return False
        _password_lease = None
        _password_refresh_after = now + 60
        return True


def require_re8ch(transport, token, initialize=False):
    def rpc(name, body):
        request = urllib.request.Request(
            'https://db-rw.re8ch.com/identity/rest/v1/rpc/' + name,
            data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/json', 'Accept': 'application/json'})
        with transport.open(request, timeout=10) as response:
            return json.loads(response.read(65536))

    rows = rpc('my_tenant_runtime_contexts', {})
    active = [row['tenant_ref'] for row in rows if row.get('is_active') is True]
    if active == ['re8ch']:
        return
    if (initialize and not active and any(row.get('tenant_ref') == 're8ch'
            and row.get('is_active') is False and row.get('tenant_role') in ('operator', 'viewer')
            for row in rows)):
        rpc('select_active_organization', {'p_tenant_ref': 're8ch'})
        return require_re8ch(transport, token)
    raise BoundaryError('active re8ch membership required')


def password_login(ref, user):
    global _password_lease
    if 'CENTURION_DEVICE_KEY_ID' in os.environ:
        raise BoundaryError('device login required')
    if not re.fullmatch(r'centurion-[a-z]+', ref) or not UUID.fullmatch(user):
        raise BoundaryError('invalid account')
    email = ref.removeprefix('centurion-') + '@re8ch.com'
    with _password_lock:
        if _password_lease and _password_lease[:2] == (ref, user) and _password_lease[2] > time.time() + 60:
            return _password_lease[3]
        _password_lease = None
        password = os.environ.get('USERHUB_PASSWORD')
        if not password:
            raise BoundaryError('missing account password')
        request = urllib.request.Request(ISSUER + '/token?grant_type=password',
            data=json.dumps(dict(email=email, password=password)).encode(),
            headers={'Content-Type': 'application/json'})
        transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        try:
            with transport.open(request, timeout=12) as response:
                data = json.loads(response.read(65537))
            if data['user']['id'] != user or data['user']['email'] != email:
                raise ValueError()
            expiry = int(data['expires_at'])
            if expiry <= time.time() + 60:
                raise ValueError()
            token = data['access_token']
            validate_bearer(token, user)
        except Exception:
            raise BoundaryError('UserHub password login failed') from None
        _password_lease = (ref, user, expiry, token)
        return token


def native_session(user, uid):
    choice = os.getenv('CENTURION_TOOL_ORGANIZATION')
    if choice not in ('re8ch', 'personal') or os.getenv('AGENT_TOWN_TENANT_ONLY') != '1':
        raise BoundaryError('native tenant tools not authorized')
    if os.getenv("CENTURION_LOGIN_SOURCE") == "userhub":
        if choice != "re8ch" or os.getenv("CENTURION_TOOL_SERVICE") != "product":
            raise BoundaryError("invalid UserHub service")
        return password_login(os.environ["AGENT_TOWN_AGENT_REF"], user), "", choice
    # Resolve a complete immutable Secret projection for each request.
    root = NATIVE_ROOT
    generation = (root / '..data').resolve(strict=True)
    if generation.parent != root:
        raise BoundaryError('invalid tool projection')
    with (generation / 'session.json').open('rb') as stream:
        raw = stream.read(32769)
    if len(raw) > 32768:
        raise BoundaryError('oversized tool projection')
    value = json.loads(raw)
    scope = value.get('managedScope') or {}
    if (value.get('agentRef') != os.environ['AGENT_TOWN_AGENT_REF']
            or scope.get('userId') != user or scope.get('runtimeUID') != uid
            or scope.get('authorizationId') != os.environ['RE8CH_AUTHORIZATION_ID']):
        raise BoundaryError('tool authorization binding differs')
    # Assertion only. The upstream verifies the bearer and active membership.
    tenant = 're8ch' if choice == 're8ch' else 'personal-' + user
    if 'CENTURION_DEVICE_KEY_ID' not in os.environ and 'USERHUB_PASSWORD' in os.environ:
        validate_metadata(value, user, uid, 're8ch')
        return password_login(value['agentRef'], user), '', tenant
    session = validate_session(value, user, uid, 're8ch', tenant)
    if 'CENTURION_DEVICE_KEY_ID' in os.environ:
        device_login(generation, os.environ['CENTURION_DEVICE_KEY_ID'], user, uid)
    return session


def sealed_session():
    """Read one complete private file; never read a caller-selected token/path."""
    user = os.environ.get('RE8CH_AGENT_USER_ID', '')
    uid = os.environ.get('RE8CH_AGENT_RUNTIME_UID', '')
    custody_org = os.environ.get('RE8CH_AGENT_CUSTODY_ORGANIZATION', '')
    organization = os.environ.get('RE8CH_MCP_ORGANIZATION', '')
    if not UUID.fullmatch(user) or not UUID.fullmatch(uid):
        raise BoundaryError('exact agent identity binding is required')
    if os.getenv('CENTURION_NATIVE') == '1':
        return native_session(user, uid)
    if not all(re.fullmatch(r'[a-z][a-z0-9-]{0,62}', v) for v in (custody_org, organization)):
        raise BoundaryError('reviewed custody and tool organizations are required')
    tenant_only = (os.getenv('AGENT_TOWN_AGENT_REF', '').startswith('town-test-')
                   or os.getenv('AGENT_TOWN_TENANT_ONLY') == '1')
    if custody_org != 're8ch' or organization != ('re8ch' if tenant_only else 'admin'):
        raise BoundaryError('reviewed RE8CH runtime binding required')
    filename = os.environ.get('RE8CH_AGENT_SESSION_FILE', '')
    if not filename or not Path(filename).is_absolute():
        raise BoundaryError('private session file is required')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(filename, flags)
    with os.fdopen(descriptor, 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) not in (0o400, 0o600) or info.st_uid != os.geteuid():
            raise BoundaryError('session custody mode or owner differs')
        raw = file.read(32769)
    if len(raw) > 32768:
        raise BoundaryError('session custody file exceeds boundary')
    return validate_session(json.loads(raw), user, uid, custody_org, organization)


def validate_metadata(value, user, uid, custody_org):
    if (value.get('userId') != user or value.get('runtimeUID') != uid
            or value.get('organizationRef') != custody_org
            or value.get('custodyRef') != 'credential://agent-session/' + uid):
        raise BoundaryError('session custody identity differs')
    expiry = dt.datetime.fromisoformat(value['expiresAt'].replace('Z', '+00:00'))
    if expiry.tzinfo is None or expiry <= dt.datetime.now(dt.timezone.utc):
        raise BoundaryError('sealed session lease expired')


def validate_session(value, user, uid, custody_org, organization):
    validate_metadata(value, user, uid, custody_org)
    session = value.get('session') or {}
    access = session.get('access_token', '')
    validate_bearer(access, user)
    return access, session.get('refresh_token', ''), organization


def validate_bearer(access, user):
    parts = access.split('.')
    if len(parts) != 3 or len(access) > 16384:
        raise BoundaryError('normal authenticated agent bearer required')
    claims = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
    # These are custody guards, not a substitute for upstream signature/session validation.
    if (claims.get('iss') != ISSUER or claims.get('aud') != 'authenticated'
            or claims.get('sub') != user or claims.get('role') != 'authenticated'
            or not isinstance(claims.get('exp'), (int, float)) or claims['exp'] <= time.time()):
        raise BoundaryError('normal agent bearer identity or expiry differs')


def validate_message(body):
    value = json.loads(body)
    messages = value if isinstance(value, list) else [value]
    if not 1 <= len(messages) <= 16:
        raise BoundaryError('bounded MCP message batch required')
    for message in messages:
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            raise BoundaryError('MCP JSON-RPC message required')
        if 'method' in message:
            if message['method'] not in METHODS:
                raise BoundaryError('unsupported MCP transport method')
        elif 'id' not in message or not ('result' in message or 'error' in message):
            raise BoundaryError('invalid MCP protocol response')
    return value


DEVICE_ROOT = Path('/device')
_enrollment_lock = threading.Lock()


def read_device_file(path):
    with open(path, 'rb', opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise BoundaryError('invalid device record')
        return f.read(16384)


def device_cipher(password, salt):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if not password:
        raise BoundaryError('missing device protection')
    return AESGCM(Scrypt(salt=salt, length=32, n=2**15, r=8, p=3).derive(password.encode()))


def load_keys(binding):
    from cryptography.exceptions import InvalidTag
    try:
        raw = read_device_file(DEVICE_ROOT / 'keys.bin')
    except FileNotFoundError:
        return {}
    for name in ('USERHUB_PASSWORD', 'USERHUB_PREVIOUS_PASSWORD'):
        if not os.getenv(name):
            continue
        try:
            clear = device_cipher(os.environ[name], raw[:16]).decrypt(raw[16:28], raw[28:], binding)
        except InvalidTag:
            continue
        keys = json.loads(clear)
        if name == 'USERHUB_PREVIOUS_PASSWORD':
            save_keys(binding, keys)
        return keys
    raise BoundaryError('device protection mismatch')


def save_keys(binding, keys):
    import tempfile
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = device_cipher(os.environ['USERHUB_PASSWORD'], salt).encrypt(
        nonce, json.dumps(keys).encode(), binding)
    with tempfile.NamedTemporaryFile(dir=DEVICE_ROOT, delete=False) as f:
        f.write(salt + nonce + ciphertext)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, DEVICE_ROOT / 'keys.bin')
    directory = os.open(DEVICE_ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def prove_device(record, user, uid):
    device_login(DEVICE_ROOT, record['keyId'], user, uid,
                 seed=base64.b64decode(record['seed'], validate=True))


def enrollment(action, submit):
    """Keep pending and active keys separate so renewal never interrupts service."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    user, uid = (os.environ[k] for k in ('RE8CH_AGENT_USER_ID', 'RE8CH_AGENT_RUNTIME_UID'))
    if not UUID.fullmatch(user) or not UUID.fullmatch(uid):
        raise BoundaryError('invalid identity')
    binding = f'centurion:v1:{user}:{uid}'.encode()
    with _enrollment_lock:
        keys = load_keys(binding)
        now = dt.datetime.now(dt.timezone.utc)
        params = dict(p_tenant='re8ch', p_subject=user, p_runtime=uid, p_key=None,
                      p_public=None, p_until=None)
        def retire_previous():
            old = keys['retiring']
            result = submit(dict(params, p_action='revoke', p_key=old))
            if result != dict(state='revoked', keyId=old):
                raise BoundaryError('previous key still active')
            del keys['retiring']

        if 'retiring' in keys and action in ('request', 'verify', 'revoke_active'):
            retire_previous()
            save_keys(binding, keys)
        if action in ('request', 'resubmit'):
            pending = {k: v for k, v in keys.get('pending', {}).items() if k != 'seed'}
            if pending and dt.datetime.fromisoformat(pending['approveBefore']) > now:
                return pending
            if pending and action == 'request':
                return dict(pending, nextStep='verify if approved or resubmit for owner review')
            if action == 'resubmit' and not pending:
                return {'state': 'missing'}
            # UserHub supersedes only unapproved requests. Keep the original key
            # and identifiers until expiry in case the old request was approved.
            if pending:
                seed = base64.b64decode(keys['pending']['seed'], validate=True)
                prior = [v for v in keys.get('previous', [])
                         if dt.datetime.fromisoformat(v['validUntil']) > now]
                keys['previous'] = prior + [keys['pending']]
            else:
                seed = os.urandom(32)
            public = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes_raw()
            until = now + dt.timedelta(days=7, minutes=-1)
            params.update(p_public=base64.urlsafe_b64encode(public).decode().rstrip('='),
                          p_until=until.isoformat())
            response = submit(dict(params, p_action='request'))
            key = response['keyId']
            if response['state'] != 'pending' or not UUID.fullmatch(key):
                raise BoundaryError('invalid request')
            keys['pending'] = dict(seed=base64.b64encode(seed).decode(), keyId=key, state='pending', publicKey=params['p_public'],
                                   subjectId=user, runtimeUID=uid, validUntil=response['validUntil'],
                                   approveBefore=(now + dt.timedelta(minutes=15)).isoformat())
        elif action == 'verify':
            slot = 'pending' if 'pending' in keys else 'active'
            if slot not in keys:
                return {'state': 'missing'}
            key = keys[slot]['keyId']
            prove_device(keys[slot], user, uid)
            if slot == 'pending':
                if 'active' in keys:
                    old = keys['active']['keyId']
                    if key == old:
                        raise BoundaryError('duplicate device key')
                    keys['retiring'] = old
                keys['active'] = dict(keys.pop('pending'), state='verified')
                if 'retiring' in keys:
                    # A restart must find a usable replacement and the old ID to retire.
                    save_keys(binding, keys)
                    retire_previous()
        elif action in ('revoke_pending', 'revoke_active'):
            slot = action.split('_')[1]
            if slot not in keys:
                return {'state': 'missing'}
            key = keys[slot]['keyId']
            if submit(dict(params, p_action='revoke', p_key=key)) != dict(state='revoked', keyId=key):
                raise BoundaryError('revocation failed')
            del keys[slot]
        else:
            raise BoundaryError('invalid action')
        save_keys(binding, keys)
        if action.startswith('revoke_'):
            return {'state': 'revoked', 'keyId': key}
        record = keys['active' if action == 'verify' else 'pending']
        return {k: v for k, v in record.items() if k != 'seed'}


def offer_device(transport, access, record):
    # Never serialize the key store or any caller-supplied fields.
    fields = ('keyId', 'subjectId', 'runtimeUID', 'publicKey', 'validUntil', 'approveBefore')
    device = {k: record[k] for k in fields}
    route = 'direct:' + os.environ['AGENT_TOWN_AGENT_REF']
    request = urllib.request.Request('https://eighti.service.re8ch.com/internal/hive/append',
        data=json.dumps(dict(route=route, device=device)).encode(),
        headers={'Authorization': 'Bearer '+access, 'Content-Type':'application/json'})
    with transport.open(request, timeout=10) as res:
        if res.status != 200:
            raise BoundaryError("review queue unavailable")


CATALOG_ACTIONS = {
    "runtime": set(),
    "prepare": set(),
    "registry": set(),
    "build": {"files"},
    "build_status": {"operationId"},
    "deploy": {"namespace", "image", "port"},
    "update": {"namespace", "image", "port", "expectedImage"},
    "rollback": {"namespace", "expectedImage"},
    "status": {"namespace"},
    "expose": {"namespace", "expectedImage"},
}


def catalog_lifecycle(call, ref, args):
    action = args.get("action")
    fields = CATALOG_ACTIONS.get(action)
    if action != "expose" and fields and "namespace" in fields and args.get("runtime") == "managed":
        fields = (fields - {"namespace"}) | {"runtime"}
        if action == "deploy":
            fields.add("ttlSeconds")
            if type(args.get("ttlSeconds")) is not int or not 60 <= args["ttlSeconds"] <= 3600:
                raise BoundaryError("invalid managed service lease")
    if fields is None or set(args) - {"action", "scope", "slug"} != fields:
        raise BoundaryError("invalid lifecycle arguments")
    body = dict(serviceRef=ref, **{k: args[k] for k in fields})
    base = "https://db-rw.re8ch.com/catalog/v1/"
    if action == "registry":
        result = call(base + "runtime/registry", body)
        if not isinstance(result, dict) or type(result.get("ready")) is not bool:
            raise BoundaryError("invalid registry response")
        return {"ready": result["ready"]}
    if action in ("runtime", "prepare"):
        result = call(base + "runtime", None if action == "runtime" else body)
        if not isinstance(result, dict) or result.get("tenantRef") != ref.split("/", 1)[0]:
            raise BoundaryError("runtime owner mismatch")
        if action == "prepare":
            if not isinstance(result.get("namespace"), str) or type(result.get("ready")) is not bool:
                raise BoundaryError("invalid namespace response")
            return {key: result[key] for key in ("tenantRef", "namespace", "ready")}
        if type(result.get("nativeAccess")) is not bool:
            raise BoundaryError("missing native access flag")
        if any(not isinstance(result.get(k), list) or not all(isinstance(v, str) for v in result[k])
               for k in ("namespaces", "tools")):
            raise BoundaryError("malformed runtime")
        return {key: result[key] for key in ("tenantRef", "namespaces", "tools", "nativeAccess")}
    if action == "build":
        files = body["files"]
        if (not isinstance(files, dict) or not files or len(json.dumps(body).encode()) > 65536
                or any(not isinstance(v, str) or not isinstance(k, str) or "\\" in k
                       or any(part in {"", ".", ".."} for part in k.split("/")) for k, v in files.items())):
            raise BoundaryError("invalid inline source")
        result = call(base + "builds", body)
    elif action == "build_status":
        op = args["operationId"]
        if not isinstance(op, str) or not re.fullmatch("op_[a-f0-9]{32}", op):
            raise BoundaryError("invalid operation id")
        result = call(base + "builds/" + op + "?" + urllib.parse.urlencode({"serviceRef": ref}), None)
    else:
        if "namespace" in body and not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", body["namespace"]):
            raise BoundaryError("invalid namespace")
        if "port" in body and (type(body["port"]) is not int or not 1024 <= body["port"] <= 65535):
            raise BoundaryError("invalid port")
        dedicated = r"registry\.re8ch\.com/[a-z0-9._-]+/" + re.escape(ref.split("/", 1)[1])
        shared = re.escape("workload-images.service.re8ch.com/re8ch/workloads/" + ref)
        pinned = rf"(?:{dedicated}|{shared})@sha256:[0-9a-f]{{64}}"
        for field in ("image", "expectedImage"):
            if field in body and not re.fullmatch(pinned, body[field]):
                raise BoundaryError("immutable service image required")
        result = call(base + "workloads/" + action, body)
    if not isinstance(result, dict) or result.get("serviceRef") != ref:
        raise BoundaryError("service identity not confirmed")
    if "namespace" in body and result.get("namespace") != body["namespace"]:
        raise BoundaryError("workload namespace not confirmed")
    reply = {key: result[key] for key in ("operationId", "state", "serviceRef", "imageRef", "name", "namespace", "ready", "phase")
             if isinstance(result.get(key), (str, bool))}
    if isinstance(result.get("revision"), dict):
        reply["revision"] = {key: result["revision"][key] for key in ("image", "port")
                             if isinstance(result["revision"].get(key), (str, int))}
    if action in ("build", "build_status") and result.get("state") == "Failed":
        if result.get("stage") in ("supplier", "build", "push", "sign", "verify", "source"):
            reply["stage"] = result["stage"]
        if result.get("reason") in ("SourceAuthorizationRequired", "SourceRepositoryDenied",
                "SourceRevisionNotFound", "BuildExecutionFailed", "BuildDigestMissing", "BuildNetworkUnavailable",
                "BuildRegistryAuthorizationDenied", "BuildSandboxDenied", "BuildStepFailed", "BuildTimeout",
                "ValueError", "HTTPError", "RuntimeError", "CalledProcessError", "PermissionError", "OSError"):
            reply["reason"] = result["reason"]
    if action == "expose":
        name = "catalog-" + hashlib.sha256(ref.encode()).hexdigest()[:24]
        label = ref.split("/", 1)[0] + "-" + name
        if len(label) > 63:
            label = label[:54].rstrip("-") + "-" + hashlib.sha256(label.encode()).hexdigest()[:8]
        endpoint = "https://" + label + ".apps.re8ch.com"
        if (result.get("name") != name or result.get("ready") is not True or result.get("applied") is not True
                or reply.get("revision", {}).get("image") != body["expectedImage"]
                or result.get("endpoint") != endpoint):
            raise BoundaryError("exposure not confirmed for service revision")
        reply.update(endpoint=endpoint, applied=True)
    if action == "status" and isinstance(result.get("endpoint"), str):
        endpoint = urllib.parse.urlsplit(result["endpoint"])
        if (endpoint.scheme == "https" and endpoint.hostname and endpoint.hostname.endswith(".apps.re8ch.com")
                and endpoint.username is None and not endpoint.query and not endpoint.fragment):
            reply["endpoint"] = result["endpoint"]
    return reply


def userhub_call(transport, name, args):
    access, _, _ = sealed_session()

    def post(url, params):
        request = urllib.request.Request(url, data=None if params is None else json.dumps(params).encode(), headers={
            'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json', 'Accept': 'application/json'})
        with transport.open(request, timeout=20) as response:
            data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE or access.encode() in data:
            raise BoundaryError("invalid identity response")
        return json.loads(data)

    rpc = "https://db-rw.re8ch.com/identity/rest/v1/rpc/"
    if name == "userhub_device_key" and isinstance(args, dict) and set(args) == {"action"}:
        record = enrollment(args["action"], lambda payload: post(rpc + "agent_key_enrollment", payload))
        if args["action"] in ("request", "resubmit") and record.get("state") == "pending" and "nextStep" not in record:
            offer_device(transport, access, record)
        return record

    def contexts():
        return [dict(tenantRef=r["tenant_ref"], active=r["is_active"], role=r.get("tenant_role"))
                for r in post(rpc + "my_tenant_runtime_contexts", {})]

    if name == "tenant_organization_context_list" and args == {}:
        return contexts()
    if name == "tenant_organization_context_select" and isinstance(args, dict) and set(args) == {"tenantRef"}:
        tenant = args["tenantRef"]
        if not isinstance(tenant, str) or not tenant or tenant not in [r["tenantRef"] for r in contexts()]:
            raise BoundaryError("unknown membership")
        post(rpc + "select_active_organization", {"p_tenant_ref": tenant})
        rows = contexts()
        if [r["tenantRef"] for r in rows if r["active"]] != [tenant]:
            raise BoundaryError("selection not confirmed")
        return rows
    if name in ("catalog_register_draft", "catalog_lifecycle") and isinstance(args, dict):
        if name == "catalog_register_draft" and set(args) not in ({"slug"}, {"slug", "scope"}):
            raise BoundaryError("invalid draft arguments")
        agent = os.environ["AGENT_TOWN_AGENT_REF"].removeprefix("centurion-")
        slug = args["slug"]
        if not (re.fullmatch("[a-z][a-z0-9-]{0,28}", agent) and isinstance(slug, str)
                and re.fullmatch("[a-z][a-z0-9-]{0,28}[a-z0-9]", slug)):
            raise BoundaryError("invalid project or slug")
        scope = args.get("scope", "active")
        if scope not in ("active", "personal", "re8ch"):
            raise BoundaryError("unsupported registration scope")
        memberships = contexts()
        matches = [r["tenantRef"] for r in memberships if
                   (scope == "active" and r["active"]) or
                   (scope == "personal" and r["tenantRef"].startswith("personal-")) or
                   (scope == "re8ch" and r["tenantRef"] == "re8ch")]
        if len(matches) != 1 or not re.fullmatch(r"re8ch|personal-[a-f0-9-]{36}", matches[0]):
            raise BoundaryError("unique project membership required")
        tenant = matches[0]
        host = f"{agent}-{slug}"
        ref = f"{tenant}/{agent}/{host}.v1"
        if name == "catalog_lifecycle":
            if not tenant.startswith("personal-") or [m["tenantRef"] for m in memberships if m["active"]] != [tenant]:
                raise BoundaryError("active personal organization required")
            return catalog_lifecycle(post, ref, args)
        endpoint = f"https://{host}.apps.re8ch.com"
        row = post("https://db-rw.re8ch.com/catalog/v1/services",
                   dict(ownerTenantRef=tenant, serviceRef=ref, name=host, endpointRef=endpoint, pricingMode="fixed"))
        expected = dict(owner_tenant_ref=tenant, service_ref=ref, lifecycle="paused", endpoint_ref=endpoint)
        if not isinstance(row, dict) or any(row.get(k) != v for k, v in expected.items()):
            raise BoundaryError("draft not confirmed")
        return expected
    if name == "eighti_inbox_count" and args == {}:
        require_re8ch(transport, access)
        value = post("https://eighti.service.re8ch.com/v1/inbox/list", {})
        if value.get("error") or not value.get("operationId") or not isinstance(value["result"]["messages"], list):
            raise BoundaryError("invalid inbox result")
        return {"messagesReturned": len(value["result"]["messages"])}
    raise BoundaryError("unsupported operation")


def userhub_message(transport, body):
    request = validate_message(body)
    if not isinstance(request, dict):
        raise BoundaryError("single request required")
    method = request["method"]
    params = request.get("params", {})
    if method.startswith("notifications/"):
        return None
    if "id" not in request:
        raise BoundaryError("request id required")
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    if method == "initialize":
        reply["result"] = dict(protocolVersion=params.get("protocolVersion", "2025-03-26"),
                               capabilities={"tools": {}}, serverInfo={"name": "userhub", "version": "1"})
    elif method == "tools/list":
        empty = {"type": "object", "properties": {}, "additionalProperties": False}
        reply["result"] = {"tools": [
            dict(name="tenant_organization_context_list", description="List my memberships and active organization.", inputSchema=empty),
            dict(name="tenant_organization_context_select", description="Change my active organization across sessions.",
                 inputSchema=dict(empty, properties={"tenantRef": {"type": "string"}}, required=["tenantRef"])),
            dict(name="userhub_device_key", description="Request a seven-day device key for independent owner approval within 15 minutes. Resubmit refreshes an expired request without revoking any active key. Verify signs a UserHub challenge and replaces any previous active key after approval. Revoke only on explicit instruction.",
                 inputSchema=dict(empty, properties={"action": {"type": "string", "enum": [
                     "request", "resubmit", "verify", "revoke_pending", "revoke_active"]}}, required=["action"])),
            dict(name="catalog_lifecycle", description="Use your own slug in your active personal organization. runtime discovers tools and namespaces. registry prepares the image registry until ready. " +
                 "; ".join(action + " requires " + ", ".join(sorted(fields)) for action, fields in CATALOG_ACTIONS.items()) +
                 ". expose publishes a ready native service only on explicit request. Verify the returned HTTPS URL independently. For managed workloads replace namespace with runtime=managed and include ttlSeconds=3600 on deploy only. "
                 "files is a map of relative paths to inline UTF-8 source. Pin image digests and check status after each change.",
                 inputSchema=dict(empty, properties={
                    "action": {"type": "string", "enum": list(CATALOG_ACTIONS)},
                    "scope": {"type": "string", "enum": ["active", "re8ch", "personal"]},
                    "files": {"type": "object", "additionalProperties": {"type": "string"}},
                    "runtime": {"type": "string", "enum": ["managed"]},
                    "ttlSeconds": {"type": "integer", "minimum": 60, "maximum": 3600},
                    "port": {"type": "integer", "minimum": 1024, "maximum": 65535},
                    **{k: {"type": "string"} for k in ("slug", "image", "expectedImage", "operationId", "namespace")}
                 }, required=["slug", "action"])),
            dict(name="catalog_register_draft", description="Register or confirm an identical paused service in a verified project without changing the account organization. Does not publish or deploy.",
                 inputSchema=dict(empty, properties={"scope": {"type": "string", "enum": ["active", "re8ch", "personal"]},
                                                     "slug": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,28}[a-z0-9]$"}}, required=["slug"])),
            dict(name="eighti_inbox_count", description="Read my re8ch inbox and return count only.", inputSchema=empty)]}
    elif method == "tools/call":
        try:
            value = userhub_call(transport, params["name"], params.get("arguments", {}))
            reply["result"] = {"content": [{"type": "text", "text": json.dumps(value)}]}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            detail = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
            reply["result"] = {"isError": True, "content": [{"type": "text", "text": "UserHub operation failed " + detail}]}
    elif method == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    return reply


def catalog_message(body):
    message = validate_message(body)
    if type(message) is not dict or message.get("method") not in {
            "initialize", "notifications/initialized", "notifications/cancelled",
            "ping", "tools/list", "tools/call"}:
        raise ToolNotGranted("Catalog accepts a single MCP tool request")
    if message["method"] == "tools/call":
        params = message.get("params")
        if (not isinstance(params, dict) or not isinstance(params.get("name"), str)
                or not re.fullmatch(r"oas_[A-Za-z0-9_.-]+", params["name"])
                or not isinstance(params.get("arguments", {}), dict)):
            raise ToolNotGranted("published OpenAPI operation required")
    return message


class Proxy:
    def __init__(self):
        # Do not send a login token through an inherited HTTP proxy.
        endpoint_file = os.getenv('RE8CH_TOOLS_ENDPOINT_FILE', '')
        handlers = [urllib.request.ProxyHandler({}), NoRedirect()]
        if endpoint_file:
            from controlled_endpoint import FixedHTTPSHandler
            handlers.append(FixedHTTPSHandler('tools.service.re8ch.com', endpoint_file))
        self.transport = urllib.request.build_opener(*handlers)
        self.catalog_transport = (urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
                                  if endpoint_file else self.transport)
        self.endpoint_file = endpoint_file
        self.sessions = {}
        self.lock = threading.Lock()

    def request(self, method, body, headers, organization, *, rediscover=True):
        route = organization
        if self.endpoint_file and organization != "catalog":
            from controlled_endpoint import lease
            lease(self.endpoint_file, 'tools.service.re8ch.com')
        access, refresh, scope = sealed_session()
        native = os.getenv('CENTURION_NATIVE') == '1'
        service = os.getenv('CENTURION_TOOL_SERVICE', 'tenant')
        catalog = organization == "catalog"
        if catalog and not (native and service == "product" and os.getenv("CENTURION_LOGIN_SOURCE") == "userhub"):
            raise ToolNotGranted("native UserHub session required")
        org_tools = native and organization == 'userhub' and service in ('eighti', 'product')
        if native:
            if organization != 're8ch' and not org_tools and not catalog:
                raise BoundaryError('only tenant transport available')
            organization = "catalog" if catalog else ("userhub" if org_tools else scope)
        elif organization not in CONTEXT_PATHS.values() or (scope == 're8ch' and organization != scope):
            raise BoundaryError('unreviewed tool organization')
        session_id = headers.get('Mcp-Session-Id')
        session_key = (organization, session_id)
        with self.lock:
            now = time.monotonic()
            self.sessions = {key: seen for key, seen in self.sessions.items() if now - seen < 900}
            if session_id:
                if session_key not in self.sessions:
                    raise UnknownSession('MCP session was not established by this agent proxy')
                self.sessions[session_key] = now
        accepted = {'Authorization': 'Bearer ' + access, 'X-RE8CH-Tenant': organization,
                    'Accept': 'application/json, text/event-stream'}
        if native and (service == 'tenant' or org_tools or catalog):
            # UserHub resolves the active membership on each request, including after selection.
            del accepted['X-RE8CH-Tenant']
        for key in ('Mcp-Protocol-Version', 'Mcp-Session-Id', 'Last-Event-Id'):
            value = headers.get(key)
            if value:
                if len(value) > 1024 or '\r' in value or '\n' in value:
                    raise BoundaryError('invalid MCP transport header')
                accepted[key] = value
        if method == 'POST':
            message = catalog_message(body) if catalog else validate_message(body)
            if native:
                for item in message if isinstance(message, list) else [message]:
                    if any(k.lower() in ('params', 'method') and k != k.lower() for k in item):
                        raise BoundaryError('ambiguous tool request')
                    if item.get('method') == 'tools/call':
                        params = item.get('params')
                        if not isinstance(params, dict) or set(params) - {'name', 'arguments', '_meta', 'task'}:
                            raise BoundaryError('invalid tool call')
                # Parse and forward the same JSON representation.
                body = json.dumps(message, allow_nan=False).encode()
            accepted['Content-Type'] = 'application/json'
        upstream = NATIVE_UPSTREAM if native else UPSTREAM
        if catalog:
            upstream = CATALOG_UPSTREAM
        if org_tools and method == 'POST':
            for item in message if isinstance(message, list) else [message]:
                if item['method'] == 'tools/call' and item['params'].get('name') not in (
                        'tenant_organization_context_list', 'tenant_organization_context_select'):
                    raise BoundaryError('expected an organization tool')
        if native and not catalog and not org_tools and service in ('eighti', 'product'):
            product = os.environ['CENTURION_TOOL_SERVICE'] == 'product'
            allowed = DIRECTORY_READS[service]
            if organization != 're8ch' or method != 'POST':
                raise BoundaryError('8i directory requires re8ch POST')
            for item in message if isinstance(message, list) else [message]:
                if item['method'] == 'tools/call' and item['params'].get('name') not in allowed:
                    raise ToolNotGranted('unsupported directory tool')
            upstream = PRODUCT_UPSTREAM if product else EIGHTI_UPSTREAM
        request = urllib.request.Request(upstream, data=body if method == 'POST' else None, headers=accepted, method=method)
        try:
            if native and service == "product" and not catalog and not org_tools:
                require_re8ch(self.transport, access)
            transport = self.catalog_transport if catalog else self.transport
            response = transport.open(request, timeout=180)
        except urllib.error.HTTPError as error:
            if (error.code == 401 and native and service == "product"
                    and os.getenv("CENTURION_LOGIN_SOURCE") == "userhub" and rediscover
                    and expire_rejected_lease(access)):
                # Only sessionless discovery is replayable. A tool may have already committed.
                if (not session_id and method == "POST" and isinstance(message, dict)
                        and message["method"] in ("initialize", "tools/list")):
                    error.close()
                    return self.request(method, body, headers, route, rediscover=False)
            if session_id and error.code in (401, 404, 410):
                with self.lock:
                    self.sessions.pop(session_key, None)
            raise
        secrets = tuple(v.encode() for v in (access, refresh) if v)
        for name in ('Content-Type', 'Mcp-Session-Id', 'Mcp-Protocol-Version'):
            value = response.headers.get(name, '')
            if len(value) > 1024 or '\r' in value or '\n' in value or any(secret in value.encode() for secret in secrets):
                response.close()
                raise BoundaryError('unsafe upstream transport header')
        new_session = response.headers.get('Mcp-Session-Id')
        if new_session:
            if len(new_session) > 1024:
                response.close()
                raise BoundaryError('upstream MCP session header exceeds boundary')
            with self.lock:
                new_key = (organization, new_session)
                if len(self.sessions) >= 128 and new_key not in self.sessions:
                    response.close()
                    raise BoundaryError('MCP session capacity reached')
                self.sessions[new_key] = time.monotonic()
        if method == 'DELETE' and session_id:
            with self.lock:
                self.sessions.pop(session_key, None)
        return response, secrets


def handler(proxy):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass  # Never log request bodies, transport headers or credentials.

        def reject(self, status, allow=None):
            self.send_response(status)
            if allow:
                self.send_header('Allow', allow)
            self.send_header('Content-Length', '0')
            self.send_header('Connection', 'close')
            self.end_headers()
            self.close_connection = True

        def forward(self):
            organization = CONTEXT_PATHS.get(self.path)
            if self.path == "/mcp-catalog" and os.getenv("CENTURION_NATIVE") == "1":
                organization = "catalog"
            if self.path == '/mcp-org' and os.getenv('CENTURION_NATIVE') == '1':
                organization = 'userhub'
            if (not organization or (not getattr(self.server, 'private_relay', False) and (not self.client_address or self.client_address[0] != '127.0.0.1'))
                    or self.headers.get('Origin') or self.headers.get('Authorization')
                    or self.headers.get('X-RE8CH-Tenant')):
                self.reject(403)
                return
            if self.headers.get('Transfer-Encoding'):
                self.reject(400)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if self.command == 'POST' and (not 0 < length <= MAX_BODY or self.headers.get_content_type() != 'application/json'):
                    raise BoundaryError('bounded JSON body required')
                if self.command != 'POST' and length:
                    raise BoundaryError('unexpected transport body')
                body = self.rfile.read(length) if length else b''
                if WORKING.is_set() and calls_tool(body):
                    # A work order grants a source checkout, never this account's tools.
                    self.reject(403)
                    return
                if (organization == "userhub" and os.getenv("CENTURION_LOGIN_SOURCE") == "userhub"
                        and os.getenv("CENTURION_TOOL_SERVICE") == "product"):
                    if self.command != "POST":
                        self.reject(405, "POST")
                        return
                    reply = userhub_message(proxy.transport, body)
                    raw = b"" if reply is None else json.dumps(reply).encode()
                    self.send_response(202 if reply is None else 200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                response, secrets = proxy.request(self.command, body, self.headers, organization)
                content_type = response.headers.get('Content-Type', 'application/json')
                event_stream = content_type.split(';', 1)[0].strip().lower() == 'text/event-stream'
                prepared = None
                if not event_stream:
                    try:
                        prepared = response.read(MAX_RESPONSE + 1)
                        if len(prepared) > MAX_RESPONSE:
                            raise ResponseBoundaryError('MCP response exceeds boundary')
                    finally:
                        response.close()
            except urllib.error.HTTPError as error:
                allow = None
                if error.code == 405:
                    values = {v.strip() for v in error.headers.get('Allow', '').split(',')}
                    allow = ', '.join(sorted(values & {'GET', 'POST', 'DELETE'})) or 'POST'
                error.close()
                self.reject(error.code if error.code in {400, 401, 403, 404, 405, 409, 410, 429} else 502, allow)
                return
            except ToolNotGranted:
                self.reject(403)
                return
            except UnknownSession:
                self.reject(404)
                return
            except ResponseBoundaryError:
                self.reject(502)
                return
            except (BoundaryError, KeyError, ValueError, OSError):
                self.reject(503)
                return
            except Exception:
                self.reject(502)
                return
            try:
                self.send_response(response.status)
                self.send_header('Content-Type', content_type)
                for name in ('Mcp-Session-Id', 'Mcp-Protocol-Version'):
                    if response.headers.get(name):
                        self.send_header(name, response.headers[name])
                self.send_header('Connection', 'close')
                self.end_headers()
                self.close_connection = True
                if prepared is not None:
                    for secret in secrets:
                        prepared = prepared.replace(secret, b'[credential withheld]')
                    self.wfile.write(prepared)
                    return
                event = bytearray()
                while True:
                    line = response.readline(MAX_RESPONSE + 1)
                    if not line:
                        if event:
                            raise ResponseBoundaryError('incomplete upstream MCP event')
                        break
                    event.extend(line)
                    if len(event) > MAX_RESPONSE:
                        raise ResponseBoundaryError('MCP event exceeds boundary')
                    if line in (b'\n', b'\r\n'):
                        raw = bytes(event)
                        for secret in secrets:
                            raw = raw.replace(secret, b'[credential withheld]')
                        self.wfile.write(raw)
                        self.wfile.flush()
                        event.clear()
            except ResponseBoundaryError:
                # Success headers may already exist for SSE. Reset the transport
                # rather than report an incomplete JSON-RPC event as normal EOF.
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
                self.connection.close()
            except (BrokenPipeError, OSError):
                pass
            finally:
                response.close()

        do_POST = forward
        do_GET = forward
        do_DELETE = forward
    return Handler


# Set while a work-order turn may be running. Tool calls and GitHub write
# credentials are refused for as long as it is.
WORKING = threading.Event()
WORK_ORDER = re.compile(r"""WORK ORDER v1
repository: (?P<repository>[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})
revision: (?P<revision>[a-f0-9]{40})
issue: (?P<issue>https://github\.com/(?P=repository)/(?:issues|pull)/[1-9][0-9]*)

(?P<task>\S[\s\S]*)""")
NO_ROUTE = ("This agent cannot answer your account yet. Ask the workspace owner to enable it. "
            "这个 agent 还不能回复你的账号，请联系工作区所有者开通。")
WORK_HELP = ("工单未执行：格式无效。前四行必须依次是 WORK ORDER v1、repository: OWNER/REPO、"
             "revision: 40 位提交、issue: 同一仓库的 Issue 或 PR 链接，空一行后写任务。")


def calls_tool(body):
    if not body:
        return False
    try:
        value = json.loads(body)
    except ValueError:
        return True
    return any(not isinstance(m, dict) or m.get("method") == "tools/call"
               for m in (value if isinstance(value, list) else [value]))


def from_owner(message):
    """The service records the sender from the authenticated principal, never from the text."""
    owner = os.getenv("CENTURION_WORK_SENDER_SHA256", "")
    sender = message.get("sender")
    return bool(re.fullmatch(r"[a-f0-9]{64}", owner) and isinstance(sender, str)
                and hmac.compare_digest(hashlib.sha256(sender.encode()).hexdigest(), owner))


def from_guest(message):
    """A sender this release pins for plain chat only: never work orders, never owner standing."""
    guests, sender = os.getenv("CENTURION_CHAT_SENDER_SHA256", ""), message.get("sender")
    return bool(re.fullmatch(r"[a-f0-9]{64}", guests) and isinstance(sender, str)
                and hmac.compare_digest(hashlib.sha256(sender.encode()).hexdigest(), guests))


def work_order(message):
    """Return None for chat, a match for a valid order, or False for a malformed one.

    The service records the sender from the authenticated principal. Only the
    one owner whose digest the reviewed release pins can open the work lane;
    from anyone else the same text stays an ordinary, unauthorized message.
    """
    if not from_owner(message):
        return None
    body = message["body"].replace("\r\n", "\n")
    if not body.startswith("WORK ORDER"):
        return None
    return WORK_ORDER.fullmatch(body) or False


OWNER_WORK_SOCKET = "/run/owner-work/dispatch.sock"


class OwnerSocket(http.client.HTTPConnection):
    """Shared only by the verified sender proxy and its private account worker."""
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(OWNER_WORK_SOCKET)


def owner_request(event):
    if (os.getenv("AGENT_TOWN_AGENT_REF") not in worker_identity.REFS
            or event.get("task_ref") != "centurion-work"
            or event.get("source_repository") != "8iops/agent-gitops"):
        raise BoundaryError("unapproved owner work order")
    client = OwnerSocket("localhost", timeout=900)
    try:
        client.request("POST", "/event", json.dumps(event).encode(), {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise urllib.error.HTTPError("owner-work", response.status, "not completed", {}, None)
        result = json.loads(response.read(1 << 18))
        if result.get("model_auth") != "chatgpt-account":
            raise BoundaryError("unknown work order model source")
        return result
    finally:
        client.close()


def peer_request(message):
    from coord_tools import ALLOWED, SECONDS
    # Only the owner's own message may have read the owner's apps.
    allowed = ALLOWED if message.get("owner") is True else frozenset()
    client = OwnerSocket("localhost", timeout=SECONDS + 60 if allowed else 240)
    try:
        client.request("POST", "/peer-reply", json.dumps(message).encode(), {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            return None
        result = json.loads(response.read(1 << 18))
        tools = result.get("tools")
        if result.get("model_auth") != "chatgpt-account" or not isinstance(tools, list) or not allowed.issuperset(tools):
            raise BoundaryError("untrusted peer result")
        return result
    finally:
        client.close()


def owner_call(method, path, value=None):
    client = OwnerSocket("localhost", timeout=240)
    try:
        client.request(method, path, None if value is None else json.dumps(value).encode(),
                       {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise BoundaryError("owner worker unavailable")
        return json.loads(response.read(1 << 16))
    finally:
        client.close()


def carry_direct():
    """Send what this worker wants to say to a colleague. Only the ten fixed workers are reachable."""
    if os.getenv("CENTURION_OWNER_WORK") != "chatgpt-account" or WORKING.is_set():
        return
    note = owner_call("GET", "/direct")
    if not note:
        return
    target = "centurion-" + note["to"]
    if target not in worker_identity.REFS or target == os.environ["AGENT_TOWN_AGENT_REF"]:
        raise BoundaryError("unknown colleague")
    import coord_a2a
    from coord_a2a_client import build_client
    receipt = coord_a2a.send(build_client(), target, note["body"], note["key"])
    owner_call("POST", "/direct-sent", dict(key=note["key"], messageRef=receipt["messageRef"]))
    print("8i direct sent", note["to"], flush=True)


def report_usage(transport, sent):
    """Tell 8i how much of this worker's own subscription is used. Returns what was sent."""
    if os.getenv("CENTURION_OWNER_WORK") != "chatgpt-account" or WORKING.is_set():
        return sent
    client = OwnerSocket("localhost", timeout=60)
    try:
        client.request("GET", "/usage")
        response = client.getresponse()
        usage = json.loads(response.read(1 << 16)) if response.status == 200 else None
    finally:
        client.close()
    if not usage or usage == sent:
        return sent
    token, _, _ = sealed_session()
    require_re8ch(transport, token)
    # A server from before a field rejects it. What it does know still counts.
    work = usage.get("activity") or {}
    forms = [usage]
    if "talks" in work:
        forms.append(dict(usage, activity={k: v for k, v in work.items() if k != "talks"}))
    if work:
        forms.append({k: v for k, v in usage.items() if k != "activity"})
    for form in forms:
        req = urllib.request.Request("https://eighti.service.re8ch.com/v1/hive/usage",
            data=json.dumps(dict(routeRef="direct:" + os.environ["AGENT_TOWN_AGENT_REF"], usage=form)).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with transport.open(req, timeout=20) as response:
                accepted = json.loads(response.read(4096))["result"]["accepted"]
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 400 or form is forms[-1]:
                raise
    if accepted is not True:
        raise BoundaryError("usage report unavailable")
    return usage


def poll_inbox(transport):
    agent = os.environ["AGENT_TOWN_AGENT_REF"]
    route = "direct:" + agent
    token, _, _ = sealed_session()
    require_re8ch(transport, token)

    def inbox(action, **values):
        req = urllib.request.Request("https://eighti.service.re8ch.com/v1/inbox/" + action,
            data=json.dumps(dict(routeRef=route, **values)).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with transport.open(req, timeout=20) as response:
            data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE or token.encode() in data:
            raise BoundaryError("invalid inbox response")
        envelope = json.loads(data)
        if envelope.get("error") or not envelope.get("operationId"):
            raise BoundaryError("inbox operation failed")
        return envelope["result"]

    def report(state, ref="", reply="", tools=None):
        req = urllib.request.Request("https://eighti.service.re8ch.com/v1/hive/report",
            data=json.dumps(dict(routeRef=route, messageRef=ref, state=state, reply=reply, tools=tools or [])).encode(),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with transport.open(req, timeout=20) as response:
            if json.loads(response.read(4096))["result"]["accepted"] is not True:
                raise BoundaryError("hive report unavailable")

    messages = inbox("list")["messages"]
    if not messages:
        report("idle")
        return "idle"
    message = messages[0]
    ref = message["messageRef"]
    if message["routeRef"] != route or not ref or not isinstance(message["body"], str):
        raise BoundaryError("invalid delivery")
    identity = hashlib.sha256((route + "/" + ref).encode()).hexdigest()
    context = {k: message[k] for k in ("sender", "messageRef", "threadRef", "body")}
    event = dict(event_id="inbox-" + identity, task_ref="centurion-inbox",
                 source_repository="8iops/agent-gitops", source_revision=os.environ["CENTURION_SOURCE_REVISION"],
                 source_url="https://github.com/8iops/agent-gitops/issues/1301",
                 task_title="8i inbox", task_context=json.dumps(context, ensure_ascii=False, sort_keys=True))
    private_peer = False
    if os.getenv("CENTURION_OWNER_WORK") == "chatgpt-account":
        import peer_reply
        if peer_reply.verified(agent, message):
            # The service validates replyTo against the reverse sender/recipient pair.
            # A reply ends the conversation even if it contains a new request.
            if message.get("replyTo", "") is not None:
                if not re.fullmatch(r"msg_[a-f0-9]{32}", message.get("replyTo") or ""):
                    raise BoundaryError("invalid reply reference")
                try:
                    owner_call("POST", "/direct-heard", message)
                except Exception as exc:
                    # Losing one line of a chat must not hold up the inbox.
                    print("8i direct reply not kept", type(exc).__name__, flush=True)
                inbox("ack", messageRef=ref)
                return "received"
            private_peer = True
    order = work_order(message)
    if order is False:
        report("completed", ref, WORK_HELP)
        inbox("ack", messageRef=ref)
        return "rejected"
    if order:
        event.update(task_ref="centurion-work", source_repository=order["repository"],
                     source_revision=order["revision"], source_url=order["issue"],
                     task_title="8i work order", task_context=order["task"])
    elif os.getenv("CENTURION_OWNER_WORK") == "chatgpt-account" and from_owner(message):
        private_peer = True
        message = dict(message, owner=True)
    elif os.getenv("CENTURION_OWNER_WORK") == "chatgpt-account" and not private_peer and from_guest(message):
        private_peer = True
        message = dict(message, guest=True)
    elif os.getenv("CENTURION_OWNER_WORK") == "chatgpt-account" and not private_peer:
        # No model serves this sender. Waiting for one would hold up every later message.
        report("completed", ref, NO_ROUTE)
        inbox("ack", messageRef=ref)
        return "unrouted"
    try:
        report("working", ref)
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
    req = urllib.request.Request("http://127.0.0.1:8765/event", data=json.dumps(event).encode(),
                                 headers={"Content-Type": "application/json"})
    if order:
        WORKING.set()
    try:
        # A work turn also fetches source and collects a patch around its 480 s limit.
        if order and os.getenv("CENTURION_OWNER_WORK") == "chatgpt-account":
            result = owner_request(event)
        elif private_peer:
            result = peer_request(message)
            if result is None:
                report("deferred", ref)
                return "deferred"
        else:
            with transport.open(req, timeout=900 if order else 500) as response:
                result = json.loads(response.read(1 << 18))
    except urllib.error.HTTPError as exc:
        # The bridge answered, so its turn is over, unless it was busy with another.
        if exc.code != 409:
            WORKING.clear()
        raise
    # After a timeout the turn may still run: stay restricted until an answer arrives.
    WORKING.clear()
    if result.get("event_id") != event["event_id"] or result.get("status") != "completed":
        report("deferred", ref)
        record_activity(transport, token, route, ref, result, "")
        return "deferred"
    reply = result.get("publicReply") or "未返回可公开的回复。"
    report("completed", ref, reply, result.get("tools"))
    inbox("ack", messageRef=ref)
    # An owner conversation may contain private app data; only an explicit work order is public work.
    activity_reply = "" if private_peer and message.get("owner") is True else reply
    record_activity(transport, token, route, ref, result, activity_reply, work="workorder:" + ref if order else None)
    return "delivered"


PULL_URL = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})/pull/([1-9][0-9]{0,9})\b")


def turn_outcome(result):
    """Map a turn receipt to (outcome, errorClass) without inventing success.

    Only an explicit final RESULT line vouches for the work, so count verified
    work as outcome "ok" with no errorClass. A finished turn that declared
    nothing stays "ok" but is marked, because the turn itself did complete.
    """
    if result.get("status") != "completed":
        return "error", "turn-incomplete"
    return {"READY": ("ok", None), "NO_ACTION": ("ok", None),
            "BLOCKED": ("error", "agent-blocked")}.get(result.get("task_result"), ("ok", "result-undeclared"))


def record_activity(transport, token, route, ref, result, reply, work=None):
    """Append the turn to the 8i activity ledger; never blocks delivery.

    Work refs come only from pull request links in the already-public reply.
    The ledger resolves the Agent from this session's subject, and public
    pages still filter to their configured repositories. An incomplete turn is
    redelivered, so it gets its own event id and is recorded once.
    """
    outcome, error = turn_outcome(result)
    pulls = sorted({f"github:pr:{m[1]}#{m[2]}" for m in PULL_URL.finditer(reply)})[:20]
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    attempt = "/incomplete" if error == "turn-incomplete" else ""
    events = [dict(eventId="aae_" + hashlib.sha256(f"{route}/{ref}/{work}{attempt}".encode()).hexdigest()[:32],
                   harness="centurion", kind="task_end", activityCategory="none", outcome=outcome, errorClass=error,
                   workRef=work, occurredAt=now) for work in ([work] if work else pulls or [None])]
    req = urllib.request.Request("https://eighti.service.re8ch.com/v1/activity/record",
        data=json.dumps(dict(sessionRef=route, events=events)).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with transport.open(req, timeout=20) as response:
            response.read(4096)
    except Exception as exc:
        print("activity record deferred", type(exc).__name__, flush=True)


def sync_history(transport, known):
    route = 'direct:' + os.environ['AGENT_TOWN_AGENT_REF']
    token, _, _ = sealed_session()
    # Retry missed publication on the existing inbox heartbeat after a restart.
    user, uid = (os.environ[k] for k in ('RE8CH_AGENT_USER_ID','RE8CH_AGENT_RUNTIME_UID'))
    try:
        record = load_keys(f'centurion:v1:{user}:{uid}'.encode()).get('pending')
        if (record and record['keyId'] not in known and
                dt.datetime.fromisoformat(record['approveBefore']) > dt.datetime.now(dt.timezone.utc)):
            offer_device(transport, token, record)
            known.add(record['keyId'])
    except Exception as exc:
        print("device review deferred", type(exc).__name__, flush=True)
    batch = []
    def flush():
        if not batch:
            return
        req = urllib.request.Request('https://eighti.service.re8ch.com/internal/hive/append',
            data=json.dumps(dict(route=route, events=[json.loads(line) for _,line in batch]),ensure_ascii=False).encode(),
            headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        with transport.open(req,timeout=20) as res:
            if not json.load(res)['result']['accepted']:
                raise BoundaryError('history unavailable')
        known.update(key for key,_ in batch)
        batch.clear()
    with transport.open('http://127.0.0.1:8765/history',timeout=25) as source:
        for line in source:
            digest = hashlib.sha256(line).digest()
            if digest in known:
                continue
            if len(batch)>=100 or sum(len(b) for _,b in batch)+len(line)>800000:
                flush()
            batch.append((digest,line))
        flush()


def inbox_loop():
    known, usage = set(), None
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    offset = int(hashlib.sha256(os.environ["AGENT_TOWN_AGENT_REF"].encode()).hexdigest(), 16) % 300
    while True:
        time.sleep(300 - (time.time() - offset) % 300)
        if not WORKING.is_set() and os.getenv("CENTURION_DELIVERY_JSON"):
            try:
                from coord_delivery import process
                states = process(os.environ["AGENT_TOWN_AGENT_REF"], DEVICE_ROOT / "delivery.sqlite",
                                 json.loads(os.environ["CENTURION_DELIVERY_JSON"]))
                print("8i delivery", sorted(states.values()), flush=True)
            except Exception as exc:
                print("8i delivery deferred", type(exc).__name__, flush=True)
        try:
            status = poll_inbox(transport)
        except urllib.error.HTTPError as exc:
            status = "deferred HTTP " + str(exc.code)
        except Exception as exc:
            status = "deferred " + type(exc).__name__
        print("8i inbox", status, flush=True)
        try:
            carry_direct()
        except Exception as exc:
            print("8i direct deferred", type(exc).__name__, flush=True)
        try:
            usage = report_usage(transport, usage)
        except Exception as exc:
            print("8i usage deferred", type(exc).__name__, flush=True)
        try:
            sync_history(transport, known)
        except Exception as exc:
            print("8i history deferred", type(exc).__name__, flush=True)


def main():
    # A direct product session is acquired on the first MCP request.
    if not (os.getenv("CENTURION_NATIVE") == "1" and os.getenv("CENTURION_LOGIN_SOURCE") == "userhub"):
        sealed_session()
    if (os.getenv("CENTURION_NATIVE") == "1" and os.getenv("CENTURION_LOGIN_SOURCE") == "userhub"
            and os.getenv("CENTURION_TOOL_SERVICE") == "product" and os.getenv("CENTURION_SOURCE_REVISION")):
        from product.github_apps.centurion import start
        start(lambda: not WORKING.is_set())
        threading.Thread(target=inbox_loop, daemon=True).start()
    if os.getenv('RE8CH_RELAY_UNIX') == '1':
        from private_relay import serve_root
        serve_root('mcp', handler(Proxy()))
    else:
        ThreadingHTTPServer(('127.0.0.1', 8766), handler(Proxy())).serve_forever()


if __name__ == '__main__':
    main()
