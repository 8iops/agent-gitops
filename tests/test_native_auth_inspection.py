import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
SPEC = importlib.util.spec_from_file_location('native_auth_inspection', ROOT / 'operations/releases/inspect_native_auth.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_auth_diagnosis_emits_categories_without_raw_tokens_or_identity():
    raw = '\n'.join([
        'error invalid audience for token eyJprivate.jwt.signature user=user@example.test',
        'error token has invalid number of segments',
        'error expired token personal-id',
        'info authentication successful',
    ])
    result = MODULE.classify_auth_failures(raw)
    assert result['categories']['audience'] == 1
    assert result['categories']['token_format'] == 1
    assert result['categories']['expired'] == 1
    encoded = json.dumps(result)
    for private in ['eyJprivate', 'user@example.test', 'personal-id']:
        assert private not in encoded


def test_inspection_is_fixed_scope_read_only_and_preserves_permission_failure(monkeypatch):
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        class Result:
            returncode = 1
            stdout = ''
            stderr = 'Forbidden'
        return Result()
    monkeypatch.setattr(MODULE.subprocess, 'run', run)
    result = MODULE.inspect()
    assert result['logReadAllowed'] is False
    assert result['issuerReadAllowed'] is False
    assert result['logReadStatus'] == 'forbidden'
    assert 'inconclusive' in result['diagnosis']
    assert len(calls) == 2
    assert all(argv[-2:] == ['-n', 'toolhive-system'] for argv in calls)
    assert calls[0][2:5] == ['get', 'mcpoidcconfig', 're8ch-native-issuer']
    assert calls[1][2:4] == ['logs', 'deployment/re8ch-native']


def test_inspection_guard_rejects_write_flags_and_other_targets():
    import os
    import subprocess
    import sys
    import yaml
    workflow = yaml.safe_load((ROOT / '.github/workflows/static-release.yml').read_text())
    step = next(s for s in workflow['jobs']['validate']['steps'] if s.get('name') == 'Validate read-only native inspection')
    code = step['run'].split("python - <<'PYINSPECT'\n", 1)[1].split('\nPYINSPECT', 1)[0]
    base = dict(os.environ, INSPECT='true', CONTRACT='contracts/agent-runtime-domain-toolhive-system.yaml', EXECUTE='false', DRY_RUN='false', FORCE='false')
    assert subprocess.run([sys.executable, '-'], input=code, text=True, env=base, capture_output=True).returncode == 0
    for override in [{'EXECUTE': 'true'}, {'DRY_RUN': 'true'}, {'FORCE': 'true'}, {'CONTRACT': 'contracts/agent-runtime-exact-tenant-api-manager.yaml'}]:
        assert subprocess.run([sys.executable, '-'], input=code, text=True, env=dict(base, **override), capture_output=True).returncode != 0


def test_denied_audits_are_reported_without_inventing_a_token_failure():
    result = MODULE.classify_auth_failures('{"level":"AUDIT","outcome":"denied","type":"http_request","subjects":{"user":"private-user"}}')
    assert result['deniedAuditEvents']['http_request'] == 1
    assert not any(result['categories'].values())
    assert 'private-user' not in json.dumps(result)
