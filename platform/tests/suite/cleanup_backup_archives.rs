//! The backup-archive cleanup's helper, `platform/playbooks/files/cleanup_backup_archives.py` (cli tier):
//! which archives `list` selects (gone guests and declared pairs only), its refusals, the sha256 confirm
//! gate, the permission check `authorize` makes before any delete, and the read-back `verify` makes after.
//!
//! Each test runs the helper on a hand-written payload with the shape the playbook sends, and every
//! guard test uses a payload where that guard alone decides the outcome.

use agent_cloud_tests::process::scrubbed;
use agent_cloud_tests::repo;
use serde_json::{Value, json};
use tempfile::TempDir;

const HELPER: &str = "platform/playbooks/files/cleanup_backup_archives.py";
const GIB: i64 = 1_073_741_824;

/// Runs the helper in `mode` on `payload`; returns (exit 0, raw stdout).
fn spawn(mode: &str, payload: &Value) -> (bool, Vec<u8>) {
    let home = TempDir::new().expect("a temporary home");
    let script = repo::path(HELPER);
    let out = scrubbed("python3", home.path())
        .args(["-I", script.to_str().expect("utf-8 path"), mode])
        .write_stdin(payload.to_string())
        .assert()
        .get_output()
        .clone();
    (out.status.success(), out.stdout)
}

/// Runs the helper in `mode` on `payload`; returns (exit 0, parsed stdout).
fn run(mode: &str, payload: &Value) -> (bool, Value) {
    let (success, stdout) = spawn(mode, payload);
    (
        success,
        serde_json::from_slice(&stdout).expect("JSON stdout"),
    )
}

/// Writes a cached bytecode file for the survey helper in the directory given as its argument, whose
/// recorded mtime and size match the source but whose code only exits: what an import would run.
const STALE_PYC: &str = r#"
import importlib._bootstrap_external as be, importlib.util, pathlib, sys
src = pathlib.Path(sys.argv[1]) / "survey_backup_storage.py"
st = src.stat()
code = compile("raise SystemExit('stale bytecode ran')", str(src), "exec")
pyc = pathlib.Path(importlib.util.cache_from_source(str(src)))
pyc.parent.mkdir(exist_ok=True)
pyc.write_bytes(be._code_to_timestamp_pyc(code, int(st.st_mtime), st.st_size))
"#;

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

fn archive(storage: &str, vmid: i64, n: i64) -> Value {
    json!({"volid": format!("{storage}:backup/vzdump-qemu-{vmid}-{n}.vma.zst"), "content": "backup",
           "vmid": vmid, "size": GIB * n, "ctime": 1_790_000_000 + n})
}

fn read(node: &str, storage: &str, volumes: Vec<Value>) -> Value {
    json!({"item": {"node": node, "storage": storage}, "status": 200, "json": {"data": volumes}})
}

/// A list payload: n1 online, live guest 100, dry run. Storages read: `backups` (shared CephFS),
/// `local` (node-local dir) and `nfs` (a shared NFS export another cluster could use).
/// The site-config declaration `exclusive_storages` names `backups` and `local`, so a gone guest's archive
/// is listed on those two and counted on `nfs`. A test that replaces `plan` narrows it to what it reads.
fn base(content: Vec<Value>) -> Value {
    json!({
        "nodes": [{"node": "n1", "status": "online"}],
        "vms": [{"vmid": 100, "name": "web", "node": "n1"}],
        "jobs": [],
        "storage_config": [{"storage": "backups", "type": "cephfs"}, {"storage": "local", "type": "dir"},
                           {"storage": "nfs", "type": "nfs"}],
        "plan": {"reads": [{"node": "n1", "storage": "backups", "status": {"type": "cephfs", "shared": 1}},
                           {"node": "n1", "storage": "local", "status": {"type": "dir", "shared": 0}},
                           {"node": "n1", "storage": "nfs", "status": {"type": "nfs", "shared": 1}}]},
        "content_reads": content,
        "pairs": [],
        "exclusive_storages": ["backups", "local"],
        "confirm_delete": "",
        "check_mode": true
    })
}

fn volids(out: &Value) -> Vec<String> {
    out["volumes"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v["volid"].as_str().unwrap().to_string())
        .collect()
}

#[test]
fn the_survey_helper_runs_from_its_source_never_a_cached_bytecode_file() {
    // Arrange: both helpers in a scratch directory, beside a matching cached bytecode file for the survey
    // helper that only exits.
    let dir = TempDir::new().expect("a scratch directory");
    for f in ["cleanup_backup_archives.py", "survey_backup_storage.py"] {
        std::fs::copy(
            repo::path(&format!("platform/playbooks/files/{f}")),
            dir.path().join(f),
        )
        .expect("copy a helper");
    }
    let home = TempDir::new().expect("a temporary home");
    let dir_arg = dir.path().to_str().expect("utf-8 path");
    scrubbed("python3", home.path())
        .args(["-I", "-c", STALE_PYC, dir_arg])
        .assert()
        .success();

    // Act
    let script = dir.path().join("cleanup_backup_archives.py");
    let out = scrubbed("python3", home.path())
        .args(["-I", script.to_str().expect("utf-8 path"), "list"])
        .write_stdin(base(vec![]).to_string())
        .assert()
        .get_output()
        .clone();

    // Assert: the list ran; the cached file did not.
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(
        out.status.success() && !stderr.contains("stale bytecode ran"),
        "{stderr}"
    );
    let stdout: Value = serde_json::from_slice(&out.stdout).expect("JSON stdout");
    assert_eq!(stdout["count"], json!(0), "{stdout}");
}

#[test]
fn an_archive_of_a_gone_guest_is_listed() {
    // Arrange: guest 900 is not in the cluster's resources; 100 is.
    let p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1), archive("backups", 100, 2)],
    )]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-900-1.vma.zst"]);
    assert_eq!(out["volumes"][0]["source"], "gone");
    assert_eq!(out["volumes"][0]["node"], "n1");
    assert_eq!(out["volumes"][0]["guest"], Value::Null);
}

#[test]
fn an_archive_matching_a_declared_pair_is_listed() {
    // Arrange: live guest 100 declared on `backups`, no job.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["pairs"] =
        json!([{"vmid": "100", "storage": "backups"}, {"vmid": 100, "storage": "backups"}]);
    // Act
    let out = ok("list", &p);
    // Assert: listed once (duplicate pair dedupes), named, source declared.
    assert_eq!(out["count"], 1);
    assert_eq!(out["volumes"][0]["source"], "declared");
    assert_eq!(out["volumes"][0]["guest"], "web");
}

#[test]
fn a_declared_pair_an_enabled_job_still_backs_up_is_refused_naming_the_job() {
    // Arrange: enabled job backup-7 sends guest 100 to `backups`.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    p["jobs"] = json!([{"id": "backup-7", "type": "vzdump", "storage": "backups", "vmid": "100"}]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert!(
        text.contains("backup-7") && text.contains("100") && text.contains("backups"),
        "{text}"
    );
}

#[test]
fn a_declared_pair_whose_job_is_disabled_is_listed() {
    // Arrange: the same job, disabled.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    p["jobs"] = json!([{"id": "backup-7", "type": "vzdump", "storage": "backups", "vmid": "100", "enabled": 0}]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(out["count"], 1);
}

#[test]
fn a_declared_storage_this_run_did_not_read_is_refused() {
    // Arrange
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "elsewhere"}]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert!(text.contains("elsewhere"), "{text}");
}

#[test]
fn malformed_declared_pairs_are_refused() {
    for (pairs, needle) in [
        (
            json!([{"vmid": 100, "storage": "backups", "node": "n1"}]),
            "exactly the keys",
        ),
        (
            json!([{"vmid": "abc", "storage": "backups"}]),
            "positive integer",
        ),
        (
            json!([{"vmid": 100, "storage": "../x"}]),
            "malformed storage",
        ),
        (
            json!([{"vmid": 100, "storage": "backups", "keep_last": 0}]),
            "keep_last that is not a positive integer",
        ),
        (
            json!([{"vmid": 100, "storage": "backups", "keep_last": true}]),
            "keep_last that is not a positive integer",
        ),
        (
            json!([{"vmid": 100, "storage": "backups", "keep_last": "3"}]),
            "keep_last that is not a positive integer",
        ),
        (
            json!([{"vmid": 100, "storage": "backups", "keep_last": null}]),
            "keep_last that is not a positive integer",
        ),
        (
            json!([{"vmid": 100, "storage": "backups"},
                   {"vmid": 100, "storage": "backups", "keep_last": 3}]),
            "twice with a different keep_last",
        ),
    ] {
        // Arrange: an archive that would otherwise be listed as gone, so only the pair refuses.
        let mut p = base(vec![read(
            "n1",
            "backups",
            vec![archive("backups", 900, 1)],
        )]);
        p["pairs"] = pairs;
        // Act
        let text = refusal("list", &p);
        // Assert
        assert!(text.contains(needle), "{text}");
    }
}

#[test]
fn a_pair_with_keep_last_lists_only_the_older_archives() {
    // Arrange: guest 100 has archives 8 to 11 (11 newest; by name, 10 and 11 sort before 8), one of them on
    // `local`, which no pair names. Guest 900 is gone and its archive is the oldest.
    let mut p = base(vec![
        read(
            "n1",
            "backups",
            vec![
                archive("backups", 100, 10),
                archive("backups", 100, 8),
                archive("backups", 900, 1),
                archive("backups", 100, 11),
                archive("backups", 100, 9),
            ],
        ),
        read("n1", "local", vec![archive("local", 100, 12)]),
    ]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups", "keep_last": 3}]);
    // Act
    let out = ok("list", &p);
    // Assert: the newest three on `backups` stay, whatever `local` holds; the gone guest is unaffected.
    assert_eq!(
        volids(&out),
        [
            "backups:backup/vzdump-qemu-100-8.vma.zst",
            "backups:backup/vzdump-qemu-900-1.vma.zst"
        ]
    );
    assert_eq!(
        out["not_listed"]["backups"]["kept_last"],
        json!({"count": 3, "gib": 30.0})
    );
    assert_eq!(out["not_listed"]["local"]["kept"]["count"], 1);
}

#[test]
fn a_protected_archive_does_not_use_up_a_keep_last_place() {
    // Arrange: the newest archive is protected, so it stays anyway; keep_last 1 must still keep the next.
    let mut newest = archive("backups", 100, 3);
    newest["protected"] = json!(1);
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![
            archive("backups", 100, 1),
            archive("backups", 100, 2),
            newest,
        ],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups", "keep_last": 1}]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-100-1.vma.zst"]);
    assert_eq!(out["not_listed"]["backups"]["protected"]["count"], 1);
    assert_eq!(out["not_listed"]["backups"]["kept_last"]["count"], 1);
}

#[test]
fn keep_last_refuses_archives_it_cannot_rank_or_count() {
    // Arrange: an archive without a creation time (as the oldest it would be listed first, whatever its age), and
    // the same archives read through two nodes (one file per name, or two).
    let mut undated = archive("local", 100, 2);
    undated["ctime"] = json!(null);
    let two = || vec![archive("local", 100, 1), archive("local", 100, 2)];
    for (content, needle) in [
        (
            vec![read("n1", "local", vec![archive("local", 100, 1), undated])],
            "has no creation time",
        ),
        (
            vec![read("n1", "local", two()), read("n2", "local", two())],
            "are read through several nodes",
        ),
    ] {
        let mut p = base(content);
        p["nodes"] =
            json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"}]);
        p["pairs"] = json!([{"vmid": 100, "storage": "local", "keep_last": 1}]);
        // Act and assert
        let text = refusal("list", &p);
        assert!(text.contains(needle), "{text}");
    }
}

#[test]
fn an_archive_reported_twice_uses_up_one_keep_last_place() {
    // Arrange
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![
            archive("backups", 100, 1),
            archive("backups", 100, 2),
            archive("backups", 100, 3),
            archive("backups", 100, 3),
        ],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups", "keep_last": 2}]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-100-1.vma.zst"]);
}

#[test]
fn a_pair_with_no_more_archives_than_keep_last_lists_nothing() {
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1), archive("backups", 100, 2)],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups", "keep_last": 3}]);
    assert_eq!(ok("list", &p)["count"], 0);
}

/// The helper's raw stdout in `mode` on `payload`: the bytes the play reads, key order included.
fn raw_stdout(mode: &str, payload: &Value) -> String {
    let (success, stdout) = spawn(mode, payload);
    let text = String::from_utf8(stdout).expect("utf-8 stdout");
    assert!(success, "{text}");
    text
}

/// One declared pair (live guest 100 on `backups`), one gone archive on `backups` (900), one kept live
/// archive (101 on `backups`) and one gone archive on `nfs` (901), which is not exclusive.
fn all_sources() -> Value {
    let mut p = base(vec![
        read(
            "n1",
            "backups",
            vec![
                archive("backups", 100, 1),
                archive("backups", 900, 2),
                archive("backups", 101, 3),
            ],
        ),
        read("n1", "nfs", vec![archive("nfs", 901, 4)]),
    ]);
    p["vms"] = json!([{"vmid": 100, "name": "web", "node": "n1"}, {"vmid": 101, "name": "db", "node": "n1"}]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    p
}

/// The list's stdout for `all_sources` with every node online, pinned from the helper before the
/// proxmox_nodes_kept_off change.
const ALL_ONLINE_STDOUT: &str = r#"{"pools": [], "volumes": [{"volid": "backups:backup/vzdump-qemu-100-1.vma.zst", "storage": "backups", "node": "n1", "vmid": 100, "guest": "web", "source": "declared", "size_gib": 1.0, "date": "2026-09-21"}, {"volid": "backups:backup/vzdump-qemu-900-2.vma.zst", "storage": "backups", "node": "n1", "vmid": 900, "guest": null, "source": "gone", "size_gib": 2.0, "date": "2026-09-21"}], "count": 2, "total_gib": 3.0, "sha256": "0b5d3f03e63b50404249118ac5dc55c5807b57344dfa1fb866670abf2ffb2e52", "storage_sha256": "33c1efdf3e32f3e1e16685b456195876c805dc195ededdabf07af797a1d00e7d", "not_listed": {"backups": {"protected": {"count": 0, "gib": 0.0}, "no_vmid": {"count": 0, "gib": 0.0}, "gone_not_exclusive": {"count": 0, "gib": 0.0}, "kept": {"count": 1, "gib": 3.0}}, "nfs": {"protected": {"count": 0, "gib": 0.0}, "no_vmid": {"count": 0, "gib": 0.0}, "gone_not_exclusive": {"count": 1, "gib": 4.0}, "kept": {"count": 0, "gib": 0.0}}}, "acl_paths": ["/storage/backups", "/vms/100", "/vms/900"], "delete": false}"#;

#[test]
fn with_every_node_online_the_list_is_byte_for_byte_unchanged() {
    // Arrange: every node online, once with no kept_off key and once with an empty one.
    let absent = all_sources();
    let mut empty = all_sources();
    empty["kept_off"] = json!([]);
    for p in [absent, empty] {
        // Act
        let out = raw_stdout("list", &p);
        // Assert
        assert_eq!(out, ALL_ONLINE_STDOUT);
    }
}

/// The node rule's refusal for node n2 offline and not kept off.
const OFFLINE_N2: &str = "Node n2 is offline: not listed in proxmox_nodes_kept_off, so no archive is listed \
     (guest existence is not trusted and its local storages are not read).";

/// `all_sources` with node n2 offline and named in kept_off.
fn n2_kept_off() -> Value {
    let mut p = all_sources();
    p["nodes"] = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"}]);
    p["kept_off"] = json!(["n2"]);
    p
}

#[test]
fn a_kept_off_offline_node_lists_only_the_declared_pairs() {
    // Arrange: n2 offline and kept off; a declared pair, a would-be gone archive on `backups`, a kept one.
    let p = n2_kept_off();
    // Act
    let out = ok("list", &p);
    // Assert: only the declared archive is listed; the would-be gone one is counted in its own bucket.
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-100-1.vma.zst"]);
    assert_eq!(out["volumes"][0]["source"], "declared");
    assert_eq!(
        out["not_listed"]["backups"]["gone_while_node_off"],
        json!({"count": 1, "gib": 2.0})
    );
    assert_eq!(out["not_listed"]["backups"]["kept"]["count"], 1);
    assert_eq!(
        out["not_listed"]["nfs"]["gone_while_node_off"],
        json!({"count": 0, "gib": 0.0})
    );
    assert_eq!(out["not_listed"]["nfs"]["gone_not_exclusive"]["count"], 1);
}

#[test]
fn a_node_kept_off_does_not_excuse_another_offline_node() {
    // Arrange: n2 kept off, n3 offline and not kept off.
    let mut p = n2_kept_off();
    p["nodes"] = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"},
                        {"node": "n3", "status": "unknown"}]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert_eq!(
        text,
        "Node n3 is unknown: not listed in proxmox_nodes_kept_off, so no archive is listed \
         (guest existence is not trusted and its local storages are not read)."
    );
}

#[test]
fn a_listed_archive_read_through_a_node_that_is_not_online_is_refused() {
    // Arrange: the declared archive is read through n2, which is kept off and offline.
    let mut p = n2_kept_off();
    p["content_reads"] = json!([read("n2", "backups", vec![archive("backups", 100, 1)])]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert_eq!(
        text,
        "Archives read through a node that is not online: backups:backup/vzdump-qemu-100-1.vma.zst on n2; \
         no archive is listed from a node that is not online."
    );
}

#[test]
fn a_listed_archive_read_through_a_node_absent_from_the_node_list_is_refused() {
    // Arrange: every listed node online, the archive read through n9, which the node list does not name.
    let mut p = all_sources();
    p["content_reads"] = json!([read("n9", "backups", vec![archive("backups", 100, 1)])]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert!(text.contains("vzdump-qemu-100-1.vma.zst on n9"), "{text}");
}

#[test]
fn a_malformed_kept_off_list_is_refused() {
    for (kept_off, expected) in [
        (
            json!("n2"),
            "proxmox_nodes_kept_off must be a list of node names.",
        ),
        (
            json!({"n2": true}),
            "proxmox_nodes_kept_off must be a list of node names.",
        ),
        (
            json!(["n2", "../x"]),
            "proxmox_nodes_kept_off entry 2 must be a node name: letters, digits, '.' or '-', \
             starting with a letter or digit.",
        ),
        (
            json!([7]),
            "proxmox_nodes_kept_off entry 1 must be a node name: letters, digits, '.' or '-', \
             starting with a letter or digit.",
        ),
    ] {
        // Arrange: every node online, so only the list's shape refuses.
        let mut p = all_sources();
        p["kept_off"] = kept_off;
        // Act
        let text = refusal("list", &p);
        // Assert
        assert_eq!(text, expected);
    }
}

/// `n2_kept_off` with guest 100 gone from the listing and one enabled job on `backups` that selects its
/// guests by `selector` (`all` or a pool).
fn unseen_pair(selector: (&str, Value), job_node: Option<&str>) -> Value {
    let mut p = n2_kept_off();
    p["vms"] = json!([{"vmid": 101, "name": "db", "node": "n1"}]);
    let mut job = json!({"id": "backup-9", "type": "vzdump", "storage": "backups"});
    job[selector.0] = selector.1;
    if let Some(node) = job_node {
        job["node"] = json!(node);
    }
    p["jobs"] = json!([job]);
    p
}

/// The pair guard's refusal for `unseen_pair`'s job, whether it selects `all` or a pool.
const UNSEEN_PAIR_REFUSED: &str = "Enabled backup job backup-9 may still back up guest 100 to storage backups: \
     a node is not online, so the guest listing does not show every guest, and the job takes its guests from \
     that listing without being pinned to an online node; disable it or drop the declared pair.";

#[test]
fn a_declared_pair_an_unpinned_all_job_may_back_up_unseen_is_refused_while_a_node_is_off() {
    // Arrange: the job is unpinned, or pinned to the offline n2, or to a node the list does not name.
    for job_node in [None, Some("n2"), Some("n9")] {
        let p = unseen_pair(("all", json!(1)), job_node);
        // Act
        let text = refusal("list", &p);
        // Assert
        assert_eq!(text, UNSEEN_PAIR_REFUSED, "job node {job_node:?}");
    }
}

#[test]
fn a_declared_pair_an_unpinned_pool_job_may_back_up_unseen_is_refused_while_a_node_is_off() {
    // Arrange: as the `all` test, with a job that selects pool `prod`: a pool job takes its guests from the
    // listing too.
    for job_node in [None, Some("n2"), Some("n9")] {
        let p = unseen_pair(("pool", json!("prod")), job_node);
        // Act
        let text = refusal("list", &p);
        // Assert
        assert_eq!(text, UNSEEN_PAIR_REFUSED, "job node {job_node:?}");
    }
}

#[test]
fn an_offline_node_not_kept_off_is_named_before_an_unseen_pair_is_blamed_on_its_job() {
    // Arrange: the unseen pair of the unpinned `all` job, but n2 is offline and not kept off.
    let mut p = unseen_pair(("all", json!(1)), None);
    p["kept_off"] = json!([]);
    // Act
    let text = refusal("list", &p);
    // Assert: the remedy named is the node or the kept-off list, not the job or the pair.
    assert_eq!(text, OFFLINE_N2);
}

#[test]
fn a_declared_pair_an_all_job_pinned_to_an_online_node_cannot_see_is_listed_while_a_node_is_off() {
    // Arrange
    let p = unseen_pair(("all", json!(1)), Some("n1"));
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-100-1.vma.zst"]);
}

#[test]
fn a_declared_pair_of_a_guest_the_listing_shows_is_checked_as_before_while_a_node_is_off() {
    // Arrange: guest 100 is listed on n1, and the unpinned `all` job excludes it.
    let mut p = unseen_pair(("all", json!(1)), None);
    p["vms"] = json!([{"vmid": 100, "name": "web", "node": "n1"}, {"vmid": 101, "name": "db", "node": "n1"}]);
    p["jobs"][0]["exclude"] = json!("100");
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(volids(&out), ["backups:backup/vzdump-qemu-100-1.vma.zst"]);
}

#[test]
fn a_declared_pair_of_an_unseen_guest_is_listed_with_every_node_online() {
    // Arrange: the unseen pair and unpinned job, but every node online.
    let mut p = unseen_pair(("all", json!(1)), None);
    p["nodes"] = json!([{"node": "n1", "status": "online"}]);
    // Act
    let out = ok("list", &p);
    // Assert: listed (with the gone archive 900, since every node is online).
    assert!(
        volids(&out).contains(&"backups:backup/vzdump-qemu-100-1.vma.zst".to_string()),
        "{out}"
    );
}

#[test]
fn an_offline_node_refuses_the_gone_source() {
    // Arrange: a gone-guest archive and node n2 offline.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    p["nodes"] = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"}]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert_eq!(text, OFFLINE_N2);
}

#[test]
fn an_offline_node_refuses_a_declared_pair_too() {
    // Arrange: only a declared pair (no gone guest) and node n2 offline.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    p["nodes"] = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"}]);
    // Act
    let text = refusal("list", &p);
    // Assert
    assert_eq!(text, OFFLINE_N2);
}

#[test]
fn a_protected_archive_of_a_gone_guest_is_reported_not_listed() {
    // Arrange
    let mut prot = archive("backups", 900, 2);
    prot["protected"] = json!(1);
    let p = base(vec![read("n1", "backups", vec![prot])]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(out["count"], 0);
    assert_eq!(
        out["not_listed"]["backups"]["protected"],
        json!({"count": 1, "gib": 2.0})
    );
}

#[test]
fn an_archive_without_a_vmid_is_not_listed() {
    // Arrange
    let p = base(vec![read(
        "n1",
        "backups",
        vec![
            json!({"volid": "backups:backup/odd.tar", "content": "backup", "size": GIB, "ctime": 1}),
        ],
    )]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(out["count"], 0);
    assert_eq!(out["not_listed"]["backups"]["no_vmid"]["count"], 1);
}

#[test]
fn archives_of_live_guests_are_kept_with_or_without_a_job() {
    // Arrange: guest 100 has a job on `backups`; guest 101 lives, is on `local`, no job, not declared.
    let mut p = base(vec![
        read("n1", "backups", vec![archive("backups", 100, 1)]),
        read("n1", "local", vec![archive("local", 101, 1)]),
    ]);
    p["vms"] = json!([{"vmid": 100, "name": "web", "node": "n1"}, {"vmid": 101, "name": "db", "node": "n1"}]);
    p["jobs"] = json!([{"id": "j", "type": "vzdump", "storage": "backups", "vmid": "100"}]);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(out["count"], 0);
    assert_eq!(out["not_listed"]["backups"]["kept"]["count"], 1);
    assert_eq!(out["not_listed"]["local"]["kept"]["count"], 1);
}

#[test]
fn the_sha_ignores_content_order_and_the_node_read_through() {
    // Arrange
    let a = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1), archive("backups", 901, 2)],
    )]);
    let mut b = base(vec![read(
        "n2",
        "backups",
        vec![archive("backups", 901, 2), archive("backups", 900, 1)],
    )]);
    b["plan"] = json!({"reads": [{"node": "n2", "storage": "backups", "status": {"type": "cephfs", "shared": 1}}]});
    b["exclusive_storages"] = json!(["backups"]);
    b["nodes"] = json!([{"node": "n2", "status": "online"}]);
    // Act / Assert
    assert_eq!(ok("list", &a)["sha256"], ok("list", &b)["sha256"]);
}

#[test]
fn the_sha_changes_when_a_size_changes() {
    // Arrange
    let a = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    let mut v = archive("backups", 900, 1);
    v["size"] = json!(GIB + 1);
    let b = base(vec![read("n1", "backups", vec![v])]);
    // Act / Assert
    assert_ne!(ok("list", &a)["sha256"], ok("list", &b)["sha256"]);
}

#[test]
fn the_sha_differs_for_one_filename_on_two_storages() {
    // Arrange: the same file name on `backups` and on `backups2`, both shared CephFS, read through the
    // same node, so only the storage ID differs between the two lists.
    let with_second = |content: Vec<Value>| {
        let mut p = base(content);
        p["storage_config"]
            .as_array_mut()
            .unwrap()
            .push(json!({"storage": "backups2", "type": "cephfs"}));
        p["plan"]["reads"].as_array_mut().unwrap().push(
            json!({"node": "n1", "storage": "backups2", "status": {"type": "cephfs", "shared": 1}}),
        );
        p["exclusive_storages"] = json!(["backups", "backups2"]);
        p
    };
    let a = with_second(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    let b = with_second(vec![read(
        "n1",
        "backups2",
        vec![archive("backups2", 900, 1)],
    )]);

    // Act
    let (a, b) = (ok("list", &a), ok("list", &b));

    // Assert: each lists its one archive, and the two digests differ.
    assert_eq!(
        (a["count"].clone(), b["count"].clone()),
        (json!(1), json!(1))
    );
    assert_ne!(a["sha256"], b["sha256"]);
}

#[test]
fn a_real_run_with_the_wrong_confirm_is_refused_naming_the_sha() {
    // Arrange
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    let sha = ok("list", &p)["sha256"].as_str().unwrap().to_string();
    p["check_mode"] = json!(false);
    p["confirm_delete"] = json!("0".repeat(64));
    // Act
    let text = refusal("list", &p);
    // Assert
    assert!(text.contains(&sha), "{text}");
}

#[test]
fn a_real_run_with_the_right_confirm_deletes() {
    // Arrange
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    p["confirm_delete"] = ok("list", &p)["sha256"].clone();
    p["check_mode"] = json!(false);
    // Act / Assert
    assert_eq!(ok("list", &p)["delete"], true);
}

#[test]
fn check_mode_with_the_right_confirm_does_not_delete() {
    // Arrange
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    p["confirm_delete"] = ok("list", &p)["sha256"].clone();
    // Act / Assert
    assert_eq!(ok("list", &p)["delete"], false);
}

#[test]
fn an_empty_list_does_not_delete_and_is_not_refused() {
    // Arrange: a real run, nothing to list, no confirm.
    let mut p = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    p["check_mode"] = json!(false);
    // Act
    let out = ok("list", &p);
    // Assert
    assert_eq!(out["delete"], false);
}

fn perm(path: &str, privs: Value) -> Value {
    json!({"item": path, "status": 200, "json": {"data": {path: privs}}})
}

fn auth_payload(storage_privs: Value, vm_privs: Value) -> Value {
    json!({"volumes": [{"volid": "backups:backup/x", "storage": "backups", "vmid": 900}],
           "permission_reads": [perm("/storage/backups", storage_privs), perm("/vms/900", vm_privs)]})
}

#[test]
fn authorize_passes_when_every_privilege_is_held() {
    let p = auth_payload(
        json!({"Datastore.AllocateSpace": 1}),
        json!({"VM.Backup": 1, "VM.Audit": 1}),
    );
    assert_eq!(ok("authorize", &p)["authorized"], 1);
}

#[test]
fn authorize_counts_a_privilege_held_without_propagation() {
    // Arrange: Proxmox maps each held privilege to its propagate flag; 0 still means held
    // (pve-access-control RPCEnvironment.pm `check` tests only that the key is defined).
    let p = auth_payload(
        json!({"Datastore.AllocateSpace": 0}),
        json!({"VM.Backup": 0, "VM.Audit": 0}),
    );

    // Act + Assert
    assert_eq!(ok("authorize", &p)["authorized"], 1);
}

#[test]
fn authorize_refuses_a_missing_vm_backup_naming_its_path() {
    let p = auth_payload(
        json!({"Datastore.AllocateSpace": 1}),
        json!({"VM.Audit": 1}),
    );
    let text = refusal("authorize", &p);
    assert!(text.contains("VM.Backup on /vms/900"), "{text}");
}

#[test]
fn authorize_refuses_datastore_allocate_without_allocate_space() {
    let p = auth_payload(json!({"Datastore.Allocate": 1}), json!({"VM.Backup": 1}));
    let text = refusal("authorize", &p);
    assert!(
        text.contains("Datastore.AllocateSpace on /storage/backups"),
        "{text}"
    );
}

#[test]
fn authorize_refuses_a_permission_read_answered_403() {
    let mut p = auth_payload(
        json!({"Datastore.AllocateSpace": 1}),
        json!({"VM.Backup": 1}),
    );
    p["permission_reads"][1] = json!({"item": "/vms/900", "status": 403, "json": null});
    let text = refusal("authorize", &p);
    assert!(text.contains("403") && text.contains("/vms/900"), "{text}");
}

fn verify_payload(after: Vec<Value>) -> Value {
    json!({"volumes": [{"volid": "backups:backup/vzdump-qemu-900-1.vma.zst", "node": "n1"}],
           "before": [read("n1", "backups", vec![archive("backups", 900, 1), archive("backups", 100, 2)])],
           "after": [read("n1", "backups", after)]})
}

#[test]
fn verify_passes_when_only_the_listed_archive_is_gone() {
    let out = ok("verify", &verify_payload(vec![archive("backups", 100, 2)]));
    assert_eq!(out, json!({"deleted": 1, "new_archives": 0}));
}

#[test]
fn verify_refuses_a_listed_archive_still_present() {
    let text = refusal(
        "verify",
        &verify_payload(vec![archive("backups", 900, 1), archive("backups", 100, 2)]),
    );
    assert!(text.contains("900-1"), "{text}");
}

#[test]
fn a_read_back_answered_200_without_a_list_is_refused_not_read_as_empty() {
    // Arrange: the storage held only the listed archive, and its read-back answers 200 with no `data` list.
    for json_body in [json!({}), json!({"data": null}), json!(null)] {
        let mut payload = verify_payload(vec![]);
        payload["before"] = json!([read("n1", "backups", vec![archive("backups", 900, 1)])]);
        payload["after"][0]["json"] = json_body;

        // Act + Assert
        let text = refusal("verify", &payload);
        assert!(
            text.contains("no content list for storage backups"),
            "{text}"
        );
    }
}

#[test]
fn verify_refuses_an_unlisted_archive_that_disappeared() {
    let text = refusal("verify", &verify_payload(vec![]));
    assert!(text.contains("100-2"), "{text}");
}

#[test]
fn verify_counts_an_archive_that_appeared() {
    let out = ok(
        "verify",
        &verify_payload(vec![archive("backups", 100, 2), archive("backups", 100, 3)]),
    );
    assert_eq!(out["new_archives"], 1);
}

#[test]
fn a_gone_guest_on_a_shared_storage_another_cluster_could_use_is_kept() {
    // Arrange: guest 900 is not in this cluster. It has an archive on the shared NFS storage, where the
    // vmid may be another cluster's guest, and one on node-local `local`.
    let payload = base(vec![
        read("n1", "nfs", vec![archive("nfs", 900, 1)]),
        read("n1", "local", vec![archive("local", 900, 2)]),
    ]);

    // Act
    let out = ok("list", &payload);

    // Assert: only the node-local archive is listed (`local` is declared); the NFS one, on an undeclared
    // storage, is counted as gone_not_exclusive.
    assert_eq!(
        volids(&out),
        vec!["local:backup/vzdump-qemu-900-2.vma.zst"],
        "{out}"
    );
    assert_eq!(
        out["not_listed"]["nfs"]["gone_not_exclusive"]["count"], 1,
        "{out}"
    );
}

#[test]
fn a_gone_guest_on_a_cephfs_not_declared_exclusive_is_kept() {
    // Arrange: `backups` is CephFS on a Ceph this cluster may not own. No declaration names it, so the
    // declaration alone decides, whatever the storage type.
    let mut payload = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1)],
    )]);
    payload["exclusive_storages"] = json!(["local"]);

    // Act
    let out = ok("list", &payload);

    // Assert
    assert_eq!(out["count"], 0, "{out}");
    assert_eq!(
        out["not_listed"]["backups"]["gone_not_exclusive"]["count"], 1,
        "{out}"
    );
}

#[test]
fn a_gone_guest_on_a_declared_nfs_storage_is_listed() {
    // Arrange: the operator declares `nfs` exclusive, so guest 900's archive there is gone.
    let mut payload = base(vec![read("n1", "nfs", vec![archive("nfs", 900, 1)])]);
    payload["exclusive_storages"] = json!(["nfs"]);

    // Act
    let out = ok("list", &payload);

    // Assert
    assert_eq!(
        volids(&out),
        vec!["nfs:backup/vzdump-qemu-900-1.vma.zst"],
        "{out}"
    );
    assert_eq!(out["volumes"][0]["source"], "gone", "{out}");
}

#[test]
fn a_gone_guest_on_an_undeclared_node_local_storage_is_kept() {
    // Arrange: `local` is node-local (`shared: 0`), but it is not declared exclusive, so the run does not
    // take another cluster's guest on it for a gone one.
    let mut payload = base(vec![read("n1", "local", vec![archive("local", 900, 1)])]);
    payload["exclusive_storages"] = json!(["backups"]);

    // Act
    let out = ok("list", &payload);

    // Assert
    assert_eq!(out["count"], 0, "{out}");
    assert_eq!(
        out["not_listed"]["local"]["gone_not_exclusive"]["count"], 1,
        "{out}"
    );
}

#[test]
fn no_exclusive_storages_lists_no_gone_archive() {
    // Arrange: a declared pair for live guest 100 and a gone guest 900, both on `backups`. The declaration
    // is null, as the playbook sends an undefined one: no gone source remains, and the pair is still listed.
    let mut payload = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 900, 1), archive("backups", 100, 2)],
    )]);
    payload["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    payload["exclusive_storages"] = Value::Null;

    // Act
    let out = ok("list", &payload);

    // Assert
    assert_eq!(
        volids(&out),
        ["backups:backup/vzdump-qemu-100-2.vma.zst"],
        "{out}"
    );
    assert_eq!(out["volumes"][0]["source"], "declared", "{out}");
    assert_eq!(
        out["not_listed"]["backups"]["gone_not_exclusive"]["count"], 1,
        "{out}"
    );
}

#[test]
fn the_exclusive_storages_are_validated() {
    for (declared, needle) in [
        (json!("backups"), "must be a list of storage IDs"),
        (json!([42]), "malformed storage ID"),
        (json!(["../x"]), "malformed storage ID"),
        (
            json!(["elsewhere"]),
            "Declared exclusive storage elsewhere is not an active backup storage this run read",
        ),
    ] {
        // Arrange: a gone guest's archive on `backups`, so only the declaration can refuse the run.
        let mut payload = base(vec![read(
            "n1",
            "backups",
            vec![archive("backups", 900, 1)],
        )]);
        payload["exclusive_storages"] = declared;

        // Act
        let text = refusal("list", &payload);

        // Assert
        assert!(text.contains(needle), "{text}");
    }
}

#[test]
fn a_declared_pair_on_a_shared_storage_is_listed() {
    // Arrange: the operator declares guest 900's archives on the NFS storage.
    let mut payload = base(vec![read("n1", "nfs", vec![archive("nfs", 900, 1)])]);
    payload["pairs"] = json!([{"vmid": 900, "storage": "nfs"}]);

    // Act
    let out = ok("list", &payload);

    // Assert
    assert_eq!(
        volids(&out),
        vec!["nfs:backup/vzdump-qemu-900-1.vma.zst"],
        "{out}"
    );
    assert_eq!(out["volumes"][0]["source"], "declared", "{out}");
}

#[test]
fn a_storage_whose_sharing_is_unknown_is_listed_only_when_declared() {
    // Arrange: `local` reports no `shared` field and is not CephFS. Its sharing does not decide the list;
    // only the declaration does.
    let mut payload = base(vec![read("n1", "local", vec![archive("local", 900, 1)])]);
    payload["plan"]["reads"][1]["status"] = json!({"type": "dir"});
    payload["exclusive_storages"] = json!(["backups"]);

    // Act
    let undeclared = ok("list", &payload);

    // Assert: undeclared, so counted and kept.
    assert_eq!(undeclared["count"], 0, "{undeclared}");
    assert_eq!(
        undeclared["not_listed"]["local"]["gone_not_exclusive"]["count"], 1,
        "{undeclared}"
    );

    // Act and assert: declared, so listed as gone.
    payload["exclusive_storages"] = json!(["local"]);
    let declared = ok("list", &payload);
    assert_eq!(
        volids(&declared),
        vec!["local:backup/vzdump-qemu-900-1.vma.zst"],
        "{declared}"
    );
    assert_eq!(declared["volumes"][0]["source"], "gone", "{declared}");
}

/// The sha256 of one declared archive on `storage` (plan-read `status`), read through `node`.
fn sha_through(node: &str, storage: &str, status: Value) -> String {
    let mut payload = base(vec![read(node, storage, vec![archive(storage, 900, 1)])]);
    payload["nodes"] =
        json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"}]);
    payload["storage_config"] = json!([{"storage": storage, "type": status["type"].clone()}]);
    payload["plan"] = json!({"reads": [{"node": node, "storage": storage, "status": status}]});
    payload["pairs"] = json!([{"vmid": 900, "storage": storage}]);
    payload["exclusive_storages"] = json!([storage]);
    let out = ok("list", &payload);
    assert_eq!(out["count"], 1, "{out}");
    out["sha256"].as_str().expect("sha256").to_string()
}

#[test]
fn a_dir_storage_reported_shared_keeps_its_node_in_the_sha256() {
    // Arrange: `local` is a dir storage the operator marked shared; Proxmox does not share a dir by itself.
    let status = json!({"type": "dir", "shared": 1});

    // Act
    let via_n1 = sha_through("n1", "local", status.clone());
    let via_n2 = sha_through("n2", "local", status);

    // Assert
    assert_ne!(via_n1, via_n2);
}

#[test]
fn a_cephfs_storage_reported_shared_leaves_its_node_out_of_the_sha256() {
    // Arrange
    let status = json!({"type": "cephfs", "shared": 1});

    // Act
    let via_n1 = sha_through("n1", "local", status.clone());
    let via_n2 = sha_through("n2", "local", status);

    // Assert
    assert_eq!(via_n1, via_n2);
}

/// The storage_sha256 of the list of `payload`.
fn storage_sha(payload: &Value) -> Value {
    ok("list", payload)["storage_sha256"].clone()
}

#[test]
fn the_storage_sha256_follows_the_listed_storages_configuration() {
    // Arrange: guest 900's archive on node-local `local` is listed; `nfs` is read but lists nothing.
    let listed = || {
        let mut p = base(vec![
            read("n1", "local", vec![archive("local", 900, 1)]),
            read("n1", "nfs", vec![]),
        ]);
        p["storage_config"][1]["path"] = json!("/var/lib/vz");
        p
    };
    let first = storage_sha(&listed());
    assert_eq!(ok("list", &listed())["count"], 1);

    // Act and assert: a listed storage's config entry, type, shared flag or read node changes it.
    let mut path = listed();
    path["storage_config"][1]["path"] = json!("/mnt/other");
    assert_ne!(storage_sha(&path), first, "path");
    let mut kind = listed();
    kind["plan"]["reads"][1]["status"]["type"] = json!("zfspool");
    assert_ne!(storage_sha(&kind), first, "type");
    let mut flag = listed();
    // Marked shared, `local`'s entry changes: the flag is part of the listed storage's row in the sha256.
    // Its archive stays listed, because `local` is declared exclusive.
    flag["plan"]["reads"][1]["status"]["shared"] = json!(1);
    assert_ne!(storage_sha(&flag), first, "shared");
    let mut node = listed();
    node["nodes"] = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"}]);
    node["plan"]["reads"][1]["node"] = json!("n2");
    node["content_reads"][0]["item"]["node"] = json!("n2");
    assert_ne!(storage_sha(&node), first, "node");

    // An unlisted storage's entry, or only a digest key, does not change it.
    let mut unlisted = listed();
    unlisted["storage_config"][2]["export"] = json!("/other");
    assert_eq!(storage_sha(&unlisted), first, "unlisted");
    let mut dig = listed();
    dig["storage_config"][1]["digest"] = json!("abc");
    assert_eq!(storage_sha(&dig), first, "digest");
    // Proxmox joins `content` and `nodes` from unsorted hash keys, so only their members count.
    let sets = |content: &str, nodes: &str| {
        let mut p = listed();
        p["storage_config"][1]["content"] = json!(content);
        p["storage_config"][1]["nodes"] = json!(nodes);
        storage_sha(&p)
    };
    assert_eq!(
        sets("backup,images", "n1,n2"),
        sets("images,backup", "n2,n1"),
        "set order"
    );
    assert_ne!(
        sets("backup,images", "n1,n2"),
        sets("backup", "n1,n2"),
        "set members"
    );

    // Nothing listed gives the digest of an empty list.
    let empty = storage_sha(&base(vec![]));
    // sha256 of the compact JSON `[]` (`printf '[]' | shasum -a 256`).
    assert_eq!(
        empty,
        json!("4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945")
    );
}

#[test]
fn authorize_requires_vm_audit_on_every_listed_guest() {
    // Arrange: Proxmox's guest listing hides a guest the token lacks VM.Audit on. Both sources trust it:
    // a gone guest may be a live one the token cannot see, and a declared pair's guest may be one an
    // enabled all or pool job still backs up without the job's guest set showing it.
    for source in ["gone", "declared"] {
        let mut without = auth_payload(
            json!({"Datastore.AllocateSpace": 1}),
            json!({"VM.Backup": 1}),
        );
        without["volumes"][0]["source"] = json!(source);
        let mut with = auth_payload(
            json!({"Datastore.AllocateSpace": 1}),
            json!({"VM.Backup": 1, "VM.Audit": 0}),
        );
        with["volumes"][0]["source"] = json!(source);

        // Act
        let text = refusal("authorize", &without);

        // Assert: refused without VM.Audit, naming it; authorized with it (a held privilege, propagate 0).
        assert!(text.contains("VM.Audit on /vms/900"), "{source}: {text}");
        assert_eq!(ok("authorize", &with)["authorized"], 1, "{source}");
    }
}

#[test]
fn a_declared_pair_an_enabled_job_without_a_storage_backs_up_is_refused() {
    // Arrange: an enabled job names no storage, so vzdump writes to its default storage; it backs
    // up guest 100, which is declared on `backups`.
    let mut payload = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    payload["jobs"] = json!([{"id": "job-default", "type": "vzdump", "enabled": 1, "vmid": "100"}]);
    payload["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);

    // Act
    let text = refusal("list", &payload);

    // Assert
    assert!(text.contains("job-default"), "{text}");
}

#[test]
fn backup_jobs_the_token_may_not_list_refuse_the_run_naming_sys_audit() {
    // Arrange: no job list (the play refuses a 403 before this; the lister refuses too).
    // A job list that is not a list (null, an object, a string) is refused the same way, never read
    // as no jobs.
    for jobs in [Value::Null, json!({}), json!("")] {
        let mut payload = base(vec![read(
            "n1",
            "backups",
            vec![archive("backups", 100, 1)],
        )]);
        payload["jobs"] = jobs.clone();
        payload["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);

        // Act
        let text = refusal("list", &payload);

        // Assert
        assert!(text.contains("Sys.Audit on /"), "{jobs}: {text}");
    }
}

#[test]
fn an_enabled_pool_job_that_could_cover_a_declared_archive_names_its_pool() {
    // Arrange: guest 100 shows no pool, as Proxmox shows it to a token without Pool.Audit on the pool,
    // so the pool job's guests look empty and the declared pair is listed. One job writes the declared
    // storage, one names no storage (vzdump's default), one writes elsewhere, one is disabled.
    let mut payload = base(vec![read(
        "n1",
        "backups",
        vec![archive("backups", 100, 1)],
    )]);
    payload["jobs"] = json!([
        {"id": "on-backups", "type": "vzdump", "enabled": 1, "pool": "prod", "storage": "backups"},
        {"id": "default", "type": "vzdump", "enabled": 1, "pool": "lab"},
        {"id": "elsewhere", "type": "vzdump", "enabled": 1, "pool": "other", "storage": "nfs"},
        {"id": "off", "type": "vzdump", "enabled": 0, "pool": "old", "storage": "backups"}
    ]);
    payload["pairs"] = json!([{"vmid": 100, "storage": "backups"}]);
    let mut gone_only = base(vec![read("n1", "local", vec![archive("local", 900, 1)])]);
    gone_only["jobs"] = payload["jobs"].clone();

    // Act
    let out = ok("list", &payload);
    let gone = ok("list", &gone_only);

    // Assert: the two pools that could hold the declared guest are named and their ACL paths read;
    // with no declared archive listed, no pool is needed.
    assert_eq!(out["pools"], json!(["lab", "prod"]), "{out}");
    let paths = out["acl_paths"].as_array().unwrap();
    assert!(
        paths.contains(&json!("/pool/lab")) && paths.contains(&json!("/pool/prod")),
        "{out}"
    );
    assert_eq!(gone["pools"], json!([]), "{gone}");
}

#[test]
fn authorize_requires_pool_audit_on_a_named_pool() {
    // Arrange: the token holds every per-archive privilege; the pool is readable in one case only.
    let mut without = auth_payload(
        json!({"Datastore.AllocateSpace": 1}),
        json!({"VM.Backup": 1, "VM.Audit": 1}),
    );
    without["pools"] = json!(["prod"]);
    without["permission_reads"]
        .as_array_mut()
        .unwrap()
        .push(perm("/pool/prod", json!({})));
    let mut with = without.clone();
    with["permission_reads"][2] = perm("/pool/prod", json!({"Pool.Audit": 0}));

    // Act
    let text = refusal("authorize", &without);

    // Assert
    assert!(text.contains("Pool.Audit on /pool/prod"), "{text}");
    assert_eq!(ok("authorize", &with)["authorized"], 1);
}

#[test]
fn the_sha_changes_when_a_node_local_archive_is_on_another_node() {
    // Arrange: the same gone guest's archive, same volid, size and ctime, on node-local `local`, held by
    // n1 in one run and by n2 in the other. A node-local volid names a different file on each node.
    let a = base(vec![read("n1", "local", vec![archive("local", 900, 1)])]);
    let mut b = base(vec![read("n2", "local", vec![archive("local", 900, 1)])]);
    b["plan"] = json!({"reads": [{"node": "n2", "storage": "local", "status": {"type": "dir", "shared": 0}}]});
    b["exclusive_storages"] = json!(["local"]);
    b["nodes"] = json!([{"node": "n2", "status": "online"}]);

    // Act
    let (out_a, out_b) = (ok("list", &a), ok("list", &b));

    // Assert: a confirmed sha cannot carry the delete to the other node's archive.
    assert_eq!(out_a["count"], 1);
    assert_ne!(out_a["sha256"], out_b["sha256"]);
}

fn node_local_verify(after: Vec<Value>) -> Value {
    // n1's copy of the volid is listed; n2 holds an archive with the same volid that was not listed.
    let x = archive("local", 900, 1);
    json!({"volumes": [{"volid": x["volid"], "node": "n1"}],
           "before": [read("n1", "local", vec![x.clone()]), read("n2", "local", vec![x.clone()])],
           "after": [read("n1", "local", vec![]), read("n2", "local", after)]})
}

#[test]
fn verify_matches_node_local_archives_by_node() {
    // Arrange: after the delete, n2's unlisted archive with the same volid either remains or is gone.
    let x = archive("local", 900, 1);

    // Act
    let kept = ok("verify", &node_local_verify(vec![x]));
    let text = refusal("verify", &node_local_verify(vec![]));

    // Assert: n2's archive staying is not read as the listed one still present, and n2's archive
    // disappearing is refused, named with its node.
    assert_eq!(kept, json!({"deleted": 1, "new_archives": 0}));
    assert!(
        text.contains("disappeared") && text.contains("on n2"),
        "{text}"
    );
}
