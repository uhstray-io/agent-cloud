//! The playbook tier of `platform/playbooks/converge-proxmox-storage-shared.yml` (AC-1735).
//!
//! - A malformed declaration is refused before any request, and either declaration sent as an extra var is refused in
//!   every templated spelling of a forgery.
//! - A dry run sends only GET requests and prints the plan and its sha256. The real run with that sha256 sends one PUT
//!   with the mark and the digest the plan read, then reads the storage back.
//! - Taking the mark away is refused, before any write, while a guest volume is not on its guest's node, and while a
//!   node that is not declared as kept off is offline, and while the token may not see every guest: by its rights, or
//!   because a disk on the storage belongs to no listed guest. A guest on a kept-off node is named as not checked.
//! - A guest that is being moved refuses the run. The sha256 covers where each guest is and which nodes are offline, and a
//!   guest that moved during the run fails it after the write.
//! - Declaring the old value again undoes the change, and checks no guest.
//! - A storage that already holds the mark checks no guest and sends no write, whatever confirm_apply holds.
//! - A wrong confirm_apply, check mode and a storage of another type send no write.
//! - A verify run passes only when the storage holds the declared mark, and never writes.
//! - A write that Proxmox refuses, and a read-back with any other difference, fail the run.
//! - The API token and the guests' other settings never appear in the output.
//!
//! The runs prove the Jinja and the requests, not privilege: the fake API grants everything (L-021).

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, seed, text};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/converge-proxmox-storage-shared.yml";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const GUEST_SETTING: &str = "SENTINEL-CLOUD-INIT-USER";
const DIGEST: &str = "0123456789abcdef0123456789abcdef01234567";
const STORAGE: &str = "/api2/json/storage/local";
const DISK: &str = "local:212/vm-212-disk-0.qcow2";
const REFUSAL_TASK: &str = "Refuse the declarations as extra vars";

/// The play with its tasks, freshly parsed.
fn play_plain() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the storage play")
}

/// The play for a fake API at `url`: fake credentials, and the OpenBao transport and HTTPS checks as no-ops.
fn play(url: &str) -> Value {
    let mut play = play_plain();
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

struct Run {
    ok: bool,
    out: String,
}

fn run(play: Value, host_vars: Value, extra: Option<String>, args: &[&str]) -> Run {
    let tmp = TempDir::new().unwrap();
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": vars}}}),
    );
    let path = playbook::write(tmp.path(), "play.json", &json!([play]));
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if let Some(extra) = extra {
        cmd.arg("-e").arg(extra);
    }
    cmd.args(args);
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

/// What the fake Proxmox holds: two online nodes, one node kept off, and four guests.
struct Api {
    before: Value,
    after: Value,
    nodes: Value,
    /// The guests Proxmox lists before the write, and after it.
    guests: Value,
    guests_after: Value,
    /// The disks of guest 212, as the `pending` answer shows them.
    disks: Vec<Value>,
    /// What `local` holds on node `beta`, where guest 212 is.
    on_beta: Value,
    write: (u16, Value),
    /// The token's privileges on `/vms` and on the storage: the answer to both permission reads.
    privileges: Value,
    declared: Value,
    kept_off: Value,
}

fn storage(shared: Value) -> Value {
    json!({"storage": "local", "type": "dir", "path": "/var/lib/vz", "content": "images,iso,backup",
           "shared": shared, "digest": DIGEST})
}

/// `local` marked shared and declared not shared; every guest volume is where its guest is.
fn api() -> Api {
    let mut after = storage(json!(0));
    after["digest"] = json!("ffffffffffffffffffffffffffffffffffffffff");
    after["content"] = json!("backup,images,iso");
    let guests = json!([{"vmid": 212, "name": "idp", "node": "beta", "type": "qemu"},
                        {"vmid": 210, "name": "store", "node": "alpha", "type": "qemu", "lock": "backup"},
                        {"vmid": 300, "name": "box", "node": "alpha", "type": "lxc"},
                        {"vmid": 106, "node": "parked", "type": "qemu"}]);
    Api {
        before: storage(json!(1)),
        after,
        nodes: json!([{"node": "alpha", "status": "online"}, {"node": "beta", "status": "online"},
                      {"node": "parked", "status": "offline"}]),
        guests: guests.clone(),
        guests_after: guests,
        // nvme0 is no Proxmox disk key today: a volume is found by its value, whatever its key and wherever in the value.
        disks: vec![json!({"key": "nvme0", "value": format!("{DISK},iothread=1,size=32G")})],
        // A backup may outlive its guest, so the one of 999 is no sign of a hidden guest.
        on_beta: json!([{"volid": DISK, "vmid": 212, "content": "images"},
                        {"volid": "local:snippets/meta.yaml", "content": "snippets"},
                        {"volid": "local:snippets/user.yaml", "content": "snippets"},
                        {"volid": "local:backup/vzdump-qemu-999.vma.zst", "vmid": 999, "content": "backup"}]),
        write: (200, json!({"data": {"storage": "local", "type": "dir"}})),
        privileges: json!({"/vms": {"VM.Audit": 1}, "/storage/local": {"Datastore.Allocate": 1}}),
        declared: json!({"storage": "local", "shared": false}),
        kept_off: json!(["parked"]),
    }
}

fn mount(server: &Server, api: &Api) {
    let get = |path: &str, data: Value| {
        Mock::given(matchers::method("GET"))
            .and(matchers::path(path.to_owned()))
            .respond_with(seed::reply(200, &json!({"data": data})))
    };
    // The first read of each gets the state before the write, every later one the state after it.
    for (path, before, after) in [
        (STORAGE, &api.before, &api.after),
        (
            "/api2/json/cluster/resources",
            &api.guests,
            &api.guests_after,
        ),
    ] {
        server.mount(get(path, before.clone()).up_to_n_times(1).with_priority(1));
        server.mount(get(path, after.clone()));
    }
    server.mount(get("/api2/json/nodes", api.nodes.clone()));
    server.mount(get("/api2/json/access/permissions", api.privileges.clone()));
    let mut settings = api.disks.clone();
    settings.extend([
        json!({"key": "ide2", "value": "none,media=cdrom"}),
        json!({"key": "cicustom", "value": "meta=local:snippets/meta.yaml,user=local:snippets/user.yaml"}),
        json!({"key": "ciuser", "value": GUEST_SETTING}),
        json!({"key": "description", "value": "local:not/a-volume"}),
        json!({"key": "cores", "value": 4, "pending": 8}),
        json!({"key": "hotplug", "pending": "disk"}),
    ]);
    server.mount(get(
        "/api2/json/nodes/beta/qemu/212/pending",
        settings.into(),
    ));
    // A guest with no volume on the storage, and a container with one.
    server.mount(get(
        "/api2/json/nodes/alpha/qemu/210/pending",
        json!([{"key": "scsi0", "value": "vm-lvms:vm-210-disk-0,size=20G"}]),
    ));
    server.mount(get(
        "/api2/json/nodes/alpha/lxc/300/pending",
        json!([{"key": "rootfs", "value": "local:300/vm-300-disk-0.raw,size=8G"}]),
    ));
    server.mount(get(
        "/api2/json/nodes/alpha/storage/local/content",
        json!([{"volid": "local:300/vm-300-disk-0.raw", "vmid": 300, "content": "rootdir"}]),
    ));
    server.mount(get(
        "/api2/json/nodes/beta/storage/local/content",
        api.on_beta.clone(),
    ));
    server.mount(
        Mock::given(matchers::method("PUT"))
            .and(matchers::path(STORAGE))
            .respond_with(seed::reply(api.write.0, &api.write.1)),
    );
}

fn converge(api: &Api, confirm: &str, args: &[&str]) -> (Server, Run) {
    let server = Server::start();
    mount(&server, api);
    let out = run(
        play(&server.url()),
        json!({"proxmox_storage_shared": api.declared, "proxmox_nodes_kept_off": api.kept_off,
               "confirm_apply": confirm}),
        None,
        args,
    );
    assert!(!out.out.contains(SECRET), "the token leaked");
    assert!(!out.out.contains(GUEST_SETTING), "a guest setting leaked");
    (server, out)
}

/// The sha256 a dry run prints: the only run of 64 hexadecimal characters in its output.
fn dry_sha(api: &Api) -> String {
    let (server, out) = converge(api, "", &[]);
    assert!(out.ok, "{}", out.out);
    assert!(writes(&server).is_empty());
    out.out
        .split(|c: char| !c.is_ascii_hexdigit())
        .find(|w| w.len() == 64)
        .unwrap_or_else(|| panic!("no sha256 in the output: {}", out.out))
        .to_owned()
}

/// The form fields of each request that is not a GET, sorted, after its method and path.
fn writes(server: &Server) -> Vec<Vec<String>> {
    server
        .requests()
        .iter()
        .filter(|r| r.method.as_str() != "GET")
        .map(|r| {
            let mut fields: Vec<String> = String::from_utf8_lossy(&r.body)
                .split('&')
                .map(str::to_owned)
                .collect();
            fields.sort();
            fields.insert(0, format!("{} {}", r.method, r.url.path()));
            fields
        })
        .collect()
}

fn guests_read(server: &Server) -> bool {
    let requests = server.requests();
    requests.iter().any(|r| r.url.path().ends_with("/pending"))
}

fn refused_before_any_write(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(writes(server).is_empty(), "{:?}", writes(server));
}

#[test]
fn a_dry_run_names_each_volume_and_each_guest_it_could_not_check_and_writes_nothing() {
    for args in [&[][..], &["--check"]] {
        let (server, out) = converge(&api(), "", args);
        assert!(out.ok, "{}", out.out);
        assert!(writes(&server).is_empty(), "{:?}", writes(&server));
        for part in [
            "write the declared mark",
            "212 idp on beta: local:212/vm-212-disk-0.qcow2",
            "212 idp on beta: local:snippets/meta.yaml",
            "212 idp on beta: local:snippets/user.yaml",
            "300 box on alpha: local:300/vm-300-disk-0.raw",
            "106",
        ] {
            assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
        }
        // Guest 210 has no volume on this storage, and a description is not a volume.
        assert!(!out.out.contains("210 store"), "{}", out.out);
        assert!(!out.out.contains("a-volume"), "{}", out.out);
    }
}

#[test]
fn the_confirmed_run_sends_one_put_with_the_mark_and_the_digest() {
    let sha = dry_sha(&api());
    let (server, out) = converge(&api(), &sha, &[]);
    assert!(out.ok, "{}", out.out);
    assert_eq!(
        writes(&server),
        [vec![
            format!("PUT {STORAGE}"),
            format!("digest={DIGEST}"),
            "shared=0".to_owned()
        ]]
    );
}

#[test]
fn check_mode_with_the_right_sha256_writes_nothing() {
    let sha = dry_sha(&api());
    let (server, out) = converge(&api(), &sha, &["--check"]);
    assert!(out.ok, "{}", out.out);
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn a_wrong_confirm_is_refused_and_a_converged_storage_needs_none() {
    let stale = "a".repeat(64);
    let (server, out) = converge(&api(), &stale, &[]);
    refused_before_any_write(&server, &out, "is not the sha256 this plan prints");

    // An absent mark is the same as 0.
    for mark in [json!(0), Value::Null] {
        let mut converged = api();
        converged.before["shared"] = mark.clone();
        if mark.is_null() {
            converged.before.as_object_mut().unwrap().remove("shared");
        }
        // Nothing is to change, so an offline node is no reason to refuse.
        converged.kept_off = json!([]);
        for confirm in ["", &stale] {
            let (server, out) = converge(&converged, confirm, &[]);
            assert!(out.ok, "{}", out.out);
            assert!(out.out.contains("nothing to change"), "{}", out.out);
            assert!(writes(&server).is_empty(), "{:?}", writes(&server));
        }
    }
}

#[test]
fn a_volume_that_is_not_on_its_guests_node_refuses_the_run() {
    let mut api = api();
    api.on_beta =
        json!([{"volid": "local:212/vm-212-disk-1.qcow2", "vmid": 212, "content": "images"}]);
    let (server, out) = converge(&api, "", &[]);
    refused_before_any_write(&server, &out, &format!("212 idp on beta: {DISK}"));

    // The storage is not offered on the guest's node at all.
    let mut api = self::api();
    api.before["nodes"] = json!("alpha");
    let (server, out) = converge(&api, "", &[]);
    refused_before_any_write(
        &server,
        &out,
        &format!("does not hold 212 idp on beta: {DISK}"),
    );
}

#[test]
fn a_disk_is_checked_as_it_is_in_use_and_as_it_will_be() {
    // None of these four is in the storage on beta, so one run must name each.
    let missing = [6, 7, 8, 9].map(|n| format!("local:212/vm-212-disk-{n}.qcow2"));
    let mut api = api();
    api.disks = vec![
        json!({"key": "scsi6", "value": missing[0], "delete": 1}),
        json!({"key": "scsi7", "value": missing[1], "pending": DISK}),
        json!({"key": "scsi8", "value": DISK, "pending": missing[2]}),
        json!({"key": "scsi9", "pending": missing[3]}),
    ];
    let (server, out) = converge(&api, "", &[]);
    for volume in &missing {
        refused_before_any_write(&server, &out, &format!("212 idp on beta: {volume}"));
    }
}

#[test]
fn an_offline_node_that_is_not_kept_off_refuses_the_run() {
    let mut api = api();
    api.kept_off = json!([]);
    let (server, out) = converge(&api, "", &[]);
    refused_before_any_write(&server, &out, "parked is not online");
}

#[test]
fn a_token_that_may_not_see_every_guest_refuses_the_run() {
    // The value is the propagate flag: 0 does not reach the guests below /vms.
    for held in [json!({"VM.Backup": 1}), json!({"VM.Audit": 0})] {
        let mut api = api();
        api.privileges["/vms"] = held;
        let (server, out) = converge(&api, "", &[]);
        refused_before_any_write(&server, &out, "lacks VM.Audit on /vms");
    }

    let mut api = api();
    api.privileges["/storage/local"] = json!({"Datastore.Audit": 1});
    let (server, out) = converge(&api, "", &[]);
    refused_before_any_write(&server, &out, "lacks Datastore.Allocate on /storage/local");
}

#[test]
fn a_disk_of_a_guest_that_is_not_listed_refuses_the_run() {
    let mut api = api();
    api.on_beta.as_array_mut().unwrap().extend([
        json!({"volid": "local:400/vm-400-disk-0.raw", "vmid": 400, "content": "images"}),
        json!({"volid": "local:401/vm-401-disk-0.raw", "vmid": 401, "content": "rootdir"}),
    ]);
    let (server, out) = converge(&api, "", &[]);
    let named = "lists no guest for local:400/vm-400-disk-0.raw on beta; local:401/vm-401-disk-0.raw on beta.";
    refused_before_any_write(&server, &out, named);
}

#[test]
fn a_guest_that_moves_refuses_the_run_or_fails_it_after_the_write() {
    let mut leaving = api();
    leaving.guests[0]["lock"] = json!("migrate");
    let (server, out) = converge(&leaving, "", &[]);
    refused_before_any_write(&server, &out, "guest 212 is leaving beta.");

    let sha = dry_sha(&api());
    for (key, value, now) in [
        ("node", "alpha", "212 on alpha"),
        ("lock", "migrate", "212 is leaving beta"),
    ] {
        let mut moved = api();
        moved.guests_after[0][key] = json!(value);
        let (server, out) = converge(&moved, &sha, &[]);
        assert!(!out.ok, "{key}: {}", out.out);
        assert_eq!(writes(&server).len(), 1);
        let named = format!("Checked: 212 on beta. Now: {now}.");
        assert!(out.out.contains(&named), "{key}: {}", out.out);
    }
}

#[test]
fn the_sha256_covers_where_each_guest_is_and_which_nodes_are_offline() {
    let sha = dry_sha(&api());
    let mut moved = api();
    moved.guests[3]["node"] = json!("alpha2");
    let mut offline = api();
    let nodes = offline.nodes.as_array_mut().unwrap();
    nodes.push(json!({"node": "gamma", "status": "offline"}));
    offline.kept_off = json!(["parked", "gamma"]);
    for changed in [moved, offline] {
        let (server, out) = converge(&changed, &sha, &[]);
        refused_before_any_write(&server, &out, "is not the sha256 this plan prints");
    }
}

#[test]
fn a_verify_run_passes_only_on_the_declared_mark_and_never_writes() {
    let sha = dry_sha(&api());
    let (server, out) = converge(&api(), &sha, &["--tags", "verify"]);
    refused_before_any_write(&server, &out, "Storage local has shared 1, declared 0");
    assert!(!guests_read(&server));

    let mut converged = api();
    converged.before["shared"] = json!(0);
    let (server, out) = converge(&converged, "", &["--tags", "verify"]);
    assert!(out.ok, "{}", out.out);
    assert!(!server.requests().is_empty(), "the verify run read nothing");
    assert!(
        !out.out.contains("Report the plan"),
        "the verify run went past its end"
    );
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn declaring_the_old_value_undoes_the_change_and_checks_no_guest() {
    let mut api = api();
    api.before = storage(json!(0));
    api.after = storage(json!(1));
    api.declared["shared"] = json!(true);
    api.on_beta = json!([]);
    api.kept_off = json!([]);
    let sha = dry_sha(&api);
    // Where the guests are plays no part in this direction.
    api.guests[0]["node"] = json!("alpha");
    let (server, out) = converge(&api, &sha, &[]);
    assert!(out.ok, "{}", out.out);
    assert!(writes(&server)[0].contains(&"shared=1".to_owned()));
    assert!(!guests_read(&server));
}

#[test]
fn a_storage_of_another_type_is_refused() {
    let mut api = api();
    api.before["type"] = json!("cephfs");
    let (server, out) = converge(&api, "", &[]);
    refused_before_any_write(&server, &out, "is of type cephfs");
}

#[test]
fn a_refused_write_and_a_read_back_with_another_difference_fail_the_run() {
    let sha = dry_sha(&api());

    let mut refused = api();
    refused.write = (
        500,
        json!({"data": null, "message": "detected modified configuration"}),
    );
    let (_server, out) = converge(&refused, &sha, &[]);
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out.contains("detected modified configuration"),
        "{}",
        out.out
    );
    assert!(out.out.contains("Run the dry run"), "{}", out.out);

    for (key, value) in [
        ("shared", json!(1)),
        ("content", json!("images")),
        ("path", json!("/elsewhere")),
    ] {
        let mut differs = api();
        differs.after[key] = value;
        let (_server, out) = converge(&differs, &sha, &[]);
        assert!(!out.ok, "{key}: {}", out.out);
        assert!(
            out.out.contains("does not read back as declared"),
            "{key}: {}",
            out.out
        );
    }
}

#[test]
fn a_malformed_declaration_is_refused_before_any_request() {
    for (declared, kept_off) in [
        (json!(null), json!([])),
        (json!({"storage": "local"}), json!([])),
        (
            json!({"storage": "local", "shared": false, "x": 1}),
            json!([]),
        ),
        (json!({"storage": "local", "shared": "false"}), json!([])),
        (json!({"storage": "local", "shared": 0}), json!([])),
        (json!({"storage": "../nodes", "shared": false}), json!([])),
        (json!({"storage": "local\n", "shared": false}), json!([])),
        (json!({"storage": 5, "shared": false}), json!([])),
        (
            json!({"storage": "local", "shared": false}),
            json!("parked"),
        ),
    ] {
        let mut api = api();
        api.declared = declared.clone();
        api.kept_off = kept_off;
        let (server, out) = converge(&api, "", &[]);
        assert!(!out.ok, "{declared}: {}", out.out);
        assert!(server.requests().is_empty(), "{declared}");
    }
}

#[test]
fn each_declaration_is_refused_as_an_extra_var_in_every_spelling() {
    let refusal = play_plain()["tasks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == REFUSAL_TASK)
        .expect("the refusal task")
        .clone();
    let single = json!({"hosts": "localhost", "gather_facts": false, "tasks": [refusal]});
    for (name, value) in [
        ("proxmox_storage_shared", api().declared),
        ("proxmox_nodes_kept_off", json!(["parked"])),
    ] {
        let from_inventory = run(single.clone(), json!({name: value.clone()}), None, &[]);
        assert!(from_inventory.ok, "{}", from_inventory.out);
        for forgery in forgeries::templated_forgeries(name, value.clone(), json!({})) {
            let dir = TempDir::new().unwrap();
            let extra = Some(forgery.extra_vars(dir.path()));
            let out = run(single.clone(), json!({}), extra, &[]);
            assert!(
                !out.ok && out.out.contains("declared in inventory only"),
                "{name} {}: {}",
                forgery.spelling.id(),
                out.out
            );
        }
    }
}

#[test]
fn the_play_runs_behind_the_extra_var_guard_and_the_reviewed_checkout() {
    let items = playbook::loads(&text::read(PLAYBOOK));
    assert_eq!(
        items[0]["ansible.builtin.import_playbook"],
        playbook::OVERRIDE_GUARD
    );
    assert_eq!(
        items[1]["ansible.builtin.import_playbook"],
        "require-reviewed-checkout.yml"
    );
    assert_eq!(
        items[1]["vars"]["_reviewed_checkout_payload_paths"],
        json!([PLAYBOOK, "platform/semaphore/templates.yml"])
    );
}
