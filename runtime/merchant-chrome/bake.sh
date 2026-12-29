#!/bin/bash
# One private raw disk per desktop. The isolated installer can reach only the build proxy.
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")" && pwd)
stage=$(mktemp -d ./desktop.XXXXXXXX)
cd "$stage"
mkdir seed
python3 -B "$src/guest.py" "$@" >seed/user-data
echo 'instance-id: merchant-build' >seed/meta-data

download() { curl --proto '=https' --retry 3 --fail --silent --show-error --location --max-time 600 "$1" -o "$2"; }
download https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-generic-amd64-20261217-2695.qcow2 debian.qcow2
echo '9f1a8c1fbca490070086a4c815400a9e6da6815aabe14cc855f295177feb51b4d24eb88beeafcd8979231f7b0571b03cea264aa4a1c4eb8e18fcbcf8fb953c96  debian.qcow2' | sha512sum --check -

repo=https://dl.google.com/linux/chrome/deb
export GNUPGHOME="$PWD/gnupg"
mkdir "$GNUPGHOME"
download https://dl.google.com/linux/linux_signing_key.pub signing.asc
gpg --batch --import signing.asc
gpg --batch --export EB4C1BFD4F042F6DDDCCEC917721F63BD38B4796 > signing.gpg
download "$repo/dists/stable/InRelease" InRelease
gpgv --keyring "$PWD/signing.gpg" InRelease
download "$repo/dists/stable/main/binary-amd64/Packages" Packages
awk 'length($1)==64 && $3=="main/binary-amd64/Packages" {print $1 "  Packages"}' InRelease | sha256sum --check -
package=pool/main/g/google-chrome-stable/google-chrome-stable_159.0.8154.112-1_amd64.deb
download "$repo/$package" seed/chrome.deb
awk -v file="$package" '/^Filename:/ {active=($2==file)} active && /^SHA256:/ {print $2 "  seed/chrome.deb"}' Packages | sha256sum --check -

genisoimage -quiet -output seed.iso -volid cidata -joliet -rock seed
qemu-img convert -f qcow2 -O raw debian.qcow2 stage.img
qemu-img resize -f raw stage.img 12G
timeout 1800 qemu-system-x86_64 -machine q35,accel=kvm -cpu host -m 4096 -smp 2 \
    -no-reboot -display none -vga std -serial file:build.log -monitor none \
    -drive if=virtio,file=stage.img,format=raw -cdrom seed.iso -boot c \
    -netdev "user,id=bake,restrict=on,guestfwd=tcp:10.0.2.100:3128-cmd:/usr/bin/nc 127.0.0.1 17891" \
    -device virtio-net-pci,netdev=bake,romfile=
grep -q '^MERCHANT_BUILD_OK' build.log
mv stage.img disk.img
sha256sum disk.img >disk.sha256
echo "$PWD/disk.img"
