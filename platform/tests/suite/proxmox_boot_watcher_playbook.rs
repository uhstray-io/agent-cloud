//! `platform/playbooks/deploy-proxmox-boot-watcher.yml`: installs the boot watcher (AC-1827) on one Proxmox node.
//!
//! The two real plays run as they are; the two imports before them, which check the extra vars and the checkout, have
//! their own suites, and one test here checks that this playbook imports them first and pins every file it uses.
//!
//! - Refusals come before any request, and each names its reason.
//! - A webhook that cannot be used is refused after the credentials were read and before the node play.
//! - Check mode shows what the watcher would do and writes nothing.
//! - A first run places the four files, starts the timer and proves it; a second run changes nothing and proves again.
//! - A failed proof and a timer that is not active fail the run.
//! - The password, the token and the webhook are never printed, also not with `--diff`.
//!
//! The node is a temporary directory (`node_trust_prefix`) reached over a local connection. `pvesh` and `systemctl` are
//! small fakes that keep their state beside it, OpenBao and Discord are one local HTTP server, and the host keys are
//! made at test time. That systemd accepts the two units is not tested here.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, seed};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/deploy-proxmox-boot-watcher.yml";
const CHECK_PLAY: &str = "Check the boot watcher inputs and read its credentials";
const NODE_PLAY: &str = "Install the boot watcher on the Proxmox node";
const PASSWORD: &str = "SENTINEL-ROOT-PASSWORD";
const TOKEN: &str = "SENTINEL-BAO-TOKEN";
const HOOK_SECRET: &str = "SENTINEL-WEBHOOK-SECRET";
const ROOT_SECRET: &str = "/v1/secret/data/services/ssh/proxmox-nodes";
const O11Y_SECRET: &str = "/v1/secret/data/services/o11y";

/// n1 is the local node, and vm 101 runs on n2. Each start adds one task, unless the file `no-start` is there.
const PVESH: &str = r#"
echo "$1 $2" >> "$STATE/pvesh"
case "$2" in
/cluster/status) echo '[{"type":"cluster","quorate":1},{"type":"node","name":"n1","online":1,"local":1},
  {"type":"node","name":"n2","online":1,"local":0}]' ;;
/cluster/resources) echo '[{"type":"node","node":"n1","status":"online","uptime":9000000},
  {"type":"node","node":"n2","status":"online","uptime":9000000},
  {"type":"qemu","vmid":101,"name":"m101","node":"n2","status":"running","template":0}]' ;;
*/config) echo '{"onboot":1}' ;;
*/status/current) echo '{"status":"running"}' ;;
*/tasks) if [ -s "$STATE/starts" ]; then
  echo "[{\"upid\":\"UPID:$(wc -l < "$STATE/starts")\",\"type\":\"qmstart\",\"id\":\"101\",\"starttime\":9,\"endtime\":9,\"status\":\"x\"}]"
  else echo '[]'; fi ;;
*/status/start) [ -e "$STATE/no-start" ] || echo start >> "$STATE/starts" ;;
esac
"#;

const SYSTEMCTL: &str = r#"
echo "$*" >> "$STATE/systemctl"
case "$1" in
show) echo LoadState=loaded
  if [ -e "$STATE/active" ]; then echo ActiveState=active; else echo ActiveState=inactive; fi ;;
enable) touch "$STATE/enabled" ;;
start) [ -e "$STATE/no-timer" ] || touch "$STATE/active" ;;
is-enabled) if [ -e "$STATE/enabled" ]; then echo enabled; else echo disabled; exit 1; fi ;;
is-active) if [ -e "$STATE/active" ]; then echo active; else echo inactive; exit 3; fi ;;
esac
"#;

/// A node laid out under `prefix`, the state of the fakes, and the server that is OpenBao and Discord.
struct Site {
    tmp: TempDir,
    prefix: PathBuf,
    server: Server,
}

struct Run {
    ok: bool,
    out: String,
    /// The `.node-trust-kh-` entries left in the run's temp root after the run.
    leftover: Vec<String>,
}

impl Site {
    /// OpenBao holds the root password, the node's host key and a good webhook; Discord takes every message.
    fn new() -> Site {
        let site = Site::with_webhook(None);
        let hook = format!("{}/api/webhooks/1/{HOOK_SECRET}", site.server.url());
        site.mount(
            "GET",
            O11Y_SECRET,
            200,
            &secret(&json!({"alert_discord_webhook_url": hook})),
        );
        site.mount(
            "POST",
            &format!("/api/webhooks/1/{HOOK_SECRET}"),
            204,
            &json!({}),
        );
        site
    }

    /// As `new`, but OpenBao answers the read of the webhook with `answer`, or not at all.
    fn with_webhook(answer: Option<(u16, Value)>) -> Site {
        let tmp = TempDir::new().unwrap();
        let prefix = tmp.path().join("node");
        for dir in ["etc/ssh", "etc/systemd/system", "usr/local/sbin"] {
            std::fs::create_dir_all(prefix.join(dir)).unwrap();
        }
        std::fs::create_dir(tmp.path().join("state")).unwrap();
        let key = prefix.join("etc/ssh/ssh_host_ed25519_key");
        let mut keygen = process::scrubbed("ssh-keygen", tmp.path());
        let made = process::run(
            keygen
                .args(["-q", "-t", "ed25519", "-N", "", "-C", "test", "-f"])
                .arg(&key),
        );
        assert!(
            made.status.success(),
            "ssh-keygen: {}",
            process::output_text(&made)
        );
        let public = std::fs::read_to_string(key.with_extension("pub")).unwrap();
        let host_key = public
            .split_whitespace()
            .take(2)
            .collect::<Vec<_>>()
            .join(" ");
        let site = Site {
            tmp,
            prefix,
            server: Server::start(),
        };
        site.mount(
            "POST",
            "/v1/auth/approle/login",
            200,
            &json!({"auth": {"client_token": TOKEN}}),
        );
        let root = json!({"root_password": PASSWORD, "public_key": public.trim_end(), "host_key_n1": host_key});
        site.mount("GET", ROOT_SECRET, 200, &secret(&root));
        if let Some((status, body)) = answer {
            site.mount("GET", O11Y_SECRET, status, &body);
        }
        site
    }

    fn mount(&self, method: &str, path: &str, status: u16, body: &Value) {
        let request = Mock::given(matchers::method(method)).and(matchers::path(path));
        self.server
            .mount(request.respond_with(seed::reply(status, body)));
    }

    fn state(&self, name: &str) -> PathBuf {
        self.tmp.path().join("state").join(name)
    }

    fn inventory(&self) -> Value {
        let node = json!({"ansible_connection": "local", "node_trust_prefix": self.prefix.display().to_string()});
        json!({"all": {
            "vars": {
                "openbao_addr": self.server.url(),
                "o11y_watch_webhook_hosts": ["127.0.0.1"],
                "proxmox_boot_watcher_nodes": ["n1"],
                "proxmox_nodes_kept_off": ["n9"],
            },
            "hosts": {"localhost": {"ansible_connection": "local"}},
            "children": {"proxmox_nodes": {"hosts": {"n1": node.clone(), "n2": node}}},
        }})
    }

    fn deploy(&self, args: &[&str]) -> Run {
        self.ansible(&self.inventory(), &json!({"target_node": "n1"}), args)
    }

    fn ansible(&self, inventory: &Value, extra: &Value, args: &[&str]) -> Run {
        let tmp = TempDir::new().unwrap();
        let inv = playbook::write(tmp.path(), "inv.json", inventory);
        let play = playbook::write(tmp.path(), "play.json", &plays());
        let with_state = |body: &str| {
            format!(
                "STATE='{}'\n{body}",
                self.tmp.path().join("state").display()
            )
        };
        let (pvesh, systemctl) = (with_state(PVESH), with_state(SYSTEMCTL));
        let fakes = [
            ("sshpass", "exit 0\n"),
            ("pvesh", pvesh.as_str()),
            ("systemctl", systemctl.as_str()),
        ];
        let path = process::fake_bin(tmp.path(), &fakes);
        let (inv, play) = (inv.display().to_string(), play.display().to_string());
        let mut cmd = process::ansible_playbook(tmp.path(), &inv, &play);
        cmd.env("PATH", path)
            .arg("--diff")
            .arg("-e")
            .arg(extra.to_string())
            .args(args);
        let output = process::run(&mut cmd);
        let out = process::output_text(&output);
        let secrets = [
            ("root_password", PASSWORD),
            ("token", TOKEN),
            ("webhook", HOOK_SECRET),
        ];
        seed::assert_never_printed(&out, &secrets);
        let names = std::fs::read_dir(tmp.path())
            .unwrap()
            .map(|e| e.unwrap().file_name());
        let names = names.map(|n| n.to_string_lossy().into_owned());
        let leftover = names.filter(|n| n.starts_with(".node-trust-kh-")).collect();
        Run {
            ok: output.status.success(),
            out,
            leftover,
        }
    }

    /// Every file of the node with its mode and text.
    fn files(&self) -> BTreeMap<String, (u32, String)> {
        fn walk(root: &Path, dir: &Path, out: &mut BTreeMap<String, (u32, String)>) {
            for entry in std::fs::read_dir(dir).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    walk(root, &path, out);
                } else {
                    let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o7777;
                    let name = path.strip_prefix(root).unwrap().display().to_string();
                    out.insert(name, (mode, std::fs::read_to_string(&path).unwrap()));
                }
            }
        }
        let mut out = BTreeMap::new();
        walk(&self.prefix, &self.prefix, &mut out);
        out
    }

    /// The messages Discord received.
    fn posted(&self) -> Vec<String> {
        let requests = self.server.requests();
        let hooks = requests
            .iter()
            .filter(|r| seed::record(r).1.starts_with("/api/webhooks/"));
        hooks
            .map(|r| seed::json_body(r)["content"].as_str().unwrap().to_owned())
            .collect()
    }
}

fn secret(data: &Value) -> Value {
    json!({"data": {"data": data, "metadata": {"version": 3}}})
}

/// The two plays of the playbook, with every relative file made absolute (the harness runs from a temporary directory).
fn plays() -> Value {
    let all = playbook::plays(PLAYBOOK);
    let mut out = Vec::new();
    for name in [CHECK_PLAY, NODE_PLAY] {
        let mut play = all
            .iter()
            .find(|p| p["name"] == name)
            .unwrap_or_else(|| panic!("no play {name:?}"))
            .clone();
        fixup(play["tasks"].as_array_mut().expect("tasks"));
        out.push(play);
    }
    Value::Array(out)
}

fn fixup(tasks: &mut [Value]) {
    let root = repo::path("platform/playbooks").display().to_string();
    for task in tasks {
        for key in ["block", "rescue", "always"] {
            if let Some(inner) = task.get_mut(key).and_then(Value::as_array_mut) {
                fixup(inner);
            }
        }
        for file in [
            "/ansible.builtin.include_tasks",
            "/ansible.builtin.copy/src",
        ] {
            if let Some(value) = task.pointer_mut(file) {
                *value = json!(format!("{root}/{}", value.as_str().unwrap()));
            }
        }
        if let Some(value) = task.pointer_mut("/ansible.builtin.command/stdin") {
            *value = json!(
                value
                    .as_str()
                    .unwrap()
                    .replace("'files/", &format!("'{root}/files/"))
            );
        }
    }
}

/// The output of the task `name`, up to the next one.
fn task<'a>(out: &'a str, name: &str) -> &'a str {
    let head = format!("TASK [{name}]");
    let (_, rest) = out
        .split_once(&head)
        .unwrap_or_else(|| panic!("no task {name:?}: {out}"));
    rest.split("\nTASK [").next().unwrap()
}

/// The run failed in the task `name` for `reason`.
fn assert_refused(run: &Run, name: &str, reason: &str) {
    assert!(!run.ok, "{}", run.out);
    let text = task(&run.out, name);
    assert!(
        text.contains("fatal: ") && text.contains(reason),
        "{name}: {}",
        run.out
    );
}

fn changed(run: &Run) -> &str {
    let line = run
        .out
        .lines()
        .find(|l| l.starts_with("n1 ") && l.contains("changed="));
    let line = line.unwrap_or_else(|| panic!("no recap for n1: {}", run.out));
    line.split_whitespace()
        .find(|w| w.starts_with("changed="))
        .unwrap()
}

fn source(name: &str) -> String {
    std::fs::read_to_string(repo::path(&format!("platform/playbooks/files/{name}"))).unwrap()
}

#[test]
fn the_extra_vars_and_the_checkout_are_checked_first_and_every_file_is_pinned() {
    // Arrange
    // `playbook::plays` leaves out the first import, so that one is read from the text.
    let text = agent_cloud_tests::text::read(PLAYBOOK);
    // Act
    let all = playbook::plays(PLAYBOOK);
    let first = text
        .lines()
        .find(|line| line.contains("ansible.builtin.import_playbook:"))
        .expect("a playbook import");
    // Assert
    assert!(
        first.ends_with(" refuse-internal-extra-vars.yml"),
        "{first}"
    );
    assert_eq!(
        all[0]["ansible.builtin.import_playbook"],
        "require-reviewed-checkout.yml"
    );
    let pinned = all[0]["vars"]["_reviewed_checkout_payload_paths"]
        .as_array()
        .expect("the pinned paths");
    for file in [
        "deploy-proxmox-boot-watcher.yml",
        "files/agent-cloud-boot-watcher.py",
        "files/agent-cloud-boot-watcher.service",
        "files/agent-cloud-boot-watcher.timer",
        "tasks/proxmox-node-root-credentials.yml",
        "tasks/proxmox-node-root-target.yml",
        "tasks/proxmox-node-root-login.yml",
        "tasks/proxmox-node-root-cleanup.yml",
    ] {
        assert!(
            pinned.contains(&json!(format!("platform/playbooks/{file}"))),
            "{file} is not pinned"
        );
    }
}

#[test]
fn an_inventory_only_name_as_an_extra_var_is_refused_before_any_request() {
    for (name, value) in [
        ("proxmox_boot_watcher_nodes", json!(["n1"])),
        ("proxmox_nodes_kept_off", json!([])),
        ("o11y_watch_webhook_hosts", json!(["127.0.0.1"])),
        ("node_trust_prefix", json!("/tmp")),
    ] {
        // Arrange
        let site = Site::new();
        // Act
        let run = site.ansible(
            &site.inventory(),
            &json!({"target_node": "n1", name: value}),
            &[],
        );
        // Assert
        assert_refused(
            &run,
            "Refuse the inventory-only inputs as extra vars",
            "declared in inventory only",
        );
        assert!(site.server.requests().is_empty(), "{name}");
    }
}

#[test]
fn a_node_that_is_not_the_only_one_named_for_the_watcher_is_refused_before_any_request() {
    // Arrange: n1 and n2 are Proxmox nodes, n3 is none. Two watchers would each start machines and post.
    for (named, extra) in [
        (json!(["n1"]), json!({"target_node": "n2"})),
        (json!(["n3"]), json!({"target_node": "n3"})),
        (json!(["n1"]), json!({})),
        (json!(["n1", "n2"]), json!({"target_node": "n1"})),
        (json!("n1"), json!({"target_node": "n1"})),
    ] {
        let site = Site::new();
        let mut inventory = site.inventory();
        inventory["all"]["vars"]["proxmox_boot_watcher_nodes"] = named.clone();
        // Act
        let run = site.ansible(&inventory, &extra, &[]);
        // Assert
        let name = "Require one node of proxmox_nodes that the watcher belongs on";
        assert_refused(&run, name, "must be one host of group proxmox_nodes");
        assert!(site.server.requests().is_empty(), "{named} {extra}");
    }
}

#[test]
fn nodes_kept_off_that_are_no_list_are_refused_before_any_request() {
    for value in [json!("n9"), json!({"n9": true})] {
        // Arrange
        let site = Site::new();
        let mut inventory = site.inventory();
        inventory["all"]["vars"]["proxmox_nodes_kept_off"] = value;
        // Act
        let run = site.ansible(&inventory, &json!({"target_node": "n1"}), &[]);
        // Assert
        assert_refused(
            &run,
            "Require the nodes kept off to be a list",
            "must be a list of node names",
        );
        assert!(site.server.requests().is_empty());
    }
}

#[test]
fn a_limit_that_skips_the_checks_is_refused_on_the_node_play() {
    for (limit, name, reason) in [
        (
            "n1",
            "Refuse when the checks of the first play did not run",
            "did not run",
        ),
        (
            "n2",
            "Refuse a run that leaves out the target node",
            "a --limit leaves it out",
        ),
        (
            "localhost",
            "Refuse a run with --limit",
            "run without --limit",
        ),
    ] {
        // Arrange
        let site = Site::new();
        let before = site.files();
        // Act
        let run = site.deploy(&["--limit", limit]);
        // Assert
        assert_refused(&run, name, reason);
        assert_eq!(site.files(), before);
        assert!(site.server.requests().is_empty());
    }
}

#[test]
fn a_webhook_that_cannot_be_used_is_refused_before_the_node_play() {
    let hook = |url: &str| (200, secret(&json!({"alert_discord_webhook_url": url})));
    let (rule, reason) = (
        "Require a Discord webhook to report through",
        "run Seed o11y Alert Webhook",
    );
    for (answer, name, reason) in [
        // The read is a no_log task, so its refusal shows no reason.
        (
            (403, json!({"errors": ["permission denied"]})),
            "Read the alert webhook",
            "",
        ),
        ((200, secret(&json!({}))), rule, reason),
        (hook("https://chat.example/api/webhooks/1/x"), rule, reason),
        (hook("http://127.0.0.1/other/1/x"), rule, reason),
    ] {
        // Arrange
        let site = Site::with_webhook(Some(answer));
        let before = site.files();
        // Act
        let run = site.deploy(&[]);
        // Assert
        assert_refused(&run, name, reason);
        assert!(
            !run.out.contains(&format!("PLAY [{NODE_PLAY}]")),
            "{}",
            run.out
        );
        assert_eq!(site.files(), before);
    }
}

#[test]
fn check_mode_shows_the_look_and_writes_nothing() {
    // Arrange
    let site = Site::new();
    let before = site.files();
    // Act
    let run = site.deploy(&["--check"]);
    // Assert
    assert!(run.ok, "{}", run.out);
    assert!(
        task(&run.out, "Show what the watcher would do now").contains("nothing to report"),
        "{}",
        run.out
    );
    assert_eq!(site.files(), before);
    let calls = std::fs::read_to_string(site.state("pvesh")).unwrap();
    assert_eq!(
        calls, "get /cluster/status\nget /cluster/resources\n",
        "only the look ran"
    );
    assert!(
        !site.state("systemctl").exists(),
        "systemd was not asked for anything"
    );
    assert!(site.posted().is_empty());
    assert_eq!(run.leftover, Vec::<String>::new());
}

#[test]
fn a_first_run_installs_and_proves_and_a_second_run_changes_nothing_and_proves_again() {
    // Arrange
    let site = Site::new();
    // Act
    let first = site.deploy(&[]);
    let files = site.files();
    let second = site.deploy(&[]);
    // Assert: the four files.
    assert!(first.ok, "{}", first.out);
    for (path, mode, text) in [
        (
            "usr/local/sbin/agent-cloud-boot-watcher",
            0o755,
            source("agent-cloud-boot-watcher.py"),
        ),
        (
            "etc/systemd/system/agent-cloud-boot-watcher.service",
            0o644,
            source("agent-cloud-boot-watcher.service"),
        ),
        (
            "etc/systemd/system/agent-cloud-boot-watcher.timer",
            0o644,
            source("agent-cloud-boot-watcher.timer"),
        ),
    ] {
        assert_eq!(files[path], (mode, text), "{path}");
    }
    let (mode, config) = &files["etc/agent-cloud-boot-watcher.json"];
    assert_eq!(*mode, 0o600);
    let hook = format!("{}/api/webhooks/1/{HOOK_SECRET}", site.server.url());
    let config: Value = serde_json::from_str(config).unwrap();
    assert_eq!(config, json!({"webhook": hook, "nodes_kept_off": ["n9"]}));
    // The timer, not the service, is enabled and started, once.
    let calls = std::fs::read_to_string(site.state("systemctl")).unwrap();
    for verb in ["enable", "start"] {
        let of_verb: Vec<&str> = calls
            .lines()
            .filter(|l| l.split(' ').next() == Some(verb))
            .collect();
        assert_eq!(
            of_verb,
            [format!("{verb} agent-cloud-boot-watcher.timer")],
            "{calls}"
        );
    }
    assert!(calls.contains("daemon-reload"), "{calls}");
    // The second run.
    assert!(second.ok, "{}", second.out);
    assert_eq!(changed(&second), "changed=0", "{}", second.out);
    assert_eq!(site.files(), files);
    // The play names the whole group, and no task after the selection runs for the other node.
    let head = "TASK [Refuse when the checks of the first play did not run]";
    let (_, work) = first.out.split_once(head).expect("the node play");
    assert!(!work.contains("[n2"), "{}", first.out);
    // One proof in each run.
    let text =
        "Test of the boot watcher: n1 asked n2 to start vm 101, which already runs, and n2 did.";
    assert_eq!(site.posted(), [text, text]);
    assert_eq!((first.leftover, second.leftover), (vec![], vec![]));
}

#[test]
fn a_failed_proof_fails_the_run() {
    // Arrange: Proxmox takes the start and does nothing.
    let site = Site::new();
    std::fs::write(site.state("no-start"), "").unwrap();
    // Act
    let run = site.deploy(&[]);
    // Assert
    let name = "Prove a start on another node and a message to Discord";
    assert_refused(
        &run,
        name,
        "proof failed: n2 has no new start task for vm 101",
    );
    assert!(site.posted().is_empty());
    assert_eq!(run.leftover, Vec::<String>::new());
}

#[test]
fn a_timer_that_is_not_active_fails_the_run() {
    // Arrange: systemd reports a good start of the timer, and the timer is not active.
    let site = Site::new();
    std::fs::write(site.state("no-timer"), "").unwrap();
    // Act
    let run = site.deploy(&[]);
    // Assert
    assert_refused(
        &run,
        "Require the timer to be enabled and active",
        "is enabled and inactive",
    );
}
