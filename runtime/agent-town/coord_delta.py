"""Incremental input for independent selection turns. No claim or write authority."""
import json
import time

import coord_message
from owner_peer import digest
from scan_runtime import save


class Snapshot:
    """Cache complete pages only for the lifetime of this scoped GitHub connection."""

    def __init__(self, api, agent, pages):
        self.api, self.pages = api, pages
        self.scope = (api.root, agent)
        self.previous = getattr(api, '_selection', None)
        self.comments, self.commits = {}, {}
        self.changed = set()
        self.started = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - 1))
        if not self.previous or self.previous.scope != self.scope:
            self.previous = None
        elif self.previous.comments:
            # An edit can leave the comment count unchanged. Invalidate the whole
            # conversation for any updated comment, even if the issue timestamp lags.
            for row in pages(api, api.root + '/issues/comments?since=' + self.previous.started):
                self.changed.add(int(row['issue_url'].rsplit('/', 1)[1]))

    def conversation(self, item):
        n, count = item['number'], item.get('comments')
        if not count:
            return []
        version = (item.get('updated_at'), count)
        if self.previous and n not in self.changed and n in self.previous.comments:
            old, rows = self.previous.comments[n]
            if old == version:
                self.comments[n] = old, rows
                return rows
        rows = list(self.pages(self.api, self.api.root + f'/issues/{n}/comments'))
        if version[0] and len(rows) == count:
            self.comments[n] = version, rows
        return rows

    def commit(self, oid):
        if self.previous and oid in self.previous.commits:
            commit = self.previous.commits[oid]
        else:
            commit = self.api('GET', self.api.root + '/git/commits/' + oid, None)
        self.commits[oid] = commit
        return commit

    def finish(self):
        self.previous = None
        self.api._selection = self


def conversation(rows):
    # Queue receipts and generated progress messages are not fresh product evidence.
    # Verified replies that actually reopen an issue are bound separately by reply_key.
    return [r for r in rows if not coord_message.decode(r.get('body') or '').startswith(
        ('8i-multi-v1\n', '8i-order-v1\n'))]


class Decision:
    """Persist only fingerprints. A no-op covers unchanged remaining candidates."""

    def __init__(self, home, agent, repository, board, replies):
        self.path = home / ('.selection-' + digest([agent, repository]))
        try:
            previous = json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            previous = {}
        # Talk between colleagues informs a turn but never pays for one.
        self.current = {str(i['number']): digest([dict(i, messages=[
                            m for m in i['messages'] if not coord_message.CHAT.match(m['text'])]),
                            replies.get(i['number'])]) for i in board if i['available']}
        context = [dict(number=i['number'], title=i['text'].split('\n', 1)[0], pr=i['pr'])
                   for i in board if not i['available']]
        self.prs = digest([r for r in context if r['pr']])
        self.key = digest([agent, repository, self.current, self.prs])
        old = previous.get('candidates', {})
        delta = []
        for i in board:
            n = str(i['number'])
            if not i['available']:
                continue
            if old.get(n) != self.current[n]:
                delta.append(i)
            else:
                delta.append(dict(number=i['number'], available=True, unchanged=True,
                                  title=i['text'].split('\n', 1)[0]))
        self.idle = (previous.get('wait') and previous.get('prs') == self.prs
                     and all(r.get('unchanged') for r in delta))
        self.data = dict(agent=agent, repository=repository, board=delta, context=context)

    def remember(self, issue):
        save(self.path, dict(candidates=self.current, prs=self.prs, wait=issue == 0))


def observation(api, decision, outcome, *, issue=None, tokens=None):
    """Emit only changes of state. No prompts, private comments or per-poll disk writes."""
    event = dict(event="owner-discovery", scope=api.scope, outcome=outcome)
    if decision is not None:
        board = decision.data['board']
        event.update(snapshot=decision.key, candidates=len(board),
                     reused=sum(i.get('unchanged', False) for i in board))
        if tokens is not None:
            event.update(tokens=tokens, issue=issue,
                         input_bytes=len(json.dumps(decision.data, ensure_ascii=False).encode()))
    if getattr(api, '_last_observation', None) != event:
        print(json.dumps(event, separators=(',', ':')), flush=True)
        api._last_observation = event
