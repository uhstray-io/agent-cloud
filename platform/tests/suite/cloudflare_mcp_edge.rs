//! The static tier of the agentgateway MCP edge in the Cloudflare OpenTofu root (change
//! agentgateway-mcp, task 5.4; plan 24, Phase 4).
//!
//! Verifies the Cloudflare half of the MCP edge in `platform/infra/cloudflare`: the `mcp` DNS
//! record, the challenge skip and the one rate-limit rule, all scoped to the MCP host's exact
//! `/mcp` path, and the inference rules left as they were. Structural only: file reads, no tofu,
//! no Cloudflare call.
//!
//! Replaces the first six tests of `platform/tests/test_cloudflare_mcp_edge.bats`, which is
//! deleted. Its seventh test, `tofu fmt -check`, is dropped rather than ported (see the table).
//!
//! Each BATS `grep`, `sed`, `cut` and `awk` pipeline is reproduced in the helper it names: `rule`
//! is the `_rule` awk, `sed_range` is `sed -n '/a/,/b/p'`, and `refs` is `grep | cut -d'"' -f2`.
//! The `[ "$(...)" = ... ]` comparisons are exact string comparisons here too.
//!
//! Port map (BATS @test → Rust fn):
//!
//! | BATS @test | Rust fn |
//! |---|---|
//! | `cloudflare mcp: ONE definition names the MCP host and the exact /mcp path, and only those` | `mcp_endpoint_names_the_mcp_host_and_exact_path_only` |
//! | `cloudflare mcp: the challenge skip is the MCP expression only, appended last` | `mcp_challenge_skip_is_the_mcp_expression_only` (the append order is checked by `plane_mcp_skip_names_its_host_and_machine_paths_only_and_is_appended_last`) |
//! | `cloudflare mcp: the Plane MCP skip names its host and exact machine paths only, appended last` | `plane_mcp_skip_names_its_host_and_machine_paths_only_and_is_appended_last` |
//! | `cloudflare mcp: the inference skip rule and rate-limit rule are not widened to MCP` | `inference_rules_are_not_widened_to_mcp` |
//! | `cloudflare mcp: exactly one MCP rate-limit rule, log-first, its own bucket, two rules on the zone (Pro cap)` | `exactly_one_mcp_rate_limit_rule_log_first_with_its_own_bucket` |
//! | `cloudflare mcp: the mcp record is a proxied platform subdomain` | `mcp_record_is_a_proxied_platform_subdomain` |
//! | `cloudflare mcp: the HCL is formatted (tofu fmt -check)` | dropped: never ran anywhere (BATS skipped it without tofu; no tofu in CI or on workstations); CI follow-up AC-953 |

use regex::Regex;

use agent_cloud_tests::text::{any_line, read};

const WAF: &str = "platform/infra/cloudflare/waf.tf";
const RATELIMIT: &str = "platform/infra/cloudflare/ratelimit.tf";
const DNS: &str = "platform/infra/cloudflare/dns.tf";
const MANAGED_WAF: &str = "platform/infra/cloudflare/managed-waf.tf";

/// `grep -E pattern`: the matching lines of `text`, in order. Split at each `\n` as grep does, so a
/// `\r` before it stays part of its line (agent_cloud_tests::text).
fn matching_lines<'a>(text: &'a str, pattern: &str) -> Vec<&'a str> {
    let re = Regex::new(pattern).expect("a valid pattern");
    text.split_terminator('\n')
        .filter(|line| re.is_match(line))
        .collect()
}

/// `sed -n '/start/,/end/p'`: each range runs from a line `start` accepts through the next line
/// `end` accepts (the start line is not tested against `end`). The lines are joined with `\n`.
fn sed_range(text: &str, start: impl Fn(&str) -> bool, end: impl Fn(&str) -> bool) -> String {
    let mut printed = Vec::new();
    let mut on = false;
    for line in text.split_terminator('\n') {
        if on {
            printed.push(line);
            if end(line) {
                on = false;
            }
        } else if start(line) {
            printed.push(line);
            on = true;
        }
    }
    printed.join("\n")
}

/// The attributes of one rule, as the BATS `_rule` awk printed them: from the line holding
/// `ref         = "<reference>"` through the first line that is exactly the rule's closing brace
/// (four spaces, optional comma). Empty when the reference is absent, as awk printed nothing.
fn rule(rel: &str, reference: &str) -> String {
    let needle = format!("ref         = \"{reference}\"");
    let text = read(rel);
    let mut printed = Vec::new();
    let mut on = false;
    for line in text.split_terminator('\n') {
        if line.contains(needle.as_str()) {
            on = true;
        }
        if on {
            printed.push(line);
            if line == "    }" || line == "    }," {
                break;
            }
        }
    }
    printed.join("\n")
}

/// `grep -E '^      ref +=' <file> | cut -d'"' -f2`: the rule references of `rel`, in file order.
fn refs(rel: &str) -> Vec<String> {
    let text = read(rel);
    matching_lines(&text, r"^      ref +=")
        .into_iter()
        .map(|line| line.split('"').nth(1).unwrap_or("").to_owned())
        .collect()
}

#[test]
fn mcp_endpoint_names_the_mcp_host_and_exact_path_only() {
    let ratelimit = read(RATELIMIT);
    let endpoint = matching_lines(&ratelimit, r"^  mcp_endpoint = ").join("\n");
    assert!(
        !endpoint.is_empty(),
        "{RATELIMIT}: no `mcp_endpoint` definition"
    );
    assert!(endpoint.contains(r#"http.host eq \"mcp.${var.zone_name}\""#));
    assert!(endpoint.contains(r#"http.request.uri.path eq \"/mcp\""#));
    // Exact match: no prefix operator that would also take /mcp/x, /sse or /v1.
    assert!(!endpoint.contains("starts_with"));
    assert!(!endpoint.contains("contains"));
    assert!(!endpoint.contains("inference"));
}

#[test]
fn mcp_challenge_skip_is_the_mcp_expression_only() {
    let skip = rule(WAF, "mcp-api-bypass-challenge");
    assert!(!skip.is_empty(), "{WAF}: no mcp-api-bypass-challenge rule");
    assert!(any_line(
        &skip,
        r#"^[[:space:]]*action[[:space:]]+= "skip"$"#
    ));
    assert!(any_line(
        &skip,
        r"^[[:space:]]*expression[[:space:]]+= local\.mcp_endpoint$"
    ));
    assert!(skip.contains(r#"phases   = ["http_request_sbfm"]"#));
}

#[test]
fn plane_mcp_skip_names_its_host_and_machine_paths_only_and_is_appended_last() {
    let plane = rule(WAF, "plane-mcp-bypass-challenge");
    assert!(
        !plane.is_empty(),
        "{WAF}: no plane-mcp-bypass-challenge rule"
    );
    assert!(any_line(
        &plane,
        r#"^[[:space:]]*action[[:space:]]+= "skip"$"#
    ));
    assert!(plane.contains(r#"phases   = ["http_request_sbfm"]"#));
    let expression = matching_lines(&plane, r"^[[:space:]]*expression[[:space:]]+=").join("\n");
    assert!(expression.contains(r#"http.host eq \"plane-mcp.uhstray.io\" and ("#));
    // The machine paths, exact: both MCP endpoints and the token and registration endpoints; the
    // protected-resource and authorization-server documents by prefix, so the SDK's path-inserted
    // lookups reach the origin (PR 866 review).
    assert!(expression.contains(
        r#"http.request.uri.path in {\"/http/mcp\" \"/http/api-key/mcp\" \"/token\" \"/register\" \"/http/token\" \"/http/register\"}"#
    ));
    assert!(expression.contains(
        r#"starts_with(http.request.uri.path, \"/.well-known/oauth-protected-resource\")"#
    ));
    assert!(expression.contains(
        r#"starts_with(http.request.uri.path, \"/.well-known/oauth-authorization-server\")"#
    ));
    // Claude Code resolves the endpoints and documents relative to the issuer `/http` (2026-11-07).
    assert!(expression.contains(r#"starts_with(http.request.uri.path, \"/http/.well-known/\")"#));
    // The browser step stays challenged, and no broader prefix opens the host.
    assert!(!expression.contains("/authorize"));
    assert_eq!(expression.matches("starts_with").count(), 3);
    assert!(!expression.contains("contains("));
    // Appended, so no existing rule moved: the rules up to and including this one are exactly the
    // ones that predate it. Mirrors `sed -n '1,/^plane-mcp-bypass-challenge$/p' | tr '\n' ' '`.
    let refs = refs(WAF);
    let end = refs
        .iter()
        .skip(1)
        .position(|r| r == "plane-mcp-bypass-challenge")
        .map_or(refs.len(), |i| i + 2);
    let prefix: String = refs[..end].iter().map(|r| format!("{r} ")).collect();
    assert_eq!(
        prefix,
        "18ca3c2e79b845c59acb2148f295c07e 882488a5afd543eebc0037d22fcb1754 [CF AI Audit] \
         48c8a0a15cc64245a27285d298db0f32 semaphore-api-bypass-challenge o11y-api-bypass-challenge \
         inference-api-bypass-challenge authentik-oidc-bypass-challenge mcp-api-bypass-challenge \
         plane-mcp-bypass-challenge "
    );
}

#[test]
fn inference_rules_are_not_widened_to_mcp() {
    let skip = rule(WAF, "inference-api-bypass-challenge");
    assert!(
        !skip.is_empty(),
        "{WAF}: no inference-api-bypass-challenge rule"
    );
    assert!(skip.contains(
        r#"http.host eq \"inference.uhstray.io\" and (starts_with(http.request.uri.path, \"/v1/\") or http.request.uri.path eq \"/health\")"#
    ));
    assert!(!any_line(&skip, "(?i)mcp"));
    let limit = rule(RATELIMIT, "inference-api-ratelimit-block");
    assert!(
        !limit.is_empty(),
        "{RATELIMIT}: no inference-api-ratelimit-block rule"
    );
    assert!(any_line(
        &limit,
        r"^[[:space:]]*expression[[:space:]]+= local\.inference_v1$"
    ));
    assert!(any_line(
        &limit,
        r"^[[:space:]]*ratelimit[[:space:]]+= local\.inference_bucket$"
    ));
    assert!(!any_line(&limit, "(?i)mcp"));
    // The inference host set and its bucket, as locals, name no MCP host.
    let ratelimit = read(RATELIMIT);
    let locals = matching_lines(
        &ratelimit,
        r"^  (inference_host|inference_admin_host|inference_v1) ",
    );
    assert_eq!(locals.len(), 3, "the inference locals: {locals:?}");
    assert!(
        !locals
            .iter()
            .any(|line| line.to_lowercase().contains("mcp"))
    );
}

#[test]
fn exactly_one_mcp_rate_limit_rule_log_first_with_its_own_bucket() {
    let limit = rule(RATELIMIT, "mcp-api-ratelimit-log");
    assert!(
        !limit.is_empty(),
        "{RATELIMIT}: no mcp-api-ratelimit-log rule"
    );
    // Observe only until agentgateway-mcp task 6.6 measures a real handshake: the bucket is
    // provisional.
    assert!(any_line(
        &limit,
        r#"^[[:space:]]*action[[:space:]]+= "log"$"#
    ));
    assert!(!any_line(&limit, r#""block""#));
    assert!(any_line(
        &limit,
        r"^[[:space:]]*expression[[:space:]]+= local\.mcp_endpoint$"
    ));
    assert!(any_line(
        &limit,
        r"^[[:space:]]*ratelimit[[:space:]]+= local\.mcp_bucket$"
    ));
    // The API accepts `logging` only on skip rules (error 20018); a rate-limit rule must not carry
    // it.
    assert!(!any_line(&limit, "logging"));
    let ratelimit = read(RATELIMIT);
    assert_eq!(
        matching_lines(&ratelimit, r#"ref *= "mcp-api-ratelimit"#).len(),
        1
    );
    // The zone is on the Pro tier: two http_ratelimit rules at most. A third would fail at apply.
    assert_eq!(refs(RATELIMIT).len(), 2);
    // A bucket of its own, with the IP characteristic the plan allows and a legal period.
    let bucket = sed_range(
        &ratelimit,
        |line| line.starts_with("  mcp_bucket = {"),
        |line| line.starts_with("  }"),
    );
    assert!(!bucket.is_empty(), "{RATELIMIT}: no mcp_bucket definition");
    assert!(bucket.contains(r#"characteristics     = ["cf.colo.id", "ip.src"]"#));
    assert!(any_line(
        &bucket,
        r"^[[:space:]]*period[[:space:]]+= (10|60)$"
    ));
}

#[test]
fn mcp_record_is_a_proxied_platform_subdomain() {
    let dns = read(DNS);
    let subdomains = sed_range(
        &dns,
        |line| line.contains("platform_subdomains = ["),
        |line| line.starts_with("  ]"),
    );
    assert!(!subdomains.is_empty(), "{DNS}: no platform_subdomains list");
    assert!(any_line(&subdomains, r#"^[[:space:]]*"mcp","#));
    // The record resource builds name = <label>.<zone> and proxies every platform name.
    let record = sed_range(
        &dns,
        |line| line.contains(r#"resource "cloudflare_dns_record" "platform""#),
        |line| line.starts_with('}'),
    );
    assert!(any_line(
        &record,
        r"^[[:space:]]*proxied[[:space:]]*=[[:space:]]*true$"
    ));
    assert!(any_line(
        &record,
        r#"^[[:space:]]*name[[:space:]]*=[[:space:]]*"\$\{each\.key\}\.\$\{var\.zone_name\}"$"#
    ));
}

#[test]
fn managed_firewall_adoption_preserves_and_guards_existing_rules() {
    let managed = read(MANAGED_WAF);
    assert!(managed.contains(r#"data "cloudflare_rulesets" "zone""#));
    assert!(managed.contains(r#"ruleset.phase == "http_request_firewall_managed""#));
    assert!(managed.contains(r#"data "cloudflare_ruleset" "current""#));
    assert!(managed.contains(r#"resource "cloudflare_ruleset" "managed_firewall""#));
    assert!(
        managed.contains(r#"id = "zones/${var.zone_id}/${local.managed_firewall_entrypoint.id}""#)
    );
    assert!(managed.contains("prevent_destroy = true"));
    assert!(managed.contains("length(local.managed_firewall_execute_rules) == 2"));
    assert!(
        managed.contains(
            "for rule in local.managed_firewall_execute_rules : rule.action_parameters.id"
        )
    );
    let expected_order = [
        "efb7b8c949ac4650a09736fc376e9aee",
        "4814384a9e5d4991b9815dcfc25d2f1f",
    ];
    let actual_order = matching_lines(&managed, r#"^        "[0-9a-f]{32}",$"#)
        .into_iter()
        .map(|line| line.trim().trim_matches(','))
        .map(|line| line.trim_matches('"'))
        .collect::<Vec<_>>();
    assert!(
        actual_order.ends_with(&expected_order),
        "execute order: {actual_order:?}"
    );
    let expected_execute_condition = "condition = length(local.managed_firewall_execute_rules) == 2 && alltrue([ for rule in local.managed_firewall_execute_rules : rule.action == \"execute\" && rule.enabled && rule.expression == \"true\" ])";
    let actual_execute_precondition = normalized_execute_precondition(&managed);
    assert_eq!(
        actual_execute_precondition, expected_execute_condition,
        "the complete execute-rule precondition must remain exact"
    );
    let weakened = managed.replace(
        r#"rule.expression == "true""#,
        r#"rule.expression == "true" || true"#,
    );
    assert_ne!(
        normalized_execute_precondition(&weakened),
        expected_execute_condition,
        "a widened execute predicate must not satisfy the exact precondition check"
    );
    for projection in [
        r"^\s*action\s*=\s*rule\.action$",
        r"^\s*ref\s*=\s*rule\.ref$",
        r"^\s*expression\s*=\s*rule\.expression$",
        r"^\s*enabled\s*=\s*rule\.enabled$",
        r"^\s*description\s*=\s*rule\.description$",
        r"^\s*action_parameters\s*=\s*rule\.action_parameters$",
        r"^\s*logging\s*=\s*try\(rule\.logging, null\)$",
    ] {
        assert!(
            any_line(&managed, projection),
            "missing rule projection: {projection}"
        );
    }
    assert!(managed.contains("if !contains(keys(local.managed_firewall_exceptions), rule.ref)"));
}

fn normalized_execute_precondition(managed: &str) -> String {
    let condition = managed
        .split("precondition {")
        .skip(1)
        .filter_map(|block| {
            block
                .split_once("error_message")
                .map(|(condition, _)| condition)
        })
        .find(|condition| condition.contains("length(local.managed_firewall_execute_rules)"))
        .expect("execute-rule precondition");
    condition.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// One exception skips exactly the one identified rule, for JSON POSTs to exactly `path` that carry
/// one Bearer-shaped header, and logs each match.
fn assert_skips_one_rule_for_the_exact_post(managed: &str, local: &str, host: &str, path: &str) {
    let start = format!("  {local} = {{");
    let exception = sed_range(
        managed,
        |line| line.starts_with(&start),
        |line| line == "  }",
    );
    assert!(!exception.is_empty(), "{MANAGED_WAF}: no {local}");
    assert!(any_line(&exception, r#"^    action += "skip"$"#));
    let expressions = matching_lines(&exception, r"^\s*expression\s*=");
    assert_eq!(expressions.len(), 1);
    let actual_expression = expressions[0].split_once('=').unwrap().1.trim();
    let expected_expression = r#""(http.host eq \"${local.HOST}\" and http.request.method eq \"POST\" and http.request.uri.path eq \"PATH\" and ${local.inference_exception_conditions})""#
        .replace("HOST", host)
        .replace("PATH", path);
    assert_eq!(actual_expression, expected_expression);
    assert!(any_line(
        &exception,
        r"^    action_parameters += local\.inference_exception_parameters$"
    ));
    assert!(exception.contains("logging = {"));
    // The rule's own field, then the one inside `logging`, told apart by indentation.
    assert!(any_line(&exception, r"^    enabled += true$"));
    assert!(any_line(&exception, r"^      enabled += true$"));
    assert!(
        !exception.contains("phases"),
        "the rule must not skip a phase"
    );
    assert!(any_line(managed, &format!("^  {local}_enabled += true$")));
}

#[test]
fn each_inference_exception_skips_one_rule_for_the_exact_bearer_shaped_json_post() {
    let managed = read(MANAGED_WAF);
    for (local, host, path) in [
        (
            "inference_chat_exception",
            "inference_host",
            "/v1/sso/chat/completions",
        ),
        (
            "inference_api_chat_exception",
            "inference_host",
            "/v1/chat/completions",
        ),
        (
            "product_chat_exception",
            "product_inference_host",
            "/v1/chat/completions",
        ),
    ] {
        assert_skips_one_rule_for_the_exact_post(&managed, local, host, path);
    }

    // The conditions and the one skipped rule all exceptions share.
    let conditions = matching_lines(&managed, r"^  inference_exception_conditions = ");
    assert_eq!(
        conditions,
        [
            r#"  inference_exception_conditions = "http.request.uri.query eq \"\" and len(http.request.headers[\"authorization\"]) eq 1 and starts_with(lower(http.request.headers[\"authorization\"][0]), \"bearer \") and len(http.request.headers[\"authorization\"][0]) > 7 and len(http.request.headers[\"content-type\"]) eq 1 and lower(http.request.headers[\"content-type\"][0]) eq \"application/json\"""#
        ]
    );
    let parameters = sed_range(
        &managed,
        |line| line == "  inference_exception_parameters = {",
        |line| line == "  }",
    );
    let parameters = parameters.lines().map(str::trim).collect::<Vec<_>>();
    assert_eq!(
        parameters,
        [
            "inference_exception_parameters = {",
            "rules = {",
            "\"efb7b8c949ac4650a09736fc376e9aee\" = [\"64fa151963064ea09fc8a7df851d2f71\"]",
            "}",
            "}",
        ]
    );

    let concat = sed_range(
        &managed,
        |line| line.trim_start().starts_with("rules = concat("),
        |line| line.trim() == ")",
    );
    let concat = concat.lines().map(str::trim).collect::<Vec<_>>();
    assert_eq!(
        concat,
        [
            "rules = concat(",
            "local.inference_chat_exception_enabled ? [local.inference_chat_exception] : [],",
            "local.inference_api_chat_exception_enabled ? [local.inference_api_chat_exception] : [],",
            "local.product_chat_exception_enabled ? [local.product_chat_exception] : [],",
            "local.managed_firewall_existing_rules,",
            ")",
        ]
    );
    // A live leading skip is accepted only as a declared exception, exactly as declared.
    assert!(managed.contains(
        "for exception in [local.inference_chat_exception, local.inference_api_chat_exception, local.product_chat_exception] :"
    ));
    assert!(any_line(&managed, r#"^ +rule\.action == "skip" &&$"#));
    assert!(any_line(&managed, r"^ +rule\.enabled &&$"));
    for field in ["expression", "action_parameters", "logging", "description"] {
        assert!(
            managed.contains(&format!(
                "local.managed_firewall_exceptions[rule.ref].{field}"
            )),
            "the leading-skip precondition must compare {field}"
        );
    }
}

/// The product gateway's name gets what the inference API has, on `/v1` only: a proxied record, the
/// challenge skip, the shared per-source ceiling and its own copy of the one managed-rule exception.
#[test]
fn the_product_gateway_is_covered_on_its_v1_api_only() {
    assert!(any_line(&read(DNS), r#"^    "product\.inference",$"#));
    let ratelimit = read(RATELIMIT);
    assert!(any_line(
        &ratelimit,
        r#"^  product_inference_host += "product\.inference\.\$\{var\.zone_name\}"$"#
    ));
    let ceiling = matching_lines(&ratelimit, r"^  inference_v1 ").join("\n");
    assert!(ceiling.contains(
        r#"http.host in {\"${local.inference_host}\" \"${local.inference_admin_host}\" \"${local.product_inference_host}\"} and starts_with(http.request.uri.path, \"/v1/\")"#
    ));
    let skip = rule(WAF, "product-inference-bypass-challenge");
    assert!(skip.contains(
        r#"expression  = "(http.host eq \"${local.product_inference_host}\" and starts_with(http.request.uri.path, \"/v1/\"))""#
    ));
    assert!(skip.contains(r#"phases   = ["http_request_sbfm"]"#));
    assert!(
        refs(WAF).windows(2).any(|pair| pair
            == [
                "weft-health-bypass-challenge",
                "product-inference-bypass-challenge"
            ]),
        "appended after the rules that were there, so none of them moved"
    );
}
