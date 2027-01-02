# One public app that runs outside the site, on its own server, under a name of this zone.
#
# The platform's own names all point at Caddy (dns.tf) and stay behind the zone's browser check.
# This app answers for itself: it has its own address, its own sign-in, and callers that are not
# browsers. So its name gets a proxied record, no browser check, no caching, no rewriting of its
# answers, and a connection to its server that is checked against a real certificate. Every rule
# here names this one host; nothing else in the zone changes.
#
# The values come from the inventory var cloudflare_app_host (site-config), passed in as
# TF_VAR_app_host. Undeclared, this file creates nothing and adds no rule to waf.tf. Nothing here
# holds a host name or an address.
#
# The server must present a certificate Cloudflare trusts for this name before the apply (Full
# (strict) below), for example a Cloudflare Origin CA certificate. See README.md, "App host".

variable "app_host" {
  type = object({
    hostname         = string
    address          = string
    unfiltered_paths = optional(list(string), [])
  })
  description = "The public app outside the site: its name, its server's IPv4 address and the paths whose writes skip the managed firewall rules (TF_VAR_app_host; from site-config)."
  default     = null

  # The name goes into rule expressions, so it must be one plain label under the zone.
  validation {
    condition = var.app_host == null ? true : (
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?\\.", var.app_host.hostname)) &&
      try(join(".", slice(split(".", var.app_host.hostname), 1, length(split(".", var.app_host.hostname)))) == var.zone_name, false)
    )
    error_message = "app_host.hostname must be one lower-case label directly under the zone."
  }

  validation {
    condition     = var.app_host == null ? true : !contains([for s in local.platform_subdomains : "${s}.${var.zone_name}"], var.app_host.hostname)
    error_message = "app_host.hostname is already a platform name in dns.tf."
  }

  validation {
    condition     = var.app_host == null ? true : can(cidrhost("${var.app_host.address}/32", 0)) && can(regex("^[0-9.]+$", var.app_host.address))
    error_message = "app_host.address must be an IPv4 address."
  }

  # Like the name, the paths go into an expression. "/" alone would take the whole host out of the
  # managed rules, so it is refused.
  validation {
    condition = var.app_host == null ? true : alltrue([
      for p in var.app_host.unfiltered_paths : can(regex("^(/[A-Za-z0-9._-]+)+/?$", p))
    ])
    error_message = "Each app_host.unfiltered_paths entry must be a plain path such as /hook (exact) or /api/ (prefix)."
  }
}

locals {
  app_host_count      = var.app_host == null ? 0 : 1
  app_host_expression = var.app_host == null ? "" : "(http.host eq \"${var.app_host.hostname}\")"

  # A path that ends in "/" covers everything below it; any other path is exact.
  app_host_unfiltered = var.app_host == null ? [] : [
    for p in var.app_host.unfiltered_paths :
    endswith(p, "/") ? "starts_with(http.request.uri.path, \"${p}\")" : "http.request.uri.path eq \"${p}\""
  ]

  # Appended to the custom firewall rules in waf.tf, after every other rule, so no existing rule
  # moves. The country and AI-crawler blocks come first there and still apply to this host.
  app_host_firewall_rules = concat(
    var.app_host == null ? [] : [{
      ref         = "app-host-bypass-challenge"
      action      = "skip"
      enabled     = true
      description = "App host - no browser check; the app does its own sign-in"
      expression  = local.app_host_expression
      action_parameters = {
        phases   = ["http_request_sbfm"]
        products = ["bic", "securityLevel"]
      }
      # Every request of the app matches this rule, so its matches would bury all others.
      logging = {
        enabled = false
      }
    }],
    # The managed rules refuse bodies that quote code, HTML or shell commands (managed-waf.tf has
    # two cases of it), and this app's users save exactly that. Only writes on the declared paths
    # skip them; every other request stays filtered. The app checks sign-in, size and content.
    length(local.app_host_unfiltered) == 0 ? [] : [{
      ref         = "app-host-skip-managed-rules"
      action      = "skip"
      enabled     = true
      description = "App host - writes on the declared paths skip the managed rules"
      expression  = "(http.host eq \"${var.app_host.hostname}\" and http.request.method in {\"POST\" \"PATCH\" \"DELETE\"} and (${join(" or ", local.app_host_unfiltered)}))"
      action_parameters = {
        phases = ["http_request_firewall_managed"]
      }
      logging = {
        enabled = true
      }
    }],
  )
}

# The two phases below hold no other rule of this root. The playbook reads both on every run, before
# it writes anything, and stops when the app host's rule is not alone in its list.
resource "cloudflare_ruleset" "app_host_config" {
  count = local.app_host_count

  zone_id     = var.zone_id
  name        = "default"
  kind        = "zone"
  phase       = "http_config_settings"
  description = "Settings for the app host only"

  rules = [
    {
      ref         = "app-host-settings"
      action      = "set_config"
      enabled     = true
      description = "App host - Full (strict) encryption, answers passed on as they are"
      expression  = local.app_host_expression
      action_parameters = {
        ssl                      = "strict"
        automatic_https_rewrites = false
        content_converter        = false
        email_obfuscation        = false
        fonts                    = false
        rocket_loader            = false
        polish                   = "off"
        disable_rum              = true
        disable_zaraz            = true
      }
    },
  ]
}

resource "cloudflare_ruleset" "app_host_cache" {
  count = local.app_host_count

  zone_id     = var.zone_id
  name        = "default"
  kind        = "zone"
  phase       = "http_request_cache_settings"
  description = "Cache settings for the app host only"

  rules = [
    {
      ref         = "app-host-no-cache"
      action      = "set_cache_settings"
      enabled     = true
      description = "App host - cache nothing"
      expression  = local.app_host_expression
      action_parameters = {
        cache = false
      }
    },
  ]
}

# Last, so the name reaches the app's server only once every rule above is in place.
resource "cloudflare_dns_record" "app_host" {
  count = local.app_host_count

  zone_id = var.zone_id
  name    = var.app_host.hostname
  type    = "A"
  content = var.app_host.address
  proxied = true
  ttl     = 1                                    # 1 = automatic (required by Cloudflare when proxied)
  comment = "app host (agent-cloud app-host.tf)" # the playbook knows the record by this text

  depends_on = [
    cloudflare_ruleset.app_host_cache,
    cloudflare_ruleset.app_host_config,
    cloudflare_ruleset.custom_firewall,
  ]
}
