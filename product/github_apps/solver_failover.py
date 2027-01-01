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


def original(api, state, *, claim_oid=None, resumed=None):
    """Nothing but the unedited order and its automation label may follow the claim."""
    import owner_peer as peer
    route = "/issues/%d" % state["issue"]
    comments = list(q.pages(api, route + "/comments"))
    if not comments or comments[-1]["user"]["id"] != ACTIONS_ID:
        return None
    # The nomination and earlier discussion precede the claim. The solver could
    # read them, so none may have been edited since.
    if any(c["updated_at"] >= comments[-1]["created_at"] for c in comments[:-1]):
        return None
    events = list(q.pages(api, route + "/timeline"))
    claimed = [i for i, e in enumerate(events) if e.get("event") == "labeled"
               and (e.get("label") or {}).get("name") == queue.WORKING]
    if not claimed:
        return None
    events = events[claimed[-1]:]
    # GitHub may append a reference to the Issue URL in the new claim commit.
    # Only the post-CAS check knows its OID. Never ignore other activity.
    if (resumed and len(events) == 4 and events[-1].get("event") == "referenced"
            and (events[-1].get("actor") or {}).get("id") == ACTIONS_ID
            and events[-1].get("commit_id") == resumed):
        events.pop()
    if (claim_oid and len(events) == 3 and events[-1].get("event") == "referenced"
            and (events[-1].get("actor") or {}).get("id") == ACTIONS_ID
            and events[-1].get("commit_id") == claim_oid):
        events.pop()
    if (len(events) != 2 or [e["event"] for e in events] != ["labeled", "commented"]
            or events[0]["label"]["name"] != queue.WORKING
            or any((e.get("actor") or {}).get("id") != ACTIONS_ID for e in events)
            or events[1]["id"] != comments[-1]["id"] or events[1]["body"] != comments[-1]["body"]):
        return None
    try:
        order, solution, verdict = peer.read(comments, state)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        # Bad order evidence must not stall unrelated queue entries.
        return None
    if (not order or solution is not None or verdict is not None or
            set(order) != {"issue", "fence", "agent", "revision", "task"} |
            ({"history"} if "history_sha256" in state else set()) |
            ({"chooseEvidencePeer"} if order.get("chooseEvidencePeer") is True else set())):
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
    from .owner_identity import peer_for
    agent = peer_for(old["agent"])
    saved = dict(fields, state="unconfirmed", agent=agent, previous=old["oid"],
                 failover="solver_timeout", fence=secrets.token_hex(16),
                 expires=now + q.LEASE_SECONDS)
    if "history_sha256" in old:
        saved["history_sha256"] = old["history_sha256"]
    updated = dict(order, agent=agent, revision=saved["revision"], fence=saved["fence"])
    body = queue.coord_message.encode(queue.ORDER, updated)
    q.require(len(body.encode()) <= 65000)
    if q.head(api, n) != old["oid"] or not queue.acquire(api, slot, saved):
        return None
    state = q.advance(api, old, saved)
    if not state:
        return None
    # Lost response after either CAS stays fenced. Never retry a comment POST.
    q.require(queue.valid(api, state) and original(api, old, claim_oid=state["oid"]) == order
              and q.head(api, n) == state["oid"] and queue.slot(api)["fence"] == state["fence"]
              and int(time.time()) < min(state["expires"], old["expires"] + 86400))
    receipt = api("POST", q.ROOT + f"/issues/{n}/comments", {"body": body})
    q.require(receipt["user"]["login"] == "github-actions[bot]" and receipt["body"] == body)
    return state


# Reviewed failure in run 52211608729: the timeline assertion raised BEFORE
# calling POST. Missing comments alone never authorize replay of a transfer.
UNPOSTED = {("re8ch/id-1461281689", 35): "453252f3350abec627260de3ac5cd35966cc7723"}


def resume_unposted(api):
    if not any(scope == q.SCOPE for scope, _ in UNPOSTED):
        return None
    q.require_trusted_workflow()
    if os.getenv("OWNER_PEER") != "1" or os.getenv("GITHUB_REF_PROTECTED") != "true":
        return None
    slot = queue.slot(api)
    if not slot:
        return None
    n = slot["issue"]
    oid = UNPOSTED.get((q.SCOPE, n))
    if not oid or q.head(api, n) != oid:
        return None
    current = q.status(api, n)
    now = int(time.time())
    if (current["oid"] != oid or current["fence"] != slot["fence"]
            or current["expires"] != slot["expires"] or current["state"] != "unconfirmed"
            or current.get("failover") != "solver_timeout" or not current.get("multi")
            or set(current).intersection({"consumed", "run", "handoff", "receipt", "resumed_from"})):
        return None
    parent = current["previous"]
    msg = api("GET", q.ROOT + "/git/commits/" + parent, None)["message"]
    q.require(msg.startswith(q.PREFIX))
    old = json.loads(msg[len(q.PREFIX):])
    order = original(api, old, claim_oid=oid)
    fresh = queue.review(api, n, True)
    if (not order or not fresh or fresh[1] != order["task"]
            or not 1500 <= now - old["expires"] < 86400
            or any(current.get(k) != v for k, v in fresh[0].items() if k != "revision")
            or current["revision"] == fresh[0]["revision"]
            or not allowed_base(api, current["revision"], fresh[0]["revision"])):
        return None
    saved = dict(current, resumed_from=oid, revision=fresh[0]["revision"], expires=now + q.LEASE_SECONDS)
    updated = dict(order, agent=current["agent"], revision=saved["revision"], fence=current["fence"])
    body = queue.coord_message.encode(queue.ORDER, updated)
    q.require(len(body.encode()) <= 65000)
    if not queue.acquire(api, slot, saved):
        return None
    state = q.advance(api, current, saved)
    if not state:
        return None
    q.require(queue.valid(api, state) and original(api, old, claim_oid=oid, resumed=state["oid"]) == order
              and q.head(api, n) == state["oid"] and queue.slot(api)["expires"] == state["expires"]
              and int(time.time()) < min(state["expires"], old["expires"] + 86400))
    response = api("POST", q.ROOT + f"/issues/{n}/comments", {"body": body})
    q.require(response["user"]["login"] == "github-actions[bot]" and response["body"] == body)
    return state


def refresh_base(api):
    """Issue a new fence to the same solver when main changed before any result."""
    import owner_peer as peer
    q.require_trusted_workflow()
    if (q.SCOPE == q.REPO or os.getenv("OWNER_PEER") != "1"
            or os.getenv("GITHUB_REF_PROTECTED") != "true"):
        return None
    slot = queue.slot(api)
    if not slot:
        return None
    n = slot["issue"]
    old = q.status(api, n)
    if (not old or old.get("multi") is not True or old["state"] != "unconfirmed"
            or old["fence"] != slot["fence"] or old["expires"] != slot["expires"]
            or old["revision"] == os.getenv("GITHUB_SHA") or old.get("round", 1) != 1
            or any(k in old for k in ("consumed", "run", "handoff", "receipt", "decision",
                                     "feedback_sha256", "failover"))):
        return None
    fresh = queue.review(api, n, True)
    if (not fresh or fresh[0]["revision"] != os.getenv("GITHUB_SHA")
            or any(old.get(k) != v for k, v in fresh[0].items() if k != "revision")):
        return None
    path = f"/issues/{n}/comments"
    order, solution, verdict = peer.read(q.pages(api, path), old)
    if not order or solution is not None or verdict is not None or order["task"] != fresh[1]:
        return None
    saved = dict(old, revision=fresh[0]["revision"], refreshed_from=old["oid"],
                 fence=secrets.token_hex(16), expires=int(time.time()) + q.LEASE_SECONDS)
    updated = dict(order, revision=saved["revision"], fence=saved["fence"])
    body = queue.coord_message.encode(queue.ORDER, updated)
    q.require(len(body.encode()) <= 65000)
    if q.head(api, n) != old["oid"] or not queue.acquire(api, slot, saved):
        return None
    state = q.advance(api, old, saved)
    if not state:
        return None
    q.require(queue.valid(api, state) and q.head(api, n) == state["oid"]
              and queue.slot(api)["fence"] == state["fence"]
              and peer.read(q.pages(api, path), old) == (order, None, None))
    receipt = api("POST", q.ROOT + path, {"body": body})
    q.require(receipt["user"]["login"] == "github-actions[bot]" and receipt["body"] == body)
    return state
