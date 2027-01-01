"""Read the published cross-repository code tree. Context only, never a reason to pay for a turn."""
import base64
import calendar
import json
import time

from owner_edits import REPO, SENSITIVE, _require
from scan_runtime import save

SOURCE = f'/repos/{REPO}/contents/tree.json?ref=code-tree'
CACHE = '.code-tree.json'
TEXT_BYTES = 5000
OWN_BYTES = 2000
FILE_BYTES = 512 * 1024
REFRESH_SECONDS = 1800
STALE_SECONDS = 86400
NOTE = (' data.progress is recently merged public work, newest first: here is this repository, everywhere is the '
        'cross-repository tree with at most a few entries each. Read it first '
        'to avoid repeating delivered work and to see related changes elsewhere. It may be incomplete. ')


def _age(stamp, now):
    return now - calendar.timegm(time.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ'))


def _plain(text, limit):
    return type(text) is str and len(text.encode()) <= limit and not SENSITIVE.search(text)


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
    _require(row['encoding'] == 'base64' and row['size'] <= FILE_BYTES)
    tree = json.loads(base64.b64decode(row['content']))
    own = tree['byRepository']
    _require(type(own) is dict and _plain(tree['text'], TEXT_BYTES)
             and all(_plain(text, OWN_BYTES) for text in own.values()))
    _age(tree['generatedAt'], now)
    save(dest, dict(generatedAt=tree['generatedAt'], text=tree['text'], own=own))


def progress(home, repository=None, now=None):
    """What merged here and elsewhere, or nothing when it is missing or too old to trust."""
    now = time.time() if now is None else now
    try:
        tree = json.loads((home / CACHE).read_bytes())
        if tree['text'] and _age(tree['generatedAt'], now) < STALE_SECONDS:
            own = tree['own'].get((repository or '').lower())
            return dict(progress=dict(everywhere=tree['text'], **(dict(here=own) if own else {})))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}
