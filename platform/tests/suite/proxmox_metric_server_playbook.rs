//! The playbook tier of `platform/playbooks/converge-proxmox-metric-server.yml` (AC-1149).
//!
//! - The declaration is refused before any request when it is malformed: a non-mapping, a missing or extra key, and
//!   each of id, server and port outside its rule, with a trailing newline refused in every field. The port's
//!   endpoints 1024 and 65535 are accepted, 1023, 65536, 4317 and 4318 are refused. The declaration sent as an extra
//!   var is refused in every templated spelling of a forgery.
//! - A dry run sends only GET requests, prints the plan and a 64-character sha256, and writes nothing. A missing
//!   Sys.Modify does not fail a dry run.
//! - A real run with the matching sha256 POSTs an absent entry with every managed setting and type opentelemetry, or
//!   PUTs an existing one with only its differing settings, then reads the entry back. A converged entry sends no
//!   write and needs no sha256.
//! - An existing entry of another type is refused before any write. The keys an entry holds outside the managed
//!   settings are named, and their values, which may be a credential, are never printed.
//! - A real run without Sys.Modify on / is refused before any write, naming it. A privilege is held when its key is
//!   present, whatever its value (L-007).
//! - A wrong non-empty confirm_apply is refused with no write. Check mode with the right sha256 writes nothing.
//! - A write that Proxmox refuses is named, and the run stops before the read-back. A read-back that differs fails.
//! - The API token never appears in any output.
//! - The play imports the extra-var guard first and the reviewed-checkout gate second, pinning its two files, and sends
//!   no DELETE and no digest parameter.
//!
//! Each behavioural test runs the play through ansible-playbook on localhost against a fake Proxmox API
//! (`http::Server`). The credentials come from a fake `_pve_data`, and the HTTPS, transport and token checks are
//! replaced, the same as the fetch play's tier does. The stub run proves the Jinja and the requests this play makes,
//! not privilege: the fake API grants whatever a test sets, and the play has no `become` (L-021). Fixtures send no real
//! credential: the token and the secret are sentinels.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, seed, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-metric-server.yml";
const TOKEN_ID: &str = "t@pve!x";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const HEADER_VALUE: &str = "SENTINEL-OTEL-HEADER-VALUE";
const ID: &str = "pve-metrics";
const SERVER: &str = "o11y-otlp-http.example.internal";
const PORT: i64 = 4319;
const LIST: &str = "/api2/json/cluster/metrics/server";
const ENTRY: &str = "/api2/json/cluster/metrics/server/pve-metrics";
const REFUSAL_TASK: &str = "Refuse the metric server declaration as an extra var";

/// The declaration, as the inventory names it.
fn decl(id: Value, server: Value, port: Value) -> Value {
    json!({"id": id, "server": server, "port": port})
}

fn declared() -> Value {
    decl(json!(ID), json!(SERVER), json!(PORT))
}

/// An entry as Proxmox stores it, with every managed setting equal to the declaration. The numbers are numbers, as
/// Proxmox stores them, so the comparison with the declaration as a string is exercised.
fn matching_entry() -> Value {
    json!({"id": ID, "type": "opentelemetry", "server": SERVER, "port": PORT,
           "otel-protocol": "https", "otel-path": "/v1/metrics", "otel-verify-ssl": 1, "disable": 0})
}

/// The play with its tasks, freshly parsed.
fn metric_play_plain() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the metric server play")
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

/// The play for a fake API at `url`: the credentials come from a fake `_pve_data`, and the OpenBao transport and the
/// HTTPS assert are no-ops, so the run reaches the Proxmox requests.
fn metric_play(url: &str) -> Value {
    let mut play = metric_play_plain();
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

/// A single-task localhost play, as the single-task tests lift one task of the play.
fn single(tasks: Vec<Value>) -> Value {
    json!({"hosts": "localhost", "gather_facts": false, "connection": "local", "tasks": tasks})
}

struct Run {
    ok: bool,
    out: String,
}

/// Runs `play` on localhost. `host_vars` are inventory vars of localhost; `extra` is passed as `-e` (a JSON object or
/// `@file`); `check` adds `--check`.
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
    /// The data of GET /cluster/metrics/server: every entry's id and type.
    list: Value,
    /// The data of GET /cluster/metrics/server/{id} before any write, when the entry exists.
    before: Option<Value>,
    /// The data of the read-back after a write.
    after: Value,
    /// The token's privileges on /.
    root: Value,
    /// The status and body of the POST or PUT.
    write: (u16, Value),
}

/// An absent entry, a token holding Sys.Audit and Sys.Modify on /, and a write that Proxmox accepts; the read-back
/// returns the declaration.
fn api_absent() -> Api {
    Api {
        list: json!([]),
        before: None,
        after: matching_entry(),
        root: json!({"Sys.Audit": 1, "Sys.Modify": 1}),
        write: (200, json!({"data": null})),
    }
}

/// An entry that is already in the list and read in full, as `entry` is stored.
fn api_stored(entry: Value) -> Api {
    Api {
        list: json!([{"id": ID, "type": entry["type"].clone(), "server": SERVER, "port": PORT, "disable": 0}]),
        before: Some(entry),
        after: matching_entry(),
        ..api_absent()
    }
}

fn mount(server: &Server, api: &Api) {
    server.mount(reply(
        "GET",
        "/api2/json/version",
        200,
        json!({"data": {"version": "9.0", "release": "9.0", "repoid": "fake"}}),
    ));
    server.mount(reply("GET", LIST, 200, json!({"data": api.list.clone()})));
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path("/api2/json/access/permissions"))
            .and(matchers::query_param("path", "/"))
            .respond_with(seed::reply(200, &json!({"data": {"/": api.root.clone()}}))),
    );
    if let Some(before) = &api.before {
        server.mount(
            reply("GET", ENTRY, 200, json!({"data": before.clone()}))
                .up_to_n_times(1)
                .with_priority(1),
        );
    }
    server.mount(reply("GET", ENTRY, 200, json!({"data": api.after.clone()})));
    for method in ["POST", "PUT"] {
        server.mount(reply(method, ENTRY, api.write.0, api.write.1.clone()));
    }
}

/// One run of the play against `api`, with the declaration `decl` and `confirm` (empty for a dry run).
fn converge(api: &Api, decl: Value, confirm: &str, check: bool) -> (Server, Run) {
    let server = Server::start();
    mount(&server, api);
    let out = run(
        metric_play(&server.url()),
        json!({"proxmox_metric_server": decl, "confirm_apply": confirm}),
        None,
        check,
    );
    (server, out)
}

/// The sha256 a dry run printed: the first run of 64 hexadecimal characters in its output.
fn plan_sha(out: &str) -> String {
    out.split(|c: char| !c.is_ascii_hexdigit())
        .find(|w| w.len() == 64)
        .unwrap_or_else(|| panic!("no sha256 in the output: {out}"))
        .to_owned()
}

/// The dry run's sha256 for `api` and `decl`, with the dry run asserted to pass.
fn dry_sha(api: &Api, decl: Value) -> String {
    let (_server, out) = converge(api, decl, "", false);
    assert!(out.ok, "{}", out.out);
    plan_sha(&out.out)
}

/// Every request as "METHOD path", in arrival order.
fn sent(server: &Server) -> Vec<String> {
    seed::recorded(server)
        .into_iter()
        .map(|(method, path)| format!("{method} {path}"))
        .collect()
}

/// The POST, PUT and DELETE requests, as [`sent`] shows them.
fn no_writes(server: &Server) -> Vec<String> {
    seed::recorded(server)
        .into_iter()
        .filter(|(method, _)| ["POST", "PUT", "DELETE"].contains(&method.as_str()))
        .map(|(method, path)| format!("{method} {path}"))
        .collect()
}

/// The form body of each POST or PUT, split on '&' and sorted, in arrival order of the requests.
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

/// Refused before any request: the run is red, names the refusal, and the fake API received nothing.
fn refused_before_any_request(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(
        sent(server).is_empty(),
        "requests before the refusal: {:?}",
        sent(server)
    );
}

/// Refused with the write not sent: the run is red, names the refusal, and no POST, PUT or DELETE was sent.
fn refused_before_any_write(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(no_writes(server).is_empty(), "{:?}", no_writes(server));
}

/// A declaration refused before any request, with `part` named.
fn refused_declaration(decl: Value, part: &str) {
    let (server, out) = converge(&api_absent(), decl, "", false);
    refused_before_any_request(&server, &out, part);
}

#[test]
fn a_dry_run_with_the_entry_absent_sends_only_gets_and_prints_create_and_a_sha256() {
    // Act
    let (server, out) = converge(&api_absent(), declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("plan create"), "{}", out.out);
    assert_eq!(plan_sha(&out.out).len(), 64);
    assert!(no_writes(&server).is_empty(), "{:?}", no_writes(&server));
    assert!(
        sent(&server).iter().all(|r| r.starts_with("GET ")),
        "{:?}",
        sent(&server)
    );
}

#[test]
fn a_dry_run_names_the_other_metric_servers_by_id_and_type_only() {
    // Arrange: a second server with its own id and type.
    let mut api = api_absent();
    api.list = json!([{"id": "other1", "type": "opentelemetry", "server": "other.example.internal", "port": 4318}]);

    // Act
    let (_server, out) = converge(&api, declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("other1 (opentelemetry)"), "{}", out.out);
    assert!(!out.out.contains("other.example.internal"), "{}", out.out);
}

#[test]
fn a_real_run_with_the_matching_sha256_posts_every_managed_setting_and_reads_back() {
    // Arrange: the sha256 a dry run prints for this declaration.
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (server, out) = converge(&api_absent(), declared(), &sha, false);

    // Assert: one POST carrying the managed settings and type, then a GET of the entry.
    assert!(out.ok, "{}", out.out);
    let posts: Vec<String> = sent(&server)
        .into_iter()
        .filter(|r| r.starts_with("POST "))
        .collect();
    assert_eq!(posts, vec![format!("POST {ENTRY}")], "{:?}", sent(&server));
    let body = &write_fields(&server)[0];
    for field in [
        "type=opentelemetry",
        "server=o11y-otlp-http.example.internal",
        "port=4319",
        "disable=0",
        "otel-verify-ssl=1",
        "otel-protocol=https",
    ] {
        assert!(
            body.iter().any(|f| f == field),
            "missing {field:?}: {body:?}"
        );
    }
    assert!(body.iter().any(|f| f.starts_with("otel-path=")), "{body:?}");
    assert_eq!(
        sent(&server).last().map(String::as_str),
        Some(format!("GET {ENTRY}").as_str()),
        "{:?}",
        sent(&server)
    );
    assert!(!out.out.contains(SECRET), "{}", out.out);
}

#[test]
fn an_update_puts_only_the_settings_that_differ() {
    // Arrange: the stored entry's port differs, and every other managed setting matches.
    let mut stored = matching_entry();
    stored["port"] = json!(9999);
    let api = api_stored(stored);
    let sha = dry_sha(&api, declared());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert: a PUT whose only field is port, then the read-back.
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("plan update"), "{}", out.out);
    assert_eq!(write_fields(&server), vec![vec!["port=4319".to_owned()]]);
    assert!(
        sent(&server).iter().any(|r| r == &format!("PUT {ENTRY}")),
        "{:?}",
        sent(&server)
    );
}

#[test]
fn a_converged_entry_sends_no_write_and_needs_no_sha256() {
    // Act: an empty confirm_apply, and no sha256 at all.
    let (server, out) = converge(&api_stored(matching_entry()), declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("plan none"), "{}", out.out);
    assert!(no_writes(&server).is_empty(), "{:?}", no_writes(&server));
}

#[test]
fn an_entry_of_another_type_is_refused_before_any_write() {
    // Arrange: an entry with the declared id whose type is influxdb.
    let mut stored = matching_entry();
    stored["type"] = json!("influxdb");
    let api = api_stored(stored);

    // Act
    let (server, out) = converge(&api, declared(), "", false);

    // Assert
    refused_before_any_write(&server, &out, "exists with type influxdb");
}

#[test]
fn a_key_outside_the_managed_settings_is_named_and_its_value_is_never_printed() {
    // Arrange: a stored custom header that may carry a credential, beside a converged entry.
    let mut stored = matching_entry();
    stored["otel-headers"] = json!(HEADER_VALUE);

    // Act
    let (server, out) = converge(&api_stored(stored), declared(), "", false);

    // Assert: the key's name is printed; its value, the token and the secret are not.
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("otel-headers"), "{}", out.out);
    seed::assert_never_printed(
        &out.out,
        &[("otel-headers value", HEADER_VALUE), ("API token", SECRET)],
    );
    assert!(no_writes(&server).is_empty(), "{:?}", no_writes(&server));
}

#[test]
fn a_real_run_without_sys_modify_on_the_root_is_refused_before_any_write_and_names_it() {
    // Arrange: the token holds Sys.Audit on / only.
    let mut api = api_absent();
    api.root = json!({"Sys.Audit": 1});
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert
    refused_before_any_write(&server, &out, "Sys.Modify on /");
}

#[test]
fn a_dry_run_without_sys_modify_reports_it_and_does_not_fail() {
    // Arrange
    let mut api = api_absent();
    api.root = json!({"Sys.Audit": 1});

    // Act
    let (_server, out) = converge(&api, declared(), "", false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        out.out.contains("does not hold Sys.Modify on /"),
        "{}",
        out.out
    );
}

#[test]
fn a_held_sys_modify_with_the_value_zero_counts_as_held() {
    // Arrange: the key is present with the value 0.
    let mut api = api_absent();
    api.root = json!({"Sys.Audit": 1, "Sys.Modify": 0});
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert: the write is sent.
    assert!(out.ok, "{}", out.out);
    assert!(
        sent(&server).iter().any(|r| r == &format!("POST {ENTRY}")),
        "{:?}",
        sent(&server)
    );
}

#[test]
fn a_wrong_nonempty_confirm_apply_is_refused_with_no_write() {
    // Arrange: a sha256 that is well formed and not this plan's.
    let wrong = "0".repeat(64);

    // Act
    let (server, out) = converge(&api_absent(), declared(), &wrong, false);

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
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (server, out) = converge(&api_absent(), declared(), &sha, true);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(no_writes(&server).is_empty(), "{:?}", no_writes(&server));
}

#[test]
fn a_write_that_proxmox_refuses_is_named_and_the_run_stops_before_the_read_back() {
    // Arrange: Proxmox refuses the create with its own message and an errors map.
    let mut api = api_absent();
    api.write = (
        500,
        json!({"message": "connection test failed", "errors": {"server": "unreachable"}}),
    );
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (server, out) = converge(&api, declared(), &sha, false);

    // Assert: the message is printed, and the last request is the POST (no read-back).
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("connection test failed"), "{}", out.out);
    assert_eq!(
        sent(&server).last().map(String::as_str),
        Some(format!("POST {ENTRY}").as_str()),
        "{:?}",
        sent(&server)
    );
}

#[test]
fn a_read_back_that_differs_from_the_declaration_fails_and_names_the_setting() {
    // Arrange: the read-back shows a different port than the one written.
    let mut api = api_absent();
    let mut after = matching_entry();
    after["port"] = json!(9999);
    api.after = after;
    let sha = dry_sha(&api_absent(), declared());

    // Act
    let (_server, out) = converge(&api, declared(), &sha, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out.contains("does not match the declaration"),
        "{}",
        out.out
    );
    assert!(out.out.contains("port"), "{}", out.out);
}

#[test]
fn the_declaration_as_an_extra_var_is_refused_in_every_templated_spelling_and_as_inventory_it_passes()
 {
    // Arrange: the play's own refusal, alone.
    let refusal = task(&metric_play_plain(), REFUSAL_TASK);

    // Act: the declaration as inventory passes.
    let from_inventory = run(
        single(vec![refusal.clone()]),
        json!({"proxmox_metric_server": declared()}),
        None,
        false,
    );
    assert!(from_inventory.ok, "{}", from_inventory.out);

    // Assert: each spelling of a forgery, as an extra var, is refused with the task's message.
    for forgery in forgeries::templated_forgeries("proxmox_metric_server", declared(), json!({})) {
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
fn a_declaration_that_is_not_a_mapping_is_refused_before_any_request() {
    refused_declaration(json!([declared()]), "must be a mapping");
}

#[test]
fn a_declaration_with_a_missing_or_extra_key_is_refused_before_any_request() {
    refused_declaration(
        json!({"id": ID, "server": SERVER}),
        "proxmox_metric_server must have exactly the keys id, server, port",
    );
    let mut extra = declared();
    extra["comment"] = json!("not a declared key");
    refused_declaration(
        extra,
        "proxmox_metric_server must have exactly the keys id, server, port",
    );
}

#[test]
fn an_id_is_accepted_in_its_range_and_refused_outside_it_before_any_request() {
    // Accepted: the shortest id, the class's endpoints and each body character. A dry run passes.
    for id in ["ab", "a0", "a_b", "a-b", "a9", "z-", "abc_def-0", "az09_-"] {
        let (_server, out) = converge(
            &api_absent(),
            decl(json!(id), json!(SERVER), json!(PORT)),
            "",
            false,
        );
        assert!(out.ok, "{id}: {}", out.out);
    }
    // Refused: one character (too short), upper case, a first character outside [a-z], a body character one past
    // each class endpoint (the characters around '-', '0', '9', 'z' and '_'), and a trailing newline.
    for id in [
        "a", "", "Ab", "aB", "0ab", "_ab", "-ab", "a b", "a{", "a:", "a.", "a/", "a`", "a^", "ab\n",
    ] {
        refused_declaration(
            decl(json!(id), json!(SERVER), json!(PORT)),
            "proxmox_metric_server id must be",
        );
    }
    // A non-string id is refused by name.
    refused_declaration(
        decl(json!(5), json!(SERVER), json!(PORT)),
        "proxmox_metric_server id must be",
    );
}

#[test]
fn a_server_is_accepted_in_its_range_and_refused_outside_it_before_any_request() {
    // Accepted: a two-label name, the class endpoints in each label, and a longer name.
    for server in [
        "a.bc",
        "o11y-1.example.internal",
        "x1.b2",
        "a-z.b-z",
        "0a.b",
        "a.b9",
        "a.z",
    ] {
        let (_server, out) = converge(
            &api_absent(),
            decl(json!(ID), json!(server), json!(PORT)),
            "",
            false,
        );
        assert!(out.ok, "{server}: {}", out.out);
    }
    // Refused: one label, upper case, empty labels, a label starting or ending with a hyphen, a last label starting
    // with a digit (which also refuses a dotted-quad IP address), a trailing dot or newline, and a character one past
    // each class endpoint.
    for server in [
        "a", "", "A.b", "a..b", "-a.b", "a-.b", "a.-b", "a.b-", "a.1", "a.b\n", "a_b.c", "a b.c",
        ".a.b", "a.b.", "a.b{", "a.b:", "a.b/", "a.b`", "a.b.c1.2",
    ] {
        refused_declaration(
            decl(json!(ID), json!(server), json!(PORT)),
            "proxmox_metric_server server must be",
        );
    }
    // A dotted-quad address is refused too. It is built here, so no private address is written into the file.
    let quad = [10u8, 0, 0, 1].map(|octet| octet.to_string()).join(".");
    refused_declaration(
        decl(json!(ID), json!(quad), json!(PORT)),
        "proxmox_metric_server server must be",
    );
}

#[test]
fn a_port_is_accepted_at_its_bounds_and_refused_outside_them_before_any_request() {
    // Accepted: the bounds 1024 and 65535, values near them, and a digit string that is the same port.
    for port in [
        json!(1024),
        json!(1025),
        json!(4316),
        json!(4319),
        json!(65534),
        json!(65535),
        json!("1024"),
        json!("65535"),
        json!("04319"),
    ] {
        let (_server, out) = converge(
            &api_absent(),
            decl(json!(ID), json!(SERVER), port.clone()),
            "",
            false,
        );
        assert!(out.ok, "{port}: {}", out.out);
    }
    // Refused: one past each bound, the two receiver ports, zero and a negative number, a float, a bool, an empty and
    // a huge string, and a trailing newline or space.
    for port in [
        json!(1023),
        json!(65536),
        json!(4317),
        json!(4318),
        json!(0),
        json!(-1),
        json!(4319.0),
        json!(true),
        json!(""),
        json!("1023"),
        json!("65536"),
        json!("4317"),
        json!("4318"),
        json!("4319\n"),
        json!("4319 "),
        json!("0x1000"),
        json!("99999999999999999999999999"),
    ] {
        refused_declaration(
            decl(json!(ID), json!(SERVER), port),
            "proxmox_metric_server port must be a number from 1024 to 65535",
        );
    }
}

#[test]
fn a_port_given_as_digits_is_written_in_its_canonical_form() {
    // Arrange: the port with a leading zero, which names the same port as 4319.
    let declaration = decl(json!(ID), json!(SERVER), json!("04319"));
    let sha = dry_sha(&api_absent(), declaration.clone());

    // Act
    let (server, out) = converge(&api_absent(), declaration, &sha, false);

    // Assert: the POST carries port=4319, not the digits as written.
    assert!(out.ok, "{}", out.out);
    let body = &write_fields(&server)[0];
    assert!(body.iter().any(|f| f == "port=4319"), "{body:?}");
    assert!(!body.iter().any(|f| f == "port=04319"), "{body:?}");
}

#[test]
fn the_play_imports_the_extra_var_guard_then_the_reviewed_checkout_pinning_its_files() {
    // Arrange: the playbook's top-level entries.
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");

    // Assert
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
fn the_play_sends_no_delete_and_names_no_digest_outside_its_comments() {
    // Assert: no line that is not a comment names a DELETE method or a digest parameter.
    for line in text::read(PLAYBOOK)
        .lines()
        .filter(|l| !l.trim_start().starts_with('#'))
    {
        assert!(!line.contains("DELETE"), "{line}");
        assert!(!line.contains("digest"), "{line}");
    }
}
