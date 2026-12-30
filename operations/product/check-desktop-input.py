"""Exercise the offline merchant image's real X display, using its existing XTEST library."""
import ctypes as c
import json
from pathlib import Path
import subprocess
import time


def wait_for(check):
    for _ in range(100):
        if check():
            return
        time.sleep(.1)
    raise RuntimeError("desktop state did not converge")


def showing():
    return subprocess.check_output(["xprop", "-root", "_NET_SHOWING_DESKTOP"]).rstrip().endswith(b"= 1")


def active():
    value = subprocess.check_output(["xprop", "-root", "_NET_ACTIVE_WINDOW"]).split(b"#")[-1].split(b",")[0].strip()
    return int(value, 16) if value.startswith(b"0x") else 0


def browser_windows():
    lines = subprocess.check_output(["wmctrl", "-lx"]).splitlines()
    return {int(row.split()[0], 16) for row in lines if b".Google-chrome " in row or b".Chromium " in row or b".Chromium-browser " in row}


def keypress(*keys):
    codes = [x.XKeysymToKeycode(display, x.XStringToKeysym(key.encode())) for key in keys]
    assert all(codes)
    for code in codes:
        xt.XTestFakeKeyEvent(display, code, 1, 0)
    for code in reversed(codes):
        xt.XTestFakeKeyEvent(display, code, 0, 0)
    x.XSync(display, 0)


policy = json.loads((Path("/etc/opt/chrome" if Path("/opt/google/chrome/chrome").exists() else "/etc/chromium") / "policies/managed/merchant.json").read_text())
for key in ("LocalNetworkAccessBlockedForUrls", "LoopbackNetworkBlockedForUrls", "LocalNetworkBlockedForUrls"):
    assert policy[key] == ["*"]
x = c.CDLL("libX11.so.6")
xt = c.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = c.c_void_p
display = c.c_void_p(x.XOpenDisplay(None))
assert display.value
wait_for(lambda: active() in browser_windows())
keypress("Control_L", "Alt_L", "d")
wait_for(showing)
keypress("Control_L", "Alt_L", "b")
wait_for(lambda: not showing() and active() in browser_windows())
initial = browser_windows()
keypress("Control_L", "n")
wait_for(lambda: active() in browser_windows() - initial)
time.sleep(.4)
before = active()
keypress("Alt_L", "Tab")
wait_for(lambda: active() in browser_windows() - {before})
keypress("Alt_L", "Shift_L", "Tab")
wait_for(lambda: active() == before)
