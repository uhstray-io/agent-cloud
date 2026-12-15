# Team inference OAuth registration proof

**Date:** 2026-12-15
**Status:** PROPOSED
**Context:** This plan defines an offline proof for a dedicated Authentik public OAuth client used by team inference clients. The new template stays inert and does not grant access.

## Problem

Codex and Pi need a browser authorization-code flow with PKCE while inference keeps per-person identity and usage limits. The existing Authentik operator application is separate and must retain its current confidential-client login. Authentik accepts plain or absent PKCE on the pinned 2024.12.3 image, so the new client needs an explicit fail-closed S256 restriction.

## Design principles

- Preserve the operator application, the app catalog, enabled-app selection and existing client credentials.
- Keep the inference registration in `platform/services/authentik/deployment/templates/inference-oauth.yaml.j2`, outside `blueprints/*.yaml` and all deployment references, until separately approved.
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

The template defines a new public client with a strict loopback redirect, explicit scope mappings, the existing Authentik signing certificate and an inference-specific application. It remains unreferenced by deployment configuration. The proof verifies that a valid S256 authorization request reaches the dedicated flow and that the separate application-bound policy denies missing or plain PKCE on a warmed session. The isolated Django client follows the consent challenge through the exact internal flow executor to the fixed loopback callback and exchanges the resulting code.

## Client contract and activation boundary

The proposed Codex and Pi client contract uses public client identifier `agentgateway-inference`, authorization-code grant with PKCE method `S256`, and the fixed redirect `http://127.0.0.1:43127/callback`. Clients request `openid inference offline_access` from `/application/o/authorize/` and exchange codes at `/application/o/token/`. The synthetic proof issuer is `https://authentik.example.test/application/o/inference/`; a reviewed registration must replace the origin while preserving the `/application/o/inference/` path and trailing slash. The proposed gateway validation requires an RS256-signed access token with that issuer, audience `agentgateway-inference`, an `exp` claim, exact scope string `inference`, a nonempty `uid`, `azp` equal to the client identifier, and a stable UUID `sub`. The ID token carries the same UUID `sub` and `scope` but has neither `uid` nor `azp`; access-token-only claims must not be inferred from the ID token. The refresh grant returns a new refresh token and a new access-token `uid` while preserving subject and scope. In the pinned image, the public client cannot authenticate `/application/o/revoke/` with only its client identifier and receives `401 invalid_client`; the proof therefore revokes the synthetic refresh row provider-side and confirms a later renewal fails.

The check proves the template's proposed token contract in the pinned image with synthetic user/session data and a local callback URL. It does not prove current Codex/Pi or gateway behavior, activate the template, configure a deployed gateway, or demonstrate a live Authentik registration. Activation remains blocked pending separately reviewed placement and permission changes plus an end-to-end check from the actual client through the deployed gateway.

## Implementation phases

1. Record the approved offline scope and evidence limits in this plan.
2. Add a focused test for template rendering, inertness, public-client grants, fixed redirect, scopes and token claim contract.
3. Add the separate Jinja blueprint template with a dedicated flow and a new-application-only S256 policy.
4. Validate the rendered blueprint with the cached Authentik 2024.12.3 image in an isolated fixture with external networking disabled and no real credentials.
5. Run targeted tests, the existing blueprint-placement test, review the diff and commit locally.

## Validation criteria

| Check | Pass condition |
|---|---|
| Focused registration proof | The target pytest command passes and shows the expected rendered contract. |
| Existing blueprint placement | `platform/tests/test_authentik_retired_apps.py` passes; the template is not a `blueprints/*.yaml` file. |
| Deployment inertness | No deployment, shared-blueprint or catalog configuration references the new template. |
| Authentik 2024.12.3 validation | The installed image accepts the rendered blueprint and the local policy check rejects missing/plain PKCE, including after a positive S256 check in the same user/session. |
| In-process consent and callback exchange | The isolated Django client follows the consent challenge through the dedicated executor to the exact fixed callback, then exchanges that callback code. A real browser or gateway client is not exercised. |
| Refresh revocation | Refresh rotates the token and access-token `uid` while preserving subject and scope. Public-client revocation without a secret returns `401 invalid_client`; synthetic provider-side revocation blocks later renewal. Already-issued access JWT revocation is not tested. |
| Scope boundary | Only this plan, the new template and its test change. |

## Security considerations

This proof must not create an active registration, add users or groups, change permissions, install a blueprint, or deploy. The callback is fixed and matched strictly. The policy fails closed for missing request context, a missing challenge, a non-authorization-code grant or a method other than S256. A deployed gateway should validate the approved issuer, audience, presence of `exp`, explicit inference scope, signature, access-token type, `azp`, nonempty access-only `uid`, and stable UUID `sub` before associating a person with a gateway identity. The isolated Django client follows the consent challenge to the fixed callback and exchanges its real generated code, then checks token renewal, signed-token claims, and provider-side synthetic refresh revocation. Public-client token revocation is unsupported in the observed pinned-provider behavior without client authentication; access-token JWT revocation remains untested. A real browser or gateway client and any live registration remain unverified; activation remains blocked until their end-to-end compatibility and the separate placement/permission review are completed.

## Cross-references

- [Platform principles](../../PRINCIPLES.md)
- [Platform architecture](../../ARCHITECTURE.md)
- [Architecture document standards](../architecture/00-foundation-standards.md)
- [Identity and secrets architecture](../architecture/04-credentials-access.md)
- [Testing and CI quality](../architecture/03-testing-ci-quality.md)
- [Repository instructions](../../CLAUDE.md)
- [Codex gateway OAuth requirements](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway)
- [Authentik OAuth2 provider documentation](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/)

## Revision history

- 2026-12-15: Recorded the approved offline registration proof and its activation boundary.
