//! The Windows branch of apply-firewall.yml (`tasks/apply-firewall-windows.yml`) converges, refuses
//! what it cannot do, and keeps the SSH path open (playbook tier of the firewall group).
//!
//! The real play's vars and the task file are lifted into a play with `gather_facts: false` and
//! `become: false`. The Windows modules are stubs: Python modules written by this test under
//! `<dir>/collections/ansible_collections/ansible/windows/plugins/modules/`, which shadow the
//! installed `ansible.windows`. Each host keeps its firewall in one JSON file (`WFW_STATE`, set by
//! the play's `environment`), and every call appends one JSON line (module, args, check_mode,
//! changed) to `WFW_LOG`. The stubs refuse any argument the real module does not take. A second
//! play on localhost writes each host's `_fw_verdict` to `verdicts/<host>.json`, so the verdict is
//! read the way the real play produces it. The playbook's own last play, which records the
//! fw-harden step result, then judges those verdicts. The gate in apply-firewall.yml is proven by
//! `apply_firewall_windows.rs`, not here.

use std::fs;

use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Map, Value, json};
use tempfile::TempDir;

const PLAY: &str = "platform/playbooks/apply-firewall.yml";
const TASKS: &str = "platform/playbooks/tasks/apply-firewall-windows.yml";
const SSH: &str = "192.0.2.0/24";
const CONN: &str = "192.0.2.5 50000 198.51.100.9 22";
const TEMPLATE: &str = "OpenSSH Server (sshd)";
const MODULES: [&str; 5] = [
    "win_firewall_rule",
    "win_firewall_rule_info",
    "win_firewall",
    "win_powershell",
    "win_ping",
];

/// The stub module. `__MODULE__` and `__SPEC__` are filled in per module name.
const STUB: &str = r##"
import copy
import ipaddress
import json
import os

from ansible.module_utils.basic import AnsibleModule

MODULE = "__MODULE__"
SPEC = __SPEC__
PROFILE_BIT = {"domain": 1, "private": 2, "public": 4}
DIRECTION = {"in": 1, "out": 2}
ACTION = {"block": 0, "allow": 1}
PROTOCOL = {"tcp": 6, "udp": 17, "any": 256}
WRITERS = ("win_firewall_rule", "win_firewall")


def as_list(value):
    return value if isinstance(value, list) else [value]


def port(value):
    text = str(value).strip()
    return "*" if text.lower() in ("any", "*", "") else text


def address(value):
    text = str(value).strip()
    if text.lower() in ("any", "*", ""):
        return "*"
    net = ipaddress.ip_network(text, strict=False)
    if net.version == 4:
        return "%s/%s" % (net.network_address, net.netmask)
    return "%s/%d" % (net.network_address, net.prefixlen)


def stored_fields(args):
    fields = {}
    if "direction" in args:
        fields["direction"] = DIRECTION[args["direction"]]
    if "action" in args:
        fields["action"] = ACTION[args["action"]]
    if "protocol" in args:
        fields["protocol"] = PROTOCOL[str(args["protocol"]).lower()]
    if "localport" in args:
        fields["local_ports"] = port(args["localport"])
    if "remoteport" in args:
        fields["remote_ports"] = port(args["remoteport"])
    if "remoteip" in args:
        fields["remote_addresses"] = address(args["remoteip"])
    if "localip" in args:
        fields["local_addresses"] = address(args["localip"])
    # Kept as given: the tests only ask whether the task file states each restriction.
    for key in ("program", "service", "interfacetypes", "edge", "security"):
        if key in args:
            fields[key] = args[key]
    if "enabled" in args:
        fields["enabled"] = bool(args["enabled"])
    if "profiles" in args:
        bits = sum(PROFILE_BIT[p] for p in as_list(args["profiles"]))
        fields["profiles"] = 0x7FFFFFFF if bits == 7 else bits
    if "description" in args:
        fields["description"] = str(args["description"])
    if "group" in args:
        fields["group"] = str(args["group"])
    return fields


def find(state, name):
    for rule in state["rules"]:
        if rule["name"].casefold() == str(name).casefold():
            return rule
    return None


def run_rule(state, args):
    name = str(args["name"])
    rule = find(state, name)
    if args.get("state", "present") == "absent":
        if rule is None:
            return False
        state["rules"].remove(rule)
        return True
    fields = stored_fields(args)
    if rule is None:
        rule = {"name": name, "description": "", "enabled": False, "direction": 1,
                "action": 1, "protocol": 256, "local_ports": "*", "remote_ports": "*",
                "local_addresses": "*", "remote_addresses": "*", "profiles": 0,
                "group": "", "application_name": ""}
        rule.update(fields)
        if state.get("stores_other_addresses"):  # a host that does not hold the rule as written
            rule["remote_addresses"] = "198.51.100.200/255.255.255.255"
        state["rules"].append(rule)
        return True
    changed = any(rule.get(key) != value for key, value in fields.items())
    rule.update(fields)
    return changed


def main():
    module = AnsibleModule(
        argument_spec=dict((k, dict(type="raw")) for k in SPEC),
        supports_check_mode=True,
    )
    args = dict((k, v) for k, v in module.params.items() if v is not None)
    state_path = os.environ["WFW_STATE"]
    log_path = os.environ["WFW_LOG"]
    with open(state_path) as handle:
        state = json.load(handle)
    writes = copy.deepcopy(state)
    changed = False
    extra = {}
    if MODULE == "win_firewall_rule":
        changed = run_rule(writes, args)
    elif MODULE == "win_firewall_rule_info":
        wanted = str(args["name"]).casefold() if "name" in args else None
        extra["rules"] = [r for r in state["rules"]
                          if wanted is None or r["name"].casefold() == wanted]
    elif MODULE == "win_firewall":
        profiles = as_list(args.get("profiles") or ["domain", "private", "public"])
        enabled = args.get("state", "enabled") == "enabled"
        for p in profiles:
            cur = writes["firewall"][p]
            wanted = {"enabled": enabled}
            if "inbound_action" in args:
                wanted["inbound"] = args["inbound_action"]
            if "outbound_action" in args:
                wanted["outbound"] = args["outbound_action"]
            for key, value in wanted.items():
                if cur.get(key) != value:
                    cur[key] = value
                    changed = True
        extra["profiles"] = dict((p, {"enabled": enabled}) for p in profiles)
    elif MODULE == "win_powershell":
        if not module.check_mode:
            extra["result"] = {"connection": state.get("connection", "")}

    if changed and not module.check_mode and MODULE in WRITERS:
        with open(state_path, "w") as handle:
            json.dump(writes, handle, indent=1, sort_keys=True)

    entry = {"module": MODULE, "args": args, "check_mode": module.check_mode, "changed": changed}
    with open(log_path, "a") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")

    if MODULE == "win_ping":
        fails_after = state.get("ping_fails_after")
        with open(log_path) as handle:
            logged = [json.loads(line) for line in handle if line.strip()]
        done = [e for e in logged
                if e["module"] in WRITERS and not e["check_mode"] and e["changed"]]
        if fails_after is not None and len(done) >= fails_after:
            module.fail_json(msg="ping failed after %d writes" % len(done))
        module.exit_json(changed=False, ping=args.get("data", "pong"))
    module.exit_json(changed=changed, **extra)


main()
"##;

fn spec_for(module: &str) -> Vec<&'static str> {
    match module {
        "win_firewall_rule" => vec![
            "name",
            "description",
            "direction",
            "action",
            "program",
            "group",
            "service",
            "enabled",
            "profiles",
            "localip",
            "remoteip",
            "localport",
            "remoteport",
            "protocol",
            "interfacetypes",
            "edge",
            "security",
            "icmp_type_code",
            "state",
        ],
        "win_firewall_rule_info" => vec!["name", "group"],
        "win_firewall" => vec!["profiles", "state", "inbound_action", "outbound_action"],
        "win_powershell" => vec![
            "script",
            "parameters",
            "error_action",
            "depth",
            "executable",
            "arguments",
            "chdir",
            "creates",
            "removes",
            "path",
            "remote_src",
            "sensitive_parameters",
        ],
        "win_ping" => vec!["data"],
        other => panic!("no stub spec for {other}"),
    }
}

fn write_stub_collection(dir: &std::path::Path) {
    let modules = dir.join("collections/ansible_collections/ansible/windows/plugins/modules");
    fs::create_dir_all(&modules).expect("stub collection dir");
    for module in MODULES {
        let spec = serde_json::to_string(&spec_for(module)).expect("spec json");
        let body = STUB
            .replace("__MODULE__", module)
            .replace("__SPEC__", &spec);
        fs::write(modules.join(format!("{module}.py")), body).expect("stub module");
    }
}

fn tag(family: &str, port_proto: &str, peer: &str) -> String {
    format!("agent-cloud:{family}:{port_proto}:{peer}")
}

fn declared_ssh() -> String {
    tag("in", "22/tcp", SSH)
}

fn declared_deny() -> String {
    tag("out-deny", "443/tcp", "198.51.100.10")
}

fn stale_denial_name() -> String {
    tag("out-deny", "443/tcp", "198.51.100.99")
}

fn stale_ssh_name() -> String {
    tag("in", "22/tcp", "198.51.100.5")
}

fn fw_profile() -> Value {
    json!({"enabled": true, "inbound": "allow", "outbound": "allow"})
}

/// One rule in the shape win_firewall_rule_info reports it (the shape ufw_windows_state reads).
fn stored(
    name: &str,
    direction: i64,
    action: i64,
    protocol: i64,
    local: &str,
    remote_port: &str,
    remote_addr: &str,
) -> Value {
    json!({
        "name": name, "description": "", "enabled": true, "direction": direction,
        "action": action, "protocol": protocol, "local_ports": local,
        "remote_ports": remote_port, "local_addresses": "*", "remote_addresses": remote_addr,
        "profiles": 0x7FFF_FFFF, "group": "", "application_name": "",
    })
}

fn template_rule() -> Value {
    stored(TEMPLATE, 1, 1, 6, "22", "*", "*")
}

fn stale_denial() -> Value {
    stored(
        &stale_denial_name(),
        2,
        0,
        6,
        "*",
        "443",
        "198.51.100.99/255.255.255.255",
    )
}

fn stale_ssh() -> Value {
    stored(
        &stale_ssh_name(),
        1,
        1,
        6,
        "22",
        "*",
        "198.51.100.5/255.255.255.255",
    )
}

fn stock_rdp() -> Value {
    stored("Stock RDP helper", 1, 1, 6, "3389", "*", "*")
}

fn state_with(rules: Vec<Value>) -> Value {
    json!({
        "rules": rules,
        "firewall": {"domain": fw_profile(), "private": fw_profile(), "public": fw_profile()},
        "connection": CONN,
    })
}

fn template_state() -> Value {
    state_with(vec![template_rule()])
}

fn declared_denial() -> Value {
    json!([{"to": "198.51.100.10", "port": 443}])
}

/// One host of a run: its initial stub state, and its inventory vars over the defaults.
struct Host {
    vars: Vec<(String, Value)>,
    state: Value,
}

impl Host {
    fn new(state: Value) -> Self {
        Self {
            vars: Vec::new(),
            state,
        }
    }

    fn var(mut self, key: &str, value: Value) -> Self {
        self.vars.push((key.to_string(), value));
        self
    }

    fn connection(mut self, conn: &str) -> Self {
        self.state["connection"] = json!(conn);
        self
    }

    fn stores_other_addresses(mut self) -> Self {
        self.state["stores_other_addresses"] = json!(true);
        self
    }

    fn ping_fails_after(mut self, n: u64) -> Self {
        self.state["ping_fails_after"] = json!(n);
        self
    }
}

struct Run {
    dir: TempDir,
    text: String,
}

impl Run {
    fn state(&self, host: &str) -> Value {
        let path = self.dir.path().join("state").join(format!("{host}.json"));
        serde_json::from_str(&fs::read_to_string(path).expect("host state file"))
            .expect("state json")
    }

    fn log(&self, host: &str) -> Vec<Value> {
        let path = self.dir.path().join("log").join(format!("{host}.jsonl"));
        fs::read_to_string(path)
            .unwrap_or_default()
            .lines()
            .map(|line| serde_json::from_str(line).expect("log json"))
            .collect()
    }

    fn verdict(&self, host: &str) -> Value {
        let path = self
            .dir
            .path()
            .join("verdicts")
            .join(format!("{host}.json"));
        serde_json::from_str(&fs::read_to_string(path).unwrap_or_else(|_| "{}".into()))
            .expect("verdict json")
    }

    /// True when the playbook's own last play recorded the fw-harden step with this status.
    fn recorded(&self, status: &str) -> bool {
        self.text.contains(&format!("\"status\": \"{status}\""))
    }

    /// The fatal message of one host: from its `fatal:` line to the next host, task, play or recap.
    fn fatal(&self, host: &str) -> String {
        let marker = format!("fatal: [{host}]");
        let Some(at) = self.text.find(&marker) else {
            return String::new();
        };
        let rest = &self.text[at + marker.len()..];
        ["\nfatal: [", "\nTASK [", "\nPLAY ", "PLAY RECAP"]
            .iter()
            .filter_map(|end| rest.find(end))
            .min()
            .map_or(rest, |end| &rest[..end])
            .to_string()
    }
}

/// Runs the lifted play over `hosts`. Each host's stub state starts as its `state`.
fn run(hosts: &[(&str, Host)], check: bool) -> Run {
    let dir = TempDir::new().expect("tempdir");
    let d = dir.path();
    for sub in ["state", "log", "verdicts"] {
        fs::create_dir_all(d.join(sub)).expect("run subdir");
    }
    write_stub_collection(d);

    let mut plays = playbook::plays(PLAY);
    let mut record = plays.pop().expect("the record play");
    let play = plays.remove(0);
    record["vars"]["target_service"] = json!("targets");
    let record: Value = serde_json::from_str(
        &record.to_string().replace(
            "tasks/emit-step-result.yml",
            &repo::path("platform/playbooks/tasks/emit-step-result.yml")
                .display()
                .to_string(),
        ),
    )
    .expect("record play json");
    let mut targets = Map::new();
    for (name, host) in hosts {
        let state_file = d.join("state").join(format!("{name}.json"));
        fs::write(&state_file, host.state.to_string()).expect("host state file");
        let mut vars = Map::new();
        vars.insert("ansible_connection".into(), json!("local"));
        vars.insert("firewall_ssh_cidrs".into(), json!([SSH]));
        vars.insert("firewall_deny_egress".into(), json!([]));
        vars.insert("wfw_state".into(), json!(state_file.display().to_string()));
        vars.insert(
            "wfw_log".into(),
            json!(
                d.join("log")
                    .join(format!("{name}.jsonl"))
                    .display()
                    .to_string()
            ),
        );
        for (key, value) in &host.vars {
            vars.insert(key.clone(), value.clone());
        }
        targets.insert((*name).to_string(), Value::Object(vars));
    }
    let inv = playbook::write(
        d,
        "inv.json",
        &json!({"all": {"children": {"targets": {"hosts": targets}}}}),
    );

    let tasks_file = repo::path(TASKS).display().to_string();
    let verdict_dest = format!("{}/verdicts/{{{{ item }}}}.json", d.display());
    let lifted = json!([
        {
            "hosts": "targets",
            "gather_facts": false,
            "become": false,
            "vars": play["vars"],
            "environment": {"WFW_STATE": "{{ wfw_state }}", "WFW_LOG": "{{ wfw_log }}"},
            "tasks": [{
                "name": "Apply the declared firewall with Windows Defender Firewall",
                "ansible.builtin.include_tasks": tasks_file,
            }],
        },
        {
            "hosts": "localhost",
            "gather_facts": false,
            "tasks": [{
                "name": "Write each host's verdict",
                "ansible.builtin.copy": {
                    "content": "{{ hostvars[item]._fw_verdict | default({}) | to_json }}",
                    "dest": verdict_dest,
                },
                "check_mode": false,
                "loop": "{{ groups['targets'] }}",
            }],
        },
        record,
    ]);
    let play_path = playbook::write(d, "play.json", &lifted);

    let mut cmd = process::ansible_playbook(
        d,
        &inv.display().to_string(),
        &play_path.display().to_string(),
    );
    let mut collections = d.join("collections").display().to_string();
    if let Some(inherited) = std::env::var("ANSIBLE_COLLECTIONS_PATH")
        .ok()
        .filter(|s| !s.is_empty())
    {
        collections = format!("{collections}:{inherited}");
    }
    cmd.env("ANSIBLE_COLLECTIONS_PATH", collections);
    cmd.env("ANSIBLE_SHOW_CUSTOM_STATS", "true");
    if check {
        cmd.arg("--check");
    }
    let out = process::run(&mut cmd);
    let text = process::output_text(&out);
    assert!(
        text.contains("PLAY RECAP"),
        "ansible-playbook did not reach its recap\n{text}"
    );
    Run { dir, text }
}

/// The write calls in order, one word each, with consecutive repeats collapsed. Check-mode calls
/// (the plan and the read-back) and the probe and listing calls are left out.
fn write_order(log: &[Value]) -> Vec<&'static str> {
    let mut order: Vec<&'static str> = Vec::new();
    for entry in log {
        if entry["check_mode"] == json!(true) {
            continue;
        }
        let args = &entry["args"];
        let word = match entry["module"].as_str().unwrap_or_default() {
            "win_ping" => "ping",
            "win_firewall" => "policy",
            "win_firewall_rule" if args["state"] == json!("absent") => {
                if args["name"] == json!(TEMPLATE) {
                    "template"
                } else {
                    "prune"
                }
            }
            "win_firewall_rule" if args["direction"] == json!("out") => "deny",
            "win_firewall_rule" => "ssh",
            _ => continue,
        };
        if order.last() != Some(&word) {
            order.push(word);
        }
    }
    order
}

/// Every non-check call to a writing module, changed or not.
fn real_writes(log: &[Value]) -> Vec<Value> {
    log.iter()
        .filter(|e| e["check_mode"] == json!(false))
        .filter(|e| {
            matches!(
                e["module"].as_str(),
                Some("win_firewall_rule" | "win_firewall")
            )
        })
        .cloned()
        .collect()
}

/// Non-check calls to a writing module that reported a change.
fn changed_writes(log: &[Value]) -> Vec<Value> {
    real_writes(log)
        .into_iter()
        .filter(|e| e["changed"] == json!(true))
        .collect()
}

fn rule_names(state: &Value) -> Vec<String> {
    state["rules"]
        .as_array()
        .expect("rules")
        .iter()
        .map(|r| r["name"].as_str().expect("name").to_string())
        .collect()
}

fn errors_of(verdict: &Value) -> Vec<String> {
    verdict["errors"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|e| e.as_str().unwrap_or_default().to_string())
                .collect()
        })
        .unwrap_or_default()
}

/// Every case that can share one converge run runs in this one ansible-playbook. Failures are
/// labelled and collected, so one run reports every case and each label names its case.
#[test]
fn shared_run_cases() {
    let hosts: Vec<(&str, Host)> = vec![
        // a: converge from the template state, with a stale denial and a stock rule
        (
            "converge",
            Host::new(state_with(vec![
                template_rule(),
                stale_denial(),
                stock_rdp(),
            ]))
            .var("firewall_deny_egress", declared_denial()),
        ),
        // c: no denial declared, so no outbound rule
        ("empty", Host::new(template_state())),
        // d: a denial equal to the SSH CIDR, and one broader than it with broad and a reason
        (
            "equal",
            Host::new(template_state())
                .var("firewall_deny_egress", json!([{"to": SSH, "port": 443}])),
        ),
        (
            "broad",
            Host::new(template_state())
                .var("firewall_ssh_cidrs", json!(["192.0.2.0/25"]))
                .var(
                    "firewall_deny_egress",
                    json!([{"to": SSH, "port": 443, "broad": true, "reason": "test"}]),
                ),
        ),
        // e: each refused input alone, and firewall_upstream_source alone, which is accepted
        (
            "refuse-egress",
            Host::new(template_state()).var("firewall_allow_egress", json!(["198.51.100.20"])),
        ),
        (
            "refuse-mode",
            Host::new(template_state()).var("firewall_egress_mode", json!("enforce")),
        ),
        (
            "refuse-mode-typo",
            Host::new(template_state()).var("firewall_egress_mode", json!("Enforce")),
        ),
        (
            "refuse-groups",
            Host::new(template_state()).var("firewall_allow_groups", json!(["ops"])),
        ),
        (
            "refuse-rules",
            Host::new(template_state()).var(
                "firewall_allow_rules",
                json!([{"to": "198.51.100.21", "port": 80}]),
            ),
        ),
        (
            "refuse-route",
            Host::new(template_state())
                .var("firewall_route_rules", json!([{"to": "198.51.100.22"}])),
        ),
        (
            "refuse-detect",
            Host::new(template_state()).var("firewall_detect_ports", json!(true)),
        ),
        (
            "upstream-only",
            Host::new(template_state()).var("firewall_upstream_source", json!("198.51.100.30")),
        ),
        // f: the SSH source outside the CIDRs, and an empty source
        (
            "source-outside",
            Host::new(template_state()).connection("198.51.100.7 50000 198.51.100.9 22"),
        ),
        ("source-empty", Host::new(template_state()).connection("")),
        // g: ping fails after the SSH adds, so the template rule must survive
        (
            "ping-fails",
            Host::new(template_state()).ping_fails_after(1),
        ),
        // p: Windows stores another address than the one given, so the read-back must stop the run
        (
            "stored-differently",
            Host::new(template_state()).stores_other_addresses(),
        ),
        // j: a stale SSH tag with no firewall_controller_cidr is refused; with it, it is pruned
        (
            "stale-no-controller",
            Host::new(state_with(vec![template_rule(), stale_ssh()])),
        ),
        (
            "stale-controller",
            Host::new(state_with(vec![template_rule(), stale_ssh()]))
                .var("firewall_controller_cidr", json!(SSH)),
        ),
        // k: no SSH CIDR at all
        (
            "no-cidrs",
            Host::new(template_state()).var("firewall_ssh_cidrs", json!([])),
        ),
        // k: a declared orchestrator source outside the SSH CIDRs
        (
            "controller-outside",
            Host::new(template_state()).var("firewall_controller_cidr", json!("198.51.100.0/24")),
        ),
        // m: a range Windows would read as a keyword, beside one that covers this run's source
        (
            "keyword-cidr",
            Host::new(template_state()).var("firewall_ssh_cidrs", json!([SSH, "Internet"])),
        ),
        // o: one whole address family, as an SSH range and as a denial; `any` would be both families
        (
            "one-family-ssh",
            Host::new(template_state()).var("firewall_ssh_cidrs", json!([SSH, "0.0.0.0/0"])),
        ),
        (
            "zone-text",
            Host::new(template_state())
                .var("firewall_ssh_cidrs", json!([SSH, "fe80::1%1,Internet,::1"])),
        ),
        (
            "one-family-host-bits",
            Host::new(template_state()).var("firewall_ssh_cidrs", json!([SSH, "2001:db8::1/0"])),
        ),
        (
            "one-family-denial",
            Host::new(template_state()).var(
                "firewall_deny_egress",
                json!([{"to": "::/0", "broad": true, "reason": "test"}]),
            ),
        ),
    ];
    let r = run(&hosts, false);
    let mut failures: Vec<String> = Vec::new();
    let mut check = |label: &str, ok: bool, detail: String| {
        if !ok {
            failures.push(format!("{label}: {detail}"));
        }
    };

    // a: the final rules are the declared tags and the stock rule, in name order
    let a_state = r.state("converge");
    let a_log = r.log("converge");
    let a_verdict = r.verdict("converge");
    let mut got = rule_names(&a_state);
    got.sort();
    let want = vec![
        "Stock RDP helper".to_string(),
        declared_ssh(),
        declared_deny(),
    ];
    check("a rules", got == want, format!("{got:?}"));
    check(
        "a order",
        write_order(&a_log) == ["ssh", "deny", "ping", "template", "policy", "prune", "ping"],
        format!("{:?}", write_order(&a_log)),
    );
    check(
        "a verdict",
        errors_of(&a_verdict).is_empty() && a_verdict["active"] == json!(true),
        format!("{a_verdict}"),
    );
    check(
        "a fatal",
        r.fatal("converge").is_empty(),
        r.fatal("converge"),
    );

    check("c fatal", r.fatal("empty").is_empty(), r.fatal("empty"));

    // c, e: accepted means the branch ran, not that it was skipped; no denial, so one inbound rule only
    for host in ["empty", "upstream-only"] {
        check(
            &format!("{host} applied"),
            r.verdict(host)["active"] == json!(true)
                && rule_names(&r.state(host)) == [declared_ssh()]
                && r.state(host)["rules"][0]["direction"] == json!(1),
            format!("{} {}", r.verdict(host), r.state(host)),
        );
    }

    // d, e, f, j, k, m, o: each refusal names its own reason, and nothing is written
    for (host, reason) in [
        ("equal", "contains or equals the SSH CIDR"),
        ("broad", "contains or equals the SSH CIDR"),
        ("refuse-egress", "firewall_allow_egress"),
        ("refuse-mode", "firewall_egress_mode: enforce"),
        ("refuse-mode-typo", "firewall_egress_mode: Enforce"),
        ("refuse-groups", "firewall_allow_groups"),
        ("refuse-rules", "firewall_allow_rules"),
        ("refuse-route", "firewall_route_rules"),
        ("refuse-detect", "firewall_detect_ports: true"),
        ("source-outside", "does not cover"),
        ("source-empty", "an unknown address"),
        ("stale-no-controller", "declare firewall_controller_cidr"),
        ("no-cidrs", "firewall_ssh_cidrs must list"),
        ("controller-outside", "is not in firewall_ssh_cidrs"),
        ("keyword-cidr", "'Internet' is not an IP address"),
        ("zone-text", "'fe80::1%1,Internet,::1' is not an IP address"),
        (
            "one-family-ssh",
            "'0.0.0.0/0' covers one whole address family",
        ),
        (
            "one-family-host-bits",
            "'2001:db8::1/0' covers one whole address family",
        ),
        (
            "one-family-denial",
            "'::/0' covers one whole address family",
        ),
    ] {
        check(
            &format!("{host} refused"),
            r.fatal(host).contains(reason),
            r.fatal(host),
        );
        check(
            &format!("{host} no write"),
            real_writes(&r.log(host)).is_empty(),
            format!("{:?}", r.log(host)),
        );
    }

    check(
        "e upstream-only accepted",
        r.fatal("upstream-only").is_empty(),
        r.fatal("upstream-only"),
    );
    check(
        "e upstream-only verdict",
        errors_of(&r.verdict("upstream-only")).is_empty(),
        format!("{}", r.verdict("upstream-only")),
    );

    // p: the run stops at the read-back: no ping, and the template rule is still there
    check(
        "p stopped before the ping",
        write_order(&r.log("stored-differently")) == ["ssh"]
            && r.text.contains("failed: [stored-differently]"),
        format!("{:?}", write_order(&r.log("stored-differently"))),
    );
    check(
        "p template kept",
        rule_names(&r.state("stored-differently")).contains(&TEMPLATE.to_string()),
        format!("{:?}", rule_names(&r.state("stored-differently"))),
    );

    // g: a failed ping after the adds keeps the template rule, and removes nothing
    check(
        "g template kept",
        rule_names(&r.state("ping-fails")).contains(&TEMPLATE.to_string()),
        format!("{:?}", rule_names(&r.state("ping-fails"))),
    );
    check(
        "g order",
        write_order(&r.log("ping-fails")) == ["ssh", "ping"],
        format!("{:?}", write_order(&r.log("ping-fails"))),
    );
    check(
        "g fatal",
        r.fatal("ping-fails").contains("ping failed"),
        r.fatal("ping-fails"),
    );

    check(
        "j pruned",
        !rule_names(&r.state("stale-controller")).contains(&stale_ssh_name()),
        format!("{:?}", rule_names(&r.state("stale-controller"))),
    );

    assert!(
        failures.is_empty(),
        "shared-run cases failed:\n{}",
        failures.join("\n")
    );
}

/// b: a second run on the state a converge left behind changes nothing. n: beside it, the same
/// state with each tagged rule narrowed by hand (one program, one local address) is widened back to
/// what is declared, so it cannot pass as converged and lose SSH once the template rule is gone.
#[test]
fn a_second_run_changes_nothing() {
    let first = run(
        &[(
            "converge",
            Host::new(state_with(vec![
                template_rule(),
                stale_denial(),
                stock_rdp(),
            ]))
            .var("firewall_deny_egress", declared_denial()),
        )],
        false,
    );
    let settled = first.state("converge");
    let mut narrowed = settled.clone();
    for rule in narrowed["rules"].as_array_mut().expect("rules") {
        if rule["name"]
            .as_str()
            .expect("name")
            .starts_with("agent-cloud:")
        {
            // stated here, not read from the first run: a restriction in the task file fails this
            assert_eq!(
                json!([
                    rule["local_addresses"],
                    rule["program"],
                    rule["service"],
                    rule["interfacetypes"],
                    rule["edge"],
                    rule["security"]
                ]),
                json!(["*", "any", "any", ["any"], "no", "notrequired"]),
                "a declared rule carries no restriction: {rule}"
            );
            rule["local_addresses"] = json!("198.51.100.9/255.255.255.255");
            for key in ["program", "service", "interfacetypes", "edge", "security"] {
                rule[key] = json!("narrowed");
            }
        }
    }
    assert_ne!(narrowed, settled, "the tagged rules were narrowed");
    let host = |state| Host::new(state).var("firewall_deny_egress", declared_denial());
    let second = run(
        &[
            ("converge", host(settled.clone())),
            ("narrowed", host(narrowed)),
        ],
        false,
    );
    assert_eq!(
        second.state("narrowed"),
        settled,
        "every restriction on a tagged rule is gone\n{}",
        second.text
    );
    assert!(
        second.fatal("converge").is_empty(),
        "second run is clean\n{}",
        second.text
    );
    assert!(
        changed_writes(&second.log("converge")).is_empty(),
        "no non-check write reports changed on the second run: {:?}",
        second.log("converge")
    );
    assert_eq!(
        second.state("converge"),
        settled,
        "the state is equal after the second run"
    );
    assert!(
        second.recorded("pass") && second.fatal("localhost").is_empty(),
        "a converged host records a pass\n{}",
        second.text
    );
}

/// h: check mode from the template state plans every change and writes nothing.
#[test]
fn check_mode_changes_nothing() {
    let seed = state_with(vec![template_rule(), stale_denial()]);
    // Windows matches a rule name in any case, so the removal would take this one too
    let mut shouted = template_rule();
    shouted["name"] = json!(TEMPLATE.to_uppercase());
    let r = run(
        &[
            (
                "planned",
                Host::new(seed.clone()).var("firewall_deny_egress", declared_denial()),
            ),
            ("planned-case", Host::new(state_with(vec![shouted]))),
        ],
        true,
    );
    let other_case = r.verdict("planned-case");
    assert!(
        other_case["skipped"] == json!(false) && errors_of(&other_case).is_empty(),
        "a template rule in another case is planned away, not an error: {other_case}"
    );
    assert!(
        r.fatal("planned").is_empty(),
        "check run is clean\n{}",
        r.text
    );
    assert_eq!(
        r.state("planned"),
        seed,
        "check mode leaves the state unchanged"
    );
    assert!(
        real_writes(&r.log("planned")).is_empty(),
        "check mode makes no non-check write call: {:?}",
        r.log("planned")
    );
    let verdict = r.verdict("planned");
    assert!(
        errors_of(&verdict).is_empty(),
        "check mode reports no errors: {verdict}"
    );
    let would = verdict["would_change"].to_string();
    for name in [
        declared_ssh(),
        declared_deny(),
        TEMPLATE.to_string(),
        stale_denial_name(),
    ] {
        assert!(would.contains(&name), "would_change names {name}: {would}");
    }
    assert!(
        r.recorded("skip") && r.fatal("localhost").is_empty(),
        "a dry run with changes to make records a skip\n{}",
        r.text
    );
}

/// l: an error in the Windows verdict turns the whole run red through the playbook's own last play.
#[test]
fn an_open_ssh_rule_fails_the_recorded_step() {
    let r = run(
        &[(
            "open-ssh",
            Host::new(state_with(vec![
                template_rule(),
                stored("Mystery SSH", 1, 1, 6, "22", "*", "*"),
            ])),
        )],
        false,
    );
    assert!(
        r.recorded("fail"),
        "the step is recorded as fail\n{}",
        r.text
    );
    assert!(
        rule_names(&r.state("open-ssh")).contains(&"Mystery SSH".to_string()),
        "an untagged rule is kept"
    );
    assert!(
        r.fatal("localhost")
            .contains("untagged rules open SSH to every address: Mystery SSH"),
        "the run fails and names the rule\n{}",
        r.text
    );
}
