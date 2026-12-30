from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
try:
    from coord_a2a import send
finally:
    sys.path.pop(0)

TARGET = "centurion-zenith"
ROUTE = dict(routeRef="direct:" + TARGET, agentRef=TARGET, kind="agent", expiresAt="2099-01-01T00:00:00Z")
REF = "msg_" + "a"*32
ARGS = (TARGET, "handoff", "stable-key")


def ok(**result):
    return dict(operationId="op", result=result)


class DirectInbox(unittest.TestCase):
    def test_confirm_and_retry(self):
        pending = ok(messageRef=REF, ackedAt=None)
        ack = "2026-12-28T00:00:00Z"
        client = Mock(side_effect=[ok(routes=[ROUTE]), pending, pending,
                                   ok(routes=[ROUTE]), pending, ok(messageRef=REF, ackedAt=ack)])
        self.assertEqual(send(client, *ARGS), dict(messageRef=REF, ackedAt=None))
        self.assertEqual(send(client, *ARGS), dict(messageRef=REF, ackedAt=ack))
        self.assertEqual(client.call_args_list, [
            call("GET", "/v1/inbox/routes", None),
            call("POST", "/v1/inbox/send", dict(routeRef=ROUTE["routeRef"], body=ARGS[1], requestKey=ARGS[2])),
            call("POST", "/v1/inbox/receipt", dict(messageRef=REF))] * 2)

    def test_no_grant(self):
        for rows in ([], [dict(ROUTE, kind="thread")], [dict(ROUTE, agentRef="other")],
                     [dict(ROUTE, routeRef="other")], [dict(ROUTE, expiresAt="2000-01-01T00:00:00Z")]):
            client = Mock(return_value=ok(routes=rows))
            with self.assertRaises(PermissionError):
                send(client, *ARGS)
            self.assertEqual(client.call_count, 1)

    def test_pagination_and_revocation(self):
        page = ok(routes=[dict(routeRef=f"a:{i:02}") for i in range(100)])
        client = Mock(side_effect=[page, ok(routes=[ROUTE]), dict(operationId="op", error=dict(code="route_denied"))])
        with self.assertRaises(PermissionError):
            send(client, *ARGS)
        self.assertEqual(client.call_args_list[1], call("GET", "/v1/inbox/routes?after=a%3A99", None))
        self.assertEqual(client.call_count, 3)
        with self.assertRaises(ValueError):
            send(Mock(return_value=page), *ARGS)

    def test_receipt_rejected(self):
        for bad in (ok(messageRef="other", ackedAt=None), ok(messageRef=REF),
                    ok(messageRef=REF, ackedAt="invalid"), {}, dict(operationId="op", error={"code":"failure"})):
            with self.assertRaises((ValueError, RuntimeError)):
                send(Mock(side_effect=[ok(routes=[ROUTE]), ok(messageRef=REF), bad]), *ARGS)

    def test_no_implicit_client_or_injected_route(self):
        with self.assertRaises(TypeError):
            send(None, *ARGS)
        client = Mock()
        for args in (("centurion-../", "body", "key"), (TARGET, " ", "key"), (TARGET, "a"*8193, "key"),
                     (TARGET, "a", "k"*129), (TARGET, "a", "\x00")):
            with self.assertRaises(ValueError):
                send(client, *args)
        client.assert_not_called()
