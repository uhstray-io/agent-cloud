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
//! - A YAML null, which an INI line cannot hold, is its own case: a null `smtp_host` is mail off, whatever the other names
//!   are; a null required name is refused and named, as a blank one is; a null `smtp_starttls` is not on, so it is refused
//!   on a non-local inventory and passes on a local-dev one.
//!
//! Each test runs the guard file, unchanged, through ansible-playbook on localhost, included from a wrapper play written to
//! a temporary directory. Each run uses an inventory of two hosts: `localhost`, and one host named `mail-local` (local-dev,
//! by the name rule of filter_plugins/local_dev.py) or `mail-prod` (not local-dev). The INI stub's variables sit in its
//! `[all:vars]` section, and each value is typed as ansible-inventory types it (probed on this checkout):
//! `smtp_port=1025` is an int, `smtp_starttls=false` and `smtp_starttls=true` are strings, `smtp_starttls=False` is a
//! bool, `smtp_starttls=0` is an int, `smtp_starttls=no` is a string, and a bare blank value is stripped to an empty
//! string, so a whitespace-only value is written quoted. Command-line names are passed with `-e`.
//!
//! The null cases run on a YAML stub (`run_yaml`): a JSON document written as `inv.yml`, whose values are JSON values, so
//! `Value::Null` reaches the guard as a null and not as a missing name. Before the guard runs, `run_yaml` checks that the
//! inventory parsed. An unparsed inventory leaves only localhost, every name is undefined, mail is off, and the guard passes
//! for no reason.
//!
//! Stub names only: the fixtures use `example.test` addresses and no real address. The tier proves the expressions
//! refuse what they name; the static tier (suite/smtp_settings.rs) proves the file's shape.

use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Map, Value, json};
use std::path::Path;
use tempfile::TempDir;

const GUARD: &str = "platform/playbooks/tasks/assert-smtp-settings.yml";

/// The variables of an INI stub's `[all:vars]` section, as the INI text each value takes.
type Vars = Vec<(&'static str, &'static str)>;

/// The variables of a YAML stub: each value is the JSON value a YAML inventory reads, so `Value::Null` is a null.
type YamlVars = Vec<(&'static str, Value)>;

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

/// The six local-dev values as a YAML inventory holds them: the port an integer, STARTTLS a boolean.
fn local_yaml() -> YamlVars {
    vec![
        ("smtp_host", json!("mailpit")),
        ("smtp_port", json!(1025)),
        ("smtp_starttls", json!(false)),
        ("smtp_username", json!("local-dev")),
        ("smtp_from_address", json!("agent-cloud@example.test")),
        ("o11y_alert_email", json!("alerts@example.test")),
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

/// `vars` with `name` removed.
fn without_yaml(vars: &YamlVars, name: &str) -> YamlVars {
    vars.iter()
        .filter(|(key, _)| *key != name)
        .cloned()
        .collect()
}

/// `vars` with `name` set to `value`, replacing a value it already has.
fn with_yaml(vars: &YamlVars, name: &'static str, value: Value) -> YamlVars {
    let mut out = without_yaml(vars, name);
    out.push((name, value));
    out
}

/// A whitespace-only value, quoted in the INI so the inventory keeps the spaces.
const BLANK: &str = "\"  \"";

struct Run {
    ok: bool,
    out: String,
}

/// Runs the guard on localhost, with the INI stub inventory of `host` and `vars`, and each `-e name=value` of `extra`.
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
    execute(&tmp, &inv, extra)
}

/// Runs the guard on the YAML stub inventory of `host` and `vars`, and each `-e name=value` of `extra`. A null is
/// `Value::Null`. Panics when the inventory did not parse: ansible then falls back to localhost alone, and the guard would
/// pass for no reason. A parsed inventory prints neither warning.
fn run_yaml(host: &str, vars: &YamlVars, extra: &[(&str, &str)]) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut hosts = Map::new();
    hosts.insert(
        "localhost".to_owned(),
        json!({"ansible_connection": "local"}),
    );
    hosts.insert(host.to_owned(), json!({"ansible_connection": "local"}));
    let mut values = Map::new();
    for (key, value) in vars {
        values.insert((*key).to_owned(), value.clone());
    }
    let inv = playbook::write(
        tmp.path(),
        "inv.yml",
        &json!({"all": {"hosts": hosts, "vars": values}}),
    );
    let result = execute(&tmp, &inv, extra);
    assert!(
        !result.out.contains("as an inventory source")
            && !result.out.contains("No inventory was parsed"),
        "{host}: the YAML inventory did not parse\n{}",
        result.out
    );
    result
}

/// Runs the guard, unchanged, from a wrapper play written to `tmp`, against the inventory `inv`, with each `-e` of `extra`.
fn execute(tmp: &TempDir, inv: &Path, extra: &[(&str, &str)]) -> Run {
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

#[test]
fn a_null_smtp_host_is_mail_off_and_a_string_host_in_the_same_shape_is_not() {
    // Arrange: a null smtp_host with every other name null, and with every other name absent. Mail is off either way, so
    // the guard passes on a non-local inventory.
    let all_null: YamlVars = [
        "smtp_port",
        "smtp_starttls",
        "smtp_username",
        "smtp_from_address",
    ]
    .into_iter()
    .map(|name| (name, Value::Null))
    .chain(std::iter::once(("smtp_host", Value::Null)))
    .collect();
    let host_only: YamlVars = vec![("smtp_host", Value::Null)];

    // Act + Assert
    passes(
        "null smtp_host, the others null, non-local",
        &run_yaml("mail-prod", &all_null, &[]),
    );
    passes(
        "null smtp_host, the others absent, non-local",
        &run_yaml("mail-prod", &host_only, &[]),
    );

    // Control: the same YAML shape with smtp_host a string and smtp_port absent. It must be refused by smtp_port. That
    // proves this shape's host and variables loaded, so the null cases above pass for the reason they name.
    let control = with_yaml(
        &without_yaml(&local_yaml(), "smtp_port"),
        "smtp_starttls",
        json!(true),
    );
    refused(
        "control: a string smtp_host, smtp_port absent",
        &run_yaml("mail-prod", &control, &[]),
        "missing or blank: smtp_port.",
    );
}

#[test]
fn a_null_required_name_is_refused_and_named_as_a_blank_one_is() {
    // Arrange: mail is on (smtp_host is a string), and one of the three names is null with the rest of the local set.
    for name in ["smtp_port", "smtp_from_address", "smtp_username"] {
        let vars = with_yaml(&local_yaml(), name, Value::Null);

        // Act
        let out = run_yaml("mail-local", &vars, &[]);

        // Assert: refused, and named as missing or blank, not passed because a null reads as the text "None".
        refused(name, &out, &format!("missing or blank: {name}."));
    }
}

#[test]
fn a_null_starttls_is_not_on_so_it_is_refused_off_local_and_passes_on_local() {
    // Arrange: the full local set with smtp_starttls null.
    let vars = with_yaml(&local_yaml(), "smtp_starttls", Value::Null);

    // Act + Assert: a production-shaped host refuses it as off, and the local-dev host passes it, as it passes false.
    refused(
        "null smtp_starttls, non-local",
        &run_yaml("mail-prod", &vars, &[]),
        "smtp_starttls is off, which only a local-dev inventory may set",
    );
    passes(
        "null smtp_starttls, local-dev",
        &run_yaml("mail-local", &vars, &[]),
    );
}
