//! The embedded outpost's provider permissions on a fresh instance (AC-1135), static tier.
//!
//! `deploy-authentik.yml` Phase 3 checks the grant that lets the embedded outpost's service account
//! view the proxy providers attached to it, before the forward_auth probe runs. The check is
//! read-only, and the repair runs only when the check reports a gap, never under --check. These
//! tests read the playbook and the script it sends to the container, and check the shape of that
//! step: its place in Phase 3, the read-only probe, the guarded repair, the in-memory delivery of
//! the script, and the script's mode, refusal, repair and re-read. Structural only: nothing is run.

use agent_cloud_tests::repo;
use agent_cloud_tests::text::{assert_precedes, read};
use agent_cloud_tests::yaml::{self, Node};
use regex::Regex;

const PLAYBOOK: &str = "platform/playbooks/deploy-authentik.yml";
const TEMPLATE: &str =
    "platform/services/authentik/deployment/templates/converge-outpost-perms.py.j2";
const ZZ_SSO: &str = "platform/services/authentik/deployment/templates/zz-sso-bindings.yaml.j2";
const PHASE3: &str = "Phase 3: Verify authentik";
const SHAPE_CHECK: &str =
    "Outpost permissions: the Phase 1 app list and catalog have the expected shape";
const RENDER: &str = "Outpost permissions: render the convergence script";
const PROBE: &str = "Outpost permissions: check the embedded outpost's view access";
const REPAIR: &str = "Outpost permissions: grant the embedded outpost view access";
const RESULT: &str = "Outpost permissions: result";
const WAIT: &str = "Wait for the embedded outpost to serve forward_auth";
const ORDER: &str = "Blueprints: apply the app blueprints, then the SSO bindings";

/// The tasks of the Phase 3 play, in file order.
fn phase3_tasks() -> Vec<Node> {
    let doc = yaml::load_one(&repo::path(PLAYBOOK))
        .unwrap_or_else(|| panic!("{PLAYBOOK}: no YAML document"));
    let plays = doc
        .as_seq()
        .unwrap_or_else(|| panic!("{PLAYBOOK}: the document is not a play list"));
    let play = plays
        .iter()
        .find(|play| play.get("name").and_then(Node::as_str) == Some(PHASE3))
        .unwrap_or_else(|| panic!("{PLAYBOOK}: no play named `{PHASE3}`"));
    play.get("tasks")
        .and_then(Node::as_seq)
        .unwrap_or_else(|| panic!("{PHASE3}: no task list"))
        .to_vec()
}

/// Index of the first task of `tasks` whose name starts with `prefix`; panics when none does.
fn index_of(tasks: &[Node], prefix: &str) -> usize {
    tasks
        .iter()
        .position(|task| {
            task.get("name")
                .and_then(Node::as_str)
                .is_some_and(|name| name.starts_with(prefix))
        })
        .unwrap_or_else(|| panic!("{PHASE3}: no task whose name starts with `{prefix}`"))
}

/// The `ansible.builtin.command` arguments of a task; panics when the task has none.
fn command_of(task: &Node) -> &Node {
    task.get("ansible.builtin.command").unwrap_or_else(|| {
        panic!(
            "a task has no ansible.builtin.command: {:?}",
            task.get("name")
        )
    })
}

/// The words of a command's argv.
fn argv_of(task: &Node) -> Vec<&str> {
    command_of(task)
        .get("argv")
        .and_then(Node::as_seq)
        .unwrap_or_else(|| panic!("a command task has no argv"))
        .iter()
        .filter_map(Node::as_str)
        .collect()
}

/// The text a command task sends on stdin; panics when it sends none.
fn stdin_of(task: &Node) -> &str {
    command_of(task)
        .get("stdin")
        .and_then(Node::as_str)
        .unwrap_or_else(|| panic!("a command task sends no stdin"))
}

/// A string key of a task, empty when the key is absent or is not a string.
fn str_field<'a>(task: &'a Node, key: &str) -> &'a str {
    task.get(key).and_then(Node::as_str).unwrap_or_default()
}

#[test]
fn convergence_steps_sit_in_phase3_in_order_before_the_forward_auth_wait() {
    let tasks = phase3_tasks();
    let shape = index_of(&tasks, SHAPE_CHECK);
    let render = index_of(&tasks, RENDER);
    let probe = index_of(&tasks, PROBE);
    let repair = index_of(&tasks, REPAIR);
    let result = index_of(&tasks, RESULT);
    let wait = index_of(&tasks, WAIT);
    assert!(
        shape < render && render < probe && probe < repair && repair < result && result < wait,
        "{PHASE3}: the steps must run in this order, before the forward_auth wait: shape check \
         (task {shape}), render (task {render}), probe (task {probe}), repair (task {repair}), result (task {result}), \
         wait (task {wait})"
    );
}

#[test]
fn blueprint_apply_runs_before_the_outpost_checks_with_the_bindings_last() {
    let tasks = phase3_tasks();
    let order = index_of(&tasks, ORDER);
    let shape = index_of(&tasks, SHAPE_CHECK);
    let probe = index_of(&tasks, PROBE);
    assert!(
        order < shape && order < probe,
        "{PHASE3}: the blueprint apply (task {order}) must run before the shape check (task \
         {shape}) and the outpost probe (task {probe})"
    );
    let task = &tasks[order];
    let argv = argv_of(task);
    assert!(
        argv.ends_with(&["ak", "shell", "-c", "import sys; exec(sys.stdin.read())"]),
        "{ORDER}: must run the stdin script with `ak shell -c`, got {argv:?}"
    );
    let stdin = stdin_of(task);
    assert!(
        stdin.contains("apply_blueprint(str(row.pk))"),
        "{ORDER}: the script must apply each blueprint in-process with apply_blueprint"
    );
    assert!(
        stdin.contains("_enabled_apps | map('extract', authentik_app_catalog, 'file') | list"),
        "{ORDER}: the order must start from the Phase 1 app file expression"
    );
    assert!(
        stdin.contains("+ ['zz-sso-bindings.yaml']"),
        "{ORDER}: the SSO bindings file must be last in the order"
    );
    // Every row is discovered (exit 75 otherwise) before any apply, or a retry after a partial
    // apply reports no change; every row is re-read after all applies, so a worker run that saved
    // an error over a successful status fails the deploy. The final loop is the only one at
    // column 0 that walks the rows.
    assert_precedes(
        stdin,
        r"rows\.append\(\(path, row, want\)\)",
        r"apply_blueprint\(str",
    );
    assert_precedes(
        stdin,
        r"apply_blueprint\(str",
        r"^for path, row, want in rows:",
    );
    assert_precedes(stdin, r"^for path, row, want in rows:", r"sys\.exit\(4\)");
    assert_eq!(
        str_field(task, "when"),
        "not ansible_check_mode",
        "{ORDER}: the apply must be skipped under --check"
    );
    assert!(
        task.get("no_log").is_none(),
        "{ORDER}: no no_log; the task prints file names and states only"
    );
    assert!(
        task.get("ignore_errors").is_none(),
        "{ORDER}: ignore_errors would hide a blueprint that did not apply"
    );
    assert_ne!(
        task.get("failed_when"),
        Some(&Node::Bool(false)),
        "{ORDER}: failed_when must not be false"
    );
}

#[test]
fn probe_is_read_only_runs_under_check_mode_and_retries_only_on_75() {
    let tasks = phase3_tasks();
    let probe = &tasks[index_of(&tasks, PROBE)];
    assert_eq!(
        probe.get("check_mode"),
        Some(&Node::Bool(false)),
        "{PROBE}: check_mode must be false, so the probe runs under --check"
    );
    assert_eq!(
        probe.get("changed_when"),
        Some(&Node::Bool(false)),
        "{PROBE}: changed_when must be false: the probe never writes a grant"
    );
    let until = str_field(probe, "until");
    assert!(
        until.contains("rc != 75"),
        "{PROBE}: until must retry on exit 75 (an expected provider not attached yet), got `{until}`"
    );
    let argv = argv_of(probe);
    assert!(
        argv.contains(&"OUTPOST_PERMS_MODE=check"),
        "{PROBE}: the probe must run the script in check mode, got {argv:?}"
    );
}

#[test]
fn repair_runs_only_outside_check_mode_on_a_reported_gap_and_reports_its_repair() {
    let tasks = phase3_tasks();
    let repair = &tasks[index_of(&tasks, REPAIR)];
    assert!(
        repair.get("check_mode").is_none(),
        "{REPAIR}: no check_mode key: the repair is guarded by its when, not forced under --check"
    );
    let when = str_field(repair, "when");
    assert!(
        when.starts_with("not ansible_check_mode and "),
        "{REPAIR}: when must start with `not ansible_check_mode and`, got `{when}`"
    );
    assert!(
        when.contains("'outpost-perms: would repair' in _outpost_perms_probe.stdout"),
        "{REPAIR}: when must run only on the probe's would-repair line, got `{when}`"
    );
    let changed = str_field(repair, "changed_when");
    assert!(
        changed.contains("outpost-perms: REPAIRED"),
        "{REPAIR}: changed_when must key on the REPAIRED line, got `{changed}`"
    );
    let argv = argv_of(repair);
    assert!(
        argv.contains(&"OUTPOST_PERMS_MODE=repair"),
        "{REPAIR}: the repair must run the script in repair mode, got {argv:?}"
    );
}

#[test]
fn probe_and_repair_fail_the_play_on_a_nonzero_exit_other_than_75() {
    // The probe retries exit 75 through its `until`; both tasks fail the play on any other
    // nonzero exit, and the repair's exit 4 (a grant still missing) is one of those.
    let tasks = phase3_tasks();
    let probe = &tasks[index_of(&tasks, PROBE)];
    let repair = &tasks[index_of(&tasks, REPAIR)];
    assert_eq!(
        str_field(probe, "failed_when"),
        "_outpost_perms_probe.rc != 0",
        "{PROBE}: failed_when must fail the play on any nonzero exit"
    );
    assert_eq!(
        str_field(repair, "failed_when"),
        "_outpost_perms_repair.rc != 0",
        "{REPAIR}: failed_when must fail the play on any nonzero exit, including exit 4"
    );
}

#[test]
fn script_is_rendered_once_in_memory_and_both_steps_send_it_without_no_log() {
    let text = read(PLAYBOOK);
    assert!(
        !text.contains("/tmp/converge-outpost-perms.py"),
        "{PLAYBOOK}: the script must not be written to the host; it is sent on stdin"
    );
    let tasks = phase3_tasks();
    let render = tasks[index_of(&tasks, RENDER)]
        .get("ansible.builtin.set_fact")
        .and_then(|args| args.get("_outpost_perms_script"))
        .and_then(Node::as_str)
        .unwrap_or_else(|| panic!("{RENDER}: no set_fact of _outpost_perms_script"));
    assert!(
        render.contains("lookup('ansible.builtin.template'")
            && render.contains("converge-outpost-perms.py.j2")
            && render.contains("template_vars={'authentik_apps': _enabled_apps}"),
        "{RENDER}: the script must be rendered in memory from the template with authentik_apps \
         passed from Phase 1 (undefined in Phase 3 when unset), got `{render}`"
    );
    for name in [PROBE, REPAIR] {
        let task = &tasks[index_of(&tasks, name)];
        let argv = argv_of(task);
        assert!(
            argv.ends_with(&["ak", "shell", "-c", "import sys; exec(sys.stdin.read())"]),
            "{name}: must run the stdin script with `ak shell -c`; plain `ak shell` is an \
             interactive console that drops blocks and exits 0, got {argv:?}"
        );
        assert_eq!(
            stdin_of(task),
            "{{ _outpost_perms_script }}",
            "{name}: must send the rendered script on stdin"
        );
        assert!(
            task.get("no_log")
                .is_none_or(|value| *value == Node::Bool(false)),
            "{name}: no_log is for credential tasks only; this task prints names and booleans"
        );
    }
}

#[test]
fn expected_providers_use_the_forward_auth_selection_the_sso_bindings_make() {
    let template = read(TEMPLATE);
    let sso = read(ZZ_SSO);
    for (rel, text) in [(TEMPLATE, &template), (ZZ_SSO, &sso)] {
        assert!(
            text.contains("{% for slug in (authentik_apps | sort) %}"),
            "{rel}: the enabled-app loop is not `authentik_apps | sort`"
        );
        assert!(
            text.contains("{% if authentik_app_catalog[slug].type == 'forward_auth' %}"),
            "{rel}: the provider selection is not catalog type forward_auth"
        );
    }
}

#[test]
fn script_takes_its_mode_from_the_environment_and_repairs_only_when_told_to() {
    let text = read(TEMPLATE);
    assert!(
        text.contains(r#"MODE = os.environ.get("OUTPOST_PERMS_MODE", "check")"#),
        "{TEMPLATE}: MODE must come from OUTPOST_PERMS_MODE and default to check"
    );
    // Every mode other than repair stops before the repair call.
    assert_precedes(
        &text,
        r#"^if MODE != "repair":"#,
        r"^outpost_send_update\(outpost\)",
    );
    assert!(
        !text.contains("ansible_check_mode"),
        "{TEMPLATE}: the mode is set per run by the playbook, not by the Ansible check flag"
    );
}

/// Whether the top-level block opened by `header` (a regex, without its colon) prints and then
/// exits 3 on the next line. A refusal fails the probe task (`deploy-authentik.yml`, its
/// `failed_when`), whose failure output carries the script's stdout, so the print is the operator's
/// only reason for the stop. Its wording is free, but its form is fixed: one non-blank string literal
/// with no quote, backslash or line break inside, and nothing after the call, so no code runs
/// between the print and the exit, on the print's line or on a line of its own.
fn branch_refuses(text: &str, header: &str) -> bool {
    Regex::new(&format!(
        r#"(?m)^{header}:\n(?:    .*\n)*?    print\("[^"\\\n]*[^"\\\s][^"\\\n]*"\)\n    sys\.exit\(3\)$"#
    ))
    .unwrap()
    .is_match(text)
}

#[test]
fn branch_refuses_needs_the_print_alone_on_the_line_before_the_exit() {
    let refuses = |line: &str| {
        branch_refuses(
            &format!("except ImportError:\n    {line}\n    sys.exit(3)\n"),
            "except ImportError",
        )
    };
    assert!(refuses(r#"print("stop; why")"#));
    for line in [
        r#"print("stop"); repair()"#,
        r#"print("")"#,
        r#"print("   ")"#,
        r#"print("\n")"#,
        "print(reason)",
        "repair()",
    ] {
        assert!(
            !refuses(line),
            "branch_refuses accepted `{line}` as the print before the exit"
        );
    }
}

#[test]
fn script_refuses_without_the_grant_and_rereads_after_the_repair() {
    let text = read(TEMPLATE);
    assert!(
        branch_refuses(
            &text,
            r#"if not hasattr\(Outpost, "build_user_permissions"\)"#
        ),
        "{TEMPLATE}: the build_user_permissions branch does not print a reason and then exit 3"
    );
    assert!(
        text.contains("sys.exit(75)"),
        "{TEMPLATE}: no sys.exit(75) for providers not attached"
    );
    // The update path is imported only after the build_user_permissions guard, under a refusal of
    // its own, so an image without it exits 3 with a message instead of an ImportError.
    assert_precedes(
        &text,
        r"^if not hasattr\(Outpost, .build_user_permissions.\):",
        r"^    from authentik\.outposts\.tasks import outpost_send_update$",
    );
    assert!(
        branch_refuses(&text, "except ImportError"),
        "{TEMPLATE}: the ImportError branch does not print a reason and then exit 3"
    );
    let call = text
        .find("\noutpost_send_update(outpost)")
        .unwrap_or_else(|| {
            panic!("{TEMPLATE}: the repair does not call outpost_send_update(outpost)")
        });
    let after_repair = &text[call..];
    assert!(
        after_repair.contains("state = grants()"),
        "{TEMPLATE}: after the repair the state must be read again"
    );
    let reader_at = text
        .find("def grants():")
        .unwrap_or_else(|| panic!("{TEMPLATE}: no grants() reader"));
    let reader = &text[reader_at..call];
    assert!(
        reader.contains("User.objects.filter(username=outpost.user_identifier)")
            && reader.contains("has_perm(")
            && reader.contains("if user is None:"),
        "{TEMPLATE}: grants() must look the account up by name, read has_perm, and grant nothing \
         when the account does not exist"
    );
    assert!(
        !text.contains("outpost.user.") && !text.contains("outpost.user)"),
        "{TEMPLATE}: the script must not touch the outpost.user property, which creates the account"
    );
    // Exit 4 sits under `if still:`, which follows the list of missing grants.
    assert_precedes(&text, r"^still = \[", r"^if still:");
    assert_precedes(&text, r"^if still:", r"^    sys\.exit\(4\)");
    let lower = text.to_lowercase();
    assert!(
        !lower.contains("token") && !lower.contains("authorization"),
        "{TEMPLATE}: the script must not reference the outpost token or any Authorization header"
    );
}
