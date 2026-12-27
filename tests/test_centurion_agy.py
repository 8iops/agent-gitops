import hashlib
import importlib.util
from pathlib import Path
import subprocess
import pytest


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("agy_bridge", Path(__file__).parents[1] / "runtime/agent-town/bridge.py")
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)
    for key, value in dict(HOME=str(tmp_path), CODEX_HOME=str(tmp_path), CENTURION_NATIVE="1",
                           AGENT_TOWN_RUNTIME="agy", CENTURION_MODEL_SOURCE="agy-account",
                           AGENT_TOWN_COLLEAGUE_EXPIRES_AT="2099-01-01T00:00:00Z",
                           OPENAI_API_KEY="never-forward", AGENT_TOWN_AGENT_REF="test").items():
        monkeypatch.setenv(key, value)
    cli = tmp_path / "agy"
    cli.write_text("""#!/bin/sh
set -eu
test -z "${OPENAI_API_KEY:-}"
test "$2" = --sandbox
test "$3" = --disable-slash-commands
echo called >> "$HOME/calls"
if test "$5" = accept-edits; then echo changed > file; fi
echo '{"conversation_id":"test-1","status":"SUCCESS","response":"hello","usage":{"total_tokens":8}}'
""")
    cli.chmod(0o700)
    bridge.AGY = str(cli)
    event = dict(event_id="evt", task_ref="centurion-inbox", task_context="hello",
                 source_repository="8iops/agent-gitops", source_revision="a"*40,
                 source_url="https://github.com/8iops/agent-gitops/issues/1")
    return bridge, event


def test_inbox(runtime, tmp_path, monkeypatch):
    bridge, event = runtime
    result = bridge.run_event(event)
    assert result["publicReply"] == "hello" and result["thread_id"] == "test-1"
    assert result["runtime"] == "agy" and result["token_usage"] == {"total_tokens": 8}
    assert bridge.run_event(event) == result
    assert (tmp_path / "calls").read_text() == "called\n"
    with pytest.raises(ValueError):
        bridge.run_event(dict(event, task_context="changed"))
    with pytest.raises(ValueError):
        bridge.run_event(dict(event, runtime="codex"))
    monkeypatch.setenv("AGENT_TOWN_RUNTIME", "codex")
    with pytest.raises(ValueError, match="different runtime"):
        bridge.run_event(event)


def test_work(runtime, tmp_path):
    bridge, event = runtime
    folder = tmp_path / "workspaces" / hashlib.sha256(b"evt").hexdigest()
    folder.mkdir(parents=True)
    def git(*args):
        return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()
    git("init")
    git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit",
        "--no-gpg-sign", "--allow-empty", "-m", "fixture")
    result = bridge.run_event(dict(event, task_ref="centurion-work", source_revision=git("rev-parse", "HEAD")))
    assert result["has_changes"] and "+changed" in result["publicReply"]
    assert not folder.exists()


def test_fail_closed(runtime, monkeypatch):
    bridge, event = runtime
    cli = Path(bridge.AGY)
    cli.write_text(cli.read_text().replace("SUCCESS", "ERROR"))
    with pytest.raises(RuntimeError):
        bridge.run_event(event)
    monkeypatch.setenv("AGENT_TOWN_RUNTIME", "unknown")
    with pytest.raises(ValueError):
        bridge.run_event(event)


def test_timeout(runtime, tmp_path):
    bridge, _ = runtime
    Path(bridge.AGY).write_text("#!/bin/sh\nsleep 30\n")
    with pytest.raises(RuntimeError, match="deadline"):
        bridge.AgyTurn(tmp_path).run("hello", False, 0.1)


def test_expired_or_unsupported(runtime, tmp_path, monkeypatch):
    bridge, event = runtime
    with pytest.raises(ValueError, match="inbox"):
        bridge.run_event(dict(event, task_ref="centurion-onboarding"))
    monkeypatch.setenv("AGENT_TOWN_COLLEAGUE_EXPIRES_AT", "2000-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="expired"):
        bridge.run_event(event)
    assert not (tmp_path / "calls").exists()
