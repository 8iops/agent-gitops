#!/usr/bin/env python3
"""End-to-end mail probe: an agent uses Atlantic mail with a re8ch-identity token.

Steps, each recorded as ok/failed with no content, address or URL:
  token     password grant at the re8ch-identity issuer
  session   JMAP session with that bearer
  send      Email/set + EmailSubmission/set to the probe's own address
  receive   Email/query finds the message by its random subject
  calendar  Calendar/get succeeds
  revoke    logout, then the old token is refused by JMAP

Inputs (environment): MAIL_PROBE_ISSUER, MAIL_PROBE_APIKEY, MAIL_PROBE_JMAP,
MAIL_PROBE_EMAIL, MAIL_PROBE_PASSWORD. The first three are repository
variables, the last two environment secrets.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

SCHEMA = "rsi.8iops.dev/mail-probe-record/v1alpha1"
CORE = "urn:ietf:params:jmap:core"
MAIL = "urn:ietf:params:jmap:mail"
SUBMIT = "urn:ietf:params:jmap:submission"
CAL = "urn:ietf:params:jmap:calendars"


class Http:
    def call(self, method, url, headers=None, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", "User-Agent": "town-mail-probe", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            return e.code, {}


def run(env, http, sleep=time.sleep, polls=10) -> list[dict]:
    steps = []

    def step(name, ok):
        steps.append({"step": name, "ok": bool(ok)})
        return ok

    issuer = env["MAIL_PROBE_ISSUER"].rstrip("/")
    s, tok = http.call("POST", f"{issuer}/token?grant_type=password", {"apikey": env["MAIL_PROBE_APIKEY"]},
                       {"email": env["MAIL_PROBE_EMAIL"], "password": env["MAIL_PROBE_PASSWORD"]})
    if not step("token", s == 200 and tok.get("access_token")):
        return steps
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    s, sess = http.call("GET", env["MAIL_PROBE_JMAP"].rstrip("/") + "/.well-known/jmap", auth)
    if not step("session", s == 200 and sess.get("apiUrl")):
        return steps
    api = sess["apiUrl"]
    acct = sess.get("primaryAccounts", {}).get(MAIL)

    def jmap(using, calls):
        return http.call("POST", api, auth, {"using": using, "methodCalls": calls})

    subject = f"town-probe-{uuid.uuid4().hex}"
    me = env["MAIL_PROBE_EMAIL"]
    s, r = jmap([CORE, MAIL, SUBMIT], [
        ["Mailbox/query", {"accountId": acct, "filter": {"role": "drafts"}}, "m"],
        ["Identity/get", {"accountId": acct}, "i"],
    ])
    try:
        drafts = r["methodResponses"][0][1]["ids"][0]
        ident = r["methodResponses"][1][1]["list"][0]["id"]
    except (KeyError, IndexError, TypeError):
        step("send", False)
        return steps
    s, r = jmap([CORE, MAIL, SUBMIT], [
        ["Email/set", {"accountId": acct, "create": {"e": {
            "mailboxIds": {drafts: True}, "from": [{"email": me}], "to": [{"email": me}], "subject": subject,
            "bodyValues": {"b": {"value": "town mail probe"}}, "textBody": [{"partId": "b", "type": "text/plain"}]}}}, "c"],
        ["EmailSubmission/set", {"accountId": acct, "create": {"s": {"identityId": ident, "emailId": "#e"}}}, "s"],
    ])
    sent = s == 200 and all("notCreated" not in (m[1] or {}) or not m[1]["notCreated"] for m in r.get("methodResponses", []))
    if not step("send", sent):
        return steps
    found = False
    for _ in range(polls):
        s, r = jmap([CORE, MAIL], [["Email/query", {"accountId": acct, "filter": {"subject": subject}}, "q"]])
        ids = (r.get("methodResponses") or [[None, {}]])[0][1].get("ids", []) if s == 200 else []
        if len(ids) >= 2 or (ids and polls == 1):
            found = True
            break
        sleep(6)
    step("receive", found)
    cal_acct = sess.get("primaryAccounts", {}).get(CAL, acct)
    s, r = jmap([CORE, CAL], [["Calendar/get", {"accountId": cal_acct}, "k"]])
    step("calendar", s == 200 and r.get("methodResponses", [[None]])[0][0] == "Calendar/get")
    http.call("POST", f"{issuer}/logout?scope=global", {**auth, "apikey": env["MAIL_PROBE_APIKEY"]})
    s, _ = http.call("GET", env["MAIL_PROBE_JMAP"].rstrip("/") + "/.well-known/jmap", auth)
    step("revoke", s in (401, 403))
    return steps


def summary(path: str) -> str:
    rows = [json.loads(l) for l in open(path) if l.strip()]
    return "\n".join(["## Mail end to end", "", "| Step | OK |", "| --- | --- |"] +
                     [f"| {r['step']} | {'yes' if r['ok'] else 'no'} |" for r in rows]) + "\n"


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--summary":
        print(summary(sys.argv[2]))
        return 0
    needed = ["MAIL_PROBE_ISSUER", "MAIL_PROBE_APIKEY", "MAIL_PROBE_JMAP", "MAIL_PROBE_EMAIL", "MAIL_PROBE_PASSWORD"]
    day = dt.datetime.now(dt.timezone.utc).date().isoformat()
    if any(not os.environ.get(k) for k in needed):
        steps = [{"step": "config", "ok": False}]
    else:
        steps = run(os.environ, Http())
    for s in steps:
        print(json.dumps({"schema": SCHEMA, "day": day, "party": "atlantic", "capability": "mail",
                          "via": "re8ch-identity", **s}, sort_keys=True))
    return 0 if steps and all(s["ok"] for s in steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
