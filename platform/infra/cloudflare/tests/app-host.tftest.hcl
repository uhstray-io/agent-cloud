# app-host.tf planned against a mocked Cloudflare: nothing while undeclared, the declared host's rules
# and record, and every declaration its validations refuse. No token, no state, no network call.
# Targeted, because the managed firewall root reads live rules the mock does not have.

mock_provider "cloudflare" {}

variables {
  zone_name       = "example.test"
  zone_id         = "0123456789abcdef0123456789abcdef"
  caddy_origin_ip = "203.0.113.1"
}
run "undeclared" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall, cloudflare_ruleset.app_host_config, cloudflare_ruleset.app_host_cache, cloudflare_dns_record.app_host, cloudflare_origin_ca_certificate.app_host] }
  assert {
    condition     = length(cloudflare_dns_record.app_host) == 0 && length(cloudflare_origin_ca_certificate.app_host) == 0 && length(cloudflare_ruleset.app_host_cache) == 0 && length(cloudflare_ruleset.app_host_config) == 0 && length([for r in cloudflare_ruleset.custom_firewall.rules : r if startswith(r.ref, "app-host")]) == 0
    error_message = "something is created undeclared"
  }
  assert {
    condition     = cloudflare_ruleset.custom_firewall.rules[1].expression == "(cf.verified_bot_category eq \"AI Crawler\") or (cf.verified_bot_category eq \"AI Assistant\") or (cf.verified_bot_category eq \"AI Search\")" && cloudflare_ruleset.custom_firewall.rules[2].expression == "(http.user_agent contains \"bingbot\") or (http.user_agent contains \"ChatGPT-User\") or (http.user_agent contains \"Googlebot\") or (http.user_agent contains \"meta-externalfetcher\") or (http.user_agent contains \"MistralAI-User\") or (http.user_agent contains \"OAI-SearchBot\") or (http.user_agent contains \"Perplexity-User\") or (http.user_agent contains \"PerplexityBot\") or (http.user_agent contains \"ProRataInc\")"
    error_message = "the AI blocks changed undeclared"
  }
  assert {
    condition     = output.app_host_certificate == null
    error_message = "the certificate output is set undeclared, so every plan would show a change"
  }
}
run "declared" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall, cloudflare_ruleset.app_host_config, cloudflare_ruleset.app_host_cache, cloudflare_dns_record.app_host, cloudflare_origin_ca_certificate.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", unfiltered_paths = ["/api/", "/mcp"] }
  }
  assert {
    condition     = length(cloudflare_origin_ca_certificate.app_host) == 0
    error_message = "a certificate without a request"
  }
  assert {
    condition     = [for r in cloudflare_ruleset.custom_firewall.rules : r.ref if startswith(r.ref, "app-host")] == ["app-host-bypass-challenge", "app-host-skip-managed-rules"]
    error_message = "rules"
  }
  assert {
    condition     = reverse(cloudflare_ruleset.custom_firewall.rules)[0].expression == "(http.host eq \"app.example.test\" and http.request.method in {\"POST\" \"PATCH\" \"DELETE\"} and (starts_with(http.request.uri.path, \"/api/\") or http.request.uri.path eq \"/mcp\"))"
    error_message = reverse(cloudflare_ruleset.custom_firewall.rules)[0].expression
  }
  assert {
    condition     = cloudflare_dns_record.app_host[0].content == "203.0.113.9" && cloudflare_dns_record.app_host[0].proxied && cloudflare_ruleset.app_host_config[0].rules[0].action_parameters.ssl == "strict" && cloudflare_ruleset.app_host_cache[0].rules[0].action_parameters.cache == false && cloudflare_dns_record.app_host[0].comment == "app host (agent-cloud app-host.tf)"
    error_message = "values"
  }
}
run "no_paths" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9" }
  }
  assert {
    condition     = [for r in cloudflare_ruleset.custom_firewall.rules : r.ref if startswith(r.ref, "app-host")] == ["app-host-bypass-challenge"]
    error_message = "rules"
  }
}
run "refuses_two_labels" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "a.b.example.test", address = "203.0.113.9" }
  }
  expect_failures = [var.app_host]
}
run "refuses_other_zone" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "app.example.org", address = "203.0.113.9" }
  }
  expect_failures = [var.app_host]
}
run "refuses_platform_name" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "auth.example.test", address = "203.0.113.9" }
  }
  expect_failures = [var.app_host]
}
run "refuses_apex" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "example.test", address = "203.0.113.9" }
  }
  expect_failures = [var.app_host]
}
run "refuses_wildcard" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "*.example.test", address = "203.0.113.9" }
  }
  expect_failures = [var.app_host]
}
run "refuses_ipv6" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "2001:db8::1" }
  }
  expect_failures = [var.app_host]
}
run "refuses_not_an_address" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "300.1.1.1" }
  }
  expect_failures = [var.app_host]
}
run "refuses_whole_host" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", unfiltered_paths = ["/"] }
  }
  expect_failures = [var.app_host]
}
run "refuses_expression_in_path" {
  command = plan
  plan_options { target = [cloudflare_dns_record.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", unfiltered_paths = ["/a\" or true"] }
  }
  expect_failures = [var.app_host]
}
run "certificate" {
  command = plan
  plan_options { target = [cloudflare_origin_ca_certificate.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", certificate_request = "-----BEGIN CERTIFICATE REQUEST-----\nMIIB\nAb+/==\n-----END CERTIFICATE REQUEST-----\n" }
  }
  assert {
    condition     = cloudflare_origin_ca_certificate.app_host[0].hostnames == tolist(["app.example.test"]) && cloudflare_origin_ca_certificate.app_host[0].csr == trimspace("-----BEGIN CERTIFICATE REQUEST-----\nMIIB\nAb+/==\n-----END CERTIFICATE REQUEST-----\n")
    error_message = "certificate"
  }
  assert {
    condition     = cloudflare_origin_ca_certificate.app_host[0].request_type == "origin-ecc" && cloudflare_origin_ca_certificate.app_host[0].requested_validity == 5475
    error_message = "certificate kind or validity"
  }
}
run "refuses_a_private_key_as_the_request" {
  command = plan
  plan_options { target = [cloudflare_origin_ca_certificate.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", certificate_request = "-----BEGIN PRIVATE KEY-----\nMIIB\n-----END PRIVATE KEY-----" }
  }
  expect_failures = [var.app_host]
}
run "refuses_a_private_key_beside_the_request" {
  command = plan
  plan_options { target = [cloudflare_origin_ca_certificate.app_host] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", certificate_request = "-----BEGIN CERTIFICATE REQUEST-----\nMIIB\nAb+/==\n-----END CERTIFICATE REQUEST-----\n-----BEGIN PRIVATE KEY-----\nMIIB\n-----END PRIVATE KEY-----" }
  }
  expect_failures = [var.app_host]
}
run "assistants_reach_their_paths_only" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", assistant_paths = ["/mcp", "/mcp/", "/.well-known/doc"] }
  }
  assert {
    condition     = cloudflare_ruleset.custom_firewall.rules[1].expression == "((cf.verified_bot_category eq \"AI Crawler\") or (cf.verified_bot_category eq \"AI Assistant\") or (cf.verified_bot_category eq \"AI Search\")) and not (http.host eq \"app.example.test\" and (http.request.uri.path eq \"/mcp\" or starts_with(http.request.uri.path, \"/mcp/\") or http.request.uri.path eq \"/.well-known/doc\"))" && cloudflare_ruleset.custom_firewall.rules[2].expression == "((http.user_agent contains \"bingbot\") or (http.user_agent contains \"ChatGPT-User\") or (http.user_agent contains \"Googlebot\") or (http.user_agent contains \"meta-externalfetcher\") or (http.user_agent contains \"MistralAI-User\") or (http.user_agent contains \"OAI-SearchBot\") or (http.user_agent contains \"Perplexity-User\") or (http.user_agent contains \"PerplexityBot\") or (http.user_agent contains \"ProRataInc\")) and not (http.host eq \"app.example.test\" and (http.request.uri.path eq \"/mcp\" or starts_with(http.request.uri.path, \"/mcp/\") or http.request.uri.path eq \"/.well-known/doc\"))"
    error_message = "assistants"
  }
  assert {
    condition     = [for r in cloudflare_ruleset.custom_firewall.rules : r.ref if startswith(r.ref, "app-host")] == ["app-host-bypass-challenge"]
    error_message = "an assistant path opened more than the two blocks"
  }
}
run "refuses_assistants_on_the_whole_host" {
  command = plan
  plan_options { target = [cloudflare_ruleset.custom_firewall] }
  variables {
    app_host = { hostname = "app.example.test", address = "203.0.113.9", assistant_paths = ["/"] }
  }
  expect_failures = [var.app_host]
}
