//! The production test mail of Deploy Authentik, Deploy Plane and Deploy o11y (AC-1486), run through ansible-playbook on
//! localhost. This module holds the one structural checker and the one run harness for the three production blocks;
//! Authentik's runs live in `suite/authentik_mail_playbook.rs` and call the harness here.
//!
//! - Static: each block's `when` is exactly the three gates (mail on, `mail_test_send` true, not a local-dev inventory),
//!   its first task is an assert on its recipient variable with no `when` (so it runs in check mode too) and a failure
//!   message that names the variable, its second task is a debug gated on `ansible_check_mode`, every task that calls the
//!   engine is gated on `not ansible_check_mode`, and its last task is a debug with that gate. `ansible.builtin.command`
//!   already skips under `--check`, so the playbook runs cannot see a missing check-mode gate on a send; the static check
//!   does. The exact `when` is what covers Plane's and o11y's gates beyond the one closed-gate run each keeps below.
//! - Plane: the Phase 4 block "Production test mail: send a test mail from the Plane worker to the inventory's
//!   recipient", taken from `platform/playbooks/deploy-plane.yml` unchanged, run in a wrapper play that carries the verify
//!   play's own vars (so `_plane_worker_names` reads the block's `ps`) and a fake `podman`. With every gate open it sends
//!   once, from the one worker, to the inventory's `smtp_test_recipient`. With `mail_test_send` false it sends nothing.
//!   One run against three hosts whose recipient is undefined, null and blank fails on each host, naming
//!   `smtp_test_recipient`, before any call to the engine; one `--check` run with a blank recipient fails the same way.
//!   Output without `Email successfully sent` fails the run, and so do zero workers.
//! - o11y: the Phase 3 block "Production test mail: send Grafana's receiver test to the inventory's alert address", taken
//!   from `platform/playbooks/deploy-o11y.yml` unchanged, run in a wrapper play with a fake `podman` that answers the
//!   receiver test. The same send run, the one closed-gate run and the recipient runs hold, with the recipient `o11y_alert_email`; a receiver
//!   status other than `ok` fails the run.
//!
//! No real mail is sent by these tests. The fixtures use `example.test` addresses and no real address.

use crate::authentik_mail::MAIL_ON;
use agent_cloud_tests::{playbook, process};
use serde_json::{Value, json};
use std::sync::LazyLock;
use tempfile::TempDir;

const PLANE: &str = "platform/playbooks/deploy-plane.yml";
const PLANE_PLAY: &str = "Phase 4: Verify plane";
const PLANE_BLOCK: &str =
    "Production test mail: send a test mail from the Plane worker to the inventory's recipient";
const O11Y: &str = "platform/playbooks/deploy-o11y.yml";
const O11Y_PLAY: &str = "Phase 3: Verify o11y";
const O11Y_BLOCK: &str =
    "Production test mail: send Grafana's receiver test to the inventory's alert address";
/// The three gates of every production block, in the order the playbooks write them: mail on, opted in, not local-dev.
const GATES: [&str; 3] = [
    MAIL_ON,
    "mail_test_send | default(false) | bool",
    "not (groups['all'] | local_dev_inventory)",
];
/// The recipient of the production runs.
pub(crate) const RECIPIENT: &str = "ops@example.test";
const WORKER: &str = "plane-worker-1";
/// A recipient naming an environment variable the test runner sets (`LANG=C`): expanded on the target, it would read
/// `ops+C@example.test`, so the mail would go to another address.
const DOLLAR_RECIPIENT: &str = "ops+$LANG@example.test";

static PLANE_PLAYS: LazyLock<Vec<Value>> = LazyLock::new(|| playbook::plays(PLANE));
static O11Y_PLAYS: LazyLock<Vec<Value>> = LazyLock::new(|| playbook::plays(O11Y));
static AUTHENTIK_PLAYS: LazyLock<Vec<Value>> =
    LazyLock::new(|| playbook::plays(crate::authentik_mail::PLAYBOOK));

/// The play named `name` of `plays`.
fn play<'a>(plays: &'a [Value], name: &str) -> &'a Value {
    plays
        .iter()
        .find(|p| p["name"] == name)
        .unwrap_or_else(|| panic!("no play named `{name}`"))
}

/// The task named `name` of `play`.
fn task(play: &Value, name: &str) -> Value {
    play["tasks"]
        .as_array()
        .expect("the play has a task list")
        .iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named `{name}`"))
        .clone()
}

/// The problems with a production block whose recipient variable is `recipient`: a `when` other than exactly [`GATES`];
/// a first task that is not an assert that `recipient` is not blank, with no `when` and a failure message naming
/// `recipient`; a second task that is not a debug gated on `ansible_check_mode`; no task calling the engine
/// (`ansible.builtin.command`), or one not gated on `not ansible_check_mode`; an `exec` command (the send, which carries
/// the recipient) without `expand_argument_vars: false`; a last task that is not a debug gated on
/// `not ansible_check_mode`. Empty when it is as it must be.
pub(crate) fn problems(block: &Value, recipient: &str) -> Vec<String> {
    let mut out = Vec::new();
    if block["when"] != json!(GATES) {
        out.push(format!(
            "the block's `when` is {}, not exactly {GATES:?}",
            block["when"]
        ));
    }
    let kids = block["block"].as_array().cloned().unwrap_or_default();
    let assert = kids.first().map(|k| &k["ansible.builtin.assert"]);
    let that = json!([format!(
        "({recipient} | default('', true) | string | trim) | length > 0"
    )]);
    if assert.map(|a| &a["that"]) != Some(&that) {
        out.push(format!(
            "the first task does not assert a non-blank `{recipient}`"
        ));
    }
    if kids.first().is_some_and(|k| k.get("when").is_some()) {
        out.push("the recipient assert has a `when`: it must run in check mode too".to_owned());
    }
    if !assert
        .and_then(|a| a["fail_msg"].as_str())
        .is_some_and(|m| m.contains(recipient))
    {
        out.push(format!(
            "the recipient assert's message does not name `{recipient}`"
        ));
    }
    let debug_gated = |k: Option<&Value>, gate: &str| {
        k.is_some_and(|k| k.get("ansible.builtin.debug").is_some() && k["when"] == json!(gate))
    };
    if !debug_gated(kids.get(1), "ansible_check_mode") {
        out.push("the second task is not a debug gated on `ansible_check_mode`".to_owned());
    }
    if kids.len() < 3 || !debug_gated(kids.last(), "not ansible_check_mode") {
        out.push("the last task is not a debug gated on `not ansible_check_mode`".to_owned());
    }
    let commands: Vec<&Value> = kids
        .iter()
        .filter(|k| k.get("ansible.builtin.command").is_some())
        .collect();
    if commands.is_empty() {
        out.push("the block calls no command".to_owned());
    }
    for k in commands {
        let name = k["name"].as_str().unwrap_or("a command");
        if k["when"] != json!("not ansible_check_mode") {
            out.push(format!("`{name}` is not gated on `not ansible_check_mode`"));
        }
        let command = &k["ansible.builtin.command"];
        let execs = command["argv"]
            .as_array()
            .is_some_and(|argv| argv.contains(&json!("exec")));
        if execs && command["expand_argument_vars"] != json!(false) {
            out.push(format!(
                "`{name}` does not set `expand_argument_vars: false`: a `$` in the recipient would be expanded"
            ));
        }
    }
    out
}

/// The three production blocks, each with its recipient variable.
fn blocks() -> Vec<(Value, &'static str)> {
    vec![
        (
            task(
                play(&AUTHENTIK_PLAYS, crate::authentik_mail::PHASE3),
                crate::authentik_mail::PROD,
            ),
            "smtp_test_recipient",
        ),
        (
            task(play(&PLANE_PLAYS, PLANE_PLAY), PLANE_BLOCK),
            "smtp_test_recipient",
        ),
        (
            task(play(&O11Y_PLAYS, O11Y_PLAY), O11Y_BLOCK),
            "o11y_alert_email",
        ),
    ]
}

#[test]
fn each_production_block_holds_its_gates() {
    for (block, recipient) in blocks() {
        assert_eq!(
            problems(&block, recipient),
            Vec::<String>::new(),
            "{}",
            block["name"]
        );
    }
}

#[test]
fn the_production_check_refuses_each_break_it_guards_against() {
    for (block, recipient) in blocks() {
        let name = block["name"].as_str().unwrap_or_default().to_owned();
        let refused = |broken: &Value, what: &str| {
            assert!(!problems(broken, recipient).is_empty(), "{name}: {what}");
        };
        for drop in 0..3 {
            let mut broken = block.clone();
            broken["when"].as_array_mut().expect("a list").remove(drop);
            refused(&broken, &format!("gate {drop} dropped"));
        }
        let mut more = block.clone();
        more["when"]
            .as_array_mut()
            .expect("a list")
            .push(json!("false"));
        refused(&more, "an extra gate");
        let mut near = block.clone();
        near["when"][2] = json!("groups['all'] | local_dev_inventory");
        refused(&near, "the local-dev gate without `not`");
        for at in 0..block["block"].as_array().expect("a block").len() {
            if block["block"][at].get("ansible.builtin.command").is_some() {
                let mut ungated = block.clone();
                ungated["block"][at]["when"] = json!("true");
                refused(
                    &ungated,
                    &format!("command {at} without its check-mode gate"),
                );
                if block["block"][at]["ansible.builtin.command"]["argv"]
                    .as_array()
                    .is_some_and(|argv| argv.contains(&json!("exec")))
                {
                    let mut expanding = block.clone();
                    expanding["block"][at]["ansible.builtin.command"]
                        .as_object_mut()
                        .expect("a command")
                        .remove("expand_argument_vars");
                    refused(
                        &expanding,
                        &format!("command {at} without `expand_argument_vars: false`"),
                    );
                }
            }
        }
        let mut gated_assert = block.clone();
        gated_assert["block"][0]["when"] = json!("not ansible_check_mode");
        refused(&gated_assert, "a recipient assert with a `when`");
        let mut other = block.clone();
        other["block"][0]["ansible.builtin.assert"]["that"][0] = json!("true");
        refused(&other, "an assert that is always true");
        let mut silent = block.clone();
        silent["block"][0]["ansible.builtin.assert"]["fail_msg"] = json!("no recipient");
        refused(&silent, "an assert message that names no variable");
        let mut late = block.clone();
        late["block"].as_array_mut().expect("a block").remove(0);
        refused(&late, "no recipient assert");
        let mut swapped = block.clone();
        swapped["block"].as_array_mut().expect("a block").swap(0, 1);
        refused(&swapped, "the report before the assert");
        let mut report = block.clone();
        report["block"][1]["when"] = json!("true");
        refused(&report, "a check-mode report without its gate");
        let mut result = block.clone();
        let last = result["block"].as_array().expect("a block").len() - 1;
        result["block"][last]["when"] = json!("true");
        refused(&result, "a result without its gate");
    }
}

/// One run: whether it passed, its output, and the `exec` calls the fake engine received.
pub(crate) struct Run {
    pub(crate) ok: bool,
    pub(crate) out: String,
    pub(crate) execs: Vec<String>,
}

/// One case: the inventory hosts, each with its recipient (None: undefined), mail on, the `mail_test_send` extra var
/// (None: absent), check mode, what the fake engine prints for `ps` and `exec`, and the exit code of every engine call.
#[derive(Clone)]
pub(crate) struct Case {
    pub(crate) hosts: Vec<(&'static str, Option<Value>)>,
    pub(crate) mail_on: bool,
    pub(crate) opt_in: Option<&'static str>,
    pub(crate) check: bool,
    pub(crate) ps: String,
    pub(crate) exec: String,
    pub(crate) exit: u8,
}

impl Case {
    /// A case with every gate open on the one production host `host`, sending to [`RECIPIENT`].
    pub(crate) fn open(host: &'static str) -> Case {
        Case {
            hosts: vec![(host, Some(json!(RECIPIENT)))],
            mail_on: true,
            opt_in: Some("true"),
            check: false,
            ps: String::new(),
            exec: String::new(),
            exit: 0,
        }
    }
}

fn workers(n: usize) -> String {
    let list: Vec<Value> = (0..n)
        .map(|i| json!({"Names": [format!("plane-worker-{}", i + 1)], "Labels": {"com.docker.compose.service": "worker"}}))
        .chain(std::iter::once(
            json!({"Names": ["plane-beat-worker-1"], "Labels": {"com.docker.compose.service": "beat-worker"}}),
        ))
        .collect();
    Value::Array(list).to_string()
}

fn plane_case() -> Case {
    Case {
        ps: workers(1),
        exec: "Sending test email\nEmail successfully sent\n".to_owned(),
        ..Case::open("plane-prod")
    }
}

fn receivers(statuses: &[&str]) -> String {
    let configs: Vec<Value> = statuses
        .iter()
        .map(|s| json!({"name": "agent-cloud-ops", "uid": "x", "status": s}))
        .collect();
    json!({"receivers": [{"name": "agent-cloud-ops", "grafana_managed_receiver_configs": configs}]})
        .to_string()
}

/// The JSON request body of an o11y engine call recorded as `sent`.
fn o11y_request_body(sent: &str) -> Value {
    serde_json::from_str(&sent[sent.find("{\"receivers\"").expect("the request body")..])
        .expect("the request body is JSON")
}

fn o11y_case() -> Case {
    Case {
        exec: receivers(&["ok"]),
        ..Case::open("o11y-prod")
    }
}

/// Runs `block` in a wrapper play with `vars`, against `case`, with a fake engine.
pub(crate) fn run(block: Value, mut vars: Value, recipient_var: &str, case: &Case) -> Run {
    let tmp = TempDir::new().expect("a temp dir");
    let calls = tmp.path().join("podman.calls");
    let ps = tmp.path().join("ps.out");
    let exec = tmp.path().join("exec.out");
    std::fs::write(&ps, &case.ps).expect("ps output");
    std::fs::write(&exec, &case.exec).expect("exec output");
    let body = format!(
        "printf '%s\\n' \"$*\" >> '{}'\ncase \"$1\" in ps) cat '{}' ;; *) cat '{}' ;; esac\nexit {}\n",
        calls.display(),
        ps.display(),
        exec.display(),
        case.exit
    );
    let _ = process::fake_bin(tmp.path(), &[("podman", &body)]);
    let engine = tmp.path().join("fakebin").join("podman");
    vars["_engine"] = json!(engine.display().to_string());

    let mut hosts = serde_json::Map::new();
    for (name, recipient) in &case.hosts {
        let mut host = json!({"ansible_connection": "local", "compose_working_dir": "/srv/plane"});
        if case.mail_on {
            host["smtp_host"] = json!("smtp.example.test");
        }
        if let Some(r) = recipient {
            host[recipient_var] = r.clone();
        }
        hosts.insert((*name).to_owned(), host);
    }
    let inv = playbook::write(tmp.path(), "inv.json", &json!({"all": {"hosts": hosts}}));
    let wrapper = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "vars": vars,
        "tasks": [
            block,
            {"name": "Positive control", "ansible.builtin.debug": {"msg": "SENTINEL reached"}},
        ],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &wrapper);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if case.check {
        cmd.arg("--check");
    }
    if let Some(o) = case.opt_in {
        cmd.args(["-e", &format!("mail_test_send={o}")]);
    }
    let output = process::run(&mut cmd);
    let execs = std::fs::read_to_string(&calls)
        .unwrap_or_default()
        .lines()
        .filter(|l| l.starts_with("exec "))
        .map(str::to_owned)
        .collect();
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
        execs,
    }
}

fn run_plane(case: &Case) -> Run {
    let p = play(&PLANE_PLAYS, PLANE_PLAY);
    run(
        task(p, PLANE_BLOCK),
        p["vars"].clone(),
        "smtp_test_recipient",
        case,
    )
}

fn run_o11y(case: &Case) -> Run {
    run(
        task(play(&O11Y_PLAYS, O11Y_PLAY), O11Y_BLOCK),
        json!({}),
        "o11y_alert_email",
        case,
    )
}

/// Asserts that `r` passed, called no engine `exec` and reached the play's last task.
pub(crate) fn sends_nothing(label: &str, r: &Run) {
    assert!(r.ok, "{label}: {}", r.out);
    assert!(r.execs.is_empty(), "{label}: {:?} {}", r.execs, r.out);
    assert!(r.out.contains("SENTINEL reached"), "{label}: {}", r.out);
}

/// The recipient matrix of one service, in two runs of `run` from `base` (whose one host is replaced). A real run against
/// three hosts, `{prefix}-undefined`, `{prefix}-null` and `{prefix}-blank`, whose `var` is undefined, null and blank:
/// each host fails, naming `var`, and the engine is never called. A `--check` run with one blank host fails the same way,
/// so the assert runs in check mode too.
pub(crate) fn recipient_fails_before_any_send(
    run: impl Fn(&Case) -> Run,
    base: &Case,
    hosts: [&'static str; 3],
    var: &str,
) {
    let message = format!("{var} is undefined, null or blank");
    let r = run(&Case {
        hosts: vec![
            (hosts[0], None),
            (hosts[1], Some(Value::Null)),
            (hosts[2], Some(json!("  "))),
        ],
        ..base.clone()
    });
    assert!(!r.ok, "{}", r.out);
    assert!(r.execs.is_empty(), "{:?} {}", r.execs, r.out);
    for host in hosts {
        let line = r
            .out
            .lines()
            .find(|l| l.starts_with(&format!("fatal: [{host}]")))
            .unwrap_or_else(|| panic!("{host} did not fail: {}", r.out));
        assert!(line.contains(&message), "{host}: {line}");
    }
    let r = run(&Case {
        hosts: vec![(hosts[2], Some(json!("  ")))],
        check: true,
        ..base.clone()
    });
    assert!(!r.ok, "--check: {}", r.out);
    assert!(r.execs.is_empty(), "--check: {}", r.out);
    assert!(r.out.contains(&message), "--check: {}", r.out);
}

#[test]
fn plane_with_every_gate_open_sends_once_from_the_worker_to_the_recipient() {
    let r = run_plane(&plane_case());
    assert!(r.ok, "{}", r.out);
    assert_eq!(
        r.execs,
        vec![format!(
            "exec {WORKER} python manage.py test_email {RECIPIENT}"
        )],
        "{}",
        r.out
    );
    assert!(
        r.out.contains(&format!(
            "Sent a test mail from the Plane worker to {RECIPIENT}: test_email printed 'Email successfully sent'."
        )),
        "{}",
        r.out
    );
    assert!(r.out.contains("SENTINEL reached"), "{}", r.out);
}

#[test]
fn plane_without_the_opt_in_sends_nothing() {
    let r = run_plane(&Case {
        opt_in: Some("false"),
        ..plane_case()
    });
    sends_nothing("mail_test_send=false", &r);
}

#[test]
fn plane_without_a_recipient_fails_before_any_send() {
    recipient_fails_before_any_send(
        run_plane,
        &plane_case(),
        ["plane-undefined", "plane-null", "plane-blank"],
        "smtp_test_recipient",
    );
}

#[test]
fn plane_fails_without_the_success_line() {
    let r = run_plane(&Case {
        exec: "Sending test email\nSMTPAuthenticationError\n".to_owned(),
        ..plane_case()
    });
    assert!(!r.ok, "{}", r.out);
    assert_eq!(r.execs.len(), 1, "{}", r.out);
    assert!(!r.out.contains("SENTINEL reached"), "{}", r.out);
}

#[test]
fn plane_fails_with_zero_workers() {
    let r = run_plane(&Case {
        ps: workers(0),
        ..plane_case()
    });
    assert!(!r.ok, "{}", r.out);
    assert!(r.execs.is_empty(), "{}", r.out);
    assert!(
        r.out
            .contains("expected exactly one Plane worker container, found 0"),
        "{}",
        r.out
    );
}

#[test]
fn o11y_with_every_gate_open_sends_one_receiver_test_to_the_alert_address() {
    let r = run_o11y(&o11y_case());
    assert!(r.ok, "{}", r.out);
    assert_eq!(r.execs.len(), 1, "{:?} {}", r.execs, r.out);
    let sent = &r.execs[0];
    assert!(sent.starts_with("exec o11y-grafana sh -c "), "{sent}");
    let body = o11y_request_body(sent);
    let settings = &body["receivers"][0]["grafana_managed_receiver_configs"][0];
    assert_eq!(settings["type"], "email");
    assert_eq!(settings["settings"]["addresses"], RECIPIENT);
    assert_eq!(
        settings["settings"]["subject"],
        "agent-cloud production test mail"
    );
    assert!(
        r.out.contains(&format!(
            "Sent Grafana's test mail to {RECIPIENT}: receiver statuses ok."
        )),
        "{}",
        r.out
    );
    assert!(r.out.contains("SENTINEL reached"), "{}", r.out);
}

#[test]
fn o11y_without_the_opt_in_sends_nothing() {
    let r = run_o11y(&Case {
        opt_in: Some("false"),
        ..o11y_case()
    });
    sends_nothing("mail_test_send=false", &r);
}

#[test]
fn o11y_without_an_alert_address_fails_before_any_send() {
    recipient_fails_before_any_send(
        run_o11y,
        &o11y_case(),
        ["o11y-undefined", "o11y-null", "o11y-blank"],
        "o11y_alert_email",
    );
}

#[test]
fn o11y_fails_when_a_receiver_status_is_not_ok() {
    let r = run_o11y(&Case {
        exec: receivers(&["ok", "failed"]),
        ..o11y_case()
    });
    assert!(!r.ok, "{}", r.out);
    assert_eq!(r.execs.len(), 1, "{}", r.out);
    assert!(
        r.out
            .contains("Grafana's test mail did not report delivery"),
        "{}",
        r.out
    );
    assert!(!r.out.contains("SENTINEL reached"), "{}", r.out);
}

#[test]
fn plane_sends_a_recipient_holding_a_dollar_unchanged() {
    let r = run_plane(&Case {
        hosts: vec![("plane-prod", Some(json!(DOLLAR_RECIPIENT)))],
        ..plane_case()
    });
    assert!(r.ok, "{}", r.out);
    assert_eq!(
        r.execs,
        vec![format!(
            "exec {WORKER} python manage.py test_email {DOLLAR_RECIPIENT}"
        )],
        "{}",
        r.out
    );
}

#[test]
fn o11y_sends_a_recipient_holding_a_dollar_unchanged() {
    let r = run_o11y(&Case {
        hosts: vec![("o11y-prod", Some(json!(DOLLAR_RECIPIENT)))],
        ..o11y_case()
    });
    assert!(r.ok, "{}", r.out);
    assert_eq!(r.execs.len(), 1, "{:?} {}", r.execs, r.out);
    let sent = &r.execs[0];
    let body = o11y_request_body(sent);
    assert_eq!(
        body["receivers"][0]["grafana_managed_receiver_configs"][0]["settings"]["addresses"],
        DOLLAR_RECIPIENT,
        "{sent}"
    );
    // The container's shell, not Ansible, resolves the admin password: the script reaches it unexpanded.
    assert!(sent.contains("\"$GF_SECURITY_ADMIN_PASSWORD\""), "{sent}");
}
