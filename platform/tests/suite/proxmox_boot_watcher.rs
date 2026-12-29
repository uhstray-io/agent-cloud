//! `platform/playbooks/files/agent-cloud-boot-watcher.py`: the program that starts machines again whose first start
//! failed after their Proxmox node booted (AC-1827).
//!
//! The program runs as it is. `pvesh` is a fake that answers from one JSON file, keeps the filters of the real task
//! list, logs each call, and changes that file on a start, so several runs in a row see what the first one did.
//! Discord is a local HTTP server.
//!
//! - The first start run after the boot decides, never a later one and never the uptime of the node.
//! - A machine is started only while its node's window is open, and only when its first start failed or never came.
//! - Nothing starts without quorum, and a cluster that booted long ago costs two calls.
//! - One node that does not answer does not stop the others.
//! - The message is posted once two runs agree on it, once only, and is kept until Discord took it.
//! - The webhook URL never reaches the output.
//! - `--look` changes nothing, and `--prove` fails on each step that can fail.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{process, repo, seed, text};
use serde_json::{Value, json};
use std::ffi::OsString;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};
use tempfile::TempDir;

const PROGRAM: &str = "platform/playbooks/files/agent-cloud-boot-watcher.py";
const HOOK_SECRET: &str = "SENTINEL-WEBHOOK-SECRET";
const HOUR: i64 = 3600;
const FAILED: &str = "storage 's1' is not online";

const FAKE_PVESH: &str = r#"
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(os.path.join(here, "calls"), "a") as log:
    log.write(" ".join(args) + "\n")
verb, path = args[:2]
options = dict(zip(args[2::2], args[3::2]))
with open(os.path.join(here, "world.json")) as file:
    world = json.load(file)
part = path.strip("/").split("/")
if path in world["broken"] or (part[0] == "nodes" and part[1] in world["broken"]):
    sys.exit("no route to host")
if verb == "create":
    node, vmid = part[1], int(part[3])
    row = next(r for r in world["resources"] if r.get("vmid") == vmid)
    how = world["start"].get(str(vmid), "ok")
    if how == "hang":
        time.sleep(3)
    if how in ("noop", "hang"):
        sys.exit(0)
    result = "OK" if how == "ok" else how
    if row["status"] == "running":
        result = f"VM {vmid} already running"
    elif result == "OK":
        row["status"] = "running"
    if how == "stop":
        row["status"] = "stopped"
    now = world.get("clock") or int(time.time())
    world["tasks"][node].append({"upid": f"UPID:{len(world['tasks'][node])}", "type": "qmstart", "id": str(vmid),
                                 "starttime": now, "endtime": now, "status": result})
    with open(os.path.join(here, "world.json"), "w") as file:
        json.dump(world, file)
    # The exit code of a start says nothing the program may rely on.
    sys.exit(255 if result == "OK" else 0)
if path == "/cluster/status":
    answer = world["status"]
elif path == "/cluster/resources":
    answer = world["resources"]
elif part[2] == "tasks":
    rows = [t for t in world["tasks"][part[1]]
            if t["type"] == options.get("--typefilter", t["type"]) and t["starttime"] >= int(options.get("--since", 0))]
    if options.get("--source", "archive") == "archive":
        rows = [t for t in rows if "endtime" in t]
    answer = sorted(rows, key=lambda t: -t["starttime"])[: int(options.get("--limit", 50))]
elif part[-1] == "current":
    answer = {"status": world.get("current", "running")}
else:
    answer = world["configs"].get(part[3], {})
print(json.dumps(answer))
"#;

struct Site {
    dir: TempDir,
    path: OsString,
    discord: Server,
    now: i64,
}

struct Run {
    code: i32,
    out: String,
}

impl Site {
    /// A cluster with quorum whose local node `n1` has been up for a month.
    fn new() -> Site {
        let dir = tempfile::tempdir().expect("tempdir");
        std::fs::write(dir.path().join("pvesh.py"), FAKE_PVESH).expect("write the fake");
        let fake = format!(
            "exec python3 '{}' \"$@\"",
            dir.path().join("pvesh.py").display()
        );
        let path = process::fake_bin(dir.path(), &[("pvesh", &fake)]);
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock")
            .as_secs();
        let site = Site {
            dir,
            path,
            discord: Server::start(),
            now: i64::try_from(now).expect("epoch"),
        };
        let world = json!({
            "status": [{"type": "cluster", "quorate": 1, "nodes": 3}],
            "resources": [], "tasks": {}, "configs": {}, "broken": [], "start": {},
        });
        std::fs::write(site.file("world.json"), world.to_string()).expect("write the world");
        site.config(
            &format!("{}/api/webhooks/1/{HOOK_SECRET}", site.discord.url()),
            &["n9"],
        );
        site.node("n1", Some(30 * 24 * HOUR));
        site.edit(|w| w["status"][1]["local"] = json!(1));
        site
    }

    fn file(&self, name: &str) -> PathBuf {
        self.dir.path().join(name)
    }

    fn config(&self, webhook: &str, kept_off: &[&str]) {
        let config = json!({"webhook": webhook, "nodes_kept_off": kept_off});
        std::fs::write(self.file("config.json"), config.to_string()).expect("write the config");
    }

    fn edit(&self, change: impl FnOnce(&mut Value)) {
        let text = std::fs::read_to_string(self.file("world.json")).expect("read the world");
        let mut world = serde_json::from_str(&text).expect("the world is JSON");
        change(&mut world);
        std::fs::write(self.file("world.json"), world.to_string()).expect("write the world");
    }

    /// Adds a node; without an uptime it is offline.
    fn node(&self, name: &str, uptime: Option<i64>) {
        self.edit(|w| {
            push(&mut w["status"], json!({"type": "node", "name": name, "online": i32::from(uptime.is_some()), "local": 0}));
            push(&mut w["resources"], match uptime {
                Some(up) => json!({"type": "node", "node": name, "status": "online", "uptime": up}),
                None => json!({"type": "node", "node": name, "status": "offline"}),
            });
            w["tasks"][name] = json!([]);
        });
    }

    /// Adds a start-at-boot machine named `m<vmid>`.
    fn vm(&self, vmid: i64, node: &str, status: &str) {
        self.edit(|w| {
            push(
                &mut w["resources"],
                json!({"type": "qemu", "vmid": vmid, "name": format!("m{vmid}"), "node": node,
                "status": status, "template": 0}),
            );
            w["configs"][vmid.to_string()] = json!({"onboot": 1});
        });
    }

    /// Adds a task that began `began` seconds ago; `end` is how long ago it ended, and its result.
    fn task(&self, node: &str, kind: &str, id: &str, began: i64, end: Option<(i64, &str)>) {
        let mut row =
            json!({"type": kind, "id": id, "starttime": self.now - began, "status": "RUNNING"});
        if let Some((ended, status)) = end {
            row["endtime"] = json!(self.now - ended);
            row["status"] = json!(status);
        }
        self.edit(|w| {
            let number = w["tasks"][node].as_array().expect("the tasks").len();
            row["upid"] = json!(format!("UPID:{number}"));
            push(&mut w["tasks"][node], row);
        });
    }

    /// Adds the start run of a node, begun a minute before it ended.
    fn anchor(&self, node: &str, ended: i64, status: &str) {
        self.task(node, "startall", "", ended + 60, Some((ended, status)));
    }

    /// Adds a start of a machine inside the start run that ended `ended` seconds ago.
    fn tried(&self, node: &str, vmid: i64, ended: i64, status: &str) {
        self.task(
            node,
            "qmstart",
            &vmid.to_string(),
            ended + 30,
            Some((ended + 20, status)),
        );
    }

    /// `n2` booted, its start run ended ten minutes ago, and vm 101 failed its start in it.
    fn after_power_cut() -> Site {
        let site = Site::new();
        site.node("n2", Some(900));
        site.vm(101, "n2", "stopped");
        site.anchor("n2", 600, "OK");
        site.tried("n2", 101, 600, FAILED);
        site
    }

    fn run(&self, args: &[&str]) -> Run {
        self.run_with("", args)
    }

    /// Runs the program after `patch`, Python statements that can change its limits through the name `m`.
    fn run_with(&self, patch: &str, args: &[&str]) -> Run {
        let _ = std::fs::remove_file(self.file("calls"));
        let load = format!(
            "import importlib.util, sys\n\
             spec = importlib.util.spec_from_file_location('watcher', sys.argv[1])\n\
             m = importlib.util.module_from_spec(spec)\n\
             spec.loader.exec_module(m)\n\
             del sys.argv[1]\n{patch}\nm.main()"
        );
        let mut cmd = process::scrubbed("python3", self.dir.path());
        cmd.env("PATH", &self.path)
            .args(["-B", "-c", &load])
            .arg(repo::path(PROGRAM));
        cmd.arg("--config").arg(self.file("config.json"));
        cmd.arg("--state").arg(self.file("state.json")).args(args);
        let done = process::run(&mut cmd);
        let out = process::output_text(&done);
        assert!(!out.contains("Traceback"), "{out}");
        seed::assert_never_printed(
            &out,
            &[
                ("webhook", HOOK_SECRET),
                ("webhook address", &self.discord.url()),
            ],
        );
        Run {
            code: done.status.code().expect("an exit code"),
            out,
        }
    }

    fn calls(&self) -> Vec<String> {
        let text = std::fs::read_to_string(self.file("calls")).unwrap_or_default();
        text.lines().map(str::to_owned).collect()
    }

    /// The machines the last run asked to start, as `node/vmid`.
    fn starts(&self) -> Vec<String> {
        let calls = self.calls();
        let paths = calls
            .iter()
            .filter_map(|c| c.strip_prefix("create /nodes/"));
        paths
            .map(|p| p.replace("/qemu/", "/").replace("/status/start", ""))
            .collect()
    }

    fn answer(&self, status: u16, times: u64) {
        let post = Mock::given(matchers::method("POST"));
        self.discord.mount(
            post.respond_with(seed::reply(status, &json!({})))
                .up_to_n_times(times),
        );
    }

    fn posted(&self) -> Vec<String> {
        let requests = self.discord.requests();
        requests
            .iter()
            .map(|r| {
                seed::json_body(r)["content"]
                    .as_str()
                    .expect("content")
                    .to_owned()
            })
            .collect()
    }
}

/// Python for `run_with`: the clock of the program's time limits moves only when a patch adds to `clock[0]`.
const CLOCK: &str = "clock = [0]\nm.time.monotonic = lambda: clock[0]\n";

/// A patch that runs `step` before each call of `pvesh`, with the call in `args` and its time limit in `limits`.
fn on_each_read(step: &str) -> String {
    format!(
        "{CLOCK}ask = m.pvesh\n\
         def pvesh(*args, **limits):\n    \
             {step}\n    \
             return ask(*args, **limits)\n\
         m.pvesh = pvesh"
    )
}

fn push(list: &mut Value, row: Value) {
    list.as_array_mut().expect("a list").push(row);
}

/// `HH:MM` in UTC of an epoch.
fn clock(at: i64) -> String {
    format!("{:02}:{:02}", at / HOUR % 24, at / 60 % 60)
}

// The first start run decides (decision 4a) ---------------------------------------------------------------------------

#[test]
fn the_first_start_run_decides_and_not_a_later_one() {
    // Arrange: a person started everything again; that later run ended OK and tried nothing on vm 101.
    let site = Site::after_power_cut();
    site.anchor("n2", 60, "OK");
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
    let line = format!(" {} UTC)", clock(site.now - 660));
    assert!(
        run.out.contains(&line),
        "the time of the first run is {line}: {}",
        run.out
    );
}

#[test]
fn the_start_run_of_the_boot_before_does_not_count() {
    // Arrange: the power came back twice. In the boot before, which began its start run 100 seconds before this boot,
    // vm 101 started well.
    let site = Site::after_power_cut();
    site.anchor("n2", 940, "OK");
    site.tried("n2", 101, 940, "OK");
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
}

#[test]
fn a_node_whose_start_run_has_not_ended_is_left_alone() {
    // Arrange
    let site = Site::new();
    site.node("n2", Some(900));
    site.vm(101, "n2", "stopped");
    site.task("n2", "startall", "", 600, None);
    // Act
    let run = site.run(&[]);
    // Assert
    assert!(site.starts().is_empty(), "{}", run.out);
    assert!(
        run.out.contains("Nodes still starting their machines: n2."),
        "{}",
        run.out
    );
}

#[test]
fn a_node_without_a_start_run_counts_as_starting_for_two_hours_only() {
    for (uptime, starting) in [(2 * HOUR - 60, true), (2 * HOUR + 60, false)] {
        // Arrange
        let site = Site::new();
        site.node("n2", Some(uptime));
        site.vm(101, "n2", "stopped");
        // Act
        let run = site.run(&[]);
        // Assert
        assert!(site.starts().is_empty(), "{}", run.out);
        assert_eq!(
            run.out.contains("Nodes still starting their machines: n2."),
            starting,
            "{uptime}: {}",
            run.out
        );
        assert_eq!(
            run.out.contains("nothing to report"),
            !starting,
            "{uptime}: {}",
            run.out
        );
    }
}

#[test]
fn a_start_run_that_waited_hours_for_the_cluster_still_gets_its_window() {
    // Arrange: the node is up for five hours, and its start run ended a minute ago.
    let site = Site::new();
    site.node("n2", Some(5 * HOUR));
    site.vm(101, "n2", "stopped");
    site.task("n2", "startall", "", 5 * HOUR - 120, Some((60, "OK")));
    site.tried("n2", 101, 60, FAILED);
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
}

// The window (decision 4b) --------------------------------------------------------------------------------------------

#[test]
fn starts_end_after_one_hour_and_the_node_leaves_the_message_after_two() {
    for (ended, started, reported) in [
        (HOUR - 60, true, true),
        (HOUR + 60, false, true),
        (2 * HOUR - 60, false, true),
        (2 * HOUR + 60, false, false),
    ] {
        // Arrange
        let site = Site::new();
        site.node("n2", Some(3 * HOUR));
        site.vm(101, "n2", "stopped");
        site.anchor("n2", ended, "OK");
        site.tried("n2", 101, ended, FAILED);
        // Act
        let run = site.run(&[]);
        // Assert
        assert_eq!(!site.starts().is_empty(), started, "{ended}: {}", run.out);
        assert_eq!(
            run.out.contains("Nodes that booted: n2"),
            reported,
            "{ended}: {}",
            run.out
        );
        let given_up = run
            .out
            .contains("Given up, start by hand: vm 101 m101 on n2 (failed tries: 1).");
        assert_eq!(given_up, reported && !started, "{ended}: {}", run.out);
    }
}

/// If each node left the message by itself, one power return would send a new message per node two hours later.
#[test]
fn the_nodes_of_one_power_return_leave_the_message_together() {
    for (last, n2_named) in [(2 * HOUR - 60, true), (2 * HOUR + 60, false)] {
        // Arrange: n2 failed a start and runs now, n3 ended its start run half an hour later, n4 booted a day before.
        let site = Site::new();
        site.node("n2", Some(3 * HOUR));
        site.vm(101, "n2", "running");
        site.anchor("n2", last + 1800, "OK");
        site.tried("n2", 101, last + 1800, FAILED);
        site.task(
            "n2",
            "qmstart",
            "101",
            last + 1500,
            Some((last + 1490, "OK")),
        );
        site.node("n3", Some(3 * HOUR));
        site.anchor("n3", last, "OK");
        site.node("n4", Some(27 * HOUR));
        site.anchor("n4", 26 * HOUR, "OK");
        // Act
        let run = site.run(&[]);
        // Assert
        let second_start = run
            .out
            .contains("Needed a second start and run now: vm 101 m101 on n2.");
        assert_eq!(second_start, n2_named, "{last}: {}", run.out);
        assert_eq!(
            run.out.contains("booted: n2 ("),
            n2_named,
            "{last}: {}",
            run.out
        );
        assert!(!run.out.contains("n4 ("), "{last}: {}", run.out);
    }
}

// Which machine is started (decisions 4c and 4d) ----------------------------------------------------------------------

#[test]
fn a_machine_whose_start_was_good_is_not_started_again() {
    for good in ["OK", "WARNINGS: 2"] {
        // Arrange: the first start failed, a later one was good, and then somebody stopped the machine.
        let site = Site::after_power_cut();
        site.task("n2", "qmstart", "101", 300, Some((290, good)));
        // Act
        let run = site.run(&[]);
        // Assert
        assert!(site.starts().is_empty(), "{good}: {}", run.out);
        assert!(!run.out.contains("vm 101"), "{good}: {}", run.out);
    }
}

#[test]
fn a_machine_whose_start_still_runs_is_skipped_in_this_run() {
    // Arrange
    let site = Site::after_power_cut();
    site.task("n2", "qmstart", "101", 5, None);
    // Act
    let run = site.run(&[]);
    // Assert
    assert!(site.starts().is_empty(), "{}", run.out);
    assert!(
        run.out
            .contains("Still down, will be tried again: vm 101 m101 on n2."),
        "{}",
        run.out
    );
}

#[test]
fn a_machine_without_a_try_is_started_only_when_the_start_run_failed() {
    for (status, expected) in [
        ("OK", vec![]),
        ("cluster not ready - no quorum?", vec!["n2/101"]),
    ] {
        // Arrange: a start from before the boot counts for nothing.
        let site = Site::new();
        site.node("n2", Some(900));
        site.vm(101, "n2", "stopped");
        site.task("n2", "qmstart", "101", 9000, Some((8990, "OK")));
        site.anchor("n2", 600, status);
        // Act
        let run = site.run(&[]);
        // Assert
        assert_eq!(site.starts(), expected, "{status}: {}", run.out);
    }
}

#[test]
fn a_machine_that_failed_five_times_is_given_up() {
    for (tries, expected) in [(4, vec!["n2/101"]), (5, vec![])] {
        // Arrange
        let site = Site::after_power_cut();
        for _ in 1..tries {
            site.task("n2", "qmstart", "101", 300, Some((290, FAILED)));
        }
        // Act
        let run = site.run(&[]);
        // Assert
        assert_eq!(site.starts(), expected, "{tries}: {}", run.out);
        let given_up = run
            .out
            .contains("Given up, start by hand: vm 101 m101 on n2 (failed tries: 5).");
        assert_eq!(given_up, tries == 5, "{tries}: {}", run.out);
    }
}

#[test]
fn templates_machines_of_the_ha_manager_and_machines_without_start_at_boot_are_left_alone() {
    // Arrange: all of them are stopped after a failed start.
    let site = Site::after_power_cut();
    for vmid in [102, 103, 104] {
        site.vm(vmid, "n2", "stopped");
        site.tried("n2", vmid, 600, FAILED);
    }
    site.edit(|w| {
        for row in w["resources"].as_array_mut().expect("rows") {
            match row["vmid"].as_i64() {
                Some(102) => row["template"] = json!(1),
                Some(103) => row["hastate"] = json!("started"),
                _ => {}
            }
        }
        w["configs"]["104"] = json!({});
    });
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
    for vmid in [102, 103, 104] {
        assert!(!run.out.contains(&format!("vm {vmid}")), "{}", run.out);
    }
}

// The run (decisions 3, 5 and 6) --------------------------------------------------------------------------------------

#[test]
fn nothing_starts_without_quorum_and_the_message_names_the_offline_nodes() {
    // Arrange
    let site = Site::after_power_cut();
    site.node("n3", None);
    site.edit(|w| w["status"][0]["quorate"] = json!(0));
    // Act
    let run = site.run(&[]);
    // Assert
    assert!(site.starts().is_empty(), "{}", run.out);
    let line = "The cluster has no quorum, so nothing is started. Offline nodes: n3.";
    assert!(run.out.contains(line), "{}", run.out);
}

#[test]
fn a_cluster_that_booted_long_ago_costs_two_calls() {
    // Arrange: a stopped start-at-boot machine and an offline node change nothing.
    let site = Site::new();
    site.vm(101, "n1", "stopped");
    site.node("n3", None);
    // Act
    let run = site.run(&[]);
    // Assert
    let json = "--output-format json";
    assert_eq!(
        site.calls(),
        [
            format!("get /cluster/status {json}"),
            format!("get /cluster/resources {json}")
        ]
    );
    assert!(run.out.contains("nothing to report"), "{}", run.out);
    assert_eq!(run.code, 0);
}

#[test]
fn a_node_that_does_not_answer_does_not_stop_the_others() {
    // Arrange: n0 is read before n2, and it fails.
    let site = Site::after_power_cut();
    site.node("n0", Some(900));
    site.edit(|w| push(&mut w["broken"], json!("n0")));
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
    assert!(
        run.out.contains("Nodes not reachable for the watcher: n0."),
        "{}",
        run.out
    );
    assert_eq!(run.code, 0, "{}", run.out);
}

#[test]
fn nine_nodes_that_hang_do_not_cost_the_tenth_its_start() {
    // Arrange: all nine are read before n2.
    let site = Site::after_power_cut();
    for number in 1..=9 {
        site.node(&format!("m{number}"), Some(900));
    }
    let hang = on_each_read(
        "if args[1].startswith('/nodes/m'):\n        \
             clock[0] += limits['timeout']\n        \
             raise m.subprocess.TimeoutExpired(args, limits['timeout'])",
    );
    // Act
    let run = site.run_with(&hang, &[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
    assert!(run.out.contains("watcher: m1, m2, m3"), "{}", run.out);
}

#[test]
fn a_node_that_is_read_too_late_gets_no_start_and_the_others_still_do() {
    // Arrange: each read takes a quarter of the time for reads, so it ends while n3 is read.
    let site = Site::after_power_cut();
    site.node("n3", Some(900));
    site.vm(103, "n3", "stopped");
    site.anchor("n3", 600, "OK");
    site.tried("n3", 103, 600, FAILED);
    let slow = on_each_read("clock[0] += m.READ_BUDGET / 4 if '/nodes/' in args[1] else 0");
    // Act
    let run = site.run_with(&slow, &[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
    for line in [
        "n3: the time for reads is used up",
        "Nodes not reachable for the watcher: n3.",
    ] {
        assert!(run.out.contains(line), "{}", run.out);
    }
}

#[test]
fn a_node_with_a_full_page_of_tasks_gets_no_start() {
    // Arrange: a person stopped vm 101 after a good start, and two failed ones fill the page before that one.
    let site = Site::after_power_cut();
    site.task("n2", "qmstart", "101", 650, Some((645, "OK")));
    site.tried("n2", 101, 300, FAILED);
    // Act
    let run = site.run_with("m.TASK_LIMIT = 2", &[]);
    // Assert
    assert!(site.starts().is_empty(), "{}", run.out);
    assert!(
        run.out.contains("Nodes not reachable for the watcher: n2."),
        "{}",
        run.out
    );
}

#[test]
fn the_unit_gives_a_run_more_time_than_the_limits_of_the_program_add_up_to() {
    // Arrange
    let unit = text::read("platform/playbooks/files/agent-cloud-boot-watcher.service");
    let minutes: u32 = unit
        .lines()
        .find_map(|line| line.strip_prefix("TimeoutStartSec=")?.strip_suffix("min"))
        .expect("TimeoutStartSec in minutes")
        .parse()
        .expect("a number");
    // Two reads before the nodes, one that begins just before the time for reads ends, one after the starts, the post.
    let sum = format!(
        "assert 4 * m.READ_TIMEOUT + m.READ_BUDGET + m.START_BUDGET + m.START_TIMEOUT + 15 < {minutes} * 60"
    );
    // Act
    let run = Site::new().run_with(&sum, &[]);
    // Assert
    assert_eq!(run.code, 0, "{}", run.out);
}

#[test]
fn a_start_that_hangs_costs_its_node_the_other_starts_but_not_the_next_node() {
    // Arrange
    let site = Site::after_power_cut();
    site.vm(102, "n2", "stopped");
    site.tried("n2", 102, 600, FAILED);
    site.node("n3", Some(900));
    site.vm(103, "n3", "stopped");
    site.anchor("n3", 600, "OK");
    site.tried("n3", 103, 600, FAILED);
    site.edit(|w| w["start"]["101"] = json!("hang"));
    // Act
    let run = site.run_with("m.START_TIMEOUT = 1", &[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101", "n3/103"], "{}", run.out);
    assert!(
        run.out.contains("Nodes not reachable for the watcher: n2."),
        "{}",
        run.out
    );
}

#[test]
fn no_start_begins_once_the_time_for_starts_is_used_up() {
    // Arrange
    let site = Site::after_power_cut();
    // Act
    let run = site.run_with("assert m.START_BUDGET == 240\nm.START_BUDGET = -1", &[]);
    // Assert
    assert!(site.starts().is_empty(), "{}", run.out);
    assert!(
        run.out.contains("the rest waits for the next run"),
        "{}",
        run.out
    );
    assert!(
        run.out
            .contains("Still down, will be tried again: vm 101 m101 on n2."),
        "{}",
        run.out
    );
}

#[test]
fn the_time_for_starts_begins_after_the_cluster_was_read() {
    // Arrange: reading the cluster takes longer than the time for starts.
    let site = Site::after_power_cut();
    let slow = format!(
        "{CLOCK}read = m.collect\n\
         m.collect = lambda *args: (clock.append(clock.pop() + m.START_BUDGET + 1), read(*args))[1]"
    );
    // Act
    let run = site.run_with(&slow, &[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
}

#[test]
fn a_machine_counts_as_started_only_when_the_cluster_shows_it_running() {
    for (how, line) in [
        (
            "ok",
            "Needed a second start and run now: vm 101 m101 on n2.",
        ),
        (
            "noop",
            "Still down, will be tried again: vm 101 m101 on n2.",
        ),
    ] {
        // Arrange: the fake ends a good start with exit code 255 and one that did nothing with 0.
        let site = Site::after_power_cut();
        site.edit(|w| w["start"]["101"] = json!(how));
        // Act
        let run = site.run(&[]);
        // Assert
        assert_eq!(site.starts(), ["n2/101"], "{}", run.out);
        assert!(run.out.contains(line), "{how}: {}", run.out);
    }
}

// The message (decisions 7, 9 and 10) ---------------------------------------------------------------------------------

#[test]
fn the_message_names_an_offline_node_unless_it_is_kept_off_on_purpose() {
    // Arrange: n9 is in nodes_kept_off.
    let site = Site::after_power_cut();
    site.node("n3", None);
    site.node("n9", None);
    // Act
    let run = site.run(&[]);
    // Assert
    assert!(
        run.out.contains("Nodes that are offline: n3."),
        "{}",
        run.out
    );
}

#[test]
fn a_message_is_posted_once_when_two_runs_agree_on_it() {
    // Arrange: vm 101 had a failed start, vm 102 none at all, because the start run itself failed.
    let site = Site::after_power_cut();
    site.vm(102, "n2", "stopped");
    site.edit(|w| w["tasks"]["n2"][0]["status"] = json!("unexpected status"));
    site.answer(204, 9);
    // Act and assert
    site.run(&[]);
    assert_eq!(site.starts(), ["n2/101", "n2/102"]);
    assert!(site.posted().is_empty(), "one run is not enough");
    site.run(&[]);
    let posted = site.posted();
    assert_eq!(posted.len(), 1);
    let line = "Needed a second start and run now: vm 101 m101 on n2, vm 102 m102 on n2.";
    assert!(posted[0].contains(line), "{posted:?}");
    let request = &site.discord.requests()[0];
    assert_eq!(
        seed::json_body(request)["allowed_mentions"],
        json!({"parse": []})
    );
    assert_eq!(request.headers["user-agent"], "agent-cloud-boot-watcher/1");
    site.run(&[]);
    site.run(&[]);
    assert_eq!(site.posted().len(), 1, "the same message is not sent twice");
}

#[test]
fn a_machine_that_fails_in_every_run_is_reported_by_the_second_run() {
    // Arrange
    let site = Site::after_power_cut();
    site.edit(|w| w["start"]["101"] = json!(FAILED));
    site.answer(204, 9);
    // Act
    site.run(&[]);
    site.run(&[]);
    // Assert
    assert_eq!(site.starts(), ["n2/101"], "the second run tried again");
    let posted = site.posted();
    assert_eq!(posted.len(), 1);
    assert!(
        posted[0].contains("Still down, will be tried again: vm 101 m101 on n2."),
        "{posted:?}"
    );
}

#[test]
fn a_message_that_discord_refused_is_sent_later() {
    // Arrange: Discord fails once, and the node has left the message before Discord answers again.
    let site = Site::after_power_cut();
    site.answer(500, 1);
    site.answer(204, 9);
    site.run(&[]);
    // Act
    let refused = site.run(&[]);
    site.edit(|w| w["resources"][1]["uptime"] = json!(30 * 24 * HOUR));
    let later = site.run(&[]);
    site.run(&[]);
    // Assert
    assert!(
        refused
            .out
            .contains("the message was refused with HTTP 500"),
        "{}",
        refused.out
    );
    assert!(later.out.contains("nothing to report"), "{}", later.out);
    let posted = site.posted();
    assert_eq!(posted.len(), 2, "refused once, taken once");
    assert_eq!(posted[0], posted[1]);
}

#[test]
fn a_redirect_is_refused_and_a_dead_address_shows_no_url() {
    // Arrange
    let site = Site::after_power_cut();
    // urllib follows a 302 after a POST by itself; a 307 it would refuse without the handler.
    let moved = seed::reply(302, &json!({}))
        .insert_header("Location", format!("{}/other", site.discord.url()));
    site.discord
        .mount(Mock::given(matchers::any()).respond_with(moved));
    site.run(&[]);
    // Act
    let redirected = site.run(&[]);
    let count = site.discord.requests().len();
    for webhook in [
        format!("http://127.0.0.1:1/{HOOK_SECRET}"),
        format!("not a url {HOOK_SECRET}"),
    ] {
        site.config(&webhook, &[]);
        let dead = site.run(&[]);
        // Assert: run_with() checks each output for the secret.
        assert!(
            dead.out.contains("the message could not be sent"),
            "{}",
            dead.out
        );
    }
    assert!(
        redirected
            .out
            .contains("the message was refused with HTTP 302"),
        "{}",
        redirected.out
    );
    assert_eq!(count, 1, "the redirect was not followed");
}

#[test]
fn a_long_message_is_cut_and_a_broken_state_file_counts_as_empty() {
    // Arrange
    let site = Site::after_power_cut();
    site.answer(204, 9);
    site.edit(|w| w["resources"][2]["name"] = json!("x".repeat(3000)));
    std::fs::write(site.file("state.json"), "{broken").expect("write the state");
    // Act
    let first = site.run(&[]);
    site.run(&[]);
    // Assert
    assert_eq!(first.code, 0, "{}", first.out);
    let posted = site.posted();
    assert_eq!(posted.len(), 1);
    assert_eq!(posted[0].len(), 1900);
}

#[test]
fn a_cluster_that_cannot_be_read_leaves_the_state_as_it_is() {
    // Arrange
    let site = Site::after_power_cut();
    site.run(&[]);
    let before = std::fs::read_to_string(site.file("state.json")).expect("the state");
    site.edit(|w| push(&mut w["broken"], json!("/cluster/status")));
    // Act
    let run = site.run(&[]);
    // Assert
    assert_eq!(run.code, 1);
    assert!(
        run.out.contains("the cluster cannot be read"),
        "{}",
        run.out
    );
    assert_eq!(
        std::fs::read_to_string(site.file("state.json")).expect("the state"),
        before
    );
}

// The look and the proof (decisions 1 and 11) -------------------------------------------------------------------------

#[test]
fn the_look_starts_posts_and_writes_nothing_and_needs_no_config() {
    // Arrange
    let site = Site::after_power_cut();
    site.answer(204, 9);
    std::fs::remove_file(site.file("config.json")).expect("remove the config");
    // Act
    let first = site.run(&["--look"]);
    site.run(&["--look"]);
    // Assert
    assert_eq!(first.code, 0, "{}", first.out);
    assert!(
        first.out.contains("would start vm 101 on n2"),
        "{}",
        first.out
    );
    assert!(first.out.contains("Nodes that booted: n2"), "{}", first.out);
    assert!(site.starts().is_empty());
    assert!(site.posted().is_empty());
    assert!(!site.file("state.json").exists());
}

/// A quiet cluster: vm 100 runs on the local node, vm 101 without start-at-boot and vm 102 with it on n2.
fn quiet() -> Site {
    let site = Site::new();
    site.node("n2", Some(30 * 24 * HOUR));
    site.vm(100, "n1", "running");
    site.vm(101, "n2", "running");
    site.vm(102, "n2", "running");
    site.edit(|w| w["configs"]["101"] = json!({}));
    site.task("n2", "qmstart", "102", 9000, Some((8990, "OK")));
    site
}

#[test]
fn the_proof_starts_a_running_machine_of_another_node_and_posts_one_message() {
    // Arrange
    let site = quiet();
    site.answer(204, 9);
    // Act
    let run = site.run(&["--prove"]);
    // Assert
    assert_eq!(run.code, 0, "{}", run.out);
    assert_eq!(site.starts(), ["n2/102"]);
    let text =
        "Test of the boot watcher: n1 asked n2 to start vm 102, which already runs, and n2 did.";
    assert_eq!(site.posted(), [text]);
    assert!(!site.file("state.json").exists());
}

#[test]
fn the_proof_sees_its_start_task_also_in_the_second_of_an_older_one() {
    // Arrange
    let site = quiet();
    site.answer(204, 9);
    site.task("n2", "qmstart", "102", 0, Some((0, "OK")));
    site.edit(|w| w["clock"] = json!(site.now));
    // Act
    let run = site.run(&["--prove"]);
    // Assert
    assert_eq!(run.code, 0, "{}", run.out);
}

type Change = fn(&mut Value);

#[test]
fn the_proof_fails_on_each_step_with_a_plain_sentence() {
    let cases: [(&str, Change, u16, usize); 8] = [
        (
            "the cluster has no quorum",
            |w| w["status"][0]["quorate"] = json!(0),
            204,
            0,
        ),
        (
            "the cluster status does not name the local node",
            |w| w["status"][1]["local"] = json!(0),
            204,
            0,
        ),
        (
            "no start-at-boot machine runs on another node",
            |w| w["configs"]["102"] = json!({}),
            204,
            0,
        ),
        (
            "no start-at-boot machine runs on another node",
            |w| w["broken"] = json!(["n2"]),
            204,
            0,
        ),
        (
            "vm 102 on n2 was stopped a moment ago",
            |w| w["current"] = json!("stopped"),
            204,
            0,
        ),
        (
            "n2 has no new start task for vm 102",
            |w| w["start"]["102"] = json!("noop"),
            204,
            0,
        ),
        (
            "vm 102 on n2 does not run any more",
            |w| w["start"]["102"] = json!("stop"),
            204,
            0,
        ),
        ("Discord did not take the test message", |_| {}, 500, 1),
    ];
    for (reason, change, answer, posts) in cases {
        // Arrange
        let site = quiet();
        site.answer(answer, 9);
        site.edit(change);
        // Act
        let run = site.run(&["--prove"]);
        // Assert
        assert_eq!(run.code, 1, "{reason}: {}", run.out);
        assert!(
            run.out.contains(&format!("proof failed: {reason}")),
            "{reason}: {}",
            run.out
        );
        assert_eq!(site.posted().len(), posts, "{reason}");
    }
}
