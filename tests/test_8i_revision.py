from pathlib import Path
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime/8i/qa"))
from revision import JOBS, STEP, prior_success


@pytest.mark.parametrize("condition", ["exact", "branch", "head", "fork", "failed", "skipped", "current"])
def test_reuse_requires_an_actual_success_for_the_same_revision(condition):
    repo = "example/runtime"
    run = dict(id=99, run_attempt=1, head_sha="head", head_repository=dict(full_name=repo),
               event="workflow_dispatch", path=".github/workflows/8i-runtime-release.yml",
               head_branch="main")
    job = dict(name="release", head_sha="head", conclusion="success", html_url="proof",
               steps=[dict(name=STEP, conclusion="success")])
    if condition == "branch":
        run["head_branch"] = "other"
    if condition == "head":
        run["head_sha"] = "changed"
    if condition == "fork":
        run["head_repository"]["full_name"] = "fork/runtime"
    if condition == "failed":
        job["conclusion"] = "failure"
    if condition == "skipped":
        job["steps"][0]["conclusion"] = "skipped"
    if condition == "current":
        run["id"] = 100

    def fetch(path):
        return {"workflow_runs": [run]} if "workflows" in path else {"jobs": [job]}

    found = prior_success(fetch, repo, "workflow_dispatch", "head", 100, 1)
    assert found == ("proof" if condition == "exact" else None)


def test_single_product_entrypoint():
    for workflow, job in JOBS.values():
        doc = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text())
        steps = doc["jobs"][job]["steps"]
        assert [s.get("name") for s in steps if s.get("run") == "bash runtime/8i/test-postgres.sh"] == [STEP]
        assert not any("go test -C runtime/8i " in s.get("run", "") for s in steps)
