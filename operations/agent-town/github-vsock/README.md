# Private Cube GitHub channel

Run one dedicated pair per verified VM. The guest root process runs
`python3 channel.py guest`. It owns the 0600 GitHub installation socket
under the existing private relay directory. The host process runs
`python3 channel.py host` in a private mount namespace with only that VM's
VMM socket directory at /run/8i-vmm and the corresponding installation
reader directory at /run/8i-github. The host reader must run as UID 65532
and enforce the active customer policy on every read. Do not expose the VMM
directory to untrusted code. Check that Cube port 43879 is available first.

Provision separate TLS 1.3 identities under /run/8i-channel on the host
and /root/.re8ch/relay/channel in the VM. Each directory must be mode 0700.
Use owner-only regular files key.pem, cert.pem and peer.pem. Each endpoint
holds its own locally generated private key. Exchange only the verified
self-signed leaf certificates, with CA false, one unique pair per VM.
The host certificate needs the DNS SAN installation. Bound their validity
to the customer authorization. No shared CA or App credential belongs here.
The reader's policy and signing key remain on the host.

The channel reopens trust material per request, accepts only the original
read paths and discards caller headers. Revoke at the reader first. Stop
the pair before replacing the VM or reader. Inspect an existing socket
before restarting. A transport test alone cannot establish an Agent receipt.
