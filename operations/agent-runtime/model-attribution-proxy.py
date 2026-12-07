"""Loopback-only transport: add task attribution without recording model bodies."""
import hmac
import itertools
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ["COPILOT_PROVIDER_API_KEY"]
ATTRIBUTION = {key: os.environ.get(env, "")[:512] for key, env in {
    "agent_id": "FEDERATION_AGENT_REF", "agent_ref": "FEDERATION_AGENT_REF",
    "task_ref": "FEDERATION_TASK_REF", "run_ref": "FEDERATION_RUN_REF",
    "source_repository": "AGENT_SOURCE_REPOSITORY"}.items()}
ORDINAL = itertools.count(1)
LOCK = threading.Lock()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/healthz":
            self.send_response(200); self.end_headers(); self.wfile.write(b"ready")
            return
        self.forward()

    def do_POST(self):
        self.forward()

    def forward(self):
        if self.path not in {"/v1/responses", "/v1/chat/completions", "/v1/models"}:
            self.send_error(404); return
        if not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + KEY):
            self.send_error(401); return
        raw = None
        model = ""
        if self.command == "POST":
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4 * 1024 * 1024:
                self.send_error(413); return
            body = json.loads(self.rfile.read(size))
            model = body.get("model", "")
            if model not in {"ruiqi/gpt-6.1-sol", "ruiqi/gpt-5.6-sol"}:
                self.send_error(400, "unreviewed task model"); return
            previous = body.get("metadata") or {}
            body["metadata"] = {str(k)[:64]: v[:512] for k, v in list(previous.items())[:11] if isinstance(v, str)}
            body["metadata"].update(ATTRIBUTION)
            raw = json.dumps(body).encode()
        ordinal, started = next(ORDINAL), time.monotonic()
        status, error = 502, None
        request = urllib.request.Request("https://litellm.service.re8ch.com" + self.path,
            method=self.command, data=raw, headers={"Authorization": "Bearer " + KEY,
            "Content-Type": "application/json", "Accept": self.headers.get("Accept", "application/json")})
        context = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE"))
        opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))
        try:
            try:
                response = opener.open(request, timeout=1200)
            except urllib.error.HTTPError as exc:
                response = exc
            status = response.status
            self.send_response(status)
            for key, value in response.headers.items():
                if key.lower() not in {"connection", "transfer-encoding", "content-length"}:
                    self.send_header(key, value)
            self.send_header("Connection", "close"); self.end_headers()
            with response:
                while True:
                    chunk = response.read1(16384)
                    if not chunk:
                        break
                    self.wfile.write(chunk); self.wfile.flush()
        except Exception as exc:
            error = type(exc).__name__
            if status == 502:
                self.send_response(502); self.end_headers()
                self.wfile.write(b'{"error":{"message":"model relay unavailable"}}')
        finally:
            record = {"ordinal": ordinal, "model": model, "status": status,
                "elapsedMs": int((time.monotonic() - started) * 1000), "errorType": error, **ATTRIBUTION}
            with LOCK:
                fd = os.open("agent-model-transport.jsonl", os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "a") as output:
                    output.write(json.dumps(record) + "\n")


ThreadingHTTPServer(("127.0.0.1", 18080), Handler).serve_forever()
