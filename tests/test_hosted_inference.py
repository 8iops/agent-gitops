from pathlib import Path

import yaml


def test_hosted_inference_uses_gateway_without_calendar_gate():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/agent-town-task.yml").read_text()
    assert "AGENT_TOWN_COLLEAGUE_EXPIRES_AT" not in workflow
    job, = yaml.safe_load(workflow)["jobs"].values()
    assert 0 < job["timeout-minutes"] <= 30
    commands = "\n".join(step.get("run", "") for step in job["steps"])
    assert commands.index("task-contract.mjs prepare") < commands.index(
        "model-attribution-proxy.py"
    ) < commands.index("copilot --prompt")
