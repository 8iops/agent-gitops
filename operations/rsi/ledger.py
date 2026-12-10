#!/usr/bin/env python3
"""Collect a per-task ledger and failure classification for RSI.

Read-only: it only calls GitHub GET endpoints. Records go to JSONL so later
improvement loops can compare agent configurations on the same signal.

  ledger.py runs   --repo OWNER/NAME --workflow agent-town-task.yml --out runs.jsonl
  ledger.py prs    --repo OWNER/NAME --since 2026-11-10 --out prs.jsonl
  ledger.py report --runs runs.jsonl --prs prs.jsonl --out report.md
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import datetime as dt
import io
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

SCHEMA_RUN = "rsi.8iops.dev/run-record/v1alpha1"
SCHEMA_PR = "rsi.8iops.dev/pr-record/v1alpha1"
TAXONOMY_PATH = Path(__file__).with_name("taxonomy.json")
API = "https://api.github.com"


# ---------------------------------------------------------------- GitHub I/O


class GitHub:
    def __init__(self, token: str | None, api: str = API):
        self.token = token
        self.api = api

    def _request(self, url: str, accept: str = "application/vnd.github+json"):
        headers = {"Accept": accept, "User-Agent": "rsi-ledger", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)

    def get(self, path: str):
        url = path if path.startswith("http") else f"{self.api}/{path.lstrip('/')}"
        with self._request(url) as response:
            return json.load(response)

    def pages(self, path: str, key: str | None = None, limit: int = 50):
        """Page with explicit page numbers; stop on a short page."""
        sep = "&" if "?" in path else "?"
        for page in range(1, limit + 1):
            data = self.get(f"{path}{sep}per_page=100&page={page}")
            items = data[key] if key else data
            yield from items
            if len(items) < 100:
                return

    def download(self, url: str) -> bytes:
        with self._request(url, accept="application/vnd.github+json") as response:
            return response.read()


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def seconds_between(start: str | None, end: str | None) -> float | None:
    a, b = parse_time(start), parse_time(end)
    if a is None or b is None:
        return None
    return max(0.0, (b - a).total_seconds())


# ------------------------------------------------------------ classification


def load_taxonomy(path: Path = TAXONOMY_PATH) -> dict:
    return json.loads(path.read_text())


def classify_steps(steps: list[dict], workflow_rules: dict) -> dict:
    """Return the earliest failing step mapped to a taxonomy layer.

    Steps that failed under continue-on-error show conclusion 'failure' while
    the job still succeeds; the earliest failure is still the root cause.
    """
    ordered = sorted(steps, key=lambda s: s.get("number", 0))
    failed = [s for s in ordered if s.get("conclusion") in ("failure", "timed_out", "cancelled")]
    if not failed:
        return {"layer": None, "subclass": None, "failedStep": None}
    first = failed[0]
    name = first.get("name", "")
    for rule in workflow_rules.get("steps", []):
        if not re.search(rule["match"], name):
            continue
        layer, subclass = rule["layer"], rule["subclass"]
        duration = seconds_between(first.get("started_at"), first.get("completed_at"))
        if duration is not None:
            short, long_ = rule.get("shortRun"), rule.get("longRun")
            if short and duration < short["seconds"]:
                layer, subclass = short["layer"], short["subclass"]
            elif long_ and duration >= long_["seconds"]:
                layer, subclass = long_["layer"], long_["subclass"]
        if first.get("conclusion") == "cancelled":
            layer, subclass = "L0", "cancelled"
        return {
            "layer": layer,
            "subclass": subclass,
            "failedStep": name,
            "ambiguousWith": rule.get("ambiguousWith"),
            "afterModel": _after_model(ordered, first, workflow_rules.get("modelStep")),
        }
    return {"layer": "unclassified", "subclass": None, "failedStep": name, "afterModel": None}


def _after_model(ordered: list[dict], failed: dict, model_step: str | None) -> bool | None:
    if not model_step:
        return None
    model = next((s for s in ordered if s.get("name") == model_step), None)
    if model is None:
        return None
    return model.get("conclusion") == "success" and failed.get("number", 0) > model.get("number", 0)


RESULT_RE = re.compile(r"RESULT:\s*\**\s*(READY|BLOCKED|NO_ACTION)\b")
NEXT_RE = re.compile(r"NEXT_ACTION:\s*\**\s*(PATCH|REVIEW|RESEARCH|NONE)\b")


def parse_agent_report(files: dict[str, bytes]) -> dict:
    """Extract outcome fields only; never retain the report text itself."""
    report = files.get("agent-report.md", b"").decode("utf-8", "replace")
    results = RESULT_RE.findall(report)
    nexts = NEXT_RE.findall(report)
    receipt = {}
    if "agent-task-receipt.json" in files:
        try:
            receipt = json.loads(files["agent-task-receipt.json"])
        except ValueError:
            receipt = {"unparseable": True}
    patch = files.get("agent-task.patch", b"")
    return {
        "agentResult": results[-1] if results else None,
        "nextAction": nexts[-1] if nexts else None,
        "patchBytes": len(patch),
        "patchFiles": len(re.findall(rb"^diff --git ", patch, re.M)),
        "rejectedPatch": "agent-task-rejected.patch" in files,
        "repairAttempted": "agent-repair-report.md" in files,
        "receiptKeys": sorted(receipt)[:20] if isinstance(receipt, dict) else [],
    }


# ------------------------------------------------------------- run ledger


TITLE_RE = re.compile(r"^AgentTown (?P<agent>\S+) · (?P<task>\S+) · (?P<run>\S+)")


def run_record(run: dict, jobs: list[dict], taxonomy: dict, workflow: str, report: dict | None = None) -> dict:
    rules = taxonomy["workflows"].get(workflow, {})
    steps = [step for job in jobs for step in job.get("steps", [])]
    cls = classify_steps(steps, rules) if run.get("conclusion") != "success" or any(
        s.get("conclusion") == "failure" for s in steps
    ) else {"layer": None, "subclass": None, "failedStep": None}
    model_step = next((s for s in steps if s.get("name") == rules.get("modelStep")), None)
    title = TITLE_RE.match(run.get("display_title") or "")
    record = {
        "schema": SCHEMA_RUN,
        "workflow": workflow,
        "runId": run["id"],
        "attempt": run.get("run_attempt", 1),
        "createdAt": run.get("created_at"),
        "conclusion": run.get("conclusion"),
        "durationSeconds": seconds_between(run.get("run_started_at") or run.get("created_at"), run.get("updated_at")),
        "modelSeconds": seconds_between(model_step.get("started_at"), model_step.get("completed_at")) if model_step else None,
        "agentRef": title["agent"] if title else None,
        "taskRef": title["task"] if title else None,
        "headSha": run.get("head_sha"),
        "failure": cls,
    }
    if report is not None:
        record["outcome"] = report
        mapped = taxonomy["agentResult"].get(report.get("agentResult") or "", {})
        if record["failure"]["layer"] is None and mapped.get("layer"):
            record["failure"] = {"layer": mapped["layer"], "subclass": mapped["subclass"],
                                 "failedStep": None, "ambiguousWith": mapped.get("ambiguousWith"),
                                 "afterModel": True}
    return record


def fetch_report(gh: GitHub, repo: str, run_id: int) -> dict | None:
    try:
        arts = gh.get(f"repos/{repo}/actions/runs/{run_id}/artifacts")["artifacts"]
    except urllib.error.HTTPError:
        return None
    art = next((a for a in arts if a["name"].startswith("agent-report-") and not a.get("expired")), None)
    if not art:
        return None
    try:
        blob = gh.download(art["archive_download_url"])
    except (urllib.error.URLError, OSError):
        return {"unavailable": True}
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        files = {Path(n).name: zf.read(n) for n in zf.namelist() if not n.endswith("/")}
    return parse_agent_report(files)


def collect_runs(gh: GitHub, repo: str, workflow: str, with_reports: bool, workers: int = 8):
    taxonomy = load_taxonomy()
    runs = list(gh.pages(f"repos/{repo}/actions/workflows/{workflow}/runs?status=completed", key="workflow_runs"))

    def one(run):
        jobs = gh.get(f"repos/{repo}/actions/runs/{run['id']}/jobs")["jobs"]
        report = fetch_report(gh, repo, run["id"]) if with_reports else None
        return run_record(run, jobs, taxonomy, workflow, report)

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        yield from pool.map(one, runs)


# -------------------------------------------------------------- PR ledger


ISSUE_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)", re.I)
BRANCH_ISSUE_RE = re.compile(r"^[a-z]+/(\d+)-")
REVERT_RE = re.compile(r'^Revert "(.*)"')


def producer(branch: str, author: str) -> str:
    prefix = branch.split("/", 1)[0] if "/" in branch else ""
    if prefix in ("codex", "claude", "copilot", "agent", "dependabot"):
        return prefix
    if author.endswith("[bot]"):
        return "bot"
    return "human"


def pr_record(pr: dict, commits: list[dict], first_checks: list[dict], last_checks: list[dict],
              check_name: str = "render") -> dict:
    body = pr.get("body") or ""
    issues = sorted({int(n) for n in ISSUE_RE.findall(body)})
    branch_issue = BRANCH_ISSUE_RE.match(pr["head"]["ref"])
    if not issues and branch_issue:
        issues = [int(branch_issue[1])]

    def verdict(checks):
        named = [c for c in checks if c.get("name") == check_name]
        if not named:
            return None
        return named[-1].get("conclusion") or named[-1].get("status")

    created, merged = pr.get("created_at"), pr.get("merged_at")
    return {
        "schema": SCHEMA_PR,
        "number": pr["number"],
        "producer": producer(pr["head"]["ref"], pr["user"]["login"]),
        "branch": pr["head"]["ref"],
        "createdAt": created,
        "mergedAt": merged,
        "closedAt": pr.get("closed_at"),
        "state": "merged" if merged else pr.get("state"),
        "minutesToMerge": round(seconds_between(created, merged) / 60, 1) if merged else None,
        "commits": len(commits),
        "additions": pr.get("additions"),
        "deletions": pr.get("deletions"),
        "changedFiles": pr.get("changed_files"),
        "issues": issues,
        "title": pr.get("title"),
        "revertOf": (REVERT_RE.match(pr.get("title") or "") or [None, None])[1],
        "firstHeadCheck": verdict(first_checks),
        "lastHeadCheck": verdict(last_checks),
        "firstPass": verdict(first_checks) == "success" and len(commits) == 1,
    }


def collect_prs(gh: GitHub, repo: str, since: str, workers: int = 8):
    cutoff = parse_time(since + "T00:00:00Z")
    listed = []
    for pr in gh.pages(f"repos/{repo}/pulls?state=all&sort=created&direction=desc"):
        if parse_time(pr["created_at"]) < cutoff:
            break
        listed.append(pr)

    def one(summary):
        number = summary["number"]
        pr = gh.get(f"repos/{repo}/pulls/{number}")
        commits = list(gh.pages(f"repos/{repo}/pulls/{number}/commits", limit=3))
        first = commits[0]["sha"] if commits else pr["head"]["sha"]
        first_checks = gh.get(f"repos/{repo}/commits/{first}/check-runs?per_page=100")["check_runs"]
        last_checks = first_checks if first == pr["head"]["sha"] else \
            gh.get(f"repos/{repo}/commits/{pr['head']['sha']}/check-runs?per_page=100")["check_runs"]
        return pr_record(pr, commits, first_checks, last_checks)

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        yield from pool.map(one, listed)


def annotate_rework(records: list[dict]) -> list[dict]:
    """Mark rework: later PRs on the same Issue, and PRs reverted later."""
    by_issue = collections.defaultdict(list)
    for r in records:
        for issue in r["issues"]:
            by_issue[issue].append(r)
    titles = {r["title"]: r for r in records}
    for r in records:
        siblings = {p["number"] for i in r["issues"] for p in by_issue[i]}
        r["prsOnSameIssue"] = len(siblings) or 1
        r["reverted"] = False
    for r in records:
        if r["revertOf"] and r["revertOf"] in titles:
            titles[r["revertOf"]]["reverted"] = True
    return records


# ----------------------------------------------------------------- report


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%" if d else "n/a"


def render_report(runs: list[dict], prs: list[dict]) -> str:
    out = ["# RSI ledger report", ""]
    if runs:
        total = len(runs)
        ok = sum(r["conclusion"] == "success" for r in runs)
        failures = [r for r in runs if r["failure"]["layer"]]
        out += ["## Agent runs", "",
                f"- runs: {total}; completed successfully: {ok} ({pct(ok, total)})",
                f"- runs with a classified failure (incl. continue-on-error steps): {len(failures)}",
                f"- failures after the model step finished: {sum(bool(r['failure'].get('afterModel')) for r in failures)}",
                ""]
        model = [r["modelSeconds"] for r in runs if r.get("modelSeconds")]
        if model:
            out.append(f"- model step seconds: median {statistics.median(model):.0f}, "
                       f"p90 {sorted(model)[int(0.9 * (len(model) - 1))]:.0f}")
            out.append("")
        pareto = collections.Counter((r["failure"]["layer"], r["failure"]["subclass"], r["failure"]["failedStep"]) for r in failures)
        out += ["| layer | subclass | first failing step | count | share |", "| --- | --- | --- | --- | --- |"]
        for (layer, sub, step), n in pareto.most_common():
            out.append(f"| {layer} | {sub} | {step or '-'} | {n} | {pct(n, len(failures))} |")
        outcomes = collections.Counter((r.get("outcome") or {}).get("agentResult") for r in runs)
        if any(k for k in outcomes):
            out += ["", "| agent result | runs |", "| --- | --- |"]
            out += [f"| {k} | {n} |" for k, n in outcomes.most_common()]
        agents = collections.Counter(r["agentRef"] for r in failures)
        out += ["", "Failures by agent: " + ", ".join(f"{a} {n}" for a, n in agents.most_common())]
        out.append("")
    if prs:
        out += ["## Pull requests", "",
                "| producer | PRs | merged | first-pass | median min to merge | reverted | PRs per issue (mean) |",
                "| --- | --- | --- | --- | --- | --- | --- |"]
        for prod in sorted({p["producer"] for p in prs}):
            group = [p for p in prs if p["producer"] == prod]
            merged = [p for p in group if p["state"] == "merged"]
            mins = [p["minutesToMerge"] for p in merged if p["minutesToMerge"] is not None]
            out.append(
                f"| {prod} | {len(group)} | {len(merged)} | {pct(sum(p['firstPass'] for p in merged), len(merged))} | "
                f"{statistics.median(mins) if mins else '-'} | {sum(p['reverted'] for p in group)} | "
                f"{statistics.mean(p['prsOnSameIssue'] for p in group):.2f} |")
        rework = sorted({(i, p["prsOnSameIssue"]) for p in prs for i in p["issues"] if p["prsOnSameIssue"] >= 3},
                        key=lambda x: -x[1])[:10]
        if rework:
            out += ["", "Issues that needed three or more PRs: " + ", ".join(f"#{i} ({n})" for i, n in rework)]
        out.append("")
    return "\n".join(out)


# -------------------------------------------------------------------- CLI


TIME_FIELDS = ("createdAt", "mergedAt", "closedAt")


def coarsen(record: dict) -> dict:
    """Keep the day only, for ledgers that land on a public surface."""
    return {k: (v[:10] if k in TIME_FIELDS and isinstance(v, str) else v) for k, v in record.items()}


def write_jsonl(path: Path, records, coarse: bool = False) -> int:
    n = 0
    with path.open("w") as f:
        for r in records:
            r = coarsen(r) if coarse else r
            f.write(json.dumps(r, sort_keys=True) + "\n")
            n += 1
    return n


def read_jsonl(path: Path | None) -> list[dict]:
    if not path or not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("runs")
    p.add_argument("--repo", required=True)
    p.add_argument("--workflow", default="agent-town-task.yml")
    p.add_argument("--with-reports", action="store_true", help="download agent-report artifacts (outcome fields only)")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("prs")
    p.add_argument("--repo", required=True)
    p.add_argument("--since", required=True, help="YYYY-MM-DD")
    p.add_argument("--out", type=Path, required=True)
    for name in ("runs", "prs"):
        sub.choices[name].add_argument("--coarse-time", action="store_true",
                                       help="truncate timestamps to the day (public surfaces)")
    p = sub.add_parser("report")
    p.add_argument("--runs", type=Path)
    p.add_argument("--prs", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    gh = GitHub(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    if args.cmd == "runs":
        n = write_jsonl(args.out, collect_runs(gh, args.repo, args.workflow, args.with_reports), args.coarse_time)
    elif args.cmd == "prs":
        n = write_jsonl(args.out, annotate_rework(list(collect_prs(gh, args.repo, args.since))), args.coarse_time)
    else:
        args.out.write_text(render_report(read_jsonl(args.runs), read_jsonl(args.prs)))
        n = 1
    print(f"{args.cmd}: wrote {n} record(s) to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
