from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operations/releases"))
from unified_bundle import compile_bundle


def test_exact_managed_pump_preserves_guest_and_credential_boundaries():
    name = "agent-runtime-exact-agent-town-codex"
    path = ROOT / "releases" / name / "resources.yaml"
    contract = yaml.safe_load((ROOT / "contracts" / (name + ".yaml")).read_text())
    compile_bundle(contract, path.read_bytes())
    assert contract["spec"]["authorization"]["requireExisting"] is True
    assert contract["spec"]["lifecycle"]["prune"] is False
    docs = list(yaml.safe_load_all(path.read_text()))
    assert not any(d["kind"] in {"Secret", "Service", "HTTPRoute", "Role", "RoleBinding", "ConfigMap", "ServiceAccount", "PersistentVolumeClaim"} for d in docs)
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    assert deployment["spec"]["replicas"] == 0
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    pod = deployment["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False and pod["shareProcessNamespace"] is False
    assert pod["serviceAccountName"] == "agent-town-pump"
    assert not any(pod[k] for k in ["hostPID", "hostIPC", "hostNetwork"])
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert all("hostPath" not in v for v in pod["volumes"])
    assert {c["name"] for c in pod["containers"]} == {"supervisor", "event-pump"}
    supervisor = next(c for c in pod["containers"] if c["name"] == "supervisor")
    assert supervisor["command"] == ["python", "/app/agent_town_supervisor.py"]
    assert supervisor["securityContext"]["runAsUser"] == 100
    assert supervisor["securityContext"]["runAsGroup"] == 101
    assert not supervisor.get("volumeMounts")
    for c in pod["containers"] + pod["initContainers"]:
        assert c["securityContext"]["allowPrivilegeEscalation"] is False
        assert c["securityContext"]["readOnlyRootFilesystem"] is True
        assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
        assert "ports" not in c
        assert not any(v["name"] in {"AGENT_TOWN_COLLEAGUE_API_KEY", "RE8CH_TENANT_SESSION_TOKEN"} for v in c.get("env", []))
    pump = next(c for c in pod["containers"] if c["name"] == "event-pump")
    assert pump["securityContext"]["runAsUser"] == 10002
    env = {v["name"]: v for v in pump["env"]}
    assert env["AGENT_TOWN_EXECUTOR_TRANSPORT"]["value"] == "managed-cube"
    assert env["AGENT_TOWN_CUSTODY_TOKEN_SOURCE"]["value"] == "projected-service-account"
    assert env["IDENTITY_SERVICE_KEY"]["valueFrom"]["secretKeyRef"] == {"name": "tenant-provider-identity", "key": "service-role-key"}
    assert "AGENT_TOWN_CUSTODY_SERVICE_TOKEN" not in env
    assert env["AGENT_TOWN_TASK_REF"]["value"] == ""
    assert pump["volumeMounts"][0] == {"name": "pump-state", "mountPath": "/pump-state", "subPath": "pump-cube-aurora"}
    token = next(v for v in pod["volumes"] if v["name"] == "pump-sa")
    assert token["projected"]["sources"][0] == {"serviceAccountToken": {"path": "token", "expirationSeconds": 600}}
    assert [c["name"] for c in pod["containers"] if any(m["name"] == "pump-sa" for m in c.get("volumeMounts", []))] == ["event-pump"]
    policy = next(d for d in docs if d["kind"] == "NetworkPolicy")["spec"]
    assert policy["policyTypes"] == ["Egress"]
    assert "0.0.0.0/0" not in path.read_text()
