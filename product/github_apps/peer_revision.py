"""Only a recorded rejection authorizes a single corrective pass."""
import json
import secrets
import time

from . import multi_queue as queue
from . import owner_queue as q


def rejected(state, result):
    import owner_peer as peer
    if ('failover' in state or state.get('round', 1) != 1 or not state.get('multi') or
            state['state'] != 'unconfirmed' or not state.get('consumed') or
            state['expires'] + 86400 < time.time() or not result.get('verdict')):
        return False
    verdict = result['verdict']
    return (peer.digest(result) == state['consumed']
            and verdict['reviewer'] in q.AGENTS and verdict['reviewer'] != state['agent']
            and verdict['digest'] == peer.digest(result['solution'])
            and verdict['review']['approved'] is False
            and bool(verdict['review']['notes'].strip()))


def revise(api):
    import owner_peer as peer
    slot = queue.slot(api)
    if not slot:
        return None
    old = q.status(api, slot['issue'])
    if (not old or 'failover' in old or old['fence'] != slot['fence'] or not old.get('consumed')
            or old.get('round', 1) != 1 or old['state'] != 'unconfirmed'):
        return None
    route = '/issues/%d/comments' % old['issue']
    order, solution, verdict = peer.read(q.pages(api, route), old)
    if not rejected(old, dict(order=order, solution=solution, verdict=verdict)):
        return None
    fresh = queue.review(api, old['issue'], True)
    if not fresh or any(old[k] != v for k,v in fresh[0].items() if k != 'revision'):
        return None
    base = fresh[0]['revision']
    if base != old['revision']:
        comparison = api('GET', q.ROOT + '/compare/' + old['revision'] + '...' + base, None)
        files = comparison.get('files', [])
        if (comparison['status'] != 'ahead' or not 0 < len(files) < 300 or
                any(f['filename'] not in ('.github/workflows/owner-dispatch.yml',
                    '.github/owner/benchmark.py') or f.get('previous_filename') for f in files)):
            return None
    feedback = dict(solution=solution, notes=verdict['review']['notes'])
    saved = dict(fresh[0], agent=old['agent'], state='unconfirmed', round=2,
                 previous=old['oid'], fence=secrets.token_hex(16),
                 expires=int(time.time()) + q.LEASE_SECONDS, feedback_sha256=peer.digest(feedback))
    if 'history_sha256' in old:
        saved['history_sha256'] = old['history_sha256']
    updated = dict(order, revision=base, fence=saved['fence'], feedback=feedback)
    body = queue.ORDER + json.dumps(updated, ensure_ascii=False, separators=(',', ':'))
    q.require(len(body.encode()) <= 65000)
    if not queue.acquire(api, slot, saved):
        return None
    state = q.advance(api, old, saved)
    q.require(state and queue.valid(api, state))
    receipt = api('POST',q.ROOT + route,dict(body=body))
    q.require(receipt['user']['login'] == 'github-actions[bot]' and receipt['body'] == body)
    return state
