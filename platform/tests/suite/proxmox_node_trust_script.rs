//! The forced-command script `platform/playbooks/files/agent-cloud-node-trust.sh` (cli tier). Each
//! test runs the script locally with `--prefix` pointing at a temporary tree, and with a stub
//! `update-ca-certificates` and a stub `curl` first on PATH. Each stub appends its argv to a log, so a
//! test can see whether the script called it. Certificates are generated at test time with `openssl`,
//! so no key material is committed. RFC 1918 addresses are joined at run time from their parts, so no
//! private address is a literal in this file.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Output;

use agent_cloud_tests::process::{self, fake_bin, scrubbed};
use agent_cloud_tests::repo;
use tempfile::TempDir;

const SCRIPT: &str = "platform/playbooks/files/agent-cloud-node-trust.sh";
const RECEIVER: &str = "receiver.example.test";
const PORT: &str = "8443";
const MARK: &str = " # agent-cloud-node-trust";
const DEFAULT_HOSTS: &str = "# Written by the cluster installer.\n127.0.0.1 localhost\n\n\
192.0.2.11 pve-node-a.example.test pve-node-a\n";

/// An IPv4 address from its four octets, joined at run time.
fn ip(parts: &[&str]) -> String {
    parts.join(".")
}

fn private_addr() -> String {
    ip(&["10", "20", "30", "40"])
}

fn script() -> PathBuf {
    repo::path(SCRIPT)
}

fn lines_in(path: &Path) -> usize {
    fs::read_to_string(path)
        .map(|s| s.lines().count())
        .unwrap_or(0)
}

/// A self-signed root certificate made by `openssl` in `dir`: its PEM text and its SHA-256 fingerprint
/// exactly as `openssl x509 -fingerprint -sha256` prints it after the `=`.
fn make_cert(dir: &Path, name: &str) -> (String, String) {
    fs::create_dir_all(dir).unwrap();
    let cert = dir.join(format!("{name}.crt"));
    let key = dir.join(format!("{name}.key"));
    let made = scrubbed("openssl", dir)
        .args([
            "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", "2", "-subj",
        ])
        .arg(format!("/CN={name}.example.test"))
        .arg("-keyout")
        .arg(&key)
        .arg("-out")
        .arg(&cert)
        .output()
        .unwrap();
    assert!(
        made.status.success(),
        "openssl req: {}",
        process::output_text(&made)
    );
    let shown = scrubbed("openssl", dir)
        .args(["x509", "-noout", "-fingerprint", "-sha256", "-in"])
        .arg(&cert)
        .output()
        .unwrap();
    assert!(
        shown.status.success(),
        "openssl x509: {}",
        process::output_text(&shown)
    );
    let line = String::from_utf8(shown.stdout).unwrap();
    let fingerprint = line
        .trim()
        .split_once('=')
        .expect("a Fingerprint= line")
        .1
        .to_string();
    (fs::read_to_string(&cert).unwrap(), fingerprint)
}

/// A node tree in a temporary directory: `etc/hosts` with `hosts`, a valid config pinned to this
/// fixture's root certificate, an empty CA directory, and the two stubs first on PATH.
struct Fixture {
    dir: TempDir,
    path_var: std::ffi::OsString,
    pem: String,
    fingerprint: String,
}

impl Fixture {
    fn new(hosts: &str) -> Fixture {
        let dir = TempDir::new().unwrap();
        let root = dir.path().to_path_buf();
        fs::create_dir_all(root.join("etc")).unwrap();
        fs::create_dir_all(root.join("usr/local/share/ca-certificates")).unwrap();
        fs::write(root.join("etc/hosts"), hosts).unwrap();
        let (pem, fingerprint) = make_cert(&root.join("certs"), "root");
        fs::write(root.join("curl.status"), "200").unwrap();
        fs::write(root.join("curl.exit"), "0").unwrap();
        fs::write(root.join("ca.exit"), "0").unwrap();
        let ca_body = format!(
            "printf '%s\\n' \"$*\" >> {log}\nexit \"$(cat {exit})\"\n",
            log = process::shell_quote(&root.join("ca.log").display().to_string()),
            exit = process::shell_quote(&root.join("ca.exit").display().to_string()),
        );
        let curl_body = format!(
            "printf '%s\\n' \"$*\" >> {log}\nprintf '%s' \"$(cat {status})\"\nexit \"$(cat {exit})\"\n",
            log = process::shell_quote(&root.join("curl.log").display().to_string()),
            status = process::shell_quote(&root.join("curl.status").display().to_string()),
            exit = process::shell_quote(&root.join("curl.exit").display().to_string()),
        );
        let path_var = fake_bin(
            &root,
            &[
                ("update-ca-certificates", ca_body.as_str()),
                ("curl", curl_body.as_str()),
            ],
        );
        let fx = Fixture {
            dir,
            path_var,
            pem,
            fingerprint,
        };
        let valid = fx.valid_config();
        fx.write_config(&valid);
        fx
    }

    fn root(&self) -> &Path {
        self.dir.path()
    }

    fn hosts_path(&self) -> PathBuf {
        self.root().join("etc/hosts")
    }

    fn ca_dir(&self) -> PathBuf {
        self.root().join("usr/local/share/ca-certificates")
    }

    fn ca_file(&self) -> PathBuf {
        self.ca_dir().join("agent-cloud-root.crt")
    }

    fn ca_log(&self) -> PathBuf {
        self.root().join("ca.log")
    }

    fn curl_log(&self) -> PathBuf {
        self.root().join("curl.log")
    }

    fn valid_config(&self) -> String {
        format!(
            "ROOT_FINGERPRINT={}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT={PORT}\n",
            self.fingerprint
        )
    }

    fn write_config(&self, body: &str) {
        fs::write(self.root().join("etc/agent-cloud-node-trust.conf"), body).unwrap();
    }

    /// What the stub `curl` prints (`<status> <remote address>`, the script's `-w` format) and
    /// exits with on its next call.
    fn curl_next(&self, exit: i32, status: &str, remote: &str) {
        fs::write(self.root().join("curl.exit"), exit.to_string()).unwrap();
        fs::write(
            self.root().join("curl.status"),
            format!("{status} {remote}"),
        )
        .unwrap();
    }

    fn pending(&self) -> PathBuf {
        self.ca_dir().join(".agent-cloud-root.pending")
    }

    /// The stdin of `install`: the address line, then the certificate.
    fn install_input(&self, addr: &str) -> String {
        format!("address={addr}\n{}", self.pem)
    }

    /// Runs the script with `SSH_ORIGINAL_COMMAND` set to `command` (or unset for `None`).
    fn run(&self, command: Option<&str>, stdin: &str) -> Output {
        let mut cmd = scrubbed("bash", self.root());
        cmd.arg(script())
            .arg("--prefix")
            .arg(self.root())
            .env("PATH", &self.path_var);
        if let Some(c) = command {
            cmd.env("SSH_ORIGINAL_COMMAND", c);
        }
        cmd.write_stdin(stdin.as_bytes().to_vec())
            .output()
            .expect("the script did not start")
    }

    /// The bytes of `etc/hosts` and of every entry in the CA directory, dot files included.
    fn snapshot(&self) -> Vec<(String, Vec<u8>)> {
        let mut seen = vec![(
            "hosts".to_string(),
            fs::read(self.hosts_path()).unwrap_or_default(),
        )];
        if let Ok(entries) = fs::read_dir(self.ca_dir()) {
            for entry in entries {
                let entry = entry.unwrap();
                seen.push((
                    format!("ca/{}", entry.file_name().to_string_lossy()),
                    fs::read(entry.path()).unwrap(),
                ));
            }
        }
        seen.sort();
        seen
    }
}

/// The refusal contract: a non-zero exit, one line on stderr that starts with the script's name,
/// no change to the node, and no call to `update-ca-certificates`.
fn assert_refused(fx: &Fixture, out: &Output, before: &[(String, Vec<u8>)]) {
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        !out.status.success(),
        "expected a refusal, got success: {}",
        process::output_text(out)
    );
    assert!(err.starts_with("agent-cloud-node-trust: "), "stderr: {err}");
    assert_eq!(err.lines().count(), 1, "one line on stderr: {err}");
    assert_eq!(fx.snapshot(), *before, "a refusal changed the node");
    assert_eq!(
        lines_in(&fx.ca_log()),
        0,
        "update-ca-certificates ran on a refusal"
    );
}

#[test]
fn install_accepts_the_pinned_root_and_prints_changed() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let addr = private_addr();
    let out = fx.run(Some("install"), &fx.install_input(&addr));
    assert!(out.status.success(), "{}", process::output_text(&out));
    assert_eq!(String::from_utf8_lossy(&out.stdout), "changed\n");
    assert_eq!(fs::read_to_string(fx.ca_file()).unwrap(), fx.pem);
    let mode = fs::metadata(fx.ca_file()).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o644, "the CA file is written 0644");
    assert_eq!(
        lines_in(&fx.ca_log()),
        1,
        "update-ca-certificates runs once"
    );
    let hosts = fs::read_to_string(fx.hosts_path()).unwrap();
    assert!(
        hosts.ends_with(&format!("{addr} {RECEIVER}{MARK}\n")),
        "hosts: {hosts}"
    );
}

#[test]
fn install_runs_update_ca_again_after_it_failed() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let input = fx.install_input(&private_addr());
    fs::write(fx.root().join("ca.exit"), "1").unwrap();
    let failed = fx.run(Some("install"), &input);
    assert!(
        !failed.status.success(),
        "{}",
        process::output_text(&failed)
    );
    let err = String::from_utf8_lossy(&failed.stderr).into_owned();
    assert!(
        err.contains("update-ca-certificates failed"),
        "stderr: {err}"
    );

    fs::write(fx.root().join("ca.exit"), "0").unwrap();
    let retried = fx.run(Some("install"), &input);
    assert!(
        retried.status.success(),
        "{}",
        process::output_text(&retried)
    );
    assert_eq!(String::from_utf8_lossy(&retried.stdout), "changed\n");
    assert_eq!(
        lines_in(&fx.ca_log()),
        2,
        "update-ca-certificates runs on the failed install and on the retry"
    );
}

#[test]
fn install_reruns_update_ca_when_the_pending_marker_is_left_with_the_same_root() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let input = fx.install_input(&private_addr());
    let first = fx.run(Some("install"), &input);
    assert!(first.status.success(), "{}", process::output_text(&first));
    // An install interrupted after it wrote the root and before update-ca-certificates finished.
    fs::write(fx.pending(), "").unwrap();

    let second = fx.run(Some("install"), &input);
    assert!(second.status.success(), "{}", process::output_text(&second));
    assert_eq!(String::from_utf8_lossy(&second.stdout), "changed\n");
    assert_eq!(
        lines_in(&fx.ca_log()),
        2,
        "update-ca-certificates runs again for the marker"
    );
    assert!(
        !fx.pending().exists(),
        "the marker is removed after success"
    );
    assert!(
        !fx.ca_dir().join(".agent-cloud-root.prev").exists(),
        "the previous-root copy is removed after success"
    );
}

#[test]
fn install_restores_the_previous_root_and_keeps_the_marker_when_update_ca_fails() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let (previous_pem, _) = make_cert(&fx.root().join("certs"), "previous");
    fs::write(fx.ca_file(), &previous_pem).unwrap();
    fs::write(fx.root().join("ca.exit"), "1").unwrap();

    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert!(!out.status.success(), "{}", process::output_text(&out));
    assert_eq!(
        fs::read(fx.ca_file()).unwrap(),
        previous_pem.as_bytes(),
        "the previous root is back, byte-identical"
    );
    assert!(
        fx.pending().exists(),
        "the marker stays after a failed update"
    );
}

#[test]
fn install_retry_restores_the_pre_run_root_when_update_ca_fails() {
    // An interrupted run wrote the new root and left the marker and the pre-run root in .prev.
    let fx = Fixture::new(DEFAULT_HOSTS);
    let (older_pem, _) = make_cert(&fx.root().join("certs"), "older");
    fs::write(fx.ca_file(), &fx.pem).unwrap();
    fs::write(fx.ca_dir().join(".agent-cloud-root.prev"), &older_pem).unwrap();
    fs::write(fx.pending(), "").unwrap();
    fs::write(fx.root().join("ca.exit"), "1").unwrap();

    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert!(!out.status.success(), "{}", process::output_text(&out));
    assert_eq!(
        fs::read(fx.ca_file()).unwrap(),
        older_pem.as_bytes(),
        "the pre-run root is back, not the root the interrupted run wrote"
    );
    assert!(
        fx.pending().exists(),
        "the marker stays after a failed retry"
    );
}

#[test]
fn install_retry_removes_the_root_when_the_interrupted_run_had_none() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    fs::write(fx.ca_file(), &fx.pem).unwrap();
    fs::write(fx.pending(), "").unwrap();
    fs::write(fx.root().join("ca.exit"), "1").unwrap();

    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert!(!out.status.success(), "{}", process::output_text(&out));
    assert!(
        !fx.ca_file().exists(),
        "the new root is removed when there was no pre-run root"
    );
    assert!(
        fx.pending().exists(),
        "the marker stays after a failed retry"
    );
}

#[test]
fn install_keeps_the_pre_run_root_across_two_failed_runs() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let (older_pem, _) = make_cert(&fx.root().join("certs"), "older");
    fs::write(fx.ca_file(), &older_pem).unwrap();
    fs::write(fx.root().join("ca.exit"), "1").unwrap();
    let input = fx.install_input(&private_addr());

    for run in 1..=2 {
        let out = fx.run(Some("install"), &input);
        assert!(
            !out.status.success(),
            "run {run}: {}",
            process::output_text(&out)
        );
        assert_eq!(
            fs::read(fx.ca_file()).unwrap(),
            older_pem.as_bytes(),
            "run {run}: the pre-run root is back, byte-identical"
        );
        assert!(
            fx.pending().exists(),
            "run {run}: the marker stays after a failed update"
        );
    }
}

#[test]
fn install_refuses_stdin_larger_than_16384_bytes() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let mut stdin = fx.install_input(&private_addr());
    while stdin.len() < 16385 {
        stdin.push('\n');
    }
    assert_eq!(stdin.len(), 16385);
    let out = fx.run(Some("install"), &stdin);
    assert_refused(&fx, &out, &before);
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        err.contains("refused: stdin is larger than 16384 bytes"),
        "stderr: {err}"
    );
}

#[test]
fn install_prints_unchanged_and_skips_update_ca_on_a_second_run() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let input = fx.install_input(&private_addr());
    let first = fx.run(Some("install"), &input);
    assert!(first.status.success(), "{}", process::output_text(&first));
    let hosts_after_first = fs::read(fx.hosts_path()).unwrap();

    let second = fx.run(Some("install"), &input);
    assert!(second.status.success(), "{}", process::output_text(&second));
    assert_eq!(String::from_utf8_lossy(&second.stdout), "unchanged\n");
    assert_eq!(
        lines_in(&fx.ca_log()),
        1,
        "update-ca-certificates is not called again"
    );
    assert_eq!(
        fs::read(fx.hosts_path()).unwrap(),
        hosts_after_first,
        "the hosts file is byte-identical on the second run"
    );
}

#[test]
fn install_replaces_the_marker_line_and_keeps_every_other_line_byte_identical() {
    let old_line = format!("192.0.2.10 old.example.test{MARK}");
    let body = format!(
        "# Written by the cluster installer.\n\n192.0.2.11 pve-node-a.example.test pve-node-a\n\
{old_line}\n127.0.0.1 localhost\n"
    );
    let fx = Fixture::new(&body);
    let addr = private_addr();
    let out = fx.run(Some("install"), &fx.install_input(&addr));
    assert!(out.status.success(), "{}", process::output_text(&out));
    let expected = body.replace(&old_line, &format!("{addr} {RECEIVER}{MARK}"));
    assert_eq!(fs::read_to_string(fx.hosts_path()).unwrap(), expected);
}

#[test]
fn install_appends_the_marker_line_when_absent_and_keeps_the_file() {
    let body = "127.0.0.1 localhost\n192.0.2.11 pve-node-a.example.test pve-node-a";
    let fx = Fixture::new(body);
    let addr = private_addr();
    let out = fx.run(Some("install"), &fx.install_input(&addr));
    assert!(out.status.success(), "{}", process::output_text(&out));
    let expected = format!("{body}\n{addr} {RECEIVER}{MARK}\n");
    assert_eq!(fs::read_to_string(fx.hosts_path()).unwrap(), expected);
}

#[test]
fn install_accepts_a_lowercase_pinned_fingerprint() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let lower = format!(
        "ROOT_FINGERPRINT={}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT={PORT}\n",
        fx.fingerprint.to_lowercase()
    );
    fx.write_config(&lower);
    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert!(out.status.success(), "{}", process::output_text(&out));
    assert_eq!(String::from_utf8_lossy(&out.stdout), "changed\n");
}

#[test]
fn install_accepts_the_bounds_of_each_rfc_1918_range() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    for parts in [
        ["10", "255", "255", "255"],
        ["172", "16", "0", "1"],
        ["172", "31", "255", "254"],
        ["192", "168", "0", "1"],
    ] {
        let addr = ip(&parts);
        let out = fx.run(Some("install"), &fx.install_input(&addr));
        assert!(
            out.status.success(),
            "{addr}: {}",
            process::output_text(&out)
        );
    }
}

#[test]
fn install_refuses_an_address_outside_rfc_1918() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let cases = [
        ip(&["203", "0", "113", "10"]),
        ip(&["172", "15", "0", "1"]),
        ip(&["172", "32", "0", "1"]),
        ip(&["192", "169", "0", "1"]),
        ip(&["11", "0", "0", "1"]),
        ip(&["127", "0", "0", "1"]),
        ip(&["10", "0", "0", "256"]),
        ip(&["10", "0", "0", "05"]),
        ip(&["10", "0", "0"]),
        RECEIVER.to_string(),
    ];
    let before = fx.snapshot();
    for addr in cases {
        let out = fx.run(Some("install"), &fx.install_input(&addr));
        assert_refused(&fx, &out, &before);
    }
}

#[test]
fn install_refuses_stdin_without_an_address_line() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let out = fx.run(Some("install"), &fx.pem);
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_stdin_with_no_certificate() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let out = fx.run(Some("install"), &format!("address={}\n", private_addr()));
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_stdin_with_two_certificates() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let stdin = format!("{}{}", fx.install_input(&private_addr()), fx.pem);
    let out = fx.run(Some("install"), &stdin);
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_a_private_key_block_beside_the_certificate() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    // The marker words are split so the source file holds no literal private-key header.
    let key = concat!(
        "-----BEGIN ",
        "PRI",
        "VATE KEY-----\nAAAA\n-----END ",
        "PRI",
        "VATE KEY-----\n"
    );
    let stdin = format!("{}{key}", fx.install_input(&private_addr()));
    let out = fx.run(Some("install"), &stdin);
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_text_outside_the_certificate() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let stdin = format!("address={}\nnot a certificate\n{}", private_addr(), fx.pem);
    let out = fx.run(Some("install"), &stdin);
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_a_certificate_whose_fingerprint_differs() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let (other_pem, _) = make_cert(&fx.root().join("certs"), "other");
    let before = fx.snapshot();
    let stdin = format!("address={}\n{other_pem}", private_addr());
    let out = fx.run(Some("install"), &stdin);
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_when_the_hosts_file_holds_two_marker_lines_before_writing_the_ca() {
    let body = format!("192.0.2.10 one.example.test{MARK}\n192.0.2.11 two.example.test{MARK}\n");
    let fx = Fixture::new(&body);
    let before = fx.snapshot();
    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert_refused(&fx, &out, &before);
}

#[test]
fn install_refuses_when_the_hosts_file_is_missing_before_writing_the_ca() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    fs::remove_file(fx.hosts_path()).unwrap();
    let before = fx.snapshot();
    let out = fx.run(Some("install"), &fx.install_input(&private_addr()));
    assert_refused(&fx, &out, &before);
}

#[test]
fn unknown_or_extra_command_words_are_refused_and_nothing_runs() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let before = fx.snapshot();
    let input = fx.install_input(&private_addr());
    for command in [
        None,
        Some(""),
        Some("reboot"),
        Some("install now"),
        Some("verify extra"),
        Some("INSTALL"),
        Some("install "),
    ] {
        let out = fx.run(command, &input);
        assert_refused(&fx, &out, &before);
        assert_eq!(lines_in(&fx.curl_log()), 0, "curl ran for {command:?}");
    }
}

#[test]
fn malformed_config_refuses_install_and_verify() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let fp = fx.fingerprint.clone();
    let valid = fx.valid_config();
    let cases = [
        format!("ROOT_FINGERPRINT={fp}\nRECEIVER_NAME={RECEIVER}\n"),
        format!("{valid}EXTRA=1\n"),
        format!("{valid}RECEIVER_PORT=8444\n"),
        format!("ROOT_FINGERPRINT=AB:CD\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT={PORT}\n"),
        format!("ROOT_FINGERPRINT={fp}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT=0\n"),
        format!("ROOT_FINGERPRINT={fp}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT=65536\n"),
        format!("ROOT_FINGERPRINT={fp}\nRECEIVER_NAME={RECEIVER}\nRECEIVER_PORT=https\n"),
        format!(" {valid}"),
    ];
    let input = fx.install_input(&private_addr());
    for case in cases {
        fx.write_config(&case);
        let before = fx.snapshot();
        let out = fx.run(Some("install"), &input);
        assert_refused(&fx, &out, &before);
        let err = String::from_utf8_lossy(&out.stderr).into_owned();
        assert!(
            err.starts_with("agent-cloud-node-trust: config:"),
            "{case:?}: {err}"
        );

        let out = fx.run(Some("verify"), "");
        assert!(!out.status.success(), "verify ran with config {case:?}");
        assert_eq!(lines_in(&fx.curl_log()), 0, "curl ran with config {case:?}");
    }
}

#[test]
fn config_file_is_never_sourced() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    let marker = fx.root().join("sourced");
    let body = format!(
        "ROOT_FINGERPRINT={}\nRECEIVER_NAME=$(touch {})\nRECEIVER_PORT={PORT}\n",
        fx.fingerprint,
        marker.display()
    );
    fx.write_config(&body);
    let out = fx.run(Some("verify"), "");
    assert!(!out.status.success(), "{}", process::output_text(&out));
    assert!(!marker.exists(), "the config file ran a command");
}

/// A hosts file whose one marker line maps the receiver name to the private address.
fn hosts_with_marker() -> String {
    format!("{DEFAULT_HOSTS}{} {RECEIVER}{MARK}\n", private_addr())
}

#[test]
fn verify_passes_when_curl_exits_0_with_an_http_status() {
    let fx = Fixture::new(&hosts_with_marker());
    fx.curl_next(0, "200", &private_addr());
    let out = fx.run(Some("verify"), "");
    assert!(out.status.success(), "{}", process::output_text(&out));
    let log = fs::read_to_string(fx.curl_log()).unwrap();
    assert!(
        log.contains(&format!("https://{RECEIVER}:{PORT}/")),
        "curl argv: {log}"
    );
    assert!(
        log.contains("--max-time"),
        "curl argv has no timeout: {log}"
    );
    assert!(
        log.contains("--noproxy *"),
        "curl argv does not turn proxies off: {log}"
    );
}

#[test]
fn verify_fails_naming_both_addresses_when_curl_reached_another_address() {
    let fx = Fixture::new(&hosts_with_marker());
    let other = ip(&["10", "20", "30", "41"]);
    fx.curl_next(0, "200", &other);
    let out = fx.run(Some("verify"), "");
    assert!(!out.status.success(), "{}", process::output_text(&out));
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        err.starts_with("agent-cloud-node-trust: verify:"),
        "stderr: {err}"
    );
    assert!(
        err.contains(&other),
        "stderr names the reached address: {err}"
    );
    assert!(
        err.contains(&private_addr()),
        "stderr names the managed address: {err}"
    );
}

#[test]
fn verify_fails_without_the_marker_line_and_runs_no_curl() {
    let fx = Fixture::new(DEFAULT_HOSTS);
    fx.curl_next(0, "200", &private_addr());
    let out = fx.run(Some("verify"), "");
    assert!(!out.status.success(), "{}", process::output_text(&out));
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        err.starts_with("agent-cloud-node-trust: verify:") && err.contains("etc/hosts"),
        "stderr names the hosts file: {err}"
    );
    assert_eq!(
        lines_in(&fx.curl_log()),
        0,
        "curl ran without a marker line"
    );
}

#[test]
fn verify_passes_on_any_http_status_because_tls_and_name_resolution_are_the_proof() {
    let fx = Fixture::new(&hosts_with_marker());
    fx.curl_next(0, "404", &private_addr());
    let out = fx.run(Some("verify"), "");
    assert!(out.status.success(), "{}", process::output_text(&out));
}

#[test]
fn verify_fails_when_curl_exits_60() {
    let fx = Fixture::new(&hosts_with_marker());
    fx.curl_next(60, "000", "");
    let out = fx.run(Some("verify"), "");
    assert!(!out.status.success());
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        err.starts_with("agent-cloud-node-trust: verify:"),
        "stderr: {err}"
    );
    assert!(err.contains("60"), "stderr names curl's exit: {err}");
}

#[test]
fn verify_fails_when_curl_exits_0_with_status_000() {
    let fx = Fixture::new(&hosts_with_marker());
    fx.curl_next(0, "000", &private_addr());
    let out = fx.run(Some("verify"), "");
    assert!(!out.status.success());
    let err = String::from_utf8_lossy(&out.stderr).into_owned();
    assert!(
        err.starts_with("agent-cloud-node-trust: verify:"),
        "stderr: {err}"
    );
}
