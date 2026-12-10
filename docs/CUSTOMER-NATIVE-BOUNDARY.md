# Independent product and customer-native invitation

8i is an independent software product. RE8CH is an invited customer, not the
product's parent authority. An explicit reviewed customer-native invitation may
authorize 8i to install, reconcile and revoke its own exact product inventory
with customer-issued scoped credentials. Existing legacy release contracts keep
their existing writer until an explicit handoff; invitation does not silently
adopt their objects or reuse their credentials.

The invitation must bind the customer, immutable cluster/namespace identity,
installation record and Lease UIDs, inventory and disposition, approved plan and
credential custody/expiry. The native installer still verifies its UID/CAS,
non-forced ownership and plan approval boundaries. An optional `grantDigest` in
the identity file is only a commitment to the reviewed invitation, not proof of
Kubernetes authorization. Actual API authentication, admission and RBAC remain
the enforcement boundary. No declaration creates privileges.

Customer administration grants or revokes the scoped identity. 8i operates the
invited inventory; neither installation nor reporting gains general cluster,
canonical identity, database ownership or Secret-reading authority. Secret
references mounted into the runtime are distinct from permission to read their
values. Persistent data is retained according to the approved product contract.

A native success receipt records application of the approved package, not
workload readiness or customer business acceptance. Public reporting is a
separate optional, read-only grant. Its removal does not uninstall the product;
removing installation credentials does not itself revoke existing data or users.

On revoke, `runtimeArtifact` and the installation profile describe the last
successful recorded application, never the invoking lock. Legacy records without
artifact evidence report `runtimeArtifact: null`. This is historical application
evidence, not a claim that a partially completed reconcile ran that exact image.
`packageDigest` always identifies the approved executing package; `objectsDigest`
on revoke retains the recorded inventory commitment. Revocation preserves the
recorded component owners and retained references rather than replacing them
with metadata from a newer invoking package.
