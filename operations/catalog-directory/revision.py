"""Generate the read-only provider revision from the 8i API contract."""
import copy
import json
from pathlib import Path
import re
import sys

SOURCE = Path(__file__).resolve().parents[2] / "runtime/8i/openapi.json"
PATH = "/v1/agents"
SCOPE = "agents.read"
FIELDS = {"agentRef", "displayName", "avatarUrl", "activityCategory", "state",
          "heartbeatAt", "statusStartedAt", "expiresAt"}


def closed(schema, fields):
    if (schema.get("type") != "object" or schema.get("additionalProperties") is not False
            or set(schema["properties"]) != fields):
        raise ValueError("unexpected response fields")
    return schema["properties"]


def revision(source, audience, *, catalog=False):
    path = "/v1/catalog" if catalog else PATH
    operation = "listCatalog" if catalog else "listAgents"
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]*\.service\.re8ch\.com", audience):
        raise ValueError("invalid service audience")
    item = source["paths"][path]
    op = item["get"]
    schemes = source["components"]["securitySchemes"]
    if (source["openapi"] != "3.1.0" or source["security"] != [{"bearerAuth": []}]
            or schemes["bearerAuth"] != {"type": "http", "scheme": "bearer"}
            or set(item) != {"get"} or set(op) != {"operationId", "responses"}
            or op["operationId"] != operation):
        raise ValueError("directory operation changed")
    schema = copy.deepcopy(op["responses"]["200"]["content"]["application/json"]["schema"])
    envelope = closed(schema, {"operationId", "result"})
    if catalog:
        if envelope["result"] != {"$ref": "#/components/schemas/Catalog"}:
            raise ValueError("unexpected catalog response")
        envelope["result"] = copy.deepcopy(source["components"]["schemas"]["Catalog"])
        props = closed(envelope["result"], {"organizationRef", "items"})
        closed(props["items"]["items"], {"serverRef", "ownerOrganization", "revision",
                                        "sequence", "toolName", "inputSchema", "definition"})
    else:
        if envelope["result"] != {"$ref": "#/components/schemas/Agents"}:
            raise ValueError("unexpected response type")
        result = copy.deepcopy(source["components"]["schemas"]["Agents"])
        envelope["result"] = result
        fields = closed(result, {"organizationRef", "agents"})
        agent = fields["agents"]["items"]
        values = closed(agent, FIELDS)
        if (fields["organizationRef"] != {"type": "string"} or fields["agents"]["type"] != "array"
                or set(result["required"]) != {"organizationRef", "agents"}
                or any(values[name] != {"type": "string", "format": "date-time"}
                       for name in ("heartbeatAt", "statusStartedAt", "expiresAt"))
                or any(values[name] != {"type": "string"}
                       for name in ("agentRef", "displayName", "avatarUrl", "activityCategory"))
                or values["state"] != {"enum": ["idle", "working", "waiting", "degraded", "offline"]}):
            raise ValueError("unexpected directory schema")
        # The live handler always supplies all three status fields.
        agent["required"] = sorted(FIELDS - {"avatarUrl"})
    scope = "catalog.read" if catalog else SCOPE
    get = {"operationId": "list_catalog" if catalog else "list_agents", "x-native-operation-id": operation,
           "summary": "List tools visible to the active organization" if catalog else "List live agents in the authenticated active organization",
           "x-re8ch-scopes": [scope],
           "responses": {"200": {"description": "Organization directory",
                                 "content": {"application/json": {"schema": schema}}}}}
    return {"toolRef": "tool://8iops/tool-catalog" if catalog else "tool://8iops/agent-directory", "providerAudience": audience,
            "allowedScopes": [scope],
            "openapi": {"openapi": "3.1.0", "servers": [{"url": audience}],
                        "info": {"title": "8i Tool Catalog" if catalog else "8i Live Directory", "version": "1"},
                        "security": source["security"], "components": {"securitySchemes": {"bearerAuth": schemes["bearerAuth"]}},
                        "paths": {path: {"get": get}}}}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("audience")
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()
    print(json.dumps(revision(json.loads(SOURCE.read_text()), args.audience, catalog=args.catalog), sort_keys=True))
