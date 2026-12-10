#!/usr/bin/env python3
"""Verify native executable headers and exact immutable release assets."""
import argparse
import hashlib
from pathlib import Path

PLATFORMS = {'linux-amd64': 62, 'linux-arm64': 183, 'macos-arm64': 0x0100000C}

def verify_binary(path, platform):
    if path.is_symlink() or not path.is_file():
        raise ValueError('CLI executable must be a regular file')
    with path.open('rb') as stream:
        header = stream.read(64)
    if platform.startswith('linux-'):
        valid = len(header) >= 20 and header[:6] == b'\x7fELF\x02\x01' and int.from_bytes(header[18:20], 'little') == PLATFORMS[platform]
    else:
        valid = len(header) >= 8 and header[:4] == b'\xcf\xfa\xed\xfe' and int.from_bytes(header[4:8], 'little') == PLATFORMS[platform]
    if not valid:
        raise ValueError('CLI executable architecture differs from platform')

def verify_release(root):
    names = {name for platform in PLATFORMS for name in ('eighti-' + platform, 'eighti-' + platform + '.sha256')}
    if {p.name for p in root.iterdir()} != names:
        raise ValueError('partial or unexpected CLI assets')
    for platform in PLATFORMS:
        name = 'eighti-' + platform
        path = root / name
        verify_binary(path, platform)
        sidecar = root / (name + '.sha256')
        if sidecar.is_symlink() or not sidecar.is_file():
            raise ValueError('CLI checksum must be a regular file')
        expected = (hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + name + '\n').encode('ascii')
        if sidecar.read_bytes() != expected:
            raise ValueError('CLI checksum differs')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--directory', type=Path)
    group.add_argument('--binary', type=Path)
    parser.add_argument('--platform', choices=PLATFORMS)
    args = parser.parse_args()
    try:
        if args.directory:
            verify_release(args.directory)
        elif args.platform:
            verify_binary(args.binary, args.platform)
        else:
            parser.error('--binary requires --platform')
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from None

if __name__ == '__main__':
    main()
