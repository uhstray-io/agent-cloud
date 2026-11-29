//! The playbook tier of `platform/playbooks/converge-proxmox-backup-retention.yml`: the guards that
//! live in the play, not in its helper.
//!
//! - The declaration is read from inventory, refused as an extra var in every spelling, and its
//!   absence refuses the run; the operator's inputs are read once, so a value that changes between
//!   renderings cannot reach the helper.
//! - The run happens only at the exact reviewed commit, with every helper it executes pinned.
//! - The plan is printed before anything that needs write rights; the write block runs only for a
//!   confirmed real run, and makes no request in check mode.
//! - Every task that carries the token is no_log.
//! - The plan reads each guest as its vmid and node, and the online node names.
//! - The writes run in the plan's four groups (POSTs with read-backs, adding PUTs, removing PUTs,
//!   disable PUTs). The first write or read-back that fails stops the rest, and the jobs are still
//!   re-read and verified; the one final check names what was done, what failed and what was not
//!   attempted, and a verifier with no result is a refusal.
//!
//! Each behavioural test lifts the play's own tasks and runs them through ansible-playbook on
//! localhost, against a fake Proxmox where a request is made. The helper's logic is covered by the
//! cli tier (`suite/backup_retention.rs`).

use agent_cloud_tests::forgeries;
use agent_cloud_tests::http::{Mock, ResponseTemplate, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-backup-retention.yml";
const HELPER: &str = "platform/playbooks/files/backup_retention.py";
const BLOCK: &str = "Apply the planned backup-job changes";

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
        out: format!(
            "{}{}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        ),
    }
}

fn red_with(out: &Run, parts: &[&str]) {
    assert!(!out.ok, "{}", out.out);
    for part in parts {
        assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    }
}

const J1: &str = "backup-aaaa0001";
const J2: &str = "backup-aaaa0002";
const J3: &str = "backup-aaaa0003";
const J4: &str = "backup-aaaa0004";

/// A declaration: guest 102 moves from J1 to a new J2, J3 gains 104, J4 is disabled (its guest 105 is
/// deliberately not backed up).
fn declaration() -> Value {
    json!({"storage": "s", "keep_last": 2, "copy_from": J1,
           "jobs": [{"id": J1, "schedule": "mon 00:00", "vmids": [101]},
                    {"id": J3, "schedule": "mon 00:00", "vmids": [103, 104]},
                    {"id": J2, "schedule": "mon 00:00", "vmids": [102]}],
           "not_backed_up": [105], "disable": [J4]})
}

#[test]
fn the_declaration_is_read_from_inventory_and_refused_as_an_extra_var_in_every_spelling() {
    // Arrange: the play's own refusal, the declaration in inventory, and each forged spelling.
    let play = converge_play();
    let refusal = task(&play, "Refuse the retention declaration as an extra var");
    let inventory = json!({"proxmox_backup_retention": declaration()});
    let forged =
        json!({"storage": "s", "keep_last": 1, "jobs": [], "not_backed_up": [], "disable": []});

    // Act + Assert: inventory alone passes; every spelling of the extra var is refused by name.
    let honest = run(vec![refusal.clone()], inventory.clone(), None, false);
    assert!(honest.ok, "{}", honest.out);
    for forgery in forgeries::templated_forgeries("proxmox_backup_retention", declaration(), forged)
    {
        let dir = TempDir::new().unwrap();
        let out = run(
            vec![refusal.clone()],
            inventory.clone(),
            Some(forgery.extra_vars(dir.path())),
            false,
        );
        red_with(&out, &["declared in inventory only"]);
        assert!(!out.ok, "{}: {}", forgery.spelling.id(), out.out);
    }
}

#[test]
fn an_undeclared_retention_refuses_the_run() {
    // Arrange
    let play = converge_play();
    let require = task(&play, "Require the retention declaration");

    // Act
    let missing = run(vec![require.clone()], json!({}), None, false);
    let declared = run(
        vec![require],
        json!({"proxmox_backup_retention": declaration()}),
        None,
        false,
    );

    // Assert
    red_with(
        &missing,
        &["Declare proxmox_backup_retention in site-config"],
    );
    assert!(declared.ok, "{}", declared.out);
}

#[test]
fn the_confirm_value_is_read_once_so_a_forgery_that_changes_later_never_reaches_a_check() {
    // Arrange: the play's own read and format check, then two readers of the kept fact.
    let play = converge_play();
    let readers = vec![
        task(&play, "Keep the declaration and the confirm value"),
        task(&play, "Require confirm_apply to be empty or a sha256"),
        json!({"name": "Reader", "ansible.builtin.debug": {"msg": "CONFIRM=[{{ _confirm }}]"}}),
        json!({"name": "Reader again", "ansible.builtin.debug": {"msg": "CONFIRM=[{{ _confirm }}]"}}),
    ];
    let inventory = json!({"proxmox_backup_retention": declaration()});

    // Act + Assert: honest on its first rendering (blank), forged after: every reader sees blank.
    for forgery in forgeries::templated_forgeries("confirm_apply", json!(""), json!("FORGED")) {
        let dir = TempDir::new().unwrap();
        let out = run(
            readers.clone(),
            inventory.clone(),
            Some(forgery.extra_vars(dir.path())),
            false,
        );
        match forgery.spelling {
            forgeries::Spelling::Stateful => {
                assert!(out.ok, "{}", out.out);
                assert!(!out.out.contains("FORGED"), "{}", out.out);
                assert_eq!(out.out.matches("CONFIRM=[]").count(), 2, "{}", out.out);
            }
            // The plain and context spellings render the forgery at the read, and the format check refuses it.
            _ => red_with(
                &out,
                &["must be empty (dry run) or the 64-character sha256"],
            ),
        }
    }
}

#[test]
fn the_convergence_runs_only_at_the_reviewed_commit_with_every_executed_helper_pinned() {
    // Arrange
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");

    // Assert: the extra-var guard first, then the reviewed-checkout gate pinning the playbook and the
    // three helpers the retention helper loads.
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
    for file in [
        PLAYBOOK,
        HELPER,
        "platform/playbooks/files/cleanup_backup_archives.py",
        "platform/playbooks/files/survey_backup_storage.py",
    ] {
        assert!(pinned.contains(&file), "{file} is not pinned: {pinned:?}");
    }
}

#[test]
fn the_plan_is_printed_before_any_read_that_needs_write_rights() {
    // Arrange
    let play = converge_play();
    let names: Vec<String> = tasks(&play)
        .iter()
        .map(|t| t["name"].as_str().unwrap_or("").to_string())
        .collect();
    let at = |name: &str| {
        names
            .iter()
            .position(|n| n == name)
            .unwrap_or_else(|| panic!("no task {name:?}"))
    };

    // Assert
    let report = at("Report the plan (a dry run writes nothing)");
    assert!(report < at("Read the token's privileges on each path the plan writes"));
    assert!(report < at("Read Proxmox's prune dry run for each job whose keep-last changes"));
    assert!(report < at(BLOCK));
}

#[test]
fn the_write_block_runs_only_for_a_confirmed_real_run() {
    // Arrange: the play's block with its own `when`, its body replaced by a marker.
    let play = converge_play();
    let mut block = task(&play, BLOCK);
    block["block"] =
        json!([{"name": "Marker", "ansible.builtin.debug": {"msg": "WRITE-BLOCK-RAN"}}]);
    block.as_object_mut().unwrap().remove("always");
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

    // Assert: a task naming the secret is no_log; every Proxmox request sends it, so every uri is no_log.
    for t in all_tasks(&play) {
        let carries = t.to_string().contains("_pve_secret");
        let is_uri = t.get("ansible.builtin.uri").is_some();
        if is_uri {
            assert!(carries, "a request without the token: {}", t["name"]);
        }
        if carries {
            assert_eq!(t["no_log"], true, "{} carries the token", t["name"]);
        }
    }
}

#[test]
fn the_permission_and_prune_reads_reach_the_helper_in_the_shapes_it_reads() {
    // Arrange: the play's own authorize and preview tasks, after register results shaped as the loops
    // make them (each read's `item` is its loop item: the ACL path, the job id).
    let play = converge_play();
    let plan = json!({
        "needed": [["Sys.Modify", "/"], ["Datastore.Allocate", "/storage/s"]],
        "previews": [{"job": J1, "storage": "s", "keep_last": 2, "vmids": [102, 103]}]
    });
    let perms = json!({"results": [
        {"item": "/", "status": 200, "json": {"data": {"/": {"Sys.Modify": 1}}}},
        {"item": "/storage/s", "status": 200, "json": {"data": {"/storage/s": {"Datastore.Allocate": 1}}}}
    ]});
    let prune = json!({"results": [{"item": J1, "status": 200, "json": {"data": [
        {"vmid": 102, "mark": "remove"}, {"vmid": 102, "mark": "keep"}, {"vmid": 999, "mark": "remove"}
    ]}}]});
    let steps = vec![
        json!({"name": "Reads", "ansible.builtin.set_fact": {"_plan": plan, "_permission_reads": perms,
               "_prune_reads": prune}}),
        task(&play, "Check the token may make every planned write"),
        task(&play, "Require the token's write privileges"),
        task(
            &play,
            "Require a storage on every job whose keep-last changes",
        ),
        task(&play, "Count what each new keep-last would prune"),
        task(&play, "Require the prune previews"),
        task(
            &play,
            "Report what each job's next successful run would prune",
        ),
    ];

    // Act
    let out = run(steps, json!({"_retention": helper()}), None, false);

    // Assert: authorized, and the preview counts only the job's guests.
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("\"remove\": 1"), "{}", out.out);
}

#[test]
fn a_previewed_job_without_a_storage_is_refused_naming_it() {
    // Arrange
    let play = converge_play();
    let steps = vec![
        json!({"name": "Plan", "ansible.builtin.set_fact": {"_plan": {"previews": [
            {"job": J1, "storage": null, "keep_last": 2, "vmids": [102]}]}}}),
        task(
            &play,
            "Require a storage on every job whose keep-last changes",
        ),
    ];

    // Act + Assert
    red_with(
        &run(steps, json!({}), None, false),
        &[&*format!("backup job {J1} names no storage")],
    );
}

#[test]
fn the_plan_reads_each_guest_as_its_vmid_and_node_and_the_online_nodes() {
    // Arrange: the play's own guest projection and plan input, after reads shaped as the loop makes them.
    let play = converge_play();
    let reads = json!({"results": [
        {"json": {"data": {"version": "9.0.0"}}},
        {"json": {"data": []}},
        {"json": {"data": [{"vmid": 101, "node": "n1", "type": "qemu", "name": "x"},
                           {"vmid": 102, "node": "n2", "type": "lxc"}]}}
    ]});
    let steps = vec![
        json!({"name": "Reads", "ansible.builtin.set_fact": {"_cluster_reads": reads,
               "_jobs_read": {"json": {"data": []}}, "_online_nodes": ["n1", "n2"],
               "_declaration": declaration(), "_confirm": ""}}),
        task(&play, "Collect each guest's vmid and node"),
        task(&play, "Collect the plan's input"),
        json!({"name": "Reader", "ansible.builtin.debug": {
            "msg": "INPUT={{ {'guests': _plan_input.guests, 'nodes': _plan_input.nodes} | to_json }}"}}),
    ];

    // Act
    let out = run(steps, json!({}), None, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    let compact: String = out.out.chars().filter(|c| !c.is_whitespace()).collect();
    assert!(
        compact.contains(
            r#"INPUT={\"guests\":[{\"node\":\"n1\",\"vmid\":101},{\"node\":\"n2\",\"vmid\":102}],\"nodes\":[\"n1\",\"n2\"]}"#
        ) || compact.contains(
            r#"INPUT={\"guests\":[{\"vmid\":101,\"node\":\"n1\"},{\"vmid\":102,\"node\":\"n2\"}],\"nodes\":[\"n1\",\"n2\"]}"#
        ),
        "{}",
        out.out
    );
}

// ---- The write block against a fake Proxmox ----------------------------------------------------

/// A confirmed plan in its four groups: create J2 for guest 102, add 104 to J3, remove 102 from J1,
/// disable J4.
fn plan() -> Value {
    json!({"apply": true, "operations": [
        {"method": "POST", "path": "cluster/backup",
         "body": {"id": J2, "vmid": "102", "prune-backups": "keep-last=2", "storage": "s"}},
        {"method": "PUT", "path": format!("cluster/backup/{J3}"), "body": {"vmid": "103,104"}},
        {"method": "PUT", "path": format!("cluster/backup/{J1}"), "body": {"vmid": "101"}},
        {"method": "PUT", "path": format!("cluster/backup/{J4}"), "body": {"enabled": "0"}}
    ]})
}

fn live(id: &str, vmids: &str) -> Value {
    json!({"id": id, "type": "vzdump", "vmid": vmids, "prune-backups": "keep-last=2", "storage": "s",
           "schedule": "mon 00:00", "enabled": 1, "remove": 1, "notification-mode": "notification-system"})
}

/// The jobs as the declaration wants them.
fn converged_jobs() -> Value {
    let mut off = live(J4, "105");
    off["enabled"] = json!(0);
    json!([live(J1, "101"), live(J2, "102"), live(J3, "103,104"), off])
}

fn reply(status: u16, body: Value) -> ResponseTemplate {
    ResponseTemplate::new(status).set_body_json(body)
}

fn done() -> ResponseTemplate {
    reply(200, json!({"data": null}))
}

/// A fake Proxmox answering the POST, the read-back, the three PUTs (J3, J1, J4) and the job list as
/// given.
fn proxmox(
    post: ResponseTemplate,
    readback: ResponseTemplate,
    puts: [ResponseTemplate; 3],
    jobs: Value,
) -> Server {
    let server = Server::start();
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path("/api2/json/cluster/backup"))
            .respond_with(post),
    );
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(format!("/api2/json/cluster/backup/{J2}")))
            .respond_with(readback),
    );
    for (id, put) in [J3, J1, J4].into_iter().zip(puts) {
        server.mount(
            Mock::given(matchers::method("PUT"))
                .and(matchers::path(format!("/api2/json/cluster/backup/{id}")))
                .respond_with(put),
        );
    }
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path("/api2/json/cluster/backup"))
            .respond_with(reply(200, json!({"data": jobs}))),
    );
    server
}

fn all_done() -> [ResponseTemplate; 3] {
    [done(), done(), done()]
}

fn block_vars(host: &str) -> Value {
    json!({"_plan": plan(), "_retention": helper(), "_declaration": declaration(), "_pve_host": host,
           "_pve_token_id": "t", "_pve_secret": "s"})
}

fn run_block_with(vars: Value, check: bool) -> Run {
    let play = converge_play();
    run(vec![task(&play, BLOCK)], vars, None, check)
}

fn run_block(host: &str, check: bool) -> Run {
    run_block_with(block_vars(host), check)
}

fn methods(server: &Server) -> Vec<String> {
    server
        .requests()
        .iter()
        .map(|r| format!("{} {}", r.method, r.url.path()))
        .collect()
}

fn ok_readback() -> ResponseTemplate {
    reply(200, json!({"data": {"vmid": "102", "type": "vzdump"}}))
}

fn step(method: &str, id: Option<&str>) -> String {
    match id {
        Some(id) => format!("{method} cluster/backup/{id}"),
        None => format!("{method} cluster/backup"),
    }
}

#[test]
fn every_write_done_and_verified_passes_in_the_four_group_order() {
    // Arrange
    let server = proxmox(done(), ok_readback(), all_done(), converged_jobs());

    // Act
    let out = run_block(&server.url(), false);

    // Assert: green, with every write made in order and the jobs re-read.
    assert!(out.ok, "{}", out.out);
    assert_eq!(
        methods(&server),
        [
            "POST /api2/json/cluster/backup".to_string(),
            format!("GET /api2/json/cluster/backup/{J2}"),
            format!("PUT /api2/json/cluster/backup/{J3}"),
            format!("PUT /api2/json/cluster/backup/{J1}"),
            format!("PUT /api2/json/cluster/backup/{J4}"),
            "GET /api2/json/cluster/backup".to_string(),
        ]
    );
}

/// The jobs as a run stopped at `failed` (0: the adding PUT, 1: the removing PUT, 2: the disable PUT)
/// leaves them.
fn stopped_jobs(failed: usize) -> Value {
    let mut off = live(J4, "105");
    off["enabled"] = json!(if failed > 2 { 0 } else { 1 });
    json!([
        live(J1, if failed > 1 { "101" } else { "101,102" }),
        live(J2, "102"),
        live(J3, if failed > 0 { "103,104" } else { "103" }),
        off
    ])
}

#[test]
fn a_put_that_fails_in_each_group_stops_the_rest_and_still_verifies() {
    let order = [J3, J1, J4];
    for failed in 0..3 {
        // Arrange: the POST and its read-back succeed, the PUT of group `failed` answers 500.
        let mut puts = all_done();
        puts[failed] = reply(500, json!({}));
        let server = proxmox(done(), ok_readback(), puts, stopped_jobs(failed));

        // Act
        let out = run_block(&server.url(), false);

        // Assert: red, naming the done steps, the failed PUT by status, the PUTs after it as not
        // attempted, the re-read, and the verifier's refusal.
        let mut done_steps = vec![step("POST", None), step("GET", Some(J2))];
        done_steps.extend(order[..failed].iter().map(|id| step("PUT", Some(id))));
        let rest: Vec<String> = order[failed + 1..]
            .iter()
            .map(|id| step("PUT", Some(id)))
            .collect();
        let rest = if rest.is_empty() {
            "none".to_string()
        } else {
            rest.join("; ")
        };
        let expected_verify = match failed {
            // The verifier reads the declared jobs in order: J1, still listing 102, comes first.
            0 | 1 => format!("Declared backup job {J1} does not hold its declared vmid"),
            _ => format!("Backup job {J4} to disable does not exist or is still enabled"),
        };
        red_with(
            &out,
            &[
                &*format!("Done: {}.", done_steps.join("; ")),
                &*format!("Failed: PUT cluster/backup/{} (HTTP 500)", order[failed]),
                &*format!("Not attempted: {rest}."),
                "Re-read: HTTP 200",
                &*expected_verify,
                "A fresh dry run plans what is left",
            ],
        );
        assert!(
            !methods(&server).iter().any(|m| order[failed + 1..]
                .iter()
                .any(|id| m.ends_with(&format!("/{id}")))),
            "{failed}: {:?}",
            methods(&server)
        );
    }
}

#[test]
fn a_read_back_without_the_expected_job_stops_before_any_put() {
    // Arrange: two 200 read-backs that do not show the created job: another guest, and no data.
    for readback in [
        reply(200, json!({"data": {"vmid": "999"}})),
        reply(200, json!({})),
    ] {
        let server = proxmox(done(), readback, all_done(), converged_jobs());

        // Act
        let out = run_block(&server.url(), false);

        // Assert: no PUT was sent, and the run is red naming the read-back and the PUTs not attempted.
        assert!(
            !methods(&server).iter().any(|m| m.starts_with("PUT")),
            "{:?}",
            methods(&server)
        );
        red_with(
            &out,
            &[
                &*format!("Failed: GET cluster/backup/{J2} (HTTP 200 without the expected job)"),
                &*format!(
                    "Not attempted: PUT cluster/backup/{J3}; PUT cluster/backup/{J1}; PUT cluster/backup/{J4}"
                ),
            ],
        );
    }
}

#[test]
fn a_post_that_fails_stops_every_later_write_and_still_verifies() {
    // Arrange: the POST answers 500.
    let server = proxmox(reply(500, json!({})), ok_readback(), all_done(), json!([]));

    // Act
    let out = run_block(&server.url(), false);

    // Assert
    assert_eq!(
        methods(&server),
        [
            "POST /api2/json/cluster/backup",
            "GET /api2/json/cluster/backup"
        ]
    );
    red_with(
        &out,
        &[
            "Done: none",
            "Failed: POST cluster/backup (HTTP 500)",
            &*format!(
                "Not attempted: GET cluster/backup/{J2}; PUT cluster/backup/{J3}; PUT cluster/backup/{J1}; PUT cluster/backup/{J4}"
            ),
            &*format!(
                "Verify: Declared backup job {J1} is not a vzdump job of an explicit vmid list"
            ),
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
            "Failed: POST cluster/backup (no answer)",
            &*format!("Not attempted: GET cluster/backup/{J2}; PUT cluster/backup/{J3}"),
            "Re-read: no answer",
        ],
    );
}

#[test]
fn a_verifier_refusal_after_every_write_succeeded_ends_red() {
    // Arrange: every write answers 200, but the re-read shows J2 keeping the wrong count.
    let mut jobs = converged_jobs();
    jobs[1]["prune-backups"] = json!("keep-last=9");
    let server = proxmox(done(), ok_readback(), all_done(), jobs);

    // Act
    let out = run_block(&server.url(), false);

    // Assert
    red_with(
        &out,
        &[
            &*format!(
                "Done: POST cluster/backup; GET cluster/backup/{J2}; PUT cluster/backup/{J3}; PUT cluster/backup/{J1}; PUT cluster/backup/{J4}"
            ),
            "Failed: none",
            &*format!("Verify: Declared backup job {J2} does not hold its declared prune-backups"),
        ],
    );
}

#[test]
fn a_verifier_with_no_result_is_a_refusal_and_the_run_ends_red() {
    // Arrange: every write answers 200, but the verifier is a path that does not exist, so it prints
    // nothing a parse accepts.
    let server = proxmox(done(), ok_readback(), all_done(), converged_jobs());
    let mut vars = block_vars(&server.url());
    vars["_retention"] = json!(format!("{}.missing", helper()));

    // Act
    let out = run_block_with(vars, false);

    // Assert
    red_with(
        &out,
        &["Failed: none", "Verify: the verifier gave no result"],
    );
}

#[test]
fn check_mode_makes_no_write() {
    // Arrange
    let server = proxmox(done(), ok_readback(), all_done(), converged_jobs());

    // Act
    let out = run_block(&server.url(), true);

    // Assert: the block is skipped whole; Proxmox saw nothing.
    assert!(out.ok, "{}", out.out);
    assert!(server.requests().is_empty(), "{:?}", methods(&server));
}
