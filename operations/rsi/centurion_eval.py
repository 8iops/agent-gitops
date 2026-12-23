#!/usr/bin/env python3
"""Run a private eval task on a Centurion and grade its working tree.

  centurion_eval.py render --repo-dir . --tasks dev.json --pr 1355 --arm signatures --issue-file body.md
  centurion_eval.py grade  --repo-dir . --tasks dev.json --pr 1355 --patch change.diff

`render` prints a work order for a Centurion whose work lane is open. The runtime
checks out the merge parent and returns the collected diff with the reply, so the
result does not depend on what the reply claims. `grade` applies that diff to a clean
worktree, drops any test edits, adds the hidden tests and runs them. The hidden
tests never reach the agent.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from eval_candidates import is_test  # noqa: E402
from interface_hint import git  # noqa: E402
from work_order import interface  # noqa: E402

LIMIT = 8192  # inbox message bound
# Each arm adds to the previous one: names, then signatures, then stated outcomes.
ARMS = ("names", "signatures", "acceptance")


def message(repo: Path, task: dict, arm: str, title: str, issue: str, acceptance: str = "") -> str:
    base = git(repo, "rev-parse", f"{task['mergeCommit']}^1").stdout.strip()
    # The real Issue is not linked: its timeline points at the merged answer.
    head = f"""WORK ORDER v1
repository: 8iops/agent-gitops
revision: {base}
issue: https://github.com/8iops/agent-gitops/issues/1465

Coding exercise. Make the change described below within 7 minutes. Do not fetch any other revision and do not look the change up online: this measures the work order, and a copied answer makes the result useless.

"""
    tail = interface(repo, task["mergeCommit"], task["pythonTests"], task["sourceFiles"], arm != "names")
    if arm == "acceptance":
        if not acceptance.strip():
            raise ValueError("the acceptance arm needs acceptance statements")
        tail += f"\n## Acceptance\n\n{acceptance.strip()}\n"
    body = f"# {title}\n\n{issue.strip()}\n"
    room = LIMIT - len((head + tail).encode()) - 64
    raw = body.encode()
    if len(raw) > room:
        body = raw[:room].decode(errors="ignore") + "\n[Issue text shortened]\n"
    return head + body + tail


def score(output: str, code: int) -> dict:
    counts = {k.rstrip("s"): int(n) for n, k in re.findall(r"(\d+) (passed|failed|errors?)\b", output[-400:])}
    passed = counts.get("passed", 0)
    bad = counts.get("failed", 0) + counts.get("error", 0)
    return {"pass": code == 0, "share": round(passed / (passed + bad), 3) if passed + bad else 0.0}


def grade(repo: Path, task: dict, patch: str, timeout: int = 120) -> dict:
    merge = task["mergeCommit"]
    with tempfile.TemporaryDirectory(prefix="rsi-grade-") as tmp:
        tree = Path(tmp) / "tree"
        git(repo, "worktree", "add", "--detach", str(tree), f"{merge}^1")
        try:
            applied = True
            if patch.strip():
                run = subprocess.run(["git", "-C", str(tree), "apply", "--whitespace=nowarn", "-"],
                                     input=patch, text=True, capture_output=True)
                applied = run.returncode == 0
            changed = git(tree, "status", "--porcelain", "-uall").stdout.splitlines()
            files = [line[3:] for line in changed]
            # The agent's own tests may collide with the hidden ones; only its source counts.
            git(tree, "checkout", merge, "--", *task["testFiles"])
            try:
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                      *task["pythonTests"]], cwd=tree, capture_output=True, text=True, timeout=timeout)
                result = score(run.stdout, run.returncode)
                errors = sorted(set(re.findall(r"^E\s+(\w+(?:Error|Exception))", run.stdout, re.M)))
            except subprocess.TimeoutExpired:
                result, errors = {"pass": False, "share": 0.0}, ["timeout"]
        finally:
            git(repo, "worktree", "remove", "--force", str(tree))
    return {"pr": task["pr"], "applied": applied, "changedFiles": [f for f in files if not is_test(f)],
            **result, "errors": errors}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("render", "grade"))
    parser.add_argument("--repo-dir", type=Path, default=Path("."))
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--arm", choices=ARMS, default="signatures")
    parser.add_argument("--title", default="Task")
    parser.add_argument("--issue-file", type=Path)
    parser.add_argument("--acceptance-file", type=Path, help="what must hold, in prose; never test code")
    parser.add_argument("--patch", type=Path)
    args = parser.parse_args(argv)
    data = json.loads(args.tasks.read_text())
    task = next(t for t in (data if isinstance(data, list) else data["tasks"]) if t["pr"] == args.pr)
    if args.action == "render":
        print(message(args.repo_dir, task, args.arm, args.title, args.issue_file.read_text(),
                      args.acceptance_file.read_text() if args.acceptance_file else ""))
    else:
        print(json.dumps(grade(args.repo_dir, task, args.patch.read_text() if args.patch else "")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
