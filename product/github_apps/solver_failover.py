"""One fenced solver transfer. Never replay an ambiguous comment or model result."""
import json
import os
import secrets
import time

from . import multi_queue as queue
from . import owner_queue as q
from .owner_doctor import diagnose

WORKFLOW = ".github/workflows/owner-dispatch.yml"
ACTIONS_ID = 41898282


def original(api, state):
    """Only the single unedited order and its automation label may exist."""
    import owner_peer as peer
    route = "/issues/%d" % state["issue"]
    comments = list(q.pages(api, route + "/comments"))
    if len(comments) != 1 or comments[0]["user"]["id"] != ACTIONS_ID:
        return None
    events = list(q.pages(api, route + "/timeline"))
    if (len(events) != 2 or [e["event"] for e in events] != ["labeled", "commented"]
            or events[0]["label"]["name"] != queue.WORKING
            or any((e.get("actor") or {}).get("id") != ACTIONS_ID for e in events)
            or events[1]["id"] != comments[0]["id"] or events[1]["body"] != comments[0]["body"]):
        return None
    try:
        order, solution, verdict = peer.read(comments, state)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        # Bad order evidence must not stall unrelated queue entries.
        return None
    if (not order or solution is not None or verdict is not None or
            set(order) != {"issue", "fence", "agent", "revision", "task"} |
            ({"history"} if "history_sha256" in state else set())):
        return None
    return order


def allowed_base(api, old, base):
    if base != os.environ.get("GITHUB_SHA"):
        return False
    if base == old:
        return True
    comparison = api("GET", q.ROOT + "/compare/" + old + "..." + base, None)
    files = comparison.get("files", [])
    return (comparison["status"] == "ahead" and len(files) == 1
            and files[0]["filename"] == WORKFLOW and files[0]["status"] == "modified"
            and not files[0].get("previous_filename"))


def transfer(api):
    q.require_trusted_workflow()
    if (q.SCOPE == q.REPO or os.getenv("OWNER_PEER") != "1" or
            os.getenv("GITHUB_REF_PROTECTED") != "true"):
        return None
    slot = queue.slot(api)
    now = int(time.time())
    if not slot or not 1500 <= now - slot["expires"] < 86400:
        return None
    old = q.status(api, slot["issue"])
    if (not old or old.get("multi") is not True or old["state"] != "unconfirmed"
            or old["fence"] != slot["fence"] or old["expires"] != slot["expires"]
            or old.get("round", 1) != 1 or any(k in old for k in (
                "consumed", "consumed_at", "run", "previous", "feedback_sha256", "failover",
                "handoff", "receipt", "solution", "verdict")) or queue.active(api)):
        return None
    order = original(api, old)
    if not order or diagnose(old, order, now=now)["reason"] != "solver_timeout":
        return None
    n = old["issue"]
    fresh = queue.review(api, n, True)
    if not fresh or order["task"] != fresh[1]:
        return None
    fields = fresh[0]
    if (any(old.get(k) != v for k, v in fields.items() if k != "revision")
            or not allowed_base(api, old["revision"], fields["revision"])):
        return None
    agent, = (a for a in q.AGENTS if a != old["agent"])
    saved = dict(fields, state="unconfirmed", agent=agent, previous=old["oid"],
                 failover="solver_timeout", fence=secrets.token_hex(16),
                 expires=now + q.LEASE_SECONDS)
    if "history_sha256" in old:
        saved["history_sha256"] = old["history_sha256"]
    updated = dict(order, agent=agent, revision=saved["revision"], fence=saved["fence"])
    body = queue.ORDER + json.dumps(updated, ensure_ascii=False, separators=(",", ":"))
    q.require(len(body.encode()) <= 65000)
    if q.head(api, n) != old["oid"] or not queue.acquire(api, slot, saved):
        return None
    state = q.advance(api, old, saved)
    if not state:
        return None
    # Lost response after either CAS stays fenced. Never retry a comment POST.
    q.require(queue.valid(api, state) and original(api, old) == order
              and q.head(api, n) == state["oid"] and queue.slot(api)["fence"] == state["fence"]
              and int(time.time()) < min(state["expires"], old["expires"] + 86400))
    receipt = api("POST", q.ROOT + f"/issues/{n}/comments", {"body": body})
    q.require(receipt["user"]["login"] == "github-actions[bot]" and receipt["body"] == body)
    return state
