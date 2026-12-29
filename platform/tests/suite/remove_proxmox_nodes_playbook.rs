//! The playbook tier of `platform/playbooks/remove-proxmox-nodes.yml` (AC-1828).
//!
//! - Each input refusal of the first play stops the run before any OpenBao request and before any command on the node.
//! - Check mode shows the plan and never applies it.
//! - A real run without the sha256 of the shown plan, or with another one, never applies it; with the right one it
//!   applies it once.
//! - A refused plan fails the run and prints every reason, and a removal that stops fails the run and prints what is
//!   done and what is not.
//! - The four inventory-only inputs sent as extra vars are refused in every templated spelling.
//! - The playbook imports the extra-var guard first and the reviewed-checkout gate second, and pins every file it runs.
//!
//! Each run executes the playbook's two plays through ansible-playbook on this machine against a fake OpenBao. The node
//! has `ansible_connection: local`, and `node_trust_prefix` names the stub cluster of `remove_proxmox_nodes::Pve`. So a
//! run proves the Jinja, the requests and what the program is asked to do, not the SSH login.

use crate::remove_proxmox_nodes::{PROGRAM, Pve, SECRETS};
use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, repo, seed, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/remove-proxmox-nodes.yml";
const CHECK_PLAY: &str = "Check the node removal inputs and read its credentials";
const NODE_PLAY: &str = "Remove the retired nodes from the cluster";
const REFUSAL_TASK: &str = "Refuse the inventory-only inputs as extra vars";
const PLAN_TASK: &str = "TASK [Compute what would be removed]";
const PASSWORD: &str = "SENTINEL-ROOT-PASSWORD";
const TOKEN: &str = "SENTINEL-BAO-TOKEN";
const SECRET_PATH: &str = "/v1/secret/data/services/ssh/proxmox-nodes";
const LOGIN_PATH: &str = "/v1/auth/approle/login";
/// Any key text of the right shape: the stub node shows it as its host key, and OpenBao holds it as recorded.
const KEY: &str =
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f";

fn cluster() -> Pve {
    let pve = Pve::new();
    pve.file("etc/ssh/ssh_host_ed25519_key.pub", &format!("{KEY} test\n"));
    pve
}

/// The playbook's two plays, with every relative file they name made absolute (the harness runs in a temporary folder).
fn plays() -> Value {
    fn fixup(tasks: &mut Value) {
        for task in tasks.as_array_mut().expect("tasks") {
            for key in ["block", "always"] {
                if task.get(key).is_some() {
                    fixup(&mut task[key]);
                }
            }
            if let Some(file) = task.pointer_mut("/ansible.builtin.include_tasks") {
                let rel = format!("platform/playbooks/{}", file.as_str().unwrap());
                *file = json!(repo::path(&rel).display().to_string());
            }
            if let Some(program) = task.pointer_mut("/vars/_rpn_program") {
                let lookup = program.as_str().unwrap();
                assert!(lookup.contains("'files/remove_proxmox_nodes.py'"));
                let absolute = repo::path(PROGRAM).display().to_string();
                *program = json!(lookup.replace("files/remove_proxmox_nodes.py", &absolute));
            }
        }
    }
    let all = playbook::plays(PLAYBOOK);
    let mut out = Vec::new();
    for name in [CHECK_PLAY, NODE_PLAY] {
        let mut play = all.iter().find(|p| p["name"] == name).unwrap().clone();
        fixup(&mut play["tasks"]);
        out.push(play);
    }
    Value::Array(out)
}

fn inventory(pve: &Pve, bao: &str) -> Value {
    let host = json!({"ansible_connection": "local", "node_trust_prefix": pve.root().display().to_string()});
    json!({"all": {
        "vars": {
            "openbao_addr": bao,
            "proxmox_nodes_kept_off": ["n4", "n5"],
            "proxmox_nodes_to_remove": ["n4", "n5"],
            "proxmox_guests_to_remove": [101],
        },
        "hosts": {"localhost": {"ansible_connection": "local"}},
        "children": {"proxmox_nodes": {"hosts": {"n1": host.clone(), "n2": host.clone(), "n3": host}}},
    }})
}

/// A fake OpenBao with the root password and the recorded host key of n1.
fn bao() -> Server {
    let server = Server::start();
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(LOGIN_PATH))
            .respond_with(seed::reply(200, &json!({"auth": {"client_token": TOKEN}}))),
    );
    let data = json!({"root_password": PASSWORD, "host_key_n1": KEY});
    server.mount(
        Mock::given(matchers::method("GET"))
            .and(matchers::path(SECRET_PATH))
            .respond_with(seed::reply(
                200,
                &json!({"data": {"data": data, "metadata": {"version": 3}}}),
            )),
    );
    server
}

/// Runs `plays`; returns whether the run succeeded and its output, in which no secret may appear.
fn ansible(pve: &Pve, plays: &Value, inv: &Value, extra: &str, args: &[&str]) -> (bool, String) {
    let tmp = TempDir::new().unwrap();
    let inv = playbook::write(tmp.path(), "inv.json", inv);
    let play = playbook::write(tmp.path(), "play.json", plays);
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &play.display().to_string(),
    );
    cmd.env("PATH", pve.path_env())
        .arg("-e")
        .arg(extra)
        .args(args);
    let output = process::run(&mut cmd);
    let out = process::output_text(&output);
    seed::assert_never_printed(&out, &[("root_password", PASSWORD), ("token", TOKEN)]);
    seed::assert_never_printed(&out, &SECRETS);
    let leftover = std::fs::read_dir(tmp.path())
        .unwrap()
        .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
        .find(|n| n.starts_with(".node-trust-kh-"));
    assert_eq!(leftover, None, "the scratch folder is still there: {out}");
    (output.status.success(), out)
}

/// One run on n1 with the good inventory.
fn launch(pve: &Pve, confirm: &str, check: bool) -> (bool, String) {
    let server = bao();
    let extra = json!({"target_node": "n1", "confirm_remove": confirm}).to_string();
    let args: &[&str] = if check { &["--check"] } else { &[] };
    let run = ansible(pve, &plays(), &inventory(pve, &server.url()), &extra, args);
    let sent: Vec<String> = seed::recorded(&server)
        .into_iter()
        .map(|(m, p)| format!("{m} {p}"))
        .collect();
    assert_eq!(
        sent,
        [format!("POST {LOGIN_PATH}"), format!("GET {SECRET_PATH}")],
        "{}",
        run.1
    );
    run
}

/// The sha256 that a dry run prints.
fn shown_sha(pve: &Pve) -> String {
    let (ok, out) = launch(pve, "", true);
    assert!(ok, "{out}");
    let after = out.split("sha256").nth(1).expect("a sha256 in the output");
    let sha: String = after
        .chars()
        .skip_while(|c| !c.is_ascii_hexdigit())
        .take_while(char::is_ascii_hexdigit)
        .collect();
    assert_eq!(sha.len(), 64, "{out}");
    sha
}

#[test]
fn each_bad_input_is_refused_before_any_request() {
    let good = json!({"target_node": "n1"});
    let cases: [(&str, Value, Value, &str); 10] = [
        (
            "no target",
            json!({}),
            json!({}),
            "must be one host of group proxmox_nodes",
        ),
        (
            "no list",
            json!({"proxmox_nodes_to_remove": null}),
            good.clone(),
            "must be a list of plain node names",
        ),
        (
            "an empty list",
            json!({"proxmox_nodes_to_remove": []}),
            good.clone(),
            "must be a list of plain node names",
        ),
        (
            "a text",
            json!({"proxmox_nodes_to_remove": "n4"}),
            good.clone(),
            "must be a list of plain node names",
        ),
        (
            "a path",
            json!({"proxmox_nodes_to_remove": ["n4/../n1"]}),
            good.clone(),
            "must be a list of plain node names",
        ),
        (
            "a newline",
            json!({"proxmox_nodes_to_remove": ["n4\n"]}),
            good.clone(),
            "must be a list of plain node names",
        ),
        (
            "a staying node",
            json!({"proxmox_nodes_to_remove": ["n3"], "proxmox_nodes_kept_off": ["n3"]}),
            good.clone(),
            "the nodes that stay",
        ),
        (
            "a node not kept off",
            json!({"proxmox_nodes_kept_off": ["n4"]}),
            good.clone(),
            "must also be in the list proxmox_nodes_kept_off",
        ),
        (
            "a guest as text",
            json!({"proxmox_guests_to_remove": ["101"]}),
            good.clone(),
            "must be a list of whole numbers",
        ),
        (
            "no guest list",
            json!({"proxmox_guests_to_remove": null}),
            good,
            "must be a list of whole numbers",
        ),
    ];
    for (what, vars, extra, reason) in cases {
        let pve = cluster();
        let server = bao();
        let mut inv = inventory(&pve, &server.url());
        for (key, value) in vars.as_object().unwrap() {
            let all = inv["all"]["vars"].as_object_mut().unwrap();
            if value.is_null() {
                all.remove(key).unwrap();
            } else {
                all.insert(key.clone(), value.clone());
            }
        }
        let (ok, out) = ansible(&pve, &plays(), &inv, &extra.to_string(), &[]);
        assert!(!ok, "{what}: {out}");
        assert!(out.contains(reason), "{what}: {out}");
        assert!(!out.contains(PLAN_TASK), "{what}: {out}");
        assert!(seed::recorded(&server).is_empty(), "{what}");
    }
}

#[test]
fn a_limit_that_skips_the_checks_is_refused_before_any_command() {
    for (limit, reason) in [
        ("n1", "the input checks and the OpenBao read did not run"),
        ("n2", "a --limit leaves it out"),
        ("localhost", "run without --limit"),
    ] {
        let pve = cluster();
        let server = bao();
        let inv = inventory(&pve, &server.url());
        let extra = json!({"target_node": "n1"}).to_string();
        let (ok, out) = ansible(&pve, &plays(), &inv, &extra, &["--limit", limit]);
        assert!(!ok, "{limit}: {out}");
        assert!(out.contains(reason), "{limit}: {out}");
        assert!(!out.contains(PLAN_TASK), "{limit}: {out}");
        assert!(seed::recorded(&server).is_empty(), "{limit}");
    }
}

#[test]
fn check_mode_shows_the_plan_and_never_applies_it() {
    let pve = cluster();
    let sha = shown_sha(&pve);
    // Check mode with the right sha256 does not apply either.
    let (ok, out) = launch(&pve, &sha, true);
    assert!(ok, "{out}");
    assert!(out.contains("vm-101-disk-0.qcow2"), "{out}");
    assert!(pve.removals().is_empty());
    assert_eq!(pve.folders().len(), 5);
}

#[test]
fn a_real_run_applies_the_plan_only_with_its_sha256() {
    let pve = cluster();
    let sha = shown_sha(&pve);
    for confirm in ["", &"0".repeat(64)] {
        let (ok, out) = launch(&pve, confirm, false);
        assert!(!ok, "{out}");
        assert!(
            out.contains("confirm_remove must equal the sha256 of the current plan"),
            "{out}"
        );
        // The program would refuse too; the playbook must not even start it.
        assert!(!out.contains("TASK [Remove the nodes]"), "{out}");
        assert!(pve.removals().is_empty());
    }

    let (ok, out) = launch(&pve, &sha, false);
    assert!(ok, "{out}");
    assert!(out.contains("remove the folder /etc/pve/nodes/n5"), "{out}");
    assert_eq!(pve.removals(), ["pvecm delnode n4", "pvecm delnode n5"]);
    assert_eq!(pve.folders(), ["n1", "n2", "n3"]);

    // Nothing is left to do: the next real run needs no confirm and succeeds.
    let (ok, out) = launch(&pve, "", false);
    assert!(ok, "{out}");
    assert_eq!(pve.removals().len(), 2);
}

#[test]
fn a_refused_plan_fails_the_run_and_prints_every_reason() {
    for check in [true, false] {
        let pve = cluster();
        pve.change("status.json", "lab", "quorate", json!(0));
        pve.file("etc/pve/ha/resources.cfg", "vm: 101\n");
        let (ok, out) = launch(&pve, "", check);
        assert!(!ok, "{out}");
        assert!(out.contains("The cluster is not quorate."), "{out}");
        assert!(
            out.contains("/etc/pve/ha/resources.cfg line 1 still names the guest 101."),
            "{out}"
        );
        assert!(
            out.contains("Refusing: the plan was refused or failed."),
            "{out}"
        );
    }
}

#[test]
fn a_removal_that_stops_fails_the_run_and_prints_what_is_done() {
    let pve = cluster();
    let sha = shown_sha(&pve);
    pve.file(
        "root/agent-cloud-removed-nodes/n4/qemu-server/101.conf",
        "older\n",
    );
    let (ok, out) = launch(&pve, &sha, false);
    assert!(!ok, "{out}");
    assert!(out.contains("exists with other content"), "{out}");
    assert!(out.contains("not_done"), "{out}");
    assert!(out.contains("The removal stopped."), "{out}");
    assert!(pve.removals().is_empty());
}

#[test]
fn the_inventory_only_inputs_as_extra_vars_are_refused_in_every_templated_spelling() {
    // Arrange: the play's own refusal, alone, on localhost.
    let pve = cluster();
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
    let inv = inventory(&pve, "http://127.0.0.1:1");
    let (ok, out) = ansible(&pve, &single, &inv, "{}", &[]);
    assert!(ok, "{out}");

    // Assert
    for (name, value) in [
        ("proxmox_nodes_to_remove", json!(["n4", "n5"])),
        ("proxmox_guests_to_remove", json!([101])),
        ("proxmox_nodes_kept_off", json!(["n4", "n5"])),
        ("node_trust_prefix", json!(pve.root().display().to_string())),
    ] {
        for forgery in forgeries::templated_forgeries(name, value.clone(), json!([])) {
            let dir = TempDir::new().unwrap();
            let spelling = forgery.spelling.id();
            let (ok, out) = ansible(&pve, &single, &inv, &forgery.extra_vars(dir.path()), &[]);
            assert!(!ok, "{name} {spelling}: {out}");
            assert!(
                out.contains("declared in inventory only"),
                "{name} {spelling}: {out}"
            );
        }
    }
}

#[test]
fn the_playbook_imports_the_two_guards_first_and_pins_every_file_it_runs() {
    let items = playbook::loads(&text::read(PLAYBOOK));
    assert_eq!(
        items[0]["ansible.builtin.import_playbook"],
        "refuse-internal-extra-vars.yml"
    );
    assert_eq!(
        items[1]["ansible.builtin.import_playbook"],
        "require-reviewed-checkout.yml"
    );
    assert_eq!(
        items[1]["vars"]["_reviewed_checkout_payload_paths"],
        json!([
            PLAYBOOK,
            PROGRAM,
            "platform/playbooks/tasks/proxmox-node-root-credentials.yml",
            "platform/playbooks/tasks/proxmox-node-root-target.yml",
            "platform/playbooks/tasks/proxmox-node-root-login.yml",
            "platform/playbooks/tasks/proxmox-node-root-cleanup.yml",
        ])
    );
}
