import hashlib
import json

import pytest

from product.github_apps.owner_doctor import diagnose


def digest(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def sample(approved=True, attempt=1, consumed=False):
    meta = dict(agent="zenith", issue=5, fence="a"*32)
    order = dict(meta, revision="b"*40, task="private task")
    state = dict(meta, url="https://github.com/example/repo/issues/5", revision=order["revision"],
                 expires=1000, state="unconfirmed", multi=True, round=attempt,
                 task_sha256=hashlib.sha256(order["task"].encode()).hexdigest())
    if attempt == 2:
        order["feedback"] = dict(solution=dict(changes=[dict(new="first")]), notes="prior feedback")
        state["feedback_sha256"] = digest(order["feedback"])
    solution = dict(plan=["plan"], changes=[dict(new="second")], tokens=10)
    verdict = dict(meta, digest=digest(solution), reviewer="solaris",
                   review=dict(approved=approved, notes="private review", tokens=12))
    if consumed:
        state.update(consumed=digest(dict(order=order, solution=solution, verdict=verdict)), run="22")
    return state, order, solution, verdict


RUN = dict(id=22, status="completed", conclusion="failure", path=".github/workflows/owner-dispatch.yml")


@pytest.mark.parametrize("n,early,late", [
    (1,"dispatch_pending","order_delivery_unknown"),
    (2,"awaiting_solver","solver_timeout"),
    (3,"awaiting_review","review_timeout"),
])
def test_no_speculative_resend(n, early, late):
    args = sample()[:n]
    assert diagnose(*args, now=900)["reason"] == early
    assert diagnose(*args, now=2500)["reason"] == late
    assert diagnose(*args, now=2500)["action"] == "hold"


def test_missing_trigger_no_rebilling():
    args = sample()
    a = diagnose(*args, now=1000)
    assert a["action"] == "collect" and a["reason"] == "review_ready"
    assert "private" not in str(a)
    assert diagnose(*args, now=1001) == a
    assert diagnose(*args, now=2500)["action"] == "hold"
    b = diagnose(*sample(consumed=True), now=1000)
    assert b["key"] == a["key"] and b["action"] == "wait"
    assert diagnose(*sample(attempt=2), now=1000)["key"] != a["key"]


@pytest.mark.parametrize("run,reason", [
    (RUN,"ci_failed"), (dict(RUN,conclusion="cancelled"),"ci_failed"),
    (dict(RUN,conclusion="success"),"missing_delivery_receipt"),
    (dict(RUN,id=21),"invalid_evidence"), (dict(RUN,path="other"),"invalid_evidence"),
    (None,"delivery_timeout"),
])
def test_consumed_failures_never_replay(run, reason):
    result = diagnose(*sample(consumed=True), run=run, now=2600)
    assert result["action"] == "hold" and result["reason"] == reason


def test_one_explicit_rejection():
    assert diagnose(*sample(False),now=900)["action"] == "collect"
    a = sample(False,consumed=True)
    res = diagnose(*a,run=RUN,now=1300)
    assert res["reason"] == "review_rejected" and res["action"] == "revise"
    assert diagnose(*a,run=dict(RUN,status="in_progress"),now=1300)["action"] == "wait"
    assert diagnose(*a,now=87400)["action"] == "hold"
    for consumed in (False, True):
        assert diagnose(*sample(False,2,consumed),now=1000)["action"] == "hold"


@pytest.mark.parametrize("break_binding", [
    lambda s,o,p,v: o.update(task="new task"),
    lambda s,o,p,v: o.update(fence="new fence"),
    lambda s,o,p,v: v.update(agent="solaris"),
    lambda s,o,p,v: v.update(reviewer="zenith"),
    lambda s,o,p,v: v.update(reviewer="other"),
    lambda s,o,p,v: v["review"].update(approved=1),
    lambda s,o,p,v: v["review"].update(notes=" "),
    lambda s,o,p,v: p.update(changes=[]),
    lambda s,o,p,v: s.update(round=3),
    lambda s,o,p,v: s.update(run="22"),
])
def test_invalid_receipts_fail_closed(break_binding):
    args = sample()
    break_binding(*args)
    assert diagnose(*args, now=1000)["action"] == "hold"


def test_no_repeated_candidate():
    state, order, solution, verdict = sample(attempt=2)
    order["feedback"]["solution"]["changes"] = solution["changes"]
    state["feedback_sha256"] = digest(order["feedback"])
    assert diagnose(state, order, solution, verdict, now=900)["action"] == "hold"


def test_no_double_counting_or_unverified_cleanup():
    claim = dict(sample()[0],state="complete",receipt="f"*64)
    labels = ["agent:working"]
    assert diagnose(claim,labels=labels)["action"] == "hold"
    assert diagnose(claim,labels=labels,verified_pr=True)["action"] == "remove_working"
    assert diagnose(claim,verified_pr=True)["action"] == "wait"
    assert diagnose(claim,labels=labels,verified_pr=1)["action"] == "hold"
    claim.pop("multi")
    assert diagnose(claim,labels=labels,verified_pr=True)["action"] == "remove_working"


@pytest.mark.parametrize("consumed", [True, False])
def test_transfer_has_no_additional_revision(consumed):
    args = sample(approved=False, consumed=consumed)
    args[0].update(failover="solver_timeout", previous="c"*40)
    result = diagnose(*args, now=1100)
    assert result["reason"] == "revision_rejected" and result["action"] == "hold"


def test_deferred_decision_is_not_a_failed_run():
    state, order, solution, _ = sample()
    solution["changes"] = []
    state.update(decision="deferred", consumed=digest(solution))
    assert diagnose(state, order, solution)["reason"] == "deferred"
    solution["plan"] = ["changed"]
    assert diagnose(state, order, solution)["action"] == "hold"
