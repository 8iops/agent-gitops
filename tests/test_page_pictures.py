"""Pictures of public pages. The browser is not started here."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'operations/pictures'))
try:
    import pictures as p
finally:
    sys.path.pop(0)

NOW = datetime(2027, 1, 1, 5, 41, tzinfo=timezone.utc)


def test_only_public_pages():
    assert p.address('https://8i.fyi') == p.address(' https://8i.fyi/ ') == 'https://8i.fyi/'
    for bad in ('', None, 'http://8i.fyi', 'https://10.0.0.1/', 'https://localhost/', 'https://a.example:8443/',
                'https://u:p@a.example/', 'https://a.example/?k=1', 'https://github.com/8iops'):
        assert p.address(bad) is None, bad


def test_a_sign_in_page_is_not_a_product_page():
    assert p.public('https://srn.observer/') and p.public('https://8i.fyi/authors/')
    for url in ('https://auth.re8ch.com/', 'https://a.example/login', 'https://a.example/sign-in/x', 'https://a.example/?next=1'):
        assert not p.public(url), url


def test_sites_join_repositories_of_one_page(monkeypatch):
    monkeypatch.setattr(p.code_tree, 'api', lambda path: dict(blog='https://8i.fyi'))
    row = dict(private=False, archived=False, fork=False)
    monkeypatch.setattr(p.code_tree, 'pages', lambda path: [
        dict(row, full_name='8iops/a', homepage='https://8i.fyi/'), dict(row, full_name='8iops/b', homepage=None),
        dict(row, full_name='8iops/c', homepage='https://c.example', private=True)])
    assert p.sites(['8iops']) == {'https://8i.fyi/': ['8iops/.github', '8iops/a']}


def test_index_keeps_what_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'difference', lambda a, b: 0.0 if a == b else 0.5)
    look = dict(picture=b'one')
    shoot = lambda url, device: look['picture']
    assert p.run(tmp_path, NOW, {'https://8i.fyi/': ['8iops/a']}, shoot) == 2
    assert p.run(tmp_path, NOW.replace(day=2), {'https://8i.fyi/': ['8iops/a']}, shoot) == 0
    look['picture'] = b'two'
    assert p.run(tmp_path, NOW.replace(day=3), {'https://8i.fyi/': ['8iops/a']}, shoot) == 2
    shots = json.loads((tmp_path / 'index.json').read_text())['pages'][0]['shots']['phone']
    assert [s['path'] for s in shots] == ['8i-fyi/2027-01-03-0541-phone.jpg', '8i-fyi/2027-01-01-0541-phone.jpg']
    assert all((tmp_path / s['path']).exists() for s in shots)

    def broken(url, device):
        raise ValueError('answered 503')
    assert p.run(tmp_path, NOW.replace(day=4), {'https://8i.fyi/': ['8iops/a']}, broken) == 0
    assert json.loads((tmp_path / 'index.json').read_text())['pages'][0]['shots']['phone'] == shots


def test_difference_ignores_small_noise():
    image = pytest.importorskip('PIL.Image')
    import io

    def jpeg(color, box=None):
        out, page = io.BytesIO(), image.new('RGB', (400, 400), 'white')
        if box:
            page.paste(color, box)
        page.save(out, 'JPEG', quality=70)
        return out.getvalue()
    assert p.difference(jpeg('white'), jpeg('white')) == 0
    assert p.difference(jpeg('white'), jpeg('black', (0, 0, 200, 200))) > 0.2
