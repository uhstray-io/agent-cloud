//! The production test mail of Deploy Plane and Deploy o11y (AC-1486), run through ansible-playbook on localhost.
//!
//! - Plane: the Phase 4 block "Production test mail: send a test mail from the Plane worker to the inventory's
//!   recipient", taken from `platform/playbooks/deploy-plane.yml` unchanged, run in a wrapper play that carries the verify
//!   play's own vars (so `_plane_worker_names` reads the block's `ps`) and a fake `podman`. It sends once, from the one
//!   worker, to the inventory's `smtp_test_recipient`, only with mail on, `mail_test_send` true, a production inventory
//!   and a real run. Mail off, `mail_test_send` false or absent, and a local-dev inventory send nothing; `--check` reports
//!   the send it would make and sends nothing. An undefined, null or blank recipient fails the run, naming
//!   `smtp_test_recipient`, before any call to the engine. Output without `Email successfully sent` fails the run, and so
//!   do zero workers.
//! - o11y: the Phase 3 block "Production test mail: send Grafana's receiver test to the inventory's alert address", taken
//!   from `platform/playbooks/deploy-o11y.yml` unchanged, run in a wrapper play with a fake `podman` that answers the
//!   receiver test. The same gate cases hold, with the recipient `o11y_alert_email`; a receiver status other than `ok`
//!   fails the run.
//! - Static: each block's `when` is exactly the three gates, its first task is the recipient assert with no `when`, and
//!   every task that calls the engine is gated on `not ansible_check_mode`. `ansible.builtin.command` already skips under
//!   `--check`, so the playbook runs cannot see a missing check-mode gate on a send; the static check does.
//!
//! No real mail is sent by these tests. The fixtures use `example.test` addresses and no real address.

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
const MAIL_ON: &str = "(smtp_host | default('', true) | string) | length > 0";
const GATES: [&str; 3] = [
    MAIL_ON,
    "mail_test_send | default(false) | bool",
    "not (groups['all'] | local_dev_inventory)",
];
const RECIPIENT: &str = "ops@example.test";
const WORKER: &str = "plane-worker-1";

static PLANE_PLAYS: LazyLock<Vec<Value>> = LazyLock::new(|| playbook::plays(PLANE));
static O11Y_PLAYS: LazyLock<Vec<Value>> = LazyLock::new(|| playbook::plays(O11Y));

fn play<'a>(plays: &'a [Value], name: &str) -> &'a Value {
    plays
        .iter()
        .find(|p| p["name"] == name)
        .unwrap_or_else(|| panic!("no play named `{name}`"))
}

fn task(play: &Value, name: &str) -> Value {
    play["tasks"]
        .as_array()
        .expect("the play has a task list")
        .iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named `{name}`"))
        .clone()
}

/// The problems with a production block: a `when` other than exactly [`GATES`], a first task that is not an assert on
/// `recipient` with no `when`, or a task calling the engine (`ansible.builtin.command`) that is not gated on
/// `not ansible_check_mode`. Empty when it is as it must be.
fn problems(block: &Value, recipient: &str) -> Vec<String> {
    let mut out = Vec::new();
    let when: Vec<&str> = block["when"]
        .as_array()
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default();
    if when != GATES {
        out.push(format!("the block's `when` is {when:?}, not {GATES:?}"));
    }
    let kids = block["block"].as_array().cloned().unwrap_or_default();
    match kids.first() {
        Some(first)
            if first["ansible.builtin.assert"]["that"][0]
                == json!(format!(
                    "({recipient} | default('', true) | string | trim) | length > 0"
                ))
                && first.get("when").is_none() => {}
        _ => out.push(format!(
            "the first task is not an ungated assert on `{recipient}`"
        )),
    }
    let commands: Vec<&Value> = kids
        .iter()
        .filter(|k| k.get("ansible.builtin.command").is_some())
        .collect();
    if commands.is_empty() {
        out.push("the block calls no command".to_owned());
    }
    for k in commands {
        if k["when"] != json!("not ansible_check_mode") {
            out.push(format!(
                "`{}` is not gated on `not ansible_check_mode`",
                k["name"].as_str().unwrap_or("a command")
            ));
        }
    }
    out
}

#[test]
fn each_production_block_holds_its_gates_and_gates_every_command_on_a_real_run() {
    let plane = task(play(&PLANE_PLAYS, PLANE_PLAY), PLANE_BLOCK);
    assert_eq!(
        problems(&plane, "smtp_test_recipient"),
        Vec::<String>::new()
    );
    let o11y = task(play(&O11Y_PLAYS, O11Y_PLAY), O11Y_BLOCK);
    assert_eq!(problems(&o11y, "o11y_alert_email"), Vec::<String>::new());

    // Near misses: each is refused.
    for (block, recipient) in [(&plane, "smtp_test_recipient"), (&o11y, "o11y_alert_email")] {
        for drop in 0..3 {
            let mut broken = block.clone();
            broken["when"].as_array_mut().expect("a list").remove(drop);
            assert!(
                !problems(&broken, recipient).is_empty(),
                "gate {drop} dropped"
            );
        }
        let mut ungated = block.clone();
        for k in ungated["block"].as_array_mut().expect("a block") {
            if k.get("ansible.builtin.command").is_some() {
                k.as_object_mut().expect("a task").remove("when");
            }
        }
        assert!(
            !problems(&ungated, recipient).is_empty(),
            "an ungated command"
        );
        let mut late = block.clone();
        late["block"].as_array_mut().expect("a block").remove(0);
        assert!(
            !problems(&late, recipient).is_empty(),
            "no recipient assert"
        );
    }
}

/// One run: whether it passed, its output, and the `exec` calls the fake engine received.
struct Run {
    ok: bool,
    out: String,
    execs: Vec<String>,
}

/// One case: the inventory host, mail on, the `mail_test_send` extra var (None: absent), the recipient (None:
/// undefined), check mode, and what the fake engine prints for `ps` and `exec`.
#[derive(Clone)]
struct Case {
    host: &'static str,
    mail_on: bool,
    opt_in: Option<&'static str>,
    recipient: Option<Value>,
    check: bool,
    ps: String,
    exec: String,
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
        host: "plane-prod",
        mail_on: true,
        opt_in: Some("true"),
        recipient: Some(json!(RECIPIENT)),
        check: false,
        ps: workers(1),
        exec: "Sending test email\nEmail successfully sent\n".to_owned(),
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

fn o11y_case() -> Case {
    Case {
        host: "o11y-prod",
        exec: receivers(&["ok"]),
        ps: String::new(),
        ..plane_case()
    }
}

/// Runs `block` in a wrapper play with `vars`, against `case`, with a fake engine.
fn run(block: Value, mut vars: Value, recipient_var: &str, case: &Case) -> Run {
    let tmp = TempDir::new().expect("a temp dir");
    let calls = tmp.path().join("podman.calls");
    let ps = tmp.path().join("ps.out");
    let exec = tmp.path().join("exec.out");
    std::fs::write(&ps, &case.ps).expect("ps output");
    std::fs::write(&exec, &case.exec).expect("exec output");
    let body = format!(
        "printf '%s\\n' \"$*\" >> '{}'\ncase \"$1\" in ps) cat '{}' ;; *) cat '{}' ;; esac\n",
        calls.display(),
        ps.display(),
        exec.display()
    );
    let _ = process::fake_bin(tmp.path(), &[("podman", &body)]);
    let engine = tmp.path().join("fakebin").join("podman");
    vars["_engine"] = json!(engine.display().to_string());

    let mut host = json!({"ansible_connection": "local", "compose_working_dir": "/srv/plane"});
    if case.mail_on {
        host["smtp_host"] = json!("smtp.example.test");
    }
    if let Some(r) = &case.recipient {
        host[recipient_var] = r.clone();
    }
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {case.host: host}}}),
    );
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

/// The near-miss cases every gate must skip: mail off, opt-in false, opt-in absent, a local-dev inventory, `--check`.
fn near_misses(base: &Case, local_host: &'static str) -> Vec<(&'static str, Case)> {
    vec![
        (
            "mail off",
            Case {
                mail_on: false,
                ..base.clone()
            },
        ),
        (
            "mail_test_send=false",
            Case {
                opt_in: Some("false"),
                ..base.clone()
            },
        ),
        (
            "mail_test_send absent",
            Case {
                opt_in: None,
                ..base.clone()
            },
        ),
        (
            "local-dev inventory",
            Case {
                host: local_host,
                ..base.clone()
            },
        ),
        (
            "--check",
            Case {
                check: true,
                ..base.clone()
            },
        ),
    ]
}

fn sends_nothing(label: &str, r: &Run) {
    assert!(r.ok, "{label}: {}", r.out);
    assert!(r.execs.is_empty(), "{label}: {:?} {}", r.execs, r.out);
    assert!(r.out.contains("SENTINEL reached"), "{label}: {}", r.out);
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
fn plane_sends_nothing_when_any_gate_is_closed() {
    for (label, case) in near_misses(&plane_case(), "plane-local") {
        let r = run_plane(&case);
        sends_nothing(label, &r);
        if case.check {
            assert!(
                r.out.contains(&format!(
                    "Check mode: a real run would send one test mail from the Plane worker to smtp_test_recipient = {RECIPIENT}."
                )),
                "{}",
                r.out
            );
        }
    }
}

#[test]
fn plane_without_a_recipient_fails_before_any_send() {
    for (label, recipient) in [
        ("undefined", None),
        ("null", Some(Value::Null)),
        ("blank", Some(json!("  "))),
    ] {
        for check in [false, true] {
            let r = run_plane(&Case {
                recipient: recipient.clone(),
                check,
                ..plane_case()
            });
            assert!(!r.ok, "{label} (check {check}): {}", r.out);
            assert!(r.execs.is_empty(), "{label} (check {check}): {}", r.out);
            assert!(
                r.out
                    .contains("smtp_test_recipient is undefined, null or blank"),
                "{label} (check {check}): {}",
                r.out
            );
        }
    }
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
    let body: Value =
        serde_json::from_str(&sent[sent.find("{\"receivers\"").expect("the request body")..])
            .expect("the request body is JSON");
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
fn o11y_sends_nothing_when_any_gate_is_closed() {
    for (label, case) in near_misses(&o11y_case(), "o11y-local") {
        let r = run_o11y(&case);
        sends_nothing(label, &r);
        if case.check {
            assert!(
                r.out.contains(&format!(
                    "Check mode: a real run would send one test mail through Grafana's receiver agent-cloud-ops to o11y_alert_email = {RECIPIENT}."
                )),
                "{}",
                r.out
            );
        }
    }
}

#[test]
fn o11y_without_an_alert_address_fails_before_any_send() {
    for (label, recipient) in [
        ("undefined", None),
        ("null", Some(Value::Null)),
        ("blank", Some(json!("  "))),
    ] {
        for check in [false, true] {
            let r = run_o11y(&Case {
                recipient: recipient.clone(),
                check,
                ..o11y_case()
            });
            assert!(!r.ok, "{label} (check {check}): {}", r.out);
            assert!(r.execs.is_empty(), "{label} (check {check}): {}", r.out);
            assert!(
                r.out
                    .contains("o11y_alert_email is undefined, null or blank"),
                "{label} (check {check}): {}",
                r.out
            );
        }
    }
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
