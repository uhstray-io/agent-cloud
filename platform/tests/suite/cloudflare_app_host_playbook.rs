//! The playbook tier of the app host: the `cloudflare_app_host` tasks of
//! `apply-cloudflare-tofu.yml` run through ansible-playbook, lifted by name with the play's vars.
//!
//! A declared app host reaches tofu as one variable, an undeclared one leaves the tofu environment
//! as it was. The declaration is refused as an extra var and with a missing or
//! unknown key. The two rule lists are read from a fake Cloudflare API (`http::Server`): a 403 names
//! that token right only, and a list passes only when it does not exist or holds the app host's rule
//! alone. Without a declaration only a list that mixes that rule with others stops the run. A name
//! with a record made elsewhere is refused.

use crate::cloudflare_health_playbook::{PLAY, Run, TOKEN, ZONE, position, run, shapes, tofu_env};
use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{seed, text};
use serde_json::{Value, json};

const CONFIG: (&str, &str, &str) = (
    "http_config_settings",
    "app-host-settings",
    "Zone > Config Rules > Edit",
);
const CACHE: (&str, &str, &str) = (
    "http_request_cache_settings",
    "app-host-no-cache",
    "Zone > Cache Rules > Edit",
);

const REFUSE_EXTRA_VAR: &str = "Refuse the app host as an extra var";
const REQUIRE_SHAPE: &str = "Require the app host to be a mapping with its keys";
const CHECKS: [&str; 3] = [
    "Read the zone's rules in the app host's phases",
    "Require the token rights of the app host",
    "Refuse a rule list that is not the app host's alone",
];
const RECORDS: [&str; 2] = [
    "Read the address records the app host's name already has",
    "Refuse a name that another record already uses",
];

fn declared() -> Value {
    json!({
        "hostname": "app.example.test", "address": "203.0.113.9", "unfiltered_paths": ["/api/"],
    })
}

#[test]
fn only_a_declared_app_host_reaches_tofu() {
    let env = tofu_env(json!({"cloudflare_app_host": declared()}));
    let set: Value = serde_json::from_str(env["TF_VAR_app_host"].as_str().unwrap()).unwrap();
    assert_eq!(set, declared());
    // Undeclared, the variable is not set: the exact environment is the subject of
    // `cloudflare_health_playbook::without_a_check_the_tofu_environment_is_unchanged`.
}

#[test]
fn the_app_host_is_refused_as_an_extra_var() {
    let extra = json!({"cloudflare_app_host": declared()}).to_string();
    let refused = run(&[REFUSE_EXTRA_VAR], json!({}), &[], &["-e", &extra]);
    assert!(!refused.success, "{}", refused.out);
    assert!(
        refused.out.contains("declared in inventory only"),
        "{}",
        refused.out
    );
    let inventory = json!({"cloudflare_app_host": declared()});
    let accepted = run(&[REFUSE_EXTRA_VAR], inventory, &[], &[]);
    assert!(accepted.success, "{}", accepted.out);
}

#[test]
fn the_app_host_needs_its_name_and_address_and_nothing_unknown() {
    let shapes = |hosts: &[Value]| shapes(REQUIRE_SHAPE, "cloudflare_app_host", hosts);
    let mut without_paths = declared();
    without_paths
        .as_object_mut()
        .unwrap()
        .remove("unfiltered_paths");
    let out = shapes(&[declared(), without_paths, json!({}), json!(null)]);
    assert!(!out.contains("fatal:"), "{out}");
    let mut no_address = declared();
    no_address.as_object_mut().unwrap().remove("address");
    let mut unknown = declared();
    unknown["port"] = json!(443);
    let out = shapes(&[no_address, unknown, json!("app.example.test")]);
    let refusal = "\"msg\": \"cloudflare_app_host must be a mapping with the keys";
    assert_eq!(out.matches(refusal).count(), 3, "{out}");
}

/// Runs the read and its two asserts with the fake API answering `(status, rule refs)` for the
/// config phase and the cache phase. The run is at `-vvv`, where Ansible prints the headers of a
/// request whose task is not `no_log`.
fn checks(config: (u16, &[&str]), cache: (u16, &[&str]), host: Value) -> Run {
    let server = Server::start();
    for ((phase, _, _), (status, refs)) in [(CONFIG, config), (CACHE, cache)] {
        let rules: Vec<Value> = refs.iter().map(|r| json!({"ref": r})).collect();
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(format!(
                    "/zones/{ZONE}/rulesets/phases/{phase}/entrypoint"
                )))
                .respond_with(
                    ResponseTemplate::new(status).set_body_json(
                        json!({"success": status == 200, "result": {"rules": rules}}),
                    ),
                ),
        );
    }
    let vars = json!({
        "_cf_api": server.url(),
        "_cf": {"api_token": TOKEN},
        "_zone_id": ZONE,
        "cloudflare_app_host": host,
    });
    let run = run(&CHECKS, vars, &[], &["-vvv"]);
    let requests = server.requests();
    assert_eq!(requests.len(), 2, "{}", run.out);
    for request in &requests {
        assert_eq!(
            request.headers.get("authorization").unwrap(),
            &format!("Bearer {TOKEN}")
        );
    }
    seed::assert_never_printed(&run.out, &[("api_token", TOKEN)]);
    run
}

#[test]
fn no_rule_list_yet_and_the_own_rule_pass() {
    for (config, cache) in [
        ((404, &[][..]), (404, &[][..])),
        ((200, &[CONFIG.1][..]), (200, &[CACHE.1][..])),
    ] {
        let run = checks(config, cache, declared());
        assert!(run.success, "{}", run.out);
    }
}

#[test]
fn a_missing_right_is_named_and_the_other_is_not() {
    for (config, cache, named, other) in
        [(403, 404, CONFIG.2, CACHE.2), (404, 403, CACHE.2, CONFIG.2)]
    {
        let run = checks((config, &[]), (cache, &[]), declared());
        assert!(!run.success, "{}", run.out);
        // At -vvv the loop items print both rights, so read the assert's own sentence.
        let needs = |right: &str| format!("cloudflare_app_host needs: {right}.");
        assert!(run.out.contains(&needs(named)), "{named}: {}", run.out);
        assert!(!run.out.contains(&needs(other)), "{other}: {}", run.out);
    }
}

#[test]
fn a_list_that_is_not_the_app_hosts_alone_stops_the_run() {
    let mixed: &[&str] = &[CONFIG.1, "made-in-the-dashboard"];
    // An empty list stops a declared run too: Cloudflare accepts no second one. The mixed list
    // also stops a run without a declaration, which would delete it.
    for (refs, host) in [
        (mixed, declared()),
        (&["made-in-the-dashboard"][..], declared()),
        (&[][..], declared()),
        (mixed, json!({})),
    ] {
        let run = checks((200, refs), (404, &[]), host);
        assert!(!run.success, "{refs:?}: {}", run.out);
        let named = format!("The zone's rule list in {} is not", CONFIG.0);
        assert!(run.out.contains(&named), "{refs:?}: {}", run.out);
    }
}

#[test]
fn without_an_app_host_other_lists_and_missing_rights_pass() {
    for (config, cache) in [
        ((403, &[][..]), (403, &[][..])),
        ((200, &["made-in-the-dashboard"][..]), (200, &[][..])),
        ((200, &[CONFIG.1][..]), (200, &[CACHE.1][..])),
    ] {
        let run = checks(config, cache, json!({}));
        assert!(run.success, "{}", run.out);
    }
}

/// Runs the record read and its assert with the fake API answering these `(type, comment)` records.
fn records(live: &[(&str, Value)]) -> Run {
    let server = Server::start();
    let result: Vec<Value> = live
        .iter()
        .map(|(kind, comment)| json!({"type": kind, "comment": comment, "content": "192.0.2.77"}))
        .collect();
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(format!("/zones/{ZONE}/dns_records")))
            .and(matchers::query_param("name", "app.example.test"))
            .respond_with(
                ResponseTemplate::new(200)
                    .set_body_json(json!({"success": true, "result": result})),
            ),
    );
    let vars = json!({
        "_cf_api": server.url(),
        "_cf": {"api_token": TOKEN},
        "_zone_id": ZONE,
        "cloudflare_app_host": declared(),
    });
    let run = run(&RECORDS, vars, &[], &["-vvv"]);
    seed::assert_never_printed(
        &run.out,
        &[("api_token", TOKEN), ("record content", "192.0.2.77")],
    );
    run
}

#[test]
fn a_name_with_a_record_made_elsewhere_is_refused() {
    let own = PLAY["vars"]["_app_host_record_comment"].clone();
    for live in [&[][..], &[("A", own.clone()), ("TXT", json!(null))][..]] {
        let run = records(live);
        assert!(run.success, "{live:?}: {}", run.out);
    }
    for kind in ["A", "AAAA", "CNAME"] {
        let run = records(&[("A", own.clone()), (kind, json!(null))]);
        assert!(!run.success, "{kind}: {}", run.out);
        let named = format!("a record this code did not create ({kind})");
        assert!(run.out.contains(&named), "{kind}: {}", run.out);
    }
}

/// A refusal must leave no generated file behind, so the asserts come before both writes.
#[test]
fn everything_is_checked_before_anything_is_written() {
    let order = [
        CHECKS[0],
        CHECKS[1],
        CHECKS[2],
        RECORDS[0],
        RECORDS[1],
        "Write the generated mail imports file",
        "Write the R2 backend config",
    ]
    .map(position);
    assert!(order.is_sorted(), "{order:?}");
}

/// The rule references and the record comment the playbook accepts as its own are the ones
/// app-host.tf writes.
#[test]
fn the_playbook_knows_the_rules_by_the_names_tofu_gives_them() {
    let app_host_tf = text::read("platform/infra/cloudflare/app-host.tf");
    let comment = PLAY["vars"]["_app_host_record_comment"].as_str().unwrap();
    assert!(app_host_tf.contains(&format!("comment = \"{comment}\"")));
    for (phase, reference, right) in [CONFIG, CACHE] {
        let entry = json!({"phase": phase, "ref": reference, "right": right});
        let phases = PLAY["vars"]["_app_host_phases"].as_array().unwrap();
        assert!(phases.contains(&entry), "{entry}");
        let resource = app_host_tf
            .split("\nresource ")
            .find(|r| r.contains(&format!("phase       = \"{phase}\"")))
            .unwrap_or_else(|| panic!("no ruleset for {phase}"));
        assert_eq!(resource.matches(" ref ").count(), 1, "{resource}");
        assert!(resource.contains(&format!("\"{reference}\"")), "{resource}");
    }
}
