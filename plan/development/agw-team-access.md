# One provider for first-party gateway models

**Date:** 2026-12-15

**Status:** IMPLEMENTED

**Context:** AC-1690 covers the opt-in Agentgateway configuration and isolated tests. Activation in a site inventory and deployment require separate approval.

## Problem

The operator UI groups models by provider. Agentgateway v1.5.0 gives a named provider one upstream.
Text and image requests need different servers and credentials. Elephant belongs in the catalog but
accepts requests only through the decision API. See [L-073 and L-074](../../docs/LESSONS.md#l-073--2026-12-11--agentgateway).

## Design principles

Keep the existing model grants, pool relays, usage transformations, hourly token budgets and request
limit. Leave external providers and service identities unchanged. The provider name grants no access.
Use the existing gateway process and the OpenBao credential lifecycle.

## Architecture

```mermaid
flowchart LR
    Client --> Public["Gateway API"]
    Public --> Catalog["Filtered model catalog"]
    Public --> Models["Model grants and budgets"]
    Models --> Shared["One named custom provider"]
    Shared --> Hop["Private HTTP listener on port 4003"]
    Hop -->|Chat and Responses| Text["Text server"]
    Hop -->|Image generation| Image["Image server"]
    Public -->|Decision grant| Decision["Decision server"]
```

Set `agw_unified_provider_enabled: true` in the private inventory to opt in. Omit
`agw_image_provider_name` and supply a nonempty `agw_own_provider_name`. Declare at least one
unpooled first-party text model, an image model and the decision route with its identities.
Use private HTTP addresses with explicit ports. The text base ends in `/v1`, the image base is an
origin and the decision backend is a bare `host:port`. The local bootstrap's HTTPS inventory leaves
the switch unset.

The public model policy checks the operation before forwarding. The private listener accepts
only loopback requests authenticated with the managed hop key. It accepts POST requests on
`/v1/chat/completions`, `/v1/responses` and `/v1/images/generations`. Each route replaces the
hop credential with the appropriate upstream credential. Elephant accepts only catalog reads
through the model policy. The native decision route keeps its own authentication.

## Implementation phases

1. Validate inventory before deployment or client-key changes. Invalid configuration must stop
   both paths before secret writes.
2. Render the provider and private routes in the existing templates. The cached gateway must
   serve the original render with synthetic upstreams and refuse unauthorized requests.

## Validation criteria

| Check | Pass condition |
|---|---|
| Opt-in and rollback | Unset and false preserve the old render. Invalid opt-ins fail before writes. |
| Catalog | An authorized client sees all three models. A restricted client sees only its grants. |
| Routing | Each operation reaches only its intended backend with that backend's credential. Denials make no upstream call. |
| Accounting | Streaming, cancellation, pools and request limits retain their enforcement. |

Run [the unified provider tests](../../platform/tests/test_agw_unified_provider.py) with the pinned
image cached locally. To roll back, restore the previous provider inventory, disable the switch
and redeploy through Semaphore so the configuration and environment change together.

## Security considerations

The private listener has no published port and does not serve the language model API.
Reserve port 4003 separately from `agw_loopback_port`. The deployment generates
`agw_unified_hop_key` once through the shared secret declaration. The gateway configuration
uses its SHA-256 hash and an environment reference. The value enters the gateway through
`AGW_UNIFIED_HOP_KEY` in the managed mode-0600 environment file.

## Cross-references

[Engineering standards](../../CLAUDE.md) · [Principles](../../PRINCIPLES.md) ·
[Credential lifecycle](../architecture/04-credentials-access.md) ·
[Testing standards](../architecture/03-testing-ci-quality.md) ·
[Gateway architecture](../../platform/services/agentgateway/context/architecture.md)

## Revision History

2026-12-15 · Recorded the approved design and local validation criteria for AC-1690.
