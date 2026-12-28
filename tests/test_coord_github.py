"""Offline GitHub App handoff contract."""
from pathlib import Path

import pytest


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
    import coord_github
    return coord_github


KEY = "a" * 64
BODY = "已确认资源归属，等待发布验证。"
TARGET = dict(repository="re8ch/Emprico", kind="pr", number=48)


class App:
    def __init__(self, target=TARGET, rid=1461281689):
        self.agent = "zenith"
        self.user = dict(id=368899384, type="Bot", login="zenith-of-8i[bot]")
        self.repo = dict(full_name=target["repository"], id=rid)
        root = "/repos/" + target["repository"]
        if rid != 1435935941:
            self.scope, self.root = "re8ch/id-" + str(rid), root
        self.base = root
        self.path = root + "/issues/48"
        self.web = "https://github.com/" + target["repository"]
        self.thread = dict(number=48, state="open", locked=False)
        if target["kind"] == "pr":
            self.web += "/pull/48"
            self.thread.update(pull_request={})
        else:
            self.web += "/issues/48"
        self.thread.update(html_url=self.web)
        self.rows = []
        self.posts = 0
        self.override = {}

    def __call__(self, method, path, data):
        if method == "POST":
            self.posts += 1
            assert path == self.path + "/comments" and set(data) == {"body"}
            row = dict(id=17, body=data["body"], issue_url="https://api.github.com" + self.path,
                       html_url=self.web + "#issuecomment-17",
                       user=dict(self.user))
            self.rows.append(row)
            return row
        assert method == "GET" and data is None
        if path == self.base:
            return self.repo
        if path == self.path:
            return self.thread
        if path == self.base + "/issues/comments/17":
            return {**self.rows[-1], **self.override}
        prefix = self.path + "/comments?per_page=100&page="
        assert path.startswith(prefix)
        end = int(path[len(prefix):]) * 100
        return self.rows[end-100:end]


@pytest.mark.parametrize("slug,rid,kind", [
    ("8iops/agent-gitops", 1435935941, "issue"),
    ("re8ch/Emprico", 1461281689, "pr"),
    ("re8ch/user-hub", 1386797500, "issue"),
    ("re8ch/comfy-cloud", 1427102412, "pr"),
])
def test_first_delivery_and_replay(adapter, slug, rid, kind):
    target = dict(TARGET, repository=slug, kind=kind)
    app = App(target, rid)
    app.rows = [dict(body=KEY)] * 100
    receipt = adapter.send(app, target, BODY, KEY)
    assert receipt == dict(id=17, url=app.web + "#issuecomment-17", request_key=KEY, replayed=False)
    assert app.rows[-1]["body"] == f"<!-- 8i-coordinator-v1:{KEY} -->\n{BODY}"
    assert adapter.send(app, target, BODY, KEY) == dict(receipt, replayed=True)
    assert app.posts == 1


@pytest.mark.parametrize("patch", [
    dict(repository="re8ch/service-backend"), dict(repository="re8ch/user-hub"),
    dict(repository="re8ch/Emprico/../x"), dict(token="ignored"), dict(url="https://example.com"),
    dict(number=True), dict(number=0), dict(kind="issue"), dict(kind="discussion"),
])
def test_denied_targets(adapter, patch):
    app = App()
    with pytest.raises(ValueError):
        adapter.send(app, dict(TARGET, **patch), BODY, KEY)
    assert not app.posts


@pytest.mark.parametrize("body,key", [("<!-- injected -->", KEY), ("token=example", KEY),
                                      (BODY, KEY.upper()), (BODY, KEY + "1")])
def test_invalid_message(adapter, body, key):
    with pytest.raises(ValueError):
        adapter.send(App(), TARGET, body, key)


@pytest.mark.parametrize("failure", ["repo", "locked", "closed", "limit"])
def test_unverified_thread(adapter, failure):
    app = App()
    if failure == "repo":
        app.repo["id"] += 1
    elif failure == "locked":
        app.thread["locked"] = True
    elif failure == "closed":
        app.thread["state"] = "closed"
    else:
        app.rows = [dict(body="other")] * 1000
    with pytest.raises(ValueError):
        adapter.send(app, TARGET, BODY, KEY)
    assert not app.posts


@pytest.mark.parametrize("change", [
    dict(user=dict(id=1, login="zenith-of-8i[bot]", type="Bot")),
    dict(user=dict(id=368899376, login="solaris-of-8i[bot]", type="Bot")), dict(issue_url="wrong"),
    dict(html_url="wrong"), dict(body="edited"), dict(id=True),
])
def test_untrusted_readback_and_reconciliation(adapter, change):
    app = App()
    app.override = change
    with pytest.raises(ValueError):
        adapter.send(app, TARGET, BODY, KEY)
    app.override = {}
    assert adapter.send(app, TARGET, BODY, KEY)["replayed"]
    assert app.posts == 1


@pytest.mark.parametrize("collision", ["edited", "impersonation", "duplicate"])
def test_marker_conflict(adapter, collision):
    app = App()
    adapter.send(app, TARGET, BODY, KEY)
    if collision == "edited":
        app.rows[0]["body"] += "!"
    elif collision == "impersonation":
        app.rows[0]["user"]["id"] += 1
    else:
        app.rows *= 2
    with pytest.raises(ValueError):
        adapter.send(app, TARGET, BODY, KEY)
    assert app.posts == 1


def test_cross_agent_replay_is_not_a_receipt(adapter):
    app = App()
    app.agent = "solaris"
    app.user = dict(id=368899376, type="Bot", login="solaris-of-8i[bot]")
    adapter.send(app, TARGET, BODY, KEY)
    app.agent = "zenith"
    with pytest.raises(ValueError):
        adapter.send(app, TARGET, BODY, KEY)
    assert app.posts == 1


def test_missing_agent_never_posts(adapter):
    app = App()
    del app.agent
    with pytest.raises(ValueError):
        adapter.send(app, TARGET, BODY, KEY)
    assert app.posts == 0
