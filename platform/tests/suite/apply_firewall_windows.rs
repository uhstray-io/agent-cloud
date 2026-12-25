//! The Windows branch of apply-firewall.yml is gated, placed, and bounded as the playbook needs
//! (static tier of the firewall group). The behaviour of the branch is proven by
//! apply_firewall_windows_playbook.rs; these tests pin the text that decides which hosts reach it.

use agent_cloud_tests::{playbook, text};

const PLAY: &str = "platform/playbooks/apply-firewall.yml";
const TASKS: &str = "platform/playbooks/tasks/apply-firewall-windows.yml";
const FIRST_LOGON: &str = "platform/hypervisor/proxmox/windows/first-logon.ps1";
const REQUIREMENTS: [&str; 2] = [
    "platform/playbooks/collections/requirements.yml",
    "collections/requirements.yml",
];

/// True when some line of `block`, trimmed, equals `line`.
fn has_line(block: &str, line: &str) -> bool {
    block.lines().any(|l| l.trim() == line)
}

#[test]
fn the_setup_and_the_windows_include_are_gated_on_the_shell_type() {
    // Arrange
    let play = text::read(PLAY);

    // Act
    let setup = text::task_block(&play, "Gather facts now that escalation is possible");
    let include = text::task_block(&play, "Apply the declared firewall on a Windows host");

    // Assert
    assert!(
        has_line(
            &setup,
            "when: ansible_shell_type | default('') != 'powershell'"
        ),
        "setup is no longer gated off Windows: {setup}"
    );
    assert!(
        has_line(
            &include,
            "ansible.builtin.include_tasks: tasks/apply-firewall-windows.yml"
        ),
        "the Windows branch is no longer included from {PLAY}: {include}"
    );
    assert!(
        has_line(
            &include,
            "when: ansible_shell_type | default('') == 'powershell'"
        ),
        "the Windows include is no longer gated on powershell: {include}"
    );
}

#[test]
fn the_windows_include_comes_before_the_ufw_record() {
    // Arrange
    let play = text::read(PLAY);

    // Act / Assert
    text::assert_precedes(
        &play,
        "Apply the declared firewall on a Windows host",
        "Record that UFW does not apply",
    );
}

#[test]
fn the_whole_windows_task_file_is_one_block_without_become() {
    // Arrange
    let tasks = playbook::loads(&text::read(TASKS));
    let items = tasks.as_array().map(Vec::as_slice).unwrap_or_default();

    // Act
    let [only] = items else {
        panic!(
            "{TASKS} must hold one top-level block, found {}",
            items.len()
        );
    };

    // Assert
    assert_eq!(
        only.get("become").and_then(|v| v.as_bool()),
        Some(false),
        "the block in {TASKS} must set become: false"
    );
    assert!(
        only.get("block").and_then(|v| v.as_array()).is_some(),
        "the one top-level task in {TASKS} must be a block"
    );
}

/// Without a reset, win_ping reuses the open SSH connection and proves nothing about the new rules.
/// The playbook tests connect locally, so only the text shows that each reset is there.
#[test]
fn each_ssh_check_is_preceded_by_a_forced_reconnect() {
    // Arrange
    let tasks = text::read(TASKS);
    let steps = [
        "Reset the connection so the next SSH handshake uses the new rules",
        "Verify SSH answers after the declared rules are added",
        "Remove the template's open SSH rule",
        "Reset the connection so the next SSH handshake uses the pruned rules",
        "Verify SSH answers after the template rule and the stale rules are gone",
    ];

    // Act / Assert
    for pair in steps.windows(2) {
        text::assert_precedes(&tasks, pair[0], pair[1]);
    }
    for reset in [steps[0], steps[3]] {
        let block = text::task_block(&tasks, reset);
        assert!(
            has_line(&block, "ansible.builtin.meta: reset_connection"),
            "{reset:?} no longer resets the connection: {block}"
        );
    }
}

#[test]
fn the_windows_branch_never_sets_no_log() {
    text::refute_text(TASKS, "no_log");
}

#[test]
fn the_removed_template_rule_is_named_by_its_display_name() {
    // Arrange
    let logon = text::read(FIRST_LOGON);
    let tasks = text::read(TASKS);
    let display = logon
        .lines()
        .find_map(|l| {
            let rest = l.split("-DisplayName '").nth(1)?;
            Some(rest.split('\'').next()?.to_owned())
        })
        .unwrap_or_else(|| panic!("{FIRST_LOGON} sets no -DisplayName"));

    // Act
    let block = text::task_block(&tasks, "Remove the template's open SSH rule");
    let named = block
        .lines()
        .find_map(|l| {
            let rest = l.trim().strip_prefix("name: \"")?;
            Some(rest.strip_suffix('"')?.to_owned())
        })
        .unwrap_or_else(|| panic!("the template removal in {TASKS} names no rule"));

    // Assert
    assert_eq!(
        named, display,
        "the template removal names {named:?}, but {FIRST_LOGON} sets -DisplayName {display:?}"
    );
}

#[test]
fn both_requirements_files_are_equal_and_hold_ansible_windows() {
    // Arrange
    let [first, second] = REQUIREMENTS.map(text::read);

    // Act / Assert
    assert_eq!(
        first, second,
        "{:?} and {:?} differ",
        REQUIREMENTS[0], REQUIREMENTS[1]
    );
    assert!(
        text::any_line(&first, "- name: ansible.windows"),
        "{:?} does not hold ansible.windows",
        REQUIREMENTS[0]
    );
}
