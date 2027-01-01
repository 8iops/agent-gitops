from dataclasses import replace
import io
from urllib.error import HTTPError, URLError
from unittest.mock import Mock

import pytest

from product.github_apps import installer
from product.github_apps.installer import CATALOG, Grant, transition


@pytest.fixture(autouse=True)
def registered_agent(monkeypatch):
    monkeypatch.setitem(CATALOG["apps"], "worker", {"id": 17, "permissions": permissions})


grant = Grant("consumer", 9, "worker", 17, "client", ("service",), "read", "enterprise")
orgs = [{"id": 9, "login": "consumer"}]
permissions = {"metadata": "read", "issues": "read"}
app = {"id": 17, "client_id": "client", "permissions": permissions,
       "events": [], "owner": {"login": "8iops"}}
installed = {"id": 21, "app_slug": "worker", "permissions": permissions,
             "repository_selection": "selected"}


def test_standalone_never_writes():
    api = Mock()
    for action in ("join", "leave"):
        result = transition(replace(grant, enterprise=None), action, api, 21)
        assert result["status"] == "owner_action_required"
    api.assert_not_called()


def test_join_selected_only():
    api = Mock(side_effect=[orgs, [], app, {"app_id": 17, "id": 21, "account": {"id": 9}},
                            [{"value": installed}]])
    assert transition(grant, "join", api)["installation_id"] == 21
    assert api.call_args_list[3].args == (
        "POST", "/enterprises/enterprise/apps/organizations/consumer/installations",
        {"client_id": "client", "repository_selection": "selected", "repositories": ["service"]})


def test_existing_installation_no_upgrade():
    api = Mock(side_effect=[orgs, [installed]])
    assert transition(grant, "join", api)["installation_id"] == 21
    assert api.call_count == 2


@pytest.mark.parametrize("responses", [
    [[]], [orgs, [dict(installed, repository_selection="all")]],
    [orgs, [], dict(app, permissions={"issues": "write"})],
    [orgs, [dict(installed, suspended_at="suspended")]],
])
def test_scope_mismatch(responses):
    api = Mock(side_effect=responses)
    with pytest.raises(ValueError):
        transition(grant, "join", api)
    assert all(c.args[0] == "GET" for c in api.call_args_list)


def test_pinned_removal():
    with pytest.raises(ValueError):
        transition(grant, "leave", Mock(side_effect=[orgs, [installed]]), 22)
    api = Mock(side_effect=[orgs, [installed], None, []])
    assert transition(grant, "leave", api, 21) == {"status": "absent"}
    assert api.call_args_list[2].args == (
        "DELETE", "/enterprises/enterprise/apps/organizations/consumer/installations/21", None)


def test_discover_existing_provider_without_binding():
    from product.github_apps.discover import discover

    row = dict(installed, app_id=17, target_type="Organization", account={"login": "consumer"},
               events=["issues", "pull_request"], suspended_at=None,
               permissions={"issues": "write", "administration": "read"})
    read = Mock(return_value={"total_count": 1, "installations": [row]})
    assert discover("consumer", read)[0]["candidates"] == [
        "event:issues", "event:pull_request", "write:issues", "read:branch_policy"]
    read.assert_called_once_with("orgs/consumer/installations?per_page=100&page=1")
    row["suspended_at"] = "suspended"
    assert not discover("consumer", read)[0]["candidates"]
    with pytest.raises(ValueError):
        discover("foreign", read)
    assert discover("new", lambda _: {"total_count": 0, "installations": []}) == []


def test_unknown_agent_never_mutates():
    api = Mock()
    with pytest.raises(ValueError):
        transition(replace(grant, slug="unrelated"), "leave", api, 21)
    api.assert_not_called()


def test_replace_with_exact_readback():
    pinned = dict(installed, app_id=17)
    old = [{"id": 4, "full_name": "consumer/old"}]
    new = [{"id": 5, "full_name": "consumer/service"}]
    api = Mock(side_effect=[orgs, [pinned], old, old + new, [], [], [], new, [pinned]])
    result = transition(grant, "repositories", api, 21, previous={"old": 4}, desired={"service": 5})
    assert result["status"] == "verified"
    assert [(c.args[1].split("/")[-1], c.args[2]) for c in api.call_args_list if c.args[0] == "PATCH"] == [
        ("remove", {"repositories": ["old"]}), ("add", {"repositories": ["service"]})]


def test_refuse_stale_or_unverified_repository_grants():
    pinned = dict(installed, client_id="client")
    old = [{"id": 4, "full_name": "consumer/old"}]
    new = [{"id": 5, "full_name": "consumer/service"}]
    for sequence in ([orgs, [installed]], [orgs, [pinned], []], [orgs, [pinned], old, old]):
        api = Mock(side_effect=sequence)
        with pytest.raises(ValueError):
            transition(grant, "repositories", api, 21, previous={"old": 4}, desired={"service": 5})
        assert all(c.args[0] == "GET" for c in api.call_args_list)
    api = Mock(side_effect=[orgs, [pinned], old, new, [], old])
    with pytest.raises(ValueError):
        transition(grant, "repositories", api, 21, previous={"old": 4}, desired={"service": 5})
    assert api.call_args_list[-2].args[1].endswith("/remove")


def test_standalone_repository_change_is_owner_only():
    api = Mock()
    result = transition(replace(grant, enterprise=None), "repositories", api, 21)
    assert result["status"] == "owner_action_required"
    api.assert_not_called()


def test_repeated_repository_request_reads_only():
    pinned = dict(installed, app_id=17)
    new = [{"id": 5, "full_name": "consumer/service"}]
    api = Mock(side_effect=[orgs, [pinned], new, [pinned]])
    assert transition(grant, "repositories", api, 21, previous={"old": 4},
                      desired={"service": 5})["status"] == "verified"
    assert all(c.args[0] == "GET" for c in api.call_args_list)


def test_member_write_never_allowed(monkeypatch):
    monkeypatch.setitem(CATALOG["apps"]["worker"]["permissions"], "members", "write")
    with pytest.raises(ValueError):
        transition(replace(grant, approved_permissions=(("members", "write"),)), "join", Mock())


@pytest.fixture
def link(monkeypatch):
    opener, waits = Mock(), []
    monkeypatch.setattr(installer, "build_opener", lambda *_: opener)
    monkeypatch.setattr(installer.time, "sleep", waits.append)
    return opener.open, waits


def answer(body=b'{"ok": true}', status=200):
    reply = Mock(status=status, read=io.BytesIO(body).read)
    reply.__enter__ = lambda self: self
    reply.__exit__ = lambda *_: False
    return reply


TOKEN = "/app/installations/7/access_tokens"


@pytest.mark.parametrize("method,path", [("GET", "/repos/a/b"), ("POST", TOKEN), ("DELETE", "/installation/token")])
def test_a_lost_connection_is_tried_again(link, method, path):
    send, waits = link
    send.side_effect = [URLError("lost"), ConnectionResetError(), answer()]
    assert installer.github_api("t")(method, path, None) == {"ok": True}
    assert waits == [1, 3]
    send.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        installer.github_api("t")(method, path, None)
    assert send.call_count == 6


@pytest.mark.parametrize("method,path", [
    ("POST", "/repos/a/b/issues/1/comments"), ("POST", "/graphql"), ("PATCH", "/repos/a/b/issues/1"),
    ("DELETE", "/repos/a/b/git/refs/heads/x"), ("POST", "/repos/a/b" + TOKEN)])
def test_a_write_is_never_repeated(link, method, path):
    send, waits = link
    send.side_effect = URLError("lost")
    with pytest.raises(URLError):
        installer.github_api("t")(method, path, {})
    assert send.call_count == 1 and not waits


def test_an_answer_from_github_is_final(link):
    send, waits = link
    send.side_effect = HTTPError("u", 403, "no", {}, None)
    with pytest.raises(RuntimeError, match="403"):
        installer.github_api("t")("GET", "/repos/a/b", None)
    assert send.call_count == 1 and not waits
