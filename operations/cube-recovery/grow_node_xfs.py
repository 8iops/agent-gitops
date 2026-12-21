#!/usr/bin/env python3
"""One-shot guarded online growth of the dedicated Cube recovery XFS pool."""
import argparse
import socket
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess

GIB = 1024 ** 3
OLD = 76 * GIB
TARGET = 88 * GIB
PARENT_FLOOR = 46 * GIB
BACKING = Path('/data/cube-recovery/cubelet-xfs.img')
MOUNT = Path('/data/cube-recovery/cubelet')
LOOP = '/dev/loop0'


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def inspect():
    if socket.gethostname().split('.')[0].lower() != 'r640':
        raise ValueError('unexpected host')
    info = BACKING.lstat()
    if BACKING.resolve(strict=True) != BACKING or MOUNT.resolve(strict=True) != MOUNT:
        raise ValueError('unexpected symlink')
    parent_mount = command('findmnt', '-n', '-o', 'TARGET,SOURCE,FSTYPE', '--target', str(BACKING))
    loop_inode = command('losetup', '--noheadings', '--output', 'BACK-INO', LOOP)
    if not os.path.ismount(MOUNT):
        raise ValueError('XFS mountpoint missing')
    source, filesystem = command('findmnt', '-n', '-o', 'SOURCE,FSTYPE', '--target', str(MOUNT)).split()
    backing = command('losetup', '--noheadings', '--output', 'BACK-FILE', LOOP)
    xfs = command('xfs_info', str(MOUNT))
    match = re.search(r'data\s*=\s*bsize=(\d+)\s+blocks=(\d+)', xfs)
    if not match:
        raise ValueError('XFS geometry unavailable')
    parent = os.statvfs(BACKING.parent)
    return dict(parentMount=parent_mount.split(), rootDevice=info.st_dev == os.stat('/').st_dev,
                loopInodeMatches=int(loop_inode) == info.st_ino, regularFile=stat.S_ISREG(info.st_mode), inode=[info.st_dev, info.st_ino],
                fileBytes=info.st_size, allocatedBytes=info.st_blocks * 512,
                mountSource=source, filesystem=filesystem, backingFile=backing,
                loopBytes=int(command('blockdev', '--getsize64', LOOP)),
                filesystemBytes=int(match[1]) * int(match[2]),
                parentAvailableBytes=parent.f_bavail * parent.f_frsize)


def plan(observed):
    if observed['parentMount'] != ['/', '/dev/mapper/ubuntu--vg-ubuntu--lv', 'ext4'] or not observed['rootDevice']:
        raise ValueError('unexpected backing filesystem')
    if not observed['loopInodeMatches']:
        raise ValueError('loop inode mismatch')
    if not observed['regularFile'] or observed['backingFile'] != str(BACKING):
        raise ValueError('the exact existing regular backing file is required')
    if observed['mountSource'] != LOOP or observed['filesystem'] != 'xfs':
        raise ValueError('the exact loop-backed XFS mount is required')
    sizes = [observed[key] for key in ('fileBytes', 'loopBytes', 'filesystemBytes')]
    if sizes == [TARGET] * 3:
        growth = 0
    elif sizes == [OLD] * 3:
        growth = TARGET - OLD
    else:
        raise ValueError('unexpected or partial growth state requires reviewed continuation')
    if observed['parentAvailableBytes'] - growth < PARENT_FLOOR:
        raise ValueError('growth would violate the 46 GiB parent-filesystem floor')
    return dict(targetBytes=TARGET, growBytes=growth,
                parentAvailableAfterBytes=observed['parentAvailableBytes'] - growth)


def execute(before, approved):
    if not approved['growBytes']:
        return before
    # Allocate only beyond the existing EOF; never truncate or overwrite it.
    subprocess.run(['fallocate', '--offset', str(OLD), '--length', str(TARGET - OLD), str(BACKING)], check=True)
    info = BACKING.stat()
    if [info.st_dev, info.st_ino] != before['inode'] or info.st_size != TARGET:
        raise RuntimeError('backing file identity/size changed unexpectedly')
    parent = os.statvfs(BACKING.parent)
    if parent.f_bavail * parent.f_frsize < PARENT_FLOOR:
        raise RuntimeError('parent space floor violated; preserve the expanded file for reviewed continuation')
    subprocess.run(['losetup', '-c', LOOP], check=True)
    if int(command('blockdev', '--getsize64', LOOP)) != TARGET:
        raise RuntimeError('loop capacity did not reach the approved target')
    subprocess.run(['xfs_growfs', '-d', str(MOUNT)], check=True, capture_output=True, text=True)
    after = inspect()
    if after['inode'] != before['inode'] or plan(after)['growBytes'] != 0:
        raise RuntimeError('growth readback did not match the approved target')
    return after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='execute after the exact read-only guards')
    args = parser.parse_args()
    os.environ['PATH'] = '/usr/sbin:/usr/bin:/sbin:/bin'
    os.environ['LC_ALL'] = 'C'
    if args.apply:
        if os.geteuid() != 0:
            raise SystemExit('root is required for the bounded host operation')
        with open('/run/lock/re8ch-cube-xfs-growth.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = inspect()
            approved = plan(before)
            after = execute(before, approved)
    else:
        before = inspect()
        approved = plan(before)
        after = None
    print(json.dumps(dict(applied=args.apply, before=before, plan=approved, after=after), sort_keys=True))


if __name__ == '__main__':
    main()
