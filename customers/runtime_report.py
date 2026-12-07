#!/usr/bin/env python3
"""Exact customer installation observation; raw records never leave memory."""
import datetime as dt
import json
import re
from pathlib import Path
from jsonschema import Draft202012Validator
ROOT = Path(__file__).resolve().parent

def validate(value):
    Draft202012Validator(json.loads((ROOT/'report.schema.json').read_text())).validate(value)
    receipt=value['receipt']
    if receipt is not None:
        if receipt['runtimeArtifact'] is None and receipt['action']!='revoke':raise ValueError('applied artifact evidence absent')
        if receipt['installationProfile']!='core' and not (receipt['installationProfile']=='legacy' and receipt['action']=='revoke' and receipt['runtimeArtifact'] is None):raise ValueError('unsupported receipt profile')
        if receipt['outcome']!=('revoked' if receipt['action']=='revoke' else 'applied'):raise ValueError('receipt outcome mismatch')
        if value['phase']=='New' or (value['phase'] in ('Applied','Revoked') and receipt['outcome']!=('revoked' if value['phase']=='Revoked' else 'applied')):raise ValueError('receipt phase mismatch')
    now=dt.datetime.now(dt.timezone.utc)
    for hour in [value['observedHour']] + ([value['receipt']['observedHour']] if value['receipt'] else []):
        if dt.datetime.strptime(hour,'%Y-%m-%dT%H:00Z').replace(tzinfo=dt.timezone.utc)>now+dt.timedelta(hours=1):
            raise ValueError('future observation')
    return value

def hour(now):
    return now.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:00Z')

def summarize(record, deployment, binding, customer, now):
    for k in ('installationId','clusterUID','namespaceUID','recordUID','recordName','namespace','deploymentName'):
        if not isinstance(binding.get(k),str) or not binding[k]:raise ValueError('report binding incomplete')
    meta=record.get('metadata',{})
    if any(meta.get(k)!=binding[v] for k,v in [('uid','recordUID'),('name','recordName'),('namespace','namespace')]):raise ValueError('record identity changed')
    state=json.loads(record.get('data',{}).get('installation.json','{}'))
    if any(state.get(k)!=binding[k] for k in ('installationId','clusterUID','namespaceUID')):raise ValueError('foreign installation')
    phase=state.get('phase','New')
    if phase not in ('New','Applied','Applying','Pending','OutcomeUnknown','Revoked'):raise ValueError('unknown installation phase')
    raw=state.get('runtimeReceipt');receipt=None
    if raw is not None:
        required={'schemaVersion','action','outcome','verification','installer','runtimeArtifact','installationProfile','packageDigest','objectsDigest','observedUnixHour'}
        if not isinstance(raw,dict) or not required<=raw.keys() or set(raw)-required-{'grantDigest'}:raise ValueError('receipt fields differ')
        if raw['schemaVersion']!=1 or raw['verification']!='not_inferred' or raw['action'] not in ('install','reconcile','revoke') or raw['outcome']!=('revoked' if raw['action']=='revoke' else 'applied'):raise ValueError('invalid receipt semantics')
        if not isinstance(raw['observedUnixHour'],int) or isinstance(raw['observedUnixHour'],bool) or raw['observedUnixHour']<0:raise ValueError('invalid receipt hour')
        for key in ('packageDigest','objectsDigest'):
            if not isinstance(raw[key],str) or not re.fullmatch(r'sha256:[0-9a-f]{64}',raw[key]):raise ValueError('invalid receipt commitment')
        if 'grantDigest' in raw and (not isinstance(raw['grantDigest'],str) or not re.fullmatch(r'sha256:[0-9a-f]{64}',raw['grantDigest'])):raise ValueError('invalid invitation commitment')
        if phase in ('Applied','Revoked') and raw['outcome']!=('revoked' if phase=='Revoked' else 'applied'):raise ValueError('receipt phase mismatch')
        receipt={k:raw[k] for k in ('action','outcome','installer','runtimeArtifact','installationProfile')}
        receipt['observedHour']=hour(dt.datetime.fromtimestamp(raw['observedUnixHour']*3600,dt.timezone.utc))
    readiness='not_applicable' if phase=='Revoked' else 'unknown'
    if deployment is not None and phase!='Revoked':
        m=deployment.get('metadata',{});expected=state.get('uids',{}).get('Deployment/'+binding['deploymentName'])
        if not expected or m.get('uid')!=expected or m.get('name')!=binding['deploymentName'] or m.get('namespace')!=binding['namespace']:raise ValueError('deployment identity changed')
        status=deployment.get('status',{});spec=deployment.get('spec',{})
        generation=m.get('generation');observed=status.get('observedGeneration')
        desired=spec.get('replicas',1)
        ready=(isinstance(generation,int) and isinstance(observed,int) and observed>=generation and isinstance(desired,int) and desired>0 and status.get('replicas',0)==desired and status.get('updatedReplicas',0)==desired and status.get('availableReplicas',0)>=desired)
        readiness='ready' if ready else 'pending'
    return validate({'schemaVersion':1,'scope':'8i-core','customer':customer,'phase':phase,'receipt':receipt,'workloadReadiness':readiness,'businessVerification':'not_verified','usage':'not_reporting','observedHour':hour(now)})
