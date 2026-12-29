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
        from product.github_apps.owner_identity import REFS
        enabled = any(e["name"] == "CENTURION_OWNER_WORK" and e.get("value") == "chatgpt-account"
                      for e in tools["env"])
        if enabled:
            assert item["metadata"]["name"] in REFS
            assert workers and next(e["value"] for e in workers[0]["env"] if e["name"] == "AGENT_TOWN_AGENT_REF") == item["metadata"]["name"]
        if item["metadata"]["name"] in {"centurion-zenith", "centurion-solaris"}:
            assert enabled
        zenith = item["metadata"]["name"] == "centurion-zenith"
        assert len(workers) == int(enabled) + int(zenith)
        masks = [dict(name="owner-mask", mountPath="/state/owner-codex", readOnly=True)]
        if zenith:
            census = workers[1]
            assert census["name"] == "census"
            assert census["image"] == workers[0]["image"]
            assert census["command"][:3] == ["/usr/bin/python3", "-I", "-c"]
            assert census["command"][3].endswith(
                'os.execv("/usr/bin/python3", ["/usr/bin/python3", "-I", "/app/scan_runtime.py", "--daily"])')
            assert not any("valueFrom" in e for e in census["env"])
            assert census["securityContext"]["readOnlyRootFilesystem"]
            assert census["securityContext"]["runAsUser"] == 10001
            assert census["volumeMounts"] == [
                dict(name="home", subPath="portfolio-ledger", mountPath="/var/lib/8i-scan"),
                dict(name="census-tmp", mountPath="/tmp")]
            masks.append(dict(name="owner-mask", mountPath="/state/portfolio-ledger", readOnly=True))
            init = pod["initContainers"][0]
            assert init["volumeMounts"] == masks[:1]
            assert init["command"][:3] == ["python3", "-I", "-c"]
            assert init["command"][3].strip().endswith('os.execvp("python3", ["python3", "/app/verify.py", "/state", "--local"])')
        if enabled:
            worker = workers[0]
            assert worker["name"] == "owner-work"
            assert not any("valueFrom" in e for e in worker["env"])
            assert worker["volumeMounts"][0] == dict(name="home", subPath="owner-codex", mountPath="/owner")
            assert worker["securityContext"]["readOnlyRootFilesystem"]
            assert worker["securityContext"]["runAsUser"] == 10001
            assert app["volumeMounts"] == masks
            expected = [dict(name="owner-socket", mountPath="/run/owner-work")]
            if zenith:
                expected.append(dict(name="project-dates", mountPath="/run/project-dates", readOnly=True))
                assert tools["command"] == ["/opt/agent-checks/bin/python3", "-B", "-u", "/run/project-dates/date_loop.py"]
                assert dict(name="project-dates", configMap=dict(name="zenith-project-timing", defaultMode=420)) in pod["volumes"]
            assert tools["volumeMounts"][1:] == expected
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


import pytest

@pytest.mark.parametrize("parent", [True, False])
def test_census_start_repairs_only_its_own_directory(tmp_path, parent):
    import subprocess
    import sys
    path = Path(__file__).resolve().parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml"
    census, = [c for item in yaml.safe_load_all(path.read_text())
               for c in item["spec"]["template"]["spec"]["containers"] if c["name"] == "census"]
    state = tmp_path / "state"
    setup = census["command"][3].split("os.execv(")[0].replace("/var/lib/8i-scan/state", str(state))

    if parent:
        init, = [item["spec"]["template"]["spec"]["initContainers"][0]
                 for item in yaml.safe_load_all(path.read_text()) if item["metadata"]["name"] == "centurion-zenith"]
        setup = init["command"][3].split("os.execvp(")[0].replace("/state/portfolio-ledger", str(state))

    def run(code=setup):
        return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True).returncode

    assert run() == 0
    assert state.stat().st_mode & 0o7777 == 0o700
    state.chmod(0o2770)
    assert run(setup.replace("os.getuid()", "-1")) != 0
    assert state.stat().st_mode & 0o777 == 0o770
    assert run() == 0
    assert state.stat().st_mode & 0o7777 == 0o700
    target = tmp_path / "other"
    state.rename(target)
    target.chmod(0o750)
    state.symlink_to(target, target_is_directory=True)
    assert run() != 0
    assert target.stat().st_mode & 0o777 == 0o750
    state.unlink()
    state.write_text("fixture")
    state.chmod(0o640)
    assert run() != 0
    assert state.stat().st_mode & 0o777 == 0o640
