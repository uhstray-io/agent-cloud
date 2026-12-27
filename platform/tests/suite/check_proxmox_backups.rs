//! The backup check's helper, `platform/playbooks/files/check_proxmox_backups.py` (cli tier): what it counts as a
//! failure and what it only lists. Every case starts from one healthy payload and changes one thing, so the changed
//! thing alone decides the outcome.

use agent_cloud_tests::process::scrubbed;
use agent_cloud_tests::repo;
use serde_json::{Value, json};
use tempfile::TempDir;

const HELPER: &str = "platform/playbooks/files/check_proxmox_backups.py";
const NOW: i64 = 1_800_000_000;
const HOUR: i64 = 3600;

/// Runs the helper on `payload`; returns (exit 0, parsed stdout). No `-I`: the helper imports the survey helper from
/// its own directory.
fn run(payload: &Value) -> (bool, Value) {
    let home = TempDir::new().expect("a temporary home");
    let out = scrubbed("python3", home.path())
        .arg("-B")
        .arg(repo::path(HELPER))
        .write_stdin(payload.to_string())
        .assert()
        .get_output()
        .clone();
    let stdout = serde_json::from_slice(&out.stdout)
        .unwrap_or_else(|e| panic!("{e}: {}", String::from_utf8_lossy(&out.stderr)));
    (out.status.success(), stdout)
}

/// Guests 100 (on n1) and 101 (on n2) in one nightly job on the shared storage `backups`, each with an archive one
/// day and one of 5 hours ago; guest 102 in no job; storage half full; Ceph as the live cluster is after every
/// backup night: only its slow-write warning.
fn healthy() -> Value {
    let archive = |vmid: u64, hours: i64| json!({"content": "backup", "vmid": vmid, "ctime": NOW - hours * HOUR});
    let row = json!({"storage": "backups", "active": 1, "shared": 1, "content": "backup"});
    json!({
        "now": NOW,
        "nodes": [{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"}],
        "jobs": [{"id": "j1", "type": "vzdump", "enabled": 1, "storage": "backups", "vmid": "100,101"}],
        "vms": [
            {"vmid": 100, "name": "vault", "node": "n1"},
            {"vmid": 101, "name": "login", "node": "n2"},
            {"vmid": 102, "name": "spare", "node": "n2"}
        ],
        "storage_listings": [
            {"item": "n1", "status": 200, "json": {"data": [row]}},
            {"item": "n2", "status": 200, "json": {"data": [row]}}
        ],
        "plan": {"ceph": true, "reads": [{"node": "n1", "storage": "backups", "status": {"total": 100, "used": 50}}]},
        "content_reads": [{"item": {"node": "n1", "storage": "backups"}, "status": 200, "json": {"data": [
            archive(100, 5), archive(100, 29), archive(101, 29), archive(101, 5)
        ]}}],
        "ceph_status": {"status": 200, "json": {"data": {"health": {"status": "HEALTH_WARN",
            "checks": {"BLUESTORE_SLOW_OP_ALERT": {"severity": "HEALTH_WARN"}}}}}},
        "ceph_disks": {"status": 200, "json": {"data": {"root": {"children": [{"type": "root", "name": "default",
            "children": [{"type": "host", "name": "n1", "children": [
                {"type": "osd", "name": "osd.1", "status": "up", "in": 1}]}]}]}}}}
    })
}

/// `healthy()` with the value at `pointer` replaced.
fn with(pointer: &str, value: Value) -> Value {
    let mut payload = healthy();
    *payload
        .pointer_mut(pointer)
        .unwrap_or_else(|| panic!("no {pointer}")) = value;
    payload
}

#[test]
fn fresh_backups_pass_and_a_guest_in_no_job_is_only_listed() {
    let ceph_ok = with(
        "/ceph_status/json/data/health",
        json!({"status": "HEALTH_OK", "checks": {}}),
    );
    for payload in [healthy(), ceph_ok] {
        let (ok, out) = run(&payload);
        assert!(ok, "{out}");
        assert_eq!(
            out,
            json!({"failures": [], "not_backed_up": ["spare (102)"]})
        );
    }
}

#[test]
fn each_fault_is_the_one_failure_named() {
    let old = |hours: i64| {
        json!([
            {"content": "backup", "vmid": 100, "ctime": NOW - 5 * HOUR},
            {"content": "backup", "vmid": 101, "ctime": NOW - hours * HOUR}
        ])
    };
    let archives = "/content_reads/0/json/data";
    for (payload, expected) in [
        // One night missed: the newest archive is last night's but one.
        (
            with(archives, old(29)),
            "login (101) was last backed up 1.2 days ago",
        ),
        (
            with(
                archives,
                json!([{"content": "backup", "vmid": 100, "ctime": NOW}]),
            ),
            "login (101) has no backup on backups",
        ),
        // vzdump fails on a listed guest that was deleted.
        (
            with("/jobs/0/vmid", json!("100,101,900")),
            "guest 900, which Proxmox does not list, has no backup on backups",
        ),
        // The storage is mounted on one node only, so the other node's guest cannot be backed up tonight.
        (
            with("/storage_listings/1/json/data/0/active", json!(0)),
            "storage backups is not active on n2",
        ),
        (
            with("/plan/reads/0/status/used", json!(80)),
            "storage backups is 80% full",
        ),
        (
            with("/plan/reads/0/status/total", json!(0)),
            "storage backups reports no size",
        ),
        (
            with(
                "/ceph_status/json/data/health",
                json!({"status": "HEALTH_WARN", "checks": {"OSD_NEARFULL": {"severity": "HEALTH_WARN"}}}),
            ),
            "Ceph reports HEALTH_WARN: OSD_NEARFULL",
        ),
        // The ignored slow-write warning hides no other one.
        (
            with(
                "/ceph_status/json/data/health",
                json!({"status": "HEALTH_WARN", "checks": {"BLUESTORE_SLOW_OP_ALERT": {}, "SLOW_OPS": {}}}),
            ),
            "Ceph reports HEALTH_WARN: SLOW_OPS",
        ),
        // A health that names no check still fails.
        (
            with(
                "/ceph_status/json/data/health",
                json!({"status": "HEALTH_WARN", "checks": {}}),
            ),
            "Ceph reports HEALTH_WARN: no check named",
        ),
        (
            with(
                "/ceph_status/json/data/health",
                json!({"status": "HEALTH_WARN", "checks": null}),
            ),
            "Ceph reports HEALTH_WARN: no check named",
        ),
        (
            with("/ceph_status", json!({"status": 403})),
            "the Ceph health could not be read (status 403)",
        ),
        // Ceph's own health does not name a disk it has marked `out`.
        (
            with(
                "/ceph_disks/json/data/root/children/0/children/0/children/0",
                json!({"type": "osd", "name": "osd.1", "status": "down", "in": 0}),
            ),
            "Ceph disk osd.1 on n1 is down",
        ),
        (
            with("/ceph_disks/json/data/root/children", json!([])),
            "the Ceph disks could not be read (status 200)",
        ),
        // Refused, so the guests' archives are unknown, not missing.
        (
            with("/content_reads/0/status", json!(403)),
            "The Proxmox token may not read backups on storage backups (needs Datastore.Audit there)",
        ),
        (
            with("/content_reads/0/status", json!(500)),
            "Proxmox answered 500 reading backups on storage backups",
        ),
        (
            with("/jobs/0/enabled", json!(0)),
            "no backup job is enabled",
        ),
        (
            with("/jobs/0/storage", json!("")),
            "backup job j1 names no storage",
        ),
    ] {
        let (ok, out) = run(&payload);
        assert!(ok, "{out}");
        assert_eq!(out["failures"], json!([expected]), "{out}");
    }
}

#[test]
fn an_archive_of_23_hours_is_fresh_and_one_of_25_is_not() {
    for (hours, failures) in [(23, 0), (25, 1)] {
        let mut payload = healthy();
        for archive in payload["content_reads"][0]["json"]["data"]
            .as_array_mut()
            .unwrap()
        {
            if archive["vmid"] == 101 {
                archive["ctime"] = json!(NOW - hours * HOUR);
            }
        }
        let (_, out) = run(&payload);
        assert_eq!(
            out["failures"].as_array().unwrap().len(),
            failures,
            "{hours} h: {out}"
        );
    }
}

#[test]
fn a_job_without_a_guest_list_is_incomplete_while_a_node_is_offline() {
    let incomplete = "backup job j1 selects its guests by all and n3 is not online, so a guest there may be missing from \
                      this check";
    let all = json!({"id": "j1", "storage": "backups", "all": 1, "exclude": "102"});
    // A job pinned to an online node backs up that node's guests only.
    let pinned = json!({"id": "j1", "storage": "backups", "all": 1, "node": "n1"});
    let list = json!({"id": "j1", "storage": "backups", "vmid": "100,101"});
    for (job, offline, failures) in [
        (all.clone(), true, json!([incomplete])),
        (all, false, json!([])),
        (list, true, json!([])),
        (pinned, true, json!([])),
    ] {
        let mut payload = with("/jobs/0", job.clone());
        if offline {
            payload["nodes"]
                .as_array_mut()
                .unwrap()
                .push(json!({"node": "n3", "status": "offline"}));
        }
        let (ok, out) = run(&payload);
        assert!(ok, "{out}");
        assert_eq!(out["failures"], failures, "{job} offline={offline}: {out}");
    }
}

#[test]
fn a_storage_only_a_disabled_job_names_is_not_judged() {
    let mut payload = healthy();
    payload["content_reads"]
        .as_array_mut()
        .unwrap()
        .push(json!({"item": {"node": "n1", "storage": "old"}, "status": 403}));
    let (ok, out) = run(&payload);
    assert!(ok, "{out}");
    assert_eq!(out["failures"], json!([]));
}
