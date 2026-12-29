---
name: merchant-status
description: Verify a cloud connection to R640 Stagehand and report the health of authorized merchant accounts without changing browser state.
---

Use the merchant MCP server bundled with this plugin. Sign-in belongs to the client’s PG Identity OAuth flow. Never request cookies, tokens, login codes or a CDP address.

1. Call `merchant_list` in the current cloud session. If authorization fails, stop and report the connection error. The portal owner must have the active `re8ch` organization and its admin role.
2. Select only workspace IDs returned by that call and requested by the operator. For a connection test, prefer `metricool:a` when listed. Use `merchant_batch_status` with an explicit `workspaces` array. Omit that field only when the user requests the entire authorized fleet.
3. Count `observed`, `skipped`, `timeout` and `unavailable` separately. A skipped workspace can be under manual control. Leave it alone. Direct login or verification to the [operator portal](https://re8ch-merchant-portal.apps.re8ch.com/).
4. Verify a real Stagehand read with `merchant_observe` on one requested, observed workspace. Report its workspace ID and the returned page category, DOM readiness and health. A page marked ready cannot establish account identity or prove a sale.

Discovery without a successful observation verifies only the MCP connection. Keep checks read-only. Navigation with `merchant_open` or `merchant_home` requires an explicit navigation request.
