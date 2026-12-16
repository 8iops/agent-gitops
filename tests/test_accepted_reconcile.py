import json
from pathlib import Path
from types import SimpleNamespace
import pytest
import yaml
from test_ssa_release_executor import prepare, executor, NOW, canonical, digest, compile_bundle, rendered
from profile import replay_matrix, replay_provenance, scheduled_replay_matrix, REPOSITORY, WORKFLOW, ENVIRONMENT, AUDIENCE, SIGNER, REPLAY_AUDIENCE, EXECUTION_PROFILES

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('fault',[None,'missing','unhealthy','blocked','digest','reference','inventory','force','rollback','actual-audience'])
def test_replay_requires_exact_healthy_acceptance(tmp_path,monkeypatch,fault):
    c,op,bundle=prepare(tmp_path,sequence=2)
    c['spec']['authorityDomain']='agent-runtime'
    c['spec']['provenance'].update(repository=REPOSITORY,workflow=WORKFLOW,environment=ENVIRONMENT,audience=AUDIENCE,signer=SIGNER)
    archive,manifest=compile_bundle(c,rendered());bundle.write_bytes(archive)
    op['contractDigest']=digest(canonical(c))
    op['bundle'].update(reference='oci://ghcr.io/8iops/agent-gitops-release/demo',digest=digest(archive),payloadDigest=digest(archive),signer=SIGNER)
    op['github'].update(replay_provenance(c))
    op['previousApprovedDigest']=digest(archive)
    state=dict(releaseId='demo',sequence=1,healthyDigest=digest(archive),appliedDigest=digest(archive),payloadDigest=digest(archive),bundleReference=op['bundle']['reference'],inventoryDigest=op['inventoryDigest'])
    if fault=='missing':state=None;op['sequence']=1
    elif fault=='unhealthy':state['healthyDigest']='sha256:'+'0'*64
    elif fault=='blocked':state['blocked']=True
    elif fault=='digest':op['bundle']['digest']='sha256:'+'0'*64
    elif fault=='reference':op['bundle']['reference']='oci://registry.example/attacker'
    elif fault=='inventory':state['inventoryDigest']='sha256:'+'0'*64
    elif fault=='force':op['forceConflictObjects']=['apps/Deployment/demo/demo']
    elif fault=='rollback':op['action']='rollback'
    elif fault=='actual-audience':monkeypatch.setenv('EXECUTOR_AUDIENCE',AUDIENCE)
    store=SimpleNamespace(result=lambda _:None,state=lambda:state)
    if fault:
        with pytest.raises((executor.Rejected,ValueError)):executor.Executor(now=lambda:NOW).validate(c,op,bundle,store)
    else:assert executor.Executor(now=lambda:NOW).validate(c,op,bundle,store)[0]['releaseId']=='demo'

def test_matrix_and_workflow_have_no_publishing_inputs(monkeypatch):
    monkeypatch.chdir(ROOT)
    matrix=replay_matrix()
    assert len(matrix) == len({item["release-id"] for item in matrix})
    assert sum(item["release-id"] == "agent-runtime-exact-native-api-cors" for item in matrix) == 1
    assert sum(p['release-id']=='agent-runtime-exact-agent-custody-route' for p in matrix)==1
    assert sum(p['release-id']=='agent-runtime-exact-cube-network-activation' for p in matrix)==1
    assert any(item["release-id"] == "agent-runtime-exact-cube-egress-maintenance" for item in matrix)
    assert sum(p["release-id"] == "agent-runtime-exact-eighti-runtime" for p in matrix) == 1
    assert all(p['audience']==REPLAY_AUDIENCE for p in matrix)
    text=(ROOT/'.github/workflows/agent-runtime-reconcile.yml').read_text()
    workflow=yaml.safe_load(text)
    triggers=workflow.get('on',workflow.get(True))
    assert set(triggers['workflow_dispatch']['inputs']) == {'delivery_id', 'release_id'}
    assert set(triggers)=={'workflow_dispatch', 'schedule'}
    assert triggers['schedule']==[{'cron': '17 4 * * *'}]
    assert '--replay-only' in text and 'accepted-bundle' in text
    publisher=yaml.safe_load((ROOT/'.github/workflows/static-release.yml').read_text())
    assert publisher['jobs']['compile-sign']['environment'] == 'release-executor-agent-runtime'
    assert publisher['jobs']['runtime-dry-run']['environment'] == '${{ needs.validate.outputs.environment }}'
    assert publisher['jobs']['execute']['environment'] == '${{ needs.validate.outputs.environment }}'
    assert publisher['concurrency']['group']=='agent-runtime-static-release-${{ inputs.contract }}'
    assert publisher['jobs']['execute']['concurrency']==workflow['jobs']['reconcile']['concurrency']=={'group':'agent-runtime-runtime-write','queue':'max','cancel-in-progress':False}
    assert 'packages: write' not in text
    assert 'flux push' not in text and 'cosign sign' not in text and 'compile_' not in text


def test_scheduled_matrix_is_small_explicit_control_plane_scope(monkeypatch):
    monkeypatch.chdir(ROOT)
    scheduled = scheduled_replay_matrix()
    assert [entry['release-id'] for entry in scheduled] == [
        'agent-runtime-exact-api-conformance-runner-bootstrap',
        'agent-runtime-exact-catalog-runtime-manager',
        'agent-runtime-exact-tenant-api-manager',
        'agent-runtime-exact-tenant-provider-reconciler',
        'agent-runtime-tenant-crd-authority',
        'agent-runtime-toolhive-operator',
    ]
    assert all('-domain-' not in entry['release-id'] for entry in scheduled)


def test_exact_tenant_api_adopts_legacy_manager_without_scheduling_domain_writer():
    exact = yaml.safe_load((ROOT / 'contracts/agent-runtime-exact-tenant-api-manager.yaml').read_text())
    legacy = yaml.safe_load((ROOT / 'contracts/agent-runtime-domain-tenant-infrastructure.yaml').read_text())
    assert exact['spec']['authorization']['fieldManager'] == legacy['spec']['authorization']['fieldManager']
    scheduled = yaml.safe_load((ROOT / 'operations/releases/scheduled-reconcile.yaml').read_text())
    releases = scheduled['spec']['releases']
    assert 'agent-runtime-exact-tenant-api-manager' in releases
    assert 'agent-runtime-domain-tenant-infrastructure' not in releases
    package = yaml.safe_load((ROOT / 'releases/agent-runtime-exact-tenant-api-manager/kustomization.yaml').read_text())
    assert package['resources'] == ['tenant-api.yaml', 'tenant-platform-state.yaml', 'tenant-native-mcp.yaml', 'tenant-api-network-policy.yaml']
    assert exact['spec']['authorization']['objectNames'] == ['tenant-api', 'tenant-platform-state', 'tenant-native-mcp']


def test_blocked_reset_is_wired_only_to_execute_job():
    publisher = yaml.safe_load((ROOT / '.github/workflows/static-release.yml').read_text())
    dry_run = next(step['run'] for step in publisher['jobs']['runtime-dry-run']['steps']
                   if step.get('name') == 'Verify signed artifact and perform bounded server-side preflight')
    execute = next(step['run'] for step in publisher['jobs']['execute']['steps']
                   if step.get('name') == 'Pull signed digest, resume durable state and reconcile')
    assert 'reset_blocked' not in dry_run
    assert '--allow-blocked' in execute
    assert 'request_args+=(--action reset)' in execute


def test_static_release_has_exact_atlantic_execution_profile():
    assert EXECUTION_PROFILES == {
        're8ch': {'environment': ENVIRONMENT, 'audience': AUDIENCE},
        're8ch-atlantic': {
            'environment': 'release-executor-agent-runtime-atlantic',
            'audience': 'https://kube-api.re8ch.com/release-executor-networking-atlantic',
        },
    }
    workflow = (ROOT / '.github/workflows/static-release.yml').read_text()
    assert workflow.count('EXECUTOR_TOKEN="$token" python operations/releases/kube_endpoint.py') == 2
    assert workflow.count("TARGET_CLUSTER: '${{ needs.validate.outputs.cluster }}'") == 2


def test_replay_denials_check_subresources_instead_of_named_parent_objects():
    workflow = yaml.safe_load((ROOT / '.github/workflows/agent-runtime-reconcile.yml').read_text())
    step = next(s for s in workflow['jobs']['reconcile']['steps']
                if s.get('name') == 'Acquire exact OIDC identity and prove denials')
    for verb, resource, subresource in [('get', 'pods', 'log'), ('create', 'serviceaccounts', 'token')]:
        assert f'{verb} {resource} --subresource={subresource} -n "$TARGET_NAMESPACE"' in step['run']
        assert f'{verb} {resource}/{subresource}' not in step['run']
    assert 'check_access pod-log no' in step['run']
    assert 'check_access token-create no' in step['run']


@pytest.mark.parametrize('fault', ['none', 'secret', 'state', 'transport'])
def test_executor_review_rejects_grants_and_unknown_results(fault):
    import subprocess
    workflow = yaml.safe_load((ROOT / '.github/workflows/agent-runtime-reconcile.yml').read_text())
    step = next(s for s in workflow['jobs']['reconcile']['steps']
                if s.get('name') == 'Acquire exact OIDC identity and prove denials')
    checks = step['run'].split('failed=0', 1)[1].split('echo "KUBECONFIG=', 1)[0]
    stub = """
set -eu
TARGET_NAMESPACE=example
state_name=sample
failed=0
kubectl() {
  echo private >&2
  case "$fault:$3:$4" in
    transport:get:pods) echo no; return 2 ;;
    secret:get:secrets) echo yes; return 0 ;;
    state:patch:*) echo no; return 1 ;;
    *:patch:*) echo yes; return 0 ;;
    *) echo no; return 1 ;;
  esac
}
"""
    result = subprocess.run(['bash', '-c', 'fault=' + fault + '\n' + stub + checks],
                            text=True, capture_output=True)
    assert (result.returncode == 0) == (fault == 'none')
    assert 'private' not in result.stdout + result.stderr
    if fault != 'none':
        assert {'state': 'state-patch', 'secret': 'secret-read', 'transport': 'pod-log'}[fault] in result.stdout
