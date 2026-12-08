# Power outage recovery

Author: Joseph A. Wisneski IV

This runbook records how to bring the platform back after the Proxmox nodes lose power, and how to
prove that each part has come back. It is a template for any instance of agent-cloud, so it names no
host, node, address or guest of one site. Placeholders stand for instance values: `<node>` is a
Proxmox node name, `<vmid>` is a Proxmox guest id, `<service>` is a service name, `<name>_svc` is the
inventory group of that service, and `<vendor>`, `<setting name>`, `<value>` and `<date>` are the
cells to fill in the table in section 1. Read the real values from the site-config inventory and the
Proxmox UI, never from this file.

## 1. Before power returns

Do these checks before the next power loss, and again after any change to a node's BIOS.

1. Set each node's BIOS to power the node on when power returns after an AC loss (a loss of mains
   power). The setting has a vendor-specific name. This runbook calls it "restore power after AC
   loss", so find the vendor's equivalent name for it in that node's manual.
2. Record each node's setting in this table, with one row for each node.

| Node | Vendor | Setting name | Value | Checked on |
|------|--------|--------------|-------|------------|
| `<node>` | `<vendor>` | `<setting name>` | `<value>` | `<date>` |

3. List the nodes from the site-config inventory, never from this file. The keys of
   `proxmox_node_boot_delay` are node names, and the inventory group `proxmox_nodes` is the other
   place the node list lives. This repository does not show that either one is filled in, so check
   the site-config inventory itself.
4. Check that the boot settings are converged. Launch `Converge Proxmox VM Boot (Dev)` with
   Semaphore's Dry run on and `confirm_apply` empty. Semaphore is the deploy system that runs the
   templates in `platform/semaphore/templates.yml`. A dry run sends only read requests and writes
   nothing. If the plan lists no operations, the declared guests and nodes already match
   site-config's `proxmox_vm_boot` and `proxmox_node_boot_delay`. The plan's `report` rows are the
   planned writes, one per changed guest or node. Its `undeclared`, `ha_managed`, `startup_extra` and
   `nodes_without_delay` lists are information and appear even when nothing needs to change
   (`platform/playbooks/files/vm_boot.py:263-325`).

## 2. When power returns

When power returns, each node starts by itself only if its BIOS setting from section 1 is in place.
`onboot` is the guest's start-at-boot flag: it "Specifies whether a VM will be started during system
bootup" ([qm(1)](https://pve.proxmox.com/pve-docs/qm.1.html), `--onboot`). Each node waits for its
`startall-onboot-delay`, the "Initial delay in seconds, before starting all the Virtual Guests with
on-boot enabled" ([pvenode(1)](https://pve.proxmox.com/pve-docs/pvenode.1.html)). The converge sets
that value from `proxmox_node_boot_delay`. A guest's startup `order` is its start order priority, and
its `up` is the delay before the next guest is started (qm(1), "Automatic Start and Shutdown of
Virtual Machines").

The start order "can only be enforced between virtual machines running on the same host, not
cluster-wide" (qm(1), same section), so it does not order guests across nodes. "VMs managed by the HA
stack do not follow the start on boot and boot order options currently" (qm(1), same section). An HA
resource is a guest on the cluster's HA list, written `vm:<vmid>` or `ct:<vmid>`
(`platform/playbooks/reboot-proxmox-node.yml:40`).

Check each node in this order.

1. Check that the node is up. If it is not, check its BIOS setting from section 1, then its power
   source and the outlet it is plugged into, including whether that outlet is on a UPS (an
   uninterruptible power supply). Remote power-on is not built: AC-1556 is the planned change that
   powers a node on through its management port (for example IPMI or iDRAC).
2. Check Ceph health in the Proxmox UI. `Reboot Proxmox Node (Dev)` sets the Ceph flag
   `noout` around a reboot (`platform/playbooks/reboot-proxmox-node.yml:2-3`). The planned reboot in section 5 refuses to start unless Ceph reads `HEALTH_OK`
   (`platform/playbooks/reboot-proxmox-node.yml:41`).
3. Continue with section 3 for OpenBao, then section 4 for the services.

## 3. Unseal OpenBao

OpenBao is the secrets service. Production OpenBao comes back sealed after a reboot. Production uses
manual unseal, which the architecture docs call Shamir unseal, so a person must unseal it
(section 11 of `plan/architecture/05-platform-infra.md`). While OpenBao is sealed, every Semaphore
deploy that reads a secret fails, including the deploys that would repair other services
(`plan/development/01-secrets-credentials.md:185-186`).

Until auto-unseal exists, recovery is two steps: confirm that the container is running, then unseal
it (`plan/development/01-secrets-credentials.md:196-197`).

1. Confirm that the OpenBao container is running.
2. Unseal it with `bao operator unseal` and the unseal key shards. The architecture doc lists manual
   unseal as a permitted direct SSH case (`plan/architecture/04-credentials-access.md:388`, under
   section 2). Its row also says what you must not do in that session: modify policies, create
   tokens, or write secrets.

The unseal key lives only in the init file on the OpenBao VM, so this step needs SSH to that VM
(`plan/development/01-secrets-credentials.md:197-198`). Auto-unseal would remove this manual step
after a reboot. It is AC-1554 and is not done (section 6).

## 4. Verify

Run these checks in order. Set `target_service` to `<name>_svc` for each service that a template asks
about.

1. On a Docker host outside the local development inventory, `Verify Service Persistence` fails
   when `docker.service` is not enabled. The message is "docker.service is not enabled: containers
   will not start at boot" (`platform/playbooks/verify-service-persistence.yml:122-126`,
   `:192-196`). If that happens, run `Ensure Service Persistence` on that group first. It sets the
   boot settings and restarts nothing (`platform/playbooks/README.md`, section Service Deployment
   Workflow).
2. Run `Verify Service Persistence`. It checks each container's restart policy, which must be
   `always` unless the container is a declared one-shot (`platform/playbooks/README.md`, the row for
   `verify-service-persistence.yml`).
3. Run `Verify Service Health`. It checks that the service answers HTTP 200 from its declared health
   URL (`platform/playbooks/README.md`, the row for `verify-service-health.yml`).
4. Check in Grafana that none of these alerts is firing for a service you have recovered.
   - `o11y_service_down`, "Service telemetry scrape failed"
     (`platform/services/o11y/deployment/templates/alerts.yml.j2:20`).
   - `o11y_endpoint_probe_failed`, "Endpoint health check failed", and `o11y_endpoint_probe_missing`,
     "Endpoint health data missing" (`platform/services/o11y/deployment/templates/alerts.yml.j2:136-141`).
5. The alert `inference_vllm_not_recovered`, "vLLM has not come back on the DGX Sparks"
   (`platform/services/o11y/deployment/templates/alerts.yml.j2:1088-1093`), only detects a problem.
   It fires when the vLLM lifecycle logs no serving state, waits too long for its peer node, or needs
   an operator. Its meaning is explained in `platform/services/o11y/deployment/README.md`, lines
   705-716. Recovery is the dgx-spark lifecycle, which this repository does not own
   (`alerts.yml.j2:1092`).

## 5. Planned reboot

Use this section to reboot one node on purpose and to prove that it came back. It is not the recovery
from a power loss.

1. Dry run first. Launch `Reboot Proxmox Node (Dev)` with Semaphore's Dry run on. Every read runs and
   every refusal runs, and nothing is written. The final report says "would reboot <node>".
2. Real run. Each real run needs approval for that run, as the template comment says
   (`platform/semaphore/templates.yml:2669-2673`). Set `target_node` to the node, and set
   `confirm_reboot` to the same node name. `confirm_reboot` has no default, so a run that does not name
   the node twice is refused.
3. The run refuses before any write when one of these holds (`platform/playbooks/reboot-proxmox-node.yml:32-44`).
   - The API answers from the target node itself.
   - Ceph is not `HEALTH_OK`.
   - The Ceph flag `noout` is already set.
   - The Proxmox token lacks the privilege that the play names for the action.
4. The real run then does these steps, in order (`platform/playbooks/reboot-proxmox-node.yml:46-50`).
   - It sets the Ceph flag `noout` around the reboot. Ceph reports HEALTH_WARN while the flag is set
     (`platform/playbooks/reboot-proxmox-node.yml:56-58`).
   - It records the time and asks the node to reboot.
   - It waits until the node answers with an uptime below the uptime read before the request, and at
     or below the seconds since the request. Together, the two tests show that the node booted after
     the request.
   - It waits until every declared onboot guest on that node runs again. A guest that does not come
     back makes the run red, and the run names that guest's `<vmid>`.
   - Whatever happened, the run clears `noout` and reads the flag back.
5. Known failure. If Semaphore cancels or times out the run, the clearing step does not run, and
   `noout` stays set. The next run then refuses. Recover by launching the same template with
   `reboot_action` set to `clear-noout`, with the same approval as a reboot
   (`platform/playbooks/reboot-proxmox-node.yml:52-54`). The `clear-noout` action only clears the flag
   and never reboots (`:56-58`). Never change Ceph by hand.
6. Until its first live run, it is unverified whether a node reboot completes within its timeouts
   (`platform/semaphore/templates.yml:2673`).

For one service host, use `Reboot Host (Dev)`. It reboots the one host in the group named by
`target_service`, and it refuses unless `confirm_reboot` names that host (`platform/playbooks/reboot-host.yml`).
It proves the reboot by reading the host's kernel boot id before and after
(`platform/playbooks/reboot-host.yml:78`, `:97`). Run
`Verify Service Persistence` before it and `Verify Service Health` after it (`AGENTS.md`, Independent
Workflows).

## 6. Not yet done

Three planned changes are not built.

- AC-1554: OpenBao auto-unseal. Until it is built, section 3 applies after each reboot.
- AC-1555: clean shutdown. The start-at-boot play does not declare a guest's shutdown delay, and its
  header says that clean shutdown is separate work under AC-1555
  (`platform/playbooks/converge-proxmox-vm-boot.yml:25-27`).
- AC-1556: power-on of a node through its management port (for example IPMI or iDRAC).
