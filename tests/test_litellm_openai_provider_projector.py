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
    path = ROOT / ".github/workflows/litellm-openai-provider-credentials.yml"
    text = path.read_text()
    workflow = yaml.safe_load(text)
    assert workflow.get("on", workflow.get(True)) == {"workflow_dispatch": None}
    job = workflow["jobs"]["project"]
    assert job["environment"] == "release-executor-agent-runtime"
    assert "patch secret litellm-openai-provider-credentials" in text
    assert "--patch-file=/dev/stdin" in text
    assert "rollout status deployment/litellm" in text
    assert "litellm-provider-credentials" not in text
    assert "kubectl get" not in text
    assert "provider.patch.json" not in text
    assert "stringData" in text
