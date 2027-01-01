"""Read the existing census and owner conversation. No GitHub write credential."""
from collections import Counter
import json
from pathlib import Path
import threading
import time

import coord_tree
import owner_multi as model
from owner_edits import SENSITIVE, _require
import scan_runtime as scan

FEED = Path('/portfolio/state/current.json')
GUIDANCE = """query{repository(owner:"re8ch",name:"product-portfolio"){
 discussion(number:110){comments(last:50){nodes{author{login}url body}}}}}"""
# Page size is a GitHub transport detail. Never stop at the most recent page.
CONNECTIONS = {
    "issues": ("states:OPEN,", ""),
    "pullRequests": ("states:OPEN,", "isDraft"),
    "discussions": ("", ""),
}
SAMPLE = """query($o:String!,$r:String!,$cursor:String){repository(owner:$o,name:$r){
 nameWithOwner isArchived
 CHANNEL(first:100,after:$cursor,FILTER orderBy:{field:UPDATED_AT,direction:DESC}){
 nodes{number title url EXTRA} pageInfo{hasNextPage endCursor}}
}}"""


def query(slug, document, **variables):
    result = scan.call(slug, 'gh', 'api', 'graphql', '--input', '-',
                       payload=dict(query=document, variables=variables))
    _require(not result.get('errors'))
    return result['data']['repository']


def guidance():
    result = query('re8ch/product-portfolio', GUIDANCE)
    return [dict(url=c['url'], author=(c.get('author') or {}).get('login'), text=c['body']) for c in result['discussion']['comments']['nodes']
            if c.get('body') and not SENSITIVE.search(c['body'])]


def sample(slug, changed=None):
    org, name = slug.split('/')
    items = {}
    for channel, (filters, extra) in CONNECTIONS.items():
        wanted = None if changed is None else {k for k in changed if k.startswith(channel + '/')}
        document = SAMPLE.replace('CHANNEL', channel).replace('FILTER', filters).replace('EXTRA', extra)
        cursor, seen = None, set()
        while wanted is None or wanted:
            repo = query(slug, document, o=org, r=name, cursor=cursor)
            _require(repo['nameWithOwner'].lower() == slug.lower() and not repo['isArchived'])
            page = repo[channel]
            for item in page['nodes']:
                key = channel + '/' + str(item['number'])
                if wanted is not None:
                    if key not in wanted:
                        continue
                    wanted.remove(key)
                if (item['url'].lower().startswith('https://github.com/' + slug.lower() + '/')
                        and not SENSITIVE.search(item['title'])):
                    items[key] = item
            info = page['pageInfo']
            if not info['hasNextPage']:
                break
            cursor = info['endCursor']
            _require(cursor and cursor not in seen)
            seen.add(cursor)
    return list(items.values())


def infer(lock, deadline, record, dest, stage, prompt, schema, data):
    with lock:
        deadline()
        # A crash after reserving a turn is ambiguous. Never rebill it on restart.
        record['stage'] = stage
        scan.save(dest, record)
        answer = model._request(prompt, schema, data)
        record['tokens'] += answer['tokens']
        model.record(dest.parent, 'plan', answer['tokens'])
        return answer


def assess(snapshot, notes, home, lock, deadline):
    # Exclude poll timestamps, ordering and transient lookup failures from the decision key.
    rows = {key: item['records'] for key, item in snapshot['repos'].items()
            if item.get('status') == 'ok' and not item.get('archived')}
    key = scan.fingerprint([rows, notes])
    dest = home / ('portfolio-' + key + '.json')
    if dest.exists() or not rows:
        return
    baseline = home / '.portfolio-baseline.json'
    try:
        prior = json.loads(baseline.read_bytes())
    except (FileNotFoundError, ValueError):
        prior = {}
    guidance_key = scan.fingerprint(notes)
    previous = prior.get('repos', {}) if prior.get('guidance') == guidance_key else {}
    versions = {k: {n: v['digest'] for n, v in records.items()} for k, records in rows.items()}
    board, changed = {}, {}
    for slug, readable in scan.inventory():
        records = rows.get(scan.fingerprint(slug.lower()))
        if readable and records is not None:
            rid = scan.fingerprint(slug.lower())
            before = previous.get(rid)
            if before == versions[rid]:
                continue
            delta = scan.delta(before or {}, versions[rid])
            changed[slug] = set(delta['added'] + delta['changed'])
            board[slug] = dict(open=dict(Counter(k.split('/')[0] for k in records)),
                               updates=len(changed[slug]), removed=len(delta['no_longer_open']),
                               signals=dict(Counter(tag for k in changed[slug] for tag in records[k].get('tags', []))))
    if not board:
        return
    record = dict(tokens=0, observed=snapshot['observed_at'], repositories=len(board),
                  organizations=len({s.split('/')[0] for s in board}),
                  guidance=[c['url'] for c in notes], sampled={}, unavailable=[])
    tree = coord_tree.progress(home)
    plan = infer(lock, deadline, record, dest, 'choose',
                 'Consider these portfolio changes and the conversation. No fixed priority or quota. Woomou is the owner. Independently choose which '
                 'repositories to inspect or return an empty list if there is nothing worth doing. '
                 'Use only exact catalog names.' + (coord_tree.NOTE if tree else ''),
                 model._record(repositories=dict(type='array', items=dict(type='string'))),
                 dict(messages=notes, catalog=board, **tree))
    selected = list(dict.fromkeys(plan['repositories']))
    _require(set(selected) <= board.keys())
    scan.save(home / '.portfolio-selected.json', selected)
    record.update(selected=selected, stage='reading')
    scan.save(dest, record)
    evidence = {}
    for slug in selected:
        try:
            evidence[slug] = sample(slug, changed[slug])
            record['sampled'][slug] = len(evidence[slug])
        except Exception:
            record['unavailable'].append(slug)
    if any(evidence.values()):
        answer = infer(lock, deadline, record, dest, 'evaluate',
                       'Based on this title sample, decide what to pursue or defer. Consider existing '
                       'work before proposing anything new. Give a short Chinese recommendation. '
                       'Cite only supplied URLs and do not claim implementation.',
                       model._record(summary=dict(type='string'), sources=dict(type='array', items=dict(type='string'))),
                       dict(messages=notes, evidence=evidence))
        model._text(answer['summary'], model.REPLY_BYTES)
        links = {r['url'] for items in evidence.values() for r in items}
        record.update(summary=answer['summary'], sources=[u for u in answer['sources'] if u in links])
    record['stage'] = 'partial' if record['unavailable'] else 'done'
    scan.save(dest, record)
    # Keep a baseline across partial census failures. Never treat a failed read as a closure.
    if not record['unavailable']:
        scan.save(baseline, dict(guidance=guidance_key, repos={**previous, **versions}))
    print('portfolio-decision', key, record['stage'], len(board), len(selected), record['tokens'], flush=True)


def watch(lock, deadline):
    import os
    import coord_follow
    while True:
        try:
            if FEED.is_file():
                snapshot = json.loads(FEED.read_bytes())
                home = Path('/owner')
                try:
                    assess(snapshot, guidance(), home, lock, deadline)
                except Exception as exc:
                    print("portfolio-assessment", type(exc).__name__, flush=True)
                agent = os.environ['AGENT_TOWN_AGENT_REF'].removeprefix('centurion-')
                coord_follow.follow(home, agent, query, lock, deadline)
        except Exception as exc:
            print('portfolio-observation', type(exc).__name__, flush=True)
        time.sleep(300)


def start(lock, deadline):
    if FEED.parent.parent.is_dir():
        threading.Thread(target=watch, args=(lock, deadline), daemon=True, name='portfolio').start()
