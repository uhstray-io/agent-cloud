# product-client.tf planned against a mocked Cloudflare: no rule while undeclared, the one rule for the
# declared addresses, and every entry its validation refuses. No token, no state, no network call.

mock_provider "cloudflare" {}

variables {
  zone_name       = "example.test"
  zone_id         = "0123456789abcdef0123456789abcdef"
  caddy_origin_ip = "203.0.113.1"
}
run "undeclared" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  assert {
    condition     = !contains([for r in cloudflare_ruleset.custom_firewall.rules : r.ref], "product-client-skip-ratelimit")
    error_message = "a rule without a declared address"
  }
}
run "declared" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    product_client_addresses = ["203.0.113.9", "2001:db8::9"]
    app_host                 = { hostname = "app.example.test", address = "203.0.113.9" }
  }
  assert {
    condition     = reverse(cloudflare_ruleset.custom_firewall.rules)[0].ref == "product-client-skip-ratelimit" && length([for r in cloudflare_ruleset.custom_firewall.rules : r if contains(try(r.action_parameters.phases, []), "http_ratelimit")]) == 1
    error_message = "not one rule, appended last"
  }
  assert {
    condition     = reverse(cloudflare_ruleset.custom_firewall.rules)[0].expression == "(http.host eq \"product.inference.example.test\" and ip.src in {203.0.113.9 2001:db8::9})"
    error_message = reverse(cloudflare_ruleset.custom_firewall.rules)[0].expression
  }
  # Nothing but the rate limit is skipped.
  assert {
    condition     = reverse(cloudflare_ruleset.custom_firewall.rules)[0].action == "skip" && reverse(cloudflare_ruleset.custom_firewall.rules)[0].action_parameters.phases == tolist(["http_ratelimit"]) && reverse(cloudflare_ruleset.custom_firewall.rules)[0].action_parameters.products == null && reverse(cloudflare_ruleset.custom_firewall.rules)[0].action_parameters.ruleset == null
    error_message = "more than the rate limit is skipped"
  }
}
run "refuses_ipv4_range" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    product_client_addresses = ["203.0.113.0/24"]
  }
  expect_failures = [var.product_client_addresses]
}
run "refuses_ipv6_range" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    product_client_addresses = ["203.0.113.9", "2001:db8::/64"]
  }
  expect_failures = [var.product_client_addresses]
}
run "refuses_expression_text" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    product_client_addresses = ["203.0.113.9} or ip.src in {0.0.0.0/0"]
  }
  expect_failures = [var.product_client_addresses]
}
run "refuses_empty_entry" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    product_client_addresses = [""]
  }
  expect_failures = [var.product_client_addresses]
}
