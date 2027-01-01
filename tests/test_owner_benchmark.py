import json
from pathlib import Path

import pytest
import yaml
from product.github_apps import owner_benchmark as b


T = b.epoch("2026-12-01T10:00:00Z")
REPO = "example/product"
SHA = "c" * 40
SECRET = "private description and code must never be persisted"


class Records:
    def __init__(self):
        self.claim = dict(issue=17, agent="zenith", state="complete", revision=SHA,
                          fence="a"*32, approval="44", expires=T+300, consumed="6"*64,
                          run="355", receipt="b"*64)
        meta = {key: self.claim[key] for key in ("issue", "agent", "fence")}
        self.events = [
            dict(id=1, created_at=b.stamp(T+5), updated_at=b.stamp(T+5),
                 user=dict(login="github-actions[bot]", id=41898282, type="Bot"),
                 body="8i-order-v1\n"+json.dumps(dict(meta, description=SECRET,
                                                       path=SECRET, first=1, last=5))),
            dict(id=2, created_at=b.stamp(T+70), updated_at=b.stamp(T+70),
                 user=dict(login="zenith-of-8i[bot]", id=368899384, type="Bot"),
                 body="8i-result-v1\n"+json.dumps(dict(meta, edit=dict(
                     old=SECRET, new=SECRET+" changed", digest="2"*64))))]
        self.prs = [dict(number=20, created_at=b.stamp(T+130), head=dict(repo=dict(full_name=REPO),
                         sha=SHA), user=dict(login="github-actions[bot]"), draft=True,
                         merged_at=None, closed_at=None)]
        self.jobs = [dict(id=91, name="test_zenith", conclusion="success",
                          started_at=b.stamp(T+75), completed_at=b.stamp(T+111))]
        self.refs = [dict(ref="refs/heads/8i-claims/issue-17", object=dict(sha=SHA))]
        self.ready = []
        self.runs = []

    def __call__(self, route, **params):
        if route == "/commits":
            assert params["path"] == "product/github_apps/owner_identity.py"
            return [dict(commit=dict(committer=dict(date=b.stamp(t)))) for t in (T+1, T)]
        if route == "/git/matching-refs/heads/8i-claims/":
            return self.refs
        if route == "/git/commits/"+SHA:
            return dict(message=b.PREFIX+json.dumps(self.claim))
        if route == "/issues/17":
            return dict(body=SECRET)
        if route == "/issues/17/comments":
            return self.events
        if route == "/pulls":
            assert params["head"] == "example:8i/repair-17"
            return self.prs
        if route == "/issues":
            return self.ready
        if route == "/issues/18/events":
            return [dict(event="labeled", label=dict(name="8i:ready"), created_at=b.stamp(T))]
        if route == "/actions/runs":
            assert params["event"] == "pull_request" and params["head_sha"] == SHA
            assert params["status"] == "action_required" and params["per_page"] == 100
            start = (params["page"] - 1) * 100
            return dict(workflow_runs=self.runs[start:start + 100], total_count=len(self.runs))
        if route == "/actions/runs/355":
            return dict(path=".github/workflows/owner-dispatch.yml", run_attempt=1)
        if route == "/actions/runs/355/jobs":
            return dict(jobs=self.jobs, total_count=len(self.jobs))
        raise AssertionError(route)


def test_redacted_end_to_end():
    records = Records()
    assert b.start_at(records, "") == T
    assert b.start_at(records, b.stamp(T-3)) == T
    assert b.start_at(records, b.stamp(T+3)) == T+3
    snap = b.snapshot(records, REPO, T, T+131)
    assert SECRET not in json.dumps(snap)
    assert "a"*32 not in json.dumps(snap)
    assert not snap["alerts"]
    row, = snap["tasks"]
    assert row["seconds_to_pr"] == 130
    assert row["events"][0]["task"] == b.digest(SECRET)
    assert row["run"]["jobs"][0]["conclusion"] == "success"


def test_window():
    records = Records()
    assert b.snapshot(records, REPO, T, T-1) is None
    assert not b.snapshot(records, REPO, T, T+b.WINDOW-1)["terminal"]
    assert b.snapshot(records, REPO, T, T+b.WINDOW)["terminal"]
    assert b.snapshot(records, REPO, T, T+b.WINDOW+86400) is None
    assert not b.snapshot(records, REPO, T+1, T+2)["tasks"]


def test_detect_duplicate_and_failed_validation():
    records = Records()
    records.events.append(records.events[-1])
    records.prs.append(records.prs[-1])
    records.jobs[0]["conclusion"] = "failure"
    alerts = b.snapshot(records, REPO, T, T+200)["alerts"]
    assert {item["reason"] for item in alerts} == {
        "duplicate_dispatch_or_reply", "delivery_failed", "duplicate_pr"}


def test_untrusted_comments_do_not_count_as_receipts():
    records = Records()
    records.events[1]["user"]["login"] = "other[bot]"
    assert b.snapshot(records, REPO, T, T+160)["alerts"] == [
        dict(issue=17, reason="incomplete_delivery_evidence")]


def test_no_progress_and_no_claim():
    records = Records()
    records.claim["state"] = "unconfirmed"
    records.ready.append(dict(number=18, user=dict(login="Woomou"), assignees=[]))
    assert not b.snapshot(records, REPO, T, T+1799)["alerts"]
    assert b.snapshot(records, REPO, T, T+1800)["alerts"] == [
        dict(issue=17, reason="no_progress_30m"), dict(issue=18, reason="ready_without_claim_30m")]


def test_deny_out_of_scope_data():
    records = Records()
    records.claim["agent"] = SECRET
    with pytest.raises(ValueError, match="inconsistent"):
        b.snapshot(records, REPO, T, T+200)


def test_read_only_workflow():
    flow = yaml.safe_load(Path(b.WORKFLOW).read_text())
    assert set(flow["permissions"].values()) == {"read"}
    steps = flow["jobs"]["benchmark"]["steps"]
    assert steps[0]["with"]["persist-credentials"] is False
    assert steps[0]["with"]["ref"] == "${{ github.sha }}"
    assert steps[2]["if"] == "always()"
    assert steps[2]["with"]["retention-days"] >= 7


def multi_records(approved=True, reviewer="solaris", mismatch=False):
    records = Records()
    records.claim.update(multi=True, task_sha256=b.digest(SECRET))
    meta = {key: records.claim[key] for key in ("issue", "agent", "fence")}
    solution = dict(plan=[SECRET, SECRET+" next"], tokens=100,
                    changes=[dict(path=SECRET, old=SECRET, new=SECRET+" fixed")])
    hashed = b.digest(json.dumps(solution, sort_keys=True))
    rows = [("8i-multi-v1", dict(revision=SHA, task=SECRET)),
            ("8i-solution-v1", dict(solution=solution)),
            ("8i-review-v1", dict(reviewer=reviewer, digest="f"*64 if mismatch else hashed,
                                  review=dict(approved=approved, notes=SECRET, tokens=51)))]
    records.events = []
    for i, (marker, data) in enumerate(rows):
        when = b.stamp(T+10+i*30)
        records.events.append(dict(id=i+1, created_at=when, updated_at=when,
                                   user=dict(login=["github-actions[bot]", "zenith-of-8i[bot]", "solaris-of-8i[bot]"][i],
                                             id=[41898282, 368899384, 368899376][i], type="Bot"),
                                   body=marker+"\n"+json.dumps(dict(meta, **data))))
    records.jobs = [dict(records.jobs[0], id=91+i, name=name)
                    for i, name in enumerate(("coordinator", "test", "publish", "publish_zenith"))]
    return records


def multi_snapshot(records):
    snap = b.snapshot(records, REPO, T, T+150)
    assert SECRET not in json.dumps(snap) and "a"*32 not in json.dumps(snap)
    return snap["tasks"][0]


def test_multi_redaction_and_ordering():
    records = multi_records()
    records.events.reverse()
    row = multi_snapshot(records)
    assert row["multi"] and not row["alerts"]
    assert row["seconds_to_solution"] == row["seconds_to_review"] == 30
    assert row["tokens"] == 151
    assert [j["name"] for j in row["run"]["jobs"]] == ["coordinator", "test", "publish"]
    order, solution, review = row["events"]
    assert order["task"] == solution["plan"][0] == review["notes"] == b.digest(SECRET)
    assert solution["changes"][0]["before"] == b.digest(SECRET)
    assert solution["digest"] == review["digest"]
    assert review["reviewer"] == "solaris" and review["approved"]


@pytest.mark.parametrize("opts, reason", [
    (dict(approved=False), "review_rejected"),
    (dict(mismatch=True), "review_digest_mismatch"),
    (dict(reviewer="zenith"), "invalid_receipt"),
    (dict(reviewer=SECRET), "invalid_receipt"),
    (dict(approved="false"), "invalid_receipt"),
])
def test_multi_rejected_or_mismatched(opts, reason):
    row = multi_snapshot(multi_records(**opts))
    assert reason in row["alerts"]
    assert "incomplete_delivery_evidence" in row["alerts"]


def test_multi_duplicate_does_not_count_tokens_twice():
    records = multi_records()
    records.events.append(dict(records.events[1], id=4))
    records.events.append(dict(records.events[2], id=5))
    records.jobs[1]["conclusion"] = "failure"
    row = multi_snapshot(records)
    assert row["tokens"] == 151
    assert len(row["events"]) == 5
    assert row["alerts"].count("duplicate_dispatch_or_reply") == 1
    assert "delivery_failed" in row["alerts"]


def test_multi_stale_edited_and_spoofed_reviews():
    records = multi_records()
    review = records.events.pop()
    records.events.extend([dict(review, user={"login": "other[bot]", "type": "Bot"}),
                           dict(review, updated_at=b.stamp(T+71)),
                           dict(review, body=review["body"].replace("a"*32, "b"*32))])
    row = multi_snapshot(records)
    assert len(row["events"]) == 2
    assert row["alerts"] == ["incomplete_delivery_evidence"]


def test_multi_rejected_before_consumption():
    records = multi_records(approved=False)
    records.claim["state"] = "unconfirmed"
    del records.claim["consumed"]
    records.prs = []
    assert multi_snapshot(records)["alerts"] == ["review_rejected"]


def test_multi_repeated_pagination_is_not_an_extra_delivery():
    records = multi_records()
    records.events += records.events[:]
    row = multi_snapshot(records)
    assert row["tokens"] == 151 and not row["alerts"]
    assert len(row["events"]) == 3


def test_multi_unordered_receipts_cannot_create_negative_duration():
    records = multi_records()
    records.events[-1].update(created_at=b.stamp(T+1), updated_at=b.stamp(T+1))
    row = multi_snapshot(records)
    assert "receipt_out_of_order" in row["alerts"]
    assert "seconds_to_review" not in row


PREVIOUS = "7"*40


def second_attempt(approved=True):
    first = multi_records(approved=False)
    current = multi_records(approved=approved)
    first.claim.update(state="unconfirmed", round=1)
    for field in ("receipt", "consumed", "run"):
        del first.claim[field]
    current.claim.update(round=2, previous=PREVIOUS, fence="8"*32, expires=T+380)
    for event in current.events:
        when = b.stamp(b.epoch(event["created_at"]) + 80)
        event.update(id=event["id"]+10, created_at=when, updated_at=when,
                     body=event["body"].replace("a"*32, "8"*32))
    current.events = first.events + current.events
    current.prs[0]["created_at"] = b.stamp(T+210)

    def get(route, **params):
        if route == "/git/commits/" + PREVIOUS:
            return dict(sha=PREVIOUS, message=b.PREFIX + json.dumps(first.claim))
        return current(route, **params)
    return first, current, get


def test_second_attempt_resolves_first_rejection_and_sums_cost():
    first, _, get = second_attempt()
    del first.claim["round"]  # Existing first-round claims predate the new field.
    report = b.snapshot(get, REPO, T, T+220)
    assert not report["alerts"]
    row, = report["tasks"]
    prior = row["previous_attempt"]
    assert row["round"] == 2 and prior["round"] == 1
    assert prior["claim_commit"] == PREVIOUS and prior["outcome"] == "review_rejected"
    assert prior["events"][-1]["approved"] is False and row["events"][-1]["approved"] is True
    assert prior["seconds_to_verdict"] == 70 and row["seconds_to_retry"] == 80
    assert row["seconds_to_pr"] == 210 and row["attempt_seconds_to_pr"] == 130
    assert row["tokens"] == 302 and row["attempt_tokens"] == prior["tokens"] == 151
    assert SECRET not in json.dumps(report) and "8"*32 not in json.dumps(report)


def test_second_rejection_still_alerts():
    _, current, get = second_attempt(approved=False)
    current.claim["state"] = "unconfirmed"
    current.prs.clear()
    report = b.snapshot(get, REPO, T, T+220)
    assert report["alerts"] == [dict(issue=17, reason="review_rejected")]


@pytest.mark.parametrize("unsafe", [
    {"issue": 18}, {"agent": "solaris"}, {"fence": "8"*32}, {"round": 2},
    {"previous": PREVIOUS}, {"multi": False}, {"expires": T+550},
])
def test_invalid_prior_claim_cannot_be_linked(unsafe):
    first, _, get = second_attempt()
    first.claim.update(unsafe)
    with pytest.raises(ValueError, match="inconsistent"):
        b.snapshot(get, REPO, T, T+220)


def test_missing_prior_review_surfaces_evidence_gap():
    _, current, get = second_attempt()
    del current.events[2]
    assert b.snapshot(get, REPO, T, T+220)["alerts"] == [
        dict(issue=17, reason="invalid_previous_attempt")]


@pytest.mark.parametrize("notes, expected", [(SECRET, []), ("different", ["feedback_mismatch"])])
def test_only_prior_solution_and_review_notes_may_be_replayed(notes, expected):
    _, current, get = second_attempt()
    solution = json.loads(current.events[1]["body"].split("\n", 1)[1])["solution"]
    feedback = dict(solution=solution, notes=notes)
    current.claim["feedback_sha256"] = b.digest(json.dumps(feedback, sort_keys=True))
    order = current.events[3]
    marker, payload = order["body"].split("\n", 1)
    order["body"] = marker + "\n" + json.dumps(dict(json.loads(payload), feedback=feedback))
    report = b.snapshot(get, REPO, T, T+220)
    assert SECRET not in json.dumps(report)
    assert report["tasks"][0]["alerts"] == expected
    assert report["tasks"][0]["events"][0]["feedback_sha256"] == current.claim["feedback_sha256"]


def test_waiting_approval_grouped_by_open_pr_without_failure():
    records = Records()
    run = dict(id=111, head_sha=SHA, event="pull_request", conclusion="action_required",
               pull_requests=[dict(number=20)], name=SECRET)
    records.runs = [run] * 100 + [dict(run, id=108), dict(run, id=109, event="push"),
                                 dict(run, id=110, head_sha="d"*40),
                                 dict(run, id=112, pull_requests=[dict(number=22)]),
                                 dict(run, id=113, conclusion="success")]
    report = b.snapshot(records, REPO, T, T+200)
    assert report["waiting"] == [dict(issue=17, pr=20, head=SHA, reason="ci_approval_required",
                                      runs=[108, 111])]
    assert not report["alerts"] and SECRET not in json.dumps(report)
    records.prs[0]["closed_at"] = b.stamp(T+201)
    assert not b.snapshot(records, REPO, T, T+205)["waiting"]
    records.prs[0]["closed_at"] = None
    records.runs = []
    assert not b.snapshot(records, REPO, T, T+210)["waiting"]


def test_readable_messages_preserve_accounting():
    records = multi_records()
    for event in records.events:
        kind, blob = event["body"].split("\n", 1)
        event["body"] = b.coord_message.encode(kind, json.loads(blob))
    row = multi_snapshot(records)
    assert not row["alerts"] and row["tokens"] == 151
    assert row["events"][0]["sha256"] == b.digest(records.events[0]["body"])


def test_benchmark_starts_from_only_sparse_checkout(tmp_path):
    import shutil
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/owner-benchmark.yml").read_text())
    checkout = workflow["jobs"]["benchmark"]["steps"][0]["with"]
    assert checkout["sparse-checkout-cone-mode"] is False
    for relative in checkout["sparse-checkout"].splitlines():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / relative, target)
    subprocess.run([sys.executable, "-I", "-c",
                    "import runpy; runpy.run_path('product/github_apps/owner_benchmark.py')"],
                   cwd=tmp_path, check=True)
