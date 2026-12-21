"""Supervise the existing private relays and isolated official event driver.

The Federation pump stays outside the guest. This process owns no queue or
provider credential and never starts an inference timer.
"""
import datetime as dt
import argparse
import base64
import uuid
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import time

CODE = Path('/opt/agent-town')
ROOT = Path('/root/.re8ch')
CONFIG = ROOT / 'runtime-launcher.json'
UUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
FILES = ('mcp_proxy.py', 'controlled_endpoint.py', 'model_relay.py',
         'private_relay.py', 'isolated_runtime.py', 'bridge.py', 'event_transport.py')
STOP = False


def private(path, directory=False):
    info = path.lstat()
    if (info.st_uid != 0 or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)):
        raise ValueError('private launcher custody differs')


def configuration():
    private(ROOT, True); private(CONFIG)
    fd = os.open(CONFIG, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError('launcher configuration exceeds boundary')
    value = json.loads(raw)
    validate(value)
    return value


def validate(value):
    if ('tenantOnly' in value and (value['tenantOnly'] is not True
            or not str(value.get('agentRef')).startswith('centurion-'))):
        raise ValueError('explicit Centurion tenant restriction required')
    if (set(value) - {'tenantOnly', 'managedAdmin'} != {'agentRef', 'runtimeUID', 'userId', 'model', 'cutoff'}
            or not re.fullmatch(r'centurion-[a-z]+|town-test-(?:courier|host|scout)', str(value['agentRef']))
            or not UUID.fullmatch(str(value['runtimeUID'])) or not UUID.fullmatch(str(value['userId']))
            or value['model'] not in {'gpt-6.1-sol', 'gpt-5.6-sol'}):
        raise ValueError('exact economical managed runtime configuration required')
    expiry = dt.datetime.fromisoformat(value['cutoff'].replace('Z', '+00:00'))
    if expiry.tzinfo is None:
        raise ValueError('explicit inference cutoff required')
    if 'managedAdmin' in value:
        admin_profile(value)
    info = CODE.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
        raise ValueError('trusted installed runtime required')
    for name in FILES:
        info = (CODE / name).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
            raise ValueError('trusted installed runtime file differs')


def admin_profile(value):
    # Only the independent custody writer projects this profile after verifying
    # AdminRecoveryProof. No command-line switch grants the role.
    profile = value.get('managedAdmin')
    if (not isinstance(profile, dict) or 'tenantOnly' in value
            or not value['agentRef'].startswith('centurion-')
            or set(profile) != {'authorizationId', 'version', 'providerSandboxId',
                                'grantExpiresAt', 'runtimeGeneration', 'planHash'}
            or not UUID.fullmatch(profile['authorizationId'])
            or type(profile['version']) is not int or profile['version'] < 1
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', profile['providerSandboxId'])
            or not re.fullmatch(r'[1-9][0-9]*', profile['runtimeGeneration'])
            or not re.fullmatch(r'[0-9a-f]{64}', profile['planHash'])):
        raise ValueError('sealed administrator profile required')
    return profile


def admin_admission(value, grant):
    profile = admin_profile(value)
    path = ROOT / 'session.json'
    private(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        raw = stream.read(32769)
    if len(raw) > 32768:
        raise ValueError('session metadata exceeds boundary')
    sealed = json.loads(raw)
    scope = {k: profile[k] for k in ('authorizationId', 'version', 'providerSandboxId')}
    scope.update(userId=value['userId'], runtimeUID=value['runtimeUID'],
                 custodyRef='credential://agent-session/' + value['runtimeUID'])
    now = dt.datetime.now(dt.timezone.utc)
    cutoff = dt.datetime.fromisoformat(value['cutoff'].replace('Z', '+00:00'))
    expiry = dt.datetime.fromisoformat(sealed['expiresAt'].replace('Z', '+00:00'))
    until = dt.datetime.fromisoformat(profile['grantExpiresAt'].replace('Z', '+00:00'))
    if (grant != profile['authorizationId'] or sealed.get('managedScope') != scope
            or type(sealed['managedScope']['version']) is not int
            or sealed.get('managedRuntimeGeneration') != profile['runtimeGeneration']
            or sealed.get('planHash') != profile['planHash']
            or not now < expiry <= until <= now + dt.timedelta(hours=24)
            or not now < cutoff <= until):
        raise ValueError('administrator custody differs or expired')


def configure(arguments):
    parser = argparse.ArgumentParser()
    for name in ('agent-ref', 'runtime-uid', 'user-id', 'model', 'cutoff'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--tenant-only', action='store_true')
    args = parser.parse_args(arguments)
    value = {'agentRef': args.agent_ref, 'runtimeUID': args.runtime_uid,
             'userId': args.user_id, 'model': args.model, 'cutoff': args.cutoff}
    if args.tenant_only:
        value['tenantOnly'] = True
    private(ROOT, True); validate(value)
    if args.tenant_only:
        # A running legacy driver must never be reused as a tenant-only one.
        lock = launcher_lock()
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            save_configuration(value)
        finally:
            os.close(lock)
    else:
        save_configuration(value)


def save_configuration(value):
    # Serialize refreshes with the first restriction so a stale refresh cannot
    # restore the previous scope after another writer commits.
    directory = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        store_configuration(value)
    finally:
        os.close(directory)


def store_configuration(value):
    if os.path.lexists(CONFIG):
        old = configuration()
        if 'managedAdmin' in old:
            raise ValueError('custody writer owns administrator profile')
        if old.get('tenantOnly'):
            value['tenantOnly'] = True
        if any(old[k] != value[k] for k in ('agentRef', 'runtimeUID', 'userId')):
            raise ValueError('existing launcher identity differs')
    os.environ.clear(); os.environ.update(environment(value))
    from mcp_proxy import sealed_session
    sealed_session()
    temporary = ROOT / ('runtime-launcher-' + os.urandom(8).hex() + '.pending')
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, sort_keys=True); stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, CONFIG)
    fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def environment(value):
    # No inherited model, GitHub, identity-service, proxy or shell credentials.
    return {'PATH': '/usr/bin:/bin', 'HOME': '/root', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONNOUSERSITE': '1', 'RE8CH_RELAY_UNIX': '1',
            'RE8CH_AGENT_USER_ID': value['userId'], 'RE8CH_AGENT_RUNTIME_UID': value['runtimeUID'],
            'RE8CH_AGENT_CUSTODY_ORGANIZATION': 're8ch',
            'RE8CH_MCP_ORGANIZATION': 're8ch' if value['agentRef'].startswith('town-test-') or value.get('tenantOnly') else 'admin',
            **({'AGENT_TOWN_TENANT_ONLY': '1'} if value.get('tenantOnly') else {}),
            'RE8CH_AGENT_SESSION_FILE': str(ROOT / 'session.json'),
            'RE8CH_TOOLS_ENDPOINT_FILE': str(ROOT / 'tools-endpoint.json'),
            'RE8CH_MODEL_CREDENTIAL_FILE': str(ROOT / 'model-credential.json'),
            'RE8CH_MODEL_ENDPOINT_FILE': str(ROOT / 'model-endpoint.json'),
            'AGENT_TOWN_AGENT_REF': value['agentRef'], 'AGENT_TOWN_MODEL': value['model'],
            'AGENT_TOWN_MODEL_ROUTE': 'ruiqi/' + value['model'],
            'AGENT_TOWN_COLLEAGUE_EXPIRES_AT': value['cutoff']}


def session_binding(sealed, grant):
    # Only correlate with independently verified provider records. These
    # local claims cannot authorize a session or prove a model invocation.
    payload = sealed[0].split('.')[1]
    session = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4))).get('session_id')
    if not isinstance(session, str) or not UUID.fullmatch(session):
        return None
    return {'sessionIdSHA256': hashlib.sha256(session.encode()).hexdigest(),
            'grantSHA256': hashlib.sha256(grant.encode()).hexdigest()}


def observe(value, children, launch_id, sequence):
    before = admission(value)
    if not app_ready():
        snapshot(value, 'starting', children)
        return False
    if admission(value) != before:
        raise ValueError('session changed during App Server probe')
    heartbeat = dict(before, launchId=launch_id, sequence=sequence) if before else None
    snapshot(value, 'listening', children, heartbeat)
    return True


def snapshot(value, state, children, heartbeat=None):
    processes = {name: {'pid': child.pid, 'running': child.poll() is None}
                 for name, child in children.items()}
    if state == 'listening' and (STOP or any(not p['running'] for p in processes.values())):
        state = 'starting'
    path = ROOT / 'runtime-launcher-status.json'
    temporary = ROOT / 'runtime-launcher-status.pending'
    fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump({'agentRef': value['agentRef'], 'runtimeUID': value['runtimeUID'],
                   'model': value['model'], 'state': state,
                   'appServerProof': 'thread/loaded/list' if state == 'listening' else None,
                   'observedAt': dt.datetime.now(dt.timezone.utc).isoformat(),
                   'heartbeat': heartbeat if state == 'listening' else None,
                   'children': processes}, stream)
        stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, path)


def terminate(children):
    # Stop the isolated driver before its relays; preserve all checkpoints.
    for name in ('isolated_runtime.py', 'model_relay.py', 'mcp_proxy.py'):
        child = children.get(name)
        if child and child.poll() is None:
            child.terminate()
            try: child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill(); child.wait(timeout=3)


def idle_reload(current, children):
    """Drain only between events, under the same lock as event_transport."""
    try:
        candidate = configuration()
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return current
    if ('managedAdmin' in current) != ('managedAdmin' in candidate):
        return current
    if current.get('tenantOnly') != candidate.get('tenantOnly'):
        return current
    if current == candidate or any(current[k] != candidate[k]
                                   for k in ('agentRef', 'runtimeUID', 'userId')):
        return current
    fd = os.open(ROOT / 'event-agent.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (info.st_uid or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError('event lock custody differs')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return current
        terminate(children)
        return candidate
    finally:
        os.close(fd)


def launcher_lock(inherited=None):
    fd = inherited if inherited is not None else os.open(ROOT / 'runtime-launcher.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('launcher lock custody differs')
    current = (ROOT / 'runtime-launcher.lock').lstat()
    if not os.path.samestat(info, current):
        raise ValueError('launcher lock changed')
    return fd


def app_ready():
    path = ROOT / 'relay/event.sock'
    try:
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
            return False
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(1)
            connection.connect(str(path))
            connection.sendall(b'GET /healthz HTTP/1.0\r\nHost: localhost\r\n\r\n')
            with http.client.HTTPResponse(connection) as response:
                response.begin()
                return response.status == 200 and response.read(64) == b'official-codex-rpc-verified-v1\n'
    except (OSError, http.client.HTTPException):
        return False


def admission(value):
    # A renewed session is published by the owner. Never cache or refresh its
    # token here. Refuse a changed identity even across a child crash.
    current = configuration()
    for field in ('agentRef', 'userId', 'runtimeUID', 'tenantOnly', 'managedAdmin'):
        if current.get(field) != value.get(field):
            raise ValueError('launcher identity changed')
    for marker in ('session.managed-pending', 'managed-session.lock'):
        if os.path.lexists(ROOT / marker):
            raise ValueError('custody transition in progress')
    # Only custody-owning processes validate these files; no credential is
    # returned to the provider, event envelope or model environment.
    os.environ.clear(); os.environ.update(environment(value))
    from controlled_endpoint import lease, MODEL_HOST, TOOLS_HOST
    from mcp_proxy import sealed_session
    from model_relay import credential
    sealed = sealed_session(); lease(str(ROOT / 'tools-endpoint.json'), TOOLS_HOST)
    lease(str(ROOT / 'model-endpoint.json'), MODEL_HOST)
    _, _, grant = credential()
    if environment(value)['RE8CH_MCP_ORGANIZATION'] == 'admin':
        admin_admission(value, grant)
    if not UUID.fullmatch(grant) or os.path.lexists(
            ROOT / ('managed-revoked-' + hashlib.sha256(grant.encode()).hexdigest())):
        raise ValueError('managed grant invalidated')
    return session_binding(sealed, grant)


def ensure():
    value = configuration()
    admission(value)
    ensure_singleton()
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if app_ready():
            return
        time.sleep(.25)
    raise ValueError('private event driver startup unavailable')


def ensure_singleton():
    fd = launcher_lock()
    try:
        try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: pass
        else:
            # Keep the same locked file description across exec.
            subprocess.Popen(['/usr/bin/python3', '-s', '-B', str(CODE / 'guest_launcher.py')],
                env={'PATH': '/usr/bin:/bin', 'HOME': '/root', 'TOWN_LAUNCH_LOCK': str(fd)},
                cwd='/', pass_fds=(fd,), close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
    finally: os.close(fd)


def main():
    if os.geteuid() != 0:
        raise ValueError('fixed trusted guest launcher required')
    if sys.argv[1:2] == ['--configure']:
        configure(sys.argv[2:])
    if sys.argv[1:] == ['--resume'] or sys.argv[1:2] == ['--configure']:
        # For a trusted post-boot hook. Endpoint leases may arrive after the guest.
        deadline = time.monotonic() + 120
        while True:
            try:
                ensure()
                return
            except Exception:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(5)
    boot_mode = sys.argv[1:] in (['--boot'], ['--boot-admin'])
    if boot_mode:
        # Run in the foreground under this guest's trusted boot hook. The
        # launcher lock remains the only process owner, even on repeated boot.
        while True:
            try:
                boot = configuration()
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                time.sleep(10)
                continue
            if sys.argv[1:] == ['--boot-admin']:
                admin_profile(boot)
            elif environment(boot)['RE8CH_MCP_ORGANIZATION'] != 're8ch':
                raise ValueError('tenant-only boot required')
            break
    elif sys.argv[1:] not in ([], ['--ensure']):
        raise ValueError('fixed trusted guest launcher required')
    if sys.argv[1:] == ['--ensure']:
        ensure(); return
    inherited = os.environ.pop('TOWN_LAUNCH_LOCK', None)
    fd = launcher_lock(int(inherited) if inherited else None)
    os.set_inheritable(fd, False)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    value = boot if boot_mode else configuration()
    env = environment(value)
    def stop(*_):
        global STOP
        STOP = True
    signal.signal(signal.SIGTERM, stop); signal.signal(signal.SIGINT, stop)
    delay = 2
    while not STOP:
        children = {}
        try:
            value = idle_reload(value, children)
            env = environment(value)
            for name in ('mcp_proxy.py', 'model_relay.py', 'isolated_runtime.py'):
                if name == 'isolated_runtime.py':
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline and not STOP:
                        if any(p.poll() is not None for p in children.values()):
                            raise ValueError('private relay unavailable')
                        if all((ROOT / 'relay' / (x + '.sock')).is_socket() for x in ('mcp', 'model')):
                            break
                        time.sleep(.25)
                    else: raise ValueError('private relay startup unavailable')
                admission(value)
                if STOP:
                    break
                children[name] = subprocess.Popen(['/usr/bin/python3', '-s', '-B', str(CODE / name)],
                    env=env, cwd='/', stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, close_fds=True)
            launch_id, sequence = str(uuid.uuid4()), 0
            snapshot(value, 'starting', children)
            while not STOP and all(p.poll() is None for p in children.values()):
                sequence += 1
                if observe(value, children, launch_id, sequence):
                    delay = 2
                time.sleep(5)
                if not STOP:
                    updated = idle_reload(value, children)
                    if updated != value:
                        value = updated
                        env = environment(value)
                        delay = 2
                        break
        except Exception:
            snapshot(value, 'waiting-for-owned-custody', children)
        finally:
            try:
                if children:
                    snapshot(value, 'stopped', children)
            finally:
                terminate(children)
        if not STOP:
            time.sleep(delay); delay = min(delay * 2, 60)
    snapshot(value, 'stopped', {})


if __name__ == '__main__':
    try: main()
    except Exception:
        print('managed guest launcher unavailable', file=sys.stderr); sys.exit(1)
