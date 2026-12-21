"""Check one environment's own login and read-only tool discovery. No credential outputs."""
import json
import os
import urllib.request

import mcp_proxy as proxy


def valid_inbox(envelope):
    return (isinstance(envelope, dict) and not envelope.get("error")
            and isinstance(envelope.get("operationId"), str) and bool(envelope["operationId"])
            and isinstance(envelope.get("result"), dict)
            and isinstance(envelope["result"].get("messages"), list))


def main():
    if os.environ.get("CENTURION_DEVICE_KEY_ID"):
        raise SystemExit("Enrolled device required. Run the device check inside its assigned workload.")
    os.environ.pop("CENTURION_DEVICE_KEY_ID", None)
    token = proxy.password_login(os.environ["AGENT_TOWN_AGENT_REF"], os.environ["RE8CH_AGENT_USER_ID"])
    print("UserHub subject verified", flush=True)
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), proxy.NoRedirect())
    headers = {"Authorization": "Bearer " + token, "X-RE8CH-Tenant": "re8ch",
               "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    eighti = os.environ.get("CENTURION_TOOL_SERVICE") == "eighti"
    endpoint = proxy.EIGHTI_UPSTREAM if eighti else proxy.NATIVE_UPSTREAM
    product = os.environ.get("CENTURION_TOOL_SERVICE") == "product"
    tool = "agent_directory_list" if product else "oas_list_catalog"
    if product:
        endpoint = proxy.PRODUCT_UPSTREAM
        permitted = os.environ["AGENT_TOWN_AGENT_REF"] in {
            "centurion-eclipse", "centurion-supernova", "centurion-pulsar", "centurion-redshift"}
        print("Checking active organization", flush=True)
        proxy.require_re8ch(transport, token, permitted and os.getenv("INITIALIZE_MISSING") == "true")
        print("Checking own inbox", flush=True)
        inbox = urllib.request.Request("https://eighti.service.re8ch.com/v1/inbox/list", data=b"{}",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with transport.open(inbox, timeout=20) as response:
            if not valid_inbox(json.loads(response.read(proxy.MAX_RESPONSE))):
                raise SystemExit("Invalid inbox result")
            print("Own inbox read succeeded")
    steps = [
        (1, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                           "clientInfo": {"name": "centurion", "version": "1"}}),
        (None, "notifications/initialized", {}),
        (2, "tools/list", {}),
    ]
    if eighti or product:
        steps.append((3, "tools/call", {"name": tool, "arguments": {}}))
    for number, method, params in steps:
        print("Checking", method, flush=True)
        body = dict(jsonrpc="2.0", method=method, params=params)
        if number:
            body["id"] = number
        request = urllib.request.Request(endpoint, data=json.dumps(body).encode(), headers=headers)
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
                if (eighti or product) and not any(t.get("name") == tool for t in tools):
                    raise SystemExit("Requested read unavailable")
            if method == "tools/call":
                if message["result"].get("isError") or not (
                        message["result"].get("content") or message["result"].get("structuredContent")):
                    raise SystemExit("Requested read denied")
                print("Authenticated read succeeded", tool)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Check failed: {type(error).__name__} {getattr(error, 'code', '')}") from None
