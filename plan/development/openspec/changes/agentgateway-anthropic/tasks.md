# Tasks: Claude Haiku and Opus on the agentgateway

Every task is safe to rerun. Nothing here is pushed, opened as a pull request or run against
production until the operator says so for that action. Deploys go through the Semaphore
templates, never one-off writes.

## 1. Spike
- [x] 1.1 Wire proof on the pinned image against a local recorder: pointing, version header, key
      handling, translation, usage (streamed and not), the opt-out, the two routes and the shared
      pool. Test file `platform/tests/test_agw_anthropic_wire.py` (`design.md`, "Spike result")

## 2. Build (U3)
- [x] 2.1 `platform/services/agentgateway/deployment/templates/config.yaml.j2`: an Anthropic branch
      that renders the provider entry of each of the two models with `params.model` set to the Anthropic
      id, `provider: anthropic`, `params.apiKey: $ANTHROPIC_API_KEY`, `params.baseUrl: https://api.anthropic.com/v1`,
      and no `transformation` or `formats`. For a pooled model the provider entry is the hidden `pool/<name>`
      entry, and the client-facing entry stays the template's pool relay, `formats` and `transformation`
      included (`design.md`, P10). Entries without `provider` render byte-identically to before.
- [x] 2.2 `config.yaml.j2`: `allowedModels` removes the Anthropic names for every identity not in
      `agw_anthropic_identities` or the admin union, the shared-key identity (`legacy-shared`) and
      internal identities included, starting from each identity's existing allow-list (D2).
- [x] 2.3 `config.yaml.j2`: the `anthropic-pool` identity renders through the existing pool path, with
      both Anthropic models behind it and `agw_client_policies.anthropic-pool.tokens_per_hour` honoured
      (D3).
- [x] 2.4 `platform/playbooks/vars/secret-declarations/agentgateway.yml`: extend `_agw_openrouter_problems`
      (`:298-337`, the refusal at `:309-310` currently accepts only `openrouter`) so that `anthropic` is
      accepted, and add an Anthropic guard list that refuses a duplicate name, an `upstream_model` on an
      Anthropic entry, and an empty caller union. A glob character in the name of any entry that is not an
      OpenRouter entry is already refused (`:307-308`), so Anthropic entries need no glob rule of their own.
      First read `design.md`, "Open for the build": a provider table may replace this copy. Also refuse a
      glob character in any identity's `allowed_models` (`design.md`, "Open for the build"). `_agw_pool_problems` (`agentgateway.yml:179-214`) already refuses a pool
      identity that is missing from `agw_clients` or listed in `agw_openrouter_identities`; extend it to
      refuse one listed in `agw_anthropic_identities` too.
- [x] 2.5 `platform/playbooks/vars/secret-declarations/agentgateway.yml` (the same file as 2.4): declare
      `anthropic_api_key` as an `existing` secret at `secret/services/agentgateway`, required and declared
      only while an Anthropic model is declared (D4).
- [x] 2.6 `platform/services/agentgateway/deployment/templates/env.j2` (`:35-40` holds the
      `OPENROUTER_API_KEY=` pattern): render `ANTHROPIC_API_KEY=` only while an Anthropic model is
      declared.
- [x] 2.7 Deploy verify (`platform/playbooks/deploy-agentgateway.yml`): the verify's default completion
      picks a model that is not an Anthropic model, the same rule the OpenRouter change applies (its
      "Probes never spend" section in `design.md`), and lists the Anthropic models for the verifying
      identity only when that identity may use them.
- [x] 2.8 Render tests in a new file that mirrors `platform/tests/test_agw_openrouter.py`, covering the
      allow-list, the pool, the secret declaration, the env file and the refusals. The file name is chosen
      in this task; no new dependency is added.
- [x] 2.9 Docs: the gateway's `architecture.md` section for the Anthropic models, and one row of the
      OpenBao layout in `AGENTS.md` for `anthropic_api_key`.
- [x] 2.10 Confirm by a render test that no Anthropic provider entry lists `formats` or a `transformation`,
      and that a pooled model's client-facing relay keeps both (D6, D7).
- [x] 2.11 Run the pinned image's validator on the real render with an Anthropic model declared, as
      `test_the_render_passes_the_pinned_images_validator` does for OpenRouter
      (`platform/tests/test_agw_openrouter.py:771`), skipped where podman or the image is missing.
- [x] 2.12 Live test on the pinned image: a streamed Anthropic call whose caller disconnects after the
      first content chunk, then show how much the per-key budget was charged. If it is charged less than
      the whole reply's usage, render the streamed-usage transformation on Anthropic entries after all,
      and revise D6, the spec's requirement that the provider entry carries no `transformation`, and the
      render test of 2.10. Run this task before 2.10. Outcome (`platform/tests/test_agw_anthropic_wire.py`, `test_a_pooled_stream_dropped_mid_reply_charges_the_budgets_as_observed`): a pooled stream dropped after its first text delta charged the caller's budget at most 19 tokens and the pool's budget 20 to 35 tokens of a 36-token reply, and the transformation on the hidden entry changed no status, so batch index decision 48 (2026-12-05) renders none (D6) and leaves a known limit, tracked as AC-1422 (`design.md`, "Known limit").
- [ ] 2.13 Live test on the pinned image: an identity whose `allowedModels` leaves out the Anthropic
      models is refused them, and nothing is sent upstream (the wire test proves allowed calls only). Moved to AC-1416.
- [ ] 2.14 Live test on the pinned image, through the pool: what one call is charged on the caller's budget
      and on the pool's, non-streamed and streamed, with a stream reply whose cache counts are not zero
      (`design.md`, "Not proven here"). Moved to AC-1417.
- [x] 2.15 Replace the hand-written Anthropic entries in `platform/tests/test_agw_anthropic_wire.py`
      (`_anthropic_model` and the swap in `_pool`) with the template's render once 2.1 lands.

## 3. Inventory (U4, site-config; not done by this change)
- [ ] 3.1 Declare `claude-haiku-5-5` and `claude-opus-5-5` in site-config's gateway inventory, each
      with `provider: anthropic` and `pool_identity: anthropic-pool`, and add `anthropic-pool` to
      `agw_clients` after a caller identity (the pool rules in
      `platform/playbooks/vars/secret-declarations/agentgateway.yml:179-214` require both).
- [ ] 3.2 Set `agw_anthropic_identities` to the operator's own gateway identity and `agw_anthropic_admins`
      to `true`: the operator decided on 2026-12-03 that the callers are the same as OpenRouter's, the
      operator's identity plus every admin-derived identity, with service clients refused.
- [ ] 3.3 Set `agw_client_policies.anthropic-pool.tokens_per_hour: 100000000` (`design.md`, D3).

## 4. Rollout (not done by this change)
- [ ] 4.1 Seed `secret/services/agentgateway:anthropic_api_key` with the `Seed OpenBao Key` template.
- [ ] 4.2 Back up credentials with the `Back Up Credentials to site-config` template.
- [ ] 4.3 Deploy through the Semaphore `(Dev)` template first, then production, never by a one-off write.
- [ ] 4.4 Send one real chat request per model through the gateway with an allowed identity's key, and
      check that the `anthropic-pool` budget is charged the reply's input, output, cache read and cache
      write counts together. This is the check of the TLS path to the rendered `https://api.anthropic.com/v1` (D5).
- [ ] 4.5 Check the items under "Not proven here" in `design.md`: that Anthropic accepts both model ids,
      and the billing of cache tokens.
