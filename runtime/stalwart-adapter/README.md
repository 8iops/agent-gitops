# 8i native Stalwart data adapter

Independent Go module extracted from the real native JMAP/DAV client. No
service-backend package, tenant-mcp binary, kubectl, cluster credentials or RE8CH
endpoint is imported or required. Source hashes record provenance, not a runtime
import. Fixed HTTPS customer origins and loopback HTTP protocol fixtures are
supported; redirects and cross-origin references are rejected.

`Handler` is an executable `http.Handler` with 25 typed read/mutation routes described
by `api/product/stalwart/openapi.json`. The embedding 8i service supplies `Resolve`:
it must authenticate the request, authorize the exact connection, resolve fresh
scope/account/expiry/revocation and retrieve provider material through customer
custody. Request JSON cannot choose identity, endpoint, account or credentials.
Missing resolver fails closed. Provider errors are sanitized and never retried.

`New(Principal, Access, origin)` also exposes the full extracted native data
client: mailboxes/query/read/attachments, addressbooks/contact query/read,
calendars/event query/read, state-bound calendar response planning/apply, and
DAV own-file discovery/list/read/download. The extracted data client is complemented by the bounded mutation layer described
below. Calendar and mail writes require the external durable plan/idempotency boundary
described below. The read adapter is not a standalone authenticated
server deployment or a replacement for production credential custody.

Run `go test -race ./...`. Original protocol fixtures test real client HTTP
requests, scope/account isolation, expiry/revocation, same-origin/traversal,
response limits and calendar state preconditions. Typed HTTP fixture proves
unauthorized connections cause no provider traffic and no credential response.
No production mailbox or messages are modified by these tests.

Each missing lifecycle, live acceptance and Schemathesis/Rust CLI gate is
explicit in `api/product/coverage.json`; a Scalar page is not full qualification.

## Bounded mutation APIs

The adapter now includes mail-send plan/apply, calendar-response plan/apply,
account/domain read and description/quota update plan/apply, and credential-free
ordinary account provisioning plan/apply. HTTP routes are declared in OpenAPI.
Mutations require an injected durable `Journal`; the adapter ships no in-memory
production fallback. Claim must atomically bind owner, connection, expiry and
idempotency and persist unknown before releasing one-time write authority.
Failures never automatically replay. Mail persists the created draft receipt
before submission, and returns `deliveryVerified=false` even after native
submission succeeds. Provisioning deliberately returns credentials/login false;
external IdP/SCIM or write-only custody must supply authentication separately.

Native management method names and account type are grounded in Stalwart's
[Account reference](https://stalw.art/docs/ref/object/account/) and
[account management guide](https://www.stalw.art/docs/auth/accounts/manage/).
The account creator accepts only ordinary User name/domain/description; callers
cannot pass passwords, roles, permissions, arbitrary methods or native patches.
Deleting an account is not a safe credential revoke and is not implemented.

Management additionally requires an explicit customer-owned allowed-domain list.
Account reads and updates reject objects outside it; provisioning rechecks the
bound domain at apply. A generic platform-admin flag alone grants no domain.

## Native AppPassword profile

`CredentialManager` implements native AppPassword rotation and revocation through
Stalwart's authenticated `x:AppPassword` methods. Its initial `smtp-submit` profile
uses `Replace` with only `authenticate` and `emailSend`, matching the native
[SMTP app-password profile](https://stalw.art/docs/auth/authentication/app-password/).
It never accepts an account, native permission map, secret or provider ID from
the public caller. The customer resolves the exact account and opaque old
credential reference. The generated secret is deposited directly into write-only
custody and is excluded from plans, journal evidence and API return values.

Replacement creation is one-shot. The old credential remains valid until the
new opaque reference is stored, authenticated by custody Probe and activated.
Revocation destroys only the exact old native ID under its state precondition,
reads absence back, then marks custody revoked. Unknown results require inspection,
never automatic duplicate creation. Native fixture tests cover success, failed
replacement authentication retaining the old credential, and replay denial.

This library profile is not mounted as a public HTTP endpoint yet; installing
without a customer custody implementation must report unavailable. SSO/SCIM are
not implemented by this adapter and are not inferred from AppPassword support.
See `api/product/stalwart/credential-profile.json` for the exact capability.

## Contract gate

Run `uv run --with schemathesis==4.29.1 python api/product/stalwart/qa/contract.py`
from the repository root. It starts the real Go Handler and a local native
JMAP/DAV provider fixture, tests all 21 operations with all thirteen registered
checks, generated positive and negative cases and stateful plan/apply/replay.
It does not claim production OAuth, custody, PG-journal or Stalwart acceptance.

Registry management uses `snapshot-checked` consistency: real Stalwart 1.0.1
`x:Account/get` and `x:Domain/get` omit state, and registry set does not implement
client `ifInState` CAS. Plans bind the exact approved fields/domain snapshot;
apply re-reads them, rejects stale plans, performs only the approved patch and
verifies native readback. An external writer can race between fresh read and
write; `nativeCAS=false` and `externalConcurrentWriterWindow=true` are explicit
in plan and apply receipts. Unknown results cannot replay. Credential rotation
and revocation remain library-only and their native-state prerequisites are
not proven by management snapshot support.

### Actual provider acceptance profile

The opt-in `runtime/8i/qa/real_provider/check.py` targets an isolated, loopback-only
Stalwart 1.0.1 stack and the product HTTP mount with verified OIDC, ordinary 0600
customer credential files and a non-superuser PostgreSQL runtime. It exercises all
21 operations and their schema checks; fixture-generated tests remain separate.
The actual-provider profile uses inherited native AppPasswords. Credential
rotation/revocation library routines are not mounted HTTP capabilities and are
not included in this profile. They still require native state/conditional-write
semantics that the tested registry API does not provide; do not advertise their
fixture success as actual-provider credential lifecycle acceptance.

The macOS acceptance launcher installs an explicit process-local test CA while
retaining production identity/provider handlers. This does not prove the Linux
image entrypoint, customer Secret projection or one-command installation; those
require the separate deployment acceptance. No production credentials are inputs.

### Atlantic account management

Publish the authenticated 8i service with Pillars PublicEdge. The CLI discovers
the same operations from its bundled copy of `/api/stalwart/openapi.json`.
Keep provider credentials and origins in the installation binding.

`admin_accounts_query` takes connectionRef, domainId, position and limit (1–50).
The adapter checks every returned ID and domain before projecting the page.
Use `admin_read` to fetch the exact account before planning a change.
For ordinary users, `admin_update_plan` accepts complete same-domain alias and
group maps, locale, timeZone and loginBlocked. Unblocking removes a local
authenticate denial and leaves inherited policy in control. Custom permissions
and administrator promotion cannot be set through this operation. Changes use
the same approval, snapshot check and readback as quotas.
Blocking new authentication does not revoke sessions or delete mailbox data.
Live acceptance requires an authorized management connection and an independent
user-level JMAP check. The existing runtime image remains unqualified for this
component until the new interface is built and checked on the customer instance.

### Business contacts and shared calendars

Use `contacts_write_plan` with a connectionRef, a writable address book ID in
`collection`, `name`, and `email`. Include the existing card `id` to update
the full name and work address while retaining unrelated fields. Save the
verified ID on creation. The connection needs contacts.read and contacts.write.
For an existing visible shared calendar, `calendar_subscribe_plan` takes its
`id` and a connectionRef with calendar.read and calendar.subscribe. Subscription
sets isSubscribed and does not import arbitrary URLs or publish project events.

Use the matching `_apply` operation with connectionRef, planHash and a fresh
idempotencyKey. The journal allows only one claim per plan. After a lost
response, check current provider state before making another plan. These API
changes do not provision credentials or modify existing grants.
