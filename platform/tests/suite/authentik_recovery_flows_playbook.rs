//! The playbook tier of the recovery and enrollment flows (AC-1126): the blueprint
//! `platform/services/authentik/deployment/blueprints/recovery-enrollment-flows.yaml`, rendered by
//! `ansible.builtin.template` on localhost for one host per case.
//!
//! With `smtp_host` unset, null or an empty string, the identification stage's `recovery_flow` and the default brand's
//! `flow_recovery` render as null. With `smtp_host` set, with `smtp_starttls` true and with it false, both render as
//! `!KeyOf agent-cloud-recovery-flow`. Each render is valid YAML and holds each pointer exactly once. The fixtures use
//! an `example.test` host name.

use agent_cloud_tests::yaml::{self, Node};
use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Value, json};
use tempfile::TempDir;

const BLUEPRINT: &str =
    "platform/services/authentik/deployment/blueprints/recovery-enrollment-flows.yaml";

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
        for key in ["recovery_flow", "flow_recovery"] {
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
