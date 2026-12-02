//! The backup-job retention helper, `platform/playbooks/files/backup_retention.py` (cli tier): the
//! operations `plan` makes to hold every declared job to its full declaration (schedule, storage, guests,
//! keep-last, node, remove, notification-mode, enabled) in their four-group order, its refusals (unseen
//! guests, dropped guests, double backups, pinned jobs) and confirm gate, the privileges `authorize`
//! requires, the prune counts `preview` reports, and the read-back `verify` makes after the writes.
//!
//! Each test runs the helper on a hand-written payload with the shape the playbook sends, and every guard
//! test uses a payload where that guard alone decides the outcome.

use agent_cloud_tests::process::scrubbed;
use agent_cloud_tests::repo;
use serde_json::{Value, json};
use tempfile::TempDir;

const HELPER: &str = "platform/playbooks/files/backup_retention.py";

fn run(mode: &str, payload: &Value) -> (bool, Value) {
    let home = TempDir::new().expect("a temporary home");
    let script = repo::path(HELPER);
    let out = scrubbed("python3", home.path())
        .args(["-I", script.to_str().expect("utf-8 path"), mode])
        .write_stdin(payload.to_string())
        .assert()
        .get_output()
        .clone();
    let stdout: Value = serde_json::from_slice(&out.stdout).expect("JSON stdout");
    (out.status.success(), stdout)
}

fn ok(mode: &str, payload: &Value) -> Value {
    let (success, out) = run(mode, payload);
    assert!(success, "{out}");
    out
}

fn refusal(mode: &str, payload: &Value) -> String {
    let (success, out) = run(mode, payload);
    assert!(!success, "expected a refusal: {out}");
    out["refusal"].as_str().expect("refusal text").to_string()
}

const J1: &str = "backup-aaaa0001";
const J2: &str = "backup-aaaa0002";
const J3: &str = "backup-aaaa0003";
const J4: &str = "backup-aaaa0004";

/// A live vzdump job holding every managed value the declaration below gives it.
fn job(id: &str, vmids: &str, keep: Value) -> Value {
    json!({"id": id, "type": "vzdump", "vmid": vmids, "prune-backups": keep, "storage": "backups",
           "schedule": "mon 00:00", "enabled": 1, "mode": "snapshot", "remove": 1,
           "notification-mode": "notification-system"})
}

fn entry(id: &str, vmids: Value) -> Value {
    json!({"id": id, "schedule": "mon 00:00", "vmids": vmids})
}

fn decl(jobs: Value) -> Value {
    json!({"storage": "backups", "keep_last": 3, "copy_from": J1, "jobs": jobs, "not_backed_up": [],
           "disable": []})
}

/// The usual declaration: J1 backs up guests 101 and 102.
fn decl1() -> Value {
    decl(json!([entry(J1, json!([101, 102]))]))
}

/// A dry-run plan payload: guests 101 and 102 on n1, 205 on n2, both nodes online.
fn payload(declaration: Value, jobs: Value) -> Value {
    json!({"declaration": declaration, "jobs": jobs,
           "guests": [{"vmid": 101, "node": "n1"}, {"vmid": 102, "node": "n1"}, {"vmid": 205, "node": "n2"}],
           "nodes": ["n1", "n2"], "version": {"version": "9.0.0"}, "confirm_apply": "", "check_mode": true})
}

fn converged_jobs() -> Value {
    json!([job(J1, "101,102", json!("keep-last=3"))])
}

#[test]
fn a_converged_cluster_plans_no_operations_and_reports_the_guests_nodes() {
    let out = ok("plan", &payload(decl1(), converged_jobs()));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["apply"], json!(false));
    assert_eq!(out["needed"], json!([]));
    assert_eq!(out["nodes"], json!({J1: ["n1"]}));
    assert_eq!(out["dropped_gone"], json!([]));
    assert_eq!(out["version"], json!({"version": "9.0.0"}));
}

#[test]
fn a_changed_keep_puts_only_the_prune_setting_and_previews_it() {
    let out = ok(
        "plan",
        &payload(decl1(), json!([job(J1, "101,102", json!("keep-last=7"))])),
    );
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": format!("cluster/backup/{J1}"),
                "body": {"prune-backups": "keep-last=3"}}])
    );
    assert_eq!(
        out["previews"],
        json!([{"job": J1, "storage": "backups", "keep_last": 3, "vmids": [101, 102]}])
    );
}

#[test]
fn a_job_keep_last_overrides_the_default() {
    let mut e = entry(J1, json!([101, 102]));
    e["keep_last"] = json!(9);
    let out = ok("plan", &payload(decl(json!([e])), converged_jobs()));
    assert_eq!(
        out["operations"][0]["body"],
        json!({"prune-backups": "keep-last=9"})
    );
}

#[test]
fn every_other_managed_key_that_differs_is_put() {
    let mut live = job(J1, "102,101", json!("keep-last=3"));
    let o = live.as_object_mut().unwrap();
    o.remove("remove");
    o.insert("notification-mode".into(), json!("auto"));
    o.insert("enabled".into(), json!(0));
    o.insert("schedule".into(), json!("tue 00:00"));
    o.insert("storage".into(), json!("other"));
    o.insert("mailto".into(), json!("kept"));
    let out = ok("plan", &payload(decl1(), json!([live])));
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": format!("cluster/backup/{J1}"),
                "body": {"remove": "1", "notification-mode": "notification-system", "enabled": "1",
                         "schedule": "mon 00:00", "storage": "backups"}}])
    );
}

#[test]
fn a_declared_node_is_set_and_an_undeclared_live_node_is_deleted() {
    let mut e = entry(J1, json!([101, 102]));
    e["node"] = json!("n1");
    let out = ok("plan", &payload(decl(json!([e])), converged_jobs()));
    assert_eq!(out["operations"][0]["body"], json!({"node": "n1"}));

    let mut live = job(J1, "101,102", json!("keep-last=3"));
    live["node"] = json!("n1");
    let out = ok("plan", &payload(decl1(), json!([live])));
    assert_eq!(out["operations"][0]["body"], json!({"delete": "node"}));
}

#[test]
fn a_pinned_job_is_refused_on_an_offline_node_or_a_guest_living_elsewhere() {
    let mut e = entry(J1, json!([101, 102]));
    e["node"] = json!("n9");
    assert!(
        refusal("plan", &payload(decl(json!([e])), converged_jobs()))
            .contains("pinned to node n9, which is not an online node")
    );
    let mut e = entry(J1, json!([101, 205]));
    e["node"] = json!("n1");
    let text = refusal(
        "plan",
        &payload(
            decl(json!([e])),
            json!([job(J1, "101,205", json!("keep-last=3"))]),
        ),
    );
    assert!(
        text.contains(&format!(
            "Job {J1} is pinned to node n1, but guest 205 lives on node n2"
        )),
        "{text}"
    );
}

#[test]
fn an_absent_job_is_posted_with_its_managed_keys_and_copy_from_keys() {
    let mut src = job(J1, "101,102", json!("keep-last=3"));
    src["exclude-path"] = json!("/tmp");
    src["compress"] = json!("zstd");
    src["mailto"] = json!("someone@example.invalid");
    src["schedule"] = json!("tue 00:00");
    // The job list returns fleecing as an object; POST takes it as a property string.
    src["fleecing"] = json!({"enabled": 1, "storage": "local"});
    let mut e1 = entry(J1, json!([101, 102]));
    e1["schedule"] = json!("tue 00:00");
    let d = decl(json!([e1, entry(J2, json!([205]))]));
    let out = ok("plan", &payload(d, json!([src])));
    assert_eq!(
        out["operations"],
        json!([{"method": "POST", "path": "cluster/backup",
                "body": {"id": J2, "vmid": "205", "prune-backups": "keep-last=3", "storage": "backups",
                         "schedule": "mon 00:00", "enabled": "1", "remove": "1",
                         "notification-mode": "notification-system", "mode": "snapshot", "compress": "zstd",
                         "fleecing": "enabled=1,storage=local"}}])
    );
    // notification-system ignores mailto, so the address stays out of the body and is named instead.
    assert_eq!(out["not_copied"], json!({J2: ["exclude-path", "mailto"]}));
    assert_eq!(out["nodes"][J2], json!(["n2"]));
    assert_eq!(
        out["placement"],
        json!({"101": "n1", "102": "n1", "205": "n2"})
    );
}

#[test]
fn copy_from_is_required_and_checked_only_when_a_post_is_planned() {
    let mut d = decl1();
    d.as_object_mut().unwrap().remove("copy_from");
    assert_eq!(
        ok("plan", &payload(d.clone(), converged_jobs()))["operations"],
        json!([])
    );
    let mut d = decl(json!([
        entry(J1, json!([101, 102])),
        entry(J2, json!([205]))
    ]));
    d.as_object_mut().unwrap().remove("copy_from");
    assert!(
        refusal("plan", &payload(d, converged_jobs()))
            .contains("copy_from names no existing backup job")
    );
    let two = decl(json!([
        entry(J1, json!([101, 102])),
        entry(J2, json!([205]))
    ]));
    let mut root = job(J1, "101,102", json!("keep-last=3"));
    root["dumpdir"] = json!("/x");
    assert!(
        refusal("plan", &payload(two.clone(), json!([root]))).contains("which only root may set")
    );
    let mut other = job(J1, "101,102", json!("keep-last=3"));
    other["type"] = json!("other");
    let mut d = two;
    d["jobs"] = json!([entry(J2, json!([205]))]);
    d["not_backed_up"] = json!([101, 102]);
    assert!(refusal("plan", &payload(d, json!([other]))).contains("is not a vzdump job"));
}

/// J1 loses 102 to a new J2, J3 gains 205, and J4 is disabled with its guest in not_backed_up.
#[test]
fn operations_run_posts_then_adding_puts_then_removing_puts_then_disables() {
    let mut d = decl(json!([
        entry(J1, json!([101])),
        entry(J3, json!([205, 206])),
        entry(J2, json!([102]))
    ]));
    d["not_backed_up"] = json!([207]);
    d["disable"] = json!([J4]);
    let jobs = json!([
        job(J1, "101,102", json!("keep-last=3")),
        job(J3, "205", json!("keep-last=3")),
        job(J4, "207", json!("keep-last=3"))
    ]);
    let mut p = payload(d, jobs);
    p["guests"] = json!([{"vmid": 101, "node": "n1"}, {"vmid": 102, "node": "n1"},
                         {"vmid": 205, "node": "n2"}, {"vmid": 206, "node": "n2"},
                         {"vmid": 207, "node": "n2"}]);
    let out = ok("plan", &p);
    let ops: Vec<String> = out["operations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|o| format!("{} {} {}", o["method"], o["path"], o["body"]["vmid"]))
        .collect();
    assert_eq!(
        ops,
        [
            "\"POST\" \"cluster/backup\" \"102\"".to_string(),
            format!("\"PUT\" \"cluster/backup/{J3}\" \"205,206\""),
            format!("\"PUT\" \"cluster/backup/{J1}\" \"101\""),
            format!("\"PUT\" \"cluster/backup/{J4}\" null"),
        ]
    );
    assert_eq!(out["operations"][3]["body"], json!({"enabled": "0"}));
}

/// J3 gains 102 from J1 and loses 205: a job that gains any guest writes before one that only loses guests,
/// whatever the declaration order, so an interrupted run leaves 102 in two jobs, not in neither.
#[test]
fn a_job_that_gains_and_loses_guests_writes_before_a_job_that_only_loses_them() {
    let mut d = decl(json!([entry(J1, json!([101])), entry(J3, json!([102]))]));
    d["not_backed_up"] = json!([205]);
    let jobs = json!([
        job(J1, "101,102", json!("keep-last=3")),
        job(J3, "205", json!("keep-last=3"))
    ]);
    let mut p = payload(d, jobs);
    p["guests"] = json!([{"vmid": 101, "node": "n1"}, {"vmid": 102, "node": "n1"},
                         {"vmid": 205, "node": "n2"}]);
    let out = ok("plan", &p);
    let paths: Vec<&str> = out["operations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|o| o["path"].as_str().unwrap())
        .collect();
    assert_eq!(
        paths,
        [
            format!("cluster/backup/{J3}"),
            format!("cluster/backup/{J1}")
        ]
    );
}

#[test]
fn a_declared_guest_this_token_cannot_see_is_refused() {
    let mut p = payload(decl1(), converged_jobs());
    p["guests"] = json!([{"vmid": 101, "node": "n1"}]);
    assert!(refusal("plan", &p).contains(
        "guest 102, which is not a guest this token can see: gone, or the token lacks VM.Audit on /vms/102"
    ));
}

#[test]
fn a_guest_declared_twice_or_also_not_backed_up_is_refused() {
    let d = decl(json!([
        entry(J1, json!([101, 102])),
        entry(J2, json!([102]))
    ]));
    assert!(
        refusal("plan", &payload(d, converged_jobs()))
            .contains(&format!("Guest 102 is declared in jobs {J1} and {J2}"))
    );
    let mut d = decl1();
    d["not_backed_up"] = json!([102]);
    assert!(
        refusal("plan", &payload(d, converged_jobs()))
            .contains(&format!("declared in job {J1} and in not_backed_up"))
    );
}

#[test]
fn a_not_backed_up_guest_this_token_cannot_see_is_refused() {
    let mut d = decl1();
    d["not_backed_up"] = json!([999]);
    assert!(
        refusal("plan", &payload(d, converged_jobs()))
            .contains("not_backed_up names guest 999, which is not a guest this token can see")
    );
}

#[test]
fn a_visible_guest_dropped_from_every_job_is_refused_unless_not_backed_up() {
    let jobs = json!([job(J1, "101,102,205", json!("keep-last=3"))]);
    assert!(
        refusal("plan", &payload(decl1(), jobs.clone()))
            .contains("Guest 205 would end in no enabled backup job")
    );
    // Every stranded guest is named in the one refusal.
    let mut d = decl(json!([entry(J1, json!([101]))]));
    d["not_backed_up"] = json!([]);
    assert!(
        refusal("plan", &payload(d, jobs.clone()))
            .contains("Guests 102, 205 would end in no enabled backup job")
    );
    let mut d = decl1();
    d["not_backed_up"] = json!([205]);
    let out = ok("plan", &payload(d, jobs));
    assert_eq!(out["operations"][0]["body"], json!({"vmid": "101,102"}));
    assert_eq!(out["dropped_gone"], json!([]));
    // 205 is in no declared job but a live job lists it, so its node is still reported.
    assert_eq!(
        out["placement"],
        json!({"101": "n1", "102": "n1", "205": "n2"})
    );
}

#[test]
fn a_dropped_guest_this_token_cannot_see_needs_vm_audit_on_it() {
    let out = ok(
        "plan",
        &payload(
            decl1(),
            json!([job(J1, "101,102,999", json!("keep-last=3"))]),
        ),
    );
    assert_eq!(out["dropped_gone"], json!([999]));
    assert_eq!(
        out["needed"],
        json!([
            ["Sys.Modify", "/"],
            ["Datastore.Allocate", "/storage/backups"],
            ["VM.Audit", "/vms/999"]
        ])
    );
}

#[test]
fn a_guest_an_undeclared_job_still_holds_is_not_dropped() {
    let jobs = json!([
        job(J1, "101,102,205", json!("keep-last=3")),
        job(J4, "205", json!("keep-last=3"))
    ]);
    let out = ok("plan", &payload(decl1(), jobs));
    assert_eq!(out["unchanged"], json!([J4]));
}

#[test]
fn a_declared_guest_an_undeclared_enabled_job_also_holds_is_refused() {
    let jobs = json!([
        job(J1, "101,102", json!("keep-last=3")),
        job(J4, "102", json!("keep-last=2"))
    ]);
    assert!(
        refusal("plan", &payload(decl1(), jobs))
            .contains(&format!("also backed up by enabled job {J4}"))
    );
    let mut pool = job(J4, "", json!("keep-last=2"));
    pool["pool"] = json!("p");
    assert!(
        refusal(
            "plan",
            &payload(
                decl1(),
                json!([job(J1, "101,102", json!("keep-last=3")), pool])
            )
        )
        .contains(&format!("Enabled pool job {J4} may back up guest"))
    );
}

#[test]
fn a_declared_job_that_is_not_vzdump_is_refused() {
    let mut live = job(J1, "101,102", json!("keep-last=3"));
    live["type"] = json!("other");
    assert!(
        refusal("plan", &payload(decl1(), json!([live])))
            .contains(&format!("Declared backup job {J1} is not a vzdump job"))
    );
}

#[test]
fn a_declared_job_selecting_by_all_pool_or_exclude_is_refused() {
    for (key, value) in [
        ("all", json!(1)),
        ("pool", json!("p")),
        ("exclude", json!("9")),
    ] {
        let mut live = job(J1, "101,102", json!("keep-last=3"));
        live[key] = value;
        assert!(
            refusal("plan", &payload(decl1(), json!([live])))
                .contains("selects guests by all, pool or exclude"),
            "{key}"
        );
    }
}

#[test]
fn a_disable_job_is_checked_and_put_only_while_enabled() {
    let mut d = decl1();
    d["disable"] = json!([J4]);
    assert!(
        refusal("plan", &payload(d.clone(), converged_jobs()))
            .contains(&format!("Backup job {J4} to disable does not exist"))
    );
    let mut other = job(J4, "", json!("keep-last=3"));
    other["type"] = json!("other");
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), other]);
    assert!(
        refusal("plan", &payload(d.clone(), jobs))
            .contains(&format!("Backup job {J4} to disable is not a vzdump job"))
    );
    let mut off = job(J4, "101", json!("keep-last=3"));
    off["enabled"] = json!(0);
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), off]);
    assert_eq!(ok("plan", &payload(d, jobs))["operations"], json!([]));
}

#[test]
fn disabling_a_job_that_selects_by_all_or_pool_counts_the_guests_it_holds() {
    let mut d = decl1();
    d["disable"] = json!([J4]);
    let mut all = job(J4, "", json!("keep-last=3"));
    all["all"] = json!(1);
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), all.clone()]);
    // Guest 205 is held only by the all job, so disabling it would leave 205 with no backup.
    assert!(
        refusal("plan", &payload(d.clone(), jobs))
            .contains("Guest 205 would end in no enabled backup job")
    );
    // An exclude takes the guest out of what the all job holds today, so nothing is stranded.
    all["exclude"] = json!("205");
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), all]);
    assert_eq!(
        ok("plan", &payload(d.clone(), jobs))["operations"],
        json!([{"method": "PUT", "path": format!("cluster/backup/{J4}"), "body": {"enabled": "0"}}])
    );
    // A pool job's members are not read, so the guests it holds are unknown and it is refused.
    let mut pool = job(J4, "", json!("keep-last=3"));
    pool["pool"] = json!("p1");
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), pool]);
    assert!(
        refusal("plan", &payload(d, jobs))
            .contains(&format!("Backup job {J4} to disable selects pool p1"))
    );
}

#[test]
fn an_undeclared_pinned_job_does_not_hold_a_guest_on_another_node() {
    let d = decl(json!([entry(J1, json!([101]))]));
    // Guest 102 lives on n1; vzdump skips it in a job pinned to n2, so dropping it from J1 strands it.
    let mut pinned = job(J3, "102", json!("keep-last=3"));
    pinned["node"] = json!("n2");
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), pinned.clone()]);
    assert!(
        refusal("plan", &payload(d.clone(), jobs))
            .contains("Guest 102 would end in no enabled backup job")
    );
    pinned["node"] = json!("n1");
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), pinned]);
    assert_eq!(
        ok("plan", &payload(d, jobs))["operations"],
        json!([{"method": "PUT", "path": format!("cluster/backup/{J1}"), "body": {"vmid": "101"}}])
    );
}

#[test]
fn a_missing_declared_job_with_a_copy_from_is_posted() {
    let d = decl(json!([
        entry(J1, json!([101, 102])),
        entry(J2, json!([205]))
    ]));
    let out = ok("plan", &payload(d, converged_jobs()));
    assert_eq!(out["operations"][0]["method"], "POST");
    assert_eq!(out["report"][0]["id"], J2);
}

#[test]
fn a_malformed_declaration_is_refused_naming_its_field() {
    let mut extra = decl1();
    extra["own_jobs"] = json!([]);
    let mut node = entry(J1, json!([101]));
    node["node"] = json!("bad node");
    let mut keys = entry(J1, json!([101]));
    keys["from"] = json!(J2);
    let mut schedule = entry(J1, json!([101]));
    schedule["schedule"] = json!("mon\n00:00");
    let mut keep = entry(J1, json!([101]));
    keep["keep_last"] = json!(0);
    let with = |key: &str, value: Value| {
        let mut d = decl1();
        d[key] = value;
        d
    };
    let cases = [
        (extra, "must have exactly the keys storage, keep_last"),
        (
            json!({"storage": "bad id", "keep_last": 3, "jobs": [], "not_backed_up": [], "disable": []}),
            "storage is not a Proxmox name",
        ),
        (
            json!({"storage": "backups", "keep_last": 0, "jobs": [], "not_backed_up": [], "disable": []}),
            "keep_last must be an integer of at least 1",
        ),
        (decl(json!([entry("bad id", json!([101]))])), "jobs id"),
        (decl(json!([entry(J1, json!([]))])), "non-empty list"),
        (decl(json!([entry(J1, json!([99]))])), "vmids entry"),
        (decl(json!([node])), "node is not a Proxmox name"),
        (decl(json!([keys])), "Each jobs entry must have exactly"),
        (
            decl(json!([entry(J1, json!([101])), entry(J1, json!([102]))])),
            "lists a job id twice",
        ),
        (
            json!({"storage": "backups", "keep_last": 3, "jobs": [entry(J1, json!([101]))],
                   "not_backed_up": [], "disable": [J1]}),
            "both in jobs and in disable",
        ),
        (decl(json!([schedule])), "schedule must be one line of text"),
        (
            decl(json!([keep])),
            "keep_last must be an integer of at least 1",
        ),
        (
            decl(json!([entry(J1, json!([101, 101]))])),
            "vmids lists a guest twice",
        ),
        (
            with("not_backed_up", json!([205, 205])),
            "not_backed_up lists a guest twice",
        ),
        (
            with("copy_from", json!("bad id")),
            "copy_from is not a backup job id",
        ),
        (with("jobs", json!({})), "jobs must be a list"),
        (
            with("disable", json!(J4)),
            "disable must be a list of job ids",
        ),
        (
            with("disable", json!(["bad id"])),
            "disable entry is not a backup job id",
        ),
        (
            with("disable", json!([J4, J4])),
            "disable lists a job id twice",
        ),
    ];
    for (d, field) in cases {
        let text = refusal("plan", &payload(d, json!([])));
        assert!(text.contains(field), "{field}: {text}");
    }
}

#[test]
fn a_real_run_with_a_mismatched_confirm_is_refused() {
    let mut p = payload(decl1(), json!([job(J1, "101,102", json!("keep-last=7"))]));
    p["check_mode"] = json!(false);
    p["confirm_apply"] = json!("nope");
    assert!(refusal("plan", &p).contains("confirm_apply does not match"));
}

#[test]
fn a_check_mode_run_prints_the_sha_and_a_matching_real_run_applies() {
    let mut p = payload(decl1(), json!([job(J1, "101,102", json!("keep-last=7"))]));
    let dry = ok("plan", &p);
    assert_eq!(dry["apply"], json!(false));
    p["check_mode"] = json!(false);
    p["confirm_apply"] = dry["sha256"].clone();
    assert_eq!(ok("plan", &p)["apply"], json!(true));
}

#[test]
fn prune_settings_in_object_and_string_form_both_parse() {
    for keep in [json!({"keep-last": 3}), json!("keep-last=3")] {
        let out = ok("plan", &payload(decl1(), json!([job(J1, "101,102", keep)])));
        assert_eq!(out["operations"], json!([]));
    }
}

#[test]
fn needed_names_sys_modify_and_each_old_new_and_disabled_storage() {
    let mut live = job(J1, "101,102", json!("keep-last=3"));
    live.as_object_mut().unwrap().remove("storage");
    let mut off = job(J4, "205", json!("keep-last=3"));
    off["storage"] = json!("retired");
    let mut d = decl1();
    d["disable"] = json!([J4]);
    d["not_backed_up"] = json!([205]);
    let out = ok("plan", &payload(d, json!([live, off])));
    assert_eq!(
        out["needed"],
        json!([
            ["Sys.Modify", "/"],
            ["Datastore.Allocate", "/storage/backups"],
            ["Datastore.Allocate", "/storage/local"],
            ["Datastore.Allocate", "/storage/retired"]
        ])
    );
}

#[test]
fn an_undeclared_job_is_untouched_and_listed() {
    let jobs = json!([
        job(J1, "101,102", json!("keep-last=3")),
        job(J4, "205", json!("keep-last=99"))
    ]);
    let out = ok("plan", &payload(decl1(), jobs));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["unchanged"], json!([J4]));
}

fn perms(path: &str, privs: Value) -> Value {
    json!({"item": path, "status": 200, "json": {"data": {path: privs}}})
}

#[test]
fn authorize_names_a_missing_privilege_and_holds_one_whose_flag_is_zero() {
    let needed = json!([
        ["Sys.Modify", "/"],
        ["Datastore.Allocate", "/storage/backups"]
    ]);
    let held = json!({"needed": needed, "permission_reads": [perms("/", json!({"Sys.Modify": 0})),
        perms("/storage/backups", json!({"Datastore.Allocate": 1}))]});
    assert_eq!(ok("authorize", &held)["authorized"], json!(2));
    let short = json!({"needed": needed, "permission_reads": [perms("/", json!({})),
        perms("/storage/backups", json!({"Datastore.Allocate": 1}))]});
    assert!(refusal("authorize", &short).contains("missing Sys.Modify on /."));
}

fn previews() -> Value {
    json!([{"job": J2, "storage": "backups", "keep_last": 8, "vmids": [205]}])
}

#[test]
fn preview_counts_only_the_jobs_guests_rows() {
    let rows = json!([{"vmid": 205, "mark": "remove"}, {"vmid": 205, "mark": "keep"},
                      {"vmid": 101, "mark": "remove"}]);
    let p = json!({"previews": previews(), "prune_reads": [{"item": J2, "status": 200, "json": {"data": rows}}]});
    assert_eq!(
        ok("preview", &p)["previews"],
        json!([{"job": J2, "keep_last": 8, "remove": 1, "keep": 1}])
    );
}

#[test]
fn preview_refuses_a_read_that_did_not_answer_200() {
    let p =
        json!({"previews": previews(), "prune_reads": [{"item": J2, "status": 500, "json": null}]});
    assert!(refusal("preview", &p).contains("Proxmox answered 500"));
}

#[test]
fn verify_passes_a_converged_cluster() {
    let mut d = decl1();
    d["disable"] = json!([J4]);
    let mut off = job(J4, "205", json!("keep-last=3"));
    off["enabled"] = json!(0);
    let jobs = json!([job(J1, "101,102", json!("keep-last=3")), off]);
    let out = ok("verify", &json!({"declaration": d, "jobs": jobs}));
    assert_eq!(out["verified"], json!({"jobs": 1, "disabled": 1}));
}

#[test]
fn verify_refuses_each_unconverged_state() {
    let with = |key: &str, value: Value| {
        let mut j = job(J1, "101,102", json!("keep-last=3"));
        j[key] = value;
        json!([j])
    };
    let cases = [
        (json!([]), "is not a vzdump job of an explicit vmid list"),
        (
            with("prune-backups", json!("keep-last=4")),
            "does not hold its declared prune-backups",
        ),
        (
            with("remove", json!(0)),
            "does not hold its declared remove",
        ),
        (
            with("notification-mode", json!("auto")),
            "declared notification-mode",
        ),
        (with("enabled", json!(0)), "declared enabled"),
        (with("vmid", json!("101")), "declared vmid"),
        (with("schedule", json!("tue 00:00")), "declared schedule"),
        (with("storage", json!("other")), "declared storage"),
        (with("node", json!("n1")), "declared node"),
        (
            json!([
                job(J1, "101,102", json!("keep-last=3")),
                job(J4, "102", json!("keep-last=1"))
            ]),
            &*format!("not by job {J1} alone"),
        ),
    ];
    for (jobs, text) in cases {
        let got = refusal("verify", &json!({"declaration": decl1(), "jobs": jobs}));
        assert!(got.contains(text), "{text}: {got}");
    }
    let mut d = decl1();
    d["disable"] = json!([J4]);
    let jobs = json!([
        job(J1, "101,102", json!("keep-last=3")),
        job(J4, "205", json!("keep-last=3"))
    ]);
    assert!(
        refusal("verify", &json!({"declaration": d, "jobs": jobs})).contains(&format!(
            "Backup job {J4} to disable does not exist or is still enabled"
        ))
    );
}

/// The cleanup helper's archive digest, which `digest` now computes, is the value origin/dev 4f9d93fd gave.
#[test]
fn the_cleanup_digest_of_a_fixed_list_is_unchanged_by_the_refactor() {
    let home = TempDir::new().expect("a temporary home");
    let helper = repo::path("platform/playbooks/files/cleanup_backup_archives.py");
    let program = r#"
import sys, types, pathlib
p = pathlib.Path(sys.argv[1])
m = types.ModuleType("c"); m.__file__ = str(p)
exec(compile(p.read_bytes(), str(p), "exec"), m.__dict__)
vols = [{"volid": "vm_backups:backup/vzdump-qemu-205-2026_09_22-03_00_01.vma.zst", "storage": "vm_backups", "node": "pve1", "size": 1024, "ctime": 1790000000},
        {"volid": "local:backup/vzdump-lxc-501-2026_09_23-03_00_01.tar.zst", "storage": "local", "node": "pve2", "size": 2048, "ctime": 1790086400}]
print(m._sha(vols, {"vm_backups"}))
"#;
    let out = scrubbed("python3", home.path())
        .args(["-I", "-c", program, helper.to_str().expect("utf-8 path")])
        .assert()
        .success()
        .get_output()
        .clone();
    assert_eq!(
        String::from_utf8(out.stdout).unwrap().trim(),
        "cb596b777ea921c7b89ba02658bbcf3a5b9db4db4fbd7f22d0aefdeda809b145"
    );
}
