"""Read-only seven-day audit of this repository's R640 repair queue.

No issue bodies, source, prompts, patches, logs, or bearer credentials are
persisted here. Stable GitHub IDs and content hashes link back to the originals
under the repository's own access policy. A hash is not a backup of a body.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import owner_identity as identity
sys.path.append(str(Path(__file__).resolve().parents[2] / "runtime/agent-town"))
import coord_message

WINDOW = 7 * 86400
PENDING = 1800
AGENTS = identity.WORKERS
WORKFLOW = ".github/workflows/owner-benchmark.yml"
PREFIX = "8i owner queue v1\n"


def require(ok):
    if not ok:
        raise ValueError("missing or inconsistent benchmark evidence")


def epoch(value):
    instant = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(instant.tzinfo)
    return int(instant.timestamp())


def stamp(seconds):
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def number(value):
    require(type(value) is int and 0 < value < 2**63)
    return value


def hex_id(value, length=40):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{%d}" % length, value))
    return value


def pages(get, route, **params):
    for page in range(1, 101):
        rows = get(route, page=page, per_page=100, **params)
        require(isinstance(rows, list))
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError("incomplete benchmark pagination")


def start_at(get, configured):
    commits = list(pages(get, "/commits", path="product/github_apps/owner_identity.py"))
    require(commits)
    cutover = epoch(commits[-1]["commit"]["committer"]["date"])
    return max(cutover, epoch(configured)) if configured else cutover


MULTI = {
    "8i-multi-v1": "order",
    "8i-solution-v1": "solution",
    "8i-review-v1": "review",
}


def token_count(value):
    require(type(value) is int and 0 <= value < 2**63)
    return value


def multi_event(kind, obj, claim):
    if kind == "order":
        require(obj["revision"] == claim["revision"])
        task = digest(obj["task"])
        require(task == claim.get("task_sha256", task))
        item = dict(kind=kind, task=task)
        if claim.get("round") == 2 and "feedback_sha256" in claim:
            feedback = obj["feedback"]
            require(set(feedback) == {"solution", "notes"})
            checksum = digest(json.dumps(feedback, sort_keys=True))
            require(checksum == hex_id(claim["feedback_sha256"], 64))
            item.update(feedback_sha256=checksum, notes=digest(feedback["notes"]),
                        solution=digest(json.dumps(feedback["solution"], sort_keys=True)))
        return item
    if kind == "solution":
        solution = obj["solution"]
        plan, changes = solution["plan"], solution["changes"]
        require(isinstance(plan, list) and plan and isinstance(changes, list) and changes)
        return dict(kind=kind, digest=digest(json.dumps(solution, sort_keys=True)),
                    tokens=token_count(solution["tokens"]), plan=[digest(step) for step in plan],
                    changes=[dict(path=digest(c["path"]), before=digest(c["old"]),
                                  after=digest(c["new"])) for c in changes])
    review = obj["review"]
    require(obj["reviewer"] in AGENTS and obj["reviewer"] != claim["agent"]
            and type(review["approved"]) is bool)
    return dict(kind=kind, reviewer=obj["reviewer"], digest=hex_id(obj["digest"], 64),
                approved=review["approved"], notes=digest(review["notes"]),
                tokens=token_count(review["tokens"]))


def multi_events(get, claim):
    events = []
    seen = set()
    for row in pages(get, f'/issues/{number(claim["issue"])}/comments'):
        author = row.get("user") or {}
        body = row.get("body") or ""
        marker, sep, payload = coord_message.decode(body).partition("\n")
        kind = MULTI.get(marker)
        if kind == "order":
            if not identity.matches(author, identity.ACTIONS):
                continue
        elif kind == "solution":
            if not identity.worker(author, claim["agent"]):
                continue
        elif not identity.event_actor(author) or identity.worker(author, claim["agent"]):
            continue
        if not kind or not sep or author.get("type") != "Bot" or row["created_at"] != row["updated_at"]:
            continue
        event = dict(actor=author["login"], actor_id=author["id"], comment=number(row["id"]), time=epoch(row["created_at"]), sha256=digest(body))
        try:
            obj = json.loads(payload)
            if not isinstance(obj, dict) or any(obj.get(k) != claim[k] for k in ("issue", "agent", "fence")):
                continue
            event.update(multi_event(kind, obj, claim))
        except (AttributeError, TypeError, ValueError, KeyError, RecursionError):
            # Never echo private data, including malformed reply contents.
            event.update(kind="invalid")
        # Pagination can repeat one comment. A new comment with identical
        # content is a distinct delivery and must still raise an alert.
        key = (event["comment"], event["sha256"])
        if key not in seen:
            seen.add(key)
            events.append(event)
    return sorted(events, key=lambda item: (item["time"], item["comment"]))


def summarize_multi(row):
    alerts = row["alerts"]
    unique = {}
    for event in row["events"]:
        kind = event["kind"]
        if kind == "invalid":
            if "invalid_receipt" not in alerts:
                alerts.append("invalid_receipt")
            continue
        if kind in unique:
            if "duplicate_dispatch_or_reply" not in alerts:
                alerts.append("duplicate_dispatch_or_reply")
            continue
        unique[kind] = event
    # Retain every observation for audit, count at most one turn per role.
    row["tokens"] = sum(e.get("tokens", 0) for e in unique.values())
    order, solution, review = (unique.get(k) for k in ("order", "solution", "review"))
    if (solution or review) and not order:
        alerts.append("missing_order")
    if solution:
        if any(c["before"] == c["after"] for c in solution["changes"]):
            alerts.append("unchanged_result")
        if order and order["time"] <= solution["time"]:
            row["seconds_to_solution"] = solution["time"] - order["time"]
    if review:
        if not solution or review["digest"] != solution["digest"]:
            alerts.append("review_digest_mismatch")
        elif solution["time"] <= review["time"]:
            row["seconds_to_review"] = review["time"] - solution["time"]
    if any(e["kind"] == "review" and not e["approved"] for e in row["events"]):
        alerts.append("review_rejected")
    if list(unique) != [k for k in ("order", "solution", "review") if k in unique]:
        alerts.append("receipt_out_of_order")
    return bool(order and solution and review and review["approved"] and not alerts)


def collect_events(get, claim):
    if claim.get("multi") is True:
        return multi_events(get, claim)
    issue = number(claim["issue"])
    events = []
    for row in pages(get, f"/issues/{issue}/comments"):
        author = row.get("user") or {}
        if author.get("type") != "Bot" or row["created_at"] != row["updated_at"]:
            continue
        marker = ("8i-order-v1" if identity.matches(author, identity.ACTIONS)
                  else "8i-result-v1" if identity.worker(author, claim["agent"]) else None)
        body = row.get("body") or ""
        if not marker or not body.startswith(marker + "\n"):
            continue
        obj = json.loads(body.split("\n", 1)[1])
        if any(obj.get(k) != claim[k] for k in ("issue", "agent", "fence")):
            continue
        item = dict(comment=number(row["id"]), time=epoch(row["created_at"]), sha256=digest(body))
        if marker == "8i-order-v1":
            item.update(kind="order", task=digest(obj["description"]), path=digest(obj["path"]),
                        first=number(obj["first"]), last=number(obj["last"]))
        else:
            edit = obj["edit"]
            item.update(kind="result", before=digest(edit["old"]), after=digest(edit["new"]),
                        source=hex_id(edit["digest"], 64))
            if obj.get("tokens") is not None:
                item["tokens"] = number(obj["tokens"])
        events.append(item)
    return events


def run_evidence(get, run, agent, multi=False):
    run = number(int(run))
    info = get(f"/actions/runs/{run}")
    require(info["path"] == ".github/workflows/owner-dispatch.yml")
    jobs = get(f"/actions/runs/{run}/jobs", per_page=100)
    require(jobs["total_count"] == len(jobs["jobs"]))
    steps = []
    expected = (("coordinator", "test", "publish") if multi else
                (f"claim_{agent}", f"test_{agent}", f"publish_{agent}"))
    for job in jobs["jobs"]:
        if job["name"] not in expected:
            continue
        conclusion = job["conclusion"]
        require(conclusion in (None, "success", "failure", "cancelled", "skipped", "timed_out",
                               "action_required", "stale", "neutral", "startup_failure"))
        steps.append(dict(job=number(job["id"]), name=job["name"], conclusion=conclusion,
                          started=epoch(job["started_at"]) if job["started_at"] else None,
                          finished=epoch(job["completed_at"]) if job["completed_at"] else None))
    return dict(id=run, attempt=number(info["run_attempt"]), jobs=steps)


def previous_attempt(get, claim):
    """Replay exactly one earlier attempt. Never follow a chain of retries."""
    require(claim.get("multi") is True and claim.get("round") == 2)
    oid = hex_id(claim["previous"])
    commit = get("/git/commits/" + oid)
    require(commit.get("sha", oid) == oid and commit["message"].startswith(PREFIX))
    prior = json.loads(commit["message"][len(PREFIX):])
    require(prior.get("multi") is True and prior.get("round", 1) == 1 and "previous" not in prior
            and number(prior["issue"]) == claim["issue"] and prior["agent"] == claim["agent"]
            and hex_id(prior["fence"], 32) != claim["fence"])
    start = number(prior["expires"]) - 300
    require(start <= number(claim["expires"]) - 300)
    attempt = dict(round=1, claim_commit=oid, claimed=start, revision=hex_id(prior["revision"]),
                   fence=digest(prior["fence"]), events=multi_events(get, prior), alerts=[])
    summarize_multi(attempt)
    reviews = [e for e in attempt["events"] if e["kind"] == "review"]
    if reviews and reviews[0]["time"] >= start:
        attempt["seconds_to_verdict"] = reviews[0]["time"] - start
    return attempt


def report_claim(get, repo, claim, now):
    n = number(claim["issue"])
    agent = claim["agent"]
    state = claim["state"]
    require(agent in AGENTS and state in ("leased", "unconfirmed", "complete"))
    issue = get(f"/issues/{n}")
    events = collect_events(get, claim)
    orders = [e for e in events if e["kind"] == "order"]
    results = [e for e in events if e["kind"] == "result"]
    start = number(claim["expires"]) - 300
    row = dict(issue=n, issue_sha256=digest(issue.get("body") or ""), agent=agent,
               approval=number(int(claim["approval"])), fence=digest(hex_id(claim["fence"], 32)),
               revision=hex_id(claim["revision"]), status=state, claimed=start,
               events=events, alerts=[])
    alerts = row["alerts"]
    multi = claim.get("multi") is True
    if multi:
        row["multi"] = True
        delivered = summarize_multi(row)
        row["round"] = claim.get("round", 1)
        require(type(row["round"]) is int and row["round"] in (1, 2))
        if row["round"] == 2:
            prior = previous_attempt(get, claim)
            row["previous_attempt"] = prior
            row["attempt_tokens"] = row["tokens"]
            row["tokens"] += prior["tokens"]
            row["seconds_to_retry"] = start - prior["claimed"]
            # Preserve the first rejection as history. Only a complete,
            # digest-bound review can explain a second attempt.
            if prior["alerts"] == ["review_rejected"] and "seconds_to_verdict" in prior:
                prior["outcome"] = "review_rejected"
                prior["alerts"].clear()
                review = next(e for e in prior["events"] if e["kind"] == "review")
                if orders and "feedback_sha256" in claim and (
                        orders[0]["solution"] != review["digest"] or orders[0]["notes"] != review["notes"]):
                    alerts.append("feedback_mismatch")
            else:
                alerts.append("invalid_previous_attempt")
    else:
        delivered = bool(orders and results)
        if len(orders) > 1 or len(results) > 1:
            alerts.append("duplicate_dispatch_or_reply")
        if results and not orders:
            alerts.append("missing_order")
        if any(e["before"] == e["after"] for e in results):
            alerts.append("unchanged_result")
    if state != "complete" and now - start >= PENDING:
        alerts.append("no_progress_30m")
    if "consumed" in claim:
        row["consumed"] = hex_id(claim["consumed"], 64)
        row["run"] = run_evidence(get, claim["run"], agent, multi)
        if any(j["conclusion"] not in (None, "success", "skipped") for j in row["run"]["jobs"]):
            if "review_rejected" not in alerts:
                alerts.append("delivery_failed")
    if "no_progress_30m" in alerts and ({"review_rejected", "delivery_failed"} & set(alerts)):
        alerts.remove("no_progress_30m")
    prs = []
    for pr in pages(get, "/pulls", state="all", head=repo.split("/")[0] + f":8i/repair-{n}"):
        central = claim.get("handoff")
        if central:
            if (not identity.worker(pr["user"], agent)
                    or pr["head"]["sha"] != central["head"] or pr["head"]["ref"] != f"8i/repair-{n}"):
                continue
        elif pr["user"]["login"] != "github-actions[bot]":
            continue
        if pr["head"]["repo"]["full_name"] != repo:
            continue
        prs.append(dict(number=number(pr["number"]), created=epoch(pr["created_at"]),
                        head=hex_id(pr["head"]["sha"]), draft=bool(pr["draft"]),
                        merged=bool(pr["merged_at"]), closed=bool(pr["closed_at"])))
    row["prs"] = prs
    if state == "complete":
        row["patch"] = hex_id(claim["receipt"], 64)
        if not delivered or not prs:
            alerts.append("incomplete_delivery_evidence")
        if prs:
            row["seconds_to_pr"] = min(p["created"] for p in prs) - start
            if "previous_attempt" in row:
                row["attempt_seconds_to_pr"] = row["seconds_to_pr"]
                row["seconds_to_pr"] += row["seconds_to_retry"]
    if len(prs) > 1:
        alerts.append("duplicate_pr")
    return row


def approval_runs(get, pr):
    """An Actions gate on the delivered head is separate from delivery health."""
    ids = set()
    for page in range(1, 11):
        result = get("/actions/runs", event="pull_request", head_sha=pr["head"],
                     status="action_required", per_page=100, page=page)
        runs = result["workflow_runs"]
        require(isinstance(runs, list))
        for run in runs:
            if (run["head_sha"] == pr["head"] and run["event"] == "pull_request"
                    and run["conclusion"] == "action_required"
                    and any(link["number"] == pr["number"] for link in run["pull_requests"])):
                ids.add(number(run["id"]))
        if page * 100 >= result["total_count"]:
            return sorted(ids)
    raise ValueError("incomplete approval pagination")


def snapshot(get, repo, start, now):
    cutoff = start + WINDOW
    # Export a terminal snapshot for the first day after the window, then retire.
    if now < start or now >= cutoff + 86400:
        return None
    report = dict(schema="8i-owner-benchmark/v1", repository=repo, start=stamp(start),
                  until=stamp(cutoff), observed=stamp(now), terminal=now >= cutoff,
                  tasks=[], alerts=[], waiting=[])
    checked_prs = set()
    claimed = set()
    for ref in pages(get, "/git/matching-refs/heads/8i-claims/"):
        match = re.fullmatch("refs/heads/8i-claims/issue-([1-9][0-9]*)", ref["ref"])
        if not match:
            continue
        oid = hex_id(ref["object"]["sha"])
        commit = get("/git/commits/" + oid)
        require(commit["message"].startswith(PREFIX))
        claim = json.loads(commit["message"][len(PREFIX):])
        require(number(claim["issue"]) == int(match[1]))
        claimed.add(claim["issue"])
        if not start <= number(claim["expires"]) - 300 < cutoff:
            continue
        row = report_claim(get, repo, claim, now)
        row["claim_commit"] = oid
        report["tasks"].append(row)
        if row["status"] == "complete":
            for pr in row["prs"]:
                if pr["closed"] or pr["merged"] or pr["number"] in checked_prs:
                    continue
                checked_prs.add(pr["number"])
                runs = approval_runs(get, pr)
                if runs:
                    report["waiting"].append(dict(issue=row["issue"], pr=pr["number"],
                                                  head=pr["head"], reason="ci_approval_required",
                                                  runs=runs))
        report["alerts"].extend(dict(issue=claim["issue"], reason=r) for r in row["alerts"])
    for issue in pages(get, "/issues", state="open", labels="8i:ready"):
        if ("pull_request" in issue or issue["number"] in claimed
                or issue["user"]["login"] != "Woomou" or issue["assignees"]):
            continue
        times = [epoch(e["created_at"]) for e in pages(get, f'/issues/{number(issue["number"])}/events')
                 if e["event"] == "labeled" and e["label"]["name"] == "8i:ready"]
        if times and start <= max(times) < cutoff and now - max(times) >= PENDING:
            report["alerts"].append(dict(issue=issue["number"], reason="ready_without_claim_30m"))
    return report


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def reader(repo, token):
    require(re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repo))
    opener = build_opener(NoRedirect())

    def get(route, **query):
        request = Request("https://api.github.com/repos/" + repo + route + "?" + urlencode(query),
                          headers={"Authorization": "Bearer " + token,
                                   "Accept": "application/vnd.github+json"})
        with opener.open(request, timeout=20) as response:
            return json.load(response)

    return get


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    get = reader(repo, os.environ.pop("GH_TOKEN"))
    start = start_at(get, os.getenv("OWNER_BENCHMARK_START"))
    report = snapshot(get, repo, start, int(dt.datetime.now(dt.timezone.utc).timestamp()))
    if report is None:
        print("Outside seven-day observation and final export window")
        return 0
    path = Path(os.environ["RUNNER_TEMP"]) / "benchmark.json"
    with path.open("x", encoding="utf-8") as file:
        json.dump(report, file, sort_keys=True)
    print("Claims:", len(report["tasks"]), "alerts:", len(report["alerts"]))
    for wait in report["waiting"]:
        print(f'::notice::PR #{wait["pr"]} awaiting Actions approval ({len(wait["runs"])} runs)')
    for alert in report["alerts"]:
        print(f'::error::Issue #{alert["issue"]} {alert["reason"]}')
    return int(bool(report["alerts"]))


if __name__ == "__main__":
    sys.exit(main())
