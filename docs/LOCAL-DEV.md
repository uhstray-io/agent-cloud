# Local Development

Laptop-resident agent-cloud per `plan/development/00-foundation-local-dev.md`:
**make bootstraps, Semaphore operates.** The bootstrap stands up a local
control plane; supported service profiles use local Semaphore templates and
OpenBao AppRole injection. Fixture seeds use `LOCAL_FAKE_`, while generated local
credentials are real local secrets. Do not import production service credentials.
The legacy NetBox app-only helper bypasses Semaphore and is not proof of the full
production discovery path.

## Quickstart

```bash
brew bundle                                  # toolchain (Brewfile; podman-compose + jq required)
```

The podman machine must be rootful. The bootstrap mounts the VM's rootful engine socket into the local Semaphore container (see **Engine split** and the *Engine socket* note under *Known facts & decisions discovered in bootstrap bring-up*, below), and on a rootless machine that mount is refused, so the Semaphore container does not start. Set the machine up before the `podman machine start` below:

- New machine: `podman machine init --rootful`.
- Existing machine: `podman machine stop`, then `podman machine set --rootful`.

```bash
podman machine start                         # if not already running
make local-bootstrap                         # secure foundation + local Semaphore
make local-dns-resolver                      # Mac resolver (sudo)
make local-tls-trust                         # local CA trust (sudo)
```

`make local-all` attempts a fixed subset after bootstrap: the Mailpit mail
catcher, o11y, OPA, ERPNext, the legacy direct NetBox app helper, then Mac
DNS/TLS wiring.
It does not deploy the full service catalog. Use
`make local-deploy-<service>` for supported Semaphore profiles and
`make local-validate` for current checks. NetBox production discovery is the
current validation target; local Docker setup for NetBox is not established.

dns/step-ca/caddy/authentik are no longer separate bring-up steps — genesis owns them.

`make local-deploy-dns` is the **reference working deploy** — it runs entirely
through the local Semaphore, renders the zone + config from inventory vars,
starts hickory-dns, and verifies resolution with `dig` (wildcard answer +
forwarded external name). `make local-dns` does that *and* wires the host
resolver in one step.

### Host name resolution is repeatable, not a one-off

Two things make `*.<zone>` resolve **natively** on the Mac (so `curl
http://openbao.<zone>:8200` works without `--resolve`), and both are
idempotent — safe to re-run on any machine, any time:

1. **`make local-dns-resolver`** writes `/etc/resolver/<zone>` →
   `127.0.0.1:5300`. It reads the zone/port from the inventory, **no-ops when
   the file is already correct** (no needless sudo), accepts `--yes` /
   `ASSUME_YES=1` for scripting, warns if local DNS isn't up yet, and verifies
   the system resolver afterward via `dscacheutil`.
2. **`REFRESH=1 make local-init`** regenerates the gitignored working inventory
   from the committed example. Plain `make local-init` *warns* when the example
   has gained a service group your working copy lacks (e.g. `dns_svc`) — that
   drift is why a resolver run can't find the zone — and points you here.

**Why this needs sudo and can't go through Semaphore:** `/etc/resolver` is a
macOS *host* file outside the podman VM. Semaphore runs in a container in the
VM and can't touch it, so resolver wiring is a *host-bootstrap* step (make's
job, like `brew bundle`) — the sudo is intrinsic, not a gap. Once written, the
file persists across reboots; the DNS container restarts itself and re-publishes
`5300`, so resolution keeps working without re-running anything.

**Teardown:** `make local-clean` leaves `/etc/resolver/<zone>` in place (it
needs sudo to remove). Drop it with `sudo rm /etc/resolver/<zone>` if you stop
using local DNS, or it will add a failed lookup for that zone once DNS is gone.

This DNS path is for **Mac-host / developer** access. Container-to-container
traffic uses podman's own network DNS (`local-openbao:8200` on the `local-dev`
network) — containers don't query hickory and don't need to.

The bootstrap is idempotent (safe after a podman-machine reset) and provisions:

1. **OpenBao** (persistent file backend, `127.0.0.1:8200`) — AppRole auth, `local-semaphore`
   policy + role, `LOCAL_FAKE_` seed secrets for local service groups
2. **Semaphore** (`127.0.0.1:3000`, single container, SQLite) — admin
   `localadmin` / `LOCAL_FAKE_semaphore_admin`, **API token created
   automatically**, project/key/repository/inventory/environment provisioned
3. **Templates-as-code** — `setup-templates.yml` registers the full shared
   catalog plus `templates-local.yml` against the local instance
4. **Engine + working-tree + shared-deploy wiring** — three mounts make the
   socket model work: the VM's rootful podman socket (deploys drive the real
   engine), the **repo working tree** at `/workspace/agent-cloud` (the
   Semaphore repository is a local path, so tasks run your *uncommitted*
   changes), and a **shared deploy dir** `/var/lib/agent-cloud-deploy` mounted
   at the *same absolute path* in the container and on the VM (see "host
   bind-mounts" below). The last bootstrap's checkout wins: bootstrapping from
   another worktree recreates Semaphore once (the data volume and its key are
   kept), and a Semaphore task in flight is killed.

State lands in `~/.agent-cloud-local/credentials.env` (0600, outside the repo).

## Driving the local Semaphore

Use the existing worktree-bound dispatcher instead of hand-building task requests:

```bash
./scripts/local-dev.sh run check-secrets '{"target_service":"honcho_svc"}'
make local-deploy-erpnext
make local-validate
```

It resolves the registered template by playbook name, passes explicit extra vars,
waits for completion and returns the task result. Operator state lives outside
the repository; do not print or copy its credential file into documentation.

Four facts that have each cost a session (`docs/MISTAKES.md` 4.10, 10.9):

- **Credentials.** Every `scripts/local-dev.sh` subcommand that talks to local
  Semaphore (`deploy`, `clean-deploy`, `validate`, `run`, `output`, `templates`), and
  so every `make local-*` target built on them, loads the local token from
  `~/.agent-cloud-local/credentials.env` (written by `make local-bootstrap`). Nothing else authenticates to the local
  instance. `site-config/secrets/semaphore/semaphore_api_token.txt` is the
  **production** controller's token: local Semaphore answers it with HTTP 401.
- **Check mode.** `DRY_RUN=1 ./scripts/local-dev.sh run <playbook>` launches the task
  in Ansible check mode (the task's `params.dry_run`). Run it first, then again
  without `DRY_RUN` for the real run.
- **Which code runs.** `(Local)` templates are bound to the `agent-cloud worktree`
  repository record: a read-only mount of THIS checkout that Semaphore runs in
  place, with no clone (`bootstrap-local-dev.yml`). A `(Local)` task, a scheduled
  one included, runs this checkout's files as they are, uncommitted edits too. It
  does not run a branch you are editing in another worktree. The local catalog also
  holds the shared templates (no suffix) and their `(Dev)` copies. Those stay bound
  to their GitHub records, `main` and `dev`, and so do their schedules: a scheduled
  shared template (for example `Collect Service Conformance (Dev)`, which is bound to
  the `dev` record and sits beside its `(Local)` twin) validates `dev`, not your
  working tree. `run` picks the worktree-bound
  template. When a playbook has none, it falls back to a repository-bound one and
  prints a `WARN`, and that run executes the record's branch, not your working tree.
- **Reading a task.** `run` prints the last 40 lines. `./scripts/local-dev.sh output
  <task-id>` prints the whole log with the same state file.

```bash
DRY_RUN=1 ./scripts/local-dev.sh run collect-service-conformance   # check mode first
./scripts/local-dev.sh run collect-service-conformance             # then the real run
./scripts/local-dev.sh output 1907                                  # whole log of one task
```

Never read a credential file into an interpreter that takes its program on stdin
(`python3 - <<'EOF' ... < token-file`): the redirect replaces the heredoc, the
interpreter parses the token as code, and its syntax error prints the token
(MISTAKES 4.10, twice in one day). Production launches go through
`scripts/semaphore-launch.py` (a script file, the token on stdin, HTTPS only). See
"Using Semaphore" in `AGENTS.md`.

### Stopping an idle service (and getting it back)

Keep only the services the current work needs running. To free one service's memory
without losing its state:

```bash
make local-service-down SERVICE=erpnext_svc     # SERVICE is the inventory group
make local-deploy-erpnext                        # bring it back: its normal Deploy
```

`make local-service-down` runs the `Stop Local Service` template
(`platform/playbooks/stop-local-service.yml`). It runs `<engine> stop` on the service's
running containers, found by the compose working-directory label (the selector Verify
Service Persistence uses), plus any names in the host var `stop_extra_containers` for a
container compose did not create (NetBox's `netbox-orb-agent`). It never removes a
container, image or volume, never runs `compose down`, and never changes a restart
policy. A re-run changes nothing; `DRY_RUN=1 ./scripts/local-dev.sh run stop-local-service
'{"target_service":"erpnext_svc"}'` lists what it would stop.

- **Local only.** Every host of the group must be named `<name>-local`; any other host is
  refused before an engine call. There is no production variant: stopping a production
  service is an outage.
- **Restarting.** Run the service's own Deploy (`make local-deploy-<service>`). What it
  does with a stopped container depends on that service's `deploy.sh`:
  - authentik, honcho and o11y use `compose_up_if_changed`, where a
    not-running container is the reason "container not running" (`lib/common.sh`
    `_compose_recreate_reason`), so the project is recreated. agentgateway has its own
    copy of that comparison, and caddy runs `compose up -d --force-recreate` every time.
  - dns, step-ca, opa, erpnext, netbox and postiz (and the other services
    whose `deploy.sh` runs plain `compose up -d`) depend on `compose up -d` starting an
    existing stopped container. unverified: that podman-compose does that. The local
    Semaphore installs podman-compose with an unpinned `pip3 install podman-compose`
    when its image lacks it (`bootstrap-local-dev.yml`), so the version is not recorded
    in the repo.
  - **Extra containers are not restarted by the service's Deploy.** `netbox-orb-agent`
    was never part of the compose project; it comes back through `Deploy Orb Agent
    (Local)`, or at the next machine boot. The playbook's report names the containers
    whenever `stop_extra_containers` is set.
- **Known ceiling.** The containers keep `restart: always`. Per podman-run(1), a policy
  does not take effect after `podman stop`, but `always` is restarted after a machine
  reboot by `podman-restart.service` even if the user stopped it. After a reboot, run
  `make local-service-down` again. (Not verified for a Docker engine.)
- **Both inventories declare the extras.** The local Semaphore runs with the inventory
  `bootstrap-local-dev.yml` generates (`_inv_ini`), not `platform/inventory/local-dev.yml`,
  so `stop_extra_containers` for `netbox-local` is declared in both. An
  existing local Semaphore picks it up when `make local-bootstrap` re-runs its
  "Create or update local inventory" step. That step registers Ansible's `--export`
  YAML of the rendered INI as a `static-yaml` record with a literal
  `all.vars.openbao_addr`, because the seed templates' address check reads that
  address from the inventory file.

**Stopping the foundation.** `make local-service-down` cannot stop the genesis foundation:
the local Semaphore cannot stop itself, and the foundation is genesis-managed, not
Semaphore-deployed. `make local-foundation-down` runs `podman stop` on `local-semaphore`,
the four `authentik-*` containers, `caddy`, `step-ca`, `dns` and `local-openbao`, in
reverse genesis order. It never removes a container, image or volume (unlike
`make local-clean`), skips a container that is absent or already stopped, and ends by
listing any foundation container still running. Bring everything back with
`make local-bootstrap`: OpenBao's file backend persists and it auto-unseals, a stopped
`local-openbao` / `local-semaphore` is started, and a stopped authentik or caddy project is
recreated over its kept volumes.

The `make` targets (`local-init`, `local-bootstrap`, `local-deploy-<service>`,
`local-service-down`, `local-foundation-down`, `local-validate`, `local-clean`, `promote`) wrap this flow via
`scripts/local-dev.sh`, which also enforces the local-only guard (refuses
non-local inventories and non-local `openbao_addr`).

## Local port reference

Inventory and compose declarations own these values; this table is not a live
health inventory. Check the rendered configuration for the selected environment.

| Service | Local port | Notes |
|---|---|---|
| OpenBao (persistent) | 127.0.0.1:8200 | containers reach it at `http://local-openbao:8200` on the `local-dev` network |
| Semaphore | 127.0.0.1:3000 | prod-typical port; Mac-side port is `local_semaphore_port` in the working inventory |
| NetBox | 127.0.0.1:8000 | App-only Podman helper exists; no current local Docker validation. Do not feed containers directly into IPAM as VMs |
| Postiz (P2) | 127.0.0.1:5001 | shifted — macOS AirPlay Receiver squats :5000 |
| hickory-dns | 127.0.0.1:5300 | declared profile; authoritative for `*.agent-cloud.test`; udp+tcp → :53 in-container; `make local-dns-resolver` points `/etc/resolver/<zone>` here |
| step-ca | 127.0.0.1:9000 | declared profile; internal CA (stable root in `step-ca-data`); Caddy reaches `step-ca:9000` on `local-dev`; issues the `*.agent-cloud.test` wildcard. `make local-deploy-step-ca` |
| Caddy | 127.0.0.1:8088 / 8443 | declared profile; serves the step-ca `*.agent-cloud.test` wildcard, reverse-proxies the control plane by name. `:8443` by default; `make local-https` adds a persistent root forwarder for clean port-free `https://semaphore.agent-cloud.test` (443→8443, 80→8088) |
| Authentik | 127.0.0.1:9300 | declared profile; central IdP/SSO (server+worker+Postgres+Redis). Container `:9000` (step-ca owns host `:9000` → debug maps to `:9300`); Caddy reaches `authentik-server:9000` on `local-dev`. `make local-deploy-authentik`. Gates Grafana (OIDC) + NetBox (forward_auth) — see SSO section below |
| ERPNext (P4) | 127.0.0.1:8080 | frontend; slim tier |
| OPA | 127.0.0.1:8281 | declared profile; Guardrail-layer policy engine. Agents/control-plane reach it as `opa:8181` on local-dev; host diagnostics on 8281. Policy-as-code in `policies/`; `make local-deploy-opa`. Phase 1 unauthenticated (returns decisions, not secrets) |
| o11y | 3002 / 9090 / 3100 | declared profile; grafana / prometheus / loki / alloy. Grafana behind Caddy at `grafana.agent-cloud.test` with Authentik OIDC. `make local-deploy-o11y` |
| Mailpit | 127.0.0.1:1025 / 8025 | SMTP on 1025, web UI and API on 8025. Containers on `local-dev` send to `mailpit:1025` and call `http://mailpit:8025`. Accepts any message and any AUTH credential. Web UI behind Caddy at `mailpit.agent-cloud.test`, with no login gate. `make local-deploy-mailpit`; see *Mail catcher (Mailpit)* below |

## Engine split

The local control plane uses Podman, with the VM's **rootful** engine socket
mounted into Semaphore. Production defaults to rootless Podman for most services;
NetBox's full-stack path defaults to Docker, while a separate local app-only
Podman script exists. Neither app-only success nor the engine override validates
the production privileged-discovery path.

## Known facts & decisions discovered in bootstrap bring-up

- **Semaphore image pin:** `semaphoreui/semaphore:v2.19.11` (the plain tag, the
  one production runs). The v2.19 beta (`latest` at the time) **and** the `bolt`
  dialect both panicked (`unknown store type`, pro Terraform-store factory) —
  the supported embedded store is **SQLite**; v2.19.11 starts on it. Before
  2026-10-12 the pin was `v2.18.12-ansible2.16.5`.
  A changed pin is applied by re-running `make local-bootstrap`: it recreates the
  controller when the image differs and keeps the data volume, so a newer binary
  migrates the SQLite store forward.
- Semaphore auto-installs `collections/requirements.yml` from the cloned repo
  per task; the bootstrap additionally installs `hvac` +
  `community.hashi_vault` in the container for `hashi_vault` lookups.
- Templates API (≥ v2.18) requires integer ids — `setup-templates.yml`
  serializes its body inside Jinja (`to_json`) to keep native types.
- `no_log: true` belongs on credential-bearing steps. It is appropriate for
  secret fetches; health checks and sanitized result summaries should stay visible.
- **Working-tree repository:** the Semaphore repository's `git_url` is the
  absolute path `/workspace/agent-cloud` (the bind-mounted working tree) — a
  URL would make every task silently test GitHub `main` instead of your
  uncommitted changes. Local-mode plays **copy** the workspace with
  `tar --exclude .git` (not `git clone`, which only sees committed state; not
  `cp -a`, which fails trying to preserve the host-uid ownership of the
  virtiofs mount).
- **Engine socket:** `/run/podman/podman.sock` (VM, rootful) is mounted into
  the Semaphore container with `--security-opt label=disable` — the podman
  machine VM enforces SELinux, which otherwise denies the cross-container
  socket even to root. `CONTAINER_HOST` in the Semaphore environment points
  podman/podman-compose at it.
- **Host bind-mounts (config files) need a same-path shared dir.** podman-compose
  runs *inside* the Semaphore container, but a `./config`-style bind-mount source
  is resolved on the **VM engine**, which can't see the container's private
  filesystem (`statfs ... no such file or directory`). Fix: `/var/lib/agent-cloud-deploy`
  is mounted into Semaphore at the *same absolute path* it has on the VM, and
  local-mode deploys copy the working tree there (not `~/agent-cloud`) — so the
  compose project dir is identical on both sides and host mounts resolve. The DNS
  service is the first to need this (its zone files); services using only named
  volumes + `env_file` don't. Containers reading those mounts also need
  `security_opt: [label=disable]` (SELinux) — in `compose.local.yml`, never prod.
- **`ansible_user` must be defined in local inventories** even with
  `ansible_connection=local`: playbook defaults like
  `local_monorepo_dir | default('/home/' ~ ansible_user)` fail on undefined
  `ansible_user` *even when the left side is set* — Jinja evaluates filter
  arguments eagerly.
- **Cert warning (`NET::ERR_CERT_AUTHORITY_INVALID`) → `make local-tls-trust`.**
  Caddy serves `*.agent-cloud.test` from a step-ca-minted wildcard leaf (when
  `caddy_tls_cert` is set; else it falls back to Caddy's own internal CA).
  `make local-tls-trust` (sudo, idempotent) extracts the internal-CA root —
  step-ca's STABLE shared root (`/home/step/certs/root_ca.crt`) when step-ca is
  up, else Caddy's local root (`/data/caddy/pki/authorities/local/root.crt`) —
  and trusts it in the macOS System keychain by fingerprint (root CNs are
  year-stamped + rotate, so trust/untrust key on the SHA-1, not the name).
  `make local-tls-untrust` reverses it. The step-ca root is stable across Caddy
  redeploys; only a `step-ca-data` volume wipe ⇒ new root ⇒ re-run.
  Plan: `LOCAL-DEV-TLS-TRUST.md`.
- **Clean `:443` needs a privileged forwarder.** macOS requires root to bind
  ports <1024 and has no `ip_unprivileged_port_start` equivalent; podman-machine's
  forwarder (gvproxy) is non-root, so local Caddy can only publish `8443`/`8088`.
  `make local-https` installs a persistent root LaunchDaemon (`socat`) that
  forwards `443→8443` + `80→8088` — the one privileged hop for port-free URLs,
  idempotent + reboot-persistent. Default (`:8443`) needs none of it.

## SSO (Authentik)

Authentik is the central IdP. The local configuration declares these integrations:

- **Grafana — OIDC.** Grafana's `generic_oauth` redirects to Authentik; the login page shows an **Authentik** button.
- **NetBox + OpenBao — forward_auth.** Caddy authenticates each request against Authentik's embedded outpost and injects `X-authentik-*` identity headers. NetBox trusts them via `REMOTE_AUTH_*`; for OpenBao it is an edge gate in addition to OpenBao's native OIDC login. Do not equate reaching the UI with authenticating to the vault. The internal control-plane path to OpenBao (`local-openbao:8200`) is **ungated**, so Semaphore/Ansible are unaffected.

**Admission and application authorization are separate.** The rendered
`zz-sso-bindings.yaml.j2` policy admits Authentik superusers and members of
`platform-admins`, `platform-developers`, or `platform-business` to **member-tier**
apps. `platform-user` alone is denied. The `openbao-oidc` app is **admin-tier**:
only Authentik superusers or `platform-admins` pass its native-login gate.

The following expectations describe the checked-in local integrations, assuming
fresh accounts with no additional group memberships or application grants. They
are not live validation results:

| Identity | Grafana OIDC | NetBox local header auth | OpenBao UI / native OIDC |
|---|---|---|---|
| `platform-admins` | Org Admin | superuser + staff | reach UI / `platform-admin` policy |
| `platform-developers` | Editor | view-only via the helper's declared ObjectPermission | reach UI / native login denied |
| `platform-business` | Viewer | passes edge gate; no object permissions granted by this helper | reach UI / native login denied |
| `platform-user` only | denied at IdP | denied at edge | denied at edge / native login denied |
| Authentik superuser `akadmin`, without an allowed group | passes IdP, rejected by Grafana's allowed-groups check | passes edge; no NetBox superuser/staff or object grants from these declarations | reach UI / `platform-admin` policy |

Grafana independently checks its `groups` claim against `ALLOWED_GROUPS` and maps
admins/developers/business to Admin/Editor/Viewer. Authentik superuser status is
not a substitute for that claim. NetBox's local overlay maps only
`platform-admins` to superuser/staff; the legacy helper grants view permissions to
`platform-developers`. Existing NetBox permissions may change observed access.
OpenBao's local OIDC role grants `platform-admin` to every successful native
login, making the separate admin-tier IdP gate essential.

Sources: [SSO policy template](../platform/services/authentik/deployment/templates/zz-sso-bindings.yaml.j2),
[app catalog](../platform/services/authentik/deployment/app-catalog.yml),
[Grafana env template](../platform/services/o11y/deployment/templates/env.j2),
[NetBox auth overlay](../platform/services/netbox/deployment/docker-compose.local-auth.yml),
[legacy permission helper](../scripts/local-netbox-up.sh), and
[OpenBao genesis configuration](../platform/playbooks/bootstrap-local-dev.yml).
Declare users and memberships in inventory and apply the Authentik blueprints
through the deployment workflow.

**Deploy order** (each idempotent, through local Semaphore): `make local-deploy-authentik` → `local-deploy-caddy` (renders forward_auth routes) → `local-deploy-o11y` (Grafana OIDC). `make local-smoke` checks the configured gates. The separate `make local-netbox` helper is a legacy direct app-tier path, not a Semaphore-orchestrated production-discovery validation.

**Browser verification** (for configured integrations, after DNS/TLS wiring):

1. Declare test identities for the four groups above through inventory/blueprints;
   use isolated browser sessions to prevent an existing login masking admission.
2. Check both admission and effective application permissions against the table,
   including business access to Grafana and denial of business/developer native
   OpenBao login. Record any pre-existing application grants separately.
3. Test `akadmin` separately against each of these integrations. Expect Grafana's
   group rejection, no group-derived NetBox elevation, and OpenBao native admin
   access under the current local declaration. Do not infer access to other apps
   from these results; consult each enabled app's policy and role mapping.

NetBox checks apply only if that legacy local app profile is configured; they do
not establish production discovery readiness.

## Mail catcher (Mailpit)

Mailpit is a local-dev mail catcher. It keeps the mail that local-dev services send, and a developer reads it in a web UI or through its API. With `smtp_host` set, Authentik (its recovery and enrollment mail included), Plane and Grafana send their mail to it; Grafana's alert email receiver mails `o11y_alert_email`. **Local only:** it accepts every message and every AUTH credential, so nothing in production may point at it. The deploy playbook (`platform/playbooks/deploy-mailpit.yml`) refuses any host not named `<name>-local`, and any connection that is not local, before it places the repo.

Services on the `local-dev` network send SMTP to `mailpit:1025` (plain SMTP, no TLS) and reach the API at `http://mailpit:8025`. The published host ports bind loopback only: `127.0.0.1:1025` for SMTP and `127.0.0.1:8025` for the web UI and API. Caddy also routes the web UI at `mailpit.agent-cloud.test`, with no login gate in front of it.

Deploy it with `make local-deploy-mailpit`, or with the `Deploy mailpit (Local)` template in the local Semaphore. The deploy recreates the container when its compose files, `.env` or image change, when the container is not running, or when the extra var `deploy_force_recreate` is `true` (in any case) (for example `./scripts/local-dev.sh run deploy-mailpit.yml '{"deploy_force_recreate":"true"}'`). The play then checks that `/api/v1/info` answers 200 and that the SMTP port accepts a connection. The service's own notes are in `platform/services/mailpit/deployment/README.md`.

`make local-bootstrap` does not deploy Mailpit; `make local-up` deploys it right after the bootstrap and before o11y. Other paths that run Deploy o11y or Deploy Plane on a fresh stack, such as `make local-deploy-o11y` alone, need `make local-deploy-mailpit` first: on a local-dev inventory with `smtp_host` set, their real runs send a test mail and fail when it does not reach the catcher. Deploy Authentik skips its own mail proof on the workstation-direct genesis path; `make local-up` does not run Deploy Authentik again, so run Deploy Authentik (Local) once Mailpit is up to prove it.

To check a message, a playbook that sends mail includes `platform/playbooks/tasks/assert-mail-captured.yml` with three required inputs: `mail_captured_api_url` (for example `http://mailpit:8025`), `mail_captured_recipient` and `mail_captured_subject`, and an optional `mail_captured_since`. The task polls until a message to that address whose subject contains that text appears, then asserts. A message an earlier run left in the catcher would also match, so scope the check to its own run with a recipient made for that run (the catcher accepts any recipient), or a per-run marker in `mail_captured_subject`. `mail_captured_since` (`YYYY-MM-DDTHH:MM:SSZ`) is only a second condition: on its own it lets through a message stored earlier in the same second. Pass these inputs, `mail_captured_since` included when you set it, as include vars or play vars; the task refuses them as extra vars. The task is read-only and also runs under `--check`.

Local-dev mail settings come from the inventory and the bootstrap. The local inventories set (`all.vars` in `platform/inventory/local-dev.yml.example`, and the `[all:vars]` section of the INI source from which the bootstrap builds the `local` inventory it registers in the local Semaphore) `smtp_host=mailpit`, `smtp_port=1025`, `smtp_starttls=false`, `smtp_username`, `smtp_from_address` and `o11y_alert_email` on the local zone. Bootstrap seeds `secret/services/smtp` with three fake token fields (`authentik_smtp_token`, `plane_smtp_token` and `grafana_smtp_token`), each a `LOCAL_FAKE_<field>_placeholder` value. The guard `tasks/assert-smtp-settings.yml` refuses `smtp_starttls` false on any inventory that is not local-dev, so the plain-SMTP catcher's setting cannot reach a production host. Set these names only in the inventory: the guard also refuses any of `smtp_host`, `smtp_port`, `smtp_starttls`, `smtp_username` and `smtp_from_address` given with `-e`.

Messages live in the container's temporary database, with no volume, so a recreate drops them. Read what you need before you stop or redeploy it. `make local-service-down SERVICE=mailpit_svc` stops the container and keeps it (see *Stopping an idle service (and getting it back)*, above), but the next deploy recreates a stopped container, and its messages go with it. The store is capped at 500 messages (`MP_MAX_MESSAGES`).

## Triage

| Symptom | Check |
|---|---|
| Bootstrap fails at "Assert podman machine" | `podman machine start` |
| NetBox/Grafana login redirect points at `0.0.0.0:9000` | Embedded outpost `authentik_host` unset — re-run `make local-deploy-authentik` (blueprint sets it) |
| NetBox SSO not gating (loads without login) | `make local-deploy-caddy` (renders the forward_auth route from inventory); confirm `caddy_routes` netbox entry has `forward_auth` |
| Bootstrap fails at "Wait for Semaphore API" with a 404, or a port-in-use error | Another local app holds `127.0.0.1:3000` (Semaphore) or `:8088` (Caddy HTTP). Set `local_semaphore_port` (under `all.vars`) or `caddy_http_port` (on `caddy-local`) in your gitignored working inventory `platform/inventory/local-dev.yml` (create it with `make local-init` from the committed `platform/inventory/local-dev.yml.example`; an existing file is kept unless you run `REFRESH=1 make local-init`) and re-run `make local-bootstrap`; an existing Semaphore container is recreated to pick up the new port. `./scripts/local-dev.sh` reads the resulting URL from the state file, so nothing else changes. Pick a port the stack does not already use: 1025/8025 (Mailpit), 3002 (Grafana), 3100 (Loki, and the collector's Loki URL), 8088/8443 (Caddy), 8200 (OpenBao), 9000 (step-ca) |
| Semaphore container exits (2) | `podman logs local-semaphore` — dialect/image regression; keep the pinned tag |
| Task fails at OpenBao auth | Re-run bootstrap (regenerates AppRole secret-id + environment) |
| Task: "no hosts matched" | The static inventory in Semaphore is managed by bootstrap — re-run it; don't hand-edit |
| Task launch fails with "cannot decrypt access key, perhaps encryption key was changed" | Semaphore's `access_key_encryption` changed, so the environment's stored encrypted inputs no longer decrypt. Cause: `config.json` used to live in the container layer, and any recreate minted a new key (2026-10-24). Fix now: `config.json` lives on `local-semaphore-data` (`SEMAPHORE_CONFIG_PATH`), and bootstrap carries an older container's key onto that volume before any recreate. Check: `podman exec local-semaphore test -f /var/lib/semaphore/config/config.json && echo present`. Recovery for inputs already orphaned: run `Provision Seed Environment` for the seed template (`platform/semaphore/templates.yml`, `isolated_environment`) with `seed_replace_auth=true`. It overwrites the two undecryptable AppRole inputs in place with the values from OpenBao (same ids, so a failure partway leaves the pair whole for a retry), and leaves every other input alone. Use it only after the encryption key changed; a normal run keeps `seed_replace_auth=false`. (Before this flag existed, the inputs were removed through the API by hand; that was a one-time stopgap.) |
| Control-plane reset | `make local-clean` is destructive: it removes vault/orchestrator data and tool state while other service volumes remain. Back up and plan matching service recovery before use |
