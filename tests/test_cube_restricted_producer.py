import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow():
    return yaml.load((ROOT / '.github/workflows/cube-restricted-runtime-image.yml').read_text(), Loader=yaml.BaseLoader)


def test_product_source_and_builder_are_immutable_references():
    lock = json.loads((ROOT / 'operations/cube-recovery/restricted-egress/qualification-source.json').read_text())
    assert lock['repository'] == 'Woomou/CubeSandbox'
    assert lock['revision'] == '1a6331f024cfbad16a47abe29f0286c09c42e163'
    assert lock['builder'] == 'ghcr.io/tencentcloud/cubesandbox-builder@sha256:a1d575ace2cc75671828aeeedd2d284ca8479e678015da66d76c9176e0c9e920'
    assert not (ROOT / 'network-agent').exists()


def test_qualification_executes_linux_boundaries_without_publish_credentials():
    w = workflow()
    assert w['permissions'] == {'contents': 'read'}
    job = w['jobs']['qualify']
    assert job['if'] == "github.event_name == 'pull_request'"
    assert 'environment' not in job and 'permissions' not in job
    script = next(s['run'] for s in job['steps'] if s.get('name') == 'Linux BPF, reconciliation, TLS policy and rollback tests')
    for check in ('--privileged', 'RE8CH_REQUIRE_BPF_TEST=1', 'go test ./...', 'go test ./internal/cubeegress ./internal/service', 'strict_https_match.lua', 'native_route_idempotency.sh'):
        assert check in script


def test_publish_requires_main_protected_environment_and_same_qualification_bytes():
    job = workflow()['jobs']['publish']
    assert job['if'] == "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'"
    assert job['environment'] == 're8ch-agent-town'
    proof = next(s['run'] for s in job['steps'] if s.get('name') == 'Verify prior qualification rather than repeat tests')
    for guard in ("run['repository']['full_name']", "run['conclusion']=='success'", "run['path']==workflow", "v['sourceLockSHA256']", "v['workflowSHA256']"):
        assert guard in proof
    assert not any('go test' in s.get('run', '') for s in job['steps'])
    assert any(s.get('uses', '').startswith('actions/attest-build-provenance@') for s in job['steps'])
