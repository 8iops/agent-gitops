import io
import json
from pathlib import Path
import runpy
import socket
import tomllib
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "runtime/merchant-codex"
app = runpy.run_path(str(CLIENT / "owner.py"))
CALLBACK = "http://127.0.0.1:17747/callback/example"


def test_private_read_only_endpoint():
    config = tomllib.loads((CLIENT / "config.toml").read_text())
    manifest = json.loads((ROOT / "plugins/re8ch-merchant/mcp.json").read_text())
    url = manifest["mcpServers"]["merchant"]["url"]
    assert url == "https://re8ch-merchant-portal.apps.re8ch.com/mcp"
    assert config == {
        "mcp_oauth_credentials_store": "keyring", "mcp_oauth_callback_port": 17747,
        "mcp_servers": {"merchant": {"url": url, "scopes": ["openid", "profile"],
            "enabled_tools": ["merchant_list", "merchant_observe", "merchant_batch_status"]}}}
    cli = json.loads((ROOT / "runtime/agent-town/official-cli.json").read_text())
    assert app["CLI"] == cli["executable"]


def test_owner_scope(tmp_path, monkeypatch):
    env = app["environment"]
    monkeypatch.setitem(env.__globals__, "HOME", tmp_path)
    monkeypatch.setitem(env.__globals__, "PROFILE", tmp_path / ".codex")
    uid = tmp_path.stat().st_uid
    if uid == 0:
        with pytest.raises(ValueError):
            env()
        return
    home = tmp_path / ".codex"
    home.mkdir(mode=0o700)
    config = home / "config.toml"
    config.write_bytes((CLIENT / "config.toml").read_bytes())
    monkeypatch.setitem(env.__globals__, "private_bus", lambda _: "unix:path=/run/example")
    monkeypatch.setenv("GH_TOKEN", "must-not-inherit")
    with pytest.raises(ValueError):
        env()
    config.chmod(0o400)
    assert set(env()) == {"HOME", "CODEX_HOME", "PATH", "RUST_LOG", "DBUS_SESSION_BUS_ADDRESS"}
    home.chmod(0o750)
    with pytest.raises(ValueError):
        env()
    home.chmod(0o700)
    config.unlink()
    config.symlink_to(CLIENT / "config.toml")
    with pytest.raises(ValueError):
        env()


def request(**changes):
    query = dict(response_type="code", redirect_uri=CALLBACK, scope="openid profile",
                 code_challenge_method="S256", state="test", code_challenge="challenge", client_id="mock")
    return app["AUTHORITY"] + "?" + urlencode(query | changes)


@pytest.mark.parametrize("url", [
    request().replace("db-rw.re8ch.com", "other.invalid"),
    request(redirect_uri="https://other.invalid/callback"),
    request(redirect_uri=CALLBACK.replace("17747", "1234")),
    request(redirect_uri=CALLBACK + "/.."), request(scope="openid profile email"),
    request(code_challenge_method="plain"), request(state=""), request() + "&state=ambiguous",
    request() + "\n", request() + "#fragment",
])
def test_reject_unexpected_redirect(url):
    with pytest.raises(ValueError):
        app["authorization"]({"authorizationUrl": url, "loginId": "one"})


@pytest.mark.parametrize("change,ok", [
    ({}, True), ({"success": False}, False), ({"loginId": "two"}, False),
    ({"name": "other"}, False), ({"threadId": "other"}, False),
    ({"error": "do-not-log"}, False),
])
def test_callback_correlation(change, ok, capsys):
    event = {"name": "merchant", "loginId": "one", "success": True} | change
    messages = [
        {"id": 1, "result": {}},
        {"id": 2, "result": {"authorizationUrl": request(), "loginId": "one"}},
        {"method": "mcpServer/oauthLogin/completed", "params": event},
    ]
    process = SimpleNamespace(stdin=io.StringIO(), stdout=map(json.dumps, messages))
    shown = []
    assert app["login"](process, shown.append) is ok
    assert shown == [request()]
    calls = [json.loads(line) for line in process.stdin.getvalue().splitlines()]
    assert [c["method"] for c in calls] == ["initialize", "initialized", "mcpServer/oauth/login"]
    assert calls[-1]["params"] == {"name": "merchant", "clientRegistration": "dcr",
                                    "scopes": ["openid", "profile"], "timeoutSecs": 300}
    captured = capsys.readouterr()
    assert not captured.out and not captured.err

def test_private_secret_service(tmp_path, monkeypatch):
    check = app["private_bus"]
    path = tmp_path / "bus"
    address = "unix:path=" + str(path)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address + ";unix:path=/other")
    with pytest.raises(ValueError):
        check(tmp_path)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    path.touch()
    with pytest.raises(ValueError):
        check(tmp_path)
    path.unlink()
    reply = SimpleNamespace(returncode=0, stdout=b"b false")
    def probe(command, **kwargs):
        assert command[-3:] == ["NameHasOwner", "s", "org.freedesktop.secrets"]
        assert kwargs["env"] == {}
        return reply
    monkeypatch.setattr(app["subprocess"], "run", probe)
    monkeypatch.chdir(tmp_path)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind("bus")
        with pytest.raises(ValueError):
            check(tmp_path)
        reply.stdout = b"b true"
        assert check(tmp_path) == address
        tmp_path.chmod(0o755)
        with pytest.raises(ValueError):
            check(tmp_path)


def test_display_handoff_is_atomic_and_escaped(tmp_path, monkeypatch, capsys):
    handoff = runpy.run_path(str(CLIENT / "display.py"))["handoff"]
    monkeypatch.setitem(handoff.__globals__, "DISPLAY", tmp_path)
    monkeypatch.setitem(handoff.__globals__, "START", tmp_path / "start.html")
    handoff('https://example.invalid/?a=1&b="><script>')
    assert list(tmp_path.iterdir()) == [tmp_path / "start.html"]
    assert 'a=1&amp;b=&quot;&gt;&lt;script&gt;' in (tmp_path / "start.html").read_text()
    assert capsys.readouterr() == ("", "")


def test_install_rejects_wrong_digest(tmp_path):
    install = runpy.run_path(str(CLIENT / "install.py"))["install"]
    with pytest.raises(ValueError, match="unreviewed archive"):
        install(io.BytesIO(b"invalid"), {"archiveSHA256": "00" * 32}, tmp_path)
    assert not list(tmp_path.iterdir())
