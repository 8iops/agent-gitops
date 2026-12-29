"""One owner-scoped reconciliation. No persistent token or local contact data."""

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://eighti.service.re8ch.com/v1/catalog"
ISSUER = "https://tools.service.re8ch.com/grants/request"


class Pending(Exception):
    pass


def unique(values):
    if len(values) != 1:
        raise Pending("resource_missing_or_ambiguous")
    return values[0]


class Catalog:
    def __init__(self, policy):
        import mcp_proxy as identity

        if os.environ["AGENT_TOWN_AGENT_REF"] != policy["actor"]:
            raise Pending("actor_mismatch")
        self.token, _, org = identity.sealed_session()
        identity.validate_bearer(self.token, os.environ["RE8CH_AGENT_USER_ID"])
        self.op = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), identity.NoRedirect()
        )
        if org != "re8ch":
            raise Pending("organization_mismatch")
        identity.require_re8ch(self.op, self.token)
        self.policy = policy
        self.entries = self.request(API)["result"]["items"]
        self.binding = None

    def request(self, url, data=None, proof=None):
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + self.token,
            "X-RE8CH-Tenant": "re8ch",
        }
        if proof:
            headers["X-8i-Invocation"] = proof
        req = urllib.request.Request(
            url,
            headers=headers,
            data=None if data is None else json.dumps(data).encode(),
        )
        try:
            with self.op.open(req, timeout=15) as r:
                return json.loads(r.read(4 * 1024 * 1024))
        except urllib.error.HTTPError as e:
            stage = "grant" if url == ISSUER else "catalog"
            raise Pending(stage + "_" + str(e.code)) from None

    def entry(self, name):
        spec = self.policy["operations"][name]
        rows = [
            r
            for r in self.entries
            if r["serverRef"] == self.policy["server"]
            and r["ownerOrganization"] == self.policy["owner"]
            and r["toolName"] == spec["name"]
        ]
        if len(rows) != 1:
            raise Pending("tool_missing_or_ambiguous")
        entry = rows[0]
        scopes = spec["scopes"]
        if entry["definition"]["toolRef"] != self.policy["toolRef"] or sorted(
            entry["definition"]["requiredScopes"]
        ) != sorted(scopes):
            raise Pending("scope_changed")
        return entry

    def request_grant(self, scopes):
        grant = self.request(
            ISSUER, {"toolRef": self.policy["toolRef"], "scopes": scopes}
        )
        ref = grant["bindingRef"]
        if (
            not ref.startswith("collaboration://")
            or self.binding not in (None, ref)
            or sorted(grant["scopes"]) != sorted(scopes)
        ):
            raise Pending("grant_mismatch")
        self.binding = ref
        return grant

    def enroll(self):
        scopes = set()
        for name in self.policy["operations"]:
            scopes.update(self.entry(name)["definition"]["requiredScopes"])
        # Enroll once to avoid rotating the same mailbox for each operation.
        # Each subsequent invocation obtains its own narrower proof.
        self.request_grant(sorted(scopes))

    def authorize(self, name):
        entry = self.entry(name)
        return entry, self.request_grant(entry["definition"]["requiredScopes"])

    def call(self, name, **args):
        entry, grant = self.authorize(name)
        ref = self.binding
        data = {
            "serverRef": entry["serverRef"],
            "revisionRef": entry["revision"],
            "toolName": entry["toolName"],
            "arguments": dict(args, connectionRef=ref),
        }
        response = self.request(API + "/invoke", data, grant["accessToken"])["result"][
            "upstreamResult"
        ]
        if response.get("isError"):
            raise Pending("provider_rejected")
        return response["structuredContent"]

    def write(self, name, args):
        plan = self.call(name, **args)
        if plan.get("noOp") is True:
            return "unchanged"
        if not self.policy.get("apply") or plan.get("noOp") is not False:
            return "preview"
        key = hashlib.sha256((name + plan["planHash"]).encode()).hexdigest()
        receipt = self.call(
            name,
            **args,
            expectedState=plan["expectedState"],
            planHash=plan["planHash"],
            idempotencyKey=key,
            apply=True,
        )
        if receipt.get("verified") is not True or not receipt.get("id"):
            raise Pending("unverified")
        again = self.call(
            name,
            **dict(args, **({"contactId": receipt["id"]} if name == "write" else {})),
        )
        if again.get("noOp") is not True:
            raise Pending("readback_failed")
        return "verified"


def contact(client, config):
    books = client.call("contacts", action="list")["items"]
    book = unique([b["id"] for b in books if b.get("isDefault")])
    query = client.call(
        "contacts", action="search", addressBookId=book, text=config["email"]
    )
    # Search returns Go PageResult fields, while other providers use lower camel case.
    if "Items" in query or "MayHaveMore" in query:
        if "items" in query or "mayHaveMore" in query:
            raise Pending("search_incomplete")
        items, more = query.get("Items"), query.get("MayHaveMore")
    else:
        items, more = query.get("items"), query.get("mayHaveMore")
    if not isinstance(items, list) or more is not False:
        raise Pending("search_incomplete")
    if items:
        item = unique(items)
        if not any(
            x.get("address", "").casefold() == config["email"].casefold()
            for x in (item.get("emails") or {}).values()
        ):
            raise Pending("ambiguous_contact")
        return "existing"
    return client.write(
        "write",
        {"addressBookId": book, "fullName": config["name"], "email": config["email"]},
    )


def readable_calendar(row):
    if "myRights" in row:
        rights = row["myRights"]
        return isinstance(rights, dict) and rights.get("mayReadItems") is True
    # sharedList checks mayReadItems before returning an opaque calendar handle.
    handle = row.get("id")
    return (
        isinstance(handle, str)
        and re.fullmatch(r"shared-[0-9a-f]{64}", handle) is not None
        and isinstance(row.get("isSubscribed"), bool)
    )


def calendar(client, config):
    rows = client.call("calendars", action="list")["items"]
    chosen = unique(
        [
            c["id"]
            for c in rows
            if c["name"] == config["calendar"] and readable_calendar(c)
        ]
    )
    return client.write("subscribe", {"calendarId": chosen})


def run(policy):
    if not policy.get("enabled"):
        return {"state": "paused"}
    client = Catalog(policy)
    states = {}
    if policy.get("apply"):
        client.enroll()
        states["grant"] = "approved"
    for key, fn in [("contact", contact), ("subscription", calendar)]:
        try:
            states[key] = fn(client, policy)
        except Pending as e:
            states[key] = str(e)
        except (KeyError, OSError, TypeError, ValueError, RuntimeError) as e:
            states[key] = type(e).__name__
    return states


if __name__ == "__main__":
    sys.path.insert(0, "/app")
    try:
        result = run(json.loads(Path(__file__).with_name("policy.json").read_text()))
    except (Pending, KeyError, OSError, TypeError, ValueError, RuntimeError) as exc:
        result = {"state": str(exc) if isinstance(exc, Pending) else type(exc).__name__}
    print(json.dumps(result))
    if any(
        v not in ("approved", "paused", "unchanged", "existing", "verified", "preview")
        for v in result.values()
    ):
        sys.exit(1)
