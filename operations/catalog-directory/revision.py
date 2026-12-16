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


def revision(source, audience):
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]*\.service\.re8ch\.com", audience):
        raise ValueError("invalid service audience")
    item = source["paths"][PATH]
    op = item["get"]
    schemes = source["components"]["securitySchemes"]
    if (source["openapi"] != "3.1.0" or source["security"] != [{"bearerAuth": []}]
            or schemes["bearerAuth"] != {"type": "http", "scheme": "bearer"}
            or set(item) != {"get"} or set(op) != {"operationId", "responses"}
            or op["operationId"] != "listAgents"):
        raise ValueError("directory operation changed")
    schema = copy.deepcopy(op["responses"]["200"]["content"]["application/json"]["schema"])
    envelope = closed(schema, {"operationId", "result"})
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
    get = {"operationId": "list_agents", "x-native-operation-id": "listAgents",
           "summary": "List live agents in the authenticated active organization",
           "x-re8ch-scopes": [SCOPE],
           "responses": {"200": {"description": "Organization directory",
                                 "content": {"application/json": {"schema": schema}}}}}
    return {"toolRef": "tool://8iops/agent-directory", "providerAudience": audience,
            "allowedScopes": [SCOPE],
            "openapi": {"openapi": "3.1.0", "servers": [{"url": audience}],
                        "info": {"title": "8i Live Directory", "version": "1"},
                        "security": source["security"], "components": {"securitySchemes": {"bearerAuth": schemes["bearerAuth"]}},
                        "paths": {PATH: {"get": get}}}}


if __name__ == "__main__":
    print(json.dumps(revision(json.loads(SOURCE.read_text()), sys.argv[1]), sort_keys=True))
