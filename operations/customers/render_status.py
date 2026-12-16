#!/usr/bin/env python3
"""Publish strict coarse customer observations from trusted reporting artifacts."""
import datetime as dt
import io,json,os,re,sys,urllib.request,urllib.error,zipfile
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'customers'))
import runtime_report,customer_registry
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def registry():return customer_registry.load()

def trusted(run):
    return run.get('path')=='.github/workflows/customer-report.yml' and run.get('head_branch')=='main' and run.get('head_repository',{}).get('full_name')=='8iops/agent-gitops' and run.get('conclusion')=='success' and run.get('event') in ('schedule','workflow_dispatch')

def latest(customer,token):
    if not token:return None,None
    def get(path):
        req=urllib.request.Request('https://api.github.com/repos/8iops/agent-gitops/'+path,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
        with urllib.request.urlopen(req,timeout=20) as r:return json.load(r)
    artifacts=get('actions/artifacts?name=customer-report-'+customer+'&per_page=1')['artifacts']
    if not artifacts or artifacts[0].get('expired'):return None,None
    artifact=artifacts[0];run=get('actions/runs/'+str(artifact['workflow_run']['id']))
    if not trusted(run):raise ValueError('untrusted report provenance')
    report=runtime_report.validate(read_artifact(artifact, token, 'report.json'))
    if report['customer']!=customer:raise ValueError('customer report mismatch')
    return report,'https://github.com/8iops/agent-gitops/actions/runs/'+str(run['id'])

def read_artifact(artifact, token, filename):
    archive_url=artifact['archive_download_url']
    if not re.fullmatch(r'https://api\.github\.com/repos/8iops/agent-gitops/actions/artifacts/[0-9]+/zip',archive_url):raise ValueError('untrusted archive transport')
    req=urllib.request.Request(archive_url,headers={'Authorization':'Bearer '+token})
    try:
        urllib.request.build_opener(NoRedirect).open(req,timeout=20)
        raise ValueError('artifact redirect absent')
    except urllib.error.HTTPError as redirect:
        if redirect.code not in (301,302,307) or not redirect.headers.get('Location','').startswith('https://'):raise
        location=redirect.headers['Location']
    # Signed storage receives no GitHub Authorization header.
    with urllib.request.urlopen(location,timeout=20) as r:raw=r.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('report archive too large')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if archive.namelist()!=[filename] or archive.getinfo(filename).file_size>65536:raise ValueError('unexpected artifact files')
        return json.loads(archive.read(filename))

def runtime_receipts(token, now):
    """Newest exact apply receipt and newest accepted-artifact replay receipt."""
    if not token:
        return {}
    base = 'https://api.github.com/repos/8iops/agent-gitops/actions/'
    def get(path):
        request = urllib.request.Request(base + path, headers={'Authorization': 'Bearer ' + token})
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)

    found = {}
    runs = get('workflows/static-release.yml/runs?branch=main&event=workflow_dispatch&per_page=30')
    for run in runs['workflow_runs']:
        if (run['path'] != '.github/workflows/static-release.yml' or
                run['head_repository']['full_name'] != '8iops/agent-gitops' or
                run['head_branch'] != 'main' or run['event'] != 'workflow_dispatch' or
                run['status'] != 'completed'):
            continue
        rid = str(run['id'])
        artifacts = get('runs/' + rid + '/artifacts')['artifacts']
        matches = [a for a in artifacts if a['name'] == 'static-release-result-' + rid]
        if not matches:
            continue
        if len(matches) != 1 or matches[0]['expired'] or run['run_attempt'] != 1:
            break
        result = read_artifact(matches[0], token, 'static-release-result.json')
        if result['releaseId'] != 'agent-runtime-exact-eighti-runtime':
            continue
        jobs = {j['name']: j['conclusion'] for j in get('runs/' + rid + '/jobs')['jobs']}
        if jobs.get('execute') not in ('success', 'failure'):
            break
        status = runtime_status(result, run, jobs, now)
        found.setdefault('install', status)
        # execute requires compile-sign success except in reconcile mode.
        if jobs.get('compile-sign') == 'skipped':
            found['reconcile'] = status
            break
    return found


def runtime_status(result, run, jobs, now):
    digest = result.get('approvedDigest')
    if (result.get('outcome') != 'applied' or not re.fullmatch('sha256:[a-f0-9]{64}', digest or '')
            or digest != result.get('observedDigest')):
        return 'unverified', 'orange'
    age = now - dt.datetime.fromisoformat(result['finishedAt'].replace('Z', '+00:00'))
    if age < dt.timedelta() or age > dt.timedelta(hours=24):
        return 'stale', 'lightgrey'
    if run['conclusion'] != 'success' or jobs['execute'] != 'success':
        return 'run failed', 'red'
    if result.get('health', {}).get('status') != 'healthy':
        return 'readiness unknown', 'orange'
    return 'applied and healthy', 'brightgreen'


def write_runtime_badges(out, token, now):
    try:
        receipts = runtime_receipts(token, now)
    except Exception as exc:
        print('Runtime receipt lookup failed:', type(exc).__name__, file=sys.stderr)
        receipts = {}
    for key in ('install', 'reconcile'):
        value = badge('RE8CH 8i ' + key.title(), *receipts.get(key, ('unknown', 'lightgrey')))
        (out / ('re8ch-8i-' + key + '.json')).write_text(json.dumps(value, indent=2) + '\n')


def requested(customer):
    # The selector is the only component truth source. Never publish its private
    # external references, prior UIDs, namespace names or permission requests.
    path=customer['selectionRef']
    if path!='modules/8i/components/customers/'+customer['id']+'.json':raise ValueError('foreign selection declaration')
    import importlib.util
    spec=importlib.util.spec_from_file_location('product_component_selection',ROOT/'operations/modules/selection.py')
    selector=importlib.util.module_from_spec(spec);spec.loader.exec_module(selector)
    resolved=selector.resolve(json.loads((ROOT/path).read_text()))
    if resolved['customerId']!=customer['id'] or resolved['executionAllowed'] is not False:raise ValueError('selection authority mismatch')
    fields=('component','label','family','mode','status','installable')
    return {'components':[{k:row[k] for k in fields} for row in resolved['modules']], 'executionAllowed':False}

def project(customer,report,evidence,now):
    enabled=customer['reporting']['enabled'];state='off' if not enabled else 'not_reporting'
    if enabled and report is not None:
        runtime_report.validate(report)
        if report['customer']!=customer['id']:raise ValueError('foreign report')
        at=dt.datetime.strptime(report['observedHour'],'%Y-%m-%dT%H:00Z').replace(tzinfo=dt.timezone.utc)
        state='stale' if now-at>dt.timedelta(hours=customer['reporting']['staleAfterHours']+1) else 'reporting'
    return {'id':customer['id'],'name':customer['name'],'relationship':customer['relationship'],'requested':requested(customer),'reporting':state,'staleAfterHours':customer['reporting']['staleAfterHours'],'report':report if enabled else None,'evidenceURL':evidence if enabled else None}

# Shields endpoint badges. Each badge states one fact; none is inferred from another.
BADGE_CACHE_SECONDS=1800
NATIVE={'off':('reporting off','lightgrey'),'not_reporting':('not reporting','lightgrey'),'error':('observation error','orange'),
        'stale':('stale','lightgrey'),'no_receipt':('no native receipt','lightgrey'),'receipt_stale':('native receipt stale','lightgrey'),
        'applied':('native reconcile applied','brightgreen'),'revoked':('revoked','lightgrey')}
LEGACY={'delivered':('delivered','brightgreen'),'degraded':('delivered · gate failed','yellow'),'failing':('failing','red'),
        'stale':('stale','lightgrey'),'unknown':('unknown','lightgrey')}

def badge(label,message,color):
    return {'schemaVersion':1,'label':label,'message':message,'color':color,'cacheSeconds':BADGE_CACHE_SECONDS}

def hour_of(value):return dt.datetime.strptime(value,'%Y-%m-%dT%H:00Z').replace(tzinfo=dt.timezone.utc)

def native_state(row,now):
    """Last successful native apply. Observer freshness never refreshes the receipt hour."""
    if row['reporting']!='reporting':return row['reporting']
    receipt=row['report']['receipt']
    if receipt is None:return 'no_receipt'
    if receipt['outcome']=='revoked':return 'revoked'
    if now-hour_of(receipt['observedHour'])>dt.timedelta(hours=row['staleAfterHours']+1):return 'receipt_stale'
    return 'applied'

def usage_message(report):
    receipt=report['receipt'];parts=[]
    if receipt and receipt['runtimeArtifact']:
        source=receipt['runtimeArtifact']['sourceRevision'][:7]
        parts.append('v'+receipt['installer']['version']+'+'+source)
    parts.append(report['scope'])
    parts.append('workload '+report['workloadReadiness'].replace('_',' '))
    return ' · '.join(parts)

def usage_badge(row):
    name=row['name']+' usage'
    if row['reporting']!='reporting':return badge(name,*NATIVE[row['reporting']])
    return badge(name,usage_message(row['report']),'blue')

def classify_legacy(run,jobs,customer,now,stale_after_hours):
    """Latest completed main replay, reduced to this customer's delivery jobs."""
    if not run:return 'unknown'
    finished=dt.datetime.fromisoformat(run['updated_at'].replace('Z','+00:00'))
    if now-finished>dt.timedelta(hours=stale_after_hours):return 'stale'
    mine=[j for j in jobs if j.get('name','').startswith('reconcile (') and ', '+customer+',' in j['name']]
    if not mine:return 'unknown'
    bad={'failure','timed_out','cancelled','action_required','startup_failure'}
    if any(j.get('conclusion') in bad for j in mine):return 'failing'
    if all(j.get('conclusion')=='success' for j in mine):
        return 'delivered' if run.get('conclusion')=='success' else 'degraded'
    return 'unknown'

def latest_legacy(customer,token):
    if not token:return None,[]
    def get(path):
        req=urllib.request.Request('https://api.github.com/repos/8iops/agent-gitops/'+path,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json'})
        with urllib.request.urlopen(req,timeout=20) as r:return json.load(r)
    runs=get('actions/workflows/'+customer['legacyDelivery']['workflow']+'/runs?branch=main&status=completed&per_page=1')['workflow_runs']
    if not runs:return None,[]
    return runs[0],get('actions/runs/'+str(runs[0]['id'])+'/jobs?per_page=100')['jobs']

def write_badges(out,customer,row,token,now):
    state=native_state(row,now)
    (out/(row['id']+'-native.json')).write_text(json.dumps(badge(row['name'],*NATIVE[state]),indent=2)+'\n')
    (out/(row['id']+'-usage.json')).write_text(json.dumps(usage_badge(row),indent=2)+'\n')
    row['native']=state
    if 'legacyDelivery' in customer:
        try:
            run,jobs=latest_legacy(customer,token)
            legacy=classify_legacy(run,jobs,customer['id'],now,customer['legacyDelivery']['staleAfterHours'])
        except Exception:run,legacy=None,'unknown'
        (out/(row['id']+'-delivery.json')).write_text(json.dumps(badge(row['name']+' legacy delivery',*LEGACY[legacy]),indent=2)+'\n')
        row['legacyDelivery']={'state':legacy,'evidenceURL':run['html_url'] if run else None}

def render(out,token,now):
    customers=[]
    for c in registry()['customers']:
        report,evidence=None,None;failed=False
        if c['reporting']['enabled']:
            try:report,evidence=latest(c['id'],token)
            except Exception:failed=True
        row=project(c,report,evidence,now)
        if failed:row['reporting']='error'
        customers.append((c,row))
    out.mkdir(parents=True,exist_ok=True)
    write_runtime_badges(out, token, now)
    for c,row in customers:write_badges(out,c,row,token,now)
    customers=[row for _,row in customers]
    (out/'index.json').write_text(json.dumps({'schemaVersion':1,'customers':customers},indent=2)+'\n')
if __name__=='__main__':render(Path(sys.argv[1]),os.environ.get('GH_TOKEN'),dt.datetime.now(dt.timezone.utc))
