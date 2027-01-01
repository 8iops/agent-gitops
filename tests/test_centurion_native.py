import importlib.util
import json
from pathlib import Path
import sys
import urllib.request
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


def test_work_patch_preserves_crlf(tmp_path):
    import subprocess
    def git(*args, data=None):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], input=data)
    git("init", "-q")
    git("config", "core.autocrlf", "false")
    f = tmp_path / "example.txt"
    f.write_bytes(b"old\r\n")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "base")
    f.write_bytes(b"new\r\n")
    patch = native.bridge.collect_work(tmp_path, "HEAD")
    git("restore", "--source=HEAD", "--staged", "--worktree", ".")
    git("apply", "-", data=patch.encode())
    assert f.read_bytes() == b"new\r\n"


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


def test_acceptance_without_identity_or_network_dependency():
    docs = render.render(DIRECTORY, {}, IMAGE, acceptance=True)
    for item in docs[2::3]:
        spec = item["spec"]["template"]["spec"]
        app, = spec["containers"]
        assert app["command"][-1] == "acceptance"
        assert "secret" not in str(spec)
        assert spec["initContainers"][0]["command"][-1] == "--local"
        assert {e["name"]: e["value"] for e in app["env"]}["HTTPS_PROXY"] == render.PROXY
    from unittest.mock import Mock
    handler = Mock()
    native.AcceptanceHandler.do_POST(handler)
    assert handler.send_error.call_args.args[0] == 403
    with pytest.raises(ValueError):
        render.render(DIRECTORY, {A: binding()}, IMAGE, acceptance=True)


def test_default_route_still_requires_authorization(monkeypatch):
    inputs = {ref: binding() for ref in (A, B)}
    for b in inputs.values():
        del b["model"]
    doc = render.render(DIRECTORY, inputs, IMAGE)[2]
    app, relay = doc["spec"]["template"]["spec"]["containers"]
    for container in (app, relay):
        for entry in container["env"]:
            monkeypatch.setenv(entry["name"], entry["value"])
        assert native.bridge.selected_model() == "centurion-auto"
    assert native.NativeRelay().model == "centurion-auto"


def test_tenant_only_native_has_no_guest_tools(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    monkeypatch.setenv("AGENT_TOWN_TENANT_ONLY", "1")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", A)
    launch = Mock()
    monkeypatch.setattr(native.bridge.subprocess, "Popen", launch)
    monkeypatch.setattr(native.bridge.AppServer, "request", Mock())
    native.bridge.AppServer()
    args = launch.call_args.args[0]
    assert "mcp_servers={}" in args
    assert not any("re8ch_admin" in arg or "mcp_servers." in arg for arg in args)
    monkeypatch.setenv("AGENT_TOWN_RE8CH_MCP_URL", "http://127.0.0.1:8766/mcp")
    with pytest.raises(ValueError):
        native.bridge.AppServer()


def test_work_reply_bounds_multibyte_error():
    bridge = native.bridge
    result = bridge.work_reply("summary", "", "错误" * 20000)
    assert "补丁被拒绝" in result
    assert len(result.encode()) <= bridge.WORK_REPLY_BYTES


def test_native_git_uses_node_local_global_route():
    endpoint = "http://mihomos-node-cn-local.egress-fabric.svc.cluster.local:17891"
    for args in (dict(bindings={}, acceptance=True), dict(bindings={A: binding(), B: binding()})):
        for doc in render.render(DIRECTORY, image=IMAGE, **args)[2::3]:
            pod = doc["spec"]["template"]["spec"]
            assert pod["nodeSelector"]["kubernetes.io/hostname"] == "r640"
            env = {e["name"]: e["value"] for e in pod["containers"][0]["env"]}
            assert env["HTTPS_PROXY"] == env["https_proxy"] == endpoint
            assert {"localhost", "127.0.0.1", ".svc", ".cluster.local", ".re8ch.com"} <= set(env["NO_PROXY"].split(","))


def test_mcp_opt_in_is_per_agent_and_only_the_proxy_has_credentials(monkeypatch):
    from unittest.mock import Mock
    for choice in ('personal', 're8ch'):
        docs = render.render(DIRECTORY, {A: dict(binding(), toolOrganization=choice), B: binding()}, IMAGE)
        first, second = [d['spec']['template']['spec'] for d in docs if d['kind'] == 'StatefulSet']
        assert [c['name'] for c in second['containers']] == ['codex', 'litellm']
        assert first['volumes'][-1]['secret']['secretName'] == A + '-tools'
        assert [c['name'] for c in first['containers'] + first['initContainers']
                if any(m['name'] == 'tools' for m in c['volumeMounts'])] == ['tenant-tools']
        assert first['containers'][-1]['volumeMounts'] == [
            {'name': 'tools', 'mountPath': '/tools', 'readOnly': True}]
        for e in first['containers'][0]['env']:
            monkeypatch.setenv(e['name'], e['value'])
        launch = Mock()
        monkeypatch.setattr(native.bridge.subprocess, 'Popen', launch)
        monkeypatch.setattr(native.bridge.AppServer, 'request', Mock())
        native.bridge.AppServer()
        args = launch.call_args.args[0]
        assert 'mcp_servers={re8ch_tenant={url="http://127.0.0.1:8766/mcp-tenant",required=true}}' in args
        assert not any('re8ch_admin' in arg for arg in args)
    for choice in ('admin', 'personal-' + str(uuid4()), 'other'):
        with pytest.raises(ValueError):
            render.render(DIRECTORY, {A: dict(binding(), toolOrganization=choice), B: binding()}, IMAGE)


def test_device_seed_only_on_tool_proxy():
    key = "99999999-aaaa-bbbb-cccc-111111111111"
    docs = render.render(DIRECTORY, {A: dict(binding(), toolOrganization="re8ch", deviceKeyId=key), B: binding()}, IMAGE)
    spec = next(d["spec"]["template"]["spec"] for d in docs if d["kind"] == "StatefulSet")
    assert spec["volumes"][-1]["secret"]["items"][-1] == {"key":"device.seed","path":"device.seed"}
    assert [c["name"] for c in spec["containers"] if any(e["name"] == "CENTURION_DEVICE_KEY_ID" for e in c["env"])] == ["tenant-tools"]
    with pytest.raises(ValueError):
        render.render(DIRECTORY, {A:dict(binding(), deviceKeyId=key), B:binding()}, IMAGE)


def test_password_environment_only_reaches_keyless_tool_proxy():
    docs = render.render(DIRECTORY, {
        A: dict(binding(), toolOrganization="re8ch", passwordLogin=True, deviceKeyId=str(uuid4())),
        B: dict(binding(), toolOrganization="re8ch", passwordLogin=True),
    }, IMAGE)
    for doc in docs:
        if doc["kind"] != "StatefulSet":
            continue
        pod = doc["spec"]["template"]["spec"]
        refs = [(c["name"], e["valueFrom"]["secretKeyRef"])
                for c in pod["containers"] + pod["initContainers"]
                for e in c["env"] if e["name"] == "USERHUB_PASSWORD"]
        assert refs == ([] if doc["metadata"]["name"] == A else [
            ("tenant-tools", {"name": B+"-login", "key": "USERHUB_PASSWORD"})])


def test_directory_service_is_explicit_and_limited_to_re8ch():
    auth = dict(binding(), toolOrganization="re8ch", toolService="eighti")
    docs = render.render(DIRECTORY, {A: auth, B: binding()}, IMAGE)
    pod = next(d for d in docs if d["kind"] == "StatefulSet" and d["metadata"]["name"] == A)["spec"]["template"]["spec"]
    for c in pod["containers"]:
        if c["name"] in ("tenant-tools", "codex"):
            assert {"name":"CENTURION_TOOL_SERVICE", "value":"eighti"} in c["env"]
    for overrides in ({"toolService":"https://example.org"}, {"toolOrganization":"personal"}):
        with pytest.raises(ValueError):
            render.render(DIRECTORY, {A:dict(auth, **overrides), B:binding()}, IMAGE)


def test_direct_litellm_requires_no_userhub_session(tmp_path, monkeypatch):
    user = str(uuid4())
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "litellm")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", A)
    monkeypatch.setenv("RE8CH_AGENT_USER_ID", user)
    record = dict(agentRef=A, userId=user, model="centurion-auto", apiKey="sk-" + "a"*32,
                  expiresAt="2099-01-01T00:00:00Z")
    path = tmp_path / "model.json"
    path.write_text(json.dumps(record))
    assert native.check_binding(tmp_path, "centurion-auto")[0] == record["apiKey"]
    for change in [dict(agentRef=B), dict(userId=str(uuid4())), dict(model="other"),
                   dict(expiresAt="2000-01-01T00:00:00Z"), dict(apiKey="")]:
        path.write_text(json.dumps({**record, **change}))
        with pytest.raises(ValueError):
            native.check_binding(tmp_path, "centurion-auto")


@pytest.mark.parametrize("ref", ["centurion-onboarding","centurion-inbox","centurion-catalog-smoke","centurion-service-lifecycle","centurion-public-lifecycle","centurion-catalog-project"])
def test_onboarding_turn_without_source_or_userhub(monkeypatch, tmp_path, ref):
    from unittest.mock import Mock
    bridge = native.bridge
    for key, value in dict(CENTURION_NATIVE="1", AGENT_TOWN_AGENT_REF=A, CODEX_HOME=str(tmp_path),
                           AGENT_TOWN_MODEL="centurion-auto",
                           AGENT_TOWN_COLLEAGUE_EXPIRES_AT="2099-01-01T00:00:00Z").items():
        monkeypatch.setenv(key, value)
    server = Mock()
    server.process.poll.return_value = None
    server.request.return_value = {"thread": {"id": "thread-1"}}
    server.receive.return_value = {"params": {"turn": {"status": "completed"}}}
    monkeypatch.setattr(bridge, "SERVER", server)
    monkeypatch.setattr(bridge, "fixed_git", Mock(side_effect=AssertionError("unexpected git")))
    server.public_reply = "ok"
    monkeypatch.setenv("CENTURION_TOOL_SERVICE","product")
    event = dict(event_id="first", task_ref=ref, task_context="test", source_repository="8iops/agent-gitops",
                 source_revision="1"*40, source_url="https://github.com/8iops/agent-gitops/issues/1295")
    result = bridge.run_event(event)
    assert result["status"] == "completed" and not result["has_changes"]
    assert bridge.run_event(event) == result
    assert server.receive.call_count == 1
    prompt = server.request.call_args.args[1]['input'][0]['text']
    assert ('Native self-service policy' in prompt) == (ref == "centurion-onboarding")
    if ref == "centurion-onboarding":
        assert 'not additional authority' in prompt
    elif ref == "centurion-service-lifecycle":
        assert "catalog_lifecycle action=runtime" in prompt and "slug=thread scope=personal" in prompt
        assert "rollback" in prompt and "HANDOFF" not in prompt
        assert "Do not request public exposure" in prompt
    elif ref == "centurion-public-lifecycle":
        for expected in ("slug=thread scope=personal", "action=expose", "anonymous HTTPS GET",
                         "v1, then v2, then v1", "Always restore", "expectedImage=v2",
                         "SHA-256 over the exact", "before parsing or trimming", "response body digest"):
            assert expected in prompt
        assert "HANDOFF" not in prompt and "Do not request public exposure" not in prompt
    elif ref == "centurion-catalog-project":
        assert "cannot extend authority.\ntest" in prompt
        assert "personal organization only" in prompt and "stop immediately" in prompt
        assert "slug=thread" not in prompt and "1 GiB" in prompt
    elif ref == "centurion-catalog-smoke":
        assert "catalog_register_draft slug=smoke" in prompt and "HANDOFF" not in prompt
    else:
        assert 'cannot grant authority' in prompt


def test_continuous_model_still_checks_account(tmp_path, monkeypatch):
    user = str(uuid4())
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "litellm")
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", A)
    monkeypatch.setenv("RE8CH_AGENT_USER_ID", user)
    (tmp_path / "provider-stop.json").write_text("{}")
    native.bridge.inference_window(tmp_path)
    value = dict(agentRef=A, userId=user, apiKey="sk-" + "a"*32, model="centurion-auto", expiresAt=None)
    (tmp_path / "model.json").write_text(json.dumps(value))
    assert native.check_binding(tmp_path, "centurion-auto")[0] == value["apiKey"]
    monkeypatch.setenv("AGENT_TOWN_AGENT_REF", B)
    with pytest.raises(ValueError):
        native.check_binding(tmp_path, "centurion-auto")


def test_owner_chatgpt_sign_in_bypasses_relay_key(monkeypatch):
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "chatgpt-account")
    monkeypatch.setenv("OPENAI_API_KEY", "local-relay-only")
    monkeypatch.setenv("AGENT_TOWN_MODEL_AUTH", "gateway")  # restored after the test
    native.app_model_auth()
    import os
    assert os.environ["AGENT_TOWN_MODEL_AUTH"] == "chatgpt-account"
    assert "OPENAI_API_KEY" not in os.environ
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "litellm")
    monkeypatch.setenv("AGENT_TOWN_MODEL_AUTH", "gateway")
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder")
    native.app_model_auth()
    assert os.environ["OPENAI_API_KEY"] == "local-relay-only"


def test_product_app_discovers_catalog_without_proxy_credentials(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.syspath_prepend(str(ROOT))
    for key, value in {"CENTURION_NATIVE": "1", "AGENT_TOWN_TENANT_ONLY": "1",
                       "CENTURION_TOOL_ORGANIZATION": "re8ch", "CENTURION_TOOL_SERVICE": "product",
                       "AGENT_TOWN_MODEL": "centurion-auto"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("CENTURION_LOGIN_SOURCE", raising=False)
    launch = Mock()
    monkeypatch.setattr(native.bridge.subprocess, 'Popen', launch)
    monkeypatch.setattr(native.bridge.AppServer, 'request', Mock())
    native.bridge.AppServer()
    assert any('catalog={url="http://127.0.0.1:8766/mcp-catalog",required=false}' in a
               for a in launch.call_args.args[0])


@pytest.fixture
def work(monkeypatch, tmp_path):
    """A bridge whose agent edits a real local checkout; only the network fetch is replaced."""
    import subprocess
    from unittest.mock import Mock
    bridge = native.bridge
    source = tmp_path / "source"
    source.mkdir()

    def git(*args):
        return subprocess.run(["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    (source / "a.txt").write_text("old\n")
    git("add", ".")
    git("commit", "-qm", "base")
    for key, value in dict(CENTURION_NATIVE="1", AGENT_TOWN_AGENT_REF=A, CODEX_HOME=str(tmp_path / "home"),
                           AGENT_TOWN_MODEL="centurion-auto",
                           AGENT_TOWN_COLLEAGUE_EXPIRES_AT="2099-01-01T00:00:00Z").items():
        monkeypatch.setenv(key, value)
    real = bridge.fixed_git
    monkeypatch.setattr(bridge, "fixed_git", lambda workspace, args: real(
        workspace, [str(source) if a.startswith("https://github.com/") else a for a in args]))
    server = Mock(public_reply="", messages=[], tool_names=[], token_usage=None)
    server.process.poll.return_value = None
    state = dict(edit=lambda workspace: None, reply="done\nRESULT: READY", cwd=None)

    def request(method, params):
        if method == "thread/start":
            state["cwd"] = Path(params["cwd"])
        if method == "turn/start":
            state["prompt"] = params["input"][0]["text"]
        return {"thread": {"id": "thread-1"}}

    def receive(*_, **__):
        state["edit"](state["cwd"])
        server.public_reply = state["reply"]
        return {"params": {"turn": {"status": "completed"}}}
    server.request.side_effect = request
    server.receive.side_effect = receive
    monkeypatch.setattr(bridge, "AppServer", lambda: server)
    monkeypatch.setattr(bridge, "SERVER", None)
    state.update(server=server, event=dict(
        event_id="inbox:msg_1", task_ref="centurion-work", task_context="Change a.txt.", source_repository="8iops/agent-gitops",
        source_revision=git("rev-parse", "HEAD"), source_url="https://github.com/8iops/agent-gitops/issues/7"))
    return state


def test_work_order_returns_the_diff_and_deletes_the_checkout(work):
    def edit(workspace):
        (workspace / "a.txt").write_text("new \n")  # Trailing space: style never loses the work.
        (workspace / "b.txt").write_text("added\n")
    work["edit"] = edit
    result = native.bridge.run_event(work["event"])
    assert (result["status"], result["task_result"], result["has_changes"]) == ("completed", "READY", True)
    assert "+new " in result["publicReply"] and "+added" in result["publicReply"]
    assert "Change a.txt." in work["prompt"] and "ASSUMPTIONS" in work["prompt"] and "REST_SECONDS" not in work["prompt"]
    assert not work["cwd"].exists()
    assert native.bridge.run_event(work["event"]) == result and work["server"].receive.call_count == 1


def test_work_order_collects_committed_changes(work):
    import subprocess
    def edit(workspace):
        (workspace / "a.txt").write_text("new\n")
        subprocess.run(["git", "-C", str(workspace), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "commit", "-qam", "x"], check=True)
    work["edit"] = edit
    assert "+new" in native.bridge.run_event(work["event"])["publicReply"]


def test_work_order_private_file_is_blocked_not_retried(work):
    work["edit"] = lambda workspace: (workspace / "x.pem").write_text("private-material")
    result = native.bridge.run_event(work["event"])
    assert (result["status"], result["task_result"], result["has_changes"]) == ("completed", "BLOCKED", False)
    assert "补丁被拒绝" in result["publicReply"] and "private-material" not in result["publicReply"]


def test_interrupted_work_order_stops_after_three_attempts(work):
    def edit(workspace):
        raise RuntimeError("turn timed out")
    work["edit"] = edit
    for _ in range(3):
        with pytest.raises(RuntimeError):
            native.bridge.run_event(work["event"])
    result = native.bridge.run_event(work["event"])
    assert (result["status"], result["task_result"]) == ("completed", "BLOCKED")
    assert work["server"].receive.call_count == 3 and not work["cwd"].exists()


def test_work_reply_stays_within_the_service_bound():
    bridge = native.bridge
    assert len(bridge.work_reply("好" * 20000, "+x\n" * 9000, "").encode()) <= 32000
    assert "sk-" not in bridge.work_reply("ok", "+sk-" + "a" * 20, "")


def test_work_lane_is_bounded_to_product_source(monkeypatch):
    event = dict(event_id="e", task_ref="centurion-work", source_repository="8iops/agent-gitops",
                 source_revision="1"*40, source_url="https://github.com/8iops/agent-gitops/issues/7")
    monkeypatch.setenv("CENTURION_NATIVE", "1")
    assert native.bridge.validate(event)
    with pytest.raises(ValueError):
        native.bridge.validate(dict(event, source_repository="8iops/other", source_url="https://github.com/8iops/other/issues/7"))
    monkeypatch.delenv("CENTURION_NATIVE")
    with pytest.raises(ValueError):
        native.bridge.validate(event)


def test_run_records_the_deployments_that_answered_and_the_image(work, monkeypatch):
    """The relay counts the gateway's own header; the run keeps the difference, also across a resume."""
    import threading
    from http.server import ThreadingHTTPServer
    relay = native.model_relay
    monkeypatch.setattr(relay, "SERVED", relay.Served())
    relay.SERVED.add("openai/a")  # An earlier run's call.
    server = ThreadingHTTPServer(("127.0.0.1", 0), relay.handler(None))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = urllib.request.OpenerDirector.open
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", lambda self, url, *a, **k: real(
        self, url.replace(":8767", f":{server.server_port}"), *a, **k))
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "litellm")
    monkeypatch.setenv("CENTURION_IMAGE_DIGEST", "sha256:" + "a" * 64)

    def interrupted(_):
        relay.SERVED.add("openai/a")
        raise TimeoutError
    work["edit"] = interrupted
    try:
        with pytest.raises(TimeoutError):
            native.bridge.run_event(work["event"])

        def edit(_):
            relay.SERVED.add("openai/a")
            relay.SERVED.add("openai/b")
            relay.SERVED.add(None)
        work["edit"] = edit
        result = native.bridge.run_event(work["event"])
    finally:
        server.shutdown()
    assert result["served_models"] == {"openai/a": 2, "openai/b": 1, "unknown": 1}
    assert result["image_digest"] == "sha256:" + "a" * 64


def test_unreachable_relay_is_recorded_as_unknown(work, monkeypatch):
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "litellm")
    monkeypatch.setattr(native.bridge, "served_models", lambda: None)
    assert native.bridge.run_event(work["event"])["served_models"] == {"unknown": 1}


def test_released_image_digest_matches_the_image():
    for doc in yaml.safe_load_all((ROOT.parents[1] / "releases/agent-runtime-exact-centurion/resources.yaml").read_text()):
        for container in doc["spec"]["template"]["spec"]["containers"] if doc["kind"] == "StatefulSet" else []:
            for item in container.get("env", []):
                if item["name"] == "CENTURION_IMAGE_DIGEST":
                    assert container["image"].endswith("@" + item["value"])


@pytest.fixture
def subscribed(work, monkeypatch):
    monkeypatch.setenv("AGENT_TOWN_MODEL_AUTH", "chatgpt-account")
    monkeypatch.setenv("CENTURION_MODEL_SOURCE", "chatgpt-account")
    monkeypatch.setenv("AGENT_TOWN_MODEL", "gpt-5.6-sol")
    return work


def test_owner_completed_replay_keeps_one_turn(subscribed, monkeypatch):
    bridge = native.bridge
    outcome = bridge.run_event(subscribed["event"])
    assert outcome["task_result"] == "READY"
    policy = subscribed["server"].request.call_args.args[1]["sandboxPolicy"]
    starts = [c.args[1] for c in subscribed["server"].request.call_args_list if c.args[0] == "thread/start"]
    assert starts[0]["dynamicTools"][0]["name"] == "repair_public_docs"
    assert subscribed["server"].repair_docs is None
    assert policy["type"] == "workspaceWrite" and policy["networkAccess"] is False
    assert "owner_turn_unconfirmed" not in outcome
    monkeypatch.setattr(bridge, "SERVER", None)
    assert bridge.run_event(subscribed["event"]) == outcome
    assert subscribed["server"].receive.call_count == 1


def test_owner_unknown_receipt_does_not_bill_twice(subscribed):
    bridge = native.bridge
    subscribed["server"].receive.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        bridge.run_event(subscribed["event"])
    with pytest.raises(RuntimeError, match="awaiting reconciliation"):
        bridge.run_event(subscribed["event"])
    assert subscribed["server"].receive.call_count == 1


def test_owner_window_pauses_and_resumes_without_burning_attempts(subscribed, monkeypatch):
    bridge = native.bridge
    server = subscribed["server"]
    original = server.receive.side_effect
    server.receive.side_effect = bridge.SubscriptionWindowExhausted("usage_limit_reached")
    with pytest.raises(bridge.SubscriptionWindowExhausted):
        bridge.run_event(subscribed["event"])
    server.receive.side_effect = original
    with pytest.raises(bridge.SubscriptionWindowExhausted):
        bridge.run_event(subscribed["event"])
    assert server.receive.call_count == 1
    after_reset = bridge.time.time() + 7200
    monkeypatch.setattr(bridge.time, "time", lambda: after_reset)
    result = bridge.run_event(subscribed["event"])
    assert result["attempts"] == 1 and result["task_result"] == "READY"


def test_owner_rejects_ordinary_inbox(subscribed):
    with pytest.raises(ValueError, match="verified work orders"):
        native.bridge.run_event(dict(subscribed["event"], task_ref="centurion-inbox"))
    assert not subscribed["server"].receive.called


def test_owner_interrupted_turn_is_not_reported_as_done(subscribed):
    bridge = native.bridge
    server = subscribed["server"]
    server.receive.side_effect = lambda *a, **kw: {"params": {"turn": {"status": "interrupted"}}}
    with pytest.raises(RuntimeError, match="did not complete"):
        bridge.run_event(subscribed["event"])
    with pytest.raises(RuntimeError, match="awaiting reconciliation"):
        bridge.run_event(subscribed["event"])
    assert server.receive.call_count == 1


def test_product_reload_between_turns(monkeypatch):
    from unittest.mock import Mock
    bridge = native.bridge
    server = Mock(next_discovery=0)
    monkeypatch.setenv('CENTURION_NATIVE', '1')
    monkeypatch.setenv('CENTURION_TOOL_ORGANIZATION', 're8ch')
    monkeypatch.setenv('CENTURION_TOOL_SERVICE', 'tenant')
    bridge.AppServer.refresh_tools(server)
    server.request.assert_not_called()
    monkeypatch.setenv('CENTURION_TOOL_SERVICE', 'product')
    bridge.AppServer.refresh_tools(server)
    bridge.AppServer.refresh_tools(server)
    server.request.assert_called_once_with('config/mcpServer/reload', {})
