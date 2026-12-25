from pathlib import Path
import subprocess
import yaml

ROOT = Path(__file__).parents[1]
RELEASE = "agent-runtime-exact-runtime-source-broker"
NAME = "runtime-source-broker"


def rendered():
    docs = list(yaml.safe_load_all(subprocess.check_output(
        ["kubectl", "kustomize", "releases/" + RELEASE], cwd=ROOT)))
    assert all(d["metadata"]["namespace"] == "tenant-infrastructure" and d["metadata"]["name"] == NAME for d in docs)
    values = {d["kind"]: d for d in docs}
    assert len(docs) == 7 and set(values) == {"Deployment", "Service", "NetworkPolicy", "ServiceAccount",
                                              "HTTPRoute", "Ingress", "CiliumNetworkPolicy"}
    return values


def test_cleanup_is_private_to_the_build_worker():
    values = rendered()
    assert values["Service"]["spec"].get("type", "ClusterIP") == "ClusterIP"
    policy = values["NetworkPolicy"]["spec"]
    assert policy["podSelector"] == {"matchLabels": {"app": NAME}}
    assert policy["ingress"] == [{"from": [{"podSelector": {"matchLabels": {"app": "harbor-supply-chain"}}}],
                                  "ports": [{"protocol": "TCP", "port": 19451}]}]


def test_only_the_mcp_endpoint_and_its_metadata_are_public():
    values = rendered()
    route = values["HTTPRoute"]["spec"]
    assert route["hostnames"] == ["source-broker.tools.re8ch.com"]
    assert route["parentRefs"][0]["sectionName"] == "tools-wildcard-https"
    # Clients follow the advertised URL, so it must be the routed hostname.
    env = {e["name"]: e.get("value") for e in
           values["Deployment"]["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["PUBLIC_MCP_URL"] == f"https://{route['hostnames'][0]}/mcp"
    assert values["Ingress"]["spec"]["rules"][0]["host"] == route["hostnames"][0]
    # Exact paths: the internal cleanup and health endpoints never leave the cluster.
    assert [m["path"] for r in route["rules"] for m in r["matches"]] == [
        {"type": "Exact", "value": "/mcp"},
        {"type": "Exact", "value": "/.well-known/oauth-protected-resource/mcp"}]
    assert all(b == {"name": NAME, "port": 19451} for r in route["rules"] for b in r["backendRefs"])
    # This class only declares DNS; it serves no traffic.
    assert values["Ingress"]["spec"]["ingressClassName"] == "external-dns-only"
    assert values["CiliumNetworkPolicy"]["spec"]["ingress"] == [
        {"fromEntities": ["ingress"], "toPorts": [{"ports": [{"port": "19451", "protocol": "TCP"}]}]}]


def test_broker_uses_isolated_custody_and_only_its_own_credentials():
    deployment = rendered()["Deployment"]["spec"]
    assert deployment["replicas"] == 1 and deployment["strategy"] == {"type": "Recreate"}
    pod = deployment["template"]["spec"]
    assert pod["serviceAccountName"] == NAME
    # tenant-runtime pods may call tenant control; the broker never needs that.
    assert "tenant-runtime" not in deployment["template"]["metadata"]["labels"]
    container, = pod["containers"]
    assert container["image"].startswith("registry.re8ch.com/image/re8ch-runtime-source-broker@sha256:")
    assert "envFrom" not in container
    env = {e["name"]: e for e in container["env"]}
    assert env["SOURCE_CREDENTIAL_NAMESPACE"]["value"] == "runtime-source-custody"
    assert env["SOURCE_CREDENTIAL_REVOKE_CLIENT"]["value"] == (
        "system:serviceaccount:tenant-infrastructure:harbor-supply-chain")
    secrets = {e["valueFrom"]["secretKeyRef"]["name"] for e in env.values() if "valueFrom" in e}
    assert secrets == {"runtime-source-broker-database", "github-source-app"}
    assert not any(name.startswith("GITHUB_GOVERNANCE") or "FALLBACK" in name for name in env)
