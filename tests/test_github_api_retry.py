"""A dropped connection repeats a read and never a write."""
import io
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError

import pytest

from product.github_apps import installer


class Reply(io.BytesIO):
    status = 200


def api(monkeypatch, *answers):
    sent, answers = [], list(answers)

    class Opener:
        def open(self, request, timeout):
            sent.append(request.get_method())
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(installer, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(installer.time, "sleep", lambda _: None)
    return installer.github_api("token"), sent


def test_read_survives_two_dropped_connections(monkeypatch):
    call, sent = api(monkeypatch, URLError("EOF"), IncompleteRead(b""), Reply(b'{"ok": 1}'))
    assert call("GET", "/x", None) == {"ok": 1}
    assert len(sent) == 3


def test_read_gives_up_after_three(monkeypatch):
    call, sent = api(monkeypatch, *[TimeoutError()] * 4)
    with pytest.raises(TimeoutError):
        call("GET", "/x", None)
    assert len(sent) == 3


@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
def test_write_is_sent_once(monkeypatch, method):
    call, sent = api(monkeypatch, URLError("EOF"), Reply(b"{}"))
    with pytest.raises(URLError):
        call(method, "/x", {})
    assert sent == [method]


def test_http_answer_is_final(monkeypatch):
    call, sent = api(monkeypatch, HTTPError("u", 404, "no", {}, None), Reply(b"{}"))
    with pytest.raises(RuntimeError, match="404"):
        call("GET", "/x", None)
    assert sent == ["GET"]


@pytest.mark.parametrize("method,path", [
    ("POST", "/app/installations/7/access_tokens"), ("DELETE", "/installation/token")])
def test_token_request_is_sent_again(monkeypatch, method, path):
    call, sent = api(monkeypatch, URLError("EOF"), Reply(b'{"ok": 1}'))
    assert call(method, path, {}) == {"ok": 1}
    assert len(sent) == 2


@pytest.mark.parametrize("path", ["/graphql", "/repos/a/b/app/installations/7/access_tokens"])
def test_other_posts_are_sent_once(monkeypatch, path):
    call, sent = api(monkeypatch, URLError("EOF"), Reply(b"{}"))
    with pytest.raises(URLError):
        call("POST", path, {})
    assert len(sent) == 1
