# Power outage recovery

Author: Joseph A. Wisneski IV

This runbook records how to bring the platform back after the Proxmox nodes lose power, and how to
prove that each part has come back. It is a template for any instance of agent-cloud, so it names no
host, node or address of one site. Placeholders stand for instance values: `<node>` is a Proxmox
node name, `<vmid>` is a Proxmox guest id, and `<name>_svc` is a service's inventory group. Read
the real values from the site-config inventory and the Proxmox UI, never from this file.

How Proxmox starts guests at boot, and what the converge playbook sets, is described in section 11
of `plan/architecture/05-platform-infra.md`, under "Proxmox VM start at boot". This runbook holds
the steps only.

Several templates below are `(Dev)` templates, which run the playbooks on the `dev` branch. Until
`dev` is promoted to `main`, use the `(Dev)` twin of Ensure Service Persistence and Verify Service
Persistence: the base templates run `main`, which does not yet have the checks section 4 relies
on.

## 1. Before power returns

Do these checks before the next power loss, and again after any change to a node's BIOS.

1. Set each node's BIOS to power the node on when mains power returns. This runbook calls the
   setting "restore power after AC loss". Its name varies by vendor, so find the vendor's
   equivalent in that node's manual.
2. Record each node's setting in site-config, never in this file: the record holds the site's
   node names and hardware. Use this table's shape, one row per node. Take the node names from
   the site-config inventory: the keys of `proxmox_node_boot_delay`, or the inventory group
   `proxmox_nodes`.

   | Node | Vendor | Setting name | Value | Checked on |
   |------|--------|--------------|-------|------------|
   | `<node>` | `<vendor>` | `<setting name>` | `<value>` | `<date>` |

3. Check that the boot settings are converged. Launch `Converge Proxmox VM Boot (Dev)` with
   Semaphore's Dry run on, `expected_repository_sha` set to the reviewed `dev` commit, and
   `confirm_apply` empty. The dry run writes nothing. A plan with no operations means the declared
   nodes, and the declared guests that are not HA-managed, already match site-config's
   `proxmox_vm_boot` and `proxmox_node_boot_delay`.
   - The converge skips HA-managed guests before it compares their settings
     (`platform/playbooks/files/vm_boot.py`, the HA check in the plan), so an empty plan says
     nothing about them. It lists them under `ha_managed`. Check each one's settings in the
     Proxmox UI; HA ignores `onboot` and the start order anyway (section 11 of
     `plan/architecture/05-platform-infra.md`).
   - The plan also lists undeclared guests; that list is information.
   - A declared start-at-boot guest whose CD drive holds an image on shared storage is an
     operation too: after a power loss that storage can come up later than the guest, and Proxmox
     tries each guest once. The real run empties the drive. `cloudinit_on_shared` lists guests
     whose cloud-init drive is on shared storage; the converge never empties one, so move that
     drive to storage on the guest's own node.
4. If the plan has operations, read its `startup_extra` list first. Each guest listed there carries
   a shutdown delay (`down`) in its live startup setting, or a startup setting the converge cannot
   parse. A real run that rewrites or removes that guest's startup drops its `down` value
   (header of `platform/playbooks/converge-proxmox-vm-boot.yml`). Then launch the template again
   with Dry run off and `confirm_apply` set to the sha256 the dry run printed.
5. Check that the boot watcher still works on the node that site-config's
   `proxmox_boot_watcher_nodes` names. Launch `Deploy Proxmox Boot Watcher (Dev)` with Dry run on,
   then with Dry run off. Every real run ends with a proof and one test message in Discord. Do this
   again after a reinstall of that node.

## 2. When power returns

Each node starts by itself only if its BIOS setting from section 1 is in place. It then starts its
own start-at-boot guests, in their declared order, after its boot delay.

1. Check that every node is up. For a node that stays off, check its BIOS setting from section 1,
   then its power source and the outlet it is plugged into, including whether that outlet is on a
   UPS (an uninterruptible power supply). Remote power-on is not built yet (section 6).
2. Once the nodes are up, check Ceph health once, in the Proxmox UI, and note whether the Ceph
   flag `noout` is set. Do not clear it yet: see section 3, step 4.
3. Read the message of the boot watcher in Discord. The watcher
   (`platform/playbooks/files/agent-cloud-boot-watcher.py`) looks every five minutes and starts each
   start-at-boot guest whose first start failed, for one hour after Proxmox's own try on that node
   ended. The message names what it started and what is still down. No message within 15 minutes
   after the nodes are up means that the watcher's own node, the internet link or the watcher is
   down: go on without it.
   Then compare the guests that run with those declared `onboot: true` in site-config's
   `proxmox_vm_boot`: Proxmox ends a node's start-at-boot task as "OK" even when a guest in it
   failed to start, so the task status does not tell you. Leave a guest declared `onboot: false`
   stopped. An expected guest that the watcher gave up on has to be started by hand in the Proxmox
   UI: no template here starts one, and `Recover VM Guest (Dev)` refuses a VM that is not running
   (`platform/playbooks/recover-vm-guest.yml`, "Refuse to reset a VM that is not running"). Start
   it and wait until Proxmox reports it `running`. Start the Semaphore guest first if it is
   stopped, and confirm that Semaphore answers before you launch any template.
4. Note any guest that is running but did not come back to service, for section 3.
5. Continue with section 3. Every Semaphore template that reads a secret, those in sections 3 to
   5 included, fails until OpenBao is unsealed.

## 3. Unseal OpenBao

OpenBao comes back sealed after every reboot. While it is sealed, every Semaphore deploy that
reads a secret fails, including the deploys that would repair other services. Why is in
`plan/development/01-secrets-credentials.md`, under "Measured cost of problem 2 — the 2026-09-19
reboot".

The Semaphore template `Unseal OpenBao (Dev)` (`platform/playbooks/unseal-openbao.yml`, AC-1554)
unseals it. It reads OpenBao's seal status and, only when OpenBao is sealed and initialized with
one key share and a threshold of one, sends the unseal key held in the template's own isolated
Semaphore environment. It needs no OpenBao login, so it runs while OpenBao is sealed. Its schedule
in `platform/semaphore/templates.yml` runs it every 5 minutes, at minutes 4, 9, …, 59 of each hour,
which no other declared schedule uses. A run that finds OpenBao unsealed
sends no key.

1. Confirm that the OpenBao guest answers and that the OpenBao container is running. If the
   OpenBao guest itself has a failed root filesystem, go to step 5 first.
2. Unseal it with `Unseal OpenBao (Dev)`. Wait for its next scheduled run, or launch it by
   hand: with Dry run on first, then with Dry run off. A run that finds OpenBao
   already unsealed passes and sends no key. A run that refuses or fails names why in its output.
   - The way back, when the template cannot run (Semaphore is down, or its key is missing):
     unseal by hand with `bao operator unseal` and the unseal key. Manual unseal is one of the
     permitted direct SSH cases in `plan/architecture/04-credentials-access.md`, section 2,
     "Direct SSH Access (PERMITTED scenarios)". The same row says what you must not do in that
     session: modify policies, create tokens, or write secrets.
3. A guest that did not come back, whose console shows `Input/output error` or stops at the
   `(initramfs)` prompt, is the case of `docs/runbooks/vm-guest-filesystem-recovery.md`. Its
   `Recover VM Guest (Dev)` template reads the Proxmox token from OpenBao
   (`platform/playbooks/recover-vm-guest.yml`, the `_pve_data` lookup), so it needs this section
   done first.
4. If the Ceph flag `noout` was set (section 2, step 2), find out who set it before clearing it.
   A planned reboot that was interrupted leaves it set (section 5, step 4), but someone may also
   hold it on purpose for maintenance, and the reboot playbook cannot tell which. Clear it as
   section 5, step 4 says only when it was left by an interrupted reboot run.
5. When the OpenBao guest itself has a failed root filesystem, `Recover VM Guest (Dev)` cannot
   recover it: the template reads the Proxmox token from OpenBao, which is on that guest.
   - If its boot stopped at the `(initramfs)` prompt, type the console steps of section 4 of
     `docs/runbooks/vm-guest-filesystem-recovery.md` by hand in the Proxmox UI. They need no
     OpenBao. Then return to step 1.
   - If its console shows `Input/output error` but no `(initramfs)` prompt, this repository has
     no recovery path for it. The incident that `Recover VM Guest (Dev)` was built after was
     recovered with "the Proxmox UI Reset button plus a manual fsck" (header of
     `platform/playbooks/recover-vm-guest.yml`). Unverified: that a hand reset of the OpenBao
     guest is safe for its data and brings it back. A hand reset is not one of the permitted
     direct-access cases in section 2 of `plan/architecture/04-credentials-access.md`, so it needs
     the operator's approval for that reset. Afterwards, follow "Post-SSH Reconciliation" in the
     same section: record what was done, and redeploy through Semaphore once OpenBao is unsealed.

## 4. Verify

Set `target_service` to `<name>_svc` for each service group.

1. Run `Ensure Service Persistence (Dev)` on a Docker host's group first. It sets the boot
   settings, `docker.service` included, and restarts nothing. Without it, `Verify Service
   Persistence (Dev)` fails on a Docker host whose `docker.service` is not enabled.
2. Run `Verify Service Persistence (Dev)` on each group. It checks that every container starts at
   boot, and that the name entries this repository wrote to `/etc/hosts` survive the next boot.
3. Run `Verify Service Health` on each group. It checks that the service answers on its declared
   health URL. A group that declares neither `health_url` nor `service_url` with `health_path`
   fails it with "no declared health_url or service_url + health_path"
   (`platform/playbooks/verify-service-health.yml`). For such a group, check that the service
   answers by hand, and record the gap for site-config, where the health path is declared.
4. When every group has passed, or has been checked by hand, check once in Grafana that none of
   these alerts is firing: `o11y_service_down`, `o11y_endpoint_probe_failed` and `o11y_endpoint_probe_missing`
   (`platform/services/o11y/deployment/templates/alerts.yml.j2`).
5. The alert `inference_vllm_not_recovered` reports that vLLM on the inference nodes has not come
   back. It only detects: recovery belongs to the inference nodes' own lifecycle, outside this
   repository. What it reads is explained in `platform/services/o11y/deployment/README.md`, under
   "Inference dashboards and alerts".

## 5. Planned reboot

Use this section to reboot one node on purpose and prove that it came back. The behaviour, every
refusal and the reboot proof are in the header of `platform/playbooks/reboot-proxmox-node.yml`.

1. Launch `Reboot Proxmox Node (Dev)` with Semaphore's Dry run on. Set `expected_repository_sha`
   to the reviewed `dev` commit, `target_node` to the node, and `confirm_reboot` to the same node
   name. The dry run writes nothing and ends with "would reboot" and the node name.
2. Each real run needs approval for that run (the template's comment in
   `platform/semaphore/templates.yml`). Launch it with Dry run off and the same fields.
3. The run sets the Ceph flag `noout` around the reboot, proves the node rebooted, and fails,
   naming the vmid, if a declared start-at-boot guest on that node does not run again. It clears
   `noout` when it ends.
4. `noout` stays set, and the next run refuses, when Semaphore cancels or times out the run, or
   when the clear fails after its retries; the run then fails and names `clear-noout` as the
   recovery (`platform/playbooks/reboot-proxmox-node.yml`, "Proxmox did not clear Ceph noout").
   Confirm in the Proxmox UI that `noout` is set, then launch the same template with
   `reboot_action` set to `clear-noout`, with the same approval as a reboot. It only clears the
   flag and never reboots. Never change Ceph by hand.

For one service host instead of a node, use `Reboot Host (Dev)`, as its row in `AGENTS.md`
(Independent Workflows) says.

## 6. Not yet done

These planned changes are tracked in Plane and are not built:

- AC-1555: the cluster shuts down cleanly on UPS battery.
- AC-1556: a node that stays off is powered on through its management port (for example IPMI or
  iDRAC).

## 7. Take a retired node out of the cluster

A node that stays off still counts as a vote. The cluster then needs more of the working nodes
before it starts any guest after a power cut. The limits and every refusal are in the header of
`platform/playbooks/remove-proxmox-nodes.yml`.

1. Declare the nodes in site-config's `proxmox_nodes_to_remove`, which must also stand in
   `proxmox_nodes_kept_off`, and the guests that go away with them in `proxmox_guests_to_remove`.
   Sync the inventory.
2. Take the power cord of each of these nodes out. A removed node that starts again in this network
   with its old configuration can break the cluster.
3. Launch `Remove Proxmox Nodes (Dev)` with Dry run on, `expected_repository_sha` set to the
   reviewed `dev` commit and `target_node` set to one node that stays. Read the plan: the nodes,
   how many root SSH keys each has in the cluster, each guest with its name and disks, and the votes
   needed before and after. A notice names a node for which no key was found.
4. The operator starts the real run: Dry run off, the same fields, and `confirm_remove` set to the
   sha256 of that plan. No backup job may run at that time, and no node that stays may be down.
5. If the run stops, its output lists what is done and what is not. Launch the dry run again; it
   plans the rest.
6. Then remove the nodes from site-config: `proxmox_nodes_to_remove`, `proxmox_guests_to_remove`,
   `proxmox_nodes_kept_off`, and `proxmox_node_boot_delay` if a node stands there.

What the removal leaves behind:

- The configs of the removed guests, and `corosync.conf` and `authorized_keys` as they were before,
  in `/root/agent-cloud-removed-nodes` on the node the run used.
- On the removed nodes' own drives: the guests' disks, and a copy of the cluster's configuration
  with its secrets, from the day the node last ran (Proxmox keeps `/etc/pve` in a local database).
  Wipe these drives before a machine is given away.
- The guests' backup archives. `Clean Up Proxmox Backup Archives (Dev)` counts them as archives of
  guests that no longer exist.
