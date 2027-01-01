"""Customer render closure, not deployment qualification."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest
import jsonschema

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installation_render", ROOT / "operations/modules/render_installation.py")
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)

def binding(which="a"):
    return json.loads((ROOT / f"modules/8i/examples/installation-{which}.json").read_text())

def test_two_customer_renders_have_distinct_installation_and_no_host_snapshot():
    a, b = renderer.render(binding()), renderer.render(binding("b"))
    assert a["installation"]["acceptedStateKey"] != b["installation"]["acceptedStateKey"]
    assert a["installation"]["objectsDigest"] != b["installation"]["objectsDigest"]
    for rendered in (a, b):
        assert [x["kind"] for x in rendered["objects"]] == ["Deployment", "Service"]
        text = json.dumps(rendered)
        for forbidden in ("tenant-infrastructure", "db-rw.re8ch.com", "kube-system", "hostPath", "nodeAffinity", "clusterRole"):
            assert forbidden not in text
        pod = rendered["objects"][0]["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        env = {e["name"]: e for e in pod["containers"][0]["env"]}
        assert env["EIGHTI_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {"name": "product-database", "key": "dsn"}
        assert env["EIGHTI_LISTEN"]["value"] == ":8080"
        assert "TENANT_MCP_HERMETIC_SQLITE" not in env
        assert rendered["installation"]["activationPermitted"]
        assert not rendered["installation"]["businessVerified"]
        assert rendered["installation"]["productQualificationGaps"]
        assert pod["nodeSelector"] == {"kubernetes.io/arch":rendered["binding"]["spec"]["targetPlatform"].split("/")[1]}

def test_deterministic_render_and_no_false_install_receipt(tmp_path):
    value = binding()
    assert renderer.render(value) == renderer.render(copy.deepcopy(value))
    subprocess.run([sys.executable, str(ROOT / "operations/modules/render_installation.py"),
                    str(ROOT / "modules/8i/examples/installation-a.json"), "--output", str(tmp_path)], check=True)
    record = json.loads((tmp_path / "installation.json").read_text())
    assert record["status"] == "rendered-not-installed"
    assert record["bindingDigest"] == renderer.digest(value)
    assert json.loads((tmp_path / "objects.json").read_text())["items"] == renderer.render(value)["objects"]
    result = subprocess.run([sys.executable, str(ROOT / "operations/modules/render_installation.py"),
                             str(ROOT / "modules/8i/examples/installation-a.json"), "--output", str(tmp_path / "not-written"),
                             "--require-qualified"], capture_output=True)
    assert result.returncode == 0 and (tmp_path / "not-written").exists()

@pytest.mark.parametrize("mutation", ["secret-value", "mutable-image", "endpoint-userinfo", "endpoint-query", "unexpected", "namespace"])
def test_bad_customer_inputs_fail_closed(mutation):
    value = binding()
    if mutation == "secret-value":
        value["spec"]["databaseSecretRef"]["value"] = "do-not-store"
    elif mutation == "mutable-image":
        value["spec"]["runtimeArtifact"]["image"] = "example/runtime:latest"
    elif mutation == "endpoint-userinfo":
        value["spec"]["identity"]["organizationResolver"] = "https://user:password@example.test/user"
    elif mutation == "endpoint-query":
        value["spec"]["identity"]["organizationResolver"] += "?token=secret"
    elif mutation == "unexpected":
        value["spec"]["hostPath"] = "/host"
    else:
        value["spec"]["namespace"] = "../outside"
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        renderer.render(value)

def test_runtime_lock_qualifies_only_core_installation_not_all_business_features():
    lock = json.loads((ROOT / "modules/8i/runtime.lock.json").read_text())
    assert lock["runtimeArtifact"]["sourceRevision"] == "05202fd8796f34a4dd2818b892bc85dab3791b18"
    assert lock["installationProfiles"]["core"]["installPermitted"]
    assert not lock["installationProfiles"]["stalwart"]["installPermitted"]
    assert not lock["installationProfiles"]["agenttown"]["installPermitted"]
    assert lock["producerRepository"] == "8iops/agent-gitops"
    assert "tenant-mcp" not in json.dumps(binding()["spec"]["runtimeArtifact"])
    assert lock["qualificationGaps"]


@pytest.mark.parametrize("feature", ["stalwart", "agenttown"])
def test_optional_features_remain_closed(feature):
    value=binding(); value["spec"]["installationProfile"]=feature
    result=renderer.render(value)
    assert not result["installation"]["activationPermitted"]
    assert result["installation"]["qualificationGaps"]

def test_core_cannot_smuggle_optional_components():
    value=binding(); value["spec"]["components"]=[{"owner":"stalwart","object":{"apiVersion":"v1","kind":"Service","metadata":{"name":"mail","namespace":value["spec"]["namespace"]},"spec":{"ports":[{"port":8080}]}}}]
    with pytest.raises(ValueError,match="core installation profile"):
        renderer.render(value)

def test_missing_profile_is_rejected():
    value=binding(); del value["spec"]["installationProfile"]
    with pytest.raises(jsonschema.ValidationError):renderer.render(value)

def test_unknown_lock_version_cannot_fall_back_to_legacy():
    with pytest.raises(ValueError,match="unsupported runtime lock"):
        renderer.installation_gate({"schemaVersion":3,"qualificationGaps":[]},binding()["spec"])


def test_customer_identity_modes_and_ca_use_private_retained_reference():
    value=binding();value['spec']['identity'].update(organizationResolverMode='json',caSecretRef={'name':'customer-trust','key':'root.pem'})
    result=renderer.render(value);pod=result['objects'][0]['spec']['template']['spec']
    env={e['name']:e for e in pod['containers'][0]['env']}
    assert env['EIGHTI_ORGANIZATION_RESOLVER_MODE']['value']=='json'
    assert env['SSL_CERT_FILE']['value']=='/etc/8i/customer-trust/ca.crt'
    assert pod['volumes']==[{'name':'identity-trust','secret':{'secretName':'customer-trust','items':[{'key':'root.pem','path':'ca.crt'}]}}]
    assert pod['containers'][0]['volumeMounts']==[{'name':'identity-trust','mountPath':'/etc/8i/customer-trust','readOnly':True}]
    assert all(o['kind']!='Secret' for o in result['objects'])
    del value['spec']['identity']['organizationResolverMode'];del value['spec']['identity']['caSecretRef']
    pod=renderer.render(value)['objects'][0]['spec']['template']['spec']
    assert next(e['value'] for e in pod['containers'][0]['env'] if e['name']=='EIGHTI_ORGANIZATION_RESOLVER_MODE')=='identity-rpc'
    assert 'volumes' not in pod

@pytest.mark.parametrize('bad',[{'organizationResolverMode':'permissive'},{'caSecretRef':{'name':'../other','key':'ca'}},{'caSecretRef':{'name':'trust','key':'../key'}},{'caSecretRef':{'name':'trust','key':'ca','value':'material'}}])
def test_customer_identity_configuration_refuses_mode_or_reference_escape(bad):
    value=binding();value['spec']['identity'].update(bad)
    with pytest.raises(jsonschema.ValidationError):renderer.render(value)


def test_schema_supported_platform_is_not_automatically_qualified(tmp_path,monkeypatch):
    lock=json.loads((ROOT/"modules/8i/runtime.lock.json").read_text());lock["installationProfiles"]["core"]["supportedPlatforms"]=["linux/amd64"]
    (tmp_path/"runtime.lock.json").write_text(json.dumps(lock));(tmp_path/"installation.schema.json").write_text((ROOT/"modules/8i/installation.schema.json").read_text());monkeypatch.setattr(renderer,"PRODUCT",tmp_path)
    value=binding();value['spec']['targetPlatform']='linux/arm64'
    result=renderer.render(value)
    assert result['objects'][0]['spec']['template']['spec']['nodeSelector']=={'kubernetes.io/arch':'arm64'}
    assert not result['installation']['activationPermitted']
    assert 'core artifact platform qualification differs' in result['installation']['qualificationGaps']


def test_external_provider_snapshot_is_scoped_and_requires_artifact_capability(tmp_path,monkeypatch):
    value=binding();value['spec']['integration']={'custodySecretRef':{'name':'customer-provider-custody'},'fileKeys':['credential-files.json','alice.json','upstream-bindings.json','upstream-token'],'snapshotRevision':'reviewed-v1','stalwartOrigin':'https://mail.customer.example','upstreamBindings':True}
    package=renderer.render(value);pod=package['objects'][0]['spec']['template']['spec'];env={e['name']:e for e in pod['containers'][0]['env']}
    assert env['EIGHTI_STALWART_ORIGIN']['value']=='https://mail.customer.example'
    assert env['EIGHTI_STALWART_CREDENTIAL_FILES']['value']=='/var/run/eighti-custody/credential-files.json'
    assert pod['securityContext']['runAsUser']==65532 and pod['securityContext']['fsGroup']==65532
    assert pod['initContainers'][0]['image']==value['spec']['runtimeArtifact']['image']
    assert pod['initContainers'][0]['args'][0]=='prepare-custody'
    assert env['EIGHTI_UPSTREAM_BINDINGS_FILE']['value']=='/var/run/eighti-catalog/upstream-bindings.json'
    mount=next(v for v in pod['containers'][0]['volumeMounts'] if v['name']=='catalog-bindings')
    assert mount==dict(name='catalog-bindings',mountPath='/var/run/eighti-catalog',readOnly=True)
    mapping=next(v for v in pod['volumes'] if v['name']=='catalog-bindings')['secret']
    assert mapping['items']==[dict(key='upstream-bindings.json',path='upstream-bindings.json')]
    assert next(v for v in pod['volumes'] if v['name']=='custody-input')['secret']['defaultMode']==0o440
    assert all(v['name']!='custody-input' for v in pod['containers'][0]['volumeMounts'])
    assert next(v for v in pod['containers'][0]['volumeMounts'] if v['name']=='custody-output')['readOnly']
    assert package['objects'][0]['spec']['template']['metadata']['annotations']['products.8iops.com/custody-snapshot']=='reviewed-v1'
    assert package['installation']['activationPermitted']
    assert not package['installation']['businessVerified']
    old=json.loads((ROOT/"modules/8i/runtime.lock.json").read_text());old['runtimeInterface'].pop('custodySnapshotVersion')
    (tmp_path/"runtime.lock.json").write_text(json.dumps(old));(tmp_path/"installation.schema.json").write_text((ROOT/"modules/8i/installation.schema.json").read_text());monkeypatch.setattr(renderer,"PRODUCT",tmp_path)
    blocked=renderer.render(value)
    assert not blocked['installation']['activationPermitted']
    assert 'artifact does not provide the reviewed custody snapshot command' in blocked['installation']['qualificationGaps']
    updated=copy.deepcopy(value);updated['spec']['integration']['snapshotRevision']='reviewed-v2'
    assert renderer.render(updated)['installation']['objectsDigest']!=package['installation']['objectsDigest']

@pytest.mark.parametrize('mutation',['missing-mapping','missing-upstream','origin-userinfo','origin-path','input-escape'])
def test_provider_snapshot_refuses_ambiguous_or_unbounded_bindings(mutation):
    value=binding();setting={'custodySecretRef':{'name':'customer-provider-custody'},'fileKeys':['credential-files.json','upstream-bindings.json'],'snapshotRevision':'v1','stalwartOrigin':'https://mail.customer.example','upstreamBindings':True};value['spec']['integration']=setting
    if mutation=='missing-mapping':setting['fileKeys'].remove('credential-files.json')
    elif mutation=='missing-upstream':setting['fileKeys'].remove('upstream-bindings.json')
    elif mutation=='origin-userinfo':setting['stalwartOrigin']='https://user:password@mail.customer.example'
    elif mutation=='origin-path':setting['stalwartOrigin']+='/outside'
    else:setting['fileKeys'].append('file..escape')
    with pytest.raises((ValueError,jsonschema.ValidationError)):renderer.render(value)


def test_promoted_artifact_keeps_platform_execution_and_contract_evidence_separate():
    import hashlib
    lock=json.loads((ROOT/"modules/8i/runtime.lock.json").read_text())
    assert lock['runtimeArtifact']['image']=='ghcr.io/8iops/8i-runtime@sha256:9f6927fd73514c2df79eb9f9bfc317b8b8b17154ef1d98a4ed6c380dc1aad2ef'
    assert lock['artifactVerification']['subjectDigest']==lock['runtimeArtifact']['image'].split('@')[1]
    assert lock['artifactVerification']['sourceRevision']==lock['runtimeArtifact']['sourceRevision']
    assert lock['runtimeInterface']['custodySnapshotVersion']==1
    assert 'candidateTarget' not in lock
    assert lock["runtimeInterface"]["requiredDatabaseMigrations"]==[
        "001_product.sql", "002_presence.sql", "003_catalog.sql",
        "004_meta.sql", "005_activity.sql", "006_inbox.sql", "008_hive.sql", "009_history.sql",
    ]
    for migration in lock["runtimeInterface"]["requiredDatabaseMigrations"]:
        assert (ROOT/"runtime/8i/migrations"/migration).is_file()
    expected_children = {
        "linux/amd64": "sha256:0913119acd81004eab408104b59f6848937f79a6de63eaa80da9ad6dc8db114b",
        "linux/arm64": "sha256:9c0dfda0880aaca2652e703266f186af86fdb0101ce50564c09859cb509aef6e"
    }
    assert set(lock["platformQualification"]) == set(expected_children)
    for platform, child in lock["platformQualification"].items():
        assert child["manifestDigest"] == expected_children[platform]
        assert child["artifactVerified"]
        assert not child["publishedContainerExecutionVerified"]
        assert child["postInstallAcceptanceRequired"]
    assert set(lock['installationProfiles']['core']['supportedPlatforms'])==set(lock['platformQualification'])
    assert lock['installationProfiles']['core']['postInstallAcceptanceRequired']
    for family,file in [('core','runtime/8i/openapi.json'),('provider','runtime/8i/stalwart-openapi.json')]:
        data=json.loads((ROOT/file).read_text())
        def digest(contract):
            return hashlib.sha256(json.dumps(contract,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        if family == 'core':
            # The signed installer predates the two optional Hive origin fields.
            assert digest(data) == '8566d88646a78434c270dd4baf5e049dee2fab2679f9c3f30fba612712f35279'
            fields = data['components']['schemas']['HiveContext']['properties']['messages']['items']['properties']
            assert fields.pop('protocol') == {'enum': ['Plugin', 'Mailbox', 'A2A', None]}
            assert fields.pop('sourceAgentRef') == {'type': ['string', 'null']}
            # Nor does the signed image know subscription usage.
            assert data['components']['schemas']['HiveContext']['properties']['routes']['items']['properties'].pop('usage')
            usage = data['paths'].pop('/v1/hive/usage')
            assert set(usage) == {'post'} and usage['post']['operationId'] == 'reportAgentUsage'
        if family == 'provider':
            # Source has four additive operations pending independent artifact
            # promotion. Verify both complete contracts without claiming the
            # already signed 21-operation image serves the new methods.
            assert digest(data) == '9fc173186318b54166f8c3c45b66560075cc8a8470db50886d36a2203acb68ce'
            assert sum(map(len,data['paths'].values())) == 25
            for operation in ('contacts/write','calendar/subscribe'):
                for phase in ('plan','apply'):
                    path = f'/v1/{operation}/{phase}'
                    addition = data['paths'].pop(path)
                    assert set(addition) == {'post'}
                    assert addition['post']['operationId'] == operation.replace('/','_') + '_' + phase
                    assert addition['post']['x-requires-durable-journal'] is True
        sha=digest(data)
        assert lock['runtimeInterface']['openAPIContracts'][family]['canonicalJSONSHA256']==sha
        assert lock['runtimeInterface']['openAPIContracts'][family]['operations']==sum(map(len,data['paths'].values()))
    for which in ['a','b']:
        rendered=renderer.render(binding(which))
        assert rendered['installation']['activationPermitted'] and not rendered['installation']['businessVerified']
