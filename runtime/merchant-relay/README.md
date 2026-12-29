# Merchant relay

Deploy as an isolated, non-root Pod with a read-only filesystem. Restrict
ingress by workload identity to its one TCP listener (Meta 18081, YouTube
18082, Instagram 18083, TikTok 18084, Metricool 18085).
Restrict egress to cluster DNS and
mihomos-node-cn-local.egress-fabric.svc.cluster.local:17891. No credentials,
dynamic destinations or content logs are used.

Only a fixed HTTP/1.1 CONNECT authority with matching Host and visible TLS
ClientHello SNI is admitted. The local 200 permits inspection of ClientHello.
Upstream connection failures then close the socket. The relay cannot inspect
encrypted inner names, HTTP requests or responses. It does not terminate TLS.
The connection lifetime is capped at one hour and 96 sockets per listener.
Use TCP probes. Build and attest with merchant-relay-release.yml.

The Metricool listener permits its three existing site hosts and only
`accounts.google.com` and `www.gstatic.com` for Google sign-in. Its login and
callback remain in the Metricool workspace. YouTube cookies and redirect
hosts are outside its scope. Verify the selected brand after sign-in.

The Agent 001 Chrome pilot listener on TCP 18086 stays disabled unless
`MERCHANT_CHROME_PILOT=agent001`. Grant access only to the named launcher.
The sign-in targets are accounts.google.com, accounts.gstatic.com,
oauth2.googleapis.com and www.gstatic.com. Chrome 159.0.8154.112
[enclave and vault traffic](https://github.com/chromium/chromium/blob/159.0.8154.112/device/fido/enclave/constants.cc)
uses enclave.ua5v.com and cryptauthvault.googleapis.com.
[Chrome Sync](https://github.com/chromium/chromium/blob/159.0.8154.112/components/sync/base/sync_util.h)
uses clients4.google.com. All seven names require CONNECT on 443 and matching SNI.
[Google hostname guidance](https://support.google.com/chrome/a/answer/6334001)
also lists shared endpoints such as www.google.com and www.googleapis.com.
Those remain blocked because a CONNECT relay cannot constrain URL paths.
Check sign-in, sync and passkey enrollment separately before rollout.
Remove the flag and Service port after withdrawing the guest's network access.

Meta (18081) also admits the seven Chrome Profile targets over TLS through
the same Mihomos upstream. This does not grant access to the pilot listener.
Meta alone additionally admits www.google.com:443 for the post-auth redirect, including all paths on that origin.
