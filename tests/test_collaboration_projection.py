import base64
import json
import time
import uuid
from types import SimpleNamespace

import pytest

from operations.grant_projection import project as p
from operations.grant_projection.render import render


def policy():
    uid = str(uuid.uuid4())
    tenant = "example"
    source = (
        "stalwart-app-"
        + uuid.uuid5(
            uuid.NAMESPACE_URL, "stalwart:example:" + uid + ":app-password"
        ).hex
    )
    return {
        "tenant": tenant,
        "instance": "agent",
        "namespace": "agents",
        "email": "agent@example.org",
        "source": source,
        "uid": uid,
        "subject": str(uuid.uuid4()),
    }


def sample():
    now = int(time.time())
    t = policy()
    identity = {
        "tenant": t["tenant"],
        "subject": t["subject"],
        "workloadSubject": t["subject"],
        "instanceUID": t["uid"],
        "accountID": "own",
        "providerCredentialRef": "credential://stalwart/example/"
        + t["source"][len("stalwart-app-") :],
    }
    row = {
        "tenant": "example",
        "subject": t["subject"],
        "workload_subject": t["subject"],
        "account_id": "own",
        "provider_credential_ref": identity["providerCredentialRef"],
        "binding_ref": "collaboration://" + "a" * 32,
        "scopes": [
            "contacts.read",
            "contacts.write",
            "calendar.read",
            "calendar.subscribe",
            "mail.send",
        ],
        "expires": now + 86400,
    }
    return t, identity, row, now


@pytest.mark.parametrize(
    "key",
    [
        "subject",
        "workload_subject",
        "account_id",
        "tenant",
        "provider_credential_ref",
        "binding_ref",
    ],
)
def test_mismatched_authority_is_denied(key):
    _, identity, row, now = sample()
    with pytest.raises(PermissionError):
        p.verified([{**row, key: "other"}], identity, now)


def test_stable_expiry_and_no_mail_delegation():
    _, identity, row, now = sample()
    a = p.verified([row], identity, now)
    assert set(a["scopes"]) == p.SCOPES and a == p.verified([row], identity, now + 1)
    assert p.verified([], identity, now) is None
    assert p.verified([row], identity, row["expires"] - 60) is None
    with pytest.raises(PermissionError):
        p.verified([row, row], identity, now)
    for scopes in [
        ["calendar.subscribe"],
        ["contacts.write"],
        ["calendar.read", "calendar.read"],
    ]:
        with pytest.raises(PermissionError):
            p.verified([{**row, "scopes": scopes}], identity, now)


def test_resolution_requires_rotation_and_readback(monkeypatch):
    t, identity, row, now = sample()
    instance = {
        "metadata": {"uid": t["uid"]},
        "spec": {
            "parameters": {"identityUserRef": t["subject"]},
            "serviceClass": "collaboration.stalwart.v1",
            "tenantRef": t["tenant"],
            "lifecycle": "Requested",
        },
        "status": {
            "access": {
                "providerCredentialRef": identity["providerCredentialRef"],
                "providerAccountRef": "stalwart-account://own",
                "email": t["email"],
            }
        },
    }
    source = {"metadata": {"resourceVersion": "1"}}
    data = {
        "accountID": "own",
        "origin": p.ORIGIN,
        "username": t["email"],
        "password": "app_fixture",
        "expiresAt": p.utc(now + 3600),
        "credentialType": "stalwart-app-password-v1",
    }
    patches = []

    def patch(kind, key, obj, ns, api):
        assert (
            key == t["source"]
            and ns == p.CUSTODY
            and set(obj["data"]) == {"collaborationGrant"}
        )
        assert (
            obj["metadata"]["resourceVersion"] == source["metadata"]["resourceVersion"]
        )
        patches.append(obj)
        raw = obj["data"]["collaborationGrant"]
        data["collaborationGrant"] = base64.b64decode(raw).decode() if raw else None

    kube = SimpleNamespace(
        get=lambda kind, *args: (
            instance if kind == "tenantserviceinstances" else source
        ),
        patch=patch,
    )
    provider = SimpleNamespace(
        stalwart_credential_name=lambda i: (
            t["source"],
            t["source"][len("stalwart-app-") :],
        ),
        stalwart_credential_data=lambda *a: data,
    )
    rows = []
    monkeypatch.setattr(p, "approved", lambda *a: rows)
    assert p.one(kube, provider, t, now) == ("no_grant", None)
    assert not patches
    rows.append(row)
    assert p.one(kube, provider, t, now) == ("waiting_for_provider", None)
    assert len(patches) == 1 and "password" not in json.dumps(patches)
    monkeypatch.setattr(
        p,
        "fetch",
        lambda *a: {
            "accounts": {"own": {"isPersonal": True, "accountCapabilities": {}}},
            "primaryAccounts": {},
        },
    )
    with pytest.raises(PermissionError):
        p.one(kube, provider, t, now)
    caps = {"urn:ietf:params:jmap:" + s: {} for s in ("contacts", "calendars")}
    monkeypatch.setattr(
        p,
        "fetch",
        lambda *a: {
            "accounts": {"own": {"isPersonal": True, "accountCapabilities": caps}},
            "primaryAccounts": dict.fromkeys(caps, "own"),
        },
    )
    status, entry = p.one(kube, provider, t, now)
    assert status == "ready" and entry["Binding"]["expiresAt"] == p.utc(now + 300)
    assert entry["Binding"]["accountId"] == "own" and len(patches) == 1
    row["expires"] += 86400
    assert p.one(kube, provider, t, now) == ("waiting_for_provider", None)
    rows.clear()
    assert p.one(kube, provider, t, now) == ("revoked", None)
    assert data["collaborationGrant"] is None
    data["collaborationGrant"] = '{"managedBy":"different"}'
    with pytest.raises(PermissionError):
        p.one(kube, provider, t, now)


def test_publication_optimistic_lock_and_no_takeover():
    old = {
        "metadata": {"resourceVersion": "42", "labels": {}},
        "data": {"bindings.json": "old"},
    }
    calls = []

    def patch(kind, key, obj, ns, api):
        calls.append(obj)
        return obj

    kube = SimpleNamespace(get=lambda *a: old, patch=patch)
    with pytest.raises(PermissionError):
        p.publish(kube, [])
    old["metadata"]["labels"]["app.kubernetes.io/managed-by"] = p.OWNER
    p.publish(kube, [])
    assert calls[0]["metadata"]["resourceVersion"] == "42"
    assert base64.b64decode(calls[0]["data"]["bindings.json"]) == b"[]"


def test_minimal_objects_and_exact_bindings():
    t = policy()
    docs = list(render([t]))
    assert not any(o["kind"] == "Secret" for o in docs)
    roles = [o for o in docs if o["kind"] == "Role"]
    assert len(roles) == 3 and {r["rules"][0]["resourceNames"][0] for r in roles} == {
        t["source"],
        t["instance"],
        p.BINDINGS,
    }
    assert [
        rule["resourceNames"]
        for o in roles
        for rule in o["rules"]
        if "create" in rule["verbs"]
    ] == [[p.BINDINGS]]
    assert docs[-1]["spec"]["concurrencyPolicy"] == "Forbid"
    with pytest.raises(AssertionError):
        list(render([t, t]))


def test_projection_only_may_reach_private_authority():
    *_, policy_doc, cron = render([policy()])
    assert policy_doc["metadata"]["namespace"] == "supabase-billing"
    spec = policy_doc["spec"]
    assert spec["podSelector"]["matchLabels"] == {
        "app.kubernetes.io/component": "invocation-rest"
    }
    (rule,) = spec["ingress"]
    assert rule["ports"] == [{"port": 3000, "protocol": "TCP"}]
    (source,) = rule["from"]
    assert (
        source["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"]
        == p.NS
    )
    assert (
        source["podSelector"]["matchLabels"]
        == cron["spec"]["jobTemplate"]["spec"]["template"]["metadata"]["labels"]
    )


def test_calendar_metadata_check_needs_no_event_access(monkeypatch):
    contacts = "urn:ietf:params:jmap:contacts"
    calendars = "urn:ietf:params:jmap:calendars"

    def reply(url, auth, body=None):
        if body is None:
            return {
                "accounts": {
                    "own": {"isPersonal": True, "accountCapabilities": {contacts: {}}}
                },
                "primaryAccounts": {contacts: "own"},
                "capabilities": {calendars: {}},
                "apiUrl": p.ORIGIN + "/jmap",
            }
        assert body["methodCalls"] == [
            [
                "Calendar/get",
                {"accountId": "own", "ids": [], "properties": ["id"]},
                "probe",
            ]
        ]
        return {
            "methodResponses": [
                [
                    "Calendar/get",
                    {"accountId": "own", "list": [], "state": "1"},
                    "probe",
                ]
            ]
        }

    monkeypatch.setattr(p, "fetch", reply)
    p.native_ready(
        {"username": "work", "password": "synthetic", "accountID": "own"}, p.SCOPES
    )


def test_rotation_limit_is_not_an_approval():
    _, identity, row, now = sample()
    cap = row["expires"] + 90 * 86400
    row["renew_until"] = cap
    assert p.verified([row], identity, now)["expiresAt"] == p.utc(cap)
    assert p.verified([row], identity, row["expires"]) is None
    row["renew_until"] += 1
    with pytest.raises(PermissionError):
        p.verified([row], identity, now)


def test_shared_calendar_projection_is_an_exact_allowlist():
    share = {"accountId": "group", "calendarId": "projects"}
    t = {"sharedCalendars": [share]}
    assert p.authorized_calendars(t, ["calendar.read"], "own") == t
    assert not p.authorized_calendars(t, ["contacts.read"], "own")
    for bad in (
        [share, share],
        [{**share, "accountId": "own"}],
        [{**share, "calendarId": "*"}],
        [{**share, "readEvents": True}],
    ):
        with pytest.raises(PermissionError):
            p.authorized_calendars({"sharedCalendars": bad}, ["calendar.read"], "own")
