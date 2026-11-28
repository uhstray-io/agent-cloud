//! The static tests of the zone's mail DNS adoption (AC-1129): `platform/infra/cloudflare/mail.tf`,
//! the gitignored generated imports file, and the apply playbook's mail tasks, read as text and YAML.
//!
//! mail.tf must keep `proxied = false`, `prevent_destroy = true` and an empty default, and hold no
//! address, record id or site name. The generated `mail-imports.tf` is ignored by its exact name and
//! never tracked. The playbook refuses the record map as an extra var, removes a stale generated file
//! only in a real run, keeps the bearer-token lookup and the guard hidden, and applies only after the
//! mail guard's assert.

use agent_cloud_tests::repo;
use agent_cloud_tests::text::read;
use agent_cloud_tests::yaml::Node;
use regex::Regex;

const MAIL_TF: &str = "platform/infra/cloudflare/mail.tf";
const GITIGNORE: &str = "platform/infra/cloudflare/.gitignore";
const IMPORTS: &str = "platform/infra/cloudflare/mail-imports.tf";
const PLAYBOOK: &str = "platform/playbooks/apply-cloudflare-tofu.yml";
const LOOKUP: &str = "platform/playbooks/tasks/read-cloudflare-record-ids.yml";

fn name_of(task: &Node) -> Option<&str> {
    task.get("name").and_then(Node::as_str)
}

fn named<'a>(tasks: &'a [Node], name: &str) -> &'a Node {
    let found: Vec<&Node> = tasks.iter().filter(|t| name_of(t) == Some(name)).collect();
    assert_eq!(found.len(), 1, "exactly one task named {name:?}");
    found[0]
}

fn position_of(tasks: &[Node], name: &str) -> usize {
    tasks
        .iter()
        .position(|t| name_of(t) == Some(name))
        .unwrap_or_else(|| panic!("no task named {name:?}"))
}

fn str_at<'a>(task: &'a Node, module: &str, key: &str) -> Option<&'a str> {
    task.get(module)
        .and_then(|m| m.get(key))
        .and_then(Node::as_str)
}

fn when_items(task: &Node) -> Vec<String> {
    match task.get("when") {
        Some(Node::Str(s)) => vec![s.clone()],
        Some(Node::Seq(items)) => items
            .iter()
            .map(|i| i.as_str().unwrap_or("<non-string>").to_owned())
            .collect(),
        _ => vec![],
    }
}

/// Whether `.gitignore` text holds `line` as one whole line, comments and blanks aside.
fn ignores_exactly(text: &str, line: &str) -> bool {
    text.lines().any(|l| l == line)
}

#[test]
fn mail_tf_keeps_its_protections_and_holds_no_instance_value() {
    let text = read(MAIL_TF);
    for needle in ["proxied         = false", "prevent_destroy = true"] {
        assert!(text.contains(needle), "{MAIL_TF}: no {needle:?}");
    }
    let variable = text
        .split("variable \"mail_dns_records\" {")
        .nth(1)
        .and_then(|rest| rest.split("\nresource ").next())
        .expect("the mail_dns_records variable");
    assert!(
        Regex::new(r"(?m)^\s*default\s*=\s*\{\}\s*$")
            .unwrap()
            .is_match(variable),
        "mail_dns_records has no empty default"
    );
    let ipv4 = Regex::new(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b").unwrap();
    let hex32 = Regex::new(r"[0-9a-fA-F]{32}").unwrap();
    assert!(!ipv4.is_match(&text), "{MAIL_TF}: an IPv4 literal");
    assert!(!hex32.is_match(&text), "{MAIL_TF}: a 32-hex literal");
    assert!(
        !text.to_lowercase().contains("uhstray"),
        "{MAIL_TF}: a site name"
    );
}

#[test]
fn the_generated_imports_file_is_ignored_by_its_exact_name_and_never_tracked() {
    let text = read(GITIGNORE);
    assert!(ignores_exactly(&text, "mail-imports.tf"), "{GITIGNORE}");
    // The matcher itself refuses near misses: a suffix, a glob, a prefix or trailing space.
    for near in [
        "mail-imports.tf.bak",
        "*.tf",
        "x-mail-imports.tf",
        "mail-imports.tf ",
    ] {
        assert!(
            !ignores_exactly(&format!("{near}\n"), "mail-imports.tf"),
            "{near:?} counted as the exact line"
        );
    }
    assert!(
        !repo::ls_files(&["platform/infra/cloudflare"]).contains(&IMPORTS.to_owned()),
        "{IMPORTS} is tracked"
    );
}

#[test]
fn the_record_map_is_refused_as_an_extra_var() {
    let tasks = repo::tasks(PLAYBOOK);
    let task = named(&tasks, "Refuse the mail record map as an extra var");
    assert_eq!(
        str_at(task, "ansible.builtin.assert", "that"),
        Some("'cloudflare_mail_dns_records' not in ('' | extra_var_names)")
    );
}

#[test]
fn a_stale_imports_file_is_removed_only_in_a_real_run_and_refused_in_a_dry_run() {
    let tasks = repo::tasks(PLAYBOOK);
    let remove = named(&tasks, "Remove a stale generated mail imports file");
    assert_eq!(
        str_at(remove, "ansible.builtin.file", "state"),
        Some("absent")
    );
    assert_eq!(when_items(remove), ["not ansible_check_mode"]);
    let refuse = named(
        &tasks,
        "Dry run: refuse a stale generated mail imports file",
    );
    assert_eq!(
        str_at(refuse, "ansible.builtin.assert", "that"),
        Some("not _mail_imports_stale.stat.exists")
    );
    assert_eq!(when_items(refuse), ["ansible_check_mode"]);
}

#[test]
fn the_lookup_is_hidden_and_loops_over_the_clean_input() {
    let tasks = repo::tasks(LOOKUP);
    let lookup = named(
        &tasks,
        "Read the live Cloudflare records for each declared mail record",
    );
    assert!(lookup.get("ansible.builtin.uri").is_some());
    assert_eq!(lookup.get("no_log"), Some(&Node::Bool(true)));
    assert_eq!(lookup.get("check_mode"), Some(&Node::Bool(false)));
    assert_eq!(
        lookup.get("loop").and_then(Node::as_str),
        Some("{{ _mail_records | dict2items }}")
    );
    let ids = named(&tasks, "Match the declared mail records to live record ids");
    assert_eq!(ids.get("no_log"), Some(&Node::Bool(true)));
}

#[test]
fn no_visible_task_loops_over_or_prints_a_mail_register() {
    let protected = [
        "_mail_lookup",
        "_mail_ids_raw",
        "_mail_plan_guard_raw",
        "_mail_verify_guard_raw",
    ];
    for rel in [PLAYBOOK, LOOKUP] {
        for task in repo::tasks(rel) {
            if task.get("no_log") == Some(&Node::Bool(true)) {
                continue;
            }
            let Node::Map(entries) = &task else { continue };
            for (key, value) in entries {
                let key = key.as_str().unwrap_or("");
                let looped = key == "loop" || key.starts_with("with_");
                let printed = key == "ansible.builtin.debug";
                if !(looped || printed) {
                    continue;
                }
                let text = format!("{value:?}");
                for reg in protected {
                    assert!(
                        !text.contains(reg),
                        "{rel}: {:?} {key} reads {reg}",
                        name_of(&task)
                    );
                }
            }
        }
    }
}

#[test]
fn the_mail_guard_is_hidden_and_apply_comes_after_its_assert() {
    let tasks = repo::tasks(PLAYBOOK);
    let guard = named(&tasks, "Check the saved mail records plan");
    assert_eq!(guard.get("no_log"), Some(&Node::Bool(true)));
    let verify = named(&tasks, "Check the post-apply mail records plan");
    assert_eq!(verify.get("no_log"), Some(&Node::Bool(true)));
    let assert_i = position_of(
        &tasks,
        "Require the saved mail records plan to change nothing",
    );
    let apply_i = position_of(&tasks, "OpenTofu apply");
    assert!(
        assert_i < apply_i,
        "the mail guard assert must come before apply"
    );
}

#[test]
fn the_run_block_always_removes_the_generated_imports_file() {
    let tasks = repo::tasks(PLAYBOOK);
    let block = named(&tasks, "OpenTofu run");
    let always = block
        .get("always")
        .and_then(Node::as_seq)
        .expect("the OpenTofu run block's always list");
    let found: Vec<&Node> = always
        .iter()
        .filter(|t| name_of(t) == Some("Remove the generated mail imports file"))
        .collect();
    assert_eq!(
        found.len(),
        1,
        "the always list removes the generated file once"
    );
    assert_eq!(
        str_at(found[0], "ansible.builtin.file", "state"),
        Some("absent")
    );
    assert_eq!(
        str_at(found[0], "ansible.builtin.file", "path"),
        Some("{{ _tf_dir }}/{{ _mail_imports_file }}")
    );
}
