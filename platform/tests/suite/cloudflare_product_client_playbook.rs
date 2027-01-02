//! The playbook tier of the product client: the `cloudflare_product_client_addresses` tasks of
//! `apply-cloudflare-tofu.yml` run through ansible-playbook, lifted by name with the play's vars.
//!
//! Declared addresses reach tofu as one variable; they are refused as an extra var and when they are
//! not a list. What tofu makes of them is in `platform/infra/cloudflare/tests/product-client.tftest.hcl`.

use crate::cloudflare_health_playbook::{run, shapes, tofu_env};
use serde_json::{Value, json};

const VAR: &str = "cloudflare_product_client_addresses";
const REFUSE_EXTRA_VAR: &str = "Refuse the product client's addresses as an extra var";
const REQUIRE_LIST: &str = "Require the product client's addresses to be a list";

fn declared() -> Value {
    json!(["203.0.113.9", "2001:db8::9"])
}

#[test]
fn only_declared_addresses_reach_tofu() {
    let env = tofu_env(json!({(VAR): declared()}));
    let set = env["TF_VAR_product_client_addresses"].as_str().unwrap();
    assert_eq!(serde_json::from_str::<Value>(set).unwrap(), declared());
    // Undeclared, `cloudflare_health_playbook::without_a_check_the_tofu_environment_is_unchanged`.
}

#[test]
fn the_addresses_are_refused_as_an_extra_var() {
    let extra = json!({(VAR): declared()}).to_string();
    let refused = run(&[REFUSE_EXTRA_VAR], json!({}), &[], &["-e", &extra]);
    assert!(!refused.success, "{}", refused.out);
    assert!(
        refused.out.contains("declared in inventory only"),
        "{}",
        refused.out
    );
    let accepted = run(&[REFUSE_EXTRA_VAR], json!({(VAR): declared()}), &[], &[]);
    assert!(accepted.success, "{}", accepted.out);
}

#[test]
fn the_addresses_are_a_list() {
    let out = shapes(REQUIRE_LIST, VAR, &[declared(), json!([]), json!(null)]);
    assert!(!out.contains("fatal:"), "{out}");
    let bad = [json!("203.0.113.9"), json!({"address": "203.0.113.9"})];
    let out = shapes(REQUIRE_LIST, VAR, &bad);
    let refusal = "\"msg\": \"cloudflare_product_client_addresses must be a list";
    assert_eq!(out.matches(refusal).count(), bad.len(), "{out}");
}
