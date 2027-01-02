# dns.tf — platform service DNS records (the *.uhstray.io subdomains that resolve
# to the central Caddy origin). Uniform A + proxied records, so modeled with a
# for_each keyed by subdomain; content is the parameterized origin IP.
#
# Ownership boundary (see plan/development/13-cloudflare-iac.md + README): only
# platform Caddy-origin records live here. The zone's mail records (MX, TXT,
# CNAME) are declared in mail.tf from inventory. Other vendor records and the
# Caddy-managed _acme-challenge TXT records are intentionally NOT managed.

locals {
  # subdomain (label) => the platform service behind it, all proxied A-records
  # pointing at the Caddy origin. Add a service here to bring its record under
  # management (then import it).
  platform_subdomains = [
    "auth", # Authentik IdP
    "console",
    "devlog",
    "inference", # vLLM on the DGX Spark pair (adopted 2026-09-15; waf.tf + ratelimit.tf govern it)
    # agentgateway operator UI — NEW record (created by apply, not imported), proxied like
    # every browser UI; the inference API's WAF skip does not extend to it, so the managed
    # challenge applies. The gateway itself runs the admin-only OIDC login; Caddy is a plain
    # proxy. Two-level name: covered at the edge by the zone's Total TLS (ACM), which issues
    # a per-hostname certificate for every proxied record (read from the API 2026-09-22).
    "admin.inference",
    # The second agentgateway, for products whose users are outside the team (NEW record, created by
    # apply; waf.tf, ratelimit.tf and managed-waf.tf cover its /v1 API like inference's).
    "product.inference",
    "mcp",    # agentgateway MCP endpoint (NEW record, created by apply; waf.tf + ratelimit.tf)
    "memory", # honcho
    "mixpost",
    "netbox",
    "o11y",      # Grafana
    "plane",     # Plane work tracker (NEW record; native Authentik OIDC in-app)
    "plane-mcp", # Plane MCP server (NEW record; authenticates every call itself)
    "postiz",
    "pve", # Proxmox
    "semaphore",
    # weft (agent-cloud add-weft-service): the front door at the apex weft.<zone> (weft D576) and
    # each workspace at <name>.weft.<zone>, and the same pair under staging.weft. Every weft name is
    # proxied like every platform name, which is why live calls are off on the rack (weft D578).
    # The wildcards are two labels deep; Total TLS covers them, as for admin.inference above.
    "weft",
    "*.weft",
    "staging.weft",
    "*.staging.weft",
  ]
}

resource "cloudflare_dns_record" "platform" {
  for_each = toset(local.platform_subdomains)

  zone_id = var.zone_id
  name    = "${each.key}.${var.zone_name}"
  type    = "A"
  content = var.caddy_origin_ip
  proxied = true
  ttl     = 1 # 1 = automatic (required by Cloudflare when proxied)
}
