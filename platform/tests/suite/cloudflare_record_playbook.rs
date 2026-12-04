//! The playbook tier of the Cloudflare record task (AC-1137).
//!
//! `platform/playbooks/manage-cloudflare-records.yml` converges one DNS record through
//! `platform/playbooks/tasks/manage-cloudflare-record.yml`. Until this test, nothing ran that task:
//! the static tier reads its task order and URLs only. The task never ran over a record, and the
//! v0.17.1 check-mode run read zero records, so no run had shown what a real create or update sends.
//!
//! The wrapper runs through ansible-playbook on localhost against one fake HTTP server (`http::Server`)
//! that stands in for both OpenBao (`/v1/...`) and the Cloudflare API (`/client/v4/...`). The fake
//! answers a read with the zone or the record the case declares, and it records every request.
//!
//! - Check mode with no record: only reads reach the Cloudflare API, and no record is created or
//!   changed. The AppRole login is the one POST the run makes, and it is not a record write.
//! - A real run with no record: exactly one POST to the zone's `dns_records`, whose JSON body holds
//!   type, name and content, with `ttl` a JSON number 1 and `proxied` a JSON `false`, and whose
//!   `Authorization` header is the bearer token the fake OpenBao served. No PUT.
//! - A real run with a drifted record (other content): exactly one PUT to the record's own path
//!   with the declared content, and no POST.
//! - A real run with a matching record: no POST and no PUT.
//! - Check mode with a drifted record: no PUT.
//!
//! Check-mode safety comes from ansible's uri action plugin, which skips the call in check mode
//! (ansible-core 2.20.8 `plugins/action/uri.py:23`, `_supports_check_mode = False`); the task's
//! `not ansible_check_mode` guard is a second layer.
//!
//! Every case also checks that the AppRole login body carried the `BAO_ROLE_ID` and `BAO_SECRET_ID`
//! of the environment, and that neither the fake secret id nor either fake token appears in the
//! output. Every passing case checks a positive control: the run reached the last task, "Report the
//! converged record". The values are synthetic: the zone is `example.test`, the record is
//! `app.example.test` at 192.0.2.10 (TEST-NET-1), and every credential is a sentinel.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, seed};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/manage-cloudflare-records.yml";
const ZONE: &str = "example.test";
const ZONE_ID: &str = "zone-fake-0001";
const RECORD_ID: &str = "record-fake-0002";
const NAME: &str = "app.example.test";
const CONTENT: &str = "192.0.2.10";
const OTHER_CONTENT: &str = "192.0.2.99";
const ROLE_ID: &str = "SENTINEL-BAO-ROLE-ID";
const SECRET_ID: &str = "SENTINEL-BAO-SECRET-ID";
const BAO_TOKEN: &str = "SENTINEL-BAO-CLIENT-TOKEN";
const CF_TOKEN: &str = "SENTINEL-CF-API-TOKEN";
const LOGIN: &str = "/v1/auth/approle/login";
const CADDY_SECRET: &str = "/v1/secret/data/services/caddy";
const RECORDS: &str = "/client/v4/zones/zone-fake-0001/dns_records";
const RECORD: &str = "/client/v4/zones/zone-fake-0001/dns_records/record-fake-0002";
const REACHED: &str = "Report the converged record";

/// The records the inventory declares: one A record, with proxied and ttl left to their defaults.
fn declared() -> Value {
    json!([{"name": NAME, "type": "A", "content": CONTENT}])
}

/// The inventory: group `caddy_svc`, one host, with the fake server as both OpenBao and Cloudflare.
fn inventory(server: &Server) -> Value {
    json!({"all": {"children": {"caddy_svc": {
        "hosts": {"caddy-test": {"ansible_connection": "local"}},
        "vars": {
            "openbao_addr": server.url(),
            "cloudflare_api_base": format!("{}/client/v4", server.url()),
            "cloudflare_zone": ZONE,
            "cloudflare_records": declared(),
        },
    }}}})
}

/// The record Cloudflare holds for `NAME` before the run: none, or one with the given content.
fn existing(content: Option<&str>) -> Value {
    match content {
        None => json!([]),
        Some(content) => json!([{
            "id": RECORD_ID, "type": "A", "name": NAME, "content": content, "proxied": false, "ttl": 1,
        }]),
    }
}

/// The fake OpenBao and the fake Cloudflare API, with `existing` as the record a read returns.
fn mount(server: &Server, existing: Value) {
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(LOGIN))
            .respond_with(seed::reply(
                200,
                &json!({"auth": {"client_token": BAO_TOKEN}}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(CADDY_SECRET))
            .and(matchers::header("X-Vault-Token", BAO_TOKEN))
            .respond_with(seed::reply(
                200,
                &json!({"data": {"data": {"cloudflare_api_token": CF_TOKEN}}}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path("/client/v4/zones"))
            .and(matchers::query_param("name", ZONE))
            .respond_with(seed::reply(
                200,
                &json!({"result": [{"id": ZONE_ID, "name": ZONE}]}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(RECORDS))
            .and(matchers::query_param("type", "A"))
            .and(matchers::query_param("name", NAME))
            .respond_with(seed::reply(200, &json!({"result": existing}))),
    );
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(RECORDS))
            .respond_with(seed::reply(
                200,
                &json!({"result": {"id": "record-fake-new"}}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("PUT"))
            .and(matchers::path(RECORD))
            .respond_with(seed::reply(200, &json!({"result": {"id": RECORD_ID}}))),
    );
}

struct Run {
    ok: bool,
    out: String,
}

/// Runs the wrapper playbook on localhost against `server`, with the AppRole credentials in the
/// environment. `check` adds `--check`.
fn run(server: &Server, check: bool) -> Run {
    let tmp = TempDir::new().expect("a temp dir");
    let inv = playbook::write(tmp.path(), "inventory.json", &inventory(server));
    let mut cmd = process::ansible_playbook(tmp.path(), &inv.display().to_string(), PLAYBOOK);
    cmd.env("BAO_ROLE_ID", ROLE_ID)
        .env("BAO_SECRET_ID", SECRET_ID);
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

/// The requests with `method` to `path` (the query is not part of the path), in arrival order.
fn calls(server: &Server, method: &str, path: &str) -> Vec<agent_cloud_tests::http::Request> {
    server
        .requests()
        .into_iter()
        .filter(|req| {
            let (m, p) = seed::record(req);
            m == method && p.split('?').next() == Some(path)
        })
        .collect()
}

/// The method and path of every request the server received (the query is not part of the path).
fn sent(server: &Server) -> Vec<(String, String)> {
    seed::recorded(server)
        .into_iter()
        .map(|(m, p)| (m, p.split('?').next().unwrap_or_default().to_owned()))
        .collect()
}

/// The writes a record change makes: a POST or a PUT to a `dns_records` path.
fn record_writes(server: &Server) -> Vec<(String, String)> {
    sent(server)
        .into_iter()
        .filter(|(m, p)| (m == "POST" || m == "PUT") && p.contains("/dns_records"))
        .collect()
}

/// The output must hold no secret, and a run that failed shows its output only after that check.
fn finished(run: &Run) {
    seed::assert_never_printed(
        &run.out,
        &[
            ("SECRET_ID", SECRET_ID),
            ("BAO_TOKEN", BAO_TOKEN),
            ("CF_TOKEN", CF_TOKEN),
        ],
    );
    assert!(run.ok, "the playbook run failed:\n{}", run.out);
    assert!(
        run.out.contains(REACHED),
        "the run did not reach the last task ({REACHED:?}):\n{}",
        run.out
    );
}

/// The AppRole login ran once and its body carried the environment's role_id and secret_id.
fn assert_login(server: &Server) {
    let login = calls(server, "POST", LOGIN);
    assert_eq!(login.len(), 1, "expected one AppRole login");
    let body = seed::json_body(&login[0]);
    assert!(
        body["role_id"] == ROLE_ID,
        "the login body did not carry BAO_ROLE_ID"
    );
    assert!(
        body["secret_id"] == SECRET_ID,
        "the login body did not carry BAO_SECRET_ID"
    );
}

/// Every Cloudflare request carries `Authorization: Bearer <token>`, with the token the fake OpenBao served.
fn assert_bearer(req: &agent_cloud_tests::http::Request) {
    let expected = format!("Bearer {CF_TOKEN}");
    let header = req
        .headers
        .get("authorization")
        .and_then(|v| v.to_str().ok());
    assert!(
        header == Some(expected.as_str()),
        "the Cloudflare request did not carry the bearer token from OpenBao"
    );
}

#[test]
fn check_mode_with_no_record_sends_only_reads_and_the_login() {
    // Arrange
    let server = Server::start();
    mount(&server, existing(None));

    // Act
    let run = run(&server, true);

    // Assert
    finished(&run);
    assert!(
        run.out.contains("created"),
        "check mode did not report the record as created"
    );
    assert_login(&server);
    assert!(
        record_writes(&server).is_empty(),
        "check mode sent a record write"
    );
    let reads = calls(&server, "GET", RECORDS);
    assert!(!reads.is_empty(), "check mode did not read the record");
    assert!(
        sent(&server).iter().all(|(m, p)| m == "GET" || p == LOGIN),
        "check mode sent a non-GET request other than the AppRole login"
    );
}

#[test]
fn real_run_with_no_record_posts_one_record_with_the_declared_body() {
    // Arrange
    let server = Server::start();
    mount(&server, existing(None));

    // Act
    let run = run(&server, false);

    // Assert
    finished(&run);
    assert!(
        run.out.contains("created"),
        "the record was not reported as created"
    );
    assert_login(&server);
    let posts = calls(&server, "POST", RECORDS);
    assert_eq!(posts.len(), 1, "expected exactly one POST to dns_records");
    assert_bearer(&posts[0]);
    let body = seed::json_body(&posts[0]);
    assert!(body["type"] == "A", "the POST body type is not A");
    assert!(
        body["name"] == NAME,
        "the POST body name is not the declared name"
    );
    assert!(
        body["content"] == CONTENT,
        "the POST body content is not the declared content"
    );
    assert_eq!(
        body["ttl"].as_u64(),
        Some(1),
        "ttl is not the JSON number 1"
    );
    assert_eq!(
        body["proxied"].as_bool(),
        Some(false),
        "proxied is not the JSON false"
    );
    assert!(
        record_writes(&server).len() == 1,
        "expected no PUT beside the POST"
    );
}

#[test]
fn real_run_with_a_drifted_record_puts_the_declared_content_only() {
    // Arrange
    let server = Server::start();
    mount(&server, existing(Some(OTHER_CONTENT)));

    // Act
    let run = run(&server, false);

    // Assert
    finished(&run);
    assert_login(&server);
    let puts = calls(&server, "PUT", RECORD);
    assert_eq!(puts.len(), 1, "expected exactly one PUT to the record");
    assert_bearer(&puts[0]);
    let body = seed::json_body(&puts[0]);
    assert!(
        body["content"] == CONTENT,
        "the PUT body content is not the declared content"
    );
    assert!(
        calls(&server, "POST", RECORDS).is_empty(),
        "a drifted record was POSTed as a new record"
    );
}

#[test]
fn real_run_with_a_matching_record_writes_nothing() {
    // Arrange
    let server = Server::start();
    mount(&server, existing(Some(CONTENT)));

    // Act
    let run = run(&server, false);

    // Assert
    finished(&run);
    assert!(
        run.out.contains("converged"),
        "the record was not reported as converged"
    );
    assert_login(&server);
    assert!(
        record_writes(&server).is_empty(),
        "a converged record was written"
    );
}

#[test]
fn check_mode_with_a_drifted_record_sends_no_put() {
    // Arrange
    let server = Server::start();
    mount(&server, existing(Some(OTHER_CONTENT)));

    // Act
    let run = run(&server, true);

    // Assert
    finished(&run);
    assert_login(&server);
    assert!(
        calls(&server, "PUT", RECORD).is_empty(),
        "check mode sent a PUT to the drifted record"
    );
    assert!(
        record_writes(&server).is_empty(),
        "check mode sent a record write"
    );
}
