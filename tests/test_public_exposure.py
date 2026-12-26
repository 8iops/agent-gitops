from pathlib import Path
import json
import subprocess
import yaml

ROOT = Path(__file__).parents[1]
RELEASE = "agent-runtime-exact-public-exposure"
NAME = "public-exposure"


def rendered():
    docs = list(yaml.safe_load_all(subprocess.check_output(
        ["kubectl", "kustomize", "releases/" + RELEASE], cwd=ROOT)))
    assert all(d["metadata"]["namespace"] == "tenant-infrastructure" and d["metadata"]["name"] == NAME for d in docs)
    values = {d["kind"]: d for d in docs}
    assert len(docs) == 6 and set(values) == {"Deployment", "Service", "ServiceAccount",
                                              "HTTPRoute", "Ingress", "CiliumNetworkPolicy"}
    return values


def test_only_the_mcp_endpoint_and_its_metadata_are_public():
    values = rendered()
    route = values["HTTPRoute"]["spec"]
    assert route["hostnames"] == ["public-exposure.tools.re8ch.com"]
    assert route["parentRefs"][0]["sectionName"] == "tools-wildcard-https"
    env = {e["name"]: e.get("value") for e in
           values["Deployment"]["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["PUBLIC_MCP_URL"] == f"https://{route['hostnames'][0]}/mcp"
    assert values["Ingress"]["spec"]["rules"][0]["host"] == route["hostnames"][0]
    assert values["Ingress"]["spec"]["ingressClassName"] == "external-dns-only"
    assert [m["path"] for r in route["rules"] for m in r["matches"]] == [
        {"type": "Exact", "value": "/mcp"},
        {"type": "Exact", "value": "/.well-known/oauth-protected-resource/mcp"}]
    assert all(b == {"name": NAME, "port": 8080} for r in route["rules"] for b in r["backendRefs"])
    assert values["CiliumNetworkPolicy"]["spec"]["ingress"] == [
        {"fromEntities": ["ingress"], "toPorts": [{"ports": [{"port": "8080", "protocol": "TCP"}]}]}]


def test_one_writer_with_reviewed_quotas_and_no_secrets():
    deployment = rendered()["Deployment"]["spec"]
    # The quota and hostname checks hold only while a single process writes routes.
    assert deployment["replicas"] == 1 and deployment["strategy"] == {"type": "Recreate"}
    pod = deployment["template"]["spec"]
    # The admission policy of re8ch/service-backend#5859 bounds exactly this account.
    assert pod["serviceAccountName"] == NAME
    container, = pod["containers"]
    assert container["image"].startswith("registry.re8ch.com/image/re8ch-public-exposure@sha256:")
    assert "envFrom" not in container and all("valueFrom" not in e for e in container["env"])
    limits = json.loads(next(e["value"] for e in container["env"] if e["name"] == "PUBLIC_ENDPOINT_LIMITS"))
    assert limits == {"re8ch": 20}
    # The service refuses to start outside this range.
    assert all(1 <= value <= 50 for value in limits.values())
