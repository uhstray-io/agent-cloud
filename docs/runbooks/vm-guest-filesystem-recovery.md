# VM guest filesystem recovery

Author: Joseph A. Wisneski IV

This runbook records how to recover a VM whose root ext4 filesystem has failed, so that the
next occurrence does not depend on memory. Placeholders stand for instance values: `<service>`
is the service name, `<name>_svc` is its inventory group, `<vmid>` is the Proxmox VM id,
`<node>` is the Proxmox node, and `<device>` is the block device that the boot message names.
Read the real values from the inventory and the Proxmox UI, never from this file.

## 1. The signature

A failed root filesystem shows this combination:

- The Proxmox guest-agent ping answers, but every guest-agent exec submit fails. The
  `Diagnose VM Guest (Dev)` template reports each failed submit.
- SSH resets the connection before the banner.
- The Proxmox console shows `Input/output error`, and the boot may stop at the `(initramfs)`
  prompt.

The alert `o11y_host_root_readonly` (rule title "Host root filesystem mounted read-only", in
`platform/services/o11y/deployment/templates/alerts.yml.j2`) fires when a host's root
filesystem reports read-only through `node_filesystem_readonly` for mountpoint `/`. It covers
the o11y receiver's own host (job `receiver-host`, part of every o11y deploy) and each host
enrolled by `platform/playbooks/instrument-host-o11y.yml` (jobs `host-node-<group>`). Any other
host shows only the signature above: check its console and guest agent directly.

## 2. Before the first live launch of Recover VM Guest

Do these once per environment, before the first live launch of `Recover VM Guest (Dev)`:

1. Run `Provision Seed Environment (Dev)` with `seed_template` set to `Recover VM Guest (Dev)`
   and `seed_variant` set to `main`. That template declares `isolated_environment`, and this
   step gives it its own environment. It is declared only as a `(Dev)` template, with no
   `dev_variant`, so `seed_variant=dev` is refused (`platform/semaphore/provision-seed-environment.yml`)
   and the full `(Dev)` name goes in `seed_template`. The other survey variables are
   `semaphore_project_id`, `semaphore_inventory_id`, `semaphore_source_environment_id` and
   `seed_replace_auth`, as declared in `platform/semaphore/templates.yml`.
2. Run `Recover VM Guest (Dev)` in check mode. Check mode sends only GET requests, so it
   changes nothing on the VM.

## 3. The order

Run the steps in this order. Each later step assumes the earlier one.

1. `Diagnose VM Guest (Dev)`. This template is read-only. Set `target_service` to `<name>_svc`.
   It reads the guest through the Proxmox guest agent, with no SSH. It refuses a group that
   does not hold exactly one host, and it refuses `target_host`. For a group of more than one
   host, read the boot messages from the VM console in the Proxmox UI instead.
2. `Recover VM Guest (Dev)`. This is a hard reset of the VM through the Proxmox `status/reset`
   call. Set `target_service` to `<service>`, the bare name: the playbook appends `_svc`
   itself, unlike `Diagnose VM Guest (Dev)`. Set `target_host` only when the group declares
   more than one host. Set `confirm_recover` to the declared vmid, which the template requires
   with no default. The playbook refuses unless the live VM matches the
   declared vmid, name and node, and it refuses unless the VM is running.
3. If the service's containers did not come back, run the service's own deploy template.
   The recover playbook does not redeploy the service.
4. Run `Grow <service> Root (Dev)` only if the Proxmox disk was resized. Growing the disk
   alone does not grow the guest root. The grow playbooks are described in
   `platform/playbooks/README.md`.
5. Run `Converge Boot fsck Repair (Dev)` with `target_service` set to `<name>_svc`, so that
   the next boot repairs the filesystem by itself. This template writes the kernel parameter
   `fsck.repair=yes` through a grub drop-in and runs `update-grub`. It runs on every host in
   the group, not only the one you recovered. It never reboots, so the parameter takes effect
   at the next boot.

## 4. The manual fallback at the (initramfs) prompt

`Recover VM Guest (Dev)` can do this repair as code: launch it with `repair_root_at_initramfs`
set to `true`, and the other fields as in section 3. It sends no reset. It refuses a VM
with a serial display, which its key presses cannot reach, and a VM whose guest agent is off
in its Proxmox config. It refuses unless the guest agent fails three pings. It then types a
fixed line (`fsck.ext4 -fy` on the LVM root twice, then `exit`) and Enter into the console
through Proxmox `sendkey`. If one key request fails, typing stops there and Enter is not
sent: open the console and clear the line by hand before you run it again. The repo's VM template sets
that serial display (`platform/playbooks/provision-template.yml`); a check-mode run reports the
display first. If the run fails, use the steps below.

Use this when the boot stops at the `(initramfs)` prompt:

1. Open the VM console in the Proxmox UI.
2. Read the device that the boot message names, and call it `<device>`.
3. Run `fsck.ext4 -fy <device>`.
4. Repeat step 3 until `fsck.ext4` reports the filesystem clean. In the incident that this
   runbook records, one run was not enough, so run it again until it is clean.
5. Run `exit`. The boot continues.

## 5. What did not work in the incident

In the incident that this runbook records, these paths failed and did not recover the guest:

- SSH. The connection reset before the banner.
- Guest-agent exec. The ping answered, but every exec submit failed.

Do not spend time on either path when the signature in section 1 shows. Go to the Proxmox
reset in section 3.

## 6. Launch timing

Every live launch described here is a manual production task. Two entries in
`docs/MISTAKES.md` bind its timing:

- Entry 3.20. Its rule says: "Launch a manual production task on a minute no declared
  schedule uses, and at least five minutes after the last slot." Re-derive the minutes from
  `platform/semaphore/templates.yml` when a schedule changes. Do not copy them from here.
- Entry 3.22. Its rule keeps the entry 3.20 rule and adds: "the task should also finish
  before the next declared slot". For a task that runs longer than the gap between slots,
  the entry gives the window to use.
