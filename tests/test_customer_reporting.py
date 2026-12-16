"""Native observation trust/identity/privacy and actual HTTPS read-only transport."""
import copy,datetime as dt,importlib.util,json,ssl,subprocess,sys,threading
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'customers'))
import runtime_report,collect
spec=importlib.util.spec_from_file_location('customer_render',ROOT/'operations/customers/render_status.py')
render=importlib.util.module_from_spec(spec);spec.loader.exec_module(render)
NOW=dt.datetime.now(dt.timezone.utc).replace(minute=0,second=0,microsecond=0)
BINDING={'installationId':'private-workspace','clusterUID':'cluster-example','namespaceUID':'namespace-example','recordUID':'record-example','recordName':'private-record','namespace':'customer-example','deploymentName':'i8-example'}
def fixtures():
    receipt={'schemaVersion':1,'action':'install','outcome':'applied','verification':'not_inferred','installer':{'version':'0.1.0','sourceRevision':'a'*40,'dirty':False},'runtimeArtifact':{'image':'ghcr.io/8iops/8i-runtime@sha256:'+'b'*64,'sourceRevision':'a'*40,'producerRepository':'8iops/agent-gitops'},'installationProfile':'core','packageDigest':'sha256:'+'c'*64,'objectsDigest':'sha256:'+'d'*64,'observedUnixHour':int(NOW.timestamp()/3600)}
    state={k:BINDING[k] for k in ('installationId','clusterUID','namespaceUID')};state.update(phase='Applied',runtimeReceipt=receipt,uids={'Deployment/i8-example':'deployment-example'})
    record={'metadata':{'uid':BINDING['recordUID'],'name':BINDING['recordName'],'namespace':BINDING['namespace'],'resourceVersion':'7'},'data':{'installation.json':json.dumps(state)}}
    deployment={'metadata':{'uid':'deployment-example','name':BINDING['deploymentName'],'namespace':BINDING['namespace'],'generation':3},'spec':{'replicas':1},'status':{'observedGeneration':3,'replicas':1,'updatedReplicas':1,'availableReplicas':1}}
    return record,deployment,state

def test_record_summary_is_allowlisted_and_native_time_is_not_refresh_time():
    record,deployment,state=fixtures();state['runtimeReceipt']['observedUnixHour']-=100;record['data']['installation.json']=json.dumps(state)
    report=runtime_report.summarize(record,deployment,BINDING,'example',NOW)
    assert report['workloadReadiness']=='ready'
    assert report['observedHour']!=report['receipt']['observedHour']
    assert report['usage']=='not_reporting' and report['businessVerification']=='not_verified'
    for private in BINDING.values():assert private not in json.dumps(report)
    assert 'objectsDigest' not in json.dumps(report) and 'grantDigest' not in json.dumps(report)

@pytest.mark.parametrize('mutation',('record','deployment','foreign','extra','future','raw-secret'))
def test_identity_and_schema_refuse_invalid_observation(mutation):
    record,deployment,state=fixtures()
    if mutation=='record':record['metadata']['uid']='replacement'
    elif mutation=='deployment':deployment['metadata']['uid']='replacement'
    elif mutation=='foreign':state['clusterUID']='foreign'
    elif mutation=='extra':state['runtimeReceipt']['privateName']='hidden'
    elif mutation=='future':state['runtimeReceipt']['observedUnixHour']+=100
    elif mutation=='raw-secret':state['runtimeReceipt']['installer']['secret']='hidden'
    record['data']['installation.json']=json.dumps(state)
    with pytest.raises(Exception):runtime_report.summarize(record,deployment,BINDING,'example',NOW)

def test_absent_receipt_and_pending_do_not_claim_installed_business():
    record,deployment,state=fixtures();state.pop('runtimeReceipt');state['phase']='OutcomeUnknown';record['data']['installation.json']=json.dumps(state)
    report=runtime_report.summarize(record,None,BINDING,'example',NOW)
    assert report['receipt'] is None and report['workloadReadiness']=='unknown'
    state['phase']='Revoked';record['data']['installation.json']=json.dumps(state)
    assert runtime_report.summarize(record,None,BINDING,'example',NOW)['workloadReadiness']=='not_applicable'

def test_trusted_provenance_and_off_stale_and_foreign(monkeypatch):
    monkeypatch.setattr(render,"requested",lambda _: {"components":[],"executionAllowed":False})
    run={'path':'.github/workflows/customer-report.yml','head_branch':'main','head_repository':{'full_name':'8iops/agent-gitops'},'conclusion':'success','event':'schedule'}
    assert render.trusted(run)
    for key,value in [('head_branch','other'),('conclusion','failure'),('event','pull_request')]:assert not render.trusted({**run,key:value})
    customer={'id':'example','name':'Example','relationship':'customer','reporting':{'enabled':True,'staleAfterHours':24}}
    report=runtime_report.summarize(*fixtures()[:2],BINDING,'example',NOW)
    assert render.project(customer,None,None,NOW)['reporting']=='not_reporting'
    assert render.project(customer,report,None,NOW+dt.timedelta(hours=27))['reporting']=='stale'
    customer['reporting']['enabled']=False
    out=render.project(customer,report,None,NOW);assert out['reporting']=='off' and out['report'] is None
    customer['reporting']['enabled']=True
    with pytest.raises(ValueError):render.project(customer,{**report,'customer':'foreign'},None,NOW)

@pytest.fixture
def api(tmp_path):
    key=tmp_path/'server.key';cert=tmp_path/'server.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
    record,deployment,_=fixtures();requests=[];redirect=[False]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            requests.append((self.command,self.path,self.headers.get('Authorization')))
            if redirect[0]:self.send_response(302);self.send_header('Location','https://localhost:1/credential-leak');self.end_headers();return
            value=record if '/configmaps/' in self.path else deployment
            data=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=HTTPServer(('127.0.0.1',0),Handler);context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    yield 'https://localhost:'+str(server.server_port),str(cert),requests,redirect
    server.shutdown();server.server_close();thread.join()

def test_actual_https_reads_exact_two_objects_and_refuses_redirect(api):
    endpoint,ca,requests,redirect=api
    report=collect.collect(BINDING,'example',endpoint,ca,'synthetic-customer-report-token')
    assert report['workloadReadiness']=='ready'
    assert [(m,p) for m,p,_ in requests]==[('GET','/api/v1/namespaces/customer-example/configmaps/private-record'),('GET','/apis/apps/v1/namespaces/customer-example/deployments/i8-example'),('GET','/api/v1/namespaces/customer-example/configmaps/private-record')]
    redirect[0]=True
    with pytest.raises(Exception):collect.collect(BINDING,'example',endpoint,ca,'synthetic-customer-report-token')
    assert len(requests)==4  # no second-host redirect and no writes

def test_reader_scope_and_static_page_contract():
    import yaml
    docs=list(yaml.safe_load_all((ROOT/'customers/access/reader.example.yaml').read_text()))
    role=docs[0];assert role['kind']=='Role'
    for rule in role['rules']:assert rule['verbs']==['get'] and len(rule['resourceNames'])==1 and not set(rule['resources'])&{'nodes','pods','secrets'}
    assert json.loads((ROOT/'site/customer-status/report.schema.json').read_text())==json.loads((ROOT/'customers/report.schema.json').read_text())


def test_requested_components_are_actual_selector_projection_without_private_fields():
    registry=render.registry();rows={c['id']:render.requested(c) for c in registry['customers']}
    assert {x['component'] for x in rows['re8ch']['components']}=={'litellm','agent-town','sandbox','connectool','toolhive'}
    assert [x['component'] for x in rows['atlantic']['components']]==['stalwart']
    for row in rows.values():
        assert row['executionAllowed'] is False
        for module in row['components']:
            assert set(module)=={'component','label','family','mode','status','installable'}
            assert module['installable'] is False
    assert 'externalRef' not in json.dumps(rows) and 'recordName' not in json.dumps(rows)


@pytest.mark.parametrize('mutation',('outcome','phase','profile'))
def test_reduced_artifact_revalidates_receipt_semantics(mutation):
    report=runtime_report.summarize(*fixtures()[:2],BINDING,'example',NOW)
    if mutation=='outcome':report['receipt']['action']='revoke'
    elif mutation=='phase':report['phase']='Revoked'
    else:report['receipt']['installationProfile']='stalwart'
    with pytest.raises(Exception):runtime_report.validate(report)


def test_legacy_revocation_reports_unknown_artifact_without_inventing_version():
    record,_,state=fixtures()
    state['phase']='Revoked'
    state['runtimeReceipt'].update(action='revoke',outcome='revoked',runtimeArtifact=None,installationProfile='legacy')
    record['data']['installation.json']=json.dumps(state)
    report=runtime_report.summarize(record,None,BINDING,'example',NOW)
    assert report['receipt']['runtimeArtifact'] is None
    assert report['workloadReadiness']=='not_applicable'
    report['receipt'].update(action='install',outcome='applied',installationProfile='core')
    report['phase']='Applied'
    with pytest.raises(ValueError):runtime_report.validate(report)


def test_old_available_replica_does_not_prove_updated_revision_ready():
    record,deployment,_=fixtures()
    deployment['status']['replicas']=2
    assert runtime_report.summarize(record,deployment,BINDING,'example',NOW)['workloadReadiness']=='pending'


def test_record_changed_between_readiness_reads_is_rejected(monkeypatch):
    record,deployment,_=fixtures()
    calls=[]
    changed=copy.deepcopy(record);changed['metadata']['resourceVersion']='8'
    class Response:
        def __init__(self,value):self.value=value
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,limit):return json.dumps(self.value).encode()
    class Opener:
        def open(self,req,timeout):
            calls.append(req.full_url)
            return Response([record,deployment,changed][len(calls)-1])
    monkeypatch.setattr(collect.ssl,'create_default_context',lambda **_:None)
    monkeypatch.setattr(collect.urllib.request,'build_opener',lambda *args:Opener())
    with pytest.raises(ValueError,match='record changed'):
        collect.collect(BINDING,'example','https://customer.example','ignored','fixture-token')
    assert len(calls)==3


def test_unactivated_collection_never_schedules_environment_or_oidc(tmp_path):
    import customer_registry,yaml,os
    value=customer_registry.load()
    assert customer_registry.targets(value)==[]
    assert value['customers'][0]['reporting']['enabled'] is True
    value['customers'][0]['reporting']['collectionEnabled']=True
    assert customer_registry.targets(value)==[{'id':'re8ch','environment':'customer-report-re8ch'}]
    value['customers'][0]['reporting']['enabled']=False
    assert customer_registry.targets(value)==[]
    workflow=yaml.safe_load((ROOT/'.github/workflows/customer-report.yml').read_text())
    plan=workflow['jobs']['plan']
    assert 'environment' not in plan and 'id-token' not in plan.get('permissions',{})
    assert "needs.plan.outputs.count != '0'" in workflow['jobs']['observe']['if']
    code=next(s['run'] for s in plan['steps'] if s.get('id')=='plan').split("<<'PY'\n",1)[1].rsplit('\nPY',1)[0]
    env={k:v for k,v in os.environ.items() if not k.startswith('ACTIONS_ID_TOKEN') and not k.startswith('CUSTOMER_')}
    result=subprocess.run([sys.executable,'-c',code],cwd=ROOT,env=env,capture_output=True,text=True,check=True)
    assert 'count=0' in result.stdout and json.loads(result.stdout.splitlines()[0].split('=',1)[1])=={'include':[]}


def _row(report,state='reporting'):
    return {'id':'example','name':'Example','reporting':state,'staleAfterHours':24,'report':report}


def test_native_badge_tracks_receipt_hour_not_observer_hour():
    report=runtime_report.summarize(*fixtures()[:2],BINDING,'example',NOW)
    assert render.native_state(_row(report),NOW)=='applied'
    assert render.native_state(_row(report),NOW+dt.timedelta(hours=26))=='receipt_stale'
    report['receipt']=None
    assert render.native_state(_row(report),NOW)=='no_receipt'
    for state in ('off','not_reporting','stale','error'):
        assert render.native_state(_row(None,state),NOW)==state
        assert render.NATIVE[state][1]!='brightgreen'


def test_usage_badge_is_coarse_and_never_green_without_report():
    report=runtime_report.summarize(*fixtures()[:2],BINDING,'example',NOW)
    value=render.usage_badge(_row(report))
    assert value=={'schemaVersion':1,'label':'Example usage','message':'v0.1.0+aaaaaaa · 8i-core · workload ready','color':'blue','cacheSeconds':1800}
    for private in BINDING.values():assert private not in json.dumps(value)
    assert render.usage_badge(_row(None,'not_reporting'))['message']=='not reporting'


def test_legacy_delivery_reads_only_this_customers_jobs():
    run={'updated_at':NOW.strftime('%Y-%m-%dT%H:%M:%SZ'),'conclusion':'failure'}
    ok={'name':'reconcile (release-a, ns, example, agent-runtime)','conclusion':'success'}
    other={'name':'reconcile (release-b, ns, other, agent-runtime)','conclusion':'failure'}
    gate={'name':'selection-status','conclusion':'failure'}
    assert render.classify_legacy(run,[ok,other,gate],'example',NOW,36)=='degraded'
    assert render.classify_legacy({**run,'conclusion':'success'},[ok],'example',NOW,36)=='delivered'
    assert render.classify_legacy(run,[{**ok,'conclusion':'failure'}],'example',NOW,36)=='failing'
    assert render.classify_legacy(run,[other],'example',NOW,36)=='unknown'
    assert render.classify_legacy(run,[ok],'example',NOW+dt.timedelta(hours=40),36)=='stale'
    assert render.classify_legacy(None,[],'example',NOW,36)=='unknown'


def test_readme_badges_point_at_rendered_endpoints(tmp_path,monkeypatch):
    monkeypatch.setattr(render,'latest_legacy',lambda *_:(None,[]))
    render.render(tmp_path,None,NOW)
    readme=(ROOT/'README.md').read_text()
    assert '| Atlantic |' not in readme
    visible = {'re8ch-8i-install.json', 're8ch-8i-reconcile.json', 're8ch-usage.json'}
    assert all((tmp_path / name).is_file() for name in visible)
    assert 'migration history' not in readme.lower()
    assert '/badge.svg' not in readme
    assert readme.count('img.shields.io/') == len(visible)
    for path in sorted(tmp_path.glob('*-*.json')):
        assert ('customer-status%2F'+path.name in readme) == (path.name in visible)
        value=json.loads(path.read_text())
        assert set(value)=={'schemaVersion','label','message','color','cacheSeconds'}
        assert value['color']!='brightgreen'  # no token, no evidence, no success


def test_core_receipts_keep_failed_apply_separate_from_replay(monkeypatch):
    digest = 'sha256:' + 'b' * 64
    result = dict(releaseId='agent-runtime-exact-eighti-runtime', outcome='applied',
                  approvedDigest=digest, observedDigest=digest, finishedAt=NOW.isoformat(),
                  health={'status': 'healthy'})
    run = dict(path='.github/workflows/static-release.yml', head_branch='main',
               head_repository={'full_name': '8iops/agent-gitops'}, event='workflow_dispatch',
               status='completed', run_attempt=1, conclusion='success')
    import io
    def response(request, **kwargs):
        path = request.full_url.split('/actions/')[1]
        if path.startswith('workflows/'):
            data = {'workflow_runs': [dict(run, id=3), dict(run, id=2, conclusion='failure'), dict(run, id=1)]}
        elif path.endswith('/artifacts'):
            data = {'artifacts': [dict(name='static-release-result-' + path.split('/')[1], expired=False)]}
        else:
            data = {'jobs': [dict(name='execute', conclusion='success'),
                             dict(name='compile-sign', conclusion='skipped' if path=='runs/1/jobs' else 'success')]}
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(render.urllib.request, 'urlopen', response)
    monkeypatch.setattr(render, 'read_artifact', lambda a,*_: dict(result, releaseId='other')
                        if a['name'].endswith('3') else result)
    receipts = render.runtime_receipts('test', NOW)
    assert receipts['install'][1] == 'red'
    assert receipts['reconcile'][1] == 'brightgreen'
    assert render.runtime_receipts('test', NOW + dt.timedelta(hours=25))['reconcile'][0] == 'stale'
    result['observedDigest'] = ''
    assert render.runtime_receipts('test', NOW)['reconcile'][0] == 'unverified'
