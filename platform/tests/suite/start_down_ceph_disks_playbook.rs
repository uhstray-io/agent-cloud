//! The playbook tier of `platform/playbooks/start-down-ceph-disks.yml` (AC-1736).
//!
//! The play runs through ansible-playbook on localhost against a fake Proxmox API. The OpenBao read is replaced by
//! fixed values, and the transport and HTTPS refusals by no-ops, because the fake speaks HTTP on loopback.
//!
//! - A disk that is down on an online node is started on its own node, also when Ceph already marked it `out`.
//! - Nothing is started when every disk is up, when the disk's node is offline, while `noout` is set, or in check
//!   mode.
//! - A start that Proxmox reports as failed ends the run red and names the disk.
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
    let posts = server
        .requests()
        .iter()
        .filter(|r| r.method.as_str() != "GET")
        .map(|r| format!("{} {}", seed::record(r).1, String::from_utf8_lossy(&r.body)))
        .collect();
    (output.status.success(), out, posts)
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
