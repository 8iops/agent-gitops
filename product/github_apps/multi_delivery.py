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
    tracked = set(paths)
    paths = {change['path'] for change in solution['changes']}
    q.require(paths and paths <= tracked and all(peer.allowed(q.SCOPE, p) for p in paths))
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
    if "evidencePeer" in solution:
        target = solution["evidencePeer"]
        q.require(target == "" or peer.identity.evidence_peer(state["agent"], solution) == target)
        record["evidencePeer"] = target
    saved = q.advance(api, state, record)
    q.require(saved and queue.acquire(api, old, dict(saved, expires=0)))
    q.require(q.head(api, state["issue"]) == saved["oid"])
    api("DELETE", f'{q.ROOT}/issues/{state["issue"]}/labels/agent%3Aworking', None)
    print(json.dumps(dict(issue=state["issue"], decision="deferred", tokens=solution["tokens"])))


def interest(issue, comment):
    """Parse the agent's choice without treating a listing or webhook as authority."""
    import coord_message
    from . import owner_identity as identity
    actor = next((a for a in identity.WORKERS if identity.worker(comment.get("user"), a)), None)
    if not actor or "pull_request" in issue or type(comment.get("id")) is not int:
        return None
    body = coord_message.decode(comment.get("body") or "")
    if not body.startswith("8i-interest-v1\n"):
        return None
    try:
        choice = json.loads(body.split("\n", 1)[1], object_pairs_hook=peer._unique)
    except (ValueError, RecursionError):
        return None
    number = issue["number"]
    if (not isinstance(choice, dict) or type(choice.get("issue")) is not int or choice["issue"] != number
            or type(choice.get("tokens")) is not int or choice["tokens"] < 0
            or not isinstance(choice.get("task"), str)):
        return None
    if "evidence" in choice:
        if not isinstance(choice["evidence"], str) or len(choice["evidence"]) != 64:
            return None
        return actor, number, choice["task"], choice["evidence"]
    return actor, number, choice["task"]


def nomination(api, event):
    issue = event.get("issue") or {}
    comment = event.get("comment") or {}
    if event.get("action") != "created":
        return None
    choice = interest(issue, comment)
    if not choice:
        return None
    number = issue["number"]
    q.require(issue["html_url"] == q.valid_issue(number))
    current = api("GET", q.ROOT + "/issues/comments/" + str(comment["id"]), None)
    if (current.get("id") != comment["id"] or current["body"] != comment["body"]
            or not current.get("created_at") or current["created_at"] != current.get("updated_at")
            or current["issue_url"] != "https://api.github.com" + q.ROOT + "/issues/" + str(number)
            or interest(issue, current) != choice):
        return None
    return choice


def recover_nominations(api):
    """Idle only. Deliver existing decisions lost while another Issue held the slot.

    An agent's unchanged choice suppresses repeat inference at the worker.
    Carry that same choice through normal dispatch, including its claim CAS.
    Rejected or superseded nominations must not starve the rest of the inbox.
    """
    from .owner_history import examples
    from owner_worker import reply_key
    backlog = []
    for issue in q.pages(api, "/issues", state="open"):
        if not issue.get("comments") or (issue.get("user") or {}).get("type") != "User":
            continue
        task = queue.task_for(issue)
        if not task:
            continue
        number = issue["number"]
        expected = hashlib.sha256(task.encode()).hexdigest()
        previous = q.status(api, number)
        if previous and (previous.get("decision") != "deferred" or previous.get("task_sha256") != expected):
            continue
        rows = list(q.pages(api, f"/issues/{number}/comments"))
        evidence = reply_key(previous, rows, issue) if previous else None
        if previous and not evidence:
            continue
        for row in rows:
            choice = interest(issue, row)
            if (not choice or choice[2] != expected or row.get("created_at") != row.get("updated_at")
                    or (choice[3] if len(choice) == 4 else None) != evidence
                    or previous and choice[0] != previous["agent"]):
                continue
            backlog.append((row["id"], issue, row))

    # Compare nomination times, not repository listing order. Every successful
    # claim leaves the backlog even when the original event was cancelled.
    seen = set()
    for _, issue, row in sorted(backlog, key=lambda entry: entry[0]):
        number = issue["number"]
        if number in seen:
            continue
        try:
            choice = nomination(api, dict(action="created", issue=issue, comment=row))
        except RuntimeError as exc:
            if str(exc) != "GitHub GET failed (404)":
                raise
            continue
        if not choice:
            continue
        seen.add(number)
        state = queue.dispatch(api, *choice, history=examples)
        if state:
            return state
    return None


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
            state = recover_nominations(api)
            print(json.dumps(dict(recovered=state and state["issue"])))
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
