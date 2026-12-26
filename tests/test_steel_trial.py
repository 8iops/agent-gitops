from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operations/releases"))
from unified_bundle import compile_bundle


def test_private_steel_pair():
    name = "agent-runtime-exact-steel-trial"
    contract = yaml.safe_load((ROOT / "contracts" / (name + ".yaml")).read_text())
    source = (ROOT / "releases" / name / "resources.yaml").read_bytes()
    _, manifest = compile_bundle(contract, source)
    policy, deployment = yaml.safe_load_all(source)
    assert "NetworkPolicy" in manifest["stages"][0]["inventory"][0]
    assert deployment["spec"]["replicas"] == 2
    template = deployment["spec"]["template"]
    assert policy["spec"] == {
        "podSelector": {"matchLabels": template["metadata"]["labels"]},
        "policyTypes": ["Ingress", "Egress"],
    }
    pod = template["spec"]
    assert not pod["automountServiceAccountToken"]
    assert all("emptyDir" in v for v in pod["volumes"])
    command = pod["containers"][0]["startupProbe"]["exec"]["command"]
    assert "Runtime.evaluate" in command[-1] and "/release" in command[-1]
    assert pod["tolerations"] == []
    auth = contract["spec"]["authorization"]
    assert auth["requireExisting"] and not contract["spec"]["lifecycle"]["prune"]
    assert sorted(auth["forceConflictObjects"]) == sorted(manifest["inventory"])
