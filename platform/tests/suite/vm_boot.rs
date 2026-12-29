//! The VM boot convergence helper, `platform/playbooks/files/vm_boot.py` (cli tier): the declaration
//! refusals, the live targets it checks and lists, the operations `plan` makes to hold each declared
//! guest's `onboot` and `startup` and each declared node's `startall-onboot-delay` (in node-then-guest
//! order, with HA-managed guests, undeclared guests, templates and extra startup keys reported and
//! never written), the sha256 and confirm gate, the privileges `authorize` requires, and the read-back
//! `verify` makes after the writes.
//!
//! Each test runs the helper on a payload with the shape the playbook sends. Each guard test changes
//! exactly one thing in a payload that is otherwise converged, so that guard alone decides the outcome.

use agent_cloud_tests::process::scrubbed;
use agent_cloud_tests::repo;
use agent_cloud_tests::text;
use serde_json::{Value, json};
use tempfile::TempDir;

const HELPER: &str = "platform/playbooks/files/vm_boot.py";

fn run(mode: &str, payload: &Value) -> (bool, Value) {
    let home = TempDir::new().expect("a temporary home");
    let script = repo::path(HELPER);
    let out = scrubbed("python3", home.path())
        .args(["-I", script.to_str().expect("utf-8 path"), mode])
        .write_stdin(payload.to_string())
        .assert()
        .get_output()
        .clone();
    let stdout: Value = serde_json::from_slice(&out.stdout).expect("JSON stdout");
    (out.status.success(), stdout)
}

fn ok(mode: &str, payload: &Value) -> Value {
    let (success, out) = run(mode, payload);
    assert!(success, "{out}");
    out
}

fn refusal(mode: &str, payload: &Value) -> String {
    let (success, out) = run(mode, payload);
    assert!(!success, "expected a refusal: {out}");
    out["refusal"].as_str().expect("refusal text").to_string()
}

/// The declaration: guest 101 (qemu, web) boots with its node, startup order 2 and up 30; node n1 waits 30 s.
fn declaration(vm_boot: Value, node_delay: Value) -> Value {
    json!({"vm_boot": vm_boot, "node_delay": node_delay})
}

fn web() -> Value {
    json!({"vmid": 101, "name": "web", "onboot": true, "order": 2, "up": 30})
}

fn base_declaration() -> Value {
    declaration(json!([web()]), json!({"n1": 30}))
}

/// The live guests: 101 (qemu, web) and 102 (lxc, cache) on n1, a template 900 on n2, all nodes online.
fn live_vms() -> Value {
    json!([
        {"vmid": 101, "node": "n1", "type": "qemu", "name": "web", "template": 0, "status": "running"},
        {"vmid": 102, "node": "n1", "type": "lxc", "name": "cache", "template": 0, "status": "running"},
        {"vmid": 900, "node": "n2", "type": "qemu", "name": "base", "template": 1, "status": "stopped"},
    ])
}

fn live_nodes() -> Value {
    json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"}])
}

/// The digest every config read of `vm_read` carries unless its data names another.
const DIGEST: &str = "aaa";

/// One ansible uri loop result for a guest's config read.
fn vm_read(vmid: u64, node: &str, kind: &str, mut data: Value) -> Value {
    if data.get("digest").is_none() {
        data["digest"] = json!(DIGEST);
    }
    json!({"item": {"vmid": vmid, "node": node, "type": kind}, "status": 200, "json": {"data": data}})
}

fn node_read(node: &str, data: Value) -> Value {
    json!({"item": node, "status": 200, "json": {"data": data}})
}

/// A converged payload: 101 has onboot 1 and startup "order=2,up=30", and n1 has a 30 s delay.
fn converged() -> Value {
    json!({"declaration": base_declaration(), "vms": live_vms(), "nodes": live_nodes(), "ha": [],
           "vm_configs": [vm_read(101, "n1", "qemu", json!({"onboot": 1, "startup": "order=2,up=30"}))],
           "node_configs": [node_read("n1", json!({"startall-onboot-delay": 30}))],
           "storages": storages(), "confirm_apply": "", "check_mode": true})
}

/// The storage list: a local dir, a local LVM, a CephFS share with no shared mark, and a dir marked shared.
fn storages() -> Value {
    json!([
        {"storage": "local", "type": "dir"},
        {"storage": "vm-lvm", "type": "lvm"},
        {"storage": "iso-share", "type": "cephfs"},
        {"storage": "nas", "type": "dir", "shared": 1},
    ])
}

/// The converged payload with guest 101's config read holding the extra keys as well as its converged startup.
fn with_guest_101(extra: Value) -> Value {
    let mut payload = converged();
    let cfg = &mut payload["vm_configs"][0]["json"]["data"];
    for (key, value) in extra.as_object().expect("extra keys") {
        cfg[key] = value.clone();
    }
    payload
}

const SHARED_CD: &str = "iso-share:iso/x.iso,media=cdrom,size=3226020K";

fn with(mut payload: Value, key: &str, value: Value) -> Value {
    payload[key] = value;
    payload
}

fn plan(payload: &Value) -> Value {
    ok("plan", payload)
}

fn paths(out: &Value) -> Vec<String> {
    out["operations"]
        .as_array()
        .expect("operations")
        .iter()
        .map(|op| op["path"].as_str().expect("path").to_string())
        .collect()
}

#[test]
fn a_converged_payload_plans_no_operations() {
    let out = plan(&converged());
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["apply"], json!(false));
}

#[test]
fn a_bool_vmid_is_refused() {
    let mut entry = web();
    entry["vmid"] = json!(true);
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    assert!(refusal("targets", &payload).contains("has a vmid that is not an integer from"));
}

#[test]
fn a_duplicate_vmid_is_refused() {
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([web(), web()]), json!({"n1": 30})),
    );
    assert!(refusal("targets", &payload).contains("vmid 101 is declared twice"));
}

#[test]
fn up_without_order_is_refused() {
    let entry = json!({"vmid": 101, "name": "web", "onboot": true, "up": 30});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({"n1": 30})),
    );
    assert!(refusal("targets", &payload).contains("declares up without order"));
}

#[test]
fn an_unknown_declaration_key_is_refused() {
    let entry =
        json!({"vmid": 101, "name": "web", "onboot": true, "order": 2, "up": 30, "colour": "red"});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({"n1": 30})),
    );
    assert!(refusal("targets", &payload).contains("unknown key colour"));
}

#[test]
fn a_node_delay_above_300_is_refused() {
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([web()]), json!({"n1": 301})),
    );
    assert!(refusal("targets", &payload).contains("node_delay for node n1"));
}

#[test]
fn a_bool_node_delay_is_refused() {
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([web()]), json!({"n1": true})),
    );
    assert!(refusal("targets", &payload).contains("node_delay for node n1"));
}

#[test]
fn a_bad_node_name_is_refused() {
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([web()]), json!({"-bad": 30})),
    );
    assert!(refusal("targets", &payload).contains("is not a node name"));
}

#[test]
fn a_live_guest_on_a_node_name_that_is_not_a_node_name_is_refused() {
    let mut vms = live_vms();
    vms[0]["node"] = json!("n 1");
    let payload = json!({"declaration": declaration(json!([]), json!({})), "vms": vms, "nodes": live_nodes()});
    assert!(
        refusal("targets", &payload)
            .contains("is on the node name 'n 1', which is not a node name")
    );
}

#[test]
fn a_live_type_that_is_neither_qemu_nor_lxc_is_refused() {
    let mut vms = live_vms();
    vms[0]["type"] = json!("vm");
    let payload = json!({"declaration": declaration(json!([]), json!({})), "vms": vms, "nodes": live_nodes()});
    assert!(
        refusal("targets", &payload).contains("has the type 'vm', which is neither qemu nor lxc")
    );
}

#[test]
fn a_declared_vmid_missing_from_the_listing_is_refused() {
    let entry = json!({"vmid": 103, "name": "db", "onboot": false});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    assert!(
        refusal("targets", &payload)
            .contains("vmid 103 is declared but is not in the guest listing")
    );
}

#[test]
fn a_declared_template_is_refused() {
    let entry = json!({"vmid": 900, "name": "base", "onboot": false});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    assert!(refusal("targets", &payload).contains("templates are never declared"));
}

#[test]
fn a_name_mismatch_is_refused() {
    let entry = json!({"vmid": 101, "name": "wrong", "onboot": true, "order": 2, "up": 30});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    assert!(refusal("targets", &payload).contains("is named 'web' live"));
}

#[test]
fn a_guest_on_an_offline_node_is_refused() {
    let nodes = json!([{"node": "n1", "status": "offline"}, {"node": "n2", "status": "online"}]);
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(json!([web()]), json!({})),
        ),
        "nodes",
        nodes,
    );
    assert!(refusal("targets", &payload).contains("is on node 'n1', which is not online"));
}

#[test]
fn a_node_delay_on_an_unknown_node_is_refused() {
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([]), json!({"n9": 30})),
    );
    assert!(refusal("targets", &payload).contains("node_delay names node n9"));
}

#[test]
fn a_node_delay_on_an_offline_node_is_refused() {
    let nodes = json!([{"node": "n1", "status": "online"}, {"node": "n2", "status": "offline"}]);
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(json!([]), json!({"n2": 30})),
        ),
        "nodes",
        nodes,
    );
    assert!(refusal("targets", &payload).contains("node_delay names node n2"));
}

#[test]
fn every_target_problem_is_named_in_one_refusal() {
    let entry = json!({"vmid": 101, "name": "wrong", "onboot": true, "order": 2, "up": 30});
    let payload = with(
        converged(),
        "declaration",
        declaration(
            json!([entry, {"vmid": 103, "name": "db", "onboot": false}]),
            json!({}),
        ),
    );
    let text = refusal("targets", &payload);
    assert!(text.contains("is named 'web' live"), "{text}");
    assert!(
        text.contains("vmid 103 is declared but is not in the guest listing"),
        "{text}"
    );
}

#[test]
fn targets_lists_the_declared_guests_sorted_with_their_type_kept() {
    let entries = json!([
        {"vmid": 102, "name": "cache", "onboot": false},
        web(),
    ]);
    let payload = json!({"declaration": declaration(entries, json!({"n1": 30})), "vms": live_vms(),
                         "nodes": live_nodes()});
    assert_eq!(
        ok("targets", &payload),
        json!({"vms": [{"vmid": 101, "node": "n1", "type": "qemu"}, {"vmid": 102, "node": "n1", "type": "lxc"}],
               "nodes": ["n1"]})
    );
}

#[test]
fn an_empty_declaration_is_legal_and_every_live_guest_is_undeclared() {
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(json!([]), json!({})),
        ),
        "vm_configs",
        json!([]),
    );
    let out = plan(&payload);
    assert_eq!(out["operations"], json!([]));
    let live: Vec<u64> = live_vms()
        .as_array()
        .expect("live guests")
        .iter()
        .filter(|row| row["template"] == json!(0))
        .map(|row| row["vmid"].as_u64().expect("vmid"))
        .collect();
    let undeclared: Vec<u64> = out["undeclared"]
        .as_array()
        .expect("undeclared")
        .iter()
        .map(|row| row["vmid"].as_u64().expect("vmid"))
        .collect();
    assert_eq!(undeclared, live);
}

#[test]
fn an_undeclared_guest_is_never_an_operation() {
    let payload = with(
        converged(),
        "vms",
        json!([
            {"vmid": 101, "node": "n1", "type": "qemu", "name": "web", "template": 0, "status": "running"},
            {"vmid": 102, "node": "n1", "type": "lxc", "name": "cache", "template": 0, "status": "running"},
        ]),
    );
    let payload = with(
        payload,
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 1, "startup": "order=2,up=30"})
        )]),
    );
    let payload = with(
        payload,
        "declaration",
        declaration(json!([web()]), json!({"n1": 30})),
    );
    let out = plan(&payload);
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["undeclared"][0]["vmid"], json!(102));
}

#[test]
fn a_template_is_ignored_and_counted() {
    let out = plan(&converged());
    assert_eq!(out["templates"], json!(1));
    assert!(
        out["undeclared"]
            .as_array()
            .expect("undeclared")
            .iter()
            .all(|row| row["vmid"] != json!(900))
    );
    assert!(!paths(&out).iter().any(|path| path.contains("/900/")));
}

#[test]
fn an_absent_order_with_a_live_startup_deletes_it() {
    let entry = json!({"vmid": 101, "name": "web", "onboot": true});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    let payload = with(
        payload,
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 1, "startup": "order=2,up=30"})
        )]),
    );
    let payload = with(payload, "node_configs", json!([]));
    let out = plan(&payload);
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "nodes/n1/qemu/101/config",
                                          "body": {"delete": "startup", "digest": DIGEST}}])
    );
}

#[test]
fn a_bare_number_startup_is_the_order() {
    let entry = json!({"vmid": 101, "name": "web", "onboot": true, "order": 2});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    let payload = with(
        payload,
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 1, "startup": "2"})
        )]),
    );
    let payload = with(payload, "node_configs", json!([]));
    let out = plan(&payload);
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["startup_extra"], json!([]));
}

#[test]
fn a_down_key_is_reported_and_rewritten_to_the_declared_value() {
    let payload = with(
        converged(),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 1, "startup": "order=2,up=30,down=60"})
        )]),
    );
    let out = plan(&payload);
    assert_eq!(
        out["startup_extra"],
        json!([{"vmid": 101, "startup": "order=2,up=30,down=60"}])
    );
    assert_eq!(
        out["operations"][0]["body"],
        json!({"startup": "order=2,up=30", "digest": DIGEST})
    );
}

#[test]
fn an_ha_managed_guest_gets_no_operation_and_is_listed() {
    let payload = with(
        with(converged(), "ha", json!([{"sid": "vm:101"}])),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "startup": ""})
        )]),
    );
    let out = plan(&payload);
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["ha_managed"], json!([{"vmid": 101, "name": "web"}]));
}

#[test]
fn an_ha_managed_guest_needs_no_config_read() {
    let payload = with(
        with(converged(), "ha", json!([{"sid": "vm:101"}])),
        "vm_configs",
        json!([]),
    );
    let out = plan(&payload);
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["ha_managed"], json!([{"vmid": 101, "name": "web"}]));
}

#[test]
fn node_operations_come_before_vm_operations() {
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(json!([web()]), json!({"n1": 10})),
        ),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "startup": "order=2,up=30"})
        )]),
    );
    let out = plan(&payload);
    assert_eq!(
        paths(&out),
        vec![
            "nodes/n1/config".to_string(),
            "nodes/n1/qemu/101/config".to_string()
        ]
    );
}

#[test]
fn an_absent_onboot_counts_as_false() {
    let entry = json!({"vmid": 101, "name": "web", "onboot": false});
    let payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    let payload = with(
        payload,
        "vm_configs",
        json!([vm_read(101, "n1", "qemu", json!({}))]),
    );
    let payload = with(payload, "node_configs", json!([]));
    assert_eq!(plan(&payload)["operations"], json!([]));
}

/// Two declared guests whose startup both differ, so the operations are the sha's whole input.
fn two_guests() -> Value {
    let entries = json!([
        {"vmid": 101, "name": "web", "onboot": true, "order": 2, "up": 30},
        {"vmid": 102, "name": "cache", "onboot": true, "order": 1},
    ]);
    json!({"declaration": declaration(entries, json!({})), "vms": live_vms(), "nodes": live_nodes(), "ha": [],
           "vm_configs": [
               vm_read(101, "n1", "qemu", json!({"onboot": 0, "startup": "order=9"})),
               vm_read(102, "n1", "lxc", json!({"onboot": 0})),
           ],
           "node_configs": [], "storages": storages(), "confirm_apply": "", "check_mode": true})
}

#[test]
fn the_sha_is_stable_across_runs_and_input_order() {
    let first = plan(&two_guests());
    assert_eq!(first["sha256"], plan(&two_guests())["sha256"]);
    let mut reversed = two_guests();
    reversed["vm_configs"] = json!([
        vm_read(102, "n1", "lxc", json!({"onboot": 0})),
        vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "startup": "order=9"})
        ),
    ]);
    reversed["vms"] = json!([
        live_vms()[2].clone(),
        live_vms()[1].clone(),
        live_vms()[0].clone()
    ]);
    let second = plan(&reversed);
    assert_eq!(first["operations"], second["operations"]);
    assert_eq!(first["sha256"], second["sha256"]);
}

#[test]
fn a_real_run_with_the_wrong_confirm_is_refused_naming_the_sha() {
    let sha = plan(&two_guests())["sha256"]
        .as_str()
        .expect("sha")
        .to_string();
    let payload = with(
        with(two_guests(), "check_mode", json!(false)),
        "confirm_apply",
        json!("0"),
    );
    assert!(refusal("plan", &payload).contains(&sha));
}

#[test]
fn check_mode_never_refuses_on_confirm_and_applies_nothing() {
    let payload = with(two_guests(), "confirm_apply", json!("0"));
    let out = plan(&payload);
    assert_eq!(out["apply"], json!(false));
    assert!(!out["operations"].as_array().expect("operations").is_empty());
}

#[test]
fn the_right_confirm_on_a_real_run_applies() {
    let sha = plan(&two_guests())["sha256"]
        .as_str()
        .expect("sha")
        .to_string();
    let payload = with(
        with(two_guests(), "check_mode", json!(false)),
        "confirm_apply",
        json!(sha),
    );
    assert_eq!(plan(&payload)["apply"], json!(true));
}

#[test]
fn needed_names_the_privilege_of_each_operation() {
    let payload = with(
        with(
            two_guests(),
            "declaration",
            declaration(json!([web()]), json!({"n1": 10})),
        ),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "startup": "order=9"})
        )]),
    );
    let payload = with(
        payload,
        "node_configs",
        json!([node_read("n1", json!({"startall-onboot-delay": 30}))]),
    );
    let out = plan(&payload);
    let ops = out["operations"].as_array().expect("operations");
    assert_eq!(ops.len(), 2, "one node op and one VM op: {out}");
    assert_eq!(
        out["needed"],
        json!([["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]])
    );
}

/// `needed` for one declared guest and its config read, with n1's delay already converged, so no node op adds
/// Sys.Modify and only the guest's own write decides it.
fn needed_for(entry: Value, read: Value) -> Value {
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(json!([entry]), json!({"n1": 30})),
        ),
        "vm_configs",
        json!([read]),
    );
    let out = plan(&payload);
    assert_eq!(
        out["operations"].as_array().expect("operations").len(),
        1,
        "{out}"
    );
    out["needed"].clone()
}

#[test]
fn a_node_delay_change_alone_needs_sys_modify_on_root() {
    let payload = with(
        converged(),
        "node_configs",
        json!([node_read("n1", json!({"startall-onboot-delay": 10}))]),
    );
    let out = plan(&payload);
    assert_eq!(paths(&out), ["nodes/n1/config"], "{out}");
    assert_eq!(out["needed"], json!([["Sys.Modify", "/"]]));
}

#[test]
fn a_qemu_startup_change_needs_sys_modify_on_root() {
    let read = vm_read(
        101,
        "n1",
        "qemu",
        json!({"onboot": 1, "startup": "order=9"}),
    );
    assert_eq!(
        needed_for(web(), read),
        json!([["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]])
    );
}

#[test]
fn a_qemu_startup_delete_needs_sys_modify_on_root() {
    let entry = json!({"vmid": 101, "name": "web", "onboot": true});
    let read = vm_read(
        101,
        "n1",
        "qemu",
        json!({"onboot": 1, "startup": "order=2,up=30"}),
    );
    assert_eq!(
        needed_for(entry, read),
        json!([["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]])
    );
}

#[test]
fn a_qemu_onboot_only_change_needs_vm_config_options_only() {
    let read = vm_read(
        101,
        "n1",
        "qemu",
        json!({"onboot": 0, "startup": "order=2,up=30"}),
    );
    assert_eq!(
        needed_for(web(), read),
        json!([["VM.Config.Options", "/vms/101"]])
    );
}

#[test]
fn an_lxc_startup_change_needs_vm_config_options_only() {
    let entry = json!({"vmid": 102, "name": "cache", "onboot": true, "order": 3});
    let read = vm_read(102, "n1", "lxc", json!({"onboot": 1, "startup": "order=9"}));
    assert_eq!(
        needed_for(entry, read),
        json!([["VM.Config.Options", "/vms/102"]])
    );
}

#[test]
fn a_config_read_that_is_not_200_is_refused() {
    let mut payload = converged();
    payload["vm_configs"] = json!([{"item": {"vmid": 101, "node": "n1", "type": "qemu"}, "status": 500,
                                    "json": {"data": {}}}]);
    let text = refusal("plan", &payload);
    assert!(text.contains("vm 101") && text.contains("500"), "{text}");
}

fn perms(path: &str, privileges: Value) -> Value {
    json!({"item": path, "status": 200, "json": {"data": {path: privileges}}})
}

#[test]
fn authorize_passes_when_the_token_holds_every_needed_privilege() {
    let payload = json!({"needed": [["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]],
                         "permission_reads": [perms("/", json!({"Sys.Modify": 1})),
                                              perms("/vms/101", json!({"VM.Config.Options": 0}))]});
    assert_eq!(ok("authorize", &payload)["authorized"], json!(2));
}

#[test]
fn authorize_refuses_a_missing_vm_config_options() {
    let payload = json!({"needed": [["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]],
                         "permission_reads": [perms("/", json!({"Sys.Modify": 1})), perms("/vms/101", json!({}))]});
    assert!(refusal("authorize", &payload).contains("missing VM.Config.Options on /vms/101"));
}

#[test]
fn authorize_refuses_a_missing_sys_modify() {
    let payload = json!({"needed": [["Sys.Modify", "/"], ["VM.Config.Options", "/vms/101"]],
                         "permission_reads": [perms("/", json!({})),
                                              perms("/vms/101", json!({"VM.Config.Options": 1}))]});
    assert!(refusal("authorize", &payload).contains("missing Sys.Modify on /"));
}

#[test]
fn verify_passes_on_a_converged_payload() {
    let out = ok("verify", &converged());
    assert_eq!(out, json!({"verified": {"vms": 1, "nodes": 1}}));
}

#[test]
fn verify_refuses_naming_a_target_that_does_not_hold_its_declaration() {
    let payload = with(
        converged(),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "startup": "order=2,up=30"})
        )]),
    );
    assert!(refusal("verify", &payload).contains("vm 101"));
}

#[test]
fn a_cd_on_shared_storage_is_emptied_in_one_put_that_needs_cdrom_only() {
    let out = plan(&with_guest_101(json!({"ide2": SHARED_CD})));
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "nodes/n1/qemu/101/config", "body": {"ide2": "none,media=cdrom", "digest": DIGEST}}])
    );
    assert_eq!(out["needed"], json!([["VM.Config.CDROM", "/vms/101"]]));
    assert_eq!(
        out["report"],
        json!([{
            "target": "vm 101 web",
            "before": {"onboot": 1, "startup": "order=2,up=30", "cd": {"ide2": "iso-share:iso/x.iso"}},
            "after": {"onboot": 1, "startup": "order=2,up=30", "cd": {"ide2": "none"}},
        }])
    );
}

#[test]
fn a_config_changed_after_the_dry_run_needs_a_new_dry_run() {
    let cfg = |digest: &str| with_guest_101(json!({"ide2": SHARED_CD, "digest": digest}));
    let real = with(cfg("bbb"), "check_mode", json!(false));
    let confirm = plan(&cfg(DIGEST))["sha256"].clone();
    assert!(
        refusal("plan", &with(real, "confirm_apply", confirm))
            .contains("confirm_apply does not match")
    );
}

#[test]
fn a_config_read_without_a_digest_is_refused_when_it_needs_a_write() {
    let mut missing = with_guest_101(json!({"ide2": SHARED_CD}));
    let cfg = &mut missing["vm_configs"][0]["json"]["data"];
    cfg.as_object_mut().expect("config").remove("digest");
    // Proxmox may skip its check for an empty digest, so an empty one protects nothing.
    let empty = with_guest_101(json!({"ide2": SHARED_CD, "digest": ""}));
    for payload in [missing, empty] {
        let refused = refusal("plan", &payload);
        assert!(refused.contains("vm 101 has no digest"), "{refused}");
    }
}

#[test]
fn an_lxc_write_carries_the_digest_too() {
    let entry = json!({"vmid": 102, "name": "cache", "onboot": true, "order": 3});
    let mut payload = with(
        converged(),
        "declaration",
        declaration(json!([entry]), json!({})),
    );
    payload["vm_configs"] = json!([vm_read(102, "n1", "lxc", json!({"onboot": 1}))]);
    let out = plan(&payload);
    assert_eq!(out["operations"][0]["path"], "nodes/n1/lxc/102/config");
    assert_eq!(out["operations"][0]["body"]["digest"], DIGEST);
}

#[test]
fn every_local_storage_type_counts_as_local_and_any_other_as_shared() {
    for (kind, emptied) in [
        ("btrfs", false),
        ("dir", false),
        ("lvm", false),
        ("lvmthin", false),
        ("zfspool", false),
        ("nfs", true),
        ("a-type-of-tomorrow", true),
    ] {
        let payload = with(
            with_guest_101(json!({"ide2": "x:iso/x.iso,media=cdrom"})),
            "storages",
            json!([{"storage": "x", "type": kind}]),
        );
        assert_eq!(paths(&plan(&payload)).len(), usize::from(emptied), "{kind}");
    }
}

#[test]
fn a_cd_or_cloudinit_on_local_storage_and_an_empty_cd_are_left_alone() {
    let out = plan(&with_guest_101(json!({
        "ide2": "local:iso/x.iso,media=cdrom",
        "ide0": "none,media=cdrom",
        "ide1": "cdrom,media=cdrom",
        "ide3": "vm-lvm:vm-101-cloudinit,media=cdrom,size=4M",
    })));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(out["cloudinit_on_shared"], json!([]));
}

#[test]
fn a_dir_storage_marked_shared_counts_as_shared() {
    let out = plan(&with_guest_101(
        json!({"ide2": "nas:iso/n.iso,media=cdrom"}),
    ));
    assert_eq!(
        out["operations"][0]["body"],
        json!({"ide2": "none,media=cdrom", "digest": DIGEST})
    );
}

#[test]
fn a_cloudinit_drive_on_shared_storage_is_listed_and_never_emptied() {
    let out = plan(&with_guest_101(
        // The second form is how a directory storage names the drive.
        json!({"ide0": "nas:101/vm-101-cloudinit.qcow2,media=cdrom",
               "ide2": "iso-share:vm-101-cloudinit,media=cdrom,size=4M"}),
    ));
    assert_eq!(out["operations"], json!([]));
    assert_eq!(
        out["cloudinit_on_shared"],
        json!([{"vmid": 101, "drive": "ide0", "volume": "nas:101/vm-101-cloudinit.qcow2"},
               {"vmid": 101, "drive": "ide2", "volume": "iso-share:vm-101-cloudinit"}])
    );
}

#[test]
fn an_ordinary_image_named_cloudinit_iso_is_emptied_like_any_cd() {
    let out = plan(&with_guest_101(
        json!({"ide2": "iso-share:iso/cloudinit.iso,media=cdrom"}),
    ));
    assert_eq!(out["cloudinit_on_shared"], json!([]));
    assert_eq!(out["operations"][0]["body"]["ide2"], "none,media=cdrom");
}

#[test]
fn a_cd_whose_text_does_not_start_with_the_volume_is_refused_naming_the_guest_and_slot() {
    let refused = refusal(
        "plan",
        &with_guest_101(json!({"ide2": "media=cdrom,file=iso-share:iso/x.iso"})),
    );
    assert!(refused.contains("vm 101 drive ide2"), "{refused}");
}

#[test]
fn a_cd_on_an_unlisted_storage_or_a_bare_path_is_refused_naming_the_guest_and_slot() {
    let unlisted = refusal(
        "plan",
        &with_guest_101(json!({"ide2": "ghost:iso/x.iso,media=cdrom"})),
    );
    assert!(unlisted.contains("vm 101 drive ide2"), "{unlisted}");
    assert!(unlisted.contains("Datastore.Audit"), "{unlisted}");
    let bare = refusal(
        "plan",
        &with_guest_101(json!({"sata0": "/var/lib/x.iso,media=cdrom"})),
    );
    assert!(bare.contains("vm 101 drive sata0"), "{bare}");
}

#[test]
fn a_guest_that_does_not_start_at_boot_keeps_its_shared_cd() {
    let payload = with(
        with(
            converged(),
            "declaration",
            declaration(
                json!([{"vmid": 101, "name": "web", "onboot": false}]),
                json!({"n1": 30}),
            ),
        ),
        "vm_configs",
        json!([vm_read(
            101,
            "n1",
            "qemu",
            json!({"onboot": 0, "ide2": SHARED_CD})
        )]),
    );
    assert_eq!(plan(&payload)["operations"], json!([]));
}

#[test]
fn verify_refuses_naming_a_guest_whose_shared_cd_is_still_attached() {
    let payload = with_guest_101(json!({"ide2": SHARED_CD}));
    assert!(refusal("verify", &payload).contains("vm 101"));
}

#[test]
fn a_startup_change_and_a_cd_empty_make_one_put_that_needs_sys_modify_options_and_cdrom() {
    let payload = with(
        with_guest_101(json!({"ide2": SHARED_CD, "startup": "order=9"})),
        "declaration",
        declaration(
            json!([{"vmid": 101, "name": "web", "onboot": true, "order": 3, "up": 30}]),
            json!({"n1": 30}),
        ),
    );
    let out = plan(&payload);
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "nodes/n1/qemu/101/config",
                "body": {"startup": "order=3,up=30", "ide2": "none,media=cdrom", "digest": DIGEST}}])
    );
    assert_eq!(
        out["needed"],
        json!([
            ["Sys.Modify", "/"],
            ["VM.Config.Options", "/vms/101"],
            ["VM.Config.CDROM", "/vms/101"]
        ])
    );
}

#[test]
fn a_disk_is_untouched_and_a_sata_cd_with_a_file_prefix_is_emptied() {
    let out = plan(&with_guest_101(json!({
        "scsi0": "iso-share:vm-101-disk-0,size=32G",
        "sata1": "file=iso-share:iso/y.iso,media=cdrom",
    })));
    assert_eq!(
        out["operations"],
        json!([{"method": "PUT", "path": "nodes/n1/qemu/101/config", "body": {"sata1": "none,media=cdrom", "digest": DIGEST}}])
    );
}

/// Both programs read the same drive lines, so they must agree on what a cloud-init drive is.
#[test]
fn the_node_removal_uses_the_same_pattern_for_a_cloud_init_drive() {
    let source = text::read(HELPER);
    let line = source.lines().find(|l| l.starts_with("CLOUDINIT = "));
    text::assert_text(
        "platform/playbooks/files/remove_proxmox_nodes.py",
        line.expect("vm_boot.py sets CLOUDINIT"),
    );
}
