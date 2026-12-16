"""Trusted ingress adapters. The caller supplies current verified subscription grants.

Keep the SQLite outbox on the ingress owner's persistent volume. Forward pending
rows to the matching independent queue using taskRef as its idempotency key.
Only acknowledge durable acceptance, never a transport attempt or guest read.
"""
from dataclasses import dataclass
from datetime import datetime
import hashlib
import hmac
import json
import re
import sqlite3

from .collaboration import target
from .installer import require
from .inspect_consumer import CATALOG


@dataclass(frozen=True)
class Subscription:
    tenant: str
    agent: str
    issue_url: str
    revision: str
    binding: str

    def __post_init__(self):
        require(self.binding)
        require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", self.tenant))
        require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", self.agent))
        require(re.fullmatch("[0-9a-f]{40}", self.revision))
        require(re.fullmatch(r"https://github.com/[\w.-]+/[\w.-]+/issues/[1-9][0-9]*", self.issue_url))


def digest(*fields):
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


class Inbox:
    def __init__(self, db: sqlite3.Connection):
        require(not db.in_transaction and db.isolation_level is not None)
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS guest_delivery (
            task TEXT PRIMARY KEY, tenant TEXT NOT NULL, channel TEXT NOT NULL,
            binding TEXT NOT NULL, envelope TEXT NOT NULL, accepted INTEGER NOT NULL DEFAULT 0)""")
        db.execute("""CREATE TABLE IF NOT EXISTS guest_cursor (
            scope TEXT PRIMARY KEY, watermark TEXT NOT NULL)""")

    def _enqueue(self, sub, kind, source, identifier, stamp, url):
        require(datetime.fromisoformat(stamp.replace("Z", "+00:00")).tzinfo is not None)
        task = "guest-" + digest(sub.tenant, sub.agent, kind, source, identifier)
        event = hashlib.sha256("\x1f".join((sub.agent, task, stamp)).encode()).hexdigest()
        row = dict(taskRef=task, tenant=sub.tenant, agentRef=sub.agent, channelRef=sub.agent,
                   sourceKind=kind, sourceRepo=sub.issue_url.split("github.com/")[1].split("/issues/")[0],
                   sourceRevision=sub.revision, sourceUrl=url, sourceUpdatedAt=stamp,
                   eventId="codex-" + event[:40], labels=["executor:managed-cube"],
                   title="Read authorized " + kind + " notification", state="open",
                   summary="Use only the bound read-only tools. Do not reply or change read flags.")
        if kind == "mail":
            row["messageCommitment"] = identifier
            row["summary"] += " Mail commitment: " + identifier
        return self.db.execute(
            "INSERT INTO guest_delivery(task,tenant,channel,binding,envelope) VALUES(?,?,?,?,?) ON CONFLICT(task) DO NOTHING",
            (task, sub.tenant, sub.agent, sub.binding, json.dumps(row))).rowcount

    def github(self, raw, signature, secret, installation, repository_id, routes):
        """One installation-bound webhook secret. routes maps app slug to an active Subscription."""
        require(secret and len(raw) <= 2**20 and type(installation) is int and installation > 0)
        require(type(repository_id) is int and repository_id > 0)
        require(hmac.compare_digest(signature, "sha256=" + hmac.digest(secret, raw, "sha256").hex()))
        event = json.loads(raw)
        require(event["action"] == "created" and event["installation"]["id"] == installation)
        repo, issue, comment = event["repository"], event["issue"], event["comment"]
        require(repo["id"] == repository_id and issue["state"] == "open" and "pull_request" not in issue)
        owner, name = repo["full_name"].split("/")
        _, number = target(dict(org=owner, repo=name), issue["html_url"])
        require(number == issue["number"] and type(comment["id"]) is int and comment["id"] > 0)
        require(comment["html_url"] == issue["html_url"] + "#issuecomment-" + str(comment["id"]))
        require(comment["user"]["type"] == "User" and event["sender"]["id"] == comment["user"]["id"])
        require(comment["author_association"] in {"OWNER", "MEMBER", "COLLABORATOR"})
        require(len({sub.tenant for sub in routes.values()}) == 1)
        count = 0
        with self.db:
            for word in comment["body"].split():
                match = re.fullmatch(r"@([a-z0-9-]+)(?:\[bot\])?[,]?", word.lower())
                if not match:
                    break
                slug = match[1]
                if slug in routes:
                    require(CATALOG["apps"].get(slug, {}).get("benchmark"))
                    sub = routes[slug]
                    require(sub.issue_url == issue["html_url"])
                    count += self._enqueue(sub, "github-enterprise", repository_id, comment["id"],
                                           comment["created_at"], comment["html_url"])
        return count

    def mail(self, sub, connection, mailbox, query):
        """query is the owner's read-only, bound mail_query search adapter, newest first."""
        require(connection == sub.binding and mailbox)
        scope = digest(sub.tenant, sub.agent, connection, mailbox)
        old = self.db.execute("SELECT watermark FROM guest_cursor WHERE scope=?", (scope,)).fetchone()
        position, items = 0, []
        for _ in range(100):
            page = query(connectionRef=connection, mailboxId=mailbox, position=position, limit=50)
            require(page["position"] == position and len(page["items"]) <= 50)
            for item in page["items"]:
                require(isinstance(item["id"], str) and item["id"])
                marker = digest(scope, item["id"])
                if old and marker == old[0]:
                    break
                items.append((marker, item["receivedAt"]))
            else:
                if page["mayHaveMore"]:
                    require(page["items"] and page["nextPosition"] == position + len(page["items"]))
                    position = page["nextPosition"]
                    continue
            break
        else:
            raise ValueError("mail backlog exceeds bounded scan")
        if not items:
            return 0
        with self.db:
            count = sum(self._enqueue(sub, "mail", scope, marker, stamp, sub.issue_url)
                        for marker, stamp in reversed(items))
            if old:
                changed = self.db.execute("UPDATE guest_cursor SET watermark=? WHERE scope=? AND watermark=?",
                                          (items[0][0], scope, old[0])).rowcount
                require(changed == 1)
            else:
                self.db.execute("INSERT INTO guest_cursor VALUES(?,?)", (scope, items[0][0]))
        return count

    def pending(self, sub):
        for row, in self.db.execute(
                "SELECT envelope FROM guest_delivery WHERE tenant=? AND channel=? AND binding=? AND accepted=0 ORDER BY rowid",
                (sub.tenant, sub.agent, sub.binding)):
            task = json.loads(row)
            if task["sourceUrl"].split("#")[0] == sub.issue_url and task["sourceRevision"] == sub.revision:
                yield task

    def accepted(self, sub, task):
        with self.db:
            return self.db.execute(
                "UPDATE guest_delivery SET accepted=1 WHERE tenant=? AND channel=? AND binding=? AND task=? AND accepted=0",
                (sub.tenant, sub.agent, sub.binding, task)).rowcount
