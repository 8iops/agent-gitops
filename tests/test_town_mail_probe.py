import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "mail_probe", Path(__file__).resolve().parents[1] / "operations" / "rsi" / "mail_probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

ENV = {"MAIL_PROBE_ISSUER": "https://idp/auth/v1", "MAIL_PROBE_APIKEY": "k", "MAIL_PROBE_JMAP": "https://mail",
       "MAIL_PROBE_EMAIL": "p@x", "MAIL_PROBE_PASSWORD": "pw"}


class Fake:
    def __init__(self, revoked_status=401, token_status=200):
        self.revoked = False
        self.revoked_status = revoked_status
        self.token_status = token_status

    def call(self, method, url, headers=None, body=None):
        if url.endswith("grant_type=password"):
            return self.token_status, {"access_token": "t"}
        if "/logout" in url:
            self.revoked = True
            return 204, {}
        if url.endswith("/.well-known/jmap"):
            if self.revoked:
                return self.revoked_status, {}
            return 200, {"apiUrl": "https://mail/jmap", "primaryAccounts": {probe.MAIL: "a"}}
        name = body["methodCalls"][0][0]
        if name == "Mailbox/query":
            return 200, {"methodResponses": [["Mailbox/query", {"ids": ["d"]}, "m"], ["Identity/get", {"list": [{"id": "i"}]}, "i"]]}
        if name == "Email/set":
            return 200, {"methodResponses": [["Email/set", {"created": {"e": {}}}, "c"], ["EmailSubmission/set", {"created": {"s": {}}}, "s"]]}
        if name == "Email/query":
            return 200, {"methodResponses": [["Email/query", {"ids": ["sent", "inbox"]}, "q"]]}
        if name == "Calendar/get":
            return 200, {"methodResponses": [["Calendar/get", {"list": []}, "k"]]}
        raise AssertionError(name)


def test_full_flow_passes():
    steps = probe.run(ENV, Fake(), sleep=lambda s: None)
    assert [s["step"] for s in steps] == ["token", "session", "send", "receive", "calendar", "revoke"]
    assert all(s["ok"] for s in steps)


def test_token_still_accepted_after_logout_fails_revoke():
    steps = probe.run(ENV, Fake(revoked_status=200), sleep=lambda s: None)
    assert steps[-1] == {"step": "revoke", "ok": False}


def test_token_failure_stops_early():
    assert probe.run(ENV, Fake(token_status=400)) == [{"step": "token", "ok": False}]
