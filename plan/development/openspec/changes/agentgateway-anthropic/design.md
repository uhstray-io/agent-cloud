# Design: Claude Haiku and Opus on the agentgateway

Author: Joseph A. Wisneski IV <stray@uhstray.io>. Decisions made by the operator on 2026-12-03
(batch index decisions 4 and 5).

## Spike result (2026-12-03, pinned image `cr.agentgateway.dev/agentgateway:v1.5.0`)

The result is from the committed wire test `platform/tests/test_agw_anthropic_wire.py`, run on the
pinned image with a recorder in place of Anthropic. The recorder answered with the upstream fixtures
`crates/llm/src/tests/response/anthropic/basic.json` and `stream_basic.json` at tag v1.5.0. Nothing
was sent to Anthropic.

- P1, pointing, PROVEN. `provider: anthropic` with `params.baseUrl` set to `http://<host>:<port>/v1`
  is accepted, and a chat request posts to `/v1/messages`, the base path counted once (test
  `test_the_built_in_provider_posts_to_the_messages_path_under_the_base_url`). For U3 this means the
  base URL is the only thing a test can redirect. Production renders `params.baseUrl:
  https://api.anthropic.com/v1` on the provider entry (D5). The built-in provider's host and base path are
  `api.anthropic.com` and `/v1` (`crates/llm/src/anthropic.rs:17` and `:22`), and the base URL is handled at
  `crates/agentgateway/src/types/local.rs:1026-1064`. In v1.5.0 a default base URL is given only to `Preset`
  providers (`crates/agentgateway/src/types/local.rs:1014-1023`), and `anthropic` is a `Builtin` provider
  (`:872-887`), so the host has to be named in the render.
- P2, version header, PROVEN. The gateway sends `anthropic-version: 2023-06-01` (test
  `test_the_built_in_provider_sends_the_anthropic_version_header_as_observed`). For U3 this means
  nothing is rendered for the version; the gateway supplies it.
- P3, key, PROVEN. The value of the `$ANTHROPIC_API_KEY` environment reference goes only in the
  `x-api-key` header, and the caller's key reaches neither a header nor the body (test
  `test_the_gateway_key_goes_in_a_header_and_the_client_key_goes_nowhere_upstream`). For U3 this means
  the Anthropic entries render `params.apiKey: $ANTHROPIC_API_KEY` and the caller's key is never
  forwarded.
- P4, translation, PROVEN. An OpenAI-format chat request is translated to a Messages request: `model`
  is `params.model`, a system message becomes the `system` field, user content becomes a list of
  `{"type": "text", ...}` blocks, and `max_tokens` 4096 is added. The caller receives a
  `chat.completion` carrying the upstream text (test
  `test_an_openai_chat_is_translated_to_a_messages_request_and_answered_as_a_chat_completion`). For
  U3 this means client code needs no change, and no `max_tokens` has to be rendered: the gateway's 4096
  applies to a request that sends none. A caller that needs a longer reply sends its own `max_tokens`.
- P5, usage without streaming, PROVEN. The caller's usage reports prompt 15, completion 21 and total
  36 from Anthropic's input 15 and output 21. `prompt_tokens_details` carries `cached_tokens` 12 and
  `cache_write_tokens` 13, and those cache counts are not added to `prompt_tokens`. A 10-token budget
  refuses the second call with HTTP 429 before any upstream call (test
  `test_a_non_streamed_call_reports_usage_and_the_budget_blocks_the_second_call`). The budget is charged
  more than the caller's total: a 60-token budget refuses the second call and a 62-token budget lets it
  through, so the call is charged about 61, which matches the input, output, cache read and cache write
  counts together (test `test_a_non_streamed_call_charges_the_budget_with_the_cache_tokens_as_observed`).
  This was measured on a per-key budget with the model not pooled. For U3 this means a budget runs out
  sooner than the usage a caller sees adds up to. The charge through the pool, the charge of streamed cache
  tokens and Anthropic's billing of them are not proven (see "Not proven here").
- P6, usage with streaming, PROVEN. The streamed reply is `chat.completion.chunk` lines ending with
  `[DONE]`, and one chunk carries usage (15, 21, 36). The second call is refused with HTTP 429 (test
  `test_a_streamed_call_reports_usage_on_a_chunk_and_the_budget_blocks_the_second_call`). For U3 this
  means the budget is charged from a streamed reply without a per-model transformation.
- P7, usage opt-out, PROVEN, no bypass. A streamed request with `stream_options.include_usage: false`
  still carries usage to the caller on exactly one chunk (15, 21, 36; the other chunks carry `"usage": null`),
  and the second call is refused with HTTP 429 (test
  `test_a_caller_who_opts_out_of_usage_still_spends_the_budget_as_observed`). For U3 this means the
  Anthropic entries need no streamed-usage `transformation`, unlike the vLLM and OpenRouter entries
  (`platform/services/agentgateway/deployment/templates/config.yaml.j2:413-414` for the OpenRouter
  one).
- P8, `/v1/responses`, REFUTED. The request is refused with HTTP 400 and no upstream call is made
  (test `test_the_responses_and_completions_routes_for_the_anthropic_model_as_observed`). Through the
  pool it is refused too, with HTTP 400 "unsupported conversion: from Responses to provider anthropic"
  and no upstream call (test `test_the_responses_and_completions_routes_through_the_pool_as_observed`).
  For U3 this means no route for `/v1/responses` needs to be blocked in the render; the gateway already
  refuses it.
- P9, `/v1/completions`, forwarded UNTRANSLATED. The request reaches the recorder at
  `<baseUrl>/completions`, and the recorder answered 200 only because it answers any path. The
  Anthropic API has no such path, so this route is unusable for these models (test
  `test_the_responses_and_completions_routes_for_the_anthropic_model_as_observed`). Through the pool
  the gateway answers HTTP 403 `model_not_allowed` and makes no upstream call (test
  `test_the_responses_and_completions_routes_through_the_pool_as_observed`). For U3 this means the
  documentation says chat completions only, and no render test is needed beyond checking that no
  Anthropic provider entry lists `formats`. The limit is recorded under "Not done here".
- P10, shared pool, PROVEN. A pooled model renders as two entries. The client-facing entry, named
  `claude-haiku-5-5`, is the template's relay: a `custom` provider that lists the `completions` and
  `responses` formats and carries the streamed-usage `transformation`, pointed at the gateway's own loopback
  pool listener. The hidden entry, `pool/claude-haiku-5-5`, is the one that calls the upstream. Through the
  real template pool render, with that hidden entry replaced by the Anthropic provider, the first call
  returns 200 at `/v1/messages` with model
  `claude-haiku-5-5` and `x-api-key` set to the gateway key. The second call returns 429 from the
  pool's 10-token budget (test `test_a_shared_pool_calls_the_built_in_anthropic_provider_under_the_pool_budget`).
  For U3 this means the Anthropic models can sit behind the existing pool path with no change to the
  client-facing relay: the Anthropic rules of D5 to D7 bind the hidden `pool/<name>` entry only.

## Decisions

**D1. Two models, client names equal to Anthropic ids.** Exactly `claude-haiku-5-5` and
`claude-opus-5-5`; the client name and `params.model` are the same id. Why: the operator named these
two models, and one name per model keeps the allow-list and the verify simple. Whether Anthropic
accepts these ids is not proven here (see "Not proven here").

**D2. Callers are the union of two inventory inputs.** Who may call the Anthropic models is
`agw_anthropic_identities` (a list of identity names) plus, when `agw_anthropic_admins` is true
(default false), every admin-derived identity. Service clients are allowed only by being listed.
Internal identities are never allowed. Why: this is the same rule the OpenRouter change uses
(`agentgateway-openrouter/design.md`, D4), so an operator learns one rule; the inputs are named
separately so the Anthropic grant is not tied to the OpenRouter list.

**D3. One shared spend pool.** One pool identity `anthropic-pool` serves both models, with
`agw_client_policies.anthropic-pool.tokens_per_hour: 100000000` (100,000,000; batch index decision 20,
2026-12-04, which replaces 50,000,000). Why: per-token billing on one account is capped as a whole, and
one pool makes the cap a single number to read. The figure was set after P5 showed that the gateway
charges cache read and cache write tokens as well, so it answers the first item under "Open for the build".

**D4. The key is an existing secret, never generated.** `secret/services/agentgateway:anthropic_api_key`
is declared as `existing`, and it is declared and required only while an Anthropic model is declared.
`env.j2` renders `ANTHROPIC_API_KEY=` and the config references `$ANTHROPIC_API_KEY`. Why: an
unconditional declaration would create an empty field on every gateway that never uses Anthropic; the
same reasoning is recorded for the OpenRouter key.

**D5. Production renders `params.baseUrl: https://api.anthropic.com/v1` on the provider entry.** The
provider entry is the hidden `pool/<name>` entry when the model is pooled; the pool's relay keeps its
loopback `baseUrl`. Why: in v1.5.0 a default base URL is given only to `Preset` providers, and `anthropic`
is a `Builtin` provider (`crates/agentgateway/src/types/local.rs:1014-1023` and `:872-887`), so the host
has to be named in the render, and an `https` base URL becomes backend TLS (`:1062-1064`). This replaces
the earlier choice to omit `params.baseUrl` (batch index decision 13).

**D6. No streamed-usage transformation.** The Anthropic provider entry (the hidden `pool/<name>` entry
when the model is pooled) carries no `transformation`; the pool's client-facing relay keeps the template's.
Why: task 2.12 (`platform/tests/test_agw_anthropic_wire.py`,
`test_a_pooled_stream_dropped_mid_reply_charges_the_budgets_as_observed`) measured a pooled stream dropped
after its first text delta. The caller's budget was charged at most 19 tokens and the pool's budget 20 to
35 tokens, of a 36-token reply whose `message_start` usage is input 15 and output 5. Putting the
streamed-usage transformation on the hidden entry changed no status. Batch index decision 48 (2026-12-05)
therefore renders none, and "Known limit" records what a dropped stream costs.

**D7. No blocking of `/v1/responses` or `/v1/completions` in the render.** Why: P8 is refused by the
gateway already, directly and through the pool. P9 is forwarded to a path Anthropic does not serve when
the model is not pooled, and refused with 403 when it is; the documentation covers both. The Anthropic
provider entry lists no `formats`, and a render test checks that; the pool's client-facing relay keeps the
template's `formats`.

## Known limit

A caller that drops a stream mid-reply is charged about the `message_start` usage only, while Anthropic
bills the whole reply. Task 2.12 measured this on the pinned image: a pooled stream dropped after its first
text delta charged the caller's budget at most 19 tokens and the pool's budget 20 to 35 tokens, of a
36-token reply. The fix is tracked as AC-1422. The pool cap therefore does not bound what a dropped stream
costs on Anthropic's side.

## Not proven here

- Whether Anthropic's API accepts the model ids `claude-haiku-5-5` and `claude-opus-5-5`. No real key
  was used; the rollout check sends one real request per model through the gateway.
- The TLS path to the rendered `https://api.anthropic.com/v1`: the committed test points at a plain-HTTP
  recorder, so it does not exercise `crates/agentgateway/src/types/local.rs:1062-1064`. The rollout
  check covers it.
- Whether an OAuth-style key takes another auth path. The constant `OAUTH_TOKEN_PREFIX` is at
  `crates/llm/src/anthropic.rs:20`. The operator's key is an ordinary API key as far as this change
  knows, and no key file was read to confirm it. The rollout check covers it.
- Whether the production gateway host reaches `api.anthropic.com` over HTTPS. The rollout check in
  `tasks.md` 4.4 covers it. A local-dev gateway cannot verify that host at all, for the reason the
  OpenRouter change records: the local overlay's `SSL_CERT_FILE` replaces the public CA roots
  (`agentgateway-openrouter/design.md`, "Spike result").
- How much a dropped stream is charged: see "Known limit" above.
- Real token counts and prompt-caching billing on Anthropic's side. P5 shows what the gateway reports
  and charges for one fixture reply, not what Anthropic bills.
- What a streamed call with cache tokens is charged. The stream fixture's cache counts are zero, so P6 and
  P7 show a charge from input and output only. Task 2.14 (AC-1417) tests it.
- What the per-identity and pool budgets are charged when the model is pooled. P5's bracket was measured on
  a model that is not pooled, and P10 shows only that the pool's budget is charged. Task 2.14 (AC-1417) tests it.

## Open for the build

- **The pool cap's unit.** Settled by batch index decision 20 (2026-12-04): `anthropic-pool` is capped at
  100,000,000 tokens an hour, which replaces the 50,000,000 approved before P5 showed that the gateway
  charges cache read and cache write tokens as well.
- **Every Anthropic model behind the pool.** Settled by batch index decision 45: an Anthropic entry without
  `pool_identity` is refused at deploy time, and so are Anthropic entries that name different pool
  identities, so every call is charged to the one shared pool.
- **A spec for the pool itself.** The pool's two-entry shape (P10) is written down only in a comment in
  `config.yaml.j2`, and no spec states it. This change's spec names it for the Anthropic models alone.

- **One provider table or a second copy.** Settled by batch index decision 45: the Anthropic rules are a
  second copy beside the OpenRouter ones, not one provider table.
- **A glob in an identity's own allow-list.** Settled by batch index decision 45: a glob character in any
  identity's `allowed_models` is refused at deploy time.
- **Relation to `llm-gate` in plan 08.** `plan/development/08-erpnext.md:38` says exactly two paths lead
  toward Anthropic, the MCP exposure profile and the `llm-gate` service, and `:97` names `llm-gate` the
  single custodian of the Anthropic key. `llm-gate` is not deployed: no service directory exists under
  `platform/services/`. This change adds a third path, through the gateway, for the identities D2 allows.
  Plan 08's rule is about ERPNext data, and nothing here routes ERPNext data, but the two plans now
  disagree on who holds the Anthropic key. The operator decides how they relate; this change does not.

## Not done here

- `/v1/responses` and `/v1/completions` for these models: chat completions only (P8, P9, D7).
- Image models and other Anthropic models beyond the two named above.
