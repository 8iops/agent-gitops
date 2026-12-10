#!/usr/bin/env python3
"""Check that an eval candidate is a valid task: its hidden tests fail on the
merge parent and pass on the merge commit (fail-to-pass, like SWE-bench).

Runs in a throwaway git worktree; never touches the caller's checkout.

  verify_task.py --repo-dir . --candidates candidates.json --pr 855 [--pr ...]
  verify_task.py --repo-dir . --candidates candidates.json --all-python
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def run_tests(tree: Path, tests: list[str], timeout: int) -> str:
    try:
        result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests],
                                cwd=tree, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout"
    if result.returncode == 0:
        return "pass"
    if result.returncode == 1:
        return "fail"
    return f"error:{result.returncode}"


def verify(repo: Path, item: dict, timeout: int) -> dict:
    tests = [t for t in item["testFiles"] if t.endswith(".py")]
    merge = item["mergeCommit"]
    with tempfile.TemporaryDirectory(prefix="rsi-task-") as tmp:
        tree = Path(tmp) / "tree"
        git(repo, "worktree", "add", "--detach", str(tree), f"{merge}^1")
        try:
            # Parent tree + the PR's tests = the task as an agent would receive it.
            git(tree, "checkout", merge, "--", *tests)
            present = [t for t in tests if (tree / t).exists()]
            before = run_tests(tree, present, timeout)
            git(tree, "checkout", "--detach", "--force", merge)
            after = run_tests(tree, present, timeout)
        finally:
            git(repo, "worktree", "remove", "--force", str(tree))
    # pytest exit 2 on the parent usually means the tested module does not
    # exist yet: still a failing starting point for the task.
    failed_before = before == "fail" or before == "error:2"
    return {"pr": item["pr"], "tests": tests, "before": before, "after": after,
            "valid": failed_before and after == "pass"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-dir", type=Path, default=Path("."))
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--pr", type=int, action="append", default=[])
    parser.add_argument("--all-python", action="store_true")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    items = json.loads(args.candidates.read_text())["candidates"]
    chosen = [i for i in items if i["pr"] in args.pr or
              (args.all_python and any(t.endswith(".py") for t in i["testFiles"]))]
    results = []
    for item in chosen:
        try:
            results.append(verify(args.repo_dir, item, args.timeout))
        except subprocess.CalledProcessError as error:
            results.append({"pr": item["pr"], "valid": False, "error": (error.stderr or "")[-300:]})
        print(json.dumps(results[-1]), file=sys.stderr)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n")
    valid = sum(r["valid"] for r in results)
    print(f"valid fail-to-pass tasks: {valid} of {len(results)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
