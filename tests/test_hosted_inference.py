from pathlib import Path

import yaml


def test_hosted_inference_uses_gateway_without_calendar_gate():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / ".github/workflows/agent-town-task.yml").read_text()
    assert "AGENT_TOWN_COLLEAGUE_EXPIRES_AT" not in workflow
    jobs = yaml.safe_load(workflow)["jobs"]
    assert set(jobs) == {"analyze", "pulsar", "redshift"}
    for role in ("pulsar", "redshift"):
        signer = jobs[role]
        assert signer["environment"] == "8i-" + role
        assert signer["permissions"] == {"contents": "read", "id-token": "write"}
        assert "re8ch-enterprise-delivery[bot]" in signer["if"]
        assert 0 < signer["timeout-minutes"] <= 5
    assert jobs["redshift"]["needs"] == "pulsar"
    job = jobs["analyze"]
    assert "APP_SIGNING_PEM" not in str(job)
    assert 0 < job["timeout-minutes"] <= 30
    commands = "\n".join(step.get("run", "") for step in job["steps"])
    assert commands.index("task-contract.mjs prepare") < commands.index(
        "model-attribution-proxy.py"
    ) < commands.index("copilot --prompt")
