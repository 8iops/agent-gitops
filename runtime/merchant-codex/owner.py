"""Dedicated re8ch owner process. The official Codex client handles OAuth and storage."""
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

CLI = "/opt/codex-cli-0.174.0/bin/codex"
HOME = Path("/var/lib/re8ch-merchant-owner/home")
PROFILE = HOME / ".codex"
AUTHORITY = "https://db-rw.re8ch.com/auth/v1/oauth/authorize"
SCOPES = ["openid", "profile"]
TIMEOUT = 300


def private_bus(directory):
    address = "unix:path=" + str(directory / "bus")
    if os.environ.get("DBUS_SESSION_BUS_ADDRESS") != address:
        raise ValueError("unexpected session bus")
    info = directory.lstat()
    endpoint = (directory / "bus").lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
            or not stat.S_ISSOCK(endpoint.st_mode) or endpoint.st_uid != os.geteuid()):
        raise ValueError("private session socket required")
    # Check only bus ownership, never enumerate secrets or trigger an unlock prompt.
    result = subprocess.run(["/usr/bin/busctl", "--address=" + address, "call",
                            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "NameHasOwner", "s", "org.freedesktop.secrets"],
                           env={}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=5)
    if result.returncode or result.stdout.strip() != b"b true":
        raise ValueError("Secret Service unavailable")
    return address


def environment():
    if os.geteuid() == 0:
        raise ValueError("private owner and Secret Service required")
    bus = private_bus(Path("/run/user") / str(os.geteuid()))
    for path in (HOME, PROFILE):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("private directories required")
    config = PROFILE / "config.toml"
    if (config.is_symlink() or not config.is_file() or config.stat().st_mode & 0o222
            or config.read_bytes() != Path(__file__).with_name("config.toml").read_bytes()):
        raise ValueError("reviewed configuration required")
    return {"HOME": str(HOME), "CODEX_HOME": str(PROFILE), "PATH": "/usr/bin:/bin",
            "RUST_LOG": "off", "DBUS_SESSION_BUS_ADDRESS": bus}


def authorization(result):
    url = result["authorizationUrl"]
    if (not isinstance(result.get("loginId"), str) or not result["loginId"]
            or not url.startswith(AUTHORITY + "?") or not url.isascii() or not url.isprintable()):
        raise ValueError("unexpected issuer")
    parsed = urlsplit(url)
    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    for key in ("client_id", "state", "code_challenge", "redirect_uri", "scope"):
        if len(query.get(key, [])) != 1 or not query[key][0]:
            raise ValueError("invalid request")
    callback = urlsplit(query["redirect_uri"][0])
    if (parsed.fragment or query.get("code_challenge_method") != ["S256"]
            or query.get("response_type") != ["code"] or set(query["scope"][0].split()) != set(SCOPES)
            or callback.scheme != "http" or callback.netloc != "127.0.0.1:17747"
            or callback.query or callback.fragment
            or not re.fullmatch(r"/callback(?:/[A-Za-z0-9_-]+)?", callback.path)):
        raise ValueError("unexpected callback")
    return url


def login(process, display):
    def send(method, params, request_id=None):
        msg = {"method": method, "params": params}
        if request_id is not None:
            msg["id"] = request_id
        process.stdin.write(json.dumps(msg) + "\n")
        process.stdin.flush()

    send("initialize", {"clientInfo": {"name": "re8ch-owner", "version": "1.0.0"}}, 1)
    phase = 1
    for line in process.stdout:
        message = json.loads(line)
        if "error" in message:
            return False
        if phase == 1 and message.get("id") == 1 and "result" in message:
            send("initialized", {})
            send("mcpServer/oauth/login", {"name": "merchant", "scopes": SCOPES,
                                          "clientRegistration": "dcr", "timeoutSecs": TIMEOUT}, 2)
            phase = 2
        elif phase == 2 and message.get("id") == 2:
            result = message["result"]
            display(authorization(result))
            login_id = result["loginId"]
            phase = 3
        elif phase == 3 and message.get("method") == "mcpServer/oauthLogin/completed":
            event = message["params"]
            return (event.get("name") == "merchant" and event.get("loginId") == login_id
                    and event.get("threadId") is None and event.get("success") is True and not event.get("error"))
    return False


def timeout(*_):
    raise TimeoutError


def main():
    if sys.argv[1:] not in (["serve"], ["login"]):
        return False
    os.umask(0o077)
    env = environment()
    os.chdir(HOME)
    command = [CLI, "app-server", "--listen", "stdio://"]
    if sys.argv[1] == "serve":
        os.execve(CLI, command, env)
    # Interactive owner only. No callback, code or token passes through this wrapper.
    with open("/dev/tty", "w", encoding="utf-8") as terminal:
        if not terminal.isatty():
            return False
        with subprocess.Popen(command, env=env, text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            signal.signal(signal.SIGALRM, timeout)
            signal.alarm(TIMEOUT + 30)
            try:
                return login(process, lambda url: print(url, file=terminal, flush=True))
            finally:
                signal.alarm(0)
                process.terminate()


if __name__ == "__main__":
    try:
        ok = main()
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, KeyError, AttributeError):
        ok = False
    if not ok:
        sys.exit("Merchant client unavailable or authorization incomplete.")
