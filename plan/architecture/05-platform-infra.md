# 05 — Platform Layer: Caddy & Container Runtime
> **Consolidates:** CADDY-REVERSE-PROXY.md, PODMAN-VS-DOCKER-COMPOSE.md (originals archived in `plan/archive/`)
>
> **Depends on:** 00, 01, 04
>
> Part of the dependency-ordered `plan/architecture/` set (00–07). Source docs
> merged verbatim below under provenance dividers to preserve all detail.


<!-- ======================= source: CADDY-REVERSE-PROXY.md ======================= -->

# Caddy Reverse Proxy Architecture

**Date:** 2026-05-06
**Status:** ACTIVE
**Contributors:** Network architecture review

**References:**
- [02-service-onboarding.md](02-service-onboarding.md) -- Service onboarding checklist
- [01-automation-model.md](01-automation-model.md) -- Composable task library and deploy patterns
- [04-credentials-access.md](04-credentials-access.md) -- Secret generation, storage, rotation
- `platform/services/caddy/deployment/` -- Templatized Caddyfile and compose stack

---

## Purpose

Caddy is the sole HTTPS ingress for the uhstray-io platform: every external request passes through it for TLS termination, routing, and security-header enforcement. This document defines its architecture, integration patterns, and automation gaps.

---

## Role in the 4-Layer Model

Caddy operates at the **Platform Layer** -- infrastructure, not automation or AI. It has no business logic; it accepts inbound HTTPS, terminates TLS, and forwards to internal service VMs over HTTP.

```text
AI Layer         skynet, agentgateway
                 (consumers of services behind Caddy)

Guardrail Layer  OpenBao, Kyverno, OPA
                 (Caddy does not enforce policy -- it routes)

Automation Layer Ansible, Semaphore
                 (Caddy deployment should be orchestrated here -- GAP)

Platform Layer   Caddy (HTTPS ingress) -> Docker/Podman services on VMs
                 Proxmox VMs, container runtimes
```

Caddy is classified as **Infrastructure tier** per the SERVICE-INTEGRATION-PLAN.md taxonomy -- it requires a dedicated VM, has a critical-tier credential (CloudFlare API key), and is a single point of failure for all external access.

---

## Traffic Flow

```mermaid
flowchart LR
    Internet["Internet<br/>(Browser / API Client)"]
    CFP["Cloudflare proxy<br/>(WAF, rate limit)"]
    CF["CloudFlare DNS<br/>(DNS-01 TLS Challenge)"]
    Caddy["Caddy VM<br/>(TLS Termination)"]
    SvcA["Service A VM<br/>(HTTP)"]
    SvcB["Service B VM<br/>(HTTP)"]
    SvcC["Service C VM<br/>(HTTP)"]

    Internet -->|"HTTPS :443"| CFP
    CFP -->|"to origin"| Caddy
    CF -.->|"DNS-01 challenge<br/>(certificate issuance)"| Caddy
    Caddy -->|"HTTP :port"| SvcA
    Caddy -->|"HTTP :port"| SvcB
    Caddy -->|"HTTP :port"| SvcC
```

Key properties:
- **All external traffic enters on port 443.** Port 80 redirects to 443 (Caddy default).
- **TLS terminates at Caddy.** Backends receive plain HTTP -- no double-encryption overhead. The exception is the agentgateway routes (inference, its operator UI, MCP): Caddy re-encrypts to the gateway with mutual TLS from the internal CA (see "Mutual-TLS Upstream Block" below).
- **Every platform hostname is proxied by Cloudflare (orange cloud).** All platform records, including the inference hostname (hand-made, adopted into code 2026-09-15), are declared `proxied = true` in `platform/infra/cloudflare/dns.tf`, so Cloudflare sits in the request path for each of them; see "Cloudflare-proxied hostnames" below for what that decides. Caddy still holds its own DNS-01 certificates for the origin. (Corrected 2026-10-27: this line previously said most hostnames were DNS-only.)
- **Internal services are not internet-exposed.** Only Caddy's ports 80/443 are forwarded through the router.

---

## Service Routing Pattern

The Caddyfile uses environment variable substitution for all domains, IPs, and ports. No hardcoded values appear in the committed template.

### Standard Caddyfile Block

```caddyfile
{$SERVICE_DOMAIN} {
    tls {
        dns cloudflare {$CLOUDFLARE_API_KEY}
        resolvers 1.1.1.1 1.0.0.1
    }

    header {
        Strict-Transport-Security max-age=15552000;
    }

    reverse_proxy {$SERVICE_IP}:{$SERVICE_PORT}
}
```

### WebSocket-Aware Block

For services needing WebSocket support (e.g., collaborative editing, real-time dashboards):

```caddyfile
{$SERVICE_DOMAIN} {
    tls {
        dns cloudflare {$CLOUDFLARE_API_KEY}
        resolvers 1.1.1.1 1.0.0.1
    }

    header {
        Strict-Transport-Security max-age=15552000;
    }

    @ws {
        header Connection *Upgrade*
        header Upgrade websocket
    }

    reverse_proxy {$SERVICE_IP}:{$SERVICE_PORT_MAIN}
    reverse_proxy @ws {$SERVICE_IP}:{$SERVICE_PORT_WS}
}
```

### Mutual-TLS Upstream Block

A route in `caddy_routes` (rendered by `platform/services/caddy/deployment/templates/Caddyfile.local.j2`)
may declare `upstream_tls: {server_name, client_leaf}`. The template then renders:

```caddyfile
reverse_proxy https://<upstream> {
    transport http {
        tls_server_name <server_name>
        tls_trust_pool file /etc/caddy/certs/step-ca-bundle.crt
        tls_client_auth /etc/caddy/certs/<client_leaf>/current/cert.pem /etc/caddy/certs/<client_leaf>/current/key.pem
    }
}
```

Caddy mounts the whole certificate tree read-only at `/etc/caddy/certs` (`./certs` in
`compose.local.yml`; `caddy_certs_dir`, default `<caddy_compose_dir>/certs`, added by
`mount-caddy-certs.yml` in production) and reads each leaf through its `current` link, so a
renewal that repoints `current` is visible without changing the mount. Asserted
by `platform/tests/test_service_caddy.bats` ("an upstream_tls route proxies over mutual TLS").
Production blocks in `caddy_managed_sites` are raw Caddyfile text, so they write these
directives directly.

### Variable Resolution

Variables resolve at container startup. Currently `start-caddy.sh` parses CLI args and exports them before `docker compose up`. [TARGET] replace this with Ansible-templated `.env` files following the composable pattern.

### Per-Site Fragment (Composable Pattern)

The two patterns above use the central `Caddyfile` with `{$VAR}` substitution, appropriate for legacy services. **All new services should use the per-site fragment pattern** instead: it keeps the main Caddyfile small, gives each service its own rollout/rollback unit, and lets each service template arbitrary Caddy directives (CSP, route handlers, asset proxies) without touching shared infrastructure.

**Mechanism:**

```text
1. Each service ships templates/caddy-site.j2 (Jinja2)
       platform/services/<svc>/deployment/templates/caddy-site.j2

2. The service's deploy playbook renders the fragment on the service VM
       platform/playbooks/deploy-<svc>.yml  (Phase 5)

3. tasks/distribute-caddy-site.yml delegates to the central Caddy host,
   copies the rendered fragment into the mounted sites/ directory, and
   reloads Caddy in-place
       platform/playbooks/tasks/distribute-caddy-site.yml
```

The central `Caddyfile` enables this with one line:

```caddyfile
import sites/*.caddy
```

Each fragment is a standalone Caddy site block. Example shape (from `platform/services/erpnext/deployment/templates/caddy-site.j2`):

```caddyfile
{{ svc_domain }} {
    encode brotli gzip
    header {
        Strict-Transport-Security "max-age=15552000;"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "strict-origin-when-cross-origin"
    }
    reverse_proxy {{ svc_upstream }} {
        header_up X-Real-IP {remote_host}
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
}
```

**Reload safety:** `caddy reload --config /etc/caddy/Caddyfile` is zero-downtime -- inflight requests complete, new requests use the new config, cert state is preserved. A malformed fragment makes Caddy refuse to reload and keep serving the previous config, so a broken deploy degrades to "no new fragment" rather than an outage.

**File ownership:** `sites/` is mounted read-only into the container (`./sites:/etc/caddy/sites:ro`). The only writer is `tasks/distribute-caddy-site.yml`, running as `ansible_user` on the Caddy host. Humans don't edit files here.

**Conflict resolution:** Fragments are namespaced by filename (`sites/<svc>.caddy`). Two services cannot share a domain -- Caddy fails to start if a domain is declared twice. Coordinate domain allocations in inventory, not in fragments.

**When to keep the legacy `{$VAR}` pattern instead:**

- Existing services already in the main Caddyfile. Migrate when their deploy is rewritten to the composable pattern.
- One-off / temporary routes (e.g., a maintenance redirect) where a fragment is overkill.

| Variable | Source | Example Placeholder |
|----------|--------|-------------------|
| `{$SERVICE_DOMAIN}` | FQDN from site-config | `svc.example.com` |
| `{$SERVICE_IP}` | Internal IP from site-config | `10.0.0.x` |
| `{$SERVICE_PORT}` | Service listening port | `8080` |
| `{$CLOUDFLARE_API_KEY}` | OpenBao secret | (API token) |

---

## TLS and DNS Integration

### TLS strategy: two needs, neither is being a public CA (decided 2026-06-13)

TLS for agent-cloud decomposes into two distinct needs. Conflating hosting with *being a CA* briefly over-scoped the work; the decided architecture is below.

| Need | Solution | Notes |
|---|---|---|
| **Public TLS** — the hosted SaaS app + customer/tenant domains (browser-trusted) | **Caddy automatic-HTTPS + Let's Encrypt** (DNS-01 below). For SaaS tenant *custom domains*, **Caddy On-Demand TLS** issues per-domain certs from LE on first request, gated by an `ask` authorization endpoint. | TLS **consumption** — you obtain public certs from LE; you do **not** run a CA. This is the canonical SaaS custom-domain pattern. |
| **Internal TLS** — services/operators on `*.agent-cloud.test` / internal zones / LAN | **step-ca internal CA** (`INTERNAL-CA-DEPLOYMENT.md`) — the default: a **stable** shared root trusted once (`make local-tls-trust`) that persists across redeploys/volume-wipes and is reusable across local-dev, prod, and every developer; Caddy serves a step-ca-issued wildcard. **Caddy's own internal CA** (`tls internal` / `local_certs`) is a narrow fallback only — its root is ephemeral + per-instance (re-trust on every wipe), fine if step-ca is down. | Internal-only; LE can't validate non-public names. |

**Key principle:** hosting agent-cloud as SaaS + Enterprise needs TLS **consumption** (Caddy + Let's Encrypt), not TLS **production** (running a public CA -- out of scope). Enterprise self-hosted installs use the same Caddy automatic-HTTPS (their LE certs + their internal CA); even air-gapped installs that can't reach LE want an *internal* CA (step-ca), not a public-CA product.

### Why DNS-01 Challenge

Caddy uses the **CloudFlare DNS-01 ACME challenge** for issuance and renewal, required because:

1. **Wildcard certs** -- DNS-01 is the only ACME challenge supporting wildcards (`*.example.com`).
2. **No port 80 dependency** -- HTTP-01 needs port 80 publicly reachable; DNS-01 works via DNS records only, compatible with NAT and firewalls.
3. **Automatic renewal** -- Caddy renews before expiry; the DNS-01 plugin creates and cleans up TXT records via the CloudFlare API.

### Certificate Lifecycle

```mermaid
sequenceDiagram
    participant Caddy
    participant ACME as Let's Encrypt ACME
    participant CF as CloudFlare DNS API

    Caddy->>CF: Create TXT record (_acme-challenge)
    CF-->>Caddy: TXT record propagated
    Caddy->>ACME: Request certificate (DNS-01 proof)
    ACME->>CF: Verify TXT record exists
    CF-->>ACME: Record confirmed
    ACME-->>Caddy: Issue certificate
    Caddy->>CF: Delete TXT record (cleanup)
    Note over Caddy: Certificate stored in caddy-data volume
    Note over Caddy: Auto-renews before expiry (~30 days)
```

### CloudFlare API Key Scope

The CloudFlare API key needs **Zone:DNS:Edit** for the target zone -- no account-level access or anything beyond DNS record management. Use a scoped API token (not a Global API Key).

---

## Cloudflare-proxied hostnames: the inference edge (decided 2026-09-14)

`inference.uhstray.io` fronts vLLM on the DGX Spark pair and is proxied through
Cloudflare on purpose: the zone's WAF block rules, the challenge bypass for machine
clients (`waf.tf`), and the per-source rate limit (`ratelimit.tf`) all live there. Three
consequences are settled and are not to be re-investigated on the next load test:

1. **The 125 s Proxy Read Timeout is accepted.** Cloudflare severs a non-streamed
   response, or an idle stream, after 125 s with HTTP 524; only the Enterprise plan can
   raise it (to 6,000 s) and a 30 s write timeout is fixed on every plan. The zone is
   Pro. The fix is origin-side: vLLM's SSE heartbeat resets the timer from behind the
   edge (dgx-spark change `inference-endpoint-reliability`). Two ways to remove the timer
   were rejected. **Enterprise plan:** not a plan this project is on, and the timeout is
   the only thing it would buy here. **Grey-clouding the hostname (DNS-only):** removes
   the timer, and with it the WAF rules, the challenge bypass and the rate limit, and
   publishes the origin address in DNS — the exact exposure the origin lockdown exists
   to close.
2. **Rate limiting is Cloudflare's, keyed on source address, action block.** One shared
   bearer key means the key cannot be the bucket; `ip.src` is the one characteristic
   every plan offers. Caddy has no rate limiter without a third-party module.
3. **The origin is NOT locked to Cloudflare's ranges (decided 2026-09-15).** A `remote_ip`
   allowlist over Cloudflare's published ranges was landed once and failed closed: the
   production Caddy container does not see a Cloudflare peer address for proxied traffic,
   so every request answered 404 until the revert. The operator's decision is that no
   Cloudflare-range lockdown of the origin is pursued in any form, per route or at the host
   firewall. A caller that reaches the origin directly meets the same Bearer check at Caddy
   and vLLM's own `--api-key`; that is the accepted control.

Deliberation and measurements: OpenSpec change
`plan/development/openspec/changes/archive/2026-09-15-inference-edge-cloudflare-controls`.

## Inference gateway: agentgateway alongside skynet (PROPOSED 2026-09-17, awaiting operator confirmation)

Status: **Proposed.** Becomes Accepted when the operator confirms this text; until then it
binds nothing. Author: Joseph A. Wisneski IV <stray@uhstray.io>.

**Decision.** Two gateways, two authorities, neither replaces the other:

- **agentgateway is the inference edge** in front of the DGX Spark vLLM API (and any
  later OpenAI-compatible upstream). It owns transport-level concerns for that API:
  per-client identity (API keys today, OIDC/JWT later), per-identity request and token
  limits, routing to one or more model backends, and request telemetry as the client
  sees it. It runs as an Infrastructure-tier platform service on its own VM, behind
  Caddy, which keeps TLS, the path allowlist and the Bearer shape check.
- **skynet is the platform's own orchestrating model-serving gateway.** It is
  purpose-built to interface with agent-cloud, owns placement and policy across the
  model estate, and is the OPA-role-bearing orchestrator. skynet reaches the DGX Spark
  model through agentgateway like any other client (default; open question in the
  change), so every request is metered in one place and the node firewall can narrow
  to one source.

Plan 06 (`plan/development/06-inference-skynet.md`) is **amended, not superseded**: its
"no separate gateway" line described the state before this decision and gains a dated
pointer here when this record is accepted.

**Alternatives rejected.**

1. *agentgateway replaces skynet's gateway role.* Rejected: skynet is kept as the
   platform's orchestration surface by operator decision (2026-09-14); agentgateway
   carries no placement or policy logic.
2. *skynet fronts vLLM directly and agentgateway is skipped.* Rejected: skynet is not
   the surface OpenCode, pi and team SDK clients use today, and the ecosystem document's
   request-telemetry and per-client-limit rows would stay empty.
3. *Co-locate the gateway on the Caddy host.* Rejected: Caddy is the front door for every
   platform hostname; a gateway fault or upgrade must not touch it.
4. *Run the gateway on the head node.* Rejected: node memory is the binding constraint
   and the boundary rule keeps non-vLLM software off the nodes.
5. *Keep the single shared key at the gateway.* Rejected: per-client limits are the
   reason the gateway exists. The shared key is enrolled as one identity for a dated
   grace period, then retired and rotated at vLLM.

**Consequences.** Client base URLs do not change; client keys do. The vLLM key becomes an
internal credential the gateway alone holds. Rollback during the grace period is one
inventory value (the Caddy upstream); after retirement it is the `rollback-inference-route`
playbook, because vLLM cannot authenticate gateway-issued keys.

Deliberation, verification log and the phased plan: OpenSpec change
`plan/development/openspec/changes/inference-gateway-agentgateway` (design.md decisions 1–8).

**Refresh, 2026-10-12 (appended; the text above is unchanged).** The count in the line
above is stale: `design.md` of that change now carries numbered decisions 1 to 12 (11 and 12 sit
in "Decisions recorded 2026-09-28"), plus the "Decisions recorded 2026-09-27" and
"Findings 2026-10-02" sections, so "decisions 1–8" names only the original eight.
The pointer in plan 06 that this record promised was added on 2026-10-04
(`plan/development/openspec/changes/inference-gateway-agentgateway/tasks.md`, task 5.2).

**Accepted 2026-10-12 (operator decision, Joseph A. Wisneski IV).** The Status line above
("Proposed ... until then it binds nothing") is superseded by this line; the record binds from
this date. The section heading and the Status paragraph are left as written, so the diff stays
append-only.

## MCP endpoint and the one admin list (PROPOSED 2026-10-15, awaiting operator confirmation)

Status: **Proposed.** Becomes Accepted only when the operator confirms this text, by an appended
line as for the inference-gateway record above; until then it binds nothing. The implementer does
not mark it Accepted. Author: Joseph A. Wisneski IV <stray@uhstray.io>.

**Decision.** Three linked decisions from OpenSpec change `agentgateway-mcp`:

1. **MCP is served on its own hostname, `mcp.<zone>`, and authenticated by the gateway's own key
   check.** Caddy proxies the exact path `/mcp` there (every other path is a 404) over the same mutual-TLS
   upstream transport as the operator-UI host; Cloudflare declares the record, a managed-challenge skip for
   `/mcp` only and its own rate-limit rule in `platform/infra/cloudflare`, applied by
   `apply-cloudflare-tofu.yml`. The inference hostname's allowlist is not changed.
2. **One declared admin list is the authority for who is an administrator.** `platform_admins`, declared in
   site-config, renders the Authentik `platform-admins` accounts and derives one personal gateway identity per
   entry (gated by `agw_admin_identities_enabled`). The fixed Authentik admin blocks are gone; MCP is admitted
   for these personal identities only, never for a service client in `agw_clients`.
3. **Retirement is a declared list.** An account is deleted by naming its username in
   `platform_retired_accounts` and running Deploy Authentik, not by deleting a blueprint or an account by hand;
   a retired administrator's gateway key is then revoked with `Manage agentgateway Client Key`.

**Alternatives rejected.**

1. *`/mcp` on the inference host.* Rejected: it widens an allowlist that exists because the upstream leaves
   control routes unauthenticated, and couples MCP traffic to the inference rate limit and challenge skip.
2. *LAN-only.* Rejected: the premise is workstation harnesses reaching the gateway from outside the LAN, as
   inference clients already do through the public edge.
3. *MCP under the admin-UI host.* Rejected: that host sits under Cloudflare's managed challenge, which the
   inference skip rule does not extend to, and it exists for a browser login a machine client cannot complete.
4. *Keeping two lists (the fixed Authentik admin blocks and the gateway's `agw_clients`) and documenting the
   sync.* Rejected: it was the prior state and it already produced a second admin with a UI login and no API
   key.
5. *A shared key held by the operator for MCP.* Rejected: one leak rotates for everyone, and no identity or
   budget is per person.

**Consequences.** MCP spend through the chat tool is bounded by one internal identity's budget
(`mcp-self`), not by each admin's own. An observation from production on 2026-10-15: `/mcp` on the inference
hostname answers 403 with `cf-mitigated: challenge` before reaching Caddy (the skip rule covers `/v1/*` and
`/health` only), stricter than the 404 Caddy gives; the MCP hostname's keyless `/mcp` is 401 with no challenge.
Deliberation, findings and the phased plan: `plan/development/openspec/changes/agentgateway-mcp`
(`design.md` D1 and D3). Operator procedures: `platform/services/agentgateway/context/architecture.md`,
"Operator operations".

## Internal DNS naming (decided 2026-09-28)

Status: **Proposed (decisions by Joe 2026-09-28).** Joe decided the scheme and the
defaults of its open questions in conversation on 2026-09-28; as with the section above,
it becomes Accepted when the operator confirms this text. Author: Joseph A. Wisneski IV
<stray@uhstray.io>.

The question Joe put: "we'll want to have DNS names that simplify routing/access to those
resources. For example, dgx-spark can be dgx01.vllm-primary.<zone>. Think of a strong
naming strategy that allows us to horizontally scale resources through our internal DNS."
(The zone name in his message is replaced with `<zone>`; this repository is public.) His
three answers that shaped it: the site label is in every name from day one; a
service name resolves to the load balancer wherever one exists (agentgateway for
inference, Caddy for HTTP), and to several address records only where there is none; the
decision is recorded both here and as an OpenSpec change.

In the names below `<zone>` is the internal zone and `<site>` is the site label. Both are
declared in site-config, not in this repository.

**Decision. Four name families, one tree per site.**

| Family | Shape | Example | Record | TTL |
|---|---|---|---|---|
| Service | `<service>.<site>.<zone>` | `vllm-primary.<site>.<zone>` | CNAME to the load balancer's service name where one fronts it; otherwise one A record per serving member | 30–60 s |
| Instance | `<class><NN>.<service>.<site>.<zone>` | `dgx01.vllm-primary.<site>.<zone>` | CNAME to the member's host name | 60 s |
| Host | `<hostname>.host.<site>.<zone>` | a Proxmox VM or node by its hostname | A, plus the matching PTR | 3600 s |
| Management | `<hostname>.mgmt.<site>.<zone>` | a BMC, or a hypervisor node's UI on its own address | A, plus the matching PTR; only for a management address distinct from the host address (otherwise the host name serves) | 3600 s |

- **Clients use service names and nothing else.** Adding capacity adds an instance and,
  for a pool, one more A record under the service name. No client configuration changes.
- **Service names say what the thing does, never what it runs on:** `vllm-primary`,
  `vllm-embed`, `openbao`, `gateway`. Hardware appears only in the instance class
  (`dgx`, `vm`), so replacing the hardware changes an instance, not a service.
- **Instance ordinals are two digits and never reused.** A retired `dgx02` stays retired;
  its replacement is `dgx03`. Certificates, dashboards, logs and resolver caches that
  still carry the old name can never point at a different machine.
- **Health lives in the load balancer, not in DNS.** A pool of A records has no health
  checks: a member that fails stays in the answer until its record is removed. That is
  why a service with a load balancer resolves to the load balancer.
- **Reserved labels.** The bare `<service>.<zone>` form is kept for future cross-site
  names. `host`, `mgmt`, `ns`, any label starting with `_` (SRV owner names, RFC 2782
  `_Service._Proto.Name`), and every declared site label cannot be service names.
- **Label rules.** Lowercase `a-z`, `0-9` and `-`; a label starts with a letter, ends with
  a letter or digit, and is at most 63 characters (RFC 1035 §2.3.1 and §2.3.4). No
  underscores, except in SRV owner names.
- **Records are code.** Names are declared in site-config inventory and rendered into the
  zone by the DNS deploy (`platform/playbooks/deploy-dns.yml:43-47` renders the zone file
  from `platform/services/dns/deployment/templates/zone.local-dev.j2`). NetBox, the IPAM
  authority (`plan/development/03-guardrails-governance.md:1217`, `:1227`), records the
  host name in each address's `dns_name`; a read-only reconcile check fails when the two
  disagree. The direction stays NetBox → DNS → certificates
  (`plan/development/03-guardrails-governance.md:1301-1303`, D8): the address is
  allocated in NetBox first and the inventory carries the same value.
- **Public names stay public.** `auth.uhstray.io` and the other Cloudflare-fronted
  hostnames stay in the public zone. A LAN split-horizon answer for them is separate work
  (`plan/development/openspec/changes/inference-gateway-agentgateway/tasks.md:349-363`,
  group 7).
- **Certificates follow the names.** Each member's leaf carries its instance name and its
  service name as SANs; the gateway's model `tls.hostname` is the service name. A TLS
  wildcard matches exactly one label (RFC 9525 §6.3), so the one-label local-dev wildcard
  (`*.agent-cloud.test`, the "Internal TLS" row of "TLS strategy" above) does not cover
  names under a site label.

**Applied example.** agent-cloud is a template to deploy on; which hosts, instances and
addresses a site has is declared in that site's site-config, never here. The example uses
role placeholders. `inference.<site>.<zone>` is a CNAME to `gateway.<site>.<zone>`, the
agentgateway service, whose one instance is `vm01.gateway.<site>.<zone>`.
`vllm-primary.<site>.<zone>` is the API-serving pool of a model split across two GPU
nodes: `<gpu-head>` serves the API and is `dgx01.vllm-primary.<site>.<zone>`, the only
member in the pool's A set; `<gpu-worker>` is its Ray worker, named
`dgx02.vllm-primary.<site>.<zone>` because it is part of that deployment (losing it takes
the service down), but with no API it is excluded from the pool's A set and from every
load-balancer backend list. `dgx` is an illustrative instance class. Single-instance
platform services (`openbao`, `semaphore`, `netbox`, `authentik`, `dns`, `ca`, `caddy`)
each have instance `vm01`. An HTTP service's name becomes a CNAME to `caddy.<site>.<zone>`
once Caddy carries a route for that internal name; until then it is the A record of its
one member. Either way the change is one record and clients keep the name. A hypervisor
node `<pve-node>` has a host name, and a management name where its management address is
distinct from it. Machines the platform does not manage (GPU nodes, hypervisor nodes) are
declared in a site-config variables list, not as inventory hosts, so no playbook can
target them.

**Alternatives rejected.**

1. *No site label* (`<service>.<zone>`). Rejected: a second site would force every client
   and every certificate to be renamed at the moment the platform is busiest. Adding the
   label now costs one label.
2. *Flat names* (`dgx01-vllm-primary.<site>.<zone>`). Rejected: a flat name cannot be
   delegated, cannot carry a per-service subtree, and hides the service/instance
   relationship that tooling reads from the name.
3. *Always several A records, even behind a load balancer.* Rejected: DNS carries no
   health, so a failed member keeps receiving traffic until its record is removed, and
   resolver caches extend that by the TTL. Taking a failed member out of service is the
   load balancer's job.
4. *Hardware in service names* (`dgx-vllm`). Rejected: moving the model to other hardware
   would rename the service and break every client that uses it.

**Consequences.** Production renders no wildcard record: a mistyped name must answer
NXDOMAIN, not resolve somewhere. (Once any name exists under `<site>.<zone>`, a
zone-apex wildcard would not answer for that subtree anyway; RFC 4592 §2.2.1.) The zone
gains CNAME, PTR and SRV records and a reverse zone; the pinned hickory-dns image parses
all three record types from a zone file, and how it answers them is checked live before
production depends on it (the change's tasks). The production internal CA's example SANs
(`plan/development/openspec/changes/production-internal-ca/design.md:182-190`, decision 4)
are updated to this scheme through that change, not by editing it here.

Deliberation, rejected alternatives in full and the phased plan: OpenSpec change
`plan/development/openspec/changes/internal-dns-naming`.

## Internal DNS clients and split-horizon names (decided 2026-09-29)

Two operator decisions that followed the naming decision above. The section above is left
as written; where this one differs, this one holds.

**Who resolves through the internal DNS.** Only declared clients: every agent-cloud host,
the DGX Spark nodes, and a future Tailscale subnet router (SNAT on, a separate VM or
device) that carries work laptops. They query the internal DNS directly. Each agent-cloud
host's resolver list names it first and the router second, so a DNS outage costs internal
names only. The host firewall admits :53 per source: one tagged rule per `agent_cloud`
member, generated from `firewall_allow_groups`, plus static rules for machines outside the
inventory. It was applied to the DNS host on 2026-09-29.

- Rejected: **pfSense domain-override forwarding**, the local-dev plan's original shape. It
  answers every LAN client that asks the router, which is wider than the declared set.
- Rejected: **the whole LAN subnet as a source**. It was the first firewall declaration
  (2026-09-28), and it was narrowed on 2026-09-29 for the same reason.
- Consequence: a new client class is one more firewall source in site-config. LAN clients
  outside the set keep using the public names.

**Public names answered internally.** The naming section above refuses any name outside
`<site>.<zone>`. Gateway task 7.1 needs the internal DNS to answer one public name, the
IdP's, with the internal Caddy address. That name is declared in a separate site-config
list of split-horizon names. Each entry renders as its own single-name zone, answered
only to the declared clients. The naming guard refuses a public name that is not on
that list.

- Rejected: **a managed hosts-file line** on the gateway host. It works for one host, but
  it is a second mechanism, and it would have to be repeated on every host that needs the
  name.

## Adding a New Service to the Proxy

For a new service needing external HTTPS, follow these steps alongside the SERVICE-INTEGRATION-PLAN.md onboarding checklist.

**New services should use the per-site fragment pattern** (recommended path below). The legacy `{$VAR}`-in-main-Caddyfile path remains only for existing un-migrated services.

### Recommended path — per-site fragment

#### Step 1: Allocate DNS Record

In CloudFlare (or via Terraform/API), create an A record pointing the FQDN to the Caddy VM's public IP. Record the FQDN in site-config inventory.

#### Step 2: Write `templates/caddy-site.j2` in your service

In `platform/services/<svc>/deployment/templates/`, create `caddy-site.j2` -- a full Caddy site block with Jinja2 variables for everything dynamic (domain, upstream IP, ports). ERPNext's is the reference shape (`platform/services/erpnext/deployment/templates/caddy-site.j2`).

Minimum useful skeleton:

```jinja
{{ '{{' }} svc_domain {{ '}}' }} {
    encode brotli gzip
    header {
        Strict-Transport-Security "max-age=15552000;"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "strict-origin-when-cross-origin"
    }
    reverse_proxy {{ '{{' }} svc_upstream {{ '}}' }} {
        header_up X-Real-IP {remote_host}
        header_up X-Forwarded-For {remote_host}
        header_up X-Forwarded-Proto {scheme}
    }
}
```

#### Step 3: Wire distribution into your deploy playbook

In `platform/playbooks/deploy-<svc>.yml`, add a phase that renders the fragment locally then includes `tasks/distribute-caddy-site.yml`:

```yaml
- name: "Distribute Caddy fragment"
  hosts: <svc>_svc
  tasks:
    - name: "Render"
      ansible.builtin.template:
        # src resolves on the CONTROLLER (the checked-out monorepo), never the
        # remote clone path — ansible.builtin.template always reads src locally.
        src: "{{ playbook_dir }}/../services/<svc>/deployment/templates/caddy-site.j2"
        dest: "/tmp/<svc>-caddy-site.caddy"
      vars:
        svc_domain: "{{ service_url | regex_replace('^https?://', '') }}"
        svc_upstream: "{{ ansible_default_ipv4.address }}:<port>"

    - name: "Push + reload"
      ansible.builtin.include_tasks: tasks/distribute-caddy-site.yml
      vars:
        _fragment_src: "/tmp/<svc>-caddy-site.caddy"
        _fragment_name: "<svc>.caddy"
```

#### Step 4: Deploy

Run `deploy-<svc>.yml` via Semaphore. The fragment is rendered, copied to the central Caddy host's `sites/` dir, and Caddy reloaded -- all zero-downtime.

#### Step 5: Verify

- Confirm HTTPS access at `https://svc.example.com`.
- Check the Let's Encrypt cert is issued.
- Confirm security headers and CSP match what the service expects.

### Legacy path — `{$VAR}`-driven block

For services already on the legacy pattern (or one-off routes):

1. Allocate the DNS record (same as Step 1 above).
2. Add a block to `platform/services/caddy/deployment/Caddyfile` using `{$NEWSERVICE_DOMAIN}`, `{$NEWSERVICE_IP}`, `{$NEWSERVICE_PORT}`.
3. Add the variables to the `.env` template (or `start-caddy.sh` CLI flags).
4. Reload: `<engine> exec caddy caddy reload --config /etc/caddy/Caddyfile` (`<engine>` is `podman` by default; `docker` only on the NetBox host).
5. Verify the same way.

This path is being phased out as each service migrates to the composable pattern. Don't add new services here without a strong reason.

---

## Credential Management

### Current State

The CloudFlare API key is managed outside the composable pattern:
- Standalone `caddy` repo hardcodes the key in its Caddyfile
- agent-cloud template uses `{$CLOUDFLARE_API_KEY}` substitution
- `start-caddy.sh` accepts the key as a CLI arg (`-k`)
- site-config has a placeholder Caddyfile (0 bytes)

### Target State

The key should follow the standard credential flow:

```mermaid
flowchart TD
    OB["OpenBao\nsecret/services/caddy\ncloudflare_api_key"]
    AN["Ansible manage-secrets.yml\nfetch key from OpenBao"]
    ENV[".env on Caddy VM\nCLOUDFLARE_API_KEY=..."]
    CADDY["Caddy container\nreads {$CLOUDFLARE_API_KEY}"]

    OB --> AN
    AN -->|"Jinja2 template"| ENV
    ENV -->|"compose env_file"| CADDY
```

### OpenBao Secret Path

| Path | Key | Type | Rotation |
|------|-----|------|----------|
| `secret/services/caddy` | `cloudflare_api_key` | `user` (externally managed) | 90-day rotation cycle |

The key is `type: user` in `_secret_definitions` because it's created externally (CloudFlare dashboard), not auto-generated. `manage-secrets.yml` fetches it but never generates it.

### Rotation Policy

- **Cycle:** 90 days (critical-tier credential per CREDENTIAL-LIFECYCLE-PLAN.md)
- **Method:** Generate new scoped token in CloudFlare, store in OpenBao, redeploy Caddy, verify certs still renew, then revoke the old token.
- **Dual-valid window:** Both tokens stay active during rotation. Caddy uses the new token after redeploy; the old token is revoked only after confirming cert renewal with the new one.

---

## Automation Gap

Caddy is the only infrastructure-tier service lacking full composable automation. These items bring it into compliance with the platform deployment pattern.

### Missing Components

| Component | Status | Required Action |
|-----------|--------|-----------------|
| **Ansible playbook** (`deploy-caddy.yml`) | Missing | Create 3-phase playbook: secrets -> deploy -> verify |
| **Clean deploy playbook** (`clean-deploy-caddy.yml`) | Missing | Create using `tasks/clean-service.yml` |
| **Semaphore templates** | Missing | Add "Deploy Caddy" and "Clean Deploy Caddy" to `platform/semaphore/templates.yml` |
| **OpenBao secret path** | Missing | Store CloudFlare API key at `secret/services/caddy` |
| **Jinja2 env template** | Missing | Create `platform/services/caddy/deployment/templates/caddy.env.j2` |
| **deploy.sh** | Partial (`start-caddy.sh` exists) | Refactor to container-lifecycle-only `deploy.sh` following composable pattern |
| **Health check** | Missing | Add to `validate-all.yml` (check HTTPS response from Caddy) |
| **SSH key pair** | Missing | Generate and store in OpenBao at `secret/services/ssh/caddy` |
| **Inventory entry** | Missing | Add `caddy_svc` host group to site-config inventory |

### Deployment Classification

Per SERVICE-INTEGRATION-PLAN.md, Caddy is an **auxiliary-to-infrastructure** tier service:

- **No database** -- state lives in `caddy-data` (certs) and `caddy-config` volumes
- **No runtime OpenBao access** -- creds injected at deploy time via `.env`
- **Single container** -- simple compose stack
- **3-phase playbook** (simplified): manage-secrets -> deploy -> verify

### Priority

Implement Caddy automation in the next onboarding wave. The CloudFlare API key must be in OpenBao before Caddy can use the composable credential flow.

---

## Backend Policies

### HTTP vs HTTPS Backend Connections

| Scenario | Backend Protocol | When to Use |
|----------|-----------------|-------------|
| **Plain HTTP** (default) | `reverse_proxy http://IP:PORT` | All internal services on trusted network. Standard pattern. |
| **HTTPS with TLS skip verify** | `reverse_proxy https://IP:PORT { transport http { tls_insecure_skip_verify } }` | Backend has self-signed cert (e.g., Proxmox API). Use sparingly -- only when the backend requires HTTPS and you control the certificate. |
| **HTTPS with trusted CA** | `reverse_proxy https://IP:PORT { transport http { tls_trusted_ca_certs /path/to/ca.pem } }` | Backend uses internal CA. Preferred over skip verify when an internal CA exists. |

**Default policy:** All platform services run plain HTTP on the internal network; Caddy terminates TLS. Do not configure HTTPS backends unless the service requires it (e.g., Proxmox's management API).

Plain HTTP backends are permitted only on a host where `apply-firewall.yml`'s default-deny inbound (except Caddy and management SSH) is applied and verified ([PRINCIPLES.md §6](../../PRINCIPLES.md)). As recorded there on 2026-10-27, the firewall is applied on the DNS, internal-CA, o11y and CI-runner hosts but is not yet declared for every service host, and none is recorded for the Caddy host. The agentgateway routes are the exception to plain HTTP and re-encrypt with mutual TLS; see [Mutual-TLS Upstream Block](#mutual-tls-upstream-block).

### HSTS Policy

All Caddyfile blocks include `Strict-Transport-Security`:

```text
Strict-Transport-Security max-age=15552000;
```

This forces HTTPS for 180 days. Notes:

- **Do not enable `includeSubDomains`** unless all subdomains are also served via HTTPS through Caddy.
- **Do not enable `preload`** until HSTS has been stable for 6+ months and all services confirmed working under HTTPS.
- The 180-day `max-age` is a conservative start. Increase to 1 year (`31536000`) after confirming no service needs HTTP fallback.

### Security Headers

Beyond HSTS, consider these headers as the proxy matures:

```caddyfile
header {
    Strict-Transport-Security max-age=15552000;
    X-Content-Type-Options nosniff
    X-Frame-Options DENY
    Referrer-Policy strict-origin-when-cross-origin
}
```

Evaluate per-service -- some (e.g., collaborative editors, iframe-embedded dashboards) need `X-Frame-Options: SAMEORIGIN` instead of `DENY`.

---

## Caddyfile Management: Public vs Private

The Caddyfile in `platform/services/caddy/deployment/Caddyfile` is the **public template** -- only `{$VAR}` references, no real domains or IPs.

The production Caddyfile with real routing lives in **site-config**, following the public/private repo boundary:

| Repository | File | Contains |
|------------|------|----------|
| agent-cloud | `platform/services/caddy/deployment/Caddyfile` | Template with `{$VAR}` placeholders |
| agent-cloud | `platform/services/caddy/deployment/compose.yml` | Compose stack definition |
| site-config | Caddy configuration files | Real FQDNs, IPs, and routing rules |

Once composable automation lands, the production Caddyfile will be rendered from Jinja2 templates using site-config inventory values, matching all other services.

---

## Kubernetes Migration Path

When the platform migrates to Kubernetes (k0s), Caddy's role shifts:

- **Current (Compose):** standalone container on a dedicated VM, routing to other VMs by IP.
- **Future (Kubernetes):** an Ingress controller routing to Services by name; the Caddyfile is replaced by Ingress resources or CRD config.

The CloudFlare DNS-01 integration stays relevant via [cert-manager](https://cert-manager.io/) with a CloudFlare DNS01 solver, or by running Caddy as the ingress controller directly.

<!-- ======================= source: PODMAN-VS-DOCKER-COMPOSE.md ======================= -->

# Podman vs Docker Compose Compatibility Guide

**Date:** 2026-05-06
**Status:** ACTIVE
**Applies to:** All services in `platform/services/` and `agents/`
**Context:** Phase 2 infrastructure architecture review

---

## Overview

This document captures behavioral differences between Docker Compose (Go-based `docker compose` plugin) and podman-compose (Python CLI wrapper, `pip install podman-compose`) as they affect agent-cloud deployments. It's the single reference for compose files that work under both runtimes.

The platform uses a split-runtime strategy: NetBox runs on Docker (privileged container requirements), all other services on Podman with podman-compose. This guide keeps compose files portable and deploy scripts handling runtime-specific quirks.

---

## 1. Runtime Strategy

```mermaid
flowchart TD
    START["Service Deployment"] --> CHECK{"Which service?"}
    CHECK -->|"NetBox"| DOCKER["Docker CE<br/>docker compose (Go plugin)<br/>Privileged orb-agent via sudo"]
    CHECK -->|"All other services"| PODMAN["Podman (rootless)<br/>podman-compose (Python CLI)<br/>No sudo required"]
    DOCKER --> INV_D["container_engine: docker<br/>(site-config inventory)"]
    PODMAN --> INV_P["container_engine: podman<br/>(site-config inventory)"]
    INV_D --> ANSIBLE["Ansible sets CONTAINER_ENGINE<br/>on target VM"]
    INV_P --> ANSIBLE
    ANSIBLE --> DEPLOY["deploy.sh reads CONTAINER_ENGINE<br/>sources lib/common.sh"]
```

**Runtime selection rules:**

| Service | Runtime | Reason |
|---------|---------|--------|
| NetBox (+ Diode pipeline) | Docker | Privileged orb-agent needs `CAP_NET_RAW` via `sudo docker run --privileged`. Compose healthcheck dependency chains are critical for the 12-container stack. `lib/common.sh` (NetBox-specific) hardcodes Docker. |
| OpenBao | Podman | Simple single-container service. `cap_add: IPC_LOCK` works in rootless Podman. |
| Semaphore | Podman | Two-container stack (app + postgres). |
| Caddy | Podman | Single container, binds ports 80/443. |
| Postiz | Podman | Three-container stack (app + postgres + redis). |

**Runtime is per-host** via `container_engine` in the site-config inventory. Ansible passes it to deploy scripts as the `CONTAINER_ENGINE` env var. The platform-level `lib/common.sh` auto-detects if unset (prefers Podman); the NetBox-specific `lib/common.sh` requires Docker and errors if absent.

---

## 2. Container Naming

The two runtimes name containers differently when `container_name` is unset:

| Runtime | Default Pattern | Example |
|---------|----------------|---------|
| Docker Compose | `{project}-{service}-{replica}` | `netbox-postgres-1` |
| podman-compose | `{project}_{service}_{replica}` | `netbox_postgres_1` |

The separator difference (`-` vs `_`) breaks any script that builds container names dynamically.

**Best practice:** Always set explicit `container_name`.

```yaml
# CORRECT: explicit names, runtime-agnostic
services:
  semaphore-db:
    container_name: workflow-semaphore-db
    image: docker.io/postgres:16

# INCORRECT: relies on auto-generated names
services:
  postgres:
    image: docker.io/postgres:16.6
    # Name will be "project-postgres-1" (Docker) or "project_postgres_1" (Podman)
```

All agent-cloud compose files use a `workflow-` prefix (e.g., `workflow-semaphore`, `workflow-semaphore-db`) or a service-specific prefix (e.g., `postiz-postgres`). This prevents naming collisions across services on a host and makes names deterministic regardless of runtime.

When scripts must reference containers without knowing the name, use `CONTAINER_SEP` from `lib/common.sh`:
- Docker: `CONTAINER_SEP="-"`
- Podman: `CONTAINER_SEP="_"`

---

## 3. Volume Naming

### The `name:` property problem

Docker Compose supports `name:` in top-level `volumes:` to set explicit volume names:

```yaml
volumes:
  db_data:
    name: my-explicit-volume-name  # Docker: works. podman-compose 1.0.6: IGNORED.
```

In podman-compose 1.0.6, `name:` is silently ignored: the volume gets the auto-generated name (`{project}_{volume}`), risking data loss on redeploy if the project name changes.

**Best practice:** Declare volumes in top-level `volumes:` but do NOT use `name:`. Control the project name via the `--project-name` flag in the compose wrapper.

```yaml
# CORRECT: no name: property, project name controls prefix
volumes:
  db_data:       # Becomes "{project}_db_data"
  redis_data:    # Becomes "{project}_redis_data"

# INCORRECT: name: property (incompatible with podman-compose < 1.3.0)
volumes:
  db_data:
    name: app-db-data
```

The compose wrapper in `lib/common.sh` uses `--project-name` to ensure consistent naming:

```bash
compose() {
  $COMPOSE_CMD -f compose.yml "$@"
  # For NetBox: $CONTAINER_ENGINE compose --project-name "netbox" -f docker-compose.yml "$@"
}
```

### Volume name resolution

| Runtime | Auto-generated Name | With `--project-name foo` |
|---------|-------------------|--------------------------|
| Docker Compose | `{directory}_db_data` | `foo_db_data` |
| podman-compose | `{directory}_db_data` | `foo_db_data` |

Both runtimes use the same pattern when `--project-name` is set. The difference only matters with directory-based inference, which varies by cwd.

---

## 4. depends_on with service_healthy

**This is the most critical compatibility issue.**

The `depends_on` condition `service_healthy` waits until a dependency's healthcheck reports healthy before starting the dependent service:

```yaml
services:
  app:
    depends_on:
      postgres:
        condition: service_healthy  # Docker: waits. podman-compose < 1.3.0: IGNORED.
```

**podman-compose 1.0.6:** parses but does not enforce `condition: service_healthy`. Containers start in dependency order without waiting for health, so app containers start before their database is ready -- connection errors or crashes.

**podman-compose >= 1.3.0:** enforces it properly, matching Docker Compose.

### Current workaround

Deploy scripts on Podman VMs use explicit health-wait functions from `lib/common.sh` instead of compose dependency conditions:

```bash
# Start backing services, wait, then start the app
compose up -d semaphore-db
wait_for_healthy "workflow-semaphore-db" 120
compose up -d semaphore
wait_for_http "${SEMAPHORE_URL}/api/ping" "Semaphore" 120
```

`wait_for_healthy()` polls `$CONTAINER_ENGINE inspect --format='{{.State.Health.Status}}'` until `healthy` or timeout; `wait_for_http()` polls an HTTP endpoint with curl.

### Staged startup pattern

For deep dependency chains (like NetBox's 12-container stack), compose files declare `depends_on` for documentation and Docker compatibility, but deploy scripts stage startup:

```bash
# Stage 1: backing services
compose up -d postgres redis redis-cache diode-redis
sleep 15

# Stage 2: middleware
compose up -d hydra hydra-migrate
wait_for_completed "hydra-migrate" 300

# Stage 3: application
compose up -d
```

### Migration path

Once all VMs run podman-compose >= 1.3.0 (see `plan/development/09-service-migrations-tooling.md`), deploy scripts can optionally simplify to `compose up -d` and let compose enforce the dependency chain. Staged startup stays as a documented fallback and for NetBox, which benefits from it due to first-boot migration timing.

---

## 5. Healthcheck Behavior

### JSON output format differences

`compose ps --format json` returns different JSON structures between runtimes:

**Docker Compose:**
```json
{
  "Name": "workflow-semaphore",
  "Service": "semaphore",
  "State": "running",
  "Health": "healthy"
}
```

**podman-compose (via `podman ps --format json`):**
```json
{
  "Names": ["workflow-semaphore"],
  "Labels": {
    "io.podman.compose.service": "semaphore"
  },
  "State": "running",
  "Status": "Up 2 minutes (healthy)"
}
```

Key differences:
- Docker `Name` (string) vs Podman `Names` (array)
- Docker `Service` vs Podman `Labels["io.podman.compose.service"]`
- Docker has a dedicated `Health` field; Podman embeds health in the `Status` string

### Python parser pattern

The NetBox-specific `lib/common.sh` includes an inline Python parser for both formats:

```python
c_svc = c.get('Service', '') or c.get('Labels', {}).get('io.podman.compose.service', '')
c_names = c.get('Names', [c.get('Name', '')])
if not isinstance(c_names, list): c_names = [c_names]
```

### Inspect format

`inspect` works identically across both runtimes for health status:

```bash
$CONTAINER_ENGINE inspect --format='{{.State.Health.Status}}' container_name
# Returns: "healthy", "unhealthy", "starting", or "" (no healthcheck)
```

This is the preferred health-polling method in deploy scripts (`wait_for_healthy()`) -- it avoids the JSON format differences entirely.

---

## 6. env_file Handling

### Format requirements

podman-compose 1.0.6 requires strict `KEY=VALUE` env files. It does not support:
- Quoted values with embedded newlines
- Multi-line values via `\` continuation
- Variable interpolation (`${OTHER_VAR}`)
- Trailing comments (`KEY=value # comment`)

**Best practice:** simple `KEY=VALUE`, no quotes, no interpolation, no trailing comments.

```bash
# CORRECT: simple KEY=VALUE
POSTGRES_USER=app
POSTGRES_PASSWORD=s3cur3p4ss
POSTGRES_DB=app

# INCORRECT: features not supported in podman-compose 1.0.6
POSTGRES_PASSWORD="${ADMIN_PASS}"    # Variable interpolation
DATABASE_URL="postgres://..."        # Quotes may cause issues
POSTGRES_DB=app # the database     # Trailing comment
```

### env_file vs environment

Both runtimes support the `environment:` section for non-secret config. Use `env_file:` for secret files (Ansible-templated from OpenBao) and `environment:` for static, non-secret values:

```yaml
services:
  app:
    env_file: ./config/app.env       # Secrets (gitignored, templated)
    environment:                      # Static config (in compose file)
      NODE_ENV: production
      DB_HOST: postgres
```

### YAML anchors in env_file

podman-compose 1.0.6 supports YAML anchors (`&name` / `*name`) in `environment:` but NOT the merge key (`<<: *anchor`). The pattern looks like this:

```yaml
x-app-env: &app-env
  APP_HOST: localhost
  NODE_ENV: production

services:
  app:
    environment:
      <<: *app-env    # Works in Docker Compose, may not work in podman-compose 1.0.6
```

If this causes issues on podman-compose 1.0.6, move shared env vars into the `env_file` instead.

---

## 7. Pull and Build

### The `--ignore-buildable` flag

Docker Compose supports `compose pull --ignore-buildable` to skip pulling images for services with a `build:` section; podman-compose does not.

**Workaround:** fall back to pulling specific service names:

```bash
# Try --ignore-buildable first (Docker), fall back to explicit list (Podman)
compose pull --ignore-buildable 2>/dev/null || \
  compose pull postgres redis redis-cache
```

### Build behavior

Both runtimes support `compose build` and `$CONTAINER_ENGINE build`. For services with `build:` and `pull_policy: never` (like NetBox), build explicitly before `compose up`:

```bash
$CONTAINER_ENGINE build --no-cache -t netbox:latest-plugins \
  -f Dockerfile-Plugins --build-arg VERSION="${VERSION}" .
```

### Image references

Always use fully qualified image references (`docker.io/library/postgres:16`) -- default registry resolution differs between Docker (docker.io) and Podman (configurable via `registries.conf`).

---

## 8. Compose Down Cleanup

### Stale container problem

podman-compose `down` may silently leave containers behind when pod dependency chains block removal, especially after:
- Changing volume mount paths
- Renaming services
- An interrupted previous deployment

**Detection and cleanup pattern:**

```bash
compose down 2>&1 || true

# Detect stale containers by project prefix
leftover=$($CONTAINER_ENGINE ps -a --format '{{.Names}}' 2>/dev/null \
  | grep "^${PROJECT_PREFIX}" || true)

if [ -n "$leftover" ]; then
  warn "Stale containers remain after compose down - force-removing..."
  echo "$leftover" | xargs $CONTAINER_ENGINE rm -f 2>/dev/null || true
  # Remove orphaned pod/network if present (Podman creates pods)
  $CONTAINER_ENGINE pod rm -f "pod_${PROJECT_NAME}" 2>/dev/null || true
  $CONTAINER_ENGINE network rm "${PROJECT_NAME}_default" 2>/dev/null || true
fi
```

This pattern is in the NetBox deploy.sh (step 6) and should be replicated in all deploy scripts.

### Pod cleanup (Podman-specific)

podman-compose creates an implicit pod per project. If containers are force-removed but the pod remains, the next `compose up` may fail. Always clean up the pod after force-removing containers.

---

## 9. Network Configuration

### DNS resolution

Both runtimes resolve DNS between containers on the same compose network, but the mechanisms differ:

| Runtime | DNS Provider | Default Network |
|---------|-------------|-----------------|
| Docker Compose | Built-in DNS server (127.0.0.11) | `{project}_default` bridge |
| Podman (rootless) | netavark + aardvark-dns | `{project}_default` bridge |

**Requirement:** Podman must use netavark (not CNI) as the network backend for DNS resolution to work. Check with:

```bash
podman info --format '{{.Host.NetworkBackend}}'
# Should return: netavark
```

On the older CNI backend, install the `dnsname` plugin or upgrade to Podman 4.0+ (defaults to netavark).

**Rootful podman + host firewall:** with **rootful** podman, aardvark-dns listens on the bridge **gateway** (a host IP), so a container resolving a sibling by name issues a DNS query that is **INPUT to the host**. A default-deny host firewall (the UFW lockdown) drops it — netavark adds no INPUT accept — and because warm pooled connections keep working, it only surfaces on a service **restart or a new connection under load** (e.g. every new DB connection hangs ~20s then fails), a classic verify-before-hardening trap. `apply-firewall.yml` allows the DNS port (53/udp+tcp) into each podman bridge (`firewall_allow_bridge_dns`, gated on rootful podman) — scoped to DNS rather than opening the whole bridge; **pin the bridge name** in the service compose so that rule survives network recreates. Docker (in-netns `127.0.0.11`) and rootless podman (own netns) never cross the host firewall and are exempt.

### Cross-service resolution

Container-to-container DNS uses the compose service name, not `container_name`. Both runtimes resolve `postgres` to the IP of the container running the `postgres` service:

```yaml
services:
  app:
    environment:
      DB_HOST: postgres     # Resolves via compose DNS in both runtimes
  postgres:
    container_name: workflow-semaphore-db  # Not used for DNS resolution
```

### Custom networks

podman-compose 1.0.6 supports `networks:` but may not support all properties (e.g., `external: true` in some configs). Keep network definitions simple:

```yaml
networks:
  app-network:
    external: false    # Works in both runtimes
```

---

## 10. Rootless Considerations

### CAP_NET_RAW limitation

Rootless Podman cannot grant `CAP_NET_RAW` even with `privileged: true`. This capability is required for:
- ICMP ping (host discovery)
- Raw socket SYN scans (nmap)
- Network packet capture

**This is why the NetBox orb-agent runs outside compose** as a standalone `sudo $CONTAINER_ENGINE run --privileged --net=host` container.

### Workarounds for rootless

| Capability Need | Rootless Workaround |
|----------------|-------------------|
| `CAP_NET_RAW` (SYN scan) | TCP connect scan fallback (`scan_types: [connect]`) |
| `CAP_NET_RAW` (ICMP ping) | `skip_host: true` (skip ping, scan directly) |
| `IPC_LOCK` (memory locking) | Works in rootless via `cap_add: IPC_LOCK` (OpenBao uses this) |
| Bind port < 1024 | `sysctl net.ipv4.ip_unprivileged_port_start=0` or rootful |

### sudo compose is not viable

`sudo podman-compose up` creates containers in root's storage, separate from the rootless user's storage (different images, networks, volumes), breaking the deployment model. Use `sudo` only for individual `podman run` commands that genuinely need privileges (like orb-agent).

---

## 11. Restart Policies After Reboot

### The problem

Docker's daemon restarts containers at boot. Podman has no daemon, so a container
comes back only if a systemd unit starts it.

### The mechanism in use

Podman ships `podman-restart.service` in two copies. Both run the same command, read
from the unit on the production OpenBao host (podman 4.9.3, Ubuntu 24.04):

```
ExecStart=/usr/bin/podman $LOGGING start --all --filter restart-policy=always
```

| Containers | Unit | Enabled how |
|------------|------|-------------|
| Rootful (`sudo podman`) | system `podman-restart.service` | Shipped enabled on the image |
| Rootless (the deploy user, or a dedicated account) | user `podman-restart.service` | Ships **disabled**. `tasks/enable-linger.yml` enables it and turns on linger so the user's systemd starts at boot |

Both units get a drop-in with `SuccessExitStatus=125`: `podman start` ends with 125 when one
container cannot start, and a failed unit takes the other containers' monitors down with it
(`docs/LESSONS.md` L-084).

Two rules follow, and `platform/tests/suite/restart_policy.rs` enforces both:

1. **Every compose service declares `restart: always`**, or `"no"` for a one-shot
   container that also carries the label `agent-cloud.one-shot: "true"`
   (`verify-service-persistence.yml` accepts `"no"` only from a labelled container that
   has exited 0, since a long-running `"no"` container can exit 0 too). On 4.9.3 the filter skips `unless-stopped`, whatever newer upstream
   documentation says. Docker honours `always` as well, so one policy serves both engines.
2. **Every composable deploy runs `tasks/enable-linger.yml`** through the shared
   `tasks/place-monorepo.yml` preamble. Lingering alone is not enough: it starts an empty
   user manager unless the user unit is enabled.

### Setting it up and proving it outside a deploy

`ensure-service-persistence.yml` applies the table above to a running service without
restarting anything, which makes it safe on the orchestrator's own host. It enables linger
plus the user unit (rootless), the system unit (rootful, `podman_rootful: true` in the
inventory) or `docker.service`. `verify-service-persistence.yml` is the read-only proof
recorded as the service deployment workflow's systemd-enablement step. Both select a service's
containers by the compose `working_dir` label (`tasks/list-service-containers.yml`); a service
still running from a directory outside the monorepo declares that directory as
`compose_working_dir`.

### Containers created under an older policy

The policy is fixed at create time, and the Ubuntu 24.04 podman (4.9.3) has no
`podman update --restart`: its man page lists only resource flags, and CI's `ubuntu-24.04`
runner rejects the flag as unknown. So a container created by a legacy compose file with
`unless-stopped` or no policy cannot be moved to `always` in place.

For a **rootful** service in that state, `ensure-service-persistence.yml` installs one unit per
service, `/etc/systemd/system/agent-cloud-boot-<service>.service`. It is a oneshot
`podman start <names>` with a graceful `ExecStop`, the shape of podman's own
`podman-restart.service`, keyed by container name. It is enabled and never started, and removed
once every container is on `always`. The container set is chosen by restart policy, never by
whether a container happens to be running. Production openbao and semaphore have run this way
since 2026-09-26. Rejected: `podman generate systemd` without `--new`, whose unit pins the
container ID in `PIDFile` (a recreate under the same name leaves it failing) and which podman
warns can hang shutdown for a container with its own restart policy. A **rootless** container
in that state is refused by name; its deploy recreates it with `always`.

The real fix is moving these services to the composable layout, whose deploys recreate every
container from the repo compose.

### Proxmox VM start at boot

Proxmox starts a guest at node boot when the guest's `onboot` flag is set: it "Specifies whether a
VM will be started during system bootup" ([qm(1)](https://pve.proxmox.com/pve-docs/qm.1.html),
`--onboot`). Each node first waits its `startall-onboot-delay`, the "Initial delay in seconds,
before starting all the Virtual Guests with on-boot enabled"
([pvenode(1)](https://pve.proxmox.com/pve-docs/pvenode.1.html)). A guest's startup `order` sets
its start order priority, and its `up` the delay before the next guest starts (qm(1), "Automatic
Start and Shutdown of Virtual Machines"). Two limits from the same section of qm(1):

- The order "can only be enforced between virtual machines running on the same host, not
  cluster-wide".
- "VMs managed by the HA stack do not follow the start on boot and boot order options
  currently."

`platform/playbooks/converge-proxmox-vm-boot.yml` (template `Converge Proxmox VM Boot (Dev)`) holds
these settings to two site-config inventory variables. `proxmox_vm_boot` lists each declared guest
with its `vmid`, `name` and `onboot`, and optionally `order` and `up`, which the converge writes into
the guest's startup setting. `proxmox_node_boot_delay` maps each node name to its
`startall-onboot-delay`. The converge reports HA-managed and undeclared guests and never changes
them, and ignores templates. Its header gives the limits, privileges and confirm flow.

A guest that starts at boot needs every volume it names, a CD included. Proxmox tries each guest
once per node boot; a guest whose CD lies on shared storage that is not ready yet stays stopped
(`docs/MISTAKES.md` 10.43). The converge therefore empties the CD drive of a declared start-at-boot
guest when the CD is on shared storage. A CD on the node's own storage stays, unless that storage is
marked shared, which counts as shared. A cloud-init drive stays too, because the guest needs it: one
on shared storage is only listed, under `cloudinit_on_shared`. A longer `startall-onboot-delay` does not replace this, because the delay
also runs while the node still waits for the cluster's votes.

A start can fail for other reasons, and Proxmox does not try again. The boot watcher does
(`platform/playbooks/files/agent-cloud-boot-watcher.py`, installed by `Deploy Proxmox Boot Watcher
(Dev)`). A systemd timer runs it every five minutes as root on the node that site-config's
`proxmox_boot_watcher_nodes` names, and it acts on every node of the cluster. It reads what Proxmox
itself recorded: a node's first `startall` task after its boot, and the start tasks since then. A guest
that was started and stopped again is left alone, because a person may have stopped it. It runs on
Proxmox and not in Semaphore, because Semaphore is itself a guest that may not have come back. It has
no second copy: while its node is off, nothing is started a second time.

The converge is not the only writer of `onboot`. Provision VM writes `onboot` from its own
per-host `vm_onboot` when it configures a VM, and checks the live value against it afterwards
(`platform/playbooks/provision-vm.yml`), so the two declarations can disagree and a Provision VM
run can overwrite the converge's value. AC-1607 tracks giving the setting one owner.

`Reboot Proxmox Node (Dev)` (`platform/playbooks/reboot-proxmox-node.yml`) reboots one node with
Ceph `noout` set around it and proves that the node rebooted and that its declared start-at-boot
guests run again. `Reboot Host (Dev)` (`platform/playbooks/reboot-host.yml`) reboots one service
host and proves it by its kernel boot id. The recovery steps after a power loss, and a planned
reboot, are in `docs/runbooks/power-outage-recovery.md`.

### The shared mark of a Proxmox storage

Each Proxmox storage has a `shared` mark. It says that every node sees the same files; it does not make
that true. When Proxmox moves a guest it copies only the disks on storages that are not marked shared
(qemu-server 9.0.16, `check_vm_disks_local` in `PVE/API2/Qemu.pm` and `scan_local_volumes` in
`PVE/QemuMigrate.pm`). A node-local directory with the mark on therefore lists no disk to copy: the guest's
settings arrive on the new node and its disk stays on the old one.

- Set the mark only on a storage that every node really reads from the same place. The network types, such as
  CephFS and NFS, are shared by nature.
- `platform/playbooks/converge-proxmox-storage-shared.yml` (template `Converge Proxmox Storage Shared Mark
  (Dev)`) holds the mark of one `dir` storage to site-config's `proxmox_storage_shared`. Before it takes the
  mark away it checks that every guest volume on the storage is on the node its guest is on. It cannot check a
  guest whose node is kept off (`proxmox_nodes_kept_off`) and offline: the dry run lists those under
  `guests_not_checked_node_kept_off`. Read that list before the real run. Do not move a guest during the real
  run: it fails when a guest moved after its disks were checked, but the new mark then stays.
- Before a move, read the disks Proxmox says it will copy: `GET /nodes/<node>/qemu/<vmid>/migrate?target=<node>`,
  field `local_disks`. An empty list for a guest with a disk on node-local storage is this fault.

### What this does not cover

- **OpenBao comes back sealed.** Production uses manual Shamir unseal, so a reboot still
  needs a human. Transit auto-unseal is the planned fix
  (`plan/development/01-secrets-credentials.md`, problem 2 and phase B2).
- **Start order within a boot unit** is the container listing's order. `podman-compose`
  v1.0.6's source passes `--requires` for `depends_on`, so for containers it created, starting
  an app also starts its database; the podman-compose version that created the production
  containers is unverified. "Started" is not "accepting connections", either: an app on no
  restart policy that exits on a refused connection is not retried, and whether Semaphore
  retries its database is unverified.
- **A live node reboot.** Whether `Reboot Proxmox Node (Dev)` completes within its timeouts is
  unverified until its first live run (the template's comment in `platform/semaphore/templates.yml`).
  See `docs/MISTAKES.md` 10.15.

---

## 12. Minimum Version Requirements

### Current state on VMs

| Component | Current Version | Target Version | Status |
|-----------|----------------|---------------|--------|
| Podman | 4.9.3 | >= 4.0 | MEETS TARGET |
| podman-compose | 1.0.6 | >= 1.3.0 | NEEDS UPGRADE |
| Docker CE (NetBox VM only) | Latest stable | Latest stable | MEETS TARGET |

### Why podman-compose >= 1.3.0

podman-compose 1.3.0 (released 2024-08-15) introduced:
- Proper enforcement of `depends_on: condition: service_healthy`
- Support for `name:` in top-level `volumes:`
- Improved `--format json` parsing
- Better handling of compose spec extensions (`x-` prefixes)

### Upgrade path

**Upgrade automation must be built before standardizing on >= 1.3.0.** See `plan/development/09-service-migrations-tooling.md` for the phased plan.

The upgrade is a pip install since podman-compose is a Python package:

```bash
pip3 install --upgrade podman-compose>=1.3.0
```

**Critical:** The platform uses `podman-compose` (Python CLI wrapper installed via pip), NOT `podman compose` (Go-based native plugin). These are different tools with different behavior. Do not install or use `podman compose`.

---

## 13. Compose Spec Feature Compatibility Matrix

| Feature | Docker Compose | podman-compose 1.0.6 | podman-compose >= 1.3.0 | Notes |
|---------|---------------|---------------------|------------------------|-------|
| `depends_on: condition: service_healthy` | Yes | IGNORED | Yes | Most critical gap |
| `depends_on: condition: service_started` | Yes | Yes | Yes | Basic ordering works |
| `depends_on: condition: service_completed_successfully` | Yes | IGNORED | Partial | Use `wait_for_completed()` |
| Top-level `volumes:` (basic) | Yes | Yes | Yes | |
| Top-level `volumes: name:` | Yes | IGNORED | Yes | Use `--project-name` instead |
| `container_name:` | Yes | Yes | Yes | Always set explicitly |
| `healthcheck:` definition | Yes | Yes | Yes | Runs but not enforced for deps |
| `restart: always` | Yes | Yes | Yes | Started at boot by `podman-restart.service` (see sec 11) |
| `restart: unless-stopped` | Yes | Yes | Yes | Parses, but podman 4.9.3's boot unit skips it. No repo compose file uses it; a legacy container that carries it (production openbao) is started by its per-service boot unit (sec 11) |
| `restart: "no"` | Yes | Yes | Yes | One-shot containers only, labelled `agent-cloud.one-shot: "true"` |
| `env_file:` (simple KEY=VALUE) | Yes | Yes | Yes | |
| `env_file:` (quoted values) | Yes | Partial | Partial | Avoid quotes |
| `environment:` | Yes | Yes | Yes | |
| YAML merge key (`<<: *anchor`) | Yes | Partial | Yes | Test before relying |
| `pull_policy: never` | Yes | Yes | Yes | For locally-built images |
| `compose pull --ignore-buildable` | Yes | No | No | Fall back to explicit list |
| `compose down` (clean removal) | Yes | Partial | Partial | May leave stale containers |
| `networks:` (basic) | Yes | Yes | Yes | |
| `networks: external: true` | Yes | Partial | Yes | |
| `cap_add:` | Yes | Yes | Yes | IPC_LOCK works rootless |
| `privileged: true` | Yes | Yes (limited) | Yes (limited) | No CAP_NET_RAW rootless |
| `--format json` output | Structured | Different schema | Different schema | Use inspect instead |
| `compose exec` | Yes | Yes | Yes | |
| `compose logs` | Yes | Yes | Yes | |
| `profiles:` | Yes | No | Partial | Avoid |
| `compose watch` | Yes | No | No | Docker-only feature |

---

## 14. Cross-Runtime Best Practices

These 10 rules keep compose files and deploy scripts working under both runtimes.

### Rule 1: Always set explicit `container_name`

Prevents underscore-vs-hyphen divergence. Every service gets a deterministic name.

### Rule 2: Never use the `name:` property on volumes

Control the volume prefix via `--project-name`. Declare volumes in the top-level section but leave them bare.

### Rule 3: Use fully qualified image references

Always include the registry domain (`docker.io/`, `ghcr.io/`); Podman's default resolution differs from Docker's.

```yaml
image: docker.io/postgres:16    # CORRECT
image: postgres:16              # INCORRECT: ambiguous registry
```

### Rule 4: Implement staged startup in deploy scripts

Never rely solely on `depends_on: service_healthy` for ordering. Explicitly start backing services, wait for health, then start app services.

### Rule 5: Use `wait_for_healthy()` or `wait_for_http()` instead of compose dependency conditions

Poll health via `$CONTAINER_ENGINE inspect` or HTTP checks -- identical across runtimes.

### Rule 6: Keep env files in simple KEY=VALUE format

No quotes, no interpolation, no trailing comments -- the lowest common denominator.

### Rule 7: Clean up stale containers after compose down

Check for leftovers after `compose down` and force-remove them; clean up orphaned pods and networks on Podman.

### Rule 8: Detect runtime via `CONTAINER_ENGINE` variable

Never hardcode `docker`/`podman`. Use `detect_runtime()` from `lib/common.sh` or accept `CONTAINER_ENGINE` from Ansible.

### Rule 9: Handle `compose pull` flag differences

Try Docker-specific flags first, fall back to explicit service names:

```bash
compose pull --ignore-buildable 2>/dev/null || \
  compose pull service1 service2 service3
```

### Rule 10: Test compose changes on both runtimes

Before merging, verify on both a Docker host (NetBox VM) and a Podman host (all other VMs). CI runs linting but does not currently test runtime behavior.

---

## Host-side Rust binaries (decided 2026-11-12)

Status: **Decided by the operator on 2026-11-12. Not built.** The build is tracked as AC-740, milestone v0.17.0. The decision is D6 in [plan 24, the Rust test platform](../development/24-rust-test-platform.md).

Some helper scripts run on a target host, not on the Semaphore controller. They reach the host in three ways today:

- **`script:`**: Ansible copies the file and runs it, as `manage-caddy-sites.yml` does with `executable: python3`.
- **stdin**: the controller reads the file and pipes it to `python3 -` on the host, so no copy is written there. `tasks/grow-root-lvm.yml` and `diagnose-o11y-grafana-auth.yml` work this way.
- **From the placed monorepo**: the host runs the file from its clone, as `deploy-agentgateway.yml` does for `check-agentgateway-rendered-image.py`.

A Rust replacement for any of these is a binary, and the binary has to reach each host architecture. A binary cannot be piped to an interpreter, so a stdin-fed helper gains a copy step. For the root-filesystem grow, that copy has to land on tmpfs, because the root may be full. The operator chose pinned release binaries:

1. CI builds static musl binaries for `x86_64-unknown-linux-musl` and `aarch64-unknown-linux-musl`.
2. The binaries are attached to the GitHub Release of the version.
3. A deploy fetches the binary for the host's architecture, verifies it against a sha256 pinned in the repository, and copies it to the host, where it runs in place of the `.py` helper.

Step 3 follows the pattern Deploy Plane uses for Plane's Compose and variables files. Those files are fetched for the pinned release, each is checked against its sha256, and neither is committed ([`AGENTS.md`](../../AGENTS.md), the "Deploy Plane" row of the Independent Workflows table).

The alternatives lost for these reasons:

- **Building on the controller** needs a Rust toolchain in the Semaphore image.
- **Building on the host** is not an option, because a target host has no Rust toolchain.
- **Keeping host-side helpers in Python** keeps a second language in the repository, and the subprocess Python tests that plan 24 retires (Phases 5 and 10).

Three questions are left open for AC-740 to settle. This decision does not answer them:

- **Which job builds the binaries and attaches them.** GitHub Releases are created by the release-version templates: `Release Version (Dev)` creates the Release of the newest release tag when it has none, and `Release Major Version (Dev)` runs the same flow for a major ([`AGENTS.md`](../../AGENTS.md), Independent Workflows table).
- **How a `(Dev)` template gets its binaries.** A `(Dev)` template runs the code of the `dev` branch ([`AGENTS.md`](../../AGENTS.md), "Using Semaphore: local vs production"). `dev` carries `vX.Y.Z-dev.N` tags, and plan 20 keeps a GitHub Release per `main` version ([`20-semantic-versioning.md`](../development/20-semantic-versioning.md), "Where the version lives").
- **Where the sha256 pins live.**

Plan 24 Phase 9 ports the host-side Python under this decision.

---

## Appendix: Compose File Naming Convention

The codebase uses two naming patterns for compose files:

| Pattern | Used By | Reason |
|---------|---------|--------|
| `compose.yml` | OpenBao, Semaphore, Caddy, Postiz | Modern compose spec default filename |
| `docker-compose.yml` | NetBox | Legacy filename; NetBox's compose wrapper uses explicit `-f docker-compose.yml` |

Both are valid; new services use `compose.yml`. The `compose()` wrapper in `lib/common.sh` defaults to `compose.yml`; the NetBox-specific wrapper overrides this.

## Appendix: Runtime Decision Flowchart

```mermaid
flowchart TD
    NEED{"Does the service need<br/>CAP_NET_RAW or host networking?"}
    NEED -->|"Yes"| STANDALONE["Run outside compose:<br/>sudo CONTAINER_ENGINE run --privileged --net=host"]
    NEED -->|"No"| COMPOSE_Q{"Is the service NetBox<br/>(or its Diode pipeline)?"}
    COMPOSE_Q -->|"Yes"| DOCKER_RT["Use Docker CE<br/>container_engine: docker"]
    COMPOSE_Q -->|"No"| PODMAN_RT["Use Podman + podman-compose<br/>container_engine: podman"]
    PODMAN_RT --> VERSION_Q{"podman-compose version?"}
    VERSION_Q -->|">= 1.3.0"| FULL["Full compose spec support<br/>depends_on + healthchecks enforced"]
    VERSION_Q -->|"< 1.3.0 (1.0.6)"| LIMITED["Limited support<br/>deploy scripts must handle health waits"]
```

## Appendix: References

- [podman-compose GitHub repository](https://github.com/containers/podman-compose)
- [podman-compose man page](https://docs.podman.io/en/latest/markdown/podman-compose.1.html)
- [Docker Compose specification](https://docs.docker.com/compose/compose-file/)
- [Podman networking (netavark)](https://docs.podman.io/en/latest/markdown/podman-network.1.html)
- [Compose spec depends_on reference](https://docs.docker.com/compose/how-tos/startup-order/)
