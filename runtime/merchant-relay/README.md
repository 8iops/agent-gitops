# Merchant relay

The existing identity-bound listeners serve public HTTPS on port 443 for
Meta, YouTube, Instagram, TikTok and Metricool. The agent001 flag adds
the dedicated desktop listener on 18086. No site registration is needed.

Keep ingress limited to each workload and egress limited to the cluster
resolver for the Mihomos service and the local Mihomos proxy on 17891.
The relay resolves public hostnames via Google DNS over HTTPS through
Mihomos. It sends the checked IPv4 address to the upstream CONNECT proxy
and forwards the original TLS session with matching SNI. Private and
special-use addresses, literal targets, non-TLS traffic and other ports
are rejected. No credentials or content logs are used.
