import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
try:
    import coord_a2a_client as c
finally:
    sys.path.pop(0)


class ClientTest(unittest.TestCase):
    def setUp(self):
        def mock(obj, attr):
            p = patch.object(obj, attr)
            self.addCleanup(p.stop)
            return p.start()
        self.session = mock(c.proxy, "sealed_session")
        self.session.return_value = ("offline-bearer", None, None)
        self.check = mock(c.proxy, "require_re8ch")
        self.op = mock(urllib.request.OpenerDirector, "open")
        self.client = c.build_client()
        self.response = self.op.return_value.__enter__.return_value
        self.response.status = 200
        self.response.geturl.side_effect = lambda: self.op.call_args.args[0].full_url
        self.response.read.return_value = b'{"operationId":"op","result":{}}'

    def test_pinned_and_authenticated(self):
        transport, token = self.check.call_args.args
        self.assertEqual(token, "offline-bearer")
        handlers = [h for h in transport.handlers if isinstance(h, urllib.request.HTTPRedirectHandler)]
        self.assertEqual([type(h) for h in handlers], [c.proxy.NoRedirect])
        self.assertIsNone(handlers[0].redirect_request(None, None, 307, "", {}, "https://invalid.test"))
        for method, path, data in (
                ("GET", "/v1/inbox/routes?after=direct%3Aabc", None),
                ("POST", "/v1/inbox/send", dict(routeRef="direct:abc", body="test", requestKey="k")),
                ("POST", "/v1/inbox/receipt", dict(messageRef="m"))):
            self.assertEqual(self.client(method, path, data)["operationId"], "op")
            req = self.op.call_args.args[0]
            self.assertEqual(req.get_header("X-8i-channel"), "A2A" if path == "/v1/inbox/send" else None)
            self.assertEqual(req.full_url, "https://eighti.service.re8ch.com" + path)
            self.assertEqual(req.get_header("Authorization"), "Bearer offline-bearer")
            self.assertEqual(json.loads(req.data) if req.data else None, data)

    def test_fail_closed(self):
        for path in ("//evil.test", "/v1/inbox/routes?after=abc&other=1", "/v1/inbox/send"):
            with self.assertRaises(c.proxy.BoundaryError):
                self.client("GET", path, None)
        self.check.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            c.build_client()
        self.op.assert_not_called()

    def test_reject_bad_response(self):
        for raw in (b"offline-bearer", b"bad", b"[]"):
            self.response.read.return_value = raw
            with self.assertRaises(c.proxy.BoundaryError):
                self.client("GET", "/v1/inbox/routes", None)

    def test_denied_and_redirect(self):
        for code, error in ((403, PermissionError), (307, c.proxy.BoundaryError)):
            self.op.side_effect = urllib.error.HTTPError("https://invalid.test", code, "", {}, io.BytesIO())
            with self.assertRaises(error):
                self.client("GET", "/v1/inbox/routes", None)
        self.assertEqual(self.op.call_count, 2)
