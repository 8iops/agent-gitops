"""A signed defer is a request for a second look. Reply on the original issue."""
import json
import re

from product.github_apps import owner_identity as identity
from owner_edits import _require, SENSITIVE
import owner_multi as model
import owner_peer as peer
import coord_portfolio as portfolio
import coord_message
import scan_runtime as scan

REPLY = '8i-evidence-reply-v1\n'
# Include merged work and discussions. Source/target visibility is checked before
# another repository's evidence can enter the model that writes a public comment.
QUERY = """query($o:String!,$r:String!){repository(owner:$o,name:$r){
 nameWithOwner visibility
 issues(first:20,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url state bodyText}}
 pullRequests(first:20,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url state bodyText}}
 discussions(first:10,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url bodyText}}
}}"""


def collect(slug, target):
    org, repo = slug.split('/')
    data = portfolio.query(slug, QUERY, o=org, r=repo)
    _require(data['nameWithOwner'].lower() == slug.lower())
    if slug.lower() != target.lower() and data['visibility'] != 'PUBLIC':
        return []
    results = []
    for channel in scan.CHANNELS:
        for node in (data.get(channel) or {}).get('nodes', []):
            row = dict(node)
            row['bodyText'] = (node.get('bodyText') or '')[:1200]
            if (re.fullmatch('https://github.com/' + re.escape(slug) +
                             '/(?:issues|pull|discussions)/[0-9]+', row['url'], re.I)
                    and not SENSITIVE.search(json.dumps(row, ensure_ascii=False))):
                results.append(row)
    return results


def respond(api, agent, lock, deadline, home, item, rows, state):
    if (state.get('decision') != 'deferred' or state.get('agent') not in identity.WORKERS
            or identity.evidence_peer(state['agent'], state) != agent or item['number'] != state['issue']
            or state['url'] != item['html_url'] or item.get('locked') or item.get('assignees')
            or item.get('state') != 'open' or 'pull_request' in item):
        return
    # A new fence, another nomination or another automated defer is not new evidence.
    task = dict(title=item['title'], body=item.get('body') or '',
                comments=[r['body'] for r in rows if (r.get('user') or {}).get('type') == 'User'
                          and r.get('body') and not SENSITIVE.search(r['body'])])
    key = peer.digest([state['url'], task])
    marker = home / ('.evidence-' + key)
    if marker.exists() or SENSITIVE.search(json.dumps(task, ensure_ascii=False)):
        return
    for row in rows:
        body = coord_message.decode(row.get('body') or '')
        if (identity.worker(row.get('user'), agent) and body.startswith(REPLY)
                and row.get('created_at') and row['created_at'] == row.get('updated_at')):
            try:
                if json.loads(body[len(REPLY):]).get('context') == key:
                    return
            except (ValueError, AttributeError):
                continue
    order, solution, _ = peer.read(rows, state)
    if not order or not model.deferred(solution) or peer.digest(solution) != state['consumed']:
        return
    if identity.evidence_peer(state['agent'], solution) != agent:
        return
    if not lock.acquire(blocking=False):
        return
    try:
        deadline()
        target = api.root.removeprefix('/repos/')
        catalog = {slug.lower(): slug for slug, readable in scan.inventory() if readable}
        _require(target.lower() in catalog)
        with marker.open('x') as reservation:
            reservation.write('{}')
        task['defer'] = solution['plan']
        plan = model._request(
            'Choose additional repositories that might resolve the missing evidence. '
            'The original repository is already included. You can choose none.',
            model._record(repositories=dict(type='array', items=dict(type='string'))),
            dict(task=task, original=target, catalog=list(catalog.values())))
        receipt = dict(tokens=plan['tokens'], stage='reading', sampled={}, unavailable=[])
        scan.save(marker, receipt)
        sources = {}
        for name in dict.fromkeys([target.lower(), *(s.lower() for s in plan['repositories'])]):
            if name not in catalog:
                continue
            deadline()
            try:
                nodes = collect(catalog[name], target)
            except Exception:
                receipt['unavailable'].append(name)
                continue
            receipt['sampled'][name] = len(nodes)
            for node in nodes:
                if node['url'].lower() != state['url'].lower():
                    sources[node['url']] = node
        if not sources:
            receipt['stage'] = 'no_sources'
            scan.save(marker, receipt)
            return
        deadline()
        answer = model._request(
            'Find concrete new evidence to help the original worker resolve its defer. '
            'Give a concise factual public reply in plain Chinese, without internal IDs or token counts. '
            'Cite exact supplied URLs in the sources array only. Do not include links or '
            'mentions in the text. Do not claim you ran tests. If nothing material was '
            'learned, return empty sources and text.',
            model._record(text=dict(type='string'), sources=dict(type='array', items=dict(type='string'))),
            dict(task=task, records=list(sources.values())))
        links = list(dict.fromkeys(answer['sources']))
        receipt.update(tokens=receipt['tokens'] + answer['tokens'], stage='no_new_evidence')
        scan.save(marker, receipt)
        if not links or not answer['text'].strip():
            return
        _require(all(link in sources for link in links))
        _require(not re.search(r'@|://|\] *\(', answer['text']))
        evidence = answer['text'] + ' ' + ' '.join(links)
        model._text(evidence, 65000)
        payload = dict(issue=state['issue'], fence=state['fence'], evidence=evidence, context=key)
        body = coord_message.encode(REPLY, payload)
        _require(len(body.encode()) <= 65000)
        deadline()
        route = api.root + '/issues/' + str(state['issue'])
        current = api('GET', route, None)
        if current['state'] != 'open' or current.get('locked') or current['updated_at'] != item['updated_at']:
            receipt.update(stage='superseded')
            scan.save(marker, receipt)
            return
        reply = api('POST', route + '/comments', dict(body=body))
        _require(identity.worker(reply['user'], agent) and reply['body'] == body)
        receipt.update(stage='sent', url=reply['html_url'])
        scan.save(marker, receipt)
        print('owner-evidence', agent, state['issue'], receipt['tokens'], flush=True)
    finally:
        lock.release()
