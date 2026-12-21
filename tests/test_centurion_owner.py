from pathlib import Path
import hashlib
import json

import yaml


def test_existing_centurion_inventory():
    root = Path(__file__).resolve().parents[1]
    name = "agent-runtime-exact-centurion"
    spec = yaml.safe_load((root / f"contracts/{name}.yaml").read_text())["spec"]
    items = list(yaml.safe_load_all((root / spec["source"]["path"] / "resources.yaml").read_text()))
    auth = spec["authorization"]
    assert auth["requireExisting"] and not spec["lifecycle"]["prune"]
    assert not spec["lifecycle"]["deletionAllowlist"]
    assert len(items) == len(set(auth["objectNames"])) == 10
    assert [x["metadata"]["name"] for x in items] == auth["objectNames"]
    assert len({x["metadata"]["annotations"]["catalog.re8ch.com/account-ref"] for x in items}) == 10
    ids = []
    for x in items:
        assert x["kind"] == "StatefulSet" and x["metadata"]["namespace"] == "re8ch-centurion"
        assert x["metadata"]["annotations"]["catalog.re8ch.com/service-ref"] == "8iops/agent-runtime.v1"
        assert "volumeClaimTemplates" not in x["spec"]
        assert x["spec"]["persistentVolumeClaimRetentionPolicy"] == dict(whenDeleted="Retain", whenScaled="Retain")
        assert x["spec"]["template"]["spec"]["nodeSelector"]["kubernetes.io/hostname"] == "r640"
        ids.append("apps/StatefulSet/re8ch-centurion/" + x["metadata"]["name"])
    assert ids == auth["forceConflictObjects"]
    assert spec["inventory"]["digest"] == "sha256:" + hashlib.sha256(
        (json.dumps(ids, separators=(",", ":")) + "\n").encode()
    ).hexdigest()
