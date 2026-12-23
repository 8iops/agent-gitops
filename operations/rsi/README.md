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
| `interface_hint.py` | Lists the new files and names the hidden tests import, to append to the task; never test bodies or expected values |
| `work_order.py` | Renders the interface section of a work order with exact call signatures; never function bodies or tests |
| `centurion_eval.py` | `render` writes an eval task as an 8i inbox message (names, signatures or signatures plus acceptance statements); `grade` runs hidden tests on an exported diff in a clean worktree |

Hidden tests from merged PRs here are tightly bound to file paths and function
names. In the first dev-set baseline (29 tasks), 16 of 27 failures were the
agent choosing different names than the tests expected; with interface hints
the full-pass count went from 2 to 5 and the mean share of hidden tests passing
from 0.36 to 0.50. Score with that share, not only full passes. Delete graded
workspaces before the next run: they contain the hidden tests.

Signatures alone do not close that gap. On December 23, ten tasks from the
Centurion era were run three ways by one-shot Sonnet agents: 0 of 10 passed with
names, 0 with signatures and 2 with signatures plus acceptance statements (one
of those two was contaminated). All 30 attempts declared READY. The remaining
failures were return shapes, field names and thresholds the Issue never states.
Never put two tasks in one agent when one checkout is a descendant of the
other's: the later tree contains the earlier answer.

Work orders run on a Centurion only where the release sets
`CENTURION_WORK_SENDER_SHA256`, the SHA-256 of the one 8i principal allowed to
send them. Elsewhere, and from anyone else, the same text is ordinary chat:

```text
WORK ORDER v1
repository: 8iops/agent-gitops
revision: <40-character commit>
issue: https://github.com/8iops/agent-gitops/issues/<number>

<the task>
```

The runtime checks out that commit in a directory of its own, runs one turn (up
to 8 minutes, three attempts if interrupted), returns the reply with the diff and
deletes the checkout. While the turn runs, the local proxies refuse MCP tool
calls and GitHub write credentials. The diff is returned, never published.

Centurion turns reach the 8i activity ledger as `task_end` events. Count work as
verified only when `outcome` is `ok` and `errorClass` is empty; `result-undeclared`
means the turn finished without saying whether the work is done. Even a declared
READY is a claim, not acceptance.

Each run's checkpoint names the deployments that answered it (`served_models`, a
count per model) and the runtime image (`image_digest`). After `centurion_eval.py
grade`, attach the result to the run with the 8i `grade_task` tool. Only the
account that sent the order can grade it, and only counts are stored: never send
test names, and never grade a holdout task where the improved agent can read it.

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
