"""Repository-local examples. Merges are evidence, never policy or instructions."""
import re
from . import owner_queue as q


def terms(text):
    return set(re.findall(r'[a-z]{4,}|[\u4e00-\u9fff]{2,}', text.lower())) - {
        'from','with','this','that','work','issue','task','test','tests','when','should'}


def examples(api, task):
    from owner_edits import SENSITIVE
    from owner_peer import allowed
    rows = api('GET', q.ROOT + '/pulls?state=closed&base=' + q.BRANCH_PARAM + '&per_page=50&sort=updated&direction=desc', None)
    candidates = []
    for row in rows:
        if not row.get('merged_at') or row['user']['login'] != 'Woomou':
            continue
        title = row['title']
        if SENSITIVE.search(title) or re.search(r'\b(revert|rollback|agent instructions|scoped product repairs)\b', title, re.I):
            continue
        candidates.append((len(terms(title) & terms(task)), row['number'], row))
    result = []
    for score, number, row in sorted(candidates, reverse=True)[:6]:
        route = q.ROOT + '/pulls/' + str(number)
        files = api('GET', route + '/files?per_page=100', None)
        paths = [f['filename'] for f in files if allowed(q.SCOPE, f['filename'])]
        if not paths or not (score or terms(' '.join(paths)) & terms(task)):
            continue
        reviews = api('GET', route + '/reviews?per_page=100', None)
        summary = re.split(r'(?im)^#{1,3} ', (row.get('body') or '').strip().removeprefix('## Outcome').strip())[0]
        if SENSITIVE.search(summary) or '://' in summary or '@' in summary:
            summary = ''
        summary = ' '.join(summary.split()).encode()[:300].decode(errors='ignore')
        result.append(dict(pr=number, outcome=summary, title=row['title'][:180], merged_at=row['merged_at'],
                           files=paths[:6], checks_changed=any('test' in p for p in paths),
                           requested_changes=sum(r['state']=='CHANGES_REQUESTED' for r in reviews)))
        if len(result) >= 2:
            break
    return result
