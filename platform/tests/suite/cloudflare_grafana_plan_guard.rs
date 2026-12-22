//! The static tests of the Cloudflare Grafana apply gate (plan 24, Phase 4): the two that read
//! the apply playbook and the Semaphore templates as YAML.
//!
//! Replaces three tests of `platform/tests/test_cloudflare_grafana_plan_guard.py`: two are kept
//! here and the third is dropped (see the port map). The rest of that file imports the guard
//! script in-process and stays in Python.
//!
//! Port map (Python test → Rust fn):
//!
//! | Python test | Rust fn |
//! |---|---|
//! | `test_apply_is_bound_to_the_saved_plan_and_digest_is_a_survey_input` | `apply_is_bound_to_the_saved_plan_and_digest_is_a_survey_input` |
//! | `test_generic_cloudflare_executor_stays_unrestricted_and_grafana_uses_wrapper` | `generic_cloudflare_executor_stays_unrestricted_and_grafana_uses_wrapper` |
//! | `test_editor_exception_is_scoped_and_capacity_gates_stay_open` | dropped: pinned OpenSpec checkbox state and prose, no code behaviour |
//!
//! The Python helper `_tasks()` read the `localhost` play with `yaml.safe_load`; the Rust reads
//! it with the suite's PyYAML-compatible loader. Python's `" ".join(s.split())` is `normalise`.

use agent_cloud_tests::repo;
use agent_cloud_tests::yaml::{self, Node};

const PLAYBOOK: &str = "platform/playbooks/apply-cloudflare-tofu.yml";
const WRAPPER: &str = "platform/playbooks/apply-cloudflare-grafana-api-tofu.yml";
const TEMPLATES: &str = "platform/semaphore/templates.yml";

/// Python's `" ".join(condition.split())`: whitespace runs become one space, ends trimmed.
fn normalise(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn name_of(task: &Node) -> Option<&str> {
    task.get("name").and_then(Node::as_str)
}

/// The index of the first task named `name`; panics when there is none (Python's `list.index`).
fn position_of(tasks: &[Node], name: &str) -> usize {
    tasks
        .iter()
        .position(|task| name_of(task) == Some(name))
        .unwrap_or_else(|| panic!("no task named {name:?}"))
}

/// The first task named `name` (Python's `next(t for t in tasks if t.get("name") == name)`).
fn named<'a>(tasks: &'a [Node], name: &str) -> &'a Node {
    &tasks[position_of(tasks, name)]
}

/// `task["ansible.builtin.command"]["argv"]` as strings. A non-string item is shown as a marker.
fn argv(task: &Node) -> Vec<String> {
    task.get("ansible.builtin.command")
        .and_then(|command| command.get("argv"))
        .and_then(Node::as_seq)
        .unwrap_or_else(|| panic!("{:?}: no command argv", name_of(task)))
        .iter()
        .map(|arg| arg.as_str().unwrap_or("<non-string>").to_owned())
        .collect()
}

/// The apply playbook's `localhost` play (Python's `next(p for p in yaml.safe_load(...) if
/// p.get("hosts") == "localhost")`).
fn localhost_play() -> Node {
    let doc = yaml::load_one(&repo::path(PLAYBOOK)).expect("the apply playbook is empty");
    doc.as_seq()
        .expect("the playbook is a list of plays")
        .iter()
        .find(|play| play.get("hosts").and_then(Node::as_str) == Some("localhost"))
        .expect("a localhost play")
        .clone()
}

/// The `localhost` play's tasks.
fn localhost_tasks() -> Vec<Node> {
    localhost_play()
        .get("tasks")
        .and_then(Node::as_seq)
        .expect("the localhost play's tasks")
        .to_vec()
}

/// Every Semaphore template, in file order.
fn templates() -> Vec<Node> {
    let doc = yaml::load_one(&repo::path(TEMPLATES)).expect("templates.yml is empty");
    doc.get("templates")
        .and_then(Node::as_seq)
        .expect("a `templates` list")
        .to_vec()
}

/// The first template named `name`.
fn template<'a>(templates: &'a [Node], name: &str) -> &'a Node {
    templates
        .iter()
        .find(|t| name_of(t) == Some(name))
        .unwrap_or_else(|| panic!("no template named {name:?}"))
}

/// The first survey variable of `template` named `name`.
fn survey_var<'a>(template: &'a Node, name: &str) -> &'a Node {
    template
        .get("survey_vars")
        .and_then(Node::as_seq)
        .and_then(|vars| {
            vars.iter()
                .find(|var| var.get("name").and_then(Node::as_str) == Some(name))
        })
        .unwrap_or_else(|| panic!("no survey variable {name:?}"))
}

#[test]
fn apply_is_bound_to_the_saved_plan_and_digest_is_a_survey_input() {
    let play_tasks = localhost_tasks();
    let block = named(&play_tasks, "OpenTofu run");
    let tasks = block
        .get("block")
        .and_then(Node::as_seq)
        .expect("the OpenTofu run block");
    let receipt_keys = "['actions', 'digest', 'digest_matches', 'position', 'reason', 'resource', \
                        'root_field_changes', 'rule_ref', 'safe', 'status']";
    for (name, variable) in [
        ("Unpack the safe plan receipt", "_tf_plan_guard"),
        (
            "Unpack the post-apply zero-diff receipt",
            "_tf_verify_guard",
        ),
    ] {
        // unpack["block"][1]["ansible.builtin.assert"]["that"]: the second task is the field check.
        let conditions = named(tasks, name)
            .get("block")
            .and_then(Node::as_seq)
            .and_then(|inner| inner.get(1))
            .and_then(|check| check.get("ansible.builtin.assert"))
            .and_then(|assert| assert.get("that"))
            .and_then(Node::as_seq)
            .unwrap_or_else(|| panic!("{name}: no assert list at block[1]"));
        let normalised: Vec<String> = conditions
            .iter()
            .map(|condition| normalise(condition.as_str().expect("a string condition")))
            .collect();
        assert_eq!(
            normalised,
            [
                format!("{variable} is mapping"),
                format!("({variable}.keys() | list | sort) == {receipt_keys} | sort"),
            ]
        );
    }
    let gate_i = position_of(
        tasks,
        "Require the reviewed Grafana rule insertion before apply",
    );
    let apply_i = position_of(tasks, "OpenTofu apply");
    assert!(gate_i < apply_i, "the gate must come before apply");
    // The run tier proves the expression on the mail path only
    // (cloudflare_mail_tofu_run_playbook::a_real_apply_with_mail_records_applies_only_the_saved_plan).
    // No run applies with the Grafana guard alone, so this pin keeps the apply keyed on
    // `_tf_saved_plan`, the switch that holds the Grafana guard, until one does (AC-1279).
    assert_eq!(
        argv(&tasks[apply_i]).last().map(String::as_str),
        Some("{{ _tf_planfile if _tf_saved_plan | bool else '-auto-approve' }}"),
    );
    // The saved-plan switch must keep the Grafana guard: without it, the Grafana apply would plan
    // again with -auto-approve instead of applying the reviewed plan.
    let saved_plan = localhost_play()
        .get("vars")
        .and_then(|vars| vars.get("_tf_saved_plan"))
        .and_then(Node::as_str)
        .map(str::to_owned)
        .expect("the _tf_saved_plan play var");
    assert!(
        saved_plan.contains("_cloudflare_grafana_guard | default(false)"),
        "_tf_saved_plan does not include the Grafana guard: {saved_plan}"
    );
    let validate_i = position_of(tasks, "Validate the exact Grafana ruleset plan");
    assert_eq!(tasks[validate_i].get("no_log"), Some(&Node::Bool(true)));
    let validate = tasks[validate_i]
        .get("ansible.builtin.command")
        .expect("the validate task's command");
    assert!(
        matches!(validate.get("stdin"), Some(Node::Str(s)) if !s.is_empty()),
        "{:?}: the validate task takes the plan on stdin",
        name_of(&tasks[validate_i])
    );
    assert!(
        argv(&tasks[validate_i])
            .join(" ")
            .contains("reviewed_plan_digest"),
        "the validate task does not pass the reviewed digest"
    );
    let gate = named(
        tasks,
        "Require the reviewed Grafana rule insertion before apply",
    )
    .get("ansible.builtin.assert")
    .expect("the gate's assert");
    assert_eq!(
        gate.get("that"),
        Some(&Node::Seq(vec![
            Node::Str("_tf_plan_guard.safe | default(false) | bool".to_owned()),
            Node::Str("_tf_plan_guard.status | default('') in ['insert', 'present']".to_owned()),
            Node::Str("_tf_plan_guard.digest_matches | default(false) | bool".to_owned()),
        ])),
    );
    let all = templates();
    let entry = template(&all, "Apply Grafana API Cloudflare Tofu (Dev)");
    let digest = survey_var(entry, "reviewed_plan_digest");
    assert_eq!(digest.get("required"), Some(&Node::Bool(false)));
    let description = digest
        .get("description")
        .and_then(Node::as_str)
        .expect("the digest's description");
    assert!(description.to_lowercase().contains("apply") && description.contains("SHA-256"));
}

#[test]
fn generic_cloudflare_executor_stays_unrestricted_and_grafana_uses_wrapper() {
    let all = templates();
    let generic = template(&all, "Apply Cloudflare Tofu");
    let dedicated = template(&all, "Apply Grafana API Cloudflare Tofu (Dev)");
    let doc = yaml::load_one(&repo::path(WRAPPER)).expect("the wrapper playbook is empty");
    let wrapper = doc.as_seq().expect("the wrapper is a list");
    let generic_names: Vec<&str> = generic
        .get("survey_vars")
        .and_then(Node::as_seq)
        .expect("a survey_vars list")
        .iter()
        .map(|var| {
            var.get("name")
                .and_then(Node::as_str)
                .expect("a survey variable with a name")
        })
        .collect();
    assert!(!generic_names.contains(&"reviewed_plan_digest"));
    assert_eq!(
        dedicated.get("repository").and_then(Node::as_str),
        Some("agent-cloud dev")
    );
    assert!(dedicated.get("dev_variant").is_none());
    assert!(
        !all.iter()
            .any(|t| name_of(t) == Some("Apply Grafana API Cloudflare Tofu"))
    );
    assert_eq!(
        dedicated.get("playbook").and_then(Node::as_str),
        Some(WRAPPER)
    );
    assert_eq!(
        wrapper[0]
            .get("ansible.builtin.import_playbook")
            .and_then(Node::as_str),
        Some("refuse-internal-extra-vars.yml"),
    );
    // Python dict equality: exactly these two keys, both true.
    let vars = wrapper[1].get("vars").expect("the wrapper's vars");
    assert_eq!(vars.as_map().map(|entries| entries.len()), Some(2));
    assert_eq!(vars.get("_extra_var_guard_nested"), Some(&Node::Bool(true)));
    assert_eq!(
        vars.get("_cloudflare_grafana_guard"),
        Some(&Node::Bool(true))
    );
}
