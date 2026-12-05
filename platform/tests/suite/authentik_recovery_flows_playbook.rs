//! The playbook tier of the recovery and enrollment flows (AC-1126): the blueprint
//! `platform/services/authentik/deployment/blueprints/recovery-enrollment-flows.yaml`, rendered by
//! `ansible.builtin.template` on localhost for one host per case.
//!
//! With `smtp_host` unset, null or an empty string, the identification stage's `recovery_flow` and the default brand's
//! `flow_recovery` render as null. With `smtp_host` set, with `smtp_starttls` true and with it false, both render as
//! `!KeyOf agent-cloud-recovery-flow`. Each render is valid YAML and holds each pointer exactly once. The fixtures use
//! an `example.test` host name.
//!
//! The Phase 3 read-back program of `platform/playbooks/deploy-authentik.yml`, rendered the same way with `smtp_host`
//! set and empty, runs to its end under `python3` against stand-in `authentik` modules that hold no objects: it writes
//! `MAIL_ON` as the Python literal `True` or `False`, prints its eight checks, and exits 3 (a MISS). A rendered line
//! Python cannot run (JSON `true` from `to_json`, the read-back's first form) exits 1 instead, and the test goes red.

use crate::authentik_mail::PLAYBOOK;
use crate::authentik_recovery_flows::{BLUEPRINT, POINTERS, readback_task};
use agent_cloud_tests::yaml::{self, Node};
use agent_cloud_tests::{playbook, process, repo, text};
use serde_json::{Value, json};
use std::time::Duration;
use tempfile::TempDir;

/// Serves every `authentik.*` import as an empty package whose attributes are models with no objects, then runs the
/// program named by `sys.argv[1]`.
const STUB: &str = r#"import importlib.abc, importlib.machinery, sys
class Q:
    def filter(self, *a, **k): return self
    def order_by(self, *a): return self
    def values_list(self, *a, **k): return []
    def first(self): return None
    def exists(self): return False
    def __iter__(self): return iter(())
class F(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] == "authentik":
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec): return None
    def exec_module(self, m): m.__getattr__ = lambda n: type(n, (), {"objects": Q()})
sys.meta_path.insert(0, F())
exec(compile(open(sys.argv[1]).read(), sys.argv[1], "exec"))
"#;

/// (host name, smtp_host, smtp_starttls, mail on).
type Case = (&'static str, Option<Value>, Option<Value>, bool);

fn cases() -> Vec<Case> {
    vec![
        ("off-unset", None, None, false),
        ("off-null", Some(Value::Null), None, false),
        ("off-empty", Some(json!("")), None, false),
        (
            "on-starttls-true",
            Some(json!("smtp.example.test")),
            Some(json!(true)),
            true,
        ),
        (
            "on-starttls-false",
            Some(json!("smtp.example.test")),
            Some(json!(false)),
            true,
        ),
    ]
}

/// Every value under `key` in the attrs of the rendered entries.
fn pointer_values(entries: &[Node], key: &str) -> Vec<Node> {
    entries
        .iter()
        .filter_map(|e| e.get("attrs")?.get(key).cloned())
        .collect()
}

#[test]
fn the_reset_pointers_render_only_while_smtp_host_is_set() {
    let tmp = TempDir::new().expect("a temp dir");
    let mut hosts = serde_json::Map::new();
    for (name, host, tls, _) in cases() {
        let mut vars = json!({});
        if let Some(host) = host {
            vars["smtp_host"] = host;
        }
        if let Some(tls) = tls {
            vars["smtp_starttls"] = tls;
        }
        hosts.insert(name.to_owned(), vars);
    }
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"vars": {"ansible_connection": "local"}, "hosts": hosts}}),
    );
    let dir = tmp.path().display().to_string();
    let play = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "tasks": [{"name": "Render the blueprint", "ansible.builtin.template": {
            "src": repo::path(BLUEPRINT).display().to_string(),
            "dest": format!("{dir}/{{{{ inventory_hostname }}}}.yaml"),
            "mode": "0600",
        }}],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let output = process::run(&mut process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    ));
    assert!(output.status.success(), "{}", process::output_text(&output));

    for (name, _, _, on) in cases() {
        let render = std::fs::read_to_string(tmp.path().join(format!("{name}.yaml")))
            .unwrap_or_else(|e| panic!("{name}: {e}"));
        let docs = yaml::parse(&render, name);
        let entries = docs[0]
            .get("entries")
            .and_then(Node::as_seq)
            .unwrap_or_else(|| panic!("{name}: no entries"));
        // The suite loader drops the `!KeyOf` tag, so the tag is checked in the text as well.
        let want = if on {
            Node::Str("agent-cloud-recovery-flow".into())
        } else {
            Node::Null
        };
        for key in POINTERS {
            assert_eq!(
                pointer_values(entries, key),
                vec![want.clone()],
                "{name}: {key}"
            );
            let keyof = format!("{key}: !KeyOf agent-cloud-recovery-flow");
            assert_eq!(
                render.lines().filter(|l| l.trim() == keyof).count(),
                usize::from(on),
                "{name}: `{keyof}`"
            );
        }
    }
}

#[test]
fn the_rendered_readback_runs_under_python_and_exits_3_on_a_miss() {
    let tmp = TempDir::new().expect("a temp dir");
    let doc = yaml::parse(&text::read(PLAYBOOK), PLAYBOOK);
    let program = readback_task(&doc)
        .and_then(|t| t.get("ansible.builtin.command")?.get("stdin")?.as_str())
        .expect("the read-back task's stdin");
    let src = tmp.path().join("readback.py.j2");
    std::fs::write(&src, program).expect("write the read-back template");
    let stub = tmp.path().join("stub.py");
    std::fs::write(&stub, STUB).expect("write the stub");
    // (host name, smtp_host, the rendered MAIL_ON line).
    let cases = [
        ("mail-on", "smtp.example.test", "MAIL_ON = True"),
        ("mail-off", "", "MAIL_ON = False"),
    ];
    let hosts: serde_json::Map<String, Value> = cases
        .iter()
        .map(|(name, host, _)| ((*name).to_owned(), json!({"smtp_host": host})))
        .collect();
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"vars": {"ansible_connection": "local"}, "hosts": hosts}}),
    );
    let dir = tmp.path().display().to_string();
    let play = json!([{
        "hosts": "all",
        "gather_facts": false,
        "connection": "local",
        "tasks": [{"name": "Render the read-back", "ansible.builtin.template": {
            "src": src.display().to_string(),
            "dest": format!("{dir}/{{{{ inventory_hostname }}}}.py"),
            "mode": "0600",
        }}],
    }]);
    let path = playbook::write(tmp.path(), "play.json", &play);
    let output = process::run(&mut process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    ));
    assert!(output.status.success(), "{}", process::output_text(&output));

    for (name, _, mail_on) in cases {
        let rendered = tmp.path().join(format!("{name}.py"));
        let mut cmd = process::scrubbed("python3", tmp.path());
        cmd.arg("-I").arg(&stub).arg(&rendered);
        let out = process::run_for(&mut cmd, Duration::from_secs(30));
        let all = process::output_text(&out);
        assert_eq!(out.status.code(), Some(3), "{name}: {all}");
        let lines: Vec<&str> = std::str::from_utf8(&out.stdout)
            .expect("utf-8")
            .lines()
            .collect();
        assert_eq!(lines.len(), 8, "{name}: {all}");
        assert!(
            lines.iter().all(|l| l.starts_with("recovery-flows: ")),
            "{name}: {all}"
        );
        let text = std::fs::read_to_string(&rendered).unwrap_or_else(|e| panic!("{name}: {e}"));
        assert_eq!(
            text.lines().filter(|l| l.trim() == mail_on).count(),
            1,
            "{name}: `{mail_on}` is not rendered once"
        );
    }
}
