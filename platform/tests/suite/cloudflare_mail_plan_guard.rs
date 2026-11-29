//! The mail DNS plan guard, `platform/playbooks/files/cloudflare_mail_plan_guard.py` (cli tier): how
//! `ids` validates the declared mail records, matches each to one live record and renders the literal
//! import blocks, and how `plan` refuses any mail entry of a saved plan that is not a no-op.
//!
//! Each test runs the script on a hand-written payload with the shape the playbook sends, and every
//! near-miss test uses a payload where that one anchored comparison alone decides the outcome.

use agent_cloud_tests::process::scrubbed;
use agent_cloud_tests::repo;
use serde_json::{Value, json};
use tempfile::TempDir;

const SCRIPT: &str = "platform/playbooks/files/cloudflare_mail_plan_guard.py";
const ZONE: &str = "0123456789abcdef0123456789abcdef";
const ID_A: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1";
const ID_B: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb2";
const ID_C: &str = "ccccccccccccccccccccccccccccccc3";
const ID_D: &str = "ddddddddddddddddddddddddddddddd4";

/// Runs the script with `args` on `stdin`; returns (exit code, raw stdout, parsed stdout).
fn run(args: &[&str], stdin: &str) -> (i32, String, Value) {
    let home = TempDir::new().expect("a temporary home");
    let script = repo::path(SCRIPT);
    let mut full = vec!["-I", script.to_str().expect("utf-8 path")];
    full.extend_from_slice(args);
    let out = scrubbed("python3", home.path())
        .args(full)
        .write_stdin(stdin.to_string())
        .assert()
        .get_output()
        .clone();
    let raw = String::from_utf8(out.stdout.clone()).expect("utf-8 stdout");
    let parsed: Value = serde_json::from_str(&raw).expect("JSON stdout");
    (out.status.code().expect("an exit code"), raw, parsed)
}

/// Runs `ids` on `payload`, adding `"page_size": 100` unless the payload sets its own.
fn ids(payload: &Value) -> (i32, String, Value) {
    let mut payload = payload.clone();
    if let Some(map) = payload.as_object_mut() {
        map.entry("page_size").or_insert(json!(100));
    }
    run(&["ids"], &payload.to_string())
}

fn mx(name: &str, content: &str, priority: i64) -> Value {
    json!({"type": "MX", "name": name, "content": content, "ttl": 300, "priority": priority})
}

fn rec(id: &str, decl: &Value) -> Value {
    let mut r = decl.clone();
    r["id"] = json!(id);
    r
}

fn one(key: &str, decl: Value, live: Vec<Value>) -> Value {
    json!({"zone_id": ZONE, "declared": {key: decl}, "live": {key: live}})
}

fn txt() -> Value {
    json!({"type": "TXT", "name": "example.test", "content": "v=spf1 ip4:203.0.113.0/24 -all", "ttl": 3600})
}

/// Asserts `ids` refuses `payload` with exactly the one refusal (`key`, `reason`).
fn refused_with(payload: &Value, key: &str, reason: &str) {
    let (code, _, out) = ids(payload);
    assert_eq!(code, 1, "{out}");
    assert_eq!(out["ok"], json!(false));
    assert_eq!(
        out["refused"],
        json!([{"key": key, "reason": reason}]),
        "{out}"
    );
    assert_eq!(out["imports_hcl"], json!(""));
}

#[test]
fn ids_resolves_two_mx_by_priority_a_txt_and_a_cname_and_renders_byte_for_byte() {
    let mx1 = mx("example.test", "mail.example.test", 10);
    let mx2 = mx("example.test", "mail.example.test", 20);
    let cname = json!({"type": "CNAME", "name": "dkim._domainkey.example.test", "content": "dkim.example.test",
                       "ttl": 1, "comment": "dkim", "private_routing": false});
    let payload = json!({
        "zone_id": ZONE,
        "declared": {"mx1": mx1, "mx2": mx2, "spf": txt(), "dkim": cname},
        "live": {"mx1": [rec(ID_A, &mx1), rec(ID_B, &mx2)], "mx2": [rec(ID_A, &mx1), rec(ID_B, &mx2)],
                 "spf": [rec(ID_C, &txt())], "dkim": [rec(ID_D, &cname)]}
    });
    let (code, _, out) = ids(&payload);
    assert_eq!(code, 0, "{out}");
    assert_eq!(out["ok"], json!(true));
    assert_eq!(out["keys"], json!(["dkim", "mx1", "mx2", "spf"]));
    assert_eq!(out["refused"], json!([]));
    let expected = format!(
        "# Generated at run time by platform/playbooks/apply-cloudflare-tofu.yml; never committed.\n\n\
import {{\n  to = cloudflare_dns_record.mail[\"dkim\"]\n  id = \"${{var.zone_id}}/{ID_D}\"\n}}\n\n\
import {{\n  to = cloudflare_dns_record.mail[\"mx1\"]\n  id = \"${{var.zone_id}}/{ID_A}\"\n}}\n\n\
import {{\n  to = cloudflare_dns_record.mail[\"mx2\"]\n  id = \"${{var.zone_id}}/{ID_B}\"\n}}\n\n\
import {{\n  to = cloudflare_dns_record.mail[\"spf\"]\n  id = \"${{var.zone_id}}/{ID_C}\"\n}}\n"
    );
    assert_eq!(out["imports_hcl"].as_str().expect("text"), expected);
}

#[test]
fn ids_empty_declared_is_ok_with_no_text() {
    let (code, _, out) = ids(&json!({"zone_id": ZONE, "declared": {}, "live": {}}));
    assert_eq!(code, 0);
    assert_eq!(
        out,
        json!({"ok": true, "keys": [], "refused": [], "imports_hcl": ""})
    );
}

#[test]
fn ids_output_carries_no_content_name_or_zone_id_outside_the_import_text() {
    let decl = txt();
    let (_, _, ok) = ids(&one("spf", decl.clone(), vec![rec(ID_C, &decl)]));
    let mut outside = ok.clone();
    outside["imports_hcl"] = json!("");
    let text = outside.to_string();
    for value in ["203.0.113.0/24", "example.test", ZONE, ID_C] {
        assert!(!text.contains(value), "{value} leaked: {text}");
    }
    assert!(!ok["imports_hcl"].as_str().expect("text").contains(ZONE));
    let (_, raw, _) = ids(&one("spf", decl, vec![]));
    for value in ["203.0.113.0/24", "example.test", ZONE] {
        assert!(!raw.contains(value), "{value} leaked: {raw}");
    }
}

#[test]
fn ids_refuses_an_invalid_zone_id_including_near_misses() {
    let decl = txt();
    for zone in [
        "0123456789ABCDEF0123456789ABCDEF",
        &ZONE[..31],
        &format!("{ZONE}0"),
        &format!("{ZONE}\n"),
    ] {
        let payload = json!({"zone_id": zone, "declared": {"spf": decl}, "live": {"spf": [rec(ID_C, &decl)]}});
        refused_with(&payload, "", "invalid_zone_id");
    }
}

#[test]
fn ids_refuses_invalid_keys_without_echoing_them() {
    for key in ["a\"b", "a\nb", "${x}", "mx1\n", "-mx", "_mx", "MX", ""] {
        let decl = txt();
        let payload = one(key, decl.clone(), vec![rec(ID_C, &decl)]);
        let (code, raw, out) = ids(&payload);
        assert_eq!(code, 1, "{key:?}: {out}");
        assert_eq!(
            out["refused"],
            json!([{"key": "", "reason": "invalid_key"}]),
            "{key:?}"
        );
        assert_eq!(out["keys"], json!([]));
        if !key.is_empty() {
            let escaped = serde_json::to_string(key).expect("json");
            assert!(
                !raw.contains(escaped.trim_matches('"')),
                "{key:?} echoed: {raw}"
            );
        }
    }
}

#[test]
fn ids_refuses_invalid_declarations() {
    let mut cases = vec![
        json!("not a dict"),
        json!({"type": "A", "name": "example.test", "content": "203.0.113.1", "ttl": 300}),
        json!({"type": "TXT", "name": "", "content": "x", "ttl": 300}),
        json!({"type": "TXT", "name": "example.test", "content": "", "ttl": 300}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 0}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 86401}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": true}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": "300"}),
        json!({"type": "TXT", "name": "example.test", "content": "x"}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 300, "priority": 10}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 300, "extra": 1}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 300, "comment": 5}),
        json!({"type": "TXT", "name": "example.test", "content": "x", "ttl": 300, "private_routing": "false"}),
        json!({"type": "MX", "name": "example.test", "content": "mail.example.test", "ttl": 300}),
        json!({"type": "MX", "name": "example.test", "content": "mail.example.test", "ttl": 300, "priority": true}),
        json!({"type": "MX", "name": "example.test", "content": "mail.example.test", "ttl": 300, "priority": 65536}),
    ];
    for decl in cases.drain(..) {
        let payload = one("k", decl.clone(), vec![]);
        refused_with(&payload, "k", "invalid_declaration");
    }
}

#[test]
fn ids_refuses_no_match_including_near_misses() {
    let decl =
        json!({"type": "TXT", "name": "x.example.test", "content": "v=spf1 -all", "ttl": 300});
    let longer_name =
        json!({"type": "TXT", "name": "ax.example.test", "content": "v=spf1 -all", "id": ID_A});
    let case =
        json!({"type": "TXT", "name": "x.example.test", "content": "V=SPF1 -all", "id": ID_A});
    let dot =
        json!({"type": "TXT", "name": "x.example.test", "content": "v=spf1 -all.", "id": ID_A});
    let other_type =
        json!({"type": "CNAME", "name": "x.example.test", "content": "v=spf1 -all", "id": ID_A});
    for live in [
        vec![longer_name],
        vec![case],
        vec![dot],
        vec![other_type],
        vec![],
    ] {
        refused_with(&one("k", decl.clone(), live), "k", "no_match");
    }
    refused_with(
        &json!({"zone_id": ZONE, "declared": {"k": decl}, "live": {}}),
        "k",
        "no_match",
    );
    refused_with(
        &json!({"zone_id": ZONE, "declared": {"k": decl}, "live": {"k": {}}}),
        "k",
        "no_match",
    );
    let want = mx("example.test", "mail.example.test", 10);
    let p100 = rec(ID_A, &mx("example.test", "mail.example.test", 100));
    refused_with(&one("k", want.clone(), vec![p100]), "k", "no_match");
    let mut bool_priority = rec(ID_A, &want);
    bool_priority["priority"] = json!(true);
    refused_with(
        &one(
            "k",
            mx("example.test", "mail.example.test", 1),
            vec![bool_priority],
        ),
        "k",
        "no_match",
    );
}

#[test]
fn ids_refuses_several_matches() {
    let decl = txt();
    refused_with(
        &one("k", decl.clone(), vec![rec(ID_A, &decl), rec(ID_B, &decl)]),
        "k",
        "several_matches",
    );
}

#[test]
fn ids_refuses_an_invalid_record_id_including_near_misses() {
    let decl = txt();
    for id in [
        ID_A.to_uppercase(),
        ID_A[..31].to_string(),
        format!("{ID_A}0"),
        format!("{ID_A}\n"),
    ] {
        refused_with(
            &one("k", decl.clone(), vec![rec(&id, &decl)]),
            "k",
            "invalid_record_id",
        );
    }
}

#[test]
fn ids_refuses_two_keys_resolving_to_one_record() {
    let decl = txt();
    let payload = json!({"zone_id": ZONE, "declared": {"a": decl, "b": decl},
                         "live": {"a": [rec(ID_A, &decl)], "b": [rec(ID_A, &decl)]}});
    let (code, _, out) = ids(&payload);
    assert_eq!(code, 1);
    assert_eq!(
        out["refused"],
        json!([{"key": "a", "reason": "duplicate_record"},
                                      {"key": "b", "reason": "duplicate_record"}])
    );
}

#[test]
fn ids_unreadable_input_exits_2_with_one_object() {
    let (code, _, out) = run(&["ids"], "not json");
    assert_eq!(code, 2);
    assert_eq!(out["ok"], json!(false));
}

// ---- plan ----

fn entry(key: &str, actions: &[&str], before: Value, after: Value) -> Value {
    json!({"address": format!("cloudflare_dns_record.mail[\"{key}\"]"), "mode": "managed",
           "type": "cloudflare_dns_record", "name": "mail", "index": key,
           "change": {"actions": actions, "before": before, "after": after, "after_unknown": {}}})
}

fn noop(key: &str) -> Value {
    let state =
        json!({"name": "example.test", "content": "v=spf1 -all", "comment": "kept", "ttl": 300});
    let mut e = entry(key, &["no-op"], state.clone(), state);
    e["change"]["importing"] = json!({"id": "x"});
    e
}

fn plan(keys: &[&str], changes: Vec<Value>) -> (i32, String, Value) {
    let declared = serde_json::to_string(keys).expect("json");
    run(
        &["plan", "--declared-keys", &declared],
        &json!({"resource_changes": changes}).to_string(),
    )
}

#[test]
fn plan_import_no_op_passes_including_a_matching_comment() {
    let (code, _, out) = plan(&["mx1", "spf"], vec![noop("mx1"), noop("spf")]);
    assert_eq!(code, 0, "{out}");
    assert_eq!(out, json!({"safe": true, "checked": 2, "refused": []}));
}

#[test]
fn plan_refuses_every_changing_action_by_key() {
    let s = json!({"ttl": 300});
    for actions in [
        vec!["create"],
        vec!["update"],
        vec!["delete"],
        vec!["delete", "create"],
        vec!["create", "delete"],
    ] {
        let (code, _, out) = plan(&["spf"], vec![entry("spf", &actions, s.clone(), s.clone())]);
        assert_eq!(code, 1, "{actions:?}: {out}");
        assert_eq!(out["safe"], json!(false));
        assert_eq!(out["refused"][0]["key"], json!("spf"));
        assert_eq!(out["refused"][0]["actions"], json!(actions));
    }
}

#[test]
fn plan_names_a_changed_comment_without_its_value() {
    let before = json!({"comment": "old-secretish-value", "ttl": 300});
    let after = json!({"comment": "new-secretish-value", "ttl": 300});
    let (code, raw, out) = plan(&["spf"], vec![entry("spf", &["update"], before, after)]);
    assert_eq!(code, 1);
    assert_eq!(
        out["refused"],
        json!([{"key": "spf", "actions": ["update"], "attributes": ["comment"]}])
    );
    assert!(!raw.contains("secretish"), "{raw}");
}

#[test]
fn plan_replaces_an_unlisted_attribute_name_and_reads_after_unknown() {
    let mut e = entry(
        "spf",
        &["update"],
        json!({"surprise": 1}),
        json!({"surprise": 2}),
    );
    e["change"]["after_unknown"] = json!({"modified_on": true, "other_unknown": true});
    let (_, raw, out) = plan(&["spf"], vec![e]);
    assert_eq!(
        out["refused"][0]["attributes"],
        json!(["modified_on", "unknown_field"])
    );
    assert!(!raw.contains("surprise"), "{raw}");
}

#[test]
fn plan_refuses_a_declared_key_with_no_entry() {
    let (code, _, out) = plan(&["spf", "mx1"], vec![noop("spf")]);
    assert_eq!(code, 1);
    assert_eq!(
        out["refused"],
        json!([{"key": "mx1", "actions": ["missing"], "attributes": []}])
    );
}

#[test]
fn plan_refuses_a_delete_of_an_undeclared_key() {
    let (code, _, out) = plan(
        &[],
        vec![entry("old", &["delete"], json!({"ttl": 1}), Value::Null)],
    );
    assert_eq!(code, 1);
    assert_eq!(out["refused"][0]["key"], json!("old"));
    assert_eq!(out["checked"], json!(1));
}

#[test]
fn plan_ignores_near_miss_addresses() {
    let mut other = entry("a", &["create"], Value::Null, json!({"ttl": 1}));
    other["name"] = json!("mail_other");
    other["address"] = json!("cloudflare_dns_record.mail_other[\"a\"]");
    let mut module = entry("a", &["create"], Value::Null, json!({"ttl": 1}));
    module["module_address"] = json!("module.x");
    module["address"] = json!("module.x.cloudflare_dns_record.mail[\"a\"]");
    let (code, _, out) = plan(&[], vec![other, module]);
    assert_eq!(code, 0, "{out}");
    assert_eq!(out, json!({"safe": true, "checked": 0, "refused": []}));
}

#[test]
fn plan_unreadable_input_exits_2() {
    let unreadable = json!({"safe": false, "checked": 0, "refused": []});
    let (code, _, out) = run(&["plan", "--declared-keys", "[]"], "not json");
    assert_eq!((code, out), (2, unreadable.clone()));
    let (code, _, out) = run(
        &["plan", "--declared-keys", "[]"],
        "{\"resource_changes\": {}}",
    );
    assert_eq!((code, out), (2, unreadable.clone()));
    for keys in ["{}", "[1]", "[\"mx1\\n\"]", "nope"] {
        let (code, _, out) = run(&["plan", "--declared-keys", keys], "{}");
        assert_eq!((code, out), (2, unreadable.clone()), "{keys}");
    }
    let (code, _, out) = run(&["plan", "--declared-keys", "[]"], "{}");
    assert_eq!(
        (code, out),
        (0, json!({"safe": true, "checked": 0, "refused": []}))
    );
}

#[test]
fn ids_refuses_a_live_list_that_fills_the_page_naming_the_key() {
    let mut full = one("spf", txt(), vec![rec(ID_A, &txt()), rec(ID_B, &txt())]);
    full["live"]["spf"][1]["content"] = json!("v=spf1 -all");
    full["page_size"] = json!(2);
    refused_with(&full, "spf", "incomplete_lookup");
    let mut near = one("spf", txt(), vec![rec(ID_A, &txt())]);
    near["page_size"] = json!(2);
    let (code, _, out) = ids(&near);
    assert_eq!(
        code, 0,
        "near miss: one row under a page of two resolves: {out}"
    );
}

#[test]
fn ids_refuses_a_missing_or_invalid_page_size() {
    let base = one("spf", txt(), vec![rec(ID_A, &txt())]);
    let (code, _, out) = run(&["ids"], &base.to_string());
    assert_eq!(code, 1, "missing: {out}");
    assert_eq!(
        out["refused"],
        json!([{"key": "", "reason": "invalid_page_size"}]),
        "missing: {out}"
    );
    for bad in [json!(0), json!(true), json!("100")] {
        let mut payload = base.clone();
        payload["page_size"] = bad.clone();
        let (code, _, out) = ids(&payload);
        assert_eq!(code, 1, "{bad}: {out}");
        assert_eq!(
            out["refused"],
            json!([{"key": "", "reason": "invalid_page_size"}]),
            "{bad}: {out}"
        );
    }
}
