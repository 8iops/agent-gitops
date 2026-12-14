"""Score private, independently collected paired observations. No network or writes."""
import argparse
import json
import re
import sys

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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run')
    parser.add_argument('subject')
    args = parser.parse_args()
    try:
        report = score(args.run, args.subject, (json.loads(line) for line in sys.stdin))
    except (ValueError, TypeError, KeyError):
        sys.exit('Invalid observation stream')
    print(json.dumps(report, indent=2))
    sys.exit(0 if set(report.values()) == {'matched'} else 1)
