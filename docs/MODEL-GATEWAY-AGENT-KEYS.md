# Model Gateway access for agents

Agents consume the customer's LiteLLM gateway through its standard HTTP APIs.
Vendor API keys remain in gateway custody. Each agent receives a separate
LiteLLM virtual key with explicit model permissions, budget, rate limits and
expiry; it never receives the vendor key or a customer administrator session.
Personal subscription credentials are not provider API keys.

## Application API and deployment ownership

The gateway enables `general_settings.store_model_in_db: true`. Customer
administrators register vendor credentials with native `POST /credentials` and
register model deployments with native `POST /model/new`, referencing the stored
credential by name. These are application records in the gateway database.
Adding or rotating a provider credential does not require tenant-mcp, a tenant
resource request, or a GitOps run for every application change. Use the running
gateway's native `/openapi.json` for the exact request and response schema.

GitOps owns the gateway runtime, pinned artifact, database connection, standard
HTTP proxy configuration and reviewed customer bindings. Environment-backed
Kubernetes Secrets can still provide bootstrap or migration fallback credentials;
they are not the only credential-registration interface. Keep provider material
in the customer's gateway database/custody and its protected backups, never in
an agent workload, plaintext Git or public evidence.

Several native deployments may share one `model_name`, forming one model group
with independent credential slots. Register each slot against its own stored
credential; use stable deployment identifiers for read-back and deletion. Do not
assume the existence of a wildcard route grants a consumer key every model.

## Private-file native API workflow

Use an authenticated **customer administrator** context for credential, model
and key administration. A consumer virtual key is not that administrative
context. Prepare request files from the running native OpenAPI and keep them in
a private directory with mode `0700`; files containing credentials, auth headers
or returned keys must be ordinary private files with mode `0600`.

The following paths and URL are placeholders. `admin.curl` contains the customer's
administrative authentication header and TLS settings. `provider.json` contains
the native credential-registration body, `model.json` the native model body
referencing that credential, and `agent-key.json` the bounded key request below.
Populate those files through private custody, without putting their contents in
command arguments, shell history, Git, terminal output or logs. Disable shell
tracing; do not use `curl -v` or print response files.

```sh
curl --config /private/gateway/admin.curl --silent --show-error --fail-with-body \
  --request POST https://gateway.example/credentials \
  --header 'Content-Type: application/json' \
  --data-binary @/private/gateway/provider.json \
  --output /private/gateway/provider-response.json
curl --config /private/gateway/admin.curl --silent --show-error --fail-with-body \
  --request POST https://gateway.example/model/new \
  --header 'Content-Type: application/json' \
  --data-binary @/private/gateway/model.json \
  --output /private/gateway/model-response.json
curl --config /private/gateway/admin.curl --silent --show-error --fail-with-body \
  --request POST https://gateway.example/key/generate \
  --header 'Content-Type: application/json' \
  --data-binary @/private/gateway/agent-key.json \
  --output /private/gateway/agent-key-response.json
```

Pre-create private response files with mode `0600` or run with `umask 077`.
Read back the non-secret model/deployment identifiers and allowed configuration
through native APIs. A successful credential-registration response alone does
not prove the provider accepts requests. Native credential/model mutation and
key revocation endpoints must be taken from the running OpenAPI, including their
required identifiers and authorization; do not invent a generic admin proxy.

Native credential and model request shapes (all values below are placeholders;
write real values only to the private files):

```json
{
  "credential_name": "<credential-name>",
  "credential_info": {"description": "<purpose>"},
  "credential_values": {"api_key": "<vendor-api-key>"}
}
```

```json
{
  "model_name": "<allowed-gateway-model>",
  "litellm_params": {
    "model": "openai/<provider-model-id>",
    "litellm_credential_name": "<credential-name>",
    "timeout": 45,
    "num_retries": 0
  },
  "model_info": {"id": "<deployment-uuid>"}
}
```

The credential name links the two records; use a different deployment UUID and
credential name for each independently managed slot. Confirm these fields
against the customer's running OpenAPI before use.

## Per-agent virtual key

A placeholder `agent-key.json` for native `POST /key/generate`:

```json
{
  "key_alias": "agent-<name>",
  "team_id": "<customer-team-id>",
  "models": ["<allowed-gateway-model>"],
  "max_budget": 5,
  "budget_duration": "7d",
  "rpm_limit": 30,
  "tpm_limit": 200000,
  "duration": "30d",
  "metadata": {"agent": "<name>", "owner": "<owner>", "purpose": "<purpose>"}
}
```

Deliver only the returned consumer key to that agent's private credential
custody. Keep the administrative session and vendor key separate. Rotate or
revoke the virtual key through the native key lifecycle without distributing
provider credentials to consumers. Automatic broker issuance is not assumed.

## Client settings

| Client | Customer configuration |
| --- | --- |
| OpenAI SDK / Agents SDK | `OPENAI_BASE_URL=https://gateway.example/v1`; `OPENAI_API_KEY` receives the restricted virtual key through private custody |
| Codex CLI | Configure the LiteLLM model provider and its base URL; its `env_key` names the privately supplied consumer-key variable |
| Claude Code / Agent SDK | Use the customer's gateway base URL and consumer key only when the deployed gateway supports the required Anthropic route |

A direct HTTP client can likewise read an authenticated curl config from a
private file. The URL, model alias and tool definitions are configuration; the
consumer key must not be embedded in an argument, checked-in example or trace.

## Activation and transport changes

After native credential/model registration, test a bounded real completion for
each configured credential slot, then an actual agent round trip with a tool
call and final response. Check model allowlist rejection, exhausted budget,
expiry and revocation separately; a provider completion does not establish those
denials. Verify the specific client protocol being used, including Anthropic
`/v1/messages` where applicable. Preserve sanitized outcomes, not keys or bodies.

Changes to the runtime's standard HTTP proxy or transport configuration belong
to reviewed runtime delivery. Native `POST /config/update` is not a reliable way
to clear already-created transport/client caches: use an authorized runtime
rollout and verify the new configuration and bounded provider call afterward.
This transport rollout requirement does not turn ordinary credential/model
application records into a per-change GitOps workflow.
