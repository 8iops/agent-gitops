"""Renew the native owner session daily after a read-only subscription check."""
import hashlib
import json
import math
import os
from product.github_apps import owner_identity as worker_identity
from pathlib import Path
import re
import subprocess
import tempfile
import time

import owner_edits as edits


DAY = 86400
USAGE_AGE = 1800
FIRST_WAIT, LAST_WAIT = 60, 3600
MARGIN = 300  # An edit turn has a 180s upper bound.


def require(ok):
    if not ok:
        raise ValueError("owner renewal unavailable")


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


def account_usage(channel):
    """What official Codex reports about the plan. The account itself leaves as a digest."""
    channel.request(1, "initialize", dict(clientInfo=dict(name="eighti", title="8i", version="1.0")))
    channel.send(None, "initialized", {})
    account = channel.request(2, "account/read", dict(refreshToken=False)).get("account")
    require(account and account.get("type") == "chatgpt" and account.get("email"))
    answer = channel.request(3, "account/rateLimits/read", {})
    rates = answer["rateLimits"]
    windows = [dict(minutes=w["windowDurationMins"], usedPercent=w["usedPercent"], resetsAt=w["resetsAt"])
               for w in (rates.get("primary"), rates.get("secondary"))
               if w and w.get("windowDurationMins") and w.get("resetsAt")]
    require(windows)
    # cli/8i/src/node_usage.rs makes the same digest, so one account is one pool everywhere.
    owner = account["email"].strip().lower() + "\n" + (answer.get("accountId") or "")
    return dict(service="chatgpt", plan=re.sub(r"[^A-Za-z0-9 ._()+-]", "", account.get("planType") or "")[:60],
                pool=hashlib.sha256(("chatgpt\n" + owner).encode()).hexdigest()[:16], windows=windows,
                reached=bool(rates.get("rateLimitReachedType")), readAt=int(time.time()))


def probe(ask=account_available):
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
                return ask(channel)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()


def recent_activity(home):
    from owner_multi import activity
    return activity(home)


class Lease:
    def __init__(self, bridge):
        self.bridge = bridge
        self.home = Path("/owner")
        self.ref = os.environ["AGENT_TOWN_AGENT_REF"]
        require(self.ref in worker_identity.REFS
                and os.getenv("CENTURION_NATIVE") == "1"
                and os.getenv("CENTURION_OWNER_EDITS") == "1"
                and os.getenv("CODEX_HOME") == "/owner"
                and os.getenv("CENTURION_MODEL_SOURCE") == "chatgpt-account"
                and os.getenv("CENTURION_OWNER_RENEWAL") == "daily")
        self.valid_until = 0
        self.retry_at = 0
        self.wait = FIRST_WAIT
        self.reading = None
        self.read_at = -math.inf

    def usage(self):
        """The account reading with what this worker did lately."""
        reading = self.account()
        work = reading and recent_activity(self.home)
        return dict(reading, activity=work) if work else reading

    def account(self):
        """The last reading, renewed when it is old and no turn runs. Never fails a caller.

        An exhausted plan is worth reporting, so a subscription pause does not stop this.
        """
        now = time.monotonic()
        if now - self.read_at < USAGE_AGE or not self.bridge.LOCK.acquire(blocking=False):
            return self.reading
        try:
            self.read_at = now
            self.bridge.chatgpt_account_ready()
            for flag in ("owner-revoked", "provider-stop.json"):
                require(not os.path.lexists(self.home / flag))
            self.reading = probe(account_usage)
            # The worker process slows colleague chat by this.
            (self.home / "account.json").write_text(json.dumps(self.reading))
        except Exception as exc:
            print("owner-usage unavailable", type(exc).__name__, flush=True)
        finally:
            self.bridge.LOCK.release()
        return self.reading

    def check(self):
        self.bridge.chatgpt_account_ready()
        for flag in ("owner-revoked", "provider-stop.json"):
            require(not os.path.lexists(self.home / flag))
        pause = self.home / "subscription-pause.json"
        if os.path.lexists(pause):
            require(not pause.is_symlink() and pause.is_file())
            until = json.loads(pause.read_text())["until"]
            require(type(until) in (int, float) and math.isfinite(until) and 0 <= until <= time.time())

    def deadline(self):
        # Socket events already hold the turn lock. Only the polling loop renews.
        self.check()
        require(time.time() + MARGIN < self.valid_until)
        return self.valid_until

    def __call__(self):
        self.check()
        now = time.time()
        if now + MARGIN < self.valid_until:
            return
        # The outer poll runs before the edit lock. Never probe concurrently
        # with a turn or refresh a nearly expired lease from inside a turn.
        require(time.monotonic() >= self.retry_at and self.bridge.LOCK.acquire(blocking=False))
        try:
            # One lost connection must not idle the worker for an hour. Repeated failures still slow down.
            self.retry_at = time.monotonic() + self.wait
            self.wait = min(self.wait * 2, LAST_WAIT)
            probe()
            self.check()
            self.valid_until = time.time() + DAY
            self.wait = FIRST_WAIT
            print("owner-lease renewed", self.ref, int(self.valid_until), flush=True)
        finally:
            self.bridge.LOCK.release()
