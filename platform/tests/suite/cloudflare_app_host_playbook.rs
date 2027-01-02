//! The playbook tier of the app host: the `cloudflare_app_host` tasks of
//! `apply-cloudflare-tofu.yml` run through ansible-playbook, lifted by name with the play's vars.
//!
//! A declared app host reaches tofu as one variable, an undeclared one leaves the tofu environment
//! as it was. The declaration is refused as an extra var and with a missing or
//! unknown key. The two rule lists are read from a fake Cloudflare API (`http::Server`): a 403 names
//! that token right only, and a list passes only when it does not exist or holds the app host's rule
//! alone. Without a declaration only a list that mixes that rule with others stops the run. A name
//! with a record made elsewhere is refused.

use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{playbook, process, text};
use serde_json::{Value, json};
use std::sync::LazyLock;
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/apply-cloudflare-tofu.yml";
const TOKEN: &str = "fake-bearer-7c7c7c";
const ZONE: &str = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeee05";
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
const BUILD_ENV: &str = "Build the tofu environment";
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

static PLAY: LazyLock<Value> = LazyLock::new(|| playbook::plays(PLAYBOOK).remove(0));

fn position(name: &str) -> usize {
    PLAY["tasks"]
        .as_array()
        .unwrap()
        .iter()
        .position(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name}"))
}

fn task(name: &str) -> Value {
    PLAY["tasks"][position(name)].clone()
}

struct Run {
    success: bool,
    out: String,
}

/// Runs `tasks` with the play's own vars under `vars`.
fn run(tasks: &[Value], vars: Value, args: &[&str]) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut play_vars = PLAY["vars"].clone();
    for (key, value) in vars.as_object().unwrap() {
        play_vars[key] = value.clone();
    }
    let play = json!([{
        "hosts": "localhost", "connection": "local", "gather_facts": false,
        "vars": play_vars, "tasks": tasks,
    }]);
    let path = playbook::write(tmp.path(), "p.yml", &play);
    let mut cmd = process::ansible_playbook(tmp.path(), "localhost,", &path.display().to_string());
    // ansible-core 2.21 leaves a module's arguments out of its result unless this is set, and a
    // token printed by a task without `no_log` would then not show here.
    cmd.env("ANSIBLE_INJECT_INVOCATION", "true");
    cmd.args(args);
    let output = process::run(&mut cmd);
    Run {
        success: output.status.success(),
        out: process::output_text(&output),
    }
}

/// Runs "Build the tofu environment" and returns the `TF_VAR_app_host` it set, if any.
fn app_host_var(extra: Value) -> Option<Value> {
    let out_dir = TempDir::new().unwrap();
    let dest = out_dir.path().join("env.json");
    let mut vars = json!({
        "_cf": {"api_token": TOKEN, "r2_access_key_id": "k", "r2_secret_access_key": "s"},
        "_zone_id": ZONE,
        "_caddy_ip": "203.0.113.7",
    });
    for (key, value) in extra.as_object().unwrap() {
        vars[key] = value.clone();
    }
    let save = json!({
        "name": "Harness: save the environment",
        "ansible.builtin.copy": {"dest": dest, "content": "{{ _tf_env | to_json }}", "mode": "0600"},
    });
    let run = run(&[task(BUILD_ENV), save], vars, &[]);
    assert!(run.success, "{}", run.out);
    let env: Value = serde_json::from_str(&std::fs::read_to_string(dest).unwrap()).unwrap();
    env.get("TF_VAR_app_host")
        .map(|v| serde_json::from_str(v.as_str().unwrap()).unwrap())
}

#[test]
fn only_a_declared_app_host_reaches_tofu() {
    let set = app_host_var(json!({"cloudflare_app_host": declared()}));
    assert_eq!(set, Some(declared()));
    assert_eq!(app_host_var(json!({})), None);
}

#[test]
fn the_app_host_is_refused_as_an_extra_var() {
    let extra = json!({"cloudflare_app_host": declared()}).to_string();
    let refused = run(&[task(REFUSE_EXTRA_VAR)], json!({}), &["-e", &extra]);
    assert!(!refused.success, "{}", refused.out);
    assert!(
        refused.out.contains("declared in inventory only"),
        "{}",
        refused.out
    );
    let inventory = json!({"cloudflare_app_host": declared()});
    let accepted = run(&[task(REFUSE_EXTRA_VAR)], inventory, &[]);
    assert!(accepted.success, "{}", accepted.out);
}

#[test]
fn the_app_host_needs_its_name_and_address_and_nothing_unknown() {
    // The assert once per value, one ansible-playbook run for the good values and one for the bad.
    let shapes = |hosts: &[Value]| {
        let copies: Vec<Value> = hosts
            .iter()
            .map(|host| {
                let mut copy = task(REQUIRE_SHAPE);
                copy["vars"] = json!({"cloudflare_app_host": host});
                copy["ignore_errors"] = json!(true);
                copy
            })
            .collect();
        let shaped = run(&copies, json!({}), &[]);
        assert!(shaped.success, "{}", shaped.out);
        shaped.out
    };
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
                .respond_with(ResponseTemplate::new(status).set_body_json(
                    json!({"success": status == 200, "result": {"rules": rules}}),
                )),
        );
    }
    let vars = json!({
        "_cf_api": server.url(),
        "_cf": {"api_token": TOKEN},
        "_zone_id": ZONE,
        "cloudflare_app_host": host,
    });
    let run = run(&CHECKS.map(task), vars, &["-vvv"]);
    let requests = server.requests();
    assert_eq!(requests.len(), 2, "{}", run.out);
    for request in &requests {
        assert_eq!(
            request.headers.get("authorization").unwrap(),
            &format!("Bearer {TOKEN}")
        );
    }
    assert!(
        !run.out.contains(TOKEN),
        "the token is in the output: {}",
        run.out
    );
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
    for (config, cache, named, other) in [
        (403, 404, CONFIG.2, CACHE.2),
        (404, 403, CACHE.2, CONFIG.2),
    ] {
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
    let run = run(&RECORDS.map(task), vars, &["-vvv"]);
    for private in [TOKEN, "192.0.2.77"] {
        assert!(!run.out.contains(private), "{private}: {}", run.out);
    }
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
    let checked = position(CHECKS[2]);
    assert!(position(CHECKS[0]) < position(CHECKS[1]) && position(CHECKS[1]) < checked);
    assert!(checked < position(RECORDS[0]) && position(RECORDS[0]) < position(RECORDS[1]));
    assert!(position(RECORDS[1]) < position("Write the generated mail imports file"));
    assert!(position(RECORDS[1]) < position("Write the R2 backend config"));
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
