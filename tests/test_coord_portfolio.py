import json
from pathlib import Path
import sys
from threading import Lock
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
import coord_portfolio as p
sys.path.pop(0)


@pytest.mark.parametrize("selected", [[], ["example/unknown-product"]])
def test_dynamic_portfolio_and_no_rebilling(tmp_path, monkeypatch, selected):
    name = "example/unknown-product"
    row = dict(status='ok', records={"issues/1": {"digest":"old"}})
    snap = dict(observed_at='now', repos={p.scan.fingerprint(name):row})
    monkeypatch.setattr(p.scan, "inventory", lambda: [(name,True), ("elsewhere/private",False)])
    url = "https://github.com/" + name + "/issues/1"
    monkeypatch.setattr(p, "sample", lambda s, changed:[dict(title="A",url=url)])
    calls=[]
    def ask(prompt,schema,data):
        calls.append(data)
        if "catalog" in data:
            assert list(data["catalog"]) == [name]
            return dict(tokens=3,repositories=selected)
        return dict(tokens=5,summary="Defer",sources=[url,"invented"])
    monkeypatch.setattr(p.model, "_request", ask)
    def assess(notes):
        p.assess(snap, notes, tmp_path, Lock(), lambda: None)
    assess([])
    snap.update(observed_at="later")
    assess([])
    result=json.loads(next(tmp_path.glob("portfolio-*")).read_text())
    assert result["stage"] == "done" and result["tokens"] == (8 if selected else 3)
    assert result.get("sources",[]) == ([url] if selected else [])
    assert len(calls)==1+bool(selected)
    row["records"]["issues/1"]["digest"]="new"
    assess([])
    assess([dict(url=url,text="New message")])
    assert len(calls)==3*(1+bool(selected))


def test_untrusted_choice_cannot_expand_scope(tmp_path, monkeypatch):
    slug="a/repo"
    snap=dict(observed_at="now",repos={p.scan.fingerprint(slug):dict(status="ok",records={})})
    monkeypatch.setattr(p.scan,"inventory",lambda:[(slug,True)])
    monkeypatch.setattr(p.model,"_request",lambda *a:dict(tokens=1,repositories=["other/repo"]))
    monkeypatch.setattr(p,"sample",lambda s:pytest.fail("unauthorized read"))
    with pytest.raises(ValueError):
        p.assess(snap, [], tmp_path, Lock(), lambda:None)


def test_old_changed_issue_is_reachable_without_resending_unchanged_titles(monkeypatch):
    pages = []
    def query(slug, doc, **params):
        pages.append(params['cursor'])
        n = 123 if params['cursor'] is None else 1
        return dict(nameWithOwner=slug, isArchived=False, issues=dict(
            nodes=[dict(number=n, title='item', url=f'https://github.com/{slug}/issues/{n}')],
            pageInfo=dict(hasNextPage=n != 1, endCursor='next')))
    monkeypatch.setattr(p, 'query', query)
    assert [x['number'] for x in p.sample('a/b', {'issues/1'})] == [1]
    assert pages == [None, 'next']


def test_only_changed_repo_reaches_next_decision(tmp_path, monkeypatch):
    names = ['org/top', 'org/tail']
    rows = {p.scan.fingerprint(n):dict(status='ok', records={'issues/1':dict(digest='a')}) for n in names}
    monkeypatch.setattr(p.scan, 'inventory', lambda: [(n,True) for n in names])
    seen = []
    def ask(prompt, schema, data):
        seen.append(set(data['catalog']))
        return dict(tokens=5, repositories=[])
    monkeypatch.setattr(p.model, '_request', ask)
    snap = dict(observed_at='now', repos=rows)
    p.assess(snap, [], tmp_path, Lock(), lambda: None)
    rows[p.scan.fingerprint(names[-1])]['records']['issues/1']['digest']='b'
    p.assess(snap, [], tmp_path, Lock(), lambda: None)
    assert seen == [set(names), {names[-1]}]
