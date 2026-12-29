import json
from pathlib import Path
import subprocess
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch

import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
try:
    import scan_runtime as s
finally:
    sys.path.pop(0)

NAME = 'org/private'
DAY = '2026-12-28T01:00:00+00:00'
NEXT = '2026-12-29T01:00:00+00:00'
GRANTS = dict(issues='write', discussions='read', pull_requests='read')


def issue(n, *states):
    return dict(number=n, updatedAt=DAY, comments=dict(totalCount=0),
                labels=page(), closedByPullRequestsReferences=dict(totalCount=len(states),
                  nodes=[dict(id=str(i), state=v) for i, v in enumerate(states)]))


def discussion(n, replies=0):
    return dict(number=n, updatedAt=DAY, comments=dict(totalCount=replies), answer=None)


def page(*nodes, cursor=None, total=None):
    return dict(totalCount=len(nodes) if total is None else total, nodes=list(nodes),
                pageInfo=dict(hasNextPage=cursor is not None, endCursor=cursor))


def data(items, topics=None, slug=NAME, rid=7, pulls=None):
    return dict(data=dict(repository=dict(databaseId=rid, nameWithOwner=slug, isArchived=False,
                                          issues=items, discussions=topics or page(), pullRequests=pulls or page())))


def listing(slug=NAME):
    return [dict(repository=slug, permissions=GRANTS)]


class TestScan(unittest.TestCase):
    def test_first_page_both_and_dedup(self):
        one = data(page(issue(1, 'MERGED'), cursor='a', total=2), page(discussion(1)))
        two = data(page(issue(1, 'MERGED'), issue(2, 'OPEN')))
        with patch.object(s, 'call', side_effect=[one, two]) as mock:
            result = s.fetch(NAME)
        self.assertEqual(len(result['records']), 3)
        first, second = mock.call_args_list
        self.assertEqual(first.args, (NAME, 'gh', 'api', 'graphql', '--input', '-'))
        self.assertTrue(first.kwargs['payload']['variables']['discussions'])
        self.assertFalse(second.kwargs['payload']['variables']['discussions'])
        self.assertEqual(second.kwargs['payload']['variables']['i'], 'a')
        self.assertNotIn('mutation', first.kwargs['payload']['query'])
        self.assertNotIn('title', first.kwargs['payload']['query'])

    def test_topics_paginate(self):
        one = data(page(), page(discussion(1), cursor='a', total=2))
        two = data(None, page(discussion(2, 1), total=2))
        with patch.object(s, 'call', side_effect=[one, two]) as mock:
            self.assertEqual(len(s.fetch(NAME)['records']), 2)
            self.assertEqual(mock.call_args.kwargs['payload']['variables']['d'], 'a')
            self.assertFalse(mock.call_args.kwargs['payload']['variables']['issues'])

    def test_categories(self):
        for states, expected in [
            ((), ['no_reference']), (('CLOSED',), ['closed_unmerged']),
            (('MERGED', 'OPEN'), ['merged_pending_acceptance', 'pending_review']),
        ]:
            self.assertEqual(s.classify('issues', issue(1, *states))['tags'], expected)
        self.assertEqual(s.classify('discussions', discussion(1))['tags'], ['discussion_pool', 'unanswered'])
        self.assertEqual(s.classify('discussions', discussion(1, 2))['tags'], ['discussion_pool'])

    def test_duplicate_inventory_same_day_and_delta(self):
        with patch.object(s, 'call', side_effect=[
            listing()*2, data(page(issue(1), issue(2))),
            listing(), listing(), data(page(issue(1, 'MERGED'), issue(3)))
        ]) as mock:
            first = s.reconcile({}, DAY, 1)
            repeat = s.reconcile(first, DAY, 1)
            self.assertEqual(first, repeat)
            last = s.reconcile(repeat, NEXT, 1)
            self.assertEqual(mock.call_count, 5)
        self.assertEqual(s.summary(last)['changes'], {'added':1,'changed':1,'no_longer_open':1})
        self.assertTrue(s.summary(last)['complete'])

    def test_failures_preserve_records_and_date(self):
        bad = issue(1)
        bad['closedByPullRequestsReferences']['totalCount'] = 2
        for failure in [data(page(total=2)), dict(errors=[dict(message='secret')]),
                        data(page(bad)), data(page(), rid=8), data(page(), slug='wrong/name'),
                        subprocess.TimeoutExpired('private', 1)]:
            with self.subTest(failure=type(failure)), patch.object(s, 'call', side_effect=[
                listing(), data(page(issue(2))), listing(), failure, listing(), data(page())
            ]):
                before = s.reconcile({}, DAY, 1)
                after = s.reconcile(before, NEXT, 1)
                row, = after['repos'].values()
                self.assertEqual(row['verified_at'], DAY)
                self.assertEqual(row['attempted_at'], NEXT)
                self.assertIn('issues/2', row['records'])
                self.assertFalse(s.summary(after)['complete'])
                self.assertEqual(s.summary(after)['changes'], {})
                self.assertTrue(s.summary(s.reconcile(after, NEXT, 1))['complete'])

    def test_failures_do_not_hide_other_repos(self):
        names = listing() + [dict(repository='org/second',permissions={})]
        with patch.object(s, 'call', side_effect=[names, data(page(issue(2))), []]):
            state = s.reconcile({}, DAY, 2)
            report = s.summary(state)
            self.assertFalse(report['complete'])
            self.assertEqual(report['stats']['ok'], 1)
            self.assertEqual(report['stats']['insufficient_permissions'], 1)
            failed = s.reconcile(state, NEXT, 2)
            self.assertEqual(s.summary(failed)['stats']['inventory_failed'], 2)

    def test_rename_and_missing(self):
        with patch.object(s, 'call', side_effect=[
             listing(), data(page(issue(1))), listing('org/new'), data(page(issue(1)),slug='org/new'),
             listing('org/another'), data(page(),slug='org/another',rid=9)]):
            first = s.reconcile({}, DAY, 1)
            second = s.reconcile(first, NEXT, 1)
            self.assertEqual(len(second['repos']), 1)
            self.assertEqual(s.summary(second)['changes']['added'], 0)
            third = s.reconcile(second, NEXT, 1)
            self.assertEqual(s.summary(third)['stats']['not_listed'], 1)

    def test_persistent_snapshot_redacted(self):
        with tempfile.TemporaryDirectory() as d, patch.object(s, 'call', side_effect=[
             listing(), data(page(issue(1))), listing()]):
            report = s.run(Path(d), 2)
            self.assertFalse(report['complete'])
            path = Path(d)/'current.json'
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(NAME, path.read_text() + json.dumps(report))
            self.assertTrue(s.run(Path(d), 1)['complete'])

    def test_same_day_revocation(self):
        with patch.object(s, 'call', side_effect=[
              listing(), data(page(issue(1))), [dict(repository=NAME, permissions={})]]):
            state = s.reconcile({}, DAY, 1)
            report = s.summary(s.reconcile(state, DAY, 1))
            self.assertFalse(report['complete'])
            self.assertEqual(report['stats'], {'insufficient_permissions': 1})

    def test_fleet_scale(self):
        names = [f'org{n%25}/repo-{n}' for n in range(212)]
        # Mock.call_count is a read-modify-write shared by both fetch workers.
        calls = []
        lock = Lock()
        def broker(*args, payload=None):
            with lock:
                calls.append((args[0], payload['variables']['i'] if payload else None))
            if args == ('list',):
                return [row for name in names for row in listing(name)]
            slug = args[0]
            idx = int(slug.split('-')[1])
            n = 3 if idx == 0 else 1 if idx < 5 else 0
            variables = payload['variables']
            start = int(variables['i'] or 0)
            total = 50*n + 4
            page_items = page(*(issue(i+1) for i in range(start,min(start+50,total))),
                              total=total, cursor=str(start+50) if start+50<total else None)
            return data(page_items, page(discussion(1)),slug=slug,rid=idx+1)
        expected = [('list', None)] + [(name, None) for name in names]
        expected.extend((name, '50') for name in names[:5])
        expected.extend([(names[0], '100'), (names[0], '150')])
        with patch.object(s, 'call', new=broker):
            first = s.reconcile({},DAY,212)
            self.assertTrue(s.summary(first)['complete'])
            self.assertEqual(len(calls), 220)
            self.assertCountEqual(calls, expected)
            self.assertEqual(s.summary(first)['stats']['items'],1410)
            self.assertEqual(s.reconcile(first,DAY,212),first)
            self.assertEqual(len(calls), 221)
            self.assertEqual(calls[-1], ('list', None))

    def test_broker_only(self):
        with patch.dict(s.os.environ, {'GH_TOKEN':'fixture','OTHER':'fixture'}), patch.object(
            subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'[]')) as mock:
            self.assertEqual(s.call('list'), [])
            self.assertEqual(mock.call_args.args[0], ['/usr/bin/8i-github', 'list'])
            self.assertNotIn('fixture', mock.call_args.kwargs['env'].values())
            self.assertEqual(mock.call_args.kwargs['stderr'], subprocess.DEVNULL)

    def test_loop_and_conflicting_nodes_fail(self):
        loop = data(page(issue(2), cursor='same',total=2))
        with patch.object(s, 'call', side_effect=[loop,loop]), self.assertRaises(ValueError):
            s.fetch(NAME)
        with patch.object(s, 'call', return_value=data(page(issue(1), issue(1,'OPEN')))), self.assertRaises(ValueError):
            s.fetch(NAME)


class DailyTest(unittest.TestCase):
    def test_image(self):
        root = Path(__file__).resolve().parents[1]
        dockerfile = (root / "runtime/agent-town/Dockerfile").read_text()
        self.assertIn("COPY runtime/agent-town/scan_runtime.py /app/scan_runtime.py", dockerfile)
        self.assertIn("/usr/bin/python3 -I /app/scan_runtime.py --help", dockerfile)
        self.assertTrue((root / "runtime/agent-town/8i-github").stat().st_mode & 0o111)

    def test_gated(self):
        for agent, enabled, uid in [
            ("centurion-zenith", "0", 10001),
            ("centurion-solaris", "1", 10001),
            ("centurion-zenith", "1", 0),
        ]:
            with patch.dict(s.os.environ, dict(AGENT_TOWN_AGENT_REF=agent, CENTURION_DAILY_CENSUS=enabled)), \
                    patch.object(s.os, "getuid", return_value=uid), patch.object(s, "private_directory") as mkdir:
                with self.assertRaises(ValueError):
                    s.daily()
                mkdir.assert_not_called()

    def test_one_per_day_across_restart(self):
        with tempfile.TemporaryDirectory() as d, patch.object(s, 'run', return_value=dict(complete=True)) as run, \
                patch('builtins.print') as emit:
            today = datetime.fromisoformat(DAY)
            root = Path(d)
            self.assertEqual(s.tick(root, today).isoformat(), '2026-12-29T00:00:00+00:00')
            s.tick(root, today + timedelta(hours=1))
            s.tick(root, datetime.fromisoformat(NEXT))
            self.assertEqual(run.call_count, 2)
            self.assertEqual(emit.call_count, 2)

    def test_backoff_recovers_after_second_failure_and_redacts(self):
        with tempfile.TemporaryDirectory() as d, patch.object(s, 'run', side_effect=ValueError('private')), \
                patch('builtins.print') as emit, patch.object(s, 'datetime', wraps=datetime) as clock:
            today = datetime.fromisoformat(DAY)
            clock.now.return_value = today
            root = Path(d)
            retry = s.tick(root, today)
            self.assertEqual(retry, today + timedelta(minutes=15))
            s.tick(root, today + timedelta(minutes=14))
            clock.now.return_value = retry
            self.assertEqual(s.tick(root, retry), retry + timedelta(minutes=30))
            s.tick(root, retry + timedelta(minutes=29))
            self.assertEqual(emit.call_count, 2)
            with patch.object(s, 'run', return_value=dict(complete=True)) as recovered:
                s.tick(root, retry + timedelta(hours=2))
                s.tick(root, retry + timedelta(hours=3))
                recovered.assert_called_once_with(root, 1)
            self.assertEqual(emit.call_count, 3)
            self.assertNotIn('private', str(emit.call_args_list))
            self.assertEqual(json.loads((root / "schedule.json").read_text())["attempt"], 3)

    def test_broker_budgets(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([],0,b'[]')) as invoke:
            s.call("list")
            self.assertEqual(invoke.call_args.kwargs["timeout"], 270)
            s.call(NAME,"gh","api","graphql","--input","-")
            self.assertEqual(invoke.call_args.kwargs["timeout"], 120)


class TestIndependentPulls(unittest.TestCase):
    @staticmethod
    def pull(n, draft=False, decision=None, mergeable='UNKNOWN'):
        return dict(number=n, updatedAt=DAY, comments=dict(totalCount=1), labels=page(),
                    isDraft=draft, reviewDecision=decision, mergeable=mergeable)

    def test_independent_pull_cursor_and_status(self):
        first = data(page(), pulls=page(self.pull(1, True), total=2, cursor='p1'))
        second = data(None, pulls=page(self.pull(2, False, 'CHANGES_REQUESTED', 'CONFLICTING'), total=2))
        with patch.object(s, 'call', side_effect=[first, second]) as api:
            rows = s.fetch(NAME)['records']
        variables = api.call_args.kwargs['payload']['variables']
        self.assertEqual(variables['p'], 'p1')
        self.assertFalse(variables['issues'] or variables['discussions'])
        self.assertEqual(rows['pullRequests/1']['tags'], ['open_pr', 'draft_pr'])
        self.assertEqual(rows['pullRequests/2']['tags'], ['open_pr', 'changes_requested', 'merge_conflict'])
        for decision, tag in [(None,'review_unknown'),('REVIEW_REQUIRED','review_required'),('APPROVED','approved_pr')]:
            self.assertEqual(s.classify('pullRequests', self.pull(3, decision=decision))['tags'], ['open_pr', tag])

    def test_untrusted_labels_never_grant_or_leak(self):
        item = self.pull(1)
        item['labels'] = page({'name': 'project:runtime'}, {'name': 'do not print private data'})
        self.assertEqual(s.classify('pullRequests', item, 'other/agent-gitops')['resources'], [])
        row = s.classify('pullRequests', item, '8iops/agent-gitops')
        self.assertEqual(row['resources'], ['automation'])
        self.assertNotIn('private', json.dumps(row))
        self.assertNotIn('project:', json.dumps(row))
        item['labels']['totalCount'] += 1
        with self.assertRaises(ValueError):
            s.classify('pullRequests', item, '8iops/agent-gitops')

    def test_legacy_snapshot_bootstraps_without_fictitious_additions(self):
        with patch.object(s, 'call', side_effect=[listing(), data(page(issue(1))), listing(),
                data(page(issue(1)), pulls=page(self.pull(4)))]):
            first = s.reconcile({}, DAY, 1)
            old, = first['repos'].values()
            old.pop('channels')
            old['records']['issues/1'].pop('resources')
            result = s.reconcile(first, DAY, 1)
        report = s.summary(result)
        self.assertTrue(report['complete'])
        self.assertEqual(report['categories']['open_pr'], 1)
        self.assertFalse(any(report['changes'].values()))

    def test_routes_and_no_raw_repository_name(self):
        for slug, route, line in [('re8ch/service-backend','compute',''),('siren-observer/observability-gitops','siren',''),
                                  ('re8ch/comfy-cloud','product','creative'),('other/repo','product','')]:
            with patch.object(s, 'call', return_value=data(page(), slug=slug)):
                row = s.fetch(slug)
            self.assertEqual((row['route'], row['line']), (route, line))
            self.assertNotIn(slug, json.dumps(row))

    def test_invalid_pr_never_infers_ready(self):
        for pulls in [page(self.pull(42, decision='unknown')), page(self.pull(3), total=2),
                      page(self.pull(8, draft=0)), page(self.pull(91, mergeable=None))]:
            with patch.object(s, 'call', return_value=data(page(), pulls=pulls)):
                self.assertEqual(s.read_one((NAME,True)), (None, 'incomplete_evidence'))


if __name__ == '__main__':
    unittest.main()
