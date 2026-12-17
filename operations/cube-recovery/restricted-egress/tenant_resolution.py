"""Trusted provider only. Inventory readers and permit socket belong to the installation."""
import http.client
import json
import os
import re
import socket
import stat
from datetime import datetime, timezone
from pathlib import Path

from resolution import HOST, JMAP_HOST, MODEL_HOST, SANDBOX, _metadata


def _permit(path, query):
    path = Path(path)
    parent, endpoint = path.parent.lstat(), path.lstat()
    if not (stat.S_ISDIR(parent.st_mode) and stat.S_IMODE(parent.st_mode) == 0o700
            and stat.S_ISSOCK(endpoint.st_mode) and stat.S_IMODE(endpoint.st_mode) == 0o600
            and parent.st_uid == endpoint.st_uid == os.geteuid()):
        raise ValueError("private installation permit socket required")
    conn = http.client.HTTPConnection("provider", timeout=4)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(4)
        stream.connect(str(path))
        conn.sock = stream
        try:
            conn.request("POST", "/identity/rest/v1/rpc/tenant_agent_session_permit",
                         json.dumps(query), {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                body = response.read(8193)
                if response.status != 200 or len(body) > 8192:
                    raise ValueError("tenant permit unavailable")
                return json.loads(body)
        finally:
            conn.close()


def _live(read_instance, list_sandboxes, namespace, name, query):
    obj = read_instance(namespace, name)
    meta, spec, status = obj["metadata"], obj["spec"], obj["status"]
    access = status["access"]
    sandbox, uid, tenant = query["p_sandbox"], query["p_runtime"], query["p_tenant"]
    if not (obj["kind"] == "TenantServiceInstance" and obj["apiVersion"] == "tenancy.re8ch.com/v1alpha1"
            and meta["name"] == name and meta["namespace"] == namespace and not meta.get("deletionTimestamp")
            and meta["uid"] == uid and meta["generation"] == status["observedGeneration"]
            and spec["tenantRef"] == tenant and spec["serviceClass"] == "sandbox.runtime.v1"
            and spec["parameters"]["networkClass"] == access["networkClass"] == "restricted"
            and status["phase"] == "Ready" and access["providerState"] == "running"
            and access["publicIngress"] is False and access["consumable"] is True
            and access["providerSandboxId"] == sandbox):
        raise ValueError("live restricted instance required")
    rows = [row for row in list_sandboxes() if row.get("sandboxID") == sandbox
            or (row.get("metadata") or {}).get("re8ch.instance_uid") == uid]
    if len(rows) != 1 or rows[0]["sandboxID"] != sandbox or rows[0]["state"] != "running":
        raise ValueError("unique running sandbox required")
    labels = rows[0]["metadata"]
    if (labels["re8ch.tenant"], labels["re8ch.instance_name"], labels["re8ch.instance_uid"]) != (tenant, name, uid):
        raise ValueError("sandbox ownership mismatch")


def tenant_metadata(*, permit_socket, read_instance, list_sandboxes, read_applied,
                    namespace, name, tenant, subject, authorization_id, runtime_uid, sandbox, include_jmap=False):
    """Return tools and model, optionally followed by the same proof's JMAP record."""
    if type(include_jmap) is not bool:
        raise ValueError("explicit JMAP selection required")
    query = dict(p_id=authorization_id, p_subject=subject, p_runtime=runtime_uid,
                 p_sandbox=sandbox, p_tenant=tenant)
    if not all(isinstance(x, str) and x.strip() for x in (*query.values(), namespace, name)) or (
            not re.fullmatch("[a-f0-9]{32}", sandbox) or sandbox == SANDBOX):
        raise ValueError("independent tenant binding required")

    def check():
        _live(read_instance, list_sandboxes, namespace, name, query)
        permit = _permit(permit_socket, query)
        if not (permit["purpose"] == "tenant-agent" and permit["authorizationId"] == authorization_id
                and permit["userId"] == subject and permit["runtimeUID"] == runtime_uid
                and permit["providerSandboxId"] == sandbox and permit["organizationRef"] == tenant):
            raise ValueError("tenant permit mismatch")
        expiry = datetime.fromisoformat(permit["expiresAt"].replace("Z", "+00:00"))
        until = datetime.fromisoformat(permit["standingGrantUntil"].replace("Z", "+00:00"))
        if not datetime.now(timezone.utc) < expiry <= until:
            raise ValueError("valid tenant permit required")
        return expiry

    expiry = check()
    response = read_applied(sandbox)
    expiry = min(expiry, check())
    now = datetime.now(timezone.utc)
    hosts = (HOST, MODEL_HOST, JMAP_HOST) if include_jmap else (HOST, MODEL_HOST)
    records = [_metadata(response, sandbox, now, host, "agent-model") for host in hosts]
    if datetime.fromisoformat(records[0]["expiresAt"].replace("Z", "+00:00")) > expiry:
        raise ValueError("resolution outlives tenant permit")
    return records
