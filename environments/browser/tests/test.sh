#!/bin/bash
# The same checks run on every provider. Harbor reads the result from reward.txt.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
set -euo pipefail
test "$(id -u)" != 0
NODE_PATH="$(npm root -g)" node /tests/browser.cjs
# Desktop input and pixels, without the browser protocol.
xdotool search --onlyvisible --class chromium > /dev/null
scrot --overwrite /tmp/desktop.png
test "$(stat -c %s /tmp/desktop.png)" -gt 5000
# A person can watch, and nothing listens beyond loopback.
curl -fs -o /tmp/vnc.html http://127.0.0.1:6080/vnc.html
grep -q noVNC /tmp/vnc.html
python3 - <<'P'
import glob, socket
with socket.create_connection(('127.0.0.1', 5900), 5) as s:
    assert s.recv(4) == b'RFB '
for table in glob.glob('/proc/net/tcp*'):  # no tcp6 where IPv6 is off
    for row in open(table).read().splitlines()[1:]:
        address, state = row.split()[1], row.split()[3]
        ip, port = address.split(':')
        if state == '0A' and int(port, 16) in (5900, 6080, 9222):
            assert ip in ('0100007F', '0' * 24 + '01000000'), address  # 127.0.0.1 and ::1
P
echo 1 > /logs/verifier/reward.txt
