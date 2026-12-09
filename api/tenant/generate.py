#!/usr/bin/env python3
"""Project reviewed producer input schemas onto the existing MCP HTTP transport."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PREFIXES = ("tenant_namespace_", "tenant_kubernetes_", "tenant_exposure_", "tenant_claim_",
            "service_instance_", "service_binding_", "runtime_image_")
NAMES = {"operation_get", "service_catalog_list", "tenant_capabilities_list",
         "tenant_usage_summary_get", "usage_summary_get", "usage_events_list"}


def document():
    lock = json.loads((ROOT / "source-lock.json").read_text())
    raw = (ROOT / "source-tools.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == lock["sources"]["platform/apps/tenant-mcp/tenant_tools.json"]
    credential = (ROOT / "source-credential-schema.json").read_bytes()
    assert hashlib.sha256(credential).hexdigest() == lock["credentialSchemaSHA256"]
    tools = [t for t in json.loads(raw) if t["name"].startswith(PREFIXES) or t["name"] in NAMES]
    tools.append({"name": "runtime_source_credential", "description": "Preview, issue or revoke repository-bound source read authorization. Runtime permissions still apply; no credential material is returned.", "inputSchema": json.loads(credential)})
    tools.sort(key=lambda t: t["name"])
    schemas = {}
    calls = []
    examples = {}
    for tool in tools:
        name = tool["name"]
        schemas[name] = tool["inputSchema"]
        calls.append({"title": name, "description": tool["description"], "type": "object", "additionalProperties": False,
                      "required": ["jsonrpc", "id", "method", "params"],
                      "properties": {"jsonrpc": {"const": "2.0"}, "id": {"type": ["string", "integer"]},
                                     "method": {"const": "tools/call"},
                                     "params": {"type": "object", "additionalProperties": False,
                                                "required": ["name", "arguments"],
                                                "properties": {"name": {"const": name}, "arguments": {"$ref": "#/components/schemas/" + name}}}}})
        # Only no-argument calls are valid examples without inventing tenant resources.
        if tool["inputSchema"].get("required"):
            continue
        examples[name] = {"summary": name, "value": {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}}
    error = {"type": "object", "required": ["code", "message"], "properties": {"code": {"type": "integer"}, "message": {"type": "string"}, "data": {}}}
    envelope = {"type": "object", "required": ["jsonrpc", "id"], "properties": {"jsonrpc": {"const": "2.0"}, "id": {"type": ["string", "integer", "null"]}, "result": {"type": "object"}, "error": error}, "oneOf": [{"required": ["result"], "not": {"required": ["error"]}}, {"required": ["error"], "not": {"required": ["result"]}}]}
    return {"openapi": "3.1.0", "info": {"title": "RE8CH Host Integration Facade", "version": "0.1.0", "description": "Host integration facade on the existing JSON-RPC MCP transport; these are not independent Agent APIs. Tool input schemas are pinned from the producer; no new REST endpoints are introduced. Authorization, active organization and runtime grants remain authoritative. Result payloads are currently untyped and are a contract gap. See README for business lifecycle and audit acceptance."},
            "servers": [{"url": "http://127.0.0.1:19448", "description": "Local producer only; select an explicitly authorized endpoint for manual use"}],
            "security": [{"bearerAuth": []}],
            "paths": {"/mcp": {"post": {"operationId": "tenantMcpCall", "summary": "Call a tenant tool over MCP JSON-RPC", "description": "Accept application/json and text/event-stream. HTTP 200 can contain JSON-RPC error or result.isError=true and is not business success. Initialize/session negotiation and streaming are outside this focused tools/call document.",
                "parameters": [{"name": "Accept", "in": "header", "required": True, "schema": {"type": "string", "const": "application/json, text/event-stream"}}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {"oneOf": calls}, "examples": examples}}},
                "responses": {"200": {"description": "JSON-RPC success or error envelope; inspect the business result", "content": {"application/json": {"schema": envelope, "examples": {"protocolError": {"value": {"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "Invalid params"}}}}}, "text/event-stream": {"schema": {"type": "string"}}}}, **{str(s): {"description": d} for s, d in [(400, "Invalid protocol request"), (401, "Missing or invalid identity"), (403, "Denied"), (404, "Endpoint not found"), (405, "Method not allowed"), (406, "Unsupported Accept"), (413, "Request too large"), (415, "Unsupported media type"), (429, "Rate limited"), (503, "Identity or backend unavailable")]}}}}},
            "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}, "schemas": schemas},
            "x-producer": lock, "x-mcp-tools": [{"name": t["name"], "description": t["description"], "inputSchema": {"$ref": "#/components/schemas/" + t["name"]}} for t in tools],
            "x-verification": {"generatedTests": "local producer anonymous-denial boundary only", "businessAcceptance": "https://github.com/re8ch/service-backend/issues/4281", "privateBuildAcceptance": "https://github.com/re8ch/service-backend/issues/4364", "gaps": ["typed business output schemas", "full MCP protocol/session coverage", "authenticated generative lifecycle", "native operation lookup coverage", "build original actor and parent correlation", "underlying audit availability and retention", "Ceph and cross-node recovery", "private source/build/revoke live lifecycle"]}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(document(), indent=2, ensure_ascii=False) + "\n"
    path = ROOT / "openapi.json"
    if args.check:
        assert path.read_text() == output, "OpenAPI projection drift; run api/tenant/generate.py"
    else:
        path.write_text(output)
