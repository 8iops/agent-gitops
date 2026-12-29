"""Project authorized workload scopes. No credential or token is logged."""

import base64
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib import error, request

NS = "tenant-infrastructure"
CUSTODY = "credential-broker"
BINDINGS = "stalwart-agent-bindings"
OWNER = "collaboration-projection"
RPC = "http://supabase-billing-rest-rw.supabase-billing.svc:3000/rpc/resolve_collaboration_projection"
TOOL = "tool://8iops/stalwart-agent-tools"
ORIGIN = "https://id.re8ch.com"
SCOPES = {"contacts.read", "contacts.write", "calendar.read", "calendar.subscribe"}


def require(ok):
    if not ok:
        raise PermissionError("binding verification failed")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def utc(epoch):
    return datetime.fromtimestamp(int(epoch), UTC).isoformat().replace("+00:00", "Z")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, auth, body=None):
    req = request.Request(
        url,
        headers={"Authorization": auth, "Content-Type": "application/json"},
        data=None if body is None else canonical(body).encode(),
    )
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=8) as res:
        require(res.status == 200)
        return json.load(res)


def approved(tenant, subject, provider):
    token = Path("/authority/BINDING_AUTHORITY_TOKEN").read_text().strip()
    require(token)
    return fetch(
        RPC,
        "Bearer " + token,
        {
            "p_tenant": tenant,
            "p_subject": subject,
            "p_provider_ref": provider,
            "p_tool_ref": TOOL,
        },
    )


def native_ready(data, scopes):
    basic = base64.b64encode(
        (data["username"] + ":" + data["password"]).encode()
    ).decode()
    session = fetch(ORIGIN + "/jmap/session", "Basic " + basic)
    aid = data["accountID"]
    account = session["accounts"][aid]
    require(account["isPersonal"] is True)
    for kind in ("contacts", "calendar"):
        if kind + ".read" in scopes:
            cap = "urn:ietf:params:jmap:" + (
                "calendars" if kind == "calendar" else kind
            )
            require(
                session["primaryAccounts"].get(cap) == aid
                and cap in account["accountCapabilities"]
            )


def verified(rows, identity, now):
    if rows == []:
        return None
    require(isinstance(rows, list) and len(rows) == 1)
    row = rows[0]
    require(
        row["tenant"] == identity["tenant"]
        and row["subject"] == row["workload_subject"] == identity["subject"]
        and row["provider_credential_ref"] == identity["providerCredentialRef"]
        and row["account_id"] == identity["accountID"]
    )
    require(re.fullmatch(r"collaboration://[a-f0-9]{32}", row["binding_ref"]))
    until = int(row["expires"])
    if until <= now + 60:
        return None
    scopes = row["scopes"]
    require(isinstance(scopes, list) and len(scopes) == len(set(scopes)))
    # The service receives only the approved directory subset, never existing mail grants.
    selected = sorted(set(scopes) & SCOPES)
    if not selected:
        return None
    require(
        ("contacts.write" not in selected or "contacts.read" in selected)
        and ("calendar.subscribe" not in selected or "calendar.read" in selected)
    )
    return dict(
        identity,
        state="Ready",
        managedBy=OWNER,
        scopes=selected,
        expiresAt=utc(until),
        bindingRef=row["binding_ref"],
    )


def one(kube, provider, target, now):
    name = target["instance"]
    obj = kube.get("tenantserviceinstances", name, target["namespace"])
    meta, spec = obj["metadata"], obj["spec"]
    tenant = spec["tenantRef"]
    subject = spec["parameters"]["identityUserRef"]
    require(
        meta["uid"] == target["uid"]
        and tenant == target["tenant"]
        and spec["serviceClass"] == "collaboration.stalwart.v1"
        and subject == target["subject"]
    )
    if spec["lifecycle"] != "Requested" or meta.get("deletionTimestamp"):
        return "inactive", None
    access = obj["status"]["access"]
    key, suffix = provider.stalwart_credential_name(obj)
    credential = "credential://stalwart/" + tenant + "/" + suffix
    require(access["providerCredentialRef"] == credential and key == target["source"])
    source = kube.get("secrets", key, CUSTODY, "api/v1")
    data = provider.stalwart_credential_data(source, obj)
    require(
        data["origin"] == ORIGIN
        and access["providerAccountRef"] == "stalwart-account://" + data["accountID"]
        and data["username"] == access["email"] == target["email"]
    )
    identity = {
        "tenant": tenant,
        "subject": subject,
        "workloadSubject": subject,
        "instanceUID": meta["uid"],
        "accountID": data["accountID"],
        "providerCredentialRef": credential,
    }
    grant = verified(approved(tenant, subject, credential), identity, now)
    current = (
        json.loads(data["collaborationGrant"])
        if data.get("collaborationGrant")
        else None
    )
    if current:
        require(
            current.get("managedBy") == OWNER
            and all(current.get(k) == v for k, v in identity.items())
        )
    if grant != current:
        payload = (
            base64.b64encode(canonical(grant).encode()).decode() if grant else None
        )
        kube.patch(
            "secrets",
            key,
            {
                "metadata": {"resourceVersion": source["metadata"]["resourceVersion"]},
                "data": {"collaborationGrant": payload},
            },
            CUSTODY,
            "api/v1",
        )
        return ("waiting_for_provider" if grant else "revoked"), None
    if not grant:
        return "no_grant", None
    require(not data.get("predecessorCredentialID"))
    until = min(
        [
            datetime.fromisoformat(d).timestamp()
            for d in (grant["expiresAt"], data["expiresAt"])
        ]
        + [now + 300]
    )
    require(until > now + 60)
    native_ready(data, grant["scopes"])
    # Re-read authority after the provider round trip. Never publish a superseded credential.
    require(
        verified(approved(tenant, subject, credential), identity, time.time()) == grant
    )
    require(
        kube.get("secrets", key, CUSTODY, "api/v1")["metadata"]["resourceVersion"]
        == source["metadata"]["resourceVersion"]
    )
    return "ready", {
        "Tenant": tenant,
        "Subject": subject,
        "Binding": {
            "connectionRef": grant["bindingRef"],
            "origin": ORIGIN,
            "username": data["username"],
            "credentialType": data["credentialType"],
            "password": data["password"],
            "accountId": data["accountID"],
            "scopes": grant["scopes"],
            "expiresAt": utc(until),
        },
    }


def publish(kube, entries):
    # A dedicated resolver Secret is the sole consumer. No credential is stored in a ConfigMap.
    field = "app.kubernetes.io/managed-by"
    try:
        old = kube.get("secrets", BINDINGS, NS, "api/v1")
    except error.HTTPError as exc:
        if exc.code != 404:
            raise
        if not entries:
            return
        old = None
    meta = {"name": BINDINGS, "namespace": NS, "labels": {field: OWNER}}
    payload = base64.b64encode(canonical(entries).encode()).decode()
    if old:
        require(old["metadata"]["labels"].get(field) == OWNER)
        if old["data"].get("bindings.json") == payload:
            return
        meta["resourceVersion"] = old["metadata"]["resourceVersion"]
    body = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": meta,
        "type": "Opaque",
        "data": {"bindings.json": payload},
    }
    if old:
        result = kube.patch("secrets", BINDINGS, body, NS, "api/v1")
    else:
        result = kube.request(
            "PATCH",
            f"/api/v1/namespaces/{NS}/secrets/{BINDINGS}?fieldManager={OWNER}",
            body,
            "application/apply-patch+yaml",
        )
    require(result["data"]["bindings.json"] == payload)


def run(kube, provider, targets):
    entries = []
    seen = set()
    failed = False
    for target in targets:
        try:
            now = time.time()
            key = (target["tenant"], target["subject"])
            require(key not in seen)
            seen.add(key)
            status, entry = one(kube, provider, target, now)
            if entry:
                entries.append(entry)
            print(target["instance"], status, flush=True)
        except Exception as exc:  # noqa: BLE001 - report error class only, never provider payloads
            print(
                "grant check unavailable",
                type(exc).__name__,
                getattr(exc, "code", ""),
                flush=True,
            )
            failed = True
    publish(kube, entries)
    return int(failed)


if __name__ == "__main__":
    sys.path[:0] = ["/app", "/app/python"]
    import tenant_provider_reconciler as provider

    try:
        sys.exit(
            run(
                provider.control.Kubernetes(),
                provider,
                json.loads(Path("/projection/targets.json").read_text()),
            )
        )
    except Exception as exc:  # noqa: BLE001 - report error class only, never provider payloads
        print(
            "projection unavailable",
            type(exc).__name__,
            getattr(exc, "code", ""),
            flush=True,
        )
        sys.exit(1)
