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
