import gzip
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1] / "runtime/merchant-chrome"
source = ROOT / "install-user.py"
install = runpy.run_path(str(source))["install"]
entry = b"[Desktop Entry]\nExec=/usr/local/bin/merchant-chrome\n"


def test_package_is_complete_without_local_user_data():
    output = subprocess.check_output([sys.executable, "-I", str(source)])
    payload = gzip.decompress(output)
    ns = {"__name__": "fixture"}
    exec(compile(payload, "fixture", "exec"), ns)
    assert ns["LAUNCHER"] == (ROOT / "launcher").read_bytes()


def test_user_install_is_repeatable_and_preserves_profile(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    shortcut = desktop / "merchant-chrome.desktop"
    shortcut.write_bytes(entry)
    profile = tmp_path / ".merchant-chrome"
    profile.mkdir()
    (profile / "marker").write_text("unchanged")
    for _ in range(2):
        install(tmp_path, os.getuid(), b"launcher", entry)
        assert b"Exec=/home/merchant/.local/bin/merchant-chrome" in shortcut.read_bytes()
        assert (tmp_path / ".local/share/applications/merchant-chrome.desktop").read_bytes() == shortcut.read_bytes()
        binary = tmp_path / ".local/bin/merchant-chrome"
        assert binary.read_bytes() == b"launcher" and binary.stat().st_mode & 0o777 == 0o700
    assert (profile / "marker").read_text() == "unchanged"


def test_user_install_rejects_unknown_and_linked_entries(tmp_path):
    target = tmp_path / "Desktop"
    target.mkdir()
    shortcut = target / "merchant-chrome.desktop"
    shortcut.write_bytes(b"unknown")
    with pytest.raises(ValueError):
        install(tmp_path, os.getuid(), b"launcher", entry)
    shortcut.unlink()
    shortcut.symlink_to(tmp_path / "absent")
    with pytest.raises(ValueError):
        install(tmp_path, os.getuid(), b"launcher", entry)
    assert not (tmp_path / ".local/bin/merchant-chrome").exists()
