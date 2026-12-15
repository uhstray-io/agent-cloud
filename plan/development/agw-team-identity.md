# Agentgateway Personal Identity Enrollment

**Date:** 2026-12-15
**Status:** ACTIVE
**Context:** AC-1694 integrates personal Agentgateway SSO with the existing per-identity key policy. This first slice validates the inventory boundary offline; later authorized work will connect it to the gateway configuration and prove the complete request path. No deployed configuration or runtime route changes in this slice.

## Problem

Personal OAuth identities need a trusted, explicit mapping to an already budgeted human gateway identity. Malformed inventory, untrusted keys, service accounts, ambiguous identity names, and unmapped or unbudgeted people must fail closed before any later rendering or mutation can use the mapping. Runtime integration must preserve the existing key policy, UI, private listeners and decision path.

## Design Principles

1. Absent `agw_personal_sso` is represented as `{'enabled': false}`. Explicit null, wrong types and malformed declarations fail closed; enablement requires the boolean value `true`.
2. Validate native Ansible values strictly and return only normalized public configuration. Failures use a constant message and never echo input.
3. Preserve the existing strict API key policy and its effective per-identity, tier and global token budgets.
4. Accept only explicit UUID subject rows for unique budgeted human identities; service and pool identities are excluded.
5. Use synthetic data for tests. This slice performs no deployment, provider registration, credential creation, permission change or network access.

## Architecture

```mermaid
flowchart LR
    INV["Optional agw_personal_sso inventory"] --> VALIDATE["Independent enrollment validator"]
    DECL["Raw admins and derived human identities"] --> VALIDATE
    POLICY["Existing policy and effective budgets"] --> VALIDATE
    VALIDATE -->|"disabled or validated public data"| RESULT["No runtime integration in this slice"]
    VALIDATE -->|"constant safe failure"| STOP["Fail closed"]
```

The validator requires an HTTPS issuer with the exact inference application path and no URL ambiguity, the `agentgateway-inference` audience, and an allowlisted signing-only RS256 JWKS with unique safe key identifiers and valid public RSA parameters. The Authentik public JWKS projection also accepts the known `x5c`, `x5t` and `x5t#S256` fields in their expected public types, validates the certificate and thumbprint shapes, then strips those fields from normalized output. Private fields and URL-based key references such as `x5u` and `jku` are refused. Enrollment uses explicit `{sub, identity}` rows with canonical non-nil UUID subjects. Every identity must resolve uniquely to a declared human admin or member and to one existing effective token budget. Gated raw administrator and raw member declarations are checked alongside their derived identities; service accounts, bad member group declarations, service identities, internal identities, `legacy-shared`, pool identities, ambiguous usernames and plaintext-key mode cannot qualify. Each identity and subject is unique. Subject rotation is one atomic per-identity replacement: the old and new subjects must never overlap in one mapping. No secret material or secret reference is accepted.

The later runtime integration is planned as follows and remains pending. On the authorized base render strict JWT validation on the existing public listener. After validation, rewrite only these method/path pairs from `/v1/sso/` to `/v1/`: `GET /v1/sso/models`, and `POST /v1/sso/chat/completions`, `POST /v1/sso/responses`, `POST /v1/sso/images/generations` and `POST /v1/sso/decide`. These methods match the upstream model-discovery and request paths. Keep private ports distinct, loopback-source-only and unpublished. A private exact-subject selector applies the identity's backend key from `.env`, removes incoming Authorization, overwrites forged selector headers and sends the request into the existing strict key path. No admin or unrelated path is exposed; the selector, personal credentials and upstream secrets are never forwarded or printed. The existing separate decision route and key policy remain in force. The AC-1691 direct-code contract recorded in the approved handoff requires RS256, the exact issuer, `aud` and `azp` equal to `agentgateway-inference`, signed `inference` scope, valid `exp`, enrolled UUID `sub`, and nonempty `uid`. The `uid` changes on refresh and cannot identify a person. An ID token also carries `scope` and `sub` but lacks `azp` and `uid`; reject ID tokens and any wrong token type. Confirm this contract against AC-1691 before claiming runtime compatibility.

## Implementation Phases

1. **Enrollment validation (this slice).** Add this plan and focused synthetic failure tests for malformed trust data, malformed enrollment data, wrong native types, service identities and budget gaps. Implement the standalone Ansible filter. **Acceptance:** valid synthetic inputs return only normalized public configuration and UUID-to-identity rows; disabled input returns an explicit disabled mapping; each invalid case is rejected without reflecting supplied values.
2. **Runtime wiring (pending AC-1690 release).** Attach strict JWT and exact method/path handling to the existing public listener; preserve the private loopback selector and strict key policy; guard all mutations before playbook changes. **Acceptance:** no pre-mutation step runs on invalid enrollment, extra-vars cannot bypass validation, and existing access and disabled-mode renders remain unchanged.
3. **Pinned runtime proof (pending).** Use synthetic signed tokens and backends to verify both access modes share each person's budget, a second person and service remain separate, restricted paths fail, renewed tokens work, discovery is correct, and no private listener or secret reflection is exposed. This is not authorized in the first slice.
4. **Rotation, rollback and release proof (pending).** Replace one subject or key at a time, verify the new value, then remove the old value; keep per-identity subject replacement atomic. **Acceptance:** no stale mapping or key fallback reappears after rollback, and only the approved integration files are in the later slice.
5. Run the focused test suite, lint, mutation checks for trust and enrollment guards, staged offline secret audit, local commit and scope check. **Acceptance:** all named checks pass with no skips, and the commit contains only the three files owned by this slice.

## Validation Criteria

| Check | Pass condition |
|---|---|
| Focused pytest | `PATH=/opt/podman/bin:$PATH python3 -m pytest -q -rs platform/tests/test_agw_personal_sso.py` exits 0 with no skips |
| Ruff | `ruff check platform/tests/test_agw_personal_sso.py platform/playbooks/filter_plugins/agw_personal_sso.py` exits 0 |
| Scope check | The specified post-commit scope check exits 0 and prints `scope-check: ok` |
| Mutation checks | Each trust and enrollment guard fails its focused test when deliberately broken and is restored byte-for-byte |

## Security Considerations

The mapping is opt-in and contains no credentials. A subject mapping is valid only while its identity remains a uniquely declared, budgeted human; removal from the declarations or loss of an effective budget makes validation fail closed. Rotate one identity atomically: validate a new public key or replace that identity's subject row, verify the replacement with synthetic evidence and the later authorized runtime proof, then remove the old key or mapping after verification. Never keep both subject rows for one identity or a fallback to removed mappings. Rollback uses the current validated configuration and must not restore stale subject rows or key fallbacks. The later runtime integration, claim-contract confirmation and pinned-container validation are pending; this slice makes no claim that a live token, issuer, identity provider or deployment was validated.

## Cross-references

- [`plan/architecture/00-foundation-standards.md`](../architecture/00-foundation-standards.md)
- [`plan/architecture/01-automation-model.md`](../architecture/01-automation-model.md)
- [`plan/architecture/03-testing-ci-quality.md`](../architecture/03-testing-ci-quality.md)
- [`plan/architecture/04-credentials-access.md`](../architecture/04-credentials-access.md)
- [`AGENTS.md`](../../AGENTS.md)

## Revision History

| Date | Summary |
|---|---|
| 2026-12-15 | Captured the approved offline enrollment-validation slice, its rollback and rotation boundaries, and synthetic-only proof limits. |
