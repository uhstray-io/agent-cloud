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
# Cloudflare must trust the server's certificate for this name (Full (strict) below). With the app's
# own certificate request declared, this file issues one. See README.md, "App host".

variable "app_host" {
  type = object({
    hostname            = string
    address             = string
    unfiltered_paths    = optional(list(string), [])
    certificate_request = optional(string)
    assistant_paths     = optional(list(string), [])
  })
  description = "The public app outside the site: its name, its server's IPv4 address, the paths whose writes skip the managed firewall rules, the app's certificate request and the paths AI programs may call (TF_VAR_app_host; from site-config)."
  default     = null

  # The name goes into rule expressions, so it must be one plain label under the zone.
  validation {
    condition     = var.app_host == null ? true : can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?\\.${replace(var.zone_name, ".", "\\.")}$", var.app_host.hostname))
    error_message = "app_host.hostname must be one lower-case label directly under the zone."
  }

  validation {
    condition     = var.app_host == null ? true : !contains([for s in local.platform_subdomains : "${s}.${var.zone_name}"], var.app_host.hostname)
    error_message = "app_host.hostname is already a platform name in dns.tf."
  }

  validation {
    condition     = var.app_host == null ? true : can(cidrnetmask("${var.app_host.address}/32")) # refuses IPv6
    error_message = "app_host.address must be an IPv4 address."
  }

  # Like the name, the paths go into an expression. "/" alone would take the whole host out of the
  # managed rules, so it is refused.
  validation {
    condition = var.app_host == null ? true : alltrue([
      for p in concat(var.app_host.unfiltered_paths, var.app_host.assistant_paths) : can(regex("^(/[A-Za-z0-9._-]+)+/?$", p))
    ])
    error_message = "Each app_host.unfiltered_paths and app_host.assistant_paths entry must be a plain path such as /hook (exact) or /api/ (prefix)."
  }

  # One request and nothing around it: a private key pasted beside it would end up in the state.
  validation {
    condition = try(var.app_host.certificate_request, null) == null ? true : can(regex(
      "^-----BEGIN CERTIFICATE REQUEST-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE REQUEST-----$",
      trimspace(var.app_host.certificate_request)
    ))
    error_message = "app_host.certificate_request must be one PEM certificate request and nothing else."
  }
}

locals {
  app_host_count      = var.app_host == null ? 0 : 1
  app_host_expression = var.app_host == null ? "" : "(http.host eq \"${var.app_host.hostname}\")"

  # A path that ends in "/" covers everything below it; any other path is exact.
  app_host_path_expressions = var.app_host == null ? {} : {
    for p in toset(concat(var.app_host.unfiltered_paths, var.app_host.assistant_paths)) :
    p => endswith(p, "/") ? "starts_with(http.request.uri.path, \"${p}\")" : "http.request.uri.path eq \"${p}\""
  }
  app_host_unfiltered = var.app_host == null ? [] : [for p in var.app_host.unfiltered_paths : local.app_host_path_expressions[p]]
  app_host_assistant  = var.app_host == null ? [] : [for p in var.app_host.assistant_paths : local.app_host_path_expressions[p]]

  # Put around the conditions of the two rules in waf.tf that block AI programs, so neither applies on
  # these paths, whoever calls. By path and not by sender: the callers are many and change.
  app_host_assistant_open  = length(local.app_host_assistant) == 0 ? "" : "("
  app_host_assistant_close = length(local.app_host_assistant) == 0 ? "" : ") and not (http.host eq \"${var.app_host.hostname}\" and (${join(" or ", local.app_host_assistant)}))"

  # Appended to the custom firewall rules in waf.tf, after every other rule, so no existing rule
  # moves. The country and AI-crawler blocks come first there and still apply to this host; the
  # AI-crawler blocks make an exception for declared paths (above).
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

# The two phases below hold no other rule of this root. With an app
# host declared, the playbook reads both before it writes anything and stops when the app host's rule
# is not alone in its list. A removal is checked on the saved plan.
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

# The certificate the app's server presents to Cloudflare, signed from the app's own request, so the
# private key never leaves that server. Only Cloudflare trusts it. It is not secret; the playbook shows
# it. Cloudflare sends no expiry notice, hence the longest validity. Another request or name replaces it
# and revokes the old one; so does removing the declaration.
resource "cloudflare_origin_ca_certificate" "app_host" {
  count = try(var.app_host.certificate_request, null) == null ? 0 : 1

  csr                = trimspace(var.app_host.certificate_request)
  hostnames          = [var.app_host.hostname]
  request_type       = "origin-ecc"
  requested_validity = 5475 # days

  lifecycle {
    create_before_destroy = true
  }
}

# The playbook shows this value, and nothing else of a plan.
output "app_host_certificate" {
  value = one(cloudflare_origin_ca_certificate.app_host[*].certificate)
}

# Last, so the name reaches the app's server only once everything above is in place.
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
    cloudflare_origin_ca_certificate.app_host,
    cloudflare_ruleset.app_host_cache,
    cloudflare_ruleset.app_host_config,
    cloudflare_ruleset.custom_firewall,
  ]
}
