# Team inference OAuth registration proof

**Date:** 2026-12-15
**Status:** ACTIVE
**Context:** This plan defines an inventory-gated Authentik public OAuth client used by team inference clients. The registration remains unmanaged unless the inventory explicitly opts in; omission changes no existing users or permissions.

## Problem

Codex and Pi need a browser authorization-code flow with PKCE while inference keeps per-person identity and usage limits. The existing Authentik operator application is separate and must retain its current confidential-client login. Authentik accepts plain or absent PKCE on the pinned 2024.12.3 image, so the new client needs an explicit fail-closed S256 restriction.

## Design principles

- Preserve the operator application, the app catalog, enabled-app selection and existing client credentials.
- Keep the registration in `platform/services/authentik/deployment/templates/inference-oauth.yaml.j2`, outside the default-all app catalog. Declare `authentik_inference_oauth: {state: present, usernames: [...]}` in private inventory. Command-line overrides are refused.
- Omission leaves a new site unmanaged. Once managed, keep the declaration in inventory, including after retirement.
- Before placing the managed blueprint, **Deploy Authentik** requires a running Authentik server for a read-only preflight, including in check mode. Refuse collisions on first placement. On repeat placement, check the existing linked objects and the previous managed blueprint. The application slug and provider name alone cannot establish ownership.
- The `usernames` list must be non-empty, unique, safe strings that exactly match existing active human usernames declared by the Authentik account configuration. Service accounts, undeclared accounts, inactive accounts, and users outside this list cannot pass the application policy.
- Use authorization code with PKCE S256 and the strict callback `http://127.0.0.1:43127/callback`.
- Restrict the S256 check to the new application's authorization request path, which Authentik 2024.12.3 evaluates without policy caching. A dedicated authorization flow may add another check but must not be the only guard if its policy result can be reused across requests.
- Use an explicit inference scope and request `offline_access` only where the provider mapping supports refresh tokens.
- Do not log, commit or print credentials, authorization codes or tokens.

## Architecture

```mermaid
flowchart LR
  Client[Codex or Pi public client] -->|authorization code + S256 PKCE| Auth[Authentik inference provider]
  Auth -->|dedicated authorization flow| Flow[Inference authorization flow]
  Auth -->|uncached application policy| Gate{S256 challenge required?}
  Gate -->|allow| Grant[Signed access token]
  Gate -->|deny| Stop[Fail closed]
  Grant --> Gateway[Agentgateway identity validation]
```

The template defines a new public client with a strict loopback redirect, explicit scope mappings, the existing Authentik signing certificate and an inference-specific application. `Deploy Authentik` references it only when inventory declares `authentik_inference_oauth` as `present` or `absent`; it is excluded from the default-all app catalog. The proof verifies that a valid S256 authorization request reaches the dedicated flow and that the separate application-bound policy denies missing or plain PKCE on a warmed session. The isolated Django client follows the consent challenge through the exact internal flow executor to the fixed loopback callback and exchanges the resulting code.

The application list API applies end-user visibility policies by default, so its ordinary slug-filtered list can omit a correctly created application. Post-apply administrative verification uses the existing superuser-only `superuser_full_list=true` option on that same slug-filtered API request. The pinned Authentik 2024.12.3 fixture verifies the bootstrap superuser receives exactly the application row and its `pk`, `slug`, `provider`, and `policy_engine_mode` fields. This read-only option does not grant application access or change any policy; the verifier still requires exactly one exact slug match and checks the provider binding and all-policies mode.

## Client contract and activation boundary

The proposed Codex and Pi client contract uses public client identifier `agentgateway-inference`, authorization-code grant with PKCE method `S256`, and the fixed redirect `http://127.0.0.1:43127/callback`. Clients request `openid inference offline_access` from `/application/o/authorize/` and exchange codes at `/application/o/token/`. The synthetic proof issuer is `https://authentik.example.test/application/o/inference/`; a reviewed registration must replace the origin while preserving the `/application/o/inference/` path and trailing slash. The proposed gateway validation requires an RS256-signed access token with that issuer, audience `agentgateway-inference`, an `exp` claim, exact scope string `inference`, a nonempty `uid`, `azp` equal to the client identifier, and a stable UUID `sub`. The ID token carries the same UUID `sub` and `scope` but has neither `uid` nor `azp`; access-token-only claims must not be inferred from the ID token. The refresh grant returns a new refresh token and a new access-token `uid` while preserving subject and scope. In the pinned image, the public client cannot authenticate `/application/o/revoke/` with only its client identifier and receives `401 invalid_client`; the proof therefore revokes the synthetic refresh row provider-side and confirms a later renewal fails.

The local check proves the template's token contract in the pinned image with synthetic user/session data and a local callback URL. It does not prove current Codex/Pi or gateway behavior, configure a deployed gateway, or demonstrate a live Authentik registration. Inventory opt-in is the only registration path; the default inventory state remains unmanaged. The application requires both the S256 policy and membership in the exact declared active-human list, and the existing gateway UUID-subject identity check remains the final authority for association to a gateway identity.

### Retirement and rollback

1. To withdraw a person's gateway access, remove their subject mapping and run **Deploy agentgateway**. Disable `agw_personal_sso` for the last mapping. Confirm denial before removing their identity or revoking their direct key.
2. Separately remove the username from the issuer allowlist and run **Deploy Authentik** if approved users remain. This blocks new authorization but may leave refresh tokens usable. Ending renewal for one person requires separately approved issuer-side revocation. This change provides no live per-person revocation workflow.
3. To end issuance for everyone, disable gateway sign-in and deploy that change first. In reviewed private inventory, replace the `authentik_inference_oauth` declaration with `state: absent`, `application_pk` set to the application's canonical UUID string and `provider_pk` set to the provider's positive integer primary key. Remove the `usernames` field. Run **Deploy Authentik** and retain this declaration.
4. Require the recorded IDs to match the linked application and provider or confirm both are gone. Refuse mismatched, one-sided or ambiguous records before placement. The retirement blueprint targets only those primary keys, application first. Keep the shared mappings, signing certificate and unrelated applications.
5. Already-issued access tokens can remain valid until expiry. During rollback, keep gateway acceptance disabled until the intended issuer, client and enrollment have been verified.

After successful application and readback, the deployment records the blueprint ID, applied hash, linked application and provider IDs, and the IDs of the flow, policies and scope mapping in `.inference-oauth.last-applied` beside `blueprints-active`. This host-local record has mode `0600`. Before changing a verified pair, the deployment stages the exact expected result in `.inference-oauth.pending`, bound to the prior record. Retry the same declaration after an interruption. A failed apply can use the recorded IDs and prior hash. An applied change awaiting its receipt must also match the staged IDs and rendered hash. A new receipt invalidates the old transition. If the first application stops after creating rows but before saving that record, normal apply still refuses adoption. A read-only check-mode recovery may return a candidate only when the existing rendered file, successful blueprint hash, linked rows and managed verifier all agree and both local receipt files are absent. The helper accepts recovery evidence only from the structured Authentik OIDC step result. It ignores the legacy marker only as source text inside counted Git diff hunks emitted by `TASK [Clone or update agent-cloud monorepo]`, including unchanged context lines. It refuses the marker in ordinary output, outside an active hunk, in malformed diffs and after a later task. A separately reviewed, exact `authentik_inference_oauth_recovery_record` inventory value must match current state before placement and again at confirmation; remove that temporary field after the receipt is saved. Capture any reviewed backup separately at `records/inference-oauth-recovery-<sha512>.yml` in private site-config, outside `inventory/`. Never create or edit a host receipt by hand.

After a normal real deployment confirms the exact applied record and reads back the saved receipt byte-for-byte, it may retire `.inference-oauth.pending` only when the marker is a regular `0600` file, its content is exactly `inference-pending:<128 lowercase hex>:<target record>`, and its checksum is unchanged from the preflight or staging observation. If the target is the confirmed record, the transition is retired. A valid transition whose prior digest equals the confirmed receipt but whose target differs is an interrupted change that never applied; preserve it and report no change so rollback or unchanged deployment can proceed. Malformed, unrelated, unsafe, or concurrently changed markers fail closed. Incomplete deployments and all check-mode runs preserve the marker; reviewed recovery does not retire markers.

If an interrupted retirement already saved the receipt for an explicit `absent` state but left its pending marker, complete that same reviewed `absent` deployment unchanged to clear the marker before separately reviewing any reactivation. Do not edit either receipt by hand.

Check mode still runs the read-only preflight. An ordinary first preview skips managed verification because it does not apply the blueprint. Recovery discovery and separately reviewed exact-record revalidation run the existing readback for the already managed registration. With the Console enabled, both recovery previews keep the directory GET checks and suppress the Console POST and cleanup probe. Tests cover both preview paths against the existing fake API and require every request to be a GET. The normal Authentik check-mode task path still reads OpenBao through `tasks/manage-secrets.yml`, where a short-lived token is created for those reads. Discovery does not add secret handling or change that path.

Before confirming a reviewed real recovery, the playbook reads the host receipt and pending-transition paths again and refuses if either exists. The recovered receipt is copied without overwriting an existing file. The playbook reads the saved file back and requires a regular file with mode `0600` whose SHA512 matches the confirmed record before it reports success. Synthetic tests verify that a newly appeared receipt or pending transition is preserved and stops confirmation.

## Implementation phases

1. Record the approved offline scope, explicit inventory opt-in, retirement sequence, recovery evidence conditions, reviewed-match adoption gate, private backup location and evidence limits in this plan.
2. Add focused checks for inventory preflight, default inertness, idempotent placement, explicit tombstoning, and the token contract.
3. Place the existing Jinja blueprint through `Deploy Authentik` only for a managed inventory state, with a new-application-only S256 policy and exact declared-human authorization policy.
4. Verify the managed or absent application/provider state after application. Preserve the check-mode path that cannot expect a new registration to exist.
5. Validate the rendered blueprint with the cached Authentik 2024.12.3 image in an isolated fixture with external networking disabled and no real credentials.
6. Run `python3 -m pytest -q -rs --tb=short platform/tests/test_agentgateway_team_oauth.py` and the existing blueprint placement test. Review the diff and commit locally.

## Validation criteria

| Step | Check | Pass condition |
|---|---|---|
| 2 | Focused registration proof | `python3 -m pytest -q -rs --tb=short platform/tests/test_agentgateway_team_oauth.py` passes and verifies the rendered contract. |
| 6 | Existing blueprint placement | `platform/tests/test_authentik_retired_apps.py` passes; the template is not a `blueprints/*.yaml` file. |
| 3 | Deployment opt-in | An omitted declaration places no registration; only the validated inventory state selects the template. |
| 3 | Managed lifecycle | Repeated `present` placement is idempotent; explicit `absent` removes only the application and provider in order; omission of a prior managed file is refused. |
| 4 | Post-apply verification | Use the superuser-only full-list option on the filtered application API request, then require one exact application and check its primary key, slug, provider link and all-policies mode. Check the provider by client ID and name, public client type and strict callback. Verify the enabled active-human and S256 bindings on the declared targets. After retirement both objects must be absent. |
| 5 | Authentik 2024.12.3 validation | The installed image accepts the rendered blueprint and the local policy check rejects missing/plain PKCE, including after a positive S256 check in the same user/session. |
| 5 | In-process consent and callback exchange | The isolated Django client follows the consent challenge through the dedicated executor to the exact fixed callback, then exchanges that callback code. A real browser or gateway client is not exercised. |
| 5 | Refresh revocation | Refresh rotates the token and access-token `uid` while preserving subject and scope. Public-client revocation without a secret returns `401 invalid_client`; synthetic provider-side revocation blocks later renewal. Already-issued access JWT revocation is not tested. |
| 1 | Change scope | Managed registration, preflight, verification, offline proof, linked gateway identity and operator guidance. Live activation remains separate. |

## Security considerations

The local proof uses no real inventory, user, credential, live API, or deployment. The default does not create an active registration or change existing users or permissions. The callback is fixed and matched strictly. The policies fail closed for missing/plain PKCE and for users not on the exact inventory allowlist. A deployed gateway must validate the approved issuer, audience, presence of `exp`, explicit inference scope, signature, access-token type, `azp`, nonempty access-only `uid`, and stable UUID `sub` before associating a person with a gateway identity. The isolated Django client follows the consent challenge to the fixed callback and exchanges its generated code, then checks token renewal, signed-token claims, and provider-side synthetic refresh revocation. Public-client token revocation is unsupported in the observed pinned-provider behavior without client authentication; already-issued access JWTs are not revoked by the local proof. A real browser or gateway client and any live registration remain unverified.

## Cross-references

- [Platform principles](../../PRINCIPLES.md)
- [Platform architecture](../../ARCHITECTURE.md)
- [Architecture document standards](../architecture/00-foundation-standards.md)
- [Identity and secrets architecture](../architecture/04-credentials-access.md)
- [Testing and CI quality](../architecture/03-testing-ci-quality.md)
- [Repository instructions](../../CLAUDE.md)
- [Codex gateway OAuth requirements](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway)
- [Authentik OAuth2 provider documentation](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)

## Explicit pilot subject check

After a separate template publication, the operator can request a subject check. The survey field `authentik_inference_subject_check` accepts the strings `true` and `false`. An omitted field or the default `false` leaves the existing behavior unchanged. Selecting `true` requires check mode and one Authentik host. The inventory must declare enrolled usernames. One enrollment selects automatically; multiple enrollments require inventory-only `authentik_inference_subject_username` naming an enrolled human. The selected person must match a unique human entry in `platform_admins` or an explicit active username/email pair from the managed user template. The selector and identity variables cannot be supplied as extra variables.

The check also requires an explicit `expected_repository_sha` survey value containing the reviewed 40-character lowercase commit SHA and `service_branch` set to `dev`. Before retaining pilot identity fields or querying Authentik, the playbook checks that the controller checkout is clean and its `HEAD` exactly matches that SHA. Check mode does not place a new checkout on the Authentik host, so this gate verifies the controller checkout that supplied the playbook rather than the host's previously deployed checkout. Ordinary deploys do not require the SHA.

The check requires a matching ownership receipt, the exact applied registration with `sub_mode: user_uuid`, and no pending transition or recovery input. Each private subject read uses one database statement to check the unique `inference` application, its link to the unique `agentgateway-inference` OAuth2 provider with matching client identifier and `sub_mode: user_uuid`, and the active internal user's UUID. This gives each returned subject one consistent database snapshot immediately before account verification and again before publication. Both reads must match the same UUID, username and email. Registration and account mismatches have separate sanitized failures. Ambiguous records stop the check. It retains the Console directory reads and omits the Console write probe.

Only a successful user and redirect verification permits publication of the canonical UUID as the top-level `inference_oauth_pilot_subject` statistic. This keeps it separate from conformance evidence. Treat the task output as private because Semaphore can retain this identifier. Review the task and its provenance before proposing a mapping in private inventory. No check grants access.

## Revision history

- 2026-12-15: Recorded the approved offline registration proof and its activation boundary.
- 2026-12-17: Recorded the pinned administrative application-list readback required by Authentik's end-user visibility filter.
- 2026-12-20: Recorded the explicit check-mode-only inference pilot subject proof, exact survey string, and restricted operator task output.
- 2026-12-21: Required the reviewed clean controller commit before the pilot subject lookup; this gate applies only when the pilot survey is selected.
