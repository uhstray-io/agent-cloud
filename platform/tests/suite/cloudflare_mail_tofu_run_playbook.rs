//! The playbook tier of the apply-cloudflare-tofu mail adoption (AC-1129), with a fake `tofu` on
//! PATH: a run with no mail records calls tofu exactly as before; a run with mail records plans
//! with the generated `mail-imports.tf` in place, refuses a plan that would change a mail record,
//! applies only the saved plan, removes the generated file afterwards, and in a dry run plans in a
//! copy of the root, leaving the tofu root untouched.
//!
//! Each test lifts the playbook's early mail tasks, the render task, the tofu environment, its
//! `OpenTofu run` block (with its always tasks) and the report tail, and runs them through
//! ansible-playbook against a scratch tofu root. `_mail_ids` is a play var here instead of the
//! lookup's result (the lookup has its own module, `cloudflare_mail_record_ids_playbook`). This
//! proves the playbook's Jinja and task order only (L-021), not that Cloudflare accepts an import.

use std::collections::BTreeMap;
use std::path::Path;

use agent_cloud_tests::{playbook, process, repo};
use serde_json::{Value, json};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/apply-cloudflare-tofu.yml";
const EMIT: &str = "platform/playbooks/tasks/emit-step-result.yml";
const GRAFANA_GUARD: &str = "platform/playbooks/files/cloudflare_grafana_plan_guard.py";
const MAIL_GUARD: &str = "platform/playbooks/files/cloudflare_mail_plan_guard.py";
const MANAGED_IMPORT_GUARD: &str = "platform/playbooks/files/cloudflare_managed_import_guard.py";
const COMMENT_BEFORE: &str = "note-before-4711";
const COMMENT_AFTER: &str = "note-after-4712";

const LIFTED: [&str; 13] = [
    "Refuse the mail record map as an extra var",
    "Require the mail record map to be a mapping",
    "Remove a stale generated mail imports file",
    "Dry run: look for a stale generated mail imports file",
    "Dry run: refuse a stale generated mail imports file",
    "Write the generated mail imports file",
    "Build the tofu environment",
    "OpenTofu run",
    "Summarise the tofu run (exit codes and change counts only)",
    "Show the tofu result for action {{ tofu_action }}",
    "Fail on a tofu error (details withheld: the commands carry credentials)",
    "Judge edge-dns on the last plan",
    "Record the edge-dns step result",
];

/// A fake tofu: init fills the data directory, plan saves its -out file, show prints
/// $FAKE_VERIFY_SHOW_JSON for the post-apply verify plan when that is set, else $FAKE_SHOW_JSON.
/// Each call logs, `|`-separated: the command, its physical working directory, whether
/// mail-imports.tf is there, the number of TF_VAR_ variables, whether AC_MAIL_IMPORTS is set, and
/// its arguments. A present mail-imports.tf is copied beside the log, one per call. A non-zero
/// $FAKE_APPLY_RC makes apply exit with it and print nothing; $FAKE_VERIFY_SHOW_RC, when set, is
/// the post-apply show's exit code.
const FAKE_TOFU: &str = r##"d="${TF_DATA_DIR:-.terraform}"
n=$(wc -l < "$FAKE_TOFU_LOG" 2>/dev/null | tr -d ' ')
if [ -f mail-imports.tf ]; then imp=yes; cp mail-imports.tf "$FAKE_TOFU_LOG.${n:-0}"; else imp=no; fi
if [ -n "${AC_MAIL_IMPORTS+x}" ]; then ac=yes; else ac=no; fi
echo "$1|$(pwd -P)|$imp|$(env | grep -c '^TF_VAR_')|$ac|$*" >> "$FAKE_TOFU_LOG"
case "$1" in
  init)
    mkdir -p "$d/providers" && touch "$d/terraform.tfstate"
    exit 0 ;;
  plan)
    plan_rc="${FAKE_PLAN_RC:-0}"
    plan_stdout="${FAKE_PLAN_STDOUT:-No changes.}"
    case "$*" in
      *edge-dns-verify.tfplan*)
        plan_rc="${FAKE_VERIFY_PLAN_RC:-0}"
        plan_stdout="${FAKE_VERIFY_PLAN_STDOUT:-No changes.}" ;;
    esac
    for a in "$@"; do case "$a" in -out=*) out="${a#-out=}" ;; esac; done
    mkdir -p "$(dirname "$out")" && echo saved > "$out"
    printf '%s\n' "$plan_stdout"
    exit "$plan_rc" ;;
  show)
    j="$FAKE_SHOW_JSON"
    rc="${FAKE_SHOW_RC:-0}"
    case "$*" in *edge-dns-verify.tfplan*) j="${FAKE_VERIFY_SHOW_JSON-$j}"; rc="${FAKE_VERIFY_SHOW_RC:-$rc}" ;; esac
    printf '%s\n' "$j"
    exit "$rc" ;;
  apply)
    if [ "${FAKE_APPLY_RC:-0}" -ne 0 ]; then exit "$FAKE_APPLY_RC"; fi
    echo "Apply complete! Resources: 0 added, 0 changed, 0 destroyed."
    exit 0 ;;
esac
"##;

const ROOT_FILES: [(&str, &str); 3] = [
    (".terraform.lock.hcl", "# committed lock\n"),
    ("backend.hcl", "bucket = \"b\"\n"),
    ("versions.tf", "terraform {}\n"),
];

fn declared() -> Value {
    json!({
        "mx1": {"type": "MX", "name": "example.test", "content": "mx1.example.test", "ttl": 300,
                "priority": 10},
        "spf": {"type": "TXT", "name": "example.test", "content": "v=spf1 -all", "ttl": 300,
                "comment": COMMENT_BEFORE},
    })
}

fn imports_hcl() -> String {
    "# Generated at run time\n\nimport {\n  to = cloudflare_dns_record.mail[\"mx1\"]\n  id = \"${var.zone_id}/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1\"\n}\n\nimport {\n  to = cloudflare_dns_record.mail[\"spf\"]\n  id = \"${var.zone_id}/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb2\"\n}\n".to_owned()
}

/// One mail entry of `tofu show -json`, with `actions` and the spf comment before and after.
fn mail_entry(key: &str, actions: Value, before: Option<&str>, after: &str) -> Value {
    let record = |comment: Option<&str>| {
        let mut r = declared()[key].clone();
        r["id"] = json!("cccccccccccccccccccccccccccccc03");
        r["proxied"] = json!(false);
        r["comment"] = comment.map_or(Value::Null, |c| json!(c));
        r
    };
    json!({
        "address": format!("cloudflare_dns_record.mail[\"{key}\"]"),
        "mode": "managed", "type": "cloudflare_dns_record", "name": "mail", "index": key,
        "change": {
            "actions": actions,
            "before": before.map_or(Value::Null, |c| record(Some(c))),
            "after": record(Some(after)),
            "after_unknown": {},
        },
    })
}

fn show_json(changes: Vec<Value>) -> String {
    json!({"applyable": true, "errored": false, "resource_changes": changes}).to_string()
}

fn managed_import_entry() -> Value {
    json!({
        "address": "cloudflare_ruleset.managed_firewall",
        "change": {
            "actions": ["no-op"],
            "importing": {"id": "synthetic-private-import-id"},
        },
    })
}

fn managed_update_entry() -> Value {
    json!({
        "address": "cloudflare_ruleset.managed_firewall",
        "change": {"actions": ["update"], "before": {}, "after": {}},
    })
}

fn noop_show() -> String {
    show_json(vec![
        mail_entry(
            "mx1",
            json!(["no-op"]),
            Some(COMMENT_BEFORE),
            COMMENT_BEFORE,
        ),
        mail_entry(
            "spf",
            json!(["no-op"]),
            Some(COMMENT_BEFORE),
            COMMENT_BEFORE,
        ),
    ])
}

struct Opts {
    check: bool,
    action: &'static str,
    mail: bool,
    show: String,
    stale: bool,
    plan_rc: i32,
    plan_stdout: String,
    verify_plan_rc: i32,
    verify_plan_stdout: String,
    show_rc: i32,
    apply_rc: i32,
    verify_show_rc: Option<i32>,
    /// What show prints for the post-apply verify plan; None prints `show`.
    verify_show: Option<String>,
}

struct Call {
    command: String,
    dir: String,
    imports: bool,
    tf_vars: usize,
    ac_mail: bool,
    args: String,
    /// The mail-imports.tf this call saw, when one was there.
    imports_text: Option<String>,
}

struct Run {
    success: bool,
    out: String,
    calls: Vec<Call>,
    tf_dir: String,
    before: BTreeMap<String, String>,
    after: BTreeMap<String, String>,
}

fn walk(base: &Path, dir: &Path, into: &mut BTreeMap<String, String>) {
    for entry in std::fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            walk(base, &path, into);
        } else if path.is_file() {
            let rel = path.strip_prefix(base).unwrap().display().to_string();
            into.insert(rel, std::fs::read_to_string(&path).unwrap());
        }
    }
}

fn tofu_run(tmp: &Path, opts: &Opts) -> Run {
    let tf_dir = tmp.join("tf");
    let log = tmp.join("tofu.log");
    std::fs::create_dir(&tf_dir).unwrap();
    for (name, text) in ROOT_FILES {
        std::fs::write(tf_dir.join(name), text).unwrap();
    }
    if opts.stale {
        std::fs::write(tf_dir.join("mail-imports.tf"), "# stale\n").unwrap();
    }
    let path_var = process::fake_bin(tmp, &[("tofu", FAKE_TOFU)]);

    let plays = playbook::plays(PLAYBOOK);
    assert_eq!(plays.len(), 1, "the playbook holds one play");
    let play = &plays[0];
    let emit = repo::path(EMIT).display().to_string();
    let tasks: Vec<Value> = play["tasks"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|t| {
            t.get("name")
                .and_then(Value::as_str)
                .is_some_and(|n| LIFTED.contains(&n))
        })
        .cloned()
        .map(|mut t| {
            if let Some(include) = t.get_mut("ansible.builtin.include_tasks") {
                *include = json!(emit);
            }
            t
        })
        .collect();
    assert_eq!(tasks.len(), LIFTED.len(), "every named task is selected");

    let mut vars = play["vars"].as_object().cloned().expect("play vars");
    let mut set = vec![
        ("_tf_dir", json!(tf_dir.display().to_string())),
        ("tofu_action", json!(opts.action)),
        ("_zone_id", json!("dddddddddddddddddddddddddddddd04")),
        ("_cloudflare_grafana_guard", json!(false)),
        (
            "_tf_guard_script",
            json!(repo::path(GRAFANA_GUARD).display().to_string()),
        ),
        (
            "_mail_guard_script",
            json!(repo::path(MAIL_GUARD).display().to_string()),
        ),
        (
            "_managed_import_guard_script",
            json!(repo::path(MANAGED_IMPORT_GUARD).display().to_string()),
        ),
        ("_caddy_ip", json!("203.0.113.77")),
        (
            "_cf",
            json!({"r2_access_key_id": "a", "r2_secret_access_key": "b", "api_token": "c"}),
        ),
    ];
    if opts.mail {
        set.push(("cloudflare_mail_dns_records", declared()));
        set.push((
            "_mail_ids",
            json!({"ok": true, "keys": ["mx1", "spf"], "refused": [], "imports_hcl": imports_hcl()}),
        ));
    }
    for (k, v) in set {
        vars.insert(k.to_string(), v);
    }
    let harness = json!([{
        "hosts": "localhost", "connection": "local", "gather_facts": false,
        "vars": vars, "tasks": tasks,
    }]);
    let mut before = BTreeMap::new();
    walk(&tf_dir, &tf_dir, &mut before);
    let path = playbook::write(tmp, "p.yml", &harness);
    let mut cmd = process::ansible_playbook(tmp, "localhost,", &path.display().to_string());
    cmd.env("PATH", path_var)
        .env("ANSIBLE_SHOW_CUSTOM_STATS", "1")
        .env("FAKE_TOFU_LOG", &log)
        .env("FAKE_SHOW_JSON", &opts.show)
        .env("FAKE_PLAN_RC", opts.plan_rc.to_string())
        .env("FAKE_PLAN_STDOUT", &opts.plan_stdout)
        .env("FAKE_VERIFY_PLAN_RC", opts.verify_plan_rc.to_string())
        .env("FAKE_VERIFY_PLAN_STDOUT", &opts.verify_plan_stdout)
        .env("FAKE_SHOW_RC", opts.show_rc.to_string())
        .env("FAKE_APPLY_RC", opts.apply_rc.to_string());
    if let Some(rc) = opts.verify_show_rc {
        cmd.env("FAKE_VERIFY_SHOW_RC", rc.to_string());
    }
    if let Some(verify_show) = &opts.verify_show {
        cmd.env("FAKE_VERIFY_SHOW_JSON", verify_show);
    }
    if opts.check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    let calls = std::fs::read_to_string(&log)
        .unwrap_or_default()
        .lines()
        .enumerate()
        .map(|(i, line)| {
            let f: Vec<&str> = line.splitn(6, '|').collect();
            Call {
                command: f[0].to_owned(),
                dir: f[1].to_owned(),
                imports: f[2] == "yes",
                tf_vars: f[3].parse().unwrap(),
                ac_mail: f[4] == "yes",
                args: f[5].to_owned(),
                imports_text: std::fs::read_to_string(format!("{}.{i}", log.display())).ok(),
            }
        })
        .collect();
    let mut after = BTreeMap::new();
    walk(&tf_dir, &tf_dir, &mut after);
    Run {
        success: output.status.success(),
        out: process::output_text(&output),
        calls,
        tf_dir: tf_dir.canonicalize().unwrap().display().to_string(),
        before,
        after,
    }
}

fn args(run: &Run) -> Vec<&str> {
    run.calls.iter().map(|c| c.args.as_str()).collect()
}

const INIT: &str = "init -input=false -no-color -reconfigure -backend-config=backend.hcl";
const PLAN: &str = "plan -input=false -no-color -detailed-exitcode -out=.terraform/edge-dns.tfplan";
const SHOW: &str = "show -json -no-color .terraform/edge-dns.tfplan";
const VERIFY: &str =
    "plan -input=false -no-color -detailed-exitcode -out=.terraform/edge-dns-verify.tfplan";
const VERIFY_SHOW: &str = "show -json -no-color .terraform/edge-dns-verify.tfplan";

fn opts(check: bool, action: &'static str, mail: bool, show: String) -> Opts {
    Opts {
        check,
        action,
        mail,
        show,
        stale: false,
        plan_rc: 0,
        plan_stdout: "No changes.".to_owned(),
        verify_plan_rc: 0,
        verify_plan_stdout: "No changes.".to_owned(),
        show_rc: 0,
        apply_rc: 0,
        verify_show_rc: None,
        verify_show: None,
    }
}

#[test]
fn a_run_with_no_mail_records_calls_tofu_as_before() {
    let show = show_json(vec![]);
    for (action, expected) in [
        ("plan", vec![INIT, PLAN, SHOW]),
        (
            "apply",
            vec![
                INIT,
                PLAN,
                SHOW,
                "apply -input=false -no-color .terraform/edge-dns.tfplan",
                VERIFY,
                VERIFY_SHOW,
            ],
        ),
    ] {
        let tmp = TempDir::new().unwrap();
        let run = tofu_run(tmp.path(), &opts(false, action, false, show.clone()));
        assert!(run.success, "{action}: {}", run.out);
        assert_eq!(args(&run), expected, "{action}");
        for call in &run.calls {
            assert_eq!(call.tf_vars, 2, "{action}: {}", call.args);
            assert!(!call.ac_mail, "{action}: {}", call.args);
            assert!(!call.imports, "{action}: {}", call.args);
        }
        assert!(!args(&run).iter().any(|arg| arg.contains("-auto-approve")));
        assert!(!tmp.path().join("tf/mail-imports.tf").exists());
    }
}

#[test]
fn a_no_mail_apply_uses_the_saved_plan_for_isolated_managed_import() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(
        false,
        "apply",
        false,
        show_json(vec![managed_import_entry()]),
    );
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 1 to import, 0 to add, 0 to change, 0 to destroy.".to_owned();
    o.verify_show = Some(show_json(vec![]));
    let run = tofu_run(tmp.path(), &o);
    assert!(run.success, "{}", run.out);
    assert_eq!(
        args(&run),
        [
            INIT,
            PLAN,
            SHOW,
            "apply -input=false -no-color .terraform/edge-dns.tfplan",
            VERIFY,
            VERIFY_SHOW
        ]
    );
    assert!(!run.out.contains("synthetic-private-import-id"));
    assert_edge_dns_status(&run, "pass");
}

#[test]
fn a_mixed_managed_import_plan_is_refused_before_apply() {
    let tmp = TempDir::new().unwrap();
    let dns_update = json!({
        "address": "cloudflare_dns_record.platform[\"example\"]",
        "change": {"actions": ["update"], "before": {}, "after": {}},
    });
    let mut o = opts(
        false,
        "apply",
        false,
        show_json(vec![managed_import_entry(), dns_update]),
    );
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 1 to import, 0 to add, 1 to change, 0 to destroy.".to_owned();
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.out.contains("Cloudflare apply refused: the saved plan is invalid or its managed firewall action is not isolated."),
        "{}",
        run.out
    );
    assert!(!run.calls.iter().any(|call| call.command == "apply"));
    assert!(!run.out.contains("synthetic-private-import-id"));
}

/// Removing the app host deletes its two rule lists whole. Its own rules may go; a rule made
/// elsewhere stops the apply, also when it has replaced the app host's rule.
#[test]
fn a_removed_app_host_takes_no_other_rule_with_it() {
    for (config_refs, applied) in [
        (vec!["app-host-settings"], true),
        (vec!["app-host-settings", "made-in-the-dashboard"], false),
        (vec!["made-in-the-dashboard"], false),
    ] {
        let tmp = TempDir::new().unwrap();
        let list = |name: &str, phase: &str, refs: &[&str]| {
            let rules: Vec<Value> = refs.iter().map(|r| json!({"ref": r})).collect();
            json!({
                "address": format!("cloudflare_ruleset.{name}[0]"),
                "change": {"actions": ["delete"], "before": {"phase": phase, "rules": rules}, "after": null},
            })
        };
        let plan = vec![
            list("app_host_config", "http_config_settings", &config_refs),
            list(
                "app_host_cache",
                "http_request_cache_settings",
                &["app-host-no-cache"],
            ),
        ];
        let mut o = opts(false, "apply", false, show_json(plan));
        o.plan_rc = 2;
        o.plan_stdout = "Plan: 0 to add, 0 to change, 2 to destroy.".to_owned();
        o.verify_show = Some(show_json(vec![]));
        let run = tofu_run(tmp.path(), &o);
        assert_eq!(run.success, applied, "{config_refs:?}: {}", run.out);
        assert_eq!(
            run.calls.iter().any(|call| call.command == "apply"),
            applied
        );
        let refusal = "holds a rule made elsewhere";
        assert_eq!(run.out.contains(refusal), !applied, "{}", run.out);
    }
}

#[test]
fn an_isolated_managed_firewall_update_uses_the_saved_plan() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(
        false,
        "apply",
        false,
        show_json(vec![managed_update_entry()]),
    );
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 0 to add, 1 to change, 0 to destroy.".to_owned();
    o.verify_show = Some(show_json(vec![]));
    let run = tofu_run(tmp.path(), &o);
    assert!(run.success, "{}", run.out);
    assert_eq!(
        args(&run),
        [
            INIT,
            PLAN,
            SHOW,
            "apply -input=false -no-color .terraform/edge-dns.tfplan",
            VERIFY,
            VERIFY_SHOW
        ]
    );
}

#[test]
fn a_mixed_managed_firewall_update_is_refused_before_apply() {
    let tmp = TempDir::new().unwrap();
    let dns_update = json!({
        "address": "cloudflare_dns_record.platform[\"example\"]",
        "change": {"actions": ["update"], "before": {}, "after": {}},
    });
    let mut o = opts(
        false,
        "apply",
        false,
        show_json(vec![managed_update_entry(), dns_update]),
    );
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 0 to add, 2 to change, 0 to destroy.".to_owned();
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(run.out.contains("Cloudflare apply refused: the saved plan is invalid or its managed firewall action is not isolated."), "{}", run.out);
    assert!(!run.calls.iter().any(|call| call.command == "apply"));
}

#[test]
fn a_managed_firewall_update_with_another_import_is_refused_before_apply() {
    let tmp = TempDir::new().unwrap();
    let other_import = json!({
        "address": "cloudflare_dns_record.platform[\"example\"]",
        "change": {"actions": ["no-op"], "importing": {"id": "synthetic-import"}},
    });
    let mut o = opts(
        false,
        "apply",
        false,
        show_json(vec![managed_update_entry(), other_import]),
    );
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 1 to import, 0 to add, 1 to change, 0 to destroy.".to_owned();
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(!run.calls.iter().any(|call| call.command == "apply"));
}

#[test]
fn a_no_mail_apply_rejects_failed_or_malformed_plan_show_before_apply() {
    for (case, show, show_rc) in [
        ("failed show", show_json(vec![]), 1),
        ("malformed JSON", "not-json".to_owned(), 0),
    ] {
        let tmp = TempDir::new().unwrap();
        let mut o = opts(false, "apply", false, show);
        o.show_rc = show_rc;
        let run = tofu_run(tmp.path(), &o);
        assert!(!run.success, "{case}: {}", run.out);
        assert!(
            !run.calls.iter().any(|call| call.command == "apply"),
            "{case}"
        );
    }
}

#[test]
fn an_unrelated_no_mail_plan_may_still_change_resources() {
    let tmp = TempDir::new().unwrap();
    let dns_update = json!({
        "address": "cloudflare_dns_record.platform[\"example\"]",
        "change": {"actions": ["update"], "before": {}, "after": {}},
    });
    let mut o = opts(false, "apply", false, show_json(vec![dns_update]));
    o.plan_rc = 2;
    o.plan_stdout = "Plan: 0 to add, 1 to change, 0 to destroy.".to_owned();
    o.verify_show = Some(show_json(vec![]));
    let run = tofu_run(tmp.path(), &o);
    assert!(run.success, "{}", run.out);
    assert!(run.calls.iter().any(|call| call.command == "apply"));
    assert!(!args(&run).iter().any(|arg| arg.contains("-auto-approve")));
    assert_edge_dns_status(&run, "pass");
}

#[test]
fn a_nonconverged_post_apply_plan_records_edge_dns_failure() {
    let tmp = TempDir::new().unwrap();
    let dns_update = json!({
        "address": "cloudflare_dns_record.platform[\"example\"]",
        "change": {"actions": ["update"], "before": {}, "after": {}},
    });
    let mut o = opts(false, "apply", false, show_json(vec![]));
    o.verify_plan_rc = 2;
    o.verify_plan_stdout = "Plan: 0 to add, 1 to change, 0 to destroy.".to_owned();
    o.verify_show = Some(show_json(vec![dns_update]));
    let run = tofu_run(tmp.path(), &o);
    assert!(
        run.success,
        "the step result reports nonconvergence: {}",
        run.out
    );
    assert_edge_dns_status(&run, "fail");
}

fn assert_edge_dns_status(run: &Run, expected: &str) {
    assert!(run.out.contains("\"step\": \"edge-dns\""), "{}", run.out);
    assert!(
        run.out.contains(&format!("\"status\": \"{expected}\"")),
        "expected edge-dns status {expected}: {}",
        run.out
    );
}

#[test]
fn a_real_plan_with_mail_records_plans_with_the_generated_imports_and_removes_them() {
    let tmp = TempDir::new().unwrap();
    let run = tofu_run(tmp.path(), &opts(false, "plan", true, noop_show()));
    assert!(run.success, "{}", run.out);
    assert_eq!(args(&run), [INIT, PLAN, SHOW]);
    let plan = &run.calls[1];
    assert!(plan.imports);
    assert_eq!(plan.imports_text.as_deref(), Some(imports_hcl().as_str()));
    assert_eq!(plan.tf_vars, 3);
    assert!(plan.ac_mail);
    assert!(!tmp.path().join("tf/mail-imports.tf").exists());
}

#[test]
fn a_plan_that_creates_or_updates_a_mail_record_is_refused_by_key_and_attribute() {
    let create = show_json(vec![
        mail_entry(
            "mx1",
            json!(["no-op"]),
            Some(COMMENT_BEFORE),
            COMMENT_BEFORE,
        ),
        mail_entry("spf", json!(["create"]), None, COMMENT_AFTER),
    ]);
    let update = show_json(vec![
        mail_entry(
            "mx1",
            json!(["no-op"]),
            Some(COMMENT_BEFORE),
            COMMENT_BEFORE,
        ),
        mail_entry(
            "spf",
            json!(["update"]),
            Some(COMMENT_BEFORE),
            COMMENT_AFTER,
        ),
    ]);
    for (case, show, actions) in [("create", create, "create"), ("update", update, "update")] {
        let tmp = TempDir::new().unwrap();
        let run = tofu_run(tmp.path(), &opts(false, "apply", true, show));
        assert!(!run.success, "{case}: {}", run.out);
        assert!(
            run.out.contains("Cloudflare mail plan guard refused"),
            "{case}: {}",
            run.out
        );
        assert!(run.out.contains("'key': 'spf'"), "{case}: {}", run.out);
        assert!(run.out.contains(actions), "{case}: {}", run.out);
        if case == "update" {
            assert!(run.out.contains("'comment'"), "{case}: {}", run.out);
        }
        assert!(!run.out.contains(COMMENT_AFTER), "{case}: {}", run.out);
        assert!(!run.out.contains(COMMENT_BEFORE), "{case}: {}", run.out);
        assert!(
            !run.calls.iter().any(|c| c.command == "apply"),
            "{case}: apply ran"
        );
        assert!(!tmp.path().join("tf/mail-imports.tf").exists(), "{case}");
    }
}

#[test]
fn a_real_apply_with_mail_records_applies_only_the_saved_plan() {
    let tmp = TempDir::new().unwrap();
    let run = tofu_run(tmp.path(), &opts(false, "apply", true, noop_show()));
    assert!(run.success, "{}", run.out);
    assert_eq!(
        args(&run),
        [
            INIT,
            PLAN,
            SHOW,
            "apply -input=false -no-color .terraform/edge-dns.tfplan",
            VERIFY,
            VERIFY_SHOW
        ]
    );
    assert!(!args(&run).iter().any(|a| a.contains("-auto-approve")));
    assert!(!tmp.path().join("tf/mail-imports.tf").exists());
}

#[test]
fn a_post_apply_plan_that_would_still_change_a_mail_record_is_refused() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(false, "apply", true, noop_show());
    o.verify_show = Some(show_json(vec![mail_entry(
        "spf",
        json!(["update"]),
        Some(COMMENT_BEFORE),
        COMMENT_AFTER,
    )]));
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.out.contains("Cloudflare mail plan guard refused"),
        "{}",
        run.out
    );
    assert!(run.out.contains("'key': 'spf'"), "{}", run.out);
    assert!(!run.out.contains(COMMENT_AFTER), "{}", run.out);
    assert!(!run.out.contains(COMMENT_BEFORE), "{}", run.out);
    assert!(
        run.calls.iter().any(|c| c.command == "apply"),
        "the refusal came after apply: {}",
        run.out
    );
}

#[test]
fn a_failed_apply_with_mail_records_reaches_the_tofu_error_and_names_apply_rc() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(false, "apply", true, noop_show());
    o.apply_rc = 1;
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.calls.iter().any(|c| c.command == "apply"),
        "apply ran: {}",
        run.out
    );
    assert!(run.out.contains("tofu failed:"), "{}", run.out);
    assert!(run.out.contains("'apply_rc': 1"), "{}", run.out);
    assert!(!run.out.contains("no receipt"), "{}", run.out);
}

#[test]
fn a_failed_post_apply_show_with_mail_records_reaches_the_tofu_error_and_names_its_rc() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(false, "apply", true, noop_show());
    o.verify_show_rc = Some(1);
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(run.out.contains("tofu failed:"), "{}", run.out);
    assert!(run.out.contains("'verify_show_rc': 1"), "{}", run.out);
    assert!(!run.out.contains("no receipt"), "{}", run.out);
}

#[test]
fn a_dry_run_with_mail_records_plans_in_a_copy_and_leaves_the_root_untouched() {
    let tmp = TempDir::new().unwrap();
    let run = tofu_run(tmp.path(), &opts(true, "plan", true, noop_show()));
    assert!(run.success, "{}", run.out);
    let commands: Vec<&str> = run.calls.iter().map(|c| c.command.as_str()).collect();
    assert_eq!(commands, ["init", "plan", "show"]);
    for call in &run.calls {
        assert_ne!(call.dir, run.tf_dir, "{}", call.args);
        assert!(call.imports, "{}", call.args);
        assert_eq!(call.imports_text.as_deref(), Some(imports_hcl().as_str()));
    }
    assert_eq!(run.before, run.after);
}

#[test]
fn a_dry_run_with_a_stale_imports_file_is_refused_before_any_tofu_call() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(true, "plan", false, show_json(vec![]));
    o.stale = true;
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.out
            .contains("A generated mail-imports.tf from an earlier run is present"),
        "{}",
        run.out
    );
    assert!(run.calls.is_empty());
    assert_eq!(run.before, run.after);
}

#[test]
fn a_dry_run_with_no_mail_records_runs_in_the_tofu_root() {
    let tmp = TempDir::new().unwrap();
    let run = tofu_run(tmp.path(), &opts(true, "plan", false, show_json(vec![])));
    assert!(run.success, "{}", run.out);
    assert_eq!(run.calls.len(), 3);
    for call in &run.calls {
        assert_eq!(call.dir, run.tf_dir, "{}", call.args);
        assert!(!call.imports && !call.ac_mail && call.tf_vars == 2);
    }
    assert_eq!(run.before, run.after);
}

#[test]
fn a_failed_show_with_mail_records_fails_closed_before_apply() {
    let tmp = TempDir::new().unwrap();
    let mut o = opts(false, "apply", true, noop_show());
    o.show_rc = 1;
    let run = tofu_run(tmp.path(), &o);
    assert!(!run.success, "{}", run.out);
    assert!(
        run.out
            .contains("no receipt: the plan or its JSON did not come back"),
        "{}",
        run.out
    );
    assert!(
        !run.calls.iter().any(|c| c.command == "apply"),
        "apply ran: {:?}",
        args(&run)
    );
}
