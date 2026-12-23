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


def test_database_access_uses_provider_audience_and_private_pod_pair():
    def resource(release, kind, name):
        docs = yaml.safe_load_all(subprocess.check_output(
            ["kubectl", "kustomize", "releases/" + release], cwd=ROOT))
        [obj] = [item for item in docs if item["kind"] == kind and item["metadata"]["name"] == name]
        assert obj["metadata"]["namespace"] == "tenant-infrastructure"
        return obj["spec"]

    pod = resource(RELEASE, "Deployment", "workload-executor")["template"]["spec"]
    mount, = [m for m in pod["containers"][0]["volumeMounts"] if m["name"] == "provider-identity"]
    assert mount["readOnly"] and mount["mountPath"] == "/var/run/secrets/biziops-postgresql-provider"
    volume, = [v for v in pod["volumes"] if v["name"] == mount["name"]]
    assert volume["projected"]["sources"] == [{"serviceAccountToken": {
        "audience": "biziops-postgresql-provider", "expirationSeconds": 600, "path": "token"}}]
    port = [{"protocol": "TCP", "port": 8080}]
    for release, name, direction, key, peer in (
        (RELEASE, "workload-executor", "egress", "to", "postgresql-provider"),
        ("agent-runtime-domain-tenant-infrastructure", "postgresql-provider", "ingress", "from", "workload-executor"),
    ):
        policy = resource(release, "NetworkPolicy", name)
        assert policy["podSelector"] == {"matchLabels": {"app": name}}
        assert {key: [{"podSelector": {"matchLabels": {"app": peer}}}], "ports": port} in policy[direction]


def test_runtime_file_reader_and_authorization_are_scoped():
    docs = yaml.safe_load_all(subprocess.check_output(
        ["kubectl", "kustomize", "releases/" + RELEASE], cwd=ROOT))
    resources = {doc["kind"]: doc for doc in docs}
    template = resources["Deployment"]["spec"]["template"]
    assert template["metadata"]["labels"]["app.kubernetes.io/name"] == "workload-executor"
    pod = template["spec"]
    container, = pod["containers"]
    env = {v["name"]: v.get("value") for v in container["env"]}
    mount, = [m for m in container["volumeMounts"] if m["name"] == "workload-input-identity"]
    assert mount["readOnly"] and mount["mountPath"] == "/var/run/secrets/workload-inputs"
    volume, = [v for v in pod["volumes"] if v["name"] == mount["name"]]
    assert volume["projected"]["sources"] == [{"serviceAccountToken": {
        "audience": env["WORKLOAD_INPUT_DECISION_URL"], "expirationSeconds": 600, "path": "token"}}]
    assert pod["hostAliases"] == [{
        "ip": "10.43.208.119",
        "hostnames": ["workload-inputs-reader.re8ch.com"],
    }]
    assert env["WORKLOAD_INPUT_STORAGE_URL"] == "https://workload-inputs-reader.re8ch.com/v1/workload-inputs/read"
    assert {"to": [{
        "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "storage-fabric"}},
        "podSelector": {"matchLabels": {"app.kubernetes.io/instance": "workload-inputs-reader"}},
    }], "ports": [{"protocol": "TCP", "port": 9271}]} in resources["NetworkPolicy"]["spec"]["egress"]
