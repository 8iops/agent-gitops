import hashlib
import importlib.util
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import yaml

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api/tenant"
spec = importlib.util.spec_from_file_location("tenant_api_generate", API / "generate.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)


def test_projection_matches_pinned_producer_and_no_fictional_routes():
    document = json.loads((API / "openapi.json").read_text())
    assert document == generator.document()
    assert set(document["paths"]) == {"/mcp"}
    names = [tool["name"] for tool in document["x-mcp-tools"]]
    assert len(names) == len(set(names)) == 38
    assert {"tenant_namespace_create", "tenant_kubernetes_apply", "tenant_exposure_create", "runtime_source_credential", "runtime_image_build", "operation_get"} <= set(names)
    for schema in document["components"]["schemas"].values():
        Draft202012Validator.check_schema(schema)
    request = document["paths"]["/mcp"]["post"]["requestBody"]["content"]["application/json"]
    validator = Draft202012Validator({**document, **request["schema"]})
    for example in request["examples"].values():
        validator.validate(example["value"])
        validator.validate({**example["value"], "id": "request-1"})


def test_source_lifetime_and_closed_schema_are_preserved():
    schema = generator.document()["components"]["schemas"]["runtime_source_credential"]
    assert schema["properties"]["requested_ttl_seconds"]["maximum"] == 600
    assert schema["additionalProperties"] is False
    assert "plan_hash" in schema["properties"]


def test_scalar_assets_integrity_and_no_credential_persistence():
    manifest = json.loads((API / "docs/vendor-manifest.json").read_text())
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((API / "docs" / name).read_bytes()).hexdigest() == digest
    html = (API / "index.html").read_text()
    assert "persistAuth: false" in html and "telemetry: false" in html
    assert "proxyUrl" not in html and "cdn.jsdelivr" not in html
    assert "./openapi.json" in html


def test_pull_requests_get_one_short_check_and_no_macos_runner():
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        workflow = yaml.safe_load(path.read_text())
        triggers = workflow.get("on", workflow.get(True))
        if "pull_request" not in triggers or path.name == "cube-restricted-runtime-image.yml":
            continue
        assert path.name == "validate.yml", f"{path.name}: check after merge or in the release instead"
        assert list(workflow["jobs"]) == ["render"]
        assert workflow["jobs"]["render"]["timeout-minutes"] <= 2
        assert "macos" not in path.read_text()


def test_post_check_runs_the_contract_on_one_machine_within_a_limit():
    workflow = yaml.safe_load((ROOT / ".github/workflows/post-check.yml").read_text())
    assert workflow["concurrency"] == {"group": "post-check", "cancel-in-progress": False}
    job, = workflow["jobs"].values()
    assert job["timeout-minutes"] <= 12 and "strategy" not in job
    assert any("api/tenant/qa -q" in step.get("run", "") for step in job["steps"])
