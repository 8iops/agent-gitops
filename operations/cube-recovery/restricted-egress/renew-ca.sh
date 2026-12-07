#!/bin/bash
# Reviewed in-container maintenance. Never export or replace the existing key.
set -euo pipefail
umask 077
ca=/etc/cube/ca
lua=/usr/local/openresty/nginx/lua/cert_signer.lua
nginx=/usr/local/openresty/nginx/sbin/nginx
test "$(stat -f -c %T /dev/shm)" = tmpfs
test "$(readlink "$ca")" = /dev/shm/re8ch-egress-ca
test ! -L "$ca/cube-root-ca.key"
test "$(stat -c %a "$ca/cube-root-ca.key")" = 600
mkdir "$ca/maintenance.lock"
cp "$ca/cube-root-ca.crt" "$ca/maintenance.lock/previous.crt"
cp "$lua" "$ca/maintenance.lock/previous.lua"
rollback() {
  result=$?
  trap - EXIT
  if test "$result" != 0; then
    cp "$ca/maintenance.lock/previous.crt" "$ca/cube-root-ca.crt"
    cp "$ca/maintenance.lock/previous.lua" "$lua"
    "$nginx" -t >/dev/null 2>&1 && "$nginx" -s reload >/dev/null 2>&1 || true
  fi
  rm -rf "$ca/maintenance.lock"
  exit "$result"
}
trap rollback EXIT
# Scope cache entries by CA generation. Shared policy state survives reload.
original=59227e7f0ed162edd9f411b2bfe3f73dfe5cdbb23790edb162f7d74132dbb890
current=$(sha256sum "$lua" | cut -d' ' -f1)
if test "$current" = "$original"; then
  cp "$lua" "$ca/cert_signer.before-maintenance.lua"
  sed 's/local key = sni or ("ip:" .. (dst_ip or "unknown"))/local key = CA_CERT:get_serial_number():to_hex() .. ":" .. (sni or ("ip:" .. (dst_ip or "unknown")))/' "$lua" > "$ca/cert_signer.next.lua"
  test "$(sha256sum "$ca/cert_signer.next.lua" | cut -d' ' -f1)" = c2349a85219a8bfab92a44d39dd6522eef14a91b849376ad53d5d6a723b1b522
  cat "$ca/cert_signer.next.lua" > "$lua"
else
  test "$current" = c2349a85219a8bfab92a44d39dd6522eef14a91b849376ad53d5d6a723b1b522
fi
# Renew well before expiry. New root uses the SAME private key and subject;
# public trust refresh is mandatory before every remote Agent task.
if ! openssl x509 -in "$ca/cube-root-ca.crt" -checkend 1209600 -noout >/dev/null; then
  openssl req -x509 -new -key "$ca/cube-root-ca.key" \
    -out "$ca/cube-root-ca.next.crt" -days 30 \
    -subj '/CN=RE8CH bounded sandbox egress bootstrap' \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' >/dev/null 2>&1
  # Check public-key continuity, self-signature and lifetime before promotion.
  old=$(openssl x509 -in "$ca/cube-root-ca.crt" -pubkey -noout | openssl sha256)
  new=$(openssl x509 -in "$ca/cube-root-ca.next.crt" -pubkey -noout | openssl sha256)
  test "$old" = "$new"
  openssl verify -CAfile "$ca/cube-root-ca.next.crt" "$ca/cube-root-ca.next.crt" >/dev/null
  openssl x509 -in "$ca/cube-root-ca.next.crt" -checkend 2505600 -noout >/dev/null
  cp "$ca/cube-root-ca.crt" "$ca/cube-root-ca.previous.crt"
  mv "$ca/cube-root-ca.next.crt" "$ca/cube-root-ca.crt"
fi
# Native config validation and graceful reload rerun init_by_lua. No process,
# Pod, Cubelet or guest restart; generation prevents old shared leaf reuse.
"$nginx" -t
"$nginx" -s reload
openssl x509 -in "$ca/cube-root-ca.crt" -noout -dates -fingerprint -sha256
