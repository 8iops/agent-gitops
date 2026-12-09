import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[1]
RELEASE='agent-runtime-domain-api-conformance-system'
SOURCE_REVISION='ec3f45ae4dd3d00f98dd795edb16ccacaf945f7a'
CONTROLLER_SHA='01d93db5050cd056ba4dcb7a3ab3227796a7423e6d236063654b24bfdc9e91c8'
CONTRACT_SHA='75c601f2d45c858585559f06d7e3222461381d5e09cd0a7dce4c8a24acde5538'
LEGACY_KEYS=['budget_hooks.py','contract.py','controller.py','delivery.py','release_projection_controller.py','release_projection_probe.py','request_budget.py','runner.py']


def docs(path):return [d for d in yaml.safe_load_all((ROOT/path).read_text()) if d]


def test_autonomous_controller_uses_exact_tested_source_commit_and_code_hashes():
    lock=json.loads((ROOT/'operations/api-conformance/release-projection-source.json').read_text())
    assert lock['repository']=='re8ch/service-backend' and lock['revision']=='b6e89e55ee557f8d089c710d8116f63de5dd0a7f' and lock['pullRequest']==4172
    source=docs('clusters/re8ch/resources.yaml')
    cm=next(d for d in source if d['kind']=='ConfigMap' and d['metadata']['name']==lock['configMapName'])
    assert {name:'sha256:'+hashlib.sha256(code.encode()).hexdigest() for name,code in cm['data'].items()}==lock['files']
    alias=lock['controllerEntrypoint']['key']
    assert lock['files']['controller.py']=='sha256:2c072d5344ef4ca08006397b9faaa9dbda75b3a329204c6f4658dcda46624dae'
    assert lock['legacySource']=={'repository':'8iops/agent-gitops','revision':'9ef0b10a081b81dc62567e10f2788219352a393e','configMapName':lock['configMapName'],'keys':LEGACY_KEYS}
    assert lock['controllerEntrypoint']=={'key':'controller-'+CONTROLLER_SHA+'.py','path':'controller.py'}
    assert lock['contractEntrypoint']=={'key':'contract-'+CONTRACT_SHA+'.py','path':'contract.py'}
    old_alias='controller-5f8a3ca0edcdec47384ec2e2c0232208121b9ace3133b23d28f77a715c6235cb.py'
    assert set(lock['fileSourceOverrides'])=={old_alias,alias,lock['contractEntrypoint']['key']}
    for key, override in lock['fileSourceOverrides'].items():
        stem=Path(override['sourcePath']).stem
        assert key==stem+'-'+override['digest'].removeprefix('sha256:')+'.py'
    assert lock['fileSourceOverrides'][old_alias]=={
        'revision':'4539cd9166b3da36c997c16765d797ad3a8e3670','pullRequest':4307,
        'digest':lock['files'][old_alias],'sourcePath':'operations/api-conformance/controller.py',
        'replacesDigest':lock['files']['controller.py']}
    for name,entry,replaces in [('controller.py',lock['controllerEntrypoint'],old_alias),
                                 ('contract.py',lock['contractEntrypoint'],'contract.py')]:
        assert lock['fileSourceOverrides'][entry['key']]=={
            'revision':SOURCE_REVISION,'pullRequest':4326,'digest':lock['files'][entry['key']],
            'replacesDigest':lock['files'][replaces],'sourcePath':'operations/api-conformance/'+name}
    for name in ['controller.py','release_projection_controller.py','release_projection_probe.py']:ast.parse(cm['data'][name])
    deploy=next(d for d in source if d['kind']=='Deployment' and d['metadata']['name']=='api-conformance-controller')
    assert deploy['spec']['template']['metadata']['annotations']['conformance.re8ch.com/controller-source-sha256']==CONTROLLER_SHA
    assert deploy['spec']['template']['metadata']['annotations']['conformance.re8ch.com/contract-source-sha256']==CONTRACT_SHA
    pod=deploy['spec']['template']['spec']
    assert next(v for v in pod['volumes'] if v['name']=='code')['configMap']['name']==cm['metadata']['name']
    container=next(c for c in pod['containers'] if c['name']=='controller')
    assert next(v for v in container['env'] if v['name']=='CODE_CONFIG_MAP')['value']==cm['metadata']['name']
    assert container['image']=='python:3.13-alpine@sha256:540c7d91f98ff6880174c40e99067bf5941eb54d818a7a5e094d188b196a934d'


def test_platform_prerequisite_is_exact_crd_code_and_generated_update_only_role():
    lock=json.loads((ROOT/'operations/api-conformance/release-projection-source.json').read_text())
    seed=docs('operations/api-conformance/release-projection-bootstrap.yaml')
    assert {(d['kind'],d['metadata'].get('namespace'),d['metadata']['name']) for d in seed}=={
        ('CustomResourceDefinition',None,'apiconformanceruns.conformance.re8ch.com'),
        ('ConfigMap','api-conformance-system',lock['configMapName']),('Role','api-conformance-system',RELEASE)}
    cm=next(d for d in seed if d['kind']=='ConfigMap')
    historical_files={k:lock['files'][k] for k in LEGACY_KEYS}
    assert {name:'sha256:'+hashlib.sha256(code.encode()).hexdigest() for name,code in cm['data'].items()}==historical_files
    crd=next(d for d in seed if d['kind']=='CustomResourceDefinition')
    body=(json.dumps(crd['spec'],sort_keys=True,separators=(',',':'))+'\n').encode()
    assert 'sha256:'+hashlib.sha256(body).hexdigest()==lock['runCRDSpecDigest']
    schema=crd['spec']['versions'][0]['schema']['openAPIV3Schema']['properties']['spec']['properties']
    assert 'probe' in schema['mode']['enum']
    assert set(schema['releaseProjection']['required'])=={'transactionDigest','attemptId','artifactDigest','payloadDigest','clusterBindingDigest'}
    role=next(d for d in seed if d['kind']=='Role')
    expected=next(d for d in docs('operations/releases/domain-access.yaml') if d['kind']=='Role' and d['metadata']['name']==RELEASE)
    assert role==expected
    assert all(set(r['verbs'])=={'get','patch','update'} and r.get('resourceNames') for r in role['rules'])


def test_native_bundle_references_new_code_and_preserves_original_writer():
    lock=json.loads((ROOT/'operations/api-conformance/release-projection-source.json').read_text())
    contract=yaml.safe_load((ROOT/f'contracts/{RELEASE}.yaml').read_text())
    assert contract['spec']['authorization']['requireExisting'] is True
    assert lock['configMapName'] in contract['spec']['authorization']['objectNames']
    assert 'api-conformance-code-b85hdm9t6c' not in contract['spec']['authorization']['objectNames']
    provenance=contract['spec']['provenance']
    assert provenance['repository']=='8iops/agent-gitops' and provenance['workflow']=='.github/workflows/static-release.yml'
    cm=next(d for d in docs(f'releases/{RELEASE}/resources.yaml') if d['kind']=='ConfigMap' and d['metadata']['name']==lock['configMapName'])
    assert 'release_projection_probe.py' in cm['data']


def project_required_code(data, volume):
    # An explicit required ConfigMap items list is all-or-nothing, including
    # when kubelet initially observes an older cached ConfigMap resourceVersion.
    assert volume.get('optional', False) is False
    return {item['path']:data[item['key']] for item in volume['items']}


def test_required_versioned_entrypoint_fails_closed_before_new_configmap_arrives(tmp_path):
    lock=json.loads((ROOT/'operations/api-conformance/release-projection-source.json').read_text())
    for path in ['clusters/re8ch/resources.yaml',f'releases/{RELEASE}/resources.yaml']:
        source=docs(path)
        cm=next(d for d in source if d['kind']=='ConfigMap' and d['metadata']['name']==lock['configMapName'])
        deploy=next(d for d in source if d['kind']=='Deployment' and d['metadata']['name']=='api-conformance-controller')
        pod=deploy['spec']['template']['spec']
        volume=next(v for v in pod['volumes'] if v['name']=='code')['configMap']
        alias=lock['controllerEntrypoint']['key']
        assert len(volume['items'])==8 and len({v['path'] for v in volume['items']})==8
        assert next(v for v in volume['items'] if v['path']=='controller.py')['key']==alias
        import pytest
        for entry in [lock['controllerEntrypoint'],lock['contractEntrypoint']]:
            missing={k:v for k,v in cm['data'].items() if k!=entry['key']}
            with pytest.raises(KeyError,match=entry['key']):project_required_code(missing,volume)
        mounted=project_required_code(cm['data'],volume)
        assert mounted['controller.py']==cm['data'][alias]
        assert 'sha256:'+hashlib.sha256(mounted['controller.py'].encode()).hexdigest()==lock['files'][alias]
        contract_alias=lock['contractEntrypoint']['key']
        assert mounted['contract.py']==cm['data'][contract_alias]
        assert 'sha256:'+hashlib.sha256(mounted['contract.py'].encode()).hexdigest()==lock['files'][contract_alias]
        assert {k:v for k,v in mounted.items() if k not in {'controller.py','contract.py'}}=={k:cm['data'][k] for k in LEGACY_KEYS if k not in {'controller.py','contract.py'}}
        assert next(c for c in pod['containers'] if c['name']=='controller')['command']==['python','/app/controller.py']
        for name,code in mounted.items():
            (tmp_path/name).write_text(code)
            compile((tmp_path/name).read_text(),str(tmp_path/name),'exec')

        imported=subprocess.run([sys.executable,'-c','import controller, contract; assert hasattr(contract, "project_failure_receipt"); assert hasattr(controller, "retry_publication")'],
            cwd=tmp_path,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(tmp_path)},capture_output=True,text=True)
        assert imported.returncode==0,imported.stderr


def test_controller_proxy_endpoint_policy_matches_reviewed_exact_identity():
    for path in ['clusters/re8ch/resources.yaml',f'releases/{RELEASE}/resources.yaml']:
        policy=next(d for d in docs(path) if d['kind']=='CiliumNetworkPolicy' and d['metadata']['name']=='api-conformance-controller')
        routes=[r for r in policy['spec']['egress'] if any(p['port']=='17893' for ports in r.get('toPorts',[]) for p in ports['ports'])]
        assert routes==[{'toEndpoints':[{'matchLabels':{'k8s:io.kubernetes.pod.namespace':'egress-fabric','k8s:app.kubernetes.io/name':'identity-egress'}}],
            'toPorts':[{'ports':[{'port':'17893','protocol':'TCP'}]}]}]


def test_identity_public_denial_uses_observed_binary_source_without_enabling_mutation():
    targets=[]
    for path in ['clusters/re8ch/resources.yaml',f'releases/{RELEASE}/resources.yaml']:
        spec=next(d['spec'] for d in docs(path) if d['kind']=='APIConformanceTarget' and d['metadata']['name']=='identity-public-denial-contract')
        assert spec['commit']=='7036d6c546ee28281ed956dd9c649f3972e7ea1c'
        assert spec['imageDigest']=='sha256:459e5c72a9163514ad85c226cd84f61614a155712b1c5c94bf3ed8a1a97f8138'
        assert spec['schema']=={'url':'https://api.re8ch.com/auth/v2/openapi.yaml',
            'sha256':'1b56678cc792a5df52cab791bca88670b1fb5b9e13ea2bd4fbfc866680982878'}
        assert spec['suspend'] is False
        assert spec['operations']=={'readOperationIds':['listUsers','listOrganizations'],
            'mutationOperationIds':[],'allowGeneratedMutations':False}
        assert spec['limits']=={'maxExamples':3,'maxRequests':200,'ratePerSecond':1,'timeoutSeconds':240}
        targets.append(spec)
    assert targets[0]==targets[1]
