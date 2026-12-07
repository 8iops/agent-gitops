"""Isolated exact-source processes. This fixture is never production OAuth."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agent_contract_export", ROOT / "export.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)

@pytest.fixture(scope="session")
def processes(tmp_path_factory):
    work = tmp_path_factory.mktemp("agent-producer")
    source = Path(os.environ["AGENT_API_SOURCE"])
    module, binary = bridge.prepare(source, work)
    output = bridge.export(binary, work / "actual-tools.json", module)
    assert output == (ROOT / "source-tools.json").read_text(), "actual SDK registration differs from snapshot"
    passed_semantics = bridge.run_semantics(binary, module)
    (work / "producer-semantic-passes.json").write_text(json.dumps(passed_semantics))
    # Use production main/HTTP authentication for anonymous checks.
    producer = work / "producer"
    subprocess.run(["go", "build", "-o", str(producer), "."], cwd=module,
                   env=bridge.safe_env(), check=True, timeout=300)
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = bridge.safe_env()
    env.update({"LISTEN_HOST": "127.0.0.1", "LISTEN_PORT": str(port), "ADMIN_LISTEN_PORT": "0",
                "TENANT_MCP_HERMETIC_SQLITE": "1", "DYNAMIC_SKILL_DB": str(work / "skills.db"),
                "TENANT_SERVICE_DB": str(work / "services.db"), "DEVICE_REGISTRY_PATH": str(work / "devices.db")})
    ready, stop = work / "fixture.json", work / "stop"
    fixture_env = bridge.safe_env()
    fixture_env.update({"AGENT_CONTRACT_FIXTURE": str(ready), "AGENT_CONTRACT_FIXTURE_STOP": str(stop)})
    logs = [(work / name).open("wb") for name in ("anonymous.log", "fixture.log")]
    running = [
        subprocess.Popen([str(producer)], cwd=work, env=env, stdout=logs[0], stderr=subprocess.STDOUT),
        subprocess.Popen([str(binary), "-test.run=^TestAgentContractHTTPFixture$", "-test.timeout=16m"],
                         cwd=module, env=fixture_env, stdout=logs[1], stderr=subprocess.STDOUT)]
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(150):
            assert all(p.poll() is None for p in running), "isolated producer exited; inspect local fixture logs"
            try:
                with urlopen(base + "/livez", timeout=1) as r:
                    if r.status == 200 and ready.exists():
                        break
            except (URLError, TimeoutError):
                pass
            time.sleep(.1)
        else:
            raise AssertionError("local producer processes did not become ready")
        yield {"anonymous": base, "fixture": json.loads(ready.read_text()), "work": work}
    finally:
        stop.touch()
        for p in running:
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill(); p.wait(timeout=5)
        for log in logs:
            log.close()

