"""Read-only replies on the private owner socket. No work orders or tool calls."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

import owner_edits as edits

# Match the reviewed RE8CH direct inbox subjects, never names supplied in a message.
PEERS = {
    "centurion-aurora": "a5881e3d-c8ca-4662-9d0f-bd41b3e79dcd",
    "centurion-eclipse": "789281c2-4061-4e77-b9fd-39d7cec19a86",
    "centurion-magnetar": "01c1f48a-4dbb-41c3-b40f-91eaf95601d3",
    "centurion-nebula": "684ba73e-9b76-4304-a596-b1b79369503c",
    "centurion-pulsar": "c0205824-f743-4fb2-829e-fc5787c37332",
    "centurion-quasar": "45904ee8-df18-48f2-b5aa-0366a8631a47",
    "centurion-redshift": "c5eb8c4e-b5df-4fdb-85d8-ef0efabe1f82",
    "centurion-solaris": "8336188a-26d4-4f98-98e8-04a4afda6bd3",
    "centurion-supernova": "89231e9b-a323-4034-80a3-c04e068269f7",
    "centurion-zenith": "719d72b1-ce78-467a-9cdf-76c852ebf379",
}
SCHEMA = dict(type="object", properties=dict(reply=dict(type="string")),
              required=["reply"], additionalProperties=False)


def verified(agent, message):
    """The inbox supplies sender and recipient. Never interpret identity claims in body."""
    return (agent in PEERS and isinstance(message, dict)
            and message.get("routeRef") == "direct:" + agent
            and message.get("threadRef") == ""
            and message.get("sender") in PEERS.values()
            and message["sender"] != PEERS[agent]
            and isinstance(message.get("messageRef"), str)
            and re.fullmatch(r"msg_[a-f0-9]{32}", message["messageRef"]) is not None)


def respond(agent, message, home, lease, lock):
    if not verified(agent, message) or message.get("replyTo", "") is not None:
        raise ValueError("not a direct peer")
    body = message["body"]
    edits._plain(body)
    edits._require(body.strip() and len(body.encode()) <= 8192)
    ref = message["messageRef"]
    event = "inbox-" + sha256((message["routeRef"] + "/" + ref).encode()).hexdigest()
    digest = sha256(body.encode()).hexdigest()
    with closing(sqlite3.connect(home / "peer-replies.sqlite")) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS replies(
            event TEXT PRIMARY KEY, digest TEXT, created INTEGER, result TEXT)""")
        row = db.execute("SELECT digest,result FROM replies WHERE event=?", (event,)).fetchone()
        if row:
            edits._require(row[0] == digest)
            if row[1] is None:
                raise edits.Unconfirmed("review pending peer turn")
            return json.loads(row[1])
        lease()
        if not lock.acquire(blocking=False):
            raise BlockingIOError()
        try:
            # Commit before inference. An interrupted call cannot silently spend another turn.
            with db:
                db.execute("INSERT INTO replies VALUES (?,?,unixepoch(),NULL)", (event, digest))
            prompt = json.dumps(dict(
                task=("Respond briefly in the sender's language to this peer message. "
                      "For a receipt request acknowledge only what you received. For project "
                      "updates summarize evidence, blockers and next owner. No external actions, "
                      "work orders, credentials, tools or private notes. No claims about unseen work."),
                data=dict(message=body)), ensure_ascii=False)
            raw, tokens = edits._invoke(prompt, schema=SCHEMA, documentation=False)
            value = edits._parse(raw.encode())
            edits._require(set(value) == {"reply"})
            reply = value["reply"]
            edits._plain(reply)
            edits._require(reply.strip() and len(reply.encode()) <= 8192)
            result = dict(event_id=event, publicReply=reply, tools=[], token_usage=tokens,
                          status="completed", model_auth="chatgpt-account")
            with db:
                db.execute("UPDATE replies SET result=? WHERE event=?", (json.dumps(result), event))
            return result
        finally:
            lock.release()


def handler(bridge, lease):
    """Expose the extra handler only on the owner socket, never on the TCP server."""
    class PeerHandler(bridge.Handler):
        def do_GET(self):
            if self.path != "/usage":
                return super().do_GET()
            read = getattr(lease, "usage", None)
            data = json.dumps(read() if read else None).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/peer-reply":
                return super().do_POST()
            try:
                size = int(self.headers["Content-Length"])
                edits._require(0 < size <= 64000)
                result = respond(os.environ["AGENT_TOWN_AGENT_REF"], json.loads(self.rfile.read(size)),
                                 Path("/owner"), lease, bridge.LOCK)
                data = json.dumps(result).encode()
            except BlockingIOError:
                self.send_error(409)
                return
            except Exception:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    return PeerHandler
