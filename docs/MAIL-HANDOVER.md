# Mail server handover

The town consumes mail; it does not run the mail server. [contracts/town.json](../contracts/town.json)
names Atlantic as the mail supplier. This page moves every remaining
mail-server object out of the town without interrupting mail.

## Boundary after handover

| Party | Owns |
| --- | --- |
| Atlantic | desired state in `re8ch/service-backend` under `clusters/re8ch-atlantic/mail-system/`, applied only by its `atlantic-reconcile` workflow. Stalwart install, upgrade, backup, storage, domains, certificates, its published client interface, and trust of tokens issued by re8ch-identity |
| RE8CH | re8ch-identity (the OIDC issuer) and the public edge that forwards mail hostnames to Atlantic |
| Town | the consumer side only: `runtime/stalwart-adapter/`, `api/product/stalwart/`, the Stalwart tool deployment, and the daily end-to-end mail probe |

## Ledger

[contracts/mail-handover.json](../contracts/mail-handover.json) lists each object
that a town contract still writes, its cluster, its single target owner and its
phase. `tests/test_mail_handover.py` keeps the town contracts equal to the
ledger, so no new mail-server object or field can be added here.

## Rules for every step

1. **One writer at a time.** The target writer (for Atlantic: `atlantic-reconcile`) applies the same object with
   server-side apply and `force-conflicts` under its own field manager. Only
   after that, and after mail is verified, the town removes the object from its
   contract. Town contracts keep `prune: false`, so removing a name never
   deletes the live object.
2. **Verify mail before the next step.** Run the end-to-end probe (token from
   re8ch-identity, send, receive, read calendar, revoke, confirm denial) and
   check the Atlantic workloads are Ready. A failed probe stops the sequence;
   roll back by re-running the last accepted town release for that contract.
3. **One object class per pull request**, in phase order. Each PR updates the
   ledger state of the objects it moves.
4. **No data deletion by the town.** Volumes and their legacy data pass to
   Atlantic custody; Atlantic decides retention.

## Phases

| Phase | Objects | Target | Change in this repo |
| --- | --- | --- | --- |
| 0 | none | none | ledger and freeze test (this change) |
| 1 | trust re-assertion CronJob on the Atlantic cluster; the migration stage ConfigMap and the one-shot trust Job are finished and retire | Atlantic tree in service-backend | remove the three `atlantic` contracts and releases |
| 2 | stopped Stalwart copies on the re8ch cluster (StatefulSets, webmail, CronJobs, config ConfigMaps, ServiceAccounts, scrape), client interface ConfigMap, legacy volumes | retire / Atlantic | first set replicas 0 and suspend CronJobs through the existing release; then drop them from the contract |
| 3 | public edge on the re8ch cluster (HTTPRoutes, TCPRoutes, DNS Ingresses, Services, Certificates, Issuer, ReferenceGrant) | RE8CH public edge | drop each object from the contract after the edge writer owns it; one hostname at a time |
| 4 | source | none | delete the finished migration tooling (`operations/stalwart-self-service/`, its tests) and the mail manifests; git history keeps them |

Phase 3 carries live traffic, so it runs last and hostname by hostname. Phases
1 and 2 do not touch the path that serves mail.

## Token trust interface

Atlantic trusts re8ch-identity as an OIDC directory for the mail domain. The
issuer, accepted audience and username claim belong to Atlantic's configuration
after phase 1; RE8CH only keeps the issuer stable and announces key or issuer
changes. The town proves the result daily with the end-to-end probe.
