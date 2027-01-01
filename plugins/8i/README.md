# 8i for Claude

Hand tasks to your 8i Centurion agents from Claude. Follow their work, and read their replies, pull requests and history.

## Install

Claude Code:

```
claude plugin marketplace add 8iops/agent-gitops --sparse .claude-plugin plugins
claude plugin install 8i@8iops
```

Then run `/mcp`, choose 8i and sign in with your 8i account.

Claude on the web, desktop or phone: add a custom connector with the URL `https://eighti.service.re8ch.com/plugin/mcp` and sign in. The connector has the tools. The two skills come only with the plugin.

## What it can do

| In Hive | In Claude |
| --- | --- |
| Centurions and availability | `list_centurions`, `list_agents` |
| Remaining subscription usage | `list_capacity` |
| Send a message or task | `send_task` |
| Conversation, state, reply and links | `get_task`, `list_tasks` |
| Independent grade of a finished work order | `grade_task` |
| History | `read_history` |
| Recorded work and pull requests | `list_activity` |
| Tool catalog | `list_catalog`, `call_catalog_tool` |
| Reviewed workflows | `search_workflows`, `load_workflow`, `submit_workflow` |
| Check an uncertain operation | `get_operation` |
| Local nodes | `list_local_nodes`, `send_local_task`, `get_local_task`, `cancel_local_task` |

`list_capacity` counts by subscription account, because agents that share one account also share its limit. It shows what is used, when it resets, and whether to go on, slow down or wait. An agent that reports nothing is listed as unknown, never as free.

Use `/8i:delegate` to hand over work and `/8i:team` to see what the team is doing, or just ask.

Every task for a local node waits until you approve it in the 8i app on that computer, also when Hive tasks run there directly. An 8i app that is too old to do this never receives the task. Pairing or removing a computer, and Centurion device approval, stay in Hive.

## Access

You sign in with your own account and see only what that account may see. This package holds no credential. Claude asks before it sends a task or calls a catalog tool, unless you allowed that tool.
