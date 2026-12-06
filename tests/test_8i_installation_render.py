"""Customer render closure, not deployment qualification."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest
import jsonschema

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("installation_render", ROOT / "operations/modules/render_installation.py")
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)

def binding(which="a"):
    return json.loads((ROOT / f"modules/8i/examples/installation-{which}.json").read_text())

def test_two_customer_renders_have_distinct_installation_and_no_host_snapshot():
    a, b = renderer.render(binding()), renderer.render(binding("b"))
    assert a["installation"]["acceptedStateKey"] != b["installation"]["acceptedStateKey"]
    assert a["installation"]["objectsDigest"] != b["installation"]["objectsDigest"]
    for rendered in (a, b):
        assert [x["kind"] for x in rendered["objects"]] == ["Deployment", "Service"]
        text = json.dumps(rendered)
        for forbidden in ("tenant-infrastructure", "db-rw.re8ch.com", "kube-system", "hostPath", "nodeAffinity", "clusterRole"):
            assert forbidden not in text
        pod = rendered["objects"][0]["spec"]["template"]["spec"]
        assert pod["automountServiceAccountToken"] is False
        env = {e["name"]: e for e in pod["containers"][0]["env"]}
        assert env["EIGHTI_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {"name": "product-database", "key": "dsn"}
        assert env["EIGHTI_LISTEN"]["value"] == ":8080"
        assert "TENANT_MCP_HERMETIC_SQLITE" not in env
        assert not rendered["installation"]["activationPermitted"]

def test_deterministic_render_and_no_false_install_receipt(tmp_path):
    value = binding()
    assert renderer.render(value) == renderer.render(copy.deepcopy(value))
    subprocess.run([sys.executable, str(ROOT / "operations/modules/render_installation.py"),
                    str(ROOT / "modules/8i/examples/installation-a.json"), "--output", str(tmp_path)], check=True)
    record = json.loads((tmp_path / "installation.json").read_text())
    assert record["status"] == "rendered-not-installed"
    assert record["bindingDigest"] == renderer.digest(value)
    assert json.loads((tmp_path / "objects.json").read_text())["items"] == renderer.render(value)["objects"]
    result = subprocess.run([sys.executable, str(ROOT / "operations/modules/render_installation.py"),
                             str(ROOT / "modules/8i/examples/installation-a.json"), "--output", str(tmp_path / "not-written"),
                             "--require-qualified"], capture_output=True)
    assert result.returncode != 0 and not (tmp_path / "not-written").exists()

@pytest.mark.parametrize("mutation", ["secret-value", "mutable-image", "endpoint-userinfo", "endpoint-query", "unexpected", "namespace"])
def test_bad_customer_inputs_fail_closed(mutation):
    value = binding()
    if mutation == "secret-value":
        value["spec"]["databaseSecretRef"]["value"] = "do-not-store"
    elif mutation == "mutable-image":
        value["spec"]["runtimeArtifact"]["image"] = "example/runtime:latest"
    elif mutation == "endpoint-userinfo":
        value["spec"]["identity"]["organizationResolver"] = "https://user:password@example.test/user"
    elif mutation == "endpoint-query":
        value["spec"]["identity"]["organizationResolver"] += "?token=secret"
    elif mutation == "unexpected":
        value["spec"]["hostPath"] = "/host"
    else:
        value["spec"]["namespace"] = "../outside"
    with pytest.raises((ValueError, jsonschema.ValidationError)):
        renderer.render(value)

def test_runtime_lock_explains_unqualified_current_producer():
    lock = json.loads((ROOT / "modules/8i/runtime.lock.json").read_text())
    assert lock["runtimeArtifact"] is None
    assert lock["producerRepository"] == "8iops/agent-gitops"
    assert "tenant-mcp" not in json.dumps(binding()["spec"]["runtimeArtifact"])
    assert lock["qualificationGaps"]

