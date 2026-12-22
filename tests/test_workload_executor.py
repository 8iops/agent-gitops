from pathlib import Path
import subprocess
import yaml

ROOT = Path(__file__).parents[1]
RELEASE = "agent-runtime-exact-workload-executor"


def test_executor_is_private_and_isolated():
    objs = list(yaml.safe_load_all(subprocess.check_output(
        ["kubectl", "kustomize", "releases/" + RELEASE], cwd=ROOT)))
    values = {obj["kind"]: obj for obj in objs}
    assert len(objs) == 4
    assert set(values) == {"Deployment", "Service", "NetworkPolicy", "ServiceAccount"}
    for obj in objs:
        assert obj["metadata"]["namespace"] == "tenant-infrastructure"
        assert obj["metadata"]["name"] == "workload-executor"
    pod = values["Deployment"]["spec"]["template"]["spec"]
    assert pod["serviceAccountName"] == "workload-executor"
    container, = pod["containers"]
    assert container["image"].startswith("registry.re8ch.com/image/re8ch-workload-executor@sha256:")
    assert "envFrom" not in container
    assert {e["valueFrom"]["secretKeyRef"]["key"] for e in container["env"]
            if "secretKeyRef" in e.get("valueFrom", {})} == {"TENANT_CLAIM_SERVICE_TOKEN", "HARBOR_SUPPLY_CHAIN_TOKEN"}
    assert values["NetworkPolicy"]["spec"]["ingress"] == [{"from": [{
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "payments"}},
        "podSelector": {"matchLabels": {"app.kubernetes.io/name": "re8ch-catalog"}},
    }], "ports": [{"protocol": "TCP", "port": 19448}]}]
    assert values["Service"]["spec"].get("type", "ClusterIP") == "ClusterIP"
    docs = list(yaml.safe_load_all((ROOT / "operations/releases/workload-executor-exact-release-access.yaml").read_text()))
    role = next(item for item in docs if item["kind"] == "Role")
    for rule in role["rules"]:
        assert rule["resourceNames"] == (["ssa-state-" + RELEASE] if "configmaps" in rule["resources"] else ["workload-executor"])
        assert set(rule["verbs"]) <= {"get", "patch", "update"}
