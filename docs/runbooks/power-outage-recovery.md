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
   guests and nodes already match site-config's `proxmox_vm_boot` and `proxmox_node_boot_delay`.
   The plan also lists guests it leaves alone (undeclared and HA-managed guests); those lists are
   information. If the plan has operations, launch the template again with Dry run off and
   `confirm_apply` set to the sha256 the dry run printed.

## 2. When power returns

Each node starts by itself only if its BIOS setting from section 1 is in place. It then starts its
own start-at-boot guests, in their declared order, after its boot delay.

1. Check that every node is up. For a node that stays off, check its BIOS setting from section 1,
   then its power source and the outlet it is plugged into, including whether that outlet is on a
   UPS (an uninterruptible power supply). Remote power-on is not built yet (section 6).
2. Once the nodes are up, check Ceph health once, in the Proxmox UI, and note whether the Ceph
   flag `noout` is set. Do not clear it yet: see section 3, step 4.
3. Note any guest that does not come back, for section 3, step 3.
4. Continue with section 3. Every Semaphore template that reads a secret, those in sections 3 to
   5 included, fails until OpenBao is unsealed.

## 3. Unseal OpenBao

Where OpenBao uses manual unseal, it comes back sealed after a reboot, and a person must unseal
it. While it is sealed, every Semaphore deploy that reads a secret fails, including the deploys
that would repair other services. Why, and the plan to remove the step, are in
`plan/development/01-secrets-credentials.md`, under "Measured cost of problem 2 — the 2026-09-19
reboot".

1. Confirm that the OpenBao container is running.
2. Unseal it with `bao operator unseal` and the unseal key shards. Manual unseal is one of the
   permitted direct SSH cases in `plan/architecture/04-credentials-access.md`, section 2, "Direct
   SSH Access (PERMITTED scenarios)". The same row says what you must not do in that session:
   modify policies, create tokens, or write secrets.
3. A guest that did not come back, whose console shows `Input/output error` or stops at the
   `(initramfs)` prompt, is the case of `docs/runbooks/vm-guest-filesystem-recovery.md`. Its
   `Recover VM Guest (Dev)` template reads the Proxmox token from OpenBao, so it needs this
   section done first. The console steps of its section 4, typed by hand in the Proxmox UI, do
   not. If that guest is the OpenBao guest itself, use those console steps.
4. If the Ceph flag `noout` was set (section 2, step 2), find out who set it before clearing it.
   A planned reboot that was interrupted leaves it set (section 5, step 4), but someone may also
   hold it on purpose for maintenance, and the reboot playbook cannot tell which. Clear it as
   section 5, step 4 says only when it was left by an interrupted reboot run.

## 4. Verify

Set `target_service` to `<name>_svc` for each service group.

1. Run `Ensure Service Persistence (Dev)` on a Docker host's group first. It sets the boot
   settings, `docker.service` included, and restarts nothing. Without it, `Verify Service
   Persistence (Dev)` fails on a Docker host whose `docker.service` is not enabled.
2. Run `Verify Service Persistence (Dev)` on each group. It checks that every container starts at
   boot.
3. Run `Verify Service Health` on each group. It checks that the service answers on its declared
   health URL.
4. When every group has passed, check once in Grafana that none of these alerts is firing:
   `o11y_service_down`, `o11y_endpoint_probe_failed` and `o11y_endpoint_probe_missing`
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
4. If Semaphore cancels or times out the run, `noout` stays set and the next run refuses. Launch
   the same template with `reboot_action` set to `clear-noout`, with the same approval as a
   reboot. It only clears the flag and never reboots. Never change Ceph by hand.

For one service host instead of a node, use `Reboot Host (Dev)`, as its row in `AGENTS.md`
(Independent Workflows) says.

## 6. Not yet done

These planned changes are tracked in Plane and are not built:

- AC-1554: OpenBao unseals itself after a reboot. Until then, section 3 applies.
- AC-1555: the cluster shuts down cleanly on UPS battery.
- AC-1556: a node that stays off is powered on through its management port (for example IPMI or
  iDRAC).
