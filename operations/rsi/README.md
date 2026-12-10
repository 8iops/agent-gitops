# RSI measurement

Read-only measurement for recursive self-improvement of the agent cluster. An
agent configuration can only be said to improve when a signal it cannot edit
says so; these tools produce that signal from GitHub history.

| File | Purpose |
| --- | --- |
| `taxonomy.json` | Failure layers L0 to L5 and the step-to-layer rules for `agent-town-task.yml` |
| `ledger.py runs` | One record per AgentTown run: agent, task, durations, earliest failing step, layer; with `--with-reports`, the agent's `RESULT` / `NEXT_ACTION` and patch size (never the report text) |
| `ledger.py prs` | One record per pull request: producer (`codex/*`, `claude/*`, human), minutes to merge, first-pass (one commit and a green first `render` check), PRs on the same Issue, reverts |
| `ledger.py report` | Markdown failure Pareto and per-producer table |
| `eval_candidates.py` | Merged single-Issue PRs that changed both tests and code, as private eval tasks; dev/holdout split keyed by `RSI_HOLDOUT_SALT` |
| `verify_task.py` | Proves a candidate is fail-to-pass: its tests fail on the merge parent and pass on the merge commit |

`.github/workflows/rsi-ledger.yml` runs the collectors daily with read-only
permissions and keeps the ledger as a 90-day artifact, with timestamps cut to
the day because this repository is public. Agent-report artifacts expire after
14 days, so the daily run is what retains their outcome fields.

Failure layers:

| Layer | Meaning | Owner |
| --- | --- | --- |
| L0 | infrastructure, before useful model work | platform |
| L1 | post-processing after the model finished | platform |
| L2 | the agent's own output or process | improvement loop |
| L3 | the task or its acceptance | work-order author |
| L4 | a reviewer or CI misjudged | reviewer calibration |
| L5 | duplicated or lost work between clusters | scheduling contracts |

Rules a self-improving agent must not change: this taxonomy, the acceptance
tests of a task, the holdout set and its salt, budgets, and the
`AGENT_TOWN_COLLEAGUE_EXPIRES_AT` cutoff in `agent-town-task.yml`.
