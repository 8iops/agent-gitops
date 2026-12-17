import hmac
import json
import sqlite3
import unittest
from dataclasses import replace
from tempfile import TemporaryDirectory

from product.github_apps.guest_delivery import Inbox, Subscription
from product.github_apps.collaboration import addressed

URL = "https://github.com/8iops/agent-gitops/issues/999"
STAMP = "2026-12-16T08:52:56Z"
ROUTES = {n + "-of-8i": Subscription("demo", "town-test-" + n, URL, "a"*40, "connection-" + n)
          for n in ("courier", "host", "scout")}


class GuestTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name + "/test.db"
        self.inbox = self.open()
        self.sub = ROUTES["host-of-8i"]
        self.event = dict(action="created", sender=dict(id=1), installation=dict(id=7),
                          repository=dict(full_name="8iops/agent-gitops", id=12),
                          issue=dict(number=999, html_url=URL, state="open"),
                          comment=dict(id=17, html_url=URL+"#issuecomment-17", created_at=STAMP,
                                       author_association="MEMBER", user=dict(id=1, type="User"),
                                       body="@courier-of-8i[bot] @host-of-8i[bot] @scout-of-8i[bot] @host-of-8i HC351"))

    def open(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        return Inbox(db)

    def send(self, routes=ROUTES, secret=b"test"):
        raw = json.dumps(self.event).encode()
        sig = "sha256=" + hmac.digest(b"test", raw, "sha256").hex()
        return self.inbox.github(raw, sig, secret, 7, 12, routes)

    def test_independent_replay_and_ack(self):
        self.assertIsNone(addressed(self.event["comment"]))
        self.assertEqual(self.send(), 3)
        self.inbox = self.open()
        self.assertEqual(self.send(), 0)
        rows = [next(self.inbox.pending(s)) for s in ROUTES.values()]
        for key in ("eventId", "channelRef", "taskRef"):
            self.assertEqual(len({r[key] for r in rows}), 3)
        self.assertFalse(self.inbox.accepted(self.sub, rows[0]["taskRef"]))
        self.assertTrue(self.inbox.accepted(self.sub, rows[1]["taskRef"]))
        self.assertEqual(list(self.inbox.pending(self.sub)), [])
        self.assertEqual(len(list(self.inbox.pending(ROUTES["scout-of-8i"]))), 1)
        self.assertEqual(self.send(), 0)

    def test_denial(self):
        with self.assertRaises(ValueError):
            self.send(secret=b"wrong")
        with self.assertRaises(ValueError):
            self.send(dict(ROUTES, **{"host-of-8i": replace(self.sub, tenant="other")}))
        for field, value in (("author_association", "NONE"), ("user", dict(id=1, type="Bot")),
                             ("html_url", URL+"#issuecomment-99")):
            old = self.event["comment"][field]
            self.event["comment"][field] = value
            with self.assertRaises(ValueError):
                self.send()
            self.event["comment"][field] = old
        self.event["installation"]["id"] = 8
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(list(self.inbox.pending(self.sub)))

    def test_mail(self):
        ids = ["second", "first"]

        def query(position, **kw):
            return dict(position=position, items=[dict(id=ids[position], receivedAt=STAMP)],
                        nextPosition=position+1, mayHaveMore=position+1 < len(ids))

        def scan():
            return self.inbox.mail(self.sub, self.sub.binding, "inbox", query)

        with self.assertRaises(ValueError):
            self.inbox.mail(self.sub, "wrong", "inbox", query)
        self.assertEqual(scan(), 2)
        self.inbox = self.open()
        self.assertEqual(scan(), 0)
        ids.insert(0, "third")
        self.assertEqual(scan(), 1)
        self.assertEqual(len(list(self.inbox.pending(self.sub))), 3)
        self.assertFalse(list(self.inbox.pending(replace(self.sub, binding="replacement"))))
        self.assertFalse(list(self.inbox.pending(ROUTES["scout-of-8i"])))

    def test_managed_pump_envelope(self):
        import os
        import importlib.util
        from pathlib import Path
        from unittest.mock import patch

        path = Path(__file__).resolve().parents[2] / "runtime/agent-town/event_pump.py"
        spec = importlib.util.spec_from_file_location("event_pump", path)
        pump = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pump)
        self.send()
        with patch.dict(os.environ, AGENT_TOWN_EXECUTOR_TRANSPORT="managed-cube"):
            for sub in ROUTES.values():
                pump.AGENT = pump.CHANNEL = sub.agent
                self.inbox.mail(sub, sub.binding, "inbox", lambda **kw: dict(
                    position=0, items=[dict(id="example-id", receivedAt=STAMP)], mayHaveMore=False))
                tasks = list(self.inbox.pending(sub))
                self.assertEqual(len(tasks), 2)
                for task in tasks:
                    self.assertTrue(pump.guest_source(task))
                    envelope = pump.source_envelope(task)
                    self.assertEqual(envelope["event_id"], task["eventId"])
                    self.assertEqual(envelope["task_ref"], task["taskRef"])
                    self.assertEqual(envelope["source_url"], task["sourceUrl"])
                    self.assertEqual(envelope["source_revision"], sub.revision)
                    if task["sourceKind"] == "mail":
                        self.assertIn(task["messageCommitment"], envelope["task_context"])
                        self.assertNotIn("example-id", envelope["task_context"])
