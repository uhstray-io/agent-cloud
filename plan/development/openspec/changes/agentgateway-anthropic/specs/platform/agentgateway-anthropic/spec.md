# platform/agentgateway-anthropic

Claude Haiku and Opus served by the agentgateway through the built-in Anthropic provider, behind the
same per-identity keys and a shared spend pool, opt-in per model and per identity.

## ADDED Requirements

### Requirement: An Anthropic model is declared by name and reachable only by allowed identities
The gateway SHALL serve an `agw_models` entry with `provider: anthropic` through its built-in Anthropic
provider, using the entry's `name` as the client-facing model name and as `params.model`. When the model
is pooled, the Anthropic provider is the hidden `pool/<name>` entry and the client-facing entry is the
pool's relay. The rendered
configuration MUST NOT contain a wildcard model, and MUST remove every Anthropic model name from the
`allowedModels` of each identity, the shared-key identity included, that is not allowed. The allowed
identities are those in `agw_anthropic_identities` and, when `agw_anthropic_admins` is true, every
admin-derived identity. A service client is allowed only by being listed, and an internal identity is
never allowed.

#### Scenario: An identity not named is denied the Anthropic model
- WHEN `agw_anthropic_identities` is `[skynet]` and a client authenticated as `ws` requests
  `claude-haiku-5-5`
- THEN the gateway refuses the request and nothing is sent to Anthropic

#### Scenario: Admin identities are allowed when the admin flag is true
- WHEN `agw_anthropic_admins` is true and platform admins are derived into gateway identities
- THEN each admin-derived identity may use the Anthropic models, and a service client not listed in
  `agw_anthropic_identities` may not

#### Scenario: A named identity keeps its own allow-list
- WHEN an identity in `agw_anthropic_identities` has an `allowed_models` list that names an Anthropic
  model
- THEN its rendered `allowedModels` keeps that list, with the Anthropic names it may use

### Requirement: The gateway's key is sent upstream and the caller's key never is
The gateway SHALL take its Anthropic key from `secret/services/agentgateway:anthropic_api_key`, SHALL
reference it from the configuration as `$ANTHROPIC_API_KEY`, and SHALL send that value in the
`x-api-key` header only. The caller's key MUST NOT be sent in any header or in the body to Anthropic,
and the key value MUST NOT appear in the rendered configuration.

#### Scenario: The caller's key goes nowhere upstream
- WHEN a caller sends a chat request to an Anthropic model with its own key
- THEN the upstream request carries the gateway's key in `x-api-key`, and the caller's key appears
  in no header and not in the body

#### Scenario: The key is absent from the config
- WHEN an Anthropic model is rendered
- THEN `config.yaml` contains `$ANTHROPIC_API_KEY` and not the key's value

### Requirement: Spend is charged to the shared pool and per-identity budgets, including streamed usage
The gateway SHALL charge the per-identity budget and the `anthropic-pool` budget from the usage Anthropic
reports, for both non-streamed and streamed replies. A caller that opts out of streamed usage MUST still
be charged. The Anthropic provider entry MUST NOT carry a streamed-usage `transformation` or `formats`;
a pool's client-facing relay keeps its own. A stream the caller drops before it ends is charged at most the usage Anthropic reported when the stream started, not the whole reply (`design.md`, "Known limit").

#### Scenario: A caller who opts out of usage is still charged
- WHEN a caller streams a request to an Anthropic model with `stream_options.include_usage` set to false
- THEN the caller still receives usage on a chunk, and a second call that exceeds the budget is refused
  with HTTP 429

#### Scenario: Cache tokens count against the budget
- WHEN a non-streamed reply reports input, output, cache read and cache write token counts
- THEN the budget is charged all four together, more than the total the caller's usage shows

#### Scenario: The shared pool blocks the second call
- WHEN the `anthropic-pool` identity has a budget that the first call exhausts
- THEN the second call is refused with HTTP 429 before any upstream call

### Requirement: The deploy refuses an unsafe Anthropic declaration
The deploy SHALL, before any render, restart or secret write, refuse an Anthropic entry whose name is a
wildcard or contains a glob character (`* ? [ ]`), an Anthropic entry that is duplicated or that sets
`upstream_model`, a `provider` value other than `openrouter` or `anthropic`, and a declaration whose union
of allowed identities is empty while an Anthropic model is declared.

#### Scenario: A wildcard Anthropic model is refused
- WHEN an `agw_models` entry with `provider: anthropic` is named `*`
- THEN the deploy fails naming the entry and rendering nothing

#### Scenario: Nobody allowed is refused
- WHEN an Anthropic model is declared and neither `agw_anthropic_identities` nor an enabled
  `agw_anthropic_admins` yields an identity
- THEN the deploy fails before any render
