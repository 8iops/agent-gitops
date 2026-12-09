# 8i supplier and customer-data boundary

[The supplier declaration](../contracts/supplier.json) records product ownership
and the existing customer profile references. It creates no installation, runtime
grant or health evidence. The customer relationship declaration is maintained in
[RE8CH's consumer registry](https://github.com/re8ch/service-backend/tree/main/contracts/supplier-consumers).

The supplier owns generic code, interfaces, package publication, installation
protocol and product tests. The customer owns its instance configuration, identity
mappings, business data, credential custody, installation authorization and real
consumer acceptance. Test data is synthetic. Credentials stay in approved secret
systems; public source contains only reviewed non-secret references.

Existing customer profiles are historical delivery inputs awaiting reviewed
extraction, not generic product defaults. Inventory each profile before moving
it, establish its customer-controlled private destination and preserve required
immutable artifact and signer provenance. Customer data leaving RE8CH does not
belong in public supplier source. No actual customer records, private mappings
or credentials are to be introduced here as migration fixtures.

RE8CH and Atlantic are separate 8i customers. Their component selections already
exist under `modules/8i/components/customers`. Keep per-customer identity, target,
accepted package, state and receipt independent. Atlantic is deliberately excluded
from the main-cluster scheduled SSA replay; its independent reconciliation and
native invitation require separate acceptance. Never substitute main credentials.

Follow [the existing customer-native boundary](CUSTOMER-NATIVE-BOUNDARY.md).
Legacy SSA and customer-native installation are distinct writer modes. Migration
requires explicit ownership handoff per installation, not simultaneous writers.
Optional reporting consent and scoped collection authorization remain independent;
this declaration does not enable collection or infer health from a native receipt.
