import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
    import coord_delivery as delivery
    body = "approved status"
    grant = dict(channel="a2a", target="centurion-zenith", event="release/1",
                 expires=4000000000, sha256=hashlib.sha256(body.encode()).hexdigest())
    return delivery, (tmp_path / "db", {"route": grant}, "route", grant["event"], body)


def test_parallel_restart(setup, monkeypatch):
    module, args = setup
    calls = []
    def send(*values):
        calls.append(values)
        return {"state": "submitted", "receipt": "ref"}
    monkeypatch.setattr(module, "_send", send)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: module.deliver(*args), range(12)))
    assert module.deliver(*args)["receipt"] == "ref"
    assert len(calls) == 1
    assert args[-1].encode() not in args[0].read_bytes()
    args[1]["route"]["target"] = "centurion-solaris"
    with pytest.raises(ValueError):
        module.deliver(*args)


def test_timeout(setup, monkeypatch):
    module, args = setup
    calls = []
    def send(*values):
        calls.append(values)
        raise TimeoutError("private")
    monkeypatch.setattr(module, "_send", send)
    for _ in range(2):
        assert module.deliver(*args) == {"state": "unknown"}
    assert len(calls) == 1


@pytest.mark.parametrize("field,value", [("channel","other"),("expires",1),("sha256","bad"),("event","bad")])
def test_denied(setup, field, value):
    module, args = setup
    args[1]["route"][field] = value
    with pytest.raises(PermissionError):
        module.deliver(*args)
    assert not args[0].exists()


def test_worker_scope(setup, monkeypatch):
    module, args = setup
    path, routes = args[:2]
    routes["route"].update(agent="centurion-solaris", body=args[-1])
    monkeypatch.setattr(module, "_send", lambda *args: {"state":"submitted"})
    assert module.process("centurion-zenith", path, routes) == {}
    assert not path.exists()
    assert module.process("centurion-solaris", path, routes) == {"route":"submitted"}
