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
