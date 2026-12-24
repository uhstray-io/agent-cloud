# Agentgateway per-user model discovery

## Goal

Expose each authenticated personal SSO caller's existing authorized text models through the native `GET /v1/sso/models` response. Preserve the gateway's OpenAI `data[]` catalog and add a Codex-compatible `models[]` catalog whose slugs exactly match visible model IDs. Add `chat_models[]` as plain IDs for models that support chat completions. Image and decision routes remain outside the text catalog.

## Design

Use agentgateway v1.5.0 native response transformation on the successful model-discovery GET only. Derive catalog entries from the response already filtered by the caller's existing key grants. Keep errors and other paths unchanged. Use the approved Codex fixture fields with empty `base_instructions`; do not add upstream credentials, arbitrary instructions, or new grants. Keep data dynamic so added or removed authorized models are reflected without a separate catalog source. OpenRouter text models support Responses and chat; Anthropic models are chat-only; image and decision models do not enter either text catalog.

## Verification

First run the shared synthetic Codex fixture to confirm accepted response fields and refresh behavior. Extend the existing isolated pinned gateway harness to test two identities with distinct grants, including slash IDs, OpenRouter text models, chat-only Anthropic models, and excluded image/decision models. Existing personal SSO coverage retains denial behavior; render and runtime coverage must keep per-user grants intact. Run the focused personal SSO, unified provider, and discovery tests; then run `git diff --check` and the exact scope check in the handoff brief.
