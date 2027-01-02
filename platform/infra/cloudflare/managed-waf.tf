# Manage the adopted managed-firewall entrypoint, preserving both execute rules.
# Three scoped inference exceptions (Freehand's SSO chat, the key-authenticated chat API and the product
# gateway's chat API) each skip
# only the one confirmed matching Cloudflare rule.

locals {
  managed_firewall_rulesets = [
    for ruleset in data.cloudflare_rulesets.zone.rulesets : ruleset
    if ruleset.kind == "zone" && ruleset.phase == "http_request_firewall_managed"
  ]
  managed_firewall_entrypoint          = one(local.managed_firewall_rulesets)
  managed_firewall_rules               = data.cloudflare_ruleset.current.rules
  inference_chat_exception_enabled     = true
  inference_api_chat_exception_enabled = true
  product_chat_exception_enabled       = true

  # Every exception this file declares, enabled or not, so a live one is recognised while its flag
  # is being turned off.
  managed_firewall_exceptions = {
    for exception in [local.inference_chat_exception, local.inference_api_chat_exception, local.product_chat_exception] :
    exception.ref => exception
  }
  managed_firewall_execute_rules = [
    for rule in local.managed_firewall_rules : rule
    if !contains(keys(local.managed_firewall_exceptions), rule.ref)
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

  # Shared by all exceptions: no query, one nonempty Bearer-shaped header, JSON content type; and the
  # one managed rule to skip (ruleset id = rule id).
  inference_exception_conditions = "http.request.uri.query eq \"\" and len(http.request.headers[\"authorization\"]) eq 1 and starts_with(lower(http.request.headers[\"authorization\"][0]), \"bearer \") and len(http.request.headers[\"authorization\"][0]) > 7 and len(http.request.headers[\"content-type\"]) eq 1 and lower(http.request.headers[\"content-type\"][0]) eq \"application/json\""
  inference_exception_parameters = {
    rules = {
      "efb7b8c949ac4650a09736fc376e9aee" = ["64fa151963064ea09fc8a7df851d2f71"]
    }
  }

  inference_chat_exception = {
    ref               = "freehand-inference-chat-managed-rule-skip"
    action            = "skip"
    enabled           = true
    description       = "Freehand SSO chat - skip the matched managed rule for JSON requests with a Bearer header"
    expression        = "(http.host eq \"${local.inference_host}\" and http.request.method eq \"POST\" and http.request.uri.path eq \"/v1/sso/chat/completions\" and ${local.inference_exception_conditions})"
    action_parameters = local.inference_exception_parameters
    logging = {
      enabled = true
    }
  }

  # The key-authenticated chat API (pi and other OpenAI-SDK clients). A conversation that quotes a
  # shell command such as `echo hi; python -c "print(1)"` matched the same managed rule, so pi's
  # summary of a long conversation got the 403 block page and the conversation could not be shortened.
  # The rule was identified without firewall events (2026-12-31): the text is refused here, passes on
  # the SSO path where the exception above skips only this rule, and is refused there again when that
  # exception's content-type condition does not match.
  # Anyone can send a Bearer-shaped header: the key is checked by agentgateway (strict apiKey
  # policy), not here.
  inference_api_chat_exception = {
    ref               = "inference-api-chat-managed-rule-skip"
    action            = "skip"
    enabled           = true
    description       = "Inference API chat - skip the matched managed rule for JSON requests with a Bearer header"
    expression        = "(http.host eq \"${local.inference_host}\" and http.request.method eq \"POST\" and http.request.uri.path eq \"/v1/chat/completions\" and ${local.inference_exception_conditions})"
    action_parameters = local.inference_exception_parameters
    logging = {
      enabled = true
    }
  }

  # The product gateway's chat API: the same managed rule would refuse a user's text that quotes a shell
  # command. An exception of its own, because a live one must match its declaration exactly (the
  # precondition below), so widening the one above would block the plan.
  product_chat_exception = {
    ref               = "product-inference-chat-managed-rule-skip"
    action            = "skip"
    enabled           = true
    description       = "Product inference chat - skip the matched managed rule for JSON requests with a Bearer header"
    expression        = "(http.host eq \"${local.product_inference_host}\" and http.request.method eq \"POST\" and http.request.uri.path eq \"/v1/chat/completions\" and ${local.inference_exception_conditions})"
    action_parameters = local.inference_exception_parameters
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
    local.inference_api_chat_exception_enabled ? [local.inference_api_chat_exception] : [],
    local.product_chat_exception_enabled ? [local.product_chat_exception] : [],
    local.managed_firewall_existing_rules,
  )

  lifecycle {
    prevent_destroy = true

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
      # The rules before the two execute rules: none, or declared exceptions exactly as written here.
      condition = try(
        alltrue([
          for rule in slice(local.managed_firewall_rules, 0, length(local.managed_firewall_rules) - 2) :
          rule.action == "skip" &&
          rule.enabled &&
          rule.expression == local.managed_firewall_exceptions[rule.ref].expression &&
          jsonencode({
            for key, value in rule.action_parameters : key => value
            if value != null
          }) == jsonencode(local.managed_firewall_exceptions[rule.ref].action_parameters) &&
          rule.logging == local.managed_firewall_exceptions[rule.ref].logging &&
          rule.description == local.managed_firewall_exceptions[rule.ref].description
        ]),
        false,
      )
      error_message = "Every leading skip must be exactly an exception managed by this configuration."
    }
  }
}

import {
  to = cloudflare_ruleset.managed_firewall
  id = "zones/${var.zone_id}/${local.managed_firewall_entrypoint.id}"
}
