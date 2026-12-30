from operations.releases.owner_overlay import render, NAME
from pathlib import Path
import yaml
import datetime as dt
import pytest

items=list(yaml.safe_load_all(Path("releases/agent-runtime-exact-centurion/resources.yaml").read_text()))
# Rebuild the original inputs for the renderer from the deployed pilot.
for item in items:
    pod = item["spec"]["template"]["spec"]
    if item["metadata"]["name"] not in ("centurion-zenith", "centurion-solaris"):
        continue
    item["spec"]["replicas"] = 1
    # The daily census is a separate Zenith overlay, not an owner worker.
    if item["metadata"]["name"] == NAME:
        assert pod["volumes"].pop()["name"] == "project-dates"
        tools = next(c for c in pod["containers"] if c["name"] == "userhub-tools")
        assert tools["volumeMounts"].pop()["name"] == "project-dates"
        tools["command"] = ["/opt/agent-checks/bin/python3", "/app/mcp_proxy.py"]
        census = pod["containers"].pop()
        assert census["name"] == "census"
        assert census["workingDir"] == "/tmp"
        env = {e["name"]: e["value"] for e in census["env"]}
        assert env["AGENT_TOWN_AGENT_REF"] == NAME
        assert env["CENTURION_DAILY_CENSUS"] == "1"
        assert set(env) == {"AGENT_TOWN_AGENT_REF", "CENTURION_DAILY_CENSUS", "HTTPS_PROXY", "NO_PROXY"}
        assert pod["volumes"].pop() == dict(name="census-tmp", emptyDir=dict(sizeLimit="64Mi"))
        assert pod["initContainers"][0].pop("command")[:3] == ["python3", "-I", "-c"]
        for c in [pod["containers"][0]]:
            assert c["volumeMounts"].pop() == dict(name="owner-mask", mountPath="/state/portfolio-ledger", readOnly=True)
    assert pod["containers"].pop()["name"] == "owner-work"
    tools = pod["containers"][-1]
    tools["volumeMounts"].pop()
    tools["env"].pop()
    if item["metadata"]["name"] == "centurion-solaris":
        tools["env"] = [e for e in tools["env"] if e["name"] != "CENTURION_WORK_SENDER_SHA256"]
    for c in [pod["containers"][0], *pod["initContainers"]]:
        c.pop("volumeMounts")
    del pod["volumes"][-3:]
image="ghcr.io/8iops/agent-town-runtime@sha256:"+"a"*64
now=dt.datetime(2026,12,28,tzinfo=dt.timezone.utc)
def test_private_mounts_and_scope():
    docs=render(items,image,"gpt-5.6-sol","2026-12-29T00:00:00Z",now)
    assert [a["metadata"]["name"] for a,b in zip(items,docs) if a!=b]==[NAME]
    pod=next(o for o in docs if o["metadata"]["name"]==NAME)["spec"]["template"]["spec"]
    containers={c["name"]:c for c in pod["containers"]}
    assert len(containers)==4
    owner=containers["owner-work"]
    assert not any("valueFrom" in e for e in owner["env"])
    assert {m["name"] for m in owner["volumeMounts"]}=={"home","owner-tmp","owner-socket"}
    assert owner["volumeMounts"][0]["subPath"]=="owner-codex"
    assert {c["name"] for c in pod["containers"] if any(m["name"]=="owner-socket" for m in c.get("volumeMounts",[]))}=={"owner-work","userhub-tools"}
    for c in [containers["codex"], *pod["initContainers"]]:
        assert any(m["mountPath"]=="/state/owner-codex" and m["readOnly"] for m in c["volumeMounts"])
    assert all(c["image"]==image for c in pod["containers"]+pod["initContainers"])

@pytest.mark.parametrize("im,model,until",[(image,"centurion-auto","2026-12-29T00:00:00Z"),(image,"gpt-5.6-sol","2026-12-27T00:00:00Z"),("latest","gpt-5.6-sol","2026-12-29T00:00:00Z")])
def test_reject_unsafe_configuration(im,model,until):
    with pytest.raises(ValueError):
        render(items,im,model,until,now)

def test_two_separate_workers():
    docs = render(items, image, "gpt-6.2-sol", "2026-12-29T00:00:00Z", now, solaris=True)
    changed = [a for a,b in zip(docs,items) if a!=b]
    assert {a["metadata"]["name"] for a in changed} == {NAME,"centurion-solaris"}
    for a in changed:
        worker = a["spec"]["template"]["spec"]["containers"][-1]
        assert worker["name"] == "owner-work"
        assert next(e["value"] for e in worker["env"] if e["name"]=="AGENT_TOWN_AGENT_REF") == a["metadata"]["name"]


def test_start_repairs_group_mode_and_rejects_links(tmp_path):
    from operations.releases.owner_overlay import START
    import subprocess, sys
    code = START.replace('/owner/auth.json', str(tmp_path / 'auth.json')).split('os.execvp')[0]
    f = tmp_path / 'auth.json'
    f.write_text("fixture")
    f.chmod(0o660)
    subprocess.run([sys.executable, '-c', code], check=True)
    assert f.stat().st_mode & 0o777 == 0o600
    f.rename(tmp_path / 'other')
    f.symlink_to(tmp_path / 'other')
    assert subprocess.run([sys.executable, '-c', code], capture_output=True).returncode
    live = yaml.safe_load_all(Path("releases/agent-runtime-exact-centurion/resources.yaml").read_text())
    workers = [c for doc in live for c in doc['spec']['template']['spec']['containers'] if c['name']=='owner-work']
    refs = [next(e['value'] for e in c['env'] if e['name']=='AGENT_TOWN_AGENT_REF') for c in workers]
    assert {'centurion-zenith', 'centurion-solaris'} <= set(refs)
    assert len(refs) == len(set(refs)) and all(c['command'] == ['python3','-c',START] for c in workers)
