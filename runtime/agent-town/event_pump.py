"""Consume existing Federation task leases; never owns model or shell credentials.
Run as a separate UID/container with private pump state, no shared PID namespace,
and the existing controller RPC credential mounted only into this container.
No GitHub issue scan or child-dispatch ownership is introduced.
"""
import concurrent.futures
import base64
import datetime as dt
import hashlib
import http.client
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import ssl
import sys
import time
import threading
import urllib.error
import urllib.parse
import urllib.request

LOG = logging.getLogger('agenttown-event-pump')
OWNERS = {'re8ch/service-backend', 'strata-silica/storage-gitops', 'siren-observer/observability-gitops'}
AGENT = os.getenv('AGENT_TOWN_AGENT_REF', 'centurion-aurora')
CHANNEL = os.getenv('AGENT_TOWN_CHANNEL_REF', '')
TASK = os.getenv('AGENT_TOWN_TASK_REF', '')
STATE = Path(os.getenv('PUMP_STATE', '/pump-state'))
LEASE_SECONDS = 900
CANONICAL_AGENTS = frozenset(('centurion-aurora', 'centurion-eclipse', 'centurion-magnetar', 'centurion-nebula', 'centurion-pulsar', 'centurion-quasar', 'centurion-redshift', 'centurion-solaris', 'centurion-supernova', 'centurion-zenith', 'centurion-orogeny', 'centurion-subduction', 'centurion-uplift', 'centurion-seismicity', 'centurion-folding', 'centurion-sedimentation', 'centurion-volcanism', 'centurion-karstification', 'centurion-erosion', 'centurion-faulting', 'centurion-cyclone', 'centurion-halo', 'centurion-blizzard', 'centurion-thunderstorm', 'centurion-rainbow', 'centurion-lightning', 'centurion-monsoon', 'centurion-virga', 'centurion-chinook', 'centurion-waterspout', 'centurion-thermocline', 'centurion-seiche', 'centurion-downwelling', 'centurion-maelstrom', 'centurion-upwelling', 'centurion-tsunami', 'centurion-neaptide', 'centurion-springtide', 'centurion-ekman', 'centurion-succession', 'centurion-pollination', 'centurion-bioluminescence', 'centurion-metamorphosis', 'centurion-langmuir', 'centurion-germination', 'centurion-mycorrhiza', 'centurion-phototropism', 'centurion-migration', 'centurion-symbiosis', 'centurion-bloom'))

def managed_transport():
    mode = os.getenv('AGENT_TOWN_EXECUTOR_TRANSPORT', 'local-pod')
    if mode not in {'local-pod', 'managed-cube'}:
        raise ValueError('unreviewed executor transport')
    return mode == 'managed-cube'

def event_id(*parts):
    return 'codex-' + hashlib.sha256('\x1f'.join(str(p) for p in parts).encode()).hexdigest()[:40]

def atomic(path, value):
    temporary = path.with_suffix('.pending')
    temporary.write_text(json.dumps(value, indent=2))
    temporary.chmod(0o600)
    with temporary.open('r+') as file:
        os.fsync(file.fileno())
    temporary.replace(path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def rpc(name, payload):
    if not re.fullmatch(r'[a-z_]+', name):
        raise ValueError('invalid fixed RPC')
    base = os.environ['IDENTITY_REST_URL'].rstrip('/')
    key = os.environ['IDENTITY_SERVICE_KEY']
    request = urllib.request.Request(base + '/rpc/' + name, data=json.dumps(payload).encode(), headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    # Internal service traffic never follows public proxy settings or redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            raise ValueError('RPC redirects are forbidden')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=20) as response:
        return json.load(response)

def public_github(path):
    if not path.startswith('/repos/'):
        raise ValueError('invalid fixed source request')
    request = urllib.request.Request('https://api.github.com' + path, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'agenttown-public-source-intake'})
    # Do not attach the controller RPC key, a GitHub token, or the model key.
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)

def managed_repository(owner):
    return isinstance(owner, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', owner)) and owner.split('/')[1] not in {'.', '..'}

def source_revision(owner):
    if not (managed_repository(owner) if managed_transport() else owner in OWNERS):
        raise ValueError('source owner is not reviewed')
    environment = {'PATH': os.environ['PATH'], 'HOME': '/tmp', 'GIT_TERMINAL_PROMPT': '0'}
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CURL_CA_BUNDLE', 'GIT_SSL_CAINFO'):
        if name in os.environ:
            environment[name] = os.environ[name]
    ref = 'HEAD' if managed_transport() else 'refs/heads/main'
    result = subprocess.run(['git', 'ls-remote', 'https://github.com/' + owner + '.git', ref], text=True, capture_output=True, timeout=60, env=environment)
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != 1 or not re.fullmatch(r'[a-f0-9]{40}\s+' + re.escape(ref), lines[0]):
        raise ValueError('immutable source revision is unavailable')
    return lines[0].split()[0]

def source_envelope(task):
    owner = task.get('sourceRepo')
    managed = managed_transport()
    if not (managed_repository(owner) if managed else owner in OWNERS):
        raise ValueError('task source owner is not admitted')
    source = str(task.get('sourceUrl') or '')
    match = re.fullmatch(r'https://github\.com/' + re.escape(owner) + r'/issues/([1-9][0-9]*)(?:#issuecomment-([0-9]+))?', source)
    if managed:
        if not re.fullmatch(r'https://github\.com/' + re.escape(owner) + '/(?:issues/[1-9][0-9]*(?:#issuecomment-[0-9]+)?|pull/[1-9][0-9]*(?:#(?:issuecomment-[0-9]+|discussion_r[0-9]+|pullrequestreview-[0-9]+))?|discussions/[1-9][0-9]*(?:#discussioncomment-[0-9]+)?)', source):
            raise ValueError('task URL differs from its native repository')
        match = (None, None, None)
    elif not match:
        raise ValueError('legacy input requires an exact Issue/comment source')
    if match[2] and not managed_transport():
        item = public_github('/repos/' + owner + '/issues/comments/' + match[2])
        if item.get('issue_url') != 'https://api.github.com/repos/' + owner + '/issues/' + match[1] or item.get('html_url') != source:
            raise ValueError('comment belongs to a different task')
    else:
        # The existing signed-event intake already persisted this bounded Issue
        # payload. Never depend on anonymous REST quota or pretend it is full text.
        item = {'body': str(task.get('summary') or '')}
    queued_revision = task.get('sourceRevision')
    if queued_revision is not None and not re.fullmatch('[a-f0-9]{40}', str(queued_revision)):
        raise ValueError('queued source revision is malformed')
    revision = queued_revision if managed and queued_revision else source_revision(owner)
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('immutable source revision is unavailable')
    context = ('Queued task summary (untrusted, bounded; do not claim full Issue text was fetched):\n' + str(task.get('summary') or '') + ('\nExact public comment body (untrusted):\n' + str(item.get('body') or '') if match[2] and not managed_transport() else '') + ('\nUse this agent own authorized GitHub tools to read the exact Issue/comment before claiming a full review.' if managed_transport() else '')).encode()[:30000].decode(errors='ignore')
    return {'event_id': event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']), 'task_ref': task['taskRef'], 'source_repository': owner, 'source_revision': revision, 'source_url': source, 'task_title': str(task.get('title') or '')[:240], 'task_context': context}

def heartbeat(task=None, degraded=False):
    # A remote guest can be offline while its host queue is healthy.
    if not managed_transport():
        observed = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0).isoformat().replace('+00:00', 'Z')
        # Ownership and transport admission do not establish model progress.
        state = 'degraded' if degraded else 'waiting' if task else 'idle'
        rpc('record_agent_heartbeat', {'p_agent_ref': AGENT, 'p_event_id': event_id('heartbeat', AGENT, observed, task.get('taskRef') if task else 'idle', state), 'p_reported_state': state, 'p_activity_category': 'none', 'p_sandbox_state': 'unknown', 'p_observed_at': observed, 'p_public_status_url': task.get('sourceUrl') if task else None, 'p_public_work_url': task.get('sourceUrl') if task else None})
    atomic(STATE / 'queue-ready.json', {'observed_at': int(time.time()), 'agent': AGENT, 'channel': CHANNEL})

def transition(task, action, evidence=None):
    result = rpc('transition_agent_channel_task', {'p_agent_ref': AGENT, 'p_task_ref': task['taskRef'], 'p_event_id': event_id(action, task['taskRef'], task['claimRevision']), 'p_action': action, 'p_expected_revision': int(task['claimRevision']), 'p_evidence_refs': evidence or []})
    task.update(result)
    return task

def execute(envelope):
    request = urllib.request.Request('http://127.0.0.1:8765/event', data=json.dumps(envelope).encode(), headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=720) as response:
        return json.load(response)


def managed_credentials():
    key = os.environ.get('IDENTITY_SERVICE_KEY','')
    custody = os.environ.get('AGENT_TOWN_CUSTODY_SERVICE_TOKEN','')
    if not custody and os.getenv('AGENT_TOWN_CUSTODY_TOKEN_SOURCE') == 'projected-service-account':
        # This token is mounted only into the trusted pump, never the old
        # supervisor, a guest or an official model process. RBAC grants GET on
        # exactly this existing Secret and no list/watch/write operations.
        root = Path('/var/run/secrets/agent-town-pump')
        service_token = (root / 'token').read_text().strip()
        if not service_token or len(service_token) > 16384:
            raise ValueError('projected pump identity unavailable')
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                raise ValueError('fixed custody lookup redirects forbidden')
        request = urllib.request.Request('https://kubernetes.default.svc/api/v1/namespaces/credential-broker/secrets/agent-session-custody-service',
            headers={'Authorization': 'Bearer ' + service_token, 'Accept': 'application/json'})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(root / 'ca.crt'))))
        with opener.open(request, timeout=15) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError('fixed custody lookup exceeds boundary')
        secret = json.loads(raw)
        if (secret.get('kind') != 'Secret' or secret.get('metadata', {}).get('namespace') != 'credential-broker'
                or secret.get('metadata', {}).get('name') != 'agent-session-custody-service'):
            raise ValueError('fixed custody lookup identity differs')
        custody = base64.b64decode(secret['data']['token'], validate=True).decode()
    if not key or not custody or max(len(key), len(custody)) > 16384:
        raise ValueError('trusted pump dual service credential binding required')
    return key, custody


def native_event(action, task, envelope):
    if action not in {'submit', 'status', 'result'} or not managed_transport():
        raise ValueError('fixed managed action required')
    key, custody = managed_credentials()
    body = json.dumps({'action':action, 'channelRef':CHANNEL, 'taskRef':task['taskRef'],
                       'claimRevision':int(task['claimRevision']), 'envelope':envelope}, separators=(',', ':')).encode()
    if len(body) > 48000:
        raise ValueError('managed envelope exceeds provider boundary')
    # Fixed CONNECT ignores ambient proxy/NO_PROXY and verifies the public
    # authority end to end. No credential is sent before target TLS succeeds.
    connection = http.client.HTTPSConnection('identity-egress.egress-fabric.svc.cluster.local', 17893,
        timeout=180 if action == 'submit' else 25, context=ssl.create_default_context())
    try:
        connection.set_tunnel('tools.service.re8ch.com', 443)
        connection.request('POST', '/internal/managed-agent-event', body=body,
            headers={'Authorization':'Bearer '+key, 'X-RE8CH-Custody-Service-Token':custody, 'Content-Type':'application/json'})
        response = connection.getresponse()
        raw = response.read((2 << 20) + 1)
        if response.status != 200 or len(raw) > 2 << 20:
            raise RuntimeError('managed provider admission or readback unavailable')
        try:
            value=json.loads(raw)
        except ValueError:
            raise RuntimeError('managed provider JSON readback unavailable') from None
        if not isinstance(value,dict):
            raise RuntimeError('managed provider typed readback unavailable')
        return value
    finally:
        connection.close()


def managed_reply(reply, task, checkpoint):
    envelope = checkpoint['envelope']
    if (reply.get('state') not in {'accepted','running','completed','unknown','blocked'}
            or reply.get('eventId') != envelope['event_id']
            or reply.get('eventSHA') != hashlib.sha256(envelope['event_id'].encode()).hexdigest()
            or reply.get('sourceRevision') != envelope['source_revision']
            or reply.get('taskRef') != task['taskRef']
            or type(reply.get('claimRevision')) is not int
            or not 1 <= reply['claimRevision'] <= int(task['claimRevision'])):
        raise ValueError('managed reply differs from the accepted task/source')
    for key in ('eventSHA','envelopeSHA'):
        if not re.fullmatch('[a-f0-9]{64}', str(reply.get(key,''))):
            raise ValueError('managed reply commitment missing')
    for key in ('authorizationId','runtimeUID'):
        if not re.fullmatch('[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}', str(reply.get(key,''))):
            raise ValueError('managed runtime/grant binding missing')
    proof = {k:reply[k] for k in ('eventSHA','envelopeSHA','authorizationId','runtimeUID','claimRevision')}
    if checkpoint.get('native_proof') and checkpoint['native_proof'] != proof:
        raise ValueError('managed immutable event proof changed')
    checkpoint['native_proof'] = proof
    return reply


def managed_result(reply, checkpoint):
    envelope = checkpoint['envelope']
    receipt = reply.get('receipt')
    if (not reply.get('sourceReady') or not isinstance(receipt,dict)
            or receipt.get('event_id') != envelope['event_id']
            or receipt.get('source_repository') != envelope['source_repository']
            or receipt.get('source_revision') != envelope['source_revision']
            or receipt.get('task_ref') != envelope['task_ref']):
        raise ValueError('managed completion receipt differs')
    for field, digest in (('reportBase64','reportSHA256'),('patchBase64','patchSHA256')):
        encoded = reply.get(field)
        expected = reply.get(digest)
        if not isinstance(encoded,str) or len(encoded) > 700000 or not re.fullmatch('[a-f0-9]{64}',str(expected or '')):
            raise ValueError('bounded managed result artifact required')
        data = base64.b64decode(encoded, validate=True)
        if len(data) > 512 << 10 or hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('managed result artifact commitment differs')
        if receipt.get('report_sha256' if field=='reportBase64' else 'patch_sha256') != expected:
            raise ValueError('driver and provider artifact commitments differ')
    return receipt


def execute_managed(task, checkpoint, checkpoint_path, admitted):
    envelope = checkpoint['envelope']
    deadline = time.monotonic() + 660
    if not checkpoint.get('native_submit_started'):
        # A lost response must only inspect; a process restart never submits a
        # second model event. The guest separately persists its dispatch fence.
        checkpoint['native_submit_started'] = True
        atomic(checkpoint_path, checkpoint)
        try:
            reply = managed_reply(native_event('submit', task, envelope), task, checkpoint)
            atomic(checkpoint_path, checkpoint)
        except (OSError, RuntimeError, http.client.HTTPException):
            reply = None
    else:
        reply = None
    while time.monotonic() < deadline:
        if reply is not None:
            if reply['state'] in {'accepted','running','completed'}:
                admitted.set()
            if reply['state'] == 'completed':
                final = managed_reply(native_event('result',task,envelope),task,checkpoint)
                return managed_result(final,checkpoint)
            if reply['state'] in {'blocked','unknown'}:
                break
        time.sleep(5)
        try:
            reply = managed_reply(native_event('status',task,envelope),task,checkpoint)
            atomic(checkpoint_path,checkpoint)
        except (OSError, RuntimeError, http.client.HTTPException):
            reply = None
    return {'event_id':envelope['event_id'],'task_ref':task['taskRef'],'source_revision':envelope['source_revision'],
            'status':'blocked','task_result':'BLOCKED','runtime_acceptance':'not-performed'}

def result_action(task, result):
    # Source assessment cannot complete a broad runtime incident or delivery task.
    source_only = 'scope:source-review' in (task.get('labels') or [])
    own_tools = not managed_transport() or bool(re.fullmatch(r'own-mcp-read:[a-f0-9]{64}', str(result.get('runtime_acceptance', ''))))
    return 'complete' if source_only and own_tools and result.get('status') == 'completed' and result.get('task_result') in {'READY', 'NO_ACTION'} else 'block'

def prepare_admission(task, checkpoint):
    # An existing native manifest binds its original revision. Never change
    # that revision while recovering an uncertain submission.
    if checkpoint.get('native_submit_started'):
        return
    expiry = dt.datetime.fromisoformat(task['claimExpiresAt'].replace('Z', '+00:00'))
    # Allow 180s for native preparation and one 60s renewal interval.
    if expiry <= dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=240):
        transition(task, 'renew')


GUEST_CHANNELS = frozenset({"town-test-courier", "town-test-host", "town-test-scout"})


def guest_source(task):
    return (task.get("channelRef") == AGENT
            and task.get("sourceRepo") == "8iops/agent-gitops"
            and re.fullmatch(r"https://github\.com/8iops/agent-gitops/issues/999(?:#issuecomment-[1-9][0-9]*)?",
                             str(task.get("sourceUrl") or "")) is not None)


def schedule_rest(result):
    seconds = result.get('rest_seconds')
    if type(seconds) is int and 1 <= seconds <= 86400:
        atomic(STATE / (event_id(AGENT, CHANNEL) + '.wake'),
               {'until': time.time() + seconds})


def resting():
    path = STATE / (event_id(AGENT, CHANNEL) + '.wake')
    if not path.exists():
        return False
    if time.time() < json.loads(path.read_text())['until']:
        return True
    path.unlink()
    return False


def explore_idle():
    # A reviewed source permits discovery only. Never synthesize a task/lease.
    owner = os.getenv('AGENT_TOWN_IDLE_SOURCE')
    if not owner or TASK or AGENT in GUEST_CHANNELS:
        return
    if owner not in OWNERS or AGENT not in CANONICAL_AGENTS:
        raise ValueError('idle source is not reviewed')
    path = STATE / (event_id(AGENT, CHANNEL, owner) + '.discovery')
    state = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    if now < state.get('next_probe', 0):
        return
    # Reserve the attempt before network I/O so failures/restarts cannot spin.
    state['next_probe'] = now + 3600
    atomic(path, state)
    revision = source_revision(owner)
    if revision == state.get('source_revision'):
        return
    state.update(source_revision=revision, source_repository=owner,
                 candidate_id=event_id(AGENT, CHANNEL, owner, revision),
                 observed_at=now, status='awaiting-admission')
    atomic(path, state)
    LOG.info('new idle source candidate awaiting admission')


def cycle():
    guest = AGENT in GUEST_CHANNELS
    if guest:
        # A single shared claim would let the first reader consume a peer's event.
        if CHANNEL != AGENT or not managed_transport():
            raise ValueError("dedicated guest channel and managed transport required")
    elif not CHANNEL or CHANNEL in GUEST_CHANNELS or AGENT not in CANONICAL_AGENTS:
        raise ValueError('explicit channel and registered agent identity required')
    if managed_transport():
        managed_credentials()
    STATE.mkdir(parents=True, exist_ok=True)
    asleep = resting()
    tasks = rpc('agent_bulletin_for_agent', {'p_agent_ref': AGENT, 'p_channel_ref': CHANNEL}) or []
    now = dt.datetime.now(dt.timezone.utc)
    for task in tasks:
        if managed_transport():
            # The legacy scheduler reserves only explicitly labelled work for Cube.
            labels = task.get('labels')
            if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
                continue
            if {label for label in labels if label.startswith('executor:')} != {'executor:managed-cube'}:
                continue
            if guest and not guest_source(task):
                continue
        if TASK and task.get('taskRef') != TASK:
            continue
        if not (managed_repository(task.get('sourceRepo')) if managed_transport() else task.get('sourceRepo') in OWNERS) or task.get('state') in {'completed', 'cancelled'}:
            continue
        checkpoint_path = STATE / (event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']) + '.json')
        checkpoint = json.loads(checkpoint_path.read_text()) if checkpoint_path.exists() else {}
        if checkpoint.get('result_applied'):
            continue
        # Rest defers new work, never status/result recovery of an uncertain submit.
        if asleep and not (managed_transport() and checkpoint.get('native_submit_started') is True):
            continue
        expires = task.get('claimExpiresAt')
        expired = not expires or dt.datetime.fromisoformat(expires.replace('Z', '+00:00')) <= now
        if task.get('state') != 'open' and task.get('claimedBy') != AGENT and not expired:
            continue
        if task.get('state') == 'open' or task.get('claimedBy') != AGENT or expired:
            claimed = rpc('claim_agent_channel_task', {'p_agent_ref': AGENT, 'p_task_ref': task['taskRef'], 'p_event_id': event_id('claim', AGENT, task['taskRef'], task['claimRevision']), 'p_lease_seconds': LEASE_SECONDS})
            if guest and any(claimed.get(k, task[k]) != task[k] for k in
                             ('channelRef', 'taskRef', 'sourceRepo', 'sourceUrl', 'sourceUpdatedAt', 'labels')):
                raise ValueError('guest source changed during claim')
            task.update(claimed)
        if task.get('claimedBy') != AGENT:
            raise ValueError('task lease is not owned by this worker')
        if task['state'] != 'in_progress':
            transition(task, 'start')
        if not checkpoint:
            checkpoint = {'event_id': event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']), 'task_ref': task['taskRef'], 'source_updated_at': task['sourceUpdatedAt'], 'envelope': source_envelope(task), 'child_run_registered': False}
            atomic(checkpoint_path, checkpoint)
        heartbeat(task)
        admitted = threading.Event()
        managed = managed_transport()
        if managed:
            prepare_admission(task, checkpoint)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(execute_managed, task, checkpoint, checkpoint_path, admitted) if managed else pool.submit(execute, checkpoint['envelope'])
            while True:
                try:
                    result = future.result(timeout=60)
                    break
                except concurrent.futures.TimeoutError:
                    # Revision CAS rejects stolen/expired ownership; never forge renewal.
                    # Source preparation may still hold its original revision.
                    # Its first 180s fit the existing 900s lease; only renew once
                    # the immutable native event manifest has been admitted.
                    if not managed or admitted.is_set():
                        transition(task, 'renew')
                    heartbeat(task)
        if result.get('event_id') != checkpoint['envelope']['event_id'] or result.get('source_revision') != checkpoint['envelope']['source_revision']:
            raise ValueError('runtime receipt differs from accepted event/source')
        checkpoint['receipt'] = result
        atomic(checkpoint_path, checkpoint)
        evidence = [task['sourceUrl']]
        if re.fullmatch('[a-f0-9]{64}', str(result.get('report_sha256') or '')):
            evidence.append('urn:sha256:' + result['report_sha256'])
        action = result_action(task, result)
        transition(task, action, evidence)
        if action == 'complete':
            schedule_rest(result)
        if guest and action == 'complete':
            checkpoint['completed_guest'] = AGENT
        checkpoint['result_applied'] = True
        checkpoint['task_revision'] = task['claimRevision']
        atomic(checkpoint_path, checkpoint)
        heartbeat()
        return True
    heartbeat()
    if not asleep:
        explore_idle()
    return False

def worker_lock():
    STATE.mkdir(parents=True, exist_ok=True)
    lock = (STATE / 'worker.lock').open('a+')
    os.chmod(STATE / 'worker.lock', 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        lock.close()
        raise
    return lock

def healthy():
    try:
        ready = json.loads((STATE / 'queue-ready.json').read_text())
        return ready['agent'] == AGENT and ready['channel'] == CHANNEL and 0 <= time.time() - ready['observed_at'] <= 180
    except (OSError, ValueError, KeyError):
        return False

def main():
    # A second process sharing this agent state cannot bypass agent-level SQL leases.
    lock = worker_lock()
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            cycle()
        except urllib.error.HTTPError as error:
            (STATE / 'queue-ready.json').unlink(missing_ok=True)
            LOG.warning('fixed transport returned HTTP %s; task retained for recovery', error.code)
        except Exception:
            (STATE / 'queue-ready.json').unlink(missing_ok=True)
            LOG.warning('task interrupted; retained lease/checkpoint requires reconciliation')
        # This is bounded queue consumption, not a GitHub Issue scan or LLM timer.
        time.sleep(15)

if __name__ == '__main__':
    if sys.argv[1:] == ['--health']:
        raise SystemExit(0 if healthy() else 1)
    main()
