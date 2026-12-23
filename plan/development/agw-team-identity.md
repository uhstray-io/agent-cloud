# Agentgateway Personal Identity Enrollment

**Date:** 2026-12-15
**Status:** ACTIVE
**Context:** Keep personal single sign-on (SSO) disabled during offline validation. AC-1694 maps a signed Authentik subject to an existing personal gateway identity. No instance inventory, permission or service activation is part of this change.

## Problem

A renewed access token and a direct client key must carry the same model permissions and consume the same personal budget. Decision requests at `/v1/sso/decide` are exempt from the hourly token budget. Their authorization checks remain unchanged. A service account, a caller-supplied header or an unknown subject must never select a person's key.

## Design Principles

1. Omitted `agw_personal_sso` or an explicit mapping containing only `enabled: false` leaves the existing gateway routes in place. Keep the declaration in trusted inventory.
2. Accept only already enrolled people with distinct credentials and positive budgets. No SSO enrollment creates a client key.
3. Keep credentials in the existing OpenBao flow. Only the protected environment file holds the selected key values. Configuration uses environment references and the existing client key hashes.

## Architecture

```mermaid
flowchart LR
    INV["Trusted inventory"] --> VALIDATE["Enrollment and public key validation"]
    VALIDATE -->|"Valid and enabled"| OUTER["Public /v1/sso/"]
    OUTER -->|"Signed subject"| SELECT["Private selector on 4004"]
    SELECT -->|"Existing client credential"| INNER["Private listener on 4005"]
    INNER --> POLICY["Existing strict key policy"]
    DIRECT["Direct /v1/ client"] --> POLICY
```

The enabled declaration requires the boolean `enabled: true`, an HTTPS `issuer` ending in `/application/o/inference/`, the `agentgateway-inference` audience, a trusted public `jwks` and a nonempty `subjects` list. Each row pairs a canonical nonzero UUID `sub` with a unique human `identity` derived from admin or member inventory. Exclude service, internal, legacy, pool and ambiguous identities. Plaintext-key mode is incompatible with enrollment.

The filter accepts only public RS256 signing keys. It validates the shape of optional Authentik certificate fields `x5c`, `x5t` and `x5t#S256`, then keeps only `kty`, `kid`, `alg`, `use`, `n` and `e`. Supply the trusted public keys directly. The filter rejects private fields and key URLs and performs no discovery.

The public route checks the issuer, signature, expiration claim, exact audience and `azp` equal to `agentgateway-inference`, exact signed `scope` string `inference`, nonempty string `uid` and enrolled subject. The AC-1691 fixture found that `uid` changes on refresh. The stable subject selects the identity. Both the ID and access tokens carried scope and subject, but the ID token lacked `azp` and `uid`.

Only GET `models` and POST `chat/completions`, `responses`, `images/generations` and, when enabled, `decide` use the rewrite from `/v1/sso/` to `/v1/`. The public route replaces the selector header and removes the original authorization. The selector removes the subject header and applies the existing credential via `backendAuth`. Both private listeners require a loopback source. The operator UI keeps its own authentication.

## Implementation Phases

1. Validate trust, human enrollment, budgets and stored credentials in the shared declaration. Valid input projects only public signing fields and unique, budgeted people. Invalid input fails without reflecting supplied values.
2. Render the opt-in routes and protected environment file. Reject invalid configuration before deployment or key changes. Refuse personal SSO during plaintext local bootstrap. The enabled render must use the existing key policy and the disabled render must preserve the current routes.
3. Keep activation blocked pending complete runtime verification and an independently authorized rollout. The runtime checks below must pass before activation.

## AC-1727 Workflow Environment and Cleanup Contract

The three existing gateway templates have distinct `isolated_environment` declarations. Semaphore task 39965 failed in check mode before key validation or placement because the shared environment supplied `bao_role_id`, `bao_secret_id` and `openbao_addr` as extra vars. It made no changes and did not verify the stored-key preflight.

The personal input guard remains on the ordinary deploy and client-key paths and is shared with Clean Deploy agentgateway. Clean deploy authenticates to OpenBao before `tasks/clean-service.yml` whether personal SSO is enabled or not. It reads and validates stored personal keys only when personal SSO is enabled. Since that workflow removes the existing deployment before redeploying it, use only the ordinary `Deploy agentgateway (Dev)` in approved check mode to verify the dedicated Dev environment. See the [Semaphore environment instructions](../../platform/semaphore/README.md#isolate-agentgateway-workflow-environments) for the merge, template publication and provisioning boundary.

The existing Dev templates can be read and validated directly by `Provision Seed Environment (Dev)`. Separate template publication is not required to seed them. The OpenBao address comes from inventory. Offline checks passed for the source changes, but do not establish a live environment binding or personal sign-in.

## Validation Criteria

| Check | Pass condition |
|---|---|
| Local configuration | `python3 -m pytest -q -rs platform/tests/test_agw_personal_sso.py platform/tests/test_agw_config_previous.py` passes without skipped tests. |
| Existing gateway behavior | `bats platform/tests/test_service_agentgateway.bats` passes. |
| Source checks | `ruff check platform/tests/test_agw_personal_sso.py platform/playbooks/filter_plugins/agw_personal_sso.py` and the scoped diff checks pass. |
| Runtime before activation | Reject missing and unambiguously expired synthetic token claims; prove a shared budget across renewed tokens and direct keys, grant isolation, denied paths, private listener isolation, and absence of credential or subject leakage. Exact expiry tolerance and live activation remain open. |
| Protected workflow launch | Guarded gateway templates use their own provisioned environments. The guard rejects injected OpenBao variables before key checks or placement. Check-mode verification uses `Deploy agentgateway (Dev)` with its dedicated environment. |

On 2026-12-15, the draft against the pinned Agentgateway v1.5.0 image returned HTTP 200 for synthetic model discovery one second after the signed expiration time and HTTP 401 two minutes after it. These two observations do not establish the cutoff. Joseph deferred investigation of exact expiration tolerance to AC-1695; AC-1694 checks only missing expiry and a token expired by five minutes. **The exact cutoff and live activation remain unresolved.**

In an isolated draft check, removing one synthetic subject and rendering again changed that person's discovery response from HTTP 200 to HTTP 403. A second person and a service retained HTTP 200. This used the same credentials across two gateway starts. Live revocation, hot reload and rollback remain unverified.

## Security Considerations

For subject rotation, replace the row atomically. Never accept two subjects for one identity. To withdraw personal sign-in, remove the subject mapping and run **Deploy agentgateway** before removing the identity or revoking its direct key. Disable `agw_personal_sso` when removing the last mapping. Verify that the removed subject is denied and the remaining grants still work.

Changing the issuer allowlist alone may leave existing refresh tokens usable. Follow the [issuer withdrawal and retirement procedure](agw-team-oauth.md#retirement-and-rollback) separately. Direct keys have their own lifecycle. An invalid or duplicate enrolled key blocks key changes before a write. AC-1708 tracks recovery of that state.

For signing-key rotation, trust both public keys while verifying a token signed by the new key against the intended service. Retain the old key until verification succeeds and tokens it signed have expired, accounting for the unresolved expiry tolerance in AC-1695.

For rollback, render the last approved source with current enrollment and current keys through the normal Semaphore deployment. Leave SSO disabled if trust cannot be confirmed. Do not restore an old JWT configuration or an old environment file. The key comparison in `rollback-inference-route.yml` cannot detect a removed subject when all key hashes still match. Both normal and interrupted deploys must refuse to promote a staged configuration containing `jwtAuth` to `config.yaml.previous`. That safeguard does not inspect or remove pre-existing backups.

## Cross-references

- [Project standards](../../CLAUDE.md)
- [Automation model](../architecture/01-automation-model.md)
- [Testing and quality](../architecture/03-testing-ci-quality.md)
- [Credential management](../architecture/04-credentials-access.md)

## Revision History

| Date | Summary |
|---|---|
| 2026-12-15 | Recorded the offline enrollment design, configuration checks, rollback constraints and unresolved runtime boundaries; AC-1694 adds synthetic pinned-image coverage while AC-1695 owns exact expiry tolerance. |
| 2026-12-23 | AC-1727 records the shared-environment check-mode failure, guarded clean-deploy ordering and offline source verification at the recorded local source head. |
