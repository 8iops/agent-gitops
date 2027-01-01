"""Photograph the public pages of public repositories. Keeps a picture only when the page looks different."""
import argparse
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'progress'))
import code_tree

DEVICES = {'desktop': (1280, 800), 'phone': (390, 844)}
KEPT = 4  # pictures of one page and device in the index
CHANGED = 0.01
QUALITY = 72
HOST = re.compile(r'[a-z0-9.-]+\.[a-z]{2,}')


def address(text):
    """A public https page on a named host, or None."""
    url = urlsplit((text or '').strip())
    if url.scheme != 'https' or not HOST.fullmatch(url.netloc.lower()) or url.query or url.fragment:
        return None
    host = url.netloc.lower()
    return None if host == 'github.com' or host.endswith('.github.com') else f'https://{host}{url.path.rstrip("/")}/'


def public(url):
    """Where a visit ended. A product may move to its own domain, but a sign-in page shows no product."""
    return address(url) is not None and not re.search(r'(?:^|[./-])(?:auth|sso|oauth\w*|log-?in|sign-?in|accounts?)(?:[./-]|$)',
                                                      url.removeprefix('https://'), re.I)


def sites(orgs=code_tree.ORGS):
    """Page address to the public repositories it belongs to. An organization's page belongs to its profile."""
    found = {}
    for org in orgs:
        rows = [(org + '/.github', code_tree.api(f'/orgs/{org}').get('blog'))]
        rows += [(r['full_name'], r.get('homepage')) for r in code_tree.pages(f'/orgs/{org}/repos?type=public')
                 if r['private'] is False and not r['archived'] and not r['fork']]
        for slug, homepage in rows:
            if address(homepage):
                found.setdefault(address(homepage), set()).add(slug)
    return {url: sorted(slugs) for url, slugs in sorted(found.items())}


def difference(before, after):
    """The share of the page that changed, 1.0 for another size."""
    from PIL import Image, ImageChops
    a, b = (Image.open(io.BytesIO(x)).convert('L') for x in (before, after))
    if a.size != b.size:
        return 1.0
    # Small copies, so that JPEG noise does not count.
    a, b = (x.resize((x.width // 4, x.height // 4)) for x in (a, b))
    counts = ImageChops.difference(a, b).histogram()
    return sum(counts[24:]) / (a.width * a.height)


def name(url):
    return re.sub(r'[^a-z0-9]+', '-', url.removeprefix('https://').lower()).strip('-')[:80]


def keep(out, page, device, picture, now):
    """Store a picture that differs from the last one. Returns whether it did."""
    shots = page['shots'].setdefault(device, [])
    changed = 1.0
    if shots:
        changed = difference((out / shots[0]['path']).read_bytes(), picture)
        if changed < CHANGED:
            return False
    path = f'{name(page["url"])}/{now:%Y-%m-%d-%H%M}-{device}.jpg'
    (out / path).parent.mkdir(parents=True, exist_ok=True)
    (out / path).write_bytes(picture)
    shots.insert(0, dict(path=path, at=now.strftime('%Y-%m-%dT%H:%M:%SZ'), changed=round(changed, 3)))
    del shots[KEPT:]
    return True


def photograph(browser, url, device):
    width, height = DEVICES[device]
    context = browser.new_context(viewport=dict(width=width, height=height), reduced_motion='reduce', locale='zh-CN',
                                  timezone_id='UTC', service_workers='block', accept_downloads=False)
    try:
        page = context.new_page()
        reply = page.goto(url, wait_until='load', timeout=45000)
        # A page that now asks for a sign-in or fails is not the product's public page.
        if not reply or reply.status != 200 or not public(page.url):
            raise ValueError(f'answered {reply and reply.status} from {urlsplit(page.url).netloc}')
        page.wait_for_timeout(4000)
        return page.screenshot(type='jpeg', quality=QUALITY, animations='disabled')
    finally:
        context.close()


def run(out, now, pages, shoot):
    """Update the index in place. A page that cannot be read keeps its earlier pictures."""
    source = out / 'index.json'
    before = {p['url']: p for p in json.loads(source.read_text())['pages']} if source.exists() else {}
    rows, added = [], 0
    for url, slugs in pages.items():
        page = dict(url=url, repositories=slugs, shots=before.get(url, {}).get('shots', {}))
        for device in DEVICES:
            try:
                added += keep(out, page, device, shoot(url, device), now)
            except Exception as exc:
                print('not photographed', url, device, type(exc).__name__, str(exc).split('\n')[0][:120])
        if page['shots']:
            rows.append(page)
    source.write_text(json.dumps(dict(pages=rows), ensure_ascii=False, indent=1) + '\n')
    lines = ['# Page pictures', '', 'Generated from public pages. A new picture appears when a page looks different.', '']
    for page in rows:
        lines += [f'## {page["url"]}', '', ', '.join(page['repositories']), '']
        lines += [f'![{device}]({shots[0]["path"]})' for device, shots in page['shots'].items()] + ['']
    (out / 'README.md').write_text('\n'.join(lines))
    return added


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    pages = sites()
    print(json.dumps(pages, indent=1))
    with sync_playwright() as tool:
        browser = tool.chromium.launch(channel='chrome')
        print(run(out, datetime.now(timezone.utc), pages, lambda url, device: photograph(browser, url, device)), 'new pictures')
        browser.close()


if __name__ == '__main__':
    main()
