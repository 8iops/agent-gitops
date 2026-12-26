#!/usr/bin/env python3
"""Render every 8i icon from the 8i mark: the web icons, the Hive icons and the Mac AppIcon.

Needs Playwright with Chromium (or its path in CHROMIUM), and Pillow. Run it after a change here and commit the result.
"""
import io
import json
import os
import shutil
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'site'
HIVE = ROOT / 'runtime/8i/cmd/8i/hive'
MAC = ROOT / 'apps/mac/Assets.xcassets'

# The 8i mark from brand-assets.re8ch.com/PRODUCTS/8iops/SVG/icon-light.svg and icon-dark.svg,
# point for point. Its ink is not in the middle of its 256 box: BOX is the ink itself.
BOX = 5.5, 32, 236.5, 221.5
LIGHT = '#191b20', '#fa580d'
DARK = '#f4f5f8', '#ff8041'


def mark(ink, accent, stroke=29):
    return (
        f'<g fill="none" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
        f'<g stroke="{ink}"><path d="M86 207C49 207 31 190 31 168Q31 146 51 129M139 91C139 64 118 47 87 47"/>'
        '<path d="M32 160C40 139 39 116 40 96C41 65 57 47 87 47M20 129H105"/></g>'
        f'<path stroke="{accent}" d="M81 90C81 115 94 129 110 129C130 129 139 113 139 91V154C139 190 118 207 86 207"/></g>'
        f'<rect x="192" y="96" width="42" height="125" rx="18" fill="{ink}"/>'
        f'<circle cx="213" cy="58" r="24" fill="{accent}"/>')


def bare():
    """The mark alone for a browser tab, in the colors that the tab bar needs."""
    left, top, right, bottom = BOX
    side = right - left + 8
    view = f'{(left + right - side) / 2:g} {(top + bottom - side) / 2:g} {side:g} {side:g}'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}" role="img" aria-label="8i">'
        f'<style>@media (prefers-color-scheme: dark){{[stroke="{LIGHT[0]}"]{{stroke:{DARK[0]}}}[fill="{LIGHT[0]}"]{{fill:{DARK[0]}}}'
        f'[stroke="{LIGHT[1]}"]{{stroke:{DARK[1]}}}[fill="{LIGHT[1]}"]{{fill:{DARK[1]}}}}}</style>{mark(*LIGHT)}</svg>\n')


def tile(corner=0, inset=0, width=.62, stroke=29):
    """A 1024 square: a dark tile with this corner radius and inset, and the mark in its middle."""
    left, top, right, bottom = BOX
    size = 1024 - 2 * inset
    scale = size * width / (right - left)
    x, y = 512 - (left + right) / 2 * scale, 512 - (top + bottom) / 2 * scale
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<linearGradient id="t" x2="0" y2="1"><stop stop-color="#262931"/><stop offset="1" stop-color="#121317"/></linearGradient>'
        f'<rect x="{inset}" y="{inset}" width="{size}" height="{size}" rx="{corner}" fill="url(#t)"/>'
        f'<g transform="translate({x:.2f} {y:.2f}) scale({scale:.4f})">{mark(*DARK, stroke)}</g></svg>')


def main():
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
        page = browser.new_page()

        def png(svg, size):
            page.set_viewport_size({'width': size, 'height': size})
            page.set_content(f'<style>*{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{svg}')
            return page.screenshot(omit_background=True)

        (SITE / 'favicon.svg').write_text(bare())
        # A thinner line keeps the holes of the 8 open in the smallest sizes.
        sizes = [Image.open(io.BytesIO(png(tile(corner=200, width=.8, stroke=29 if size > 32 else 25), size)))
                 for size in (48, 32, 16)]
        sizes[0].save(SITE / 'favicon.ico', sizes=[image.size for image in sizes], append_images=sizes[1:])
        # iOS and Android cut the corners themselves. A maskable icon may lose its outer tenth.
        (SITE / 'apple-touch-icon.png').write_bytes(png(tile(), 180))
        for size in (192, 512):
            (SITE / f'icon-{size}.png').write_bytes(png(tile(corner=200), size))
        (SITE / 'icon-maskable-512.png').write_bytes(png(tile(width=.52), 512))
        for name in ('favicon.svg', 'apple-touch-icon.png'):
            shutil.copy(SITE / name, HIVE / name)

        # macOS icons are a rounded square of 824 in a canvas of 1024.
        images = []
        for points in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                pixels = points * scale
                name = f'icon_{points}x{points}{"@2x" if scale == 2 else ""}.png'
                svg = tile(corner=185, inset=100, width=.76 if pixels <= 32 else .64, stroke=25 if pixels <= 32 else 29)
                (MAC / 'AppIcon.appiconset' / name).write_bytes(png(svg, pixels))
                images.append({'idiom': 'mac', 'size': f'{points}x{points}', 'scale': f'{scale}x', 'filename': name})
        browser.close()
    info = {'author': 'xcode', 'version': 1}
    for path, value in ((MAC / 'Contents.json', {'info': info}),
                        (MAC / 'AppIcon.appiconset/Contents.json', {'images': images, 'info': info})):
        path.write_text(json.dumps(value, indent=2) + '\n')


if __name__ == '__main__':
    main()
