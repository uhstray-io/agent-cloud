//! The playbook tier of `platform/playbooks/converge-proxmox-notification-webhook.yml` (AC-1150).
//!
//! - The declaration is refused before any request when it is malformed: a non-mapping, a missing or extra key, and
//!   the ports 4317 and 4318. The declaration sent as an extra var is refused in every templated spelling of a forgery.
//! - A dry run sends only GET requests, prints both plans and a 64-character sha256, and writes nothing.
//! - A real run with the matching sha256 POSTs the absent webhook endpoint, then the absent matcher, and reads both
//!   back. The matcher carries match-field exact:type=vzdump and mode all, and no match-severity. An update PUTs only
//!   the differing settings. A converged pair sends no write and needs no sha256.
//! - A notification target with the endpoint's name and another type is refused before any write.
//! - A real run is refused before any write without Mapping.Modify on /mapping/notifications, or without either
//!   Sys.AccessNetwork or Sys.Audit with Sys.Modify on /. Sys.AccessNetwork alone on / is enough.
//! - A wrong non-empty confirm_apply is refused with no write. Check mode with the right sha256 writes nothing. A
//!   read-back that differs fails and names the setting.
//! - The play imports the extra-var guard first and the reviewed-checkout gate second, and sends no DELETE.
//!
//! Each behavioural test runs the play through ansible-playbook on localhost against a fake Proxmox API
//! (`http::Server`). The credentials come from a fake `_pve_data`, and the HTTPS and transport checks are replaced, the
//! same as the metric server tier does. The stub run proves the Jinja and the requests this play makes, not privilege:
//! the fake API grants whatever a test sets (L-021). Fixtures send no real credential: the token and the secret are
//! sentinels.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, seed, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-notification-webhook.yml";
const TOKEN_ID: &str = "t@pve!x";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const EP: &str = "o11y-webhook";
const MATCHER: &str = "o11y-vzdump";
const SERVER: &str = "o11y-otlp-http.example.internal";
const PORT: i64 = 4320;
const VERSION: &str = "/api2/json/version";
const TARGETS: &str = "/api2/json/cluster/notifications/targets";
const EP_LIST: &str = "/api2/json/cluster/notifications/endpoints/webhook";
const EP_ENTRY: &str = "/api2/json/cluster/notifications/endpoints/webhook/o11y-webhook";
const M_LIST: &str = "/api2/json/cluster/notifications/matchers";
const M_ENTRY: &str = "/api2/json/cluster/notifications/matchers/o11y-vzdump";
const PERMISSIONS: &str = "/api2/json/access/permissions";
const MAPPING: &str = "/mapping/notifications";
const COMMENT: &str = "Managed by platform/playbooks/converge-proxmox-notification-webhook.yml";
const REFUSAL_TASK: &str = "Refuse the notification webhook declaration as an extra var";

fn declared() -> Value {
    json!({"endpoint": EP, "matcher": MATCHER, "server": SERVER, "port": PORT})
}

/// Standard base64 with padding, the encoding of Ansible's b64encode filter (the suite has no base64 crate).
fn b64(bytes: &[u8]) -> String {
    const ALPHABET: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for chunk in bytes.chunks(3) {
        let n = chunk
            .iter()
            .enumerate()
            .fold(0u32, |acc, (i, b)| acc | (u32::from(*b) << (16 - 8 * i)));
        for i in 0..4 {
            if i <= chunk.len() {
                out.push(char::from(ALPHABET[((n >> (18 - 6 * i)) & 63) as usize]));
            } else {
                out.push('=');
            }
        }
    }
    out
}

/// The endpoint as Proxmox stores it, every compared setting equal to the declaration. Proxmox's webhook GET returns
/// header (a list) and body, so both are stored; the body is the play's _body_template without its raw markers.
fn matching_endpoint() -> Value {
    let template = webhook_play_plain()["vars"]["_body_template"]
        .as_str()
        .expect("_body_template")
        .replace("{% raw %}", "")
        .replace("{% endraw %}", "");
    json!({"name": EP, "url": format!("https://{SERVER}:{PORT}/v1/logs"), "method": "post",
           "header": [format!("name=Content-Type,value={}", b64(b"application/json"))],
           "body": b64(template.as_bytes()), "disable": 0, "comment": COMMENT})
}

/// The matcher as Proxmox stores it, with its list settings as lists.
fn matching_matcher() -> Value {
    json!({"name": MATCHER, "match-field": ["exact:type=vzdump"], "mode": "all", "target": [EP],
           "disable": 0, "comment": COMMENT})
}

fn webhook_play_plain() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the notification webhook play")
}

fn task(play: &Value, name: &str) -> Value {
    play["tasks"]
        .as_array()
        .expect("tasks")
        .iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name:?}"))
        .clone()
}

/// The play for a fake API at `url`, with the OpenBao read and the transport and HTTPS asserts replaced.
fn webhook_play(url: &str) -> Value {
    let mut play = webhook_play_plain();
    for task in play["tasks"].as_array_mut().expect("tasks") {
        let name = task["name"].as_str().unwrap_or_default().to_owned();
        match name.as_str() {
            "Read Proxmox API credentials from OpenBao" => {
                *task = json!({"name": name, "ansible.builtin.set_fact": {"_pve_data": {
                    "url": url, "token_id": TOKEN_ID, "api_token": SECRET}}, "no_log": true});
            }
            "Refuse public cleartext OpenBao transport" | "Require Proxmox API over HTTPS" => {
                *task = json!({"name": name, "ansible.builtin.meta": "noop"});
            }
            _ => {}
        }
    }
    play
}

fn single(tasks: Vec<Value>) -> Value {
    json!({"hosts": "localhost", "gather_facts": false, "connection": "local", "tasks": tasks})
}

struct Run {
    ok: bool,
    out: String,
}

fn run(play: Value, host_vars: Value, extra: Option<String>, check: bool) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": vars}}}),
    );
    let path = playbook::write(tmp.path(), "play.json", &json!([play]));
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if let Some(extra) = extra {
        cmd.arg("-e").arg(extra);
    }
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

fn reply(method: &str, path: &str, status: u16, body: Value) -> Mock {
    Mock::given(matchers::method(method))
        .and(matchers::path(path))
        .respond_with(seed::reply(status, &body))
}

/// What the fake Proxmox answers for one run.
struct Api {
    /// The data of GET /cluster/notifications/targets.
    targets: Value,
    /// The stored endpoint before any write, when one exists.
    endpoint_before: Option<Value>,
    /// The stored matcher before any write, when one exists.
    matcher_before: Option<Value>,
    endpoint_after: Value,
    matcher_after: Value,
    /// The token's privileges on / and on /mapping/notifications.
    root: Value,
    mapping: Value,
}

/// Both objects absent, a token holding every privilege, and read-backs equal to the declaration.
fn api_absent() -> Api {
    Api {
        targets: json!([]),
        endpoint_before: None,
        matcher_before: None,
        endpoint_after: matching_endpoint(),
        matcher_after: matching_matcher(),
        root: json!({"Sys.Audit": 1, "Sys.Modify": 1}),
        mapping: json!({"Mapping.Modify": 1}),
    }
}

/// Both objects stored as `endpoint` and `matcher`.
fn api_stored(endpoint: Value, matcher: Value) -> Api {
    Api {
        targets: json!([{"name": EP, "type": "webhook"}]),
        endpoint_before: Some(endpoint),
        matcher_before: Some(matcher),
        ..api_absent()
    }
}

fn mount(server: &Server, api: &Api) {
    server.mount(reply(
        "GET",
        VERSION,
        200,
        json!({"data": {"version": "9.0", "release": "9.0", "repoid": "fake"}}),
    ));
    server.mount(reply(
        "GET",
        TARGETS,
        200,
        json!({"data": api.targets.clone()}),
    ));
    let matchers_list = if api.matcher_before.is_some() {
        json!([{"name": MATCHER}])
    } else {
        json!([])
    };
    server.mount(reply("GET", M_LIST, 200, json!({"data": matchers_list})));
    for (path, privileges) in [("/", &api.root), (MAPPING, &api.mapping)] {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(PERMISSIONS))
                .and(matchers::query_param("path", path))
                .respond_with(seed::reply(
                    200,
                    &json!({"data": {path: privileges.clone()}}),
                )),
        );
    }
    for (entry, before, after) in [
        (EP_ENTRY, &api.endpoint_before, &api.endpoint_after),
        (M_ENTRY, &api.matcher_before, &api.matcher_after),
    ] {
        if let Some(before) = before {
            server.mount(
                reply("GET", entry, 200, json!({"data": before.clone()}))
                    .up_to_n_times(1)
                    .with_priority(1),
            );
        }
        server.mount(reply("GET", entry, 200, json!({"data": after.clone()})));
        server.mount(reply("PUT", entry, 200, json!({"data": null})));
    }
    for list in [EP_LIST, M_LIST] {
        server.mount(reply("POST", list, 200, json!({"data": null})));
    }
}

fn converge(api: &Api, decl: Value, confirm: &str, check: bool) -> (Server, Run) {
    let server = Server::start();
    mount(&server, api);
    let out = run(
        webhook_play(&server.url()),
        json!({"proxmox_notification_webhook": decl, "confirm_apply": confirm}),
        None,
        check,
    );
    (server, out)
}

fn plan_sha(out: &str) -> String {
    out.split(|c: char| !c.is_ascii_hexdigit())
        .find(|w| w.len() == 64)
        .unwrap_or_else(|| panic!("no sha256 in the output: {out}"))
        .to_owned()
}

fn dry_sha(api: &Api) -> String {
    let (_server, out) = converge(api, declared(), "", false);
    assert!(out.ok, "{}", out.out);
    plan_sha(&out.out)
}

fn sent(server: &Server) -> Vec<String> {
    seed::recorded(server)
        .into_iter()
        .map(|(method, path)| format!("{method} {path}"))
        .collect()
}

fn writes(server: &Server) -> Vec<String> {
    sent(server)
        .into_iter()
        .filter(|r| {
            ["POST ", "PUT ", "DELETE "]
                .iter()
                .any(|m| r.starts_with(m))
        })
        .collect()
}

/// The form body of each POST or PUT, split on '&' and sorted, in arrival order.
fn write_fields(server: &Server) -> Vec<Vec<String>> {
    server
        .requests()
        .iter()
        .filter(|r| ["POST", "PUT"].contains(&r.method.as_str()))
        .map(|r| {
            let mut fields: Vec<String> = String::from_utf8_lossy(&r.body)
                .split('&')
                .map(str::to_owned)
                .collect();
            fields.sort();
            fields
        })
        .collect()
}

fn refused_before_any_write(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(writes(server).is_empty(), "{:?}", writes(server));
}

fn refused_declaration(decl: Value, part: &str) {
    let (server, out) = converge(&api_absent(), decl, "", false);
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(sent(&server).is_empty(), "{:?}", sent(&server));
}

#[test]
fn a_dry_run_sends_only_gets_and_prints_both_plans_and_a_sha256() {
    // Act
    let (server, out) = converge(&api_absent(), declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out
            .contains(&format!("Webhook endpoint {EP}: plan create")),
        "{}",
        out.out
    );
    assert!(
        out.out.contains(&format!("Matcher {MATCHER}: plan create")),
        "{}",
        out.out
    );
    assert_eq!(plan_sha(&out.out).len(), 64);
    assert!(
        sent(&server).iter().all(|r| r.starts_with("GET ")),
        "{:?}",
        sent(&server)
    );
    assert!(!out.out.contains(SECRET), "{}", out.out);
}

#[test]
fn a_real_run_creates_the_endpoint_then_the_matcher_and_reads_both_back() {
    // Arrange
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api_absent(), declared(), &sha, false);

    // Assert: the endpoint POST comes before the matcher POST, and both are read back after them.
    assert!(out.ok, "{}", out.out);
    assert_eq!(
        writes(&server),
        vec![format!("POST {EP_LIST}"), format!("POST {M_LIST}")]
    );
    let tail: Vec<String> = sent(&server).into_iter().rev().take(2).collect();
    assert_eq!(
        tail,
        vec![format!("GET {M_ENTRY}"), format!("GET {EP_ENTRY}")]
    );
    let fields = write_fields(&server);
    for field in [
        format!("name={EP}"),
        "method=post".to_owned(),
        "disable=0".to_owned(),
    ] {
        assert!(
            fields[0].contains(&field),
            "missing {field:?}: {:?}",
            fields[0]
        );
    }
    assert!(
        fields[0].iter().any(|f| f.starts_with("body=")),
        "{:?}",
        fields[0]
    );
    assert!(
        fields[0].iter().any(|f| f.starts_with("header=")),
        "{:?}",
        fields[0]
    );
    assert!(!out.out.contains(SECRET), "{}", out.out);
}

#[test]
fn the_created_matcher_matches_vzdump_with_mode_all_and_no_severity() {
    // Arrange
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api_absent(), declared(), &sha, false);

    // Assert: the second write is the matcher.
    assert!(out.ok, "{}", out.out);
    let matcher = &write_fields(&server)[1];
    for field in [
        format!("name={MATCHER}"),
        format!("target={EP}"),
        "mode=all".to_owned(),
        "match-field=exact%3Atype%3Dvzdump".to_owned(),
    ] {
        assert!(matcher.contains(&field), "missing {field:?}: {matcher:?}");
    }
    assert!(
        !matcher.iter().any(|f| f.starts_with("match-severity")),
        "{matcher:?}"
    );
}

#[test]
fn an_update_puts_only_the_settings_that_differ() {
    // Arrange: the stored matcher's mode differs; the endpoint matches.
    let mut matcher = matching_matcher();
    matcher["mode"] = json!("any");
    let api = api_stored(matching_endpoint(), matcher);
    let sha = dry_sha(&api);

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out
            .contains(&format!("Webhook endpoint {EP}: plan none")),
        "{}",
        out.out
    );
    assert!(
        out.out.contains(&format!("Matcher {MATCHER}: plan update")),
        "{}",
        out.out
    );
    assert_eq!(writes(&server), vec![format!("PUT {M_ENTRY}")]);
    assert_eq!(write_fields(&server), vec![vec!["mode=all".to_owned()]]);
}

#[test]
fn a_converged_pair_sends_no_write_and_needs_no_sha256() {
    // Act
    let (server, out) = converge(
        &api_stored(matching_endpoint(), matching_matcher()),
        declared(),
        "",
        false,
    );

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out
            .contains(&format!("Webhook endpoint {EP}: plan none")),
        "{}",
        out.out
    );
    assert!(
        out.out.contains(&format!("Matcher {MATCHER}: plan none")),
        "{}",
        out.out
    );
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn a_target_with_the_endpoint_name_and_another_type_is_refused_before_any_write() {
    // Arrange
    let mut api = api_absent();
    api.targets = json!([{"name": EP, "type": "gotify"}]);

    // Act
    let (server, out) = converge(&api, declared(), &"0".repeat(64), false);

    // Assert
    refused_before_any_write(&server, &out, "exists with type gotify, not webhook");
}

#[test]
fn a_real_run_without_mapping_modify_is_refused_before_any_write_and_names_it() {
    // Arrange
    let mut api = api_absent();
    api.mapping = json!({"Mapping.Audit": 1});
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    refused_before_any_write(&server, &out, "Mapping.Modify on /mapping/notifications");
}

#[test]
fn a_real_run_without_network_access_on_the_root_is_refused_before_any_write_and_names_it() {
    // Arrange: Sys.Audit without Sys.Modify, and no Sys.AccessNetwork.
    let mut api = api_absent();
    api.root = json!({"Sys.Audit": 1});
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "Sys.AccessNetwork on / (or Sys.Audit and Sys.Modify on /)",
    );
}

#[test]
fn sys_access_network_alone_on_the_root_is_enough_to_write() {
    // Arrange
    let mut api = api_absent();
    api.root = json!({"Sys.AccessNetwork": 0});
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert_eq!(writes(&server).len(), 2, "{:?}", writes(&server));
}

#[test]
fn a_dry_run_without_a_privilege_reports_it_and_does_not_fail() {
    // Arrange
    let mut api = api_absent();
    api.mapping = json!({});

    // Act
    let (server, out) = converge(&api, declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out.contains("The token lacks: Mapping.Modify"),
        "{}",
        out.out
    );
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn a_wrong_nonempty_confirm_apply_is_refused_with_no_write() {
    // Act
    let (server, out) = converge(&api_absent(), declared(), &"0".repeat(64), false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "confirm_apply is not the sha256 this plan prints",
    );
}

#[test]
fn check_mode_with_the_right_sha256_writes_nothing() {
    // Arrange
    let sha = dry_sha(&api_absent());

    // Act
    let (server, out) = converge(&api_absent(), declared(), &sha, true);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn a_read_back_that_differs_from_the_declaration_fails_and_names_the_setting() {
    // Arrange: the matcher reads back with another mode.
    let mut api = api_absent();
    api.matcher_after["mode"] = json!("any");
    let sha = dry_sha(&api_absent());

    // Act
    let (_server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out.contains("does not match the declaration"),
        "{}",
        out.out
    );
    assert!(out.out.contains("matcher mode"), "{}", out.out);
}

#[test]
fn the_declaration_as_an_extra_var_is_refused_in_every_templated_spelling_and_as_inventory_it_passes()
 {
    // Arrange
    let refusal = task(&webhook_play_plain(), REFUSAL_TASK);

    // Act: the declaration as inventory passes.
    let from_inventory = run(
        single(vec![refusal.clone()]),
        json!({"proxmox_notification_webhook": declared()}),
        None,
        false,
    );
    assert!(from_inventory.ok, "{}", from_inventory.out);

    // Assert
    for forgery in
        forgeries::templated_forgeries("proxmox_notification_webhook", declared(), json!({}))
    {
        let dir = TempDir::new().unwrap();
        let spelling = forgery.spelling.id();
        let as_extra_var = run(
            single(vec![refusal.clone()]),
            json!({}),
            Some(forgery.extra_vars(dir.path())),
            false,
        );
        assert!(!as_extra_var.ok, "{spelling}: {}", as_extra_var.out);
        assert!(
            as_extra_var.out.contains("declared in inventory only"),
            "{spelling}: {}",
            as_extra_var.out
        );
    }
}

#[test]
fn a_malformed_declaration_is_refused_before_any_request() {
    refused_declaration(json!([declared()]), "must be a mapping");
    let mut missing = declared();
    missing.as_object_mut().unwrap().remove("matcher");
    refused_declaration(
        missing,
        "proxmox_notification_webhook must have exactly the keys endpoint, matcher, server, port",
    );
    let mut bad_server = declared();
    bad_server["server"] = json!("O11y.Example");
    refused_declaration(bad_server, "server must be a lowercase DNS name");
}

#[test]
fn the_ports_4317_and_4318_are_refused_before_any_request() {
    for port in [json!(4317), json!("4318"), json!(1023), json!(65536)] {
        let mut decl = declared();
        decl["port"] = port;
        refused_declaration(
            decl,
            "port must be a number from 1024 to 65535, not 4317 or 4318",
        );
    }
}

#[test]
fn the_play_imports_the_extra_var_guard_then_the_reviewed_checkout_pinning_its_files() {
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");
    assert_eq!(
        items[0]["ansible.builtin.import_playbook"],
        "refuse-internal-extra-vars.yml"
    );
    assert_eq!(
        items[1]["ansible.builtin.import_playbook"],
        "require-reviewed-checkout.yml"
    );
    let pinned: Vec<&str> = items[1]["vars"]["_reviewed_checkout_payload_paths"]
        .as_array()
        .expect("payload paths")
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    for file in [PLAYBOOK, "platform/semaphore/templates.yml"] {
        assert!(pinned.contains(&file), "{file} is not pinned: {pinned:?}");
    }
}

#[test]
fn the_play_sends_no_delete_outside_its_comments() {
    for line in text::read(PLAYBOOK)
        .lines()
        .filter(|l| !l.trim_start().starts_with('#'))
    {
        assert!(!line.contains("DELETE"), "{line}");
    }
}

#[test]
fn b64_matches_the_standard_encoding() {
    assert_eq!(b64(b"application/json"), "YXBwbGljYXRpb24vanNvbg==");
    assert_eq!(b64(b"ab"), "YWI=");
    assert_eq!(b64(b"abc"), "YWJj");
}

#[test]
fn an_endpoint_stored_without_its_body_or_header_is_drift_and_is_put() {
    // Arrange: the stored endpoint lacks body and header; the matcher matches.
    let mut endpoint = matching_endpoint();
    endpoint.as_object_mut().unwrap().remove("body");
    endpoint.as_object_mut().unwrap().remove("header");
    let api = api_stored(endpoint, matching_matcher());
    let sha = dry_sha(&api);

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out
            .contains(&format!("Webhook endpoint {EP}: plan update")),
        "{}",
        out.out
    );
    assert_eq!(writes(&server), vec![format!("PUT {EP_ENTRY}")]);
    let fields = &write_fields(&server)[0];
    assert!(fields.iter().any(|f| f.starts_with("body=")), "{fields:?}");
    assert!(
        fields.iter().any(|f| f.starts_with("header=")),
        "{fields:?}"
    );
}

#[test]
fn a_read_back_without_the_body_fails_and_names_it() {
    // Arrange: the endpoint reads back without its body.
    let mut api = api_absent();
    api.endpoint_after.as_object_mut().unwrap().remove("body");
    let sha = dry_sha(&api_absent());

    // Act
    let (_server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("webhook endpoint body"), "{}", out.out);
}

#[test]
fn the_endpoint_optional_keys_skip_is_gone() {
    assert!(
        !text::read(PLAYBOOK).contains("_endpoint_optional_keys"),
        "a missing body or header must be drift"
    );
}

#[test]
fn the_matcher_foreign_keys_are_declared_and_sent_as_delete() {
    let play = webhook_play_plain();
    assert_eq!(
        play["vars"]["_matcher_foreign_keys"],
        json!([
            "match-severity",
            "match-calendar",
            "invert-match",
            "expression"
        ])
    );
    // The write sits inside a block, so it is read from the playbook text.
    assert!(text::read(PLAYBOOK).contains(
        "combine({'delete': _plan.matcher['delete'] | join(',')} if _plan.matcher['delete'] | length > 0 else {})"
    ));
    let plan = task(&play, "Compute the plan").to_string();
    assert!(
        plan.contains("_matcher_foreign_keys | select('in', sm)"),
        "{plan}"
    );
    let keys = play["vars"]["_matcher_foreign_keys"].to_string();
    assert!(!keys.contains("origin"), "origin is read-only: {keys}");
}

#[test]
fn a_stored_matcher_with_a_severity_filter_is_drift_and_the_put_deletes_it() {
    // Arrange: the stored matcher also filters on severity; every managed setting matches.
    let mut matcher = matching_matcher();
    matcher["match-severity"] = json!(["error"]);
    let api = api_stored(matching_endpoint(), matcher);
    let sha = dry_sha(&api);

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out.contains(&format!("Matcher {MATCHER}: plan update")),
        "{}",
        out.out
    );
    assert_eq!(writes(&server), vec![format!("PUT {M_ENTRY}")]);
    assert_eq!(
        write_fields(&server),
        vec![vec!["delete=match-severity".to_owned()]]
    );
}

#[test]
fn a_created_matcher_sends_no_delete() {
    // Act
    let (server, out) = converge(&api_absent(), declared(), &dry_sha(&api_absent()), false);

    // Assert
    assert!(out.ok, "{}", out.out);
    for fields in write_fields(&server) {
        assert!(
            !fields.iter().any(|f| f.starts_with("delete=")),
            "{fields:?}"
        );
    }
}

#[test]
fn a_matcher_predicate_still_stored_after_the_write_fails_the_read_back() {
    // Arrange: the matcher reads back with an invert-match.
    let mut api = api_absent();
    api.matcher_after["invert-match"] = json!(1);
    let sha = dry_sha(&api_absent());

    // Act
    let (_server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out.contains("matcher invert-match still stored"),
        "{}",
        out.out
    );
}

#[test]
fn an_endpoint_and_matcher_with_the_same_name_are_refused_before_any_request() {
    let mut decl = declared();
    decl["matcher"] = json!(EP);
    refused_declaration(
        decl,
        "proxmox_notification_webhook endpoint and matcher must have different names (Proxmox keeps notification targets and matchers in one namespace)",
    );
}

#[test]
fn the_plan_sha256_covers_the_desired_settings_in_a_no_log_task() {
    let play = webhook_play_plain();
    let keep = task(
        &play,
        "Keep the sha256 of the plan and the desired settings",
    );
    assert_eq!(keep["no_log"], json!(true), "{keep}");
    let sha = keep["ansible.builtin.set_fact"]["_plan_sha"]
        .as_str()
        .expect("_plan_sha");
    assert!(
        sha.contains("{'plan': _plan, 'endpoint': _desired_endpoint, 'matcher': _desired_matcher}"),
        "{sha}"
    );
    let report = task(&play, "Report the plan and its sha256").to_string();
    assert!(report.contains("Plan sha256: {{ _plan_sha }}"), "{report}");
    let confirm = task(
        &play,
        "Refuse a confirm_apply that is not the sha256 of this plan",
    )
    .to_string();
    assert!(confirm.contains("_confirm == _plan_sha"), "{confirm}");
}
