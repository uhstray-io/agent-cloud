//! The playbook tier of `platform/playbooks/unseal-openbao.yml` (AC-1554).
//!
//! The real playbook file runs through ansible-playbook on localhost against a fake OpenBao (`http::Server`). Each test
//! checks the exact requests the play sends (method and path, in order) and, for the one that sends the key, the body of
//! the POST. The key is a synthetic sentinel: no test holds a real unseal key.
//!
//! - Sealed, then unsealed after the POST: passes, and sends GET seal-status, POST unseal, GET seal-status. The POST body
//!   carries the key from OPENBAO_UNSEAL_KEY. This run is verbose (`-vvv`).
//! - Sealed, still sealed after the POST: fails, and the output names `sealed`.
//! - Already unsealed: passes with one GET and no POST.
//! - Check mode, sealed: passes with one GET and no POST, and says it would send the key.
//! - An empty OPENBAO_UNSEAL_KEY while sealed: fails before any POST.
//! - A sealed instance that is not initialized, one with t 2, and one with n 3: each fails before any POST.
//! - An extra var `OPENBAO_UNSEAL_KEY` with an empty environment variable: fails before any POST, and the extra var never
//!   reaches the output.
//! - An `openbao_addr` extra var, even one naming the declared address: refused before any request.
//!
//! Every run asserts that the key never appears in the output (`seed::assert_never_printed`).

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, seed};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/unseal-openbao.yml";
const STATUS: &str = "/v1/sys/seal-status";
const UNSEAL: &str = "/v1/sys/unseal";
/// A synthetic stand-in for the unseal key. It is never a real key.
const KEY: &str = "SENTINEL-UNSEAL-KEY";
/// A synthetic extra var with the same name as the environment variable. It must never be sent.
const EXTRA_KEY: &str = "SENTINEL-EXTRA-UNSEAL-KEY";

/// The seal-status answer of an instance with these fields.
fn status(sealed: bool, initialized: bool, t: u64, n: u64) -> Value {
    json!({"sealed": sealed, "initialized": initialized, "t": t, "n": n, "progress": 0})
}

/// The production shape: initialized, one share, threshold one.
fn production(sealed: bool) -> Value {
    status(sealed, true, 1, 1)
}

/// Mounts the seal-status answers in order and the unseal POST. The first GET answers `before`. A second GET answers
/// `after`, when given. The POST answers 200. Any other request is unmatched and is recorded.
fn mount_api(server: &Server, before: Value, after: Option<Value>) {
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(STATUS))
            .respond_with(seed::reply(200, &before))
            .up_to_n_times(1)
            .with_priority(1),
    );
    if let Some(after) = after.clone() {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(STATUS))
                .respond_with(seed::reply(200, &after))
                .with_priority(2),
        );
    }
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(UNSEAL))
            .respond_with(seed::reply(200, &after.unwrap_or(before))),
    );
}

/// Runs the unseal play against `server`. `key` sets OPENBAO_UNSEAL_KEY in the environment, or leaves it unset when
/// `None`. `extra` is a JSON object passed as `-e`. `check` adds `--check`, and `verbose` adds `-vvv`. Returns whether the
/// run passed and its output. Panics if the key appears in the output.
fn run(
    server: &Server,
    key: Option<&str>,
    extra: Option<&str>,
    check: bool,
    verbose: bool,
) -> (bool, String) {
    let dir = TempDir::new().unwrap();
    let inventory = playbook::write(
        dir.path(),
        "inventory.json",
        &json!({"all": {"vars": {"openbao_addr": server.url()}}}),
    );
    let mut cmd = process::ansible_playbook(
        dir.path(),
        &inventory.display().to_string(),
        &repo::path(PLAYBOOK).display().to_string(),
    );
    cmd.args(["-c", "local"]);
    if let Some(extra) = extra {
        cmd.args(["-e", extra]);
    }
    if check {
        cmd.arg("--check");
    }
    if verbose {
        cmd.arg("-vvv");
    }
    // The stock callback on purpose: stricter than production's redact_requests (MISTAKES 4.6).
    cmd.env("ANSIBLE_STDOUT_CALLBACK", "default");
    if let Some(key) = key {
        cmd.env("OPENBAO_UNSEAL_KEY", key);
    }
    let out = process::run(&mut cmd);
    let output = process::output_text(&out);
    seed::assert_never_printed(&output, &[("OPENBAO_UNSEAL_KEY", KEY)]);
    (out.status.success(), output)
}

/// Every request as "METHOD path", in arrival order.
fn sent(server: &Server) -> Vec<(String, String)> {
    seed::recorded(server)
}

fn get_status() -> (String, String) {
    ("GET".to_owned(), STATUS.to_owned())
}

fn post_unseal() -> (String, String) {
    ("POST".to_owned(), UNSEAL.to_owned())
}

#[test]
fn a_sealed_instance_is_unsealed_with_the_key_and_the_run_proves_it() {
    let server = Server::start();
    mount_api(&server, production(true), Some(production(false)));

    let (ok, output) = run(&server, Some(KEY), None, false, true);

    assert!(ok, "{output}");
    assert_eq!(
        sent(&server),
        vec![get_status(), post_unseal(), get_status()]
    );
    let posts: Vec<_> = server
        .requests()
        .into_iter()
        .filter(|r| r.method.as_str() == "POST")
        .collect();
    assert_eq!(posts.len(), 1, "{output}");
    assert_eq!(seed::json_body(&posts[0]), json!({"key": KEY}));
    assert!(output.contains("as config file"), "verbose: {output}");
}

#[test]
fn a_sealed_instance_that_stays_sealed_after_the_post_fails_and_names_sealed() {
    let server = Server::start();
    mount_api(&server, production(true), Some(production(true)));

    let (ok, output) = run(&server, Some(KEY), None, false, false);

    assert!(!ok, "{output}");
    assert_eq!(
        sent(&server),
        vec![get_status(), post_unseal(), get_status()]
    );
    assert!(output.contains("still sealed"), "{output}");
}

#[test]
fn an_unsealed_instance_is_left_alone_with_one_read_and_no_post() {
    let server = Server::start();
    mount_api(&server, production(false), None);

    let (ok, output) = run(&server, Some(KEY), None, false, false);

    assert!(ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(output.contains("already unsealed"), "{output}");
}

#[test]
fn check_mode_on_a_sealed_instance_reads_status_and_never_sends_the_key() {
    let server = Server::start();
    mount_api(&server, production(true), None);

    let (ok, output) = run(&server, Some(KEY), None, true, false);

    assert!(ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(output.contains("would send the unseal key"), "{output}");
}

#[test]
fn an_empty_unseal_key_on_a_sealed_instance_fails_before_any_post() {
    let server = Server::start();
    mount_api(&server, production(true), None);

    let (ok, output) = run(&server, Some(""), None, false, false);

    assert!(!ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(
        output.contains("the OpenBao unseal key is empty"),
        "{output}"
    );
}

#[test]
fn an_uninitialized_instance_fails_before_any_post() {
    let server = Server::start();
    mount_api(&server, status(true, false, 1, 1), None);

    let (ok, output) = run(&server, Some(KEY), None, false, false);

    assert!(!ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(output.contains("not initialized"), "{output}");
}

#[test]
fn a_threshold_other_than_one_fails_before_any_post() {
    let server = Server::start();
    mount_api(&server, status(true, true, 2, 1), None);

    let (ok, output) = run(&server, Some(KEY), None, false, false);

    assert!(!ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(output.contains("threshold 1"), "{output}");
}

#[test]
fn a_share_count_other_than_one_fails_before_any_post() {
    let server = Server::start();
    mount_api(&server, status(true, true, 1, 3), None);

    let (ok, output) = run(&server, Some(KEY), None, false, false);

    assert!(!ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(output.contains("1 share"), "{output}");
}

#[test]
fn an_extra_var_of_the_same_name_never_reaches_the_post_body() {
    let server = Server::start();
    mount_api(&server, production(true), None);
    let extra = json!({"OPENBAO_UNSEAL_KEY": EXTRA_KEY}).to_string();

    let (ok, output) = run(&server, Some(""), Some(&extra), false, false);

    assert!(!ok, "{output}");
    assert_eq!(sent(&server), vec![get_status()]);
    assert!(!output.contains(EXTRA_KEY), "the extra var was printed");
}

#[test]
fn an_openbao_address_given_as_an_extra_var_is_refused_before_any_request() {
    let server = Server::start();
    mount_api(&server, production(true), Some(production(false)));
    // The extra var names the same address the inventory declares, so only the name refuses.
    let extra = json!({"openbao_addr": server.url()}).to_string();

    let (ok, output) = run(&server, Some(KEY), Some(&extra), false, false);

    assert!(!ok, "{output}");
    assert!(sent(&server).is_empty(), "a request was sent");
    assert!(
        output.contains("openbao_addr was given as an extra var"),
        "{output}"
    );
}
