# Town charter: who supplies, who buys, what the town owns

[contracts/town.json](../contracts/town.json) is the machine-readable form.

agent-gitops is run as an industrial town. It owns its production lines
(delivery, agent execution, agent presence, the 8i product and measurement) and
buys host services from suppliers. Every product it runs for someone else is a
separate customer.

| Party | Role | What crosses the boundary |
| --- | --- | --- |
| RE8CH cluster | Supplier: compute, storage, networking, **identity provider** | OIDC issuer, organization resolver, scoped SSA executor |
| RE8CH | Partial customer | 8i installation profile, tenant tool facade |
| Atlantic | Supplier: **mail**, provided by Stalwart | Stalwart HTTPS API through opaque credential references |
| Independent products | One customer each | Own installation record, credentials, acceptance |

## Changes from the earlier model

- `contracts/supplier.json` described 8i as supplier and RE8CH/Atlantic as
  customers. Atlantic is now a supplier (mail) and RE8CH is both supplier
  (cluster, IdP) and partial customer. supplier.json stays until its consumers
  are migrated.
- `re8ch/agent-town` is imported with history into `town/presence/`. Its
  workflows under `town/presence/.github/` are inert here. Cutover (heartbeat
  secret, repository_dispatch senders, Worker deploy, Pages) is a separate step,
  after which the old repository is archived.
- Measurement is a town-owned capability: see [TOWN-MEASUREMENT.md](TOWN-MEASUREMENT.md).
