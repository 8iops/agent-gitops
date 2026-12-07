"""Consume existing Federation task leases; never owns model or shell credentials.
Run as a separate UID/container with private pump state, no shared PID namespace,
and the existing controller RPC credential mounted only into this container.
No GitHub issue scan or child-dispatch ownership is introduced.
"""
import concurrent.futures
import datetime as dt
import hashlib
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import time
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

def source_revision(owner):
    if owner not in OWNERS:
        raise ValueError('source owner is not reviewed')
    environment = {'PATH': os.environ['PATH'], 'HOME': '/tmp', 'GIT_TERMINAL_PROMPT': '0'}
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CURL_CA_BUNDLE', 'GIT_SSL_CAINFO'):
        if name in os.environ:
            environment[name] = os.environ[name]
    result = subprocess.run(['git', 'ls-remote', 'https://github.com/' + owner + '.git', 'refs/heads/main'], text=True, capture_output=True, timeout=60, env=environment)
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != 1 or not re.fullmatch(r'[a-f0-9]{40}\s+refs/heads/main', lines[0]):
        raise ValueError('immutable source revision is unavailable')
    return lines[0].split()[0]

def source_envelope(task):
    owner = task.get('sourceRepo')
    if owner not in OWNERS:
        raise ValueError('task source owner is not reviewed')
    source = str(task.get('sourceUrl') or '')
    match = re.fullmatch(r'https://github\.com/' + re.escape(owner) + r'/issues/([1-9][0-9]*)(?:#issuecomment-([0-9]+))?', source)
    if not match:
        raise ValueError('this pilot consumes exact Issue/comment sources only')
    if match[2]:
        item = public_github('/repos/' + owner + '/issues/comments/' + match[2])
        if item.get('issue_url') != 'https://api.github.com/repos/' + owner + '/issues/' + match[1] or item.get('html_url') != source:
            raise ValueError('comment belongs to a different task')
    else:
        # The existing signed-event intake already persisted this bounded Issue
        # payload. Never depend on anonymous REST quota or pretend it is full text.
        item = {'body': str(task.get('summary') or '')}
    revision = source_revision(owner)
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('immutable source revision is unavailable')
    context = ('Queued task summary (untrusted, bounded; do not claim full Issue text was fetched):\n' + str(task.get('summary') or '') + ('\nExact public comment body (untrusted):\n' + str(item.get('body') or '') if match[2] else '')).encode()[:30000].decode(errors='ignore')
    return {'event_id': event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']), 'task_ref': task['taskRef'], 'source_repository': owner, 'source_revision': revision, 'source_url': source, 'task_title': str(task.get('title') or '')[:240], 'task_context': context}

def heartbeat(task=None, degraded=False):
    observed = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0).isoformat().replace('+00:00', 'Z')
    rpc('record_agent_heartbeat', {'p_agent_ref': AGENT, 'p_event_id': event_id('heartbeat', AGENT, observed, task.get('taskRef') if task else 'idle', degraded), 'p_reported_state': 'degraded' if degraded else 'working' if task else 'idle', 'p_activity_category': 'coordination' if task else 'none', 'p_sandbox_state': 'unknown', 'p_observed_at': observed, 'p_public_status_url': task.get('sourceUrl') if task else None, 'p_public_work_url': task.get('sourceUrl') if task else None})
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

def result_action(task, result):
    # Source assessment cannot complete a broad runtime incident or delivery task.
    source_only = 'scope:source-review' in (task.get('labels') or [])
    return 'complete' if source_only and result.get('status') == 'completed' and result.get('task_result') in {'READY', 'NO_ACTION'} else 'block'

def cycle():
    if not CHANNEL or not re.fullmatch(r'centurion-(aurora|eclipse|magnetar|nebula|pulsar|quasar|redshift|solaris|supernova|zenith)', AGENT):
        raise ValueError('explicit channel and registered agent identity required')
    STATE.mkdir(parents=True, exist_ok=True)
    tasks = rpc('agent_bulletin_for_agent', {'p_agent_ref': AGENT, 'p_channel_ref': CHANNEL}) or []
    now = dt.datetime.now(dt.timezone.utc)
    for task in tasks:
        if TASK and task.get('taskRef') != TASK:
            continue
        if task.get('sourceRepo') not in OWNERS or task.get('state') in {'completed', 'cancelled'}:
            continue
        checkpoint_path = STATE / (event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']) + '.json')
        checkpoint = json.loads(checkpoint_path.read_text()) if checkpoint_path.exists() else {}
        if checkpoint.get('result_applied'):
            continue
        expires = task.get('claimExpiresAt')
        expired = not expires or dt.datetime.fromisoformat(expires.replace('Z', '+00:00')) <= now
        if task.get('state') != 'open' and task.get('claimedBy') != AGENT and not expired:
            continue
        if task.get('state') == 'open' or task.get('claimedBy') != AGENT or expired:
            claimed = rpc('claim_agent_channel_task', {'p_agent_ref': AGENT, 'p_task_ref': task['taskRef'], 'p_event_id': event_id('claim', AGENT, task['taskRef'], task['claimRevision']), 'p_lease_seconds': LEASE_SECONDS})
            task.update(claimed)
        if task.get('claimedBy') != AGENT:
            raise ValueError('task lease is not owned by this worker')
        if task['state'] != 'in_progress':
            transition(task, 'start')
        if not checkpoint:
            checkpoint = {'event_id': event_id(AGENT, task['taskRef'], task['sourceUpdatedAt']), 'task_ref': task['taskRef'], 'source_updated_at': task['sourceUpdatedAt'], 'envelope': source_envelope(task), 'child_run_registered': False}
            atomic(checkpoint_path, checkpoint)
        heartbeat(task)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(execute, checkpoint['envelope'])
            while True:
                try:
                    result = future.result(timeout=60)
                    break
                except concurrent.futures.TimeoutError:
                    # Revision CAS rejects stolen/expired ownership; never forge renewal.
                    transition(task, 'renew')
                    heartbeat(task)
        if result.get('event_id') != checkpoint['envelope']['event_id'] or result.get('source_revision') != checkpoint['envelope']['source_revision']:
            raise ValueError('runtime receipt differs from accepted event/source')
        checkpoint['receipt'] = result
        atomic(checkpoint_path, checkpoint)
        evidence = [task['sourceUrl']]
        if re.fullmatch('[a-f0-9]{64}', str(result.get('report_sha256') or '')):
            evidence.append('urn:sha256:' + result['report_sha256'])
        transition(task, result_action(task, result), evidence)
        checkpoint['result_applied'] = True
        checkpoint['task_revision'] = task['claimRevision']
        atomic(checkpoint_path, checkpoint)
        heartbeat()
        return True
    heartbeat()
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
