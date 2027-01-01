"""The one page frame of 8i.fyi: head, navigation and footer. Every page has the same three entries."""
from html import escape
import json

BASE = 'https://8i.fyi'
CDN = 'https://brand-assets.re8ch.com/dist/navigator/20261231-cf27760/re8ch-navigator'
FOOT = 'https://brand-assets.re8ch.com/dist/footer/20261225-0de5be3/re8ch-footer'
NAMES = {'en': 'English', 'zh-CN': '中文（中国）'}
WORDS = {'en': ('Install', 'Hive', 'Chat'), 'zh-CN': ('安装', '蜂巢', '对话')}


def home(lang):
    return '/zh-CN/' if lang == 'zh-CN' else '/'


def links(lang):
    install, hive, chat = WORDS.get(lang, WORDS['en'])
    return [{'label': install, 'href': home(lang) + 'install/'},
            {'label': hive, 'href': '/hive/#map'}, {'label': chat, 'href': '/hive/#chat'}]


def attribute(value):
    return escape(json.dumps(value, ensure_ascii=False))


def page(lang, title, description, body, paths, languages=None, head=''):
    """paths maps each language of this page to its address. languages is the menu, if it is longer."""
    menu = languages or [{'value': code, 'label': NAMES[code], 'href': path} for code, path in paths.items()]
    common = f'locale="{lang}" language-mode="available" language-options="{attribute(menu)}"'
    alternates = ''.join(f'<link rel="alternate" hreflang="{code}" href="{BASE}{path}">' for code, path in paths.items())
    direction = ' dir="rtl"' if lang in ('ar', 'fa', 'he', 'ur') else ''
    return f'''<!doctype html>
<html lang="{lang}"{direction}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><meta name="description" content="{escape(description)}">
<link rel="canonical" href="{BASE}{paths[lang]}">{alternates}
<link rel="icon" href="/favicon.ico" sizes="32x32"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<script src="/hive/theme.js"></script><link rel="stylesheet" href="/assets/style.css">
<link rel="stylesheet" href="{CDN}.css"><script defer src="{CDN}.js"></script>
<link rel="stylesheet" href="{FOOT}.css"><script defer src="{FOOT}.js"></script>
{head}</head><body>
<re8ch-navigator product="8iops" site-account="/hive/" home-href="{home(lang)}" link-layout="tabs" extra-actions="[]" links="{attribute(links(lang))}" {common}></re8ch-navigator>
<main>
{body}
</main>
<re8ch-footer active-product="8iops" brand-logo="https://brand-assets.re8ch.com/SVG/logo.svg" {common}></re8ch-footer>
</body></html>
'''
