"""Serve a fake Identity and 8i on 127.0.0.1 and hand the app one task.

Exits 0 when the app paired, synced and left the task waiting for approval.
"""
import http.server, json, sys, threading, time

state = {"challenges": 0, "held": False, "given": False}
TASK = {"taskRef": "task_smoke", "agent": "claude", "body": "看看 README 里的命令是不是过时了，把过时的改掉。", "state": "received",
        "createdAt": "2030-01-01T00:00:00Z"}


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        path, status, out = self.path, 200, {}
        if path == "/id/pair":
            out = {"nodeId": "n1", "userCode": "BCDF-GHJK", "verificationUri": "https://example.com/", "expiresAt": "x", "interval": 1}
        elif path == "/id/challenge":
            state["challenges"] += 1
            # Stay pending long enough for a picture of the pairing code.
            out = {"state": "approved", "challenge": "userhub:node:v1:n1:x"} if state["challenges"] > 15 else {"state": "pending"}
        elif path == "/id/token":
            out = {"accessToken": "8in_t", "expiresAt": "x"}
        elif path == "/run/sync":
            state["held"] = state["held"] or "task_smoke" in body["active"]
            give = not state["given"] and bool(body["agents"])
            state["given"] = state["given"] or give
            time.sleep(0 if give else 0.5)
            out = {"result": {"tasks": [TASK] if give else [], "cancel": []}}
        elif path == "/run/report":
            print("the app ran a task that nobody approved", flush=True)
            state["held"] = None
            out = {"result": {}}
        raw = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 18181), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
for _ in range(90):
    time.sleep(1)
    if state["held"]:
        time.sleep(5)
        sys.exit(0 if state["held"] else 1)
sys.exit("the app did not take the task: %s" % state)
