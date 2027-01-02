# agentgateway deployment

Deploy through Semaphore: template **Deploy agentgateway** (prod) or
`make local-deploy-agentgateway` (local-dev). Destructive rebuild: **Clean Deploy
agentgateway** — removes both containers (gateway + its own Postgres) and the budget
volume, then redeploys. Keys come back from OpenBao unchanged; the only state lost is
every identity's current token-budget window.

Every real deploy checks that rendered `AGW_IMAGE` equals the reviewed
`cr.agentgateway.dev/agentgateway:v1.5.0` pin, then asks `deploy.sh --pull-only`
to resolve the effective Compose images. It captures the resulting local image
ID and runs that ID with `--validate-only -f /config.yaml` before `deploy.sh`
can recreate containers. The validator uses `--pull=never`, and the actual
lifecycle uses `deploy.sh --no-pull`; a second image-ID check immediately before
deployment refuses a moved tag. The pull-only mode uses the same Compose
file/overlay selection as deployment and exits before any container decision or
change. Before invoking Compose, `deploy.sh` replaces any inherited `AGW_IMAGE`
with the single value rendered in `.env`, because Compose otherwise gives the
process environment precedence. The validator receives `.env` by file path.
Production uses Podman's default network so issuer-only OIDC discovery can run;
local-dev joins `local-dev`, where the Authentik hostname alias is declared.
This checks config acceptance but does not reproduce the runtime Compose network
topology. When listener TLS is enabled, it also receives the same read-only
`/certs` mount and trust settings as Compose; local-dev always receives them;
the production TLS check uses the same keep-id mapping. Its output is suppressed
because parser errors may quote configuration. The invocation follows the
[standalone validation command](https://agentgateway.dev/docs/standalone/latest/documentation/setup/update/)
and the image comes from the [v1.5.0 release](https://github.com/agentgateway/agentgateway/releases/tag/v1.5.0).
`Verify agentgateway Runtime (Dev)` is a separate,
read-only receipt that requires the checkout to match the requested reviewed SHA,
the running input label to match the current rendered files, readiness, and the
running image ID to match the resolved v1.5.0 image ID. It reports the checkout
revision, two sampling values, and bounded metadata describing whether the rendered
`frontendPolicies.accessLog.otlp` block is present and whether its fixed service and
signal fields match. The access-log metadata reports config shape only; it does not
prove receiver delivery or Loki records. A checkout mismatch emits only bounded
observed/expected SHA metadata marked unverified, then still fails the exact-revision
guard.
Because `.env` and `config.yaml` are gitignored render outputs without a source
revision stamp, this receipt does not prove which checkout produced them. It
reports only metadata; hashes and rendered file contents are not displayed.
It does not claim callback-marker absence from stored logs or spans. That runtime
correlation gate remains incomplete until stdout and OTLP records and an exact
callback span can be joined to each bounded synthetic request. Validator success
is necessary config evidence, not proof of runtime callback behavior. OTLP access
record separation with `signal: "access-log"` remains pending in gateway-owned
configuration; this source-side verifier does not claim that field has landed.

`deploy.sh` is container lifecycle only. Both files the container reads (`.env`,
`config.yaml`) are rendered by `deploy-agentgateway.yml` from OpenBao + inventory and
are gitignored. Operational reference: `../context/architecture.md`. When a render changes
`config.yaml`, the deploy keeps the old file if it contains neither raw keys nor JWT
trust. It saves that file as `config.yaml.previous` (an unchanged render leaves that copy alone; never under
local-dev's `agw_plaintext_keys`), which `rollback-inference-route.yml` gateway-config mode puts back. The
rollback refuses, before any write, a kept copy that enrols an identity the live config does not
(a rotated or revoked key) or `legacy-shared` past `legacy_shared_expires`, naming the identities
only; and `manage-agentgateway-client-key.yml` removes the copy once its deploy succeeds, so a
rotation or revocation leaves no rollback path to the old key.

## Personal sign-in and shared model routing

Both options default to off. Keep settings in private inventory. Activation and access
grants need separate approval. Use the normal **Deploy agentgateway** Semaphore
template for enrollment changes. **Clean Deploy agentgateway** removes state before
the enrollment checks run.

- For the [Authentik registration](../../../../plan/development/agw-team-oauth.md),
  declare `authentik_inference_oauth` with `state: present` and a `usernames`
  list of approved, active people. Run **Deploy Authentik** through Semaphore.
  Managed changes require an already-running Authentik server, including in
  check mode. The preflight refuses collisions before placing the blueprint.
  An omitted declaration leaves a new site unmanaged. Once managed, keep the
  declaration in inventory. If a first placement failed after creating Authentik
  objects but before saving its local ownership record, use the [Semaphore
  first-record recovery runbook](../../../../platform/semaphore/README.md#recover-the-first-authentik-ownership-record).
- For [personal sign-in](../../../../plan/development/agw-team-identity.md), set
  `agw_personal_sso.enabled` to `true`. Supply the exact issuer, audience, trusted
  public signing keys and a `subjects` list. Map each signed Authentik subject to
  one existing personal identity. Requests under `/v1/sso/` share its model grants
  and hourly budget with direct key requests, including after token renewal.
  Decision requests at `/v1/sso/decide` are exempt from the hourly token budget.
  Their authorization checks remain unchanged. Service keys and the operator UI
  keep their own authentication.
- For [shared routing](../../../../plan/development/agw-team-access.md), enable
  `agw_unified_provider_enabled`, set `agw_own_provider_name` and omit
  `agw_image_provider_name`. The provider name grants no access. Image generation
  and decisions keep their dedicated operations.

### Personal model catalog

On successful personal `GET /v1/sso/models`, the gateway's `data[]` catalog is
preserved. `models[]` lists Responses-capable text models with each `slug` equal
to its model ID. `chat_models[]` lists chat-completion model IDs, including
chat-only models. These lists follow the caller's existing grants and add no
access. Image and decision models stay outside the text picker. For Codex,
start a new session to refresh discovery. A client cache can delay changes. See the
[client setup guide](../context/skills/connecting-to-agentgateway/SKILL.md).

To withdraw personal sign-in, remove the subject mapping and run normal
**Deploy agentgateway**. Set `agw_personal_sso: {enabled: false}` for the last
mapping. Confirm that the gateway denies the removed subject before removing
the identity or revoking its direct key. Invalid or duplicate enrolled keys
block key changes before any write. AC-1708 tracks recovery.

If approved users remain, remove the username from
`authentik_inference_oauth.usernames` and run **Deploy Authentik**. Changing
this list alone may leave existing refresh tokens usable. Ending renewal for
one person requires separately approved issuer-side revocation. This change
provides no live per-person revocation workflow.

To retire the client for everyone, disable gateway sign-in and deploy that
change first. Follow the [retirement procedure](../../../../plan/development/agw-team-oauth.md#retirement-and-rollback).
Keep `state: absent`, the application UUID `application_pk` and the positive
integer `provider_pk` under `authentik_inference_oauth` in reviewed private
inventory. Run **Deploy Authentik**. Issued access tokens may remain valid
until they expire or the gateway rejects them.

For rollback, redeploy the last approved source with current
enrollment and keys. Never restore `config.yaml.previous`, an older token policy
or `.env` for personal sign-in. A key hash cannot reveal a removed subject.
The deploy discards staged configurations containing raw client keys or
`jwtAuth` and leaves any existing `config.yaml.previous` untouched. That
snapshot can predate the last change.

AC-1695 tracks the exact expiry cutoff. The synthetic checks cover missing expiry
and a token five minutes past expiry. Live sign-in, secure storage and Orca
structured chat remain unverified. Use the [client setup guide](../context/skills/connecting-to-agentgateway/SKILL.md)
in preview mode until enrollment, client support and secure storage are confirmed.
For Codex CLI 0.177.4 the guide sets `credentials_store = "keyring"` under
`gateway_oauth`. Strict configuration checks cannot prove keyring access.

## MCP and the declared admin list: variables

All are inventory values (site-config in production, `platform/inventory/local-dev.yml.example` locally);
none is a survey variable. The reference for what each does is `../context/architecture.md` ("Identity and
limits", "MCP (change `agentgateway-mcp`, gateway side)", "Operator operations", "OpenRouter models", "Anthropic models", "Reasoning effort map"). A pull request
that adds, renames or removes one of these variables changes this table in the same pull request
(`docs/LESSONS.md` L-071).

| Variable | Default | Meaning |
|---|---|---|
| `platform_admins` | the shared default in `platform/playbooks/vars/platform-admins.yml` | The ONE declared admin list: each entry is `key`, `username`, `name`, `email` (not for a service account), optional `type` and `agw_identity`. An inventory that sets it replaces the default entirely. Authentik renders its admin accounts from it; the gateway derives one personal identity per entry |
| `agw_admin_identities_enabled` | `false` | Gate for the derivation. Off, no admin identity is derived and the list is not read (`agw_group_members` is not gated). On, `platform_admins` must be declared for the gateway host (the default list is built from per-user variables that exist only on the Authentik host, so the deploy refuses the run) |
| `platform_admins_exceptions` | empty | Names of `platform-admins` members deliberately outside the list; read by the Authentik drift guard only |
| `platform_retired_accounts` | empty | Usernames **Deploy Authentik** deletes. For an enrolled administrator, first follow the [personal sign-in withdrawal steps](#personal-sign-in-and-shared-model-routing). Remove the username from `platform_admins` in the same change that retires the account. Deploy Authentik and agentgateway, then revoke the gateway key with **Manage agentgateway Client Key** (`action=revoke`). |
| `agw_group_members` | `[]` | One personal gateway identity per Authentik group member. Each entry has `username`, `group`, optional `agw_identity` (defaults to the username) and optional `key`. The group `platform-developers` sets tier `developer`. Both `platform-user` and `platform-business` set tier `business`. Members merge into `agw_identities` after the admin names. Malformed entries and names that are already another identity's key are refused. Members have no `/mcp` access and reach Anthropic or OpenRouter only through explicit lists. For an enrolled member, first follow the [personal sign-in withdrawal steps](#personal-sign-in-and-shared-model-routing). Remove the member's entry, run **Deploy agentgateway**, then run **Manage agentgateway Client Key** with `action=revoke`. |
| `agw_mcp_enabled` | `false` | Serve the key-gated `/mcp` endpoint. False renders no `mcp` block and no loopback gateway, and the verify asserts `/mcp` is not served |
| `agw_mcp_hostname` | none | The hostname Caddy fronts `/mcp` on. Declared for the record: no gateway playbook reads it, the Caddy block and `platform/infra/cloudflare` carry the name |
| `agw_loopback_port` | `4002` | The loopback gateway's container port, never published; the MCP target calls `/v1` here |
| `agw_mcp_openapi_targets` | none | List of `{name, schema}`; `schema` is a `*.json` file in `deployment/mcp-schemas/`. Anything else on an entry is refused |
| `agw_client_policies.mcp-self.tokens_per_hour` | none | The aggregate hourly token cap on every model request made through MCP; required while `agw_mcp_enabled` is true, with `mcp-self` in `agw_clients` |
| `agw_models[].pool_identity` | none | A shared hourly token cap on that model for every caller together, set by the named identity's `agw_client_policies.<name>.tokens_per_hour`. The identity must be in `agw_clients`, must not be a personal, OpenRouter-list or Anthropic-list identity, must not be the verify identity, and must not set `allowed_models` or `tier`. Each call is charged to the caller and to the pool; the gateway relays the call over its own loopback listener to a hidden `pool/<name>` entry only the pool identity may call. `pool/` is a reserved name prefix |
| `agw_tier_tokens_per_hour` | none | Hourly token budget per tier, e.g. `{admin: N, developer: N, business: N}`. Identities derived from `platform_admins` are tier `admin`; an `agw_group_members` entry takes its group's tier (`platform-developers` is `developer`; `platform-user` and `platform-business` are `business`); any other identity joins one with `agw_client_policies.<name>.tier`. Precedence: the identity's own `tokens_per_hour`, then its tier, then `agw_rate_tokens_per_hour`. A tier with no figure is refused |
| `agw_openrouter_identities`, `agw_openrouter_admins` | empty, `false` | Who may call `provider: openrouter` models (`agentgateway-openrouter`); the union must not be empty while one is declared |
| `agw_anthropic_identities`, `agw_anthropic_admins` | empty, `false` | Who may call `provider: anthropic` models (`agentgateway-anthropic`); the union must not be empty while one is declared. Every Anthropic model needs a `pool_identity`. The key is `secret/services/agentgateway:anthropic_api_key`, seeded, never generated |
| `agw_models[].provider: image` | none | Serves the model from a second upstream, the image server at `agw_image_base_url`, with its own key `secret/services/agentgateway:image_api_key`. The key is seeded with `Seed OpenBao Key`; never generated, and required only while an image model is declared. The entry's name is sent to the image server as declared. Refused with `effort_map` |
| `agw_image_uses_vllm_key` | `false` | `true` sends the vLLM key (`vllm_api_key`) to the image server instead of `image_api_key`, for an image server that checks the vLLM key; `image_api_key` is then neither declared nor required. Refused while `agw_upstream_requires_key` is false |
| `agw_image_base_url` | none | Origin of the image server only: `http://` or `https://`, a host and an optional port, for example `http://<image-server-address>:<port>`, with no path. Required while an image model is declared. The deploy refuses a cleartext `http://` base URL outside the private network |
| `agw_image_provider_name` | none | Optional name of the image provider in the gateway's `llm.providers`, for example `uhstray-io-image`. Set, the image models reference that one entry by name. The value must match `^[a-z0-9][a-z0-9-]{0,62}$` and differ from `agw_own_provider_name`; the deploy refuses anything else. Unset, each image model carries its own inline upstream |
| `agw_image_identities`, `agw_image_admins` | empty, `false` | Who may call image models; the union must not be empty while one is declared. `agw_image_admins: true` adds every admin-derived identity (needs `agw_admin_identities_enabled`). Internal identities are refused |
| `agw_image_members` | `false` | `true` adds every `agw_group_members` identity to the image union, next to `agw_image_identities` and (with `agw_image_admins`) the admin-derived identities. The union must not be empty while an image model is declared |
| `agw_verify_image` | `false` | Opt-in: the verify makes ONE real image request (`/v1/images/generations`, n 1, size 1024x1024, prompt "a small red square") as the image verify identity, the only probe that reaches the image server. Off, the image verify still lists the image models, refuses a keyless request with 401 and refuses an identity outside the image union with 403 `model_not_allowed`. A 429 from the gateway's bucket is accepted only with `agw_verify_allow_unproven` |
| `agw_verify_image_client` | the verifying identity when it is in the image union, else the first image identity | The image identity the image verify runs as. It must be in the image union (`agw_image_identities`, plus every admin-derived identity when `agw_image_admins` is true, plus every group member when `agw_image_members` is true) and in `agw_identities`; the deploy refuses one that is not and names it in the failure |
| `agw_decision_route_enabled` | `false` | Serves the dgx-spark decision server (`elephant-1`) at `POST /v1/decide` and `GET /v1/decide/info` on the default gateway. When on, `elephant-1` appears in the operator Models configuration. `/v1/models` returns it only to `agw_decision_route_identities`. The model-level rule permits that catalog request but denies every other LLM path. Its key is `secret/services/agentgateway:decision_api_key`, seeded with `Seed OpenBao Key`, never generated, read and written to `.env` only while the route is on. It replaces the caller's key on the upstream call. Off, the render has no decision route or catalog entry |
| `agw_decision_backend` | none | `host:port` of the decision server, plain HTTP. Required while the route is on. The deploy refuses anything that is not `host:port`, and a backend outside the private network |
| `agw_decision_route_identities` | none | The declared identities admitted to the decision route; any other key gets 401 at the gateway. Required non-empty while the route is on. Each must be in `agw_identities`; an internal identity, an undeclared or a repeated name is refused |
| `agw_verify_decision` | `false` | Opt-in: the verify makes ONE real `POST /v1/decide` (a two-option choice) as the first route identity and requires 200, a `choice` among the options and two `probabilities`. Off, the decision verify still refuses a keyless request with 401, reaches `/v1/decide/info` as the first route identity, proves the server takes the gateway's key (a keyed `POST /v1/decide` with a body it refuses with 400 before any decision; 401 means a wrong `decision_api_key`), and refuses an enrolled identity outside the route with 401 |
| `agw_models[].effort_map` | none | Maps the reasoning effort a client sends to the effort forwarded to vLLM, for example `{medium: high, max: xhigh}`. Keys and values are the effort names `../context/architecture.md` "Reasoning effort map" lists (write `'off'` quoted). Refused on `provider: openrouter`, `provider: anthropic` and `provider: image` models |
| `agw_own_provider_name` | none | Optional name of one shared provider that the gateway's plain vLLM models reference. Set, config.yaml.j2 renders one `llm.providers` entry of that name holding the vLLM upstream (`baseUrl`, and `apiKey: $VLLM_API_KEY` when the vLLM key is set), and each such model (including the hidden `pool/<name>` entry) sets only `params.model`. The gateway's admin UI shows that name for those models, and telemetry `gen_ai.provider.name` becomes that name for them. The value must match `^[a-z0-9][a-z0-9-]{0,62}$`; the deploy refuses anything else. Unset, empty or null renders as before. Pool relays, OpenRouter and Anthropic models are not affected |
| `agw_upstream_key_service` | none | Reads the vLLM key from `secret/services/<this service>:vllm_api_key` instead of this gateway's own path, and does not store it again. Refused together with `legacy_shared_expires` or `agw_upstream_requires_key: false`. For a second gateway (`../context/architecture.md`, "Product gateway") |
| `agw_github_key_handouts` | `[]` | Service clients whose key the deploy encrypts for a GitHub repository and shows, so that whoever administers the repository can store it as a secret. Each entry has exactly `client`, `repository` (`<owner>/<name>`), `secret`, `key_id` and `public_key`, all as text, so `key_id` is quoted. With only `client` and `public_key` the key is encrypted for someone's own key pair instead (X25519, the 32 bytes of the public key in base64). Remove the entry once the secret is stored, and always before the client itself. Refused as an extra var |

Declared admin list, as of this change: the list itself lives in site-config (private); this repository
holds only the local-dev placeholders. Declared retired list: `platform_retired_accounts`, also in
site-config, empty in this repository.

## A deploy recreates the gateway only when its inputs changed

A recreate drops every in-flight stream, and scheduled or imported runs call this deploy, so
`deploy.sh` leaves a running gateway alone unless something it runs on changed (gateway task
1.12, design decision 11). It hashes `config.yaml`, `.env`, the compose files in use (the
base, `compose.local.yml` in local-dev, every `COMPOSE_OVERLAYS` entry such as
`compose.tls.yml`) and every file under `./certs`, and compares that digest with the
`io.agent-cloud.inputs-sha256` label the running container was started with. It recreates
both containers (`up -d --force-recreate`) when the digest differs, when no gateway
container exists or it is stopped, when any of the project's containers (the gateway and its
Postgres, both on tags a pull can move) runs a different image than its tag now names, or when
readiness does not answer; otherwise it runs no `compose up` at all. An input it cannot list
or read fails the deploy by name rather than hashing what happened to be readable.
The label, not this run's render, is the record, so a run that fails after rendering is
converged by the next one. The last output line is `deploy-result: recreated (<reason>)` or
`deploy-result: unchanged`, and the playbook reports a change only for the first.

## The operator UI is read-only

The rendered `.env` sets `UI_READ_ONLY=true` whether or not the UI is enabled. In agentgateway
v1.5.0 that switches the config store to read-only (`crates/agentgateway/src/config.rs:390-392`):
the five UI write handlers answer 403 and the UI shows its read-only banner, while logs, budgets
and the playground keep working. `config.yaml` is rendered by the deploy and mounted `:ro`, so
it is the only source of gateway configuration; change it through inventory and a deploy.
