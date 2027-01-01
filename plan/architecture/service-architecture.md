# Service Architecture

**Date:** 2026-11-10
**Status:** ACTIVE
**Author:** Joseph A. Wisneski IV
**Context:** agent-cloud runs nineteen services, each with its own deploy
playbook, identity integration, secret path and status, and each documented in its own directory.
What was missing was the view across them: which layer each service belongs to, how a person or an
agent is authenticated to it, whose secrets it reads, how it gets deployed, what it calls at
runtime, and whether it is actually running. This document is that view, as of the date above. It
is a map: each section points to the document that owns the detail and does not restate it. Its
companion, [`network-architecture.md`](network-architecture.md), covers how traffic reaches these
services.

> **Site identity is a parameter.** Hostnames appear as `<label>.<zone>`; addresses, node names,
> VM ids and account names live only in the private site-config repository.

---

## How to read this document

Every service carries one status, the strongest claim the repository's own evidence supports.

| Status | Meaning |
|---|---|
| **LIVE** | Running in production, with a dated record in the repository |
| **LIVE-LOCAL** | Running in the local-dev instance only |
| **BUILT** | Deploy code is merged; no production run is recorded |
| **PLANNED** | Decided or tracked, not built |
| **RETIRING** | Retirement decided; teardown not yet recorded |
| **PLACEHOLDER** | A directory exists; nothing is deployable from it |
| **EXTERNAL** | Owned by another repository or by the substrate |
| **UNVERIFIED** | The repository holds no evidence of the live state |

In diagrams a solid line is LIVE or BUILT and a dashed line is PLANNED or not verified as running in production, following the house diagram standard [1].

---

## Problem

A newcomer asking "what does agent-cloud run, and how do the pieces depend on each other?" had to
read the four-layer summary in `ARCHITECTURE.md` [2], the workflow catalog in `AGENTS.md` [3], the
Authentik app catalog [4], each service's `AGENTS.md` or `context/` record, and the dated Deployment
Status list. Those sources also disagree in places, because statuses moved faster than the older
documents (see [Where older documents disagree](#where-older-documents-disagree)). The cost was
paid every time: a deploy planned against a service that had been retired, or a dependency missed
because it was recorded only in another service's playbook.

## Design Principles

Each principle below is a rule from the constitution [5] that shapes how services are built; this
document only shows where each one lands.

1. **The AI Invariant.** AI proposes, guardrails validate, automation executes, never the inverse;
   no agent is a standing reconciler [5][6].
2. **Everything through Semaphore.** Every privileged, state-changing action runs as a Semaphore
   template, for audit and credential injection [3][6].
3. **OpenBao is the only source of truth for credentials.** Secrets flow OpenBao to Ansible memory
   to Jinja2 templates to compose-readable env files; `deploy.sh` only manages containers and never
   touches OpenBao. OpenBao and Semaphore themselves are the one bootstrap exception [3][6].
4. **One shape per tier.** A service's tier decides its deploy shape and VM placement [7].
5. **Rootless podman by default.** Rootful podman or Docker only when a capability rootless cannot
   grant forces it, and the deploy names that capability [6][7].
6. **One authority per concern.** NetBox for addresses, Git for desired state, the runtime for live
   state, OpenBao for secrets, OPA for agent-action policy, o11y for telemetry [8].
7. **Observability by declaration.** Logs are collected without per-service work, metrics are two
   labels, `service.name` joins every signal [6].

---

## Architecture

### 1. Services by layer

The platform's four layers are AI, Guardrail, Automation and Platform; a privileged change flows
down through them and never up [2]. The diagram places every service and agent in its layer, with
the shared front door and substrate underneath.

```mermaid
flowchart TD
    subgraph AI["AI layer: proposes"]
        SKYNET["skynet<br/>orchestration API (LIVE; launches refused)"]
        AGW["agentgateway<br/>inference edge (LIVE)"]
    end
    subgraph GR["Guardrail layer: validates"]
        BAO["OpenBao<br/>secrets (LIVE)"]
        OPA["OPA<br/>agent-action policy (LIVE; production since 2026-10-29)"]
        AK["Authentik<br/>identity and SSO (LIVE)"]
        LG["launch gate<br/>agent launch path (LIVE in production since 2026-11-09)"]
    end
    subgraph AUTO["Automation layer: executes"]
        SEM["Semaphore + Ansible<br/>(LIVE)"]
        RUNNERS["GitHub Actions runners<br/>(LIVE)"]
    end
    subgraph APPS["Business and operator applications"]
        CONSOLE["Dispatch Console (production build and start recorded;<br/>deploy failed its health check)"]
        HONCHO["honcho memory API (LIVE)"]
        PLANE["Plane (production deploy run recorded, task 11139;<br/>live state UNVERIFIED)"]
        POSTIZ["Postiz (LIVE-LOCAL)"]
        ERP["ERPNext (BUILT)"]
    end
    subgraph PLAT["Platform layer: hosts"]
        CADDY["Caddy front door (LIVE)"]
        CA["step-ca internal CA (LIVE)"]
        DNS["hickory-dns (LIVE-LOCAL)"]
        NB["NetBox IPAM + discovery (LIVE)"]
        O11Y["o11y receiver (LIVE)"]
        PVE["Proxmox VMs (EXTERNAL)"]
        VLLM["vLLM on DGX Spark (EXTERNAL)"]
    end
    CONSOLE ~~~ PLANE
    HONCHO ~~~ POSTIZ
    CADDY ~~~ NB
    CA ~~~ O11Y
    DNS ~~~ PVE
    SKYNET -.->|"launch request (wired)"| LG
    LG -->|"asks OPA for a decision"| OPA
    LG -->|"Semaphore task on allow"| SEM
    AI --> GR --> AUTO --> PLAT
    APPS --> PLAT
```

### 2. Service catalog

This table is the one-line record per service. "Edge" is how a caller is authenticated before or at
the service; the network path itself is in the companion document. The runtime column says
"podman" where the repository does not state rootless or rootful.

| Service | Purpose | Tier | Runtime | Edge authentication | Status | Owning record |
|---|---|---|---|---|---|---|
| OpenBao | Credential store, AppRoles | Infrastructure | Rootful podman, legacy directory | Authentik forward_auth (members) and OIDC (admins); token auth | LIVE [9] | `platform/services/openbao/` |
| Semaphore | Orchestrator for every privileged action | Infrastructure | Rootful podman, legacy directory | Native OIDC; API token | LIVE [9] | `platform/semaphore/README.md` |
| Authentik | Central IdP and SSO | Infrastructure | Podman, 4 containers | Is the IdP | LIVE [10] | `authentik/deployment/context/architecture.md` |
| Caddy | Sole HTTPS ingress | Infrastructure | Rootless podman, legacy directory | Per route (see network doc) | LIVE [11] | `05-platform-infra.md` |
| step-ca | Internal CA, two issuing profiles | Infrastructure | Rootless podman, own VM | None: API on host loopback | LIVE 2026-09-29 [12] | `step-ca/context/architecture.md` |
| hickory-dns | Internal zone, forwarder | Infrastructure | Podman | None (DNS) | LIVE-LOCAL; production VM provisioned [13] | `dns/context/architecture.md` |
| NetBox | IPAM authority + Diode discovery | Infrastructure | Docker, 12 services; separate privileged, host-networked `netbox-orb-agent` | Authentik forward_auth | LIVE; discovery freshness UNVERIFIED [3][14] | `netbox/deployment/AGENTS.md` |
| o11y | Prometheus, Loki, Alloy, Tempo, Pyroscope, Grafana, node exporter | Infrastructure | Rootless podman, own VM | Grafana native OIDC | LIVE [15] | `o11y/deployment/AGENTS.md` |
| Mailpit | Local-dev mail catcher for the services' outbound mail | Infrastructure | Podman, local-dev only | None: published on loopback by default (`mailpit_bind`, passed as `MAILPIT_BIND`); the Caddy route to the web UI has no login gate | LIVE-LOCAL [46] | `mailpit/deployment/README.md` |
| agentgateway | Inference edge gateway with per-identity keys and budgets | AI | Podman, gateway + its own Postgres | API key per identity; UI by gateway OIDC (admins) | LIVE since 2026-10-14 [16] | `agentgateway/context/architecture.md` |
| OPA | Agent-action authorization (Rego) | Guardrail | Podman | None in Phase 1 (decisions, not secrets) | LIVE; production since 2026-10-29 [17] | `opa/deployment/context/architecture.md` |
| GitHub runners | Self-hosted CI for private repos | Automation | Host service; jobs run on the host unless a job declares a rootless podman container | None (outbound only) | LIVE, two hosts [18] | `github-runner/AGENTS.md` |
| skynet | Orchestration API: runs the onboarding workflow, asks OPA, calls the model through agentgateway. Its launches through Semaphore are refused since svc-skynet became `guest` on 2026-10-31; its launch path is now the launch gate | AI | Podman, API + its own Postgres | agentgateway key + skynet bearer | LIVE API since 2026-10-30; no production route; Semaphore launches refused since 2026-10-31; launch gate wired; skynet launch through it proven in local-dev, not yet in production [19][39][42] | `skynet/deployment/AGENTS.md` |
| Dispatch Console | Operator administration UI (Rust) | Operator app | Podman, image built on the host | Native OIDC | BUILT; a production build and start are recorded, and that deploy failed its health check; no later passing production verify is cited in the repo [20][41] | `console/deployment/AGENTS.md` |
| Launch gate | Only identity that asks Semaphore to launch an agent's task: authenticates the caller, checks the agent and template allowlist, asks OPA, then launches | Guardrail | Podman (deploy playbooks and templates) | Caller bearer token; agent and template checks | LIVE in production since 2026-11-09; skynet-initiated launch proven in local-dev, not yet in production [39] | `launch-gate/deployment/AGENTS.md` |
| plane-mcp | Plane's MCP server for harnesses | Auxiliary | Podman, own compose project beside Plane | API-key endpoint for service identities; OAuth endpoint for people | BUILT; production edge not in place [40] | `plane-mcp/deployment/AGENTS.md` |
| honcho | Memory API for team memory | Auxiliary | Rootless podman, 4 containers | JWT on `/v3`; Authentik forward_auth on `/docs` | LIVE [21] | `honcho/deployment/AGENTS.md` |
| Plane | Work tracker | Auxiliary | Podman (production placement unverified) | Authentik OIDC (blueprint and catalog entry in repo) | Production deploy run recorded (task 11139); live state UNVERIFIED [22][43] | `plan/development/16-plane-work-management.md` |
| Postiz | Social publishing | Auxiliary | Rootless podman, 5 containers + search node | Native OIDC; public API path keyed by the app | LIVE-LOCAL; production host hardened, app pending [23] | `postiz/deployment/AGENTS.md` |
| ERPNext | ERP, the financial system of record | Business | Podman, 9 containers | Native OIDC | BUILT; local deploy pending image pull [24] | `erpnext/deployment/context/architecture.md` |
| weft | uhstray's agent harness, sold as a subscription: one front door (identity across companies; redirects, never proxies) and one VM per company workspace, plus a staging pair; each rack host pinned in site-config to a version and its `release.json` digest, and moved only when a person launches a deploy | AI | Rootless podman; the workspace's orchestrator starts agent containers through the deploy user's podman socket | weft's own password sign-in, `auth_mode` per hostname to be declared [45] | BUILT; nothing has run on a host [45] | `plan/development/25-weft-service.md` |
| vLLM | Model serving on the GPU pair | External | Owned by dgx-spark | Upstream key held by agentgateway | EXTERNAL [16] | dgx-spark repository |

Directories that exist with nothing deployable: `a2a-registry`, `inference`, and
`agents/workflows` [25].

### 3. Identity: how people and agents are authenticated

Authentik is the single identity provider. Its app catalog declares, per application, whether the
app logs users in itself (native OIDC) or is gated by Authentik's outpost at Caddy (`forward_auth`),
and whether members or only administrators may use it [4]. The diagram groups every catalogued app
by those two choices.

```mermaid
flowchart LR
    AK["Authentik<br/>identity provider"]
    ADMINS["platform-admins"] --> MEMBER
    DEVS["developers"] --> MEMBER
    ADMINS --> ADMIN
    subgraph MEMBER["Member tier"]
        subgraph OIDC_M["Native OIDC (app reads the token)"]
            M1["Grafana"]
            M2["Semaphore"]
            M3["ERPNext"]
            M4["Postiz"]
            M5["Dispatch Console"]
        end
        subgraph FA_M["forward_auth (Caddy outpost gate)"]
            F2["NetBox"]
            F3["OpenBao UI"]
            F5["honcho /docs"]
        end
    end
    subgraph ADMIN["Admin tier"]
        A1["OpenBao (OIDC)"]
        A2["agentgateway operator UI (OIDC)"]
    end
    AK -->|"native OIDC"| M2
    AK -->|"native OIDC"| A1
```

Native OIDC is preferred because the application then knows who the user is. `forward_auth` is
for applications that cannot do OIDC; Caddy strips any identity headers the client sent before
asking the outpost [4][26]. The gateway's operator UI moved from an external forward-auth gate to
native OIDC because the gateway could not see an identity it did not authenticate itself [27].

Machines authenticate differently, and each kind has one mechanism:

| Caller | Mechanism | Source |
|---|---|---|
| Inference clients and MCP harnesses | Per-identity agentgateway key, stored only as a sha256 hash; one personal identity per declared administrator | [16][28] |
| Semaphore runs | OpenBao AppRole, injected through the Semaphore environment | [3] |
| Dispatch Console reading Semaphore | Its own read-only Semaphore account (`guest` role, cannot launch), never the controller token | [20] |
| honcho members | Per-member JWT minted inside honcho, stored in OpenBao | [21] |
| skynet | agentgateway key, then skynet's own bearer token presented by the gateway | [19] |
| CI runners | GitHub App credentials minted on the controller; the runner hosts cannot reach OpenBao | [18] |

Who counts as an administrator is one declared list, `platform_admins` in site-config, which renders
both the Authentik admin accounts and the gateway's personal identities; an account is removed by
listing it in `platform_retired_accounts` and redeploying Authentik [28]. Role-based provisioning
below the admin tier (Org, Department, Team, Role and Access Level) is a TARGET, not built [2].

### 4. Secrets: who owns what, and who reads whose

Every service with OpenBao-managed credentials owns one path, `secret/services/<service>`, and
writes nothing elsewhere; external systems such as vLLM own no path (the gateway holds the vLLM
key under its own), and services with no secrets, such as OPA, have none. When
a service needs another's secret, it reads it read-only through `_shared_reads` in its deploy, and
never stores a copy under its own path [3]. The diagram draws every shared read declared in the
deploy playbooks; the arrow points from the owner to the reader [3][37].

```mermaid
flowchart LR
    AK["authentik<br/>(owns every OIDC client secret)"]
    AGWS["agentgateway<br/>(owns client keys, upstream key)"]
    SKY["skynet<br/>(owns api_token)"]
    SEMS["semaphore<br/>(owns api_token)"]
    SMTP["smtp<br/>(placed by the operator)"]

    AK -->|"grafana client secret"| O11Y["o11y"]
    AK -->|"client secret"| CON["console"]
    AK -->|"client secret"| ERP["erpnext"]
    AK -->|"client secret"| PZR["postiz"]
    AK -->|"client secret"| AGWR["agentgateway"]
    AGWS -->|"probe identity key"| O11Y
    AGWS -->|"six role keys"| SKYR["skynet"]
    SKY -->|"api_token, while the route is enabled"| AGWR
    SEMS -. "local-dev stopgap only" .-> SKYR
    SMTP -->|"authentik_smtp_token"| AKR["authentik"]
    SMTP -->|"plane_smtp_token"| PLN["plane"]
    SMTP -->|"grafana_smtp_token"| O11Y
    AK -->|"client secret"| PLN
```

`secret/services/smtp` is the one path no service owns: the operator places the outbound mail token
there, never generated (field layout in `AGENTS.md`, "OpenBao Secrets Layout").

Honcho's Gemini key lives at `secret/services/honcho:gemini_api_key`. It is placed with Seed OpenBao
Key, and no other service reads it [44].

The secret flow on every deploy is the same four steps: OpenBao to Ansible memory (credential tasks
only carry `no_log`), Jinja2 templates, compose-readable env files that are gitignored and
overwritten on every deploy, and `deploy.sh` that only reads them [3]. The skynet read of the
Semaphore token is a recorded stopgap refused outside local mode [3][19].

Two security properties are recorded as targets rather than facts: secrets rendered to persistent
env files inside a full repository clone today, where the target is tmpfs-mounted engine secrets and
rendered runtime artifacts only [6]; and one policy, `semaphore-read`, still
grants wildcard access over `secret/data/services/*`, against the "enumerated paths only" rule
[2][29].

### 5. Deploy lifecycle

Composable services are deployed the same way, by a Semaphore template that runs their
`deploy-<name>.yml`. Legacy wrappers (OpenBao, Semaphore), host services (the CI
runners) and external systems follow the paths their own records describe, and planned services
have none yet. The sequence shows one composable deploy as a generic service example [30].

```mermaid
sequenceDiagram
    participant OP as Operator or schedule
    participant S as Semaphore
    participant P as deploy playbook
    participant B as OpenBao
    participant H as Service VM
    OP->>S: launch the Deploy template for the service
    S->>P: run playbook with the controller AppRole
    P->>P: refuse forged internal extra vars
    P->>P: preflight: the target group resolves and answers
    P->>H: Phase 1: place the monorepo on the host
    P->>B: fetch or generate secrets, read shared secrets (no_log)
    P->>H: render env files from templates
    P->>H: Phase 2: deploy.sh (pull, up, wait healthy, recreate only on change)
    P->>H: Phase 3: verify health, sign-in, API
    P->>S: record the step result
```

The phases and their guards are shared tasks, not per-service code: `place-monorepo`,
`manage-secrets`, `refuse-internal-extra-vars`, `preflight-target-group`, `clean-service` with its
`confirm_reset` guard on every Clean Deploy, and `emit-step-result` [3]. A `(Dev)` template runs the
same playbook from the `dev` branch, so a change can be proven in production before promotion [3].

### 6. Runtime dependencies

At runtime, services call each other through a small number of edges. The diagram shows those calls
(not deploy-time secret reads, which are in section 4). Everything also depends on Caddy for its
public route and on Authentik for user login; those edges are left out to keep the picture
readable.

```mermaid
flowchart LR
    SKY["skynet"] -->|"policy decision"| OPA["OPA"]
    SKY -->|"model calls"| AGW["agentgateway"]
    SKY -.->|"direct launches, refused since 2026-10-31"| SEM["Semaphore"]
    SKY -.->|"launch request (wired)"| LG["launch gate"]
    LG -->|"policy decision"| OPA
    LG -->|"Semaphore task on allow"| SEM
    AGW -->|"completions"| VLLM["vLLM"]
    AGW -->|"hosted models, when declared"| OR["OpenRouter"]
    AGW -->|"budgets"| AGWDB["gateway Postgres"]
    CON["Dispatch Console"] -->|"read-only tasks"| SEM
    HON["honcho"] -->|"text generation (deriver, summaries);<br/>embeddings off"| GEM["Gemini API"]
    NB["NetBox orb-agent"] -->|"discovery"| PVE["Proxmox + pfSense"]
    SEM -.->|"device proposals (dev only; production execution unverified)"| NB
    O11Y["o11y"] -->|"synthetic completion probe"| AGW
    SEM -.->|"Collect Service Conformance (Dev): schedule declared in code; live in production not verified"| COL["conformance collector (not established in production)"]
    COL -.-> NB
    COL -.-> LOKI["o11y Loki"]
```

Notable edges, each recorded where it lives:

- **skynet to Semaphore.** skynet never runs Ansible itself. It launched templates until 2026-10-31, when
  svc-skynet became `guest`, so its Semaphore launches are refused [19]. skynet's own client asks OPA before
  each launch it makes, and Semaphore does not ask OPA. skynet's launch path is the launch gate, which asks
  OPA itself and creates the Semaphore task only on an allow. The gate has been live in production since
  2026-11-09, and skynet's wiring to it is deployed. A skynet-initiated launch through the gate is
  proven in local-dev (OpenSpec change `skynet-launch-containment`, task 4.4, local task 14202) but not
  yet in production [39].
- **agentgateway to OpenRouter.** A model declared with `provider: openrouter` is served through the
  gateway with a key only the gateway holds; it is optional and absent unless declared [16].
- **Semaphore to NetBox.** A device creation proposed by skynet and allowed by OPA is executed by
  the `Create NetBox Device` playbook with a scoped NetBox token [3]. The OPA check is the one skynet's
  own client makes; Semaphore does not make it. skynet cannot currently launch this playbook, because
  svc-skynet is `guest` (since 2026-10-31).

### 7. The AI path: propose, validate, execute

The AI Invariant is easiest to see as a sequence. The diagram shows skynet taking a declared service
through one workflow step, with each layer doing only its own job [6][19][31].

```mermaid
sequenceDiagram
    participant H as Human (declares, approves)
    participant SK as skynet (AI layer)
    participant GW as agentgateway
    participant OPA as OPA (guardrail)
    participant LG as launch gate (guardrail)
    participant SEM as Semaphore (automation)
    participant T as Target VM
    H->>SK: start a run for a declared service
    SK->>GW: reason over the step's snapshot (model call)
    GW-->>SK: proposal
    SK->>OPA: may this role take this action?
    alt denied, or destructive without human_approved
        OPA-->>SK: deny
        SK-->>H: proposal recorded, nothing executed
    else allowed
        OPA-->>SK: allow
        SK->>LG: launch request (caller token, exact values)
        LG->>OPA: may this launch run, with these values?
        OPA-->>LG: allow (a deny refuses the request, and no task is created)
        LG->>SEM: launch the step's template
        SEM->>T: idempotent playbook run
        SEM-->>SK: step result
    end
```

The five agent roles that may act are infrastructure, security, observability, service and network, each an
OPA identity; destructive actions also need `human_approved` [31]. In production this path is not
connected yet: skynet has no production route [19][32].
skynet's client asks OPA first; the gate asks again before it creates the task. Semaphore does not ask OPA. Direct
launches by svc-skynet are refused while it is `guest` (since 2026-10-31) [42]: a guest has no run permission,
and the launch probe expects HTTP 403 (`platform/playbooks/provision-skynet-semaphore-access.yml`). Launches
through the launch gate use a different identity, svc-launch-gate, which holds `task_runner` [39], so that refusal
does not apply to them. The gate's allow path was probed by `Probe launch-gate (Dev)` task 14117 [39]. The
server-side gate that asks OPA
before each agent launch has been live in production since 2026-11-09. A skynet-initiated launch through it is
proven in local-dev (OpenSpec change `skynet-launch-containment`, task 4.4, local task 14202) but not yet in
production [39].

### 8. The service deployment workflow

New and existing services move through one 23-step workflow, declared in a registry and executed
step by step through Semaphore; light-blue reasoning steps are where the agent roles above propose
[31][33]. The flowchart shows the 23 steps in registry order, in two rows (steps 1-12, then 13-23),
with consecutive steps grouped under the purpose they share; each box lists its registry step
ids.

```mermaid
flowchart TB
    subgraph R1["Steps 1-12"]
        direction LR
        S1["1-5 Machine<br/>vm-template, lookup-inventory,<br/>validate-address, provision-vm,<br/>cloud-init"]
        S2["6-8 Access<br/>ssh-keys, ssh-key-backup,<br/>access-harden"]
        S3["9-10 Assess and size<br/>service-assess, vm-rightsize"]
        S4["11 Secrets<br/>secrets-approle"]
        S5["12 Host telemetry<br/>instrument-host"]
        S1 --> S2 --> S3 --> S4 --> S5
    end
    subgraph R2["Steps 13-23"]
        direction LR
        S6["13-14 Service<br/>service-deploy, service-validate"]
        S7["15-16 Edge<br/>edge-route, edge-dns"]
        S8["17-18 Firewall<br/>fw-assess, fw-harden"]
        S9["19-20 Service telemetry and boot<br/>instrument-service,<br/>systemd-enablement"]
        S10["21-23 Close-out<br/>access-assess, oidc-config,<br/>credential-backup"]
        S6 --> S7 --> S8 --> S9 --> S10
    end
    R1 --> R2
```

The collector, `Collect Service Conformance`, is the workflow's only status writer: it reads each
template's recent Semaphore history and writes the newest result per service and step to NetBox
custom fields and to Loki for the `service-conformance` dashboard [3][33]. The live template is the
`(Dev)` entry in `platform/semaphore/templates.yml`, which declares `repository: agent-cloud dev` and
a `schedule:` cron of `*/15 * * * *`, and no main-bound base copy is published — so the schedule is
declared in code, and whether it runs live in production is not verified from this repository; its
diagram edges are dashed. The registry file is the authority for the order; the grouping is a reading
aid [33].

### 9. Runtime choice and boot persistence

A service runs rootless podman unless it needs something rootless cannot give. The onboarding
standard decides on privileged mode, raw sockets and compose health chains [7]; the flowchart
combines that rule with where today's services actually landed, including the two control-plane
services that still run rootful from their original directories [3][9].

```mermaid
flowchart TD
    Q1{"Needs privileged mode, raw sockets,<br/>or the host container socket?"}
    Q2{"Is it the secret store or orchestrator,<br/>running from a legacy directory?"}
    DOCKER["Docker<br/>NetBox services"]
    ROOTFUL["Rootful podman<br/>OpenBao, Semaphore"]
    ROOTLESS["Rootless podman (default)<br/>Caddy, step-ca, o11y, honcho,<br/>Postiz, ..."]
    Q1 -->|"yes"| DOCKER
    Q1 -->|"no"| Q2
    Q2 -->|"yes"| ROOTFUL
    Q2 -->|"no"| ROOTLESS
```

NetBox itself uses Docker. The separate `netbox-orb-agent` discovery container is privileged and uses host networking [3][14].

Containers must survive a reboot without a person. Every compose service declares `restart: always`
(or `"no"` for a labelled one-shot); rootless services need linger plus podman's user boot unit,
rootful ones the system restart unit, and a legacy rootful container off `always` gets its own
`agent-cloud-boot-<service>` unit [3]. On 2026-09-26 six production services passed the persistence check and five passed the
health check (Caddy declares no health path). No boot path has yet been exercised by a real
reboot [34].

### 10. Service lifecycle

Services enter and leave the platform through a fixed path. The state diagram shows it; the note on Production records the one service whose live state is not
yet verified [22].

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> LocalDev: deploy through local Semaphore
    LocalDev --> Production: Dev-bound template, then promotion to main
    Production --> Retiring: retirement decided
    Retiring --> Removed: teardown change executed
    Removed --> [*]
    note right of Production
        Plane deploy recorded; live state UNVERIFIED
    end note
```

---

## Decision Criteria

The service architecture follows from a handful of choices. Each row keeps the rejected options
visible so they are not reopened without new evidence.

| Decision | Options considered | Criteria | Chosen, and why | Source |
|---|---|---|---|---|
| Who may change state | Agents act directly; agents propose and automation executes | Safety of an LLM with destructive reach; audit | **Propose only.** The fourth, guardrail layer exists so no agent can author its own target and apply it. | [6] |
| Where credentials live and who handles them | Per-service secret generation in `deploy.sh`; OpenBao with Ansible as the only handler | One source of truth; secrets kept out of logs and repo | **OpenBao, handled only by credential tasks in Ansible**; `deploy.sh` is lifecycle-only, with OpenBao and Semaphore as the bootstrap exception. | [3][6] |
| How applications authenticate users | Gate everything at Caddy; native OIDC where the app supports it | The app must know who the user is; fewer moving parts per request | **Native OIDC first, `forward_auth` for apps without OIDC.** The gateway's UI is the worked example of moving from a gate to native OIDC. | [4][27] |
| How shared secrets reach a second service | Copy into the reader's path; read from the owner's path | Rotation in one place | **Read-only shared reads**, never stored back. | [3] |
| Inference gateway versus orchestrator | agentgateway replaces skynet; skynet fronts vLLM directly; both, with distinct jobs | Per-client keys and limits for SDK clients; placement and policy across the estate | **Both.** agentgateway owns transport, keys and budgets; skynet owns placement, policy and orchestration, and reaches models through the gateway. | [35] |
| Container runtime | Docker everywhere; rootless podman everywhere; rootless by default with named exceptions | Least privilege; the capabilities a few services require | **Rootless podman by default**; Docker only where privileged mode or the host socket is required. | [6][7] |
| How the console reads the platform | Its own database; the controller token; read models from each authority with a read-only identity | Never a second source of truth; least privilege | **Read models from the authorities**, through a `guest` Semaphore identity that cannot launch. | [20][36] |
| Work tracking | Keep a separate tracker with a GitHub sync; Plane with native GitHub sync and OIDC | Native integration over a maintained sync | **Plane**, decided 2026-10-23. | [22] |

## Source Context

This document synthesises existing records; it adds no new decision.

- **Layers and principles.** `ARCHITECTURE.md` gives the four-layer model and the one-line rules [2];
  `PRINCIPLES.md` §3 to §5 state the secret, AI and automation rules in full [6].
- **Workflow catalog and deployment status.** `AGENTS.md` lists every Semaphore workflow, the shared
  task library, the OpenBao layout and the dated Deployment Status entries this document's status
  column relies on [3].
- **Identity.** The Authentik app catalog is the authority for which app uses which integration and
  tier [4]; the single admin list is recorded in `05-platform-infra.md` [28].
- **Secrets.** Each `_shared_reads` edge is read from the service's own deploy playbook [30][37].
- **Per-service facts.** Each service's `AGENTS.md`, `README.md` or `context/architecture.md`, cited
  per row in the catalog.
- **In-flight work.** Plan 15 for the deployment workflow [31], plan 16 for Plane [22], plan 17 for
  the console [36], plan 06 for skynet [32], and the active OpenSpec changes under
  `plan/development/openspec/changes/`.

---

## Implementation Phases

This is a current-state map, so its phases are the service work in flight that would change a row
above. Each has an owner and the acceptance criterion that moves its status.

### Phase A: Plane in production

**Owner:** plan 16 and OpenSpec `deploy-plane-work-management` [22].
**Acceptance:** Plane LIVE with Authentik OIDC and native GitHub sync.

### Phase B: the console in production

**Owner:** plan 17 and OpenSpec `add-dispatch-console` [20][36].
**Acceptance:** a production deploy proves `/healthz` and an unauthenticated 401 on its API; its
read-only Semaphore identity is proven unable to launch.

### Phase C: skynet and the agent roles in production

**Owner:** plan 06 gates and plan 15 phases 4 to 7 [31][32].
**Acceptance:** a production network path from agentgateway to skynet exists by decision; the
Semaphore-token stopgap is replaced by a role-scoped token; one greenfield service is onboarded
end to end by the workflow.

### Phase D: Postiz and ERPNext go live

**Owners:** plan 14, plan 08 [23][24].
**Acceptance:** each service LIVE with its verify play passing in production.

### Phase E: close the boundary violations

**Owners:** `ARCHITECTURE.md` as-built notes [2].
**Acceptance:** no `deploy.sh` outside the bootstrap pair sources the OpenBao client; wildcard read
policies narrowed to enumerated paths.

### Later: runtime artifacts and the Kubernetes tier

Rendered runtime artifacts with tmpfs secrets are the constitution's top build priority and a
TARGET [6]; the Kubernetes tier, Harbor and Kyverno are PLANNED in plan 03 [8].

## Target Outcome

The collector's live-status guarantee is a target, not a current production claim. Its `(Dev)` template declares a 15-minute schedule in code; whether that schedule runs in production is not verified from this repository [3].

When the phases land, every repository-managed service in the catalog is either LIVE or removed
(EXTERNAL systems such as vLLM stay EXTERNAL), and the AI layer is
connected end to end through the guardrails. The diagram shows that end state; dashed lines are the
connections not yet built.

```mermaid
flowchart LR
    H["Operators"] -->|"OIDC"| CON["Dispatch Console"]
    CON -->|"read models"| AUTH["Authorities:<br/>Semaphore, NetBox, o11y, OpenBao names"]
    CON -.->|"proposals"| SKY["skynet"]
    SKY -.->|"decide"| OPA["OPA"]
    SKY -.->|"model"| AGW["agentgateway"]
    SKY -.->|"execute"| SEM["Semaphore"]
    SEM --> SVC["Every service: one shape per tier,<br/>secrets in tmpfs, rootless by default"]
    PLANE["Plane"] -.->|"native sync"| GH["GitHub"]
    SEM -.->|"(Dev) template, schedule declared in code; live in production not verified"| COL["Conformance collector"]
    COL -.-> NB["NetBox + Loki"]
```

## Validation Criteria

These checks let a reader confirm the catalog without trusting the prose.

| Check | Pass condition |
|---|---|
| Status of a LIVE service | Its `Verify Service Persistence` template passes, and so does `Verify Service Health` for every service that declares a health path (Caddy declares none: its check is that a known route is served) |
| Conformance | `Collect Service Conformance` reports a result for every tracked service, none `history_incomplete` |
| Identity | Every native-OIDC app enabled in production passes Deploy Authentik's post-apply redirect check (`verify_redirect`); every forward_auth app enabled in production redirects an unauthenticated request to the Authentik login |
| Secrets | `Check Secrets` lists every path in this document's secrets diagram; no service path holds a copy of another's secret |
| Drift | Any status here older than its newest cited record is updated, with the date |

## Security Considerations

- **Least privilege per identity.** Each machine caller has its own identity and scope (section 3);
  the controller token is never handed to a service.
- **Secrets never printed.** Credential handling is isolated in `no_log` tasks, and the repository
  callback strips request headers and error detail from those tasks [3].
- **Known gaps are tracked where they were found.** The wildcard read policies and secrets in a full
  repository clone are recorded in `ARCHITECTURE.md` and
  `PRINCIPLES.md` as targets [2][6]; this document points to them rather than duplicating them.
- **Semi-trusted code.** CI runners serve only the private repositories in their declared list;
  per-job containerisation is not an enforced control, so nothing sensitive may sit on a runner
  host [18].
- **Agent launches are gated.** skynet's Semaphore launches are refused while svc-skynet is `guest`. The launch gate, live in production since 2026-11-09, is the path that carries agent launches: it checks the caller token, the agent and template allowlist, and OPA before it creates a Semaphore task [39]. The Semaphore refusal limits a buggy launcher, not a compromised one [42].
- **Destructive operations are double-gated.** Every Clean Deploy requires `confirm_reset` naming
  the target host, and destructive agent proposals need `human_approved` in OPA [3][31]. OPA decides
  that only when a caller asks it: skynet's client does, Semaphore does not (see section 7).

## Where older documents disagree

These older statements predate the facts above and are not corrected in place; the table gives
the newer fact and its date.

| Older statement | Newer fact | Date and source |
|---|---|---|
| Plane listed as PLANNED with a planned VM | A production deploy run is recorded (task 11139); live state remains UNVERIFIED | [22][43] |
| Dispatch Console plan "PROPOSED" (plan 17) | Code and deploy templates merged; production build and start recorded, and the first deploy failed its health check | 2026-10-26 [20] |

## Cross-references

| Document | Relationship |
|---|---|
| [`network-architecture.md`](network-architecture.md) | How traffic reaches these services |
| [`ARCHITECTURE.md`](../../ARCHITECTURE.md) | The four-layer map and one-line rules |
| [`PRINCIPLES.md`](../../PRINCIPLES.md) | The constitution these services obey |
| [`01-automation-model.md`](01-automation-model.md) | The composable deploy pattern |
| [`02-service-onboarding.md`](02-service-onboarding.md) | Tiers, onboarding checklist, runtime decision |
| [`04-credentials-access.md`](04-credentials-access.md) | Secrets, AppRoles and access rules |
| [`06-observability-instrumentation.md`](06-observability-instrumentation.md) | The signal contract every service follows |
| [`plan/development/15-service-deployment-workflow-agents.md`](../development/15-service-deployment-workflow-agents.md) | The deployment workflow and agent roles |
| [`AGENTS.md`](../../AGENTS.md) | Workflow catalog, OpenBao layout, deployment status |

## References

Repository paths are relative to the repository root. Line ranges are as of the date of this
document; for long, frequently edited documents the section name is given as well.

1. `plan/architecture/00-foundation-standards.md:97-104` (Diagram Guidelines)
2. `ARCHITECTURE.md:30-151` (4-Layer Model, Component Map, Load-Bearing Decisions, As-Built vs Target)
3. `AGENTS.md`: "Secrets Management", "Composable Task Library", "Independent Workflows", "Container Runtime", "Deployment Status"
4. `platform/services/authentik/deployment/app-catalog.yml:1-117`
5. `PRINCIPLES.md:1-15`
6. `PRINCIPLES.md:121-319` (§3 Identity, Secrets & the Guardrail Triad; §4 The AI Invariant; §5 Automation & Promotion) and `:320-367` (§6, runtime artifacts [TARGET])
7. `plan/architecture/02-service-onboarding.md:32-63` (Service Classification) and `:252-269` (Container Runtime Decision)
8. `plan/development/03-guardrails-governance.md:1217-1234` (Per-concern authority table)
9. `AGENTS.md`, Deployment Status, "Service boot persistence and health (prod, 2026-09-26)"; `platform/services/openbao/deployment/README.md:40-55`
10. `AGENTS.md`, Deployment Status, "Authentik deployed (prod)"; `platform/services/authentik/deployment/compose.yml:1-100`
11. `platform/services/caddy/context/README.md:52-59`
12. `platform/services/step-ca/context/architecture.md:35-89`
13. `platform/services/dns/context/architecture.md:1-72`; `AGENTS.md`, Deployment Status, "Internal DNS and CA hosts (2026-09-28)"
14. `AGENTS.md`, Deployment Status, "NetBox deployment recorded; discovery recovery unverified"; `platform/services/netbox/deployment/docker-compose.yml:1-260`
15. `platform/services/o11y/deployment/AGENTS.md:1-30`
16. `platform/services/agentgateway/context/architecture.md:1-80`, `:225-247` and `:278-300`; `plan/development/openspec/changes/inference-gateway-agentgateway/tasks.md:513-535`
17. `platform/services/opa/deployment/context/architecture.md:1-45`; `plan/development/03-guardrails-governance.md:16`; `AGENTS.md`, Deployment Status, "OPA in production (since 2026-10-29)"
18. `platform/services/github-runner/AGENTS.md:1-80`
19. `platform/services/skynet/deployment/AGENTS.md:1-25` and `:152-155`
20. `platform/services/console/deployment/AGENTS.md:1-115`; `plan/development/17-dispatch-console.md:1-60`
21. `platform/services/honcho/deployment/AGENTS.md:1-19`
22. `plan/development/16-plane-work-management.md:1-110`; `plan/development/openspec/changes/deploy-plane-work-management/tasks.md` (28 of 87 checkbox tasks checked; 59 open)
23. `platform/services/postiz/deployment/README.md:1-30`; `AGENTS.md`, Deployment Status, "Postiz local bring-up recorded"
24. `platform/services/erpnext/deployment/context/architecture.md:1-20`; `AGENTS.md`, Sub-directory Documentation (erpnext row)
25. Directory listings of `platform/services/{a2a-registry,inference}` and `agents/workflows`
26. `platform/services/caddy/deployment/templates/Caddyfile.local.j2:10-20` and `:129-160`
27. `plan/development/openspec/changes/inference-gateway-agentgateway/design.md:183-191` (the forward-auth gate corrected to native OIDC)
28. `plan/architecture/05-platform-infra.md:355-396` (MCP endpoint and the one admin list)
29. `platform/services/openbao/deployment/config/policies/semaphore-read.hcl:8-10`
30. `platform/playbooks/deploy-honcho.yml:1-198`
31. `plan/development/15-service-deployment-workflow-agents.md:40-180` (Decisions, Design principles, Architecture, Workflow table)
32. `plan/development/06-inference-skynet.md:1-30` and `:236-300`
33. `platform/workflows/service-onboarding/registry.yml` (23 step ids)
34. `AGENTS.md`, Deployment Status, "Service boot persistence and health (prod, 2026-09-26)"
35. `plan/architecture/05-platform-infra.md:295-353` (Inference gateway: agentgateway alongside skynet; accepted 2026-10-12)
36. `plan/development/17-dispatch-console.md:30-60` (Decisions D1 to D21)
37. `platform/playbooks/deploy-{o11y,skynet,agentgateway,console,postiz,erpnext}.yml`, each playbook's `_shared_reads`
38. `platform/services/opa/deployment/policies/agentcloud/data.json:71-160` (infra-, security-, o11y-, service- and network-agent identities)
39. `platform/services/launch-gate/deployment/AGENTS.md:1-36` (the gate's request path and its status); `AGENTS.md`, Deployment Status, "Launch gate deployed (prod, 2026-11-09)"
40. `platform/services/plane-mcp/deployment/AGENTS.md:136` ("Production edge (not yet in place)"); `AGENTS.md`, Sub-directory Documentation (plane-mcp row)
41. `platform/services/console/deployment/AGENTS.md:305-311` (credentials; production order; the production start and its health probe)
42. `AGENTS.md`, Deployment Status, skynet entry (prod, 2026-10-30); `platform/services/skynet/deployment/AGENTS.md:10-16` (launch steps refused while svc-skynet is guest); `docs/MISTAKES.md` line 437 (the 2026-10-31 launcher narrowing; a separate Semaphore project is not a security control)
43. `platform/services/plane/deployment/AGENTS.md:19-22` (production fetch step recorded under Semaphore task 11139)
44. `platform/playbooks/deploy-honcho.yml` (`gemini_api_key` at `secret/services/honcho:gemini_api_key`, with no shared read)
45. `plan/development/25-weft-service.md` (status); `plan/development/openspec/changes/add-weft-service/design.md` (declared deviations, `auth_mode` per hostname); `platform/services/weft-workspace/deployment/AGENTS.md` and `platform/services/weft-door/deployment/AGENTS.md` (what runs where)
46. `platform/services/mailpit/deployment/README.md` ("What it runs", "Ports"); `docs/LOCAL-DEV.md`, "Mail catcher (Mailpit)"

## Revision History

| Date | Change |
|---|---|
| 2026-11-12 | skynet-initiated launch through the launch gate recorded as proven in local-dev (task 4.4), not yet in production, in the catalog rows and the skynet and AI-path prose; the runtime and AI-path diagrams now route skynet's launches through the gate, which asks OPA again before it creates the task |
| 2026-11-11 | Added weft's catalog row (AI tier: it runs agents; BUILT, nothing has run on a host) and its reference |
| 2026-11-10 | Removed retired platforms from the catalog, diagrams, edges, decision criteria, phases, secrets map and references |
| 2026-11-09 | Corrected the launch gate to live in production since 2026-11-09 across the diagrams, the catalog, the skynet and AI-path prose, the security notes and the references; OPA's status moved from local-dev to production (since 2026-10-29); the agentgateway tier moved to AI; the collector's `(Dev)` schedule wording aligned with section 8; the Target Outcome note aligned with the same wording |
| 2026-11-05 | Corrected the conformance collector's wording: its `(Dev)` template declares a 15-minute schedule in `platform/semaphore/templates.yml` (no main-bound copy published), so it is no longer described as hand-launched; whether the schedule is live in production is not verified from this repository; collector edges remain dashed |
| 2026-11-05 | Corrected Plane and Console production evidence, native OIDC edges, unverified production runtime edges and NetBox discovery privilege ownership; added revision history entry |
| 2026-11-04 | Corrected from repository evidence: skynet is LIVE as an API with Semaphore launches refused; Plane's task count is 28 of 87 with a production run recorded and live state UNVERIFIED; Dispatch Console has a recorded production start but no passing verify; GitHub runner jobs run on the host unless they declare a container; OPA declares five agent roles; the skynet-to-Semaphore edge is dashed; launch-gate and plane-mcp rows and a launch-gate node added |
| 2026-10-27 | Initial version: service catalog with status, identity, secret and dependency maps, deploy and AI paths, decision criteria, in-flight phases and target outcome |
