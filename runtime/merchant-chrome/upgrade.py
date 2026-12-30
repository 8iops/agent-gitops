"""Stage a private offline replacement. Never attach the original to libguestfs."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
LAUNCHER = "/usr/local/bin/merchant-chrome"
ORIGINAL = "b8487fa645ed76c4ed81511876a128fbc9050cca707b885ee6e9f06d9555f26f"
PRIOR = "5f1da9319a0128013931120cb1e11a59d39fb553e276e4b5b9b9852f7044d04d"
NETPLAN = "/etc/netplan/50-cloud-init.yaml"
BUILD_NETPLAN = "83120f1029315cb58b41dbdec711599adbe4c0cd936537a9fbde6e28854021ab"
PREVIOUS_NETPLAN = "f849559a83e99e0f447fed0a9e6ee13820a90324bf51f40df185847fdfcad6a2"
HOSTNAME = "/etc/hostname"
POLICIES = "/etc/opt/chrome/policies/managed/"
RELAY = POLICIES + "merchant-relay.json"


def digest(path):
    result = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            result.update(block)
    return result.hexdigest()


def update(guest):
    network, hostname = HERE / "virtio-net.yaml", HERE / "guest-hostname"
    launcher, relay = HERE / "launcher", HERE / "merchant-relay.json"
    for path in (POLICIES + "merchant.json", LAUNCHER, NETPLAN, HOSTNAME, "/usr/bin/seahorse", "/usr/bin/dbus-send",
                 "/usr/bin/xfce4-terminal", "/usr/bin/whiptail"):
        if not guest.is_file(path) or guest.realpath(path) != path:
            raise ValueError("unexpected guest layout")
    if guest.checksum("sha256", LAUNCHER) not in (ORIGINAL, PRIOR, digest(launcher)):
        raise ValueError("unreviewed launcher")
    if guest.checksum("sha256", NETPLAN) not in (BUILD_NETPLAN, PREVIOUS_NETPLAN, digest(network)):
        raise ValueError("unexpected guest network policy")
    if guest.checksum("sha256", HOSTNAME) not in (sha256(b"").hexdigest(), digest(hostname)):
        raise ValueError("unexpected static hostname")
    if guest.is_symlink(RELAY) or guest.exists(RELAY) and guest.checksum("sha256", RELAY) != digest(relay):
        raise ValueError("unreviewed proxy configuration")
    for src, path, mode in ((launcher, LAUNCHER, 0o755), (relay, RELAY, 0o644), (network, NETPLAN, 0o600),
                            (hostname, HOSTNAME, 0o644)):
        # Never truncate an existing inode that could have another hard link.
        guest.rm_f(path)
        guest.upload(str(src), path)
        guest.chown(0, 0, path)
        guest.chmod(mode, path)
        if guest.checksum("sha256", path) != digest(src):
            raise ValueError("offline file verification failed")


def patch_copy(image):
    import guestfs

    guest = guestfs.GuestFS(python_return_dict=True)
    try:
        guest.set_network(False)
        guest.add_drive_opts(str(image), format="raw", readonly=False)
        guest.launch()
        # The signed Debian base uses ext4 on partition 1, with BIOS and
        # EFI partitions 14 and 15. Never run an OS-wide probe or GPT repair.
        if guest.vfs_type("/dev/sda1") != "ext4":
            raise ValueError("expected Debian ext4 root")
        guest.mount_options("nosuid,nodev,noexec", "/dev/sda1", "/")
        if not guest.cat("/etc/debian_version").strip().startswith("13."):
            raise ValueError("expected Debian 13 guest")
        update(guest)
        guest.sync()
        guest.umount_all()
        guest.shutdown()
    finally:
        guest.close()


def stage(source, expected, directory):
    if not source.is_file() or source.is_symlink() or not re.fullmatch("[a-f0-9]{64}", expected):
        raise ValueError("expected a private raw image and approved digest")
    if directory.is_symlink() or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        raise ValueError("private output directory required")
    output = directory / "disk.img"
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=directory) as staging:
        image = Path(staging) / "disk.img"
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", str(source), str(image)], check=True)
        image.chmod(0o600)
        if digest(image) != expected:
            raise ValueError("source copy digest mismatch")
        patch_copy(image)
        checksum = digest(image)
        os.link(image, output)
        return checksum


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(stage(args.source, args.sha256, args.directory), " disk.img")
