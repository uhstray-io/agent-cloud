//! The playbook tier of the authentik outbound mail (AC-1125), run through ansible-playbook on localhost.
//!
//! - The render: `platform/services/authentik/deployment/templates/env.j2`, rendered by `ansible.builtin.template` for
//!   each host of one inventory. With `smtp_host` unset, null, false, 0 or an empty string, the render is byte-equal to the
//!   render of a copy of the template with its mail span cut out, and holds no `AUTHENTIK_EMAIL__` name. With it set, the
//!   seven names are written with their stub values, USE_TLS follows `smtp_starttls` (true when unset; "false" and "False"
//!   are false), and the rest of the file is what the mail-off render is.
//! - The proof: the Phase 3 task "Local mail proof: send Authentik's test mail and find it in the catcher", taken from the
//!   deploy playbook unchanged, run in a wrapper play against a fake catcher and a fake `podman`. It sends and passes only on
//!   a local-dev inventory, in a real run, with mail on, and it fails when the catcher holds only an older message.
//!
//! Each proof run ends with a debug line, so a pass shows that the play reached its last task, and a skip cannot be
//! mistaken for a stop that hid a failure. The fixtures use `example.test` addresses and a stub token, and no real address.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, seed};
use serde_json::{Value, json};
use std::path::Path;
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/deploy-authentik.yml";
const ENV: &str = "platform/services/authentik/deployment/templates/env.j2";
const TASKS_DIR: &str = "platform/playbooks/tasks";
const PHASE3: &str = "Phase 3: Verify authentik";
const PROOF: &str = "Local mail proof: send Authentik's test mail and find it in the catcher";
const LIST: &str = "/api/v1/messages";
const RECIPIENT: &str = "proof@example.test";
const SUBJECT: &str = "authentik Test-Email";
const SMTP_HOST: &str = "smtp.example.test";
const MAIL_IF: &str = "{% if (smtp_host | default('', true) | string) | length > 0 %}";
/// The secret keys env.j2 reads: every one must be in the stub `secrets`, or the render fails on it.
const SECRET_KEYS: [&str; 16] = [
    "secret_key",
    "db_password",
    "bootstrap_password",
    "bootstrap_token",
    "grafana_oidc_client_secret",
    "erpnext_oidc_client_secret",
    "semaphore_oidc_client_secret",
    "openbao_oidc_client_secret",
    "console_oidc_client_secret",
    "agentgateway_oidc_client_secret",
    "postiz_oidc_client_secret",
    "plane_oidc_client_secret",
    "andrew_password",
    "service_account_token",
    "console_directory_token",
    "authentik_smtp_token",
];

/// The stub `secrets` dict: every key env.j2 reads, each a stub value.
fn stub_secrets() -> Value {
    let mut secrets = serde_json::Map::new();
    for key in SECRET_KEYS {
        let value = if key == "authentik_smtp_token" {
            "stub-smtp-token".to_owned()
        } else {
            format!("stub-{key}")
        };
        secrets.insert(key.to_owned(), json!(value));
    }
    Value::Object(secrets)
}

/// env.j2 with its mail span cut out, as text: what the template is with the span's condition false, and with its own
/// newline after `{% endif %}` gone, as trim_blocks removes it. The span must be there exactly once.
fn env_without_mail_span(env: &str) -> String {
    assert_eq!(
        env.matches(MAIL_IF).count(),
        1,
        "env.j2 must hold the mail span exactly once"
    );
    let start = env.find(MAIL_IF).expect("the mail span opens");
    let close = "{% endif %}\n";
    let end = start
        + env[start..]
            .find(close)
            .expect("the mail span closes with `{% endif %}` and a newline")
        + close.len();
    format!("{}{}", &env[..start], &env[end..])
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
    std::fs::write(
        &off_copy,
        env_without_mail_span(&std::fs::read_to_string(&env).expect("env.j2")),
    )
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
                    "AUTHENTIK_EMAIL__PASSWORD=stub-smtp-token".to_owned(),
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

/// One proof case: the inventory host, whether mail is on for it, whether the run is under --check, and the messages the
/// fake catcher holds.
struct Case {
    host: &'static str,
    mail_on: bool,
    check: bool,
    catcher: Value,
}

/// A message as the catcher's list shows it: the fields the proof reads.
fn message(id: &str, to: &str, subject: &str, created: &str) -> Value {
    json!({"ID": id, "To": [{"Name": "", "Address": to}], "Subject": subject, "Created": created})
}

/// The Phase 3 proof task, parsed from the deploy playbook unchanged.
fn proof_task() -> Value {
    let plays = playbook::plays(PLAYBOOK);
    let phase3 = plays
        .iter()
        .find(|play| play["name"] == PHASE3)
        .unwrap_or_else(|| panic!("{PLAYBOOK}: no play named `{PHASE3}`"));
    phase3["tasks"]
        .as_array()
        .expect("the play has a task list")
        .iter()
        .find(|task| task["name"] == PROOF)
        .unwrap_or_else(|| panic!("no task named `{PROOF}`"))
        .clone()
}

fn run_proof(case: &Case) -> Proof {
    let tmp = TempDir::new().expect("a temp dir");
    let catcher = Server::start();
    catcher.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(LIST))
            .respond_with(seed::reply(
                200,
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
        "smtp_from_address": RECIPIENT,
        "authentik_mail_catcher_url": catcher.url(),
        "mail_captured_retries": 1,
        "mail_captured_delay": 0,
    });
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
            proof_task(),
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

const SENT: &str = "exec authentik-worker ak test_email proof@example.test\n";

#[test]
fn the_proof_fails_when_the_catcher_holds_only_an_older_message() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: false,
        catcher: json!([message(
            "old",
            RECIPIENT,
            SUBJECT,
            "2000-01-01T00:00:00.000Z"
        )]),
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
            "No message to {RECIPIENT} with subject containing '{SUBJECT}' since "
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
        catcher: json!([message(
            "new",
            RECIPIENT,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
    };
    let run = run_proof(&case);
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent.as_deref(), Some(SENT), "{}", run.out);
    assert_eq!(run.reads, 1, "{}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

#[test]
fn under_check_mode_nothing_is_sent_and_the_catcher_is_not_read() {
    let case = Case {
        host: "authentik-local",
        mail_on: true,
        check: true,
        catcher: json!([message(
            "new",
            RECIPIENT,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
    };
    let run = run_proof(&case);
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent, None, "{}", run.out);
    assert_eq!(run.reads, 0, "{}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

#[test]
fn a_production_inventory_sends_nothing_even_with_mail_on() {
    let case = Case {
        host: "authentik-prod",
        mail_on: true,
        check: false,
        catcher: json!([message(
            "new",
            RECIPIENT,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
    };
    let run = run_proof(&case);
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent, None, "{}", run.out);
    assert_eq!(run.reads, 0, "{}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}

#[test]
fn with_mail_off_nothing_is_sent_on_a_local_inventory() {
    let case = Case {
        host: "authentik-local",
        mail_on: false,
        check: false,
        catcher: json!([message(
            "new",
            RECIPIENT,
            SUBJECT,
            "2999-01-01T00:00:00.000Z"
        )]),
    };
    let run = run_proof(&case);
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.sent, None, "{}", run.out);
    assert_eq!(run.reads, 0, "{}", run.out);
    assert!(run.out.contains("SENTINEL reached"), "{}", run.out);
}
