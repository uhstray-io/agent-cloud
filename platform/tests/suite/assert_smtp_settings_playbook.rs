//! The playbook tier of `platform/playbooks/tasks/assert-smtp-settings.yml` (AC-1124).
//!
//! - With `smtp_host` unset, or set to exactly an empty string, mail is off and the guard passes on a local-dev and on a
//!   non-local inventory. Mail off runs none of the other two checks.
//! - With mail on, `smtp_port`, `smtp_from_address` and `smtp_username` must each be defined and non-blank. A missing one
//!   is refused and named. A whitespace-only value is refused as malformed, not read as off, for each of the four names,
//!   `smtp_host` included.
//! - `smtp_starttls` may be false only on a local-dev inventory. Each false spelling is refused on a non-local one and
//!   passes on a local-dev one; `true`, and an undefined value (the default is true), pass on a non-local one.
//! - Each of the five names given on the command line is refused and named, with `smtp_host` unset too. A name that only
//!   contains one, `smtp_hostname` or `my_smtp_host`, passes.
//!
//! Each test runs the guard file, unchanged, through ansible-playbook on localhost, included from a wrapper play written to
//! a temporary directory. Each run uses an INI inventory of two hosts: `localhost`, and one host named `mail-local` (local-dev,
//! by the name rule of filter_plugins/local_dev.py) or `mail-prod` (not local-dev). The stub's variables sit in its
//! `[all:vars]` section, and each value is typed as ansible-inventory types it (probed on this checkout):
//! `smtp_port=1025` is an int, `smtp_starttls=false` and `smtp_starttls=true` are strings, `smtp_starttls=False` is a
//! bool, `smtp_starttls=0` is an int, `smtp_starttls=no` is a string, and a bare blank value is stripped to an empty
//! string, so a whitespace-only value is written quoted. Command-line names are passed with `-e`.
//!
//! Stub names only: the fixtures use `example.test` addresses and no real address. The tier proves the expressions
//! refuse what they name; the static tier (suite/smtp_settings.rs) proves the file's shape. Neither proves a value
//! that the INI cannot express, such as a YAML null.

use agent_cloud_tests::{playbook, process, repo};
use serde_json::json;
use tempfile::TempDir;

const GUARD: &str = "platform/playbooks/tasks/assert-smtp-settings.yml";

/// The variables of a stub's `[all:vars]` section, as the INI text each value takes.
type Vars = Vec<(&'static str, &'static str)>;

/// The six local-dev values, in the shape bootstrap-local-dev.yml's `[all:vars]` section writes them, on the `example.test` zone.
fn local_set() -> Vars {
    vec![
        ("smtp_host", "mailpit"),
        ("smtp_port", "1025"),
        ("smtp_starttls", "false"),
        ("smtp_username", "local-dev"),
        ("smtp_from_address", "agent-cloud@example.test"),
        ("o11y_alert_email", "alerts@example.test"),
    ]
}

/// `vars` with `name` removed.
fn without(vars: &Vars, name: &str) -> Vars {
    vars.iter()
        .filter(|(key, _)| *key != name)
        .copied()
        .collect()
}

/// `vars` with `name` set to `value`, replacing a value it already has.
fn with(vars: &Vars, name: &'static str, value: &'static str) -> Vars {
    let mut out = without(vars, name);
    out.push((name, value));
    out
}

/// A whitespace-only value, quoted in the INI so the inventory keeps the spaces.
const BLANK: &str = "\"  \"";

struct Run {
    ok: bool,
    out: String,
}

/// Runs the guard on localhost, with the stub inventory of `host` and `vars`, and each `-e name=value` of `extra`.
fn run(host: &str, vars: &Vars, extra: &[(&str, &str)]) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut ini = format!(
        "localhost ansible_connection=local\n{host} ansible_connection=local\n\n[all:vars]\n"
    );
    for (key, value) in vars {
        ini.push_str(&format!("{key}={value}\n"));
    }
    let inv = tmp.path().join("inv.ini");
    std::fs::write(&inv, ini).unwrap();
    let play = json!([{
        "hosts": "localhost",
        "gather_facts": false,
        "connection": "local",
        "tasks": [{
            "name": "Guard the SMTP settings",
            "ansible.builtin.include_tasks": repo::path(GUARD).display().to_string(),
        }],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    for (key, value) in extra {
        cmd.arg("-e").arg(format!("{key}={value}"));
    }
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

/// The run passed.
fn passes(label: &str, run: &Run) {
    assert!(run.ok, "{label}: expected a pass\n{}", run.out);
}

/// The run was refused, and the refusal is the one that `phrase` names.
fn refused(label: &str, run: &Run, phrase: &str) {
    assert!(!run.ok, "{label}: expected a refusal\n{}", run.out);
    assert!(
        run.out.contains(phrase),
        "{label}: refused, but not by `{phrase}`\n{}",
        run.out
    );
}

#[test]
fn mail_off_passes_on_both_inventories_and_an_empty_host_is_off() {
    // Arrange: no SMTP name at all, and smtp_host set to exactly an empty string with the others that would refuse
    // on a non-local inventory (STARTTLS off, no login).
    let empty_host: Vars = vec![("smtp_host", ""), ("smtp_starttls", "false")];

    // Act + Assert: green on the local-dev stub, the non-local stub, and the empty-host case.
    passes("no SMTP name, local-dev", &run("mail-local", &vec![], &[]));
    passes("no SMTP name, non-local", &run("mail-prod", &vec![], &[]));
    passes(
        "empty smtp_host, non-local",
        &run("mail-prod", &empty_host, &[]),
    );
}

#[test]
fn a_complete_local_set_passes_on_the_local_dev_stub() {
    // Act + Assert
    passes(
        "the local set on local-dev",
        &run("mail-local", &local_set(), &[]),
    );
}

#[test]
fn a_missing_required_name_is_refused_and_named() {
    // Arrange: mail is on (smtp_host is set), and one of the three names is removed. smtp_host is not among them: it
    // is the switch, and unset it turns mail off, which the mail-off test covers.
    for name in ["smtp_port", "smtp_from_address", "smtp_username"] {
        let vars = without(&local_set(), name);

        // Act
        let out = run("mail-local", &vars, &[]);

        // Assert
        refused(name, &out, &format!("missing or blank: {name}."));
    }
}

#[test]
fn a_whitespace_only_required_name_is_refused_as_malformed() {
    // Arrange: each of the four names, whitespace-only, with the rest of the local set.
    for name in [
        "smtp_host",
        "smtp_port",
        "smtp_from_address",
        "smtp_username",
    ] {
        let vars = with(&local_set(), name, BLANK);

        // Act
        let out = run("mail-local", &vars, &[]);

        // Assert: refused, and named as blank, not passed as off.
        refused(name, &out, &format!("missing or blank: {name}."));
    }
}

#[test]
fn starttls_off_is_refused_on_a_non_local_inventory_and_named() {
    // Arrange: the four spellings the plan names: the string "false", the bool False, the int 0, the string "no".
    for spelling in ["false", "False", "0", "no"] {
        let vars = with(&local_set(), "smtp_starttls", spelling);

        // Act
        let out = run("mail-prod", &vars, &[]);

        // Assert
        refused(
            spelling,
            &out,
            "smtp_starttls is off, which only a local-dev inventory may set",
        );
    }
}

#[test]
fn starttls_off_passes_on_the_local_dev_inventory() {
    // Arrange: the same four spellings on the local-dev stub, where the catcher is plain SMTP.
    for spelling in ["false", "False", "0", "no"] {
        let vars = with(&local_set(), "smtp_starttls", spelling);

        // Act + Assert
        passes(spelling, &run("mail-local", &vars, &[]));
    }
}

#[test]
fn starttls_on_or_unset_passes_on_a_non_local_inventory() {
    // Arrange: STARTTLS true, and STARTTLS undefined (the default is true).
    let on = with(&local_set(), "smtp_starttls", "true");
    let unset = without(&local_set(), "smtp_starttls");

    // Act + Assert
    passes("smtp_starttls true, non-local", &run("mail-prod", &on, &[]));
    passes(
        "smtp_starttls unset, non-local",
        &run("mail-prod", &unset, &[]),
    );
}

#[test]
fn each_command_line_name_is_refused_and_named_with_smtp_host_unset() {
    // Arrange: no inventory SMTP name, so smtp_host is unset in every case; the one name goes on the command line.
    for name in [
        "smtp_host",
        "smtp_port",
        "smtp_starttls",
        "smtp_username",
        "smtp_from_address",
    ] {
        // Act
        let out = run("mail-local", &vec![], &[(name, "x")]);

        // Assert
        refused(name, &out, &format!("not in the inventory: {name}."));
    }
}

#[test]
fn a_command_line_name_is_refused_even_when_the_inventory_sets_it() {
    // Arrange: the complete local set, with smtp_port on the command line too: the inventory's value is outranked.
    let out = run("mail-local", &local_set(), &[("smtp_port", "2525")]);

    // Assert
    refused(
        "smtp_port on both",
        &out,
        "not in the inventory: smtp_port.",
    );
}

#[test]
fn names_that_only_contain_a_smtp_name_pass() {
    // Arrange: a name that holds an SMTP name as a part, on a non-local inventory with mail off.
    // Act + Assert: exact name matching means neither is refused.
    passes(
        "smtp_hostname",
        &run("mail-prod", &vec![], &[("smtp_hostname", "x")]),
    );
    passes(
        "my_smtp_host",
        &run("mail-prod", &vec![], &[("my_smtp_host", "x")]),
    );
}
