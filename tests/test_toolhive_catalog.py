import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_toolhive_catalog_uses_canonical_openoauth_resource():
    documents = yaml.safe_load_all((ROOT / "clusters/re8ch/resources.yaml").read_text())
    catalog = next(
        document
        for document in documents
        if document
        and document.get("kind") == "ConfigMap"
        and document.get("metadata", {}).get("name") == "re8ch-approved-tool-catalog"
    )
    registry = json.loads(catalog["data"]["registry.json"])

    assert registry["data"]["servers"][0]["remotes"] == [{
        "type": "streamable-http",
        "url": "https://tools.service.re8ch.com/tenant-native/mcp",
    }]


def test_native_toolhive_instance_matches_pg_identity_oauth_chain():
    documents = [item for item in yaml.safe_load_all((ROOT / "clusters/re8ch/resources.yaml").read_text()) if item]
    documents.extend(yaml.safe_load_all((ROOT / 'clusters/re8ch/catalog-session.yaml').read_text()))
    by_identity = {(item["kind"], item["metadata"]["name"]): item for item in documents}
    group = by_identity[("MCPGroup", "catalog-session")]
    issuer = by_identity[("MCPOIDCConfig", "re8ch-native-issuer")]
    native = by_identity[("VirtualMCPServer", "re8ch-native")]

    assert group["metadata"]["namespace"] == "toolhive-system"
    assert issuer["spec"]["inline"] == {
        "issuer": "https://db-rw.re8ch.com/auth/v1",
        "clientId": "2981225a-da08-5aaa-9e84-8fd151696113",
        "jwksAllowPrivateIP": True,
    }
    oidc = native["spec"]["incomingAuth"]["oidcConfigRef"]
    assert oidc["name"] == "re8ch-native-issuer"
    assert oidc["audience"] == "authenticated"
    assert native["spec"]["incomingAuth"]["type"] == "oidc"
    assert oidc["resourceUrl"] == "https://tools.service.re8ch.com/tenant-native/mcp"
    assert native["spec"]["config"]["aggregation"]["tools"] == [{"workload": "catalog-session"}]
    assert native["spec"]["config"]["operational"]["listChanged"]["disabledWorkloads"] == []
    assert native["spec"]["outgoingAuth"]["default"]["externalAuthConfigRef"]["name"] == "catalog-session"
    assert native["spec"]["groupRef"]["name"] == "catalog-session"
    assert by_identity[("MCPExternalAuthConfig", "catalog-session")]["spec"]["tokenExchange"]["audience"] == "urn:re8ch:catalog:session"
    assert by_identity[("MCPServer", "catalog-session")]["spec"]["groupRef"]["name"] == "catalog-session"

    backend = by_identity[("MCPServer", "re8ch-catalog-runtime-backend")]
    assert backend["metadata"]["labels"]["re8ch.com/publication-stage"] == "active"
    assert backend["spec"]["groupRef"]["name"] == "tenant-public"
    assert backend["spec"]["serviceAccount"] == "re8ch-catalog-runtime-backend"
    assert {item["name"]: item["value"] for item in backend["spec"]["env"]} == {
        "TENANT_CORE_URL": "http://re8ch-catalog-runtime.tenant-infrastructure.svc.cluster.local:19448",
        "LISTEN_ADDR": ":19449",
    }


def test_toolhive_release_can_create_only_reviewed_native_crs():
    contract = yaml.safe_load((ROOT / "contracts/agent-runtime-domain-toolhive-system.yaml").read_text())
    assert contract["spec"]["authorization"]["requireExisting"] is False
    assert {"tenant-public", "re8ch-native-issuer", "re8ch-native"}.issubset(
        contract["spec"]["authorization"]["objectNames"]
    )
    access = [item for item in yaml.safe_load_all((ROOT / "operations/releases/domain-access.yaml").read_text()) if item]
    role = next(item for item in access if item["kind"] == "Role" and item["metadata"]["name"] == "agent-runtime-domain-toolhive-system")
    create_rules = [rule for rule in role["rules"] if "create" in rule["verbs"]]
    assert {rule["resources"][0] for rule in create_rules} == {
        "mcpgroups", "mcpoidcconfigs", "mcpservers", "serviceaccounts", "virtualmcpservers",
    }
    by_resource = {rule["resources"][0]: rule for rule in create_rules}
    assert "mobile-control-gateway-backend" in by_resource["serviceaccounts"]["resourceNames"]
    assert "mobile-control-gateway-backend" in by_resource["mcpservers"]["resourceNames"]
    assert all("mobile-control-gateway-backend" not in rule["resourceNames"]
               for rule in role["rules"]
               if rule["resources"][0] not in {"serviceaccounts", "mcpservers"})
