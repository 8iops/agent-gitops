"""Retain visible assistant/tool events only; never hidden reasoning or keys."""
import json
import os
from pathlib import Path
import re

ATTRIBUTION = {key: os.environ.get(env, "") for key, env in {
    "agentRef": "FEDERATION_AGENT_REF", "taskRef": "FEDERATION_TASK_REF",
    "runRef": "FEDERATION_RUN_REF"}.items()}
SECRETS = tuple(filter(None, (os.environ.get(k, "") for k in
    ("COPILOT_PROVIDER_API_KEY", "GH_TOKEN", "GITHUB_TOKEN"))))
ALLOW = {"assistant.message", "tool.execution_start", "tool.execution_complete",
         "session.error", "session.warning", "session.abort"}


def safe(value):
    if isinstance(value, str):
        for secret in SECRETS:
            value = value.replace(secret, "[redacted]")
        value = re.sub(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{16,}|eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", "[redacted]", value)
        value = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~-]+", "Bearer [redacted]", value)
        value = re.sub(r"(?im)^(?:authorization|cookie|set-cookie):.*$", "[redacted header]", value)
        value = re.sub(r"(?i)([?&](?:access_token|token|api_key|code|password|secret)=)[^&\s]+", r"\1[redacted]", value)
        return value if len(value) <= 16000 else value[:8000] + "\n[truncated]\n" + value[-8000:]
    if isinstance(value, dict):
        kind = value.get("type")
        if isinstance(kind, str) and kind in {"reasoning", "analysis", "thinking"}:
            return {"omitted": "hidden reasoning"}
        return {k: safe(v) for k, v in value.items() if not re.search(
            r"authorization|api.?key|password|secret|token|cookie|credential|reasoning|thinking|analysis", k, re.I)}
    if isinstance(value, list):
        return [safe(v) for v in value[:100]]
    return value


records = []
for path in sorted((Path.home() / ".copilot/session-state").glob("*/events.jsonl")):
    if path.is_symlink() or path.stat().st_size > 16 * 1024 * 1024:
        continue
    for line in path.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind not in ALLOW:
            continue
        data = event.get("data") or {}
        visible = {k: data[k] for k in ("content", "toolName", "arguments", "result", "success", "error", "message") if k in data}
        records.append({"ordinal": len(records) + 1, "type": kind, **ATTRIBUTION, "visible": safe(visible)})
        if len(records) >= 2000:
            break
output = Path("agent-task-transcript.jsonl")
with output.open("w") as stream:
    stream.write(json.dumps({"type": "transcript.status", "available": bool(records),
        "visibleEvents": len(records), "hiddenReasoning": "not-retained", **ATTRIBUTION}) + "\n")
    for record in records:
        stream.write(json.dumps(record) + "\n")
output.chmod(0o600)
for path in Path("agent-browser-evidence").rglob("*"):
    if path.is_symlink() or not path.is_file():
        continue
    if path.suffix.lower() in {".json", ".jsonl", ".har", ".txt", ".log"}:
        text = path.read_text(errors="replace")
        try:
            text = json.dumps(safe(json.loads(text)))
        except ValueError:
            text = safe(text)
        path.write_text(text)
