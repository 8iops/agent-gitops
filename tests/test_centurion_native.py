import importlib.util
import json
from pathlib import Path
import sys
from uuid import uuid4

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1] / "runtime/agent-town"


def load(name):
    spec = importlib.util.spec_from_file_location("centurion_" + name, ROOT / "native" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


render = load("render")
native = load("native")
IMAGE = render.IMAGE + "1"*64
A = "centurion-aurora"
B = "centurion-eclipse"
DIRECTORY = {"organizationRef": "re8ch", "agents": [{"agentRef": x} for x in (A, B, "other")]}


def binding():
    return dict(userId=str(uuid4()), runtimeUID=str(uuid4()), authorizationId=str(uuid4()),
                expiresAt="2099-01-01T00:00:00Z", model="deepseek-v4-flash")


def test_distinct_statefulsets_and_private_credentials():
    docs = render.render(DIRECTORY, {A: binding(), B: binding()}, IMAGE)
    assert len(docs) == 6
    for doc in list(yaml.safe_load_all(yaml.safe_dump_all(docs))):
        if doc["kind"] != "StatefulSet":
            continue
        name = doc["metadata"]["name"]
        spec = doc["spec"]
        pod = spec["template"]["spec"]
        assert name in (A, B) and spec["replicas"] == 1
        assert pod["nodeSelector"] == {"kubernetes.io/hostname": "r640"}
        assert pod["serviceAccountName"] == name and not pod["automountServiceAccountToken"]
        assert spec["volumeClaimTemplates"][0]["spec"]["storageClassName"] == "rbd-r640"
        assert pod["volumes"][1]["secret"]["secretName"] == name+"-model"
        assert [c["name"] for c in pod["containers"] + pod["initContainers"]
                if any(m["name"] == "grant" for m in c["volumeMounts"])] == ["litellm"]


def test_admission():
    a = binding()
    for bad in ({A: a}, {A: a, B: a}, {A: a, B: dict(binding(), apiKey="forbidden")},
                {A: a, B: dict(binding(), expiresAt="2000-01-01T00:00:00Z")}):
        with pytest.raises(ValueError):
            render.render(DIRECTORY, bad, IMAGE)
    with pytest.raises(ValueError):
        render.members(dict(DIRECTORY, organizationRef="admin"))
    with pytest.raises(ValueError):
        render.render(DIRECTORY, {A: a, B: binding()}, "latest")


def test_projection_is_bound_and_revocable(tmp_path, monkeypatch):
    b = binding()
    for k, v in {"AGENT_TOWN_AGENT_REF": A, "RE8CH_AGENT_RUNTIME_UID": b["runtimeUID"],
                 "RE8CH_AGENT_USER_ID": b["userId"], "RE8CH_AUTHORIZATION_ID": b["authorizationId"],
                 "AGENT_TOWN_COLLEAGUE_EXPIRES_AT": b["expiresAt"]}.items():
        monkeypatch.setenv(k, v)
    ids = {k: b[k] for k in ("runtimeUID", "userId", "authorizationId")}
    meta = dict(ids, organizationRef="re8ch", expiresAt=b["expiresAt"])
    key = dict(meta, apiKey="synthetic-credential", custodyRef="credential://agent-model/"+b["runtimeUID"])
    session = dict(meta, agentRef=A, custodyRef="credential://agent-session/"+b["runtimeUID"],
                   managedScope=dict(ids, models=[b["model"]]))
    (tmp_path/"session.json").write_text(json.dumps(session))
    (tmp_path/"model.json").write_text(json.dumps(key))
    assert native.check_binding(tmp_path, b["model"])[2] == b["authorizationId"]
    with pytest.raises(ValueError):
        native.check_binding(tmp_path, "kimi-k2-5")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", B)
    with pytest.raises(ValueError):
        native.check_binding(tmp_path, b["model"])
    (tmp_path/"session.json").unlink()
    with pytest.raises(FileNotFoundError):
        native.check_binding(tmp_path, b["model"])
