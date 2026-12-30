"""One Stalwart submission through 8i MCP, never proof of inbox delivery.

The caller reserves request_key durably and supplies a trusted route, never
Issue fields. client binds verified user claims, returns structuredContent
and must disable transport retries. Reconcile unknown outcomes before reuse.
"""
from datetime import datetime, timezone
import re


def _fresh(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) > datetime.now(timezone.utc)


def _text(value):
    return isinstance(value, str) and value.strip() and value.isprintable()


def _response(result):
    if result["status"] != 200 or not re.fullmatch(r"op_[a-f0-9]{32}", result["operationId"]):
        raise ValueError("unconfirmed operation")
    return result["response"]


def send(client, target, body, request_key):
    state = "hold"
    try:
        claims = client.identity
        if claims.get("service") or any(
            not _text(target[k]) or claims[k] != target[k]
            for k in ("actor", "organization", "audience")
        ):
            return {"state": state}
        ref = target["connection_ref"]
        if not _text(ref) or not re.fullmatch("[a-f0-9]{64}", request_key):
            return {"state": state}
        if any(not re.fullmatch(r"[A-Za-z0-9_+.-]+@[A-Za-z0-9.-]+", target[k])
               or len(target[k]) > 254 for k in ("sender", "recipient")):
            return {"state": state}
        subject = target["subject"]
        if not _text(subject) or len(subject.encode()) > 998:
            return {"state": state}
        if not isinstance(body, str) or not body.strip() or len(body.encode()) > 256 << 10:
            return {"state": state}
        connections = client.call("stalwart_connections", {})["connections"]
        connection, = (c for c in connections if c["connectionRef"] == ref)
        scopes = connection["scopes"]
        if (not isinstance(scopes, list) or "mail.send" not in scopes
                or "admin.manage" in scopes or not _fresh(connection["expiresAt"])):
            return {"state": state}

        mail = {"from": target["sender"], "to": [{"email": target["recipient"]}],
                "subject": subject, "text": body}
        plan = _response(client.call("stalwart_mail_send_plan", {"connectionRef": ref, "mail": mail}))
        if (plan["operation"] != "mail.send" or plan["connectionRef"] != ref
                or plan["tenant"] != target["organization"] or plan["subject"] != target["actor"]
                or plan["arguments"]["mail"] != mail or not _fresh(plan["expiresAt"])
                or not re.fullmatch("[a-f0-9]{64}", plan["planHash"])):
            return {"state": state}

        state = "unknown"
        result = client.call("stalwart_mail_send_apply", {
            "connectionRef": ref, "planHash": plan["planHash"], "idempotencyKey": request_key,
        })
        receipt = _response(result)
        if (receipt["status"] == "submitted" and _text(receipt["emailId"])
                and _text(receipt["submissionId"]) and receipt["deliveryVerified"] is False):
            return {"state": "submitted", "receipt": result["operationId"]}
    except Exception:
        # MCP exceptions may contain private message text or credentials.
        pass
    return {"state": state}
