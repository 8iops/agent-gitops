"""Render the reviewed one-line native route fix for the existing helper."""
import argparse
import json
import shlex
from pathlib import Path
from activation import LOCK, render

FIXED_LINE = '    if ! ip route show table "${ROUTE_TABLE}" | grep -Eq \'^local (default|0\\.0\\.0\\.0/0) dev lo([[:space:]]|$)\'; then'

def repair_route(snapshot):
    render(snapshot,'network')
    if 'restricted-egress-net-d2167f9' not in snapshot.get('ephemeralContainerNames',[]):
        raise ValueError('existing exact helper required')
    old=LOCK['nativeNetScriptSHA256'];new=LOCK['nativeNetRouteFixedSHA256']
    command=f'''set -euo pipefail
umask 077
native=/usr/local/bin/cube-proxy-iptables-init.native-d2167f9.sh
test ! -L "$native"
current="$(sha256sum "$native" | cut -d' ' -f1)"
if test "$current" != {new}; then
  test "$current" = {old}
  temporary="$(mktemp /usr/local/bin/.re8ch-native-route.XXXXXX)"
  trap 'rm -f "$temporary"' EXIT
  {{ head -n 114 "$native"; printf '%s\n' {shlex.quote(FIXED_LINE)}; tail -n +116 "$native"; }} > "$temporary"
  chmod 0755 "$temporary"
  test "$(sha256sum "$temporary" | cut -d' ' -f1)" = {new}
  mv "$temporary" "$native"
fi
/usr/local/bin/cube-proxy-iptables-init.sh up
/usr/local/bin/cube-proxy-iptables-init.sh status
'''
    return {'pod':snapshot['metadata'],'controller':snapshot['controller'],'cubelet':snapshot['cubelet'],'container':'restricted-egress-net-d2167f9','nativeOriginalSHA256':old,'nativeFixedSHA256':new,'command':['/bin/bash','-ec',command]}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--snapshot',required=True,type=Path);a=p.parse_args()
    print(json.dumps(repair_route(json.loads(a.snapshot.read_text())),indent=2))
