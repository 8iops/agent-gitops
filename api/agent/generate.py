#!/usr/bin/env python3
"""Document five real producer tools; this is a static projection, not a runtime."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "tenant/generate.py"

def document():
    lock = json.loads((ROOT / "source-lock.json").read_text())
    raw = (ROOT / "source-tools.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != lock["exportSHA256"]:
        raise ValueError("SDK export hash differs from reviewed source lock")
    tools = json.loads(raw)
    expected = {"dynamic_skill_search", "dynamic_skill_load", "dynamic_skill_submit",
                "agent_directory_list", "agent_session_describe"}
    if len(tools) != 5 or {t["name"] for t in tools} != expected:
        raise ValueError("Agent projection must contain exactly the reviewed five tools")
    spec = importlib.util.spec_from_file_location("tenant_transport_projection", BASE)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    # Reuse the existing JSON-RPC transport/envelope; never introduce REST routes.
    result = base.document()
    result["info"] = {"title": "8i Agent API", "version": "0.1.0", "description":
        "Five existing Agent tools from the shared service-backend producer. Documentation selection only: no separate Agent runtime or new endpoint. Identity, active organization, session custody and database authority remain host capabilities. HTTP 200 may contain a protocol or tool error."}
    result["servers"] = [{"url": "http://127.0.0.1:19449", "description": "Explicit local producer/fixture only; not a deployed Agent endpoint"}]
    result["components"]["schemas"] = {t["name"]: t["inputSchema"] for t in tools}
    post = result["paths"]["/mcp"]["post"]
    template = post["requestBody"]["content"]["application/json"]["schema"]["oneOf"][0]
    calls = []
    for t in tools:
        call = json.loads(json.dumps(template))
        call["title"], call["description"] = t["name"], t["description"]
        call["properties"]["params"]["properties"]["name"] = {"const": t["name"]}
        call["properties"]["params"]["properties"]["arguments"] = {"$ref": "#/components/schemas/" + t["name"]}
        calls.append(call)
    post["operationId"] = "agentMcpCall"
    post["summary"] = "Call an existing Agent tool over the shared MCP transport"
    post["requestBody"]["content"]["application/json"] = {"schema": {"oneOf": calls}, "examples": {
        "directory": {"summary": "List active-organization agents", "value":
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "agent_directory_list", "arguments": {}}}},
        "search": {"summary": "Search reviewed workflows", "value":
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "dynamic_skill_search", "arguments": {"query": "review"}}}}
    }}
    result["x-producer"] = lock
    result["x-mcp-tools"] = tools
    result["x-verification"] = {
        "anonymous": "Schemathesis HTTP requests against exact producer process; unauthenticated denial only",
        "fixtureAuthenticated": "Actual SDK registration and handlers with isolated synthetic identities/Identity RPC; not OAuth or production DB",
        "realOAuth": "Not verified by this projection",
        "gaps": ["typed business output schemas", "full MCP session/streaming generative coverage",
                 "live OAuth/credential lifecycle", "production DB migrations", "operation ledger trace completeness",
                 "standalone Agent runtime and portable installation"],
        "ownership": "../ownership.json"}
    return result

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    output = json.dumps(document(), indent=2, ensure_ascii=False) + "\n"
    path = ROOT / "openapi.json"
    if args.check:
        if path.read_text() != output:
            raise ValueError("Agent projection drift; run api/agent/generate.py")
    else:
        path.write_text(output)

