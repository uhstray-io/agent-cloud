//! The playbook tier of the authentik outbound mail (AC-1125), run through ansible-playbook on localhost.
//!
//! - The render: `platform/services/authentik/deployment/templates/env.j2`, rendered by `ansible.builtin.template` for
//!   each host of one inventory. With `smtp_host` unset, null, false, 0 or an empty string, the render is byte-equal to the
//!   render of a copy of the template with its mail span cut out, and holds no `AUTHENTIK_EMAIL__` name. With it set, the
//!   seven names are written with their stub values, USE_TLS follows `smtp_starttls` (true when unset; "false" and "False"
//!   are false), and the rest of the file is what the mail-off render is.
//! - The proof: the Phase 3 task "Local mail proof: send Authentik's test mail and find it in the catcher", taken from the
//!   deploy playbook unchanged, run in a wrapper play against a fake catcher and a fake `podman`. It sends and passes only on
//!   a local-dev inventory, in a real run, with mail on. It sends to a recipient made for the run and matches only a message
//!   to that recipient: it fails when the catcher holds only an older message, or only a message to another recipient that
//!   the since-time lets through, and when the catcher answers 503. Most runs pin the recipient with an extra var
//!   (`_authentik_mail_recipient`, which outranks the proof's set_fact; a real launch refuses that `_` name), so the fake
//!   catcher can hold a message to it; one run leaves it unpinned and reads the recipient the proof made. An extra
//!   var that overrides one of the catcher read's four inputs is refused by name by the shared task before its read. The
//!   send runs first, because the shared task is included after it, so a refused run may already have sent its test mail.
//!   On the workstation-direct genesis path (`local_compose_cmd` passed as an extra var), the skip report right before the
//!   proof prints its line, and the run sends nothing and reads no catcher.
//!
//! - The production test mail (AC-1486): the Phase 3 block "Production test mail: send Authentik's test mail to the
//!   inventory's recipient", taken from the deploy playbook unchanged, run in a wrapper play with a fake `podman`. It sends
//!   once, to the inventory's `smtp_test_recipient`, only with mail on, `mail_test_send` true, a production inventory and a
//!   real run. Mail off, `mail_test_send` false or absent, and a local-dev inventory send nothing; `--check` reports the
//!   send it would make and sends nothing. An undefined, null or blank recipient fails the run, naming
//!   `smtp_test_recipient`, before any send. A send that exits 1 fails the run. No real mail is sent by these tests.
//!
//! Each proof run ends with a debug line, so a pass shows that the play reached its last task, and a skip cannot be
//! mistaken for a stop that hid a failure. The fixtures use `example.test` addresses and a stub token, and no real address.

use crate::authentik_mail::{ENV, PHASE3, PLAYBOOK, PROD, PROOF, SKIP, mail_span, without};
use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, seed};
use regex::Regex;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::path::Path;
use std::sync::LazyLock;
use tempfile::TempDir;

const TASKS_DIR: &str = "platform/playbooks/tasks";
const LIST: &str = "/api/v1/messages";
/// The sender address of the fixtures (`smtp_from_address`).
const SENDER: &str = "proof@example.test";
/// The recipient pinned for most runs, in place of the one the proof makes.
const PINNED: &str = "mail-proof-pinned@example.test";
const SUBJECT: &str = "authentik Test-Email";
const SMTP_HOST: &str = "smtp.example.test";

/// The secret keys env.j2 reads, each `secrets.<key>` in the template. Every one must be in the stub `secrets`, or the
/// render fails on it.
fn secret_keys() -> BTreeSet<String> {
    let env = std::fs::read_to_string(repo::path(ENV)).expect("env.j2");
    let keys: BTreeSet<String> = Regex::new(r"secrets\.([a-z_]+)")
        .expect("the secret pattern compiles")
        .captures_iter(&env)
        .map(|c| c[1].to_owned())
        .collect();
    assert!(!keys.is_empty(), "env.j2 reads no `secrets.<key>`");
    keys
}

/// The stub `secrets` dict: every key env.j2 reads, each `stub-<key>`.
fn stub_secrets() -> Value {
    let secrets: serde_json::Map<String, Value> = secret_keys()
        .into_iter()
        .map(|key| {
            let value = json!(format!("stub-{key}"));
            (key, value)
        })
        .collect();
    Value::Object(secrets)
}

/// One host of the render run: its name, its `smtp_host` and `smtp_starttls` (None when the variable is undefined), and the
/// USE_TLS value the mail render must hold, or None when mail is off.
type RenderCase = (
    &'static str,
    Option<Value>,
    Option<Value>,
    Option<&'static str>,
);

fn render_cases() -> Vec<RenderCase> {
    vec![
        ("off-unset", None, None, None),
        ("off-null", Some(Value::Null), None, None),
        ("off-false", Some(json!(false)), None, None),
        ("off-zero", Some(json!(0)), None, None),
        ("off-empty", Some(json!("")), None, None),
        (
            "on-starttls-unset",
            Some(json!(SMTP_HOST)),
            None,
            Some("true"),
        ),
        (
            "on-starttls-true",
            Some(json!(SMTP_HOST)),
            Some(json!(true)),
            Some("true"),
        ),
        (
            "on-starttls-false",
            Some(json!(SMTP_HOST)),
            Some(json!(false)),
            Some("false"),
        ),
        (
            "on-starttls-quoted-false",
            Some(json!(SMTP_HOST)),
            Some(json!("false")),
            Some("false"),
        ),
        (
            "on-starttls-capital-false",
            Some(json!(SMTP_HOST)),
            Some(json!("False")),
            Some("false"),
        ),
    ]
}

/// The render run's inventory: one host per case. Every case carries the other three mail settings, so mail off is off
/// with the settings present, not merely unset.
fn render_inventory(cases: &[RenderCase]) -> Value {
    let mut hosts = serde_json::Map::new();
    for (name, smtp_host, starttls, _) in cases {
        let mut vars = json!({
            "smtp_port": 587,
            "smtp_username": "user@example.test",
            "smtp_from_address": "mail@example.test",
        });
        if let Some(host) = smtp_host {
            vars["smtp_host"] = host.clone();
        }
        if let Some(tls) = starttls {
            vars["smtp_starttls"] = tls.clone();
        }
        hosts.insert((*name).to_owned(), vars);
    }
    json!({"all": {
        "vars": {
            "ansible_connection": "local",
            "_platform_admins": [],
            "secrets": stub_secrets(),
        },
        "hosts": hosts,
    }})
}

#[test]
fn the_template_renders_the_mail_settings_only_while_smtp_host_is_set() {
    let cases = render_cases();
    let tmp = TempDir::new().expect("a temp dir");
    let env = repo::path(ENV);
    let off_copy = tmp.path().join("env-off.j2");
    // The mail-off copy: env.j2 with its mail span cut out, as authentik_mail.rs cuts it.
    let text = std::fs::read_to_string(&env).expect("env.j2");
    std::fs::write(&off_copy, without(&text, &mail_span(&text)))
        .expect("the mail-off copy is written");

    let inv = playbook::write(tmp.path(), "inv.json", &render_inventory(&cases));
    let dir = tmp.path().display().to_string();
    let play = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "tasks": [
            {"name": "Render the authentik env", "ansible.builtin.template": {
                "src": env.display().to_string(),
                "dest": format!("{dir}/{{{{ inventory_hostname }}}}.env"),
                "mode": "0600",
            }},
            {"name": "Render the env with the mail span cut out", "ansible.builtin.template": {
                "src": off_copy.display().to_string(),
                "dest": format!("{dir}/{{{{ inventory_hostname }}}}.off.env"),
                "mode": "0600",
            }},
        ],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let output = process::run(&mut process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    ));
    assert!(output.status.success(), "{}", process::output_text(&output));

    for (name, _, _, tls) in cases {
        let render = std::fs::read_to_string(tmp.path().join(format!("{name}.env")))
            .unwrap_or_else(|e| panic!("{name}: {e}"));
        let off = std::fs::read_to_string(tmp.path().join(format!("{name}.off.env")))
            .unwrap_or_else(|e| panic!("{name}: {e}"));
        match tls {
            None => {
                assert_eq!(
                    render, off,
                    "{name}: mail off must render exactly the mail-off copy"
                );
                assert!(
                    !render.contains("AUTHENTIK_EMAIL__"),
                    "{name}: mail off must write no AUTHENTIK_EMAIL__ name"
                );
            }
            Some(tls) => {
                let mail: Vec<String> = render
                    .lines()
                    .filter(|line| line.starts_with("AUTHENTIK_EMAIL__"))
                    .map(str::to_owned)
                    .collect();
                let want = [
                    "AUTHENTIK_EMAIL__HOST=smtp.example.test".to_owned(),
                    "AUTHENTIK_EMAIL__PORT=587".to_owned(),
                    "AUTHENTIK_EMAIL__USERNAME=user@example.test".to_owned(),
                    "AUTHENTIK_EMAIL__PASSWORD=stub-authentik_smtp_token".to_owned(),
                    format!("AUTHENTIK_EMAIL__USE_TLS={tls}"),
                    "AUTHENTIK_EMAIL__FROM=mail@example.test".to_owned(),
                    "AUTHENTIK_EMAIL__TIMEOUT=10".to_owned(),
                ];
                assert_eq!(mail, want, "{name}: the seven mail lines");
                let rest: Vec<&str> = render
                    .lines()
                    .filter(|line| {
                        !line.starts_with("AUTHENTIK_EMAIL__")
                            && !line.starts_with("# --- outbound mail")
                    })
                    .collect();
                assert_eq!(
                    rest,
                    off.lines().collect::<Vec<&str>>(),
                    "{name}: mail on changes only the mail lines and their comment"
                );
            }
        }
    }
}

/// One proof run: what the fake engine was asked to do, how many times the fake catcher was read, and the run's outcome.
struct Proof {
    ok: bool,
    out: String,
    /// The argument line of the fake engine's call, or None when it was never called.
    sent: Option<String>,
    /// Reads of the fake catcher's message list.
    reads: usize,
}

/// One proof case: the inventory host, whether mail is on for it, whether the run is under --check, the messages the fake
/// catcher holds, and the HTTP status it answers with. The read's `mail_captured_api_url` is always the fake catcher's URL;
/// the deploy's literal `http://mailpit:8025` is pinned by the static test.
struct Case {
    host: &'static str,
    mail_on: bool,
    check: bool,
    catcher: Value,
    catcher_status: u16,
}

/// A message as the catcher's list shows it: the fields the proof reads.
fn message(id: &str, to: &str, subject: &str, created: &str) -> Value {
    json!({"ID": id, "To": [{"Name": "", "Address": to}], "Subject": subject, "Created": created})
}

/// A catcher that holds one message to the pinned recipient with the subject, created after any run's start.
fn fresh_catcher() -> Value {
    json!([message("new", PINNED, SUBJECT, "2999-01-01T00:00:00.000Z")])
}

/// The deploy playbook's plays, parsed once per test process: a proof run takes two tasks from it.
static PLAYS: LazyLock<Vec<Value>> = LazyLock::new(|| playbook::plays(PLAYBOOK));

/// The Phase 3 task called `name`, parsed from the deploy playbook unchanged.
fn phase3_task(name: &str) -> Value {
    let phase3 = PLAYS
        .iter()
        .find(|play| play["name"] == PHASE3)
        .unwrap_or_else(|| panic!("{PLAYBOOK}: no play named `{PHASE3}`"));
    phase3["tasks"]
        .as_array()
        .expect("the play has a task list")
        .iter()
        .find(|task| task["name"] == name)
        .unwrap_or_else(|| panic!("no task named `{name}`"))
        .clone()
}

/// The Phase 3 proof task, parsed from the deploy playbook unchanged except for the catcher read's URL, which is set to
/// `url` (the fake catcher).
fn proof_task(url: &str) -> Value {
    let mut task = phase3_task(PROOF);
    let read = task["block"]
        .as_array_mut()
        .expect("the proof is a block")
        .iter_mut()
        .find(|child| child["ansible.builtin.include_tasks"] == "tasks/assert-mail-captured.yml")
        .expect("the proof's catcher read");
    read["vars"]["mail_captured_api_url"] = json!(url);
    task
}

/// The extra var that pins the proof's recipient to [`PINNED`].
fn pin() -> String {
    format!("_authentik_mail_recipient={PINNED}")
}

/// One proof run against `case`, with the recipient pinned: the fake catcher, the fake engine, and the play's outcome.
fn run_proof(case: &Case) -> Proof {
    run_proof_extras(case, &[&pin()])
}

/// [`run_proof`], with `extra` (a `name=value` pair) also passed to ansible-playbook as an extra var. An extra var
/// outranks the inventory's and the play's values, as the `-e` of the genesis command does.
fn run_proof_with(case: &Case, extra: &str) -> Proof {
    run_proof_extras(case, &[&pin(), extra])
}

/// One proof run against `case`, with each of `extras` passed as an extra var.
fn run_proof_extras(case: &Case, extras: &[&str]) -> Proof {
    let tmp = TempDir::new().expect("a temp dir");
    let catcher = Server::start();
    catcher.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(LIST))
            .respond_with(seed::reply(
                case.catcher_status,
                &json!({"total": 0, "messages": case.catcher}),
            )),
    );

    // The fake engine appends the argument line of each call to one file, then exits 0.
    let argv = tmp.path().join("podman.argv");
    let body = format!("printf '%s\\n' \"$*\" >> '{}'", argv.display());
    let _ = process::fake_bin(tmp.path(), &[("podman", &body)]);
    let engine = tmp.path().join("fakebin").join("podman");

    // The proof's include of tasks/assert-mail-captured.yml is relative to the playbook's directory, so the wrapper's
    // directory holds a link to the real task files.
    link_tasks(tmp.path());

    let mut vars = json!({
        "ansible_connection": "local",
        "smtp_from_address": SENDER,
        "mail_captured_retries": 1,
        "mail_captured_delay": 0,
    });
    let catcher_url = catcher.url();
    if case.mail_on {
        vars["smtp_host"] = json!("mailpit");
    }
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {case.host: vars}}}),
    );
    let play = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "vars": {"_engine": engine.display().to_string()},
        "tasks": [
            phase3_task(SKIP),
            proof_task(&catcher_url),
            {"name": "Positive control: the play reached its last task",
             "ansible.builtin.debug": {"msg": "SENTINEL reached"}},
        ],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if case.check {
        cmd.arg("--check");
    }
    for pair in extras {
        cmd.args(["-e", pair]);
    }
    let output = process::run(&mut cmd);
    Proof {
        ok: output.status.success(),
        out: process::output_text(&output),
        sent: std::fs::read_to_string(&argv).ok(),
        reads: reads(&catcher),
    }
}

/// Links `<dir>/tasks` to the repository's task directory, so a relative include resolves as it does in the deploy.
fn link_tasks(dir: &Path) {
    std::os::unix::fs::symlink(repo::path(TASKS_DIR), dir.join("tasks"))
        .expect("the task directory is linked");
}

/// The reads of the catcher's message list.
fn reads(server: &Server) -> usize {
    seed::recorded(server)
        .iter()
        .filter(|(method, path)| method == "GET" && path.starts_with(LIST))
        .count()
}

const SENT: &str = "exec authentik-worker ak test_email mail-proof-pinned@example.test\n";

#[test]
fn the_proof_fails_when_the_catcher_holds_only_an_older_message() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: json!([message("old", PINNED, SUBJECT, "2000-01-01T00:00:00.000Z")]),
        catcher_status: 200,
    };
    let run = run_proof(&case);
    assert!(!run.ok, "{}", run.out);
    assert_eq!(run.sent.as_deref(), Some(SENT), "{}", run.out);
    assert!(
        run.out
            .contains("Require a captured message to the recipient with the subject"),
        "the catcher assertion must be what fails: {}",
        run.out
    );
    assert!(
        run.out.contains(&format!(
            "No message to {PINNED} with subject containing '{SUBJECT}' since "
        )),
        "the failure names the recipient, the subject and the time: {}",
        run.out
    );
    assert!(run.out.contains("1 messages read"), "{}", run.out);
}

#[test]
fn the_proof_sends_from_the_worker_and_passes_on_a_message_created_after_the_send() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: fresh_catcher(),
        catcher_status: 200,
    };
    let run = run_proof(&case);
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent.as_deref(), Some(SENT), "{}", run.out);
    assert_eq!(run.reads, 1, "{}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

/// A message to the sender address with the same subject, created after the run's since-time, is not this run's message: the
/// proof looks only for the recipient it made for the run, so the run fails though the since-time and the subject match.
#[test]
fn a_message_to_another_recipient_that_the_since_time_lets_through_does_not_count() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: json!([message(
            "other",
            SENDER,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
        catcher_status: 200,
    };
    let run = run_proof(&case);
    assert!(!run.ok, "{}", run.out);
    assert_eq!(run.sent.as_deref(), Some(SENT), "{}", run.out);
    assert!(
        run.out.contains(&format!(
            "No message to {PINNED} with subject containing '{SUBJECT}'"
        )),
        "the failure names the run's recipient: {}",
        run.out
    );
}

/// Unpinned, the proof makes its own recipient: `mail-proof-<20 digits>-<number>@` the sender's domain. It sends to that
/// address and looks for it, so the catcher's message to the sender does not count and the run fails.
#[test]
fn unpinned_the_proof_sends_to_a_recipient_made_for_the_run() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: json!([message(
            "sender",
            SENDER,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
        catcher_status: 200,
    };
    let run = run_proof_extras(&case, &[]);
    assert!(!run.ok, "{}", run.out);
    let sent = run.sent.clone().unwrap_or_default();
    assert!(
        Regex::new(
            r"\Aexec authentik-worker ak test_email mail-proof-[0-9]{20}-[0-9]{1,6}@example\.test\n\z"
        )
        .expect("the pattern compiles")
        .is_match(&sent),
        "the send goes to a recipient made for the run, not {sent:?}: {}",
        run.out
    );
    let made = sent.trim_end().rsplit(' ').next().unwrap_or_default();
    assert!(
        run.out
            .contains(&format!("No message to {made} with subject")),
        "the read looks for the recipient the send used: {}",
        run.out
    );
    assert!(run.reads >= 1, "{}", run.out);
}

/// A catcher that answers 503 fails the proof at the catcher assertion, after the send, and names the status.
#[test]
fn the_proof_fails_when_the_catcher_answers_503() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: fresh_catcher(),
        catcher_status: 503,
    };
    let run = run_proof(&case);
    assert!(!run.ok, "{}", run.out);
    assert!(
        run.out.contains("(HTTP 503,"),
        "the failure names the status: {}",
        run.out
    );
    assert_eq!(run.sent.as_deref(), Some(SENT), "{}", run.out);
    assert!(run.reads >= 1, "{}", run.out);
}

/// A case that must send nothing and read no catcher. It must still reach its last task, so a skip cannot pass as a stop.
fn sends_nothing_and_reads_no_catcher(label: &str, case: &Case) {
    let run = run_proof(case);
    assert!(run.ok, "{label}: {}", run.out);
    assert_eq!(run.sent, None, "{label}: {}", run.out);
    assert_eq!(run.reads, 0, "{label}: {}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{label}: {}", run.out);
}

/// A check-mode run of the proof sends nothing and reads no catcher.
#[test]
fn under_check_mode_nothing_is_sent_and_no_catcher_is_read() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: true,
        catcher: fresh_catcher(),
        catcher_status: 200,
    };
    sends_nothing_and_reads_no_catcher("under --check", &case);
}

/// A production inventory sends nothing and reads no catcher, even with mail on.
#[test]
fn a_production_inventory_sends_nothing_and_reads_no_catcher() {
    let case = Case {
        host: "authentik-prod",
        mail_on: true,
        check: false,
        catcher: fresh_catcher(),
        catcher_status: 200,
    };
    sends_nothing_and_reads_no_catcher("on a production inventory", &case);
}

/// With mail off, the proof sends nothing and reads no catcher.
#[test]
fn with_mail_off_nothing_is_sent_and_no_catcher_is_read() {
    let case = Case {
        host: "authentik-local",
        mail_on: false,
        check: false,
        catcher: fresh_catcher(),
        catcher_status: 200,
    };
    sends_nothing_and_reads_no_catcher("with mail off", &case);
}

/// The workstation-direct genesis passes `local_compose_cmd` and deploys with mail on, before the mail catcher exists. The
/// proof is skipped there: the run passes, sends nothing, reads no catcher, and prints the skip report. The catcher holds
/// a fresh message, so a proof that did run would send and read, and the `sent` check would fail.
#[test]
fn on_the_workstation_direct_genesis_path_the_proof_is_skipped_and_says_so() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: fresh_catcher(),
        catcher_status: 200,
    };
    let run = run_proof_with(&case, "local_compose_cmd=podman-compose");
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent, None, "{}", run.out);
    assert_eq!(run.reads, 0, "{}", run.out);
    assert!(
        run.out
            .contains("Local mail proof skipped: workstation-direct genesis"),
        "the skip report is printed: {}",
        run.out
    );
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

/// The recipient of the production runs.
const PROD_RECIPIENT: &str = "ops@example.test";

/// One production run: the opt-in, the recipient (None: undefined), the inventory host, mail on, check mode, and the fake
/// engine's exit code.
struct ProdCase {
    host: &'static str,
    mail_on: bool,
    opt_in: Option<&'static str>,
    recipient: Option<Value>,
    check: bool,
    exit: u8,
}

fn prod_case() -> ProdCase {
    ProdCase {
        host: "authentik-prod",
        mail_on: true,
        opt_in: Some("true"),
        recipient: Some(json!(PROD_RECIPIENT)),
        check: false,
        exit: 0,
    }
}

/// One run of the Phase 3 production block, unchanged, in a wrapper play with a fake engine that records its argv.
fn run_prod(case: &ProdCase) -> Proof {
    let tmp = TempDir::new().expect("a temp dir");
    let argv = tmp.path().join("podman.argv");
    let body = format!(
        "printf '%s\\n' \"$*\" >> '{}'; exit {}",
        argv.display(),
        case.exit
    );
    let _ = process::fake_bin(tmp.path(), &[("podman", &body)]);
    let engine = tmp.path().join("fakebin").join("podman");

    let mut vars = json!({"ansible_connection": "local", "smtp_from_address": SENDER});
    if case.mail_on {
        vars["smtp_host"] = json!(SMTP_HOST);
    }
    if let Some(recipient) = &case.recipient {
        vars["smtp_test_recipient"] = recipient.clone();
    }
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {case.host: vars}}}),
    );
    let play = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "vars": {"_engine": engine.display().to_string()},
        "tasks": [
            phase3_task(PROD),
            {"name": "Positive control: the play reached its last task",
             "ansible.builtin.debug": {"msg": "SENTINEL reached"}},
        ],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if case.check {
        cmd.arg("--check");
    }
    if let Some(opt_in) = case.opt_in {
        cmd.args(["-e", &format!("mail_test_send={opt_in}")]);
    }
    let output = process::run(&mut cmd);
    Proof {
        ok: output.status.success(),
        out: process::output_text(&output),
        sent: std::fs::read_to_string(&argv).ok(),
        reads: 0,
    }
}

/// A production case that must pass and send nothing.
fn prod_sends_nothing(label: &str, case: &ProdCase) -> Proof {
    let run = run_prod(case);
    assert!(run.ok, "{label}: {}", run.out);
    assert_eq!(run.sent, None, "{label}: {}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{label}: {}", run.out);
    run
}

#[test]
fn production_test_mail_with_every_gate_open_sends_once_to_the_inventory_recipient() {
    let run = run_prod(&prod_case());
    assert!(run.ok, "{}", run.out);
    assert_eq!(
        run.sent.as_deref(),
        Some(format!("exec authentik-worker ak test_email {PROD_RECIPIENT}\n").as_str()),
        "{}",
        run.out
    );
    assert!(
        run.out.contains(&format!(
            "Sent Authentik's test mail to {PROD_RECIPIENT}: ak test_email exited 0."
        )),
        "{}",
        run.out
    );
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

#[test]
fn production_test_mail_with_mail_off_sends_nothing() {
    let case = ProdCase {
        mail_on: false,
        ..prod_case()
    };
    prod_sends_nothing("mail off", &case);
}

#[test]
fn production_test_mail_without_the_opt_in_sends_nothing() {
    prod_sends_nothing(
        "mail_test_send=false",
        &ProdCase {
            opt_in: Some("false"),
            ..prod_case()
        },
    );
    prod_sends_nothing(
        "mail_test_send absent",
        &ProdCase {
            opt_in: None,
            ..prod_case()
        },
    );
}

#[test]
fn production_test_mail_on_a_local_dev_inventory_sends_nothing() {
    prod_sends_nothing(
        "local-dev inventory",
        &ProdCase {
            host: "authentik-local",
            ..prod_case()
        },
    );
}

#[test]
fn production_test_mail_under_check_mode_reports_the_send_and_sends_nothing() {
    let run = prod_sends_nothing(
        "--check",
        &ProdCase {
            check: true,
            ..prod_case()
        },
    );
    assert!(
        run.out.contains(&format!(
            "Check mode: a real run would send one test mail from authentik-worker to smtp_test_recipient = {PROD_RECIPIENT}."
        )),
        "{}",
        run.out
    );
}

#[test]
fn production_test_mail_without_a_recipient_fails_before_any_send() {
    for (label, recipient) in [
        ("undefined", None),
        ("null", Some(Value::Null)),
        ("blank", Some(json!("  "))),
    ] {
        for check in [false, true] {
            let run = run_prod(&ProdCase {
                recipient: recipient.clone(),
                check,
                ..prod_case()
            });
            assert!(!run.ok, "{label} (check {check}): {}", run.out);
            assert_eq!(run.sent, None, "{label} (check {check}): {}", run.out);
            assert!(
                run.out
                    .contains("smtp_test_recipient is undefined, null or blank"),
                "{label} (check {check}): the failure names smtp_test_recipient: {}",
                run.out
            );
        }
    }
}

#[test]
fn production_test_mail_fails_when_the_send_exits_1() {
    let run = run_prod(&ProdCase {
        exit: 1,
        ..prod_case()
    });
    assert!(!run.ok, "{}", run.out);
    assert_eq!(
        run.sent.as_deref(),
        Some(format!("exec authentik-worker ak test_email {PROD_RECIPIENT}\n").as_str()),
        "{}",
        run.out
    );
    assert!(!run.out.contains("SENTINEL reached"), "{}", run.out);
}
