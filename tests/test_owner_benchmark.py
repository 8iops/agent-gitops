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
                 user=dict(login="github-actions[bot]", type="Bot"),
                 body="8i-order-v1\n"+json.dumps(dict(meta, description=SECRET,
                                                       path=SECRET, first=1, last=5))),
            dict(id=2, created_at=b.stamp(T+70), updated_at=b.stamp(T+70),
                 user=dict(login="8i-agent[bot]", type="Bot"),
                 body="8i-result-v1\n"+json.dumps(dict(meta, edit=dict(
                     old=SECRET, new=SECRET+" changed", digest="2"*64))))]
        self.prs = [dict(number=20, created_at=b.stamp(T+130), head=dict(repo=dict(full_name=REPO),
                         sha=SHA), user=dict(login="github-actions[bot]"), draft=True,
                         merged_at=None, closed_at=None)]
        self.jobs = [dict(id=91, name="test_zenith", conclusion="success",
                          started_at=b.stamp(T+75), completed_at=b.stamp(T+111))]
        self.refs = [dict(ref="refs/heads/8i-claims/issue-17", object=dict(sha=SHA))]
        self.ready = []

    def __call__(self, route, **params):
        if route == "/commits":
            assert params["path"] == b.WORKFLOW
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
        if route == "/actions/runs/355":
            return dict(path=".github/workflows/owner-dispatch.yml", run_attempt=1)
        if route == "/actions/runs/355/jobs":
            return dict(jobs=self.jobs, total_count=len(self.jobs))
        raise AssertionError(route)


def test_redacted_end_to_end():
    records = Records()
    assert b.start_at(records, "") == T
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
