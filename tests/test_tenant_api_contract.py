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


def test_required_render_check_fails_if_contract_job_did_not_succeed():
    workflow = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text())
    render = workflow["jobs"]["render"]
    assert render["needs"] == ["tenant-api", "agent-api", "catalog-migrations", "product-runtime", "native-cli", "repository-tests"]
    assert render["if"] == "always()"
    gate = render["steps"][0]
    assert gate["env"]["CONTRACT_RESULT"] == "${{ needs.tenant-api.result }}"
    assert gate["run"] == 'test "$CONTRACT_RESULT" = success'
