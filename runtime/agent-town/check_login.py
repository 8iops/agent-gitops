"""Check one environment's own login and read-only tool discovery. No credential outputs."""
import json
import os
import urllib.request

import mcp_proxy as proxy


def main():
    if os.environ.get("CENTURION_DEVICE_KEY_ID"):
        raise SystemExit("Enrolled device required. Run the device check inside its assigned workload.")
    os.environ.pop("CENTURION_DEVICE_KEY_ID", None)
    token = proxy.password_login(os.environ["AGENT_TOWN_AGENT_REF"], os.environ["RE8CH_AGENT_USER_ID"])
    print("UserHub subject verified", flush=True)
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), proxy.NoRedirect())
    headers = {"Authorization": "Bearer " + token, "X-RE8CH-Tenant": "re8ch",
               "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    for number, method, params in [
        (1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                           "clientInfo": {"name": "centurion", "version": "1"}}),
        (None, "notifications/initialized", {}),
        (2, "tools/list", {}),
    ]:
        body = dict(jsonrpc="2.0", method=method, params=params)
        if number:
            body["id"] = number
        request = urllib.request.Request(proxy.NATIVE_UPSTREAM, data=json.dumps(body).encode(), headers=headers)
        with transport.open(request, timeout=25) as response:
            if response.headers.get("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
            if not number:
                continue
            if response.headers.get_content_type() == "text/event-stream":
                raw = next(line[5:] for line in response if line.startswith(b"data:"))
            else:
                raw = response.read(proxy.MAX_RESPONSE)
            message = json.loads(raw)
            if message.get("id") != number or "result" not in message:
                raise SystemExit("MCP method rejected: " + method)
            if method == "tools/list":
                tools = message["result"]["tools"]
                if not isinstance(tools, list) or not tools:
                    raise SystemExit("No tools published")
                print("Published tool count", len(tools))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Check failed: {type(error).__name__} {getattr(error, 'code', '')}") from None
