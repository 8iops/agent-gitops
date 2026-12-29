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
touch "$root"/usr/bin/{seahorse,dbus-send,xfce4-terminal,whiptail} "$root/etc/opt/chrome/policies/managed/merchant.json"
cp launcher "$root/usr/local/bin/merchant-chrome"
mkdir "$root/etc/netplan"
cat >"$root/etc/netplan/50-cloud-init.yaml" <<'YAML'
network:
  version: 2
  ethernets:
    enp0s2:
      match:
        macaddress: "52:54:00:12:34:56"
      dhcp4: true
      dhcp6: true
      set-name: "enp0s2"
YAML
touch "$root/etc/hostname"
mkdir -p "$root/var/log/lightdm"
echo "private-canary Greeter connected" >"$root/var/log/lightdm/lightdm.log"
echo marker >"$root/home/merchant/marker"
mkdir -m 700 "$base"/{original,work}
# Simulate the expansion after the Debian image was built. The backup
# header remains at the old end and must not be relocated.
disk="$base/original/disk.img"
truncate -s 12G "$disk"
printf 'label: gpt\nstart=2048, size=1048576, type=linux\n' | sfdisk "$disk"
truncate -s 512M "$base/fs.img"
mkfs.ext4 -q -d "$root" "$base/fs.img"
dd if="$base/fs.img" of="$disk" seek=1 bs=1M conv=sparse,notrunc status=none
truncate -s 16234053632 "$disk"
chmod 0660 "$disk"
# The fixture only contains synthetic files. Diagnostic code is passed
# to the container here and is never installed in the released image.
diagnose_fixture() {
    docker run --rm --network none --read-only --user 107:107 --cap-drop ALL \
        --security-opt no-new-privileges --tmpfs /tmp:rw,size=2g --memory 4g \
        -e LIBGUESTFS_DEBUG=1 -e LIBGUESTFS_TRACE=1 \
        -v "$base/original:/original:ro" -v "$base/work:/work" --entrypoint /usr/bin/python3 \
        "$image" -B -c 'import disk_job as job
job.WORK = job.Path("/work/diagnostic")
print(job.execute("prepare", {}))'
}
sudo chown -R 107:107 "$base"/{original,work}
run_job() {
    local source=ro staging=ro
    if [[ "$1" == prepare ]]; then staging=rw; fi
    if [[ "$1" == apply || "$1" == restore ]]; then source=rw; fi
    docker run --rm --network none --read-only --user 107:107 --cap-drop ALL \
        --security-opt no-new-privileges --tmpfs /tmp:rw,size=2g --memory 4g \
        -v "$base/original:/original:$source" -v "$base/work:/work:$staging" "$image" "$@"
}
report=$(run_job diagnose)
jq -e '.hostnameEmpty and .lightdm["lightdm.log"] == ["greeter"]' <<<"$report"
[[ "$report" != *private-canary* ]]
record=$(run_job prepare) || { echo "$record"; diagnose_fixture; exit 1; }
jq -e '.partition=="gpt-pre-expansion" and .bytes==16234053632' <<<"$record"
test "$(run_job verify | jq -cS 'del(.phase)')" = "$(jq -cS 'del(.phase)' <<<"$record")"
before=$(jq -er .backup <<<"$record")
after=$(jq -er .candidate <<<"$record")
test "$before" != "$after"
run_job apply --backup "$before" --candidate "$after" --current "$before" | jq -e --arg d "$after" '.current==$d'
sudo dd if="$disk" skip=1 count=512 bs=1M status=none | tee "$base/updated.img" >/dev/null
test "$(sudo debugfs -R 'cat /home/merchant/marker' "$base/updated.img" 2>/dev/null)" = marker
sudo debugfs -R 'cat /etc/hostname' "$base/updated.img" 2>/dev/null | cmp guest-hostname -
sudo debugfs -R 'cat /etc/netplan/50-cloud-init.yaml' "$base/updated.img" 2>/dev/null | cmp virtio-net.yaml -
sudo debugfs -R 'cat /usr/local/bin/merchant-chrome' "$base/updated.img" 2>/dev/null | cmp launcher -
sudo debugfs -R 'cat /etc/opt/chrome/policies/managed/merchant-relay.json' "$base/updated.img" 2>/dev/null | cmp merchant-relay.json -
run_job diagnose | jq -e '.hostnameEmpty==false'
run_job restore --backup "$before" --candidate "$after" --current "$after" | jq -e --arg d "$before" '.current==$d'
