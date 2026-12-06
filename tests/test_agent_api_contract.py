import hashlib
import importlib.util
import json
from pathlib import Path
import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api/agent"
spec = importlib.util.spec_from_file_location("agent_api_generate", API / "generate.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

def test_five_actual_sdk_tools_and_compatible_transport():
    doc = json.loads((API / "openapi.json").read_text())
    assert doc == generator.document()
    assert set(doc["paths"]) == {"/mcp"}
    names = {x["name"] for x in doc["x-mcp-tools"]}
    assert names == {"dynamic_skill_search", "dynamic_skill_load", "dynamic_skill_submit",
                     "agent_directory_list", "agent_session_describe"}
    assert "operation_get" not in names
    for tool in doc["x-mcp-tools"]:
        Draft202012Validator.check_schema(tool["inputSchema"])
        assert tool["inputSchema"] == doc["components"]["schemas"][tool["name"]]
    request = doc["paths"]["/mcp"]["post"]["requestBody"]["content"]["application/json"]
    validator = Draft202012Validator({**doc, **request["schema"]})
    for example in request["examples"].values():
        validator.validate(example["value"])
    assert "typed business output schemas" in doc["x-verification"]["gaps"]
    assert doc["x-verification"]["realOAuth"].startswith("Not verified")

def test_export_binds_source_and_sdk_dependency():
    lock = json.loads((API / "source-lock.json").read_text())
    assert lock["revision"] == "fb0e6a2f9fcef6cd33613c2c547a49cead559a9a"
    assert lock["sdk"] == {"module": "github.com/modelcontextprotocol/go-sdk", "version": "v1.7.0"}
    assert {"platform/apps/tenant-mcp/go.mod", "platform/apps/tenant-mcp/go.sum"} <= lock["sources"].keys()
    assert hashlib.sha256((API / "source-tools.json").read_bytes()).hexdigest() == lock["exportSHA256"]
    workflow = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text())
    assert "agent-api" in workflow["jobs"]["render"]["needs"]
    steps = workflow["jobs"]["agent-api"]["steps"]
    assert any("api/agent/qa" in step.get("run", "") for step in steps)
    assert "actual SDK" in (API / "qa/conftest.py").read_text()
    # Source export equality is executed inside that mandatory real-source fixture,
    # not inferred from this digest test.

def test_same_scalar_bytes_and_no_credential_persistence():
    html = (API / "index.html").read_text()
    assert '../tenant/docs/scalar-1.87.0.js' in html
    assert "persistAuth: false" in html and "telemetry: false" in html
    assert "proxyUrl" not in html and "cdn.jsdelivr" not in html
    vendor = json.loads((ROOT / "api/tenant/docs/vendor-manifest.json").read_text())
    for name, digest in vendor["files"].items():
        assert hashlib.sha256((ROOT / "api/tenant/docs" / name).read_bytes()).hexdigest() == digest

def test_ownership_is_classification_not_authority_transfer():
    ownership = json.loads((ROOT / "api/ownership.json").read_text())
    assert ownership["authorityChanges"] is False
    assert ownership["compatibility"]["hostFacadeTools"] == 38
    ids = {x["id"] for x in ownership["components"]}
    for component in ownership["components"]:
        for contract in component["currentContracts"]:
            assert (ROOT / contract).is_file()
        assert set(component["dependencies"]) <= ids | {
            "cluster-network", "cluster-storage", "provider-backends"}
    exception = ownership["scopedExceptions"][0]
    contract = yaml.safe_load((ROOT / exception["contract"]).read_text())
    assert contract["spec"]["authorization"]["objectNames"] == ["tenant-provider-reconciler"]
    module = json.loads((ROOT / "modules/8i/module.json").read_text())
    assert module["spec"]["maturity"] == "contract-only"

