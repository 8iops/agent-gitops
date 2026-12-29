"""Read the existing census and owner conversation. No GitHub write credential."""
from collections import Counter
import json
from pathlib import Path
import threading
import time

import owner_multi as model
from owner_edits import SENSITIVE, _require
import scan_runtime as scan

FEED = Path('/portfolio/state/current.json')
GUIDANCE = """query{repository(owner:"re8ch",name:"product-portfolio"){
 discussion(number:110){comments(last:50){nodes{author{login}url body}}}}}"""
SAMPLE = """query($o:String!,$r:String!){repository(owner:$o,name:$r){
 nameWithOwner isArchived
 issues(first:20,states:OPEN,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url}}
 pullRequests(first:20,states:OPEN,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url isDraft}}
 discussions(first:10,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{title url}}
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


def sample(slug):
    org, name = slug.split('/')
    repo = query(slug, SAMPLE, o=org, r=name)
    _require(repo['nameWithOwner'].lower() == slug.lower())
    return [item for k in scan.CHANNELS for item in (repo.get(k) or {}).get('nodes', [])
            if item['url'].lower().startswith('https://github.com/' + slug.lower() + '/')
            and not SENSITIVE.search(item['title'])]


def infer(lock, deadline, record, dest, stage, prompt, schema, data):
    with lock:
        deadline()
        # A crash after reserving a turn is ambiguous. Never rebill it on restart.
        record['stage'] = stage
        scan.save(dest, record)
        answer = model._request(prompt, schema, data)
        record['tokens'] += answer['tokens']
        return answer


def assess(snapshot, notes, home, lock, deadline):
    # Exclude poll timestamps, ordering and transient lookup failures from the decision key.
    rows = {key: item['records'] for key, item in snapshot['repos'].items()
            if item.get('status') == 'ok' and not item.get('archived')}
    key = scan.fingerprint([rows, notes])
    dest = home / ('portfolio-' + key + '.json')
    if dest.exists() or not rows:
        return
    board = {}
    for slug, readable in scan.inventory():
        records = rows.get(scan.fingerprint(slug.lower()))
        if readable and records is not None:
            board[slug] = dict(Counter(k.split('/')[0] for k in records))
    if not board:
        return
    record = dict(tokens=0, observed=snapshot['observed_at'], repositories=len(board),
                  organizations=len({s.split('/')[0] for s in board}),
                  guidance=[c['url'] for c in notes], sampled={}, unavailable=[])
    plan = infer(lock, deadline, record, dest, 'choose',
                 'Consider the whole portfolio and conversation. Woomou is the owner. Independently choose which '
                 'repositories to inspect or return an empty list if there is nothing worth doing. '
                 'Use only exact catalog names.',
                 model._record(repositories=dict(type='array', items=dict(type='string'))),
                 dict(messages=notes, catalog=board))
    selected = list(dict.fromkeys(plan['repositories']))
    _require(set(selected) <= board.keys())
    record.update(selected=selected, stage='reading')
    scan.save(dest, record)
    evidence = {}
    for slug in selected:
        try:
            evidence[slug] = sample(slug)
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
    print('portfolio-decision', key, record['stage'], len(board), len(selected), record['tokens'], flush=True)


def watch(lock, deadline):
    while True:
        try:
            if FEED.is_file():
                snapshot = json.loads(FEED.read_bytes())
                assess(snapshot, guidance(), Path('/owner'), lock, deadline)
        except Exception as exc:
            print('portfolio-observation', type(exc).__name__, flush=True)
        time.sleep(300)


def start(lock, deadline):
    if FEED.parent.parent.is_dir():
        threading.Thread(target=watch, args=(lock, deadline), daemon=True, name='portfolio').start()
