"""Cross-repository code tree: public data only, bounded, and never a reason to pay."""
import base64
import importlib.util
import json
from pathlib import Path
import sys
from threading import Lock
from unittest.mock import Mock

import pytest

from test_owner_chat import owner_multi, repo, w  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime/agent-town'))
try:
    import coord_delta  # noqa: F401
    import coord_tree
finally:
    sys.path.pop(0)
spec = importlib.util.spec_from_file_location('code_tree', ROOT / 'operations/progress/code_tree.py')
code_tree = importlib.util.module_from_spec(spec)
spec.loader.exec_module(code_tree)

NOW = 1798797600  # 2027-01-01T10:00:00Z
STAMP = '2027-01-01T09:30:00Z'


def pr(slug, number, at, title='Change', body=''):
    return dict(repo=slug, number=number, at=at, title=title, body=body)


def test_tree_links_public_repositories_and_drops_private_ones():
    rows = [
        pr('re8ch/service-backend', 5995, '2026-12-27T20:37:00Z', '注册离线宣发插件',
           'needs re8ch/tools#256, https://github.com/8iops/agent-gitops/pull/7 and re8ch/cloud-functions#9'),
        pr('re8ch/tools', 256, '2026-12-27T19:49:00Z', 'Publish executor'),
        pr('re8ch/tools', 257, '2026-12-27T19:50:00Z', 'Follow re8ch/cloud-functions#9'),
        pr('re8ch/cloud-functions', 9, '2026-12-27T19:51:00Z', 'Hidden work'),
        pr('re8ch/tools', 258, '2026-12-27T19:52:00Z', 'Leak ghp_abcdefghijklmnop'),
    ]
    items = code_tree.build(rows, ['re8ch/service-backend', 're8ch/tools', '8iops/agent-gitops'])
    assert code_tree.text(items, 9999).splitlines() == [
        '2026-12-27',
        '20:37 ◆ re8ch/service-backend#5995 注册离线宣发插件',
        '      ├─ re8ch/tools#256',
        '      └─ 8iops/agent-gitops#7',
        '19:49 ◆ re8ch/tools#256 Publish executor',
    ]
    assert 'cloud-functions' not in code_tree.page(items, STAMP, 3)


def test_rollouts_collapse_and_text_is_bounded():
    public = [f'o/r{n}' for n in range(30)]
    rows = [pr(s, 1, '2026-12-27T20:00:00Z', 'Sync rules') for s in public]
    items = code_tree.build(rows, public)
    assert '(+29 repos)' in code_tree.text(items, 9999) and len(code_tree.groups(items)) == 1
    many = code_tree.build([pr('o/r1', n, f'2026-12-27T{n % 24:02}:00:00Z', f'标题 {n}') for n in range(1, 500)], public)
    quiet = code_tree.build([pr('o/r2', 1, '2026-12-20T00:00:00Z', 'Quiet')], public)
    brief = code_tree.text(code_tree.spread(many + quiet, 3), 1000)
    assert brief.count('o/r1#') == 3 and 'Quiet' in brief
    short = code_tree.text(many, 1000)
    assert len(short.encode()) <= 1000 and short.splitlines()[1].startswith('23:00')


def published(text='2026-12-27\n20:37 ◆ o/r#1 Done', stamp=STAMP):
    raw = json.dumps(dict(generatedAt=stamp, text=text, byRepository={'o/r': 'own'})).encode()
    return dict(encoding='base64', size=len(raw), content=base64.encodebytes(raw).decode())


def test_cache_survives_failures_and_expires(tmp_path):
    api = Mock(return_value=published())
    assert coord_tree.progress(tmp_path, now=NOW) == {}
    coord_tree.refresh(api, tmp_path)
    coord_tree.refresh(api, tmp_path)
    assert api.call_count == 1
    assert coord_tree.progress(tmp_path, 'O/R', NOW)['progress']['here'] == 'own'
    assert 'here' not in coord_tree.progress(tmp_path, 'o/other', NOW)['progress']
    assert 'o/r#1' in coord_tree.progress(tmp_path, now=NOW)['progress']['everywhere']
    later = 10 ** 11
    for bad in (published('x' * 9000), published('token = "abc"'), published(stamp='never')):
        with pytest.raises(ValueError):
            coord_tree.refresh(Mock(return_value=bad), tmp_path, later)
    assert 'o/r#1' in coord_tree.progress(tmp_path, now=NOW)['progress']['everywhere']
    assert coord_tree.progress(tmp_path, now=NOW + 86400) == {}


def test_choice_and_chat_read_the_tree_but_a_new_tree_buys_nothing(repo, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv('CENTURION_DAILY_CHATS', '1')
    tree = dict(progress='first')
    monkeypatch.setattr(coord_tree, 'progress', lambda home, repository=None: dict(tree))
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    assert [c.args[2]['progress'] for c in repo.turn.call_args_list] == ['first', 'first']
    tree['progress'] = 'second'
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    assert repo.turn.call_count == 2


def test_turns_are_unchanged_without_a_tree(repo, tmp_path):  # noqa: F811
    w.discover(repo, 'aurora', Lock(), Mock(), tmp_path)
    instruction, _, data = repo.turn.call_args.args
    assert instruction.startswith('Read the conversations') and 'progress' not in data
