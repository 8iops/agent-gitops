from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
try:
    from coord_mail import send
finally:
    sys.path.pop(0)


class MailTest(unittest.TestCase):
    def setUp(self):
        claims = dict(actor="zenith", organization="org", audience="8i")
        self.client = Mock(identity=claims)
        self.target = dict(**claims, connection_ref="own", sender="a@example.test",
                           recipient="b@example.test", subject="Report")
        self.connection = dict(connectionRef="own", scopes=["mail.send"], expiresAt="2099-01-01T00:00:00Z")
        self.mail = {"from": "a@example.test", "to": [{"email": "b@example.test"}],
                     "subject": "Report", "text": "private"}
        self.plan = dict(operation="mail.send", subject="zenith", tenant="org", connectionRef="own",
                         expiresAt=self.connection["expiresAt"], arguments={"mail": self.mail}, planHash="b"*64)
        self.apply = dict(operationId="op_"+"c"*32, status=200, response=dict(
            status="submitted", emailId="email", submissionId="sub", deliveryVerified=False))
        self.client.call.side_effect = [
            dict(connections=[self.connection]),
            dict(operationId="op_"+"a"*32, status=200, response=self.plan),
            self.apply,
        ]

    def submit(self):
        return send(self.client, self.target, "private", "d"*64)

    def test_submission_only(self):
        self.assertEqual(self.submit(), dict(state="submitted", receipt=self.apply["operationId"]))
        self.assertEqual(self.client.call.call_args_list[1].args,
                         ("stalwart_mail_send_plan", dict(connectionRef="own", mail=self.mail)))
        self.client.call.assert_called_with("stalwart_mail_send_apply", dict(
            connectionRef="own", planHash="b"*64, idempotencyKey="d"*64))

    def test_invalid_target_or_identity(self):
        for patch in [dict(actor="other"), dict(organization="other"), dict(audience="other"),
                      dict(recipient="b@example.test,c@example.test"), dict(subject="x\r\nBcc: x")]:
            self.assertEqual(send(self.client, dict(self.target, **patch), "private", "d"*64), dict(state="hold"))
        self.assertEqual(send(self.client, self.target, "private", "bad"), dict(state="hold"))
        self.client.call.assert_not_called()

    def test_read_only(self):
        self.connection["scopes"] = ["mail.read"]
        self.assertEqual(self.submit(), dict(state="hold"))
        self.client.call.assert_called_once_with("stalwart_connections", {})

    def test_expired(self):
        self.connection["expiresAt"] = "2000-01-01T00:00:00Z"
        self.assertEqual(self.submit(), dict(state="hold"))
        self.assertEqual(self.client.call.call_count, 1)

    def test_changed_recipient(self):
        self.mail["to"][0]["email"] = "other@example.test"
        self.assertEqual(self.submit(), dict(state="hold"))
        self.assertEqual(self.client.call.call_count, 2)

    def test_missing_confirmation(self):
        del self.apply["response"]["submissionId"]
        self.assertEqual(self.submit(), dict(state="unknown"))
        self.assertEqual(self.client.call.call_count, 3)

    def test_replay_conflict(self):
        self.apply["status"] = 409
        self.assertEqual(self.submit(), dict(state="unknown"))
        self.assertEqual(self.client.call.call_count, 3)

    def test_lost_response(self):
        self.client.call.side_effect = [*list(self.client.call.side_effect)[:2], TimeoutError("private")]
        self.assertEqual(self.submit(), dict(state="unknown"))
        self.assertEqual(self.client.call.call_count, 3)
