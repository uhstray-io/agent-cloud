# 12 — RBAC user provisioning (idempotent Authentik users + per-service roles)

> **Depends on:** 02 (sso-auth / app-manifest mechanism), the `platform-groups.yaml` + `zz-sso-bindings.yaml.j2` RBAC layer, `deploy-authentik.yml`.

**Date:** 2026-07-08
**Status:** ACTIVE

**Context:** Add named human users to `auth.uhstray.io` as config-as-code, provisioned by an **idempotent** automation (re-running converges, never duplicates), and make the platform's access tiers translate to real per-service roles. First two users: a full **admin** (config prefix `wisward`, tier identical to `stray`) and a **developer + business** user (config prefix `andrew`). Their real usernames, display names, and emails live only in site-config (never this public repo). This is the foundational RBAC work that replaces hand-adding users in the Authentik UI.

## Decisions (settled 2026-07-08)

| # | Decision | Rationale |
|---|---|---|
| D1 | **Users are Authentik blueprints** (`authentik_core.user`), mirroring `stray-admin.yaml` | Blueprints are declarative — the worker reconciles them on every deploy, so "add a user" is idempotent by construction; no ad-hoc API calls (Critical Rule) |
| D2 | **Initial password = OpenBao-generated** per user (`!Env` from a `*_password` in `deploy-authentik.yml`), retrieved out-of-band, changed on first login | Matches the operator-admin precedent; needs no email infra. **Future:** migrate to Authentik enrollment/recovery-link (self-set password) once prod SMTP is configured — see Open items **Note 2026-12-13:** production SMTP works since the first production send on 2026-12-12 UTC (Deploy Authentik (Dev) task 30705), and the recovery and invitation-only enrollment flows are in place ([plan 29](29-platform-mail.md), "Production rollout (2026-12-13)"). The migration still waits until a real person has enrolled by mail (plan 29 D4). |
| D3 | **Enforce per-service roles now**, not access-only | The access gate is binary (log-in-or-not); read-vs-write must be mapped service-side off the groups claim. The user asked for literal read/write, so we build those maps |
| D4 | **New `platform-business` group** for ERPNext read/write | The existing tiers are admins/developers/user; "business user" (ERP rw without dev access) is a distinct capability that ERPNext maps to a role |
| D5 | Emails live only in **site-config** (`!Env` `*_EMAIL`), never in this public repo | Repo rule: no real addresses/IPs in agent-cloud |

## The group model

Three tiers exist today (`platform-groups.yaml`): `platform-admins` (is_superuser), `platform-developers`, `platform-user`. This plan adds `platform-business`. Access is gated by two expression policies in `zz-sso-bindings.yaml.j2`; *roles within* an app are mapped service-side from the `groups` claim.

```mermaid
flowchart TD
    U["Authentik user (blueprint)"] --> G{"group membership"}
    G -->|platform-admins| GATE_A["policy-platform-admin + policy-platform-member"]
    G -->|platform-developers| GATE_M["policy-platform-member"]
    G -->|platform-business| GATE_M
    G -->|platform-user| DENY["denied (no app bindings)"]
    GATE_A --> APPS["all apps, top role"]
    GATE_M --> APPS2["member-tier apps"]
    APPS2 --> ROLE["service-side role map reads the groups claim:<br/>Grafana role-attribute-path, Semaphore oidc role, ERPNext role profile"]
```

**Access-gate change:** `policy-platform-member` currently admits `{platform-admins, platform-developers}`. Add `platform-business` so a business user can reach their app(s). (Coarse-gate caveat in Open items.)

## Role matrix (what each group maps to per service)

| Service | Integration | platform-admins | platform-developers | platform-business | Enforcement point |
|---|---|---|---|---|---|
| Grafana | OIDC | Admin | **Editor** | Viewer | `GF_AUTH_GENERIC_OAUTH_ROLE_ATTRIBUTE_PATH` (groups claim) |
| Semaphore | OIDC | Admin (`promote-semaphore-admins.yml`) | **read-only (default)** | — | Semaphore v2.18.12 has **no** group→role map (roadmap); OIDC users are non-admin by default, so developers land read-only automatically. Admins→admin is automated via `promote-semaphore-admins.yml` (Semaphore API; the roster is derived from `platform_admins` plus Semaphore-only `semaphore_admin_users`, issue #604) |
| ERPNext | OIDC | System Manager | (login only) | **direct rw role grant** (curated module "* User" set) | Frappe social-login matches by email; roles pre-provisioned by `post-deploy.sh` |
| NetBox | forward_auth | superuser/staff | access | — | `REMOTE_AUTH_*_GROUPS` (groups header) |
| OpenBao | forward_auth + oidc | admin (oidc, admin-tier) | access (forward_auth) | — | policy aliases (planned) |

- **andrew** = `platform-developers` + `platform-business` → Grafana Editor, Semaphore read-only, ERPNext rw.
- **wisward** = `platform-admins` → top role everywhere (identical to the operator admin).
- **Groups claim:** VERIFIED — Authentik's default `profile` scope mapping emits `groups` (confirmed against the pinned 2024.12.3 blueprint; `[g.name for g in request.user.ak_groups.all()]`). The `openid email profile` scopes the providers already request are sufficient; no extra scope mapping needed.

## Build

1. **`blueprints/platform-groups.yaml`** — add the `platform-business` group (is_superuser false).
2. **`blueprints/platform-users.yaml`** (new, idempotent) — `authentik_core.user` for `wisward` (groups: platform-admins) and `andrew` (groups: platform-developers + platform-business), emails + passwords via `!Env`, mirroring `stray-admin.yaml`. (Or one blueprint file per user — match the repo's one-file-per-admin style.)
3. **`deploy-authentik.yml`** — add `wisward_password`, `andrew_password` to `_secret_definitions` (random, generated once); `env.j2` exposes `WISWARD_PASSWORD/EMAIL`, `ANDREW_PASSWORD/EMAIL` (emails defaulted to `agent-cloud.test`, prod values from site-config).
4. **`zz-sso-bindings.yaml.j2`** — add `platform-business` to the `platform-member` allowed set.
5. **Per-service role maps (D3):**
   - Grafana: ensure the provider emits `groups` + set `GF_AUTH_GENERIC_OAUTH_ROLE_ATTRIBUTE_PATH` so admins→Admin, developers→Editor, else Viewer.
   - Semaphore: map the groups claim so developers→read-only (not admin).
   - ERPNext: map `platform-business`→a read/write role profile via Frappe social login.
6. **site-config** (private) — the real usernames / display names / emails for both users in the Authentik host vars (`WISWARD_*`, `ANDREW_*`).

## Validate (local-dev first)

Local-dev runs the same blueprints. `make local-deploy-authentik` → confirm: both users exist, group memberships correct, `make local-creds`-style retrieval of the generated passwords, and a login as each resolves to the expected role (Grafana Editor for andrew, read-only Semaphore, ERPNext rw). Then promote through `dev` → `main` and run Deploy Authentik in prod.

## Sequencing, gates, risks

- **Order:** groups + users + gate (authentik-core) → per-service role maps → local validate → PR → prod.
- **Risks:** (1) if the `groups` claim isn't emitted, service role maps silently fall back to the default (viewer/none) — verify the claim first. (2) ERPNext role assignment via Frappe social login is fiddly — validate the exact role profile locally. (3) rotating a user's `*_password` in OpenBao would reset their login — generate once + reuse (like the operator admin).

## Open items

- [ ] Migrate D2 to **Authentik enrollment/recovery-link** once prod Authentik SMTP is configured (users self-set passwords; nothing stored). *Note 2026-12-13:* production SMTP is configured and the recovery and enrollment flows are in place ([plan 29](29-platform-mail.md), "Production rollout (2026-12-13)"); this item stays open until a real person has enrolled by mail (plan 29 D4).
- [ ] **Coarse-gate caveat:** `policy-platform-member` admits a group to *all* member-tier apps. A business-**only** user (not a developer) would therefore also reach non-ERP apps. Restricting a group to specific apps needs per-app policy bindings (per-group), not the single member gate — build when a business-only user exists. andrew is unaffected (he's a developer too).
- [ ] Generalize to a data-driven `authentik_users` inventory var (list of {username, email, groups}) so future users are one inventory line, not a new blueprint file.
- [ ] **Per-project access levels: decided 2026-10-26.** The access level for a project is a reviewed site-config binding from project to group to access level, and the most specific binding wins over the organization-wide Admin or Developer group. The design is in `plan/architecture/04-credentials-access.md` ("Decided 2026-10-26: per-project access levels are a reviewed binding", [TARGET]). Build it.
- [ ] **Parseable group names: decided 2026-10-26.** Group names are labels and are never parsed. The `(tenant, org, department, team, role, access-level)` tuple lives in structured data that provisioning reads: an inventory declaration in site-config. Authentik group attributes are a candidate carrier, pending verification. The design is in `plan/architecture/04-credentials-access.md` ("Decided 2026-10-26: group names are labels, and the tuple is structured data", [TARGET]). Build it.
