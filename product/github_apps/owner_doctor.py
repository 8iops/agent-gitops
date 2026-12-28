"""Read-only diagnosis of the current repository-bound owner claim.

Pass q.status and peer.read outputs. A decision is a hint, never a grant.
collect/revise must still revalidate live ownership and use the existing CAS.
A missing comment does not prove a failed POST. Never replay a model turn here.
"""
import hashlib
import json
import re
import time

from .owner_identity import WORKERS
AGENTS = set(WORKERS)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _run(state, run):
    if run is None:
        return None
    if str(run["id"]) != state["run"] or run.get("path") != ".github/workflows/owner-dispatch.yml":
        raise ValueError("unexpected workflow")
    if run["status"] != "completed":
        return "pending"
    return "success" if run.get("conclusion") == "success" else "failed"


def diagnose(state, order=None, solution=None, verdict=None, *, run=None,
             labels=(), verified_pr=False, now=None):
    """Return one reason per fence. No raw issue text or model response escapes."""
    key = None

    def result(reason, action="hold"):
        return dict(reason=reason, action=action, key=key)

    try:
        now = int(time.time()) if now is None else now
        attempt = state.get("round", 1)
        if (type(attempt) is not int or attempt not in (1, 2)
                or state["agent"] not in AGENTS or not re.fullmatch("[0-9a-f]{32}", state["fence"])
                or type(state["issue"]) is not int or state["issue"] <= 0
                or type(state["expires"]) is not int or type(now) not in (int, float)
                or not isinstance(state["url"], str)):
            return result("invalid_claim")
        key = _digest([state["url"], state["issue"], attempt, state["fence"]])
        if state["state"] == "complete":
            if verified_pr is not True or not re.fullmatch("[0-9a-f]{64}", state.get("receipt", "")):
                return result("delivery_unverified")
            if "agent:working" in labels:
                return result("stale_working_label", "remove_working")
            return result("complete", "wait")
        if state["state"] == "leased":
            if now >= state["expires"]:
                return result("lease_expired")
            return result("leased", "wait")
        if state["state"] != "unconfirmed" or state.get("multi") is not True:
            return result("unsupported_claim")
        if state.get("decision") == "deferred":
            if (not order or not solution or solution.get("changes") != [] or verdict or
                    state.get("consumed") != _digest(solution) or "run" in state):
                return result("incomplete_evidence")
            return result("deferred", "wait")
        expired = now >= state["expires"] + 1500
        consumed = "consumed" in state
        if consumed != ("run" in state) or (run is not None and not consumed):
            return result("run_mismatch")
        if order is None or solution is None or verdict is None:
            if consumed or (order is None and solution is not None) or verdict is not None:
                return result("incomplete_evidence")
            if order is None:
                if now >= state["expires"]:
                    return result("order_delivery_unknown")
                return result("dispatch_pending", "wait")
            if solution is None:
                return result("solver_timeout") if expired else result("awaiting_solver", "wait")
            return result("review_timeout") if expired else result("awaiting_review", "wait")

        if (any(order[k] != state[k] or verdict[k] != state[k] for k in ("agent", "issue", "fence"))
                or order["revision"] != state["revision"]
                or hashlib.sha256(order["task"].encode()).hexdigest() != state["task_sha256"]
                or verdict["reviewer"] not in AGENTS - {state["agent"]}
                or verdict["digest"] != _digest(solution)
                or not isinstance(solution.get("changes"), list) or not solution["changes"]
                or not verdict["review"]["notes"].strip()
                or type(verdict["review"]["approved"]) is not bool):
            return result("receipt_mismatch")
        if attempt == 2:
            if (_digest(order["feedback"]) != state["feedback_sha256"]
                    or order["feedback"]["solution"]["changes"] == solution["changes"]):
                return result("repeated_or_unbound_revision")
        approved = verdict["review"]["approved"]
        if not consumed:
            if expired:
                return result("receipt_expired")
            if not approved and (attempt == 2 or "failover" in state):
                return result("revision_rejected")
            return result("review_ready" if approved else "review_rejected", "collect")

        if state["consumed"] != _digest(dict(order=order, solution=solution, verdict=verdict)):
            return result("consumption_mismatch")
        status = _run(state, run)
        # A failed coordinator job after a rejection is one event, not two.
        if not approved:
            if attempt == 2 or "failover" in state:
                return result("revision_rejected")
            if now >= state["expires"] + 86400:
                return result("revision_expired")
            if status == "pending":
                return result("revision_pending", "wait")
            return result("review_rejected", "revise")
        if status == "failed":
            return result("ci_failed")
        if status == "success":
            return result("missing_delivery_receipt")
        if expired:
            return result("delivery_timeout")
        return result("delivery_pending", "wait")
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return result("invalid_evidence")
