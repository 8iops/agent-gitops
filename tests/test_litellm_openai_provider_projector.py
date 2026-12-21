from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]


def test_openai_projector_seed_is_isolated_and_patch_only():
    path = ROOT / "operations/releases/platform-root-seed/litellm-openai-provider-projector-access.yaml"
    items = [item for item in yaml.safe_load_all(path.read_text()) if item]
    secret = next(item for item in items if item["kind"] == "Secret")
    role = next(item for item in items if item["kind"] == "Role")
    binding = next(item for item in items if item["kind"] == "RoleBinding")

    assert secret == {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "litellm-openai-provider-credentials", "namespace": "llm-gateway"},
        "type": "Opaque",
    }
    assert role["rules"] == [{
        "apiGroups": [""],
        "resources": ["secrets"],
        "resourceNames": ["litellm-openai-provider-credentials"],
        "verbs": ["patch"],
    }]
    assert binding["subjects"] == [{
        "apiGroup": "rbac.authorization.k8s.io",
        "kind": "Group",
        "name": "re8ch:release-executor:agent-runtime",
    }]


def test_projector_workflow_is_protected_and_does_not_persist_keys():
    workflow = yaml.safe_load((ROOT / ".github/workflows/static-release.yml").read_text())
    assert workflow.get("on", workflow.get(True))["workflow_dispatch"]["inputs"]["project_litellm_openai"]["default"] is False
    job = workflow["jobs"]["execute"]
    assert job["environment"] == "${{ needs.validate.outputs.environment }}"
    step, = [s for s in job["steps"] if "project_litellm.py" in s.get("run", "")]
    for guard in ("success()", "inputs.project_litellm_openai", "inputs.expected_source_commit == github.sha",
                  "release-executor-agent-runtime", "contracts/agent-runtime-domain-llm-gateway.yaml",
                  "outputs.namespace == 'llm-gateway'", "outputs.cluster == 're8ch'"):
        assert guard in step["if"]
    text = step["run"] + (ROOT / "operations/releases/project_litellm.py").read_text()
    assert "/api/v1/namespaces/llm-gateway/secrets/litellm-openai-provider-credentials" in text
    assert "redirect=False" in text and "preload_content=False" in text
    assert "get deployment/litellm -o json" in text
    assert "rollout status" not in text
    assert ".metadata.generation == .status.observedGeneration" in text
    assert "litellm-provider-credentials" not in text
    assert "kubectl get" not in text
    assert "provider.patch.json" not in text
    assert "stringData" in text
