import importlib.util
from pathlib import Path
import re
import shutil
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('centurion_pages', ROOT / 'operations/centurion/render_pages.py')
pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pages)


def test_every_agent_has_a_page_in_both_languages(tmp_path):
    shutil.copy(ROOT / 'site/sitemap.xml', tmp_path)
    pages.render(tmp_path)
    pages.render(tmp_path)
    locations = [node.text for node in ElementTree.parse(tmp_path / 'sitemap.xml').getroot().iter() if node.tag.endswith('loc')]
    assert len(locations) == len(set(locations)) == 1 + 2 * (1 + len(pages.AGENTS))
    for url in locations[1:]:
        html = (tmp_path / url.removeprefix(pages.BASE + '/') / 'index.html').read_text()
        assert f'<link rel="canonical" href="{url}">' in html
        # Status is read at view time; a page must never claim it on its own.
        assert 'data-state=' not in html
        for link in re.findall(r'(?:href|src)="(/(?:zh-CN/)?centurion/[^"]+)"', html):
            if link.endswith(('.css', '.js')):
                assert (ROOT / 'site' / link.lstrip('/')).is_file()
            else:
                target = tmp_path / link.lstrip('/')
                assert (target / 'index.html').is_file() if link.endswith('/') else target.is_file()


def test_roster_matches_the_public_presence_roster():
    source = (ROOT / 'town/presence/worker/src/index.js').read_text()
    roster = re.findall(r"\['centurion-[a-z]+', '(\w+)', '(\w+)'\]", source)
    assert [(name, roles[0]) for name, roles in pages.AGENTS.items()] == roster


def test_retired_agent_town_page_only_redirects():
    html = (ROOT / 'site/agent-town/index.html').read_text()
    assert 'url=/zh-CN/centurion/' in html and '<script' not in html
    for page in ('site/index.html', 'site/zh-CN/index.html', 'site/llms.txt'):
        assert 'AgentTown' not in (ROOT / page).read_text()
