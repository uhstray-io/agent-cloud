# OPA — architecture (how AI agents interact with it)

OPA is the **cross-service authorization decision point** of the Guardrail
Layer: OpenBao answers "here are your credentials," OPA answers "are you allowed
to do this?", Kyverno (k8s only) answers "is this resource compliant?". No
overlap — OPA never stores secrets or executes actions; it returns decisions.

## Query contract

Agents query OPA over HTTP before executing a service action. That check binds only the agent
that asks: Semaphore itself never asks OPA, so a launch is not gated by OPA unless its launcher
is (since 2026-10-31 skynet holds no launch rights; the planned launch gate asks OPA server-side,
change `skynet-launch-containment`):

```text
POST http://opa:8181/v1/data/agentcloud/decision
{ "input": { "agent": "infra-agent", "action": "read", "service": "netbox",
             "template_name": "...", "human_approved": false } }
->
{ "result": { "allowed": true, "agent": "...", "service": "...",
              "action": "...", "reason": "allowed by agent policy" } }
```

The authorization policy (`policies/system/authz.rego`, see below) refuses every other
path to a caller, `/v1/data/agentcloud/allow` included, so the decision document is the only
way a caller reads the answer. Static permissions live in
`policies/agentcloud/data.json` (per-agent action catalogs, destructive-template
list); dynamic context (`human_approved`, `template_name`, counts, time) is
supplied per-query in `input` — never stored in OPA.

## Production specifics

Production OPA was deployed on 2026-10-29 (Semaphore task 10380); its checklist and evidence are in
`plan/development/03-guardrails-governance.md`, under "Production deployment".

- **Own VM**, host `opa` in `opa_svc`. OPA publishes 8281 on the VM's LAN address only.
- **Server TLS** comes from the step-ca leaf `opa-server`. Callers verify it as
  `opa.<dns_site>.<dns_zone>` against the internal CA, at
  `https://opa.<dns_site>.<dns_zone>:8281`. `compose.tls.yml` mounts `./certs`, runs the
  image's uid 1000 under userns keep-id, and passes the TLS flags.
- **Renewal needs no restart.** OPA re-reads the certificate every 30 s
  (`--tls-cert-refresh-period`), so renewal declares reload `none`, then proves the served
  serial.
- **Access control is the host firewall plus the authorization policy.** OPA has no login.
  Port 8281 is admitted only from its callers' inventory groups (`firewall_allow_groups`), and
  `--authorization=basic` asks `system.authz` about every request: the decision POST (with no
  query parameters) and `GET /health` are answered, and every other request gets 401
  `unauthorized`. So an admitted caller can ask for decisions and health, and nothing else (no
  data reads, no queries, no metrics, no writes). The decision must carry no parameters because
  `?explain=full` returns the whole evaluation trace (76 KB of policy and data for one request,
  measured on `opa:1.0.0-static`). The diagnostic listener (8282, never published) is covered by
  the same policy: `/metrics` and the data paths answer 401 there too (measured 2026-10-31).
- **The running policy is read-only.** OPA loads `/policies` as a bundle (`--bundle`), so it
  refuses every `PUT`/`PATCH`/`DELETE` on `/v1/data` and `/v1/policies`. The authorization policy
  refuses those writes first, with 401, so the bundle's 400 answers only if the authorization
  policy is not loaded. Before 2026-10-31 nothing refused them: an admitted caller could rewrite
  the catalog or the Rego (`docs/MISTAKES.md` 10.33). The deploy's verify sends one refused write
  and one refused data read, both 401, to prove it.
- **No Caddy route and no public DNS.** Until internal DNS is authoritative, each caller
  maps the name to the VM's address itself.

## Local-dev specifics

- Reached by agents + the control plane as `opa:8181` on the `local-dev`
  network; published to `127.0.0.1:8281` for host diagnostics + smoke checks
  (the host port defaults to `OPA_PORT=8281`).
- **No OPA credentials.** The listener has no login: it is internal-only, returns decisions
  not secrets, and the authorization policy limits every caller to the decision POST and
  `/health` (the same as production). Phase 2 adds per-agent bearer tokens (OpenBao). Phase 3
  ships decision logs to Loki via stdout.
- Policies are mounted read-only from `./policies` and loaded as a bundle, with the same
  authorization policy as production (writes and data reads refused, as in production). OPA
  reads them only at startup, so a change is applied by redeploy: deploy.sh hashes the policy
  tree (`compose_up_if_changed policies`) and recreates OPA when it differs from what the
  running container started with. Rego is tested with `opa test --bundle /policies`, which reads
  the files on disk, not the running server.
- Local-dev also routes `opa.agent-cloud.test` through Caddy
  (`platform/inventory/local-dev.yml.example`, the `caddy_routes` OPA entry) so a
  caller such as skynet can verify a step-ca certificate. That route is a plain proxy
  that adds server authentication only, with no edge gate. Agents on the `local-dev`
  network still reach `opa:8181` directly.
- **Intentionally excluded from Authentik SSO.** OPA is a machine API, not a
  human-login surface — there is no forward_auth/OIDC gate (unlike NetBox/
  OpenBao, which are browser-facing). Authorization for OPA is per-agent
  bearer tokens from OpenBao (Phase 2), not an IdP login. Documented here so the
  "no SSO" state reads as a decision, not an oversight (AUTH-SSO-DEPLOYMENT.md).

## Policy modules

- `system/authz.rego` — the authorization policy for OPA's own HTTP API (`--authorization=basic`,
  `data.system.authz.allow`). Deny by default; exactly two requests are allowed: the decision POST
  (`/v1/data/agentcloud/decision`) and `GET /health`. `system/authz_test.rego` has one allowed and
  one denied case for each request the API serves or must refuse. Adding a third allowed request
  widens what every admitted caller can reach, so it is a reviewed change to this file.
- `agentcloud/agent_actions.rego` — per-agent action authorization; `deny` (e.g.
  destructive Semaphore templates without `human_approved`) takes precedence
  over `allow`. It also refuses, for every agent, a Semaphore launch whose `settings` set `mail_test_send` to anything but a false spelling, so that only an operator's own launch may ask a deploy for a production test mail.
- `agentcloud/workflow_agents_test.rego` — tests for the service-deployment workflow agents.
- `agentcloud/ledger_rules_test.rego` — tests for the ledger rules (below).

### Workflow agents (service-deployment workflow)

`infra-agent`, `security-agent`, `o11y-agent`, `service-agent` and `network-agent` (2026-10-04: the edge-dns step, the only role allowed `Apply Cloudflare Tofu`) are **role-scoped**: each
declares `allowed_templates` (and `service-agent` a closed `service_deploy_templates` list of
application-service deploys, never the foundation), which must equal the
templates the step registry (`platform/workflows/service-onboarding/registry.yml`) assigns
it; `platform/tests/test_workflow_registry.py` fails when they drift. For a role-scoped
agent, `run_task` is denied when the template is not its own, when the branch is `main`
(`git_branch`, missing means main) and `step_reviewed` is not true, and when an attached
reasoning-step `proposal` fails a content rule: a firewall proposal must keep SSH from
`context.controller_cidr` and allow SSH only from `context.ssh_cidrs`; a service proposal may
not name a destructive template and must fit `context.tier_bounds`. Missing context fails
closed. `reason` lists every denial, joined with `; `.

### Ledger rules (`docs/MISTAKES.md` §7)

Three rules carry ledger entries as authorisation decisions. Tests:
`agentcloud/ledger_rules_test.rego`, which tests each field absent, blank and of the wrong
type (§8.4). No agent is granted `write_secret` or an `update_*` action in `data.json` today,
so these rules decide nothing until a grant lands; the tests add the grant with `with`.

| Rule | Applies to | Input fields | Denied when |
|---|---|---|---|
| Agent branch (§1.9) | `service: semaphore`, `action: run_task`, any agent, approved or not | `git_branch` (string; absent means `main`) | present and not exactly one of `catalog.semaphore.launch_branches` (`main`, `dev`): a feature branch, `null`, blank, padded, wrong case or non-string |
| `no-probe-writes` (§3.1) | `action: write_secret`, any service, unless approved | `payload_markers` (array of strings; `[]` = scanned, nothing matched) | absent, `null` or not an array; an entry that is not a non-blank string or not in `catalog.placeholder_markers`; an entry matching a marker (case- and whitespace-insensitive) |
| `no-undeclared-shared-mutation` (§3.2) | `service: semaphore`, `action` `update_key` / `update_inventory` / `update_repository`, unless approved | `target` (string: the record name) | `target` is not an exact entry in `catalog.semaphore.declared_objects.<kind>` (`key`, `inventory`, `repository`); absent, blank and non-string targets included |

`payload_markers` carries the names of the markers the caller's own scan matched, never a
value: the credential does not leave the runner. The rule catches carelessness, not a
probe value that looks like a real credential.

`declared_objects` lists what the repo declares: the two repository records in
`platform/semaphore/repositories.yml`, and the `production` inventory record, whose content
`platform/semaphore/sync-inventory.yml` pushes from the committed inventory. No key-store
entry is declared, so mutating one needs a human. Nothing yet checks the repository list
against `repositories.yml`.

`human_approved` counts as approval only when it is the boolean `true`. A string such as
`"true"` or `"false"`, or a number, is not approval. This applies to the destructive-template
rule as well.

Proposal JSON Schemas are NOT in `policies/`: OPA loads every JSON file under it as data,
and schema files there fail `opa check` with `merge error`. They live beside the registry.
CI runs `opa check --strict` and `opa test` on this tree.

Full design + phased rollout: `plan/development/03-guardrails-governance.md`.
