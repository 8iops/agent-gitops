#!/usr/bin/env python3
"""Put the newest published 8i for Mac on the site: a download page and the update feed.

A release counts only once a person has published it. Until the first one, the site has no
download page and no link to it.
"""
from html import escape
import json
import os
from pathlib import Path
import re
import sys
import urllib.request
from xml.etree import ElementTree

REPO = 'https://github.com/8iops/agent-gitops'
API = 'https://api.github.com/repos/8iops/agent-gitops/releases?per_page=100&page='
TAG = re.compile(r'8i-mac-v(\d+)\.(\d+)\.(\d+)')
SPARKLE = '{http://www.andymatuschak.org/xml-namespaces/sparkle}'
MARK = '<!-- mac-download -->'
WORDS = {
    'en': {
        'path': '/mac/', 'home': '/', 'privacy': '/privacy/', 'other': ('/zh-CN/mac/', 'zh-CN', '中文'),
        'lead': 'Your hosted agents and the agents on this Mac, in one window.',
        'get': 'Download 8i {version}', 'needs': 'Apple silicon, macOS 13 or later. Signed and notarized. {size} MB.',
        'how': 'Open the disk image and drag 8i to Applications. 8i then looks for new versions once a day and asks before it installs one.',
        'notes': 'Release notes', 'policy': 'Privacy policy', 'link': '8i for Mac',
    },
    'zh-CN': {
        'path': '/zh-CN/mac/', 'home': '/zh-CN/', 'privacy': '/zh-CN/privacy/', 'other': ('/mac/', 'en', 'English'),
        'lead': '云端 agent 和这台 Mac 上的 agent，在同一个窗口里。',
        'get': '下载 8i {version}', 'needs': '需要 Apple 芯片和 macOS 13 或更高版本。已签名并经过 Apple 公证。{size} MB。',
        'how': '打开磁盘映像，把 8i 拖到“应用程序”。之后 8i 每天检查一次新版本，安装前会先问你。',
        'notes': '更新说明', 'policy': '隐私政策', 'link': '8i Mac 版',
    },
}


def fetch(url, accept='application/vnd.github+json'):
    headers = {'Accept': accept, 'User-Agent': '8i-pages'}
    # Only the API gets the token: a download redirects to another host.
    if url.startswith('https://api.github.com/') and os.environ.get('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as reply:
        return reply.read()


def releases():
    for page in range(1, 11):
        found = json.loads(fetch(API + str(page)))
        yield from found
        if len(found) < 100:
            return


def check(release, feed):
    """The disk image that the feed names. The feed must offer exactly this release."""
    version = release['tag_name'].removeprefix('8i-mac-v')
    items = ElementTree.fromstring(feed).findall('channel/item')
    if len(items) != 1:
        raise ValueError('the feed must have one item')
    enclosure = items[0].find('enclosure')
    images = {a['browser_download_url']: a for a in release['assets']}
    url = enclosure.get('url')
    if not url.startswith(f'{REPO}/releases/download/{release["tag_name"]}/') or url not in images:
        raise ValueError('the feed names a file outside its release')
    if not enclosure.get(SPARKLE + 'edSignature') or int(enclosure.get('length')) != images[url]['size']:
        raise ValueError('the feed does not fit the disk image')
    if items[0].findtext(SPARKLE + 'shortVersionString') != version:
        raise ValueError('the feed is for another version')
    return images[url]


def newest(found, read):
    known = [(tuple(map(int, m.groups())), r) for r in found
             if not r['draft'] and (m := TAG.fullmatch(r['tag_name']))]
    for _, release in sorted(known, key=lambda k: k[0], reverse=True):
        try:
            feed = next(a['browser_download_url'] for a in release['assets'] if a['name'] == 'appcast.xml')
            feed = read(feed)
            return release, feed, check(release, feed)
        except (StopIteration, ValueError, AttributeError, TypeError, ElementTree.ParseError) as error:
            # One bad release must not hold up the rest of the site.
            print(f'::error::{release["tag_name"]} is not offered: {error or "it has no appcast.xml"}')
    return None


def page(lang, release, image):
    words, (other, code, label) = WORDS[lang], WORDS[lang]['other']
    version = release['tag_name'].removeprefix('8i-mac-v')
    needs = words['needs'].format(size=round(image['size'] / 1e6))
    sha = (image.get('digest') or '').removeprefix('sha256:')
    return f'''<!doctype html><html lang="{lang}"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/favicon.ico" sizes="32x32"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<title>{words['link']} · 8i</title><meta name="description" content="{escape(words['lead'])}"><link rel="canonical" href="https://8i.fyi{words['path']}">
<link rel="alternate" hreflang="{lang}" href="https://8i.fyi{words['path']}"><link rel="alternate" hreflang="{code}" href="https://8i.fyi{other}">
<style>:root{{color-scheme:light dark}}body{{margin:0;font:17px/1.65 system-ui}}main{{margin:8vh auto;width:min(88%,720px)}}a{{color:inherit}}.get{{display:inline-block;padding:12px 26px;border-radius:8px;background:#17684f;color:#fff;text-decoration:none}}small,code{{overflow-wrap:anywhere}}</style></head>
<body><main><p><a href="{words['home']}">8i</a> · <a href="{other}" lang="{code}">{label}</a></p><h1>{words['link']}</h1>
<p>{words['lead']}</p>
<p><a class="get" href="{escape(image['browser_download_url'])}">{words['get'].format(version=version)}</a></p>
<p>{needs}</p>
<p>{words['how']}</p>
<p><a href="{escape(release['html_url'])}">{words['notes']}</a> · <a href="{words['privacy']}">{words['policy']}</a></p>
{f'<p><small>SHA-256 <code>{escape(sha)}</code></small></p>' if sha else ''}
</main></body></html>
'''


def render(site, found=None, read=fetch):
    offer = newest(releases() if found is None else found, read)
    for lang, words in WORDS.items():
        home = site / words['home'].strip('/') / 'index.html'
        html = home.read_text()
        if html.count(MARK) != 1:
            raise ValueError(f'{home} needs one {MARK}')
        link = f'<a class="text-link" href="{words["path"]}">{words["link"]}</a>' if offer else ''
        home.write_text(html.replace(MARK, link))
        if offer:
            folder = site / words['path'].strip('/')
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'index.html').write_text(page(lang, offer[0], offer[2]))
    if offer:
        (site / 'mac/appcast.xml').write_bytes(offer[1])
    print('8i for Mac:', offer[0]['tag_name'] if offer else 'nothing published')


if __name__ == '__main__':
    render(Path(sys.argv[1]))
