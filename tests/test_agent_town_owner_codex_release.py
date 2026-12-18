from pathlib import Path
import sys
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operations/releases"))
from unified_bundle import compile_bundle

NAME = "agent-runtime-exact-agent-town-owner-codex"


def test_owner_lane_runs_only_on_the_owner_sign_in():
    path = ROOT / "releases" / NAME / "resources.yaml"
    contract = yaml.safe_load((ROOT / "contracts" / (NAME + ".yaml")).read_text())
    compile_bundle(contract, path.read_bytes())
    assert contract["spec"]["lifecycle"]["prune"] is False
    docs = list(yaml.safe_load_all(path.read_text()))
    assert {d["kind"] for d in docs} == {"Deployment", "NetworkPolicy"}
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    assert deployment["spec"]["replicas"] == 1  # one auth.json, one serialized stream
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    pod = deployment["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert not any(pod[k] for k in ["hostPID", "hostIPC", "hostNetwork"])
    assert [v["persistentVolumeClaim"]["claimName"] for v in pod["volumes"] if "persistentVolumeClaim" in v] == ["agent-town-owner-codex-home"]
    for c in pod["containers"] + pod["initContainers"]:
        assert c["securityContext"]["allowPrivilegeEscalation"] is False
        assert c["securityContext"]["readOnlyRootFilesystem"] is True
        assert c["securityContext"]["capabilities"]["drop"] == ["ALL"]
        assert "ports" not in c
        for v in c.get("env", []):
            assert "valueFrom" not in v
            assert v["name"] not in {"OPENAI_API_KEY", "OPENAI_BASE_URL", "AGENT_TOWN_COLLEAGUE_API_KEY", "IDENTITY_SERVICE_KEY", "GITHUB_TOKEN"}
    env = {v["name"]: v["value"] for v in pod["containers"][0]["env"]}
    assert env["AGENT_TOWN_MODEL_AUTH"] == "chatgpt-account"
    assert env["CODEX_HOME"] == "/state/owner"
    assert env["AGENT_TOWN_COLLEAGUE_EXPIRES_AT"]  # the owner's kill switch still applies
    policy = next(d for d in docs if d["kind"] == "NetworkPolicy")["spec"]
    assert policy["ingress"] == [] and "0.0.0.0/0" not in path.read_text()


def test_owner_lane_access_has_no_secret_or_cross_object_grant():
    docs = list(yaml.safe_load_all((ROOT / "operations/releases/agent-town-owner-codex-exact-release-access.yaml").read_text()))
    assert "Secret" not in {d["kind"] for d in docs}
    role = next(d for d in docs if d["kind"] == "Role")
    for rule in role["rules"]:
        assert "secrets" not in rule["resources"]
        assert not set(rule["verbs"]) & {"create", "delete", "*"}
