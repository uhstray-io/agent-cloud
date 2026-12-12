//! The playbook tier of `platform/playbooks/cleanup-proxmox-backup-archives.yml`: the guards that live
//! in the play, not in its helper.
//!
//! - The declared pairs and exclusive storages are read from inventory and refused as extra vars (the play's
//!   first task).
//! - The run happens only at the exact reviewed commit: the play imports the extra-var guard first,
//!   then `require-reviewed-checkout.yml` with the files the run executes.
//! - The delete block runs only for a confirmed real run: the helper's `delete` flag is true and
//!   the run is not in check mode.
//! - Before the first DELETE the play reads the jobs, guests, nodes, storage configuration, storage status
//!   and content and its own privileges again and rebuilds the list; a changed list (a covering job, a
//!   guest back, a new pool job, a node no longer online), a changed storage configuration or a privilege
//!   gone is refused.
//! - After the first DELETE no task ends the block: a refused DELETE, a delete task not seen stopped or
//!   not ended OK, a failed re-read and a verifier that gives no result all reach the one final check,
//!   which counts them beside the read-back's result.
//!
//! Each behavioural test lifts the play's own task, with its `when` and assertion untouched, and
//! runs it through ansible-playbook on localhost. The helper's logic is covered by the cli tier
//! (`suite/cleanup_backup_archives.rs`).

use agent_cloud_tests::{forgeries, playbook, process, repo, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/cleanup-proxmox-backup-archives.yml";

/// The cleanup play (the one that runs on localhost with tasks), freshly parsed.
fn cleanup_play() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the cleanup play")
}

/// Every task of `tasks` in play order, the tasks of a block and of an always included after their block.
fn flatten(tasks: &[Value]) -> Vec<Value> {
    tasks
        .iter()
        .flat_map(|t| {
            let nested: Vec<Value> = ["block", "always"]
                .iter()
                .filter_map(|key| t[*key].as_array())
                .flat_map(|list| flatten(list))
                .collect();
            std::iter::once(t.clone()).chain(nested)
        })
        .collect()
}

fn task(play: &Value, name: &str) -> Value {
    flatten(play["tasks"].as_array().expect("tasks"))
        .into_iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no task named {name:?}"))
}

struct Run {
    ok: bool,
    out: String,
}

/// Runs `tasks` as one localhost play. `host_vars` are inventory vars of localhost; `extra` is
/// passed to `-e` as it is; `check` adds `--check`.
fn run(tasks: Vec<Value>, host_vars: Value, extra: Option<String>, check: bool) -> Run {
    let tmp = TempDir::new().unwrap();
    run_in(tmp.path(), tasks, host_vars, extra, check)
}

/// `run`, with the run's files and the play's temporary directory (`TMPDIR`) in `tmp`, which the caller
/// keeps alive to check what the run left there.
fn run_in(
    tmp: &std::path::Path,
    tasks: Vec<Value>,
    host_vars: Value,
    extra: Option<String>,
    check: bool,
) -> Run {
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp,
        "inv.json",
        &json!({"all": {"hosts": {"localhost": vars}}}),
    );
    let play = json!([{"hosts": "localhost", "gather_facts": false, "tasks": tasks}]);
    let path = playbook::write(tmp, "play.json", &play);
    let mut cmd =
        process::ansible_playbook(tmp, &inv.display().to_string(), &path.display().to_string());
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

#[test]
fn the_cleanup_declarations_are_read_from_inventory_and_refused_as_extra_vars() {
    // Arrange: the play's own refusal task, and one value for each inventory declaration.
    let play = cleanup_play();
    let refusal = task(
        &play,
        "Refuse the cleanup's inventory declarations as extra vars",
    );
    let values = [
        (
            "proxmox_backup_cleanup_pairs",
            json!([{"vmid": 900, "storage": "backups"}]),
        ),
        ("proxmox_backup_exclusive_storages", json!(["backups"])),
        ("proxmox_nodes_kept_off", json!(["n2"])),
    ];
    let mut both = json!({});
    for (name, value) in &values {
        both[*name] = value.clone();
    }

    // Act and assert: one run with both from inventory passes; each declaration sent as an extra var, in
    // every templated spelling of a forgery, is refused with the task's message. The check reads names
    // only, so the templated spellings are there for a later rewrite that reads the value: a plain forgery
    // would not show it (docs/MISTAKES.md 1.15).
    let from_inventory = run(vec![refusal.clone()], both, None, false);
    assert!(from_inventory.ok, "{}", from_inventory.out);
    for (name, value) in values {
        for forgery in forgeries::templated_forgeries(name, value, json!([])) {
            let dir = TempDir::new().unwrap();
            let spelling = forgery.spelling.id();
            let as_extra_var = run(
                vec![refusal.clone()],
                json!({}),
                Some(forgery.extra_vars(dir.path())),
                false,
            );
            assert!(
                !as_extra_var.ok,
                "{name} ({spelling}): {}",
                as_extra_var.out
            );
            assert!(
                as_extra_var.out.contains("declared in inventory only"),
                "{name} ({spelling}): {}",
                as_extra_var.out
            );
        }
    }
}

#[test]
fn a_malformed_kept_off_node_list_is_refused_before_any_request() {
    // Arrange: the play's two kept-off validation tasks.
    let play = cleanup_play();
    let tasks = vec![
        task(
            &play,
            "Collect the kept-off node list refusals before any request",
        ),
        task(&play, "Require the kept-off node list to be well formed"),
    ];
    let with = |v: Value| {
        run(
            tasks.clone(),
            json!({"proxmox_nodes_kept_off": v}),
            None,
            false,
        )
    };

    // Act
    let absent = run(tasks.clone(), json!({}), None, false);
    let names = with(json!(["n2", "node-3.lan"]));
    let string = with(json!("n2"));
    let mapping = with(json!({"n2": true}));
    // One run names every bad entry: the play joins them into one message.
    let bad_entries = with(json!(["n2", "../x", 7]));

    // Assert: absent or a list of node names passes; anything else is refused with its own text.
    assert!(absent.ok, "{}", absent.out);
    assert!(names.ok, "{}", names.out);
    for r in [&string, &mapping] {
        // The rendered fail_msg: the bare phrase is also in the set_fact's source, which ansible-core
        // 2.19 prints as context when a task near it fails (docs/MISTAKES.md 2.45).
        red_with(
            r,
            &["Refused before any request: proxmox_nodes_kept_off must be a list of node names"],
        );
    }
    red_with(
        &bad_entries,
        &[
            "proxmox_nodes_kept_off entry 2 must be a node name",
            "proxmox_nodes_kept_off entry 3 must be a node name",
        ],
    );
}

#[test]
fn the_list_input_carries_the_kept_off_node_list_from_inventory() {
    // Arrange: the play's task that collects the list's input, stub reads, and a check of the collected
    // kept_off, which the rebuild inherits from the same input.
    let play = cleanup_play();
    let read = json!({"json": {"data": []}});
    let reads = json!({"_cluster_reads": {"results": [read, read, read]}, "_jobs_read": read,
                       "_plan": {}, "_content_reads": {"results": []}});
    let tasks = |want: Value| {
        vec![
            task(&play, "Collect the list's input"),
            json!({"name": "Check", "ansible.builtin.assert": {"that": [format!("_list_input.kept_off == {want}")]}}),
        ]
    };
    let mut kept = reads.clone();
    kept["proxmox_nodes_kept_off"] = json!(["n2"]);

    // Act
    let from_inventory = run(tasks(json!(["n2"])), kept, None, false);
    let absent = run(tasks(json!([])), reads, None, false);

    // Assert: the inventory list reaches the helper; absent, it is empty.
    assert!(from_inventory.ok, "{}", from_inventory.out);
    assert!(absent.ok, "{}", absent.out);
}

#[test]
fn the_cleanup_runs_only_at_the_reviewed_commit() {
    // Arrange: the playbook's top-level entries, guard included.
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");

    // Assert: the extra-var guard comes first, then the reviewed-checkout gate, which pins every
    // file the run executes.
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
        "platform/playbooks/cleanup-proxmox-backup-archives.yml",
        "platform/playbooks/files/cleanup_backup_archives.py",
        "platform/playbooks/files/survey_backup_storage.py",
    ] {
        assert!(pinned.contains(&file), "{file} is not pinned: {pinned:?}");
    }
}

#[test]
fn the_delete_block_runs_only_for_a_confirmed_real_run() {
    // Arrange: the play's delete block with its own `when`, its body replaced by a marker.
    let play = cleanup_play();
    let mut block = task(&play, "Delete the listed archives");
    block["block"] =
        json!([{"name": "Marker", "ansible.builtin.debug": {"msg": "DELETE-BLOCK-RAN"}}]);
    let with = |delete: bool| {
        vec![
            json!({"name": "List", "ansible.builtin.set_fact": {"_list": {"delete": delete, "volumes": []}}}),
            block.clone(),
        ]
    };

    // Act + Assert, one row per case: (delete flag, check mode, block runs).
    for (delete, check, runs) in [
        (true, false, true),
        (true, true, false),
        (false, false, false),
    ] {
        let out = run(with(delete), json!({}), None, check);
        assert!(out.ok, "delete={delete} check={check}: {}", out.out);
        assert_eq!(
            out.out.contains("DELETE-BLOCK-RAN"),
            runs,
            "delete={delete} check={check}: {}",
            out.out
        );
    }
}

#[test]
fn a_backup_job_list_answered_403_refuses_the_run_before_any_storage_is_read() {
    // Arrange: the play's own refusal, after a job read that answered 403 and one that answered 200.
    let play = cleanup_play();
    let refusal = task(&play, "Require the backup job list");
    let with = |status: u16| {
        vec![
            json!({"name": "Read", "ansible.builtin.set_fact": {"_jobs_read": {"status": status}}}),
            refusal.clone(),
        ]
    };
    let names: Vec<String> = flatten(play["tasks"].as_array().expect("tasks"))
        .iter()
        .map(|t| t["name"].as_str().unwrap_or("").to_string())
        .collect();
    let at = |name: &str| {
        names
            .iter()
            .position(|n| *n == name)
            .unwrap_or_else(|| panic!("no task {name:?}"))
    };

    // Act
    let refused = run(with(403), json!({}), None, false);
    let allowed = run(with(200), json!({}), None, false);

    // Assert: a 403 is refused naming the privilege; a 200 passes; the refusal comes before the
    // storage reads, so a token without the privilege reads nothing more.
    assert!(!refused.ok, "{}", refused.out);
    assert!(
        refused.out.contains("needs Sys.Audit on /"),
        "{}",
        refused.out
    );
    assert!(allowed.ok, "{}", allowed.out);
    assert!(at("Require the backup job list") < at("Read each online node's storage status"));
}

#[test]
fn the_delete_request_outlasts_the_wait_it_asks_proxmox_for() {
    // Arrange: the delete task inside the play's delete block.
    let play = cleanup_play();
    let block = task(&play, "Delete the listed archives");
    let delete = block["block"]
        .as_array()
        .expect("block")
        .iter()
        .find(|t| t["name"] == "Delete each listed archive")
        .expect("the delete task");
    let uri = &delete["ansible.builtin.uri"];
    let url = uri["url"].as_str().expect("url");
    let delay: u64 = url
        .rsplit_once("delay=")
        .expect("a delay")
        .1
        .trim()
        .parse()
        .expect("a numeric delay");

    // Assert: Proxmox may hold the request for `delay` seconds, so the socket timeout must be longer.
    let timeout = uri["timeout"].as_u64().expect("an explicit timeout");
    assert!(
        timeout > delay,
        "timeout {timeout} must exceed delay {delay}"
    );
}

const HELPER: &str = "platform/playbooks/files/cleanup_backup_archives.py";

/// The delete block's tasks, by name, from the play.
fn block_tasks(play: &Value) -> Vec<Value> {
    task(play, "Delete the listed archives")["block"]
        .as_array()
        .expect("block")
        .clone()
}

fn block_task(play: &Value, name: &str) -> Value {
    block_tasks(play)
        .into_iter()
        .find(|t| t["name"] == name)
        .unwrap_or_else(|| panic!("no block task named {name:?}"))
}

/// Runs the helper's `list` on `input`, as the play's first list does.
fn first_list(input: &Value) -> Value {
    let home = TempDir::new().unwrap();
    let out = process::scrubbed("python3", home.path())
        .args(["-I", helper().as_str(), "list"])
        .write_stdin(input.to_string())
        .assert()
        .success()
        .get_output()
        .clone();
    serde_json::from_slice(&out.stdout).expect("JSON list")
}

/// The helper's path, as the play's `_cleanup` names it.
fn helper() -> String {
    repo::path(HELPER).display().to_string()
}

fn backup(vmid: i64) -> Value {
    json!({"volid": format!("backups:backup/vzdump-qemu-{vmid}-1.vma.zst"), "content": "backup",
           "vmid": vmid, "size": 1_073_741_824_i64, "ctime": 1_790_000_001})
}

/// The list input of a dry run: one online node, live guest 100, CephFS `backups` declared exclusive,
/// holding `content`, the declared `pairs`.
fn dry_run_input(content: Vec<Value>, pairs: Value) -> Value {
    json!({
        "nodes": [{"node": "n1", "status": "online"}],
        "vms": [{"vmid": 100, "name": "web", "node": "n1"}],
        "jobs": [],
        "storage_config": [{"storage": "backups", "type": "cephfs"}],
        "plan": {"reads": [{"node": "n1", "storage": "backups", "status": {"type": "cephfs", "shared": 1}}]},
        "content_reads": [{"item": {"node": "n1", "storage": "backups"}, "status": 200,
                           "json": {"data": content}}],
        "pairs": pairs,
        "exclusive_storages": ["backups"],
        "confirm_delete": "",
        "check_mode": true
    })
}

/// `dry_run_input` confirmed for a real run: the input with confirm_delete set to its sha256, and the
/// first list.
fn confirmed(content: Vec<Value>, pairs: Value) -> (Value, Value) {
    confirm(dry_run_input(content, pairs))
}

/// Sets `input`'s confirm_delete to its sha256 for a real run; returns it and the first list.
fn confirm(mut input: Value) -> (Value, Value) {
    let sha = first_list(&input)["sha256"].clone();
    input["confirm_delete"] = sha;
    input["check_mode"] = json!(false);
    let list = first_list(&input);
    assert_eq!(list["delete"], true, "{list}");
    (input, list)
}

/// The confirmed input's storage configuration, as the block's fourth second read returns it.
fn confirmed_storage_config() -> Value {
    json!([{"storage": "backups", "type": "cephfs"}])
}

/// The block's four second reads, in its loop order: jobs, guests, nodes (`n1` online), storage
/// configuration (the confirmed input's).
fn rereads(jobs: Value, vms: Value) -> Value {
    rereads_with_nodes(jobs, vms, json!([{"node": "n1", "status": "online"}]))
}

fn rereads_with_nodes(jobs: Value, vms: Value, nodes: Value) -> Value {
    rereads_with(jobs, vms, nodes, confirmed_storage_config())
}

fn rereads_with(jobs: Value, vms: Value, nodes: Value, storage: Value) -> Value {
    json!({"results": [{"status": 200, "json": {"data": jobs}}, {"status": 200, "json": {"data": vms}},
                       {"status": 200, "json": {"data": nodes}}, {"status": 200, "json": {"data": storage}}]})
}

/// Permission reads that grant every privilege the delete needs on each of `list`'s acl_paths, less `drop`
/// (a (privilege, path) pair).
fn granted(list: &Value, drop: Option<(&str, &str)>) -> Value {
    let results: Vec<Value> = list["acl_paths"]
        .as_array()
        .unwrap()
        .iter()
        .map(|p| {
            let path = p.as_str().unwrap();
            let mut privs = serde_json::Map::new();
            for priv_ in [
                "Datastore.AllocateSpace",
                "VM.Backup",
                "VM.Audit",
                "Pool.Audit",
            ] {
                if drop != Some((priv_, path)) {
                    privs.insert(priv_.to_string(), json!(1));
                }
            }
            json!({"item": path, "status": 200, "json": {"data": {path: privs}}})
        })
        .collect();
    json!({"results": results})
}

#[test]
fn the_list_is_rebuilt_from_fresh_job_guest_and_node_reads_before_any_delete() {
    // Arrange: the block's rebuild through its second privilege check, after the second reads (stubbed:
    // the jobs, guests, nodes and storage configuration, the second plan and content read taken from the
    // confirmed input, and privileges that grant everything), for a confirmed list.
    let play = cleanup_play();
    let tasks = |reread: Value| {
        let mut t =
            vec![json!({"name": "Reads", "ansible.builtin.set_fact": {"_rereads": reread}})];
        t.extend(
            block_tasks(&play)
                .into_iter()
                .skip_while(|t| t["name"] != "Rebuild the list from the second reads")
                .take_while(|t| t["name"] != "Delete each listed archive")
                .filter(|t| t["name"] != "Read the token's privileges again before deleting"),
        );
        t
    };
    let vars = |input: &Value, list: &Value| {
        json!({"_cleanup": helper(), "_list_input": input, "_list": list, "_replan": input["plan"],
               "_content_second_reads": {"results": input["content_reads"]},
               "_permission_reads": granted(list, None),
               "_permission_rereads": granted(list, None)})
    };
    let web = json!([{"vmid": 100, "name": "web", "node": "n1"}]);
    let (declared, declared_list) = confirmed(
        vec![backup(100)],
        json!([{"vmid": 100, "storage": "backups"}]),
    );
    let (gone, gone_list) = confirmed(vec![backup(900)], json!([]));
    let job = json!([{"id": "backup-7", "type": "vzdump", "storage": "backups", "vmid": "100"}]);
    let back = json!([{"vmid": 100, "name": "web", "node": "n1"}, {"vmid": 900, "name": "db", "node": "n1"}]);

    // Act
    let unchanged = run(
        tasks(rereads(json!([]), web.clone())),
        vars(&declared, &declared_list),
        None,
        false,
    );
    let job_enabled = run(
        tasks(rereads(job, web.clone())),
        vars(&declared, &declared_list),
        None,
        false,
    );
    let guest_back = run(
        tasks(rereads(json!([]), back)),
        vars(&gone, &gone_list),
        None,
        false,
    );
    let pool_job =
        json!([{"id": "backup-9", "type": "vzdump", "storage": "backups", "pool": "p1"}]);
    let pool_added = run(
        tasks(rereads(pool_job, web.clone())),
        vars(&declared, &declared_list),
        None,
        false,
    );
    let node_offline = run(
        tasks(rereads_with_nodes(
            json!([]),
            web,
            json!([{"node": "n1", "status": "offline"}]),
        )),
        vars(&gone, &gone_list),
        None,
        false,
    );

    // Assert: the same reads pass; a job enabled since is refused naming it; a gone guest that came
    // back empties the list, which the helper accepts, and the sha256 comparison refuses.
    assert!(unchanged.ok, "{}", unchanged.out);
    assert!(!job_enabled.ok, "{}", job_enabled.out);
    assert!(job_enabled.out.contains("backup-7"), "{}", job_enabled.out);
    assert!(!guest_back.ok, "{}", guest_back.out);
    assert!(
        guest_back
            .out
            .contains("changed since the list was confirmed"),
        "{}",
        guest_back.out
    );
    // A pool job enabled since could write the declared storage, and its Pool.Audit was never checked.
    assert!(!pool_added.ok, "{}", pool_added.out);
    assert!(
        pool_added
            .out
            .contains("changed since the list was confirmed"),
        "{}",
        pool_added.out
    );
    // A node that went offline after the first read refuses the run before any delete, naming it.
    assert!(!node_offline.ok, "{}", node_offline.out);
    assert!(
        node_offline.out.contains("n1 is offline"),
        "{}",
        node_offline.out
    );

    // A listed storage remapped since the confirm (its storage.cfg entry changed in the second read).
    let remapped = run(
        tasks(rereads_with(
            json!([]),
            json!([{"vmid": 100, "name": "web", "node": "n1"}]),
            json!([{"node": "n1", "status": "online"}]),
            json!([{"storage": "backups", "type": "cephfs", "path": "/mnt/elsewhere"}]),
        )),
        vars(&gone, &gone_list),
        None,
        false,
    );
    red_with(&remapped, &["changed since the list was confirmed"]);

    // The listed archive's size changed in the second content read.
    let mut resized = vars(&gone, &gone_list);
    resized["_content_second_reads"]["results"][0]["json"]["data"][0]["size"] =
        json!(2_147_483_648_i64);
    let resized = run(
        tasks(rereads(
            json!([]),
            json!([{"vmid": 100, "name": "web", "node": "n1"}]),
        )),
        resized,
        None,
        false,
    );
    // The sha256 covers each archive's size, so the helper's own confirm check refuses the rebuilt list.
    red_with(
        &resized,
        &[
            "Cleanup refused before deleting",
            "confirm_delete does not match this list",
        ],
    );

    // VM.Audit on the listed guest lost after the first privilege read.
    let mut audit_lost = vars(&gone, &gone_list);
    audit_lost["_permission_rereads"] = granted(&gone_list, Some(("VM.Audit", "/vms/900")));
    let audit_lost = run(
        tasks(rereads(
            json!([]),
            json!([{"vmid": 100, "name": "web", "node": "n1"}]),
        )),
        audit_lost,
        None,
        false,
    );
    red_with(&audit_lost, &["VM.Audit on /vms/900"]);

    // A confirmed list taken while node n2, listed in proxmox_nodes_kept_off, is off: the rebuild gets the
    // same kept_off from the list input, so the same second reads rebuild it unchanged.
    let kept_nodes =
        json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"}]);
    let mut kept = dry_run_input(
        vec![backup(100)],
        json!([{"vmid": 100, "storage": "backups"}]),
    );
    kept["nodes"] = kept_nodes.clone();
    kept["kept_off"] = json!(["n2"]);
    let (kept, kept_list) = confirm(kept);
    let kept_off_rebuilt = run(
        tasks(rereads_with_nodes(
            json!([]),
            json!([{"vmid": 100, "name": "web", "node": "n1"}]),
            kept_nodes,
        )),
        vars(&kept, &kept_list),
        None,
        false,
    );
    assert!(kept_off_rebuilt.ok, "{}", kept_off_rebuilt.out);
}

#[test]
fn every_input_is_read_again_before_the_first_delete() {
    // Arrange
    let play = cleanup_play();
    let names: Vec<String> = block_tasks(&play)
        .iter()
        .map(|t| t["name"].as_str().unwrap_or_default().to_string())
        .collect();
    let expected = [
        "Read the backup jobs, guests, nodes and storage configuration again before deleting",
        "Require the second job, guest, node and storage configuration reads",
        "Read each online node's storage status again",
        "Plan the backup storages again",
        "Require a valid second storage plan",
        "Keep the second storage plan",
        "Read the backup volumes on each backup storage again",
        "Rebuild the list from the second reads",
        "Require the same list before deleting",
        "Read the token's privileges again before deleting",
        "Check again that the token may delete every listed archive",
        "Require the token's delete privileges again",
    ];

    // Act
    let at = |name: &str| {
        names
            .iter()
            .position(|n| n == name)
            .unwrap_or_else(|| panic!("no block task named {name:?}"))
    };
    let positions: Vec<usize> = expected.iter().map(|n| at(n)).collect();
    let delete = at("Delete each listed archive");

    // Assert: in that order, all before the first DELETE; the read-back compares like with like.
    assert!(positions.windows(2).all(|w| w[0] < w[1]), "{positions:?}");
    assert!(
        positions.iter().all(|p| *p < delete),
        "{positions:?} {delete}"
    );
    let verify = block_task(&play, "Verify exactly the listed archives are gone");
    let stdin = verify["ansible.builtin.command"]["stdin"].as_str().unwrap();
    assert!(
        stdin.contains("'before': _content_second_reads.results"),
        "{stdin}"
    );
    let reread = block_task(&play, "Re-read the backup volumes on each backup storage");
    assert_eq!(reread["loop"], "{{ _replan.reads }}");
}

const CLOSED: &str = "http://127.0.0.1:9";
const UPID: &str = "UPID:n1:0:0:0:imgdel:900:t:";

/// The delete block from task `start` on, as one localhost run can take it: the poll cut to two quick
/// retries, and each task named in `stubs` replaced by a `set_fact` of the variable and value given.
fn block_from(play: &Value, start: &str, stubs: &[(&str, &str, Value)]) -> Vec<Value> {
    block_task(play, start);
    block_tasks(play)
        .into_iter()
        .skip_while(|t| t["name"] != start)
        .map(|mut t| {
            if let Some((_, var, value)) = stubs.iter().find(|(name, _, _)| t["name"] == *name) {
                return json!({"name": t["name"], "ansible.builtin.set_fact": {*var: value}});
            }
            if t["name"] == "Wait for each running delete task" {
                t["retries"] = json!(2);
                t["delay"] = json!(0);
            }
            t
        })
        .collect()
}

/// The variables the delete block reads, for a confirmed list of one gone archive on `backups`, with
/// every Proxmox request sent to a closed local port; `more` adds or replaces variables.
fn block_vars(more: Value) -> Value {
    let (input, list) = confirmed(vec![backup(900)], json!([]));
    let mut vars = json!({
        "_cleanup": helper(), "_list": list, "_pve_host": CLOSED, "_pve_token_id": "t",
        "_pve_secret": "s", "_replan": input["plan"], "_content_second_reads": {"results": input["content_reads"]}
    });
    vars.as_object_mut()
        .unwrap()
        .extend(more.as_object().unwrap().clone());
    vars
}

/// The re-read as a stub in which the listed archive is gone, so the verifier passes and each test's own
/// failure alone decides the final check.
fn reread() -> (&'static str, &'static str, Value) {
    (
        "Re-read the backup volumes on each backup storage",
        "_content_rereads",
        json!({"results": [{"item": {"node": "n1", "storage": "backups"}, "status": 200, "json": {"data": []}}]}),
    )
}

/// One accepted DELETE answer for the listed archive.
fn accepted(answer: Value) -> Value {
    let (_, list) = confirmed(vec![backup(900)], json!([]));
    let mut answer = answer;
    answer["status"] = json!(200);
    answer["item"] = list["volumes"][0].clone();
    json!({"results": [answer]})
}

#[track_caller]
fn red_with(out: &Run, parts: &[&str]) {
    assert!(!out.ok, "{}", out.out);
    for part in parts {
        assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    }
}

#[test]
fn a_refused_delete_still_reaches_the_read_back_and_the_run_ends_red() {
    // Arrange: the block from its DELETE on, every DELETE sent to a closed port, and a read-back in which the
    // archive is gone, so the refused DELETE alone decides.
    let play = cleanup_play();
    let tasks = block_from(&play, "Delete each listed archive", &[reread()]);

    // A DELETE whose reply was cut off after its headers comes back with no `status` at all.
    let cut_off = block_from(&play, "Keep the accepted DELETE answers", &[reread()]);
    let mut no_status = accepted(json!({"failed": true}));
    no_status["results"][0]
        .as_object_mut()
        .unwrap()
        .remove("status");

    // Act
    let out = run(tasks, block_vars(json!({})), None, false);
    let cut = run(
        cut_off,
        block_vars(json!({"_delete_runs": no_status})),
        None,
        false,
    );

    // Assert: each is red, counting the refused DELETE, with the read-back's result in the same message.
    for out in [&out, &cut] {
        red_with(
            out,
            &[
                "1 DELETE request(s) not accepted",
                "Read-back: every listed archive is gone",
            ],
        );
    }
}

#[test]
fn a_delete_task_not_seen_stopped_when_the_wait_ends_still_reaches_the_read_back() {
    // Arrange: the block from its selection of running deletes on, task status on a closed port. Three
    // accepted answers: a task id, a reply with no body, and a body without `data`.
    let play = cleanup_play();
    let tasks = block_from(&play, "Keep the accepted DELETE answers", &[reread()]);

    // Act + Assert: each run is red naming the task not seen stopped, with the read-back's result.
    for answer in [
        json!({"json": {"data": UPID}}),
        json!({}),
        json!({"json": {}}),
    ] {
        let vars = block_vars(json!({"_delete_runs": accepted(answer.clone())}));
        let out = run(tasks.clone(), vars, None, false);
        red_with(
            &out,
            &[
                "1 delete task(s) not seen stopped",
                "Read-back: every listed archive is gone",
            ],
        );
    }
}

#[test]
fn a_delete_that_finished_within_its_delay_is_not_polled_and_the_run_passes() {
    // Arrange: one accepted DELETE that answered null (finished within `delay`), the archive gone.
    let play = cleanup_play();
    let tasks = block_from(&play, "Keep the accepted DELETE answers", &[reread()]);
    let vars = block_vars(json!({"_delete_runs": accepted(json!({"json": {"data": null}}))}));

    // Act
    let out = run(tasks, vars, None, false);

    // Assert
    assert!(out.ok, "{}", out.out);
}

#[test]
fn a_failed_storage_re_read_still_reaches_the_verifier_and_the_one_check() {
    // Arrange: a finished delete, then the real re-read sent to a closed port.
    let play = cleanup_play();
    let tasks = block_from(&play, "Keep the accepted DELETE answers", &[]);
    let vars = block_vars(json!({"_delete_runs": accepted(json!({"json": {"data": null}}))}));

    // Act
    let out = run(tasks, vars, None, false);

    // Assert: red with the verifier's refusal naming the read that failed.
    red_with(
        &out,
        &[
            "0 DELETE request(s) not accepted",
            "Proxmox answered -1 reading content on storage backups",
        ],
    );
}

#[test]
fn a_verifier_that_gives_no_result_is_a_refusal_in_the_one_check() {
    // Arrange: a finished delete, the archive gone, and a verifier that exits without printing, or prints a
    // partial document.
    let play = cleanup_play();
    let tasks = block_from(&play, "Keep the accepted DELETE answers", &[reread()]);
    let dir = TempDir::new().unwrap();

    // Act + Assert: each is red with the fallback refusal as the read-back.
    for (name, body) in [
        ("silent.py", "raise SystemExit(3)\n"),
        (
            "partial.py",
            "print('{\"refus', end='')\nraise SystemExit(1)\n",
        ),
    ] {
        let script = dir.path().join(name);
        std::fs::write(&script, body).unwrap();
        let vars = block_vars(json!({
            "_delete_runs": accepted(json!({"json": {"data": null}})),
            "_cleanup": script.display().to_string()
        }));
        let out = run(tasks.clone(), vars, None, false);
        red_with(&out, &["Read-back: the verifier gave no result"]);
    }

    // A verifier task that failed before running leaves no output and no exit code; the one check still runs.
    let crashed = (
        "Verify exactly the listed archives are gone",
        "_verify_run",
        json!({"failed": true, "msg": "crashed"}),
    );
    let tasks = block_from(
        &play,
        "Keep the accepted DELETE answers",
        &[reread(), crashed],
    );
    let vars = block_vars(json!({"_delete_runs": accepted(json!({"json": {"data": null}}))}));
    red_with(
        &run(tasks, vars, None, false),
        &["Read-back: the verifier gave no result"],
    );
}

#[test]
fn a_delete_task_that_ended_not_ok_carries_the_read_back_and_a_poll_body_without_data_counts() {
    // Arrange: the block from the end-state collection on, after one running task whose poll answered
    // `stopped` with an error exit or with no exit status, or answered a body without `data` or with `data`
    // null, or answered 500 with a `stopped`/`OK` body; and the same task stopped `OK` with 200, which passes.
    let play = cleanup_play();
    let tasks = block_from(&play, "Collect the delete tasks' end states", &[reread()]);
    let running = accepted(json!({"json": {"data": UPID}}))["results"].clone();
    let with = |poll: Value| {
        block_vars(
            json!({"_delete_runs": {"results": running}, "_delete_accepted": running, "_delete_running": running,
                   "_task_polls": {"results": [poll]}}),
        )
    };

    // Act
    let not_ok = run(
        tasks.clone(),
        with(
            json!({"status": 200, "json": {"data": {"status": "stopped", "exitstatus": "unable to delete"}}}),
        ),
        None,
        false,
    );
    let no_exit = run(
        tasks.clone(),
        with(json!({"status": 200, "json": {"data": {"status": "stopped"}}})),
        None,
        false,
    );
    let no_data = run(
        tasks.clone(),
        with(json!({"status": 200, "json": {}})),
        None,
        false,
    );
    let null_data = run(
        tasks.clone(),
        with(json!({"status": 200, "json": {"data": null}})),
        None,
        false,
    );
    let server_error = run(
        tasks.clone(),
        with(json!({"status": 500, "json": {"data": {"status": "stopped", "exitstatus": "OK"}}})),
        None,
        false,
    );
    let ok = run(
        tasks,
        with(json!({"status": 200, "json": {"data": {"status": "stopped", "exitstatus": "OK"}}})),
        None,
        false,
    );

    // Assert: each is red, counted in its own column, with the read-back's result beside it.
    for out in [&not_ok, &no_exit] {
        red_with(
            out,
            &[
                "0 delete task(s) not seen stopped",
                "1 delete task(s) not ended OK",
                "Read-back: every listed archive is gone",
            ],
        );
    }
    for out in [&no_data, &null_data, &server_error] {
        red_with(
            out,
            &[
                "1 delete task(s) not seen stopped",
                "Read-back: every listed archive is gone",
            ],
        );
    }
    assert!(ok.ok, "{}", ok.out);
}

#[test]
fn a_second_job_or_guest_read_that_fails_is_refused_naming_its_status() {
    // Arrange: the block's second reads sent to a closed port, then their check.
    let play = cleanup_play();
    let tasks = vec![
        block_task(
            &play,
            "Read the backup jobs, guests, nodes and storage configuration again before deleting",
        ),
        block_task(
            &play,
            "Require the second job, guest, node and storage configuration reads",
        ),
    ];

    // Act
    let out = run(tasks, block_vars(json!({})), None, false);

    // Assert: refused before any delete, naming the statuses the reads answered.
    red_with(
        &out,
        &["Cleanup refused before deleting", "[-1, -1, -1, -1]"],
    );
}

#[test]
fn the_poll_retries_on_any_reply_that_is_not_a_200_stopped_task_and_never_raises() {
    // Arrange: the poll's own `until` expression, evaluated against one reply of each shape.
    let play = cleanup_play();
    let until = block_task(&play, "Wait for each running delete task")["until"]
        .as_str()
        .expect("the poll's until expression")
        .to_string();
    let shapes = [
        (
            json!({"status": 200, "json": {"data": {"status": "stopped", "exitstatus": "OK"}}}),
            true,
        ),
        (
            json!({"status": 200, "json": {"data": {"status": "running"}}}),
            false,
        ),
        (json!({"status": 200, "json": {"data": null}}), false),
        (json!({"status": 200, "json": {"data": {}}}), false),
        (json!({"status": 200, "json": {}}), false),
        (
            json!({"status": 500, "json": {"data": {"status": "stopped", "exitstatus": "OK"}}}),
            false,
        ),
        (json!({"status": -1}), false),
    ];
    let mut tasks = Vec::new();
    for (i, (reply, done)) in shapes.iter().enumerate() {
        tasks.push(json!({"name": format!("reply {i}"), "ansible.builtin.set_fact": {"_task_polls": reply}}));
        tasks.push(
            json!({"name": format!("until {i}"), "ansible.builtin.assert": {
            "that": format!("({until}) == {}", if *done { "true" } else { "false" }),
            "fail_msg": format!("reply {i} decided the wrong way")}}),
        );
    }

    // Act
    let out = run(tasks, json!({}), None, false);

    // Assert: every shape evaluates, and only a 200 `stopped` reply ends the retries.
    assert!(out.ok, "{}", out.out);
}

const CLEANUP_BYTES_B64: &str = "aW1wb3J0IGhhc2hsaWIKZnJvbSBwYXRobGliIGltcG9ydCBQYXRoCnByaW50KCJyZXRhaW5lZC1jbGVhbnVwIikKcHJpbnQoaGFzaGxpYi5zaGEyNTYoUGF0aChfX2ZpbGVfXykud2l0aF9uYW1lKCJzdXJ2ZXlfYmFja3VwX3N0b3JhZ2UucHkiKS5yZWFkX2J5dGVzKCkpLmhleGRpZ2VzdCgpKQo=";
const SURVEY_BYTES_B64: &str = "c3VydmV5LWJ5dGVzCg==";
/// The sha256 of the survey bytes above (`survey-bytes` and a newline).
const SURVEY_SHA256: &str = "3ff4b6accc29d3628512e7ede2b38accefe927461d19dd0b18410ae9f661cbee";

/// The reviewed payloads the helper block writes: a cleanup script that prints a marker and the sha256 of
/// its sibling survey file, and the survey file.
fn reviewed_payloads() -> Value {
    json!({
        "platform/playbooks/files/cleanup_backup_archives.py": CLEANUP_BYTES_B64,
        "platform/playbooks/files/survey_backup_storage.py": SURVEY_BYTES_B64,
    })
}

/// The helper block as one localhost run takes it: its tasks up to the point-of-use set_fact, then `tail`
/// in place of every task after that set_fact. The block's `always` is kept.
fn helper_block_with(play: &Value, tail: Vec<Value>) -> Value {
    let mut block = task(play, "Run the helpers from the reviewed bytes");
    let tasks = block["block"].as_array().expect("block").clone();
    let cut = tasks
        .iter()
        .position(|t| t["name"] == "Point the helper paths at the reviewed bytes")
        .expect("the point-of-use set_fact");
    let mut kept = tasks[..=cut].to_vec();
    kept.extend(tail);
    block["block"] = json!(kept);
    block
}

/// The helper directory a run printed on its `HELPER-DIR` line.
fn printed_helper_dir(out: &str) -> String {
    let rest = out
        .split("HELPER-DIR ")
        .nth(1)
        .unwrap_or_else(|| panic!("no HELPER-DIR line: {out}"));
    rest.chars()
        .take_while(|c| !c.is_whitespace() && *c != '"' && *c != '\\')
        .collect()
}

#[test]
fn every_helper_runs_isolated_from_the_reviewed_bytes() {
    // Arrange
    let play = cleanup_play();
    // The play has no vars of its own now; an absent key defines neither name.
    let vars = play.get("vars").cloned().unwrap_or_else(|| json!({}));
    let tasks = flatten(play["tasks"].as_array().expect("tasks"));

    // Assert: the play defines no helper path of its own; every helper call runs with -I; and the
    // point-of-use set_fact names the retained copies.
    assert!(
        vars.get("_survey").is_none() && vars.get("_cleanup").is_none(),
        "{vars}"
    );
    let calls: Vec<&Value> = tasks
        .iter()
        .filter(|t| {
            t["ansible.builtin.command"]["argv"]
                .as_array()
                .is_some_and(|argv| {
                    argv.iter().any(|a| {
                        a.as_str()
                            .is_some_and(|s| s == "{{ _survey }}" || s == "{{ _cleanup }}")
                    })
                })
        })
        .collect();
    assert!(calls.len() >= 5, "only {} helper calls", calls.len());
    for call in &calls {
        let argv = call["ansible.builtin.command"]["argv"]
            .as_array()
            .expect("argv");
        assert_eq!(argv[1].as_str(), Some("-I"), "{}", call["name"]);
    }
    let point = task(&play, "Point the helper paths at the reviewed bytes");
    assert_eq!(
        point["ansible.builtin.set_fact"]["_survey"].as_str(),
        Some("{{ _bc_tmp.path }}/survey_backup_storage.py")
    );
    assert_eq!(
        point["ansible.builtin.set_fact"]["_cleanup"].as_str(),
        Some("{{ _bc_tmp.path }}/cleanup_backup_archives.py")
    );
}

/// Runs the helper block as one localhost play with the reviewed payloads, in `tmp`. Returns the run and
/// the helper directory it printed, asserted to lie in `tmp`. The caller keeps `tmp` alive while it checks
/// that directory: dropping `tmp` deletes the whole tree, which would hide a directory the run left behind.
fn run_helper_block(tmp: &TempDir, block: Value) -> (Run, String) {
    let out = run_in(
        tmp.path(),
        vec![block],
        json!({"_reviewed_checkout_payloads": reviewed_payloads()}),
        None,
        false,
    );
    let dir = printed_helper_dir(&out.out);
    // The run's temporary directory is the one the test keeps, so a directory left there is seen.
    assert!(
        std::path::Path::new(&dir).starts_with(std::fs::canonicalize(tmp.path()).unwrap()),
        "{dir} is outside {}",
        tmp.path().display()
    );
    (out, dir)
}

/// A debug task that prints the helper directory on a `HELPER-DIR` line, for `printed_helper_dir`.
fn show_helper_dir() -> Value {
    json!({"name": "Show the helper directory", "ansible.builtin.debug": {"msg": "HELPER-DIR {{ _bc_tmp.path }}"}})
}

#[test]
fn the_helpers_run_from_the_retained_bytes_and_leave_no_directory() {
    // Arrange: the block's helper run and its output, then the block's always.
    let play = cleanup_play();
    let tail = vec![
        json!({"name": "Run the cleanup helper", "ansible.builtin.command": {"argv": ["python3", "-I", "{{ _cleanup }}"]}, "register": "_helper_run"}),
        show_helper_dir(),
        json!({"name": "Show the helper output", "ansible.builtin.debug": {"msg": "{{ _helper_run.stdout }}"}}),
    ];

    // Act
    let tmp = TempDir::new().unwrap();
    let (out, dir) = run_helper_block(&tmp, helper_block_with(&play, tail));

    // Assert: the run passes; the helper ran from the retained bytes and read its sibling; and the
    // directory the run made is gone.
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("retained-cleanup"), "{}", out.out);
    assert!(out.out.contains(SURVEY_SHA256), "{}", out.out);
    assert!(!std::path::Path::new(&dir).exists(), "{dir} remains");
}

#[test]
fn the_helper_directory_is_removed_when_a_later_task_fails() {
    // Arrange: the block's helper directory is printed, then a later task fails.
    let play = cleanup_play();
    let tail = vec![
        show_helper_dir(),
        json!({"name": "Fail later", "ansible.builtin.fail": {"msg": "a later task fails"}}),
    ];

    // Act
    let tmp = TempDir::new().unwrap();
    let (out, dir) = run_helper_block(&tmp, helper_block_with(&play, tail));

    // Assert: the run fails, and the directory it made is removed on that failure too.
    assert!(!out.ok, "{}", out.out);
    assert!(!std::path::Path::new(&dir).exists(), "{dir} remains");
}

#[test]
fn a_written_helper_that_differs_from_the_reviewed_bytes_is_refused() {
    // Arrange: the helper block, with one task after the two copies that appends a line to the written
    // cleanup helper, and a debug of the directory before the sha256 read.
    let play = cleanup_play();
    let mut block = helper_block_with(&play, vec![]);
    let tasks = block["block"].as_array_mut().expect("block");
    let read = tasks
        .iter()
        .position(|t| t["name"] == "Read the written helpers' sha256")
        .expect("the sha256 read");
    tasks.insert(
        read,
        json!({"name": "Append a line to the written cleanup helper", "ansible.builtin.lineinfile": {"path": "{{ _bc_tmp.path }}/cleanup_backup_archives.py", "line": "# changed after the guard"}}),
    );
    tasks.insert(read + 1, show_helper_dir());

    // Act
    let tmp = TempDir::new().unwrap();
    let (out, dir) = run_helper_block(&tmp, block);

    // Assert: the run fails at the sha256 assert, its message names the file, and the directory is gone.
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out
            .contains("TASK [Require the written helpers to be the reviewed bytes]"),
        "{}",
        out.out
    );
    assert!(
        out.out.contains(
            "The reviewed helper cleanup_backup_archives.py was not written as the reviewed bytes"
        ),
        "{}",
        out.out
    );
    assert!(!std::path::Path::new(&dir).exists(), "{dir} remains");
}
