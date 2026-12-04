//! The playbook tier of `platform/playbooks/converge-proxmox-node-trust.yml` (AC-1151).
//!
//! - A run makes two ssh calls, `install` then `verify`, each with `-T`, `IdentitiesOnly=yes`,
//!   `StrictHostKeyChecking=yes`, a `UserKnownHostsFile` that held exactly the pinned line, and `root@<address>`;
//!   install's stdin is exactly `address=<bind>\n`, the root PEM and one `\n`; the key directory is gone afterwards.
//! - An `install` that exits 1 fails the run, `verify` is not called, and the key directory is gone.
//! - A `verify` that exits 1 fails the run, naming the node.
//! - A node with no recorded host key is refused before any ssh call.
//! - Each guard refusal (confirm, target not in the group, a non-RFC 1918 bind, two `o11y_svc` hosts) stops the run
//!   before any ssh call.
//! - Check mode makes no ssh call and names the node and the address.
//! - The synthetic private key never appears in any output.
//! - The playbook imports the extra-var guard first and the reviewed-checkout gate second.
//!
//! Each run executes the playbook's one play, lifted by name, through ansible-playbook on this machine. The OpenBao
//! AppRole login and the secret read are replaced by `set_fact` of synthetic values; the transport guard runs for real
//! and passes for an OpenBao address on 127.0.0.1, which no task contacts. The CA host and the node are inventory hosts
//! with `ansible_connection: local`; the CA's `container_engine` is a stub on PATH that prints a test root made with
//! `openssl`, and `ssh` is a stub that records its argv, its stdin and a copy of the known_hosts file it was given, and
//! answers from files in the run's directory. Every key is generated at test time with `ssh-keygen`.

use agent_cloud_tests::{forgeries, playbook, process, repo, seed, text};
use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-node-trust.yml";
const PLAY: &str = "Install the CA root and receiver address on one Proxmox node";
const NODE: &str = "pve-test-a";
const ADDRESS: &str = "192.0.2.20";
/// The receiver bind, an RFC 1918 address assembled at run time: committed files hold no private address literal
/// (`suite/credential_leaks.rs`, `committed_files_hold_no_private_address`).
fn bind() -> String {
    [10, 0, 0, 5].map(|o: u8| o.to_string()).join(".")
}
const TOKEN: &str = "SENTINEL-BAO-TOKEN";

fn keygen(file: &Path) -> (String, String) {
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
    (
        std::fs::read_to_string(file).unwrap(),
        std::fs::read_to_string(file.with_extension("pub")).unwrap(),
    )
}

/// The synthetic material of one test: a controller private key, a node host key and a CA root.
struct Material {
    _tmp: TempDir,
    private_key: String,
    host_key: String,
    root_pem: PathBuf,
}

impl Material {
    fn new() -> Material {
        let tmp = TempDir::new().unwrap();
        let (private_key, _) = keygen(&tmp.path().join("ctl"));
        let (_, host_pub) = keygen(&tmp.path().join("host"));
        let host_key = host_pub
            .split_whitespace()
            .take(2)
            .collect::<Vec<_>>()
            .join(" ");
        let root_pem = tmp.path().join("root.pem");
        let made = process::run(
            process::scrubbed("openssl", tmp.path())
                .args([
                    "req",
                    "-x509",
                    "-newkey",
                    "ec",
                    "-pkeyopt",
                    "ec_paramgen_curve:P-256",
                    "-nodes",
                    "-days",
                    "1",
                    "-subj",
                    "/CN=synthetic-test-root",
                ])
                .arg("-keyout")
                .arg(tmp.path().join("root.key"))
                .arg("-out")
                .arg(&root_pem),
        );
        assert!(
            made.status.success(),
            "openssl req: {}",
            process::output_text(&made)
        );
        Material {
            _tmp: tmp,
            private_key: private_key.trim_end().to_owned(),
            host_key,
            root_pem,
        }
    }

    fn pem(&self) -> String {
        std::fs::read_to_string(&self.root_pem).unwrap()
    }
}

/// The play, lifted by name, with the credential reads swapped for synthetic values and relative includes made
/// absolute (the harness runs from a temporary directory).
fn plays(data: &Value) -> Value {
    let mut play = playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p["name"] == PLAY)
        .unwrap_or_else(|| panic!("no play named {PLAY:?}"));
    fixup(play["tasks"].as_array_mut().expect("tasks"), data);
    json!([play])
}

/// Swaps the credential reads and makes relative includes absolute in `tasks` and every block, rescue and always.
fn fixup(tasks: &mut [Value], data: &Value) {
    for task in tasks.iter_mut() {
        for key in ["block", "rescue", "always"] {
            if let Some(inner) = task.get_mut(key).and_then(Value::as_array_mut) {
                fixup(inner, data);
            }
        }
        let name = task["name"].as_str().unwrap_or_default().to_owned();
        match name.as_str() {
            "Authenticate to OpenBao (AppRole)" => {
                *task = json!({"name": name, "no_log": true, "ansible.builtin.set_fact": {
                    "_cnt_auth": {"json": {"auth": {"client_token": TOKEN}}}}});
            }
            "Read the Proxmox node SSH secret" => {
                *task = json!({"name": name, "no_log": true, "ansible.builtin.set_fact": {
                    "_cnt_secret": {"json": {"data": {"data": data.clone()}}}}});
            }
            _ => {}
        }
        if let Some(include) = task.get_mut("ansible.builtin.include_tasks") {
            let rel = include.as_str().unwrap().to_owned();
            *include = json!(
                repo::path(&format!("platform/playbooks/{rel}"))
                    .display()
                    .to_string()
            );
        }
    }
}

fn secret(m: &Material, with_host_key: bool) -> Value {
    let mut data = json!({"private_key": m.private_key});
    if with_host_key {
        data[format!("host_key_{NODE}")] = json!(m.host_key);
    }
    data
}

fn inventory() -> Value {
    json!({"all": {
        "vars": {"openbao_addr": "http://127.0.0.1:1"},
        "hosts": {"localhost": {"ansible_connection": "local"}},
        "children": {
            "proxmox_nodes": {"hosts": {NODE: {"ansible_connection": "local", "ansible_host": ADDRESS}}},
            "step_ca_svc": {"hosts": {"ca-test": {"ansible_connection": "local"}}},
            "o11y_svc": {"hosts": {"o11y-test": {"ansible_connection": "local", "o11y_otlp_bind": bind()}}},
        },
    }})
}

fn confirmed() -> Value {
    json!({"target_node": NODE, "confirm_converge": NODE})
}

/// One ssh call the stub recorded.
struct Call {
    argv: Vec<String>,
    stdin: Option<String>,
    known_hosts: Option<String>,
}

struct Run {
    ok: bool,
    out: String,
    calls: Vec<Call>,
    /// The `.sshkey_` entries left in the run's temp root (its TMPDIR) after the run.
    leftover: Vec<String>,
}

/// Runs the play with `data` as the secret, `inv` and `extra`; `--check` when `check`. `answers` are files written to
/// the stub's directory before the run (`<command>.rc`, `<command>.err`).
fn converge(
    m: &Material,
    data: &Value,
    inv: &Value,
    extra: &Value,
    check: bool,
    answers: &[(&str, &str)],
) -> Run {
    converge_extra(m, data, inv, &extra.to_string(), check, answers)
}

/// [`converge`] with the `-e` JSON as a string, so a forgery's own rendering can be passed as it is.
fn converge_extra(
    m: &Material,
    data: &Value,
    inv: &Value,
    extra: &str,
    check: bool,
    answers: &[(&str, &str)],
) -> Run {
    let tmp = TempDir::new().unwrap();
    let log = tmp.path().join("ssh-log");
    std::fs::create_dir(&log).unwrap();
    for (name, body) in answers {
        std::fs::write(log.join(name), body).unwrap();
    }
    let d = log.display();
    let ssh = format!(
        r#"d='{d}'
n=$(( $(cat "$d/count" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$d/count"
printf '%s\n' "$@" > "$d/$n.argv"
for a; do last=$a; case $a in UserKnownHostsFile=*) cp "${{a#UserKnownHostsFile=}}" "$d/$n.kh" 2>/dev/null;; esac; done
if [ "$last" = install ]; then cat > "$d/$n.stdin"; fi
[ -f "$d/$last.err" ] && cat "$d/$last.err" >&2
rc=$(cat "$d/$last.rc" 2>/dev/null || echo 0)
if [ "$last" = install ] && [ "$rc" = 0 ]; then echo changed; fi
exit "$rc"
"#
    );
    let engine = format!("cat '{}'\n", m.root_pem.display());
    let path = process::fake_bin(tmp.path(), &[("ssh", &ssh), ("podman", &engine)])
        .into_string()
        .unwrap();
    let inv = playbook::write(tmp.path(), "inv.json", inv);
    let play = playbook::write(tmp.path(), "play.json", &plays(data));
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
    seed::assert_never_printed(&out, &[("private_key", &m.private_key), ("token", TOKEN)]);
    for line in m.private_key.lines().filter(|l| !l.starts_with("-----")) {
        assert!(!out.contains(line), "a private key line was printed: {out}");
    }
    let count: usize = std::fs::read_to_string(log.join("count"))
        .map(|s| s.trim().parse().unwrap())
        .unwrap_or(0);
    let calls = (1..=count)
        .map(|n| Call {
            argv: std::fs::read_to_string(log.join(format!("{n}.argv")))
                .unwrap()
                .lines()
                .map(str::to_owned)
                .collect(),
            stdin: std::fs::read_to_string(log.join(format!("{n}.stdin"))).ok(),
            known_hosts: std::fs::read_to_string(log.join(format!("{n}.kh"))).ok(),
        })
        .collect();
    let leftover = std::fs::read_dir(tmp.path())
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .filter(|n| n.starts_with(".sshkey_"))
        .collect();
    Run {
        ok: output.status.success(),
        out,
        calls,
        leftover,
    }
}

fn run_with(m: &Material, answers: &[(&str, &str)]) -> Run {
    converge(
        m,
        &secret(m, true),
        &inventory(),
        &confirmed(),
        false,
        answers,
    )
}

#[test]
fn a_run_installs_then_verifies_over_the_pinned_key_and_removes_it() {
    // Arrange
    let m = Material::new();

    // Act
    let run = run_with(&m, &[]);

    // Assert
    assert!(run.ok, "{}", run.out);
    assert_eq!(run.calls.len(), 2, "{}", run.out);
    for (call, command) in run.calls.iter().zip(["install", "verify"]) {
        assert_eq!(call.argv.last().unwrap(), command);
        for arg in [
            "-T",
            "IdentitiesOnly=yes",
            "StrictHostKeyChecking=yes",
            "GlobalKnownHostsFile=/dev/null",
            "ServerAliveInterval=15",
            "ServerAliveCountMax=4",
        ] {
            assert!(
                call.argv.iter().any(|a| a == arg),
                "{arg} missing: {:?}",
                call.argv
            );
        }
        assert!(
            call.argv.iter().any(|a| a == &format!("root@{ADDRESS}")),
            "{:?}",
            call.argv
        );
        assert!(
            call.argv
                .iter()
                .any(|a| a.starts_with("UserKnownHostsFile=")),
            "{:?}",
            call.argv
        );
        assert_eq!(
            call.known_hosts.as_deref(),
            Some(format!("{ADDRESS} {}\n", m.host_key).as_str())
        );
    }
    let pem = m.pem();
    assert_eq!(
        run.calls[0].stdin.as_deref(),
        Some(format!("address={}\n{}\n", bind(), pem.trim_end_matches('\n')).as_str())
    );
    assert!(run.calls[1].stdin.is_none());
    assert!(
        run.leftover.is_empty(),
        "key directory left: {:?}",
        run.leftover
    );
}

#[test]
fn a_failing_install_fails_the_run_skips_verify_and_removes_the_key() {
    // Arrange
    let m = Material::new();

    // Act
    let run = run_with(&m, &[("install.rc", "1")]);

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert_eq!(run.calls.len(), 1, "{}", run.out);
    assert_eq!(run.calls[0].argv.last().unwrap(), "install");
    assert!(
        run.leftover.is_empty(),
        "key directory left: {:?}",
        run.leftover
    );
}

#[test]
fn a_failing_verify_fails_the_run_naming_the_node() {
    // Arrange
    let m = Material::new();

    // Act
    let run = run_with(
        &m,
        &[
            ("verify.rc", "1"),
            ("verify.err", "trust store lacks the root\n"),
        ],
    );

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert_eq!(run.calls.len(), 2, "{}", run.out);
    assert!(
        run.out.contains(&format!("verify failed on {NODE}")),
        "{}",
        run.out
    );
    assert!(
        run.out.contains("trust store lacks the root"),
        "{}",
        run.out
    );
    assert!(
        run.leftover.is_empty(),
        "key directory left: {:?}",
        run.leftover
    );
}

#[test]
fn a_node_with_no_recorded_host_key_is_refused_before_any_ssh() {
    // Arrange
    let m = Material::new();

    // Act
    let run = converge(
        &m,
        &secret(&m, false),
        &inventory(),
        &confirmed(),
        false,
        &[],
    );

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(run.calls.is_empty());
    assert!(
        run.out.contains(&format!(
            "no host key recorded for {NODE}: run Bootstrap Proxmox Node Trust first"
        )),
        "{}",
        run.out
    );
}

#[test]
fn each_guard_refusal_stops_before_any_ssh() {
    // Arrange
    let m = Material::new();
    let mut public_bind = inventory();
    public_bind["all"]["children"]["o11y_svc"]["hosts"]["o11y-test"]["o11y_otlp_bind"] =
        json!("198.51.100.7");
    let mut two_o11y = inventory();
    two_o11y["all"]["children"]["o11y_svc"]["hosts"]["o11y-test-b"] =
        json!({"ansible_connection": "local", "o11y_otlp_bind": bind()});
    let cases = [
        (
            "confirm",
            inventory(),
            json!({"target_node": NODE, "confirm_converge": "other"}),
            "confirm_converge",
        ),
        (
            "target",
            inventory(),
            json!({"target_node": "ca-test", "confirm_converge": "ca-test"}),
            "proxmox_nodes",
        ),
        ("bind", public_bind, confirmed(), "RFC 1918"),
        ("o11y hosts", two_o11y, confirmed(), "o11y_svc"),
    ];

    for (label, inv, extra, message) in cases {
        // Act
        let run = converge(&m, &secret(&m, true), &inv, &extra, false, &[]);

        // Assert
        assert!(!run.ok, "{label}: {}", run.out);
        assert!(run.calls.is_empty(), "{label}: ssh was called");
        assert!(run.out.contains("Refusing"), "{label}: {}", run.out);
        assert!(run.out.contains(message), "{label}: {}", run.out);
    }
}

#[test]
fn a_ca_root_with_text_before_the_certificate_is_refused_before_any_ssh_in_check_mode_and_a_real_run()
 {
    // Arrange: the CA read returns a banner line, then the one certificate.
    let m = Material::new();
    let pem = m.pem();
    std::fs::write(&m.root_pem, format!("banner from the CA host\n{pem}")).unwrap();

    for check in [true, false] {
        // Act
        let run = converge(
            &m,
            &secret(&m, true),
            &inventory(),
            &confirmed(),
            check,
            &[],
        );

        // Assert
        assert!(!run.ok, "check={check}: {}", run.out);
        assert!(run.calls.is_empty(), "check={check}: ssh was called");
        assert!(
            run.out.contains("holds text outside its one certificate"),
            "check={check}: {}",
            run.out
        );
    }
}

#[test]
fn check_mode_makes_no_ssh_call_and_names_the_node_and_address() {
    // Arrange
    let m = Material::new();

    // Act
    let run = converge(&m, &secret(&m, true), &inventory(), &confirmed(), true, &[]);

    // Assert
    assert!(run.ok, "{}", run.out);
    assert!(run.calls.is_empty(), "ssh was called in check mode");
    assert!(
        run.out
            .contains(&format!("would send to {NODE} ({ADDRESS})")),
        "{}",
        run.out
    );
    assert!(run.out.contains(&bind()), "{}", run.out);
    assert!(
        run.leftover.is_empty(),
        "key directory left: {:?}",
        run.leftover
    );
}

#[test]
fn the_inventory_only_inputs_as_extra_vars_are_refused_before_any_ssh_in_every_spelling() {
    // Arrange
    let m = Material::new();
    let values = [
        ("container_engine", json!("sh"), json!("podman")),
        ("o11y_otlp_bind", json!("198.51.100.7"), json!(bind())),
    ];

    for (name, forged, honest) in values {
        for forgery in forgeries::templated_forgeries(name, honest, forged) {
            // Act
            let dir = TempDir::new().unwrap();
            let spelling = forgery.spelling.id();
            let mut extra: Value = serde_json::from_str(&forgery.extra_vars(dir.path())).unwrap();
            extra["target_node"] = json!(NODE);
            extra["confirm_converge"] = json!(NODE);
            let run = converge_extra(
                &m,
                &secret(&m, true),
                &inventory(),
                &extra.to_string(),
                false,
                &[],
            );

            // Assert
            assert!(!run.ok, "{name} {spelling}: {}", run.out);
            assert!(run.calls.is_empty(), "{name} {spelling}: ssh was called");
            assert!(
                run.out.contains("declared in inventory only"),
                "{name} {spelling}: {}",
                run.out
            );
        }
    }
}

#[test]
fn an_inventory_container_engine_other_than_podman_or_docker_is_refused_before_any_ssh() {
    // Arrange
    let m = Material::new();
    let mut inv = inventory();
    inv["all"]["children"]["step_ca_svc"]["hosts"]["ca-test"]["container_engine"] = json!("sh");

    // Act
    let run = converge(&m, &secret(&m, true), &inv, &confirmed(), false, &[]);

    // Assert
    assert!(!run.ok, "{}", run.out);
    assert!(run.calls.is_empty(), "ssh was called");
    assert!(
        run.out
            .contains("container_engine of the step-ca host must be podman or docker"),
        "{}",
        run.out
    );
}

#[test]
fn the_play_imports_the_extra_var_guard_then_the_reviewed_checkout() {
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
}
