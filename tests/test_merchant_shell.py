import runpy
import subprocess
from pathlib import Path
from unittest.mock import patch


def test_xfce_readiness():
    desktop = Path(__file__).resolve().parents[1] / 'runtime/merchant-browser/desktop'
    ready = runpy.run_path(str(desktop))['xfce_ready']
    panel = b'0x100 -1 xfce4-panel.Xfce4-panel host xfce4-panel\n'
    background = b'0x200 -1 xfdesktop.Xfdesktop host Desktop\n'
    browser = b'0x300 0 chromium-browser.Chromium-browser host xfdesktop.Xfdesktop xfce4-panel.Xfce4-panel\n'
    for windows in (b'', browser, panel, background, panel + browser, background + browser):
        with patch('subprocess.check_output', return_value=windows):
            assert not ready()
    with patch('subprocess.check_output', return_value=panel + background + browser):
        assert ready()
    with patch('subprocess.check_output', side_effect=subprocess.CalledProcessError(1, 'wmctrl')):
        assert not ready()


def test_clone_single_writer(tmp_path):
    import os
    import pytest
    claim = runpy.run_path('runtime/merchant-browser/desktop')['claim_profile']
    lock = tmp_path / 'SingletonLock'
    lock.symlink_to('previous-host-123')
    fd = claim(tmp_path)
    try:
        assert not lock.is_symlink()
        lock.symlink_to('current-host-123')
        with pytest.raises(BlockingIOError):
            claim(tmp_path)
        assert lock.is_symlink()
    finally:
        os.close(fd)


def test_unlock_fails_closed(tmp_path):
    import pytest
    unlock = runpy.run_path('runtime/merchant-browser/desktop')['unlock']
    key = tmp_path / 'unlock'
    key.touch()
    with pytest.raises(RuntimeError):
        unlock(tmp_path, key)
    key.write_bytes(b'x' * 32)
    alias = 'object path "/org/freedesktop/secrets/collection/login"'
    with patch('subprocess.run'), patch('subprocess.check_output', side_effect=[alias, 'variant boolean true']):
        with pytest.raises(RuntimeError):
            unlock(tmp_path, key)
    with patch('subprocess.run'), patch('subprocess.check_output', side_effect=[alias, 'variant boolean false']):
        unlock(tmp_path, key)
