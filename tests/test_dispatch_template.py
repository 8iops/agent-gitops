"""The fleet dispatch template is pinned after replacing only the repository guard."""
import base64
import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'product/github_apps/templates/owner-dispatch.yml.in'


def test_template_registration(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'runtime/agent-town'))
    import owner_edits
    import owner_wake

    def validate(content):
        blob = hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()
        def get(path):
            assert path == '/contents/.github/workflows/owner-dispatch.yml?ref=main'
            return dict(sha=blob, content=base64.b64encode(content).decode())
        assert owner_wake.workflow_pin('Example/repo.A_B', 44, get) == blob

    template = TEMPLATE.read_bytes()
    assert template.count(b'@repository@') == 1
    valid = template.replace(b'@repository@', b'Example/repo.A_B')
    validate(valid)
    for altered in (template, valid.replace(b'Example/', b'other/'),
                    valid.replace(b'bash .github/owner/ci.sh', b'true'),
                    valid.replace(b'contents: read', b'contents: write'),
                    valid.replace(b' && github.ref_protected', b'')):
        with pytest.raises(owner_edits.Rejected):
            validate(altered)


def test_test_script_runs_only_in_isolated_job():
    text = TEMPLATE.read_text()
    assert text.count('bash .github/owner/ci.sh') == 1
    test = text.split('\n  test:\n')[1].split('\n  publish:\n')[0]
    assert 'bash .github/owner/ci.sh' in test and 'persist-credentials: false' in test
    assert 'contents: read' in test and 'write' not in test
    assert not any(key in test for key in ('github.token', 'secrets.', 'GH_TOKEN', 'DELIVERY_TOKEN'))
    assert 'github.ref_protected' in text and 'schedule:' not in text
    assert 'needs: [coordinator, test]' in text
    assert 'TESTED_DIGEST:' in text and 'sha256sum -c -' in test
    assert 'git apply --whitespace=error-all repair.patch' in test


@pytest.mark.parametrize('default', ['main', 'master', 'ops/bootstrap'])
def test_dynamic_template_checks_current_default(monkeypatch, default):
    from urllib.parse import quote
    monkeypatch.syspath_prepend(str(ROOT / 'runtime/agent-town'))
    import owner_edits
    import owner_wake
    text = TEMPLATE.with_name('owner-dispatch-default.yml.in').read_text()
    assert text.count('Preserve workflow failure evidence') == 5
    assert text.count('github.event.repository.default_branch') == 2
    assert text.count('github.ref_protected') == 1
    assert 'OWNER_DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}' in text
    assert "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)" in text
    assert 'refs/heads/main' not in text and 'branches: [main]' not in text
    assert 'bash .github/owner/ci.sh' in text
    assert 'needs: [coordinator, test]' in text
    assert 'secrets.' not in text

    def validate(content):
        data = content.replace('@repository@', 'Example/service').encode()
        blob = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()

        def get(path):
            assert path == '/contents/.github/workflows/owner-dispatch.yml?ref=' + quote(default, safe='')
            return dict(sha=blob, content=base64.b64encode(data).decode())

        assert owner_wake.workflow_pin('Example/service', 44, get, default) == blob

    validate(text)
    for change in (text.replace('github.ref_protected', 'true'),
                   text.replace('github.event.repository.default_branch', 'github.ref_name'),
                   text.replace('bash .github/owner/ci.sh', 'true')):
        with pytest.raises(owner_edits.Rejected):
            validate(change)
