"""Direct 8i inbox handoff. The caller supplies an authenticated RE8CH transport."""
from datetime import datetime, timezone
import re
from urllib.parse import urlencode


def _call(client, method, path, payload=None):
    envelope = client(method, "/v1/inbox/" + path, payload)
    if not isinstance(envelope, dict) or not envelope.get("operationId"):
        raise ValueError("invalid inbox envelope")
    error = envelope.get("error")
    if error:
        if isinstance(error, dict) and error.get("code") == "route_denied":
            raise PermissionError("route denied")
        raise RuntimeError("inbox operation failed")
    result = envelope.get("result")
    if not isinstance(result, dict):
        raise ValueError("invalid inbox result")
    return result


def _timestamp(value):
    if isinstance(value, str):
        stamp = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
        if stamp.tzinfo:
            return stamp
    raise ValueError("invalid inbox timestamp")


def _authorize(client, target, route):
    path = "routes"
    seen = set()
    for _ in range(20):
        rows = _call(client, "GET", path).get("routes")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("invalid route page")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("routeRef"), str):
                raise ValueError("invalid route")
            if row["routeRef"] == route and row.get("agentRef") == target and row.get("kind") == "agent":
                if _timestamp(row.get("expiresAt")) > datetime.now(timezone.utc):
                    return
                raise PermissionError("expired route")
        if len(rows) < 100:
            break
        cursor = rows[-1]["routeRef"]
        if cursor in seen or not 1 <= len(cursor) <= 128:
            raise ValueError("invalid route cursor")
        seen.add(cursor)
        path = "routes?" + urlencode({"after": cursor})
    raise PermissionError("no active direct grant")


def send(client, target, body, request_key):
    """client(method, path, JSON or None) must pin origin and verify RE8CH identity.
    Retry ambiguous failures with the same key and payload. A null ackedAt means
    durable acceptance only. Never treat an inbox acknowledgement as task success.
    """
    if not callable(client):
        raise TypeError("trusted inbox client required")
    if not isinstance(target, str) or not re.fullmatch(r"centurion-[a-z0-9-]{1,100}", target):
        raise ValueError("invalid agent")
    for value, limit in ((body, 8192), (request_key, 128)):
        if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > limit:
            raise ValueError("invalid message")
    route = "direct:" + target
    _authorize(client, target, route)
    sent = _call(client, "POST", "send", dict(routeRef=route, body=body, requestKey=request_key))
    ref = sent.get("messageRef")
    if not isinstance(ref, str) or not re.fullmatch(r"msg_[0-9a-f]{32}", ref):
        raise ValueError("invalid message reference")
    receipt = _call(client, "POST", "receipt", dict(messageRef=ref))
    if receipt.get("messageRef") != ref or "ackedAt" not in receipt:
        raise ValueError("invalid receipt")
    ack = receipt["ackedAt"]
    if ack is not None:
        _timestamp(ack)
    return dict(messageRef=ref, ackedAt=ack)
