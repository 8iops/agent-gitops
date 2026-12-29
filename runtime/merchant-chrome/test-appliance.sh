#!/bin/bash
# Run a synthetic root filesystem through the exact image without host devices.
set -euo pipefail
image=${1:?image}
base=$(mktemp -d)
trap 'sudo rm -rf -- "$base"' EXIT
root=$base/root
mkdir -p "$root"/{bin,etc/opt/chrome/policies/managed,usr/bin,usr/local/bin,home/merchant,var/lib/dpkg,boot}
cp /bin/true "$root/bin/sh"
printf '13.0\n' >"$root/etc/debian_version"
printf 'ID=debian\nVERSION_ID="13"\nPRETTY_NAME="Debian GNU/Linux 13"\n' >"$root/etc/os-release"
printf '/dev/sda / ext4 defaults 0 1\n' >"$root/etc/fstab"
touch "$root"/usr/bin/{seahorse,notify-send} "$root/etc/opt/chrome/policies/managed/merchant.json"
cp launcher "$root/usr/local/bin/merchant-chrome"
echo marker >"$root/home/merchant/marker"
mkdir -m 700 "$base"/{original,work}
truncate -s 12G "$base/original/disk.img"
mkfs.ext4 -q -d "$root" "$base/original/disk.img"
sudo chown -R 107:107 "$base"/{original,work}
run_job() {
    local source=ro staging=ro
    if [[ "$1" == prepare ]]; then staging=rw; fi
    if [[ "$1" == apply || "$1" == restore ]]; then source=rw; fi
    docker run --rm --network none --read-only --user 107:107 --cap-drop ALL \
        --security-opt no-new-privileges --tmpfs /tmp:rw,size=2g --memory 4g \
        -v "$base/original:/original:$source" -v "$base/work:/work:$staging" "$image" "$@"
}
record=$(run_job prepare)
test "$(run_job verify | jq -cS 'del(.phase)')" = "$(jq -cS 'del(.phase)' <<<"$record")"
before=$(jq -er .backup <<<"$record")
after=$(jq -er .candidate <<<"$record")
test "$before" != "$after"
run_job apply --backup "$before" --candidate "$after" --current "$before" | jq -e --arg d "$after" '.current==$d'
test "$(sudo debugfs -R 'cat /home/merchant/marker' "$base/original/disk.img" 2>/dev/null)" = marker
sudo debugfs -R 'cat /usr/local/bin/merchant-chrome' "$base/original/disk.img" 2>/dev/null | cmp launcher -
sudo debugfs -R 'cat /etc/opt/chrome/policies/managed/merchant-relay.json' "$base/original/disk.img" 2>/dev/null | cmp merchant-relay.json -
run_job restore --backup "$before" --candidate "$after" --current "$after" | jq -e --arg d "$before" '.current==$d'
