"""Non-inference checks over a real Codex stdio session. No task or credential inputs."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile

from bridge import AppServer, valid_probe


def execute(server, cwd, command):
    result = server.request("command/exec", {
        "command": command, "cwd": str(cwd), "timeoutMs": 30000,
        "outputBytesCap": 4096,
        "sandboxPolicy": ({"type": "externalSandbox", "networkAccess": "enabled"}
                          if os.environ.get("CENTURION_CHECK_CONTAINER") == "1" else
                          {"type": "workspaceWrite", "writableRoots": [str(cwd)],
                           "networkAccess": command[0] == "curl",
                           "excludeSlashTmp": True, "excludeTmpdirEnvVar": True}),
    })
    if result.get("exitCode") != 0:
        raise RuntimeError(f"{command[0]} failed with exit {result.get('exitCode')}")
    return result["stdout"].strip()


def verify(server, root, *, local=False):
    if not valid_probe({"result": server.request("thread/loaded/list", {"limit": 1})}):
        raise RuntimeError("bad App Server response")
    print("rpc ok", flush=True)
    with tempfile.TemporaryDirectory(dir=root) as directory:
        cwd = Path(directory)
        source = "print(19 * 23)\n"
        (cwd / "check.py").write_text(source)
        execute(server, cwd, [sys.executable, "-I", "-m", "py_compile", "check.py"])
        artifact, = (cwd / "__pycache__").glob("check.*.pyc")
        if execute(server, cwd, [sys.executable, "-I", str(artifact)]) != "437":
            raise RuntimeError("built artifact failed")
        print("build ok", flush=True)
        digest = hashlib.sha256(source.encode()).hexdigest()
        marker = root / ".centurion-readback"
        if marker.is_symlink():
            raise RuntimeError("unsafe workspace marker")
        if not marker.exists():
            with marker.open("x") as stream:
                stream.write(digest)
                stream.flush()
                os.fsync(stream.fileno())
            print("storage initialized", flush=True)
        if execute(server, cwd, ["cat", str(marker)]) != digest:
            raise RuntimeError("workspace readback mismatch")
        print("storage readback ok", flush=True)
        if local:
            return
        proxy = os.getenv("HTTPS_PROXY") if os.getenv("CENTURION_NATIVE") == "1" else None
        status = execute(server, cwd, [
            "curl", "-q", *(["--proxy", proxy] if proxy else []), "--max-time", "15", "-sS", "-o", "/dev/null",
            "-w", "%{http_code}", "https://github.com/openai/codex.git/info/refs?service=git-upload-pack",
        ])
        if status != "200":
            raise RuntimeError(f"GitHub HTTPS status {status}")
        print("network ok", flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    if any(os.environ.get(k) for k in ("OPENAI_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")):
        raise SystemExit("run acceptance without credentials")
    with tempfile.TemporaryDirectory(dir=root) as home:
        os.environ.update(HOME=home, CODEX_HOME=home)
        server = AppServer()
        try:
            verify(server, root, local=sys.argv[2:] == ["--local"])
        finally:
            server.process.stdin.close()
            try:
                server.process.wait(timeout=5)
            finally:
                server.close()
