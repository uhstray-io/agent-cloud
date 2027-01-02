# The product gateway's own client is excepted from the per-source ceiling in ratelimit.tf.
#
# That ceiling counts ten requests in ten seconds per source address. A product calls from one server, so
# all its users together would share the ten. The plan's rate-limit rules cannot tell one source address
# from another (an address in their expression needs the Business plan), but a custom firewall rule can, and
# it runs before them. So the rule below skips the rate-limit phase, and only that phase, for the declared
# addresses on the product gateway's name. Every other sender keeps the ceiling, and every other rule still
# applies to the declared ones. What limits them instead is the gateway's own budget.
#
# The addresses come from the inventory var cloudflare_product_client_addresses (site-config), passed in as
# TF_VAR_product_client_addresses. Undeclared, this file adds no rule.

variable "product_client_addresses" {
  type        = list(string)
  description = "The public IPv4 and IPv6 addresses the product's server calls from (TF_VAR_product_client_addresses; from site-config)."
  default     = []
  nullable    = false

  # They go into a rule expression. Single addresses only: a range would except other machines too.
  validation {
    condition = alltrue([
      for a in var.product_client_addresses : can(cidrhost("${a}/${strcontains(a, ":") ? 128 : 32}", 0))
    ])
    error_message = "Each product_client_addresses entry must be one IPv4 or IPv6 address, without a range."
  }
}

locals {
  # Appended last to the custom firewall rules in waf.tf, so no existing rule moves.
  product_client_firewall_rules = length(var.product_client_addresses) == 0 ? [] : [{
    ref         = "product-client-skip-ratelimit"
    action      = "skip"
    enabled     = true
    description = "Product gateway - its own client's server skips the per-source rate limit"
    expression  = "(http.host eq \"${local.product_inference_host}\" and ip.src in {${join(" ", var.product_client_addresses)}})"
    action_parameters = {
      phases = ["http_ratelimit"]
    }
    # Every request of the product matches this rule, so its matches would bury all others.
    logging = {
      enabled = false
    }
  }]
}
