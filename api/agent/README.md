# Agent API projection

This reference selects exactly five existing tools: dynamic_skill_search,
dynamic_skill_load, dynamic_skill_submit, agent_directory_list and
agent_session_describe. It uses the existing POST /mcp transport in the shared
service-backend producer. **There is no separate Agent runtime or new endpoint.**
The 38-tool [host integration facade](../tenant/README.md) remains compatible.

The schemas are exported by an initialized **real Go SDK tools/list** from the
exact source revision in source-lock.json. The export calls the producer's
actual registration functions through server.skillMCP; it does not reconstruct
schemas from guessed structs. The lock includes go.mod/go.sum and the
github.com/modelcontextprotocol/go-sdk dependency. The checked-in test bridge is
copied only into a temporary producer module, never the clean locked source.

```sh
python api/agent/generate.py --check
python api/agent/export.py --source /absolute/path/to/locked/producer
python -m http.server 7861 --bind 127.0.0.1 --directory api
# Open http://127.0.0.1:7861/agent/ in local Chrome.
```

The page reuses the exact existing vendored Scalar bytes from ../tenant/docs.
No hosted proxy, telemetry, external fonts or persistent authentication is used.

## Verification boundaries

| Check | What it establishes | What it does not establish |
| --- | --- | --- |
| Exact source / SDK export | Registered five input schemas match the pinned producer and SDK | Runtime image freshness or deployed ownership |
| Existing producer Go semantic tests | Real implementation behavior with isolated synthetic dependencies, including personal visibility and cross-user denial | Real OAuth or production SQL role/migration correctness |
| Schemathesis anonymous HTTP | Generated calls reach the exact producer executable and are rejected before tool effects | Authenticated business success |
| Fixture-authenticated HTTP | Actual SDK dispatch and real handlers, synthetic server-bound subjects and local Identity RPC | OAuth token verification, real directory/presence storage or production end-to-end acceptance |
| Local Chrome | Real static Scalar rendering/navigation and explicitly local fixture use | Published production API or completed portability |

Run local HTTP checks with the same QA dependencies as the host facade:

```sh
AGENT_API_SOURCE=/absolute/path/to/locked/producer \
  python -m pytest tests/test_agent_api_contract.py api/agent/qa -q
```

The fixture has only fake local identities and temporary SQLite workflow state.
It cannot call production infrastructure. It is not a new identity adapter for
deployment. Session description requires an initialized SDK session; HTTP200 or
a JSON-RPC envelope alone is never business acceptance.

Business output schemas, full streaming/session generative coverage, live OAuth,
production DB migrations and zero-loss tracing remain unverified by this work.
Catalog's dynamic tools keep their own published schemas/revision/epoch and are
not added to this fixed five-tool document. See [domain ownership](../../docs/DOMAIN-OWNERSHIP.md).

