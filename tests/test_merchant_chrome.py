import json
from pathlib import Path
import re
import runpy
import subprocess
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1] / "runtime"
CHROME = ROOT / "merchant-chrome"
build = runpy.run_path(str(CHROME / "guest.py"))["build"]
prepare_keyring = runpy.run_path(str(CHROME / "launcher"))["prepare_keyring"]


def test_dedicated_google_identity():
    identity = "a.1@shop.example"
    seed = build(identity)
    files = {file["path"]: file for file in seed["write_files"]}
    policy = json.loads(files["/etc/opt/chrome/policies/managed/merchant.json"]["content"])
    match = re.compile(policy["RestrictSigninToPattern"]).fullmatch
    assert match(identity)
    for other in ("aX1@shop.example", "a.1@shop-example", "a.1@shop.example.org", "b@shop.example"):
        assert not match(other)
    for key in ("BrowserAddPersonEnabled", "BrowserGuestModeEnabled", "RemoteDebuggingAllowed"):
        assert policy[key] is False
    existing = json.loads((ROOT / "merchant-browser/policy.json").read_text())
    for key, value in existing.items():
        if key != "DownloadDirectory":
            assert policy[key] == value
    assert all(f["owner"] == "root:root" for f in files.values())
    assert seed["users"] == [] and not seed["ssh_pwauth"] and seed["disable_root"]
    assert seed["runcmd"] == [["bash", "/run/provision.sh"]]
    subprocess.run(["bash", "-n"], input=files["/run/provision.sh"]["content"], text=True, check=True)


@pytest.mark.parametrize("bad", ["", ".*@shop.example", "foo@bar.example\nother@shop.example", "foo@x", "a|b@shop.example"])
def test_reject_arbitrary_policy(bad):
    with pytest.raises(ValueError):
        build(bad)


@pytest.mark.parametrize("collection,locked,expected", [
    ("/", "variant       boolean false", False),
    ("/org/freedesktop/secrets/collection/session", "variant       boolean false", False),
    ("/org/freedesktop/secrets/collection/login", "variant       boolean true", False),
    ("/org/freedesktop/secrets/collection/login", "variant       boolean false", True),
])
def test_requires_unlocked_login_collection(collection, locked, expected):
    replies = [f'method return time=0\n   object path "{collection}"\n', f'method return time=0\n   {locked}\n']
    with patch("subprocess.check_output", side_effect=replies) as call, patch("subprocess.Popen") as open_ui:
        assert prepare_keyring() is expected
        if expected:
            open_ui.assert_not_called()
        else:
            assert open_ui.call_args_list[0].args[0] == ["/usr/bin/seahorse"]
            dialog = open_ui.call_args_list[1].args[0]
            assert dialog[0] == "/usr/bin/xfce4-terminal" and "/usr/bin/whiptail" in dialog
            assert ("Unlock" if collection.endswith("/login") else "Password Keyring") in dialog[-3]
        assert call.call_args_list[0].args[0][-1] == "string:default"
        for c in call.call_args_list:
            assert c.args[0][0] == "/usr/bin/dbus-send" and "GetSecrets" not in str(c)


def test_merchant_relay_is_explicit_and_fixed():
    identity = "a.1@shop.example"
    offline = build(identity)
    enabled = build(identity, merchant_relay=True)
    base = {f["path"]: f for f in offline["write_files"]}
    files = {f["path"]: f for f in enabled["write_files"]}
    overlay = files.pop("/etc/opt/chrome/policies/managed/merchant-relay.json")
    assert files == base
    assert overlay["owner"] == "root:root" and overlay["permissions"] == "0644"
    assert identity not in overlay["content"]
    policy = json.loads(overlay["content"])
    assert policy["ProxySettings"] == {
        "ProxyMode": "fixed_servers",
        "ProxyServer": "http://merchant-relay.re8ch-merchant.svc.cluster.local:18086",
    }
    assert policy["BrowserSignin"] == 1 and policy["QuicAllowed"] is False
    assert policy["PasswordManagerEnabled"] is True
    assert policy["PasswordManagerPasskeysEnabled"] is True
    assert not set(policy).intersection(json.loads(base["/etc/opt/chrome/policies/managed/merchant.json"]["content"]))


def test_reject_caller_proxy():
    import sys
    process = subprocess.run([sys.executable, str(CHROME / "guest.py"), "--merchant-relay=http://example.org"],
                             input="a.1@shop.example", text=True, capture_output=True)
    assert process.returncode != 0 and process.stdout == ""


def test_relay_seed_cli():
    import sys
    identity = "a.1@shop.example"
    result = subprocess.run([sys.executable, str(CHROME / "guest.py"), "--merchant-relay"],
                            input=identity, text=True, capture_output=True, check=True)
    header, config = result.stdout.split("\n", 1)
    assert header == "#cloud-config"
    assert json.loads(config) == build(identity, merchant_relay=True)
