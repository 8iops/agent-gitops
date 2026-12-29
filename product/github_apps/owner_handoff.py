"""Opt-in receipt for a separate, least-privilege GitHub App draft publisher."""
import hashlib
import json
import os
import re
import time

from . import owner_queue as q
from .named_draft import binding, description, public_summary
from . import owner_identity as identity


def record(api, state, job, head, plan):
    q.require(q.SCOPE != q.REPO and os.getenv("OWNER_PEER") == "1"
              and os.getenv("OWNER_CENTRAL") == "1" and os.getenv("GITHUB_REF_PROTECTED") == "true")
    q.require(state["state"] == "unconfirmed" and state.get("multi") is True
              and state["issue"] == job.issue and state["agent"] == job.agent
              and state["revision"] == job.base == os.environ["GITHUB_SHA"]
              and state["run"] == os.environ["GITHUB_RUN_ID"]
              and re.fullmatch("[1-9][0-9]*", state["run"])
              and re.fullmatch("[a-f0-9]{64}", state["consumed"])
              and re.fullmatch("[a-f0-9]{32}", state["fence"])
              and re.fullmatch(q.HEX40, head)
              and job.sha256 == os.environ["TESTED_DIGEST"])
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    q.require(re.fullmatch("[1-9][0-9]*", attempt))
    data = dict(head=head, digest=job.sha256, attempt=attempt)
    q.require("handoff" not in state and q.head(api, job.issue) == state["oid"])
    claim = dict(state, handoff=data, summary=public_summary(plan))
    claim['binding'] = binding(claim)
    # Leave space for the optional confirmation and final receipt in the queue record.
    def fits():
        final = dict(claim, receipt=job.sha256, reconfirmed_at=int(time.time()))
        return len(q.PREFIX + json.dumps(final)) < 2000

    if not fits():
        claim['summary'] = ''
        claim['binding'] = binding(claim)
        q.require(fits())
    saved = q.advance(api, state, claim)
    q.require(saved and saved["handoff"] == data and q.head(api, job.issue) == saved["oid"])
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as out:
        print("receipt=8i-receipt-v1", job.issue, head, job.sha256, state["fence"], file=out)


def matches(state, pr, commit):
    h = state["handoff"]
    n, agent = state["issue"], state["agent"]
    if not state.get("binding") or state["binding"] != binding(state):
        return False
    body = description(n, (f["filename"] for f in commit["files"]), state["summary"])
    return (identity.worker(pr["user"], agent)
            and pr["head"]["sha"] == h["head"] and pr["base"]["repo"]["full_name"] == q.REPO
            and pr["title"] == f"8i {agent} repair for #{n}" and pr["body"] == body
            and state["receipt"] == h["digest"])


def reconfirm(api, state):
    """Revalidate delivery once, without renewing the lease or replaying work."""
    from . import multi_queue
    now = int(time.time())
    consumed = state.get("consumed_at")
    if ("reconfirmed_at" in state or type(consumed) is not int
            or not 1800 <= now - consumed < 5400
            or os.getenv("OWNER_CENTRAL") != "1" or os.getenv("GITHUB_REF_PROTECTED") != "true"
            or state["revision"] != os.getenv("GITHUB_SHA")):
        return
    n = state["issue"]
    branch = f"8i/repair-{n}"
    head = q.REPO.split("/")[0] + ":" + branch
    # A closed, superseded or non-matching PR still owns this branch.
    if api("GET", q.ROOT + "/pulls?state=all&head=" + head + "&per_page=2", None) != []:
        return
    try:
        current = api("GET", q.ROOT + "/git/ref/heads/" + branch, None)
    except RuntimeError as exc:
        if str(exc) == "GitHub GET failed (404)":
            return
        raise
    if (current["object"]["sha"] != state["handoff"]["head"] or not multi_queue.valid(api, state)
            or q.head(api, n) != state["oid"]):
        return
    saved = q.advance(api, state, dict(state, reconfirmed_at=now))
    if saved:
        print("Reconfirmed existing delivery receipt", n)


def collect(api):
    """Reconcile even after a delayed App response. No model replay or new PR."""
    from .owner_reconcile import delivery
    q.require_trusted_workflow()
    q.require(q.SCOPE != q.REPO and os.getenv("OWNER_PEER") == "1")
    for issue in q.pages(api, "/issues", labels="agent:working", state="open"):
        if "pull_request" in issue or issue["assignees"] or issue["locked"]:
            continue
        n = issue["number"]
        state = q.status(api, n)
        if not state or state["state"] != "unconfirmed" or not state.get("handoff"):
            continue
        h = state["handoff"]
        text = issue["title"] + "\n\n" + (issue["body"] or "")
        if (state.get("multi") is not True or hashlib.sha256(text.encode()).hexdigest() != state["task_sha256"]
                or not re.fullmatch("[a-f0-9]{64}", h["digest"])):
            print("::warning::Changed claim", n)
            continue
        candidate = dict(state, receipt=h["digest"], state="complete")
        pr = delivery(api, candidate)
        if not pr:
            reconfirm(api, state)
            continue
        # Reviewers may have marked this exact draft ready before our next scan.
        if type(pr.get("draft")) is not bool or pr["state"] != "open":
            continue
        q.require(q.head(api, n) == state["oid"])
        q.require(q.advance(api, state, candidate))
        print("Verified central pull request", n, pr["number"])
