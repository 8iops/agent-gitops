# Agent 001 offline disk maintenance

Use the verified amd64 digest from the merchant-guest-upgrade release
workflow. The workflow exercises all four operations on synthetic media
with software emulation, UID 107, no host devices and no network before
publishing. The appliance receives only a copy of the disk.

An external authorized executor must verify the re8ch-desktop namespace,
the current PVC identities, the exact Job and the namespace deny policy.
Confirm the 16,234,053,632-byte raw disk (107:107, 0660, one link), the 40 GiB empty upgrade volume, no other
volume consumers and an exclusive maintenance window that keeps the VM
halted until the last verification completes. The container has no API
token and cannot perform those checks. A local advisory lock cannot
prevent a VM controller from starting another consumer.

Render each operation with job.py. Never overlap Jobs. Capture the
success exit status and the JSON checksum receipt for each phase. Check
the digests against the approved receipts outside the container.

First run diagnose. It mounts only the original PVC read-only and
uses a read-only appliance with ext4 journal replay disabled. It returns
fixed LightDM categories and configuration booleans. Review these before
authorizing a new backup. The v2 Jobs use the separate upgrade-v2 PVC,
leaving the first upgrade volume untouched. Keep the same exclusive window
for all phases. No sign-in, address, keyring or raw log output is required.

1. Prepare opens the original read-only and writes backup.img and disk.img
   in the private merchant-v2 directory on the upgrade volume. An existing
   directory stops this phase. Do not overwrite a backup on retry.
2. Verify opens both volumes read-only. Require identical receipts from
   prepare and verify, with current equal to backup. Inspect only the
   approved system changes. Keep both volumes restricted to this owner.
3. Apply requires the three independently checked digests. Both staged
   images are read-only. The Job copies only changed blocks into the
   original inode, flushes and verifies the resulting digest. A caught
   write error triggers an attempted restoration from the backup.
4. Run verify-after before boot and compare current with candidate.
   A process kill or storage failure can interrupt an in-place write.
   On any failure keep the VM halted, run verify-recovery, compare the staged
   hashes with the original receipt, and authorize restore with the fresh
   current digest. Use verify-restored to check the original backup digest before resuming.

Remove completed Job objects through the same controlled interface before
reusing a phase name. Never delete the backup as a side effect of Job
cleanup. Restoring after login can discard subsequent profile changes,
so keep this workflow within the offline maintenance window.

The original 12 GiB is the pre-expansion image size. Never truncate the
expanded PVC image. Receipts distinguish a backup GPT at the current
end from one that remains at an earlier boundary. The Job compares the
partition metadata on the backup and candidate and refuses any drift.
No partition resize, filesystem resize or GPT repair is performed.
