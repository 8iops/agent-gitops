#!/usr/bin/env python3
"""Render every 8i icon from one drawing: the web icons, the Hive icons and the Mac AppIcon.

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

# The cube of the Hive header, in its 34 by 34 box. Below 48 pixels the grid turns to mud,
# so small icons keep only the cube.
CUBE = 'M17 2 30 9.5v15L17 32 4 24.5v-15ZM4 9.5l13 7.5 13-7.5M17 17v15'
GRID = 'M10.5 5.75 23.5 13.25v15M10.5 28.25v-15L23.5 5.75'


def drawing(corner=0, inset=0, mark=.6, small=False):
    """A 1024 square: a dark tile with this corner radius and inset, and the cube on it."""
    size = 1024 - 2 * inset
    scale = size * mark / 30
    shift = 512 - 17 * scale
    path, width = (CUBE, 3.4) if small else (CUBE + GRID, 2.4)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<linearGradient id="t" x2="0" y2="1"><stop stop-color="#262626"/><stop offset="1" stop-color="#141414"/></linearGradient>'
        f'<rect x="{inset}" y="{inset}" width="{size}" height="{size}" rx="{corner}" fill="url(#t)"/>'
        f'<path transform="translate({shift:.2f} {shift:.2f}) scale({scale:.3f})" d="{path}" fill="none" '
        f'stroke="#ffbf3f" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/></svg>\n')


def main():
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
        page = browser.new_page()

        def png(svg, size):
            page.set_viewport_size({'width': size, 'height': size})
            page.set_content(f'<style>*{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{svg}')
            return page.screenshot(omit_background=True)

        tab = drawing(corner=200, mark=.78, small=True)
        (SITE / 'favicon.svg').write_text(tab)
        sizes = [Image.open(io.BytesIO(png(tab, size))) for size in (48, 32, 16)]
        sizes[0].save(SITE / 'favicon.ico', sizes=[image.size for image in sizes], append_images=sizes[1:])
        # iOS and Android cut the corners themselves. A maskable icon may lose its outer tenth.
        (SITE / 'apple-touch-icon.png').write_bytes(png(drawing(), 180))
        for size in (192, 512):
            (SITE / f'icon-{size}.png').write_bytes(png(drawing(corner=200), size))
        (SITE / 'icon-maskable-512.png').write_bytes(png(drawing(mark=.5), 512))
        for name in ('favicon.svg', 'apple-touch-icon.png'):
            shutil.copy(SITE / name, HIVE / name)

        # macOS icons are a rounded square of 824 in a canvas of 1024.
        images = []
        for points in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                pixels = points * scale
                name = f'icon_{points}x{points}{"@2x" if scale == 2 else ""}.png'
                svg = drawing(corner=185, inset=100, mark=.72 if pixels <= 32 else .6, small=pixels <= 32)
                (MAC / 'AppIcon.appiconset' / name).write_bytes(png(svg, pixels))
                images.append({'idiom': 'mac', 'size': f'{points}x{points}', 'scale': f'{scale}x', 'filename': name})
        browser.close()
    info = {'author': 'xcode', 'version': 1}
    for path, value in ((MAC / 'Contents.json', {'info': info}),
                        (MAC / 'AppIcon.appiconset/Contents.json', {'images': images, 'info': info})):
        path.write_text(json.dumps(value, indent=2) + '\n')


if __name__ == '__main__':
    main()
