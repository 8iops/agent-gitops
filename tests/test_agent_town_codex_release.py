from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operations/releases"))
from unified_bundle import compile_bundle


def test_exact_codex_runtime_preserves_external_sandbox_boundary():
    name = "agent-runtime-exact-agent-town-codex"
    path = ROOT / "releases" / name / "resources.yaml"
    contract = yaml.safe_load((ROOT / "contracts" / (name + ".yaml")).read_text())
    compile_bundle(contract, path.read_bytes())
    assert contract["spec"]["authorization"]["requireExisting"] is True
    assert contract["spec"]["lifecycle"]["prune"] is False
    docs = list(yaml.safe_load_all(path.read_text()))
    assert not any(d["kind"] in {"Secret", "Service", "HTTPRoute", "Role", "RoleBinding"} for d in docs)
    pod = next(d for d in docs if d["kind"] == "Deployment")["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["shareProcessNamespace"] is False
    assert not any(pod[k] for k in ["hostPID", "hostIPC", "hostNetwork"])
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert all("hostPath" not in v for v in pod["volumes"])
    for c in pod["containers"] + pod["initContainers"]:
        assert c["securityContext"]["allowPrivilegeEscalation"] is False
        assert c["securityContext"]["readOnlyRootFilesystem"] is True
        assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
        assert "ports" not in c
    executor = next(c for c in pod["containers"] if c["name"] == "official-codex")
    env = {v["name"]: v for v in executor["env"]}
    assert "RE8CH_TENANT_SESSION_TOKEN" not in env
    assert set(v["valueFrom"]["secretKeyRef"]["name"] for v in env.values() if "valueFrom" in v) == {"agent-town-codex-aurora"}
    pump = next(c for c in pod["containers"] if c["name"] == "event-pump")
    assert pump["securityContext"]["runAsUser"] == 10002
    assert executor["volumeMounts"][0] == {"name": "state", "mountPath": "/state/aurora", "subPath": "aurora"}
    assert pump["volumeMounts"][0] == {"name": "state", "mountPath": "/pump-state", "subPath": "pump-aurora"}
    assert all(v.get("name") != "AGENT_TOWN_COLLEAGUE_API_KEY" for v in pump["env"])
    assert all(v.get("name") != "IDENTITY_SERVICE_KEY" for v in executor["env"])
    policy = next(d for d in docs if d["kind"] == "NetworkPolicy")["spec"]
    assert policy["ingress"] == []
    assert "0.0.0.0/0" not in path.read_text()
