"""Real producer HTTP tests; anonymous boundary only, never production effects."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from hypothesis import settings
import pytest
import schemathesis

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = json.loads((ROOT / "openapi.json").read_text())
SCHEMA = schemathesis.openapi.from_dict(DOCUMENT)


@pytest.fixture(scope="session")
def producer(tmp_path_factory):
    source = Path(os.environ["TENANT_API_SOURCE"]).resolve()
    lock = DOCUMENT["x-producer"]
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    assert revision == lock["revision"], "producer must be the pinned revision"
    assert not subprocess.check_output(["git", "-C", str(source), "status", "--porcelain"], text=True).strip(), "producer checkout must be clean"
    for name, digest in lock["sources"].items():
        assert hashlib.sha256((source / name).read_bytes()).hexdigest() == digest
    temporary = tmp_path_factory.mktemp("tenant-api-producer")
    binary = temporary / "producer"
    subprocess.run(["go", "build", "-o", str(binary), "."], cwd=source / "platform/apps/tenant-mcp", check=True, timeout=300)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    # Do not inherit credentials, kubeconfig, production DB URLs or service tokens.
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT") if key in os.environ}
    env.update({"LISTEN_HOST": "127.0.0.1", "LISTEN_PORT": str(port), "ADMIN_LISTEN_PORT": "0",
                "TENANT_MCP_HERMETIC_SQLITE": "1", "DYNAMIC_SKILL_DB": str(temporary / "skills.db"),
                "TENANT_SERVICE_DB": str(temporary / "services.db"), "DEVICE_REGISTRY_PATH": str(temporary / "devices.db")})
    base = f"http://127.0.0.1:{port}"
    with (temporary / "producer.log").open("wb") as log:
        process = subprocess.Popen([str(binary)], cwd=temporary, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                assert process.poll() is None, (temporary / "producer.log").read_text()
                try:
                    with urlopen(base + "/livez", timeout=1) as response:
                        assert response.status == 200
                    break
                except (URLError, TimeoutError):
                    time.sleep(.1)
            else:
                raise AssertionError("local producer did not start")
            yield base
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@SCHEMA.parametrize()
@settings(max_examples=20, deadline=None)
def test_generated_requests_deny_anonymous_before_tool_effect(case, producer):
    response = case.call(base_url=producer, headers={"Accept": "application/json, text/event-stream"})
    case.validate_response(response)
    assert response.status_code == 401


@pytest.mark.parametrize("tool", DOCUMENT["x-mcp-tools"], ids=lambda t: t["name"])
def test_each_documented_tool_is_denied_without_identity(tool, producer):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool["name"], "arguments": {}}}
    request = Request(producer + "/mcp", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=5)
    assert error.value.code == 401
