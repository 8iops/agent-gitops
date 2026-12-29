"""Account-bound LiteLLM relay and private App Server entry points."""
import datetime as dt
import hashlib
import json
import os
from product.github_apps import owner_identity as worker_identity
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

from http.server import ThreadingHTTPServer
import sys

import bridge
import model_relay


class NativeRelay(model_relay.Relay):
    def __init__(self):
        self.model = bridge.selected_model()
        if self.model not in {"centurion-auto", "deepseek-v4-flash", "kimi-k2-5"}:
            raise ValueError("not a native route")
        self.transport = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), model_relay.NoRedirect())
        self.exhausted = threading.Event()
        self.lock = threading.Lock()
        self.retry_at = 0
        self.backoff = 1

    def request(self, body):
        if os.getenv("CENTURION_MODEL_SOURCE") != "litellm":
            return super().request(body)
        for attempt in range(2):
            try:
                return super().request(body)
            except urllib.error.HTTPError as exc:
                if exc.code != 429 or attempt:
                    raise
                time.sleep(max(1, min(60, self.retry_at - time.monotonic())))

    def admission(self):
        # Resolve one atomic Kubernetes Secret generation per request or SSE event.
        generation = (Path("/grant") / "..data").resolve(strict=True)
        if generation.parent != Path("/grant"):
            raise ValueError("unexpected projection")
        return check_binding(generation, self.model)


def check_binding(generation, model):
    def read(name):
        with (generation / name).open("rb") as stream:
            data = stream.read(32769)
        if len(data) > 32768:
            raise ValueError("oversized projection")
        return data

    if os.getenv("CENTURION_MODEL_SOURCE") == "litellm":
        raw = read("model.json")
        record = json.loads(raw)
        key = record["apiKey"]
        if (set(record) != {"agentRef", "userId", "model", "apiKey", "expiresAt"}
                or record["agentRef"] != os.environ["AGENT_TOWN_AGENT_REF"]
                or record["userId"] != os.environ["RE8CH_AGENT_USER_ID"]
                or not model_relay.UUID.fullmatch(record["userId"])
                or record["model"] != model or model != "centurion-auto"
                or not isinstance(key, str) or not key.startswith("sk-")
                or len(key) < 16 or not key.isprintable() or not key.isascii() or " " in key):
            raise ValueError("wrong LiteLLM binding")
        if record["expiresAt"] is None:
            return key, dt.datetime.max.replace(tzinfo=dt.timezone.utc), hashlib.sha256(raw).hexdigest()
        expiry = dt.datetime.fromisoformat(record["expiresAt"].replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry <= dt.datetime.now(dt.timezone.utc):
            raise ValueError("expired LiteLLM key")
        return key, expiry, hashlib.sha256(raw).hexdigest()

    session = read("session.json")
    meta = json.loads(session)
    models = meta["managedScope"]["models"]
    if (meta.get("agentRef") != os.environ["AGENT_TOWN_AGENT_REF"]
            or not isinstance(models, list) or model not in models):
        raise ValueError("wrong subject or model")
    uid = os.environ["RE8CH_AGENT_RUNTIME_UID"]
    user = os.environ["RE8CH_AGENT_USER_ID"]
    if not all(model_relay.UUID.fullmatch(v) for v in (uid, user)):
        raise ValueError("invalid subject")
    grant = model_relay.validate_binding(read("model.json"), session, uid, user)
    if grant[2] != os.environ["RE8CH_AUTHORIZATION_ID"]:
        raise ValueError("stale authorization")
    return grant


def app_model_auth():
    """Owner ChatGPT sign-in (CODEX_HOME/auth.json, no relay or key) or the local relay."""
    if os.getenv("CENTURION_MODEL_SOURCE") == "chatgpt-account":
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ["AGENT_TOWN_MODEL_AUTH"] = "chatgpt-account"
    else:
        os.environ["OPENAI_API_KEY"] = "local-relay-only"


class AcceptanceHandler(bridge.Handler):
    def do_POST(self):
        self.send_error(403, "credential-free acceptance only")


def serve_owner():
    import socketserver
    import stat
    if (os.getenv("CENTURION_MODEL_SOURCE") != "chatgpt-account"
            or os.getenv("AGENT_TOWN_AGENT_REF") not in worker_identity.REFS
            or os.getenv("CENTURION_NATIVE") != "1" or bridge.use_agy()
            or os.getenv("CENTURION_TOOL_ORGANIZATION")
            or os.getenv("AGENT_TOWN_RE8CH_MCP_URL")
            or os.getenv("AGENT_TOWN_MODEL") in (None, "centurion-auto")):
        raise ValueError("invalid owner worker configuration")
    if os.getenv("CENTURION_OWNER_EDITS") == "1":
        import owner_lease
        edit_window = owner_lease.Lease(bridge)
        bridge.owner_deadline = edit_window.deadline
    else:
        bridge.inference_deadline()
        edit_window = lambda: bridge.inference_window(Path("/owner"))
    app_model_auth()
    bridge.chatgpt_account_ready()
    path = Path("/run/owner-work/dispatch.sock")
    if path.exists():
        if not stat.S_ISSOCK(path.lstat().st_mode):
            raise ValueError("unexpected socket path")
        path.unlink()
    os.umask(0o077)
    import peer_reply
    with socketserver.UnixStreamServer(str(path), peer_reply.handler(bridge, edit_window)) as server:
        path.chmod(0o660)
        if os.getenv("CENTURION_OWNER_EDITS") == "1":
            import owner_worker
            threading.Thread(target=owner_worker.run, args=(bridge.LOCK, edit_window),
                             daemon=True, name="owner-edits").start()
        server.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["owner-work"]:
        serve_owner()
        raise SystemExit(0)
    if sys.argv[1:] == ["check"]:
        NativeRelay().admission()
        raise SystemExit(0)
    if sys.argv[1:] == ["relay"]:
        relay = NativeRelay()
        relay.admission()
        server = ThreadingHTTPServer(("127.0.0.1", 8767), model_relay.handler(relay))
    elif sys.argv[1:] in (["app"], ["acceptance"]):
        acceptance = sys.argv[1] == "acceptance"
        if not acceptance:
            bridge.inference_deadline()
        agy = bridge.use_agy()
        if agy:
            import subprocess
            version = subprocess.check_output([bridge.AGY, "--version"], env=bridge.agy_environment(), timeout=5)
            if version.strip() != b"1.6.4":
                raise ValueError("unexpected Agy version")
        else:
            app_model_auth()
        Path(os.environ["CODEX_HOME"]).mkdir(mode=0o700, exist_ok=True)
        if not agy:
            bridge.SERVER = bridge.AppServer()
        server = ThreadingHTTPServer(("127.0.0.1", 8765), AcceptanceHandler if acceptance else bridge.Handler)
        if not agy:
            server.service_actions = bridge.recover_idle_server
    else:
        raise SystemExit("expected app or relay")
    server.serve_forever()
