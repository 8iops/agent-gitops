#!/usr/bin/env python3
"""Select merged pull requests that can become private evaluation tasks.

A candidate is a merged PR that changed both tests and non-test source, so the
task can be rebuilt as: check out the merge parent, give the Issue as the
prompt, and run the PR's own tests as hidden acceptance.

The dev/holdout split is keyed by RSI_HOLDOUT_SALT. Keep that salt and the
holdout manifest out of any place an improving agent can read.

  eval_candidates.py --repo OWNER/NAME --prs prs.jsonl --out candidates.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ledger import GitHub, read_jsonl  # noqa: E402

TEST_MARKERS = ("tests/", "/qa/", "_test.go", ".test.mjs", ".test.ts", "test_")
GOVERNANCE_ONLY = ("docs/", "governance/", "contracts/", "README", "AGENTS.md", ".md")
CODE_SUFFIXES = (".py", ".go", ".mjs", ".js", ".ts", ".rs", ".sh")
# Digest pins and rendered desired state make poor tasks: the answer is a hash.
PIN_ONLY_PREFIXES = ("releases/", "clusters/")


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(m in path for m in TEST_MARKERS[:2]) or name.startswith("test_") or any(
        path.endswith(m) for m in TEST_MARKERS[2:5])


def is_doc(path: str) -> bool:
    return path.startswith(GOVERNANCE_ONLY[:3]) or path.endswith(".md")


def area(paths: list[str]) -> str:
    tops = sorted({"/".join(p.split("/")[:2]) for p in paths})
    return tops[0] if len(tops) == 1 else "multi:" + ",".join(tops[:3])


def split(number: int, salt: str, holdout_share: float) -> str:
    digest = hashlib.sha256(f"{salt}:{number}".encode()).digest()
    return "holdout" if digest[0] / 256 < holdout_share else "dev"


def candidate(pr: dict, files: list[dict], max_files: int) -> dict | None:
    paths = [f["filename"] for f in files]
    tests = [p for p in paths if is_test(p)]
    source = [p for p in paths if not is_test(p) and not is_doc(p)]
    if not tests or not source or len(paths) > max_files or len(pr["issues"]) != 1:
        return None
    if not any(p.endswith(CODE_SUFFIXES) for p in source):
        return None
    if all(p.startswith(PIN_ONLY_PREFIXES) for p in source):
        return None
    return {
        "pr": pr["number"],
        "issue": pr["issues"][0],
        "producer": pr["producer"],
        "testFiles": tests,
        "sourceFiles": source,
        "area": area(source),
        "size": {"files": len(paths), "additions": pr.get("additions"), "deletions": pr.get("deletions")},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--prs", type=Path, required=True)
    parser.add_argument("--max-files", type=int, default=12)
    parser.add_argument("--holdout-share", type=float, default=0.4)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    salt = os.environ.get("RSI_HOLDOUT_SALT")
    gh = GitHub(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))
    merged = [p for p in read_jsonl(args.prs) if p["state"] == "merged" and len(p["issues"]) == 1
              and (p.get("changedFiles") or 0) <= args.max_files and not p.get("reverted")]
    out = []
    for pr in merged:
        files = list(gh.pages(f"repos/{args.repo}/pulls/{pr['number']}/files", limit=3))
        item = candidate(pr, files, args.max_files)
        if item is None:
            continue
        detail = gh.get(f"repos/{args.repo}/pulls/{pr['number']}")
        item["mergeCommit"] = detail.get("merge_commit_sha")
        item["baseRef"] = detail["base"]["ref"]
        item["split"] = split(pr["number"], salt, args.holdout_share) if salt else "unsplit"
        out.append(item)
    args.out.write_text(json.dumps({"apiVersion": "rsi.8iops.dev/eval-candidates/v1alpha1",
                                    "repository": args.repo, "candidates": out}, indent=2) + "\n")
    print(f"eval candidates: {len(out)} of {len(merged)} merged single-issue PRs", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
