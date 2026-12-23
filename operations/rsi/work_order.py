#!/usr/bin/env python3
"""Render the interface section of a work order: exact call signatures.

A name alone is not enough: most interface failures were calls with arguments
the Issue never stated. For every function or class the acceptance tests use
and the change adds or alters, this prints its definition line from the
reference source. It never prints test bodies, expected values or function
bodies.

  work_order.py --repo-dir . --merge <sha> --tests tests/test_x.py --source-files a.py
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from interface_hint import git, hint, render  # noqa: E402


def signatures(source: str) -> dict[str, str]:
    """Map each top-level function, class and `Class.method` to its definition line."""
    found: dict[str, str] = {}

    def line(node, indent="") -> str:
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        return f"{indent}{prefix} {node.name}({ast.unparse(node.args)}){returns}"

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return found
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = line(node)
        elif isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            found[node.name] = f"class {node.name}({bases})" if bases else f"class {node.name}"
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found[f"{node.name}.{item.name}"] = f"{node.name}: {line(item)}"
    return found


def words(source: str) -> set[str]:
    """Identifiers a test refers to, including names it patches by string."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.alias):
            out.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier():
            out.add(node.value)
    return out


def changed_signatures(repo: Path, merge: str, tests: list[str], source_files: list[str]) -> dict[str, list[str]]:
    used: set[str] = set()
    for test in tests:
        blob = git(repo, "show", f"{merge}:{test}", check=False)
        if blob.returncode == 0:
            try:
                used |= words(blob.stdout)
            except SyntaxError:
                continue
    out: dict[str, list[str]] = {}
    for path in (f for f in source_files if f.endswith(".py")):
        after = signatures(git(repo, "show", f"{merge}:{path}", check=False).stdout)
        before = signatures(git(repo, "show", f"{merge}^1:{path}", check=False).stdout)
        lines = [text for name, text in after.items()
                 if name.rsplit(".", 1)[-1] in used and before.get(name) != text]
        if lines:
            out[path] = lines
    return out


def render_signatures(changed: dict[str, list[str]]) -> str:
    if not changed:
        return ""
    lines = ["", "## Exact signatures", "",
             "The acceptance tests call these. Keep names, parameter order and defaults."]
    for path, items in sorted(changed.items()):
        lines += ["", f"`{path}`", "```python", *items, "```"]
    return "\n".join(lines) + "\n"


def interface(repo: Path, merge: str, tests: list[str], source_files: list[str], with_signatures: bool) -> str:
    text = render(hint(repo, merge, tests, source_files))
    if with_signatures:
        text += render_signatures(changed_signatures(repo, merge, tests, source_files))
    return text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo-dir", type=Path, default=Path("."))
    parser.add_argument("--merge", required=True)
    parser.add_argument("--tests", nargs="+", required=True)
    parser.add_argument("--source-files", nargs="+", required=True)
    parser.add_argument("--names-only", action="store_true")
    args = parser.parse_args(argv)
    print(interface(args.repo_dir, args.merge, args.tests, args.source_files, not args.names_only), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
