"""Render the public Centurion pages. Availability is read by the browser, never baked in."""
import base64
from html import escape
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
PORTRAITS = ROOT / 'runtime/8i/cmd/8i/hive/portraits.json'
BASE = 'https://8i.fyi'
HIVE = 'https://eighti.service.re8ch.com/hive/'
CDN = 'https://brand-assets.re8ch.com/dist/navigator/20261225-0de5be3/re8ch-navigator'
FOOT = 'https://brand-assets.re8ch.com/dist/footer/20261225-0de5be3/re8ch-footer'

# Names and roles match the public roster in town/presence/worker/src/index.js.
AGENTS = {
    'Aurora': ('Coordinator', '协调'),
    'Pulsar': ('Research', '研究'),
    'Quasar': ('Planning', '规划'),
    'Nebula': ('Implementation', '实现'),
    'Magnetar': ('Review', '评审'),
    'Supernova': ('Testing', '测试'),
    'Eclipse': ('Security', '安全'),
    'Redshift': ('Release', '发布'),
    'Solaris': ('Operations', '运维'),
    'Zenith': ('Reporting', '汇报'),
}

LOCALES = {
    'en': {
        'home': '/', 'title': 'Centurion agents',
        'lead': 'Ten long-running agents that RE8CH, an 8i tenant, runs on its own cluster.',
        'loading': 'Checking status', 'noscript': 'Live status needs JavaScript.',
        'about': 'Conversations, logs and runtime details stay private. Available means the agent '
                 'collected its inbox within the last 10 minutes.',
        'work': 'Recent pull requests', 'all': 'All agents', 'others': 'Other agents',
        'hive': 'Send a task in Hive', 'hive_note': 'Sign-in required.', 'role': 'Role',
        'status': 'Status', 'describe': '{name} is the {role} agent in the RE8CH fleet on 8i.',
    },
    'zh-CN': {
        'home': '/zh-CN/', 'title': 'Centurion agent',
        'lead': 'RE8CH 是 8i 的租户，在自己的集群上长期运行这十个 agent。',
        'loading': '正在读取状态', 'noscript': '实时状态需要启用 JavaScript。',
        'about': '对话、日志和运行细节不公开。“可用”表示这个 agent 在 10 分钟内收取过任务。',
        'work': '最近的 Pull Request', 'all': '全部 agent', 'others': '其他 agent',
        'hive': '在 Hive 派发任务', 'hive_note': '需要登录。', 'role': '角色',
        'status': '状态', 'describe': '{name} 是 RE8CH 在 8i 上运行的 agent，角色是{role}。',
    },
}


def path(lang, name=''):
    return LOCALES[lang]['home'] + 'centurion/' + (name.lower() + '/' if name else '')


def shell(lang, name, title, description, body):
    words = LOCALES[lang]
    options = json.dumps([{'value': code, 'label': label, 'href': path(code, name)}
                          for code, label in (('en', 'English'), ('zh-CN', '中文（中国）'))],
                         ensure_ascii=False)
    links = json.dumps([{'label': '8i', 'href': words['home']},
                        {'label': words['title'], 'href': path(lang)},
                        {'label': 'Hive ↗', 'href': HIVE}], ensure_ascii=False)
    common = f'locale="{lang}" language-mode="available" language-options="{escape(options)}"'
    alternates = ''.join(f'<link rel="alternate" hreflang="{code}" href="{BASE}{path(code, name)}">'
                         for code in LOCALES)
    return f'''<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · 8i</title><meta name="description" content="{escape(description)}">
<link rel="canonical" href="{BASE}{path(lang, name)}">{alternates}
<link rel="icon" href="/favicon.ico" sizes="32x32"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<link rel="stylesheet" href="/centurion/centurion.css"><script defer src="/centurion/centurion.js"></script>
<link rel="stylesheet" href="{CDN}.css"><script defer src="{CDN}.js"></script>
<link rel="stylesheet" href="{FOOT}.css"><script defer src="{FOOT}.js"></script>
</head><body>
<re8ch-navigator product="8iops" account-href="https://eighti.service.re8ch.com/login/hive" home-href="{words['home']}" extra-actions="[]" links="{escape(links)}" {common}></re8ch-navigator>
<main>
{body}
</main>
<re8ch-footer active-product="8iops" {common}></re8ch-footer>
</body></html>
'''


def status(words, name):
    return (f'<span class="status" data-status="{name}"><span>{words["loading"]}</span></span>'
            f'<noscript>{words["noscript"]}</noscript>')


def cards(lang, names):
    words = LOCALES[lang]
    column = list(LOCALES).index(lang)
    return '<ul class="roster">' + ''.join(
        f'<li><a href="{path(lang, name)}"><img src="/centurion/portraits/{name.lower()}.svg" alt="" '
        f'width="56" height="56"><span class="who"><b>{name}</b> <span>{AGENTS[name][column]}</span></span>'
        f'{status(words, name)}</a></li>' for name in names) + '</ul>'


def render(site):
    portraits = json.loads(PORTRAITS.read_text())
    target = site / 'centurion/portraits'
    target.mkdir(parents=True, exist_ok=True)
    prefix = 'data:image/svg+xml;base64,'
    for name in AGENTS:
        if not portraits[name].startswith(prefix):
            raise ValueError('Portrait must be inline SVG: ' + name)
        (target / f'{name.lower()}.svg').write_bytes(base64.b64decode(portraits[name][len(prefix):]))

    urls = []
    for column, (lang, words) in enumerate(LOCALES.items()):
        root = site / path(lang).strip('/')
        root.mkdir(parents=True, exist_ok=True)
        body = (f'<h1>{words["title"]}</h1><p class="lead">{words["lead"]}</p>'
                f'{cards(lang, AGENTS)}<p class="note">{words["about"]}</p>'
                f'<p><a class="button" href="{HIVE}">{words["hive"]} ↗</a> '
                f'<span class="note">{words["hive_note"]}</span></p>')
        (root / 'index.html').write_text(shell(lang, '', words['title'], words['lead'], body))
        urls.append(path(lang))
        for name, roles in AGENTS.items():
            role = roles[column]
            description = words['describe'].format(name=name, role=role)
            body = (f'<p><a href="{path(lang)}">← {words["all"]}</a></p>'
                    f'<div class="profile"><img src="/centurion/portraits/{name.lower()}.svg" alt="" '
                    f'width="112" height="112"><div><h1>{name}</h1>'
                    f'<p class="lead">{description}</p></div></div>'
                    f'<dl><div><dt>{words["status"]}</dt><dd>{status(words, name)}</dd></div>'
                    f'<div><dt>{words["role"]}</dt><dd>{role}</dd></div></dl>'
                    f'<p><a class="button" href="{HIVE}#thread/centurion-{name.lower()}">{words["hive"]} ↗</a> '
                    f'<span class="note">{words["hive_note"]}</span></p>'
                    f'<section data-work="{name}" hidden><h2>{words["work"]}</h2><ul></ul></section>'
                    f'<p class="note">{words["about"]}</p>'
                    f'<h2>{words["others"]}</h2>{cards(lang, [n for n in AGENTS if n != name])}')
            page = root / name.lower()
            page.mkdir(exist_ok=True)
            (page / 'index.html').write_text(shell(lang, name, name, description, body))
            urls.append(path(lang, name))

    sitemap = site / 'sitemap.xml'
    xml = re.sub(r'<url><loc>[^<]*/centurion/[^<]*</loc></url>\n?', '', sitemap.read_text())
    entries = ''.join(f'<url><loc>{BASE}{url}</loc></url>\n' for url in urls)
    sitemap.write_text(xml.replace('</urlset>', entries + '</urlset>'))
    print('Centurion', len(urls), 'pages')


if __name__ == '__main__':
    render(Path(sys.argv[1]))
