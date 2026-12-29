//! The program that removes retired nodes from the Proxmox cluster,
//! `platform/playbooks/files/remove_proxmox_nodes.py` (cli tier, AC-1828).
//!
//! Each test sends the program to `python3 -` over stdin, as the playbook does, with `--root` set to a temporary
//! folder that is laid out as a Proxmox node. `pvesh`, `pvecm` and `ping` are stubs that read and change the state in
//! that folder and write each call to one log, so a test sees the order of the calls. The stubs prove what the program
//! decides from an answer. They do not prove that a real cluster gives that answer.
//!
//! The cluster: n1, n2 and n3 stay; n4 (guest 101) and n5 (no guest) go away and are offline. Each refusal test
//! changes one thing in that state and expects exactly one reason, so only the check under test can give it.

use agent_cloud_tests::process::{self, fake_bin, scrubbed};
use agent_cloud_tests::{repo, seed};
use serde_json::{Value, json};
use std::ffi::OsString;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use tempfile::TempDir;

pub(crate) const PROGRAM: &str = "platform/playbooks/files/remove_proxmox_nodes.py";
const COPIES: &str = "root/agent-cloud-removed-nodes";
const KEYS: &str = "etc/pve/priv/authorized_keys";
pub(crate) const SECRETS: [(&str, &str); 3] = [
    ("cipassword", "FAKE-CI-PASSWORD"),
    ("sshkeys", "SENTINEL-SSH-KEY"),
    ("the text of a line", "SENTINEL-LINE"),
];
/// The root keys of n4 and n5, one with a domain, between lines that stay.
const KEY_LINES: &str = "# SENTINEL-LINE\nssh-rsa SENTINEL-SSH-KEY root@n1\nssh-rsa SENTINEL-SSH-KEY root@n4\n\
ssh-rsa SENTINEL-SSH-KEY root@n40\nssh-rsa SENTINEL-SSH-KEY root@n5.example\n\
from=\"192.0.2.0/24\",command=\"x root@n4\" ssh-ed25519 SENTINEL-SSH-KEY admin@n4\n";
const KEY_LINES_AFTER: &str = "# SENTINEL-LINE\nssh-rsa SENTINEL-SSH-KEY root@n1\n\
ssh-rsa SENTINEL-SSH-KEY root@n40\n\
from=\"192.0.2.0/24\",command=\"x root@n4\" ssh-ed25519 SENTINEL-SSH-KEY admin@n4\n";
const GUEST: &str = "#SENTINEL-LINE note\nagent: 1\ncipassword: FAKE-CI-PASSWORD\ncores: 2\nide2: none,media=cdrom\n\
memory: 4096\nname: web\nonboot: 1\nscsi0: local:101/vm-101-disk-0.qcow2,size=32G\nscsihw: virtio-scsi-pci\n\
sshkeys: SENTINEL-SSH-KEY\nunused0: local:101/vm-101-disk-1.qcow2\n\n[before]\nmemory: 1024\n\
scsi1: local:101/vm-101-disk-9.qcow2,size=1G\n";

/// `pvecm delnode` as the program sees it: it changes corosync.conf and the node list, and its exit code is 1.
/// The file `stuck` makes it change nothing; `loses_quorum` makes the cluster lose quorum with the removal;
/// `adds_guest` puts the config of a guest that no plan listed into the folder of n4.
const PVECM: &str = r##"echo "pvecm $*" >> "$STATE/log"
echo "could not kill node (error = cs_err_not_exist)" >&2
[ -e "$STATE/stuck" ] && exit 1
python3 - "$STATE" "$2" <<'PY'
import json, os, sys
state, gone = sys.argv[1:]
def change(name, edit):
    path = os.path.join(state, name)
    with open(path) as handle:
        rows = json.load(handle)
    with open(path, "w") as handle:
        json.dump(edit(rows), handle)
change("status.json", lambda rows: [row for row in rows if row["name"] != gone])
change("nodes.json", lambda rows: [row for row in rows if row["name"] != gone])
if os.path.exists(os.path.join(state, "loses_quorum")):
    change("status.json", lambda rows: [dict(row, quorate=0) if row["type"] == "cluster" else row for row in rows])
if os.path.exists(os.path.join(state, "adds_guest")):
    with open(os.path.join(state, "node/etc/pve/nodes/n4/lxc/102.conf"), "w") as handle:
        handle.write("hostname: late\n")
with open(os.path.join(state, "node/etc/pve/corosync.conf"), "a") as handle:
    handle.write("# without " + gone + "\n")
PY
exit 1
"##;

/// A cluster in a temporary folder, and the PATH with the three stubs first.
pub(crate) struct Pve {
    tmp: TempDir,
    path: OsString,
}

impl Pve {
    pub(crate) fn new() -> Pve {
        let tmp = TempDir::new().unwrap();
        let state = tmp.path().display().to_string();
        let with_state = |body: &str| format!("STATE='{state}'\n{body}");
        let pvesh = with_state(
            r#"case "$*" in
"get /cluster/status --output-format json") cat "$STATE/status.json" ;;
"get /cluster/config/nodes --output-format json") cat "$STATE/nodes.json" ;;
*) echo "unexpected: $*" >&2; exit 2 ;;
esac
"#,
        );
        let ping = with_state(
            r#"echo "ping $*" >> "$STATE/log"
exit "$(cat "$STATE/ping_exit")"
"#,
        );
        let path = fake_bin(
            tmp.path(),
            &[
                ("pvesh", &pvesh),
                ("ping", &ping),
                ("pvecm", &with_state(PVECM)),
                ("sshpass", "exit 0\n"),
            ],
        );
        let pve = Pve { tmp, path };
        let node = |name: &str, id: u8, online: u8| {
            let mut row = json!({"type": "node", "name": name, "online": online, "local": u8::from(id == 1), "nodeid": id});
            if online == 1 {
                row["ip"] = json!(format!("192.0.2.{id}"));
            }
            row
        };
        pve.set_status(json!([
            {"type": "cluster", "name": "lab", "quorate": 1, "nodes": 5},
            node("n1", 1, 1), node("n2", 2, 1), node("n3", 3, 1), node("n4", 4, 0), node("n5", 5, 0),
        ]));
        pve.set_nodes(Value::Array(
            (1..=5)
                .map(|id| json!({"node": format!("n{id}"), "name": format!("n{id}"), "nodeid": id.to_string(), "ring0_addr": format!("192.0.2.{id}")}))
                .collect(),
        ));
        pve.state("ping_exit", "1");
        pve.state("log", "");
        for id in 1..=5 {
            for kind in ["qemu-server", "lxc"] {
                std::fs::create_dir_all(pve.at(&format!("etc/pve/nodes/n{id}/{kind}"))).unwrap();
            }
        }
        pve.file("etc/pve/corosync.conf", "nodelist\n");
        pve.file("etc/pve/nodes/n4/qemu-server/101.conf", GUEST);
        pve.file(
            "etc/pve/nodes/n1/qemu-server/201.conf",
            "name: app\nonboot: 1\n",
        );
        pve.file(KEYS, KEY_LINES);
        // Near misses that name nothing that goes away: they pass in every test.
        pve.file(
            "etc/pve/storage.cfg",
            "dir: n4-ssd\n\tnodes n1,n40,old-n5\n",
        );
        pve.file("etc/pve/jobs.cfg", "vzdump: backup\n\tvmid 1010,2101\n");
        pve
    }

    fn state(&self, name: &str, text: &str) {
        std::fs::write(self.tmp.path().join(name), text).unwrap();
    }

    fn set_status(&self, rows: Value) {
        self.state("status.json", &rows.to_string());
    }

    fn set_nodes(&self, rows: Value) {
        self.state("nodes.json", &rows.to_string());
    }

    fn rows(&self, name: &str) -> Value {
        serde_json::from_str(&std::fs::read_to_string(self.tmp.path().join(name)).unwrap()).unwrap()
    }

    /// Changes one field of the row of `name` in `status.json` or `nodes.json`.
    pub(crate) fn change(&self, file: &str, name: &str, field: &str, value: Value) {
        let mut rows = self.rows(file);
        let row = rows
            .as_array_mut()
            .unwrap()
            .iter_mut()
            .find(|row| row["name"] == name)
            .unwrap();
        if value.is_null() {
            row.as_object_mut().unwrap().remove(field).unwrap();
        } else {
            row[field] = value;
        }
        self.state(file, &rows.to_string());
    }

    pub(crate) fn root(&self) -> PathBuf {
        self.tmp.path().join("node")
    }

    pub(crate) fn path_env(&self) -> &OsString {
        &self.path
    }

    fn at(&self, file: &str) -> PathBuf {
        self.root().join(file)
    }

    pub(crate) fn file(&self, file: &str, text: &str) {
        let path = self.at(file);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    }

    /// The calls of `pvecm`, in order.
    pub(crate) fn removals(&self) -> Vec<String> {
        self.log()
            .into_iter()
            .filter(|l| l.starts_with("pvecm"))
            .collect()
    }

    fn log(&self) -> Vec<String> {
        let log = std::fs::read_to_string(self.tmp.path().join("log")).unwrap();
        log.lines().map(str::to_owned).collect()
    }

    pub(crate) fn folders(&self) -> Vec<String> {
        let mut found: Vec<String> = std::fs::read_dir(self.at("etc/pve/nodes"))
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        found.sort();
        found
    }

    /// Sends the program to `python3 -` over stdin, as the playbook does. The state file `patch`, when there is one,
    /// holds Python that runs before `main`.
    fn send(&self, mode: &str, config: &Value) -> std::process::Output {
        let main = "if __name__ ==";
        let program = std::fs::read_to_string(repo::path(PROGRAM)).unwrap();
        let patch = std::fs::read_to_string(self.tmp.path().join("patch")).unwrap_or_default();
        scrubbed("python3", self.tmp.path())
            .env("PATH", &self.path)
            .args(["-", mode, &config.to_string(), "--wait", "1", "--root"])
            .arg(self.root())
            .write_stdin(program.replacen(main, &format!("{patch}\n{main}"), 1))
            .assert()
            .get_output()
            .clone()
    }

    /// Runs the program; returns whether it exited 0 and its JSON document.
    fn run_with(&self, mode: &str, guests: Value, confirm: &str) -> (bool, Value) {
        let config = json!({"remove": ["n4", "n5"], "keep": ["n1", "n2", "n3"], "guests": guests, "confirm": confirm});
        let out = self.send(mode, &config);
        let text = process::output_text(&out);
        seed::assert_never_printed(&text, &SECRETS);
        let answer = serde_json::from_slice(&out.stdout).unwrap_or_else(|e| panic!("{e}: {text}"));
        (out.status.success(), answer)
    }

    fn plan(&self) -> Value {
        let (ok, plan) = self.run_with("plan", json!([101]), "");
        assert!(ok, "{plan}");
        plan
    }

    /// Plans, then applies with the sha256 of that plan.
    fn confirmed(&self) -> (bool, Value) {
        let sha = self.plan()["sha256"].as_str().unwrap().to_owned();
        self.run_with("apply", json!([101]), &sha)
    }

    /// `plan` and `apply` both refuse with exactly `reasons`, and no node is removed.
    fn refuses_for(&self, guests: Value, reasons: &[&str]) {
        for mode in ["plan", "apply"] {
            let (ok, answer) = self.run_with(mode, guests.clone(), "");
            assert!(!ok, "{mode}: {answer}");
            assert_eq!(answer, json!({ "refused": reasons }), "{mode}");
        }
        assert!(self.removals().is_empty());
        assert!(!self.at(COPIES).exists());
    }

    fn refuses(&self, reasons: &[&str]) {
        self.refuses_for(json!([101]), reasons);
    }
}

const ALL: [&str; 5] = ["n1", "n2", "n3", "n4", "n5"];
const COPY_STEP: &str = "copy the files that change or go away";
const KEYS_STEP: &str =
    "remove the root keys of the removed nodes from /etc/pve/priv/authorized_keys";

#[test]
fn check_a_refuses_a_cluster_that_is_not_quorate() {
    let pve = Pve::new();
    pve.change("status.json", "lab", "quorate", json!(0));
    pve.refuses(&["The cluster is not quorate."]);
}

#[test]
fn check_a_refuses_to_run_on_a_node_that_does_not_stay() {
    let pve = Pve::new();
    pve.change("status.json", "n1", "local", json!(0));
    pve.change("status.json", "n4", "local", json!(1));
    pve.refuses(&["This node (n4) is not one of the nodes that stay."]);
}

#[test]
fn check_b_refuses_a_node_that_no_list_declares() {
    let pve = Pve::new();
    let mut rows = pve.rows("nodes.json");
    rows.as_array_mut()
        .unwrap()
        .push(json!({"node": "n6", "name": "n6", "nodeid": "6", "ring0_addr": "192.0.2.6"}));
    pve.set_nodes(rows);
    pve.refuses(&["The cluster has nodes that no list declares: n6."]);
}

#[test]
fn check_b_refuses_when_a_staying_node_is_not_in_the_node_list() {
    let pve = Pve::new();
    let mut rows = pve.rows("nodes.json");
    rows.as_array_mut()
        .unwrap()
        .retain(|row| row["name"] != "n3");
    pve.set_nodes(rows);
    pve.refuses(&["Nodes that stay are not in the node list of the cluster: n3."]);
}

#[test]
fn check_b_refuses_when_a_staying_node_is_offline() {
    let pve = Pve::new();
    pve.change("status.json", "n2", "online", json!(0));
    pve.refuses(&["The node n2 stays but is not online."]);
}

#[test]
fn check_c_refuses_a_retired_node_that_is_online() {
    let pve = Pve::new();
    pve.change("status.json", "n4", "online", json!(1));
    pve.refuses(&["The cluster does not report the node n4 as offline."]);
}

#[test]
fn check_c_refuses_a_retired_node_that_answers_a_ping_to_its_ring0_addr() {
    let pve = Pve::new();
    pve.change("nodes.json", "n5", "ring0_addr", json!("192.0.2.55"));
    pve.state("ping_exit", "0");
    pve.refuses(&[
        "The node n4 answers a ping, so it has power.",
        "The node n5 answers a ping, so it has power.",
    ]);
    assert_eq!(
        pve.log()[..2],
        ["ping -c 1 -W 2 192.0.2.4", "ping -c 1 -W 2 192.0.2.55"]
    );
}

#[test]
fn check_c_refuses_when_the_ping_itself_fails() {
    let pve = Pve::new();
    pve.state("ping_exit", "2");
    pve.refuses(&[
        "The ping to the node n4 failed to run, so its power state is not known.",
        "The ping to the node n5 failed to run, so its power state is not known.",
    ]);
}

#[test]
fn check_c_refuses_a_retired_node_without_ring0_addr() {
    let pve = Pve::new();
    pve.change("nodes.json", "n5", "ring0_addr", Value::Null);
    pve.refuses(&["The node n5 has no usable ring0_addr, so its power state cannot be checked."]);
}

#[test]
fn check_d_refuses_an_undeclared_guest_on_a_retired_node() {
    let pve = Pve::new();
    pve.file("etc/pve/nodes/n5/lxc/102.conf", "hostname: cache\n");
    pve.refuses(&["The guest 102 on the node n5 is not declared to be removed."]);
}

#[test]
fn check_d_refuses_a_declared_guest_that_is_on_a_staying_node() {
    let pve = Pve::new();
    pve.refuses_for(
        json!([101, 201]),
        &["The guest 201 is declared to be removed, but it is on the node n1."],
    );
}

#[test]
fn check_d_accepts_a_declared_guest_that_no_longer_exists() {
    let pve = Pve::new();
    let (ok, plan) = pve.run_with("plan", json!([101, 999]), "");
    assert!(ok, "{plan}");
}

#[test]
fn check_e_refuses_each_cluster_file_that_names_a_retired_node() {
    for file in [
        "storage.cfg",
        "ceph.conf",
        "vzdump.cron",
        "ha/groups.cfg",
        "sdn/zones.cfg",
        "mapping/pci.cfg",
        "firewall/cluster.fw",
    ] {
        let pve = Pve::new();
        pve.file(&format!("etc/pve/{file}"), "first\nSENTINEL-LINE n1,n4\n");
        pve.refuses(&[&format!("/etc/pve/{file} line 2 still names the node n4.")]);
    }
}

#[test]
fn check_f_refuses_each_job_file_that_names_a_removed_guest() {
    for file in [
        "jobs.cfg",
        "vzdump.cron",
        "replication.cfg",
        "ha/resources.cfg",
    ] {
        let pve = Pve::new();
        pve.file(&format!("etc/pve/{file}"), "SENTINEL-LINE 1010,101\n");
        pve.refuses(&[&format!(
            "/etc/pve/{file} line 1 still names the guest 101."
        )]);
    }
}

#[test]
fn check_f_gives_only_a_notice_for_a_pool_that_names_a_removed_guest() {
    let pve = Pve::new();
    let sha = pve.plan()["sha256"].clone();
    pve.file("etc/pve/user.cfg", "pool:lab::101,201:\n");
    let plan = pve.plan();
    assert_eq!(
        plan["notices"],
        json!(["/etc/pve/user.cfg line 1 still names the guest 101."])
    );
    assert_eq!(plan["sha256"], sha, "a notice is not part of the sha256");
}

#[test]
fn check_g_refuses_a_staying_vm_that_starts_at_boot_with_a_cd() {
    let pve = Pve::new();
    pve.file(
        "etc/pve/nodes/n2/qemu-server/202.conf",
        "onboot: 1\nide2: SENTINEL-LINE:iso/a.iso,media=cdrom\nsata1: file=b:iso/b.iso,media=cdrom\n",
    );
    pve.refuses(&[
        "The VM 202 starts at boot and holds a CD in ide2.",
        "The VM 202 starts at boot and holds a CD in sata1.",
    ]);
}

#[test]
fn check_g_accepts_a_vm_whose_cd_cannot_stop_its_start() {
    for config in [
        "ide2: a:iso/a.iso,media=cdrom\n",
        "onboot: 0\nide2: a:iso/a.iso,media=cdrom\n",
        "onboot: 1\nide2: none,media=cdrom\n",
        "onboot: 1\nide2: cdrom,media=cdrom\n",
        "onboot: 1\nide2: local-lvm:vm-202-cloudinit,media=cdrom\n",
        "onboot: 1\nide2: local:202/vm-202-cloudinit.qcow2,media=cdrom,size=4M\n",
        "onboot: 1\nscsi0: local-lvm:vm-202-disk-0,size=8G\n",
        "onboot: 1\n\n[before]\nide2: a:iso/a.iso,media=cdrom\n",
    ] {
        let pve = Pve::new();
        pve.file("etc/pve/nodes/n2/qemu-server/202.conf", config);
        let (ok, plan) = pve.run_with("plan", json!([101]), "");
        assert!(ok, "{config}: {plan}");
    }
}

#[test]
fn a_retired_node_without_a_root_key_gives_a_notice() {
    for keys in [Some("ssh-rsa SENTINEL-SSH-KEY root@n4\n"), None] {
        let pve = Pve::new();
        match keys {
            Some(text) => pve.file(KEYS, text),
            None => std::fs::remove_file(pve.at(KEYS)).unwrap(),
        }
        let notice = |node: &str| {
            format!(
                "No line of /etc/pve/priv/authorized_keys ends with root@{node}. \
                 A key of this node under another name stays valid."
            )
        };
        let expected = match keys {
            Some(_) => vec![notice("n5")],
            None => vec![notice("n4"), notice("n5")],
        };
        assert_eq!(pve.plan()["notices"], json!(expected));
    }
}

#[test]
fn a_root_key_that_is_left_alone_is_still_removed() {
    // Arrange: the nodes and their folders are gone, as after a run that stopped before the keys.
    let pve = Pve::new();
    let (ok, answer) = pve.confirmed();
    assert!(ok, "{answer}");
    pve.file(KEYS, KEY_LINES);
    // Act
    let (ok, answer) = pve.confirmed();
    // Assert
    assert!(ok, "{answer}");
    assert_eq!(answer["done"], json!([COPY_STEP, KEYS_STEP]));
    assert_eq!(
        std::fs::read_to_string(pve.at(KEYS)).unwrap(),
        KEY_LINES_AFTER
    );
    assert_eq!(pve.removals().len(), 2);
}

#[test]
fn every_reason_is_refused_at_once() {
    let pve = Pve::new();
    pve.change("status.json", "lab", "quorate", json!(0));
    pve.change("nodes.json", "n4", "ring0_addr", Value::Null);
    pve.file("etc/pve/ha/resources.cfg", "vm: 101\n");
    pve.refuses(&[
        "The cluster is not quorate.",
        "The node n4 has no usable ring0_addr, so its power state cannot be checked.",
        "/etc/pve/ha/resources.cfg line 1 still names the guest 101.",
    ]);
}

#[test]
fn the_plan_holds_the_nodes_the_guest_and_its_disks_and_nothing_else_of_its_config() {
    // `run_with` asserts that the cloud-init password and the key are not printed.
    let pve = Pve::new();
    let mut plan = pve.plan();
    let sha = plan.as_object_mut().unwrap().remove("sha256").unwrap();
    assert_eq!(sha.as_str().unwrap().len(), 64);
    assert_eq!(
        plan,
        json!({
            "nodes": [
                {"name": "n4", "nodeid": "4", "in_node_list": true, "folder_exists": true, "root_keys": 1},
                {"name": "n5", "nodeid": "5", "in_node_list": true, "folder_exists": true, "root_keys": 1},
            ],
            "guests": [{"vmid": 101, "node": "n4", "name": "web", "memory": "4096", "disks": [
                "ide2: none,media=cdrom",
                "scsi0: local:101/vm-101-disk-0.qcow2,size=32G",
                "unused0: local:101/vm-101-disk-1.qcow2",
            ]}],
            "nothing_to_do": false,
            "votes": "With one vote per node, the cluster needs 3 of 5 votes now and 2 of 3 after the removal.",
            "notices": [],
        })
    );
    assert!(!pve.at("root").exists(), "a plan writes nothing");
}

#[test]
fn apply_refuses_a_missing_or_wrong_sha256() {
    let pve = Pve::new();
    let sha = pve.plan()["sha256"].as_str().unwrap().to_owned();
    for confirm in ["", &"0".repeat(64)] {
        let (ok, answer) = pve.run_with("apply", json!([101]), confirm);
        assert!(!ok, "{answer}");
        assert_eq!(
            answer,
            json!({"refused": [format!("confirm does not equal the sha256 of the current plan, {sha}.")]})
        );
    }
    assert!(pve.removals().is_empty());
    assert!(!pve.at(COPIES).exists());
}

#[test]
fn apply_copies_removes_one_node_at_a_time_and_then_the_keys_and_the_folders() {
    let pve = Pve::new();
    let (ok, answer) = pve.confirmed();
    assert!(ok, "{answer}");
    assert_eq!(answer["applied"], true);
    assert_eq!(
        answer["done"],
        json!([
            COPY_STEP,
            "remove the node n4 from the cluster",
            "remove the node n5 from the cluster",
            KEYS_STEP,
            "remove the folder /etc/pve/nodes/n4",
            "remove the folder /etc/pve/nodes/n5",
        ])
    );
    assert_eq!(answer["not_done"], json!([]));
    assert_eq!(
        answer["pvecm"][0],
        json!({"node": "n4", "exit": 1, "output": "could not kill node (error = cs_err_not_exist)"})
    );
    // The checks run again before each removal; at the second one only n5 is left in the node list.
    let log = pve.log();
    assert_eq!(
        log[log.len() - 5..],
        [
            "ping -c 1 -W 2 192.0.2.4",
            "ping -c 1 -W 2 192.0.2.5",
            "pvecm delnode n4",
            "ping -c 1 -W 2 192.0.2.5",
            "pvecm delnode n5",
        ]
    );
    assert_eq!(pve.folders(), ["n1", "n2", "n3"]);
    assert!(pve.at("etc/pve/nodes/n1/qemu-server/201.conf").exists());
    assert_eq!(
        std::fs::read_to_string(pve.at(KEYS)).unwrap(),
        KEY_LINES_AFTER
    );
    let priv_files = std::fs::read_dir(pve.at("etc/pve/priv")).unwrap();
    assert_eq!(priv_files.count(), 1, "no temporary file stays");

    let mode = |file: &str| {
        std::fs::metadata(pve.at(file))
            .unwrap()
            .permissions()
            .mode()
            & 0o7777
    };
    let copies = answer["copies"].as_array().unwrap();
    assert_eq!(copies.len(), 3, "{copies:?}");
    let copied: Vec<String> = copies
        .iter()
        .map(|c| c.as_str().unwrap()[1..].to_owned())
        .collect();
    assert_eq!(copied[0], format!("{COPIES}/n4/qemu-server/101.conf"));
    assert!(copied[1].starts_with(&format!("{COPIES}/corosync.conf.")));
    assert!(copied[2].starts_with(&format!("{COPIES}/authorized_keys.")));
    for (copy, text) in [
        (&copied[0], GUEST),
        (&copied[1], "nodelist\n"),
        (&copied[2], KEY_LINES),
    ] {
        assert_eq!(std::fs::read_to_string(pve.at(copy)).unwrap(), text);
        assert_eq!(mode(copy), 0o600, "{copy}");
    }
    for folder in [
        COPIES.to_owned(),
        format!("{COPIES}/n4"),
        format!("{COPIES}/n4/qemu-server"),
    ] {
        assert_eq!(mode(&folder), 0o700, "{folder}");
    }

    // A run after the removal finds nothing to do, and an apply then succeeds and does nothing.
    let (ok, again) = pve.run_with("apply", json!([101]), "");
    assert!(ok, "{again}");
    assert_eq!(again["nothing_to_do"], true);
    assert_eq!(pve.removals().len(), 2);
}

#[test]
fn an_existing_copy_with_other_content_stops_the_run_and_is_kept() {
    let pve = Pve::new();
    let copy = format!("{COPIES}/n4/qemu-server/101.conf");
    pve.file(&copy, "older\n");
    let (ok, answer) = pve.confirmed();
    assert!(!ok, "{answer}");
    assert_eq!(
        answer["stopped"],
        "The copy /root/agent-cloud-removed-nodes/n4/qemu-server/101.conf exists with other content."
    );
    assert_eq!(std::fs::read_to_string(pve.at(&copy)).unwrap(), "older\n");
    assert!(pve.removals().is_empty());
    assert_eq!(pve.folders(), ALL);
}

/// The answer of a run that stopped at the removal of n4: n5 is not touched and every folder is still there.
fn stopped_at_n4(pve: &Pve) {
    let (ok, answer) = pve.confirmed();
    assert!(!ok, "{answer}");
    assert_eq!(
        answer["stopped"],
        "1 seconds after the removal of n4, the cluster is not quorate without it and complete."
    );
    assert_eq!(answer["done"], json!([COPY_STEP]));
    assert_eq!(
        answer["not_done"],
        json!([
            "remove the node n4 from the cluster",
            "remove the node n5 from the cluster",
            KEYS_STEP,
            "remove the folder /etc/pve/nodes/n4",
            "remove the folder /etc/pve/nodes/n5",
        ])
    );
    // A node that is still in the cluster keeps its key.
    assert_eq!(std::fs::read_to_string(pve.at(KEYS)).unwrap(), KEY_LINES);
    assert_eq!(pve.removals(), ["pvecm delnode n4"]);
    assert_eq!(pve.folders(), ALL);
}

#[test]
fn a_removal_that_changes_nothing_stops_after_the_first_node() {
    let pve = Pve::new();
    pve.state("stuck", "");
    stopped_at_n4(&pve);
}

#[test]
fn a_guest_that_the_confirmed_plan_did_not_list_keeps_its_folder() {
    let pve = Pve::new();
    pve.state("adds_guest", "");
    let (ok, answer) = pve.confirmed();
    assert!(!ok, "{answer}");
    assert_eq!(
        answer["stopped"],
        "The guest 102 on the node n4 is not in the confirmed plan."
    );
    assert_eq!(pve.folders(), ALL);
}

/// The config of guest 102 appears after the second copy of the folder of n4, and after its guest folder is gone.
const LATE_GUEST: [(&str, &str); 2] = [
    (
        "n4/lxc",
        r#"
copy, seen = copy_guests, []
def copy_guests(files, node, planned):
    copies = copy(files, node, planned)
    seen.append(node)
    if node == "n4" and seen.count(node) == 2:
        with open(files.folder(node) + "/lxc/102.conf", "w") as handle:
            handle.write("hostname: late\n")
    return copies
"#,
    ),
    (
        "nodes/n4'",
        r#"
rmdir, seen = os.rmdir, []
def rmdir_then_late(path, **options):
    rmdir(path, **options)
    if str(path).endswith("n4/lxc") and not seen:
        seen.append(path)
        os.mkdir(path)
        with open(path + "/102.conf", "w") as handle:
            handle.write("hostname: late\n")
os.rmdir = rmdir_then_late
"#,
    ),
];

#[test]
fn a_guest_that_appears_after_the_last_check_is_not_lost_and_the_next_run_goes_on() {
    for (folder, patch) in LATE_GUEST {
        a_late_guest_is_not_lost(folder, patch);
    }
}

fn a_late_guest_is_not_lost(folder: &str, patch: &str) {
    let pve = Pve::new();
    pve.state("patch", patch);
    // Act
    let (ok, answer) = pve.confirmed();
    // Assert
    assert!(!ok, "{answer}");
    let stopped = answer["stopped"].as_str().unwrap();
    assert!(
        stopped.contains("not empty") && stopped.contains(folder),
        "{stopped}"
    );
    let late = pve.at("etc/pve/nodes/n4/lxc/102.conf");
    assert_eq!(std::fs::read_to_string(late).unwrap(), "hostname: late\n");
    assert_eq!(pve.folders(), ALL);

    // The next run refuses the guest, and goes on once it is declared.
    std::fs::remove_file(pve.tmp.path().join("patch")).unwrap();
    let (ok, refused) = pve.run_with("plan", json!([101]), "");
    assert!(!ok, "{refused}");
    assert_eq!(
        refused["refused"],
        json!(["The guest 102 on the node n4 is not declared to be removed."])
    );
    let (ok, plan) = pve.run_with("plan", json!([101, 102]), "");
    assert!(ok, "{plan}");
    let sha = plan["sha256"].as_str().unwrap();
    let (ok, answer) = pve.run_with("apply", json!([101, 102]), sha);
    assert!(ok, "{answer}");
    assert_eq!(pve.folders(), ["n1", "n2", "n3"]);
}

#[test]
fn a_run_goes_on_where_a_run_that_lost_quorum_stopped() {
    let pve = Pve::new();
    pve.state("loses_quorum", "");
    stopped_at_n4(&pve);

    // While the cluster is not quorate, the next run is refused.
    let (ok, refused) = pve.run_with("plan", json!([101]), "");
    assert!(!ok);
    assert_eq!(refused, json!({"refused": ["The cluster is not quorate."]}));

    std::fs::remove_file(pve.tmp.path().join("loses_quorum")).unwrap();
    pve.change("status.json", "lab", "quorate", json!(1));
    let (ok, answer) = pve.confirmed();
    assert!(ok, "{answer}");
    assert_eq!(pve.removals(), ["pvecm delnode n4", "pvecm delnode n5"]);
    assert_eq!(pve.folders(), ["n1", "n2", "n3"]);
}

#[test]
fn a_symlink_in_place_of_a_node_folder_is_refused_and_not_followed() {
    let pve = Pve::new();
    std::fs::remove_dir_all(pve.at("etc/pve/nodes/n5")).unwrap();
    std::os::unix::fs::symlink(pve.at("etc/pve/nodes/n1"), pve.at("etc/pve/nodes/n5")).unwrap();
    pve.refuses(&["/etc/pve/nodes/n5 is not a real folder."]);
    assert!(pve.at("etc/pve/nodes/n1/qemu-server/201.conf").exists());
}

#[test]
fn a_declaration_that_could_name_another_folder_is_refused() {
    let pve = Pve::new();
    for remove in [
        json!([]),
        json!([".."]),
        json!(["n4/../n1"]),
        json!(["n4\n"]),
        json!(["n1"]),
    ] {
        let config =
            json!({"remove": remove, "keep": ["n1", "n2", "n3"], "guests": [101], "confirm": ""});
        let out = pve.send("plan", &config);
        assert_eq!(out.status.code(), Some(1), "{remove}");
        let answer: Value = serde_json::from_slice(&out.stdout).unwrap();
        let reason = answer["refused"][0].as_str().unwrap();
        assert!(
            reason.starts_with("remove must be a list of plain node names")
                || reason == "Nodes are in both lists: n1.",
            "{remove}: {reason}"
        );
    }
    assert!(pve.log().is_empty());
}
