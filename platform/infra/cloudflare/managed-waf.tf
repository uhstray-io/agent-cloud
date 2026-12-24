# Adopt the zone's managed-firewall entrypoint without changing its execute rules.
# The later Freehand exception is deliberately absent until a separate reviewed change.

locals {
  managed_firewall_rulesets = [
    for ruleset in data.cloudflare_rulesets.zone.rulesets : ruleset
    if ruleset.kind == "zone" && ruleset.phase == "http_request_firewall_managed"
  ]
  managed_firewall_entrypoint      = one(local.managed_firewall_rulesets)
  managed_firewall_rules           = data.cloudflare_ruleset.current.rules
  inference_chat_exception_enabled = false

  managed_firewall_exception_present = length(local.managed_firewall_rules) == 3 && try(
    local.managed_firewall_rules[0].ref == local.inference_chat_exception.ref,
    false,
  )
  managed_firewall_execute_rules = [
    for rule in local.managed_firewall_rules : rule
    if rule.ref != local.inference_chat_exception.ref
  ]
  managed_firewall_existing_rules = [
    for rule in local.managed_firewall_execute_rules : {
      action            = rule.action
      ref               = rule.ref
      expression        = rule.expression
      enabled           = rule.enabled
      description       = rule.description
      action_parameters = rule.action_parameters
      logging           = try(rule.logging, null)
    }
  ]

  inference_chat_exception = {
    ref         = "freehand-inference-chat-managed-rule-skip"
    action      = "skip"
    enabled     = true
    description = "Freehand SSO chat - skip the matched managed rule for JSON requests with a Bearer header"
    expression  = "(http.host eq \"${local.inference_host}\" and http.request.method eq \"POST\" and http.request.uri.path eq \"/v1/sso/chat/completions\" and http.request.uri.query eq \"\" and len(http.request.headers[\"authorization\"]) eq 1 and starts_with(lower(http.request.headers[\"authorization\"][0]), \"bearer \") and len(http.request.headers[\"authorization\"][0]) > 7 and len(http.request.headers[\"content-type\"]) eq 1 and lower(http.request.headers[\"content-type\"][0]) eq \"application/json\")"
    action_parameters = {
      rules = {
        "efb7b8c949ac4650a09736fc376e9aee" = ["64fa151963064ea09fc8a7df851d2f71"]
      }
    }
    logging = {
      enabled = true
    }
  }
}

data "cloudflare_rulesets" "zone" {
  zone_id = var.zone_id
}

data "cloudflare_ruleset" "current" {
  zone_id = var.zone_id
  id      = local.managed_firewall_entrypoint.id
}

resource "cloudflare_ruleset" "managed_firewall" {
  zone_id     = var.zone_id
  name        = data.cloudflare_ruleset.current.name
  kind        = data.cloudflare_ruleset.current.kind
  phase       = data.cloudflare_ruleset.current.phase
  description = data.cloudflare_ruleset.current.description
  rules = concat(
    local.inference_chat_exception_enabled ? [local.inference_chat_exception] : [],
    local.managed_firewall_existing_rules,
  )

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = !local.inference_chat_exception_enabled && length(local.managed_firewall_rules) == 2
      error_message = "Initial adoption requires only the two pre-existing managed execute rules; activate the Freehand exception in a separate reviewed change."
    }

    precondition {
      condition = length(local.managed_firewall_execute_rules) == 2 && alltrue([
        for rule in local.managed_firewall_execute_rules :
        rule.action == "execute" && rule.enabled && rule.expression == "true"
      ])
      error_message = "The managed firewall entrypoint must contain exactly the two active execute rules verified for this adoption."
    }

    precondition {
      condition = [
        for rule in local.managed_firewall_execute_rules : rule.action_parameters.id
        ] == [
        "efb7b8c949ac4650a09736fc376e9aee",
        "4814384a9e5d4991b9815dcfc25d2f1f",
      ]
      error_message = "The managed firewall execute rules must remain Cloudflare first and OWASP second."
    }

    precondition {
      condition = length(local.managed_firewall_rules) == 2 || try(
        local.managed_firewall_exception_present &&
        local.managed_firewall_rules[0].action == "skip" &&
        local.managed_firewall_rules[0].enabled &&
        local.managed_firewall_rules[0].expression == local.inference_chat_exception.expression &&
        jsonencode({
          for key, value in local.managed_firewall_rules[0].action_parameters : key => value
          if value != null
        }) == jsonencode(local.inference_chat_exception.action_parameters) &&
        local.managed_firewall_rules[0].logging == local.inference_chat_exception.logging &&
        local.managed_firewall_rules[0].description == local.inference_chat_exception.description,
        false,
      )
      error_message = "The optional leading skip must be the exact Freehand exception managed by this configuration."
    }
  }
}

import {
  to = cloudflare_ruleset.managed_firewall
  id = "zones/${var.zone_id}/${local.managed_firewall_entrypoint.id}"
}
