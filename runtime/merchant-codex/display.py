"""Private owner UI and a separate ephemeral browser sharing only X11 and login handoff."""
import html
import ipaddress
import socket
import os
from pathlib import Path
import runpy
import secrets
import signal
import subprocess
import sys
import time
import tempfile

ROOT = Path(__file__).parent
DISPLAY = Path("/display")
START = DISPLAY / "start.html"
RUNTIME = Path("/run/user/1000")
DEVNULL = subprocess.DEVNULL


def handoff(url):
    # Never put the link in argv, browser preferences, stdout or the owner's durable home.
    pending = DISPLAY / "pending"
    pending.write_text('<meta http-equiv="refresh" content="0;url=' + html.escape(url) + '">')
    pending.replace(START)


def browser():
    os.environ["HOME"] = "/tmp/browser"
    os.environ["XDG_RUNTIME_DIR"] = "/tmp/browser/run"
    Path(os.environ["XDG_RUNTIME_DIR"]).mkdir(parents=True, exist_ok=True)
    while True:
        if not START.exists():
            time.sleep(0.4)
            continue
        with tempfile.TemporaryDirectory() as profile:
            with subprocess.Popen(["firefox-esr", "--no-remote", "--profile", profile,
                                   "--private-window", START.as_uri()], stdout=DEVNULL, stderr=DEVNULL) as child:
                while START.exists() and child.poll() is None:
                    time.sleep(0.4)
                if child.poll() is None:
                    child.terminate()
                else:
                    while START.exists():
                        time.sleep(0.4)


def start(*args):
    return subprocess.Popen(args, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL)


def ui(children):
    import tkinter as tk
    window = tk.Tk()
    window.title("RE8CH · Merchant Codex")
    text = tk.StringVar(value="Sign in with the designated re8ch owner.")
    tk.Label(window, textvariable=text, padx=32, pady=24).pack()

    def poll(child):
        if child.poll() is None:
            window.after(400, poll, child)
            return
        START.unlink(missing_ok=True)
        text.set("Authorization completed. Verify tool access separately." if child.returncode == 0
                 else "Authorization incomplete. Check the keyring and sign in again.")
        button.config(state="normal")

    def begin():
        button.config(state="disabled")
        text.set("Complete sign-in and unlock the private keyring when prompted.")
        poll(start(sys.executable, "-I", str(ROOT / "display.py"), "authorize"))

    def monitor():
        if any(child.poll() is not None for child in children):
            raise SystemExit(1)
        window.after(1000, monitor)

    button = tk.Button(window, text="Sign in to Merchant", command=begin)
    button.pack(pady=16)
    monitor()
    window.mainloop()


def authorize(owner):
    env = owner["environment"]()
    signal.signal(signal.SIGALRM, owner["timeout"])
    signal.alarm(owner["TIMEOUT"] + 30)
    with subprocess.Popen([owner["CLI"], "app-server", "--listen", "stdio://"],
                          cwd=owner["HOME"], env=env, text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=DEVNULL) as process:
        try:
            return owner["login"](process, handoff)
        finally:
            signal.alarm(0)
            START.unlink(missing_ok=True)
            process.terminate()


def desktop(owner, check):
    profile = owner["PROFILE"]
    owner["HOME"].mkdir(exist_ok=True)
    profile.mkdir(exist_ok=True)
    RUNTIME.mkdir(exist_ok=True)
    config = profile / "config.toml"
    if not config.exists():
        with config.open("xb") as file:
            file.write((ROOT / "config.toml").read_bytes())
        config.chmod(0o400)
    START.unlink(missing_ok=True)
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + str(RUNTIME / "bus")
    subprocess.run(["xauth", "-q"], input="add :99 . " + secrets.token_hex(16) + "\n",
                   text=True, check=True, stderr=DEVNULL)
    children = [start("Xvfb", ":99", "-auth", os.environ["XAUTHORITY"], "-nolisten", "tcp",
                      "-screen", "0", "1280x800x24"),
                start("dbus-daemon", "--session", "--nofork", "--address=" + os.environ["DBUS_SESSION_BUS_ADDRESS"])]
    for _ in range(100):
        if (RUNTIME / "bus").exists() and subprocess.run(["xdpyinfo"], stdout=DEVNULL, stderr=DEVNULL).returncode == 0:
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("private display unavailable")
    children += [start("openbox"), start("gnome-keyring-daemon", "--foreground", "--components=secrets")]
    for _ in range(100):
        try:
            owner["environment"]()
            break
        except ValueError:
            time.sleep(0.1)
    else:
        raise RuntimeError("private bus unavailable")
    ip = ipaddress.IPv4Address("127.0.0.1" if check else os.environ["POD_IP"])
    if not ip.is_private or ip.is_unspecified or ip.is_multicast:
        raise ValueError("dedicated private pod IP required")
    children.append(start("x11vnc", "-display", ":99", "-listen", str(ip), "-rfbport", "5900",
                          "-forever", "-nosel", "-noremote", "-no6", "-noipv6", "-nopw"))
    if check:
        subprocess.run([owner["CLI"], "--version"], check=True)
        for _ in range(100):
            try:
                with socket.create_connection((str(ip), 5900), timeout=2) as rfb:
                    if rfb.makefile("rb").readline() != b"RFB 003.008\n":
                        raise RuntimeError("invalid RFB greeting")
                    return
            except ConnectionRefusedError:
                time.sleep(0.1)
        raise RuntimeError("private RFB unavailable")
    ui(children)


if __name__ == "__main__":
    os.umask(0o077)
    mode, = sys.argv[1:]
    owner = runpy.run_path(str(ROOT / "owner.py"))
    if mode == "browser":
        browser()
    elif mode == "authorize":
        sys.exit(0 if authorize(owner) else 1)
    elif mode in ("desktop", "check"):
        desktop(owner, mode == "check")
    else:
        sys.exit(2)
