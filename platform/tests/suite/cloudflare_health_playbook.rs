//! The playbook tier of the public address health check (AC-1829): the health check tasks of
//! `apply-cloudflare-tofu.yml` run through ansible-playbook, lifted by name with the play's vars.
//!
//! A declared check reaches tofu as two variables, an undeclared one leaves the tofu environment as
//! it was. The declaration is refused as an extra var and unless it has exactly its four keys. The
//! two reads of the token's rights run against a fake Cloudflare API (`http::Server`): a 403 fails
//! the run and names that right only, and the token never reaches the output.

use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{playbook, process, text};
use serde_json::{Value, json};
use std::sync::LazyLock;
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/apply-cloudflare-tofu.yml";
pub(crate) const TOKEN: &str = "fake-bearer-7c7c7c";
pub(crate) const ZONE: &str = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeee05";
const ACCOUNT: &str = "cccccccccccccccccccccccccccccc03";
const ZONE_RIGHT: &str = "Zone > Health Checks > Edit";
const ACCOUNT_RIGHT: &str = "Account > Notifications > Edit";

const REFUSE_EXTRA_VAR: &str = "Refuse the health check as an extra var";
const REQUIRE_SHAPE: &str = "Require the health check to be a mapping with its four keys";
const BUILD_ENV: &str = "Build the tofu environment";
const RIGHTS: [&str; 3] = [
    "Read the zone's health checks",
    "Read the account's notification policies",
    "Require the token rights of the health check",
];

fn declared() -> Value {
    json!({
        "hostname": "api.example.test", "path": "/v1/models", "expected_codes": ["401"],
        "notify_email": "ops@example.test",
    })
}

pub(crate) static PLAY: LazyLock<Value> = LazyLock::new(|| playbook::plays(PLAYBOOK).remove(0));

fn tasks() -> &'static [Value] {
    PLAY["tasks"].as_array().unwrap()
}

pub(crate) fn position(name: &str) -> usize {
    tasks()
        .iter()
        .position(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name}"))
}

pub(crate) fn task(name: &str) -> Value {
    tasks()[position(name)].clone()
}

pub(crate) struct Run {
    pub(crate) success: bool,
    pub(crate) out: String,
}

/// Runs the named tasks, then `after`, with the play's own vars under `vars`. Shared, like the items
/// above and `tofu_env` and `shapes` below, with `cloudflare_app_host_playbook`.
pub(crate) fn run(names: &[&str], vars: Value, after: &[Value], args: &[&str]) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut lifted: Vec<Value> = names.iter().map(|n| task(n)).collect();
    lifted.extend_from_slice(after);
    let mut play_vars = PLAY["vars"].clone();
    for (key, value) in vars.as_object().unwrap() {
        play_vars[key] = value.clone();
    }
    let play = json!([{
        "hosts": "localhost", "connection": "local", "gather_facts": false,
        "vars": play_vars, "tasks": lifted,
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

/// Runs "Build the tofu environment" and returns the `_tf_env` it set.
pub(crate) fn tofu_env(extra: Value) -> Value {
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
    let run = run(&[BUILD_ENV], vars, &[save], &[]);
    assert!(run.success, "{}", run.out);
    serde_json::from_str(&std::fs::read_to_string(dest).unwrap()).unwrap()
}

fn keys(env: &Value) -> Vec<&str> {
    let mut keys: Vec<&str> = env
        .as_object()
        .unwrap()
        .keys()
        .map(String::as_str)
        .collect();
    keys.sort_unstable();
    keys
}

#[test]
fn a_declared_check_reaches_tofu_with_the_account_id() {
    let env = tofu_env(json!({
        "cloudflare_health_check": declared(),
        "_cf_zone": {"json": {"result": [{"id": ZONE, "account": {"id": ACCOUNT}}]}},
    }));
    let check: Value =
        serde_json::from_str(env["TF_VAR_public_health_check"].as_str().unwrap()).unwrap();
    assert_eq!(check, declared());
    assert_eq!(env["TF_VAR_account_id"], ACCOUNT);
    assert_eq!(keys(&env).len(), 7);
}

/// `_cf_zone` stays undefined here, so the account id must not be read either.
#[test]
fn without_a_check_the_tofu_environment_is_unchanged() {
    assert_eq!(
        keys(&tofu_env(json!({}))),
        [
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "CLOUDFLARE_API_TOKEN",
            "TF_VAR_caddy_origin_ip",
            "TF_VAR_zone_id",
        ]
    );
}

#[test]
fn the_check_is_refused_as_an_extra_var() {
    let extra = json!({"cloudflare_health_check": declared()}).to_string();
    let refused = run(&[REFUSE_EXTRA_VAR], json!({}), &[], &["-e", &extra]);
    assert!(!refused.success, "{}", refused.out);
    assert!(
        refused.out.contains("declared in inventory only"),
        "{}",
        refused.out
    );
    let inventory = json!({"cloudflare_health_check": declared()});
    let accepted = run(&[REFUSE_EXTRA_VAR], inventory, &[], &[]);
    assert!(accepted.success, "{}", accepted.out);
}

/// Runs the assert `name` once per value of the inventory variable `var`, all in one
/// ansible-playbook run, and returns the output. A refused value shows there as `fatal:`.
pub(crate) fn shapes(name: &str, var: &str, values: &[Value]) -> String {
    let copies: Vec<Value> = values
        .iter()
        .map(|value| {
            let mut copy = task(name);
            copy["vars"] = json!({(var): value});
            copy["ignore_errors"] = json!(true);
            copy
        })
        .collect();
    let shaped = run(&[], json!({}), &copies, &[]);
    assert!(shaped.success, "{}", shaped.out);
    shaped.out
}

#[test]
fn the_check_needs_exactly_its_four_keys() {
    let shapes = |checks: &[Value]| shapes(REQUIRE_SHAPE, "cloudflare_health_check", checks);
    let out = shapes(&[declared(), json!({}), json!(null)]);
    assert!(!out.contains("fatal:"), "{out}");
    let mut missing = declared();
    missing.as_object_mut().unwrap().remove("notify_email");
    let mut fifth = declared();
    fifth["interval"] = json!(60);
    let out = shapes(&[missing, fifth, json!("api.example.test")]);
    let refusal = "\"msg\": \"cloudflare_health_check must be a mapping with exactly the keys";
    assert_eq!(out.matches(refusal).count(), 3, "{out}");
}

/// Runs the two reads and their assert, with the fake API answering these two statuses. The run is
/// at `-vvv`, where Ansible prints the headers of a request whose task is not `no_log`.
fn rights(zone_status: u16, account_status: u16) -> Run {
    let server = Server::start();
    for (path, status) in [
        (format!("/zones/{ZONE}/healthchecks"), zone_status),
        (
            format!("/accounts/{ACCOUNT}/alerting/v3/policies"),
            account_status,
        ),
    ] {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(path))
                .respond_with(
                    ResponseTemplate::new(status)
                        .set_body_json(json!({"success": status == 200, "result": []})),
                ),
        );
    }
    let vars = json!({
        "_cf_api": server.url(),
        "_cf": {"api_token": TOKEN},
        "_zone_id": ZONE,
        "_cf_zone": {"json": {"result": [{"id": ZONE, "account": {"id": ACCOUNT}}]}},
        "cloudflare_health_check": declared(),
    });
    let run = run(&RIGHTS, vars, &[], &["-vvv"]);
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
fn a_token_with_both_rights_passes() {
    let run = rights(200, 200);
    assert!(run.success, "{}", run.out);
}

#[test]
fn a_missing_right_is_named_and_the_other_is_not() {
    for (zone, account, named, other) in [
        (403, 200, ZONE_RIGHT, ACCOUNT_RIGHT),
        (200, 403, ACCOUNT_RIGHT, ZONE_RIGHT),
    ] {
        let run = rights(zone, account);
        assert!(!run.success, "{}", run.out);
        assert!(run.out.contains(named), "{named}: {}", run.out);
        assert!(!run.out.contains(other), "{other}: {}", run.out);
    }
}

/// Provider 5.21.1 plans port 80 for an HTTPS check that names no port, and Cloudflare would then
/// report a healthy address as down.
#[test]
fn the_https_check_names_port_443() {
    let health_tf = "platform/infra/cloudflare/health.tf";
    text::assert_line(
        health_tf,
        r#"^[[:space:]]*type[[:space:]]*=[[:space:]]*"HTTPS"[[:space:]]*$"#,
    );
    text::assert_line(
        health_tf,
        r"^[[:space:]]*port[[:space:]]*=[[:space:]]*443[[:space:]]*$",
    );
}

/// The setting that keeps a region Cloudflare fills in out of every later plan (`docs/LESSONS.md` L-090).
#[test]
fn the_health_check_ignores_the_region_cloudflare_picks() {
    let health_tf = text::read("platform/infra/cloudflare/health.tf");
    let comment = regex::Regex::new(r"(?s)/\*.*?(\*/|\z)|#[^\n]*").unwrap();
    let health_tf = comment.replace_all(&health_tf, "");
    let check = health_tf
        .split("resource \"cloudflare_healthcheck\" \"public\" {")
        .nth(1)
        .and_then(|rest| rest.split("\n}\n").next())
        .expect("the health check");
    assert!(
        text::any_line(check, r"^[[:space:]]*ignore_changes = \[check_regions\]$"),
        "{check}"
    );
}

/// `_cf_zone` stays undefined: an undeclared check asks for no right and reads no account id.
#[test]
fn without_a_check_no_right_is_read() {
    let server = Server::start();
    let vars = json!({"_cf_api": server.url(), "_cf": {"api_token": TOKEN}, "_zone_id": ZONE});
    let run = run(&RIGHTS, vars, &[], &[]);
    assert!(run.success, "{}", run.out);
    assert!(server.requests().is_empty(), "{}", run.out);
}

/// A refused token must leave no generated file behind, so the assert comes before both writes.
#[test]
fn the_rights_are_checked_before_anything_is_written() {
    let checked = position(RIGHTS[2]);
    assert!(position(RIGHTS[0]) < checked && position(RIGHTS[1]) < checked);
    assert!(checked < position("Write the generated mail imports file"));
    assert!(checked < position("Write the R2 backend config"));
}
