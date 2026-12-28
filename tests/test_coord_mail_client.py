import base64
from email.message import Message
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
try:
    from coord_mail_client import MailClient, proxy
finally:
    sys.path.pop(0)


def reply(number=None, result=None, session=None):
    data = dict(jsonrpc="2.0", id=number, result=result)
    response = io.BytesIO(json.dumps(data).encode())
    response.status = 200 if number else 202
    response.headers = Message()
    response.headers["Content-Type"] = "application/json"
    if session:
        response.headers["Mcp-Session-Id"] = session
    return response


class ClientTests(unittest.TestCase):
    def setUp(self):
        claims = dict(iss=proxy.ISSUER, aud="authenticated", role="authenticated", sub="user", exp=4102444800)
        token = "mock." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode() + ".mock"
        self.transport = Mock()
        self.init = reply(1, dict(protocolVersion="2025-03-26", capabilities={"tools": {}}), "bound")
        self.transport.open.side_effect = [self.init, reply()]
        self.membership = Mock()
        for p in (patch.dict(os.environ, CENTURION_NATIVE="1", CENTURION_TOOL_SERVICE="product",
                             CENTURION_TOOL_ORGANIZATION="re8ch", RE8CH_AGENT_USER_ID="user"),
                  patch.object(proxy, "sealed_session", return_value=(token, "", "re8ch")),
                  patch.object(proxy, "require_re8ch", self.membership),
                  patch("urllib.request.build_opener", return_value=self.transport)):
            p.start()
            self.addCleanup(p.stop)

    def test_bound_session(self):
        client = MailClient()
        self.membership.assert_called_once()
        self.assertEqual(client.identity, dict(actor="user", organization="re8ch", audience="authenticated"))
        self.transport.open.side_effect = [reply(2, dict(structuredContent={"connections": []}))]
        self.assertEqual(client.call("stalwart_connections", {}), {"connections": []})
        request = self.transport.open.call_args.args[0]
        self.assertEqual(request.full_url, proxy.PRODUCT_UPSTREAM)
        self.assertEqual(request.get_header("Mcp-session-id"), "bound")
        self.assertEqual(json.loads(request.data)["params"]["name"], "stalwart_connections")

    def test_identity_mismatch(self):
        os.environ["RE8CH_AGENT_USER_ID"] = "another"
        with self.assertRaises(proxy.BoundaryError):
            MailClient()
        self.transport.open.assert_not_called()

    def test_membership_denied(self):
        self.membership.side_effect = proxy.BoundaryError("denied")
        with self.assertRaises(proxy.BoundaryError):
            MailClient()
        self.transport.open.assert_not_called()

    def test_missing_session(self):
        del self.init.headers["Mcp-Session-Id"]
        with self.assertRaises(proxy.BoundaryError):
            MailClient()

    def test_switched_session(self):
        client = MailClient()
        self.transport.open.side_effect = [reply(2, dict(structuredContent={}), "other")]
        with self.assertRaises(proxy.BoundaryError):
            client.call("stalwart_connections", {})

    def test_wrong_rpc_id(self):
        client = MailClient()
        self.transport.open.side_effect = [reply(20, dict(structuredContent={}))]
        with self.assertRaises(proxy.BoundaryError):
            client.call("stalwart_connections", {})

    def test_reject_skip(self):
        client = MailClient()
        with self.assertRaises(proxy.BoundaryError):
            client.call("stalwart_mail_send_apply", {})
        self.assertEqual(self.transport.open.call_count, 2)

    def test_no_replay(self):
        client = MailClient()
        self.transport.open.side_effect = [
            reply(2, dict(structuredContent={})), reply(3, dict(structuredContent={})), TimeoutError()]
        client.call("stalwart_connections", {})
        client.call("stalwart_mail_send_plan", {})
        with self.assertRaises(TimeoutError):
            client.call("stalwart_mail_send_apply", {})
        with self.assertRaises(proxy.BoundaryError):
            client.call("stalwart_mail_send_apply", {})
        self.assertEqual(self.transport.open.call_count, 5)
