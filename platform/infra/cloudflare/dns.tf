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
    # The wildcards are two labels deep, which the zone's Universal certificate does not cover;
    # weft_edge below is their edge certificate.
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

# weft's edge certificate. Universal SSL covers the apex and one level (*.<zone>); a workspace
# answers at <name>.weft.<zone> and <name>.staging.weft.<zone>, two levels down, so without this
# pack Cloudflare would have no certificate to present for them. An advanced pack must name the zone
# apex. Cloudflare validates it through its own TXT records on this zone, and renews it itself.
resource "cloudflare_certificate_pack" "weft_edge" {
  zone_id               = var.zone_id
  type                  = "advanced"
  certificate_authority = "lets_encrypt"
  validation_method     = "txt"
  validity_days         = 90
  hosts = [
    var.zone_name,
    "weft.${var.zone_name}",
    "*.weft.${var.zone_name}",
    "staging.weft.${var.zone_name}",
    "*.staging.weft.${var.zone_name}",
  ]
}
