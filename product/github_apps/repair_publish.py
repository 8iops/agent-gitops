"""Publish a reviewed, tested patch from a trusted main-branch workflow.

The caller supplies the issue, agent, immutable base and patch digest from a
trusted dispatch record. Do not take these values from the model artifact.
The test job runs separately without secrets. Only the publishing step has a
short-lived single-repository Actions token. Run from a fresh checkout.
"""
import argparse
import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .installer import github_api
from .named_draft import description, public_summary

from .owner_queue import REPO, SCOPE, PROJECT, AGENTS
ROOT = '/repos/' + REPO
REPO_ID = 1435935941 if SCOPE == REPO else int(SCOPE.split('-')[-1])
BOT = 'github-actions[bot]'
ALLOWED = frozenset(('runtime/agent-town/bridge.py', 'tests/test_centurion_native.py'))
LIMIT = 512 * 1024


def allowed(path):
    if SCOPE == REPO:
        return path in ALLOWED
    if os.environ.get("OWNER_PEER") == "1":
        from owner_peer import allowed as permitted
    else:
        from owner_edits import permitted
    return permitted(SCOPE, path)


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


@dataclass(frozen=True)
class Job:
    issue: int
    agent: str
    base: str
    sha256: str

    def __post_init__(self):
        check(type(self.issue) is int and 0 < self.issue < 2**31, 'invalid issue')
        check(self.agent in AGENTS, 'unknown worker')
        check(re.fullmatch('[0-9a-f]{40}', self.base), 'invalid base')
        check(re.fullmatch('[0-9a-f]{64}', self.sha256), 'invalid digest')

    @property
    def branch(self):
        # One claim per issue, including attempts by the other worker.
        return f'8i/repair-{self.issue}'

    @property
    def title(self):
        return f'8i {self.agent} repair for #{self.issue}'


def prepare(job, patch):
    """Use a disposable index. No checkout, hooks, shell or execution of patch content."""
    check(0 < len(patch) <= LIMIT and hashlib.sha256(patch).hexdigest() == job.sha256,
          'patch size or digest mismatch')
    text = patch.decode('utf-8')
    check(text.startswith('diff --git ') and '\x00' not in text, 'expected a Git text diff')
    headers = [line for line in text.splitlines() if line.startswith('diff --git ')]
    paths = {m[1] for line in headers if (m := re.fullmatch(r'diff --git a/(\S+) b/\1', line)) and allowed(m[1])}
    check(len(paths) == len(headers) and paths, 'invalid, duplicate or unapproved path')
    check(not re.search(r'(?m)^(?:old mode|new mode|new file mode|deleted file mode|GIT binary patch|rename |copy )',
                        text), 'metadata changes are not accepted')
    with tempfile.TemporaryDirectory() as temp:
        env = dict(PATH=os.environ['PATH'], HOME=temp, GIT_CONFIG_NOSYSTEM='1',
                   GIT_INDEX_FILE=temp + '/index', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')
        def git(*args, data=None):
            return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], input=data,
                                  env=env, capture_output=True, check=True, timeout=30).stdout

        check(git('rev-parse', 'HEAD').decode().strip() == job.base, 'checkout drift')
        git('read-tree', job.base)
        git('apply', '--cached', '--whitespace=error-all', '-', data=patch)
        raw = git('diff-index', '--cached', '--no-renames', '--raw', '-z', job.base, '--').split(b'\0')
        check(len(raw) == 2 * len(paths) + 1 and not raw[-1], 'unexpected index changes')
        files = {}
        for i in range(0, len(raw)-1, 2):
            path = raw[i+1].decode()
            check(path in paths and path not in files and
                  re.fullmatch(rb':100644 100644 [0-9a-f]{40} [0-9a-f]{40} M', raw[i]),
                  'only modifications to approved ordinary files are permitted')
            content = git('cat-file', 'blob', ':' + path)
            check(0 < len(content) <= 2 * LIMIT and b'\0' not in content, 'invalid file size or encoding')
            content.decode('utf-8')
            files[path] = content
        return files


def publish(api, job, files):
    """Only accept files produced by prepare() in the same trusted process."""
    check(files and all(allowed(name) for name in files), 'unexpected paths')
    def get(path):
        return api('GET', ROOT + path, None)

    scope = api('GET', '/installation/repositories?per_page=2', None)
    check(scope['total_count'] == 1 and scope['repositories'][0]['id'] == REPO_ID,
          'expected single-repository delivery token')
    ref = '/git/ref/heads/' + job.branch
    def branch_sha():
        return get(ref)['object']['sha']

    def ready():
        check(get('/git/ref/heads/main')['object']['sha'] == job.base, 'main has advanced')
        issue = get('/issues/' + str(job.issue))
        if SCOPE != REPO and os.environ.get('OWNER_PEER') == '1':
            from . import multi_queue as mq
            state = mq.q.status(api, job.issue)
            check(mq.valid(api, state) and state['run'] == os.environ['GITHUB_RUN_ID']
                  and state['state'] == 'unconfirmed', 'stale owner order')
            return issue
        labels = {x['name'] for x in issue['labels']}
        check(issue['state'] == 'open' and 'pull_request' not in issue and
              {'8i:ready', 'agent:working', PROJECT} <= labels and
              not labels.intersection({'project:governance', 'project:other'}), 'issue not eligible')
        return issue

    ready()
    # A missing ref is the only reason to create one. Never reset a ref.
    try:
        head = branch_sha()
    except RuntimeError as exc:
        if str(exc) != 'GitHub GET failed (404)':
            raise
        api('POST', ROOT + '/git/refs', dict(ref='refs/heads/' + job.branch, sha=job.base))
        head = branch_sha()
    if head == job.base:
        ready()
        variables = dict(branch=dict(repositoryNameWithOwner=REPO, branchName=job.branch),
                         expectedHeadOid=job.base,
                         message=dict(headline=job.title, body='Reviewed patch SHA256 ' + job.sha256),
                         fileChanges=dict(additions=[
                             dict(path=name, contents=base64.b64encode(content).decode())
                             for name, content in sorted(files.items())]))
        query = ('mutation($input:CreateCommitOnBranchInput!) {createCommitOnBranch(input:$input)'
                 '{commit{oid}}}')
        result = api('POST', '/graphql', dict(query=query, variables=dict(input=variables)))
        check(not result.get('errors'), 'commit rejected')
        head = result['data']['createCommitOnBranch']['commit']['oid']
    check(re.fullmatch('[a-f0-9]{40}', head), 'bad head')
    commit = get('/commits/' + head)
    check(commit['sha'] == head and commit['commit']['verification']['verified'] is True and
          (commit.get('author') or {}).get('login') == BOT and
          commit['commit']['message'].strip() == job.title + '\n\nReviewed patch SHA256 ' + job.sha256 and
          [p['sha'] for p in commit['parents']] == [job.base], 'untrusted branch')
    expected = {path: hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
                for path, data in files.items()}
    check(len(commit['files']) == len(files) and
          {f['filename']: f['sha'] for f in commit['files'] if f['status'] == 'modified'} == expected,
          'published files differ from tested files')
    issue = ready()
    check(branch_sha() == head, 'branch drift')
    found = get('/pulls?state=all&head=' + REPO.split('/')[0] + ':' + job.branch + '&per_page=2')
    check(len(found) <= 1, 'duplicate PRs')
    if os.getenv("OWNER_CENTRAL") == "1":
        check(SCOPE != REPO and os.getenv("OWNER_PEER") == "1" and not found, "invalid central handoff")
        return dict(head=head)
    reference = 'Refs' if SCOPE != REPO and os.environ.get('OWNER_PEER') == '1' else 'Closes'
    body = description(job.issue, files, public_summary([issue['title']]), reference)
    if not found:
        pr = api('POST', ROOT + '/pulls', dict(head=job.branch, base='main', title=job.title,
                                             body=body, draft=True))
    else:
        pr = found[0]
    check(type(pr['number']) is int and pr['number'] > 0, 'invalid pull number')
    pr = get('/pulls/' + str(pr['number']))
    check(pr['body'] == body and pr['title'] == job.title and pr['state'] == 'open' and
          pr['head']['sha'] == head and pr['head']['ref'] == job.branch and
          pr['head']['repo']['id'] == REPO_ID and pr['base']['ref'] == 'main' and
          pr['base']['sha'] == job.base and pr['user']['login'] == BOT, 'PR drift')
    return dict(pr='https://github.com/' + REPO + '/pull/' + str(pr['number']), head=head)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--issue', type=int, required=True)
    parser.add_argument('--agent', required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--patch', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    token = os.environ.pop('DELIVERY_TOKEN', '')
    job = Job(args.issue, args.agent, args.base, args.sha256)
    check(args.patch.is_file() and not args.patch.is_symlink(), 'expected regular patch artifact')
    with args.patch.open('rb') as stream:
        files = prepare(job, stream.read(LIMIT+1))
    receipt = dict(files=sorted(files), sha256=job.sha256, base=job.base)
    if not args.check:
        check(token and os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('GITHUB_REPOSITORY') == REPO
              and os.getenv('GITHUB_REPOSITORY_ID') == str(REPO_ID) and os.getenv('GITHUB_SHA') == job.base
              and os.getenv('GITHUB_REF') == 'refs/heads/main' and os.getenv('GITHUB_REF_PROTECTED') == 'true'
              and (os.getenv('GITHUB_EVENT_NAME') in ('workflow_dispatch', 'schedule', 'issues', 'issue_comment') or
                 (SCOPE != REPO and os.getenv("OWNER_PEER") == "1" and os.getenv("GITHUB_EVENT_NAME") == "push")),
              'requires a trusted main workflow and dedicated delivery token')
        receipt.update(publish(github_api(token), job, files))
    print(json.dumps(receipt))
    return receipt


if __name__ == '__main__':
    main()
