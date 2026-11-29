//! The playbook tier of `platform/playbooks/configure-host-network.yml`: the guards of Phase 1 and
//! the port the Phase 2 probe is aimed at, run through ansible-playbook.
//!
//! - The identity guard passes only when the host's own name (a fake `hostname` on PATH) matches
//!   the inventory name, or `net_expect_hostname` when it is set.
//! - The revert window is refused below 60 seconds.
//! - A partial or malformed declaration (address with no prefix, gateway missing or malformed) is
//!   refused.
//! - The SSH port Phase 1 publishes for the confirmation host is the one the Phase 2 wait renders:
//!   22 when `ansible_port` is unset, the host's own port when it is set. The port is rendered,
//!   never connected to.
//!
//! Each test lifts the playbook's own tasks by name, with their conditions untouched, and runs them
//! on a local connection. This proves the playbook's Jinja and task order only (L-021), not
//! `become`; none of the lifted tasks uses `become_user`, so no extra static check is needed. The
//! order and the task text the runs cannot reach stay in the static tier
//! (`suite/configure_host_network.rs`).

use agent_cloud_tests::{playbook, process};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/configure-host-network.yml";

/// Every task of `tasks` in play order, the tasks of a block, rescue and always included.
fn flatten(tasks: &[Value]) -> Vec<Value> {
    tasks
        .iter()
        .flat_map(|t| {
            let nested: Vec<Value> = ["block", "rescue", "always"]
                .iter()
                .filter_map(|key| t[*key].as_array())
                .flat_map(|list| flatten(list))
                .collect();
            std::iter::once(t.clone()).chain(nested)
        })
        .collect()
}

/// The task named exactly `name` in any play of the playbook, freshly parsed.
fn task(name: &str) -> Value {
    playbook::plays(PLAYBOOK)
        .iter()
        .filter_map(|p| p["tasks"].as_array())
        .flat_map(|tasks| flatten(tasks))
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name:?}"))
}

struct Run {
    ok: bool,
    out: String,
}

/// Runs `plays` against an inventory of one host `h1` on a local connection, with `host_vars`
/// added to its vars. `hostname` on PATH is a fake that prints `hostname`.
fn run(plays: Value, host_vars: Value, hostname: &str) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"h1": vars}}}),
    );
    let play = playbook::write(tmp.path(), "play.json", &plays);
    let path_var = process::fake_bin(
        tmp.path(),
        &[("hostname", "printf '%s\\n' \"$FAKE_HOSTNAME\"\n")],
    );
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &play.display().to_string(),
    );
    cmd.env("PATH", path_var).env("FAKE_HOSTNAME", hostname);
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

/// One play on `h1` running `tasks` with play `vars`.
fn one_play(tasks: Vec<Value>, vars: Value) -> Value {
    json!([{"hosts": "h1", "gather_facts": false, "vars": vars, "tasks": tasks}])
}

#[test]
fn refuses_to_reconfigure_a_host_that_is_not_the_intended_one() {
    // Arrange: the play's own ask and guard, in that order.
    let tasks = vec![
        task("Ask the host what it calls itself"),
        task("Refuse to continue if this is not the intended host"),
    ];
    let base = json!({"ansible_host": "192.0.2.10"});
    let mut expect = base.clone();
    expect["net_expect_hostname"] = json!("real-name");

    // Act
    let same = run(one_play(tasks.clone(), json!({})), base.clone(), "h1");
    let other = run(one_play(tasks.clone(), json!({})), base, "intruder");
    let declared = run(one_play(tasks, json!({})), expect, "real-name");

    // Assert: only a name that differs from the expected one is refused, with the guard's message.
    assert!(same.ok, "{}", same.out);
    assert!(!other.ok, "{}", other.out);
    assert!(
        other.out.contains("Refusing"),
        "the guard's own message is missing: {}",
        other.out
    );
    assert!(declared.ok, "{}", declared.out);
}

#[test]
fn the_revert_window_is_long_enough_to_confirm_within() {
    // Arrange
    let window = task("Require a revert window long enough to confirm within");

    // Act
    let short = run(
        one_play(vec![window.clone()], json!({"_revert_seconds": 59})),
        json!({}),
        "h1",
    );
    let floor = run(
        one_play(vec![window], json!({"_revert_seconds": 60})),
        json!({}),
        "h1",
    );

    // Assert
    assert!(!short.ok, "{}", short.out);
    assert!(
        short.out.contains("it must be at least 60"),
        "the window's own message is missing: {}",
        short.out
    );
    assert!(floor.ok, "{}", floor.out);
}

#[test]
fn the_confirmation_probe_honours_a_non_default_ssh_port() {
    // Arrange: Phase 1's add_host, then a play on the added host that renders the wait's own port.
    let publish = task("Publish the new address for the confirmation play");
    let wait = task("Wait for SSH on the new address");
    let port = wait["ansible.builtin.wait_for"]["port"].clone();
    assert!(port.is_string(), "the wait's port is not a string: {port}");
    let plays = |expected: &str| {
        json!([
            {"hosts": "h1", "gather_facts": false, "vars": {"_revert_seconds": 60},
             "tasks": [publish.clone()]},
            {"hosts": "_netchanged", "gather_facts": false, "vars": {"expected_port": expected},
             "tasks": [
                {"ansible.builtin.set_fact": {"_rendered_port": port.clone()}},
                {"ansible.builtin.assert": {"that": "_rendered_port | string == expected_port"}},
             ]},
        ])
    };
    let address = json!({"net_address": "192.0.2.10/24"});
    let mut on_2222 = address.clone();
    on_2222["ansible_port"] = json!(2222);

    // Act
    let default = run(plays("22"), address, "h1");
    let custom = run(plays("2222"), on_2222, "h1");

    // Assert: both runs reach the probe play and render the expected port.
    assert!(default.ok, "{}", default.out);
    assert!(custom.ok, "{}", custom.out);
    assert!(default.out.contains("h1-newaddr"), "{}", default.out);
}

#[test]
fn a_partial_declaration_is_refused() {
    // Arrange
    let declaration = task("Require a complete network declaration");
    let cases = [
        (
            json!({"net_address": "192.0.2.10/24", "net_gateway": "192.0.2.1"}),
            true,
        ),
        (json!({"net_address": "192.0.2.10/24"}), false),
        (
            json!({"net_address": "192.0.2.10/24", "net_gateway": "192.0.2"}),
            false,
        ),
        (
            json!({"net_address": "192.0.2.10", "net_gateway": "192.0.2.1"}),
            false,
        ),
    ];

    for (vars, expected) in cases {
        // Act
        let result = run(
            one_play(vec![declaration.clone()], json!({})),
            vars.clone(),
            "h1",
        );

        // Assert: the refusal carries the task's own message.
        assert_eq!(result.ok, expected, "{vars}: {}", result.out);
        if !expected {
            assert!(
                result.out.contains("A partial declaration is refused"),
                "{vars}: the declaration's own message is missing: {}",
                result.out
            );
        }
    }
}
