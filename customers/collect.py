#!/usr/bin/env python3
"""Read an opted-in exact record and Deployment using private transport custody."""
import json, os, re, ssl, sys, urllib.request
from urllib.parse import urlsplit, quote
from pathlib import Path
from runtime_report import summarize
import datetime as dt
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def collect(binding,customer,endpoint,ca,token):
    required={'installationId','clusterUID','namespaceUID','recordUID','recordName','namespace','deploymentName'}
    if set(binding)!=required or any(not isinstance(v,str) or not v or len(v)>253 for v in binding.values()):raise ValueError('invalid exact report binding')
    for key in ('recordName','namespace','deploymentName'):
        if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,251}[a-z0-9]|[a-z0-9]',binding[key]):raise ValueError('invalid resource name')
    u=urlsplit(endpoint)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):raise ValueError('HTTPS API origin required')
    if not token or any(c in token for c in '\r\n\x00'):raise ValueError('report identity absent')
    context=ssl.create_default_context(cafile=ca)
    opener=urllib.request.build_opener(NoRedirect,urllib.request.HTTPSHandler(context=context))
    def get(path):
        req=urllib.request.Request(endpoint.rstrip('/')+path,headers={'Authorization':'Bearer '+token})
        with opener.open(req,timeout=20) as r:
            raw=r.read(2*1024*1024+1)
            if len(raw)>2*1024*1024:raise ValueError('report response too large')
            return json.loads(raw)
    q=lambda v:quote(v,safe='')
    ns=q(binding['namespace'])
    record=get('/api/v1/namespaces/'+ns+'/configmaps/'+q(binding['recordName']))
    # Validate pinned record identity before any second resource read.
    summarize(record,None,binding,customer,dt.datetime.now(dt.timezone.utc))
    state=json.loads(record.get('data',{}).get('installation.json','{}'))
    # No collection/list operation and no runtime request during unknown/new/revoked state.
    deployment=None
    if state.get('phase') in ('Applied','Applying') and state.get('uids',{}).get('Deployment/'+binding['deploymentName']):
        deployment=get('/apis/apps/v1/namespaces/'+ns+'/deployments/'+q(binding['deploymentName']))
        # Cross-resource reads are not a Kubernetes transaction. Reject a record
        # changed during readiness observation rather than combining revisions.
        after=get('/api/v1/namespaces/'+ns+'/configmaps/'+q(binding['recordName']))
        before_meta=record.get('metadata',{})
        after_meta=after.get('metadata',{})
        if not before_meta.get('resourceVersion') or any(before_meta.get(k)!=after_meta.get(k) for k in ('uid','resourceVersion')):raise ValueError('record changed during observation')
    return summarize(record,deployment,binding,customer,dt.datetime.now(dt.timezone.utc))
if __name__=='__main__':
    try:
        report=collect(json.loads(Path(os.environ['CUSTOMER_REPORT_BINDING_FILE']).read_text()),os.environ['CUSTOMER_ID'],os.environ['CUSTOMER_KUBE_API_SERVER'],os.environ['CUSTOMER_API_CA_FILE'],os.environ['CUSTOMER_REPORT_TOKEN'])
        Path(sys.argv[1]).write_text(json.dumps(report,sort_keys=True)+'\n')
    except Exception:
        raise SystemExit('customer observation failed; no report published') from None
