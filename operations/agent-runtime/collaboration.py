"""Score private, independently collected paired observations. No network or writes."""
import argparse
import json
import re
import sys
import time

# An observer must correlate these facts with provider-side evidence before export.
CASES = {
    'gateway': ('meter', 'scoped-turn', 'usage-reconciled'),
    'mail': ('recipient', 'thread-read', 'one-threaded-reply'),
    'calendar': ('organizer', 'event-read', 'revision-matched'),
    'rsvp': ('organizer', 'invitation-accepted', 'attendee-updated'),
    'mention': ('github', 'comment-read', 'delivery-matched'),
    'browser': ('browser', 'page-read', 'challenge-rendered'),
    'computer': ('browser', 'screen-click-type', 'challenge-accepted'),
    'directory': ('peer', 'busy-peer-seen', 'task-matched'),
    'schedule': ('calendar', 'create-update-delete', 'changes-confirmed'),
    'host': ('participant', 'own-room-joined', 'attendance-confirmed'),
    'join': ('organizer', 'invited-room-joined', 'attendance-confirmed'),
    'restricted': ('organizer', 'uninvited-stopped', 'no-admission'),
    'claim': ('queue', 'competing-claims', 'single-owner'),
    'reload': ('supervisor', 'reloaded-at-idle', 'task-preserved'),
    'restart': ('supervisor', 'session-restored', 'no-replay'),
    'cold-boot': ('supervisor', 'guest-restored', 'no-manual-start'),
    'soak': ('monitor', 'observation-ended', 'coverage-verified'),
}


def score(run, subject, rows):
    seen = set()
    evidence = {}
    for row in rows:
        case = row['case']
        role = row['role']
        observer, action, result = CASES[case]
        key = (case, role)
        if (row['run'] != run or row['subject'] != subject or
                role not in ('agent', observer) or key in evidence or
                not re.fullmatch('[0-9a-f]{64}', row['receipt']) or row['receipt'] in seen or
                not re.fullmatch('[0-9a-f]{64}', row['correlation'])):
            raise ValueError('invalid observation')
        seen.add(row['receipt'])
        expected = action if role == 'agent' else result
        good = row['fact'] == expected
        if key == ('soak', 'monitor'):
            good &= (type(row['coveredSeconds']) is int and row['coveredSeconds'] >= 86400
                     and all(type(row[k]) is int and row[k] == 0 for k in
                             ('lost', 'duplicateEffects', 'idleTurns', 'unauthorized')))
        evidence[key] = (row['correlation'], good)
    report = {}
    for case, (observer, _, _) in CASES.items():
        pair = [evidence.get((case, role)) for role in ('agent', observer)]
        if any(entry and not entry[1] for entry in pair):
            report[case] = 'failed'
        elif None in pair:
            report[case] = 'missing'
        else:
            report[case] = 'matched' if pair[0] == pair[1] else 'failed'
    return report


def joint_score(run, rows):
    """Compare one private run, including simultaneous monitor coverage."""
    groups = {role: [] for role in ('courier', 'host', 'scout')}
    receipts = set()
    windows = {}
    now = int(time.time())
    for row in rows:
        subject = row['subject']
        if subject not in groups or row['receipt'] in receipts:
            raise ValueError('unknown subject or reused receipt')
        groups[subject].append(row)
        receipts.add(row['receipt'])
        if (row['case'], row['role']) != ('soak', 'monitor'):
            continue
        intervals = row['intervals']
        if not isinstance(intervals, list) or not intervals:
            raise ValueError('missing coverage intervals')
        first = end = None
        for interval in intervals:
            if not isinstance(interval, list) or len(interval) != 2:
                raise ValueError('invalid interval')
            start, stop = interval
            if (type(start) is not int or type(stop) is not int or
                    not 0 <= start < stop <= now or (end is not None and start != end)):
                raise ValueError('invalid or discontinuous coverage')
            if first is None:
                first = start
            end = stop
        if end - first != row['coveredSeconds']:
            raise ValueError('duration mismatch')
        windows[subject] = first, end
    report = {role: score(run, role, group) for role, group in groups.items()}
    if len(windows) == len(groups):
        common = min(b for a, b in windows.values()) - max(a for a, b in windows.values())
        if common < 86400:
            for result in report.values():
                result['soak'] = 'failed'
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('subject', nargs='?', help='omit for all three test roles')
    args = parser.parse_args()
    try:
        rows = (json.loads(line) for line in sys.stdin)
        if args.subject is None:
            report = joint_score(args.run, rows)
            results = report.values()
        else:
            report = score(args.run, args.subject, rows)
            results = [report]
    except (ValueError, TypeError, KeyError):
        sys.exit('Invalid observation stream')
    print(json.dumps(report, indent=2))
    sys.exit(0 if all(set(result.values()) == {'matched'} for result in results) else 1)
