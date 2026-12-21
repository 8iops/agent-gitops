"""Score private, independently collected paired observations. No network or writes.

Read-only profiles require JSONL from trusted, independent observers. Each pair
shares a run, subject, case, binding and correlation. Binding commits to the
verified tenant, subject, runtime UID and sandbox. Correlation commits to the
run, binding, case and provider challenge. Both are SHA-256 hex, as is the
distinct receipt for each observation. observedAt is Unix seconds. Record
first successful reads and peer observations before starting monitor coverage.
Monitor rows also require zero sent and markedRead counts for the whole window.
For hive-24h, use opaque subjects agent-01 through agent-10, distinct
bindings and a common run. All non-monitor cases must occur in the common
window. idleTurns counts unsolicited turns during declared sleep, excluding
planned wakeups. Only pass private evidence to this command.
The verifier checks consistency, not signatures or source authenticity.
"""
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


SUBJECTS = ('courier', 'host', 'scout')
READ_ONLY = {
    'mail': ('mailbox', 'challenge-read', 'unread-preserved'),
    'issue': ('github', 'issue-read', 'installation-matched'),
    'comment': ('github', 'comment-read', 'delivery-matched'),
    **{f'directory-{peer}': ('directory', 'activity-seen', 'activity-matched')
       for peer in SUBJECTS},
}
CONTINUOUS = {
    **READ_ONLY,
    'renewal': ('issuer', 'renewed', 'same-principal'),
    'recovery': ('supervisor', 'checkpoint-resumed', 'no-replay'),
    'soak': CASES['soak'],
}


HIVE_SUBJECTS = tuple(f'agent-{i:02}' for i in range(1, 11))
HIVE = {
    'inbox': ('recipient', 'signed-message', 'sender-verified'),
    'thread': ('recipient', 'thread-targeted', 'same-thread-reply'),
    'replay': ('recipient', 'duplicate-send', 'one-delivery'),
    'denial': ('audit', 'ungranted-control', 'denied-no-effect'),
    'wake': ('supervisor', 'scheduled-rest', 'resumed-once'),
    'pool': ('meter', 'shared-request', 'aggregate-limit-respected'),
    'gateway': CASES['gateway'],
    'mail': CASES['mail'],
    'discussion': ('github', 'discussion-reply', 'installation-matched'),
    'restart': CASES['restart'],
    'soak': CASES['soak'],
}


def score(run, subject, rows, cases=CASES):
    seen = set()
    evidence = {}
    for row in rows:
        case = row['case']
        role = row['role']
        observer, action, result = cases[case]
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
    for case, (observer, _, _) in cases.items():
        pair = [evidence.get((case, role)) for role in ('agent', observer)]
        if any(entry and not entry[1] for entry in pair):
            report[case] = 'failed'
        elif None in pair:
            report[case] = 'missing'
        else:
            report[case] = 'matched' if pair[0] == pair[1] else 'failed'
    return report


def joint_score(run, rows, profile='full'):
    """Compare one private run, including simultaneous monitor coverage."""
    cases = {'full': CASES, 'read-only': READ_ONLY, 'read-only-24h': CONTINUOUS,
             'hive-24h': HIVE}[profile]
    subjects = HIVE_SUBJECTS if profile == 'hive-24h' else SUBJECTS
    groups = {role: [] for role in subjects}
    bindings, correlations = {}, {}
    ready_at = 0
    receipts = set()
    windows = {}
    now = int(time.time())
    for row in rows:
        subject = row['subject']
        if subject not in groups or row['receipt'] in receipts:
            raise ValueError('unknown subject or reused receipt')
        if profile != 'full':
            # Exporters hash stable principal bindings and case-specific challenges.
            binding = row['binding']
            if (not re.fullmatch('[0-9a-f]{64}', binding)
                    or bindings.setdefault(subject, binding) != binding
                    or len(set(bindings.values())) != len(bindings)):
                raise ValueError('shared or changed principal')
            pair = (subject, row['case'])
            if correlations.setdefault(row['correlation'], pair) != pair:
                raise ValueError('replayed challenge')
            observed = row['observedAt']
            if type(observed) is not int or not 0 < observed <= now:
                raise ValueError('invalid observation time')
            if profile != 'hive-24h' and row['case'] in READ_ONLY:
                ready_at = max(ready_at, observed)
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
        if profile == 'hive-24h' and end > observed:
            raise ValueError('premature monitor receipt')
        windows[subject] = first, end
        if profile == 'read-only-24h':
            if end > observed or any(type(row[k]) is not int or row[k] != 0
                                     for k in ('sent', 'markedRead')):
                raise ValueError('invalid read-only monitor evidence')
    report = {role: score(run, role, group, cases) for role, group in groups.items()}
    if len(windows) == len(groups):
        start = max(ready_at, max(a for a, b in windows.values()))
        stop = min(b for a, b in windows.values())
        common = stop - start
        if profile == 'read-only-24h':
            if any(a < ready_at for a, _ in windows.values()):
                raise ValueError('monitor started before joint readiness')
            for subject, group in groups.items():
                for row in group:
                    if row['case'] in ('renewal', 'recovery') and not start <= row['observedAt'] < stop:
                        report[subject][row['case']] = 'failed'
        if profile == 'hive-24h':
            for subject, group in groups.items():
                for row in group:
                    observed = row['observedAt']
                    if row['case'] == 'soak':
                        if observed < windows[subject][1]:
                            report[subject]['soak'] = 'failed'
                    elif not start <= observed < stop:
                        report[subject][row['case']] = 'failed'
        if common < 86400:
            for result in report.values():
                result['soak'] = 'failed'
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('subject', nargs='?', help='omit for all participants')
    parser.add_argument('--profile', choices=('full', 'read-only', 'read-only-24h', 'hive-24h'), default='full')
    args = parser.parse_args()
    if args.profile != 'full' and args.subject is not None:
        parser.error('this profile requires all participants')
    try:
        rows = (json.loads(line) for line in sys.stdin)
        if args.subject is None:
            report = joint_score(args.run, rows, args.profile)
            results = report.values()
        else:
            report = score(args.run, args.subject, rows)
            results = [report]
    except (ValueError, TypeError, KeyError):
        sys.exit('Invalid observation stream')
    print(json.dumps(report, indent=2))
    sys.exit(0 if all(set(result.values()) == {'matched'} for result in results) else 1)
