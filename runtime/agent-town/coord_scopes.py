"""Refresh the current Agent's installed App scope independently of its read feed."""
import http.client
import json
from pathlib import Path
import re

import owner_edits as edits
import scan_runtime as scan

WORKFLOW = ".github/workflows/owner-dispatch.yml"
QUERY = """query($o:String!,$r:String!){repository(owner:$o,name:$r){
 nameWithOwner databaseId isArchived isDisabled
 object(expression:"HEAD:.github/workflows/owner-dispatch.yml"){... on Blob{oid}}
}}"""


def installed():
    conn = http.client.HTTPConnection('127.0.0.1', 8768, timeout=240)
    try:
        conn.request('POST', '/writer-scopes', json.dumps(dict(repository='')),
                     {'X-Centurion': 'github'})
        reply = conn.getresponse()
        edits._require(reply.status == 200)
        return json.load(reply, object_pairs_hook=edits._unique)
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
    if dest.is_file() and json.loads(dest.read_bytes()) == payload:
        return
    scan.save(dest, payload)
    print('owner-access-request', agent, dest.stem, payload['reason'], flush=True)


def selected(home, agent, lookup):
    """Use the coordinator's choices, and verify each through the read installation."""
    path = home / '.portfolio-selected.json'
    if not path.is_file():
        return
    for slug in json.loads(path.read_bytes()):
        try:
            edits._require(scan.SLUG.fullmatch(slug) and slug.split('/')[1] not in ('.','..'))
            if edits.scope_for(slug):
                continue
            o, r = slug.split('/')
            repo = lookup(slug, QUERY, o=o, r=r)
            request(home, agent, slug, repo, 'installation')
        except Exception as exc:
            print('owner-access-unavailable', agent, type(exc).__name__, flush=True)


def trusted(api, home):
    """Check the worker's current installation against the reviewed dispatch templates."""
    from owner_wake import workflow_pin
    rid = int(api.scope.split('/id-')[1])
    slug = api.root.removeprefix('/repos/')
    edits._require(edits.repository_for(api.scope).lower() == slug.lower())
    try:
        row = api('GET', api.root + '/contents/' + WORKFLOW + '?ref=main', None)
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
