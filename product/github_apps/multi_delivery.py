"""Trusted orchestration only. Run candidate code on a different hosted runner."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from . import owner_queue as q
from . import multi_queue as queue
from . import repair_publish as pub
from .installer import github_api
from .owner_dispatch import consume
from .owner_delivery import main as publish

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime/agent-town'))
import owner_peer as peer


def prepare(result, agent, revision):
    order, solution, verdict = (result[k] for k in ('order', 'solution', 'verdict'))
    q.require(order['agent'] == agent and order['revision'] == revision)
    q.require(all(order[k] == verdict[k] for k in ('issue', 'agent', 'fence')))
    peer.validate_review(order, solution, verdict)
    peer.distinct(order, solution)
    paths = subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0')
    paths = peer.context(q.SCOPE, paths, order['task'])
    q.require(all(Path(p).is_file() and not Path(p).is_symlink() for p in paths))
    sources = {p: Path(p).read_bytes().decode() for p in paths}
    changed = peer.checked(sources, solution)
    try:
        for path, data in changed.items():
            Path(path).write_bytes(data.encode())
        patch = subprocess.check_output(['git', 'diff', '--no-ext-diff', '--', *sorted(changed)])
    finally:
        for path in changed:
            Path(path).write_bytes(sources[path].encode())
    job = pub.Job(order['issue'], agent, revision, hashlib.sha256(patch).hexdigest())
    q.require(pub.prepare(job, patch) == {k:v.encode() for k,v in changed.items()})
    return job, patch


def defer(api, state, solution):
    """Retain the claim fence without reporting a delivery or retrying the same work."""
    q.require(peer.model.deferred(solution) and queue.valid(api, state))
    old = queue.slot(api)
    q.require(old and old["issue"] == state["issue"] and old["fence"] == state["fence"])
    record = dict(state, decision="deferred", consumed=peer.digest(solution))
    saved = q.advance(api, state, record)
    q.require(saved and queue.acquire(api, old, dict(saved, expires=0)))
    q.require(q.head(api, state["issue"]) == saved["oid"])
    api("DELETE", f'{q.ROOT}/issues/{state["issue"]}/labels/agent%3Aworking', None)
    print(json.dumps(dict(issue=state["issue"], decision="deferred", tokens=solution["tokens"])))


def nomination(api, event):
    from . import owner_identity as identity
    comment = event.get("comment") or {}
    issue = event.get("issue") or {}
    number = issue.get("number")
    actor = next((a for a in identity.WORKERS if identity.worker(comment.get("user"), a)), None)
    if (not actor or event.get("action") != "created" or "pull_request" in issue
            or not (comment.get("body") or "").startswith("8i-interest-v1\n")):
        return None
    url = q.valid_issue(number)
    q.require(issue["html_url"] == url and type(comment["id"]) is int)
    current = api("GET", q.ROOT + "/issues/comments/" + str(comment["id"]), None)
    if (not identity.worker(current["user"], actor) or current["body"] != comment["body"]
            or current["created_at"] != current["updated_at"]
            or current["issue_url"] != "https://api.github.com" + q.ROOT + "/issues/" + str(number)):
        return None
    choice = json.loads(current["body"].split("\n", 1)[1])
    q.require(choice["issue"] == number and type(choice["tokens"]) is int and choice["tokens"] >= 0)
    if "evidence" in choice:
        q.require(isinstance(choice["evidence"], str) and len(choice["evidence"]) == 64)
        return actor, number, choice["task"], choice["evidence"]
    return actor, number, choice["task"]


def coordinate(api):
    q.require_trusted_workflow()
    q.require(q.SCOPE != q.REPO and not Path('result.json').exists())
    if os.getenv("OWNER_CENTRAL") == "1":
        from .owner_handoff import collect
        collect(api)
    from .solver_failover import resume_unposted
    if resume_unposted(api):
        print("Reconciled one verified pre-publication interruption")
        return
    from .solver_failover import refresh_base
    if refresh_base(api):
        print("Reissued unfinished work against the current main revision")
        return
    state = queue.pending(api)
    if not state:
        from .solver_failover import transfer
        if transfer(api):
            print('One solver timeout transferred')
            return
        from .peer_revision import revise
        if revise(api):
            print('One corrective attempt dispatched')
            return
        if os.getenv("GITHUB_EVENT_NAME") != "issue_comment":
            return
        choice = nomination(api, json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()))
        if not choice:
            return
        from .owner_history import examples
        state = queue.dispatch(api, *choice, history=examples)
        print('selected', state and state['issue'])
        return
    q.require(queue.valid(api, state))
    rows = q.pages(api, '/issues/%d/comments' % state['issue'])
    order, solution, verdict = peer.read(rows, state)
    if order and not verdict and peer.model.deferred(solution):
        return defer(api, state, solution)
    from .owner_doctor import diagnose
    diagnosis = diagnose(state, order, solution, verdict)
    print(json.dumps(diagnosis))
    if diagnosis["action"] == "hold":
        print("::warning::Claim held for inspection: " + diagnosis["reason"])
        return
    if not verdict:
        print('awaiting peer', state['issue'])
        return
    result = dict(order=order, solution=solution, verdict=verdict)
    q.require(consume(api, state, result))
    if verdict['review']['approved'] is False and state.get('round', 1) == 1 and 'failover' not in state:
        from .peer_revision import revise
        q.require(revise(api))
        print('Peer requested changes, one corrective attempt dispatched')
        return
    q.require(verdict['review']['approved'] is True)
    job, patch = prepare(result, state['agent'], os.environ['GITHUB_SHA'])
    with Path('result.json').open('x') as stream:
        json.dump(result, stream)
    Path('repair.patch').write_bytes(patch)
    with open(os.environ['GITHUB_OUTPUT'], 'a') as stream:
        print('digest=' + job.sha256, file=stream)


if __name__ == '__main__':
    if sys.argv[1:] == ['coordinate']:
        coordinate(github_api(os.environ.pop('GH_TOKEN')))
    else:
        q.require(sys.argv[1:] == ['publish'])
        result = json.loads(Path('result.json').read_bytes())
        sys.argv = ['deliver', result['order']['agent'], 'publish']
        publish()
