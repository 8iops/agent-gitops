"""Pinned 8i transport for a single coordinator handoff."""
import json
import re
import urllib.error
import urllib.request

import mcp_proxy as proxy


def build_client():
    """Build once per send so that subsequent handoffs see session rotation."""
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), proxy.NoRedirect())
    token, _, _ = proxy.sealed_session()
    proxy.require_re8ch(transport, token)

    def request(method, path, payload):
        if (method == "GET" and payload is None and isinstance(path, str)
                and re.fullmatch(r"/v1/inbox/routes(?:\?after=(?:[A-Za-z0-9._~+-]|%[0-9A-F]{2}){1,1536})?", path)):
            data = None
        elif method == "POST" and isinstance(payload, dict) and (
                (path == "/v1/inbox/send" and set(payload) == {"routeRef", "body", "requestKey"})
                or (path == "/v1/inbox/receipt" and set(payload) == {"messageRef"})):
            data = json.dumps(payload, allow_nan=False).encode()
            if len(data) > proxy.MAX_BODY or token.encode() in data:
                raise proxy.BoundaryError("invalid inbox request")
        else:
            raise proxy.BoundaryError("unsupported inbox operation")

        url = "https://eighti.service.re8ch.com" + path
        req = urllib.request.Request(url, method=method, data=data, headers={
            "Authorization": "Bearer " + token, "X-RE8CH-Tenant": "re8ch",
            "Content-Type": "application/json", "Accept": "application/json"})
        if path == "/v1/inbox/send":
            req.add_header("X-8i-Channel", "A2A")
        try:
            with transport.open(req, timeout=20) as response:
                if response.geturl() != url or response.status != 200:
                    raise proxy.BoundaryError("unexpected inbox response")
                raw = response.read(proxy.MAX_RESPONSE + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in (401, 403):
                raise PermissionError("inbox authorization denied") from None
            raise proxy.BoundaryError(f"inbox HTTP {exc.code}") from None
        if len(raw) > proxy.MAX_RESPONSE or token.encode() in raw:
            raise proxy.BoundaryError("invalid inbox response")
        try:
            envelope = json.loads(raw)
        except ValueError:
            raise proxy.BoundaryError("malformed inbox response") from None
        if not isinstance(envelope, dict):
            raise proxy.BoundaryError("invalid inbox envelope")
        return envelope

    return request
