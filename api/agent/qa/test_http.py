"""Real HTTP transport and producer handlers, with explicit verification scopes."""
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from hypothesis import Phase, settings
import pytest
import schemathesis
from schemathesis.generation.modes import GenerationMode

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = json.loads((ROOT / "openapi.json").read_text())
SCHEMA = schemathesis.openapi.from_dict(DOCUMENT)
AUTH_SCHEMA = schemathesis.openapi.from_dict(DOCUMENT)
# This property tests schema-valid POST inputs under a fixed trusted fixture actor.
# Explicit malformed-input/anonymous tests cover rejection without replacing a
# generated invalid header and falsely marking it as an accepted negative case.
AUTH_SCHEMA.config.generation.modes = [GenerationMode.POSITIVE]

@AUTH_SCHEMA.auth()
class LocalFixtureAuth:
    def get(self, case, context):
        return "fixture-owner"
    def set(self, case, data, context):
        case.headers = {**(case.headers or {}), "Authorization": "Bearer " + data}


def rpc(processes, name, arguments, user="owner", session=None, method="tools/call"):
    fixture = processes["fixture"]
    params = {"name": name, "arguments": arguments} if method == "tools/call" else arguments
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Authorization": "Bearer " + fixture["tokens"][user], "Mcp-Protocol-Version": "2025-03-26"}
    if session:
        headers["Mcp-Session-Id"] = session
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    request = Request(fixture["baseURL"] + "/mcp", data=body, headers=headers)
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    raw = response.read()
    data = json.loads(raw) if response.status == 200 else {"error": {"message": raw.decode(errors="replace")}}
    return response.status, data, response.headers.get("Mcp-Session-Id")

def initialize(processes, user="owner"):
    status, body, session = rpc(processes, "", {"protocolVersion": "2025-03-26",
        "clientInfo": {"name": "contract-test", "version": "1"}, "capabilities": {}}, user=user, method="initialize")
    assert status == 200 and "result" in body and session
    return session

@pytest.fixture
def owner_session(processes):
    return initialize(processes)

@SCHEMA.parametrize()
@settings(max_examples=20, deadline=None)
def test_generated_anonymous_denial_on_production_http(case, processes):
    response = case.call(base_url=processes["anonymous"], headers={"Accept": "application/json, text/event-stream"})
    case.validate_response(response)
    assert response.status_code == 401

@pytest.mark.parametrize("tool", DOCUMENT["x-mcp-tools"], ids=lambda t: t["name"])
def test_each_actual_tool_denied_anonymous(tool, processes):
    request = Request(processes["anonymous"] + "/mcp", data=json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": tool["name"], "arguments": {}}}).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=5)
    assert error.value.code == 401

@AUTH_SCHEMA.parametrize()
@settings(max_examples=12, phases=(Phase.generate,), deadline=None)
def test_generated_fixture_authenticated_transport(case, processes):
    owner_session = initialize(processes)
    response = case.call(base_url=processes["fixture"]["baseURL"], headers={
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer fixture-owner", "Mcp-Session-Id": owner_session,
        "Mcp-Protocol-Version": "2025-03-26"})
    case.validate_response(response)
    assert response.status_code in (200, 400, 406, 413, 415), response.text
    # Focused POST tools/call fuzzing excludes transport-method coverage examples:
    # GET streaming and DELETE session close are outside this document and would
    # invalidate this initialized fixture session. They remain an explicit gap.
    # A schema-valid transport response is not successful business execution.

def test_registered_fixture_schema_matches_actual_producer(processes, owner_session):
    status, body, _ = rpc(processes, "", {}, session=owner_session, method="tools/list")
    assert status == 200
    actual = {t["name"]: t["inputSchema"] for t in body["result"]["tools"]}
    expected = {t["name"]: t["inputSchema"] for t in DOCUMENT["x-mcp-tools"]}
    assert actual == expected

def test_published_personal_workflow_visibility_and_denial(processes, owner_session):
    ref = processes["fixture"]["personalSkillRef"]
    status, body, _ = rpc(processes, "dynamic_skill_search", {"query": "fixture"}, session=owner_session)
    assert status == 200 and not body["result"].get("isError")
    assert any(x["skillRef"] == ref for x in body["result"]["structuredContent"]["matches"])
    status, body, _ = rpc(processes, "dynamic_skill_load", {"skillRef": ref, "instruction": "inspect"}, session=owner_session)
    assert status == 200 and not body["result"].get("isError")
    other = initialize(processes, "other")
    _, body, _ = rpc(processes, "dynamic_skill_load", {"skillRef": ref, "instruction": "inspect"}, user="other", session=other)
    assert body["result"]["isError"] is True

def test_draft_and_role_boundaries(processes, owner_session):
    _, body, _ = rpc(processes, "dynamic_skill_submit", {"name": "contract-draft",
        "description": "Local draft", "workflow": "Inspect fixture only", "visibility": "personal"}, session=owner_session)
    assert not body["result"].get("isError")
    ref = body["result"]["structuredContent"]["skillRef"]
    _, body, _ = rpc(processes, "dynamic_skill_load", {"skillRef": ref, "instruction": "inspect"}, session=owner_session)
    assert body["result"]["isError"] is True
    viewer = initialize(processes, "viewer")
    _, body, _ = rpc(processes, "dynamic_skill_submit", {"name": "denied-draft",
        "description": "Denied", "workflow": "No execution"}, user="viewer", session=viewer)
    assert body["result"]["isError"] is True

def test_directory_and_initialized_session_description(processes, owner_session):
    _, body, _ = rpc(processes, "agent_directory_list", {}, session=owner_session)
    result = body["result"]["structuredContent"]
    assert result["organizationRef"] == "acme"
    assert result["agents"][0]["agentRef"] == "fixture-agent"
    _, body, _ = rpc(processes, "agent_session_describe",
        {"displayName": "Fixture reviewer", "activityCategory": "review"}, session=owner_session)
    assert not body["result"].get("isError")
    assert body["result"]["structuredContent"]["published"] is True
    status, body, _ = rpc(processes, "agent_session_describe",
        {"displayName": "No session", "activityCategory": "review"})
    assert status != 200 or body.get("error") or body.get("result", {}).get("isError")


@pytest.mark.parametrize("tool", DOCUMENT["x-mcp-tools"], ids=lambda t: t["name"])
def test_sdk_rejects_undeclared_arguments(tool, processes, owner_session):
    _, body, _ = rpc(processes, tool["name"], {"undeclared": True}, session=owner_session)
    assert body.get("error") or body.get("result", {}).get("isError")
