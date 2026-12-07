# authentik service — architecture (context for agents)

Authentik as the platform's central **IdP / SSO**. Read with the root
[`AGENTS.md`](../../../../../AGENTS.md) and the plan it implements:
[`plan/development/02-sso-auth.md`](../../../../../plan/development/02-sso-auth.md).

## What it is

- **Central identity + SSO** for every agent-cloud service. OIDC provider +
  Caddy `forward_auth` gate the apps; one login, one user store.
- **Four containers:** `server` + `worker` (same image, different command) on
  **Postgres** + **Redis/valkey** (the worker's broker — matches NetBox's
  valkey choice). The worker applies **blueprints** (config-as-code) on boot.

## How it runs

- **Behind central Caddy.** Authentik serves plain **HTTP on container :9000**
  (`AUTHENTIK_LISTEN__HTTP=0.0.0.0:9000`); Caddy terminates TLS in front and
  reaches it by name on the `local-dev` network (`authentik-server:9000`). The
  published loopback port is for host debugging only — `127.0.0.1:9300` locally
  (step-ca owns `:9000`), mapping to the container's `:9000`.
- **Composable, no fork.** `compose.yml` is env-parameterized (image/ports);
  `compose.local.yml` is a slim overlay (caps, `label=disable`, joins
  `local-dev`). `deploy.sh` is container-lifecycle-only — no secret generation.
- **Secrets from OpenBao** (`secret/services/authentik`): `secret_key`,
  `bootstrap_password` (initial `akadmin`), `bootstrap_token` (initial API
  token), `db_password`. Rendered into `.env` (gitignored, 0600) by
  `deploy-authentik.yml` → `manage-secrets.yml`. Keys never live in the repo.

## Config-as-code (blueprints)

`deployment/blueprints/*.yaml` is the committed library, and it is not mounted directly.
`deploy-authentik.yml` renders the shared blueprints and each enabled app's blueprint
(from `app-catalog.yml`) into `blueprints-active/`, next to `compose.yml`. The server and
the worker mount that directory read-only at `/blueprints/custom` (`compose.yml`), and the
worker applies the mounted files on boot. `blueprints-active/` is gitignored
(`deployment/.gitignore`) and assembled on each deploy. The seed creates an `agent-cloud`
group. Flows, OIDC providers, and per-app gating are added to the library and listed in
`app-catalog.yml` as services are onboarded — never click-configured in the UI (that would
drift from code).

## Platform administrators — one declared list

Every member of `platform-admins` (the Authentik superuser group, the top role in every
SSO'd app) is declared in ONE list, `platform_admins`, and rendered from it: the account
blueprint (`deployment/templates/platform-admins.yaml.j2` → `blueprints-active/platform-admins.yaml`),
the worker env's password lines (`deployment/templates/env.j2`) and the OpenBao password fields
(`platform/playbooks/vars/secret-declarations/authentik.yml`) are all looped over the same
entries. The gateway deploy derives a per-person identity from the same list
(`platform/playbooks/vars/platform-admins.yml` is the shared reader). There are no fixed
admin blocks any more (`stray-admin.yaml`, `agent-cloud-admin.yaml`, `service-account.yaml`
and the admin entries of `platform-users.yaml` were replaced by the render).

Each entry (a mapping):

| Field | Meaning |
|---|---|
| `key` | lowercase slug; upper-cased it is the worker env prefix and `<key>_password` is the existing OpenBao field, so it MUST equal today's name (`stray_admin`, `agent_cloud_admin`, `wisward`, `jacob`, `svc_automation`) — changing one re-keys a stored password |
| `username` | the Authentik username; changing it declares a SECOND account, it does not rename the first |
| `name`, `email` | display name and address; `email` is required except for a service account |
| `type` | optional, Authentik only: `user` (default) or `service_account` (path `users/service-accounts`, no email, no password; its API token entry is rendered with it from `SERVICE_ACCOUNT_TOKEN`; at most one) |
| `agw_identity` | optional, gateway only; Authentik ignores it |

Where the list comes from: an inventory that sets `platform_admins` REPLACES the default
entirely (it is a whole list, not a merge). With none set, the default in
`platform/playbooks/vars/platform-admins.yml` is built from the per-user vars site-config
already declares (`wisward_*`, `jacob_*`, `stray_admin_email`) with the same defaults the old
fixed blocks used, so an inventory that has not adopted the list renders exactly what it
rendered before. Real values live in site-config; this repo carries placeholders only
(`.test` addresses). The shape is documented in `platform/inventory/local-dev.yml.example`.

The bootstrap `akadmin` (`AUTHENTIK_BOOTSTRAP_*`) is not a blueprint user and is not in
`platform-admins`; it stays as the first-boot break-glass superuser and is outside the list.

`platform_admins_exceptions` (names only, default empty) names `platform-admins` members that
are deliberately NOT in the list. It exists for the drift guard below and nothing else.

The gateway side: the same list is read by `deploy-agentgateway.yml`, gated by the inventory flag
`agw_admin_identities_enabled` (default false), which derives one personal gateway identity per entry
(`agw_identity`, else `username`). With the gate on, `platform_admins` must be declared at a scope the
gateway host sees too; the shared default is built from per-user variables that exist only on the
Authentik host. The declared list and the declared retired list (`platform_retired_accounts`) are in
site-config; this repository holds placeholders. Variables:
`platform/services/agentgateway/deployment/README.md`, "MCP and the declared admin list: variables".

The list is validated before anything acts on it, by `platform/playbooks/tasks/validate-platform-admins.yml`
(the deploy includes it before it reads the usernames): a lowercase slug key, a username, a name, an email
unless a service account, no duplicate key or username, at most one service account, and no key whose
`<key>_password` field or own name is a non-user secret (database, bootstrap, secret key, OIDC client
secrets, the service-account token).

**What the credential print may print is not derived from the list.** `platform_admins` can arrive from an
inventory or an extra var, so anything built from it would let a launcher declare an entry and print its
password. `print-platform-user-credentials.yml` instead allows the users blueprint's own `!Env X_PASSWORD`
entries plus the committed constant `_platform_admins_printable_keys` in `vars/platform-admins.yml` (`wisward`
and `jacob`, the two administrators that were printable before the list existed). The break-glass and operator
admins are not in it. The constant's underscore name cannot be overridden as an extra var
(`refuse-internal-extra-vars.yml`), and each key must still be a plain slug that names no static secret.

Identity (username, name, email) is baked into the rendered blueprint; a password never is
(`!Env <KEY>_PASSWORD`), because that file is world-readable on the host.

## Retiring an account

A retired account is declared, not deleted by hand. Name its username in the site-config
inventory list `platform_retired_accounts` (default empty) and run Deploy Authentik:

1. If the account is a platform administrator, remove it from `platform_admins` in the same
   change. The deploy refuses a username that is both retired and active (an administrator, or a
   user the users blueprint creates, including env.j2 defaults, or a declared
   `platform_admins_exceptions` member; names are compared without regard to case), and refuses the
   system accounts `akadmin`, `AnonymousUser` and `ak-outpost-*`, before it applies anything.
2. The deploy renders `deployment/templates/platform-retired.yaml.j2` into `blueprints-active/platform-retired.yaml`:
   one `state: absent` `authentik_core.user` per name. With an empty list nothing is rendered and a
   stale copy is pruned, so a platform that retires nobody carries no extra blueprint.
3. The verify step expects that blueprint applied and every listed name gone from the live API;
   a name that still resolves fails the deploy.
4. For a gateway admin identity, also revoke its key: `Manage agentgateway Client Key` with
   `action=revoke` (the identity must already be out of `platform_admins`).

The list joins the set the legacy `*_LEGACY_USERNAME` variables (the users blueprint's `state: absent`
entry) feed, so one guard and one verify cover both. New retirements use the list; no blueprint or
`env.j2` line is added per account. The initial password in OpenBao (`<key>_password`) of a retired
administrator is not deleted by this.

## Verify — the deploy reads the live state back

Blueprint application is **asynchronous** in the worker: a deploy that placed the files
and saw a healthy server has proven only that the files landed. So the last step of
`deploy-authentik.yml` renders `deployment/templates/verify-users.py.j2` and runs it inside
`authentik-server` (bootstrap token from the container env, same as the OIDC check).
It fails the deploy unless:

- every blueprint **this deploy assembled** (shared + enabled apps + `zz-sso-bindings` + `platform-admins`, plus `platform-retired` when the retirement list is non-empty)
  has an API record under `custom/` **and** its status is `successful` — a file the
  worker never discovered has no record at all, which is why the expected set is
  derived from what was placed, not from what the API lists;
- every account the users blueprint declares present exists, is active, and is in at
  least one group (a `!Find` that matched nothing leaves a user every gate refuses);
- every account declared `state: absent` (the users blueprint's legacy entry and `platform_retired_accounts`) is gone;
- **drift guard:** the members of `platform-admins`, read from the group itself, equal the
  declared administrator list plus `platform_admins_exceptions` in both directions. A member
  added by hand in the UI, or by a blueprint block outside the list, fails the deploy
  naming the account — it would otherwise hold the admin tier with no record and no
  gateway identity.

It prints usernames, group names and blueprint statuses — never a credential. Handing
a new user their first login waits on this step passing.

## Embedded outpost permissions (AC-1135)

The Caddy `forward_auth` gates are served by Authentik's embedded outpost. The outpost loads an
application only if its service account (`ak-outpost-*`) holds view permission on that proxy
provider: `/api/v3/outposts/proxy/` filters by it. Authentik grants the permission in
`Outpost.build_user_permissions`, from the worker task `outpost_post_save`. The signals that
queue that task call `.delay()` at once, not on commit (`authentik/outposts/signals.py` in
2024.12.3), and a blueprint is applied inside a transaction twice: once as a validation that is
always rolled back, then for real inside `atomic()` (`authentik/blueprints/v1/importer.py`). A
task queued inside either transaction can run before it commits. On a fresh instance the grant
therefore ran against provider rows that were rolled back or not yet committed (worker log:
"Model does not exist" for ProxyProvider pk 5, which no committed row holds; the live provider
is pk 6), so it missed the final providers. The outpost then loaded no application, and every
gate answered 404. A restart of `authentik-server` re-runs the grant: its startup saves the
embedded outpost again, and that save queues the same task (observed on local-dev on 2026-11-28,
when a restart restored a grant removed on purpose). The worker's scheduled `outpost_token_ensurer`
also re-runs the grant, every eight hours, but it sends the outpost no update
(`authentik/outposts/settings.py` and `tasks.py` in 2024.12.3). Nothing restarts the server after a
genesis, so the deploy repairs it instead.

So Phase 3 of `deploy-authentik.yml` converges it before the `forward_auth` probe. A read-only
probe runs `deployment/templates/converge-outpost-perms.py.j2` inside `authentik-server`
(rendered in memory and sent on stdin, so nothing is written to the host). It waits until every
enabled `forward_auth` provider is attached to the embedded outpost, then reads the grant without
creating the service account; a missing account reads as no grant. Only when a grant is missing
does a second run call Authentik's own update path, `outpost_send_update`, which grants the
permissions and then tells the outpost to reload its providers. Granting alone left an outpost that
had loaded no providers serving 404 until its own refresh, so the repair does both. That run reads
the grant back; it fails, naming the providers, if one is still missing, and it never runs under
`--check`. On a converged instance the probe reports `converged` and nothing changes. It refuses
to guess a repair if the running image has no `build_user_permissions` or no
`outpost_send_update`. It prints provider names
and booleans only. This is a deploy-side convergence, not an upstream fix; the race was
observed on the pinned image `ghcr.io/goauthentik/server:2024.12.3` in local-dev.

## Blueprint apply order (AC-1346)

The Authentik worker dispatches every custom blueprint at once when discovery runs, and the
file-name prefix orders nothing. The SSO bindings blueprint (`custom/zz-sso-bindings.yaml`) references
providers and applications that the app blueprints create, so applied in the same batch it can fail. A
failed blueprint is retried only at the hourly discovery, which the deploy does not wait for. The deploy
task `Blueprints: apply the app blueprints, then the SSO bindings, in order (AC-1346)` in Phase 3
therefore applies each file in the Phase 1 order, the app blueprints first and the bindings last, in the
server container through `ak shell -c`. It waits, up to 20 retries at 6 s, for a file the worker has not
discovered yet. A blueprint that is already successful with the same content hash (sha512 of the file)
is skipped, so a second deploy applies nothing. Under `--check` the task is skipped. The outpost
permissions probe that follows is the check that the applied result took effect; the task does not read
the state back itself.

## Dispatch Console directory reader (view-only)

The console reads the user and group directory with `svc-console-directory`, a service
account whose only group is `console-directory-readers` (not a superuser, never in
`platform-admins`). That group's role grants `authentik_core.view_user` and
`authentik_core.view_group` and nothing else; `console-oidc.yaml` declares all of it, and the
blueprint applies only when the `console` app is enabled. Its token is `CONSOLE_DIRECTORY_TOKEN`,
from its own OpenBao field `secret/services/authentik:console_directory_token`, not the platform
service account's token. The verify (section 5 of `verify-users.py.j2`) reads the directory with the
token (both lists must return 200), attempts a group create (must return 403), and checks the account
is neither superuser nor in `platform-admins`. A token that can create a group fails the deploy, and
the probe group it created is removed with the bootstrap token first. The role's two view permissions
are pinned by the blueprint on every apply; the verify does not read the role's permission list back.

## Outbound mail (plan 29, S4)

The deploy renders Authentik's outbound mail settings only while `smtp_host` is set in the inventory. With it set,
`templates/env.j2` writes seven `AUTHENTIK_EMAIL__*` settings. `HOST`, `PORT`, `USERNAME`, `FROM` and `USE_TLS` take the
inventory's `smtp_host`, `smtp_port`, `smtp_username`, `smtp_from_address` and `smtp_starttls`. `TIMEOUT` is fixed at 10, and
`PASSWORD` is Authentik's own token. Phase 1 reads that token from `secret/services/smtp:authentik_smtp_token` through
`_shared_reads`, a `from_service: smtp` entry that is listed only while `smtp_host` is set, so a deploy with mail off reads no
mail secret. `USE_TLS` is on unless `smtp_starttls` sets it false, and the SMTP guard allows false only on a local-dev
inventory, because the local mail catcher is plain SMTP.

The SMTP guard (`tasks/assert-smtp-settings.yml`) is the first task of Phase 1 and of Phase 3 in `deploy-authentik.yml`.
`platform/tests/suite/smtp_guard_coverage.rs` fails any play that reads a mail setting without the guard first (AC-1192).

The worker sends the mail, so `compose.local.yml` joins the worker to the `local-dev` network, which is how it reaches the local
mail catcher. When `smtp_host` is set, on a local-dev inventory, a real run of Phase 3 (not check mode) runs `ak test_email`
inside `authentik-worker`. The recipient is made for this run, `mail-proof-<time to the microsecond>-<random number>@` the
sender's domain, because the catcher is shared and the subject is fixed. It then looks in the mail catcher for a message to that
recipient with the subject `authentik Test-Email`, created at or after the time taken just before the send. A dry run sends nothing. Outside local-dev, a real run with mail on sends one test mail
from Phase 3 only when its survey field `mail_test_send` is true (AC-1486): `ak test_email` runs inside `authentik-worker` to
the inventory's `smtp_test_recipient`, and a missing, null or blank recipient fails the run before any send. The SMTP guard
refuses `smtp_test_recipient` as an extra var, and a dry run only reports the send it would make. Arrival in the mailbox is
checked by a person; no catcher is read. On the workstation-direct genesis path, which runs before the mail catcher is deployed and passes `local_compose_cmd`, the proof is skipped with one debug line. Nothing reruns it afterwards on its own: Deploy mailpit (Local), then Deploy Authentik (Local), proves the mail.

## Password recovery and invitation-only enrollment (AC-1126)

The shared blueprint `blueprints/recovery-enrollment-flows.yaml` declares two flows. The recovery flow, `agent-cloud-recovery`,
asks for a user name or email address, mails a reset link that expires after 30 minutes, asks for the new password and saves
it. It does not log the user in: the user then signs in through the default authentication flow, which checks their MFA
devices, so a reset link alone never bypasses MFA. A deny stage just before the write refuses an account that was deleted
or disabled after the mail was sent, and for an active account the write changes only the password. Both flows check a new
password with the image's own `default-password-change-password-policy` (length and zxcvbn strength). The enrollment flow, `agent-cloud-enrollment`, starts with a required invitation, so nobody can sign
themselves up. It then asks for the account details and creates the account inactive. A confirmation mail activates it, and the
user is logged in. Both email stages use Authentik's global mail settings, the ones described in "Outbound mail" above. No login
page links to the enrollment flow; an invitation link is the only way in.

The reset link appears only while mail is on, that is while `smtp_host` is set. The blueprint is a Jinja template: with mail on,
it points the default identification stage's `recovery_flow` and the default brand's `flow_recovery` at the recovery flow; with
mail off it sets both to null, so the login page offers no reset link that could never be delivered. Phase 3 applies this
blueprint before the others, then reads back both flows, their stages and both pointers, and fails the deploy on any mismatch.
`platform/tests/suite/authentik_recovery_flows.rs` checks the blueprint and the playbook statically, and
`platform/tests/suite/authentik_recovery_flows_playbook.rs` renders the blueprint with mail on and off.

## Files

| File | Role |
|---|---|
| `deployment/compose.yml` | server + worker + postgres + redis; `ak healthcheck`; HTTP :9000 |
| `deployment/compose.local.yml` | slim overlay (caps, `label=disable`, joins `local-dev` so Caddy reaches it) |
| `deployment/deploy.sh` | container lifecycle only (verify .env, pull, up, wait healthy — long first boot). Recreates only on change: `compose_up_if_changed` (`platform/lib/common.sh`) hashes the compose files in effect, `.env`, `env/*.env` and `blueprints-active/` into a label on every container, and a re-run with identical inputs and images is a true no-op. Prints `DEPLOY_CHANGED=true\|false`, which sets the playbook task's changed status. Operator lever: the `Deploy Authentik` survey input `deploy_force_recreate=true` (default `false`; only the literal `true`, any case, forces — `yes` or `1` do not) passes `FORCE_RECREATE=true` and recreates every container regardless of the digest — the fix for a container still holding a stale `blueprints-active/` bind mount (the directory deleted and recreated under it, 2026-10-05: the worker saw an empty `/blueprints/custom`). Deploys converge that directory in place; `platform/tests/test_no_bind_mount_dir_delete.py` fails if a deploy task deletes it |
| `deployment/templates/env.j2` | compose-subst vars + authentik runtime config + secrets from OpenBao |
| `deployment/blueprints/*.yaml` | config-as-code applied by the worker (committed; non-secret) |
| `deployment/templates/platform-admins.yaml.j2` | the administrator accounts, rendered from the declared list at deploy |
| `deployment/templates/platform-retired.yaml.j2` | the retired accounts (`state: absent`), rendered from `platform_retired_accounts`; not rendered when empty |
| `deployment/templates/verify-users.py.j2` | post-apply live-state check (above); rendered per deploy, run inside the server container |

`deployment/.env` is rendered per-deploy and gitignored. Local issuance/TLS is
handled by Caddy + step-ca (`*.agent-cloud.test`); prod uses Caddy + Let's
Encrypt on the real domain.
