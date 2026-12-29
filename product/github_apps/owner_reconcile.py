"""Remove only a stale queue-owned working label after verified delivery."""
import json
import os
import re
from urllib.parse import quote

from . import owner_queue as q
from .installer import github_api
from .owner_doctor import diagnose

LABEL = "agent:working"
BOT = "github-actions[bot]"


def delivery(api, claim):
    n = claim["issue"]
    branch = f"8i/repair-{n}"
    head = q.REPO.split("/")[0] + ":" + branch
    rows = api("GET", q.ROOT + "/pulls?state=all&head=" + head + "&per_page=2", None)
    if len(rows) != 1:
        return None
    pr = rows[0]
    sha = pr["head"]["sha"]
    if "handoff" not in claim and pr["user"]["login"] != BOT:
        return None
    if (pr["head"]["ref"] != branch
            or (pr["head"].get("repo") or {}).get("full_name") != q.REPO
            or pr["base"]["ref"] != "main" or not re.fullmatch(q.HEX40, sha)):
        return None
    commit = api("GET", q.ROOT + "/commits/" + sha, None)
    expected = f"8i {claim['agent']} repair for #{n}\n\nReviewed patch SHA256 {claim['receipt']}"
    if (commit["sha"] == sha and (commit.get("author") or {}).get("login") == BOT
            and commit["commit"]["verification"]["verified"] is True
            and commit["commit"]["message"].strip() == expected
            and [p["sha"] for p in commit["parents"]] == [claim["revision"]]):
        if "handoff" in claim:
            from .owner_handoff import matches
            if not matches(claim, pr, commit):
                return None
        return pr
    return None


def reconcile(api):
    q.require(q.SCOPE != q.REPO)
    report = dict(repository=q.REPO, removed=[], held=[], records=[])
    # Snapshot the list before mutations so pagination cannot skip entries.
    issues = list(q.pages(api, "/issues", labels=LABEL, state="all"))
    seen = set()
    for issue in issues:
        n = issue["number"]
        if "pull_request" in issue or n in seen:
            continue
        seen.add(n)
        state = q.status(api, n)
        if not state or state["state"] != "complete":
            continue
        route = "/issues/" + str(n)
        pr = delivery(api, state)
        decision = diagnose(state, labels=[LABEL], verified_pr=pr is not None)
        record = dict(issue=n, key=decision["key"], reason=decision["reason"])
        report["records"].append(record)
        if decision["action"] != "remove_working":
            report["held"].append(n)
            continue
        events = [e for e in q.pages(api, route + "/events")
                  if e["event"] in ("labeled", "unlabeled") and e["label"]["name"] == LABEL]
        current = api("GET", q.ROOT + route, None)
        if (not events or events[-1]["event"] != "labeled"
                or (events[-1].get("actor") or {}).get("login") != BOT
                or events[-1]["created_at"] > pr["created_at"]
                or current["html_url"] != state["url"] or "pull_request" in current
                or current["assignees"] or LABEL not in {x["name"] for x in current["labels"]}
                or q.head(api, n) != state["oid"]):
            record["reason"] = "changed_or_unowned"
            report["held"].append(n)
            continue
        api("DELETE", q.ROOT + route + "/labels/" + quote(LABEL, safe=""), None)
        after = api("GET", q.ROOT + route, None)
        q.require(LABEL not in {x["name"] for x in after["labels"]})
        record.update(pr=pr["number"], removed=LABEL)
        report["removed"].append(n)
    return report


def main():
    q.require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("OWNER_PRODUCT") == "1"
              and os.environ.get("GITHUB_REF") == "refs/heads/main"
              and os.environ.get("GITHUB_REPOSITORY") == q.REPO
              and os.environ.get("GITHUB_EVENT_NAME") in (
                  "push", "schedule", "workflow_dispatch", "issue_comment", "issues"))
    print(json.dumps(reconcile(github_api(os.environ.pop("GH_TOKEN"))), sort_keys=True))


if __name__ == "__main__":
    main()
