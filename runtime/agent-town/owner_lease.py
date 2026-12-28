"""Opt-in bounded renewal for the R640 edit loop only.

An approved SSA manifest grants a fixed additional window. This clock never
moves the manifest ceiling or extends the socket, customer or provider grants.
Codex alone owns authentication and token refresh. No inference is requested.
"""
import datetime as dt
import json
import math
import os
from product.github_apps import owner_identity as worker_identity
from pathlib import Path
import subprocess
import tempfile
import time

import owner_edits as edits


DAY = 86400
MARGIN = 300  # An edit turn has a 180s upper bound.


def require(ok):
    if not ok:
        raise ValueError("owner renewal unavailable")


def timestamp(raw):
    value = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    require(value.tzinfo is not None)
    return value.timestamp()


def account_available(channel):
    channel.request(1, "initialize", dict(clientInfo=dict(name="eighti", title="8i", version="1.0")))
    channel.send(None, "initialized", {})
    account = channel.request(2, "account/read", dict(refreshToken=False)).get("account")
    require(account and account.get("type") == "chatgpt")
    rates = channel.request(3, "account/rateLimits/read", {})["rateLimits"]
    require(not rates.get("rateLimitReachedType") and rates.get("primary"))
    for window in (rates["primary"], rates.get("secondary")):
        if window is not None:
            used = window.get("usedPercent")
            require(type(used) in (int, float) and 0 <= used < 100)


def probe():
    home = Path("/owner")
    auth = (home / "auth.json").lstat()
    require(auth.st_uid == os.getuid() and auth.st_nlink == 1)
    require(not home.is_symlink() and not os.path.lexists(home / "config.toml"))
    argv = [edits._SERVER, "--listen", "stdio://"]
    for setting in edits._SETTINGS:
        argv.extend(["-c", setting])
    env = dict(HOME=str(home), CODEX_HOME=str(home), PATH="/usr/bin:/bin",
               HTTPS_PROXY=edits._PROXY, https_proxy=edits._PROXY, NO_PROXY="localhost,127.0.0.1")
    with tempfile.TemporaryDirectory(dir="/tmp") as cwd:
        with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                channel = edits._Channel(proc)
                channel.end = time.monotonic() + 30
                account_available(channel)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()


class Lease:
    def __init__(self, bridge):
        self.bridge = bridge
        self.home = Path("/owner")
        self.ref = os.environ["AGENT_TOWN_AGENT_REF"]
        self.cutoff = timestamp(os.environ["AGENT_TOWN_COLLEAGUE_EXPIRES_AT"])
        self.ceiling = timestamp(os.environ["CENTURION_OWNER_RENEW_UNTIL"])
        require(self.ref in worker_identity.REFS
                and os.getenv("CENTURION_NATIVE") == "1"
                and os.getenv("CENTURION_OWNER_EDITS") == "1"
                and os.getenv("CODEX_HOME") == "/owner"
                and os.getenv("CENTURION_MODEL_SOURCE") == "chatgpt-account"
                and 0 < self.ceiling - self.cutoff <= 60 * DAY
                and time.time() < self.ceiling)
        self.valid_until = self.cutoff
        self.retry_at = 0

    def check(self):
        require(time.time() + MARGIN < self.ceiling)
        self.bridge.chatgpt_account_ready()
        for flag in ("owner-revoked", "provider-stop.json"):
            require(not os.path.lexists(self.home / flag))
        pause = self.home / "subscription-pause.json"
        if os.path.lexists(pause):
            require(not pause.is_symlink() and pause.is_file())
            until = json.loads(pause.read_text())["until"]
            require(type(until) in (int, float) and math.isfinite(until) and 0 <= until <= time.time())

    def __call__(self):
        self.check()
        now = time.time()
        if now + MARGIN < self.valid_until:
            if now < self.cutoff:
                self.bridge.inference_window(self.home)
            return
        # The outer poll runs before the edit lock. Never probe concurrently
        # with a turn or refresh a nearly expired lease from inside a turn.
        require(time.monotonic() >= self.retry_at and self.bridge.LOCK.acquire(blocking=False))
        try:
            self.retry_at = time.monotonic() + 3600
            probe()
            self.check()
            self.valid_until = min(time.time() + DAY, self.ceiling)
            print("owner-lease renewed", self.ref, int(self.valid_until), flush=True)
        finally:
            self.bridge.LOCK.release()
