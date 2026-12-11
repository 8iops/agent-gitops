# Town measurement

Measurement follows the [town charter](TOWN-CHARTER.md): every metric belongs to
one party and one boundary. A metric answers "did this boundary deliver what it
promised", not "did a workflow turn green".

## Layers and owners

| Layer | Question | Metrics | Source | Collector | State |
| --- | --- | --- | --- | --- | --- |
| Production line (town) | Does the town produce working changes? | AgentTown run success and failure class, PR merge rate, rework, open-to-merge time | GitHub Actions and PR API | `operations/rsi/ledger.py` (`rsi-ledger.yml`, daily) | Running |
| Production quality (town) | Are agents getting better? | Hidden-test pass ratio per agent configuration | `rsi/` eval set | RSI thread | Running |
| Supplier: RE8CH cluster | Is compute and IdP available? | OIDC discovery/JWKS availability and latency, token rejection rate, SSA executor success, node capacity headroom | IdP endpoints, executor receipts, Prometheus | `town.py supplier` | Running once `TOWN_SUPPLIER_TARGETS` is set |
| Supplier: Atlantic (Stalwart mail) | Is mail available to the town? | Stalwart API availability, adapter error code mix, MutationJournal Unknown rate | Stalwart adapter receipts | `town.py supplier` | Running once `TOWN_SUPPLIER_TARGETS` is set |
| Customer: each product | Did the customer get the outcome? | Capability gate advanced (`product/capabilities.json`), acceptance runner pass, installations healthy | `product/release-acceptance.json` gates, `customers/customers.json` | `town.py customer` | Running |

## Rules

- One record per party per day, append-only JSONL, coarse time, no personal
  data, following the shared public-evidence privacy contract.
- A supplier metric is read through the declared supplier interface only, never
  with supplier admin credentials.
- RE8CH appears twice: as a supplier (cluster, IdP) and as a customer. Its
  records stay separate.
- Execution evidence (SSA applied, CI green) is not an outcome metric.

## Order of work

1. `operations/rsi/town.py supplier` (workflow `town-measurement.yml`) probes the RE8CH IdP
   (OIDC discovery + JWKS) and records availability and latency.
2. Add Stalwart availability from the adapter's public health and error shape.
3. Add a `customer` subcommand that turns `product/capabilities.json` and
   acceptance reports into a per-customer gate record.
4. One daily report combining all layers, in the existing `rsi-ledger.yml`.

## Mail end to end

`operations/rsi/mail_probe.py` (job `mail-end-to-end`, environment
`town-mail-probe`) runs as the dedicated agent `town-mail-probe@re8ch.com`:
re8ch-identity token, JMAP session, send to self, receive, read calendars, then
log out and check the old token is refused. Records carry only step and ok.
Variables: `MAIL_PROBE_ISSUER`, `MAIL_PROBE_APIKEY`, `MAIL_PROBE_JMAP`.
Environment secrets: `MAIL_PROBE_EMAIL`, `MAIL_PROBE_PASSWORD`.

The revoke step may fail by design of stateless JWTs: if Stalwart only checks
the signature, a logged-out token stays valid until it expires. A failure there
is a real finding about revocation latency, not a probe bug.
