from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "clusters/re8ch/tenant-runtime-authority-resources.yaml"


def documents(path=SOURCE):
    return [item for item in yaml.safe_load_all(path.read_text()) if item]


def test_catalog_runtime_uses_immutable_provider_and_metadata_only_projection():
    items = documents()
    deployment = next(item for item in documents(ROOT / "releases/agent-runtime-domain-tenant-infrastructure/resources.yaml") if item.get("kind") == "Deployment" and
                      item["metadata"]["name"] == "postgresql-provider")
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == (
        "registry.re8ch.com/image/re8ch-postgresql-provider@sha256:"
        "f2ef469983960a3b0f1c3ee0c20c588c468e458615f4e14baa75c26f84b63e46"
    )
    assert not {"MCP_CATALOG_ADMIN_TOKEN", "MCP_CATALOG_ADMIN_URL"} & {
        value["name"] for value in container["env"]
    }
    secret = next(item for item in items if item.get("kind") == "Secret" and
                  item["metadata"]["name"] == "mcp-catalog-database")
    assert "data" not in secret and "stringData" not in secret


def test_catalog_runtime_profile_projection_and_network_are_bounded():
    items = documents()
    instance = next(item for item in items if item.get("kind") == "TenantServiceInstance" and
                    item["metadata"]["name"] == "mcp-catalog-runtime")
    assert instance["spec"]["parameters"] == {"profile": "mcp-catalog-runtime-v1"}
    assert instance["metadata"]["annotations"]["credentials.re8ch.com/rotation"] == "1"
    tenant_api = next(item for item in items if item.get("kind") == "Deployment" and
                      item["metadata"]["name"] == "tenant-api")
    env = {item["name"]: item for item in tenant_api["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["MCP_CATALOG_DATABASE_URL"]["valueFrom"]["secretKeyRef"] == {
        "name": "mcp-catalog-database", "key": "MCP_CATALOG_DATABASE_URL", "optional": False}
    policy = next(item for item in items if item.get("kind") == "CiliumNetworkPolicy" and
                  item["metadata"]["name"] == "postgresql-provider-egress")
    dns = next(rule for rule in policy["spec"]["egress"] if rule.get("toEndpoints"))
    assert dns["toEndpoints"] == [{"matchLabels": {
        "k8s:io.kubernetes.pod.namespace": "kube-system",
        "k8s:app.kubernetes.io/name": "advanced-fabric-doh",
    }}]
    assert policy["spec"]["egress"][1]["toServices"][0]["k8sService"] == {
        "serviceName": "pg-re8ch-primary", "namespace": "pigsty-external"}
    primary = next(rule for rule in policy["spec"]["egress"] if rule.get("toCIDR"))
    assert primary == {"toCIDR": ["10.250.0.128/32"], "toPorts": [{"ports": [
        {"port": "5432", "protocol": "TCP"},
    ]}]}
    host = next(rule for rule in policy["spec"]["egress"] if rule.get("toEntities") == ["host"])
    assert host["toPorts"] == [{"ports": [{"port": "5432", "protocol": "TCP"}]}]


def test_catalog_projection_rbac_is_exact_and_broker_only_adds_patch():
    items = documents(ROOT / "clusters/re8ch/resources.yaml")
    projection = next(item for item in items if item.get("kind") == "Role" and
                      item["metadata"]["name"] == "postgresql-provider-catalog-projection")
    assert projection["rules"] == [{"apiGroups": [""], "resources": ["secrets"],
                                     "resourceNames": ["mcp-catalog-database"], "verbs": ["get", "patch"]}]
    broker = next(item for item in items if item.get("kind") == "Role" and
                  item["metadata"]["name"] == "postgresql-provider-credential-broker")
    assert broker["rules"] == [{"apiGroups": [""], "resources": ["secrets"],
                                 "verbs": ["get", "create"]}]
    catalog_broker = next(item for item in items if item.get("kind") == "Role" and
                          item["metadata"]["name"] == "postgresql-provider-catalog-broker-patch")
    assert catalog_broker["rules"] == [{"apiGroups": [""], "resources": ["secrets"],
                                        "resourceNames": ["postgresql-mcp-catalog-runtime"],
                                        "verbs": ["get", "patch"]}]


def test_catalog_rotation_changes_only_the_fixed_profile_annotation():
    patch = yaml.safe_load((ROOT / "clusters/re8ch/catalog-runtime-rotation-patch.yaml").read_text())
    assert patch == {
        "apiVersion": "tenancy.re8ch.com/v1alpha1", "kind": "TenantServiceInstance",
        "metadata": {"name": "mcp-catalog-runtime", "namespace": "tenant-infrastructure",
                     "annotations": {"credentials.re8ch.com/rotation": "20261201-a387cb5e"}},
    }
    root = yaml.safe_load((ROOT / "clusters/re8ch/kustomization.yaml").read_text())
    assert {"path": "catalog-runtime-rotation-patch.yaml"} in root["patches"]
