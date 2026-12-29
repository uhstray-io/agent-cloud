//! The playbook tier of `platform/playbooks/converge-proxmox-vm-boot.yml`: the guards that live in the
//! play, not in its helper.
//!
//! - Each declaration (`proxmox_vm_boot`, `proxmox_node_boot_delay`) is read from inventory, refused as
//!   an extra var in every spelling, and its absence refuses the run.
//! - The run happens only at the exact reviewed commit, with every helper the play executes pinned; the
//!   helper list is read from the play's own command tasks.
//! - The write block runs only for a confirmed real run, and makes no request in check mode.
//! - Every task that carries the token is no_log, and the play makes no DELETE request.
//! - The writes run in the plan's order (the node delay, then each guest). The first write that does not
//!   answer 200 stops the rest, and the boot settings are still re-read and verified; the one final check
//!   names what was done, what failed and what was not attempted.
//!
//! Each behavioural test lifts the play's own tasks and runs them through ansible-playbook on localhost,
//! against a fake Proxmox where a request is made. The helper's logic is covered by the cli tier
//! (`suite/vm_boot.rs`).

use agent_cloud_tests::forgeries;
use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-vm-boot.yml";
const HELPER: &str = "platform/playbooks/files/vm_boot.py";
const BLOCK: &str = "Apply the planned boot-setting changes";
const VM_DECLARATION: &str = "proxmox_vm_boot";
const NODE_DECLARATION: &str = "proxmox_node_boot_delay";

fn converge_play() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the convergence play")
}

fn tasks(play: &Value) -> Vec<Value> {
    play["tasks"].as_array().expect("tasks").clone()
}

fn task(play: &Value, name: &str) -> Value {
    tasks(play)
        .into_iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name:?}"))
}

fn helper() -> String {
    repo::path(HELPER).display().to_string()
}

struct Run {
    ok: bool,
    out: String,
}

/// Runs `tasks` as one localhost play. `host_vars` are inventory vars of localhost; `extra` is one
/// `-e` argument, passed as given (JSON); `check` adds `--check`.
fn run(tasks: Vec<Value>, host_vars: Value, extra: Option<String>, check: bool) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": vars}}}),
    );
    let play = json!([{"hosts": "localhost", "gather_facts": false, "tasks": tasks}]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if let Some(extra) = extra {
        cmd.arg("-e").arg(extra);
    }
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

fn red_with(out: &Run, parts: &[&str]) {
    assert!(!out.ok, "{}", out.out);
    for part in parts {
        assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    }
}

/// The VM boot declaration: guest 101 boots with its node, startup order 2 and up 30.
fn vm_boot() -> Value {
    json!([{"vmid": 101, "name": "web", "onboot": true, "order": 2, "up": 30}])
}

/// The node boot delay declaration: node n1 waits 30 seconds.
fn node_delay() -> Value {
    json!({"n1": 30})
}

fn inventory() -> Value {
    json!({VM_DECLARATION: vm_boot(), NODE_DECLARATION: node_delay()})
}

#[test]
fn each_declaration_is_read_from_inventory_and_refused_as_an_extra_var_in_every_spelling() {
    // Arrange: the play's two refusals, and each declaration's forged spellings.
    let play = converge_play();
    let refusals = vec![
        task(&play, "Refuse the VM boot declaration as an extra var"),
        task(
            &play,
            "Refuse the node boot delay declaration as an extra var",
        ),
    ];

    // Act + Assert: inventory alone passes; every spelling of either extra var is refused by name.
    let honest = run(refusals.clone(), inventory(), None, false);
    assert!(honest.ok, "{}", honest.out);
    for (name, honest_value, forged) in [
        (VM_DECLARATION, vm_boot(), json!([])),
        (NODE_DECLARATION, node_delay(), json!({})),
    ] {
        for forgery in forgeries::templated_forgeries(name, honest_value, forged) {
            let dir = TempDir::new().unwrap();
            let out = run(
                refusals.clone(),
                inventory(),
                Some(forgery.extra_vars(dir.path())),
                false,
            );
            red_with(&out, &[&format!("{name} is declared in inventory only")]);
            assert!(!out.ok, "{}: {}", forgery.spelling.id(), out.out);
        }
    }
}

#[test]
fn an_undeclared_boot_setting_refuses_the_run() {
    // Arrange: the play's two requirements.
    let play = converge_play();
    let requires = vec![
        task(&play, "Require the VM boot declaration"),
        task(&play, "Require the node boot delay declaration"),
    ];

    // Act: one run per missing declaration (the first failed assert stops a run), and one with both.
    let no_vm = run(
        requires.clone(),
        json!({NODE_DECLARATION: node_delay()}),
        None,
        false,
    );
    let no_node = run(
        requires.clone(),
        json!({VM_DECLARATION: vm_boot()}),
        None,
        false,
    );
    let declared = run(requires, inventory(), None, false);

    // Assert: each missing declaration is named, and the full declaration passes.
    red_with(&no_vm, &["Declare proxmox_vm_boot in site-config"]);
    red_with(
        &no_node,
        &["Declare proxmox_node_boot_delay in site-config"],
    );
    assert!(declared.ok, "{}", declared.out);
}

#[test]
fn the_convergence_runs_only_at_the_reviewed_commit_with_every_executed_helper_pinned() {
    // Arrange
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");
    let play = converge_play();

    // Assert: the extra-var guard first, then the reviewed-checkout gate.
    assert_eq!(
        items[0]["ansible.builtin.import_playbook"],
        "refuse-internal-extra-vars.yml"
    );
    assert_eq!(
        items[1]["ansible.builtin.import_playbook"],
        "require-reviewed-checkout.yml"
    );
    let pinned: Vec<&str> = items[1]["vars"]["_reviewed_checkout_payload_paths"]
        .as_array()
        .expect("payload paths")
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();

    // The helper scripts the play executes, read from its own command tasks: each runs `python3 -I
    // <script> <mode>`, with the script named through the play's `_vm_boot` var.
    let script_var = play["vars"]["_vm_boot"].as_str().expect("_vm_boot");
    let script = script_var.replace("{{ playbook_dir }}", "platform/playbooks");
    let commands: Vec<Value> = all_tasks(&play)
        .into_iter()
        .filter(|t| t.get("ansible.builtin.command").is_some())
        .collect();
    assert!(!commands.is_empty(), "the play executes no helper");
    for t in &commands {
        let argv = &t["ansible.builtin.command"]["argv"];
        assert_eq!(argv[0], "python3", "{}", t["name"]);
        assert_eq!(argv[1], "-I", "{}", t["name"]);
        assert_eq!(argv[2], "{{ _vm_boot }}", "{}", t["name"]);
    }
    assert!(
        pinned.contains(&script.as_str()),
        "{script} is not pinned: {pinned:?}"
    );
    assert_eq!(script, HELPER);

    // The cleanup and survey helpers are loaded by the boot helper, so they are pinned with it.
    for file in [
        PLAYBOOK,
        "platform/playbooks/files/cleanup_backup_archives.py",
        "platform/playbooks/files/survey_backup_storage.py",
    ] {
        assert!(pinned.contains(&file), "{file} is not pinned: {pinned:?}");
    }
}

/// The play's write block with its own `when`, its body replaced by a marker and its `always` section dropped.
fn marker_block(play: &Value) -> Value {
    let mut block = task(play, BLOCK);
    block["block"] =
        json!([{"name": "Marker", "ansible.builtin.debug": {"msg": "WRITE-BLOCK-RAN"}}]);
    block.as_object_mut().unwrap().remove("always");
    block
}

#[test]
fn the_write_block_runs_only_for_a_confirmed_real_run() {
    // Arrange: the play's block with its own `when`, its body replaced by a marker.
    let play = converge_play();
    let block = marker_block(&play);
    let with = |apply: bool| {
        vec![
            json!({"name": "Plan", "ansible.builtin.set_fact": {"_plan": {"apply": apply}}}),
            block.clone(),
        ]
    };

    // Act + Assert: (apply, check mode, block runs).
    for (apply, check, runs) in [
        (true, false, true),
        (true, true, false),
        (false, false, false),
    ] {
        let out = run(with(apply), json!({}), None, check);
        assert!(out.ok, "apply={apply} check={check}: {}", out.out);
        assert_eq!(
            out.out.contains("WRITE-BLOCK-RAN"),
            runs,
            "apply={apply} check={check}: {}",
            out.out
        );
    }
}

#[test]
fn a_missing_privilege_stops_the_run_before_the_write_block() {
    // Arrange: the privilege tasks come before the block, and the read loop covers the plan's `needed`.
    let play = converge_play();
    let all = tasks(&play);
    let at = |name: &str| all.iter().position(|t| t["name"] == name).expect(name);
    let (read, check, require) = (
        "Read the token's privileges on each path the plan writes",
        "Check the token may make every planned write",
        "Require the token's write privileges",
    );
    assert!(at(read) < at(check) && at(check) < at(require) && at(require) < at(BLOCK));
    assert!(
        task(&play, read)["loop"]
            .as_str()
            .unwrap_or_default()
            .contains("_plan.needed")
    );
    // The play's own check and require tasks, then its block with a marker body, after a plan that needs
    // Sys.Modify on / and a permission read that lacks it.
    let block = marker_block(&play);
    let lacking = json!({"results": [{"item": "/", "status": 200,
                                      "json": {"data": {"/": {"Sys.Audit": 1}}}}]});
    let setup = json!({"name": "Plan", "ansible.builtin.set_fact": {
        "_vm_boot": helper(),
        "_plan": {"apply": true, "needed": [["Sys.Modify", "/"]]},
        "_permission_reads": lacking}});

    // Act
    let out = run(
        vec![setup, task(&play, check), task(&play, require), block],
        json!({}),
        None,
        false,
    );

    // Assert
    red_with(&out, &["VM boot convergence refused", "Sys.Modify"]);
    assert!(!out.out.contains("WRITE-BLOCK-RAN"), "{}", out.out);
}

/// Every task of the play, block and always sections included.
fn all_tasks(play: &Value) -> Vec<Value> {
    let mut out = Vec::new();
    for t in tasks(play) {
        for section in ["block", "always", "rescue"] {
            if let Some(inner) = t[section].as_array() {
                out.extend(inner.iter().cloned());
            }
        }
        if t.get("block").is_none() {
            out.push(t);
        }
    }
    out
}

#[test]
fn every_task_that_carries_the_token_is_no_log_and_every_request_carries_it() {
    // Arrange
    let play = converge_play();

    // Assert: a task naming the token is no_log; every Proxmox request sends it, so every uri carries it.
    for t in all_tasks(&play) {
        let body = t.to_string();
        let carries = body.contains("PVEAPIToken") || body.contains("_pve_secret");
        if t.get("ansible.builtin.uri").is_some() {
            assert!(
                body.contains("PVEAPIToken"),
                "a request without the token: {}",
                t["name"]
            );
        }
        if carries {
            assert_eq!(t["no_log"], true, "{} carries the token", t["name"]);
        }
    }
}

/// Every string in a parsed value, keys included.
fn strings(value: &Value, out: &mut Vec<String>) {
    match value {
        Value::String(s) => out.push(s.clone()),
        Value::Array(items) => items.iter().for_each(|v| strings(v, out)),
        Value::Object(map) => {
            for (key, v) in map {
                out.push(key.clone());
                strings(v, out);
            }
        }
        _ => {}
    }
}

#[test]
fn the_play_makes_no_delete_request() {
    // Arrange: every string of the parsed play.
    let play = converge_play();
    let mut found = Vec::new();
    strings(&play, &mut found);

    // Assert: no string reads as DELETE, in any case; a `method` key holds a fixed verb or the helper's
    // operation method, and the helper's operations are PUT only (suite/vm_boot.rs).
    let deletes: Vec<&String> = found
        .iter()
        .filter(|s| s.to_ascii_uppercase().contains("DELETE"))
        .collect();
    assert!(deletes.is_empty(), "{deletes:?}");
}

// ---- The write block against a fake Proxmox ----------------------------------------------------

const NODE_PATH: &str = "/api2/json/nodes/n1/config";
const VM_PATH: &str = "/api2/json/nodes/n1/qemu/101/config";

/// A confirmed plan: the node delay first, then guest 101's onboot and startup.
fn plan() -> Value {
    json!({"apply": true, "operations": [
        {"method": "PUT", "path": "nodes/n1/config", "body": {"startall-onboot-delay": "30"}},
        {"method": "PUT", "path": "nodes/n1/qemu/101/config",
         "body": {"onboot": "1", "startup": "order=2,up=30"}}
    ]})
}

/// The live cluster as the reads of the play return it: one node, guests 101 (qemu) and 900 (template).
fn live_nodes() -> Value {
    json!([{"node": "n1", "status": "online"}])
}

fn live_vms() -> Value {
    json!([
        {"vmid": 101, "node": "n1", "type": "qemu", "name": "web", "template": 0, "status": "running"},
        {"vmid": 900, "node": "n1", "type": "qemu", "name": "base", "template": 1, "status": "stopped"},
    ])
}

/// The storage list as the read of the play returns it: an iso share on CephFS, with no shared mark.
fn live_storages() -> Value {
    json!([{"storage": "iso-share", "type": "cephfs"}])
}

/// A plan that empties guest 101's CD drive, the only operation.
fn cd_plan() -> Value {
    json!({"apply": true, "operations": [
        {"method": "PUT", "path": "nodes/n1/qemu/101/config", "body": {"ide2": "none,media=cdrom"}}
    ]})
}

fn block_vars(host: &str) -> Value {
    json!({
        "_plan": plan(),
        "_vm_boot": helper(),
        "_declaration": {"vm_boot": vm_boot(), "node_delay": node_delay()},
        "_targets": {"vms": [{"vmid": 101, "node": "n1", "type": "qemu"}], "nodes": ["n1"]},
        "_live_nodes": live_nodes(),
        "_live_vms": live_vms(),
        "_live_storages": live_storages(),
        "_ha_read": {"status": 200, "json": {"data": []}},
        "_pve_host": host,
        "_pve_token_id": "t",
        "_pve_secret": "s"
    })
}

fn run_block(host: &str, check: bool) -> Run {
    let play = converge_play();
    run(vec![task(&play, BLOCK)], block_vars(host), None, check)
}

fn reply(status: u16, body: Value) -> ResponseTemplate {
    ResponseTemplate::new(status).set_body_json(body)
}

/// The boot settings after the writes (`fresh`), or as they were before them.
fn reread(fresh: bool) -> (Value, Value) {
    if fresh {
        (
            json!({"onboot": 1, "startup": "order=2,up=30"}),
            json!({"startall-onboot-delay": 30}),
        )
    } else {
        (json!({"onboot": 0}), json!({"startall-onboot-delay": 0}))
    }
}

/// A fake Proxmox: each write answers as given, and each re-read answers with the settings `fresh` names.
fn proxmox(
    node_put: ResponseTemplate,
    vm_put: ResponseTemplate,
    node_fresh: bool,
    vm_fresh: bool,
) -> Server {
    let (vm_data, node_data) = (reread(vm_fresh).0, reread(node_fresh).1);
    let server = Server::start();
    server.mount(
        Mock::given(matchers::method("PUT"))
            .and(matchers::path(NODE_PATH))
            .respond_with(node_put),
    );
    server.mount(
        Mock::given(matchers::method("PUT"))
            .and(matchers::path(VM_PATH))
            .respond_with(vm_put),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(VM_PATH))
            .respond_with(reply(200, json!({"data": vm_data}))),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(NODE_PATH))
            .respond_with(reply(200, json!({"data": node_data}))),
    );
    server
}

fn done() -> ResponseTemplate {
    reply(200, json!({"data": null}))
}

fn methods(server: &Server) -> Vec<String> {
    server
        .requests()
        .iter()
        .map(|r| format!("{} {}", r.method, r.url.path()))
        .collect()
}

#[test]
fn every_write_done_and_verified_passes_in_the_plan_order() {
    // Arrange
    let server = proxmox(done(), done(), true, true);

    // Act
    let out = run_block(&server.url(), false);

    // Assert: green, with the node delay written first, then the guest, and both re-read.
    assert!(out.ok, "{}", out.out);
    assert_eq!(
        methods(&server),
        [
            format!("PUT {NODE_PATH}"),
            format!("PUT {VM_PATH}"),
            format!("GET {VM_PATH}"),
            format!("GET {NODE_PATH}"),
        ]
    );
}

#[test]
fn a_write_that_fails_stops_the_rest_and_still_verifies() {
    // Arrange: the node delay's PUT answers 500, so the guest's PUT is not attempted.
    let server = proxmox(reply(500, json!({})), done(), false, false);

    // Act
    let out = run_block(&server.url(), false);

    // Assert: red, naming nothing done, the failed PUT by status, the guest's PUT as not attempted, and
    // the verifier's refusal naming both targets that still hold their old settings.
    assert_eq!(
        methods(&server),
        [
            format!("PUT {NODE_PATH}"),
            format!("GET {VM_PATH}"),
            format!("GET {NODE_PATH}"),
        ]
    );
    red_with(
        &out,
        &[
            "Done: none.",
            "Failed: PUT nodes/n1/config (HTTP 500).",
            "Not attempted: PUT nodes/n1/qemu/101/config.",
            "Verify: These targets do not hold their declaration: node n1, vm 101.",
            "A fresh dry run plans what is left.",
        ],
    );
}

#[test]
fn a_guest_write_that_fails_after_the_node_delay_is_named_and_verified() {
    // Arrange: the node delay is written, the guest's PUT answers 500.
    let server = proxmox(done(), reply(500, json!({})), true, false);

    // Act
    let out = run_block(&server.url(), false);

    // Assert: red, naming the node delay as done and the guest as failed, with nothing left unattempted.
    red_with(
        &out,
        &[
            "Done: PUT nodes/n1/config.",
            "Failed: PUT nodes/n1/qemu/101/config (HTTP 500).",
            "Not attempted: none.",
            "Verify: These targets do not hold their declaration: vm 101.",
        ],
    );
}

#[test]
fn a_proxmox_that_does_not_answer_is_named_no_answer_and_the_run_ends_red() {
    // Arrange: every request to a port nothing listens on.
    let host = format!(
        "http://127.0.0.1:{}",
        agent_cloud_tests::http::refused_port()
    );

    // Act
    let out = run_block(&host, false);

    // Assert
    red_with(
        &out,
        &[
            "Failed: PUT nodes/n1/config (no answer).",
            "Not attempted: PUT nodes/n1/qemu/101/config.",
        ],
    );
}

#[test]
fn check_mode_makes_no_write() {
    // Arrange
    let server = proxmox(done(), done(), true, true);

    // Act
    let out = run_block(&server.url(), true);

    // Assert: the block is skipped whole; Proxmox saw nothing.
    assert!(out.ok, "{}", out.out);
    assert!(server.requests().is_empty(), "{:?}", methods(&server));
}

#[test]
fn the_storage_list_is_read_and_handed_to_the_plan_and_the_verifier() {
    // Arrange: the read loop, the task that names its result, and the two helper inputs.
    let play = converge_play();
    let read = task(&play, "Read the Proxmox version, nodes and guests");
    let items: Vec<&str> = read["loop"]
        .as_array()
        .expect("the read loop is a list")
        .iter()
        .map(|v| v.as_str().unwrap_or_default())
        .collect();
    let named = task(&play, "Keep the Proxmox version, nodes and guests");
    let find = |name: &str| {
        all_tasks(&play)
            .into_iter()
            .find(|t| t["name"] == name)
            .unwrap_or_else(|| panic!("no task named {name:?}"))
    };
    let plan_input = find("Collect the plan's input");
    let verify_input = find("Verify the boot settings match the declaration");

    // Assert: the storage list is the fourth read, named, and given to both helpers.
    assert!(items.contains(&"storage"), "{items:?}");
    assert!(
        named["ansible.builtin.set_fact"]["_live_storages"]
            .as_str()
            .unwrap_or_default()
            .contains("_cluster_reads.results[3]"),
        "{named}"
    );
    assert!(
        plan_input
            .to_string()
            .contains("'storages': _live_storages"),
        "{plan_input}"
    );
    assert!(
        verify_input
            .to_string()
            .contains("'storages': _live_storages"),
        "{verify_input}"
    );
}

#[test]
fn a_planned_cd_write_is_sent_as_a_form_body_and_a_cd_still_attached_ends_the_run_red() {
    // Arrange: the fake Proxmox accepts the PUT, but its re-read still shows the CD attached.
    let server = Server::start();
    server.mount(
        Mock::given(matchers::method("PUT"))
            .and(matchers::path(VM_PATH))
            .respond_with(done()),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(VM_PATH))
            .respond_with(reply(
                200,
                json!({"data": {"onboot": 1, "startup": "order=2,up=30",
                                "ide2": "iso-share:iso/x.iso,media=cdrom"}}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(NODE_PATH))
            .respond_with(reply(200, json!({"data": {"startall-onboot-delay": 30}}))),
    );
    let play = converge_play();
    let mut vars = block_vars(&server.url());
    vars["_plan"] = cd_plan();

    // Act
    let out = run(vec![task(&play, BLOCK)], vars, None, false);

    // Assert: the write is a form body that empties the drive, and the verifier names guest 101.
    let bodies: Vec<String> = server
        .requests()
        .iter()
        .filter(|r| r.method == "PUT")
        .map(|r| String::from_utf8_lossy(&r.body).into_owned())
        .collect();
    assert_eq!(bodies, ["ide2=none%2Cmedia%3Dcdrom"]);
    red_with(&out, &["Verify:", "vm 101"]);
}
