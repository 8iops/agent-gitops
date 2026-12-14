"""Prepare isolated challenges for three test peers. Never transmit or mint credentials."""
import argparse
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.policy import SMTP
import json
from pathlib import Path
import secrets


def prepare(root, start):
    if start.tzinfo is None:
        raise ValueError('meeting time needs a timezone')
    start = start.astimezone(timezone.utc)
    run = secrets.token_hex(16)
    path = root / run
    path.mkdir(mode=0o700)
    for peer in ('courier', 'host', 'scout'):
        (path / peer).mkdir(mode=0o700)
    # Rotate the subject across the same three test accounts. No fourth user.
    roles = ('courier', 'host', 'scout')
    for index, subject in enumerate(roles):
        plan = dict(subject=subject, correspondent=roles[(index+1)%3],
                    observer=roles[(index+2)%3], round=index+1, run=run)
        (path / subject / 'round.json').write_text(json.dumps(plan))
    message = EmailMessage(policy=SMTP)
    message['From'] = 'courier@example.invalid'
    message['To'] = 'scout@example.invalid'
    message['Message-ID'] = f'<{run}@example.invalid>'
    message['Subject'] = f'Test {run}'
    message.set_content(f'Reply once in this thread with {secrets.token_hex(8)}.')
    (path / 'courier' / 'mail.eml').write_bytes(message.as_bytes())
    (path / 'courier' / 'mention.txt').write_text(
        f'Test {run}. Read this comment and record {secrets.token_hex(8)} privately.\n')
    for seq, method, shift in [(0, 'REQUEST', 0), (1, 'REQUEST', 5), (2, 'CANCEL', 5)]:
        begin = start + timedelta(minutes=shift)
        end = begin + timedelta(minutes=10)
        fields = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Town//Test//EN',
                  f'METHOD:{method}', 'BEGIN:VEVENT', f'UID:{run}@example.invalid',
                  f'SEQUENCE:{seq}', f'DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}',
                  f'DTSTART:{begin:%Y%m%dT%H%M%SZ}', f'DTEND:{end:%Y%m%dT%H%M%SZ}',
                  'ORGANIZER:mailto:host@example.invalid',
                  'ATTENDEE;RSVP=TRUE:mailto:scout@example.invalid',
                  f'SUMMARY:Test {run}']
        if method == 'CANCEL':
            fields.append('STATUS:CANCELLED')
        (path / 'host' / f'{seq}.ics').write_bytes(
            '\r\n'.join(fields + ['END:VEVENT', 'END:VCALENDAR', '']).encode())
    (path / 'scout' / 'task.json').write_text(json.dumps({
        'task': 'test-' + run, 'state': 'busy', 'leaseSeconds': 60,
        'expectedOwners': 1, 'challenge': secrets.token_hex(8)}))
    return run


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('private_directory', type=Path)
    parser.add_argument('start', type=datetime.fromisoformat)
    args = parser.parse_args()
    print(prepare(args.private_directory, args.start))
