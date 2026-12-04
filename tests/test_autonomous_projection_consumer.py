import ast
import hashlib
import json
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[1]
RELEASE='agent-runtime-domain-api-conformance-system'


def docs(path):return [d for d in yaml.safe_load_all((ROOT/path).read_text()) if d]


def test_autonomous_controller_uses_exact_tested_source_commit_and_code_hashes():
    lock=json.loads((ROOT/'operations/api-conformance/release-projection-source.json').read_text())
    assert lock['repository']=='re8ch/service-backend' and lock['revision']=='b6e89e55ee557f8d089c710d8116f63de5dd0a7f' and lock['pullRequest']==4172
    source=docs('clusters/re8ch/resources.yaml')
    cm=next(d for d in source if d['kind']=='ConfigMap' and d['metadata']['name']==lock['configMapName'])
    assert {name:'sha256:'+hashlib.sha256(code.encode()).hexdigest() for name,code in cm['data'].items()}==lock['files']
    alias=lock['controllerEntrypoint']['key']
    assert lock['files']['controller.py']=='sha256:2c072d5344ef4ca08006397b9faaa9dbda75b3a329204c6f4658dcda46624dae'
    assert lock['legacySource']=={'repository':'8iops/agent-gitops','revision':'9ef0b10a081b81dc62567e10f2788219352a393e','configMapName':lock['configMapName'],'keys':sorted(k for k in lock['files'] if k!=alias)}
    assert lock['controllerEntrypoint']=={'key':'controller-5f8a3ca0edcdec47384ec2e2c0232208121b9ace3133b23d28f77a715c6235cb.py','path':'controller.py'}
    assert lock['fileSourceOverrides']=={alias: {
        'revision': '4539cd9166b3da36c997c16765d797ad3a8e3670', 'pullRequest': 4307,
        'digest': lock['files'][alias], 'sourcePath':'operations/api-conformance/controller.py',
        'replacesDigest': 'sha256:2c072d5344ef4ca08006397b9faaa9dbda75b3a329204c6f4658dcda46624dae'}}
    for name in ['controller.py','release_projection_controller.py','release_projection_probe.py']:ast.parse(cm['data'][name])
    deploy=next(d for d in source if d['kind']=='Deployment' and d['metadata']['name']=='api-conformance-controller')
    assert deploy['spec']['template']['metadata']['annotations']['conformance.re8ch.com/controller-source-sha256']=='5f8a3ca0edcdec47384ec2e2c0232208121b9ace3133b23d28f77a715c6235cb'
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
    historical_files={k:v for k,v in lock['files'].items() if k != lock['controllerEntrypoint']['key']}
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
        old={k:v for k,v in cm['data'].items() if k!=alias}
        import pytest
        with pytest.raises(KeyError,match=alias):project_required_code(old,volume)
        mounted=project_required_code(cm['data'],volume)
        assert mounted['controller.py']==cm['data'][alias]
        assert 'sha256:'+hashlib.sha256(mounted['controller.py'].encode()).hexdigest()==lock['files'][alias]
        assert {k:v for k,v in mounted.items() if k!='controller.py'}=={k:v for k,v in old.items() if k!='controller.py'}
        assert next(c for c in pod['containers'] if c['name']=='controller')['command']==['python','/app/controller.py']
        for name,code in mounted.items():
            (tmp_path/name).write_text(code)
            compile((tmp_path/name).read_text(),str(tmp_path/name),'exec')
