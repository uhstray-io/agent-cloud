//! The playbook tier of `platform/playbooks/tasks/assert-smtp-settings.yml` (AC-1124).
//!
//! - With `smtp_host` unset, or set to exactly an empty string, mail is off and the guard passes on a local-dev and on a
//!   non-local inventory. Mail off runs none of the other two checks.
//! - With mail on, `smtp_port`, `smtp_from_address` and `smtp_username` must each be defined and non-blank. A missing one
//!   is refused and named. A whitespace-only value is refused as malformed, not read as off, for each of the four names,
//!   `smtp_host` included. Each of the four names also has a host where it alone is invalid, so deleting its line from the
//!   guard turns a test red; `smtp_host` has only the blank case, since an unset or null one is mail off.
//! - `smtp_starttls` may be false only on a local-dev inventory. Each false spelling is refused on a non-local one and
//!   passes on a local-dev one; `true`, and an undefined value (the default is true), pass on a non-local one.
//! - Each of the five names given on the command line is refused and named, with `smtp_host` unset too. A name that only
//!   contains one, `smtp_hostname` or `my_smtp_host`, passes.
//! - Each of the two test-mail recipients, `smtp_test_recipient` and `o11y_alert_email`, given alone on the command line is
//!   refused and named (AC-1486). A name that only contains one, `smtp_test_recipients` or `my_o11y_alert_email`, passes.
//! - A YAML null, which an INI line cannot hold, is its own case: a null `smtp_host` is mail off, whatever the other names
//!   are. So is a YAML `false` or `0`: an INI line holds those as strings, which are on, so only the YAML stub tests them.
//!   A null required name is refused and named, as a blank one is; a null `smtp_starttls` is not on, so it is refused on a
//!   non-local inventory and passes on a local-dev one.
//!
//! Each test runs the guard file, unchanged, through ansible-playbook on localhost, included from a wrapper play written to
//! a temporary directory. The wrapper's hosts are `all:!localhost`, so one run is one inventory whose every host is a case:
//! a host's result is read from its own `fatal:` or `ok:` line and from its PLAY RECAP line, whose counts pin which tasks
//! ran. Each host carries its own variables on its INI line or in its YAML entry, so an absent name is left off that host
//! alone. An inventory is one
//! identity: local-dev needs every host but localhost named `*-local` (filter_plugins/local_dev.py), so the local-dev hosts
//! (`mail-*-local`) and the non-local hosts (`mail-*-prod`) run in separate inventories. Command-line names are passed with
//! `-e`, which applies to every host of its run, so each command-line case has its own run.
//!
//! Each INI value is typed as ansible-inventory types it (probed on this checkout): `smtp_port=1025` is an int,
//! `smtp_starttls=false` and `smtp_starttls=true` are strings, `smtp_starttls=False` is a bool, `smtp_starttls=0` is an
//! int, `smtp_starttls=no` is a string, and a bare blank value is stripped to an empty string, so a whitespace-only value is
//! written quoted.
//!
//! The null cases run on a YAML stub (`run_yaml`): a JSON document written as `inv.yml`, whose values are JSON values, so
//! `Value::Null` reaches the guard as a null and not as a missing name. Before the guard runs, `run_yaml` checks that the
//! inventory parsed. An unparsed inventory leaves only localhost, every name is undefined, mail is off, and the guard passes
//! for no reason. The non-local YAML inventory holds a control host, whose refusal by smtp_port proves its variables loaded.
//!
//! Stub names only: the fixtures use `example.test` addresses and no real address. The tier proves the expressions
//! refuse what they name; the static tier (suite/smtp_settings.rs) proves the file's shape.

use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Map, Value, json};
use std::path::Path;
use tempfile::TempDir;

const GUARD: &str = "platform/playbooks/tasks/assert-smtp-settings.yml";

/// The variables of one host. Each value is the JSON value a YAML inventory reads, so `Value::Null` is a null. The INI
/// writer prints a string as it is and any other value as its JSON text, so `1025` is an int and `false` a string there.
type Vars = Vec<(&'static str, Value)>;

/// The hosts of one inventory, each with its variables. `localhost` is added to every inventory.
type Hosts = Vec<(&'static str, Vars)>;

/// The six local-dev values, in the shape bootstrap-local-dev.yml's `[all:vars]` section writes them, on the `example.test`
/// zone: the port an integer, STARTTLS a boolean.
fn local_set() -> Vars {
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
        .cloned()
        .collect()
}

/// `vars` with `name` set to `value`, replacing a value it already has.
fn with(vars: &Vars, name: &'static str, value: Value) -> Vars {
    let mut out = without(vars, name);
    out.push((name, value));
    out
}

/// `vars` with each of `names` removed.
fn without_each(vars: &Vars, names: &[&str]) -> Vars {
    names
        .iter()
        .fold(vars.clone(), |acc, name| without(&acc, name))
}

/// `vars` with each of `names` set to `value`, replacing a value each already has.
fn with_each(vars: &Vars, names: &[&'static str], value: Value) -> Vars {
    names
        .iter()
        .copied()
        .fold(vars.clone(), |acc, name| with(&acc, name, value.clone()))
}

/// A whitespace-only value, quoted in the INI so the inventory keeps the spaces.
const BLANK: &str = "\"  \"";

/// The phrase the required-names refusal prints just before the names of the missing or blank settings.
const MISSING_OR_BLANK: &str = "missing or blank:";

struct Run {
    ok: bool,
    out: String,
}

/// The `hosts` map of an inventory: `localhost`, then each host with its variables. Every host runs locally.
fn scaffold(hosts: &Hosts) -> Map<String, Value> {
    let mut map = Map::new();
    map.insert(
        "localhost".to_owned(),
        json!({"ansible_connection": "local"}),
    );
    for (name, vars) in hosts {
        let mut entry = Map::new();
        entry.insert("ansible_connection".to_owned(), json!("local"));
        for (key, value) in vars {
            entry.insert((*key).to_owned(), value.clone());
        }
        map.insert((*name).to_owned(), Value::Object(entry));
    }
    map
}

/// A variable as the text an INI line holds: a string as it is, any other value as its JSON text.
fn scalar(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// The INI text of a `hosts` map: one line per host, its name, then each variable as `key=value`.
fn ini_text(hosts: &Map<String, Value>) -> String {
    hosts
        .iter()
        .map(|(name, entry)| {
            let mut line = name.clone();
            for (key, value) in entry.as_object().expect("a host entry is an object") {
                line.push_str(&format!(" {key}={}", scalar(value)));
            }
            line.push('\n');
            line
        })
        .collect()
}

/// Runs the guard on the INI stub inventory of `hosts`, and each `-e name=value` of `extra`.
fn run(hosts: &Hosts, extra: &[(&str, &str)]) -> Run {
    let tmp = TempDir::new().unwrap();
    let inv = tmp.path().join("inv.ini");
    std::fs::write(&inv, ini_text(&scaffold(hosts))).unwrap();
    execute(&tmp, &inv, extra)
}

/// Runs the guard on the YAML stub inventory of `hosts`, and each `-e name=value` of `extra`. A null is `Value::Null`.
/// Panics when the inventory did not parse: ansible then falls back to localhost alone, and the guard would pass for no
/// reason. A parsed inventory prints neither warning.
fn run_yaml(hosts: &Hosts, extra: &[(&str, &str)]) -> Run {
    let tmp = TempDir::new().unwrap();
    let inv = playbook::write(
        tmp.path(),
        "inv.yml",
        &json!({"all": {"hosts": scaffold(hosts)}}),
    );
    let result = execute(&tmp, &inv, extra);
    assert!(
        !result.out.contains("as an inventory source")
            && !result.out.contains("No inventory was parsed"),
        "the YAML inventory did not parse\n{}",
        result.out
    );
    result
}

/// Runs the guard, unchanged, from a wrapper play written to `tmp`, on every host of `inv` but localhost, with each `-e`
/// of `extra`.
fn execute(tmp: &TempDir, inv: &Path, extra: &[(&str, &str)]) -> Run {
    let play = json!([{
        "hosts": "all:!localhost",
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

/// The line ansible printed for `host` with `status` (`fatal` or `ok`), or None. Every guard task is `quiet: true`, which
/// the static tier pins, so ansible prints a failure on one line, msg included, and a `fatal` line holds the refusal of
/// that host alone. The closing bracket makes the match exact.
fn host_line<'a>(out: &'a str, status: &str, host: &str) -> Option<&'a str> {
    let head = format!("{status}: [{host}]");
    out.lines().find(|line| line.starts_with(&head))
}

/// The PLAY RECAP line of `host`, or None. The first token of a recap line is the host name.
fn recap<'a>(out: &'a str, host: &str) -> Option<&'a str> {
    out.lines()
        .skip_while(|line| !line.starts_with("PLAY RECAP"))
        .find(|line| line.split_whitespace().next() == Some(host))
}

/// `host` passed: ansible printed no failure for it, it ran a task, and its PLAY RECAP reads failed=0 and unreachable=0 and
/// the task counts of its run. The wrapper's include_tasks line counts as one ok per host, next to the guard's own tasks.
/// A mail-on host runs all three checks: ok=4 (the include and three asserts), skipped=0. A mail-off host runs only the
/// first check and skips the other two: ok=2 (the include and one assert), skipped=2.
fn passed(label: &str, run: &Run, host: &str, mail_on: bool) {
    assert!(
        host_line(&run.out, "fatal", host).is_none(),
        "{label}: {host} failed\n{}",
        run.out
    );
    assert!(
        host_line(&run.out, "ok", host).is_some(),
        "{label}: {host} ran no task\n{}",
        run.out
    );
    let line = recap(&run.out, host)
        .unwrap_or_else(|| panic!("{label}: no PLAY RECAP line for {host}\n{}", run.out));
    let (ok, skipped) = if mail_on {
        ("ok=4", "skipped=0")
    } else {
        ("ok=2", "skipped=2")
    };
    for count in ["failed=0", "unreachable=0", ok, skipped] {
        assert!(
            line.split_whitespace().any(|token| token == count),
            "{label}: {host} recap `{line}` lacks {count}"
        );
    }
}

/// `host` was refused, and its failure line holds `phrase`. Returns that line.
fn refused<'a>(label: &str, run: &'a Run, host: &str, phrase: &str) -> &'a str {
    let line = host_line(&run.out, "fatal", host)
        .unwrap_or_else(|| panic!("{label}: {host} was not refused\n{}", run.out));
    assert!(
        line.contains(phrase),
        "{label}: {host} refused, but not by `{phrase}`\n{line}"
    );
    line
}

/// The names a refusal lists after `lead`, sorted: the text up to the first `. ` after `lead`, split at each `, `.
fn listed<'a>(line: &'a str, lead: &str) -> Vec<&'a str> {
    let (_, rest) = line
        .split_once(lead)
        .unwrap_or_else(|| panic!("no `{lead}` in the refusal: {line}"));
    let list = rest.split(". ").next().unwrap_or_default().trim();
    let mut names: Vec<&str> = list.split(", ").collect();
    names.sort_unstable();
    names
}

/// `host` was refused by `lead`, and its refusal lists exactly `names`: each name is checked against the refusal's own
/// list, not against the output of another host.
fn refused_naming(label: &str, run: &Run, host: &str, lead: &str, names: &[&str]) {
    let line = refused(label, run, host, lead);
    let mut want: Vec<&str> = names.to_vec();
    want.sort_unstable();
    assert_eq!(
        listed(line, lead),
        want,
        "{label}: {host} names other settings than it should\n{line}"
    );
}

/// The run passed, every host of it.
fn passes(label: &str, run: &Run) {
    assert!(run.ok, "{label}: expected a pass\n{}", run.out);
}

#[test]
fn the_local_dev_stub_passes_its_full_set_mail_off_and_every_starttls_spelling() {
    // Arrange: one local-dev inventory of only passing hosts: the complete local set, no SMTP name (mail off), and the
    // four STARTTLS spellings the plan names, the string "false", the bool False, the int 0, the string "no".
    let hosts: Hosts = vec![
        ("mail-a-local", local_set()),
        ("mail-b-local", vec![]),
        (
            "mail-c-local",
            with(&local_set(), "smtp_starttls", json!("false")),
        ),
        (
            "mail-d-local",
            with(&local_set(), "smtp_starttls", json!("False")),
        ),
        (
            "mail-e-local",
            with(&local_set(), "smtp_starttls", json!("0")),
        ),
        (
            "mail-f-local",
            with(&local_set(), "smtp_starttls", json!("no")),
        ),
    ];

    // Act
    let out = run(&hosts, &[]);

    // Assert: the run passed, and each host passed on its own lines. Only mail-b-local is mail off: it sets no SMTP name.
    passes("the local-dev stub", &out);
    for (host, mail_on) in [
        ("mail-a-local", true),
        ("mail-b-local", false),
        ("mail-c-local", true),
        ("mail-d-local", true),
        ("mail-e-local", true),
        ("mail-f-local", true),
    ] {
        passed("local-dev stub", &out, host, mail_on);
    }
}

#[test]
fn a_non_local_stub_refuses_starttls_off_and_each_missing_or_blank_name_and_passes_the_rest() {
    // Arrange: one non-local inventory. The four STARTTLS spellings off, STARTTLS true and unset, mail off with an empty
    // smtp_host (STARTTLS off, no login), mail off with no SMTP name, three names missing, four names blank, and six
    // hosts that each break one required name alone. `single` is the local set with STARTTLS on, so each of those six is
    // refused for its one name and for nothing else.
    let single = with(&local_set(), "smtp_starttls", json!("true"));
    let hosts: Hosts = vec![
        (
            "mail-a-prod",
            with(&local_set(), "smtp_starttls", json!("false")),
        ),
        (
            "mail-b-prod",
            with(&local_set(), "smtp_starttls", json!("False")),
        ),
        (
            "mail-c-prod",
            with(&local_set(), "smtp_starttls", json!("0")),
        ),
        (
            "mail-d-prod",
            with(&local_set(), "smtp_starttls", json!("no")),
        ),
        ("mail-e-prod", single.clone()),
        ("mail-f-prod", without(&local_set(), "smtp_starttls")),
        (
            "mail-g-prod",
            vec![("smtp_host", json!("")), ("smtp_starttls", json!(false))],
        ),
        ("mail-h-prod", vec![]),
        (
            "mail-i-prod",
            without_each(
                &local_set(),
                &["smtp_port", "smtp_from_address", "smtp_username"],
            ),
        ),
        (
            "mail-j-prod",
            with_each(
                &local_set(),
                &[
                    "smtp_host",
                    "smtp_port",
                    "smtp_from_address",
                    "smtp_username",
                ],
                json!(BLANK),
            ),
        ),
        (
            "mail-username-missing-prod",
            without(&single, "smtp_username"),
        ),
        (
            "mail-from-missing-prod",
            without(&single, "smtp_from_address"),
        ),
        (
            "mail-username-blank-prod",
            with(&single, "smtp_username", json!(BLANK)),
        ),
        (
            "mail-from-blank-prod",
            with(&single, "smtp_from_address", json!(BLANK)),
        ),
        (
            "mail-port-blank-prod",
            with(&single, "smtp_port", json!(BLANK)),
        ),
        (
            "mail-host-blank-prod",
            with(&single, "smtp_host", json!(BLANK)),
        ),
    ];

    // Act
    let out = run(&hosts, &[]);

    // Assert: the four spellings are refused and named as off on this inventory; the rest pass.
    for host in ["mail-a-prod", "mail-b-prod", "mail-c-prod", "mail-d-prod"] {
        refused(
            "STARTTLS off, non-local",
            &out,
            host,
            "smtp_starttls is off, which only a local-dev inventory may set",
        );
    }
    // mail-e and mail-f are mail on (STARTTLS true, or unset); mail-g (an empty host) and mail-h (no host) are mail off.
    for (host, mail_on) in [
        ("mail-e-prod", true),
        ("mail-f-prod", true),
        ("mail-g-prod", false),
        ("mail-h-prod", false),
    ] {
        passed("passes on a non-local inventory", &out, host, mail_on);
    }
    refused_naming(
        "three names missing",
        &out,
        "mail-i-prod",
        MISSING_OR_BLANK,
        &["smtp_port", "smtp_from_address", "smtp_username"],
    );
    refused_naming(
        "four names blank, the whitespace-only one included",
        &out,
        "mail-j-prod",
        MISSING_OR_BLANK,
        &[
            "smtp_host",
            "smtp_port",
            "smtp_from_address",
            "smtp_username",
        ],
    );
    // Each of the six hosts breaks one required name alone, so its refusal names that name and no other.
    for (host, name) in [
        ("mail-username-missing-prod", "smtp_username"),
        ("mail-from-missing-prod", "smtp_from_address"),
        ("mail-username-blank-prod", "smtp_username"),
        ("mail-from-blank-prod", "smtp_from_address"),
        ("mail-port-blank-prod", "smtp_port"),
        ("mail-host-blank-prod", "smtp_host"),
    ] {
        refused_naming(name, &out, host, MISSING_OR_BLANK, &[name]);
    }
}

#[test]
fn a_null_smtp_host_is_mail_off_and_a_null_starttls_is_refused_off_on_a_non_local_stub() {
    // Arrange: one YAML non-local inventory. A null smtp_host with every other name null, a null smtp_host with the others
    // absent, a control, a null STARTTLS with the rest of the local set, and a false and a zero smtp_host with the others
    // absent. The YAML false and zero are JSON values, so they reach the guard as a bool and an int, not as strings.
    let all_null = with_each(
        &Vars::new(),
        &[
            "smtp_host",
            "smtp_port",
            "smtp_starttls",
            "smtp_username",
            "smtp_from_address",
        ],
        Value::Null,
    );
    let hosts: Hosts = vec![
        ("mail-i-prod", all_null),
        ("mail-j-prod", vec![("smtp_host", Value::Null)]),
        // The control: smtp_host a string and smtp_port absent. Its refusal by smtp_port proves this inventory's
        // variables loaded, so the null hosts pass for the reason they name.
        (
            "mail-k-prod",
            with(
                &without(&local_set(), "smtp_port"),
                "smtp_starttls",
                json!(true),
            ),
        ),
        (
            "mail-l-prod",
            with(&local_set(), "smtp_starttls", Value::Null),
        ),
        ("mail-m-prod", vec![("smtp_host", json!(false))]),
        ("mail-n-prod", vec![("smtp_host", json!(0))]),
    ];

    // Act
    let out = run_yaml(&hosts, &[]);

    // Assert
    passed(
        "null smtp_host, the others null",
        &out,
        "mail-i-prod",
        false,
    );
    passed(
        "null smtp_host, the others absent",
        &out,
        "mail-j-prod",
        false,
    );
    passed(
        "false smtp_host, the others absent",
        &out,
        "mail-m-prod",
        false,
    );
    passed(
        "zero smtp_host, the others absent",
        &out,
        "mail-n-prod",
        false,
    );
    refused_naming(
        "control: a string smtp_host, smtp_port absent",
        &out,
        "mail-k-prod",
        MISSING_OR_BLANK,
        &["smtp_port"],
    );
    refused(
        "null smtp_starttls, non-local",
        &out,
        "mail-l-prod",
        "smtp_starttls is off, which only a local-dev inventory may set",
    );
}

#[test]
fn a_null_required_name_is_refused_and_named_and_a_null_starttls_passes_on_local() {
    // Arrange: one YAML local-dev inventory. Three required names null together with the rest of the local set (mail is on,
    // since smtp_host is a string); each of the same three names null alone, with the rest of the local set; and a null
    // STARTTLS with the rest of the local set.
    let three_null = with_each(
        &local_set(),
        &["smtp_port", "smtp_from_address", "smtp_username"],
        Value::Null,
    );
    let hosts: Hosts = vec![
        ("mail-m-local", three_null),
        (
            "mail-n-local",
            with(&local_set(), "smtp_starttls", Value::Null),
        ),
        (
            "mail-username-null-local",
            with(&local_set(), "smtp_username", Value::Null),
        ),
        (
            "mail-from-null-local",
            with(&local_set(), "smtp_from_address", Value::Null),
        ),
        (
            "mail-port-null-local",
            with(&local_set(), "smtp_port", Value::Null),
        ),
    ];

    // Act
    let out = run_yaml(&hosts, &[]);

    // Assert: refused and named as missing or blank, not passed because a null reads as the text "None"; and the
    // local-dev host passes the null STARTTLS, as it passes false.
    refused_naming(
        "three required names null",
        &out,
        "mail-m-local",
        MISSING_OR_BLANK,
        &["smtp_port", "smtp_from_address", "smtp_username"],
    );
    passed("null smtp_starttls, local-dev", &out, "mail-n-local", true);
    // Each of the three hosts nulls one required name alone, so its refusal names that name and no other.
    for (host, name) in [
        ("mail-username-null-local", "smtp_username"),
        ("mail-from-null-local", "smtp_from_address"),
        ("mail-port-null-local", "smtp_port"),
    ] {
        refused_naming(name, &out, host, MISSING_OR_BLANK, &[name]);
    }
}

#[test]
fn each_command_line_name_is_refused_and_named_with_smtp_host_unset() {
    // Arrange: no inventory SMTP name, so smtp_host is unset; all five names go on the command line in one run.
    let hosts: Hosts = vec![("mail-local", vec![])];
    let extra = [
        ("smtp_host", "x"),
        ("smtp_port", "x"),
        ("smtp_starttls", "x"),
        ("smtp_username", "x"),
        ("smtp_from_address", "x"),
    ];

    // Act
    let out = run(&hosts, &extra);

    // Assert: refused, and the refusal names each of the five.
    refused_naming(
        "five command-line names",
        &out,
        "mail-local",
        "not in the inventory:",
        &[
            "smtp_host",
            "smtp_port",
            "smtp_starttls",
            "smtp_username",
            "smtp_from_address",
        ],
    );
}

#[test]
fn a_command_line_name_is_refused_even_when_the_inventory_sets_it() {
    // Arrange: the complete local set, with smtp_port on the command line too: the inventory's value is outranked.
    let hosts: Hosts = vec![("mail-local", local_set())];

    // Act
    let out = run(&hosts, &[("smtp_port", "2525")]);

    // Assert
    refused_naming(
        "smtp_port on both",
        &out,
        "mail-local",
        "not in the inventory:",
        &["smtp_port"],
    );
}

#[test]
fn names_that_only_contain_a_smtp_name_pass() {
    // Arrange: two names that hold an SMTP name as a part, on a non-local inventory with mail off.
    let hosts: Hosts = vec![("mail-prod", vec![])];

    // Act
    let out = run(&hosts, &[("smtp_hostname", "x"), ("my_smtp_host", "x")]);

    // Assert: exact name matching means neither is refused.
    passes("smtp_hostname and my_smtp_host", &out);
    passed("smtp_hostname and my_smtp_host", &out, "mail-prod", false);
}

#[test]
fn each_test_mail_recipient_on_the_command_line_is_refused_and_named() {
    // Arrange: the complete local set, so mail is on and the inventory could name a recipient; each recipient name goes on
    // the command line alone, in its own run, because `-e` applies to every host of its run.
    let hosts: Hosts = vec![("mail-local", local_set())];

    for name in ["smtp_test_recipient", "o11y_alert_email"] {
        // Act
        let out = run(&hosts, &[(name, "someone@example.test")]);

        // Assert: refused, and the refusal names this recipient.
        refused_naming(name, &out, "mail-local", "not in the inventory:", &[name]);
    }
}

#[test]
fn names_that_only_contain_a_test_mail_recipient_pass() {
    // Arrange: two names that hold a recipient name as a part, on a non-local inventory with mail off.
    let hosts: Hosts = vec![("mail-prod", vec![])];

    // Act
    let out = run(
        &hosts,
        &[
            ("smtp_test_recipients", "someone@example.test"),
            ("my_o11y_alert_email", "someone@example.test"),
        ],
    );

    // Assert: exact name matching means neither is refused.
    passes("smtp_test_recipients and my_o11y_alert_email", &out);
    passed(
        "smtp_test_recipients and my_o11y_alert_email",
        &out,
        "mail-prod",
        false,
    );
}
