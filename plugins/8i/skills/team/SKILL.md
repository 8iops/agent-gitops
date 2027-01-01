---
name: team
description: Show what the 8i agent team is doing. Use when the person asks who is online in 8i or Hive, what the Centurions are working on, what got done recently, or which pull requests they produced.
---

# See the 8i team

1. Call `list_centurions` for availability and unfinished tasks, and `list_tasks` for what this person sent.
2. For recent output of the whole workspace, call `list_activity`. Entries with a `workRef` such as `github:pr:owner/repository#12` are pull requests.
3. For how much of each subscription is left, call `list_capacity`. Give the numbers by account, with the reset time.
4. For one Centurion in depth, call `read_history` and follow `next` only as far as the question needs.
5. Answer in a short summary: who is available, what is running, what finished with its links, and what is stuck.

If a call reports `activity_not_installed`, say that this workspace does not record activity yet, and answer from tasks and history.

If the person belongs to several workspaces, `list_centurions` names them. Pass `workspace` to read another one. This does not change the account's active organization.
