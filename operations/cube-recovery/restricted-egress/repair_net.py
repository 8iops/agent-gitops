"""Render exact existing-helper configuration; no Kubernetes or network writes."""
import argparse
import hashlib
import json
from pathlib import Path
from activation import LOCK, render


def repair(snapshot):
    # Reuse all Pod/controller/Cubelet/CIDR validation. Do not append a container.
    render(snapshot,'network')
    if 'restricted-egress-net-d2167f9' not in snapshot.get('ephemeralContainerNames',[]):
        raise ValueError('existing exact helper required')
    cidr=snapshot['networkCIDR']
    wrapper=f'#!/bin/bash\nset -euo pipefail\nexport CUBE_SANDBOX_NETWORK_CIDR={cidr}\nexec /usr/local/bin/cube-proxy-iptables-init.native-d2167f9.sh "$@"\n'
    expected=hashlib.sha256(wrapper.encode()).hexdigest()
    nativehash=LOCK['nativeNetScriptSHA256']
    fixedhash=LOCK['nativeNetRouteFixedSHA256']
    script=f'''set -euo pipefail
umask 077
script=/usr/local/bin/cube-proxy-iptables-init.sh
native=/usr/local/bin/cube-proxy-iptables-init.native-d2167f9.sh
test ! -L "$script"
current="$(sha256sum "$script" | cut -d' ' -f1)"
if test "$current" = {expected}; then
  native_current="$(sha256sum "$native" | cut -d' ' -f1)"
  test "$native_current" = {nativehash} || test "$native_current" = {fixedhash}
else
  test "$current" = {nativehash}
  test ! -e "$native"
  cp "$script" "$native"
  chmod 0755 "$native"
  test "$(sha256sum "$native" | cut -d' ' -f1)" = {nativehash}
  temporary="$(mktemp /usr/local/bin/.re8ch-egress-net.XXXXXX)"
  trap 'rm -f "$temporary"' EXIT
  cat > "$temporary" <<'RE8CH_NATIVE_CONFIG'
{wrapper}RE8CH_NATIVE_CONFIG
  chmod 0755 "$temporary"
  test "$(sha256sum "$temporary" | cut -d' ' -f1)" = {expected}
  mv "$temporary" "$script"
fi
"$script" up
"$script" status
'''
    return {'pod':snapshot['metadata'],'controller':snapshot['controller'],'cubelet':snapshot['cubelet'],'container':'restricted-egress-net-d2167f9','nativeScriptSHA256':nativehash,'wrapperSHA256':expected,'command':['/bin/bash','-ec',script]}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--snapshot',required=True,type=Path);a=p.parse_args()
    print(json.dumps(repair(json.loads(a.snapshot.read_text())),indent=2))
