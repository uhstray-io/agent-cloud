//! The playbook tier of the app host: the `cloudflare_app_host` tasks of
//! `apply-cloudflare-tofu.yml` run through ansible-playbook, lifted by name with the play's vars.
//!
//! A declared app host reaches tofu as one variable, an undeclared one leaves the tofu environment
//! as it was. The declaration is refused as an extra var and with a missing or
//! unknown key. The two rule lists are read from a fake Cloudflare API (`http::Server`): a 403 names
//! that token right only, and a list passes only when it does not exist or holds the app host's rule
//! alone. A name with a record made elsewhere is refused. Without a declaration nothing is read.

use crate::cloudflare_health_playbook::{
    PLAY, Run, TOKEN, ZONE, position, run, shapes, task, tofu_env,
};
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

const CERTIFICATE_RIGHT: &str = "Zone > SSL and Certificates > Edit";

const REFUSE_EXTRA_VAR: &str = "Refuse the app host as an extra var";
const REQUIRE_SHAPE: &str = "Require the app host to be a mapping with its keys";
const CHECKS: [&str; 3] = [
    "Read the zone's rules in the app host's phases",
    "Require the token rights of the app host",
    "Refuse a rule list that is not the app host's alone",
];
const CERTIFICATE: &str = "Read the zone's origin certificates";
const SHOW_CERTIFICATE: [&str; 2] = [
    "Take the app host's certificate out of the last plan",
    "Show the app host's certificate",
];
const RECORDS: [&str; 2] = [
    "Read the address records the app host's name already has",
    "Refuse a name that another record already uses",
];
/// Every read and refusal that needs the API, in the order they run.
const BEFORE_WRITES: [&str; 6] = [
    CHECKS[0],
    CERTIFICATE,
    CHECKS[1],
    CHECKS[2],
    RECORDS[0],
    RECORDS[1],
];

fn declared() -> Value {
    json!({
        "hostname": "app.example.test", "address": "203.0.113.9", "unfiltered_paths": ["/api/"],
    })
}

fn with_every_option() -> Value {
    let mut host = declared();
    host["assistant_paths"] = json!(["/mcp"]);
    host["certificate_request"] = json!("-----BEGIN CERTIFICATE REQUEST-----\n");
    host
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
    let out = shapes(&[
        declared(),
        with_every_option(),
        without_paths,
        json!({}),
        json!(null),
    ]);
    assert!(!out.contains("fatal:"), "{out}");
    let mut no_address = declared();
    no_address.as_object_mut().unwrap().remove("address");
    let mut unknown = declared();
    unknown["port"] = json!(443);
    let mut empty_request = declared();
    empty_request["certificate_request"] = json!("");
    // `false` and `[]` are no way to say "no app host": that would remove a live one.
    let bad = [
        no_address,
        unknown,
        empty_request,
        json!("app.example.test"),
        json!(false),
        json!([]),
    ];
    let out = shapes(&bad);
    let refusal = "\"msg\": \"cloudflare_app_host must be a mapping with the keys";
    assert_eq!(out.matches(refusal).count(), bad.len(), "{out}");
}

/// Runs the read and its two asserts with the fake API answering `(status, rule refs)` for the
/// config phase and the cache phase. The run is at `-vvv`, where Ansible prints the headers of a
/// request whose task is not `no_log`.
fn checks(config: (u16, &[&str]), cache: (u16, &[&str])) -> Run {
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
        "cloudflare_app_host": declared(),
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
        let run = checks(config, cache);
        assert!(run.success, "{}", run.out);
    }
}

#[test]
fn a_missing_right_is_named_and_the_other_is_not() {
    for (config, cache, named, other) in
        [(403, 404, CONFIG.2, CACHE.2), (404, 403, CACHE.2, CONFIG.2)]
    {
        let run = checks((config, &[]), (cache, &[]));
        assert!(!run.success, "{}", run.out);
        // At -vvv the loop items print both rights, so read the assert's own sentence.
        let needs = |right: &str| format!("cloudflare_app_host needs: {right}.");
        assert!(run.out.contains(&needs(named)), "{named}: {}", run.out);
        assert!(!run.out.contains(&needs(other)), "{other}: {}", run.out);
    }
}

#[test]
fn a_list_that_is_not_the_app_hosts_alone_stops_the_run() {
    // An empty list too: Cloudflare accepts no second one.
    for refs in [
        &[CONFIG.1, "made-in-the-dashboard"][..],
        &["made-in-the-dashboard"][..],
        &[][..],
    ] {
        let run = checks((200, refs), (404, &[]));
        assert!(!run.success, "{refs:?}: {}", run.out);
        let named = format!("The zone's rule list in {} is not", CONFIG.0);
        assert!(run.out.contains(&named), "{refs:?}: {}", run.out);
    }
}

#[test]
fn without_an_app_host_nothing_is_read() {
    let server = Server::start();
    let vars = json!({"_cf_api": server.url(), "_cf": {"api_token": TOKEN}, "_zone_id": ZONE});
    let names = [&BEFORE_WRITES[..], &SHOW_CERTIFICATE].concat();
    let run = run(&names, vars, &[], &[]);
    assert!(run.success, "{}", run.out);
    assert!(server.requests().is_empty(), "{}", run.out);
}

/// Cloudflare answers a token without the right with 403, or with 400 and an authentication error.
#[test]
fn a_certificate_request_needs_a_third_right() {
    for (status, passes) in [(200, true), (403, false), (400, false)] {
        let server = Server::start();
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path("/certificates"))
                .and(matchers::query_param("zone_id", ZONE))
                .respond_with(ResponseTemplate::new(status).set_body_json(json!({"result": []}))),
        );
        let vars = json!({
            "_cf_api": server.url(),
            "_cf": {"api_token": TOKEN},
            "_zone_id": ZONE,
            "_app_host_rules_read": {"results": []},
            "cloudflare_app_host": with_every_option(),
        });
        let run = run(&[CERTIFICATE, CHECKS[1]], vars, &[], &["-vvv"]);
        assert_eq!(server.requests().len(), 1, "{}", run.out);
        assert_eq!(run.success, passes, "{status}: {}", run.out);
        let needs = format!("cloudflare_app_host needs: {CERTIFICATE_RIGHT}.");
        assert_eq!(run.out.contains(&needs), !passes, "{status}: {}", run.out);
        seed::assert_never_printed(&run.out, &[("api_token", TOKEN)]);
    }
}

/// The certificate is shown from the plan after the apply, else from the first plan. Nothing else of
/// a plan is: it holds the server's address. The cases run in one play, each over the last one's fact.
#[test]
fn the_certificate_is_shown_and_nothing_else_of_the_plan() {
    let plan = |certificate: Value| {
        let resources = json!([{"address": "cloudflare_dns_record.app_host[0]", "values": {"content": "192.0.2.77"}}]);
        // tofu leaves the value out while it is unknown.
        let stdout = json!({"planned_values": {
            "outputs": {"app_host_certificate": certificate},
            "root_module": {"resources": resources},
        }});
        json!({"rc": 0, "stdout": stdout.to_string()})
    };
    let issued =
        |name: &str| plan(json!({"sensitive": false, "value": format!("first\n{name}\n")}));
    let unknown = plan(json!({"sensitive": false}));
    let skipped = json!({"skipped": true});
    let cases: Vec<Value> = [
        (unknown.clone(), issued("after-the-apply")),
        (issued("from-the-plan"), skipped.clone()),
        (unknown, skipped.clone()),
        (skipped.clone(), skipped),
    ]
    .iter()
    .flat_map(|(first, after_apply)| {
        SHOW_CERTIFICATE.map(|name| {
            let mut copy = task(name);
            copy["vars"]["_tf_show_plan"] = first.clone();
            copy["vars"]["_tf_show_verify"] = after_apply.clone();
            copy
        })
    })
    .collect();
    let vars = json!({"cloudflare_app_host": with_every_option()});
    let run = run(&[], vars, &cases, &["-vvv"]);
    assert!(run.success, "{}", run.out);
    for (shown, times) in [
        ("\"after-the-apply\"", 1),
        ("\"from-the-plan\"", 1),
        ("\"msg\": \"Not issued yet", 2),
    ] {
        assert_eq!(
            run.out.matches(shown).count(),
            times,
            "{shown}: {}",
            run.out
        );
    }
    seed::assert_never_printed(&run.out, &[("address", "192.0.2.77")]);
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
    let writes = [
        "Write the generated mail imports file",
        "Write the R2 backend config",
    ];
    let order: Vec<usize> = BEFORE_WRITES
        .into_iter()
        .chain(writes)
        .map(position)
        .collect();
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

/// The playbook reads the certificate from a tofu output, and the name goes live only with it. No CI
/// job runs `tofu test`, so the two settings a plan does not show are read from the text here.
#[test]
fn the_certificate_is_the_output_the_playbook_reads_and_comes_before_the_record() {
    let app_host_tf = text::read("platform/infra/cloudflare/app-host.tf");
    assert!(app_host_tf.contains("\noutput \"app_host_certificate\" {"));
    let resource = |head: &str| {
        app_host_tf
            .split("\nresource ")
            .find(|r| r.starts_with(head))
            .unwrap_or_else(|| panic!("{head}"))
    };
    let certificate = resource("\"cloudflare_origin_ca_certificate\" \"app_host\" {");
    assert!(certificate.contains("create_before_destroy = true"));
    let record = resource("\"cloudflare_dns_record\" \"app_host\" {");
    let (_, after) = record.split_once("depends_on = [").unwrap();
    assert!(after.contains("cloudflare_origin_ca_certificate.app_host,"));
}
