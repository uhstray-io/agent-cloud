# Claude Haiku and Opus on the agentgateway

Author: Joseph A. Wisneski IV <stray@uhstray.io>. Requested by the operator on 2026-12-03; the
decisions below were made then (batch index decisions 4 and 5) and are recorded in `design.md`.

Companion changes: `agentgateway-openrouter` (the nearest precedent: an opt-in hosted model with a
per-identity allow-list, a refused-before-render declaration and a spend guard; this change follows
its shape) and `inference-gateway-agentgateway` (the gateway this change extends: its `llm` model
list, key rendering, per-identity budgets and deploy verify are the base).

## Why

The gateway serves one upstream, vLLM on the DGX Spark pair, and one OpenRouter-hosted model family.
Some work wants Anthropic's Claude models directly, from the operator's own Anthropic account, which
is billed per token. Serving them through the gateway keeps what the gateway exists for: clients
hold a per-identity key and never the upstream credential, the per-identity token budgets apply, and
the identity label stays on metrics and logs.

Per-token billing means spend must be opt-in at two levels, per model and per identity, and must be
charged to one shared pool. A typo or a wildcard must not open a paid route to every client. The pool
cap does not bound what a stream dropped mid-reply costs on Anthropic's side, because the gateway
charges such a stream only part of what Anthropic bills (`design.md`, "Known limit"; batch decision 48
ships this as a recorded limit, and AC-1422 tracks the fix).

## What changes

- The built-in Anthropic provider is used for two models, `claude-haiku-5-5` and `claude-opus-5-5`.
  Each is an `agw_models` entry with `provider: anthropic`, the client name and `params.model` both
  the Anthropic model id. The Anthropic provider entry renders `params.baseUrl: https://api.anthropic.com/v1` and no `transformation` or
  `formats`; behind the shared pool that is the hidden `pool/<name>` entry, and the client-facing pool
  relay keeps its own (`design.md`, P10).
- The key is `secret/services/agentgateway:anthropic_api_key`, an `existing` secret seeded with
  `Seed OpenBao Key`, declared and required only while an Anthropic model is declared, rendered into
  the gateway's 0600 `.env` as `ANTHROPIC_API_KEY`, and referenced from the configuration as
  `$ANTHROPIC_API_KEY`.
- New inventory `agw_anthropic_identities` names the identities that may call the Anthropic models,
  and `agw_anthropic_admins` (default false) adds every admin-derived identity. Every other identity
  is denied them through its `allowedModels`.
- One pool identity, `anthropic-pool`, serves both models and carries one shared hourly token budget
  through `agw_client_policies.anthropic-pool.tokens_per_hour` (`design.md`, D3).
- The deploy refuses an Anthropic entry that a wildcard, glob character or duplicate name would make
  unsafe, an unsupported `provider` value, and an empty union of allowed identities, before any render
  or restart.
- The rollout checks one real request per model through the gateway after the key is seeded.

## Impact

- Files: `platform/services/agentgateway/deployment/templates/config.yaml.j2`,
  `platform/services/agentgateway/deployment/templates/env.j2`,
  `platform/playbooks/deploy-agentgateway.yml`,
  `platform/playbooks/vars/secret-declarations/agentgateway.yml`, the gateway's `architecture.md`,
  one row of the OpenBao layout in `AGENTS.md`, and new render tests that mirror
  `platform/tests/test_agw_openrouter.py` and `platform/tests/test_agw_model_pool.py`. The wire
  proof already committed is `platform/tests/test_agw_anthropic_wire.py`.
- No new dependency, no new container, no new listener, no change to the public edge.
- Out of the repository: seeding the key in production, declaring the models, identities and pool
  policy in site-config's gateway inventory, backing up credentials, and the production deploy.
  These are listed as tasks in `tasks.md` and are not done by this change.
