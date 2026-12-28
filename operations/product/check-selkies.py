"""Offline checks for the actual Selkies server in the published image."""
import base64
import http.client
import os
from pathlib import Path


def handshake(origin):
    conn = http.client.HTTPConnection('127.0.0.1', 3000, timeout=3)
    try:
        conn.request('GET', '/api/websockets', headers={
            'Origin': origin,
            'Connection': 'Upgrade',
            'Upgrade': 'websocket',
            'Sec-WebSocket-Version': '13',
            'Sec-WebSocket-Key': base64.b64encode(os.urandom(16)).decode(),
        })
        return conn.getresponse().status
    finally:
        conn.close()


core = Path('/usr/share/selkies/web/selkies-core.js').read_bytes()
conn = http.client.HTTPConnection('127.0.0.1', 3000, timeout=3)
conn.request('GET', '/selkies-core.js', headers={'Accept-Encoding': 'identity'})
assert conn.getresponse().read() == core
conn.close()
assert b'if(i&&d)this._sendPointer([`m`,f,p,this.buttonMask&~d,0],!1)' in core
assert handshake('https://merchant.example') == 403
assert handshake('http://127.0.0.1:3000') == 101
for launcher in ['/usr/bin/chromium', '/usr/local/bin/wrapped-chromium']:
    data = Path(launcher).read_text()
    assert '--no-sandbox' not in data and '--password-store=basic' not in data
