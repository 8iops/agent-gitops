"""One opt-in loop per owner. No checkout, code execution or GitHub merge."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import time

import owner_edits as edits
from product.github_apps import owner_identity as identity
from owner_edits import _require
from product.github_apps.installer import github_api

ROOT = '/repos/' + edits.REPO
ORDER = '8i-order-v1\n'
RESULT = '8i-result-v1\n'
LABELS = {'8i:ready', 'agent:working'}


def connect(scope=edits.REPO):
    _require(scope == edits.REPO or scope in edits.PRODUCTS)
    conn = http.client.HTTPConnection('127.0.0.1', 8768, timeout=90)
    try:
        conn.request('POST', '/', json.dumps(dict(repository=scope, write=True)),
                     {'X-Centurion': 'github'})
        reply = conn.getresponse()
        _require(reply.status == 200)
        data = json.load(reply)
        ref = os.environ['AGENT_TOWN_AGENT_REF']
        worker = ref.removeprefix('centurion-')
        _require(ref == 'centurion-' + worker and worker in identity.AGENT_BOTS
                 and data.get('actor') == identity.account(worker)[0])
        api = github_api(data['token'])
        api.agent = worker
        if scope != edits.REPO:
            _require(re.fullmatch(r're8ch/[a-zA-Z0-9_.-]+', data['repository']))
            api.root = '/repos/' + data['repository']
            api.scope = scope
        return api
    finally:
        conn.close()


def pages(api, route):
    for page in range(1, 11):
        sep = '&' if '?' in route else '?'
        rows = api('GET', route + sep + 'per_page=100&page=' + str(page), None)
        _require(type(rows) is list)
        yield from rows
        if len(rows) < 100:
            return
    raise edits.Rejected('pagination limit')


def eligible(issue):
    return ('pull_request' not in issue and issue['state'] == 'open' and
            not issue.get('locked') and LABELS <= {x['name'] for x in issue['labels']})


def current(api, number, agent):
    route = getattr(api, 'root', ROOT) + '/issues/' + str(number)
    issue = api('GET', route, None)
    if issue['number'] != number or not eligible(issue):
        return
    latest = None
    done = set()
    for row in pages(api, route + '/comments'):
        user = row['user'] or {}
        if user.get('type') != 'Bot':
            continue
        body = row.get('body') or ''
        if user.get('login') == 'github-actions[bot]' and body.startswith(ORDER):
            latest = row
        elif identity.worker(user, agent) and body.startswith(RESULT):
            result = json.loads(body[len(RESULT):], object_pairs_hook=edits._unique)
            if result['issue'] == number and result['agent'] == agent:
                done.add(result['fence'])
    if not latest:
        return
    order = json.loads(latest['body'][len(ORDER):], object_pairs_hook=edits._unique)
    _require(set(order) == {'issue','agent','fence','revision','path','first','last','description'})
    _require(type(order['issue']) is int and order['issue'] == number)
    _require(re.fullmatch('[0-9a-f]{32}', order['fence']))
    if order['agent'] != agent or order['fence'] in done:
        return
    _require(edits.permitted(getattr(api, 'scope', edits.REPO), order['path']) and re.fullmatch('[0-9a-f]{40}', order['revision']))
    edits._plain(order['description'])
    _require(order['description'].strip() and len(order['description'].encode()) <= 2048)
    return latest['id'], order


def source_at(api, revision, path):
    commit = api('GET', getattr(api, 'root', ROOT) + '/git/commits/' + revision, None)
    _require(commit['sha'] == revision)
    tree = commit['tree']['sha']
    for part in path.split('/'):
        _require(re.fullmatch('[a-f0-9]{40}', tree))
        listing = api('GET', getattr(api, 'root', ROOT) + '/git/trees/' + tree, None)
        _require(not listing['truncated'] and listing['sha'] == tree)
        entry, = [x for x in listing['tree'] if x['path'] == part]
        tree = entry['sha']
        if part != path.split('/')[-1]:
            _require(entry['type'] == 'tree' and entry['mode'] == '040000')
    _require(entry['type'] == 'blob' and entry['mode'] == '100644' and entry['size'] <= 262144)
    _require(re.fullmatch('[a-f0-9]{40}', tree))
    blob = api('GET', getattr(api, 'root', ROOT) + '/git/blobs/' + tree, None)
    _require(blob['sha'] == tree and blob['encoding'] == 'base64')
    data = base64.b64decode(blob['content'].replace('\n', ''), validate=True)
    _require(len(data) == entry['size'])
    _require(hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() == tree)
    return data


def process(api, number, agent, deadline, home):
    request = current(api, number, agent)
    if request is None:
        return
    _, order = request
    fence = order['fence']
    # Durable at-most-once reservation, even if a turn or POST times out.
    # A coordinator must issue a new fence after an ambiguous failure.
    marker = home / ('.owner-edit-' + agent + '-' + str(number) + '-' + fence)
    if marker.exists():
        return
    source = source_at(api, order['revision'], order['path'])
    grant = edits.Grant(fence, 'centurion-' + agent, getattr(api, 'scope', edits.REPO), order['revision'],
                        order['path'], hashlib.sha256(source).hexdigest(),
                        order['first'], order['last'])
    edits.prompt_fields(grant, source)
    deadline()
    with marker.open('xb') as stream:
        os.fsync(stream.fileno())
    proposal = edits.propose(grant, source, order['description'])
    edit = proposal['edit']
    edits.validate(grant, source, json.dumps(edit, ensure_ascii=False).encode())
    body = RESULT + json.dumps(dict(issue=number, agent=agent, fence=fence, edit=edit, tokens=proposal['tokens']),
                               ensure_ascii=False, separators=(',', ':'))
    if current(api, number, agent) != request:
        return
    deadline()
    receipt = api('POST', getattr(api, 'root', ROOT) + '/issues/' + str(number) + '/comments', {'body': body})
    _require(identity.matches(receipt['user'], identity.account(agent)) and receipt['body'] == body)
    print('owner-edit posted', agent, number, 'tokens', proposal['tokens'], flush=True)


def run(lock, deadline):
    ref = os.environ['AGENT_TOWN_AGENT_REF']
    _require(ref in ('centurion-zenith', 'centurion-solaris'))
    agent = ref.split('-')[1]
    sessions = {}
    while True:
        for scope in (edits.REPO, *edits.PRODUCTS):
            try:
                deadline()
                api, refresh = sessions.get(scope, (None, 0))
                if api is None or time.monotonic() >= refresh:
                    api = connect(scope)
                    sessions[scope] = api, time.monotonic() + 1200
                route = getattr(api, 'root', ROOT) + '/issues?state=open&labels=agent%3Aworking'
                for issue in pages(api, route):
                    multi = (scope in edits.PRODUCTS and 'pull_request' not in issue and
                             not issue.get('locked') and '8i:ready' not in {x['name'] for x in issue['labels']})
                    if not multi and not eligible(issue):
                        continue
                    if not lock.acquire(blocking=False):
                        break
                    try:
                        if multi:
                            import owner_peer
                            owner_peer.process(api, issue, agent, deadline)
                        else:
                            process(api, issue['number'], agent, deadline, Path('/owner'))
                    except Exception:
                        print('owner-edit deferred', scope, agent, issue['number'], flush=True)
                    finally:
                        lock.release()
            except Exception:
                sessions.pop(scope, None)
                print('owner-edit poll unavailable', scope, agent, flush=True)
        time.sleep(60)
