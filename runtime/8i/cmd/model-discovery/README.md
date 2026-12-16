# Delegated model discovery

The optional /model-discovery binary listens only on 127.0.0.1:8789. Route the reviewed GET /v1/models from a dedicated supplier HTTPS audience through a local ingress. Keep this separate from LiteLLM's upstream origin. No route is installed by the image build.

The customer credential broker must atomically project /run/8i-model-discovery/grants.json as a read-only private file readable by the runtime UID, mode 0400. Pin Issuer, Audience, Tenant, Owner, Binding (the active tool binding reference), Gateway (LiteLLM HTTPS origin), SigningKey (trusted public RS256 JWK with kid) and Callers. Each caller requires Subject, VirtualKey, Models and RFC3339 Until. Use only that subject's current scoped key. Never supply a master key, UI client secret or another subject's key. Remove revoked entries immediately. Missing bindings fail closed. Replace the public verification key when the issuer rotates it.

Commerce publication must follow supplier review, identity and audience verification, live model visibility checks with delegated authority, and cross-tenant refusal. The feature issues no credentials and has no account management or model generation route.
