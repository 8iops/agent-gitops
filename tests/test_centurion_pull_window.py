"""Replay an R640 cold pull with a simulated clock and no cluster writes."""
import io
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest
import yaml

from test_ssa_release_executor import executor


ROOT = Path(__file__).resolve().parents[1]
RELEASE = "agent-runtime-exact-centurion"
CONTRACT = yaml.safe_load((ROOT / "contracts" / f"{RELEASE}.yaml").read_text())
WINDOW = CONTRACT["spec"]["lifecycle"]["healthTimeoutSeconds"]


def test_observation_budget_includes_cold_pull_and_receipt():
    assert WINDOW == 1800
    for workflow, job, condition in [
        ("static-release", "execute", f"inputs.contract == 'contracts/{RELEASE}.yaml'"),
        ("agent-runtime-reconcile", "reconcile", f"matrix.release-id == '{RELEASE}'"),
    ]:
        jobs = yaml.safe_load((ROOT / ".github/workflows" / f"{workflow}.yml").read_text())["jobs"]
        budget = 100 if job == "execute" else 45
        assert condition + f" && {budget} ||" in jobs[job]["timeout-minutes"]
        steps = "\n".join(s.get("run", "") for s in jobs[job]["steps"])
        assert "--apply-only" in steps and "--require-healthy" in steps
        assert "operations/releases/observe_runtime.py" in steps


@pytest.mark.parametrize("ready_after", [1279, None])
def test_cold_pull_renews_identity_and_requires_ready_replicas(monkeypatch, ready_after):
    clock = [0]
    issued = []
    reads = []
    monkeypatch.setattr(executor, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://pipelines.actions.githubusercontent.com/token")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "fixture")
    monkeypatch.setenv("EXECUTOR_AUDIENCE", CONTRACT["spec"]["provenance"]["audience"])

    def token(request, timeout):
        issued.append(clock[0])
        return io.BytesIO(json.dumps({"value": f"fixture-{clock[0]}"}).encode())

    def sleep(seconds):
        clock[0] += seconds

    def read(argv, **kwargs):
        assert argv[0] == "kubectl" and argv[2:4] == ["get", "StatefulSet"]
        assert argv[1] == f"--token=fixture-{issued[-1]}" and clock[0] - issued[-1] < 180
        reads.append(clock[0])
        if len(reads) == 1:
            return subprocess.CompletedProcess(argv, 1, "", "connection reset by peer")
        ready = int(ready_after is not None and clock[0] >= ready_after)
        live = {"metadata": {"generation": 2}, "spec": {"replicas": 1},
                "status": {"observedGeneration": 2, "updatedReplicas": 1,
                           "readyReplicas": ready, "availableReplicas": ready}}
        return subprocess.CompletedProcess(argv, 0, json.dumps(live), "")

    monkeypatch.setattr(executor.urllib.request, "urlopen", token)
    worker = executor.Executor(runner=read, sleeper=sleep)
    target = {"apiVersion": "apps/v1", "kind": "StatefulSet",
              "metadata": {"name": "centurion-solaris", "namespace": "re8ch-centurion"}}
    healthy, reason = worker.wait_healthy([target], WINDOW)
    assert reads[:2] == [0, 1] and len(issued) >= 8
    if ready_after is None:
        assert not healthy and clock[0] == WINDOW and "replicas below desired" in reason
    else:
        assert healthy and ready_after <= clock[0] <= ready_after + 5
