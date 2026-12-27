"""Opt-in receipt for a separate, least-privilege GitHub App draft publisher."""
import hashlib
import os
import re

from . import owner_queue as q

APP = "re8ch-enterprise-delivery[bot]"
APP_USER = 354557845


def record(api, state, job, head):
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
    saved = q.advance(api, state, dict(state, handoff=data))
    q.require(saved and saved["handoff"] == data and q.head(api, job.issue) == saved["oid"])
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="ascii") as out:
        print("receipt=8i-receipt-v1", job.issue, head, job.sha256, state["fence"], file=out)


def matches(state, pr):
    h = state["handoff"]
    n, agent = state["issue"], state["agent"]
    body = (f"Refs #{n}\n\nWorker: {agent}\n\nBase: `{state['revision']}`\n\n"
            f"Patch SHA256: `{h['digest']}`\n\nReceipt: {state['run']}/{h['attempt']}")
    return (pr["user"]["login"] == APP and pr["user"]["id"] == APP_USER
            and pr["head"]["sha"] == h["head"] and pr["base"]["repo"]["full_name"] == q.REPO
            and pr["title"] == f"8i {agent} repair for #{n}" and pr["body"] == body
            and state["receipt"] == h["digest"])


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
        if not pr or not pr["draft"] or pr["state"] != "open":
            print("Waiting for matching central draft", n)
            continue
        q.require(q.head(api, n) == state["oid"])
        q.require(q.advance(api, state, candidate))
        print("Verified central draft", n, pr["number"])
