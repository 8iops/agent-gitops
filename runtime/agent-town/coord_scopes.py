"""Refresh the current Agent's installed App scope independently of its read feed."""
import http.client
from product.github_apps.owner_links import branch_param, session_branch
import json
from pathlib import Path
import re

import owner_edits as edits
import scan_runtime as scan

WORKFLOW = ".github/workflows/owner-dispatch.yml"
REPORT = '.writer-inventory.json'


def inventory(home, data):
    """Persist only routing metadata, never a grant or a mass notification."""
    edits._require(type(data) is dict and set(data) == {'approved', 'missing'})
    active = catalog(data['approved'])
    missing = {}
    for row in data['missing']:
        slug = row['repository']
        scope = edits.binding(row['scope'], slug)
        edits._require(scope not in active and scope not in missing
                       and row['reason'] in ('missing', 'unverified', 'unavailable'))
        missing[scope] = dict(repository=slug, reason=row['reason'])
    report = dict(active=active, missing=missing)
    dest = home / REPORT
    try:
        previous = json.loads(dest.read_bytes())
    except (FileNotFoundError, ValueError):
        previous = None
    if report != previous:
        scan.save(dest, report)
        print('owner-registrations', len(active), len(missing), flush=True)
    return data['approved']


def installed():
    conn = http.client.HTTPConnection('127.0.0.1', 8768, timeout=240)
    try:
        conn.request('POST', '/writer-scopes', json.dumps(dict(repository='')),
                     {'X-Centurion': 'github'})
        reply = conn.getresponse()
        edits._require(reply.status == 200)
        return inventory(Path('/owner'), json.load(reply, object_pairs_hook=edits._unique))
    finally:
        conn.close()


def catalog(rows):
    """Reject ambiguous installs before exposing any of the new scope."""
    edits._require(type(rows) is list)
    by_id, names = {}, set()
    for row in rows:
        slug = row['repository']
        scope = edits.binding(row['scope'], slug)
        edits._require(scope not in by_id and slug.lower() not in names
                       and row['permissions'].get('issues') == 'write')
        by_id[scope] = slug
        names.add(slug.lower())
    return by_id


def request(home, agent, slug, repo, reason):
    """Persist a deduplicated request only. It never constitutes installation proof."""
    edits._require(type(repo['databaseId']) is int and repo['databaseId'] > 0
                   and repo['nameWithOwner'].lower() == slug.lower()
                   and repo['isArchived'] is False and repo['isDisabled'] is False)
    oid = (repo['object'] or {}).get('oid')
    edits._require(oid is None or re.fullmatch('[0-9a-f]{40}', oid))
    folder = home / '.grant-requests'
    scan.private_directory(folder)
    dest = folder / (scan.fingerprint(slug.lower()) + '.json')
    payload = dict(agent=agent, repository=slug, id=repo['databaseId'], workflow=oid,
                   reason=reason if oid else 'workflow')
    if dest.is_file():
        previous = json.loads(dest.read_bytes())
        if all(previous.get(k) == v for k, v in payload.items()):
            return
    scan.save(dest, payload)
    print('owner-access-request', agent, dest.stem, payload['reason'], flush=True)


def trusted(api, home):
    """Check the worker's current installation against the reviewed dispatch templates."""
    from owner_wake import workflow_pin
    rid = int(api.scope.split('/id-')[1])
    slug = api.root.removeprefix('/repos/')
    edits._require(edits.repository_for(api.scope).lower() == slug.lower())
    try:
        row = api('GET', api.root + '/contents/' + WORKFLOW + '?ref=' + branch_param(session_branch(api)), None)
    except RuntimeError as exc:
        if str(exc) != 'GitHub GET failed (404)':
            raise
        row = {}
    if row.get('sha') and getattr(api, '_trusted_dispatch_sha', None) == row['sha']:
        return True
    api._trusted_dispatch_sha = None
    if row:
        try:
            api._trusted_dispatch_sha = workflow_pin(slug, rid, lambda _: row)
            return True
        except (KeyError, ValueError):
            pass
    request(home, api.agent, slug, dict(databaseId=rid, nameWithOwner=slug, isArchived=False,
                                        isDisabled=False, object=dict(oid=row.get('sha'))), 'workflow')
    return False
