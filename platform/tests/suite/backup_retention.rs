//! The backup-job retention helper, `platform/playbooks/files/backup_retention.py` (cli tier): the
//! operations `plan` makes to bring declared jobs to keep-last N and split a guest into its own job, its
//! refusals and confirm gate, the privileges `authorize` requires, the prune counts `preview` reports, and
//! the read-back `verify` makes after the writes.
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

fn job(id: &str, vmids: &str, keep: Value) -> Value {
    json!({"id": id, "type": "vzdump", "vmid": vmids, "prune-backups": keep, "storage": "backups",
           "schedule": "03:00", "enabled": 1, "mode": "snapshot"})
}

fn decl(own: Value) -> Value {
    json!({"default_keep_last": 3, "jobs": ["nightly"], "own_jobs": own})
}

fn own_db() -> Value {
    json!([{"id": "db-own", "vmid": 205, "keep_last": 8, "from": "nightly"}])
}

/// A dry-run plan payload: guests 101 and 205, one declared job `nightly` already at keep-last=3.
fn payload(declaration: Value, jobs: Value) -> Value {
    json!({"declaration": declaration, "jobs": jobs, "guests": [101, 205], "version": {"version": "9.0.0"},
           "confirm_apply": "", "check_mode": true})
}

fn converged_jobs() -> Value {
    let mut own = job("db-own", "205", json!("keep-last=8"));
    own["comment"] = json!("x");
    json!([job("nightly", "101", json!("keep-last=3")), own])
}

#[test]
fn a_converged_cluster_plans_no_operations_and_does_not_apply() {
    let out = ok("plan", &payload(decl(own_db()), converged_jobs()));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["apply"], json!(false));
    assert_eq!(out["needed"], json!([]));
    assert_eq!(out["version"], json!({"version": "9.0.0"}));
}

#[test]
fn a_changed_default_keep_puts_only_the_prune_setting() {
    let out = ok(
        "plan",
        &payload(
            decl(json!([])),
            json!([job("nightly", "101,205", json!("keep-last=7"))]),
        ),
    );
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "cluster/backup/nightly", "body": {"prune-backups": "keep-last=3"}}])
    );
    assert_eq!(out["previews"][0]["keep_last"], json!(3));
}

#[test]
fn an_absent_own_job_is_posted_then_removed_from_its_source() {
    let mut src = job("nightly", "101,205", json!("keep-last=3"));
    src["exclude-path"] = json!("/tmp");
    let out = ok("plan", &payload(decl(own_db()), json!([src])));
    let ops = out["operations"].as_array().unwrap();
    assert_eq!(ops.len(), 2);
    assert_eq!(ops[0]["method"], "POST");
    assert_eq!(
        ops[0]["body"],
        json!({"id": "db-own", "vmid": "205", "prune-backups": "keep-last=8",
               "comment": "Own job for guest 205, keep-last 8, split from nightly",
               "storage": "backups", "schedule": "03:00", "enabled": "1", "mode": "snapshot"})
    );
    assert_eq!(
        ops[1],
        json!({"method": "PUT", "path": "cluster/backup/nightly", "body": {"vmid": "101"}})
    );
    assert_eq!(out["not_copied"], json!({"db-own": ["exclude-path"]}));
}

#[test]
fn an_existing_own_job_whose_source_still_lists_the_guest_plans_only_the_removal() {
    let jobs = json!([
        job("nightly", "101,205", json!("keep-last=3")),
        job("db-own", "205", json!("keep-last=8"))
    ]);
    let out = ok("plan", &payload(decl(own_db()), jobs));
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "cluster/backup/nightly", "body": {"vmid": "101"}}])
    );
}

#[test]
fn an_existing_own_job_with_another_guest_list_is_refused() {
    let jobs = json!([
        job("nightly", "101", json!("keep-last=3")),
        job("db-own", "101,205", json!("keep-last=8"))
    ]);
    assert!(refusal("plan", &payload(decl(own_db()), jobs)).contains("Own job db-own exists"));
}

#[test]
fn a_source_selecting_by_all_pool_or_exclude_is_refused() {
    for (key, value) in [
        ("all", json!(1)),
        ("pool", json!("p")),
        ("exclude", json!("9")),
    ] {
        let mut src = job("nightly", "101,205", json!("keep-last=3"));
        src[key] = value;
        assert!(
            refusal("plan", &payload(decl(own_db()), json!([src])))
                .contains("not an explicit vmid list"),
            "{key}"
        );
    }
}

#[test]
fn a_guest_in_two_enabled_jobs_is_refused() {
    let jobs = json!([
        job("nightly", "101,205", json!("keep-last=3")),
        job("weekly", "205", json!("keep-last=2"))
    ]);
    assert!(
        refusal("plan", &payload(decl(own_db()), jobs))
            .contains("also backed up by enabled job weekly")
    );
}

#[test]
fn a_guest_not_in_the_cluster_is_refused() {
    let mut p = payload(
        decl(own_db()),
        json!([job("nightly", "101,205", json!("keep-last=3"))]),
    );
    p["guests"] = json!([101]);
    assert!(refusal("plan", &p).contains("not a guest of this cluster"));
}

#[test]
fn a_removal_that_empties_the_source_is_refused() {
    let own = json!([{"id": "db-own", "vmid": 205, "keep_last": 8, "from": "solo"}]);
    let jobs = json!([
        job("nightly", "101", json!("keep-last=3")),
        job("solo", "205", json!("keep-last=3"))
    ]);
    assert!(
        refusal("plan", &payload(decl(own), jobs)).contains("leave backup job solo with no guest")
    );
}

#[test]
fn a_missing_declared_job_is_refused() {
    assert!(
        refusal("plan", &payload(decl(json!([])), json!([])))
            .contains("Declared backup job nightly does not exist")
    );
}

#[test]
fn a_malformed_declaration_is_refused_naming_its_field() {
    let cases = [
        (
            json!({"default_keep_last": 0, "jobs": [], "own_jobs": []}),
            "default_keep_last",
        ),
        (
            json!({"default_keep_last": 3, "jobs": ["bad id"], "own_jobs": []}),
            "jobs entry",
        ),
        (
            decl(json!([{"id": "x", "vmid": 99, "keep_last": 1, "from": "nightly"}])),
            "own_jobs vmid",
        ),
        (
            decl(json!([{"id": "nightly", "vmid": 205, "keep_last": 1, "from": "a"}])),
            "both in jobs and in own_jobs",
        ),
    ];
    for (d, field) in cases {
        assert!(
            refusal("plan", &payload(d, json!([]))).contains(field),
            "{field}"
        );
    }
}

#[test]
fn a_real_run_with_a_mismatched_confirm_is_refused() {
    let mut p = payload(
        decl(json!([])),
        json!([job("nightly", "101", json!("keep-last=7"))]),
    );
    p["check_mode"] = json!(false);
    p["confirm_apply"] = json!("nope");
    assert!(refusal("plan", &p).contains("confirm_apply does not match"));
}

#[test]
fn a_check_mode_run_prints_the_sha_and_a_matching_real_run_applies() {
    let mut p = payload(
        decl(json!([])),
        json!([job("nightly", "101", json!("keep-last=7"))]),
    );
    let dry = ok("plan", &p);
    assert_eq!(dry["apply"], json!(false));
    p["check_mode"] = json!(false);
    p["confirm_apply"] = dry["sha256"].clone();
    assert_eq!(ok("plan", &p)["apply"], json!(true));
}

#[test]
fn prune_settings_in_object_and_string_form_both_parse() {
    for keep in [json!({"keep-last": 3}), json!("keep-last=3")] {
        let out = ok(
            "plan",
            &payload(decl(json!([])), json!([job("nightly", "101", keep)])),
        );
        assert_eq!(out["operations"], json!([]));
    }
}

#[test]
fn needed_names_sys_modify_and_each_written_storage() {
    let out = ok(
        "plan",
        &payload(
            decl(json!([])),
            json!([job("nightly", "101", json!("keep-last=7"))]),
        ),
    );
    assert_eq!(
        out["needed"],
        json!([
            ["Sys.Modify", "/"],
            ["Datastore.Allocate", "/storage/backups"]
        ])
    );
}

#[test]
fn an_undeclared_job_is_untouched_and_listed() {
    let jobs = json!([
        job("nightly", "101", json!("keep-last=3")),
        job("other", "205", json!("keep-last=99"))
    ]);
    let out = ok("plan", &payload(decl(json!([])), jobs));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["unchanged"], json!(["other"]));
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
    json!([{"job": "db-own", "storage": "backups", "keep_last": 8, "vmids": [205]}])
}

#[test]
fn preview_counts_only_the_jobs_guests_rows() {
    let rows = json!([{"vmid": 205, "mark": "remove"}, {"vmid": 205, "mark": "keep"},
                      {"vmid": 101, "mark": "remove"}]);
    let p = json!({"previews": previews(), "prune_reads": [{"item": "db-own", "status": 200, "json": {"data": rows}}]});
    assert_eq!(
        ok("preview", &p)["previews"],
        json!([{"job": "db-own", "keep_last": 8, "remove": 1, "keep": 1}])
    );
}

#[test]
fn preview_refuses_a_read_that_did_not_answer_200() {
    let p = json!({"previews": previews(), "prune_reads": [{"item": "db-own", "status": 500, "json": null}]});
    assert!(refusal("preview", &p).contains("Proxmox answered 500"));
}

#[test]
fn verify_passes_a_converged_cluster() {
    let out = ok(
        "verify",
        &json!({"declaration": decl(own_db()), "jobs": converged_jobs()}),
    );
    assert_eq!(out["verified"], json!({"jobs": 1, "own_jobs": 1}));
}

#[test]
fn verify_refuses_each_unconverged_state() {
    let cases = [
        (
            json!([
                job("nightly", "101", json!("keep-last=4")),
                job("db-own", "205", json!("keep-last=8"))
            ]),
            "keep exactly keep-last=3",
        ),
        (
            json!([job("nightly", "101", json!("keep-last=3"))]),
            "Own job db-own is not",
        ),
        (
            json!([
                job("nightly", "101", json!("keep-last=3")),
                job("db-own", "205", json!("keep-last=2"))
            ]),
            "Own job db-own does not keep",
        ),
        (
            json!([
                job("nightly", "101,205", json!("keep-last=3")),
                job("db-own", "205", json!("keep-last=8"))
            ]),
            "still lists guest 205",
        ),
        (
            json!([
                job("nightly", "101", json!("keep-last=3")),
                job("db-own", "205", json!("keep-last=8")),
                job("weekly", "205", json!("keep-last=1"))
            ]),
            "not by own job db-own alone",
        ),
    ];
    for (jobs, text) in cases {
        assert!(
            refusal(
                "verify",
                &json!({"declaration": decl(own_db()), "jobs": jobs})
            )
            .contains(text),
            "{text}"
        );
    }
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
