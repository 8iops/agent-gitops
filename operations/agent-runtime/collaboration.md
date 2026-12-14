# Three-agent collaboration acceptance

Use three dedicated test accounts only. Courier, Host and Scout are roles.
No production identity is a fallback. Each account needs a separate mailbox,
calendar, test repository access, browser profile and scoped runtime session.
Never store those bindings or raw receipts in Git.

Run `python3 collaboration_peers.py PRIVATE_DIRECTORY ISO_START_WITH_OFFSET`.
The resulting private run directory contains offline fixtures with reserved
addresses. Map roles through approved test bindings before using a provider.
Rotate the subject according to each round plan. Use fresh event identifiers
per round and retain the same calendar UID across each update and cancellation.
No contact with outside recipients, real meetings or production queues.

| Case | Operation and independent check |
|---|---|
| gateway | One bounded model turn, read back the usage record and durable task result. |
| mail | Send a unique challenge. Verify one response containing it in the original thread at the recipient. |
| calendar | Read the invitation and verify the event UID, time zone and revised start with the organizer. |
| rsvp | Accept the test invitation. Organizer verifies the attendee status. |
| mention | Mention the subject on the test Issue. Match comment ID and challenge read by the subject. Redeliver the notification by email and check for one claim. |
| browser | Open the isolated test page in the guest. Match the displayed random code with a separate observation. |
| computer | Capture the screen, click and type the challenge, verify the changed screen. The local browser smoke check alone cannot attest this. |
| directory | A peer publishes busy state. Read it through the subject's session, compare the task separately with the queue and check expiry. |
| schedule | Create a private test event, reschedule and cancel. Confirm all revisions from the peer calendar. |
| host | Start the subject's meeting. Verify simultaneous attendance from a participant. |
| join | Join another test agent's invited room, verify presence from the host and leave. Keep mic and camera off. |
| restricted | Check denial on a closed test room without invitation. Stop before requesting admission. |
| claim | Race two workers for one test task. Verify one owner, one effect and stale lease rejection. |
| reload | Change validated model settings during a task. Observe drain and new settings after completion, then roll back. |
| restart | Restart the isolated runtime. Verify the saved session and no repeated effects. |
| cold-boot | In an approved window recover the guest after a host restart, without a new task or interactive login. |
| soak | Independently measure 24 hours of coverage, lost work, duplicates, unauthorized effects and idle inference. |

Invoke the trusted guest launcher with `--resume` after mount and endpoint
projection on boot or resume. The guest provider must bind this lifecycle hook.
It waits for existing custody and starts the listener only. It cannot power on
a host or allocate a guest. No particular init system is assumed.

For an offline Chrome smoke check run `node collaboration-browser.cjs` with
Chrome and playwright-core installed. It opens only the adjacent local page.

## Private receipt comparison

Run `python3 collaboration.py RUN SUBJECT < observations.jsonl` per subject.
For every case emit two rows with run, subject, case, role, fact, correlation
and receipt. Use the exact role and fact strings in CASES. The subject row
has role agent, the second has the named observer role. Use lowercase SHA-256
digests of the same private event reference for correlation and distinct
source records for receipt. The monitor also supplies integer coveredSeconds,
lost, duplicateEffects, idleTurns and unauthorized. Only count non-overlapping
observed intervals. Collectors must verify provider signatures, distinct
principals, the expected subject and the operation result before export.
This comparator checks consistency only. Matching synthetic or self-reported
rows cannot establish a live pass. Missing observations exit nonzero.
Remove test meetings, events, subscriptions and temporary access after the run.

For final three-role acceptance run `python3 collaboration.py RUN < joint.jsonl`.
Combine the private rows for courier, host and scout under one run. Each
monitor row must also include intervals as an ordered array of half-open
[start, end) pairs in Unix seconds from a trusted monitor. Export only actual
coverage. Adjacent intervals must touch exactly. Future endpoints, gaps,
overlap, duration discrepancies and receipt reuse across subjects are invalid.
All 51 cases must match with at least 86,400 seconds of common coverage.
Per-subject scoring remains diagnostic. Do not publish the private stream.

## Shared guest tools

The three dedicated guests use their own RE8CH tenant sessions. Each host must
project a separate authenticated GitHub plugin connection for that guest at
`/root/.re8ch/relay/github.sock` (root, 0600, streamable HTTP at /mcp).
Expose only fetch_issue for the approved collaboration repository at the host
boundary. Never share a human token, a socket or a Codex home across guests.
The model sees only guest loopback. Extra tenant tools can differ by grant.

Before dispatch, the trusted probe requires one Ready workload connection for
the exact role with mail.read and mail.send. It calls mail_query to list folders
and fetch_issue to read the collaboration tracking issue. The receipt records
no message contents, issue body or connection reference. Missing tools block
dispatch. Sending mail, authenticated App attribution and mention delivery
still require separate live evidence.
