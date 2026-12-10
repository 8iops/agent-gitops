import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "operations" / "rsi"
sys.path.insert(0, str(ROOT))
ledger = importlib.import_module("ledger")
spec = importlib.util.spec_from_file_location("rsi_eval_candidates", ROOT / "eval_candidates.py")
eval_candidates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval_candidates)

TAXONOMY = ledger.load_taxonomy()
RULES = TAXONOMY["workflows"]["agent-town-task.yml"]


def step(number, name, conclusion="success", start="2026-12-07T10:00:00Z", end="2026-12-07T10:00:30Z"):
    return {"number": number, "name": name, "conclusion": conclusion, "started_at": start, "completed_at": end}


def model(conclusion="success", end="2026-12-07T10:03:00Z"):
    return step(10, "Analyze maintenance task", conclusion, end=end)


def test_success_has_no_failure_layer():
    assert ledger.classify_steps([step(1, "Set up job"), model()], RULES)["layer"] is None


def test_earliest_failure_after_model_is_post_model_and_counted_once():
    steps = [model(), step(14, "Retain visible execution evidence", "failure"),
             step(17, "Preserve workflow failure evidence", "failure")]
    result = ledger.classify_steps(steps, RULES)
    assert (result["layer"], result["subclass"]) == ("L1", "evidence-redaction")
    assert result["afterModel"] is True


def test_patch_rejection_is_agent_output_but_flagged_ambiguous():
    result = ledger.classify_steps([model(), step(11, "Retain exact bounded patch and source receipt", "failure")], RULES)
    assert result["layer"] == "L2" and result["ambiguousWith"] == "L1"


def test_model_step_duration_separates_preflight_timeout_and_agent_failure():
    quick = ledger.classify_steps([model("failure", end="2026-12-07T10:00:05Z")], RULES)
    long_ = ledger.classify_steps([model("failure", end="2026-12-07T10:19:30Z")], RULES)
    mid = ledger.classify_steps([model("failure", end="2026-12-07T10:05:00Z")], RULES)
    assert quick["subclass"] == "model-preflight" and quick["layer"] == "L0"
    assert long_["subclass"] == "agent-timeout"
    assert mid["subclass"] == "agent-run-failed"


def test_unknown_step_is_reported_as_unclassified():
    assert ledger.classify_steps([step(3, "Something new", "failure")], RULES)["layer"] == "unclassified"


def test_agent_report_keeps_outcome_fields_only():
    files = {"agent-report.md": b"secret detail\nRESULT: **BLOCKED**\nNEXT_ACTION: REVIEW",
             "agent-task.patch": b"diff --git a/x b/x\n+1\n"}
    parsed = ledger.parse_agent_report(files)
    assert parsed["agentResult"] == "BLOCKED" and parsed["nextAction"] == "REVIEW"
    assert parsed["patchFiles"] == 1
    assert "secret detail" not in repr(parsed)


def test_run_record_parses_identity_and_maps_blocked_report():
    run = {"id": 7, "display_title": "AgentTown centurion-nebula · github:o/r:1 · unit-1",
           "conclusion": "success", "created_at": "2026-12-07T10:00:00Z", "updated_at": "2026-12-07T10:04:00Z"}
    record = ledger.run_record(run, [{"steps": [model()]}], TAXONOMY, "agent-town-task.yml",
                               {"agentResult": "BLOCKED"})
    assert record["agentRef"] == "centurion-nebula" and record["taskRef"] == "github:o/r:1"
    assert record["modelSeconds"] == 180
    assert record["failure"]["layer"] == "L3"


def pr(number, title="t", branch="codex/12-x", body="", merged="2026-12-07T10:05:00Z"):
    return {"number": number, "title": title, "body": body, "head": {"ref": branch, "sha": "h"},
            "user": {"login": "someone"}, "created_at": "2026-12-07T10:00:00Z", "merged_at": merged,
            "closed_at": merged, "state": "closed"}


def test_pr_record_first_pass_needs_single_commit_and_green_first_check():
    green = [{"name": "render", "conclusion": "success"}]
    red = [{"name": "render", "conclusion": "failure"}]
    one = ledger.pr_record(pr(1), [{}], green, green)
    two = ledger.pr_record(pr(2), [{}, {}], red, green)
    assert one["firstPass"] and one["issues"] == [12] and one["producer"] == "codex"
    assert one["minutesToMerge"] == 5.0
    assert not two["firstPass"] and two["lastHeadCheck"] == "success"


def test_rework_and_revert_annotation():
    green = [{"name": "render", "conclusion": "success"}]
    a = ledger.pr_record(pr(1, title="feat: a", body="Closes #5"), [{}], green, green)
    b = ledger.pr_record(pr(2, title="fix: a again", body="Closes #5"), [{}], green, green)
    c = ledger.pr_record(pr(3, title='Revert "feat: a"', branch="revert-1"), [{}], green, green)
    records = ledger.annotate_rework([a, b, c])
    assert a["prsOnSameIssue"] == 2 and a["reverted"] and not b["reverted"]
    assert c["producer"] == "human"


def test_report_renders_pareto_and_producers():
    run = ledger.run_record({"id": 1, "conclusion": "failure", "display_title": "x"},
                            [{"steps": [model(), step(11, "Retain exact bounded patch and source receipt", "failure")]}],
                            TAXONOMY, "agent-town-task.yml")
    green = [{"name": "render", "conclusion": "success"}]
    text = ledger.render_report([run], ledger.annotate_rework([ledger.pr_record(pr(1), [{}], green, green)]))
    assert "patch-rejected-by-collector" in text and "| codex | 1 | 1 | 100.0%" in text


def files(*names):
    return [{"filename": n} for n in names]


def test_eval_candidate_needs_tests_code_and_single_issue():
    record = {"number": 9, "issues": [3], "producer": "codex", "additions": 1, "deletions": 1}
    good = eval_candidates.candidate(record, files("tests/test_a.py", "operations/a/run.py"), 12)
    assert good["area"] == "operations/a" and good["testFiles"] == ["tests/test_a.py"]
    assert eval_candidates.candidate(record, files("operations/a/run.py"), 12) is None
    assert eval_candidates.candidate(record, files("tests/test_a.py", "docs/a.md"), 12) is None
    assert eval_candidates.candidate(record, files("tests/test_a.py", "releases/x/pin.yaml"), 12) is None
    assert eval_candidates.candidate({**record, "issues": [3, 4]},
                                     files("tests/test_a.py", "operations/a/run.py"), 12) is None


def test_holdout_split_is_stable_and_salt_dependent():
    picks = [eval_candidates.split(n, "s1", 0.4) for n in range(200)]
    assert picks == [eval_candidates.split(n, "s1", 0.4) for n in range(200)]
    assert 50 < picks.count("holdout") < 110
    assert picks != [eval_candidates.split(n, "s2", 0.4) for n in range(200)]


def test_coarse_time_keeps_day_only(tmp_path):
    out = tmp_path / "x.jsonl"
    ledger.write_jsonl(out, [{"createdAt": "2026-12-07T10:00:00Z", "durationSeconds": 5}], coarse=True)
    assert ledger.read_jsonl(out) == [{"createdAt": "2026-12-07", "durationSeconds": 5}]


def test_interface_hint_names_new_files_and_functions_but_not_test_bodies(tmp_path):
    import subprocess
    hint_spec = importlib.util.spec_from_file_location("rsi_interface_hint", ROOT / "interface_hint.py")
    interface_hint = importlib.util.module_from_spec(hint_spec)
    hint_spec.loader.exec_module(interface_hint)
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    run("init", "-q")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    run("config", "commit.gpgsign", "false")
    (repo / "pkg" / "old.py").write_text("def kept():\n    return 1\n")
    run("add", ".")
    run("commit", "-qm", "parent")
    (repo / "pkg" / "old.py").write_text("def kept():\n    return 1\n\ndef added(x):\n    return x\n")
    (repo / "pkg" / "fresh.py").write_text("LIMIT = 3\n")
    (repo / "tests" / "test_x.py").write_text(
        "import importlib\nold = importlib.import_module('old')\nfrom fresh import LIMIT\n"
        "def test_x():\n    assert old.added(2) == 2 and old.kept() == 1 and LIMIT == 3  # SECRET-EXPECTATION\n")
    run("add", ".")
    run("commit", "-qm", "merge")
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    h = interface_hint.hint(repo, sha, ["tests/test_x.py"], ["pkg/old.py", "pkg/fresh.py"])
    assert h["newFiles"] == ["pkg/fresh.py"]
    assert h["newNames"]["pkg/old.py"] == ["added"]
    assert "LIMIT" in h["newNames"]["pkg/fresh.py"]
    text = interface_hint.render(h)
    assert "`added`" in text and "kept" not in text and "SECRET-EXPECTATION" not in text
