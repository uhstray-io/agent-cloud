//! The playbook tier of `platform/playbooks/reboot-proxmox-node.yml` (AC-1562).
//!
//! - A declaration refused before any request: a target that is not a node name, a confirm_reboot that is not the
//!   target, a reboot_action outside reboot and clear-noout, and a boot declaration sent as an extra var. An
//!   underscore-prefixed extra var is refused by the guard import the play starts with, which the stub run skips, so
//!   it is run against the real file. The kept-off node list (`proxmox_nodes_kept_off`) is refused the same way when
//!   sent as an extra var, when it is not a list of node names, and when it lists the target.
//! - A reboot refused before any write: Ceph noout already set, an HA guest on the target, another node offline and
//!   not listed in `proxmox_nodes_kept_off` (named), the target answering the API (local: true), a quorum margin too
//!   thin for the reboot (too few nodes online, or the cluster entry of GET /cluster/status not quorate or missing),
//!   Ceph not HEALTH_OK, and a token without Sys.PowerMgmt on the node.
//! - An offline node listed in `proxmox_nodes_kept_off` does not refuse a dry run that keeps the quorum margin.
//! - A noout that still reads set after the clear fails the run.
//! - A dry run (check mode) sends only GET requests and names the declared onboot VMs on the target. Check mode sends
//!   no POST or PUT, for the reboot and for the clear.
//! - A real reboot sets noout, requests the reboot, waits for the node to come back and for the declared VMs to run,
//!   then clears noout: PUT value=1, POST reboot, PUT value=0, in that order.
//! - A reboot request that Proxmox refuses still clears noout. A node that never comes back, or a VM that never runs,
//!   fails the run naming the VM, and noout is cleared. The node's `until` polls again after its first answer.
//! - `reboot_action=clear-noout` sends exactly one PUT value=0 when noout is set, reads it back, and sends nothing
//!   when it is not set.
//! - The API token and its secret never appear in the output of any run (checked in `converge`).
//!
//! The behavioural tests run the play through ansible-playbook on localhost against a fake Proxmox API (`http::Server`).
//! The credentials come from a fake `_pve_data`, and the OpenBao transport and the HTTPS assert are replaced, as the
//! metric server tier does. The stub run proves the Jinja and the requests this play makes, not privilege: the fake API
//! grants whatever a test sets, and the play has no `become` (L-021). Fixtures send no real credential: the token and
//! the secret are sentinels, and the node names are fake.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{forgeries, playbook, process, repo, seed};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/reboot-proxmox-node.yml";
const TOKEN_ID: &str = "t@pve!x";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const TARGET: &str = "pve-node1";
const OTHER: &str = "pve-node2";
/// A third node, so that the healthy cluster keeps a quorum margin with the target down.
const THIRD: &str = "pve-node3";
const NODES: &str = "/api2/json/nodes";
const STATUS: &str = "/api2/json/nodes/pve-node1/status";
const CLUSTER: &str = "/api2/json/cluster/status";
const HA: &str = "/api2/json/cluster/ha/resources";
const GUESTS: &str = "/api2/json/cluster/resources";
const CEPH: &str = "/api2/json/cluster/ceph/status";
const FLAGS: &str = "/api2/json/cluster/ceph/flags";
const NOOUT: &str = "/api2/json/cluster/ceph/flags/noout";
const PERMS: &str = "/api2/json/access/permissions";
/// An uptime far above the seconds since any request in a test: the node has not rebooted.
const UP_LONG: u64 = 999_999_999;

/// The declared boot entries: VM 101 runs on the target and is onboot; VM 102 is not onboot.
fn boot() -> Value {
    json!([
        {"vmid": 101, "name": "app", "onboot": true},
        {"vmid": 102, "name": "db", "onboot": false}
    ])
}

/// The inventory vars of localhost for a run with `target_node`, `confirm_reboot` and `reboot_action`. The wait knobs
/// are small: a poll each second, and at most four attempts for the node and three for the VMs (Ansible makes
/// retries + 1 attempts, and retries are the timeout divided by the poll delay).
fn host_vars(target: &str, confirm: &str, action: &str) -> Value {
    json!({
        "target_node": target,
        "confirm_reboot": confirm,
        "reboot_action": action,
        "reboot_node_poll_delay": 1,
        "reboot_node_up_timeout": 3,
        "reboot_node_vm_timeout": 2,
        "proxmox_vm_boot": boot(),
    })
}

/// A row of GET /nodes.
fn row(node: &str, status: &str, uptime: u64) -> Value {
    json!({"node": node, "status": status, "uptime": uptime})
}

/// GET /nodes with the rows of the target and of OTHER, and THIRD online: three nodes keep the quorum margin.
fn nodes(target: Value, other: Value) -> Value {
    json!({"data": [target, other, row(THIRD, "online", UP_LONG)]})
}

/// The guests of the cluster: VM 101 on the target with `status`, VM 102 on the other node and running.
fn guests(status: &str) -> Value {
    json!({"data": [
        {"vmid": 101, "node": TARGET, "status": status},
        {"vmid": 102, "node": OTHER, "status": "running"}
    ]})
}

fn flags(noout: bool) -> Value {
    json!({"data": [{"name": "noout", "value": noout}]})
}

/// What the fake Proxmox answers for one run.
struct Api {
    /// The rows of GET /nodes. With `nodes_later`, these answer the first two reads (the preflight and one poll).
    nodes: Value,
    /// The rows of GET /nodes after those two reads, when set: the node has rebooted.
    nodes_later: Option<Value>,
    /// The rows of GET /cluster/status.
    cluster: Value,
    /// The rows of GET /cluster/ha/resources.
    ha: Value,
    /// The rows of GET /cluster/resources?type=vm.
    guests: Value,
    /// The data of GET /cluster/ceph/status.
    ceph: Value,
    /// noout before the run (the one flags read before any write), and after the clear (the read-back).
    noout_before: bool,
    noout_after: bool,
    /// The privileges the token holds on / and on the target node.
    root: Value,
    node_perms: Value,
    /// The status of the reboot POST.
    reboot_status: u16,
}

/// A healthy cluster: three nodes online and quorate, the target not local, no HA resource, VM 101 running, Ceph
/// HEALTH_OK, noout unset, and the token holding Sys.Modify on / and Sys.PowerMgmt on the target.
fn healthy() -> Api {
    Api {
        nodes: nodes(
            row(TARGET, "online", UP_LONG),
            row(OTHER, "online", UP_LONG),
        ),
        nodes_later: None,
        cluster: json!({"data": [
            {"type": "cluster", "name": "pve-cluster", "nodes": 3, "quorate": 1},
            {"type": "node", "name": TARGET, "local": false},
            {"type": "node", "name": OTHER, "local": true},
            {"type": "node", "name": THIRD, "local": false}
        ]}),
        ha: json!({"data": []}),
        guests: guests("running"),
        ceph: json!({"data": {"health": {"status": "HEALTH_OK", "checks": {}}}}),
        noout_before: false,
        noout_after: false,
        root: json!({"Sys.Modify": 1}),
        node_perms: json!({"Sys.PowerMgmt": 1}),
        reboot_status: 200,
    }
}

/// A healthy cluster whose target has rebooted: the first two GET /nodes show the long uptime, and every later one
/// shows an uptime of zero.
fn rebooted() -> Api {
    Api {
        nodes_later: Some(nodes(
            row(TARGET, "online", 0),
            row(OTHER, "online", UP_LONG),
        )),
        ..healthy()
    }
}

fn reply(method: &str, path: &str, status: u16, body: Value) -> Mock {
    Mock::given(matchers::method(method))
        .and(matchers::path(path))
        .respond_with(seed::reply(status, &body))
}

/// A GET /access/permissions answer for `path`: the privileges in `privs` under that path's key.
fn perms(path: &str, privs: Value) -> Mock {
    Mock::given(matchers::method("GET"))
        .and(matchers::path(PERMS))
        .and(matchers::query_param("path", path))
        .respond_with(seed::reply(200, &json!({"data": {(path): privs}})))
}

fn mount(server: &Server, api: &Api) {
    match &api.nodes_later {
        Some(later) => {
            server.mount(
                reply("GET", NODES, 200, api.nodes.clone())
                    .up_to_n_times(2)
                    .with_priority(1),
            );
            server.mount(reply("GET", NODES, 200, later.clone()).with_priority(2));
        }
        None => server.mount(reply("GET", NODES, 200, api.nodes.clone())),
    }
    server.mount(
        reply("GET", FLAGS, 200, flags(api.noout_before))
            .up_to_n_times(1)
            .with_priority(1),
    );
    server.mount(reply("GET", FLAGS, 200, flags(api.noout_after)).with_priority(2));
    server.mount(reply("GET", CLUSTER, 200, api.cluster.clone()));
    server.mount(reply("GET", HA, 200, api.ha.clone()));
    server.mount(reply("GET", GUESTS, 200, api.guests.clone()));
    server.mount(reply("GET", CEPH, 200, api.ceph.clone()));
    server.mount(perms("/", api.root.clone()));
    server.mount(perms(&format!("/nodes/{TARGET}"), api.node_perms.clone()));
    server.mount(reply("PUT", NOOUT, 200, json!({"data": null})));
    server.mount(reply(
        "POST",
        STATUS,
        api.reboot_status,
        json!({"data": "UPID"}),
    ));
}

/// Struct of one ansible-playbook run: whether it passed, and its output (stdout then stderr).
struct Run {
    ok: bool,
    out: String,
}

/// Runs the playbook file `playbook` on localhost, in `tmp`. `host_vars` are inventory vars of localhost; `extra` is a
/// JSON object passed as `-e`; `check` adds `--check`.
fn exec(
    tmp: &TempDir,
    playbook: &str,
    host_vars: Value,
    extra: Option<String>,
    check: bool,
) -> Run {
    let mut vars = json!({"ansible_connection": "local"});
    vars.as_object_mut()
        .unwrap()
        .extend(host_vars.as_object().unwrap().clone());
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": vars}}}),
    );
    let mut cmd = process::ansible_playbook(tmp.path(), &inv.display().to_string(), playbook);
    if let Some(extra) = extra {
        cmd.arg("-e").arg(extra);
    }
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    Run {
        ok: output.status.success(),
        out: process::output_text(&output),
    }
}

/// The reboot play with its tasks, for a fake API at `url`: the credentials come from a fake `_pve_data`, and the
/// OpenBao transport and the HTTPS assert are no-ops, so the run reaches the Proxmox requests. The guard import and the
/// reviewed-checkout gate are dropped, as `playbook::plays` drops them.
fn reboot_play(url: &str) -> Value {
    let play = playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the reboot play");
    let mut play = play;
    for task in play["tasks"].as_array_mut().expect("tasks") {
        let name = task["name"].as_str().unwrap_or_default().to_owned();
        match name.as_str() {
            "Read Proxmox API credentials from OpenBao" => {
                *task = json!({"name": name, "ansible.builtin.set_fact": {"_pve_data": {
                    "url": url, "token_id": TOKEN_ID, "api_token": SECRET}}, "no_log": true});
            }
            "Refuse public cleartext OpenBao transport" | "Require Proxmox API over HTTPS" => {
                *task = json!({"name": name, "ansible.builtin.meta": "noop"});
            }
            _ => {}
        }
    }
    play
}

/// One run of the reboot play against `api`, with the inventory vars `vars` and the extra vars `extra`.
fn converge(api: &Api, vars: Value, extra: Option<String>, check: bool) -> (Server, Run) {
    let server = Server::start();
    mount(&server, api);
    let tmp = TempDir::new().unwrap();
    let path = playbook::write(
        tmp.path(),
        "play.json",
        &json!([reboot_play(&server.url())]),
    );
    let out = exec(&tmp, &path.display().to_string(), vars, extra, check);
    seed::assert_never_printed(&out.out, &[("api_token", SECRET), ("token_id", TOKEN_ID)]);
    (server, out)
}

/// Every request as "METHOD path", in arrival order.
fn sent(server: &Server) -> Vec<String> {
    seed::recorded(server)
        .into_iter()
        .map(|(method, path)| format!("{method} {path}"))
        .collect()
}

/// The POST, PUT and DELETE requests, each as "METHOD path form-body", in arrival order.
fn writes(server: &Server) -> Vec<String> {
    server
        .requests()
        .iter()
        .filter(|r| ["POST", "PUT", "DELETE"].contains(&r.method.as_str()))
        .map(|r| {
            let (method, path) = seed::record(r);
            format!("{method} {path} {}", String::from_utf8_lossy(&r.body))
        })
        .collect()
}

/// The expected write sequence of a reboot: noout set, the reboot POST, noout cleared.
fn reboot_writes() -> Vec<String> {
    vec![
        format!("PUT {NOOUT} value=1"),
        format!("POST {STATUS} command=reboot"),
        format!("PUT {NOOUT} value=0"),
    ]
}

/// The number of requests sent as `request` ("METHOD path").
fn count(server: &Server, request: &str) -> usize {
    sent(server)
        .iter()
        .filter(|r| r.as_str() == request)
        .count()
}

/// Refused before any request: the run is red, names the refusal, and the fake API received nothing.
fn refused_before_any_request(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(
        sent(server).is_empty(),
        "requests before the refusal: {:?}",
        sent(server)
    );
}

/// Refused with no write sent: the run is red, names the refusal, and no POST, PUT or DELETE was sent.
fn refused_before_any_write(server: &Server, out: &Run, part: &str) {
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains(part), "missing {part:?}: {}", out.out);
    assert!(writes(server).is_empty(), "{:?}", writes(server));
}

#[test]
fn a_dry_run_sends_only_gets_and_names_the_expected_vms() {
    // Act
    let (server, out) = converge(&healthy(), host_vars(TARGET, TARGET, "reboot"), None, true);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(
        sent(&server).iter().all(|r| r.starts_with("GET ")),
        "{:?}",
        sent(&server)
    );
    assert!(out.out.contains("Would reboot pve-node1"), "{}", out.out);
    assert!(out.out.contains("app"), "{}", out.out);
    assert!(out.out.contains("(vmid 101)"), "{}", out.out);
}

#[test]
fn check_mode_sends_no_write_for_the_clear() {
    // Act: the clear, with noout set. The reboot's dry run is a_dry_run_sends_only_gets_and_names_the_expected_vms.
    let mut set = healthy();
    set.noout_before = true;
    let (clear_server, clear) =
        converge(&set, host_vars(TARGET, TARGET, "clear-noout"), None, true);

    // Assert
    assert!(clear.ok, "{}", clear.out);
    assert!(
        clear.out.contains("Would clear Ceph noout"),
        "{}",
        clear.out
    );
    assert!(
        writes(&clear_server).is_empty(),
        "{:?}",
        writes(&clear_server)
    );
}

#[test]
fn a_confirm_reboot_that_is_not_the_target_is_refused_before_any_request() {
    // Act
    let (server, out) = converge(&healthy(), host_vars(TARGET, OTHER, "reboot"), None, false);

    // Assert
    refused_before_any_request(&server, &out, "confirm_reboot must equal target_node");
}

#[test]
fn a_reboot_action_outside_the_enum_is_refused_before_any_request() {
    // Act
    let (server, out) = converge(&healthy(), host_vars(TARGET, TARGET, "bogus"), None, false);

    // Assert
    refused_before_any_request(&server, &out, "reboot_action must be reboot or clear-noout");
}

#[test]
fn a_boot_declaration_sent_as_an_extra_var_is_refused_before_any_request_in_every_spelling() {
    for forgery in forgeries::templated_forgeries("proxmox_vm_boot", boot(), json!([])) {
        // Act
        let dir = TempDir::new().unwrap();
        let (server, out) = converge(
            &healthy(),
            host_vars(TARGET, TARGET, "reboot"),
            Some(forgery.extra_vars(dir.path())),
            false,
        );

        // Assert
        refused_before_any_request(
            &server,
            &out,
            "proxmox_vm_boot is declared in inventory only",
        );
    }
}

#[test]
fn an_underscore_extra_var_is_refused_by_the_guard_import_of_the_real_file() {
    // Arrange: the stub run drops the guard import, so this runs the real file.
    let tmp = TempDir::new().unwrap();
    let extra = json!({"_forged": "1"}).to_string();

    // Act
    let out = exec(
        &tmp,
        &repo::path(PLAYBOOK).display().to_string(),
        host_vars(TARGET, TARGET, "reboot"),
        Some(extra),
        false,
    );

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("_forged"), "{}", out.out);
}

#[test]
fn a_reboot_with_ceph_noout_already_set_is_refused_before_any_write() {
    // Arrange
    let mut api = healthy();
    api.noout_before = true;

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "Ceph noout is already set");
}

#[test]
fn a_reboot_with_an_ha_guest_on_the_target_is_refused_before_any_write() {
    // Arrange: VM 101, on the target, is an HA resource.
    let mut api = healthy();
    api.ha = json!({"data": [{"sid": "vm:101"}]});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "an HA resource runs on node pve-node1");
}

#[test]
fn a_reboot_with_another_node_offline_is_refused_before_any_write() {
    // Arrange
    let mut api = healthy();
    api.nodes = nodes(row(TARGET, "online", UP_LONG), row(OTHER, "offline", 0));

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "node pve-node2 is not online (status offline); a reboot needs every node online or listed in proxmox_nodes_kept_off",
    );
}

#[test]
fn a_reboot_of_the_node_that_answers_the_api_is_refused_before_any_write() {
    // Arrange: the target is the node that serves this API request.
    let mut api = healthy();
    api.cluster = json!({"data": [{"type": "node", "name": TARGET, "local": true}]});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "answers the API");
}

#[test]
fn a_reboot_with_ceph_not_health_ok_is_refused_before_any_write() {
    // Arrange
    let mut api = healthy();
    api.ceph = json!({"data": {"health": {"status": "HEALTH_WARN", "checks": {"OSD_DOWN": {}}}}});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "Ceph health is HEALTH_WARN");
}

#[test]
fn a_reboot_without_sys_powermgmt_on_the_target_is_refused_before_any_write() {
    // Arrange: the token holds Sys.Modify on / but no privilege on the node.
    let mut api = healthy();
    api.node_perms = json!({});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "Sys.PowerMgmt");
}

#[test]
fn a_real_reboot_sets_noout_reboots_the_node_and_clears_noout_after_the_vms_run() {
    // Arrange
    let api = rebooted();

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert_eq!(writes(&server), reboot_writes());
    // The preflight read and one poll see the long uptime; the next poll sees uptime zero and the node is back.
    assert_eq!(
        count(&server, &format!("GET {NODES}")),
        3,
        "{:?}",
        sent(&server)
    );
}

#[test]
fn a_reboot_request_that_proxmox_refuses_still_clears_noout() {
    // Arrange: the POST answers 500.
    let mut api = rebooted();
    api.reboot_status = 500;

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out
            .contains("refused the reboot of pve-node1 (HTTP 500)"),
        "{}",
        out.out
    );
    assert_eq!(writes(&server), reboot_writes());
}

#[test]
fn a_declared_vm_that_never_runs_fails_the_run_naming_it_and_clears_noout() {
    // Arrange: VM 101 stays stopped.
    let mut api = rebooted();
    api.guests = guests("stopped");

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("(vmid): 101"), "{}", out.out);
    assert_eq!(writes(&server), reboot_writes());
}

#[test]
fn a_node_that_never_comes_back_fails_the_run_and_polls_again_before_clearing_noout() {
    // Arrange: the node keeps its long uptime after the reboot request.
    let api = healthy();

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("did not come back online"), "{}", out.out);
    assert_eq!(writes(&server), reboot_writes());
    // Polls after the POST: more than the one the first attempt makes.
    let seen = seed::recorded(&server);
    let post = seen
        .iter()
        .position(|(method, path)| method == "POST" && path == STATUS)
        .expect("the reboot POST");
    let polls = seen[post..]
        .iter()
        .filter(|(method, path)| method == "GET" && path == NODES)
        .count();
    assert!(polls > 1, "{polls} polls after the reboot request");
}

#[test]
fn clear_noout_with_noout_set_sends_one_put_and_reads_it_back() {
    // Arrange
    let mut api = healthy();
    api.noout_before = true;

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "clear-noout"), None, false);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert_eq!(writes(&server), vec![format!("PUT {NOOUT} value=0")]);
    // The read before the write, and the read-back after it.
    assert_eq!(
        count(&server, &format!("GET {FLAGS}")),
        2,
        "{:?}",
        sent(&server)
    );
}

#[test]
fn clear_noout_with_noout_unset_writes_nothing_and_passes() {
    // Act
    let (server, out) = converge(
        &healthy(),
        host_vars(TARGET, TARGET, "clear-noout"),
        None,
        false,
    );

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("nothing written"), "{}", out.out);
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn a_stale_small_uptime_from_the_old_boot_does_not_prove_a_reboot() {
    // Arrange: the node booted two seconds before the run and never reboots. Every GET /nodes keeps answering that
    // uptime, so it soon falls below the seconds since the request; only a reading below the preflight uptime proves
    // a newer boot.
    let mut api = healthy();
    api.nodes = nodes(row(TARGET, "online", 2), row(OTHER, "online", UP_LONG));

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(out.out.contains("did not come back online"), "{}", out.out);
    assert_eq!(writes(&server), reboot_writes());
}

#[test]
fn a_boot_entry_without_a_name_is_reported_by_vmid() {
    // Arrange: the declared onboot VM on the target has no name.
    let mut vars = host_vars(TARGET, TARGET, "reboot");
    vars["proxmox_vm_boot"] = json!([{"vmid": 101, "onboot": true}]);

    // Act
    let (_server, out) = converge(&healthy(), vars, None, true);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("(no name)"), "{}", out.out);
    assert!(out.out.contains("(vmid 101)"), "{}", out.out);
}

#[test]
fn a_target_that_reports_no_uptime_is_refused_before_any_write() {
    // Arrange: GET /nodes lists the target online but without an uptime.
    let mut api = healthy();
    api.nodes = json!({"data": [
        {"node": TARGET, "status": "online"},
        row(OTHER, "online", UP_LONG)
    ]});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(&server, &out, "reports no uptime");
}

#[test]
fn a_noout_that_still_reads_set_after_the_clear_fails_the_run() {
    // Arrange: the reboot succeeds, but the flags read after the clear still show noout set.
    let mut api = rebooted();
    api.noout_after = true;

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    assert!(!out.ok, "{}", out.out);
    assert!(
        out.out.contains("Require noout to read back unset"),
        "{}",
        out.out
    );
    assert_eq!(writes(&server), reboot_writes());
}

#[test]
fn a_boot_declaration_given_as_a_mapping_is_refused_before_any_request() {
    // An empty mapping has no entry for the entry check to refuse, so only the list check stops it (AC-1606).
    for declaration in [
        json!({}),
        json!({"vmid": 101, "name": "app", "onboot": true}),
    ] {
        // Arrange
        let mut vars = host_vars(TARGET, TARGET, "reboot");
        vars["proxmox_vm_boot"] = declaration;

        // Act
        let (server, out) = converge(&healthy(), vars, None, false);

        // Assert
        refused_before_any_request(&server, &out, "proxmox_vm_boot must be a list of mappings");
    }
}

#[test]
fn a_declared_onboot_vm_the_listing_does_not_show_is_refused_before_any_write() {
    // Arrange: the token cannot see VM 101 (no VM.Audit), so the listing holds only VM 102 (AC-1605).
    let mut api = healthy();
    api.guests = json!({"data": [{"vmid": 102, "node": OTHER, "status": "running"}]});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "does not list these declared onboot or HA guests (vmid): 101",
    );
}

#[test]
fn an_ha_guest_the_listing_does_not_show_is_refused_before_any_write() {
    // Arrange: HA resource vm:103 names a guest the token cannot see, so its node is unknown (AC-1605).
    let mut api = healthy();
    api.ha = json!({"data": [{"sid": "vm:103"}]});

    // Act
    let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "does not list these declared onboot or HA guests (vmid): 103",
    );
}

/// Five nodes: the target and three more online, and `pve-node5` offline. Four online of five keeps the margin.
fn five_nodes_one_off() -> Value {
    json!({"data": [
        row(TARGET, "online", UP_LONG),
        row(OTHER, "online", UP_LONG),
        row(THIRD, "online", UP_LONG),
        row("pve-node4", "online", UP_LONG),
        row("pve-node5", "offline", 0)
    ]})
}

#[test]
fn an_offline_node_listed_as_kept_off_does_not_refuse_a_dry_run() {
    // Arrange
    let mut api = healthy();
    api.nodes = five_nodes_one_off();
    let mut vars = host_vars(TARGET, TARGET, "reboot");
    vars["proxmox_nodes_kept_off"] = json!(["pve-node5"]);

    // Act
    let (server, out) = converge(&api, vars, None, true);

    // Assert
    assert!(out.ok, "{}", out.out);
    assert!(out.out.contains("Would reboot pve-node1"), "{}", out.out);
    assert!(writes(&server).is_empty(), "{:?}", writes(&server));
}

#[test]
fn an_offline_node_not_listed_as_kept_off_is_refused_by_name_before_any_write() {
    // Arrange: pve-node5 is offline, and the list names another node.
    let mut api = healthy();
    api.nodes = five_nodes_one_off();
    let mut vars = host_vars(TARGET, TARGET, "reboot");
    vars["proxmox_nodes_kept_off"] = json!(["pve-node4"]);

    // Act
    let (server, out) = converge(&api, vars, None, false);

    // Assert
    refused_before_any_write(
        &server,
        &out,
        "node pve-node5 is not online (status offline); a reboot needs every node online or listed in proxmox_nodes_kept_off",
    );
}

#[test]
fn a_target_listed_as_kept_off_is_refused_before_any_request() {
    // Arrange
    let mut vars = host_vars(TARGET, TARGET, "reboot");
    vars["proxmox_nodes_kept_off"] = json!([TARGET]);

    // Act
    let (server, out) = converge(&healthy(), vars, None, false);

    // Assert
    refused_before_any_request(
        &server,
        &out,
        "the target node pve-node1 is listed in proxmox_nodes_kept_off",
    );
}

#[test]
fn a_kept_off_list_sent_as_an_extra_var_is_refused_before_any_request_in_every_spelling() {
    for forgery in
        forgeries::templated_forgeries("proxmox_nodes_kept_off", json!([THIRD]), json!([]))
    {
        // Act
        let dir = TempDir::new().unwrap();
        let (server, out) = converge(
            &healthy(),
            host_vars(TARGET, TARGET, "reboot"),
            Some(forgery.extra_vars(dir.path())),
            false,
        );

        // Assert
        refused_before_any_request(
            &server,
            &out,
            "proxmox_nodes_kept_off is declared in inventory only",
        );
    }
}

#[test]
fn a_malformed_kept_off_list_is_refused_before_any_request() {
    for (value, part) in [
        (
            json!("pve-node3"),
            "proxmox_nodes_kept_off must be a list of node names",
        ),
        (
            json!(["pve-node3", "bad name"]),
            "proxmox_nodes_kept_off entry 2 must be a node name",
        ),
    ] {
        // Arrange
        let mut vars = host_vars(TARGET, TARGET, "reboot");
        vars["proxmox_nodes_kept_off"] = value;

        // Act
        let (server, out) = converge(&healthy(), vars, None, false);

        // Assert
        refused_before_any_request(&server, &out, part);
    }
}

#[test]
fn a_cluster_not_quorate_or_without_its_cluster_entry_is_refused_before_any_write() {
    let not_quorate = json!({"data": [
        {"type": "cluster", "name": "pve-cluster", "nodes": 3, "quorate": 0},
        {"type": "node", "name": TARGET, "local": false}
    ]});
    let no_entry = json!({"data": [{"type": "node", "name": TARGET, "local": false}]});
    for cluster in [not_quorate, no_entry] {
        // Arrange: three nodes online, so only the quorate reading refuses.
        let mut api = healthy();
        api.cluster = cluster;

        // Act
        let (server, out) = converge(&api, host_vars(TARGET, TARGET, "reboot"), None, false);

        // Assert
        refused_before_any_write(
            &server,
            &out,
            "GET /cluster/status quorate reads false or missing",
        );
    }
}

#[test]
fn too_few_online_nodes_for_the_quorum_margin_are_refused_before_any_write() {
    // Arrange: the last node offline and kept off, so the node check passes and the margin refuses. Two online of
    // three is well short; three online of four sits on the boundary: (3 - 1) * 2 = 4 is not above 4, which pins
    // the strict comparison (a `>=` would let it through).
    let short = json!({"data": [
        row(TARGET, "online", UP_LONG),
        row(OTHER, "online", UP_LONG),
        row(THIRD, "offline", 0)
    ]});
    let boundary = json!({"data": [
        row(TARGET, "online", UP_LONG),
        row(OTHER, "online", UP_LONG),
        row(THIRD, "online", UP_LONG),
        row("pve-node4", "offline", 0)
    ]});
    for (nodes, kept_off, part) in [
        (short, THIRD, "GET /nodes lists 3 nodes with 2 online"),
        (
            boundary,
            "pve-node4",
            "GET /nodes lists 4 nodes with 3 online",
        ),
    ] {
        let mut api = healthy();
        api.nodes = nodes;
        let mut vars = host_vars(TARGET, TARGET, "reboot");
        vars["proxmox_nodes_kept_off"] = json!([kept_off]);

        // Act
        let (server, out) = converge(&api, vars, None, false);

        // Assert
        refused_before_any_write(&server, &out, part);
    }
}
