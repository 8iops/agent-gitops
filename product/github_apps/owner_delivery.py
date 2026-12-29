"""Reproduce the same patch independently before isolated tests and publication."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from . import owner_queue as queue
from . import repair_publish as publisher
from .installer import github_api

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime/agent-town'))
from owner_edits import Grant, permitted, validate


def prepare(result, agent, revision):
    order = result['order']
    path = order['path']
    queue.require(permitted(queue.SCOPE, path) and order['agent'] == agent and order['revision'] == revision)
    file = Path(path)
    source = file.read_bytes()
    grant = Grant(order['fence'], 'centurion-' + agent, queue.SCOPE, revision, path,
                  hashlib.sha256(source).hexdigest(), order['first'], order['last'])
    content = validate(grant, source, json.dumps(result['edit'], ensure_ascii=False).encode())
    try:
        file.write_bytes(content)
        patch = subprocess.check_output(['git', 'diff', '--no-ext-diff', '--', path])
    finally:
        file.write_bytes(source)
    job = publisher.Job(order['issue'], agent, revision, hashlib.sha256(patch).hexdigest())
    files = publisher.prepare(job, patch)
    queue.require(files == {path: content})
    return job, patch


def main():
    result = json.loads(Path('result.json').read_bytes())
    if 'solution' in result:
        from .multi_delivery import prepare as build
    else:
        build = prepare
    job, patch = build(result, sys.argv[1], os.environ['GITHUB_SHA'])
    if sys.argv[2] == 'stage':
        Path('repair.patch').write_bytes(patch)
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            print('digest=' + job.sha256, file=out)
        return
    queue.require(sys.argv[2] == 'publish' and job.sha256 == os.environ['TESTED_DIGEST'])
    api = github_api(os.environ['DELIVERY_TOKEN'])
    state = queue.status(api, job.issue)
    order = result['order']
    queue.require(state.get('consumed') == hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
                  and state.get('run') == os.environ['GITHUB_RUN_ID'])
    queue.require(state['state'] == 'unconfirmed' and all(
        state[k] == order[k] for k in ('agent', 'revision', 'fence', 'issue')))
    Path('repair.patch').write_bytes(patch)
    sys.argv = ['publish', '--issue', str(job.issue), '--agent', job.agent,
                '--base', job.base, '--patch', 'repair.patch', '--sha256', job.sha256]
    # Publisher checks the signed commit and exact PR before releasing the fence.
    published = publisher.main()
    if os.getenv("OWNER_CENTRAL") == "1":
        from .owner_handoff import record
        record(api, state, job, published["head"], result["solution"]["plan"])
        return
    queue.require(queue.finish(api, job.agent, job.issue, order['fence'], job.sha256)['finished'])


if __name__ == '__main__':
    main()
