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

## Upgrade a private disk copy

Use a trusted Linux builder as an unprivileged user with GNU coreutils and
[python3-guestfs](https://libguestfs.org/guestfs-python.3.html). Shut down
the VM cleanly and obtain an exclusive read-only raw export through the
storage owner. Verify its current SHA-256 independently. A digest from
before first boot cannot authenticate an already-used disk.

Run `python3 -I upgrade.py SOURCE.raw APPROVED_SHA256 PRIVATE_OUTPUT_DIR`
from the reviewed source directory with an existing owner-only output
directory. Budget for a full disk copy if reflinks are unavailable. The
script copies first, checks the copy against the approved digest and opens
only the copy in a network-disabled appliance. It recognizes the original
launcher or the current reviewed one. It installs the launcher, fixed relay overlay and a DHCPv4 networkd
match for the single virtio_net NIC. Only the known builder netplan
digest or that exact replacement is accepted. It retains the primary
identity policy and home. Do not attach a second NIC.
It publishes a private disk.img without overwriting existing files and
prints its SHA-256. The output remains sensitive and local.

Before a reviewed replacement, preserve the old disk offline, bind the
candidate exclusively to the same account and check the new checksum.
Do not start both copies. Keep the guest isolated until its DNS, listener
and egress policies have been verified. Use Merchant Chrome to reach
Passwords and Keys. Unlock the existing login keyring, or create one
named login only if missing. Set it as default and reopen Merchant Chrome.
Check the original Chrome profile, policy status, login and a real passkey
assertion before accepting the new disk. To roll back, stop the candidate
and restore the original binding. Changes after the swap need separate
reconciliation.

The initial relay list covers only a login trial. Chrome 159.0.8154.112
[enclave constants](https://github.com/chromium/chromium/blob/159.0.8154.112/device/fido/enclave/constants.cc)
reference enclave.ua5v.com over WSS, cryptauthvault.googleapis.com and
www.gstatic.com. [Chrome Sync](https://github.com/chromium/chromium/blob/159.0.8154.112/components/sync/base/sync_util.h)
references clients4.google.com. These are candidates for separate network
review and real-consumer tests. The upgrade does not grant network access.

## Fix the launcher on an existing private desktop

The minimal image ships dbus-send and does not need gdbus or a
notification daemon. The launcher checks only the default collection
and its Locked flag. It opens Seahorse first when the login keyring
needs attention. A local whiptail dialog supplies setup guidance.

Use the merchant-chrome-user-release workflow on a reviewed main commit.
Download merchant-chrome-user.py.gz. Verify its GitHub artifact attestation
against 8iops/agent-gitops, the exact workflow, refs/heads/main and the
approved source digest. Independently transfer the SHA-256 of that verified
artifact through the authenticated owner session. Compare before unpacking
and executing with /usr/bin/python3 -I as merchant. Do not run as root.

The installer accepts only the recognized old system launcher, updates the
desktop shortcut and user menu, and installs a private executable at
~/.local/bin/merchant-chrome. It preserves the system launcher, managed
Chrome policy, original profile and keyrings. An unknown local entry stops
installation. Use the system upgrade workflow for future clean disks.
