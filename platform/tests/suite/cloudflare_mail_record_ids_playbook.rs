//! The playbook tier of `platform/playbooks/tasks/read-cloudflare-record-ids.yml` (AC-1129): the
//! lookup runs through ansible-playbook against a fake Cloudflare API (`http::Server`).
//!
//! Each declared mail record is read with one GET carrying the bearer token and the declared type
//! and name; the matcher then renders one import block per key. A record with no live match fails
//! the visible assert, naming the key and `no_match`, and the token never reaches the output.

use std::path::Path;

use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Value, json};
use tempfile::TempDir;

const TASKS: &str = "platform/playbooks/tasks/read-cloudflare-record-ids.yml";
const MAIL_GUARD: &str = "platform/playbooks/files/cloudflare_mail_plan_guard.py";
const TOKEN: &str = "fake-bearer-5a5a5a";
const ZONE: &str = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeee05";
const MX_ID: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1";
const SPF_ID: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb2";

fn declared() -> Value {
    json!({
        "mx1": {"type": "MX", "name": "example.test", "content": "mx1.example.test", "ttl": 300,
                "priority": 10},
        "spf": {"type": "TXT", "name": "example.test", "content": "v=spf1 -all", "ttl": 300},
    })
}

/// Serves `result` as the whole answer: `result_info.total_count` is its length.
fn mount(server: &Server, record_type: &str, result: Value) {
    let total = result.as_array().map_or(0, Vec::len);
    mount_body(
        server,
        record_type,
        json!({"success": true, "result": result, "result_info": {"total_count": total}}),
    );
}

fn mount_body(server: &Server, record_type: &str, body: Value) {
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(format!("/zones/{ZONE}/dns_records")))
            .and(matchers::query_param("type", record_type))
            .respond_with(ResponseTemplate::new(200).set_body_json(body)),
    );
}

struct Run {
    success: bool,
    out: String,
}

fn run(tmp: &Path, server: &Server) -> Run {
    let tasks = repo::path(TASKS).display().to_string();
    let play = json!([{
        "hosts": "localhost", "connection": "local", "gather_facts": false,
        "vars": {
            "_cf_api": server.url(),
            "_zone_id": ZONE,
            "_cf": {"api_token": TOKEN},
            "_mail_records": declared(),
            "_mail_guard_script": repo::path(MAIL_GUARD).display().to_string(),
        },
        "tasks": [
            {"name": "Run the lookup", "ansible.builtin.include_tasks": tasks},
            {"name": "Harness: print the result", "ansible.builtin.debug": {"var": "_mail_ids"}},
        ],
    }]);
    let path = playbook::write(tmp, "p.yml", &play);
    let mut cmd = process::ansible_playbook(tmp, "localhost,", &path.display().to_string());
    let output = process::run(&mut cmd);
    Run {
        success: output.status.success(),
        out: process::output_text(&output),
    }
}

#[test]
fn each_declared_record_is_read_with_the_token_and_matched_to_one_import() {
    let tmp = TempDir::new().unwrap();
    let server = Server::start();
    mount(
        &server,
        "MX",
        json!([{"id": MX_ID, "type": "MX", "name": "example.test", "content": "mx1.example.test",
                "priority": 10}]),
    );
    mount(
        &server,
        "TXT",
        json!([{"id": SPF_ID, "type": "TXT", "name": "example.test", "content": "v=spf1 -all"}]),
    );
    let run = run(tmp.path(), &server);
    assert!(run.success, "{}", run.out);
    assert!(run.out.contains("\"ok\": true"), "{}", run.out);
    for (key, id) in [("mx1", MX_ID), ("spf", SPF_ID)] {
        assert!(
            run.out
                .contains(&format!("cloudflare_dns_record.mail[\\\"{key}\\\"]")),
            "{key}: {}",
            run.out
        );
        assert!(run.out.contains(id), "{key}: {}", run.out);
    }
    let requests = server.requests();
    assert_eq!(requests.len(), 2);
    let mut types = vec![];
    for request in &requests {
        assert_eq!(
            request
                .headers
                .get("authorization")
                .and_then(|v| v.to_str().ok()),
            Some(format!("Bearer {TOKEN}").as_str())
        );
        let query: Vec<(String, String)> = request
            .url
            .query_pairs()
            .map(|(k, v)| (k.into_owned(), v.into_owned()))
            .collect();
        let get = |k: &str| query.iter().find(|(q, _)| q == k).map(|(_, v)| v.clone());
        assert_eq!(get("name").as_deref(), Some("example.test"));
        assert_eq!(get("per_page").as_deref(), Some("100"));
        types.push(get("type").unwrap());
    }
    types.sort();
    assert_eq!(types, ["MX", "TXT"]);
    assert!(!run.out.contains(TOKEN), "{}", run.out);
}

#[test]
fn a_record_with_no_live_match_fails_naming_the_key_and_never_the_token() {
    let tmp = TempDir::new().unwrap();
    let server = Server::start();
    mount(
        &server,
        "MX",
        json!([{"id": MX_ID, "type": "MX", "name": "example.test", "content": "mx1.example.test",
                "priority": 10}]),
    );
    mount(&server, "TXT", json!([]));
    let run = run(tmp.path(), &server);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.out.contains("Cloudflare mail record lookup refused"),
        "{}",
        run.out
    );
    assert!(run.out.contains("'key': 'spf'"), "{}", run.out);
    assert!(run.out.contains("no_match"), "{}", run.out);
    assert!(!run.out.contains(TOKEN), "{}", run.out);
}

#[test]
fn a_lookup_that_is_not_the_whole_answer_fails_as_incomplete_naming_the_key() {
    let spf =
        json!([{"id": SPF_ID, "type": "TXT", "name": "example.test", "content": "v=spf1 -all"}]);
    for (case, body) in [
        (
            "more records than returned",
            json!({"success": true, "result": spf, "result_info": {"total_count": 2}}),
        ),
        ("no result_info", json!({"success": true, "result": spf})),
    ] {
        let tmp = TempDir::new().unwrap();
        let server = Server::start();
        mount(
            &server,
            "MX",
            json!([{"id": MX_ID, "type": "MX", "name": "example.test", "content": "mx1.example.test",
                    "priority": 10}]),
        );
        mount_body(&server, "TXT", body);
        let run = run(tmp.path(), &server);
        assert!(!run.success, "{case}: {}", run.out);
        assert!(
            run.out.contains("Cloudflare mail record lookup refused"),
            "{case}: {}",
            run.out
        );
        assert!(run.out.contains("'key': 'spf'"), "{case}: {}", run.out);
        assert!(run.out.contains("incomplete_lookup"), "{case}: {}", run.out);
        assert!(!run.out.contains("'key': 'mx1'"), "{case}: {}", run.out);
        assert!(!run.out.contains(TOKEN), "{case}: {}", run.out);
    }
}
