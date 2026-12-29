# Playbooks

Ansible playbooks for deploying, updating, validating, and hardening agent-cloud services via Semaphore.

> **This README is a selected reference, not the catalog.** The authoritative
> list of Semaphore templates — every task the orchestrator can launch, with its
> survey vars, schedule and repository record — is
> [`platform/semaphore/templates.yml`](../semaphore/templates.yml) (plus
> `templates-local.yml` for the local instance), rendered to live templates by
> `setup-templates.yml`. When the two disagree, `templates.yml` wins.

## Conventions

### Dry run, verify and results

Standard: [`plan/architecture/08-ansible-automation-standards.md`](../../plan/architecture/08-ansible-automation-standards.md).

- **Dry run is Ansible check mode**: `ansible-playbook --check`, or Semaphore's "Dry run"
  option, which passes `--check`. Do not add a `dry_run` variable. The three playbooks that
  still accept `-e dry_run=true` (`create-netbox-device.yml`, `cleanup-netbox.yml`,
  `manage-github-runner-group.yml`) are migrating to check mode.
- **Every task is in one check-mode class.** Read-only probes on modules without full
  check-mode support (`uri` GET, a reading `command`) carry `check_mode: false`; writes that
  cannot simulate carry `when: not ansible_check_mode`; modules with full support need
  nothing. Under `--check`, a `uri` task without `check_mode: false` is skipped.
- **Verify is `--tags verify`**, and changes nothing.
- **Machine-read results use `ansible.builtin.set_stats`** through
  `tasks/emit-step-result.yml`, not `debug`.

### Thin Wrappers

There are two deployment patterns in use:

**Legacy (thin wrapper):** Services that have not yet migrated to the composable pattern use a thin wrapper that imports `deploy-service.yml` with `target_service` set. This is required because the Semaphore version in use does not support `extra_cli_arguments`.

```yaml
# deploy-openbao.yml (legacy pattern)
- name: "Deploy OpenBao"
  import_playbook: deploy-service.yml
  vars:
    target_service: openbao_svc
```

**Composable (multi-phase):** Services migrated to the composable pattern have their own multi-phase playbook that uses the composable task library directly. NetBox is the reference implementation.

```yaml
# deploy-netbox.yml (composable pattern — abbreviated)
# Phase 1: Clone repo, manage-secrets.yml (OpenBao fetch/generate, Jinja2 templates)
# Phase 2: Run deploy.sh (container lifecycle only)
# Phase 3: Application bootstrap
# Phase 4: Diode credential sync
# Phase 5: Login endpoint verification
```

See `plan/architecture/01-automation-model.md` for the full composable pattern specification.

### Variable Sources

| Variable | Source | Notes |
|----------|--------|-------|
| `ansible_user` | Inventory (private) | Declare explicitly; individual playbooks may supply fallback values |
| `service_name` | Inventory per-host | e.g., `openbao` |
| `monorepo_deploy_path` | Inventory per-host | Path within monorepo to deploy.sh |
| `monorepo_repo` | Inventory global | Git SSH URL |
| `openbao_addr` | Inventory `all.vars` | OpenBao API URL. Declared for every host, `localhost` included (production since 2026-09-25); an environment extra var of the same name overrides it, which the seed playbooks refuse as drift (`tasks/assert-bao-addr-declared.yml`). Isolated seed environments carry no extra vars |
| `bao_role_id` / `bao_secret_id` | Environment | AppRole credentials |
| `target_service` | Wrapper playbook vars | Inventory group name (e.g., `netbox_svc`) |

### Become (sudo)

`become` is **not** set in the inventory. Each playbook declares its own:
- `distribute-ssh-keys.yml` — `become: false` (writes to user-owned `~/.ssh/`)
- `harden-ssh.yml` — `become: true` (modifies `/etc/ssh/sshd_config`)
- `deploy-service.yml` — `become: false` (runs deploy.sh as the service user)
- `provision-vm.yml` — runs against the Proxmox API; its post-boot play logs in to the new VM over Ansible's own connection and uses `become: true` only to write the Semaphore runner environment and enable `semaphore-runner`, after resolving the sudo password

Before privileged tasks, use `tasks/resolve-become-password.yml` to read the
bootstrap sudo password from OpenBao. Disable automatic fact gathering when it
would escalate before this resolver. Do not introduce a second password copy in
Semaphore environment variables.

### Delegate Tasks

Tasks that run on the Semaphore runner (e.g., fetching keys from OpenBao, writing temp files) use `delegate_to: localhost` with explicit `become: false` — the runner container does not have sudo.

### Secrets

**No credentials, IPs, or usernames in playbooks.** All sensitive values come from:
- **Inventory** (private repo) — IPs, usernames, host vars
- **OpenBao** — SSH keys, API tokens, passwords (fetched at runtime via `community.hashi_vault`)
- **Semaphore environment** — AppRole credentials for OpenBao access

### SSH Keys

SSH keys are fetched from OpenBao at runtime and put on the runner only for the probe that
needs them, through the shared `tasks/materialise-ssh-key.yml`, and wiped by
`tasks/remove-ssh-key.yml` from `always` — so a failed probe does not leave the key behind.
Do not hand-roll `tempfile` + `copy` again: `tempfile` has no check-mode support, so that
pattern cannot pass a dry run (`platform/tests/test_materialise_ssh_key.py` holds the closed
list of files allowed to write a private key).

**Internal names cannot come from extra vars.** An extra var outranks anything a play
registers or sets, so `-e` could forge a probe result or a scratch path. A play whose gates or
cleanup read such names includes `tasks/refuse-var-overrides.yml` first, passing each name as
the loop variable `_rvo_name` (a loop variable, unlike an include var, is not outranked by
`-e`); it refuses a name a plain extra var holds. It is a value probe, so a templated extra
var can pass it (`platform/tests/test_extra_var_refusal_tests.py`,
`test_the_templates_defeat_a_value_probe`), and a playbook that relies on it opens with
`refuse-internal-extra-vars.yml`, which refuses underscore names by name. The materialise and
pin tasks and the gateway probe tasks (`agw-probe.yml`, `agw-probe-resolution.yml`) guard their
own internal names the same way. A shared task cannot guard its INPUTS with that probe: they
arrive as include vars, which outrank `set_fact`, so the read-back would refuse every honest
caller. It can refuse them by NAME instead, with the `extra_var_names` filter, which reads the
names of the run's extra vars and never their values, so no template slips past and include
vars are untouched (`tasks/assert-mail-captured.yml`, `tasks/assert-smtp-settings.yml`).
Otherwise a caller whose gate depends on them refuses those names itself, then passes each one
explicitly to the include (`run-agw-conformance.yml`).

Every playbook Semaphore launches goes further: its FIRST entry imports
`refuse-internal-extra-vars.yml`, a localhost play that refuses the run when any
underscore-prefixed name is set from outside (it reads `hostvars`, which holds extra vars but
not play or task vars, so it needs no name list and writes nothing; because `hostvars` also
holds inventory vars, the `_` prefix is RESERVED and no inventory may define one). That covers the names
computed from play and task `vars`, which the set_fact probe above cannot guard without
shadowing them, and the verdicts the step result is built from (`-e '_fw_group_errors=[]'`
would otherwise record a failed Apply Firewall as passed).
`platform/tests/test_executor_internal_overrides.py` requires it in every registry executor
and launches each with a forged internal name.

```yaml
- name: "Fetch key"
  ansible.builtin.set_fact:
    _key: "{{ lookup('community.hashi_vault.hashi_vault', 'secret/data/services/ssh:private_key', ...) }}"
  no_log: true

- name: "Probe with a runner-local copy of the key"
  block:
    - name: "Materialise the key (runner-local, 0600)"
      ansible.builtin.include_tasks: tasks/materialise-ssh-key.yml
      vars:
        ssh_key_content: "{{ _key }}"
        ssh_key_result_var: _probe_key

    # ... ssh -i {{ _probe_key.key }} ..., delegate_to: localhost, check_mode: false ...

  always:
    - name: "Remove the runner-local key"
      ansible.builtin.include_tasks: tasks/remove-ssh-key.yml
      vars:
        ssh_key_result_var: _probe_key
```

## Playbook Reference

### Deployment
| Playbook | Pattern | Purpose |
|----------|---------|---------|
| `deploy-service.yml` | Legacy | Generic deploy: clone monorepo, run deploy.sh, health check |
| `deploy-all.yml` | Legacy aggregate | Deploys OpenBao, then NetBox, through the legacy clone task; not a complete current-platform deployment or recovery path |
| `deploy-openbao.yml` | Legacy | Deploy OpenBao (self-bootstrapping, special case) |
| `deploy-semaphore.yml` | Legacy | Deploy Semaphore (new VM only) |
| `deploy-netbox.yml` | Composable | Deploy NetBox (5-phase: secrets, containers, bootstrap, Diode creds, verify) |
| `recover-netbox-runtime.yml` | Dev-bound recovery | Default preflight reports each core service's start/recreate/noop action; explicit apply converges only existing NetBox core containers through Compose and verifies health |
| `deploy-orb-agent.yml` | Composable | Deploy Orb Agent (standalone: Diode creds + agent.yaml + start) |
| `store-postiz-api-key.yml` | Composable | Read the org's API key from postiz's own Postgres (minted by the app on the first authenticated request; the stored value IS the bearer token) and place it at `secret/services/postiz:postiz_api_key`, no_log throughout |
| `deploy-authentik.yml` | Composable | Deploy Authentik IdP (secrets → containers → blueprints assembled from inventory → live-state verify: every placed blueprint applied, declared accounts present/active/in-group, retired accounts gone → Caddy fragment) |
| `audit-authentik-retirements.yml` | Read-only | Count the live Authentik accounts named by private `*_legacy_username` declarations before a Dev blueprint deploy; prints counts, not usernames or credentials |
| `audit-agentgateway-edge-logging.yml` | Dev-bound read-only | Match the declared agentgateway callback to Caddy's effective HTTPS route and access-log sink; `classified` means the configuration was established, not that logging is enabled (disabled logging is reported as a finding); send one synthetic query marker and report only bounded categories/counts |
| `recover-authentik-audit-runtime.yml` | Dev-bound recovery | Default read-only preflight checks existing container identity, restart policy, and exact Postgres/Redis data volumes; explicit apply starts only the existing database, cache, and server, leaving the blueprint worker stopped for the retirement audit |
| `clean-deploy-netbox.yml` | Composable | Destructive: wipe volumes + fresh NetBox deploy. Every `clean-deploy-*.yml` requires `-e confirm_reset=<host name>` (required, no-default survey field on its template); the gate also refuses under `--check`, so a dry run names its host too. Locally: `make local-clean-deploy-<svc> CONFIRM_RESET=<svc>-local` |
| `stop-local-service.yml` | Local-dev only | `Stop Local Service`: `<engine> stop` over ONE idle `*_svc` group's running containers (compose working-dir label, as `verify-service-persistence.yml`) plus the host var `stop_extra_containers` for unlabelled ones (NetBox's `netbox-orb-agent`). Keeps containers, images and volumes; no `down`, no `rm`, no restart-policy change. Refuses any host not named `<name>-local` and an empty or non-`_svc` group before an engine call; idempotent, check mode stops nothing. Fails when the engine does not answer, and refuses a non-`local` connection. Reverse it with the service's Deploy (how a stopped container restarts varies by `deploy.sh`: see `docs/LOCAL-DEV.md`); extras are not restarted by it, only by their own workflow (`Deploy Orb Agent (Local)`); `restart: always` containers, the orb agent included, can come back at the next machine boot. Locally: `make local-service-down SERVICE=<group>` |
| `deploy-launch-gate.yml` | Composable | The launch gate (skynet-launch-containment, Phase 3): refuses bad inputs before any change, renders the allowlist from OPA's catalog through `templates.yml`, manages the caller and Semaphore tokens, issues the TLS server leaf from the internal CA, runs `deploy.sh`, and verifies over TLS and inside the container. Run after `provision-launch-gate-semaphore-access.yml` |
| `clean-deploy-launch-gate.yml` | Composable | Destructive: removes the gate's containers and, outside local-dev, its placed clone, then runs `deploy-launch-gate.yml`. Requires `-e confirm_reset=<host name>` |
| `rollback-inference-route.yml` | Composable | Take the inference gateway out of the public path or put it back, as code (`-e mode=gateway-config\|direct\|restore`): the previous gateway config (validated with the pinned image first, also under `--check`; the config it replaces is kept for the run and put back, with the run still failing, if the gateway is not ready on the previous one), or `direct_<name>` copies of the current vLLM key published before Caddy is pointed at vLLM, then withdrawn on restore |

### Updates
| Playbook | Purpose |
|----------|---------|
| `update-service.yml` | Generic update: pull images, restart compose, health check |
| `update-semaphore.yml` | Update Semaphore |
| `update-netbox.yml` | Legacy generic update wrapper; current full service configuration uses `deploy-netbox.yml`, with Orb Agent deployed separately |

### SSH & Security
| Playbook | Purpose |
|----------|---------|
| `distribute-ssh-keys.yml` | Deploy SSH keys from OpenBao, verify key auth (no sudo) |
| `harden-ssh.yml` | Pre-hardening key-only login proof (refuses, nothing edited, on failure) + NOPASSWD sudo + sshd lockdown + post-lockdown verification (requires sudo) |
| `generate-service-ssh-key.yml` | Generate + store a per-service ed25519 key in OpenBao (never rotates); backs the pair up to site-config in the same run when `site_config_dir` is set |
| `backup-service-ssh-key.yml` | Copy an existing per-service keypair OUT of OpenBao into site-config on a NEW branch per run, cloning with the deploy key read from `secret/services/ssh/site-config`. Read-only against the store; refuses a mismatched pair and a differing existing file (`force_overwrite` to replace) |
| `backup-credentials-to-site-config.yml` | Copy named credential fields out of OpenBao into site-config on a NEW branch per run, pushed with the deploy key read from `secret/services/ssh/site-config` over pinned GitHub host keys (`tasks/site-config-clone.yml` + `site-config-push.yml`); no value ever reaches task output |
| `print-platform-user-credentials.yml` | GATED stopgap that PRINTS first-login passwords into task output (`-e i_understand_this_prints_secrets=true`); Semaphore cannot restrict it per-template, so prefer the backup playbook above |
| `verify-host-access.yml` | Prove KEY-ONLY SSH works BEFORE `harden-ssh.yml` withdraws password auth. Refuses to pass on password auth — a false green here is the lockout it exists to prevent |
| `apply-firewall.yml` | Default-deny inbound (SSH from admin CIDRs, service ports from their intended source, and `firewall_allow_groups`: one rule per member of an inventory group, from its `ansible_host`, refused unless every member's address is a single IPv4 address) plus optional declarative `firewall_deny_egress` for a semi-trusted host (each entry a single host unless `broad` with a `reason`, never a supernet of or equal to an SSH CIDR even when broad — containment computed by stdlib `ipaddress` in `ufw_egress_problems` — `port` when given one port 1-65535, `proto` tcp/udp/any; refused before any rule is added), and an optional outbound port allowlist `firewall_allow_egress` (`port`, `proto` tcp/udp, `to` any or one address or network; `ufw_allow_egress_problems`): `firewall_egress_mode: audit` (default) keeps outgoing allowed and adds one last `allow out log to any`, so every new connection the list does not name is logged (ufw rate-limits a rule's log to 3/min, burst 10, so the log is a sample; an untagged outbound allow already on the host is kept and matches first, so what it admits is never logged: the report lists untagged rules); `enforce` restricts what the host itself sends, not what a rootful podman or Docker host forwards for its containers, and refuses an empty list, a list without 53/udp, or no `firewall_egress_probes`, and applies `default deny outgoing` only after enable and the fresh-handshake SSH verify (when `firewall_verify_ssh` is on), inside a block whose rescue restores `default allow outgoing` when the deny or a probe (a TCP connect from the host) fails. A `firewall_deny_egress` entry newly declared while the host holds any outbound allow, tagged or not, is refused before any change: ufw appends and the first match wins, so the denial would sit behind them (apply it with the allowlist removed first, and delete an untagged allow by hand); a declared denial the host already stores ahead of every outbound allow is adopted where it is. Anti-lockout: SSH allows are added first and every rule precedes enable, then a fresh handshake is forced. Converges: the declared rule set is built once (`filter_plugins/ufw_rules.py`, the only definition of the add and delete command forms and the tags), and every rule it adds carries an `agent-cloud:` ufw comment tag naming its peer as ufw stores it (`192.0.2.10/32` and `192.0.2.10` are one rule and one tag; a rule an earlier version tagged in the declared spelling is re-tagged in place, never pruned for it). Each run reads `ufw show added` and `ufw status verbose` first and adds only the declared rules the host does not hold (same tag AND spec; a rule carrying a declared tag over another rule is kept, reported, and not counted), plus every rule naming no address, re-asserted each run because `show added` prints both IP-family halves as one line. A converged host costs those two reads plus one skipped add per rule naming no address — two per podman bridge on a rootful podman host (its 53/udp and 53/tcp DNS allows), one per rule from `any` — which ufw answers "Skipping adding existing rule" and the run reports as `changed=0`; only a host whose rules all name an address costs the two reads alone. When an add changed something it re-reads, and it refuses to delete while any declared rule is missing; it then deletes (by rule spec) the tagged rules the inventory no longer declares, planned from the rules as they stand after the adds. Untagged rules are kept and listed in the report; an untagged copy of a declared rule is tagged in place. The `agent-cloud:` comment prefix is reserved: a hand rule carrying an undeclared `agent-cloud:` tag is pruned. Never prunes an SSH allow from a declared CIDR, and prunes no rule that admits inbound SSH (read from the stored rule: a port list, range or missing port covering 22, over tcp or any protocol) unless `firewall_controller_cidr` is declared, compared in ufw's stored spelling; holds stale detected-port rules when detection finds nothing (`firewall_prune_when_detection_empty: true` overrides); after a delete, re-reads and asserts the declared SSH allows survived. Default policies and enable run only when the live state differs. Check mode reports would-add/would-delete/held and changes nothing |
| `issue-internal-leaf.yml` | Issue, remove or inspect ONE leaf certificate declared in site-config `internal_leaves`, on its consumer host; the key is generated on the consumer and never leaves it; on a host naming `connection_ssh_key` an issue (not a remove or an inspect) also writes the CA bundle beside the leaf directory |
| `renew-internal-certs.yml` | Renew every declared leaf per consumer host when any has less than `renew_threshold` (default a third) of its lifetime left, reload once, and prove each renewed leaf is the one in use; runs daily as `Renew Internal Certs (Dev)`; on a host naming `connection_ssh_key` it also writes the CA bundle beside each leaf directory; the node leaves (`vllm-server`, `vllm-lifecycle`, `image-server`, `agw-upstream`) are renewed while their switch is off, checked or proven as their switch says, and skipped while they hold no certificate |
| `backup-step-ca-to-site-config.yml` | Copy the CA's certificates, encrypted keys and configuration into site-config `secrets/step-ca/volume/` on a NEW branch per run; the plaintext key password is not copied; output carries file names, counts and the pushed `backup/step-ca` branch name, never values |

### Secrets & Policies
| Playbook | Purpose |
|----------|---------|
| `check-secrets.yml` | Read-only secret inventory from OpenBao (present/missing/empty) |
| `validate-secrets.yml` | Active credential testing (DB, Redis, HTTP auth) |
| `verify-github-pat.yml` | Read-only proof the GHCR pull token is live, has `read:packages`, and reads each declared package |
| `seed-discovery-credentials.yml` | Copy/migrate discovery credentials to new vault paths |
| `seed-openbao-key.yml` | Merge ONE operator-held key into a secret path (created if absent, siblings preserved). Runs in its own isolated Semaphore environment; the value arrives as the encrypted `BAO_VALUE` input staged by `scripts/semaphore-seed-input.py`. `bao_verify_access_only=true` is the read-only access check |
| `seed-postiz-secrets.yml` | Merge the operator's social-platform credentials into `secret/services/postiz`. Runs in its own isolated environment; values arrive as encrypted `SEED_*` inputs staged by `scripts/postiz-seed-input.py`. `postiz_verify_access_only=true` is the read-only access check |
| `unseal-openbao.yml` | Template `Unseal OpenBao (Dev)`, scheduled every 5 minutes at minutes 4, 9, …, 59 (`4-59/5 * * * *`), apart from every other declared schedule (`docs/MISTAKES.md` 3.20), turned on once the key was placed and the first runs passed (AC-1554). Reads `sys/seal-status`; when OpenBao is sealed, initialized, with threshold 1 and 1 share, sends the key from the `OPENBAO_UNSEAL_KEY` environment secret to `sys/unseal` and fails unless a second read shows it unsealed. Already unsealed: sends no key. The key is a persistent input of the template's own isolated environment, placed with `scripts/semaphore-persistent-input.py`, never an extra var or survey field; an `openbao_addr` extra var is refused. No OpenBao login. `--check` reads and sends no key |
| `manage-semaphore-access.yml` | Hold the Semaphore project team, system admins and integrations to the private declarations `semaphore_project_members` and the admin roster (`platform_admins` plus Semaphore-only `semaphore_admin_users`): launch rights are runner rights. Check mode reports; a real run converges the team and reads it back; an undeclared admin or any integration fails by name |
| `provision-console-semaphore-access.yml` | Give the Dispatch Console its own read-only Semaphore identity: user `svc-console`, project role `guest`, token at `secret/services/console:semaphore_api_token`. Reuses a stored token only when it proves to be svc-console; verifies it can read tasks (200) and cannot launch one (403). Run before `Deploy console` |
| `provision-console-grafana-token.yml` | Keep the Dispatch Console's Grafana Viewer token current: service account `console`, a 90-day token minted through the admin API, proven before it is stored at `secret/services/o11y:console_grafana_token` (+`_id`). Reuses it until under 30 days remain; never prints a value |
| `provision-console-approle.yml` | Give the Dispatch Console its own OpenBao AppRole `console` (plan 17, D27): policy `console.hcl`, role_id and secret_id stored at `secret/services/approles/console`. Mints a secret_id only when none is stored. Run before Deploy console when `console_openbao_url` is set |
| `rotate-console-credentials.yml` | Monthly, Dev-bound (`0 7 1 * *`): pin the console to its deployed commit; before any mint, refuse when the controller's console deploy inputs differ from that commit; mint a new AppRole secret_id (role_id unchanged, compare-and-swap on the replaced one); renew the Grafana token under its 30-day threshold when `console_grafana_api_enabled` is true; redeploy; prove the stored secret_id logs in and revoke the proof token; destroy the replaced secret_id |
| `refresh-console-github-token.yml` | Read-only installation token for the Dispatch Console, merged into `secret/services/console/github`: agent-cloud only, five read permissions. The signer refuses a grant wider than requested (exit 6) and the playbook names it. Dev-bound 45-minute schedule declared in templates.yml |
| `provision-skynet-semaphore-access.yml` | Give skynet its own Semaphore identity: user `svc-skynet`, project role `guest` (read-only; interim since 2026-10-31, when it was demoted from `task_runner`: launch rights return only through the planned narrow launcher), token at `secret/services/skynet:semaphore_api_token`, password at `semaphore_password`. The store merge keeps skynet's `api_token` and `db_password`. The launch probe must answer 403: the permission gate refuses a guest before any template is read, so nothing launches. Run before declaring `svc-skynet` in `semaphore_project_members`. It runs from the `Provision skynet Semaphore Access` template declared in `templates.yml` |
| `provision-launch-gate-semaphore-access.yml` | Give the launch gate its own Semaphore identity: user `svc-launch-gate`, project role `task_runner` (the launch right, held by this account alone), token at `secret/services/launch-gate:semaphore_api_token`, password at `semaphore_password`. The launch probe must answer 404: the role passes the permission gate and finds no template -1. Run before `deploy-launch-gate.yml`. It runs from the `Provision launch-gate Semaphore Access` template declared in `templates.yml` |
| `promote-semaphore-admins.yml` | Grant the Semaphore admin flag to the declared admin roster: every `platform_admins` entry except the service account, plus Semaphore-only `semaphore_admin_users`, both from top-level `all.vars`. Username match only; never demotes. Check mode reports who it would promote; a real run reads the accounts back. A rostered admin with no account yet is named, and is promoted by the run after their first SSO sign-in (issue #604) |
| `provision-seed-environment.yml` | Give ONE seed template that declares `isolated_environment` its own environment holding an encrypted copy of the controller AppRole, then bind it. Controller loopback API only; wraps `platform/semaphore/provision-seed-environment.yml` |
| `provision-o11y-watcher-token.yml` | Mint the liveness watcher's read-only Grafana service-account token inside the Grafana container and store it at `secret/services/o11y:watcher_token`; a stored token Grafana still accepts is reused |
| `provision-o11y-mcp-grafana-token.yml` | Dev-only **Provision o11y MCP Grafana Token (Dev)** uses the `agent-cloud dev` source and existing production inventory ID 2; it does not deploy the o11y stack. Provision the `mcp-grafana` Editor service account; reuse an accepted token unless `mcp_grafana_token_candidate` is explicitly staged, then verify/promote that candidate and remove the staging field in the same OpenBao merge. Staging authorizes rotation even while the active token works; old Grafana tokens remain live for explicit cleanup |
| `sync-secrets-to-openbao.yml` | Push VM-local secrets to OpenBao (recovery/migration) |
| `sync-netbox-secrets.yml` | Sync NetBox-specific secrets to OpenBao |
| `update-proxmox-token.yml` | Update Proxmox API token in OpenBao |
| `apply-openbao-policies.yml` | Apply all OpenBao policies from .hcl files |
| `apply-policy-orb-agent.yml` | Apply orb-agent policy |
| `provision-orb-agent-approle.yml` | Provision the dedicated orb-agent AppRole + policy (from `orb-agent.hcl`) and store creds at `secret/services/approles/orb-agent` |
| `apply-policy-semaphore.yml` | Apply Semaphore policy |

For the one-time Grafana token handoff, create the service-account token in Grafana's
UI and copy it to the clipboard. Save it locally without printing it:

```sh
umask 077
mkdir -p ~/.config/mcp-grafana
pbpaste > ~/.config/mcp-grafana/prod.token
chmod 600 ~/.config/mcp-grafana/prod.token
```

Use the isolated `Seed OpenBao Key` template with
`bao_path=services/o11y` and `bao_key=mcp_grafana_token_candidate`, staging the local
file as `BAO_VALUE` through `scripts/semaphore-seed-input.py`. This keeps the value
out of Git, task output, and Semaphore survey/extra-var storage. Run the provisioning
template to verify and promote the candidate; it leaves the previous Grafana token
untouched for explicit cleanup after the new token is confirmed.

### Validation & Provisioning
| Playbook | Purpose |
|----------|---------|
| `attach-pbs-data-disk.yml` | Dev-bound, exact-SHA PBS disk attachment; proves target VM and storage immediately before allocating only the declared serial-pinned guest disk |
| `prepare-pbs-guest-data-disk.yml` | Dev-bound guest filesystem workflow; formats only the proven blank serial-matched disk, mounts by UUID, and exposes `--tags verify` as read-only mount/disk verification |
| `configure-pbs.yml` | Dev-bound PBS package/service/datastore configuration with an explicit repository-channel gate, mount identity proof, and `--tags verify` for existing service health and datastore state |
| `configure-pbs-backup-access.yml` | Dev-bound OpenBao/PBS/PVE backup identity and storage workflow; `--tags verify` reads existing identity, ACL, storage, and content state and refuses missing configuration |
| `preflight-o11y-restore-target.yml` | Dev-bound GET-only restore-target and exact-artifact preflight; `--tags verify` reads capacity/identity state but does not reserve or create a VM |
| `restore-o11y-isolated.yml` | Dev-only source workflow that authenticates backup, PBS verification, protected-copy sync/readiness and exact private inventory bytes; restores only the privately declared target, journals every lifecycle mutation, runs historical guest checks through QGA, and emits a private closed receipt only after the target is stopped |
| `cleanup-o11y-isolated-restore.yml` | Separately launched Dev-only source workflow that fetches and authenticates the restore task and receipt, compares the complete OpenBao journal/version, deletes only the stopped unchanged target, and marks cleaned only after exact task success and authoritative VMID absence |
| `validate-all.yml` | Health check all services (HTTP only, no SSH commands) |
| `verify-o11y-metrics-target.yml` | Dev-bound, read-only Prometheus receipt for one exact healthy target and one named exporter series; refuses an altered controller checkout |
| `survey-o11y-availability-gate.yml` | Dev-bound, read-only proof of the availability namespace gate in enabled mode (`Survey o11y Availability Gate (Dev)`): runs the same bounded runtime helper as the pre-placement gate with `O11Y_AVAILABILITY_ENABLED=true` and the enabled-mode overlay. It imports no availability preparation and never reads `o11y_availability_probes_enabled`, so it can answer before the switch is set. Reports one fixed category: `isolated`, or the refusal decision point (`namespace_alloy_unavailable`, `namespace_alloy_host_port`, `namespace_shared`, `namespace_network_mode`, `namespace_provider_unverified`, `namespace_unstable`, `namespace_runtime_unreadable`, `namespace_internal_error` (the helper raised an unexpected error), `namespace_helper_failed` (the helper exited with a code other than 0 or 2), or `namespace_unverified` for anything else). The protected result is reduced by a filter and never printed; no container, process or namespace identity appears. Places nothing; `--check` runs the same read. |
| `survey-o11y-expected-metrics-targets.yml` | Dev-bound, read-only comparison of the reviewed exact five-label target declaration with all active Prometheus targets, including unhealthy targets; reports only fixed status/reason values and bounded counts |
| `verify-o11y-dashboard-data.yml` | Dev-bound, read-only: evaluate one provisioned dashboard's Prometheus panel queries (read from the receiver's provisioned JSON by `dashboard_uid`) over `lookback` (default 1h) and pass only when every selected panel returns a series with a finite sample. Grafana variables are reproduced (`$__rate_interval`, `$__interval`, `$__range*`, saved Custom all values, custom-variable defaults; overrides via `dashboard_variables`), anything else refused; Loki/Tempo panels reported skipped. Prints names and series counts, never label values; identical under `--check` |
| `drill-o11y-active-alert-delivery.yml` | Dev-bound production drill against already-active Grafana rules/contact; adds one failed scrape, reuses the named Discord receipt path, then removes only its scrape declaration and verifies recovery |
| `recover-o11y-active-alert-drill.yml` | Separate idempotent recovery for an interrupted active alert drill; clears its marker only after scrape, rule, and contact readback |
| `drill-o11y-endpoint-availability.yml` | Dev-bound production drill for the endpoint availability rule (`o11y_endpoint_probe_failed`): fails one named availability target's health probe on purpose, proves the rule fires and the Discord receipt names that target, then restores the normal projection with a second deploy. Sends a real Discord alert; an interrupted run leaves a marker that `recover-o11y-endpoint-drill.yml` clears |
| `recover-o11y-endpoint-drill.yml` | Separate recovery for an interrupted endpoint availability drill: a normal `deploy-o11y.yml` import, then removal of the endpoint-drill marker. It does not gate on endpoint health, so a target that is really down stays recoverable |
| `verify-o11y-production-budgets.yml` | Dev-bound read-only production receipt for Prometheus/Loki/Tempo retention, Alloy sample limit, active Prometheus series, per-container memory (MiB), and the Semaphore task ID |
| `survey-o11y-backup-readiness.yml` | Dev-bound, read-only aggregate survey of backup-capable storage and matching o11y VM artifact counts; does not select an artifact or prove immutability/restore |
| `cleanup-proxmox-backup-archives.yml` | Dev-bound, DESTRUCTIVE behind a confirm: deletes Proxmox backup archives of guests that no longer exist (only on the storages declared in `proxmox_backup_exclusive_storages`) and of the (vmid, storage) pairs declared in `proxmox_backup_cleanup_pairs` (a pair's optional `keep_last: N` keeps its N newest unprotected archives); never a protected archive or one without a vmid. The dry run prints the list and its sha256; the real run deletes only when `confirm_delete` equals it, after a permission check, and verifies the result by re-reading the storages |
| `converge-proxmox-backup-retention.yml` | Dev-bound, DESTRUCTIVE in effect behind a confirm: holds every backup job declared in `proxmox_backup_retention` to its schedule, storage, exact guests, keep-last, `remove=1`, `notification-mode=notification-system`, enabled and optional node, creates missing declared jobs, and disables the `disable` jobs; a lower keep-last makes the job's next successful run prune older archives. A guest leaves every job only when it is in `not_backed_up` or proven gone, each job's guests counted as vzdump selects them (an enabled pool job is refused in `disable`). Only at the exact reviewed commit. The dry run prints the plan, the nodes each job's guests live on, Proxmox's prune preview and the sha256; staggering start times is site-config data. The real run writes only when `confirm_apply` equals the sha256, with a token holding `Sys.Modify` on `/` and `Datastore.Allocate` on each written job's storage, and always re-reads and verifies the jobs |
| `converge-proxmox-vm-boot.yml` | Dev-bound, writes boot settings only behind a confirm: holds each declared guest's start-at-boot settings (`onboot`, and the startup setting with `order` and `up` when declared) and each node's `startall-onboot-delay` to the site-config declarations `proxmox_vm_boot` and `proxmox_node_boot_delay`, both inventory variables refused as extra vars. Also empties the CD drive of a declared start-at-boot guest when the CD lies on shared storage; a cloud-init drive there is listed, never emptied. Never changes undeclared guests or HA-managed guests, which are reported, and ignores templates. The dry run prints the plan and its sha256 and writes nothing; the real run writes only when `confirm_apply` equals that sha256. Only at the exact reviewed commit |
| `deploy-proxmox-boot-watcher.yml` | Dev-bound: installs a small root program with a five-minute systemd timer on one Proxmox node named in `proxmox_boot_watcher_nodes`. After a node boot it starts the start-at-boot VMs whose first start failed, anywhere in the cluster, and reports the power return to Discord, and again only when the picture changes. The dry run prints what it would do now and writes nothing; every real run ends with a proof that starts nothing new |
| `remove-proxmox-nodes.yml` | Dev-bound, DESTRUCTIVE behind a confirm: takes the retired nodes declared in `proxmox_nodes_to_remove` out of the Proxmox cluster, with the guests in `proxmox_guests_to_remove`, as root on one staying node. The dry run prints every reason to refuse, or the plan and its sha256; the real run needs `confirm_remove` equal to it, copies the configs first, and waits after each node until the cluster is quorate without it. The operator starts each real run |
| `fetch-proxmox-isos.yml` | Dev-bound, writes ISO storage only: downloads each ISO the inventory's `proxmox_isos` declares onto Proxmox ISO storage with `download-url`, Proxmox verifying each entry's sha256; refuses a malformed or duplicate entry, an inactive storage, an offline node, or a token without the download privileges, all before any write. The dry run sends only reads and prints `would fetch` or `would re-verify` per ISO. Deletes nothing |
| `survey-o11y-log-source.yml` | Dev-bound, check-mode-safe receiver survey: fixed Podman log-driver categories/counts, bounded journald metadata readability, per-receiver counts of fixed sensitive-content classes, and a read-only Alloy journal mount whose directory is readable. Its sanitized JSON report contains no log content, host paths, or container IDs; preflight success reports only the target group and host count, while Ansible task output and recap may still show inventory host labels. The content counts are a sample, not a proof: the newest 5000 journald entries per receiver in the last 15 minutes (the cap is `journalctl -n`). conmon can split one long line into partial entries (`CONTAINER_PARTIAL_MESSAGE=true`), so a secret that straddles two entries is missed. Not covered: entries older than the sample, secrets without a listed keyword or format (for example a JWT after an underscore, or `session=` without the underscore), and receivers that are not running or not journald, which are reported `unverified` and never read. A receiver with no entries in the window is `no_entries`, never `clear`. The top-level `content_survey_status` is `blocked` if any receiver is blocked, else `unverified` if any is unverified, else `incomplete` if any is `no_entries`, else `clear`; the journal collector apply gate reads the per-container statuses of its declared cohort, never this aggregate |
| `survey-o11y-receiver-capabilities.yml` | Dev-bound, check-mode-safe snapshot of bounded Linux/systemd/cgroup and declared receiver-user categories for one production receiver. The shared guard checks pinned tree/index/raw tracked bytes with bounded non-writing reads; this survey additionally requires receiver `HEAD` and local `origin/dev` to match and uses retained checked helper bytes. This is conditional consistency, not authenticated pre-execution launch; it does not inspect the Podman store, change services, prove journal delivery, or authorize receiver mutation |
| `deploy-o11y-journal-collector.yml` | Dev-bound journal collector for the declared receiver cohort (`vars/o11y-journal-components.yml`: one `loki.source.journal` per receiver container, `o11y_alloy` first). Its read-only `survey` checks only `/var/log/journal` and `/run/log/journal` for a recent exact `o11y-alloy` entry readable by the pinned rootless Alloy UID; apply requires the reviewed private `o11y_journal_directory`, validates the cohort and the candidate config with Alloy v1.9.2, preserves receiver containers/data/volumes, and proves a fresh exact-target Loki stream for `o11y/alloy`. After apply it reports, without gating, the Loki observation of each other declared source. A failed delivery gate stops only the collector and preserves its positions volume. Apply first runs the receiver log-content survey (`survey-o11y-log-source.py`) fresh and refuses before any host change unless every declared container is `clear` or `no_entries` from a scan that read every entry in the window (a scan stopped at the 5000-entry cap refuses, because a new source replays its whole 15-minute window). |
| `survey-o11y-backup-artifact.yml` | Dev-bound, read-only artifact and restore-feasibility survey. Reports allow-listed source format/size/time/protection and disk-layout facts, whether source sizes and backup-inclusion flags are complete, whether one supported artifact candidate exists, and distinct active non-shared image-storage IDs on online nodes other than the source VM's node with Proxmox-reported capacity for the complete source disk layout and 30% remaining headroom. A current VMID candidate is reported only as available-now and is not reserved. No identifiers or selections are shown; physical disk/LVM/filesystem readiness is not assessed, and immutability/restore are never claimed |
| `capture-o11y-backup-artifacts.yml` | Dev-bound GET-only capture into the fixed private catalog path on a fresh reviewed-base branch; visible output is numbered sanitized rows and the private branch/commit reference |
| `propose-o11y-backup-artifact.yml` | Dev-bound GET-only full recensus and explicit row proposal; enforces capture freshness/drift, deterministic inventory-only proposal and fail-closed schema checks. Private inventory compatibility remains a runtime refusal gate; this does not prove restore or immutability |
| `reconcile-o11y-backup-job.yml` | Dev-bound Proxmox reconciliation that adds the declared o11y VM to one existing enabled explicit-VMID backup job, refuses alternate selectors or changed state, and verifies exact readback |
| `check-o11y-liveness.yml` | External liveness watcher (10-minute schedule from the Semaphore host): Grafana `/api/health` and Prometheus readiness through Grafana's datasource health API at the public front door; one Discord message on failure |
| `diagnose-o11y-grafana-auth.yml` | Dev-bound, read-only: classify Grafana's recent Authentik OAuth failures into one fixed category, never log text; requires the reviewed commit SHA |
| `probe-reachability.yml` | From a LAN host that is not the controller, TCP-probe declared ports of a target against `open`/`closed` expectations; a resolution or network error is a probe error, never `closed` |
| `diagnose-vm-guest.yml` | Dev-bound, read-only: reads one declared VM (`target_service` = `<name>_svc`, one host, vmid and node from its `vm_vmid`/`vm_node`) through the Proxmox QEMU guest agent: the Proxmox version, the token's privileges on the VM, the ping, seven fixed argv commands, and the filesystem summary. Refuses extra vars that would set the VM. Fails at the final assert when `VM.GuestAgent.Unrestricted` is not held or the permissions read did not answer 200, the ping is not 200, or a command never started or exited. The summary carries, for each command, its exec submit's HTTP status (0 when not submitted) and, on a status other than 200, Proxmox's message and per-parameter errors as JSON, cut to 300 characters; and the runner's ansible version. Check mode reads only |
| `recover-vm-guest.yml` | Dev-bound: hard-resets ONE declared VM through the Proxmox `status/reset` call (`target_service` = the bare service name, the playbook appends `_svc`; `target_host` when the group holds more than one host). Refuses unless the live VM matches the declared vmid, name and node, and requires `confirm_recover` to equal the declared vmid. Then proves SSH key-only login and reports the new boot id. It does not redeploy the service. With `repair_root_at_initramfs=true` it sends no reset: for a guest stopped at the `(initramfs)` prompt, and only when the token holds `VM.Console`, the display is not serial, the guest agent is on in the VM config and fails three pings, it types a constant fsck line and Enter through Proxmox `sendkey` |
| `converge-boot-fsck-repair.yml` | Dev-bound: writes the kernel parameter `fsck.repair=yes` onto the host of `target_service` (a `<name>_svc` group, one host intended) through the grub drop-in `/etc/default/grub.d/90-agent-cloud-fsck.cfg`, then runs `update-grub`. Never reboots: the parameter takes effect at the next boot. Check mode writes nothing |
| `run-agw-conformance.yml` | Send the same requests to the inference gateway and straight to vLLM from the gateway VM and report where they differ; keys travel as 0600 files, never arguments; the opt-in survey var `agw_conformance_long_stream` adds a `stream-long` case (at least 130 s through the gateway and direct, checking keep-alive comments, first byte and longest silence); the opt-in survey var `agw_conformance_long_stream_saturate` (0 to 16, default 0) starts that many bounded filler streams on each side first so the stream queues and vLLM sends keep-alives (8 fills its scheduler; real load on the shared upstream, about 45 s per side) |
| `require-reviewed-checkout.yml` | Import first in a reviewed playbook: compare the pinned commit tree, index entries/flags, and raw tracked worktree bytes/types/modes with bounded non-writing Git reads (10 seconds per Git command, 30 seconds total, 1 MiB metadata, 8,192 entries, 4 MiB per blob, 64 MiB aggregate). Split-index and unsupported index formats refuse without repair. Optional requested payloads are returned from checked commit blobs for exact stdin reuse. No remote-ref policy is imposed; read-only, runs under `--check`. This conditional consistency check assumes a trusted launcher/verifier and is not authenticated pre-execution launch |
| `check-discovery.yml` | Read-only Docker incident evidence with exact revision/log-window guards; no GPS writes, restart or mint. Always refuses recovery acceptance; verify installed revision |
| `inspect-discovery-metadata.yml` | Controller-only allowlisted metadata read using existing runtime authentication and fixed loopback destination; no VM access or template writes |
| `cleanup-netbox.yml` | Clean up orphaned NetBox objects |
| `provision-vm.yml` | Clone Proxmox template, configure cloud-init, provision VM (CPU model from `vm_cpu` when declared; otherwise the template's) |
| `provision-template.yml` | Create a Proxmox VM template with cloud-init: Ubuntu 24.04 by default, Windows Server 2025 with `template_os=windows` (unattended install; seed ISO deleted when the build ends) |
| `proxmox-validate.yml` | Validate Proxmox cluster readiness (tolerates an offline node — a guest on a downed node returns no name), and report each online node's capacity (live use, configured guest commitment, free VM storage), most free memory first, and each online node's CPU model + x86-64 level (2 = below v3 only), for placing a new VM |
| `preflight-target-group.yml` | Assert a target group resolves and its hosts are reachable before a deploy touches them |
| `refuse-internal-extra-vars.yml` | Imported first by every playbook Semaphore launches (every `templates.yml` playbook, wrappers included) and by every playbook relying on `tasks/refuse-var-overrides.yml` (a templated extra var defeats that value probe); a guarded playbook imported mid-run passes `_extra_var_guard_nested: true` so its own guard skips: refuse a run in which an extra var sets an underscore-prefixed (internal) name or a become/connection password variable (`ansible_password`, `ansible_<x>_pass`, `ansible_<x>_password`), or a connection-identity name passed as an extra var (32 names: host, user, port, connection, ssh/scp/sftp args and executables, become/sudo method, user and flags, private key, host-key checking; read through `filter_plugins/extra_var_names.py`, so inventory-defined values pass), before anything is set. Skipped, like any play, by a `--limit` excluding localhost or by `--start-at-task` |
| `netbox-allocate-ip.yml` | Ask NetBox for free addresses and report the recorded state of named ones. Read-only unless `-e reserve=true`; reserving takes explicit static addresses and checks live pfSense DHCP configuration first |
| `ensure-netbox-business-domains.yml` | Converges the business-domain NetBox tags (plan 17, D37) declared in inventory as `netbox_business_domains` on the `netbox_svc` host. A missing tag is created with slug `domain-` + the lower-case name (each run of ASCII non-alphanumerics becomes one `-`, the ends trimmed; a name or slug over 100 characters is refused: `Professional Services` -> `domain-professional-services`, `IT` -> `domain-it`); a declared tag whose name or description differs is updated; an identical one is left alone. It never deletes: an undeclared `domain-*` tag is reported by name. Runs in the NetBox container through the Django shell with **no API token**, inside `event_tracking` as `workflow-domain-tagger` (created inactive, no grant, no API token, unusable password; a pre-existing account that is active or holds any of those stops the run). Each write is gated on its own changelog row under this run's request id, and each tag is read back by slug before commit. Check mode reports `would-create` and `would-update` and writes nothing. An empty or undeclared list is a visible no-op. Template: `Ensure NetBox Business Domains`, `dev_variant: true`, no survey |
| `reconcile-netbox-duplicate-vms.yml` | Runs in the NetBox container through the Django shell with **no API token** (the playbook header gives the three review findings that ruled a token out). For same-name VM pairs of one bare workflow record and one Proxmox discovery record, **deletes the bare record and writes no workflow field**: the discovery record keeps its own fields, and the conformance collector rewrites them on its next 15-minute run from the Semaphore history. The bare record's workflow status is not moved; a status older than the history window that only the bare record held is lost (accepted). It also deletes a second kind of duplicate, the **reference record** that Proxmox discovery created before its worker named the tenant in every reference: no tenant, no vcpus, no comments, no description, and a single create entry by `diode`. A reference record is refused when a column of its own was set (a role, a custom field), when its delete would take anything but the record, its interfaces and their MAC addresses, or when it holds an interface name the discovery record lacks. Deploy the corrected discovery first (`Deploy Orb Agent`) and wait one 15-minute cycle. Provenance from the NetBox changelog: the bare record's only create entry must be by `workflow-vm-recorder`, the discovery record's by another account; otherwise `unverified_origin`, untouched. A bare record holding an interface, a virtual disk or a primary IP is refused and left untouched; the locked re-read checks the relations, not the counters. The delete runs inside NetBox's `event_tracking` context as `workflow-vm-reconciler` (created inactive, no grant, no API token, unusable password; a pre-existing account that is active or holds any of those stops the run), and is gated on its own changelog row under this run's request id. Configured event rules and webhooks fire on the delete, as for any change made in a request. Check mode prints the plan and writes nothing, creating no account. Changelog entries older than `CHANGELOG_RETENTION` (default 90 days) are pruned, so their pairs read as unverified. `reconcile_names` (a JSON list) limits the run. Template: `dev_variant: true` |

The NetBox API endpoint comes from the single private `netbox_svc` host's
`service_url` for both report and reserve mode. The shared transport guard
allows only HTTPS or internal HTTP before credentials are read. Launch-time
`netbox_url`, `service_url`, and `_netbox_url` overrides are refused.
For reserve mode, private `netbox_svc` inventory declares `pfsense_dhcp_api_url`
and `pfsense_dhcp_interface`, selecting the router and interface that serve the
requested prefix. Certificate validation defaults to on; a site-owned router
may declare boolean `pfsense_dhcp_validate_certs: false` on its private NetBox
host while its certificate is being renewed. The playbook refuses launch-time
overrides of the router URL, interface, or TLS setting, and refuses a non-boolean
TLS value. It reads that interface's DHCP configuration
through the pfSense REST API on every reservation run; its API key comes from OpenBao's
`secret/services/discovery/pfsense:api_key`, shared with the discovery worker.
`reconcile-pfsense-api-key.yml` seeds that field from the fixed private
`site-config` backup through a Dev-bound Semaphore task. It preserves a
different live key until the replacement is verified, and never passes the
backup value as a task parameter. The reservation refuses missing or malformed data,
addresses in the primary or additional DHCP pools, and existing static mappings
before any NetBox write. The candidate must be a static IP outside DHCP's ranges.
The router URL must use HTTPS; certificate validation is the default and the
private exception applies only to this pfSense read. Restore validation once
the router certificate and executor trust are ready.
The singular DHCP endpoint selects the interface by `id` and checks the returned
`id`; pfREST may render the `interface` field as a display name. A failed TLS or API read
refuses the reservation. Verify that source with a read-only refusal run before
reserving production addresses.
Report mode does not contact pfSense and remains read-only.

### Service Deployment Workflow

Plan 15, change `service-deployment-workflow`. The step registry is
`platform/workflows/service-onboarding/registry.yml`; each executor and snapshot records one
step result through `tasks/emit-step-result.yml`. All of these run with `-e target_service=<group>`
except the collector and the custom-fields converger, and all are read-only except where noted.

| Playbook | Purpose |
|----------|---------|
| `lookup-service-inventory.yml` | Step lookup-inventory: the declared VM spec is complete, NetBox records the declared address as reserved or active, and no other host claims it. Takes `target_service` as the service name, like `provision-vm.yml` |
| `validate-address-free.yml` | Step validate-address: the address is not live in the pfSense ARP table (`skip` when every MAC the ARP table holds for the address is on a NIC of the service's own running VM), and the NetBox VM record exists: exactly one, in a Proxmox cluster discovery maintains. It writes that record, `planned`, in the Proxmox cluster discovery maintains, under the tenant and site discovery writes it under (a declared one that NetBox does not hold exactly once refuses the step), with the scoped `vm-recorder` token (view/add VMs; view clusters, tenants, sites) |
| `snapshot-service-assessment.yml` | The one input to the service assessment: the committed compose services (image and ports, no environment), running containers, practices |
| `snapshot-firewall.yml` | The one input to the firewall assessment: listening sockets, ufw state, published container ports, the declared firewall vars |
| `snapshot-access.yml` | The one input to the role and access assessment: Authentik app-catalog entries, blueprints and OpenBao policy files for the service |
| `instrument-host-o11y.yml` | Step instrument-host: the receiver's bounded node exporter on every host of the group (host network, declared RFC 1918 `o11y_host_exporter_bind` and `o11y_host_exporter_port`), probed from the o11y receiver before `config/scrape.d/host-<group>.yml` declares it, Prometheus reloaded (a rejected reload restores the previous file), then `up` and `node_memory_MemAvailable_bytes` required per host. Writes; check mode writes nothing and records `skip` when it would change something |
| `verify-service-persistence.yml` | Step systemd-enablement: every container has restart policy `always` (podman's boot unit starts nothing else), or `"no"` when it is a declared one-shot (`agent-cloud.one-shot` label) that exited 0; rootless podman has linger, its boot unit and the container retry timer (`agent-cloud-container-retry.timer`); rootful podman (`podman_rootful: true`) has the system `podman-restart.service`, and a container off `always` passes only when the service's enabled `agent-cloud-boot-<service>.service` names it (read back from the unit file); each podman boot unit must keep the containers that started when another one fails (`SuccessExitStatus=125`, a drop-in on podman's own unit). Fails on an empty container selection. On a Docker host outside the local development inventory, a `docker.service` that is not enabled fails the run. A service running from outside the monorepo declares `compose_working_dir` |
| `verify-service-health.yml` | Step service-validate: HTTP 200 from the declared `health_url`, or `service_url` + `health_path`. Probed from the executor, or from the host itself when the host sets `health_probe_on_host: true` (for a port published on loopback only or firewalled to the Caddy host). A probe that cannot connect records "answered -1"; one whose module could not run at all records "answered no response" |
| `ensure-service-persistence.yml` | The setup half of systemd-enablement: linger plus podman's user boot unit (rootless), the system `podman-restart.service` (rootful) or `docker.service` (Docker). A rootful service whose containers are off `always` (chosen by policy; a declared one-shot on `"no"` excepted) also gets `agent-cloud-boot-<service>.service`, a oneshot `podman start <names>` unit, enabled and never started, removed once none needs it; a rootless one is refused by name. The Ubuntu 24.04 podman (4.9.3) cannot change a restart policy in place. Boot settings only; it restarts no container at deploy time. Rootless podman also gets the container retry timer (`agent-cloud-container-retry.timer`), which starts a `restart: always` container that podman 4.9.3 left down after a crash or a failed start, within about 90 seconds. A drop-in on podman's boot unit, and a line in the per-service unit, keep the containers that started when another one cannot (`docs/LESSONS.md` L-084). An empty or failed container listing fails the run. A `target_service` that matches no inventory group with hosts is refused before any change |
| `inspect-host-containers.yml` | Read-only: the containers on exactly one host, per engine (the connecting user's and the dedicated account's rootless podman (a declared `linger_user`, else `github_runner_account`), rootful podman, Docker), with the engine version, each container's state, restart policy and compose working directory; for onboarding a host with no service group and for finding which engine and account own a service's containers. The inspect format is passed as a `command` argv, because production Semaphore's Ansible re-templates `environment:` values |
| `inspect-service-runtime.yml` | Read-only Semaphore diagnostic for one populated `*_svc` inventory group; reports existing container names, states, exit codes, OOM-killed flag, restart counts, health status and start/finish times (why a container restarts), including stopped containers; never environment, logs or engine error text |
| `provision-netbox-custom-fields.yml` | Converge the workflow's NetBox custom fields to their declaration through the Django shell. Writes, and refuses to retype a field |
| `collect-service-conformance.yml` | The ONLY writer of workflow status: per-template Semaphore history (newest 1000 tasks each; a full window is reported, and marks the services it can hide) → newest result per service and step, with the status NetBox already holds merged underneath so an older result is kept everywhere → NetBox custom fields (scoped view/change-VM token) and Loki. The live template `Collect Service Conformance (Dev)` runs from `dev` (repository record `agent-cloud dev`) on a `*/15 * * * *` schedule declared in `platform/semaphore/templates.yml`; no `main`-bound copy is published; production runs the collector only through the `(Dev)` template until promotion. Whether the schedule is live in production is not verified from this repository. Its dry run is the read-only failure report. A host that sets `service_conformance_tracked: false` (default true) is not mapped to a service (a group takes its service from its first tracked host), so a non-service host that borrows a `service_name` (the DGX drill hosts) never shows as a service that has not run |

### Infrastructure
| Playbook | Purpose |
|----------|---------|
| `install-docker.yml` | Install Docker CE from official repo (idempotent) |
| `install-qemu-guest-agent.yml` | Install `qemu-guest-agent` on existing VMs (idempotent); refuses a VM without the Proxmox guest-agent channel. Enable that channel first with `resize-vm.yml`, which converges `agent=1` (a running VM needs `allow_reboot=true` to pick it up) |
| `resize-vm.yml` | Converge a live VM's cores/memory/disk and its guest-agent option (`agent=1`, per-host opt-out `vm_agent: false`) to its declaration, plus the CPU model when the host declares `vm_cpu` (a named `x86-64-v3`/`v4` model is refused unless the node reports the flags it needs, `tasks/assert-node-cpu-model.yml`); grow-only disk, opt-in reboot, and a run without `allow_reboot` is a safe preview |
| `migrate-vm.yml` | Move ONE existing declared VM to its inventory's `vm_node` (target node and `vm_disk_storage`, as code). `move_mode` `stopped` (default): a running guest is shut down, moved, and started on the new node. `move_mode` `running`: the guest keeps running while Proxmox copies its memory and disks; refused for a guest that is stopped, has a snapshot or has CPU model `host`. OpenBao's and Semaphore's VMs move only in `running`. `start_after` (default true) also starts a stopped guest, and a stopped VM already on `vm_node` is started there. Refuses unless the live VM matches vmid+name, the launch names the vmid in `confirm_migrate`, Proxmox's migrate precondition allows the destination, the VM is not HA-managed, it carries no local device or non-cloud-init CD drive, and every drive of the guest is on Proxmox's own list of disks to copy (a disk on a storage marked shared is not); a configured or declared `vm_cpu` the destination cannot back is refused before shutdown. Recovery starts only a guest it was running, on the source or the declared node, bounded by `start_wait_retries`. When its guard fails, as while OpenBao does not answer, it starts nothing and gives the guard's reason and what to do. `migrate_wait_minutes` (default 60) bounds the migrate wait. Does not change the CPU model (Resize VM does, after) |
| `attach-pbs-data-disk.yml` | Re-run the pinned thick-LVM preflight, then attach only the declared PBS VM's 512-GiB `scsi1` virtual disk through the Proxmox API; check mode is read-only and config-digest guarded |
| `prepare-pbs-guest-data-disk.yml` | Require the VMID-derived `ac-pbs-data-<vmid>` whole-disk serial and exact size, refuse nonblank/ambiguous devices, create ext4 only on that guest virtual disk, mount by UUID at `/srv/pbs-data`, and verify readback; check mode reads and validates only |
| `configure-pbs.yml` | Install and configure PBS on the one declared Debian guest through an explicit private repository-channel choice; re-prove the serial-pinned UUID mount and shared no-follow datastore-path containment before writes, then verify PBS health and datastore policy |
| `install-podman.yml` | Install Podman + podman-compose + uidmap (idempotent); optional `podman_docker_cli` adds the `docker` CLI shim (podman run as a CLI) for consumers that shell out to a docker binary; optional `podman_docker_api_client` instead installs only Docker's CLI client (`docker-ce-cli`, pinned by `podman_docker_api_client_version`, no Docker engine) for a consumer that points it at a podman API socket with `DOCKER_HOST`, as the GitHub runner does. The two are mutually exclusive |
| `deploy-github-runner.yml` | Install + register one self-hosted GitHub Actions runner. Registration token minted on the CONTROLLER — the host is firewalled away from OpenBao by design |
| `manage-github-runner-group.yml` | Converge the org runner group's repository access list as code. REFUSES to run if any declared repo is public. Read-only unless `-e dry_run=false` |
| `grow-o11y-root.yml` | Grow the o11y receiver's LVM ext4 root into its virtual disk online (partition, PV, LV, filesystem); refuses any other layout, plan-only under `--check` |
| `grow-github-runner-root.yml` | The same online root grow for each host in `github_runner_svc`; every grow playbook imports `tasks/grow-root-lvm.yml` |
| `grow-semaphore-root.yml` | The same online root grow for the Semaphore host (`semaphore_svc`), run from Semaphore against its own host; no reboot, no restart of Semaphore. Run Resize VM first if the Proxmox disk has not been grown. Needs headroom to start; a 100%-full root is recovered operator-side over SSH (MISTAKES 1.18). |
| `grow-console-root.yml` | The same online root grow for the console host (`console_svc`), through the shared `tasks/grow-root-lvm.yml`; no reboot, no unmount, no container restart. Run Resize VM first if the Proxmox disk has not been grown. |
| `grow-plane-root.yml` | The same online root grow for the Plane host (`plane_svc`, 64G disk cloned from the 20G template), through the shared `tasks/grow-root-lvm.yml`. Run after Provision VM, before Deploy Plane |
| `grow-agentgateway-root.yml` | The same online root grow for the agentgateway host (`agentgateway_svc`), through the shared `tasks/grow-root-lvm.yml`; no reboot, no unmount, no container restart. Run it after the Proxmox disk is grown; the site-config disk declaration must match the live disk before Resize VM runs |
| `grow-netbox-root.yml` | The same online root grow for the NetBox host (`netbox_svc`), into the free space of its volume group, through the shared `tasks/grow-root-lvm.yml`; no reboot, no unmount, no container restart |
| `reboot-host.yml` | Reboot ONE declared host and wait for it; refuses unless the group holds exactly one host named in `confirm_reboot` |
| `reboot-proxmox-node.yml` | Dev-bound, reboots ONE named Proxmox node with Ceph `noout` set around the reboot, behind a `confirm_reboot` that must equal `target_node` and an approval for each real run. It proves the node rebooted by an uptime below the reading taken before the request and at or below the seconds since the request, then proves every declared onboot VM on that node runs again. `reboot_action` `clear-noout` only clears a `noout` left by an interrupted run and never reboots. The dry run sends only reads |
| `mount-caddy-certs.yml` | Add a read-only `/etc/caddy/certs` volume to the central Caddy's hand-maintained compose file (after proving Caddy runs from `caddy_compose_dir`); recreate only on change, restoring the previous file on failure |

### Local-Dev Conventions (Phase 0A, `plan/archive/development/LOCAL-DEV-DEPLOYMENT.md`)

- **Path vars:** playbooks reference `local_monorepo_dir` (clone location) and `local_home_dir` (convenience-symlink base) with `/home/{{ ansible_user }}` defaults — unset means byte-identical prod behavior; local inventories override them for macOS paths.
- **Compose overlay:** `lib/common.sh`'s `compose()` appends `compose.local.yml` only when `LOCAL_MODE=true` **and** the overlay file exists; covered by `platform/tests/suite/common_sh.rs`.

### Local-Dev Bootstrap

`bootstrap-local-dev.yml` (run with `--tags bootstrap`; the only playbook
permitted to run unorchestrated — Critical Rule #1 bootstrap exemption via
`_bootstrap_play: true` + the tag) provisions the local control plane:
persistent-file OpenBao + local AppRole + `LOCAL_FAKE_` fixture seeds, a pinned single-container
Semaphore (SQLite), an automatically-created API token, project resources, and
the full template catalog (`templates.yml` + `templates-local.yml`).
State is under `~/.agent-cloud-local/` (including `credentials.env` and local
OpenBao initialization material). See [`docs/LOCAL-DEV.md`](../../docs/LOCAL-DEV.md).

### Composable Task Library

These reusable tasks are the building blocks for all playbooks. See `plan/architecture/01-automation-model.md` for the full architecture. (That content
used to live in `AUTOMATION-COMPOSABILITY.md`, which is now under `plan/archive/`.)

| Task | Status | Purpose |
|------|--------|---------|
| `tasks/manage-secrets.yml` | Implemented | Fetch/generate secrets from OpenBao, template env files via Jinja2 |
| `tasks/manage-approle.yml` | Implemented | Create/update AppRole + HCL policy, store credentials in OpenBao |
| `tasks/manage-diode-credentials.yml` | Implemented | Create fresh Diode orb-agent OAuth2 credentials via NetBox plugin API |
| `tasks/deploy-orb-agent.yml` | Implemented | Start privileged orb-agent with vault-integrated agent.yaml config |
| `tasks/clean-service.yml` | Implemented | Destroy containers, volumes, runtime dir, and clone for full rebuild. Refuses first unless `-e confirm_reset=<host>` names the play's host(s) (`tasks/assert-reset-confirmed.yml`) |
| `tasks/assert-reset-confirmed.yml` | Implemented | Destructive-reset confirmation: `confirm_reset` must equal the play's host list from `ansible_play_hosts_all` (sorted, comma-joined), never `inventory_hostname`, which an extra var can set |
| `tasks/assert-containers-stable.yml` | Implemented | Deploy verify: every container of the service is running (a declared one-shot exited 0) and no restart count climbs across a settle window (`_acs_settle_seconds`, default 30). A read, so it runs under `--check`. Wired into Deploy Plane (`docs/MISTAKES.md` 2.34) |
| `tasks/clone-and-deploy.yml` | Legacy | Clone monorepo, symlink, run deploy.sh, health check (used by legacy services) |
| `tasks/apply-openbao-policy.yml` | Implemented | Apply a single OpenBao policy from an .hcl file |
| `tasks/seed-discovery-credential.yml` | Implemented | Copy/update one credential set at a discovery/* vault path |
| `tasks/update-vault-field.yml` | Implemented | Read a vault secret, update a specific field, write back |
| `tasks/install-podman-compose.yml` | Implemented | Verify podman + `podman compose` / `podman-compose` is callable (Linux apt / macOS Homebrew) |
| `tasks/place-monorepo.yml` | Implemented | Put the monorepo on the target (clone in prod, copy the working tree in local-dev) — the shared Phase-1 preamble. The local copy reports `changed` only for a transfer, a created or retargeted symlink, a deletion or a mode change on a non-symlink (`filter_plugins/rsync_itemize.py`), so a second deploy of an unchanged tree reports none. Its first task refuses a `local_mode` that disagrees with the inventory (`tasks/assert-local-mode-identity.yml`) |
| `tasks/enable-linger.yml` | Implemented | Linger plus podman's user boot unit, so rootless `restart: always` containers survive a reboot. Included by `place-monorepo.yml`; optional `linger_user` for a dedicated service account. Its first task refuses a `local_mode` that disagrees with the inventory (`tasks/assert-local-mode-identity.yml`) |
| `tasks/assert-local-mode-identity.yml` | Implemented | Refuse a `local_mode` that disagrees with the inventory: local-dev means every host but `localhost` is named `<name>-local` (filter `local_dev_inventory`, read from `groups`, which `-e` cannot set). Included first by `place-monorepo.yml`, `enable-linger.yml`, and Phase 1 of `deploy-skynet.yml` and `deploy-launch-gate.yml` |
| `tasks/assert-smtp-settings.yml` | Implemented | Refuses an SMTP name given on the command line, a required SMTP setting that is missing, null or blank while mail is on, and `smtp_starttls` off outside local-dev. Include it first in every play that renders mail settings. Mail is off when `smtp_host` is unset, empty, null, `false` or `0` |
| `tasks/assert-podman-keep-id.yml` | Implemented | Refuse a podman older than 4.3 (or a failed read, or another engine) before userns keep-id is used. Included after `place-monorepo.yml` by the deploys of skynet, OPA, agentgateway and the launch gate, each under its own `when`; input `_apk_for` names the caller in the refusal |
| `tasks/assert-podman-pasta.yml` | Implemented | Refuse a host whose podman has no pasta (`podman info` names none) before a service on `network_mode: pasta` is stopped. Included after `place-monorepo.yml` by weft's workspace and front-door plays, whose board and door must see the Caddy host's address rather than a rootless bridge's (weft #580); input `_app_for` names the caller in the refusal |
| `tasks/weft-bind.yml` | Implemented | Refuse a `weft_board_bind` / `weft_door_bind` (or `ansible_host`, their default) that is not an IP address (a host name; podman publishes a port only on an IP literal), an IPv6 address with a zone, or a wildcard or loopback under any spelling (`::0`, `0::1`, `::ffff:7f00:1`), compared as addresses by stdlib `ipaddress` in `filter_plugins/weft_addresses.py`, outside local mode, before anything stops. An IPv6 bind is rendered bracketed (filter `weft_host_for_port`) wherever a port follows it: the `.env` the compose port lines and the door's readiness URL read, and `caddy-site.j2`'s upstreams. On pasta a connection keeps its source address, so through such a bind every process on the VM arrives as 127.0.0.1, which the board's `ingest_from` admits for its healthcheck. Also refuses a trusted-proxies entry wider than a `/32` (`/128`), and a trusted-proxies or `weft_board_ingest_from` entry holding the VM's default gateway (gathered here, since every weft play runs `gather_facts: false`) or `169.254.1.2`, which is how a process on the VM arrives under pasta. Included by `tasks/weft-release.yml` for both roles, in a deploy and a rollback |
| `tasks/assert-bao-transport.yml` | Implemented | Refuse to send secret material over public cleartext. Included by every play reaching OpenBao, and by other token-receiving endpoints via `_assert_url_label` |
| `tasks/assert-seed-inputs-declared.yml` | Implemented | Refuse, before the AppRole login, a seed run whose environment carries a seed input (`BAO_VALUE`, `SEED_*`) its template does not declare. Lists variable names only. Included by both isolated seed playbooks |
| `tasks/assert-bao-addr-declared.yml` | Implemented | Refuse, before the AppRole login, an OpenBao address other than the one the run's inventory file declares under top-level `all.vars` (an extra var would override it). Included by both isolated seed playbooks. Catches drift, a plain stray address; it does not stop a templated extra var, so launch and environment-edit permission is the boundary (`docs/MISTAKES.md` 1.15) |
| `tasks/assert-bao-seed-access.yml` | Implemented | Prove, from the token's own capabilities and without reading a value or writing, that it may seed one KV-v2 path: `create` for a missing path, `patch` for an existing one. Names the missing capability. Included by both isolated seed playbooks |
| `tasks/wait-for-apt.yml` | Implemented | Wait for cloud-init and the dpkg lock on a freshly provisioned host, so an install right after provisioning does not fail on a transient lock |
| `tasks/add-docker-apt-repo.yml` | Implemented | Add Docker's signed apt repository (source only); shared by `install-docker.yml` (the engine) and `install-podman.yml` (`podman_docker_api_client`, the CLI client only) |
| `tasks/site-config-clone.yml` | Implemented | Clone site-config into a scratch dir on a fresh `<prefix>-<UTC>-<6hex>` branch by default; optional reviewed-base mode supports deterministic proposal reuse. Deploy key is written 0600 inside the scratch dir; uses `IdentitiesOnly` and pinned GitHub host keys |
| `tasks/site-config-push.yml` | Implemented | Stage ONE path, commit if changed, and push. Optional guarded mode rechecks reviewed integration tip and proposal-ref absence before push and verifies both refs after; never force-pushes. Caller wipes scratch in `always:` |
| `tasks/backup-ssh-key-to-site-config.yml` | Implemented | Write one SSH keypair into the site-config clone (0600/0644), idempotent, refuses to clobber a differing key. The single implementation shared by the generator and the backup playbook |
| `tasks/materialise-ssh-key.yml` | Implemented | Put ONE SSH private key on the runner for an `ssh -i` probe: a 0700 scratch dir holding the key at 0600 plus the `known_hosts` path every probe passes as `UserKnownHostsFile`, so no run writes the runner's own, result fact of paths only, only the write `no_log`. Runs under `--check` too (the runner-scratch class, plan 08), so dry runs still test key auth. The single implementation used by `distribute-ssh-keys`, `harden-ssh` and `verify-host-access` |
| `tasks/remove-ssh-key.yml` | Implemented | Wipe what `materialise-ssh-key.yml` made. Include it from the `always:` of the same block (an include cannot carry `always`); refuses any directory the materialise task did not create |
| `tasks/pin-ssh-host-key.yml` | Implemented | Read the target's own SSH host key over the existing Ansible connection and write it (`[host]:port` off 22) into a materialised scratch `known_hosts`, so every probe runs `StrictHostKeyChecking=yes`. Semaphore disables Ansible host-key checking, so the pin binds a probe to the host this run reached, not to a long-lived trust root. Used by `distribute-ssh-keys`, `harden-ssh` and `verify-host-access` |
| `tasks/distribute-ca-root.yml` | Implemented | Distribute the internal CA root to a host's trust store |
| `tasks/distribute-caddy-site.yml` | Implemented | Place a per-service Caddy site fragment (composable Caddy model) |
| `tasks/mint-internal-cert.yml` | Implemented | Mint a certificate from the internal step-ca |
| `tasks/issue-internal-leaf.yml` | Implemented | Issue ONE declared leaf from the internal CA with its key generated on the consumer; entered through `mint-internal-cert.yml` when `_mint_name` is set |
| `tasks/manage-cloudflare-record.yml` | Implemented | Create/update one Cloudflare DNS record |
| `tasks/registry-login.yml` | Implemented | Authenticate the container engine to a registry |
| `tasks/resolve-become-password.yml` | Implemented | Resolve the bootstrap sudo password from OpenBao before privileged tasks; leave sanitized status visible |
| `tasks/emit-step-result.yml` | Implemented | Record one workflow step result per include with `set_stats` (aggregated `step_results` list, last one also as `step_result`), so a run covering several steps records each; runs in check mode too. Refuses, recording nothing, when any of its inputs arrives as an extra var — an extra var outranks the include vars the executor computes, so `-e step_result_status=pass` would forge a failed step's result (it checks whether each input NAME is in `hostvars`, which holds extra vars but not include vars, so a templated extra var that renders differently per task cannot slip past; `workflow_id` stays an extra var by design). The seven input names (`step_result_*`, `_step_result_record`) are therefore RESERVED: pass them only as include vars, never as an inventory var (site-config included), `set_fact` or `register`, which `hostvars` also holds and the task refuses alike |
| `tasks/list-service-containers.yml` | Implemented | The containers one service's compose project created, by the compose `working_dir` label (project names are not stable per service): the monorepo deploy path, or `compose_working_dir` for a service still running from a legacy directory; listed as root when `podman_rootful: true`. A read |
| `tasks/netbox-api-headers.yml` | Implemented | NetBox API headers for a stored token: `Bearer` for a v2 `nbt_` token, `Token` for a legacy v1 one |
| `tasks/assert-local-discovery-scope.yml` | Implemented | Confine discovery to local-dev: the target allowlist is observed from the engine's networks, and no targets means discovery is disabled |
| `tasks/bao-merge-keys.yml` | Implemented | Merge keys into one OpenBao KV-v2 path with merge-patch (siblings preserved, create with CAS, write verified) |
| `tasks/provision-semaphore-service-identity.yml` | Implemented | The shared body of a service's own Semaphore identity, included by the console, skynet and launch-gate identity plays after they refuse a loopback override and an undeclared production project: transport guard, account, project membership at `_svc_role`, the token mint into `secret/<_store_path>` (merge, siblings kept), and the proof (a `tasks/last` read answers 200; the launch probe answers `_svc_launch_status`, 403 for guest, 404 for task_runner) |
| `tasks/push-loki-lines.yml` | Implemented | The one direct push to Loki's push API; the caller decides with the required `push_loki_must_succeed` whether a non-204 fails the run |
| `tasks/require-tmpfs-remote-tmp.yml` | Implemented | Prove a writable tmpfs for Ansible's remote temp with `raw` only, before any module is copied to a host whose root may be full |
| `tasks/agw-probe.yml` | Implemented | The one gateway probe path: a `uri` call to the gateway's published port, presenting a client leaf when listener TLS is on |
| `tasks/agw-probe-resolution.yml` | Implemented | Resolve the gateway server leaf's SAN on the probing host: the interim marked hosts line, or the internal zone once `agw_internal_dns_authoritative` is declared |
| `tasks/agw-validate-config.yml` | Implemented | Validate one gateway config file (`_agw_vc_config`) with the pinned image's `--validate-only` before any container is recreated; shared by the deploy and the inference-route rollback; output hidden (it can echo config values), only an allowlisted failure category is shown; `_agw_vc_in_check_mode` also runs it under `--check` |
| `tasks/agw-legacy-key-check.yml` | Implemented | Shared-key retirement check: record the shared vLLM key's fingerprint once at `legacy_shared_key_sha256` and compute whether it has been rotated away (`_legacy_key_unrotated` for the retirement verdict, `_legacy_key_rotated` so the verify skips the grace-period admission probe after a rotation before expiry, when the pre-rotation key is no longer held); prints nothing |
| `tasks/assert-orchestrated.yml` | Implemented (unwired) | Critical Rule #1 as code: refuse deploys outside a Semaphore environment; bootstrap exemption requires `_bootstrap_play: true` + `--tags bootstrap`. Wiring blocked on marker verification (`plan/archive/development/LOCAL-DEV-DEPLOYMENT.md` §11) |

Planned tasks (not yet implemented):

| Task | Purpose |
|------|---------|
| `tasks/sparse-checkout.yml` | Sparse-clone monorepo for specific service paths |
| `tasks/setup-runtime-dir.yml` | Create ~/services/<name>/, symlinks to clone |
| `tasks/run-deploy.yml` | Execute deploy.sh from runtime dir (passes CLONE_DIR) |
| `tasks/verify-health.yml` | Health check a service endpoint with retry/backoff |
| `tasks/write-secret-metadata.yml` | Not built (planned; `plan/architecture/01-automation-model.md` marks it `[PLANNED]`). Would write KV v2 custom metadata after a secret store |
| `tasks/rotate-credential.yml` | Generic Create-Verify-Retire rotation wrapper |
| `tasks/revoke-service-credentials.yml` | Revoke AppRole secret_id + delete Hydra clients |

## Adding a New Service

For the complete onboarding checklist (7 phases, all tiers), see `plan/architecture/02-service-onboarding.md`.

**Quick reference for the composable pattern (preferred for all new services):**

1. Create `platform/services/<name>/deployment/` with `deploy.sh` (container-lifecycle only), `compose.yml`, and `templates/*.j2`
2. Define `_secret_definitions` and `_env_templates` for the service
3. Create `platform/playbooks/deploy-<name>.yml` using composable tasks: `manage-secrets.yml` -> deploy.sh -> verify
4. Create `platform/playbooks/clean-deploy-<name>.yml` using `tasks/clean-service.yml`; its template needs the required `confirm_reset` survey variable (`test_clean_deploy_confirm.py` fails without it)
5. Add host to site-config inventory with `service_name`, `monorepo_deploy_path`, `service_url`
6. Add Semaphore templates to `platform/semaphore/templates.yml`, run `setup-templates.yml`
7. Generate SSH key pair, store in OpenBao, run `distribute-ssh-keys.yml`, and confirm the
   pair reached site-config — `generate-service-ssh-key.yml` writes it there when passed
   `site_config_dir`, and the `Back Up Service SSH Key` template copies an existing pair out. A key
   that lives only in OpenBao cannot be used from a workstation, so the operator half of
   the two-path access proof cannot be performed and the host cannot safely be hardened
8. Optionally provision a dedicated AppRole via `tasks/manage-approle.yml`

**Legacy pattern (for services not yet migrated):**

1. Add the service to the inventory (private repo) under `agent_cloud` with `service_name` and `monorepo_deploy_path`
2. Create `platform/services/<service>/deployment/deploy.sh` (idempotent, sources `../../lib/common.sh`)
3. Create `deploy-<service>.yml` wrapper (import `deploy-service.yml` with `target_service: <service>_svc`)
4. Create `update-<service>.yml` wrapper (import `update-service.yml`)
5. Create Semaphore task templates pointing at the wrapper playbooks
6. Generate an SSH key pair, store in OpenBao at `secret/services/ssh/<service>`
7. Run `distribute-ssh-keys.yml` to deploy the key to the VM

Note: The legacy pattern is maintained for backward compatibility. All new services should use the composable pattern.

## Dependencies

Declared in `collections/requirements.yml` and, with the same content, `platform/playbooks/collections/requirements.yml` (auto-installed by Semaphore from the collections' GitHub repositories, pinned by commit):
- `community.hashi_vault` — OpenBao/Vault lookups
- `ansible.posix` — `authorized_key` module
