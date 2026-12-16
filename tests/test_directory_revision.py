import json
from pathlib import Path
import runpy

import pytest

module = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "operations/catalog-directory/revision.py"))
audience = "https://demo.service.re8ch.com"


def test_projection():
    source = json.loads(module["SOURCE"].read_text())
    document = module["revision"](source, audience)
    spec = document["openapi"]
    assert spec["servers"] == [{"url": audience}]
    assert list(spec["paths"]) == ["/v1/agents"]
    item = spec["paths"]["/v1/agents"]
    assert list(item) == ["get"]
    op = item["get"]
    assert not {"parameters", "requestBody", "servers"} & op.keys()
    assert op["operationId"] == "list_agents"
    assert op["x-native-operation-id"] == "listAgents"
    assert op["x-re8ch-scopes"] == document["allowedScopes"] == ["agents.read"]
    schema = op["responses"]["200"]["content"]["application/json"]["schema"]
    result = schema["properties"]["result"]
    assert set(result["required"]) == {"organizationRef", "agents"}
    agent = result["properties"]["agents"]["items"]
    assert set(agent["required"]) == {"agentRef", "displayName", "activityCategory",
                                      "heartbeatAt", "state", "statusStartedAt", "expiresAt"}
    assert set(agent["properties"]) == set(agent["required"]) | {"avatarUrl"}


@pytest.mark.parametrize("case", ["private", "stale", "tenant", "public", "url"])
def test_deny_drift(case):
    source = json.loads(module["SOURCE"].read_text())
    fields = source["components"]["schemas"]["Agents"]["properties"]["agents"]["items"]["properties"]
    if case == "private":
        fields["sessionToken"] = {"type": "string"}
    if case == "stale":
        del fields["expiresAt"]
    if case == "tenant":
        source["paths"]["/v1/agents"]["get"]["parameters"] = [{"name": "tenant"}]
    if case == "public":
        source["security"] = []
    with pytest.raises(ValueError):
        module["revision"](source, audience + "/other" if case == "url" else audience)
