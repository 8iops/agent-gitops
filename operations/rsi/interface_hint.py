#!/usr/bin/env python3
"""Derive the interface a task's hidden tests expect, without the tests.

Hidden tests from merged PRs usually import new modules, load new files by
path, or call new functions. An agent cannot guess those names from the
Issue, so the task fails for reasons that say nothing about its ability. This
gives the agent the names and paths only: never test bodies or expected values.

  interface_hint.py --repo-dir . --merge <sha> --tests tests/test_x.py [...]
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
from pathlib import Path

PATH_RE = re.compile(r"^[\w.\-]+(?:/[\w.\-]+)+\.(?:py|sql|json|yaml|yml|sh|mjs|go|rs|toml)$")


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check)


def exists(repo: Path, rev: str, path: str) -> bool:
    return git(repo, "cat-file", "-e", f"{rev}:{path}", check=False).returncode == 0


def module_names(source: str) -> tuple[dict[str, set[str]], set[str]]:
    """Return {module: {names used}} and every repo-looking path literal."""
    tree = ast.parse(source)
    used: dict[str, set[str]] = {}
    aliases: dict[str, str] = {}
    paths: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            used.setdefault(node.module, set()).update(a.name for a in node.names if a.name != "*")
        elif isinstance(node, ast.Import):
            for a in node.names:
                aliases[a.asname or a.name] = a.name
                used.setdefault(a.name, set())
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.strip()
            if PATH_RE.match(value):
                paths.add(value)
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "import_module" and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                used.setdefault(arg.value, set())
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
            used[aliases[node.value.id]].add(node.attr)
    # Path("a") / "b" / "c.py" style literals: join adjacent string parts.
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            parts = []
            cur = node
            while isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Div):
                if isinstance(cur.right, ast.Constant) and isinstance(cur.right.value, str):
                    parts.insert(0, cur.right.value)
                cur = cur.left
            joined = "/".join(p.strip("/") for p in parts)
            if PATH_RE.match(joined):
                paths.add(joined)
    attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    used.setdefault("", set()).update(attrs)
    return used, paths


DEF_RE = r"^(?:def|async def|class)\s+{0}\b|^{0}\s*[:=]"


def defines(text: str, name: str) -> bool:
    return re.search(DEF_RE.format(re.escape(name)), text, re.M) is not None


def hint(repo: Path, merge: str, tests: list[str], source_files: list[str]) -> dict:
    parent = f"{merge}^1"
    new_files = [f for f in source_files if exists(repo, merge, f) and not exists(repo, parent, f)]
    names: dict[str, list[str]] = {}
    referenced_new: set[str] = set()
    for test in tests:
        blob = git(repo, "show", f"{merge}:{test}", check=False)
        if blob.returncode:
            continue
        try:
            used, paths = module_names(blob.stdout)
        except SyntaxError:
            continue
        for path in paths:
            if any(path.endswith(f) or f.endswith(path) for f in source_files) and not exists(repo, parent, path):
                referenced_new.add(path)
        all_attrs = used.pop("", set())
        for owner in (f for f in source_files if f.endswith(".py")):
            merge_text = git(repo, "show", f"{merge}:{owner}", check=False).stdout
            parent_text = git(repo, "show", f"{parent}:{owner}", check=False).stdout
            fresh = sorted(a for a in all_attrs if defines(merge_text, a) and not defines(parent_text, a))
            if fresh:
                names[owner] = sorted(set(names.get(owner, [])) | set(fresh))
        for module, attrs in used.items():
            stem = module.rsplit(".", 1)[-1]
            owner = next((f for f in source_files if Path(f).stem in (stem, stem.replace("_", "-"))), None)
            if owner is None:
                continue
            parent_text = git(repo, "show", f"{parent}:{owner}", check=False).stdout
            missing = sorted(a for a in attrs if not re.search(rf"\b{re.escape(a)}\b", parent_text))
            if missing or not parent_text:
                names[owner] = sorted(set(names.get(owner, [])) | set(missing))
    return {
        "newFiles": sorted(set(new_files) | referenced_new),
        "newNames": names,
        "note": "The hidden acceptance tests use these paths and names. Create them with these exact names.",
    }


def render(h: dict) -> str:
    lines = ["", "## Interface the acceptance tests expect", ""]
    for f in h["newFiles"]:
        lines.append(f"- new file `{f}`")
    for f, attrs in sorted(h["newNames"].items()):
        if attrs:
            lines.append(f"- in `{f}`: " + ", ".join(f"`{a}`" for a in attrs))
    return "\n".join(lines) + "\n" if len(lines) > 3 else ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-dir", type=Path, default=Path("."))
    parser.add_argument("--merge", required=True)
    parser.add_argument("--tests", nargs="+", required=True)
    parser.add_argument("--source-files", nargs="*", default=[])
    args = parser.parse_args(argv)
    print(json.dumps(hint(args.repo_dir, args.merge, args.tests, args.source_files), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
