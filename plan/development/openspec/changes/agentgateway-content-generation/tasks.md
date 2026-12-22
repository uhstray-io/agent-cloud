# Tasks: agentgateway content generation

Every task is safe to rerun. Nothing here runs against production until the operator asks for that action. Deploys go through the Semaphore templates, never one-off writes. Plan 27 holds the decisions and their sources.

## 1. Plan and decisions
- [x] 1.1 Write plan 27 and this OpenSpec change (AC-782)
- [x] 1.2 Decide how Activepieces reaches the gateway: internal listener with a step-ca client leaf (AC-783)
      Phase gate: `openspec validate agentgateway-content-generation --strict` passes, and the sync parser lists the ten open tasks of this change. This phase is planning, so no runtime spec scenario applies.

## 2. Text path (blocked: deploy-activepieces delivers the Activepieces host)
- [ ] 2.1 Spike: can an Activepieces piece present a client certificate; if not, add an mTLS egress sidecar (AC-826)
      Acceptance: a recorded yes or no for the piece tested; on no, add the sidecar to the Activepieces compose project, on an internal network only. Also a recorded yes or no on whether the piece or sidecar that holds the leaf opens the leaf files on each call (plan 27, D8).
- [ ] 2.2 Issue the Activepieces host a client leaf, add its leaf name to agw_client_cert_allowlist, give it a Renew Internal Certs proof path (AC-825)
      Acceptance: `Issue Internal Leaf (Dev)` with `leaf_action=inspect` passes for the leaf on the Activepieces host. The first `Renew Internal Certs (Dev)` run that renews the leaf reports a proof for it, not `left alone` (production-internal-ca requirement "Leaves are renewed on a schedule and the new certificate is in use"). The allowlist takes leaf names, not SANs (inference-gateway-agentgateway task 6.1). Blocked by spike 2.1 (AC-826) and AC-928 (plan 27, D8); AC-928 closes without work if AC-826 shows the holder opens the leaf files on each call. Follows the rollout order in plan 27, Phase 1.
- [ ] 2.3 Enroll the activepieces identity with its budget and model allow-list (AC-785)
      Acceptance: the rendered configuration gives it the tokens_per_hour value from site-config and a text-only allowed_models (scenario "Content identity budget and allow-list"). `agw_verify_client` names another identity, so the deploy's keyed verify does not run as it (scenario "Content identity is not the verify identity").
- [ ] 2.4 Validation gate (text): chat and json_schema completions through the gateway from the Activepieces host; keyless call refused (AC-791)
      Precondition: the gateway's listener TLS is on (inference-gateway-agentgateway requirement "The gateway admits only declared client certificates"), shown by the leaf's own `Renew Internal Certs (Dev)` proof for the Activepieces host: its keyless 401 with the leaf (`renew-internal-certs.yml:1076-1101`, which needs the TLS handshake) and its no-certificate refusal (`:1105-1114`). Proven by the spec scenarios "Content identity budget and allow-list" and "Keyless request from the Activepieces host". Records the measured token usage per draft against the budget assumptions in plan 27. Run again if task 3.1 moves the pin.

## 3. Image path (blocked: the dgx-spark image model fit test and serving handoff)
- [ ] 3.1 Verify the pinned gateway proxies the OpenAI images API; upgrade if not; check per-key request limits in the same release (AC-786)
      Acceptance: a recorded result for the release tested, from exercising the route. Records whether image responses carry usage. Any pin change moves every pin site plan 27 defines in Verified facts, together, then a deploy.
- [ ] 3.2 Add the image upstream and route by model name (AC-787)
      Acceptance: a template branch, a validator change, a new existing secret seeded with Seed OpenBao Key and never generated, and tests in the pattern of the agentgateway-openrouter change. The image model joins the activepieces allow-list only once task 3.3's limit is in force.
- [ ] 3.3 Choose and encode a per-identity request limit, images first (AC-788)
      Acceptance: the chosen option is recorded in plan 27, decision D6. A drill in the style of Probe agentgateway Isolation (Dev) shows that a request past the cap is refused for that identity while another identity is still served (scenario "Request past the image cap"), and the deploy refuses an image model declared with no limit (scenario "Image model without a request limit"). Only a gateway-enforced limit qualifies.
- [ ] 3.4 Conformance: an images case, gateway vs direct image upstream (AC-789)
      Acceptance: run-agw-conformance.yml gains a second direct URL for the image upstream (today `AGW_CONF_DIRECT_URL` is the vLLM URL only), and the images case passes against both sides.
- [ ] 3.5 Dashboards: image latency, errors, per-identity volume (AC-790)
      Acceptance: Verify o11y Dashboard Data (Dev) passes for the new panels.
- [ ] 3.6 Validation gate (image): render through the gateway in production; the cap holds (AC-792)
      Proven by the spec scenario "Request past the image cap". This gate verifies gateway serving and request limits only; image exposure also requires the separate AC-800 verdict in the social-content-automation change.
