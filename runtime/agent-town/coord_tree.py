"""Read the published cross-repository code tree. Context only, never a reason to pay for a turn."""
import base64
import calendar
import json
import time

from owner_edits import REPO, SENSITIVE, _require
from scan_runtime import save

SOURCE = f'/repos/{REPO}/contents/tree.json?ref=code-tree'
CACHE = '.code-tree.json'
TEXT_BYTES = 8192
REFRESH_SECONDS = 1800
STALE_SECONDS = 86400
NOTE = (' data.progress is the recent cross-repository history of merged public work, newest first. Read it first '
        'to avoid repeating delivered work and to see related changes elsewhere. It may be incomplete. ')


def _age(stamp, now):
    return now - calendar.timegm(time.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ'))


def refresh(api, home, now=None):
    """Keep one local copy for every kind of turn. A failed read leaves the last copy."""
    now = time.time() if now is None else now
    dest = home / CACHE
    try:
        if now - dest.stat().st_mtime < REFRESH_SECONDS:
            return
    except FileNotFoundError:
        pass
    row = api('GET', SOURCE, None)
    _require(row['encoding'] == 'base64' and row['size'] <= 4 * TEXT_BYTES)
    tree = json.loads(base64.b64decode(row['content']))
    text = tree['text']
    _require(type(text) is str and len(text.encode()) <= TEXT_BYTES and not SENSITIVE.search(text))
    _age(tree['generatedAt'], now)
    save(dest, dict(generatedAt=tree['generatedAt'], text=text))


def progress(home, now=None):
    """The tree for a prompt, or nothing when it is missing or too old to trust."""
    now = time.time() if now is None else now
    try:
        tree = json.loads((home / CACHE).read_bytes())
        if tree['text'] and _age(tree['generatedAt'], now) < STALE_SECONDS:
            return dict(progress=tree['text'])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}
