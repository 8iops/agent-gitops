# Bounded read-only AI launch

`eighti ai-run --profile customer-ai.json --prompt-file prompt.txt` consumes the
existing 8i Catalog REST API and an OpenAI-compatible LiteLLM gateway. It does not
install a gateway or require tenant-mcp, Pillars, an agent execution service, or
changes to the five fixed MCP tools. Tool results are sent to the selected model;
select only customer-approved data and tools for that model.

The customer-owned profile must be a caller-owned ordinary mode-0600 file. Its
allowlist is an explicit customer assertion that each selected tool is read-only;
publisher hints and model instructions cannot grant this authority. An exact
published revision is mandatory. The current authenticated Catalog must contain
each exact server/revision/tool, and every argument object is validated against
that approved inline schema locally and again by the product. Schema references
and identifiers are refused rather than fetching external/file schemas.

```json
{
  "product": {
    "origin": "https://eighti.customer.example",
    "caPemFile": "/private/customer-ca.pem",
    "tokenFile": "/private/customer-oidc-bearer"
  },
  "modelGateway": {
    "origin": "https://models.customer.example",
    "caPemFile": "/private/model-gateway-ca.pem",
    "tokenFile": "/private/scoped-litellm-virtual-key"
  },
  "model": "openai/customer-approved-model",
  "allowedTools": [{
    "serverRef": "approved-tools",
    "revisionRef": "rev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "toolName": "approved_read",
    "readOnly": true
  }],
  "maxRounds": 3,
  "maxToolCalls": 2
}
```

Use a gateway-issued per-agent virtual key limited to the model, budget, rate and
expiry; upstream vendor keys stay in LiteLLM. Configure the approved gateway's
credential custody through its supported customer administration path. The CLI
does not read Kubernetes Secrets, issue keys, accept keys on command arguments,
or substitute personal subscription credentials. OIDC and model keys are read
fresh from protected files before each request. Files are opened once with
O_NOFOLLOW/O_NONBLOCK, checked for UID/mode/regular-file/size, and read by that FD.
Both configured CA files must be ordinary caller-owned files without group/world
write permission. Origins require HTTPS without userinfo, paths or query;
redirects and automatic HTTP retries are disabled.

Hard ceilings: 1–4 model rounds, 1–8 total tool calls, 16 allowed tools, 16 KiB
prompt and arguments, 64 KiB request/transcript, 256 KiB response, 8 KiB per tool
result, 16 KiB final answer, 1024 output tokens per model request, 30 seconds per
HTTP request and 120 seconds for a run. The entire model-selected batch is
validated before its first invocation. Duplicate tool-call IDs, unapproved tools,
invalid arguments, mismatched product linkage, upstream tool errors, abnormal
model finish states and exhausted limits stop the run. No invocation is retried
after an unknown response.

Successful output separates a generated `runCorrelation`, actual model HTTP
`modelRequestIds` (when supplied), and product `operationIds`. The correlation is
also sent as `X-8i-Run-Correlation`; this does not assert the server persists that
header. Stop errors retain a sanitized receipt with known IDs and explicitly
state that outcomes may be unknown. Product operation lookup is the authority
for each persisted operation. Provider output is untrusted; known current and
previously read bearer values are redacted from successful output. No token or
raw provider failure body is logged. Keep business outputs private as appropriate.

Transport tests use real TLS HTTP servers and cover endpoint-specific custody,
selection/arguments, read-only/revision constraints, remote-schema rejection,
redirection, oversize/round limits, tool errors, lost acknowledgements and no
replay. A local model protocol fixture plus the actual independent Linux 8i
runtime, real Keycloak identity and its real self-MCP published tool is a separate
integration proof. It is not a claim that a real model vendor chose the tool.
Actual LiteLLM/OpenAI acceptance must use the gateway's existing upstream through
a usable scoped virtual-key custody, without exporting that upstream key.

`modelRequestIds` remains the compatible list of actual `X-Request-ID` values;
other identifiers are never substituted into that list. The additional typed
`modelCalls` array records each attempted model request's sequence and known HTTP
status. Its nullable `requestId`, `gatewayCallId`, `providerRequestId`, and
`completionId` each contain `{value, source}` with the exact response header name
or `response.body.id`. Header IDs are captured before reading/validating the body,
so Stopped receipts retain them on HTTP errors or malformed JSON. A completion
ID requires a valid JSON body's string `id`. Missing/invalid IDs remain null.
All these fields are redacted with the current and previously read bearer values,
including a token rotated while a response was in flight. These are client
observations, not a claim that the server persisted the run correlation header.
