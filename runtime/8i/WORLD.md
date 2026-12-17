# Live Directory lab

Run `bash world-lab.sh` with the Go and PostgreSQL binaries on PATH.
The local server uses a private socket, two disposable databases and a
loopback-only test login. Never proxy the lab to a shared network.
Open /universe/, choose Navigator → 进入本地实验室, then select an Orbit worker.
Dispatch a text digest and follow progress, pause, resume, hand off the job
to another idle worker or cancel it. Stop removes a worker until restart.
The harness runs actual SHA-256 iterations. It cannot operate a remote Agent.

## Integration boundary

The static client expects same-origin /v1/world/ routes and User Hub opener
handoff. Keep the existing homepage active until that binding, login, customer
migration and end-to-end control adapter are verified. Do not expose the
anonymous endpoint before approval of installation-wide aggregate disclosure.
The counters cover distinct native session subjects and active sessions,
not the federated identity directory or unique human beings.

Apply 005 after 001–004 through the migration authority. Runtime needs DML on
world_commands, SELECT/INSERT on world_events and USAGE on world_events_seq_seq.
Schedule retention via the migration owner. History reads are filtered to 24h,
but physical removal of old events and expired command payloads is not automatic.

Snapshot is the existing organization directory plus owned native references.
GET history and traces/{trace} use exclusive after cursors and pages of 256.
GET events is authenticated fetch SSE with a 25-second reauthentication window.
Native presence is journaled transactionally, MCP tool boundaries best effort.
Never infer a Context or handoff from a heartbeat. Only bind WorldWorker in a
trusted host with an authenticated principal and a live owned native reference.
Use one consumer per reference. The host must implement each action, audit its
outcome and emit permitted trace metadata. No production host is bound yet.
Command IDs are client UUIDs. Accepted means queued. A worker crash during
application leaves an unknown outcome and must not trigger automatic retries.
