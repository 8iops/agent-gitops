import importlib.util
from pathlib import Path
import shutil

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('mac_download', ROOT / 'operations/mac/download.py')
mac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mac)


def release(number, draft=False, **changes):
    version, tag = number, '8i-mac-v' + number
    base = f'{mac.REPO}/releases/download/{tag}/'
    value = {'url': f'{base}8i-{version}-arm64.dmg', 'length': 5, 'version': version, 'signature': 'c2ln', **changes}
    feed = (f'<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle"><channel><item>'
            f'<sparkle:shortVersionString>{value["version"]}</sparkle:shortVersionString><enclosure url="{value["url"]}" '
            f'length="{value["length"]}" sparkle:edSignature="{value["signature"]}"/></item></channel></rss>').encode()
    assets = [{'name': f'8i-{version}-arm64.dmg', 'browser_download_url': f'{base}8i-{version}-arm64.dmg', 'size': 5,
               'digest': 'sha256:' + 'ab' * 32},
              {'name': 'appcast.xml', 'browser_download_url': base + 'appcast.xml', 'size': len(feed)}]
    return {'tag_name': tag, 'draft': draft, 'html_url': f'{mac.REPO}/releases/tag/{tag}', 'assets': assets}, feed


def render(tmp_path, *made):
    (tmp_path / 'zh-CN').mkdir()
    for home in ('index.html', 'zh-CN/index.html'):
        shutil.copy(ROOT / 'site' / home, tmp_path / home)
    feeds = {r['assets'][1]['browser_download_url']: feed for r, feed in made}
    mac.render(tmp_path, [r for r, _ in made], feeds.__getitem__)


def test_the_newest_published_release_is_offered(tmp_path):
    made = [release('0.9.0'), release('0.10.0'), release('0.11.0', draft=True)]
    render(tmp_path, *made)
    assert (tmp_path / 'mac/appcast.xml').read_bytes() == made[1][1]
    for path, home in (('mac', ''), ('zh-CN/mac', 'zh-CN')):
        html = (tmp_path / path / 'index.html').read_text()
        assert '8i-mac-v0.10.0/8i-0.10.0-arm64.dmg' in html and 'ab' * 32 in html
        assert f'href="/{path}/"' in (tmp_path / home / 'index.html').read_text()


def test_without_a_published_release_nothing_links_to_it(tmp_path):
    render(tmp_path, release('0.8.0', draft=True))
    assert not (tmp_path / 'mac').exists()
    for home in ('index.html', 'zh-CN/index.html'):
        html = (tmp_path / home).read_text()
        assert mac.MARK not in html and '/mac/' not in html


@pytest.mark.parametrize('changes', [
    {'url': 'https://example.com/8i.dmg'}, {'length': 6}, {'version': '0.8.0'}, {'signature': ''}])
def test_a_feed_that_does_not_fit_its_release_is_left_out(tmp_path, changes):
    good = release('0.8.0')
    render(tmp_path, good, release('0.9.0', **changes))
    assert (tmp_path / 'mac/appcast.xml').read_bytes() == good[1]


def test_publishing_a_mac_release_deploys_the_site_from_main():
    value = yaml.safe_load((ROOT / '.github/workflows/pages.yml').read_text())
    assert value.get('on', value.get(True))['release'] == {'types': ['published']}
    follow, deploy = value['jobs']['follow'], value['jobs']['deploy']
    assert "startsWith(github.ref, 'refs/tags/8i-mac-v')" in follow['if']
    assert deploy['if'] == "github.event_name != 'release'"
    assert any('operations/mac/download.py site' in s.get('run', '') for s in deploy['steps'])
