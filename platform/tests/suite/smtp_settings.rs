//! The static tier of the SMTP settings (AC-1124): the six inventory names, their one definition in each inventory, the
//! seed entry for the three service tokens, and the shape of the guard `platform/playbooks/tasks/assert-smtp-settings.yml`.
//!
//! - bootstrap-local-dev.yml's `_seed_specs` holds an `smtp` spec with exactly the three token fields, each a LOCAL_FAKE value.
//! - The example's `all.vars` and bootstrap's `[all:vars]` section (in `_inv_ini`) carry the six names with the same values,
//!   and the six names appear in no other `[...:vars]` section of the bootstrap INI: one definition per inventory, no
//!   per-group copy. The `[all:vars]` section follows the `localhost` line and comes before `[dns_svc]`.
//! - The production template names none of the six uncommented: its values live in site-config.
//! - The guard has three asserts, in order. The first has no `when`; the second and third carry the same literal `when`.
//!   Each assert is `quiet: true`, and no task holds `no_log`, `register`, `set_fact`, `meta` or task `vars`. No `that`
//!   or `when` holds a template delimiter. Each expression names the values it reads: the five names for the first, the
//!   four for the second, and the local-dev identity for the third. The second refuses a null as it refuses a blank: each
//!   of its four names holds `is not none`.
//!
//! Structural only: the files are read as text and as YAML. The playbook tier (assert_smtp_settings_playbook.rs) runs the
//! guard and proves what these checks cannot: that each expression refuses what it names.

use agent_cloud_tests::{playbook, text};
use regex::Regex;
use serde_json::Value;
use std::collections::BTreeSet;

const BOOTSTRAP: &str = "platform/playbooks/bootstrap-local-dev.yml";
const EXAMPLE: &str = "platform/inventory/local-dev.yml.example";
const PRODUCTION: &str = "platform/inventory/production.yml";
const GUARD: &str = "platform/playbooks/tasks/assert-smtp-settings.yml";

/// The six inventory names of the plan's unit S3, in the plan's order.
const SIX: [&str; 6] = [
    "smtp_host",
    "smtp_port",
    "smtp_starttls",
    "smtp_username",
    "smtp_from_address",
    "o11y_alert_email",
];

/// The seven names the command line may not set (the first check of the guard): the five SMTP names, then the two
/// test-mail recipients (AC-1486), because an extra var would send the production test mail to an address the inventory
/// does not name.
const COMMAND_LINE: [&str; 7] = [
    "smtp_host",
    "smtp_port",
    "smtp_starttls",
    "smtp_username",
    "smtp_from_address",
    "smtp_test_recipient",
    "o11y_alert_email",
];

/// The four names the second check requires once mail is on.
const REQUIRED: [&str; 4] = [
    "smtp_host",
    "smtp_port",
    "smtp_from_address",
    "smtp_username",
];

/// The literal `when` of the second and third checks: mail is on when `smtp_host` is set to something. `default('', true)`
/// turns a null `smtp_host` into the empty string, so a null reads as off, as an unset one does.
const MAIL_ON: &str = "(smtp_host | default('', true) | string) | length > 0";

/// The three token fields of the `smtp` seed spec.
const TOKEN_FIELDS: [&str; 3] = [
    "authentik_smtp_token",
    "grafana_smtp_token",
    "plane_smtp_token",
];

/// A YAML file as a JSON value.
fn doc(rel: &str) -> Value {
    playbook::loads(&text::read(rel))
}

/// The first value under `key` anywhere in `v`, searched depth first.
fn find_key<'a>(v: &'a Value, key: &str) -> Option<&'a Value> {
    match v {
        Value::Object(map) => map
            .get(key)
            .or_else(|| map.values().find_map(|child| find_key(child, key))),
        Value::Array(items) => items.iter().find_map(|child| find_key(child, key)),
        _ => None,
    }
}

/// A scalar as the text an inventory line would hold: `1025` for the integer, `false` for the boolean.
fn scalar(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// The `(key, value)` pairs of each `[...]` section of an INI text, in order. A section is named with its brackets.
fn ini_sections(ini: &str) -> Vec<(String, Vec<(String, String)>)> {
    let mut sections: Vec<(String, Vec<(String, String)>)> = Vec::new();
    for line in ini.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if line.starts_with('[') && line.ends_with(']') {
            sections.push((line.to_owned(), Vec::new()));
        } else if let Some((key, value)) = line.split_once('=')
            && let Some((_, pairs)) = sections.last_mut()
        {
            pairs.push((key.trim().to_owned(), value.trim().to_owned()));
        }
    }
    sections
}

/// The zone bootstrap's `_dev_zone` defaults to, as mailpit.rs reads it.
fn bootstrap_zone(bootstrap: &str) -> String {
    Regex::new(r#"_dev_zone: "\{\{ dev_zone \| default\('([^']+)'\) \}\}""#)
        .expect("the zone pattern compiles")
        .captures(bootstrap)
        .expect("bootstrap's _dev_zone default")[1]
        .to_owned()
}

#[test]
fn the_seed_spec_smtp_holds_exactly_the_three_token_fields() {
    // Arrange
    let bootstrap = doc(BOOTSTRAP);
    let specs = find_key(&bootstrap, "_seed_specs").expect("bootstrap _seed_specs");

    // Act
    let smtp = specs["smtp"].as_object().expect("an smtp seed spec");
    let mut fields: Vec<&str> = smtp.keys().map(String::as_str).collect();
    fields.sort_unstable();

    // Assert: the three fields, each a LOCAL_FAKE placeholder named for its field.
    let mut expected = TOKEN_FIELDS.to_vec();
    expected.sort_unstable();
    assert_eq!(fields, expected, "the smtp seed spec's fields");
    for field in TOKEN_FIELDS {
        assert_eq!(
            smtp[field].as_str(),
            Some(format!("LOCAL_FAKE_{field}_placeholder").as_str()),
            "the smtp seed value for {field}"
        );
    }
}

#[test]
fn the_example_and_the_bootstrap_inventory_define_the_six_names_once_with_the_same_values() {
    // Arrange
    let example = doc(EXAMPLE);
    let all_vars = example["all"]["vars"]
        .as_object()
        .expect("the example's all.vars");
    let bootstrap_text = text::read(BOOTSTRAP);
    let bootstrap = playbook::loads(&bootstrap_text);
    let ini = find_key(&bootstrap, "_inv_ini")
        .and_then(Value::as_str)
        .expect("bootstrap _inv_ini");
    let zone = bootstrap_zone(&bootstrap_text);
    let sections = ini_sections(ini);

    // Act: the [all:vars] sections of the INI.
    let all_sections: Vec<&(String, Vec<(String, String)>)> = sections
        .iter()
        .filter(|(header, _)| header == "[all:vars]")
        .collect();

    // Assert: exactly one [all:vars] section, which holds each name's value, after the localhost line and before [dns_svc].
    assert_eq!(all_sections.len(), 1, "bootstrap _inv_ini: one [all:vars]");
    let ini_values = &all_sections[0].1;
    let lines: Vec<&str> = ini.lines().map(str::trim).collect();
    let localhost = lines
        .iter()
        .position(|l| l.starts_with("localhost "))
        .expect("the localhost line");
    let all_vars_at = lines
        .iter()
        .position(|l| *l == "[all:vars]")
        .expect("the [all:vars] header");
    let dns = lines
        .iter()
        .position(|l| *l == "[dns_svc]")
        .expect("the [dns_svc] header");
    assert!(
        localhost < all_vars_at && all_vars_at < dns,
        "[all:vars] must follow the localhost line and precede [dns_svc]"
    );

    // Assert: each name is in the example's all.vars and in the INI's [all:vars] with the same value; the INI
    // substitutes the zone for its template.
    for name in SIX {
        let example_value = all_vars
            .get(name)
            .map(scalar)
            .unwrap_or_else(|| panic!("{EXAMPLE} all.vars has no {name}"));
        let ini_value = ini_values
            .iter()
            .find(|(key, _)| key == name)
            .map(|(_, value)| value.replace("{{ _dev_zone }}", &zone))
            .unwrap_or_else(|| panic!("bootstrap [all:vars] has no {name}"));
        assert_eq!(
            example_value, ini_value,
            "the {name} value in both inventories"
        );
    }

    // Assert: the six names appear in no other [...:vars] section and in no group section: no per-group copy.
    for (header, pairs) in &sections {
        if header == "[all:vars]" {
            continue;
        }
        for name in SIX {
            assert!(
                !pairs.iter().any(|(key, _)| key == name),
                "bootstrap {header} repeats {name}; the value has one definition"
            );
        }
    }
}

#[test]
fn the_production_template_names_none_of_the_six_uncommented() {
    // Arrange: a commented line is not in the document, so a key the document holds is an uncommented definition.
    let production = doc(PRODUCTION);

    // Act + Assert: find_key returns Some for a key whose value is null too, so a null is a definition.
    for name in SIX {
        assert!(
            find_key(&production, name).is_none(),
            "{PRODUCTION} defines {name} uncommented; its values live in site-config"
        );
    }
}

/// The task's module arguments under its short name, `ansible.builtin.` or `ansible.legacy.` spelling, or None.
fn module<'a>(task: &'a Value, short: &str) -> Option<&'a Value> {
    task.get(format!("ansible.builtin.{short}"))
        .or_else(|| task.get(format!("ansible.legacy.{short}")))
        .or_else(|| task.get(short))
}

/// The `that` expressions of an assert task, as strings.
fn that_items(task: &Value) -> Vec<String> {
    let args = module(task, "assert").expect("an assert task");
    args["that"]
        .as_array()
        .expect("a that list")
        .iter()
        .map(|item| item.as_str().expect("a that expression").to_owned())
        .collect()
}

#[test]
fn the_guard_is_three_quiet_asserts_in_order_with_no_state_no_secret_and_no_delimiter() {
    // Arrange
    let guard = doc(GUARD);
    let tasks = guard.as_array().expect("a task list");

    // Assert: three tasks, in the order the plan gives them.
    assert_eq!(tasks.len(), 3, "the guard holds three asserts");
    for task in tasks {
        let name = task["name"].as_str().unwrap_or("<unnamed>");

        // No task holds a secret, a stored value, a task variable or a meta action.
        for key in ["no_log", "register", "vars", "block"] {
            assert!(task.get(key).is_none(), "{name}: holds {key}");
        }
        for short in ["set_fact", "meta"] {
            assert!(module(task, short).is_none(), "{name}: uses {short}");
        }

        // Each is a quiet assert, and its expressions hold no template delimiter.
        let args = module(task, "assert").unwrap_or_else(|| panic!("{name}: not an assert"));
        assert_eq!(args["quiet"], Value::Bool(true), "{name}: quiet");
        for expression in that_items(task) {
            assert!(
                !expression.contains("{{") && !expression.contains("{%"),
                "{name}: a that expression holds a template delimiter: {expression}"
            );
        }
    }

    // The first check has no `when`; the second and third share the literal `when`.
    assert!(
        tasks[0].get("when").is_none(),
        "the command-line check runs always"
    );
    assert_eq!(
        tasks[1]["when"].as_str(),
        Some(MAIL_ON),
        "the required-names check"
    );
    assert_eq!(
        tasks[2]["when"].as_str(),
        Some(MAIL_ON),
        "the STARTTLS check"
    );

    // Each expression names the values it reads.
    let command_line = that_items(&tasks[0]).join(" ");
    let command_line_message = module(&tasks[0], "assert").expect("an assert task")["fail_msg"]
        .as_str()
        .expect("a fail_msg")
        .to_owned();
    for name in COMMAND_LINE {
        assert!(
            command_line.contains(&format!("'{name}'")),
            "the command-line check does not name {name}"
        );
        assert!(
            command_line_message.contains(&format!("'{name}'")),
            "the command-line check's fail_msg does not name {name}"
        );
    }
    assert!(
        command_line.contains("extra_var_names"),
        "the command-line check reads the extra-var names"
    );

    let required = that_items(&tasks[1]).join(" ");
    for name in REQUIRED {
        assert!(
            required.contains(&format!("{name} is defined")),
            "the required-names check does not require {name}"
        );
        assert!(
            required.contains(&format!("{name} is not none")),
            "the required-names check does not refuse a null {name}"
        );
    }
    assert!(
        required.contains("trim"),
        "the required-names check trims a value before it measures it"
    );

    let starttls = that_items(&tasks[2]).join(" ");
    assert!(
        starttls.contains("smtp_starttls"),
        "the STARTTLS check reads smtp_starttls"
    );
    assert!(
        starttls.contains("| bool"),
        "the STARTTLS check reads smtp_starttls as a boolean"
    );
    assert!(
        starttls.contains("local_dev_inventory"),
        "the STARTTLS check asks the local-dev identity"
    );
}

#[test]
fn the_required_check_and_its_refusal_list_name_the_same_fields() {
    // Arrange: the required-names check is the guard's second task. Its `that` expressions and the list its fail_msg
    // loops over are two copies of one set of names, and no register links them, so this test holds them together.
    let guard = doc(GUARD);
    let task = &guard.as_array().expect("a task list")[1];

    // Act: the name each `that` expression requires. The pattern is anchored, so a name mentioned later in an
    // expression does not count.
    let requires = Regex::new(r"^(smtp_\w+) is defined").expect("the requirement pattern compiles");
    let from_that: BTreeSet<String> = that_items(task)
        .iter()
        .map(|expression| {
            requires
                .captures(expression)
                .unwrap_or_else(|| panic!("a that expression requires no name: {expression}"))[1]
                .to_owned()
        })
        .collect();

    // Act: the names in the list the fail_msg loops over. The folded scalar joins the list's two lines with a space.
    let fail_msg = module(task, "assert").expect("an assert task")["fail_msg"]
        .as_str()
        .expect("a fail_msg");
    let list = Regex::new(r"for n in \[([^\]]*)\]")
        .expect("the loop pattern compiles")
        .captures(fail_msg)
        .expect("the fail_msg loops over the names")[1]
        .to_owned();
    let from_fail: BTreeSet<String> = list
        .split(',')
        .map(|item| item.trim().trim_matches('\'').to_owned())
        .collect();

    // Assert: the `that` expressions, the refusal list and REQUIRED name one set of fields.
    let required: BTreeSet<String> = REQUIRED.iter().map(|name| (*name).to_owned()).collect();
    assert_eq!(
        from_that, required,
        "the names the that expressions require"
    );
    assert_eq!(from_fail, required, "the names the fail_msg loop lists");
}
