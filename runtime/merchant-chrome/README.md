# Private Linux Chrome guest

Prepare a fresh disk for one approved primary Google identity on a private
amd64 Linux builder with KVM, QEMU, genisoimage, netcat, GnuPG and Python 3.
The isolated installer uses a build-only HTTPS CONNECT proxy on the
builder's loopback port 17891. Supply the primary address on standard input
in a private working directory. Keep all generated files private. The seed
and disk contain the primary identity. Never check them into Git or publish
the installed Chrome binary.

`bake.sh` verifies the pinned Debian image hash and Google's signed package
index. The guest validates the specific Chrome package hash, installs XFCE
and official Chrome Stable and shuts down. Keep the resulting raw disk and
checksum together. Give the disk a single writer on an isolated persistent
volume with at least 16 GiB capacity. Build each additional identity from
clean sources. Never clone a provisioned disk. Refreshing a pinned package
requires review and a new image build.

Use the hypervisor's private graphical console through an authenticated
owner-only gateway. Anyone who opens that console can operate the desktop
as the local merchant user. The image boots into XFCE automatically with no
network login or remote debugging server. Keep the guest NIC detached until
the dedicated network policy and gateway have passed acceptance. Disable
console recordings and automated input during account setup.

Use Passwords and Keys (Seahorse) to create the login keyring if missing,
make it the default and unlock it locally. Open Merchant Chrome from the
application menu. Check managed policies in chrome://policy before sign-in.
The primary sign-in restriction applies to Chrome's primary identity only,
so merchant web accounts still require separate isolation. The owner must
review Google terms, sign in and unlock Google Password Manager. Verify a
real relying-party challenge and a cold boot before marking authentication
ready. An installed package or available WebAuthn API proves neither.

[Google Linux package key](https://www.google.com/linuxrepositories/)
[Chrome Linux policies](https://support.google.com/chrome/a/answer/9027408)
[Passkeys in Chrome](https://developers.google.com/identity/passkeys/supported-environments)

## Managed relay

For a reviewed online guest use `bake.sh --merchant-relay`. The default
image stays offline. For an existing private disk the identical optional
overlay is [merchant-relay.json](merchant-relay.json), installed offline as
`/etc/opt/chrome/policies/managed/merchant-relay.json` by the authorized disk
owner with mode 0644 and root ownership. Keep the base identity policy.
Never mount a running disk on the builder.

The fixed HTTP proxy transports HTTPS CONNECT to the dedicated relay
listener. Provide cluster DNS for the Service name and restrict guest egress
to DNS and that listener before enabling the NIC. Browser policy alone
cannot restrict traffic from other desktop applications. Verify allowed
HTTPS pages load and an unapproved host fails, then prove an unavailable
relay cannot fall back to direct egress.

Check all managed policies in Chrome after restart. The password manager
and passkey policies permit saving. The owner still needs to unlock the
desktop keyring and complete Chrome sign-in and Google Password Manager
PIN setup. Test a real challenge again after cold boot with recording and
Agent input disabled. Never record the PIN, WebAuthn response or key material.
