//! The playbook tier of `platform/playbooks/start-down-ceph-disks.yml` (AC-1736).
//!
//! The play runs through ansible-playbook on localhost against a fake Proxmox API. The OpenBao read is replaced by
//! fixed values, and the transport and HTTPS refusals by no-ops, because the fake speaks HTTP on loopback.
//!
//! - A disk that is down on an online node is started on its own node, also when Ceph already marked it `out`.
//! - Nothing is started when every disk is up, when the disk's node is offline, while `noout` is set, or in check
//!   mode.
//! - Each start that Proxmox refuses, that fails, or that never ends is named, and the run is red.
//! - A tree in which the play finds no disk ends the run red: it would otherwise read as "every disk is up".

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, seed};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/start-down-ceph-disks.yml";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const UPID: &str = "UPID:n2:0001:srvstart:osd.2:t@pve!x:";

/// The play, with the credentials fixed and the address refusals dropped.
fn play(url: &str) -> Value {
    let mut play = playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the start play");
    for task in play["tasks"].as_array_mut().expect("tasks") {
        let name = task["name"].as_str().unwrap_or_default().to_owned();
        match name.as_str() {
            "Read Proxmox API credentials from OpenBao" => {
                *task = json!({"name": name, "ansible.builtin.set_fact": {"_pve_data": {
                    "url": url, "token_id": "t@pve!x", "api_token": SECRET}}, "no_log": true});
            }
            "Refuse public cleartext OpenBao transport" | "Require Proxmox API over HTTPS" => {
                *task = json!({"name": name, "ansible.builtin.meta": "noop"});
            }
            // The production wait is a minute; the case that never ends would take all of it.
            "Wait for each start to end" => {
                task["retries"] = json!(1);
                task["delay"] = json!(0);
            }
            _ => {}
        }
    }
    play
}

/// A cluster of two nodes, osd.1 up on n1 and osd.2 on n2.
struct Cluster {
    /// The status of node n2.
    node: &'static str,
    /// The status of osd.2, and whether Ceph counts it `in`.
    osd: &'static str,
    osd_in: u8,
    flags: &'static str,
    /// How the start task ends.
    exit: &'static str,
    /// Whether the hosts sit under the `default` root, as Proxmox answers.
    default_root: bool,
}

const DOWN: Cluster = Cluster {
    node: "online",
    osd: "down",
    osd_in: 0,
    flags: "sortbitwise",
    exit: "OK",
    default_root: true,
};

/// One run against `cluster`. Returns (green, output, every POST as "path body").
fn run(cluster: &Cluster, check: bool) -> (bool, String, Vec<String>) {
    let server = Server::start();
    let hosts = json!([
        {"type": "host", "name": "n1", "children": [{"type": "osd", "name": "osd.1", "status": "up", "in": 1}]},
        {"type": "host", "name": "n2", "children": [
            {"type": "osd", "name": "osd.2", "status": cluster.osd, "in": cluster.osd_in}]}
    ]);
    let children = if cluster.default_root {
        json!([{"type": "root", "name": "default", "children": hosts}])
    } else {
        hosts
    };
    let tree = json!({"flags": cluster.flags, "root": {"children": children}});
    for (path, data) in [
        (
            "nodes",
            json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": cluster.node}]),
        ),
        ("nodes/n1/ceph/osd", tree),
    ] {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(format!("/api2/json/{path}")))
                .respond_with(seed::reply(200, &json!({"data": data}))),
        );
    }
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path_regex(
                "^/api2/json/nodes/n2/tasks/.+/status$",
            ))
            .respond_with(seed::reply(
                200,
                &json!({"data": {"status": "stopped", "exitstatus": cluster.exit}}),
            )),
    );
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path("/api2/json/nodes/n2/ceph/start"))
            .respond_with(seed::reply(200, &json!({"data": UPID}))),
    );
    let (green, out) = exec(&server, check);
    let posts = server
        .requests()
        .iter()
        .filter(|r| r.method.as_str() != "GET")
        .map(|r| format!("{} {}", seed::record(r).1, String::from_utf8_lossy(&r.body)))
        .collect();
    (green, out, posts)
}

/// Runs the play against `server`; returns (green, output).
fn exec(server: &Server, check: bool) -> (bool, String) {
    let tmp = TempDir::new().unwrap();
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": {"ansible_connection": "local"}}}}),
    );
    let path = playbook::write(tmp.path(), "play.json", &json!([play(&server.url())]));
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    let out = process::output_text(&output);
    seed::assert_never_printed(&out, &[("api_token", SECRET)]);
    (output.status.success(), out)
}

#[test]
fn a_down_disk_is_started_on_its_node_whether_in_or_out() {
    for osd_in in [0, 1] {
        let (green, out, posts) = run(&Cluster { osd_in, ..DOWN }, false);
        assert!(green, "in={osd_in}: {out}");
        assert_eq!(
            posts,
            ["/api2/json/nodes/n2/ceph/start service=osd.2"],
            "in={osd_in}"
        );
        assert!(out.contains("starting: osd.2 on n2"), "{out}");
    }
}

#[test]
fn nothing_is_started_when_it_should_stay_as_it_is() {
    for (cluster, check, said) in [
        (
            Cluster { osd: "up", ..DOWN },
            false,
            "every Ceph disk on an online node is up",
        ),
        (
            Cluster {
                node: "offline",
                ..DOWN
            },
            false,
            "every Ceph disk on an online node is up",
        ),
        (
            Cluster {
                flags: "sortbitwise,noout",
                ..DOWN
            },
            false,
            "noout is set, so nothing is started: osd.2 on n2",
        ),
        (DOWN, true, "would start: osd.2 on n2"),
    ] {
        let (green, out, posts) = run(&cluster, check);
        assert!(green, "{said}: {out}");
        assert!(out.contains(said), "{said}: {out}");
        assert!(posts.is_empty(), "{said}: {posts:?}");
    }
}

#[test]
fn a_start_that_fails_is_red_and_names_the_disk() {
    let refused = Cluster {
        exit: "command failed: exit code 1",
        ..DOWN
    };
    let (green, out, posts) = run(&refused, false);
    assert!(!green, "{out}");
    assert_eq!(posts.len(), 1);
    assert!(
        out.contains("osd.2 on n2 did not start: command failed: exit code 1"),
        "{out}"
    );
}

#[test]
fn every_start_that_did_not_work_is_named_and_the_accepted_ones_are_still_followed() {
    let server = Server::start();
    let osd = |id: u8| json!({"type": "osd", "name": format!("osd.{id}"), "status": "down"});
    let get = |path: &str, data: Value| {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(format!("/api2/json/{path}")))
                .respond_with(seed::reply(200, &json!({"data": data}))),
        );
    };
    let node = |n: &str| json!({"node": n, "status": "online"});
    let host = |n: &str, id: u8| json!({"type": "host", "name": n, "children": [osd(id)]});
    get("nodes", json!([node("n1"), node("n2"), node("n3")]));
    get(
        "nodes/n1/ceph/osd",
        json!({"root": {"children": [{"type": "root", "name": "default",
            "children": [host("n1", 1), host("n2", 2), host("n3", 3)]}]}}),
    );
    // osd.1 is refused, osd.2 is accepted and never ends, osd.3 is accepted and fails.
    for (n, status) in [("n1", 500), ("n2", 200), ("n3", 200)] {
        server.mount(
            Mock::given(matchers::method("POST"))
                .and(matchers::path(format!("/api2/json/nodes/{n}/ceph/start")))
                .respond_with(seed::reply(status, &json!({"data": n}))),
        );
    }
    get("nodes/n2/tasks/n2/status", json!({"status": "running"}));
    get(
        "nodes/n3/tasks/n3/status",
        json!({"status": "stopped", "exitstatus": "exit code 1"}),
    );
    let (green, out) = exec(&server, false);
    assert!(!green, "{out}");
    for said in [
        "osd.1 on n1 did not start: Proxmox answered the request with status 500",
        "osd.2 on n2 did not start: no result within a minute",
        "osd.3 on n3 did not start: exit code 1",
    ] {
        assert!(out.contains(said), "{said}: {out}");
    }
}

#[test]
fn a_tree_without_a_disk_is_red_instead_of_every_disk_is_up() {
    let other_shape = Cluster {
        default_root: false,
        ..DOWN
    };
    let (green, out, posts) = run(&other_shape, false);
    assert!(!green, "{out}");
    assert!(posts.is_empty(), "{posts:?}");
    assert!(out.contains("lists no disk on an online node"), "{out}");
}
