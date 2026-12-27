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


def test_isolated_production_credentials():
    path = Path(__file__).resolve().parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml"
    for item in yaml.safe_load_all(path.read_text()):
        pod = item["spec"]["template"]["spec"]
        app, relay, tools, *workers = pod["containers"]
        assert app["command"][-1] == "app"
        assert relay["name"] == "litellm" and tools["name"] == "userhub-tools"
        assert len({c["image"] for c in pod["containers"] + pod["initContainers"]}) == 1
        assert pod["volumes"][0]["secret"]["items"] == [{"key": "model.json", "path": "model.json"}]
        assert all("valueFrom" not in e for c in (app, relay) for e in c["env"])
        enabled = item["metadata"]["name"] in {"centurion-zenith", "centurion-solaris"}
        assert len(workers) == int(enabled)
        if enabled:
            worker = workers[0]
            assert worker["name"] == "owner-work"
            assert not any("valueFrom" in e for e in worker["env"])
            assert worker["volumeMounts"][0] == dict(name="home", subPath="owner-codex", mountPath="/owner")
            assert worker["securityContext"]["readOnlyRootFilesystem"]
            assert worker["securityContext"]["runAsUser"] == 10001
            assert app["volumeMounts"] == [dict(name="owner-mask", mountPath="/state/owner-codex", readOnly=True)]
            assert tools["volumeMounts"][1:] == [dict(name="owner-socket", mountPath="/run/owner-work")]
            assert tools["env"][-1] == dict(name="CENTURION_OWNER_WORK", value="chatgpt-account")
        else:
            assert not app.get("volumeMounts")
            assert len(tools["volumeMounts"]) == 1
        assert tools["volumeMounts"][:1] == [{"name": "home", "mountPath": "/device", "subPath": ".userhub-device"}]
        secret = item["metadata"]["name"] + "-login"
        assert pod["volumes"][0]["secret"]["secretName"] == secret
        assert next(e for e in tools["env"] if e["name"] == "USERHUB_PASSWORD")["valueFrom"]["secretKeyRef"]["name"] == secret


def test_no_calendar_cutoff_and_staggered_polling():
    path = Path(__file__).resolve().parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml"
    for item in yaml.safe_load_all(path.read_text()):
        app, relay, tools, *_ = item["spec"]["template"]["spec"]["containers"]
        for c in (app, relay):
            env = {e["name"]: e.get("value") for e in c["env"]}
            assert env["CENTURION_MODEL_SOURCE"] == "litellm"
            assert "AGENT_TOWN_COLLEAGUE_EXPIRES_AT" not in env
        rev = next(e["value"] for e in tools["env"] if e["name"] == "CENTURION_SOURCE_REVISION")
        assert len(rev) == 40 and int(rev, 16)
