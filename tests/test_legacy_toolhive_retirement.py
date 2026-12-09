import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
RETIREMENTS = json.loads((ROOT / "operations/releases/retirements.json").read_text())["toolhive-system"]


def test_legacy_toolhive_retirement_is_exact_and_excludes_current_tools():
    assert len(RETIREMENTS) == 32
    assert len(set(RETIREMENTS)) == len(RETIREMENTS)
    assert not any(name.endswith(suffix) for name in RETIREMENTS for suffix in (
        "/re8ch-native", "/re8ch-native-issuer", "/tenant-api-backend",
        "/tenant-public", "/cloud-disk-mcp",
    ))
    assert {
        "gateway.networking.k8s.io/HTTPRoute/toolhive-system/connectool-cloud-mcp",
        "gateway.networking.k8s.io/HTTPRoute/toolhive-system/tenant-mcp",
        "networking.k8s.io/NetworkPolicy/toolhive-system/stalwart-agent-tools-shadow",
        "toolhive.stacklok.dev/MCPServer/toolhive-system/stalwart-agent-tools-shadow",
        "networking.k8s.io/NetworkPolicy/toolhive-system/stalwart-agent-tools-shadow-v2",
        "core/ServiceAccount/toolhive-system/stalwart-agent-tools",
        "toolhive.stacklok.dev/MCPGroup/toolhive-system/collaboration-user-shadow",
        "toolhive.stacklok.dev/MCPServer/toolhive-system/stalwart-agent-tools-shadow-v2",
    } <= set(RETIREMENTS)


def test_contract_prunes_only_the_reviewed_retirement_set():
    contract = yaml.safe_load((ROOT / "contracts/agent-runtime-domain-toolhive-system.yaml").read_text())
    lifecycle = contract["spec"]["lifecycle"]
    assert lifecycle["prune"] is True
    assert lifecycle["deletionAllowlist"] == sorted(RETIREMENTS)


def test_rendered_toolhive_state_has_no_shadow_or_dangling_routes():
    resources = [
        item for item in yaml.safe_load_all(
            (ROOT / "releases/agent-runtime-domain-toolhive-system/resources.yaml").read_text()
        ) if item
    ]
    identities = {(item["kind"], item["metadata"]["name"]) for item in resources}
    assert ("MCPServer", "stalwart-agent-tools-shadow-v2") not in identities
    assert ("NetworkPolicy", "stalwart-agent-tools-shadow-v2") not in identities
    assert ("MCPGroup", "collaboration-user-shadow") not in identities
    assert ("ServiceAccount", "stalwart-agent-tools") not in identities
    assert ("MCPServer", "stalwart-agent-tools-shadow") not in identities
    assert ("NetworkPolicy", "stalwart-agent-tools-shadow") not in identities
    assert ("HTTPRoute", "connectool-cloud-mcp") not in identities
    assert ("HTTPRoute", "tenant-mcp") not in identities


def test_generated_role_has_exact_delete_permissions():
    access = list(yaml.safe_load_all((ROOT / "operations/releases/domain-access.yaml").read_text()))
    role = next(obj for obj in access if obj.get("kind") == "Role" and obj["metadata"]["name"] == "agent-runtime-domain-toolhive-system")
    delete_rules = [rule for rule in role["rules"] if rule["verbs"] == ["get", "delete"]]
    actual = {
        f"{rule['apiGroups'][0]}/{resource}/{name}"
        for rule in delete_rules
        for resource in rule["resources"]
        for name in rule["resourceNames"]
    }
    expected = set()
    plural = json.loads((ROOT / "operations/releases/resource-types.json").read_text())
    plural.update({
        "core/ServiceAccount": "serviceaccounts",
        "gateway.networking.k8s.io/HTTPRoute": "httproutes",
        "networking.k8s.io/NetworkPolicy": "networkpolicies",
        "toolhive.stacklok.dev/MCPGroup": "mcpgroups",
        "toolhive.stacklok.dev/MCPServer": "mcpservers",
    })
    for identity in RETIREMENTS:
        api, kind, namespace, name = identity.split("/", 3)
        assert namespace == "toolhive-system"
        rule_api = "" if api == "core" else api
        expected.add(f"{rule_api}/{plural[f'{api}/{kind}']}/{name}")
    assert actual == expected
