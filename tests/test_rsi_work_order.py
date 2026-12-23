import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operations/rsi"))

import centurion_eval  # noqa: E402
import work_order  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def task(tmp_path):
    """A merge commit whose tests call a function with an argument the Issue omits."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-qb", "work")
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n\n\n"
                                  "def scale(value, *, factor=2):\n    secret_detail = 41\n    return value * factor\n\n\n"
                                  "def unused(x):\n    return x\n")
    (repo / "tests").mkdir()
    (repo / "tests/test_calc.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\nimport calc\n\n"
        "def test_add():\n    assert calc.add(1, 2) == 3\n\n"
        "def test_scale():\n    assert calc.scale(3, factor=5) == 15\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "change")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "work")
    return repo, {"pr": 1, "mergeCommit": git(repo, "rev-parse", "HEAD"), "testFiles": ["tests/test_calc.py"],
                  "pythonTests": ["tests/test_calc.py"], "sourceFiles": ["calc.py"]}


def test_signatures_cover_new_tested_functions_only(task):
    repo, item = task
    found = work_order.changed_signatures(repo, item["mergeCommit"], item["pythonTests"], item["sourceFiles"])
    assert found == {"calc.py": ["def scale(value, *, factor=2)"]}


def test_arms_add_information_without_leaking_tests_or_bodies(task):
    repo, item = task
    names = centurion_eval.message(repo, item, "names", "Scale", "Add scaling.")
    signed = centurion_eval.message(repo, item, "signatures", "Scale", "Add scaling.")
    accepted = centurion_eval.message(repo, item, "acceptance", "Scale", "Add scaling.", "- Doubles by default.")
    assert "`scale`" in names and "factor=2" not in names
    assert "def scale(value, *, factor=2)" in signed and "Doubles by default" not in signed
    assert "def scale(value, *, factor=2)" in accepted and "Doubles by default" in accepted
    for text in (names, signed, accepted):
        assert "== 15" not in text and "secret_detail" not in text
        assert len(text.encode()) <= centurion_eval.LIMIT
    with pytest.raises(ValueError):
        centurion_eval.message(repo, item, "acceptance", "Scale", "Add scaling.")


def test_long_issue_keeps_the_interface(task):
    repo, item = task
    text = centurion_eval.message(repo, item, "signatures", "Scale", "长" * 9000)
    assert len(text.encode()) <= centurion_eval.LIMIT
    assert "[Issue text shortened]" in text and "def scale(value, *, factor=2)" in text


def test_grade_uses_hidden_tests_not_the_agents(task):
    repo, item = task
    nothing = centurion_eval.grade(repo, item, "")
    assert (nothing["pass"], nothing["share"]) == (False, 0.5)
    cheat = ("diff --git a/tests/test_calc.py b/tests/test_calc.py\nnew file mode 100644\n--- /dev/null\n"
             "+++ b/tests/test_calc.py\n@@ -0,0 +1,2 @@\n+def test_ok():\n+    pass\n")
    cheated = centurion_eval.grade(repo, item, cheat)
    assert cheated["applied"] and not cheated["pass"] and cheated["changedFiles"] == []
    good = git(repo, "diff", item["mergeCommit"] + "^1", item["mergeCommit"], "--", "calc.py") + "\n"
    solved = centurion_eval.grade(repo, item, good)
    assert solved["pass"] and solved["share"] == 1.0 and solved["changedFiles"] == ["calc.py"]
    assert not centurion_eval.grade(repo, item, "not a diff")["applied"]
    assert json.dumps(solved)
    assert git(repo, "worktree", "list").count("\n") == 0
