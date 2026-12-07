# Isolated actual-provider acceptance

This is opt-in destructive testing of dedicated local canary data, never a
production test. `check.py` requires a private mode-0600 JSON state file from the
local disposable stack: runtimeURL (127.0.0.1), https (localhost), verified OIDC
tokens and connection refs for alice/bob/admin, local native account IDs,
mailMarker/recipientMail, eventId/contactId, and fileHref. It never prints tokens.
All mail recipients are the two local canaries. It creates one credential-free
local account and one local mail per run. Keep state/results outside Git.

Run with the repository-pinned QA dependency:

```
EIGHTI_REAL_PROVIDER_STATE=/private/canary/state.json \
  uv run --no-project --with schemathesis==4.35.0 python runtime/8i/qa/real_provider/check.py
```

`main.go` is only a macOS local-CA launcher: it calls production Open, NewOIDC,
ConfigureStalwart and Handler with process-local trusted test CAs. It provides no
fake principal/resolver. Linux deployment must use the original product cmd and
configured CA trust; this launcher is not its release entrypoint.

Provider image: `ghcr.io/stalwartlabs/stalwart@sha256:b9da4df8b4efc06bc926dd6e990bdeb0ad7b9261a7c3893d74b0461a00bb389b`.
PostgreSQL18 image: `postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5`.
Publish only dedicated loopback HTTPS/HTTP ports, no SMTP ports. Configure native
public URL to the exact HTTPS origin, trust its local certificate, create only
local `canary.test` accounts, and apply canonical product migrations with a
separate migrator. Run the product as its DML-only runtime role.
