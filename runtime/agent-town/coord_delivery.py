"""Trusted host API. Grants and ledger path must never come from model input."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _send(channel, target, body, key):
    if channel == "github":
        import coord_github
        import owner_worker
        api = owner_worker.connect(coord_github.scope_for(target["repository"]))
        try:
            result = coord_github.send(api, target, body, key)
            return dict(state="posted", receipt=str(result["id"]))
        finally:
            api("DELETE", "/installation/token", None)
    if channel == "email":
        import coord_mail
        from coord_mail_client import MailClient
        return coord_mail.send(MailClient(), target, body, key)
    import coord_a2a
    from coord_a2a_client import build_client
    result = coord_a2a.send(build_client(), target, body, key)
    return dict(state="acknowledged" if result["ackedAt"] else "submitted",
                receipt=result["messageRef"])


def deliver(path, grants, route, event, body):
    """One approved emission per event and route. Replays return the stored receipt."""
    grant = grants[route]
    channel = grant["channel"]
    target = grant["target"]
    if (channel not in ("github", "email", "a2a")
            or not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,200}", event)
            or not isinstance(body, str) or not body.strip() or len(body) > 8192
            or "\x00" in body or grant["event"] != event
            or grant["sha256"] != hashlib.sha256(body.encode()).hexdigest()
            or type(grant["expires"]) is not int or grant["expires"] <= time.time()):
        raise PermissionError("missing current message grant")
    key = _hash(["re8ch", route, event])
    digest = _hash([channel, target, body])
    with closing(sqlite3.connect(path, timeout=10)) as db:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS delivery(
                id TEXT PRIMARY KEY, digest TEXT, channel TEXT, created INTEGER, result TEXT)""")
            inserted = db.execute("INSERT OR IGNORE INTO delivery VALUES(?,?,?,?,?)",
                                  (key, digest, channel, int(time.time()), '{"state":"unknown"}'))
            if not inserted.rowcount:
                old, result = db.execute("SELECT digest,result FROM delivery WHERE id=?", (key,)).fetchone()
                if old != digest:
                    raise ValueError("conflicting delivery")
                return json.loads(result)
        try:
            result = _send(channel, target, body, key)
        except Exception:
            return {"state": "unknown"}
        with db:
            db.execute("UPDATE delivery SET result=? WHERE id=?", (json.dumps(result), key))
        return result


def process(agent, path, routes):
    """Only deployment-owned, per-worker envelopes. No model-controlled destination."""
    outcomes = {}
    for route, grant in routes.items():
        try:
            if grant["agent"] != agent:
                continue
            outcomes[route] = deliver(path, routes, route, grant["event"], grant["body"])["state"]
        except Exception:
            outcomes[route] = "hold"
    return outcomes
