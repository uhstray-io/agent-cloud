//! The playbook tier of `platform/playbooks/bootstrap-proxmox-node-trust.yml` (AC-1151).
//!
//! - A first run places the forced-command script with mode 0755, byte-identical to
//!   `platform/playbooks/files/agent-cloud-node-trust.sh`; writes the config with exactly three lines, the root
//!   fingerprint upper-cased in colon-separated pairs; appends the restricted key line to the file that
//!   `root/.ssh/authorized_keys` links to, keeping its old lines byte-identical and the symlink a symlink; and records
//!   the node's host key in OpenBao through a version-guarded write that refuses a present key.
//! - A second run with that host key recorded writes nothing to OpenBao, changes nothing on the node and reports
//!   changed=0.
//! - A recorded host key that differs from the live one is refused before any node write or OpenBao write.
//! - Another `agent-cloud-node-trust` key line already in authorized_keys is refused, the file left byte-identical.
//! - Each input refusal of the first play (confirm, target, sshpass, fingerprint, metric receiver, controller CIDR,
//!   with a trailing newline refused in each pattern) stops the run before any OpenBao request and any node change.
//! - `node_trust_prefix`, `proxmox_metric_server`, `firewall_controller_cidr` and `stepca_root_fingerprint` sent as extra
//!   vars are refused in every
//!   templated spelling; the same values from inventory pass.
//! - Check mode changes no node file and writes nothing to OpenBao: the fake receives the AppRole login and the secret
//!   read, and no other request.
//! - A malformed controller key is refused after the secret read and before the node play, and a scratch directory made
//!   for a recorded host key is removed.
//! - A re-run with a recorded host key gives the node the host vars `ansible_host_key_checking: true` and
//!   `ansible_ssh_common_args` with `StrictHostKeyChecking=yes`, `GlobalKnownHostsFile=/dev/null` and a
//!   `UserKnownHostsFile=` holding exactly `<address> <recorded key>`, and removes that per-run scratch directory, also when the run is refused; a first
//!   contact sets neither var. Both give the node the host var `ansible_ssh_extra_args` that limits the login probe
//!   to the password.
//! - An `ansible_port` or `ansible_ssh_port` other than 22 set on the node in inventory is refused before any OpenBao
//!   request.
//! - The root password never appears in any run's output.
//! - The playbook imports the extra-var guard first and the reviewed-checkout gate second, pinning itself, the
//!   script and the three `tasks/proxmox-node-root-*.yml` files it logs in with.
//!
//! Each run executes the playbook's two plays through ansible-playbook on this machine. No task is
//! replaced: the transport guard passes for the fake OpenBao on 127.0.0.1 (`http::Server`), which answers the AppRole
//! login, the secret read and the merge of `tasks/bao-merge-keys.yml` with synthetic values. The node is
//! a host with `ansible_connection: local` and `node_trust_prefix` set to a temporary directory laid out as a Proxmox
//! node, `root/.ssh/authorized_keys` a symlink to `etc/pve/priv/authorized_keys`. A stub run proves the Jinja, the
//! file writes and the requests, not the SSH connection: the password-login probe cannot fail on a local connection,
//! and the password is never used. Every key is generated at test time with `ssh-keygen`; the password is a sentinel.
//!
//! Because the stub node uses a local connection, no test sees the ssh command line. The pin tests read the host vars
//! the node play receives (through a probe task injected as its first task); that `ansible_host_key_checking: true`
//! makes the ssh connection plugin drop its earlier `StrictHostKeyChecking=no` is established by reading ansible-core
//! (`plugins/connection/ssh.py`, `config/manager.py`), not by a run.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, repo, seed, text};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/bootstrap-proxmox-node-trust.yml";
const SCRIPT: &str = "platform/playbooks/files/agent-cloud-node-trust.sh";
const CHECK_PLAY: &str = "Check the node trust bootstrap inputs and read its credentials";
const NODE_PLAY: &str = "Bootstrap CA trust on the Proxmox node";
const REFUSAL_TASK: &str = "Refuse the inventory-only inputs as extra vars";
const READ_TASK: &str = "Read the Proxmox node SSH secret";
const CREDENTIALS: &str = "platform/playbooks/tasks/proxmox-node-root-credentials.yml";
const LOGIN: &str = "platform/playbooks/tasks/proxmox-node-root-login.yml";
const CLEANUP: &str = "platform/playbooks/tasks/proxmox-node-root-cleanup.yml";
const NODE: &str = "pve-test-a";
const PASSWORD: &str = "SENTINEL-ROOT-PASSWORD";
const TOKEN: &str = "SENTINEL-BAO-TOKEN";
const FINGERPRINT: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
const RECEIVER: &str = "o11y-otlp-http.example.internal";
const PORT: i64 = 4319;
const CIDR: &str = "192.0.2.10/32";
const SECRET_PATH: &str = "/v1/secret/data/services/ssh/proxmox-nodes";
const LOGIN_PATH: &str = "/v1/auth/approle/login";
const PASSWORD_ONLY: &str =
    "-o PubkeyAuthentication=no -o PreferredAuthentications=password,keyboard-interactive";
const OLD_LINES: &str = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldKeyOne old-one\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldKeyTwo old-two\n";

/// `ssh-keygen` writes an ed25519 pair at `file`; returns the public key file's text.
fn keygen(file: &Path) -> String {
    let made = process::run(
        process::scrubbed("ssh-keygen", file.parent().unwrap())
            .args(["-q", "-t", "ed25519", "-N", "", "-C", "test", "-f"])
            .arg(file),
    );
    assert!(
        made.status.success(),
        "ssh-keygen: {}",
        process::output_text(&made)
    );
    std::fs::read_to_string(file.with_extension("pub")).unwrap()
}

fn two_fields(key: &str) -> String {
    key.split_whitespace().take(2).collect::<Vec<_>>().join(" ")
}

/// A node laid out under `prefix`, and the controller's public key.
struct Node {
    _tmp: TempDir,
    prefix: PathBuf,
    public_key: String,
}

impl Node {
    fn new() -> Node {
        let tmp = TempDir::new().unwrap();
        let prefix = tmp.path().join("node");
        for dir in ["etc/ssh", "etc/pve/priv", "usr/local/sbin", "root/.ssh"] {
            std::fs::create_dir_all(prefix.join(dir)).unwrap();
        }
        keygen(&prefix.join("etc/ssh/ssh_host_ed25519_key"));
        let target = prefix.join("etc/pve/priv/authorized_keys");
        std::fs::write(&target, OLD_LINES).unwrap();
        std::os::unix::fs::symlink(&target, prefix.join("root/.ssh/authorized_keys")).unwrap();
        std::fs::create_dir(tmp.path().join("ctl")).unwrap();
        let public_key = keygen(&tmp.path().join("ctl/id"));
        Node {
            _tmp: tmp,
            prefix,
            public_key,
        }
    }

    fn live_host_key(&self) -> String {
        two_fields(
            &std::fs::read_to_string(self.prefix.join("etc/ssh/ssh_host_ed25519_key.pub")).unwrap(),
        )
    }

    fn key_line(&self) -> String {
        format!(
            "from=\"{CIDR}\",restrict,command=\"/usr/local/sbin/agent-cloud-node-trust\" {} agent-cloud-node-trust",
            two_fields(&self.public_key)
        )
    }

    fn authorized(&self) -> String {
        std::fs::read_to_string(self.prefix.join("etc/pve/priv/authorized_keys")).unwrap()
    }

    /// Every entry under the prefix: a symlink as its target, a file as its mode and bytes.
    fn snapshot(&self) -> BTreeMap<String, String> {
        fn walk(root: &Path, dir: &Path, out: &mut BTreeMap<String, String>) {
            for entry in std::fs::read_dir(dir).unwrap() {
                let path = entry.unwrap().path();
                let rel = path.strip_prefix(root).unwrap().display().to_string();
                let meta = std::fs::symlink_metadata(&path).unwrap();
                if meta.file_type().is_symlink() {
                    out.insert(
                        rel,
                        format!("-> {}", std::fs::read_link(&path).unwrap().display()),
                    );
                } else if meta.is_dir() {
                    walk(root, &path, out);
                } else {
                    let bytes =
                        String::from_utf8_lossy(&std::fs::read(&path).unwrap()).into_owned();
                    out.insert(
                        rel,
                        format!("{:o} {bytes}", meta.permissions().mode() & 0o7777),
                    );
                }
            }
        }
        let mut out = BTreeMap::new();
        walk(&self.prefix, &self.prefix, &mut out);
        out
    }
}

/// The playbook's two plays, lifted by name, with every relative file the playbook names made absolute (the harness
/// runs from a temporary directory).
fn plays() -> Value {
    let all = playbook::plays(PLAYBOOK);
    let by_name = |name: &str| {
        all.iter()
            .find(|p| p["name"] == name)
            .unwrap_or_else(|| panic!("no play named {name:?}"))
            .clone()
    };
    let mut out = vec![by_name(CHECK_PLAY), by_name(NODE_PLAY)];
    for play in &mut out {
        fixup(play["tasks"].as_array_mut().expect("tasks"));
    }
    Value::Array(out)
}

/// Makes relative files absolute in `tasks` and every block, rescue and always in it.
fn fixup(tasks: &mut [Value]) {
    for task in tasks.iter_mut() {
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
                let rel = value.as_str().unwrap().to_owned();
                *value = json!(
                    repo::path(&format!("platform/playbooks/{rel}"))
                        .display()
                        .to_string()
                );
            }
        }
    }
}

fn inventory(node: &Node, bao: &str) -> Value {
    json!({"all": {
        "vars": {"openbao_addr": bao, "proxmox_metric_server": {"id": "pve-metrics", "server": RECEIVER, "port": PORT}},
        "hosts": {"localhost": {"ansible_connection": "local"}},
        "children": {
            "proxmox_nodes": {"hosts": {NODE: {
                "ansible_connection": "local",
                "node_trust_prefix": node.prefix.display().to_string(),
                "firewall_controller_cidr": CIDR}}},
            "step_ca_svc": {"hosts": {"ca-test": {"ansible_connection": "local", "stepca_root_fingerprint": FINGERPRINT}}},
        },
    }})
}

struct Run {
    ok: bool,
    out: String,
    /// The `.node-trust-kh-` entries left in the run's temp root (its TMPDIR) after the run.
    leftover: Vec<String>,
}

/// Runs `plays` with `inv` and `extra` (a JSON object or `@file`), `--check` when `check`. `path` is the PATH the
/// run gets; `None` gives a stub `sshpass` first. The password must never be printed.
fn ansible(plays: &Value, inv: &Value, extra: &str, check: bool, path: Option<String>) -> Run {
    let tmp = TempDir::new().unwrap();
    let inv = playbook::write(tmp.path(), "inv.json", inv);
    let play = playbook::write(tmp.path(), "play.json", plays);
    let path = path.unwrap_or_else(|| {
        process::fake_bin(tmp.path(), &[("sshpass", "exit 0\n")])
            .into_string()
            .unwrap()
    });
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &play.display().to_string(),
    );
    cmd.env("PATH", path).arg("-e").arg(extra);
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    let out = process::output_text(&output);
    seed::assert_never_printed(&out, &[("root_password", PASSWORD), ("token", TOKEN)]);
    let leftover = std::fs::read_dir(tmp.path())
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|n| n.starts_with(".node-trust-kh-"))
        .collect();
    Run {
        ok: output.status.success(),
        out,
        leftover,
    }
}

fn confirmed() -> String {
    json!({"target_node": NODE, "confirm_bootstrap": NODE}).to_string()
}

/// A fake OpenBao holding `data` at version 3. It answers the AppRole login, then the secret read and the merge's first
/// GET with `data`, the guarded POST, and the merge's read-back GET with `merged`.
fn bao(data: Value, merged: Value) -> Server {
    let server = Server::start();
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(LOGIN_PATH))
            .respond_with(seed::reply(200, &json!({"auth": {"client_token": TOKEN}}))),
    );
    let reply = |method: &str, body: Value| {
        Mock::given(matchers::method(method))
            .and(matchers::path(SECRET_PATH))
            .respond_with(seed::reply(200, &body))
    };
    server.mount(
        reply(
            "GET",
            json!({"data": {"data": data, "metadata": {"version": 3}}}),
        )
        .up_to_n_times(2)
        .with_priority(1),
    );
    server.mount(reply(
        "GET",
        json!({"data": {"data": merged, "metadata": {"version": 4}}}),
    ));
    server.mount(reply("POST", json!({"data": {"version": 4}})));
    server
}

fn stored(node: &Node, recorded: Option<&str>) -> Value {
    let mut data = json!({"root_password": PASSWORD, "public_key": node.public_key.trim_end()});
    if let Some(key) = recorded {
        data[format!("host_key_{NODE}")] = json!(key);
    }
    data
}

/// One full run of the playbook for `node`, OpenBao holding `recorded` as the node's host key.
fn bootstrap(node: &Node, recorded: Option<&str>, check: bool) -> (Server, Run) {
    let server = bao(
        stored(node, recorded),
        stored(node, Some(&node.live_host_key())),
    );
    let out = ansible(
        &plays(),
        &inventory(node, &server.url()),
        &confirmed(),
        check,
        None,
    );
    (server, out)
}

fn sent(server: &Server) -> Vec<String> {
    seed::recorded(server)
        .into_iter()
        .map(|(m, p)| format!("{m} {p}"))
        .collect()
}

/// The requests of a run that reads the credentials and writes nothing.
fn login_and_read() -> Vec<String> {
    vec![format!("POST {LOGIN_PATH}"), format!("GET {SECRET_PATH}")]
}

fn recap_changed(out: &str, host: &str) -> String {
    out.lines()
        .find(|l| l.starts_with(host) && l.contains("changed="))
        .unwrap_or_else(|| panic!("no recap for {host}: {out}"))
        .split_whitespace()
        .find(|w| w.starts_with("changed="))
        .unwrap()
        .to_owned()
}

#[test]
fn a_first_run_places_the_script_config_and_key_line_and_records_the_host_key() {
    // Arrange
    let node = Node::new();

    // Act
    let (server, run) = bootstrap(&node, None, false);

    // Assert: the script.
    assert!(run.ok, "{}", run.out);
    let script = node.prefix.join("usr/local/sbin/agent-cloud-node-trust");
    assert_eq!(
        std::fs::read(&script).unwrap(),
        std::fs::read(repo::path(SCRIPT)).unwrap()
    );
    assert_eq!(
        std::fs::metadata(&script).unwrap().permissions().mode() & 0o7777,
        0o755
    );
    // The config, three lines.
    let pairs: Vec<String> = FINGERPRINT
        .to_uppercase()
        .as_bytes()
        .chunks(2)
        .map(|c| String::from_utf8(c.to_vec()).unwrap())
        .collect();
    assert_eq!(
        std::fs::read_to_string(node.prefix.join("etc/agent-cloud-node-trust.conf")).unwrap(),
        format!(
            "ROOT_FINGERPRINT={}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT={PORT}\n",
            pairs.join(":")
        )
    );
    // The symlink stays, its target gains exactly the key line.
    let link = node.prefix.join("root/.ssh/authorized_keys");
    assert!(
        std::fs::symlink_metadata(&link)
            .unwrap()
            .file_type()
            .is_symlink()
    );
    assert_eq!(
        node.authorized(),
        format!("{OLD_LINES}{}\n", node.key_line())
    );
    // The login and the read, then the merge: GET, guarded POST at version 3 with the live host key, read-back GET.
    assert_eq!(
        sent(&server),
        vec![
            format!("POST {LOGIN_PATH}"),
            format!("GET {SECRET_PATH}"),
            format!("GET {SECRET_PATH}"),
            format!("POST {SECRET_PATH}"),
            format!("GET {SECRET_PATH}")
        ]
    );
    let post = server
        .requests()
        .into_iter()
        .find(|r| r.method.as_str() == "POST" && r.url.path() == SECRET_PATH)
        .unwrap();
    let body = seed::json_body(&post);
    assert_eq!(
        body["data"][format!("host_key_{NODE}")],
        json!(node.live_host_key())
    );
    assert_eq!(body["options"]["cas"].to_string().trim_matches('"'), "3");
}

#[test]
fn a_second_run_with_the_host_key_recorded_changes_nothing() {
    // Arrange
    let node = Node::new();
    let (_first, first) = bootstrap(&node, None, false);
    assert!(first.ok, "{}", first.out);
    let before = node.snapshot();

    // Act
    let (server, run) = bootstrap(&node, Some(&node.live_host_key()), false);

    // Assert
    assert!(run.ok, "{}", run.out);
    assert_eq!(sent(&server), login_and_read());
    assert_eq!(node.snapshot(), before);
    assert_eq!(recap_changed(&run.out, NODE), "changed=0", "{}", run.out);
}

#[test]
fn a_recorded_host_key_that_differs_is_refused_before_any_write() {
    // Arrange
    let node = Node::new();
    let before = node.snapshot();
    let other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherHostKeyOtherHostKeyOtherHostKey";

    // Act
    let (server, run) = bootstrap(&node, Some(other), false);

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(
        run.out.contains("differs from the recorded one"),
        "{}",
        run.out
    );
    assert_eq!(node.snapshot(), before);
    assert_eq!(sent(&server), login_and_read());
}

#[test]
fn another_agent_cloud_node_trust_key_line_is_refused_and_the_file_kept() {
    // Arrange
    let node = Node::new();
    let target = node.prefix.join("etc/pve/priv/authorized_keys");
    let foreign = format!(
        "{OLD_LINES}from=\"198.51.100.0/24\",restrict,command=\"/usr/local/sbin/agent-cloud-node-trust\" {} agent-cloud-node-trust\n",
        two_fields(OLD_LINES)
    );
    std::fs::write(&target, &foreign).unwrap();

    // Act
    let (_server, run) = bootstrap(&node, None, false);

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(
        run.out
            .contains("a different agent-cloud-node-trust key line is present"),
        "{}",
        run.out
    );
    assert_eq!(std::fs::read_to_string(&target).unwrap(), foreign);
}

/// A shim directory for a run without `sshpass`: it holds a symlink to the first executable of each name found on
/// `path`, except `sshpass`. The run's PATH is the shim directory alone, so leaving out `sshpass` leaves out no other
/// program, even when `sshpass` shares a directory such as `/usr/bin` with `mkdir` and `sh`.
fn shim_without_sshpass(path: &std::ffi::OsStr) -> (TempDir, String) {
    let shim = TempDir::new().unwrap();
    for dir in std::env::split_paths(path) {
        let Ok(entries) = std::fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let name = entry.file_name();
            if name == "sshpass" || shim.path().join(&name).symlink_metadata().is_ok() {
                continue;
            }
            let target = entry.path();
            let executable = std::fs::metadata(&target)
                .map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
                .unwrap_or(false);
            if executable {
                std::os::unix::fs::symlink(&target, shim.path().join(&name)).unwrap();
            }
        }
    }
    let shim_path = shim.path().display().to_string();
    (shim, shim_path)
}

/// Runs the first play with no `sshpass` on PATH (through the shim built from `path`) and asserts the refusal.
fn assert_refused_without_sshpass(node: &Node, path: &std::ffi::OsStr) {
    let before = node.snapshot();
    let server = bao(stored(node, None), stored(node, None));
    let inv = inventory(node, &server.url());
    let (_shim, shim_path) = shim_without_sshpass(path);

    let run = ansible(&plays(), &inv, &confirmed(), false, Some(shim_path));

    assert!(!run.ok, "{}", run.out);
    assert!(
        run.out.contains("sshpass is not on the runner"),
        "{}",
        run.out
    );
    assert!(sent(&server).is_empty(), "{:?}", sent(&server));
    assert_eq!(node.snapshot(), before);
}

#[test]
fn the_no_sshpass_row_refuses_when_sshpass_shares_a_directory_with_mkdir_and_sh() {
    // Arrange: a directory first on PATH that holds sshpass beside mkdir, sh and the other programs, as /usr/bin does
    // on the CI runner. Every inherited directory that holds mkdir or sh is folded into it (each of its programs
    // symlinked there) and left out of PATH, so that directory is the only source of those programs.
    let node = Node::new();
    let fake = TempDir::new().unwrap();
    std::fs::write(fake.path().join("sshpass"), "#!/bin/sh\nexit 0\n").unwrap();
    std::fs::set_permissions(
        fake.path().join("sshpass"),
        std::fs::Permissions::from_mode(0o755),
    )
    .unwrap();
    let inherited = std::env::var_os("PATH").unwrap_or_default();
    let mut rest = Vec::new();
    for dir in std::env::split_paths(&inherited) {
        if !(dir.join("mkdir").is_file() || dir.join("sh").is_file()) {
            rest.push(dir);
            continue;
        }
        for entry in std::fs::read_dir(&dir).unwrap().flatten() {
            let link = fake.path().join(entry.file_name());
            if link.symlink_metadata().is_err() {
                std::os::unix::fs::symlink(entry.path(), link).unwrap();
            }
        }
    }
    assert!(fake.path().join("mkdir").exists() && fake.path().join("sh").exists());
    let mut dirs = vec![fake.path().to_path_buf()];
    dirs.extend(rest);
    let path = std::env::join_paths(dirs).unwrap();

    // Act and assert
    assert_refused_without_sshpass(&node, &path);
}

#[test]
fn each_input_refusal_stops_before_any_request_or_node_change() {
    let node = Node::new();
    type Edit = Box<dyn Fn(&mut Value, &mut Value)>;
    let nodevar = |key: &'static str, v: Value| -> Edit {
        Box::new(move |inv, _| {
            inv["all"]["children"]["proxmox_nodes"]["hosts"][NODE][key] = v.clone()
        })
    };
    let metric = |v: Value| -> Edit {
        Box::new(move |inv, _| inv["all"]["vars"]["proxmox_metric_server"] = v.clone())
    };
    let fp = |v: Value| -> Edit {
        Box::new(move |inv, _| {
            inv["all"]["children"]["step_ca_svc"]["hosts"]["ca-test"]["stepca_root_fingerprint"] =
                v.clone()
        })
    };
    let cases: Vec<(&str, Edit, &str, bool)> = vec![
        (
            "wrong confirm",
            Box::new(|_, e| e["confirm_bootstrap"] = json!("pve-test-b")),
            "must be one host of group proxmox_nodes",
            true,
        ),
        (
            "missing confirm",
            Box::new(|_, e| {
                e.as_object_mut().unwrap().remove("confirm_bootstrap");
            }),
            "must be one host of group proxmox_nodes",
            true,
        ),
        (
            "target outside proxmox_nodes",
            Box::new(|_, e| {
                e["target_node"] = json!("ca-test");
                e["confirm_bootstrap"] = json!("ca-test");
            }),
            "must be one host of group proxmox_nodes",
            true,
        ),
        (
            "no sshpass",
            Box::new(|_, _| {}),
            "sshpass is not on the runner",
            false,
        ),
        (
            "short fingerprint",
            fp(json!(&FINGERPRINT[1..])),
            "stepca_root_fingerprint must be 64 hex digits",
            true,
        ),
        (
            "non-hex fingerprint",
            fp(json!(format!("g{}", &FINGERPRINT[1..]))),
            "stepca_root_fingerprint must be 64 hex digits",
            true,
        ),
        (
            "fingerprint with a newline",
            fp(json!(format!("{FINGERPRINT}\n"))),
            "stepca_root_fingerprint must be 64 hex digits",
            true,
        ),
        (
            "two step-ca hosts",
            Box::new(|inv, _| {
                inv["all"]["children"]["step_ca_svc"]["hosts"]["ca-test-2"] =
                    json!({"stepca_root_fingerprint": FINGERPRINT})
            }),
            "exactly one host",
            true,
        ),
        (
            "missing receiver",
            Box::new(|inv, _| {
                inv["all"]["vars"]
                    .as_object_mut()
                    .unwrap()
                    .remove("proxmox_metric_server");
            }),
            "proxmox_metric_server must be a mapping",
            true,
        ),
        (
            "receiver not a mapping",
            metric(json!([RECEIVER])),
            "proxmox_metric_server must be a mapping",
            true,
        ),
        (
            "receiver without an id",
            metric(json!({"server": RECEIVER, "port": PORT})),
            "proxmox_metric_server must be a mapping with exactly the keys id, server and port",
            true,
        ),
        (
            "receiver name with a space",
            metric(json!({"id": "pve-metrics", "server": "bad name", "port": PORT})),
            "proxmox_metric_server server must be a lowercase DNS name",
            true,
        ),
        (
            "receiver name with a newline",
            metric(json!({"id": "pve-metrics", "server": format!("{RECEIVER}\n"), "port": PORT})),
            "proxmox_metric_server server must be a lowercase DNS name",
            true,
        ),
        (
            "uppercase receiver name",
            metric(json!({"id": "pve-metrics", "server": RECEIVER.to_uppercase(), "port": PORT})),
            "proxmox_metric_server server must be a lowercase DNS name",
            true,
        ),
        (
            "single-label receiver name",
            metric(json!({"id": "pve-metrics", "server": "o11y", "port": PORT})),
            "proxmox_metric_server server must be a lowercase DNS name",
            true,
        ),
        (
            "port 0",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": 0})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "port 65536",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": 65536})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "port 1023",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": 1023})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "port 4317",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": 4317})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "port 4318",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": 4318})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "port empty",
            metric(json!({"id": "pve-metrics", "server": RECEIVER, "port": ""})),
            "proxmox_metric_server port must be a number from 1024 to 65535",
            true,
        ),
        (
            "missing cidr",
            Box::new(|inv, _| {
                inv["all"]["children"]["proxmox_nodes"]["hosts"][NODE]
                    .as_object_mut()
                    .unwrap()
                    .remove("firewall_controller_cidr");
            }),
            "must be one IPv4 CIDR",
            true,
        ),
        (
            "cidr octet 256",
            nodevar("firewall_controller_cidr", json!("192.0.2.256/32")),
            "must be one IPv4 CIDR",
            true,
        ),
        (
            "cidr prefix 33",
            nodevar("firewall_controller_cidr", json!("192.0.2.10/33")),
            "must be one IPv4 CIDR",
            true,
        ),
        (
            "cidr octet with a leading zero",
            nodevar("firewall_controller_cidr", json!("192.0.2.010/32")),
            "must be one IPv4 CIDR",
            true,
        ),
        (
            "cidr without prefix",
            nodevar("firewall_controller_cidr", json!("192.0.2.10")),
            "must be one IPv4 CIDR",
            true,
        ),
        (
            "cidr with a newline",
            nodevar("firewall_controller_cidr", json!(format!("{CIDR}\n"))),
            "must be one IPv4 CIDR",
            true,
        ),
    ];
    let (_shim, shim_path) = shim_without_sshpass(&std::env::var_os("PATH").unwrap_or_default());
    for (label, edit, message, sshpass) in cases {
        // Arrange
        let before = node.snapshot();
        let server = bao(stored(&node, None), stored(&node, None));
        let mut inv = inventory(&node, &server.url());
        let mut extra = json!({"target_node": NODE, "confirm_bootstrap": NODE});
        edit(&mut inv, &mut extra);
        let path = (!sshpass).then(|| shim_path.clone());

        // Act
        let run = ansible(&plays(), &inv, &extra.to_string(), false, path);

        // Assert
        assert!(!run.ok, "{label}: {}", run.out);
        assert!(run.out.contains(message), "{label}: {}", run.out);
        assert!(
            !run.out.contains(&format!("TASK [{READ_TASK}]")),
            "{label}: {}",
            run.out
        );
        assert!(sent(&server).is_empty(), "{label}: {:?}", sent(&server));
        assert_eq!(node.snapshot(), before, "{label}");
    }
}

#[test]
fn the_receiver_ports_at_each_end_of_the_range_pass() {
    for port in [1024, 65535] {
        // Arrange
        let node = Node::new();
        let server = bao(
            stored(&node, None),
            stored(&node, Some(&node.live_host_key())),
        );
        let mut inv = inventory(&node, &server.url());
        inv["all"]["vars"]["proxmox_metric_server"]["port"] = json!(port);

        // Act
        let run = ansible(&plays(), &inv, &confirmed(), false, None);

        // Assert
        assert!(run.ok, "port {port}: {}", run.out);
        assert!(
            std::fs::read_to_string(node.prefix.join("etc/agent-cloud-node-trust.conf"))
                .unwrap()
                .ends_with(&format!("RECEIVER_PORT={port}\n")),
            "port {port}"
        );
    }
}

/// `stored` with the controller key replaced by `key`, byte for byte.
fn stored_with_public_key(node: &Node, recorded: Option<&str>, key: &str) -> Value {
    let mut data = stored(node, recorded);
    data["public_key"] = json!(key);
    data
}

#[test]
fn a_controller_key_with_a_second_line_is_refused_before_the_key_line_is_written() {
    // Arrange
    let node = Node::new();
    let before = node.snapshot();
    let key = format!("{}\nssh-rsa AAAA x", node.public_key.trim_end());
    let data = stored_with_public_key(&node, None, &key);
    let server = bao(data.clone(), data);

    // Act
    let run = ansible(
        &plays(),
        &inventory(&node, &server.url()),
        &confirmed(),
        false,
        None,
    );

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(run.out.contains("(an ssh-ed25519 key)"), "{}", run.out);
    assert_eq!(node.snapshot(), before);
    assert_eq!(sent(&server), login_and_read());
}

#[test]
fn a_refused_controller_key_removes_the_scratch_of_the_recorded_host_key() {
    // Arrange: the recorded host key makes the first play create the scratch directory before it checks the key.
    let node = Node::new();
    let before = node.snapshot();
    let data = stored_with_public_key(&node, Some(&node.live_host_key()), "ssh-rsa AAAA x");
    let server = bao(data.clone(), data);

    // Act
    let run = ansible(
        &plays(),
        &inventory(&node, &server.url()),
        &confirmed(),
        false,
        None,
    );

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(run.out.contains("(an ssh-ed25519 key)"), "{}", run.out);
    assert!(
        run.out
            .contains("TASK [Create the per-run known_hosts scratch directory]"),
        "{}",
        run.out
    );
    assert!(run.leftover.is_empty(), "{:?}", run.leftover);
    assert_eq!(node.snapshot(), before);
    assert_eq!(sent(&server), login_and_read());
}

#[test]
fn a_controller_key_with_one_trailing_newline_is_accepted() {
    // Arrange
    let node = Node::new();
    let key = format!("{}\n", node.public_key.trim_end());
    let server = bao(
        stored_with_public_key(&node, None, &key),
        stored_with_public_key(&node, Some(&node.live_host_key()), &key),
    );

    // Act
    let run = ansible(
        &plays(),
        &inventory(&node, &server.url()),
        &confirmed(),
        false,
        None,
    );

    // Assert
    assert!(run.ok, "{}", run.out);
    assert_eq!(
        node.authorized(),
        format!("{OLD_LINES}{}\n", node.key_line())
    );
}

#[test]
fn the_inventory_only_inputs_as_extra_vars_are_refused_in_every_templated_spelling() {
    // Arrange: the play's own refusal, alone, on localhost.
    let node = Node::new();
    let check = playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p["name"] == CHECK_PLAY)
        .unwrap();
    let refusal = check["tasks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == REFUSAL_TASK)
        .unwrap()
        .clone();
    let single = json!([{"hosts": "localhost", "gather_facts": false, "connection": "local", "tasks": [refusal]}]);
    let inv = inventory(&node, "http://127.0.0.1:1");

    // Act: the honest values from inventory pass.
    let honest = ansible(&single, &inv, "{}", false, None);
    assert!(honest.ok, "{}", honest.out);

    // Assert
    let values = [
        (
            "node_trust_prefix",
            json!(node.prefix.display().to_string()),
        ),
        (
            "proxmox_metric_server",
            inv["all"]["vars"]["proxmox_metric_server"].clone(),
        ),
        ("firewall_controller_cidr", json!(CIDR)),
        ("stepca_root_fingerprint", json!(FINGERPRINT)),
    ];
    for (name, value) in values {
        for forgery in forgeries::templated_forgeries(name, value.clone(), json!({})) {
            let dir = TempDir::new().unwrap();
            let spelling = forgery.spelling.id();
            let run = ansible(&single, &inv, &forgery.extra_vars(dir.path()), false, None);
            assert!(!run.ok, "{name} {spelling}: {}", run.out);
            assert!(
                run.out.contains("declared in inventory only"),
                "{name} {spelling}: {}",
                run.out
            );
        }
    }
}

#[test]
fn check_mode_changes_no_node_file_and_sends_only_the_login_and_the_read() {
    // Arrange
    let node = Node::new();
    let before = node.snapshot();

    // Act
    let (server, run) = bootstrap(&node, None, true);

    // Assert
    assert!(run.ok, "{}", run.out);
    assert!(
        run.out
            .contains("Check mode: would add the restricted agent-cloud-node-trust key line"),
        "{}",
        run.out
    );
    assert_eq!(node.snapshot(), before);
    assert_eq!(sent(&server), login_and_read());
}

#[test]
fn the_play_imports_the_extra_var_guard_then_the_reviewed_checkout_pinning_its_files() {
    // Arrange
    let items = playbook::loads(&text::read(PLAYBOOK));
    let items = items.as_array().expect("a playbook is a list");

    // Assert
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
    for file in [PLAYBOOK, SCRIPT, CREDENTIALS, LOGIN, CLEANUP] {
        assert!(pinned.contains(&file), "{file} is not pinned: {pinned:?}");
    }
}

/// `plays` with a probe as the node play's first task: it writes the node's `ansible_ssh_common_args` and
/// `ansible_host_key_checking` to `probe/vars.json`, and a copy of the known_hosts file the args name to
/// `probe/known_hosts`.
fn plays_with_probe(probe: &Path) -> Value {
    let mut out = plays();
    let args = "hostvars[inventory_hostname].ansible_ssh_common_args | default('')";
    let tasks = out[1]["tasks"].as_array_mut().expect("tasks");
    tasks.insert(
        0,
        json!({"name": "Probe the copy of the pinned known_hosts file", "delegate_to": "localhost",
            "when": format!("'UserKnownHostsFile=' in ({args})"),
            "ansible.builtin.copy": {
                "src": format!("{{{{ ({args}) | split('UserKnownHostsFile=') | last | split | first }}}}"),
                "dest": probe.join("known_hosts").display().to_string()}}),
    );
    tasks.insert(
        0,
        json!({"name": "Probe the pin host vars", "delegate_to": "localhost",
            "ansible.builtin.copy": {
                "content": format!("{{{{ {{'args': {args}, 'checking': hostvars[inventory_hostname].ansible_host_key_checking | default('unset'), 'extra': hostvars[inventory_hostname].ansible_ssh_extra_args | default('unset')}} | to_json }}}}"),
                "dest": probe.join("vars.json").display().to_string()}}),
    );
    out
}

fn probed_bootstrap(node: &Node, recorded: Option<&str>, probe: &Path) -> (Server, Run) {
    let server = bao(
        stored(node, recorded),
        stored(node, Some(&node.live_host_key())),
    );
    let out = ansible(
        &plays_with_probe(probe),
        &inventory(node, &server.url()),
        &confirmed(),
        false,
        None,
    );
    (server, out)
}

fn probed_vars(probe: &Path) -> Value {
    serde_json::from_str(&std::fs::read_to_string(probe.join("vars.json")).unwrap()).unwrap()
}

#[test]
fn a_re_run_with_a_recorded_key_pins_it_before_the_password_and_removes_the_scratch() {
    // Arrange
    let node = Node::new();
    let probe = TempDir::new().unwrap();
    let recorded = node.live_host_key();

    // Act
    let (_server, run) = probed_bootstrap(&node, Some(&recorded), probe.path());

    // Assert
    assert!(run.ok, "{}", run.out);
    let vars = probed_vars(probe.path());
    let args = vars["args"].as_str().unwrap();
    assert!(args.contains("-o StrictHostKeyChecking=yes"), "{args}");
    assert!(args.contains("-o UserKnownHostsFile="), "{args}");
    assert!(args.contains("-o GlobalKnownHostsFile=/dev/null"), "{args}");
    assert_eq!(vars["checking"], json!(true), "{vars}");
    assert_eq!(vars["extra"], json!(PASSWORD_ONLY), "{vars}");
    assert_eq!(
        std::fs::read_to_string(probe.path().join("known_hosts")).unwrap(),
        format!("{NODE} {recorded}\n")
    );
    assert!(run.leftover.is_empty(), "{:?}", run.leftover);
}

#[test]
fn a_first_contact_sets_no_pin() {
    // Arrange
    let node = Node::new();
    let probe = TempDir::new().unwrap();

    // Act
    let (_server, run) = probed_bootstrap(&node, None, probe.path());

    // Assert
    assert!(run.ok, "{}", run.out);
    let vars = probed_vars(probe.path());
    assert_eq!(vars["args"], json!(""), "{vars}");
    assert_eq!(vars["checking"], json!("unset"), "{vars}");
    assert_eq!(vars["extra"], json!(PASSWORD_ONLY), "{vars}");
    assert!(!probe.path().join("known_hosts").exists());
    assert!(run.leftover.is_empty(), "{:?}", run.leftover);
}

#[test]
fn a_refused_run_after_the_scratch_was_made_removes_it() {
    // Arrange
    let node = Node::new();
    let probe = TempDir::new().unwrap();
    let other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherHostKeyOtherHostKeyOtherHostKey";

    // Act
    let (_server, run) = probed_bootstrap(&node, Some(other), probe.path());

    // Assert: the directory was made (the probe copied its file), and is gone after the refusal.
    assert!(!run.ok, "{}", run.out);
    assert!(
        run.out.contains("differs from the recorded one"),
        "{}",
        run.out
    );
    assert_eq!(
        std::fs::read_to_string(probe.path().join("known_hosts")).unwrap(),
        format!("{NODE} {other}\n")
    );
    assert!(run.leftover.is_empty(), "{:?}", run.leftover);
}

#[test]
fn a_port_other_than_22_set_in_inventory_is_refused_before_any_request() {
    for name in ["ansible_port", "ansible_ssh_port"] {
        // Arrange: the port on the node in INVENTORY; as an extra var the name is refused by another guard.
        let node = Node::new();
        let before = node.snapshot();
        let server = bao(stored(&node, None), stored(&node, None));
        let mut inv = inventory(&node, &server.url());
        inv["all"]["children"]["proxmox_nodes"]["hosts"][NODE][name] = json!(2222);

        // Act
        let run = ansible(&plays(), &inv, &confirmed(), false, None);

        // Assert
        assert!(!run.ok, "{name}: {}", run.out);
        assert!(
            run.out.contains("must be unset or 22"),
            "{name}: {}",
            run.out
        );
        assert!(
            !run.out.contains(&format!("TASK [{READ_TASK}]")),
            "{name}: {}",
            run.out
        );
        assert!(sent(&server).is_empty(), "{name}: {:?}", sent(&server));
        assert_eq!(node.snapshot(), before, "{name}");
    }
}
