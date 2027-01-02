# waf.tf — the http_request_firewall_custom entrypoint ruleset for the zone.
# Adopted from the live ruleset (imported at zero-diff). Rule order is
# significant. The honcho skip rule (last) exempts the honcho API/health paths
# from Super Bot Fight Mode + BIC + Security Level so non-browser clients work;
# the geo/AI block rules still apply to those paths.

resource "cloudflare_ruleset" "custom_firewall" {
  zone_id     = var.zone_id
  name        = "default"
  kind        = "zone"
  phase       = "http_request_firewall_custom"
  description = ""

  # The app host's rules (app-host.tf) come last; that list is empty while no app host is declared.
  rules = concat([
    {
      ref         = "18ca3c2e79b845c59acb2148f295c07e"
      action      = "block"
      enabled     = true
      description = "Regional Firewall Blocks"
      expression  = "(ip.geoip.country eq \"CN\") or (ip.geoip.country eq \"BY\") or (ip.geoip.country eq \"KP\") or (ip.geoip.country eq \"RU\") or (ip.geoip.country eq \"SA\") or (ip.geoip.country eq \"AF\") or (ip.geoip.country eq \"IR\") or (ip.geoip.country eq \"SY\") or (ip.geoip.country eq \"BR\") or (ip.geoip.country eq \"CO\") or (ip.geoip.country eq \"SV\")"
    },
    {
      ref         = "882488a5afd543eebc0037d22fcb1754"
      action      = "block"
      enabled     = true
      description = "Block AI Scrapers and Crawlers rule"
      expression  = "(cf.verified_bot_category eq \"AI Crawler\") or (cf.verified_bot_category eq \"AI Assistant\") or (cf.verified_bot_category eq \"AI Search\")"
    },
    {
      ref         = "[CF AI Audit]"
      action      = "block"
      enabled     = true
      description = "AI Audit - Block AI bots by User Agent"
      expression  = "(http.user_agent contains \"bingbot\") or (http.user_agent contains \"ChatGPT-User\") or (http.user_agent contains \"Googlebot\") or (http.user_agent contains \"meta-externalfetcher\") or (http.user_agent contains \"MistralAI-User\") or (http.user_agent contains \"OAI-SearchBot\") or (http.user_agent contains \"Perplexity-User\") or (http.user_agent contains \"PerplexityBot\") or (http.user_agent contains \"ProRataInc\")"
    },
    {
      ref         = "48c8a0a15cc64245a27285d298db0f32"
      action      = "skip"
      enabled     = true
      description = "honcho API + health - bypass challenge for non-browser clients"
      expression  = "(http.host eq \"memory.uhstray.io\" and (starts_with(http.request.uri.path, \"/v3\") or http.request.uri.path eq \"/health\"))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Semaphore API — bypass the managed challenge for non-browser clients.
    #
    # Why: the orchestrator's REST API is the platform's automation entrypoint,
    # but every non-browser client hitting it was answered with a Cloudflare
    # managed challenge (`cf-mitigated: challenge`) before the request ever
    # reached Semaphore, so a valid API token could not be evaluated. The
    # internal path is not an alternative by design — apply-firewall.yml permits
    # :3000 from the central Caddy host ONLY, so agents and CI have no route in
    # except this hostname.
    #
    # Narrower than the honcho rule above, deliberately. This API can launch
    # playbooks against the whole estate, so the skip additionally requires an
    # Authorization header to be present: a credential-less scanner or crawler
    # still gets challenged, and only a request that at least *claims* to carry a
    # token reaches Semaphore's own authentication. That is defence in depth, not
    # authentication — Semaphore remains the thing that validates the token.
    #
    # Scope: only this host, only the /api/ prefix, and only the SBFM/BIC/
    # security-level products. The regional and AI-crawler BLOCK rules above are
    # in an earlier position and still apply to these paths. Logging is on so
    # matches are auditable in Security Events.
    {
      ref         = "semaphore-api-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Semaphore API - bypass challenge for token-bearing non-browser clients"
      expression  = "(http.host eq \"semaphore.uhstray.io\" and starts_with(http.request.uri.path, \"/api/\") and len(http.request.headers[\"authorization\"]) > 0)"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Grafana API clients carry a service-account token, but Cloudflare's
    # managed challenge rejects them before Grafana can authenticate the request.
    # Keep browser and credential-less traffic challenged: only this host's
    # /api/ path with an Authorization header skips SBFM/BIC/security level.
    # Earlier regional and AI-crawler block rules continue to apply.
    {
      ref         = "o11y-api-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Grafana API - bypass challenge for token-bearing non-browser clients"
      expression  = "(http.host eq \"o11y.uhstray.io\" and starts_with(http.request.uri.path, \"/api/\") and len(http.request.headers[\"authorization\"]) > 0)"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Inference API (vLLM on the DGX Spark pair) — bypass the managed challenge
    # for non-browser clients.
    #
    # Why: every OpenAI-SDK call, curl and health probe against this hostname
    # was answered with `cf-mitigated: challenge` (HTTP 403) before the request
    # reached Caddy — verified on the first production deploy of the route.
    # This is a machine-only API; there is no browser flow to protect.
    #
    # Shaped like the honcho rule (path-only), NOT the Semaphore one: the
    # Authorization-header condition is omitted on purpose. Authentication is
    # enforced twice behind this edge — Caddy answers 401 to any /v1 request
    # without `Bearer <credential>`, and vLLM's own --api-key validates the
    # token — so a credential-less caller gets a cheap 401, not a challenge
    # page, and `/health` (which never carries a token) stays probeable. The
    # regional and AI-crawler BLOCK rules above still apply. Every other path on
    # this host is a 404 at Caddy and is left under the challenge.
    #
    # Rate limiting for /v1/* lives in the http_ratelimit phase: ratelimit.tf
    # (per-source ceiling, log twin + block; dgx-spark decision 2026-09).
    {
      ref         = "inference-api-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Inference API + health - bypass challenge for non-browser clients"
      expression  = "(http.host eq \"inference.uhstray.io\" and (starts_with(http.request.uri.path, \"/v1/\") or http.request.uri.path eq \"/health\"))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Authentik's OAuth2/OIDC machine endpoints — bypass the managed challenge for
    # server-to-server clients.
    #
    # Why: a relying party fetches the discovery document and JWKS from the server, and
    # exchanges codes at the token endpoint, with no browser in the loop. Cloudflare
    # answered those requests with `cf-mitigated: challenge` (HTTP 403, an HTML page),
    # so agentgateway v1.5.0, which loads the discovery document at startup, failed with
    # "failed to decode oidc discovery response" and did not start (production Deploy
    # agentgateway (Dev) task 1622, 2026-09-27). Validating Authentik-issued JWTs at the
    # gateway needs the JWKS fetch through the same edge.
    #
    # Scope: only Authentik's machine endpoints (docs.goauthentik.io "OAuth2 provider":
    # token, userinfo, revoke, introspect, device authorization, and the per-application
    # discovery document and JWKS). The browser endpoints (authorize, end-session, the
    # flow UI) stay under the challenge. Each covered endpoint is public by the OIDC
    # specification or enforces client authentication itself.
    {
      ref         = "authentik-oidc-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Authentik OIDC machine endpoints - bypass challenge for server-to-server clients"
      expression  = "(http.host eq \"auth.uhstray.io\" and (http.request.uri.path in {\"/application/o/token/\" \"/application/o/userinfo/\" \"/application/o/revoke/\" \"/application/o/introspect/\" \"/application/o/device/\"} or (starts_with(http.request.uri.path, \"/application/o/\") and (ends_with(http.request.uri.path, \"/.well-known/openid-configuration\") or ends_with(http.request.uri.path, \"/jwks/\")))))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # agentgateway MCP endpoint (agentgateway-mcp) — bypass the managed challenge for
    # non-browser MCP clients.
    #
    # Why: the same failure the inference rule above records. A harness (Claude Code, pi) is a
    # machine client with no browser flow, and the managed challenge answers it `cf-mitigated:
    # challenge` (HTTP 403) before Caddy sees the request. Authentication is enforced behind this
    # edge: Caddy answers 401 to any /mcp request without `Bearer <credential>` and the gateway's
    # own key check is the real control, so a keyless caller gets a cheap 401, not a challenge page.
    #
    # Scope: the MCP host and its exact /mcp path ONLY, one expression shared with the rate-limit
    # rule (local.mcp_endpoint, ratelimit.tf). The inference rule's expression is NOT widened, and
    # every other path on the MCP host is a 404 at Caddy and stays under the challenge. The
    # regional and AI-crawler BLOCK rules above still apply. Appended LAST so no existing rule
    # changes position (a list reorder is a plan diff).
    #
    # Rate limiting for /mcp lives in the http_ratelimit phase: ratelimit.tf.
    {
      ref         = "mcp-api-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "MCP API - bypass challenge for non-browser clients on /mcp"
      expression  = local.mcp_endpoint
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Plane's MCP server — bypass the challenge for the MCP and OAuth machine paths only
    # (Joseph, 2026-11-04; plane change task 5.3).
    #
    # Why: harnesses (Claude Code, pi, weft) are non-browser clients, and the zone answered every
    # plane-mcp path with `cf-mitigated: challenge` (HTTP 403), so none could reach the server.
    # The server is its own OAuth authorization server: its discovery documents (read from the
    # production container, 2026-11-04) name issuer `.../http` and `/authorize`, `/token` and
    # `/register` at this host's root. A harness reads the protected-resource document, then looks
    # for the authorization-server metadata at the RFC 8414 path-inserted URLs for issuer `/http`
    # (the MCP SDK in Claude Code and pi tries `/.well-known/oauth-authorization-server/http` and two
    # openid-configuration forms, never the root document); the server serves it only at the root,
    # so the lookup misses and the SDK falls back to `/authorize`, `/token` and `/register` at the
    # root (PR 866 review). Claude Code 2.1.319 resolves them relative to the issuer instead: its
    # sign-in POSTed to `/http/register` and was challenged (Joseph, 2026-11-07, "Dynamic Client
    # Registration rejected (HTTP 403)"), and the origin serves registration at both `/register` and
    # `/http/register` (201 from each, probed on the VM). So the skip covers both MCP endpoints,
    # `/token` and `/register` at the root and under `/http`, and the `.well-known` documents at the
    # root and under `/http` by prefix, so a path-inserted lookup gets the origin's own answer instead
    # of a challenge page. `/authorize` runs in the user's browser, which passes a
    # challenge, and stays challenged with every other path. Authentication stays at the origin: both MCP
    # endpoints refuse an anonymous call (401, the deploy's verify probe), `/token` needs a client
    # and a code, and Plane OAuth runs through Authentik.
    {
      ref         = "plane-mcp-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Plane MCP + its OAuth machine endpoints - bypass challenge for non-browser clients"
      expression  = "(http.host eq \"plane-mcp.uhstray.io\" and (http.request.uri.path in {\"/http/mcp\" \"/http/api-key/mcp\" \"/token\" \"/register\" \"/http/token\" \"/http/register\"} or starts_with(http.request.uri.path, \"/.well-known/oauth-protected-resource\") or starts_with(http.request.uri.path, \"/.well-known/oauth-authorization-server\") or starts_with(http.request.uri.path, \"/http/.well-known/\")))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # Plane's GitHub App webhook — bypass the challenge for the one delivery path (plane change
    # task 3.3). GitHub posts deliveries server-side, and the zone answered this path with
    # `cf-mitigated: challenge` (HTTP 403, probed 2026-11-10), so no delivery could reach Plane.
    # Authentication stays at the origin: spike 0.16 showed silo refuses an unsigned or wrongly
    # signed delivery (401) once GITHUB_WEBHOOK_SECRET is set, env.j2 refuses to render the GitHub
    # settings without it, and Deploy Plane's verify asserts the 401. Not gated on the App being
    # declared (tofu cannot read the Ansible inventory, and needs no gate): with no App configured
    # silo refuses every delivery with 403 (spike 0.16), so the path is closed either way; the one
    # unsafe state, an App without the secret, is the one env.j2 refuses. Exact path only; the
    # OAuth callbacks run in the user's browser, which passes a challenge.
    # It also skips the managed rules (AC-687). On 2026-11-11 the zone blocked four `issues`
    # deliveries with its WAF block page (403, `Server: cloudflare`, the same on every redelivery),
    # issue bodies about OIDC, DNS exfiltration and Cloudflare settings; which managed rule fired is
    # unverified (no firewall events read). Content inspection adds nothing here: only GitHub holds
    # the webhook secret, so only a body GitHub signed gets past silo's signature check, and an
    # unsigned or wrongly signed one is refused 401 at the origin. Rate limiting stays on.
    {
      ref         = "plane-github-webhook-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Plane GitHub App webhook - bypass challenge and managed rules for GitHub's deliveries"
      expression  = "(http.host eq \"plane.uhstray.io\" and http.request.uri.path eq \"/silo/api/github/github-webhook\")"
      action_parameters = {
        phases   = ["http_request_sbfm", "http_request_firewall_managed"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # weft's deploy health probes - bypass the challenge for the two paths a deploy reads through the
    # edge (agent-cloud add-weft-service, task 4.2). The zone answers non-browser clients with
    # `cf-mitigated: challenge` (HTTP 403), so Deploy weft Staging would fail its health check
    # however healthy weft was: the controller GETs the front door's `/mail`, and the workspace
    # VM's `orchestrator health` GETs the board's `/api/workspace`. Each is a public, read-only
    # route its service answers itself (the door's mail flag; the board's id). Exact paths and GET
    # only: the door's page, sign-in and every other path stay challenged, so a browser still
    # gets its clearance on the first page load. Appended last, so no existing rule moved.
    {
      ref         = "weft-health-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "weft health probes - bypass challenge for the front door's /mail and the board's /api/workspace"
      expression  = "(http.request.method eq \"GET\" and ((http.host in {\"weft.uhstray.io\" \"staging.weft.uhstray.io\"} and http.request.uri.path eq \"/mail\") or ((ends_with(http.host, \".weft.uhstray.io\")) and http.request.uri.path eq \"/api/workspace\")))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
    # The product gateway's /v1 API - bypass the challenge, as for the inference API above: its caller is a
    # product's server, not a browser. Caddy refuses a request without a Bearer header and the gateway
    # checks the key. Every other path of this name is a 404 at Caddy and stays challenged.
    {
      ref         = "product-inference-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "Product inference API - bypass challenge for non-browser clients"
      expression  = "(http.host eq \"${local.product_inference_host}\" and starts_with(http.request.uri.path, \"/v1/\"))"
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      logging = {
        enabled = true
      }
    },
  ], local.app_host_firewall_rules, local.product_client_firewall_rules)
}
