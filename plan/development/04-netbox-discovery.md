# 04 — NetBox & Discovery
> **Consolidates:** NETBOX-DISCOVERY-EXPANSION.md, NETBOX-LOCAL-ENGINE.md, SNMPV3-UPGRADE-PLAN.md (originals archived in `plan/archive/`)
>
> **Depends on:** 00, 01
>
> **Status:** ACTIVE (2026-11-04) — the core discovery pipeline (Phases 1–2c) is IMPLEMENTED; SNMPv3 (Phase D) and LLDP (Phase E) are DEFERRED; the NetBox local engine fix is ACTIVE; the discovery stall diagnosis of 2026-08-24 is PROPOSED. The section statuses below govern.
>
> Part of the dependency-ordered `plan/development/` set (00–10). The source
> plans are merged verbatim below under provenance dividers to preserve all
> detail; read in numbered order to execute.


<!-- ======================= source: NETBOX-DISCOVERY-EXPANSION.md ======================= -->

# NetBox Discovery Pipeline Architecture

**Date:** 2026-04-04 (original) / **2026-05-06** (converted to architecture reference)
**Status:** IMPLEMENTED — Core pipeline (Phases 1-2c) complete and operational. Phase D (SNMPv3) and E (LLDP) are deferred extensions.

---

## Overview

The NetBox discovery pipeline automatically populates NetBox DCIM/IPAM with infrastructure data from multiple sources. Four orb-agent worker backends collect data via APIs, network scans, and SNMP, then push entities through the Diode ingestion pipeline into NetBox. The pipeline runs on a schedule via Semaphore and requires no manual data entry for supported device types.

---

## Pipeline Architecture

```mermaid
graph TB
    subgraph Sources["Data Sources"]
        PVE["Proxmox VE API<br/>(nodes, VMs, LXC, cluster)"]
        PFS["pfSense REST API<br/>(device, interfaces, ARP, gateways)"]
        NMAP["nmap SYN/connect scan<br/>(live IPs, open ports)"]
        SNMP["SNMPv2c/v3<br/>(device enrichment, OIDs)"]
    end

    subgraph Workers["Orb-Agent Worker Backends"]
        PXW["proxmox_discovery<br/>schedule: 0 */6 * * *<br/>97 entities"]
        PFW["pfsense_sync<br/>schedule: */15 * * * *<br/>~30 entities"]
        NDW["network_discovery<br/>schedule: 0 */2 * * *<br/>32+ IPs"]
        SNW["snmp_discovery<br/>(enriches SNMP devices)"]
    end

    subgraph Pipeline["Diode Ingestion Pipeline"]
        GRPC["ingress-nginx<br/>(gRPC + OAuth2)"]
        ING["diode-ingester<br/>(Redis streams)"]
        REC["diode-reconciler<br/>(NetBox sync)"]
        AUTH["diode-auth + Hydra<br/>(OAuth2 tokens)"]
    end

    subgraph NetBox["NetBox DCIM/IPAM"]
        DEV["Devices<br/>(physical nodes, pfSense)"]
        VM["Virtual Machines<br/>(QEMU VMs, LXC)"]
        CLU["Clusters<br/>(Proxmox cluster)"]
        IP["IP Addresses<br/>(primary_ip4)"]
        IFC["Interfaces"]
        SITE["Sites / Regions / Racks"]
    end

    subgraph Secrets["OpenBao Vault"]
        VAULT["secret/services/discovery/*<br/>AppRole: orb-agent"]
    end

    PVE --> PXW
    PFS --> PFW
    NMAP --> NDW
    SNMP --> SNW

    PXW --> GRPC
    PFW --> GRPC
    NDW --> GRPC
    SNW --> GRPC

    GRPC --> AUTH
    GRPC --> ING
    ING --> REC
    REC --> NetBox

    VAULT -.-> Workers
```

---

## Discovery Tiers

| Tier | Source | Worker | Schedule | Entities | What It Discovers |
|------|--------|--------|----------|----------|-------------------|
| **T1 -- Network Scan** | nmap | network_discovery | Every 2h | IPs, ports | Live hosts on {{ discovery_target_subnet }} |
| **T2 -- SNMP Enrichment** | SNMPv2c | snmp_discovery | With T1 | Device details | Hostname, manufacturer, model, interfaces, MACs |
| **T3 -- API Workers** | Proxmox REST | proxmox_discovery | Every 6h | 97 entities | Nodes, VMs, LXC, interfaces, guest IPs |
| **T3 -- API Workers** | pfSense REST | pfsense_sync | Every 15m | ~30 entities | Firewall device, interfaces, ARP, gateways |
| **T4 -- Topology** | LLDP/CDP | *(deferred)* | -- | Cables | Physical network connections |

---

## Worker Specifications

### proxmox_discovery (v3.0.0)

Custom orb-agent worker (`workers/proxmox_discovery/`). Queries Proxmox VE API for the complete cluster inventory.

**Entity mapping:**
```
Node      -> Device (role: hypervisor)     + Interface + IPAddress (primary_ip4)
VM (QEMU) -> VirtualMachine               + VMInterface + IPAddress (primary_ip4)
LXC       -> VirtualMachine               + VMInterface + IPAddress (primary_ip4)
Cluster   -> Cluster (type: "Proxmox VE", scope_site from inventory)
```

**Key behaviors:**
- `_build_node()` uses first IPv4 from management bridge interfaces for `primary_ip4`
- `_build_vm()` uses the first usable guest agent IPv4. If none is available,
  it may use a validated static IPv4 from Proxmox cloud-init `ipconfig0` or
  `ipconfig1`, keeping the matched configuration key as the synthetic
  VMInterface name. DHCP, malformed, loopback, and link-local values are skipped.
  After promotion from the older worker that named every fallback interface
  `eth0`, audit for stale `eth0` VMInterfaces; do not delete records without
  checking current guest-agent data and Diode reconciliation.
- `_build_lxc()` uses first container IPv4
- `_pick_primary_ipv4()` skips loopback, link-local, and IPv6 addresses
- `_sanitize_description()` strips lines containing credential keywords before ingestion
- VMs and LXC use `VMInterface` (not `Interface`) and `assigned_object_vm_interface` for IP linking
- Resource fields (`vcpus`, `memory`, `disk`) are set directly on VirtualMachine
- Cluster name is queried from the Proxmox API (`prox.cluster.status.get()`)
- Credentials from OpenBao at `secret/services/discovery/proxmox_api/`

### pfsense_sync (v1.3.0)

Orb-agent worker (`workers/pfsense_sync/`). Queries pfSense REST API every 15 minutes.

**Entity mapping:**
```
pfSense   -> Device (role: gateway-router) + Interface + IPAddress (primary_ip4)
```

**Key behaviors:**
- Device name uses FQDN from pfSense
- Queries interfaces before device creation to find LAN interface by `descr == "LAN"` for primary IP
- Pushes interfaces, IPs, gateways, and ARP entries
- Site entity always emitted with lat/lon coordinates regardless of region
- Credentials from OpenBao at `secret/services/discovery/pfsense/`

### network_discovery

Orb-agent worker using nmap SYN/connect scans.

**Key behaviors:**
- Scans {{ discovery_target_subnet }} every 2 hours
- Discovers 32+ live IPs and open ports
- Creates bare IPAddress entities (no device association)

### snmp_discovery

Orb-agent worker for SNMPv2c device enrichment.

**Key behaviors:**
- Runs alongside network_discovery
- Enriches SNMP-responsive devices with hostname, manufacturer, model, interfaces, MACs
- Currently SNMPv2c; SNMPv3 upgrade deferred (see `plan/development/04-netbox-discovery.md`)

---

## Organizational Hierarchy

All organizational data is templated from site-config inventory into `agent.yaml.j2`:

| Inventory Variable | NetBox Entity |
|-------------------|---------------|
| `discovery_region` | Region |
| `discovery_site_name` | Site |
| `discovery_site_latitude`, `discovery_site_longitude` | Site GPS coordinates |
| `discovery_location_name` | Location |
| `discovery_tenant_name` | Tenant |
| `discovery_rack_assignments` | Per-node rack mapping |
| `discovery_pfsense_device_role` | DeviceRole for pfSense |
| `discovery_pfsense_rack` | Rack for pfSense |

**Current state:**
- 1 region (US East), 1 site (Uhstray.io Datacenter), 1 location (Server Room)
- 2 racks (Server Rack, GPU Server Rack)
- 11 devices with rack assignment, 31 with tenant

---

## Deduplication Strategy

Each discovery source uses a unique `agent_name` / `app_name` to prevent cross-source conflicts:

| Source | Agent Name | Entity Types |
|--------|-----------|--------------|
| network_discovery | `netbox-discovery-agent` | IPAddress (bare) |
| snmp_discovery | `netbox-discovery-agent` | Device, Interface, IPAddress |
| proxmox_discovery | `proxmox-discovery-agent` | Device, VirtualMachine, Cluster, Interface, IPAddress |
| pfsense_sync | `pfsense-sync-agent` | Device, Interface, IPAddress |

**Merge rules:** Proxmox API is authoritative for nodes and VMs. pfSense REST API is authoritative for firewall devices. Network/SNMP discovery fills gaps for non-API-accessible devices.

---

## Cleanup Tooling

Diode is strictly additive -- it creates and updates but never deletes. Config renames, version bumps, or template variable changes create orphaned objects. The `cleanup-netbox.yml` playbook (Semaphore Template 57) provides safe, parameterized cleanup.

**Operations (all default off, dry_run=true for safety):**

| Operation | Extra Var | Description |
|-----------|-----------|-------------|
| Cleanup duplicates | `cleanup_duplicates=true` | Remove duplicate devices by strategy (tenant/lowest_id/highest_id) |
| Replace device | `replace_device_old=X replace_device_new=Y` | Delete old device when replacement exists |
| Migrate region | `migrate_region_old=X migrate_region_new=Y` | Move sites between regions, delete empty source |
| Migrate rack | `migrate_rack_old=X migrate_rack_new=Y` | Move devices between racks, delete empty source |
| Delete orphans | `delete_orphans=true` | Remove regions/racks/locations with zero references |
| Cleanup VMs as Devices | `cleanup_vm_orphans=true` | Remove Device entries that now exist as VirtualMachine (post-v3.0.0 migration) |

The cleanup playbook is a permanent operational tool, not a one-time fix.

---

## OpenBao Credential Organization

| Path | Contents | Used By |
|------|----------|---------|
| `secret/services/discovery/proxmox_api` | url, token_id, api_token | Proxmox worker |
| `secret/services/discovery/pfsense` | api_key, host | pfSense sync |
| `secret/services/discovery/snmp_v3` | username, auth_password, priv_password | SNMP (Phase D) |
| `secret/services/netbox` | All NetBox secrets | orb-agent, deploy |
| `secret/services/approles/orb-agent` | role_id, secret_id | orb-agent vault auth |

---

## Diode SDK Entity Coverage

**Currently used (17 types):** Cluster, ClusterType, Device, DeviceRole, DeviceType, Entity, Interface, IPAddress, Location, Manufacturer, Platform, Rack, Region, Site, Tenant, VirtualMachine, VMInterface

**Available in SDK v1.10.0 but not yet needed:** Cable, CircuitTermination, ConsolePort, FrontPort, PowerFeed, Prefix, RearPort, VLAN, VLANGroup, VRF, and 70+ more

---

## Deferred Extensions

### Phase D: SNMPv3 Upgrade

Moved to a dedicated plan: [SNMPv3 Upgrade Plan, embedded below](#snmpv3-upgrade-plan)

**Status:** DEFERRED
**Rationale:** SNMPv2c is sufficient for current device set. SNMPv3 adds authentication and encryption but requires per-device credential management.

### Phase E: LLDP Topology Discovery

**Status:** DEFERRED (awaiting test Proxmox cluster)
**Priority:** MEDIUM -- completes the physical topology picture
**Blocked by:** Requires installing lldpd on Proxmox hypervisors. Playbooks are on branch `feat/lldp-hypervisor-setup` -- to be tested on a dedicated Proxmox test cluster before production deployment.

LLDP maps physical cable connections -- which port on device A connects to which port on device B. This creates NetBox Cable entities linking interfaces across devices.

**Current state:**
- pfSense: lldpd installed and running, seeing switch neighbors
- Proxmox nodes: lldpd NOT installed

**Data collection approach:** SSH-based `lldpctl -f json0` (pfrest v2 does not expose LLDP via REST). Collected by Ansible playbook on schedule (every 6h), parsed and pushed to Diode as Cable entities.

**Implementation steps (when unblocked):**
1. Install lldpd on Proxmox nodes (`install-lldpd.yml`)
2. Collect LLDP topology and push to Diode (`collect-lldp-topology.yml`)
3. Validate Cable entities in NetBox (`check-discovery.yml` extension)

**Diode SDK Cable entity pattern:**

```python
from netboxlabs.diode.sdk.ingester import Cable, Entity, GenericObject, Interface, Device, DeviceType, Manufacturer, Site

a_term = GenericObject(
    object_interface=Interface(
        name="eth0",
        device=Device(name="hypervisor-01", device_type=DeviceType(model="...", manufacturer=Manufacturer(name="...")), site=Site(name="...")),
    )
)

b_term = GenericObject(
    object_interface=Interface(
        name="port24",
        device=Device(name="switch-01", device_type=DeviceType(model="...", manufacturer=Manufacturer(name="...")), site=Site(name="...")),
    )
)

cable = Cable(
    a_terminations=[a_term],
    b_terminations=[b_term],
    status="connected",
    label="LLDP-discovered",
)
entities.append(Entity(cable=cable))
```

**Device name resolution:**

| LLDP Field | NetBox Match |
|------------|-------------|
| Chassis sysName | Device.name (exact match or FQDN to hostname) |
| Port ID (ifname) | Interface.name on the matched device |
| Port description | Fallback for interface name if Port ID is a MAC |
| Management IP | Fallback device lookup via IPAddress.address |

Unresolved neighbors (devices not in NetBox) are logged but do not create cables.

---

## Dropped Approaches

| Approach | Why Dropped | Alternative |
|----------|-------------|-------------|
| NAPALM device_discovery | No FreeBSD driver for pfSense, Linux driver useless for Proxmox | pfSense REST + Proxmox API workers |

---

## Implementation History

The following phases were completed during initial development and are documented here for context on design decisions made.

| Phase | Date | What Was Done |
|-------|------|---------------|
| 1. pfSense REST API sync | 2026-04-05 | Worker package, 15m schedule, FQDN naming, gateway-router role |
| 2a. Proxmox cluster metadata | 2026-04-16 | Worker for nodes/VMs/LXC, resource annotations, Proxmox API auth |
| 2b. Proxmox guest network | 2026-04-16 | Guest agent IP queries, graceful fallback |
| 2.5. Seed data templating | 2026-04-17 | Organizational hierarchy from inventory vars into agent.yaml.j2 |
| 2.6. Cleanup tooling | 2026-04-18 | Generic parameterized cleanup playbook (Semaphore Template 57) |
| 2c-i. Primary IPv4 | 2026-04-21 | All devices/VMs get primary_ip4 via restructured builders |
| 2c-ii. Cluster modeling | 2026-04-21 | VMs/LXC as VirtualMachine entities, Cluster from API |
| 2c-iii. GPS coordinates | 2026-04-21 | Site entity always emitted with lat/lon |
| 2c-iv. Description sanitization | 2026-04-21 | Credential keyword stripping before Diode ingestion |

### Existing VM guest-agent repair (PR #186 follow-up)

**Status:** ACTIVE — playbook prepared; live check-mode and installation proof pending.
Newly provisioned VMs receive `qemu-guest-agent` through the
cloud-init template. Older VMs may lack it, so their interface addresses cannot be
read through the Proxmox guest-agent API. The validated cloud-init address fallback
already lives in the discovery worker; the old PR's coordinate repair and duplicate
fallback must not be ported over it.

1. Add a Semaphore playbook that selects one explicit `<name>_svc` group (refusing
   an empty group or a host pattern), refuses a VM without the guest-agent virtio
   port, resolves sudo access, ensures the package is present, and starts the
   service. A package state check must use `apt` directly rather than the return
   code of `dpkg -l`.
2. Publish a Dev template with a required `target_service` survey field so the
   operator chooses the target group before the task runs.
3. Validate playbook syntax, template parsing, and a check-mode run before a live
   Semaphore run. Check mode is expected to refuse each VM without the port; enable
   that VM's Proxmox `agent` option first by running **Resize VM** for the service with
   `allow_reboot=true`. It converges `agent=1`, as `provision-vm.yml` sets for new VMs,
   and restarts the guest while the change is pending. Production installation remains
   pending that live verification.

---

## Operational Lessons

1. **Semaphore inventory is an inline copy** -- it does NOT read from `site-config/inventory/production.yml`. Must be synced manually via API PUT when inventory vars change. This caused a duplication incident (34 to 63 devices).

2. **YAML `>-` breaks Python in Ansible** -- folded scalar collapses multi-line Python into one line, destroying indentation. Use `ansible.builtin.shell` with literal `|` scalar and bash heredoc (`<< 'PYSCRIPT'`).

3. **Diode is additive-only** -- never deletes. Any config rename, version bump, or template variable change creates orphans. The cleanup playbook is a permanent operational tool, not a one-time fix.

4. **NetBox v2 API tokens** with pepper-based hashing may return "Invalid v1 token" -- workaround: use Django management shell via Semaphore for admin operations.

<!-- ======================= source: NETBOX-LOCAL-ENGINE.md ======================= -->

# NetBox Local Engine — Fix Plan

> **Location:** `plan/development/04-netbox-discovery.md`
> **Date:** 2026-06-12 · **Status:** ACTIVE — app tier proven locally under podman (2026-06-13); Semaphore-wiring + .example-template gap remain · **Owner:** uhstray-io
> **Context:** Local-dev (`LOCAL-DEV-DEPLOYMENT.md`) wants NetBox runnable on a developer laptop. NetBox is the platform's one Docker-required service. This plan resolves a hard blocker: the local Semaphore control plane (which runs in the **podman-machine VM**) cannot drive **Docker Desktop's** daemon, and lays out the robust fix.

**Goal:** Run a NetBox **app-tier** profile locally through the same local Semaphore control plane as every other service — without depending on Docker Desktop, and without forking NetBox's deployment.

**TL;DR recommendation:** Run NetBox's app tier under **podman** via the existing mounted-socket model (Option A). NetBox's deploy library already honors `CONTAINER_ENGINE`; the real work is podman-compatible startup ordering, a podman image build, and excluding the discovery/orb-agent tier. This keeps **one local engine** and sidesteps the cross-VM problem entirely.

---

## 1. The blocker (debugged)

`make local-deploy-netbox` would run `deploy-netbox.yml` **inside the local Semaphore container**, which lives in the podman-machine VM and drives that VM's podman engine over a mounted socket (`CONTAINER_HOST=unix:///run/podman/podman.sock`). NetBox, today, is a Docker service. Docker Desktop runs in its **own, separate** VM. The Semaphore container cannot reach it:

```mermaid
flowchart LR
  subgraph mac["macOS host"]
    subgraph pvm["podman-machine VM"]
      SEM["local Semaphore<br/>deploy-netbox.yml"]
      PE["podman engine<br/>/run/podman/podman.sock ✓"]
    end
    subgraph dvm["Docker Desktop VM (separate)"]
      DD["docker daemon"]
    end
    SOCK["~/.docker/run/docker.sock<br/>(unix socket on the Mac)"]
  end
  SEM -->|mounted socket| PE
  SEM -.->|"/Users virtiofs: file visible,<br/>but connect() FAILS"| SOCK
  SOCK --- DD
  SEM -.->|"no TCP daemon (2375 off)"| DD
```

**Evidence (2026-06-12):**
- Docker daemon socket: `unix://$HOME/.docker/run/docker.sock`.
- That path **is** visible in the podman VM (under the `/Users` virtiofs share) — but virtiofs shares the *file node*, not the live socket endpoint. The listening daemon is in a different VM/kernel, so `connect()` from the podman VM fails. A unix socket is not usable across a file share.
- Docker Desktop exposes **no TCP daemon** (`tcp://localhost:2375` is off by default, and enabling it is insecure + manual).
- Net: the podman-VM Semaphore has exactly one engine it can drive — podman.

## 2. Why NetBox was "Docker-required" — and what actually applies locally

From the root conventions [1] and `PODMAN-VS-DOCKER-COMPOSE.md` [2], NetBox uses Docker for four reasons. Only some matter for a **local app-tier** profile:

| Reason | Applies to local app-tier? |
|---|---|
| Privileged orb-agent (`--privileged`, `CAP_NET_RAW`, host net) for discovery | **No** — discovery/orb-agent are excluded locally (no real network to scan) [3] |
| Bind-mounted secrets (Diode client secret at `/run/secrets/...`) | **No** for app-tier; podman bind-mounts work regardless |
| `depends_on: condition: service_healthy` staged startup (podman-compose 1.0.6 ignored these) | **Partially** — needs handling under podman (§4) |
| `lib/common.sh` "hardcoded to Docker" | **No** — it already reads `CONTAINER_ENGINE` (`platform/services/netbox/deployment/lib/common.sh:40-43`); set it to `podman` |

So the only genuine app-tier obstacle is **startup ordering** when `depends_on` health conditions are ignored — and NetBox's own `deploy.sh`/`lib` already stage startup with explicit `wait_for_healthy`/`wait_for_started` helpers, so the compose conditions may not be load-bearing. This must be verified, not assumed.

## 3. Decision criteria (alternatives considered)

| Option | Verdict | Why |
|---|---|---|
| **A. Run app-tier under podman** via the existing socket model | **Chosen** | One local engine, zero cross-VM problem, reuses the whole local-dev mechanism (shared deploy dir, label=disable, manage-secrets). NetBox lib already honors `CONTAINER_ENGINE`. Cost: verify podman startup ordering + a podman image build. |
| B. Bridge Semaphore → Docker Desktop over TCP (`host.containers.internal:2375`) | Rejected | Requires enabling Docker Desktop's **insecure, unauthenticated** TCP daemon (manual, security-hostile), and splits the engine across two VMs — fragile and un-prod-like. |
| C. Run `deploy-netbox.yml` on the Mac host (outside Semaphore) against Docker Desktop | Rejected | Breaks "make bootstraps, Semaphore operates" (the local-dev paradigm and Critical Rule #1-as-code). A full service deploy is not a host-bootstrap exception. |
| D. Socket proxy (socat TCP↔unix into the Docker VM) | Rejected | The Docker socket lives in Docker Desktop's VM; nothing in the podman VM can reach the daemon to proxy it. Same wall as B without the (bad) TCP option. |
| E. Mount the Docker socket into Semaphore | Rejected | Confirmed non-functional — unix socket is dead across the virtiofs share (§1). |

## 4. Implementation plan (Option A)

Mirrors the DNS/Caddy local conversions — composable, one codebase, podman via the mounted socket.

- [ ] **Engine var**: `netbox_svc` inventory group sets `container_engine=podman` (NetBox `lib/common.sh` already branches on `CONTAINER_ENGINE`). Confirm `compose()` resolves to `podman compose`/`podman-compose` and the project flags (`--project-name netbox -f docker-compose.yml`) work under podman.
- [ ] **App-tier-only selection**: bring up only `netbox`, `netbox-worker`, `postgres`, `redis`, `redis-cache` — exclude `ingress-nginx`, `diode-*`, `hydra*`, `diode-redis`. Prefer **compose `profiles:`** (tag the discovery services `profiles: [discovery]` so they're opt-in) over passing explicit service lists — declarative, and keeps prod (which runs everything) unchanged when the profile is enabled. Gate via a `netbox_discovery` inventory var (default off locally, on in prod).
- [ ] **Startup ordering under podman**: verify NetBox's `deploy.sh` staged startup + `wait_for_*` helpers make the `depends_on: condition: service_healthy` conditions non-load-bearing. If podman-compose still races, stage explicitly in deploy.sh (DB+redis first → wait healthy → app), not by forking compose.
- [ ] **Image build under podman**: `netbox:latest-plugins` builds from `Dockerfile-Plugins`. Build it with `podman build` in the deploy (or pre-build step). Pin the base NetBox tag. Confirm the plugins layer builds on arm64 (assumption — verify at execution).
- [ ] **Local plumbing**: reuse `tasks/place-monorepo.yml`; `compose.local.yml` overlay (resource caps; `label=disable` if any host bind-mounts); same-path shared deploy dir; `LOCAL_FAKE_` secrets via `manage-secrets` for the app-tier subset (DB/Redis/superuser only — no Diode/Hydra secrets when discovery is off).
- [ ] **Wire-in**: `netbox_svc` group in `local-dev.yml.example` + bootstrap `_inv_ini`; reuse the existing `deploy-netbox.yml` (it's already composable) — add the discovery-profile gate; port `127.0.0.1:8000`; Caddy route (`netbox.agent-cloud.test → netbox:8080` once on a shared network).
- [ ] **Docs/tests**: `docs/LOCAL-DEV.md` registry + the engine note; BATS for the profile gate; plan checkbox.

**Gate:** `make local-deploy-netbox` runs through local Semaphore under podman; the app tier comes up healthy (NetBox UI on `127.0.0.1:8000`); discovery/orb-agent absent; idempotent re-run; the build is arm64-native.

## 4a. Validation results (2026-06-13)

Option A executed and proven locally:

- **Image builds under podman** — `netbox:latest-plugins` (801 MB) built rootful in the VM, no issue.
- **App tier boots healthy under podman** — `postgres + redis + redis-cache + netbox + netbox-worker` via `podman compose ... up -d --no-deps netbox netbox-worker` (driven from the Mac, so the deploy-dir bind-mounts resolve via the `/Users` virtiofs share). UI 200 on `127.0.0.1:8000`. The **diode plugin loads without the discovery pipeline running** (it only contacts Diode on ingest), so app-tier-only is viable with a fake `netbox_to_diode` secret.
- **Container discovery works without Docker, orb-agent, or Diode** — `scripts/local-netbox-discover.sh` (`make local-netbox-discover`) feeds `podman ps` into NetBox via the Django ORM, creating 9 agent-cloud containers (local-openbao, local-semaphore, dns, caddy, the 5 netbox-* containers) as `VirtualMachine`s in a `agent-cloud-local` Podman cluster. Idempotent (`update_or_create`).
- Captured repeatably: `scripts/local-netbox-up.sh` (`make local-netbox`) — clone context → fake env → build-if-absent → app-tier up → wait healthy.

Gotchas found + fixed: `API_TOKEN_PEPPER_1`/`SECRET_KEY` must be ≥50 chars; this NetBox build uses **v2 (HMAC-hashed) API tokens** with a `version`-dependent check constraint — hand-creating a token via the ORM is fiddly, so the discovery feed uses the ORM directly (no token).

## 4b. Does NetBox actually need Docker? (finding)

The local result reframes the long-standing "NetBox = Docker" rule. Separating capabilities:

| Capability | Engine reality |
|---|---|
| NetBox app (web/worker/db/redis) | **Podman is fine** — proven healthy locally. No Docker need. |
| **Container** inventory (what we discovered: `podman ps` → NetBox) | **Podman** — this is podman's own data; Docker irrelevant. |
| Full Diode pipeline (hydra + diode-* + ingress) | **Untested** under podman — more services with `depends_on: condition: service_healthy` (podman-compose historically ignored these), but `deploy.sh` stages startup explicitly, so likely OK. Needs validation. |
| **Network/IPAM** discovery (orb-agent nmap/SNMP subnet scans — the real prod DCIM value) | Needs `CAP_NET_RAW`/privileged. Already runs as a standalone **`sudo $CONTAINER_ENGINE run --privileged --net=host`** — engine-agnostic; **`sudo podman` works on Linux**, not Docker-specific. (macOS can't scan at all — VM NAT — Docker or podman.) |

**So the Docker requirement was never a hard technical need** — it was the path of least resistance around (a) podman-compose's `depends_on`-health gap (which `deploy.sh`'s explicit staging already mitigates) and (b) a known-good setup. The orb-agent's privilege need is met by `sudo podman` on Linux.

**Important distinction:** what we discovered locally is the **container fleet** (`podman ps`), NOT the prod **network** discovery (real subnets/devices/IPs via nmap+SNMP). Those are different NetBox use cases.

**Recommendation:** NetBox can very likely **standardize on podman** (dropping the Docker special-case, simplifying the engine split to "podman everywhere; `sudo podman` for the privileged agent"). Before changing prod, validate two things on the prod Linux host under podman: (1) the **full** stack (incl. Diode/Hydra) comes up healthy via `deploy.sh`'s staged startup; (2) the **orb-agent** network scan works under `sudo podman run --privileged --net=host`. Local already proves the app tier + container discovery. This finding should feed back into `PODMAN-VS-DOCKER-COMPOSE.md` and the root `CLAUDE.md` Container Runtime section.

## 5. Risks & open questions

| Item | Risk | Mitigation |
|---|---|---|
| podman-compose `depends_on: condition` support | Startup races if both compose conditions are ignored **and** deploy.sh doesn't fully stage | Verify deploy.sh staging first; if needed, stage in deploy.sh (don't fork compose) |
| `netbox:latest-plugins` arm64 build | Plugins layer may pull amd64-only wheels/deps | Build + test on arm64 at execution; fall back to documented emulation for the build only |
| compose `profiles` under podman-compose | Older podman-compose may not honor `profiles:` | Confirm the installed podman-compose version supports profiles; else gate via explicit service list in deploy.sh (still one codebase) |
| Footprint | ~5 app-tier containers + Postgres/Valkey | Cap via `compose.local.yml`; measure against the §10 tier budget in the local-dev plan |

## 6. Convention compliance

One codebase (profile-gated, no fork), Semaphore-operated, manage-secrets for the subset, podman default — all consistent with `LOCAL-DEV-DEPLOYMENT.md` and the Critical Deployment Rules. The prod NetBox deploy is unchanged (discovery profile on; engine `docker`).

## 7. References

1. *(repo)* `CLAUDE.md` — Container Runtime section ("Docker required for NetBox").
2. *(repo)* `plan/architecture/05-platform-infra.md` — engine constraints, podman-compose gaps.
3. *(repo)* `platform/services/netbox/deployment/CLAUDE.md` — orb-agent privileged/discovery requirements; macOS raw-socket limits.
4. *(repo)* `platform/services/netbox/deployment/lib/common.sh:40-71` — `CONTAINER_ENGINE`-aware compose wrapper (already not Docker-hardcoded).
5. *(repo)* `plan/development/00-foundation-local-dev.md` — the local-dev paradigm + the NetBox app-tier item this plan unblocks.
6. *(local)* Reachability debug, 2026-06-12 — docker socket path, virtiofs share visibility, no TCP daemon (§1).

## 8. Revision history

| Date | Change |
|---|---|
| 2026-06-12 | Initial plan: debugged the podman-VM↔Docker-Desktop blocker (unix socket dead over virtiofs; no TCP daemon); chose Option A (NetBox app-tier under podman) with rejected alternatives; implementation phases + risks |
| 2026-06-13 | Executed Option A: image builds + app tier healthy under podman; container discovery via ORM (`make local-netbox` / `local-netbox-discover`) — 9 containers as VMs, idempotent (§4a). Added the "does NetBox need Docker?" finding (§4b): no hard need — podman fits the app + container discovery; orb-agent privilege is met by `sudo podman` on Linux; recommend validating the full stack + agent under podman then dropping the Docker special-case. Open gaps: `env/*.env.example` templates missing from the repo (live values only in site-config — fresh `deploy.sh` can't `copy_example`); full Semaphore-wired composable local path; Diode pipeline under podman unproven |

<!-- ======================= source: SNMPV3-UPGRADE-PLAN.md ======================= -->

# SNMPv3 Upgrade Plan

**Date:** 2026-04-21
**Status:** DEFERRED — security hardening only, not blocking functionality
**Priority:** LOW
**Effort:** Medium (credential setup + snmpd config on pfSense)
**Impact:** Medium (encrypted SNMP on the wire)

---

## Overview

Upgrade the existing SNMP discovery from SNMPv2c (plaintext community string) to SNMPv3 (SHA auth + AES encryption). Currently the `snmp_discovery` orb-agent backend does a subnet-wide scan of 192.168.1.0/24 on port 161 using an SNMPv2c community string. Any device responding to SNMP gets enriched with hostname, manufacturer, model, interfaces, and MACs.

## Current State

- **SNMPv2c** community string stored in OpenBao at `secret/services/netbox/snmp_community`
- **snmp_discovery** backend runs every 6 hours via orb-agent
- **Devices responding to SNMP:** primarily pfSense (Netgate 4200) and any managed network gear
- Proxmox nodes do NOT run snmpd by default — enriched via Proxmox API worker instead
- pfSense REST API provides richer data than SNMP — the SNMP scan is supplementary

## Why Deferred

1. Proxmox API (Phase 2) already provides most device data
2. pfSense REST API provides richer data than SNMP
3. The community string is already stored in OpenBao (not hardcoded)
4. The SNMP scan runs on an isolated management LAN

## Implementation (when prioritized)

### 1. Generate SNMPv3 credentials
- Create username, auth password (SHA), privacy password (AES)
- Store in OpenBao at `secret/services/discovery/snmp_v3`

### 2. Configure snmpd on pfSense
- Add SNMPv3 user via pfSense web UI or CLI
- Optionally disable SNMPv2c to enforce encryption

### 3. Update agent.yaml.j2
- Change SNMP policy from SNMPv2c to SNMPv3
- Reference vault paths for SNMPv3 credentials
- Update protocol_version, add auth/priv settings

### 4. Update Semaphore inventory
- Add SNMPv3-related template variables if needed

### 5. Test and validate
- Verify snmp_discovery still enriches devices
- Confirm SNMPv2c is disabled (if desired)
- Packet capture to verify encryption on the wire

## OpenBao Credential Layout

| Path | Contents |
|------|----------|
| `secret/services/discovery/snmp_v3` | username, auth_password, priv_password |
| `secret/services/netbox/snmp_community` | Legacy SNMPv2c community string (keep until migration complete) |

<!-- ======================= source: DISCOVERY-STALLED-2026-08-24.md ======================= -->

# Discovery Pipeline Stalled Since 2026-04-23 — Diagnosis & Fix Plan

**Status:** PROPOSED. Found 2026-08-24 while checking whether two newly-provisioned hosts
would be auto-registered in IPAM. They were not, and the reason is not specific to them.

## Symptom

IPAM has not been written to by discovery in four months, while every component reports
healthy. Nothing alerts, because the containers are up and the agent is running — it is
simply failing every cycle.

Observed (read-only, on the NetBox host):

```
<gh-runner-01-ip>: NOT in NetBox     # provisioned 2026-08-24
<gh-runner-02-ip>: NOT in NetBox     # provisioned 2026-08-24

IPAddress records: 24 | VirtualMachine: 20 | Device: 13
Most recent discovery-tagged write: 2026-04-23
netbox-orb-agent: Up 4 months | 252 log lines in the last 24h, all errors
```

## Evidence

Every cycle, `netbox-orb-agent` fails to resolve six vault references and then has no
usable policy to run:

```
ERROR "Failed to retrieve secret during polling" path=secret/services/discovery/pfsense/api_key
ERROR "Failed to retrieve secret during polling" path=secret/services/discovery/pfsense/host
ERROR "Failed to retrieve secret during polling" path=secret/services/discovery/proxmox_api/url
ERROR "Failed to retrieve secret during polling" path=secret/services/discovery/proxmox_api/token_id
ERROR "Failed to retrieve secret during polling" path=secret/services/discovery/proxmox_api/api_token
ERROR "Failed to retrieve secret during polling" path=secret/services/netbox/snmp_community
ERROR "failed to get policy" error="unknown policy ID"          (x4, once per cycle)
ERROR "error running scanner" backend=network_discovery error="exit status 1"
```

## Diagnosis

**It is missing secret material, not broken syntax or a broken agent.**

The discriminator: `agent.yaml.j2` resolves its refs with the same
`vault://secret/<path>/<key>` form throughout — lines 29-30 use
`secret/services/netbox/orb_agent_client_id` and `.../orb_agent_client_secret`, and
those are **absent from the failure list**. The agent authenticates to OpenBao and
resolves some references successfully. If the syntax or the AppRole were wrong, all of
them would fail, not six of them.

So the six paths above hold no readable value. With their policies unresolvable, the
agent reports `unknown policy ID` and the scanner exits 1 — which is why `pfsense_sync`,
`proxmox_discovery` and `snmp_discovery` have all been silently inert.

### Correction, 2026-12-24: the agent's OpenBao token expires, and it does not log in again

The diagnosis above does not fit the logs of the container deployed on 2026-10-14 (read on the NetBox host,
2026-12-24). That container started at 13:09 UTC and read every secret: the Proxmox and pfSense collectors
produced entities until 14:00 UTC on 2026-10-15. Its last "Token renewed" line is 12:13 UTC that day, about 23 hours
after the start. From 14:00 UTC every read answered `403 permission denied`, `secret/services/netbox` included, a path
`orb-agent.hcl` grants. The agent logs in once, renews that token, and does not log in again when the token reaches its
maximum lifetime. The network scan went on until the container stopped on 2026-12-07.

The outage above may have the same cause: Deploy Orb Agent ran on 2026-04-22 (Semaphore task 167) and the last
discovery-tagged write is 2026-04-23. That is an inference. `network_discovery` writes the same tag, so the April date
does not show which collector wrote. The October container does show all three working for about a day after a deploy:
Proxmox and pfSense as above, and SNMP, which runs every six hours, ingested entities four times, from 18:00 UTC on
2026-10-14 to 12:00 UTC on 2026-10-15.

Not verified: the live AppRole's `token_max_ttl` (24 hours is inferred from the times above).

The fix is an upgrade, not a permission change. The image in use is 2.7.0 (2026-02-24), and the deploy never pulls a
newer one, because it runs the `latest` tag that is already on the host. A pinned version and digest ends that: the
engine pulls an image the host does not hold. Upstream made the agent log in again when its
token ends in netboxlabs/orb-agent#793 (2026-11-09), first released in 2.18.0 (2026-12-03). Operator's decision,
2026-12-24: pin 2.18.0, test it (the throwaway test below, because local-dev has no NetBox stack), then grow the NetBox
root filesystem (`Grow NetBox Root (Dev)`: it was 95% full, too little room for a new image), then deploy the agent.
Until the deploy, do not run `Provision AppRole - Orb Agent` as it stands:
`tasks/manage-approle.yml` would give the token a 2-hour maximum and 25 uses, which is shorter still.

Throwaway test, 2026-12-24 (a local OpenBao 2.5.4 with a fake AppRole whose token lives 20 seconds and at most 60
seconds, not the live role): image 2.7.0 got `403 permission denied` within two minutes and never logged in again.
Image 2.18.0 logged in again four times in four minutes, with no 403 and no error. Both installed the pfSense and
Proxmox workers and accepted their policies. Not shown: a logged read after the maximum lifetime, records reaching
Diode, and whether the live AppRole's secret_id is still valid.

## Scope of impact

- **IPAM is stale as an authority.** Anything that trusts NetBox to know what addresses
  are in use has been trusting four-month-old data. Address selection for new hosts has
  effectively been falling back to reading the inventory and pinging, which records
  what is *declared*, not what is *allocated*.
- **The 15-minute expectation does not hold today.** The cadence is real (workers are
  declared to run every 15 minutes) but no cycle has completed since April.
- **Separate but adjacent blocker:** `secret/services/netbox` has no
  `automation_api_token` (verified: OpenBao auth succeeds, that key is absent). That is
  the key `create-netbox-device.yml` reads, so **Build #1 cannot run either**, and
  `provision-netbox-automation-token.yml` currently fails when asked to mint it. Its
  NetBox-v4 model paths are NOT the cause — `users.models.Token`,
  `users.models.ObjectPermission` and `core.models.ObjectType` all import cleanly on
  NetBox 4.5.3-Docker-4.0.0, and 13 tokens already exist. Cause still unidentified: the
  minting task carries `no_log: true`, so its failure is censored. Give that task a
  verdict-only classification (as `netbox-allocate-ip.yml` and
  `deploy-github-runner.yml` now have) before guessing further.

## Fix plan, in order

> **Superseded 2026-12-24.** The secrets were readable on 2026-10-14 and 2026-10-15, so steps 1 to 4 do not address
> the cause. Follow "Correction, 2026-12-24" above instead, and do not re-apply the AppRole.

Only step 1 is fully code-managed today; steps 2 and 3 need material only an operator
holds.

1. **Proxmox refs — run the existing playbook.** `seed-discovery-credentials.yml` copies
   `secret/services/proxmox` → `secret/services/discovery/proxmox_api`. That source path
   is known-good: `provision-vm.yml` reads it successfully on every VM build. This should
   resolve three of the six failures with no new credential.
2. **pfSense refs — no source exists.** Nothing in OpenBao holds a pfSense API key or
   host, and `seed-discovery-credentials.yml` does not cover them (it handles Proxmox
   only). An operator must place `api_key` and `host` at
   `secret/services/discovery/pfsense`. Use `seed-openbao-key.yml`, which takes its value
   from the `BAO_VALUE` **environment secret** rather than an extra var — Semaphore
   persists a task's extra-var JSON and serves it back over its API, so seeding a
   credential with `-e` leaves it in the clear outside OpenBao.
3. **`snmp_community` — decide first.** Either place it at `secret/services/netbox`, or
   disable the `snmp_discovery` worker in `agent.yaml.j2` so the agent stops depending on
   a secret nobody intends to provide. A permanently-unresolvable reference is
   indistinguishable from an outage, which is precisely how this went unnoticed.
4. **Confirm the AppRole grants the paths it needs.** `orb-agent.hcl` +
   `provision-orb-agent-approle.yml` are the code-managed source. Worth re-applying once
   the paths exist, since a policy written against paths that did not exist has never
   been exercised.

## Verification (the test this issue was found by)

One good cycle is not proof: the collectors work for about a day after every start. Check after one 15-minute cycle,
and again more than 25 hours after the start. Both checks are read-only.

Read each collector on its own. The network scan (`network_discovery`) kept running after the other three failed in
October, and it tags its records `discovery:auto` as well, so a new tagged IP address says nothing about them.

1. Run `Check Discovery Pipeline` (`check-discovery.yml`) over the window since the start. It reports the agent's log
   signals per source.
2. Each of the three must show a `submission_message` of its own whose `last` time is recent: inside the last 15-minute
   cycle for `pfsense_sync` and `proxmox_discovery`, and since the latest scheduled run for `snmp_discovery`, which
   runs every six hours. Read SNMP at least 10 minutes after a scheduled run: its first proof can come up to six hours
   after the start.
   This step decides. When the token ended in October, submissions from all three stopped at once.
3. Compare the other signals with what a working agent logs, because it logs errors too. In the 13 hours before the
   token ended, while all three submitted, the same report showed:
   - `proxmox_discovery`: 4 `partial_collection` and 8 `error` in every cycle, one and two for each of the four nodes
     that are switched off on purpose.
   - `snmp_discovery`: `snmp_mapping_missing`, from the `Error finding mapping entry` warning.
   - `unattributed`: about two `authentication_rejected` and `error` an hour, from an ingestion login retried once.

   In the 23 hours after it ended, `unattributed` showed about six `authentication_rejected` an hour: the refused secret
   reads, which are logged without the collector's name. Anything else is new, so read the log line behind it.
4. In NetBox, a `discovery`-tagged record that only a collector writes (a Proxmox guest or a pfSense lease) has a
   `last_updated` inside the last cycle. Without a token, the NetBox Django shell on the NetBox host answers this.
   `netbox-allocate-ip.yml` in report mode (`reserve=false`) needs `secret/services/netbox:automation_api_token`, so
   it is blocked until the adjacent blocker above is cleared.

## Do not

- **Do not mint a NetBox token by hand.** `provision-netbox-automation-token.yml` is the
  code-managed path; fix it rather than working around it.
- **Do not treat "containers up" as "pipeline working" again.** Every component here has
  been `Up 4 months` throughout a total four-month outage. The check that would have
  caught it is the age of the newest discovery-tagged write, not container health.

## Follow-up worth its own work

A staleness check: if the newest `discovery:auto`-tagged record is older than a small
multiple of the 15-minute cadence, the pipeline is down. That single assertion converts
this class of failure from "noticed four months later, by accident" into an alert, and it
is the reason this outage is documented here rather than only fixed.
