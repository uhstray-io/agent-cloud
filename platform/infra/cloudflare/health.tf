# One health check on a public address, run by Cloudflare, and the mail it sends (AC-1829).
#
# Every other alarm of the platform runs inside the site, so none of them can report that the whole
# site lost its power or its internet link. Cloudflare asks this address from outside, and mails
# when the address stops answering and again when it answers.
#
# The check asks a path that Caddy answers by itself with 401 when no key is sent. That answer
# proves the way from the internet through Cloudflare to Caddy, and it needs no service behind
# Caddy, so a restart of one service sends no mail.
#
# The values come from the inventory var cloudflare_health_check (site-config), passed in as
# TF_VAR_public_health_check. Undeclared, this file creates nothing. Nothing here holds a host name,
# a mail address or an account id.

variable "public_health_check" {
  type = object({
    hostname       = string
    path           = string
    expected_codes = list(string)
    notify_email   = string
  })
  description = "The public address Cloudflare watches and who gets the mail (TF_VAR_public_health_check; from site-config)."
  default     = null

  validation {
    condition = var.public_health_check == null ? true : can(regex(
      "^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z0-9]([a-z0-9-]*[a-z0-9])?$", var.public_health_check.hostname
    ))
    error_message = "public_health_check.hostname must be a plain lower-case DNS name, without scheme, port or path."
  }

  validation {
    condition     = var.public_health_check == null ? true : can(regex("^/", var.public_health_check.path))
    error_message = "public_health_check.path must start with /."
  }

  validation {
    condition = var.public_health_check == null ? true : try(
      length(var.public_health_check.expected_codes) > 0 &&
      alltrue([for c in var.public_health_check.expected_codes : can(regex("^[1-5][0-9x]{2}$", c))]), false
    )
    error_message = "public_health_check.expected_codes needs at least one code, each like 401 or 4xx."
  }

  validation {
    condition = var.public_health_check == null ? true : can(regex(
      "^[^@[:space:]]+@[^@[:space:]]+$", var.public_health_check.notify_email
    ))
    error_message = "public_health_check.notify_email must hold exactly one @ and no space."
  }
}

variable "account_id" {
  type        = string
  description = "Cloudflare account id, needed only with public_health_check (TF_VAR_account_id; read from the zone)."
  default     = ""

  validation {
    condition     = can(regex("^([0-9a-f]{32})?$", var.account_id))
    error_message = "account_id must be empty or a 32-char hex Cloudflare account id."
  }
}

resource "cloudflare_healthcheck" "public" {
  count = var.public_health_check == null ? 0 : 1

  zone_id               = var.zone_id
  name                  = "public-address"
  address               = var.public_health_check.hostname
  type                  = "HTTPS"
  interval              = 60
  timeout               = 10
  retries               = 2
  consecutive_fails     = 2
  consecutive_successes = 2

  # Provider 5.21.1 plans port 80 when none is given, also for HTTPS, although its docs say 443.
  http_config = {
    port             = 443
    method           = "GET"
    path             = var.public_health_check.path
    expected_codes   = var.public_health_check.expected_codes
    follow_redirects = false
    allow_insecure   = false
    header           = { Host = [var.public_health_check.hostname] }
  }

  # Cloudflare picks a region when none is named, and provider 5.21.1 then plans to clear it on every
  # run (docs/LESSONS.md L-090). This also ignores a region set here later: remove it to choose one.
  lifecycle {
    ignore_changes = [check_regions]
  }
}

resource "cloudflare_notification_policy" "public_health" {
  count = var.public_health_check == null ? 0 : 1

  account_id = var.account_id
  alert_type = "health_check_status_notification"
  enabled    = true
  name       = "Public address health"

  filters = {
    health_check_id = [cloudflare_healthcheck.public[0].id]
    status          = ["Unhealthy", "Healthy"]
  }

  mechanisms = {
    email = [{ id = var.public_health_check.notify_email }]
  }

  lifecycle {
    precondition {
      condition     = var.account_id != ""
      error_message = "account_id must be set when public_health_check is declared."
    }
  }
}
