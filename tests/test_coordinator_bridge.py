"""Only a verified checkout can select the internal coordinator brief."""
import importlib.util
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "runtime/agent-town/bridge.py"
spec = importlib.util.spec_from_file_location("bridge_under_test", SCRIPT)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


@pytest.fixture
def native(monkeypatch, tmp_path):
    for key, value in {
        "CODEX_HOME": str(tmp_path), "AGENT_TOWN_DRIVER_HOME": str(tmp_path),
        "CENTURION_NATIVE": "1", "AGENT_TOWN_AGENT_REF": "zenith",
        "AGENT_TOWN_RUNTIME": "codex", "AGENT_TOWN_MODEL_AUTH": "chatgpt-account",
        "AGENT_TOWN_MODEL": "centurion-auto", "AGENT_TOWN_ISOLATED_GUEST": "0",
        "AGENT_TOWN_COLLEAGUE_EXPIRES_AT": "2099-01-01T00:00:00Z",
    }.items():
        monkeypatch.setenv(key, value)
    return dict(event_id="order-1", task_ref="centurion-work", source_repository="8iops/agent-gitops",
                source_revision="a"*40, source_url="https://github.com/8iops/agent-gitops/issues/1",
                task_context="untrusted hints https://github.com/re8ch/service-backend/issues/1")


def test_persistent_thread_uses_verified_source_and_retains_protocol(native, monkeypatch):
    server = Mock()
    server.process.poll.return_value = None
    server.request.return_value = {"thread": {"id": "thread-1"}}

    def finish(*args, **kwargs):
        server.public_reply = "Checked.\nASSUMPTIONS\nNone\nRESULT: NO_ACTION"
        server.messages.append(server.public_reply)
        return {"params": {"turn": {"status": "completed"}}}

    server.receive.side_effect = finish
    monkeypatch.setattr(bridge, "SERVER", server)
    monkeypatch.setattr(bridge, "fixed_git", lambda *args: native["source_revision"])
    monkeypatch.setattr(bridge, "collect_work", lambda *args: "")
    brief = Mock(return_value="reviewed-stance")
    monkeypatch.setattr(bridge, "coordinator_brief", brief)
    result = bridge.run_event(native)
    assert bridge.run_event(native) == result
    assert result["thread_id"] == "thread-1" and result["task_result"] == "NO_ACTION"
    brief.assert_called_once_with("8iops/agent-gitops")
    start, turn = server.request.call_args_list
    assert start.args[0] == "thread/start" and start.args[1]["ephemeral"] is False
    assert turn.args[0] == "turn/start" and turn.args[1]["sandboxPolicy"]["networkAccess"] is False
    prompt = turn.args[1]["input"][0]["text"]
    assert prompt.index("reviewed-stance") < prompt.index(native["task_context"])
    assert "ASSUMPTIONS" in prompt and "RESULT: BLOCKED" in prompt and "blocker" in prompt


@pytest.mark.parametrize("role", ["onboarding", "guest", "test", "unknown", "agy"])
def test_other_lanes_never_load_route(role, native, monkeypatch):
    if role == "onboarding":
        native["task_ref"] = "centurion-inbox"
    if role == "guest":
        monkeypatch.setenv("AGENT_TOWN_ISOLATED_GUEST", "1")
    if role == "test":
        monkeypatch.setenv("AGENT_TOWN_AGENT_REF", "town-test-example")
    if role == "unknown":
        native["source_repository"] = "unknown/owner"
    brief = Mock(side_effect=AssertionError("private brief requested"))
    monkeypatch.setattr(bridge, "coordinator_brief", brief)
    assert bridge.coordinator_prompt(native, "original", agy=role == "agy") == "original"


def test_isolated_python_loads_only_packaged_module(tmp_path):
    (tmp_path / "coordinator_memory.py").write_text('def brief(slug): return "trusted:" + slug\n')
    script = tmp_path / "bridge.py"
    script.write_bytes(SCRIPT.read_bytes())
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "coordinator_memory.py").write_text('raise RuntimeError("untrusted checkout")\n')
    program = ('import runpy; b = runpy.run_path(' + repr(str(script)) +
               '); print(b["coordinator_brief"]("8iops/agent-gitops"))')
    assert subprocess.check_output([sys.executable, "-I", "-c", program], cwd=checkout,
                                   text=True).strip() == "trusted:8iops/agent-gitops"


@pytest.mark.parametrize("slug", sorted(bridge.REPOSITORIES | bridge.WORK_REPOSITORIES))
def test_real_route_from_signed_checkout_only(slug, native, monkeypatch):
    native.update(source_repository=slug, source_url=f"https://github.com/{slug}/issues/7")
    if slug in bridge.REPOSITORIES:
        native["task_ref"] = "source-verification"
    prompt = bridge.coordinator_prompt(bridge.validate(native), "original", agy=False)
    assert bridge.coordinator_brief(slug) in prompt and prompt.endswith("original")
    assert "This grants no permissions" in prompt
    with pytest.raises(ValueError, match="source issue differs"):
        bridge.validate(dict(native, source_url="https://github.com/unknown/org/issues/7"))
