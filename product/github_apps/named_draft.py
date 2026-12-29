"""Validate the signed handoff in the worker broker. Never download or execute product code."""
import json, re, hashlib, time
from urllib.error import HTTPError

FLOW='.github/workflows/owner-dispatch.yml'
from .owner_identity import WORKERS, AGENT_BOTS
ACTORS={a+'-of-8i':AGENT_BOTS[a] for a in WORKERS}
MARK=r'8i-receipt-v1 ([1-9][0-9]{0,9}) ([a-f0-9]{40}) ([a-f0-9]{64}) ([a-f0-9]{32})'
def need(ok,reason):
    if not ok: raise ValueError(reason)

def public_summary(plan):
    """Reuse the reviewed public explanation, never arbitrary Markdown or closing directives."""
    for step in plan:
        text = ' '.join(step.split())
        if text and not re.search(r'[@#<>]|://|\]\s*\(|\b(?:worker|base|patch sha256|receipt)\s*:|\b[a-f0-9]{40,64}\b', text, re.I):
            return text
    return ''


def description(issue, paths, summary='', reference='Refs'):
    """Render only what changed in the signed commit, plus the intended issue link."""
    need(public_summary([summary]) == summary, 'invalid summary')
    files = sorted(paths)
    need(files and all(re.fullmatch(r'[A-Za-z0-9_./-]+', path) for path in files), 'invalid PR paths')
    changes, tests = [], []
    for path in files:
        group = tests if path.startswith(('tests/', 'test/')) or path.endswith('_test.go') else changes
        group.append(f'`{path}`')
    parts = [summary]
    if changes:
        parts.append('Updated ' + ', '.join(changes) + '.')
    if tests:
        parts.append('Regression coverage in ' + ', '.join(tests) + '.')
    parts.append(f'{reference} #{issue}')
    return '\n\n'.join(filter(None, parts))


def binding(state):
    """Keep run/attempt and reviewed prose bound to the existing claim, outside the PR."""
    fields = [state[k] for k in ('issue', 'agent', 'revision', 'run', 'fence', 'consumed', 'handoff', 'summary')]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def pages(call,path,key=None):
    """Use only fixed paths. Never forward authorization to Link URLs."""
    sep='&' if '?' in path else '?'
    seen=set()
    total=None
    page=1
    while True:
        value=call(path+sep+'per_page=100&page='+str(page))
        if key:
            total=value['total_count'] if total is None else total
            need(total==value['total_count'],'pagination changed')
            value=value[key]
        need(type(value) is list and len(value)<=100,'page')
        for obj in value:
            if 'id' in obj and obj['id'] is not None:
                need(obj['id'] not in seen,'pagination overlap')
                seen.add(obj['id'])
            yield obj
        if len(value)<100:
            if key:need((page-1)*100+len(value)==total,'truncated page')
            return
        page+=1

def fresh_receipt(get,claim,state,prefix):
    """Accept one revalidation of the unchanged original claim, never a chain."""
    consumed=state.get('consumed_at')
    now=time.time()
    if type(consumed) is not int or now<consumed:
        return False
    if 'reconfirmed_at' not in state:
        return now-consumed<1800
    stamp=state['reconfirmed_at']
    if (type(stamp) is not int or not 1800<=stamp-consumed<5400
            or not 0<=now-stamp<1800 or len(claim['parents'])!=1):
        return False
    oid=claim['parents'][0]['sha']
    need(re.fullmatch('[a-f0-9]{40}',oid),'claim parent')
    old=get('/git/commits/'+oid)
    need(old['sha']==oid and old['tree']['sha']==claim['tree']['sha']
         and old['message'].startswith(prefix) and len(old['message'])<2000,'claim ancestry')
    before=json.loads(old['message'][len(prefix):])
    after=dict(state)
    del after['reconfirmed_at']
    previous=before.pop('transition')
    current=after.pop('transition')
    return (before==after and previous!=current and
            all(re.fullmatch('[a-f0-9]{32}',x) for x in (previous,current)))


def process(target,number,delivery,collab):
    repo,rid,pin=target['repo'],target['id'],target['pin']
    need(type(number) is int and 0<number<2**31 and re.fullmatch('[a-f0-9]{40}',pin),'unapproved source')
    issue=str(number)
    root='/repos/re8ch/'+repo
    def get(s):return delivery(root+s)
    ref='/git/ref/heads/8i-claims/issue-'+issue
    try:
        oid=get(ref)['object']['sha']
    except HTTPError as err:
        if err.code==404:return 'no claim'
        raise
    need(re.fullmatch('[a-f0-9]{40}',oid),'claim ref')
    claim=get('/git/commits/'+oid)
    prefix='8i owner queue v1\n'
    need(claim['sha']==oid and claim['message'].startswith(prefix) and len(claim['message'])<2000,'queue format')
    state=json.loads(claim['message'][len(prefix):])
    if state.get('multi') is not True or state.get('state')!='unconfirmed' or 'handoff' not in state:
        return 'not eligible'
    runid=state['run']
    handoff=state['handoff']
    need(state['issue']==number and re.fullmatch('[1-9][0-9]{0,19}',runid)
         and type(handoff) is dict and set(handoff)=={'head','digest','attempt'}
         and type(handoff['attempt']) is str and re.fullmatch('[1-9][0-9]{0,8}',handoff['attempt']),'handoff')
    run='/actions/runs/'+runid
    r=get(run)
    need(str(r['run_attempt'])==handoff['attempt'],'run attempt')
    if r['status']!='completed':return 'pending'
    need(r['repository']['id']==r['head_repository']['id']==rid and r['id']==int(runid)
         and r['path']==FLOW and r['head_branch']=='main' and r['status']=='completed'
         and r['conclusion']=='success' and r['event'] in ('schedule','issues','issue_comment','push','workflow_dispatch'),'run')
    base=r['head_sha']
    need(re.fullmatch('[a-f0-9]{40}',base) and get('/contents/'+FLOW+'?ref='+base)['sha']==pin,'workflow drift')
    jobs=pages(get,run+'/attempts/'+handoff['attempt']+'/jobs','jobs')
    matches=[]
    for j in jobs:
        if j['name'].startswith('8i-receipt-v1 '):
            need(j['run_id']==r['id'] and j['run_attempt']==r['run_attempt']
                 and j['conclusion']=='success','receipt attempt')
            matches.append(re.fullmatch(MARK,j['name']))
    need(len(matches)==1 and matches[0],'missing or ambiguous receipt')
    received,head,digest,fence=matches[0].groups()
    need(received==issue and head==handoff['head'] and digest==handoff['digest']
         and fence==state['fence'] and state['revision']==base,'receipt mismatch')
    branch='8i/repair-'+issue
    commit=get('/commits/'+head)
    msg=commit['commit']['message'].strip()
    title=msg.splitlines()[0]
    worker=re.fullmatch(r'8i ([a-z]+) repair for #'+issue,title)
    need(worker and worker[1]+'-of-8i'==target['slug'] and msg==title+'\n\nReviewed patch SHA256 '+digest and commit['sha']==head
         and commit['author']['id']==41898282 and commit['author']['login']=='github-actions[bot]'
         and commit['commit']['verification']['verified'] is True
         and [x['sha'] for x in commit['parents']]==[base],'signed commit')
    need(state.get('binding') and state['binding'] == binding(state), 'claim drift')
    body=description(issue, (f['filename'] for f in commit['files']), state['summary'])
    def validate(pr):
        need(pr['state']=='open' and type(pr.get('draft')) is bool and pr['user']['login']==target['slug']+'[bot]' and pr['user']['id']==ACTORS[target['slug']]
             and pr['head']['repo']['id']==pr['base']['repo']['id']==rid
             and pr['head']['sha']==head and pr['head']['ref']==branch
             and pr['base']['sha']==base and pr['base']['ref']=='main'
             and pr['body']==body and pr['title']==title,'PR drift')
        return pr['number']
    def existing():
        prs=list(pages(get,'/pulls?state=all&head=re8ch:'+branch))
        need(len(prs)<=1,'multiple PRs')
        return validate(prs[0]) if prs else None
    found=existing()
    if found:return found
    opened=pages(get,'/pulls?state=open')
    need(not any(re.search(r'#'+issue+r'\b',p['title']+' '+(p['body'] or '')) for p in opened),'conflicting or incomplete PR inventory')
    item=collab(root+'/issues/'+issue)
    need(item['state']=='open' and 'pull_request' not in item and item['number']==int(issue),'issue')
    user=item['user']
    need(user['type']=='User' and re.fullmatch('[A-Za-z0-9-]+',user['login']),'issue author')
    role=get('/collaborators/'+user['login']+'/permission')
    need(role['role_name'] in ('admin','maintain') and role['user']['id']==user['id'],'issue permission')
    events=pages(collab,root+'/issues/'+issue+'/timeline')
    for event in events:
        need(event['event'] not in ('closed','merged','connected','reopened','transferred'),'issue history')
        if event['event']=='cross-referenced':
            other=(event.get('source') or {}).get('issue') or {}
            need(other and 'pull_request' not in other,'related pull request')
    labels={x['name'].lower() for x in item['labels']}
    need('agent:working' in labels and not item['locked'] and not item['assignees']
         and not labels.intersection({'8i:ready','8i:product','agent:blocked','do not automate'}),'claim labels')
    task=hashlib.sha256((item['title']+'\n\n'+(item['body'] or '')).encode()).hexdigest()
    expected=dict(issue=int(issue),fence=fence,agent=worker[1],revision=base,multi=True,
                  approval=str(item['id']),url='https://github.com/re8ch/'+repo+'/issues/'+issue,
                  task_sha256=task,run=str(runid),state='unconfirmed')
    need(all(state.get(k)==v for k,v in expected.items()) and
         re.fullmatch('[a-f0-9]{64}',state.get('consumed','')) and
         fresh_receipt(get,claim,state,prefix),'stale claim')
    need(get(ref)['object']['sha']==oid and
         collab(root+'/issues/'+issue)['updated_at']==item['updated_at'],'claim changed')
    live=get(run)
    need(live['run_attempt']==r['run_attempt'] and live['conclusion']=='success' and live['status']=='completed','run drift')
    need(get('/git/ref/heads/main')['object']['sha']==base and get('/git/ref/heads/'+branch)['object']['sha']==head,'stale')
    try:
        made=delivery(root+'/pulls',dict(head=branch,base='main',title=title,body=body,draft=True))
    except HTTPError as exc:
        if exc.code!=422:raise
        found=existing()
        if not found:raise
        return found
    need(made.get('draft') is True,'creation did not return draft')
    return validate(get('/pulls/'+str(int(made['number']))))


def publish(slug, api, repository, target, issue):
    from owner_wake import PINS
    need(slug in ACTORS and re.fullmatch(r're8ch/id-[0-9]+', target)
         and re.fullmatch(r're8ch/[a-zA-Z0-9_.-]+', repository), 'worker scope')
    rid = int(target.split('-')[-1])
    need(rid in PINS and type(issue) is int and 0 < issue < 2**31, 'target')
    root = '/repos/' + repository
    def call(path, data=None):
        need(path.startswith(root + '/') and '..' not in path, 'product path')
        need(data is None or path == root + '/pulls', 'draft only')
        return api('GET' if data is None else 'POST', path, data)
    need(call(root + '/branches/main')['protected'] is True, 'branch')
    spec=dict(repo=repository.split('/')[1], id=rid, pin=PINS[rid], slug=slug)
    number=process(spec,issue,call,call)
    need(type(number) is int and number > 0, 'draft unconfirmed')
    return dict(number=number, actor=slug+'[bot]')
