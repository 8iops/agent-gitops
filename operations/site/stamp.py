#!/usr/bin/env python3
"""Put a content digest in the address of each shared asset, so a browser never pairs a new page with an old style."""
from hashlib import sha256
from pathlib import Path
import re
import sys

ASSET = re.compile(r'((?:href|src)=")(/assets/[\w.-]+\.(?:css|js))"')


def stamp(site):
    def address(match):
        digest = sha256((site / match[2].lstrip('/')).read_bytes()).hexdigest()[:12]
        return f'{match[1]}{match[2]}?v={digest}"'
    for page in site.rglob('*.html'):
        text = page.read_text()
        stamped = ASSET.sub(address, text)
        if stamped != text:
            page.write_text(stamped)


if __name__ == '__main__':
    stamp(Path(sys.argv[1]))
