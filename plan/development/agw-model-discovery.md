# Agentgateway per-user model discovery

**Date:** 2026-12-23
**Status:** IMPLEMENTED
**Context:** Personal SSO callers need native client model catalogs derived from their existing gateway grants. This plan records the scoped contract and its local evidence.

## Problem

Expose each authenticated personal SSO caller's existing authorized text models through the native `GET /v1/sso/models` response. Preserve the gateway's OpenAI `data[]` catalog and add a Codex-compatible `models[]` catalog whose slugs exactly match visible model IDs. Add `chat_models[]` as plain IDs for models that support chat completions. Image and decision routes remain outside the text catalog.

## Design principles

Use agentgateway v1.5.0 native response transformation on the successful model-discovery GET only. Derive catalog entries from the response already filtered by the caller's existing key grants. Keep errors and other paths unchanged. Use the approved Codex fixture fields with empty `base_instructions`; do not add upstream credentials, arbitrary instructions, or new grants. Keep data dynamic so added or removed authorized models are reflected without a separate catalog source. OpenRouter text models support Responses and chat; Anthropic models are chat-only; image and decision models do not enter either text catalog.

## Architecture

```mermaid
flowchart LR
    Caller["Personal SSO caller"] --> Gateway["Gateway key grants"]
    Gateway --> Data["Filtered data[]"]
    Data --> Responses["Responses models[]"]
    Data --> Chat["chat_models[]"]
```

## Acceptance checks

- Each caller receives only the models allowed by that caller's existing key grants.
- `data[]` remains present; `models[]` contains only Responses-capable text models and uses each visible model ID as its slug.
- `chat_models[]` contains the visible text model IDs that support chat, including chat-only Anthropic models.
- Image and decision models are absent from both text catalogs.
- Non-success responses and other routes remain unchanged.
- The focused synthetic gateway and personal SSO checks pass without silently skipping runtime cases.

## Implementation phases

### Phase 1: Catalog transformation

**Goal:** Expose caller-filtered models in the client catalog shapes.

**Tasks:**
1. Render `models[]` and `chat_models[]` from the filtered response body.
2. Preserve existing authorization and route matching.
3. Verify the render and isolated gateway behavior for distinct personal identities.

**Acceptance criteria:** The checks below pass for both identities, with denied and non-success behavior preserved.

## Validation criteria

| Check | Pass condition |
|---|---|
| Isolated discovery and personal SSO tests | Exit zero with no skipped runtime cases. |
| Diff whitespace check | `git diff --check` exits zero. |
| Scope check | The exact brief command prints `scope-check: ok` and exits zero. |

## Security considerations

- Catalog output is derived from the caller-filtered response and does not add grants or credentials.
- The transformation leaves errors unchanged and does not expose image or decision routes as text models.

## Cross-references

| Document | Relationship |
|---|---|
| [Engineering standards](../../CLAUDE.md) | Sets the rules for gateway changes and verification. |
| [Team access](agw-team-access.md) | Defines provider routing and the personal sign-in boundary. |
| [Gateway architecture](../../platform/services/agentgateway/context/architecture.md) | Describes the gateway architecture and model routing. |
| [Discovery tests](../../platform/tests/test_agw_model_discovery.py) | Covers rendered discovery catalogs and client compatibility. |

## Verification

First run the shared synthetic Codex fixture to confirm accepted response fields and refresh behavior. Extend the existing isolated pinned gateway harness to test two identities with distinct grants, including slash IDs, OpenRouter text models, chat-only Anthropic models, and excluded image/decision models. Existing personal SSO coverage retains denial behavior; render and runtime coverage must keep per-user grants intact. Run the focused personal SSO, unified provider, and discovery tests; then run `git diff --check` and the exact scope check in the handoff brief.

## Revision History

| Date | Change |
|---|---|
| 2026-12-23 | Recorded the implemented catalog contract and acceptance checks. |
