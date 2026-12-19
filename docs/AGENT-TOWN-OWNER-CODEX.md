# AgentTown owner Codex lane

One Pod (`agent-town-owner-codex`) runs the official Codex App Server on the
owner's own ChatGPT plan (`AGENT_TOWN_MODEL_AUTH=chatgpt-account`, see
`runtime/agent-town/README.md`). Internal work orders only; customer work stays
on the gateway lane.

## Bootstrap

1. A reviewed platform-root release applies
   `operations/releases/agent-town-owner-codex-exact-release-access.yaml`
   (volume, ServiceAccount, state ConfigMap, exact Role/RoleBinding). The same
   root release creates the Deployment and NetworkPolicy once from
   `releases/agent-runtime-exact-agent-town-owner-codex/resources.yaml`, because
   the agent-runtime writer only patches existing objects (`requireExisting`).
2. Later changes go through the exact release
   `agent-runtime-exact-agent-town-owner-codex`. The Pod waits in `await-owner-sign-in`.
3. The owner signs in once on a trusted machine with the official
   `codex login`, then copies that `~/.codex/auth.json` into the waiting init
   container at `/state/owner/auth.json`. The init container sets mode 0600
   and the bridge starts. Delete the local copy afterwards if it is not used.
4. Codex refreshes the file in place. Never reseed over a refreshed file, never
   copy it to a second Pod, and never put it in a Secret or Git. If refresh
   fails, the bridge stops; repeat step 3.

## Gates before it does work

- `AGENT_TOWN_COLLEAGUE_EXPIRES_AT` is the owner's kill switch. It is copied
  from the existing lane and is already past, so no inference runs until the
  owner sets a new cutoff.
- The `identity-egress` proxy must allow the hosts official Codex uses for
  ChatGPT sign-in and inference. Verify before relying on the lane.
- No dispatcher sends events to this Pod yet. A Federation pump bound to the
  owner's internal tasks is the next change.
