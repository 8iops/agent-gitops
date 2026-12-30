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


def renew(identity, native_end):
    token = Path("/authority/BINDING_AUTHORITY_TOKEN").read_text().strip()
    require(token)
    return fetch(
        RPC.rsplit("/", 1)[0] + "/renew_collaboration_lease",
        "Bearer " + token,
        {
            "p_tenant": identity["tenant"],
            "p_subject": identity["subject"],
            "p_provider_ref": identity["providerCredentialRef"],
            "p_tool_ref": TOOL,
            "p_account_id": identity["accountID"],
            "p_credential_expires": native_end,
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
            if kind == "calendar" and cap not in session["primaryAccounts"]:
                # Calendar/get can be enabled without calendar-event access.
                # Verify the exact authorized account, without requesting events.
                endpoint = session.get("apiUrl")
                require(
                    endpoint in (ORIGIN + "/jmap", ORIGIN + "/jmap/")
                    and cap in session["capabilities"]
                )
                result = fetch(
                    endpoint,
                    "Basic " + basic,
                    {
                        "using": ["urn:ietf:params:jmap:core", cap],
                        "methodCalls": [
                            [
                                "Calendar/get",
                                {"accountId": aid, "ids": [], "properties": ["id"]},
                                "probe",
                            ]
                        ],
                    },
                )
                method, body, tag = result["methodResponses"][0]
                require(
                    method == "Calendar/get"
                    and tag == "probe"
                    and body["accountId"] == aid
                    and body.get("list") == []
                    and body.get("state")
                )
            else:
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
    renewal_cap = int(row.get("renew_until", until))
    require(
        renewal_cap == until
        or (now + 14 * 86400 >= until and until < renewal_cap <= until + 90 * 86400)
    )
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
        expiresAt=utc(renewal_cap),
        bindingRef=row["binding_ref"],
    )


def authorized_calendars(target, scopes, account):
    # A projection grants no ACL in the mail server. The provider independently
    # reads precisely these IDs as the same workload before listing or writing.
    calendars = target.get("sharedCalendars", [])
    if "calendar.read" not in scopes or not calendars:
        return {}
    require(isinstance(calendars, list))
    approved_ids = set()
    for item in calendars:
        require(isinstance(item, dict) and set(item) == {"accountId", "calendarId"})
        require(
            all(
                isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", x)
                for x in item.values()
            )
        )
        require(item["accountId"] != account)
        approved_ids.add((item["accountId"], item["calendarId"]))
    require(len(approved_ids) == len(calendars))
    return {"sharedCalendars": calendars}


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
    rows = approved(tenant, subject, credential)
    grant = verified(rows, identity, now)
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
    actual_end = int(datetime.fromisoformat(data["expiresAt"]).timestamp())
    cutoff = int(rows[0]["expires"])
    cap = int(rows[0].get("renew_until", cutoff))
    until = min(cutoff, actual_end, now + 300)
    require(until > now + 60)
    native_ready(data, grant["scopes"])
    # Re-read authority after the provider round trip. Never publish a superseded credential.
    fresh = approved(tenant, subject, credential)
    require(
        verified(fresh, identity, time.time()) == grant
        and int(fresh[0]["expires"]) == cutoff
    )
    require(
        kube.get("secrets", key, CUSTODY, "api/v1")["metadata"]["resourceVersion"]
        == source["metadata"]["resourceVersion"]
    )
    if (
        cutoff < actual_end <= cap
        and actual_end <= now + 90 * 86400
        and data.get("providerCredentialID")
    ):
        # An issuer-approved rotation ceiling never extends an access lease.
        # The new deadline is usable only after the authority commits it and
        # the next pass reads back the effective policy.
        require(renew(identity, actual_end) == [{"expires": actual_end}])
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
            **authorized_calendars(target, grant["scopes"], data["accountID"]),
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
