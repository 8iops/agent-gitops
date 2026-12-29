import base64
import hashlib
from pathlib import Path
import subprocess
import sys

import pytest
from product.github_apps import repair_publish as pub


def digest(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    def git(*args):
        return subprocess.check_output(['git', *args])
    git('init', '-q')
    git('config', 'user.name', 'Local Test')
    git('config', 'user.email', 'test@example.org')
    git('config', 'commit.gpgsign', 'false')
    git('config', 'core.autocrlf', 'false')
    git('config', 'core.filemode', 'true')
    for name in pub.ALLOWED | {'.github/workflows/forbidden.yml'}:
        file = Path(name)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b'old\n')
    git('add', '.')
    git('commit', '-qm', 'base')
    base = git('rev-parse', 'HEAD').decode().strip()
    src = Path('runtime/agent-town/bridge.py')
    src.write_bytes(b'new\n')
    return git, base, src


def test_disposable_index_does_not_modify_workspace(repo, monkeypatch):
    git, base, src = repo
    patch = git('diff')
    src.write_bytes(b'unrelated\n')
    before = git('diff')
    real = subprocess.run
    monkeypatch.setenv('DELIVERY_TOKEN', 'do-not-pass')
    def safe(*args, **kwargs):
        assert 'DELIVERY_TOKEN' not in kwargs['env']
        return real(*args, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(pub.subprocess, 'run', safe)
        files = pub.prepare(pub.Job(123, 'zenith', base, digest(patch)), patch)
    assert files == {str(src): b'new\n'}
    assert before == git('diff') and not git('diff', '--cached')


@pytest.mark.parametrize('invalid', ['digest', 'base', 'workflow', 'binary', 'mode', 'link', 'delete',
                                    'rename', 'empty', 'oversized', 'duplicate', 'header'])
def test_reject_untrusted_patch(repo, invalid):
    git, base, src = repo
    if invalid == 'mode':
        src.chmod(0o755)
    if invalid in ('delete', 'link'):
        src.unlink()
        if invalid == 'link':
            src.symlink_to('/dev/null')
    if invalid == 'binary':
        src.write_bytes(b'bad\0')
    if invalid == 'workflow':
        Path('.github/workflows/forbidden.yml').write_bytes(b'bad\n')
    patch = git('diff', '--binary')
    if invalid == 'empty':
        patch = b''
    if invalid == 'oversized':
        patch += b'a' * pub.LIMIT
    if invalid == 'duplicate':
        patch += patch
    if invalid == 'header':
        patch = patch.replace(b'+++ b/runtime/agent-town/bridge.py', b'+++ b/../outside')
    if invalid == 'rename':
        patch += b'rename from some-file\n'
    job = pub.Job(123, 'solaris', 'a'*40 if invalid == 'base' else base,
                  '0'*64 if invalid == 'digest' else digest(patch))
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        pub.prepare(job, patch)


def test_cli_without_token(repo, monkeypatch, capsys):
    git, base, _ = repo
    patch = git('diff')
    Path('input.patch').write_bytes(patch)
    args = ['publish', '--issue', '12', '--agent', 'zenith', '--base', base,
            '--patch', 'input.patch', '--sha256', digest(patch)]
    monkeypatch.delenv('DELIVERY_TOKEN', raising=False)
    monkeypatch.setattr(sys, 'argv', args + ['--check'])
    pub.main()
    assert digest(patch) in capsys.readouterr().out
    monkeypatch.setattr(sys, 'argv', args)
    with pytest.raises(ValueError, match='trusted main'):
        pub.main()


@pytest.fixture
def published():
    job = pub.Job(123, 'solaris', 'a'*40, 'b'*64)
    files = {'tests/test_centurion_native.py': b'new\n'}
    state = dict(ref=None, pr=None, commit=None, writes=[], scope=1, main=job.base,
                 labels=['8i:ready', 'agent:working', 'project:runtime'])
    def api(method, path, body):
        if method == 'POST':
            state['writes'].append(path)
        if path == '/installation/repositories?per_page=2':
            return dict(total_count=state['scope'], repositories=[dict(id=pub.REPO_ID)])
        if path == pub.ROOT + '/git/ref/heads/main':
            return {'object': {'sha': state['main']}}
        if path == pub.ROOT + '/issues/123':
            return dict(state='open', title='Handle an empty response.', labels=[dict(name=x) for x in state['labels']])
        if path == pub.ROOT + '/git/ref/heads/' + job.branch:
            if not state['ref']:
                raise RuntimeError('GitHub GET failed (404)')
            return {'object': {'sha': state['ref']}}
        if method == 'POST' and path == pub.ROOT + '/git/refs':
            assert body == dict(ref='refs/heads/8i/repair-123', sha=job.base)
            state['ref'] = body['sha']
            return {}
        if method == 'POST' and path == '/graphql':
            value = body['variables']['input']
            assert value['expectedHeadOid'] == job.base == state['ref']
            assert value['branch'] == dict(repositoryNameWithOwner=pub.REPO, branchName=job.branch)
            assert {f['path']: base64.b64decode(f['contents']) for f in value['fileChanges']['additions']} == files
            head = state['ref'] = 'c'*40
            state['commit'] = dict(sha=head, author=dict(login=pub.BOT), parents=[dict(sha=job.base)],
                commit=dict(message=job.title+'\n\n'+value['message']['body'], verification=dict(verified=True)),
                files=[dict(filename=next(iter(files)), status='modified', sha=hashlib.sha1(b'blob 4\0new\n').hexdigest())])
            return {'data': {'createCommitOnBranch': {'commit': {'oid': head}}}}
        if path == pub.ROOT + '/commits/' + 'c'*40:
            return state['commit']
        if path.startswith(pub.ROOT + '/pulls?state=all&head=8iops:'):
            return [state['pr']] if state['pr'] else []
        if method == 'POST' and path == pub.ROOT + '/pulls':
            assert body['head'] == job.branch and body['draft']
            assert body['body'] == ('Handle an empty response.\n\n'
                                    'Regression coverage in `tests/test_centurion_native.py`.\n\nCloses #123')
            state['pr'] = dict(title=body['title'], body=body['body'], number=46, state='open', user=dict(login=pub.BOT),
                               head=dict(ref=job.branch, sha=state['ref'], repo=dict(id=pub.REPO_ID)),
                               base=dict(ref='main', sha=job.base))
            return state['pr']
        if path == pub.ROOT + '/pulls/46':
            return state['pr']
        raise AssertionError(path)
    return api, job, files, state


def test_signed_commit_and_replay(published):
    api, job, files, state = published
    receipt = pub.publish(api, job, files)
    assert receipt['pr'].endswith('/pull/46')
    assert pub.publish(api, job, files) == receipt
    assert state['writes'] == [pub.ROOT+'/git/refs', '/graphql', pub.ROOT+'/pulls']


@pytest.mark.parametrize('drift', ['scope', 'main', 'labels', 'signature', 'closed', 'blob', 'agent'])
def test_publisher_fails_closed(published, drift):
    api, job, files, state = published
    if drift in ('signature', 'closed', 'blob', 'agent'):
        pub.publish(api, job, files)
        state['writes'].clear()
    if drift == 'scope':
        state['scope'] = 2
    elif drift == 'main':
        state['main'] = 'f'*40
    elif drift == 'labels':
        state['labels'].remove('agent:working')
    elif drift == 'signature':
        state['commit']['commit']['verification']['verified'] = False
    elif drift == 'closed':
        state['pr']['state'] = 'closed'
    elif drift == 'blob':
        state['commit']['files'][0]['sha'] = 'd'*40
    elif drift == 'agent':
        job = pub.Job(job.issue, 'zenith', job.base, job.sha256)
    with pytest.raises(ValueError):
        pub.publish(api, job, files)
    assert not state['writes']
