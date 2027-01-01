import copy
import importlib.util
import io
from pathlib import Path
import tarfile

import pytest

spec = importlib.util.spec_from_file_location(
    "python_layer", Path(__file__).parents[1] / "operations/agent-town/python_layer.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
BRIDGE = p.ROOT + "bridge.py"
COPY = f"COPY {BRIDGE} /app/bridge.py\n"
BASE = "FROM base\nRUN install\n" + COPY + "COPY --from=build /probe /probe\nENTRYPOINT x\n"


def blob(text):
    return "100644", text.encode()


@pytest.fixture
def pair(monkeypatch):
    old = {p.DOCKERFILE: blob(BASE), BRIDGE: blob("import json"), p.ROOT + "unused.py": blob("pass")}
    monkeypatch.setattr(p, "RECIPE", p.sha(old[p.DOCKERFILE][1])[7:])
    return old, {**old, BRIDGE: blob("import time")}


def test_exact_layer(pair):
    old, new = pair
    new[p.DOCKERFILE] = blob(BASE.replace(COPY, COPY + "COPY runtime/agent-town/native/worker.py /app/\n"))
    new[p.ROOT + "native/worker.py"] = blob("import bridge")
    payload, receipt = p.layer(old, new)
    assert payload == p.layer(old, new)[0]
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        assert tar.getnames() == ["app/bridge.py", "app/worker.py"]
        for item, path in zip(tar, sorted(receipt)):
            assert item.isfile() and item.uid == item.gid == item.mtime == 0 and item.mode == 0o644
            assert tar.extractfile(item).read() == new[path][1]
            assert receipt[path] == p.sha(new[path][1])


@pytest.mark.parametrize("path", [
    p.ROOT + "official-cli.json", p.ROOT + "tool-probe/go.mod", "product/github_apps/catalog.json",
    ".dockerignore", p.ROOT + "unused.py", p.ROOT + "8i-github",
])
def test_dependency(pair, path):
    old, new = pair
    with pytest.raises(ValueError):
        p.layer(old, {**new, path: blob("change")})


@pytest.mark.parametrize("recipe", [
    BASE.replace("install", "other"), BASE.replace("ENTRYPOINT x", "ENTRYPOINT y"),
    BASE.replace("/app/", "/other/"), BASE.replace(COPY, ""), BASE + COPY,
    BASE.replace(COPY, COPY * 2), BASE.replace(COPY, COPY + "COPY runtime/agent-town/unused.py /app/\n"),
])
def test_recipe(pair, recipe):
    old, new = pair
    with pytest.raises(ValueError):
        p.layer(old, {**new, p.DOCKERFILE: blob(recipe)})


@pytest.mark.parametrize("source", [
    ("120000", b"target"), ("100755", b"pass"), blob("import missing_dependency"), blob("import json"),
])
def test_input(pair, source):
    old, new = pair
    with pytest.raises(ValueError):
        p.layer(old, {**new, BRIDGE: source})


def test_inheritance():
    original = {"layers": [1, 2], "mediaType": "oci"}
    result = dict(original, layers=[1, 2, 3])
    config = {"os": "linux", "architecture": "amd64", "config": {"Entrypoint": ["bridge"]},
              "rootfs": {"type": "layers", "diff_ids": ["a", "b"]}}
    child = copy.deepcopy(config)
    child["rootfs"]["diff_ids"].append(p.sha(b"tar"))
    p.verify(original, result, config, child, b"tar")
    with pytest.raises(ValueError):
        p.verify(original, dict(result, layers=[2, 1, 3]), config, child, b"tar")
    with pytest.raises(ValueError):
        p.verify(original, result, config, child, b"extra")
    with pytest.raises(ValueError):
        p.verify(original, result, config, dict(child, config={}), b"tar")


def test_app_and_coord_delta(monkeypatch):
    github = p.APPS + "centurion.py"
    peer = p.APPS + "owner_links.py"
    coord = p.ROOT + "coord_github.py"
    prefix = f"COPY {github} {p.APPS}catalog.json /app/{p.APPS}\nCOPY {p.ROOT}coord_*.py /app/\nRUN check\n"
    recipe = BASE.replace(COPY, prefix + COPY)
    old = {p.DOCKERFILE: blob(recipe), BRIDGE: blob("pass"), github: blob("pass"),
           coord: blob("pass"), p.APPS + "catalog.json": blob("{}")}
    monkeypatch.setattr(p, "RECIPE", p.sha(old[p.DOCKERFILE][1])[7:])
    updated = recipe.replace(prefix, f"COPY {peer} /app/{p.APPS}\n" + prefix)
    new = {**old, p.DOCKERFILE: blob(updated), github: blob("from .owner_links import x"),
           peer: blob("x=1"), coord: blob("import json")}
    payload, _ = p.layer(old, new)
    with tarfile.open(fileobj=io.BytesIO(payload)) as tar:
        assert set(tar.getnames()) == {"app/" + github,"app/" + peer,"app/coord_github.py"}
    for key, change in [(github,"from .missing import x"), (p.APPS+"catalog.json","other"),
                        (p.DOCKERFILE,updated.replace("/app/product/", "/else/product/")),
                        (p.DOCKERFILE,updated.replace("RUN check", "RUN unsafe"))]:
        with pytest.raises(ValueError):
            p.layer(old,{**new,key:blob(change)})


def test_readme_is_not_an_image_input(pair):
    old, new = pair
    readme = p.ROOT + "README.md"
    payload, sources = p.layer({**old, readme: blob("a")}, {**new, readme: blob("b")})
    assert (payload, sources) == p.layer(old, new) and readme not in sources
    with pytest.raises(ValueError):
        p.layer({**old, readme: blob("a")}, {**old, readme: blob("b")})
    copied = new[p.DOCKERFILE][1].decode() + "COPY runtime/agent-town/README.md /app/\n"
    with pytest.raises(ValueError):
        p.layer({**old, readme: blob("a")}, {**new, p.DOCKERFILE: blob(copied), readme: blob("b")})


def test_only_an_inherited_relative_import_may_miss_from_the_image(monkeypatch):
    source = p.APPS + "a.py"
    recipe = BASE.replace(COPY, COPY + f"COPY {source} /app/{p.APPS}\n")
    old = {p.DOCKERFILE: blob(recipe), BRIDGE: blob("pass"), source: blob("def f():\n from .lazy import x")}
    monkeypatch.setattr(p, "RECIPE", p.sha(old[p.DOCKERFILE][1])[7:])
    assert p.layer(old, {**old, source: blob("def f():\n from .lazy import x\ny = 1")})
    with pytest.raises(ValueError):
        p.layer(old, {**old, source: blob("from .other import x")})
