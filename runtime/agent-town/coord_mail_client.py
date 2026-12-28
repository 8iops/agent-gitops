"""One coordinator mail workflow per authenticated 8i product MCP session."""
import json
import os
import re
from types import MappingProxyType
import urllib.request

import mcp_proxy as proxy


class MailClient:
    """Use only inside the agent's credential custodian. Never retry writes."""

    def __init__(self):
        if (os.getenv("CENTURION_NATIVE") != "1"
                or os.getenv("CENTURION_TOOL_SERVICE") != "product"
                or os.getenv("CENTURION_TOOL_ORGANIZATION") != "re8ch"):
            raise proxy.BoundaryError("native re8ch product binding required")
        self._actor = os.environ["RE8CH_AGENT_USER_ID"]
        self._access, _, scope = proxy.sealed_session()
        if scope != "re8ch":
            raise proxy.BoundaryError("invalid mail scope")
        proxy.validate_bearer(self._access, self._actor)
        self._transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), proxy.NoRedirect())
        proxy.require_re8ch(self._transport, self._access)
        self._session = None
        self._version = "2025-03-26"
        self._id = 0
        result = self._post("initialize", {
            "protocolVersion": self._version, "capabilities": {},
            "clientInfo": {"name": "8i-coordinator-mail", "version": "1"},
        })
        if result.get("protocolVersion") != self._version or "tools" not in result["capabilities"]:
            raise proxy.BoundaryError("mail protocol unavailable")
        self._post("notifications/initialized", {})
        self.identity = MappingProxyType(dict(actor=self._actor, organization="re8ch",
                                              audience="authenticated"))
        self._steps = iter(("stalwart_connections", "stalwart_mail_send_plan", "stalwart_mail_send_apply"))

    def _post(self, method, params):
        headers = {"Authorization": "Bearer " + self._access, "X-RE8CH-Tenant": "re8ch",
                   "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self._session:
            headers.update({"Mcp-Session-Id": self._session, "Mcp-Protocol-Version": self._version})
        data = dict(jsonrpc="2.0", method=method, params=params)
        if method != "notifications/initialized":
            self._id += 1
            data["id"] = self._id
        request = urllib.request.Request(proxy.PRODUCT_UPSTREAM, data=json.dumps(data).encode(), headers=headers)
        with self._transport.open(request, timeout=25) as response:
            session = response.headers.get("Mcp-Session-Id")
            if method == "initialize":
                if not session or not re.fullmatch(r"[!-~]{1,1024}", session) or self._access in session:
                    raise proxy.BoundaryError("invalid mail session")
                self._session = session
            elif session is not None and session != self._session:
                raise proxy.BoundaryError("mail session changed")
            if "id" not in data:
                if response.status != 202:
                    raise proxy.BoundaryError("mail handshake failed")
                return
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise proxy.BoundaryError("unexpected mail response")
            raw = response.read(proxy.MAX_RESPONSE + 1)
        if len(raw) > proxy.MAX_RESPONSE or self._access.encode() in raw:
            raise proxy.BoundaryError("invalid mail response")
        message = json.loads(raw)
        if (message.get("jsonrpc") != "2.0" or message.get("id") != self._id
                or "error" in message or not isinstance(message.get("result"), dict)):
            raise proxy.BoundaryError("mail RPC failed")
        return message["result"]

    def call(self, name, args):
        steps, self._steps = self._steps, iter(())
        if next(steps, "") != name or not name:
            raise proxy.BoundaryError("unexpected mail operation")
        proxy.validate_bearer(self._access, self._actor)
        result = self._post("tools/call", {"name": name, "arguments": args})
        if result.get("isError") or not isinstance(result.get("structuredContent"), dict):
            raise proxy.BoundaryError("mail tool unconfirmed")
        self._steps = steps
        return result["structuredContent"]
