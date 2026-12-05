//! The static tier of the recovery and invitation-only enrollment flows (AC-1126).
//!
//! - `platform/playbooks/deploy-authentik.yml` lists `recovery-enrollment-flows.yaml` in `_shared_blueprints`, and the
//!   Phase 3 ordered apply puts it first in `ORDER`.
//! - In the blueprint, the two reset-link pointers (`recovery_flow` and `flow_recovery`) appear only inside one
//!   `{% if <MAIL_ON> %}` span: each is `!KeyOf agent-cloud-recovery-flow` before its `{% else %}` and `null` after it.
//! - Every `authentik_stages_email.emailstage` entry has `use_global_settings: true`; the recovery email stage has
//!   `activate_user_on_success: false`.
//! - The enrollment flow's lowest-order binding binds an `authentik_stages_invitation.invitationstage` entry with
//!   `continue_flow_without_invitation: false`.
//! - No entry sets `enrollment_flow`.
//! - No binding of the recovery flow binds a user login stage, so a reset never signs anyone in past the MFA check of
//!   the default authentication flow; every prompt stage with a `password` field lists the image's
//!   `default-password-change-password-policy` in `validation_policies`.
//! - Between the recovery flow's new-password prompt and its user write, a deny stage evaluated only when the flow
//!   reaches it carries an enabled, not negated binding of the account check, whose expression (run under `python3`)
//!   is true for a missing or disabled account and reloads an active one.
//! - The two live checkers of Phase 3 (verify-users, verify-oidc) are rendered by a template lookup onto the exec's
//!   stdin and carry `check_mode: false`; no checker is handed over through /tmp (AC-1159).
//! - The Phase 3 read-back runs its script with `ak shell -c`, only outside check mode, changes nothing, and registers a
//!   `_`-prefixed name. It exits 3 on a MISS, and the verdict judges exit 3 apart from any other non-zero exit (a
//!   program that did not finish), so a crash never reads as a check result.
//!
//! Structural only: the files are read as text and as YAML. Each check is a function over text, and every check is fed
//! a mutated copy of the real file that it must refuse. The playbook tier (authentik_recovery_flows_playbook.rs)
//! renders the blueprint through ansible.

use crate::authentik_mail::{PHASE3, PLAYBOOK};
use agent_cloud_tests::yaml::{self, Node};
use agent_cloud_tests::{process, text};
use std::time::Duration;

pub(crate) const BLUEPRINT: &str =
    "platform/services/authentik/deployment/blueprints/recovery-enrollment-flows.yaml";
const FILE: &str = "recovery-enrollment-flows.yaml";
const MAIL_ON: &str = "(smtp_host | default('', true) | string) | length > 0";
const READBACK: &str = "Recovery flows: read back the flows, stages and reset-link pointers";
pub(crate) const POINTERS: [&str; 2] = ["recovery_flow", "flow_recovery"];
const KEYOF: &str = "!KeyOf agent-cloud-recovery-flow";
/// The verdict clauses that judge the read-back's exit code (its header gives the codes; skipped in check mode, it
/// counts as 0).
const MISS_VERDICT: &str = "if (_recovery_flows_readback.rc | default(0)) == 3 else [])";
const CRASH_VERDICT: &str =
    "if (_recovery_flows_readback.rc | default(0)) not in [0, 3] else []) }}";
const MISS_EXIT: &str = "sys.exit(3 if misses else 0)";

type Check = Result<(), String>;

fn entries(blueprint: &str) -> Vec<Node> {
    let docs = yaml::parse(blueprint, BLUEPRINT);
    docs[0]
        .get("entries")
        .and_then(Node::as_seq)
        .unwrap_or_else(|| panic!("{BLUEPRINT}: no entries"))
        .to_vec()
}

fn model(entry: &Node) -> &str {
    entry
        .get("model")
        .and_then(Node::as_str)
        .unwrap_or_default()
}

fn attr<'a>(entry: &'a Node, key: &str) -> Option<&'a Node> {
    entry.get("attrs").and_then(|attrs| attrs.get(key))
}

/// The entry whose `id` is `id`.
fn by_id<'a>(all: &'a [Node], id: &str) -> Option<&'a Node> {
    all.iter()
        .find(|e| e.get("id").and_then(Node::as_str) == Some(id))
}

/// The file is a `_shared_blueprints` item and the first item of the ordered apply.
fn placed_and_first(playbook: &str) -> Check {
    let doc = yaml::parse(playbook, PLAYBOOK);
    let listed = doc[0]
        .as_seq()
        .into_iter()
        .flatten()
        .filter_map(|play| play.get("vars")?.get("_shared_blueprints")?.as_seq())
        .flatten()
        .any(|item| item.as_str() == Some(FILE));
    if !listed {
        return Err(format!("{FILE} is not a _shared_blueprints item"));
    }
    if !playbook.contains(&format!("ORDER = {{{{ (['{FILE}'] + (_enabled_apps")) {
        return Err(format!("{FILE} is not first in ORDER"));
    }
    Ok(())
}

/// The pointers sit only inside the one mail-on span: `!KeyOf` before `else`, `null` after it.
fn pointers_follow_mail(blueprint: &str) -> Check {
    let open = format!("  # {{% if {MAIL_ON} +%}}");
    let opens = blueprint.lines().filter(|l| l.contains("{% if")).count();
    if opens != 1 || !blueprint.lines().any(|l| l == open) {
        return Err(format!("want exactly one `{{% if` line, `{open}`"));
    }
    let (before, rest) = blueprint.split_once(&format!("{open}\n")).unwrap();
    let (on, rest) = rest
        .split_once("  # {% else +%}\n")
        .ok_or("no `{% else +%}` line")?;
    let (off, after) = rest
        .split_once("  # {% endif +%}\n")
        .ok_or("no `{% endif +%}` line")?;
    for key in POINTERS {
        let pat = format!("{key}:");
        if before.contains(&pat) || after.contains(&pat) {
            return Err(format!("`{key}` appears outside the mail span"));
        }
        if !on.lines().any(|l| l.trim() == format!("{key}: {KEYOF}")) {
            return Err(format!("`{key}` is not `{KEYOF}` while mail is on"));
        }
        if !off.lines().any(|l| l.trim() == format!("{key}: null")) {
            return Err(format!("`{key}` is not `null` while mail is off"));
        }
    }
    Ok(())
}

/// Every email stage uses the global mail settings; the recovery one never reactivates an account.
fn email_stages(blueprint: &str) -> Check {
    let stages: Vec<Node> = entries(blueprint)
        .into_iter()
        .filter(|e| model(e) == "authentik_stages_email.emailstage")
        .collect();
    if stages.is_empty() {
        return Err("no email stage".into());
    }
    for stage in &stages {
        if attr(stage, "use_global_settings") != Some(&Node::Bool(true)) {
            return Err("an email stage lacks use_global_settings: true".into());
        }
    }
    let recovery = by_id(&stages, "agent-cloud-recovery-email")
        .ok_or("no agent-cloud-recovery-email stage")?;
    if attr(recovery, "activate_user_on_success") != Some(&Node::Bool(false)) {
        return Err("the recovery email stage lacks activate_user_on_success: false".into());
    }
    Ok(())
}

/// The enrollment flow starts with an invitation stage that refuses a flow without an invitation.
fn invitation_first(blueprint: &str) -> Check {
    let all = entries(blueprint);
    let first = all
        .iter()
        .filter(|e| model(e) == "authentik_flows.flowstagebinding")
        .filter_map(|e| e.get("identifiers"))
        .filter(|ids| {
            ids.get("target").and_then(Node::as_str) == Some("agent-cloud-enrollment-flow")
        })
        .min_by_key(|ids| {
            ids.get("order")
                .and_then(Node::as_str)
                .and_then(|o| o.parse::<i64>().ok())
                .unwrap_or(i64::MAX)
        })
        .ok_or("no enrollment binding")?;
    let stage_id = first
        .get("stage")
        .and_then(Node::as_str)
        .unwrap_or_default();
    let stage = by_id(&all, stage_id).ok_or(format!("no entry with id {stage_id}"))?;
    if model(stage) != "authentik_stages_invitation.invitationstage" {
        return Err(format!("the first enrollment stage is {}", model(stage)));
    }
    if attr(stage, "continue_flow_without_invitation") != Some(&Node::Bool(false)) {
        return Err("the invitation stage lacks continue_flow_without_invitation: false".into());
    }
    Ok(())
}

/// No entry links an enrollment flow, so the sign-in page offers no self sign-up.
fn no_enrollment_link(blueprint: &str) -> Check {
    if entries(blueprint)
        .iter()
        .any(|e| attr(e, "enrollment_flow").is_some())
    {
        return Err("an entry sets enrollment_flow".into());
    }
    Ok(())
}

/// The Phase 3 read-back task of the parsed playbook.
fn readback_task(doc: &[Node]) -> Option<&Node> {
    doc[0]
        .as_seq()
        .into_iter()
        .flatten()
        .find(|p| p.get("name").and_then(Node::as_str) == Some(PHASE3))
        .and_then(|p| p.get("tasks")?.as_seq())
        .into_iter()
        .flatten()
        .find(|t| {
            t.get("name")
                .and_then(Node::as_str)
                .is_some_and(|n| n.starts_with(READBACK))
        })
}

/// The program the read-back task sends on stdin.
pub(crate) fn readback_program(doc: &[Node]) -> Option<&str> {
    readback_task(doc)?
        .get("ansible.builtin.command")?
        .get("stdin")?
        .as_str()
}

/// The read-back task runs with `ak shell -c`, only outside check mode, changes nothing, registers a `_` name, and
/// ends with its MISS exit, which the verdict judges apart from any other exit.
fn readback_shape(playbook: &str) -> Check {
    let doc = yaml::parse(playbook, PLAYBOOK);
    let task = readback_task(&doc).ok_or("no read-back task in Phase 3")?;
    let argv: Vec<&str> = task
        .get("ansible.builtin.command")
        .and_then(|c| c.get("argv"))
        .and_then(Node::as_seq)
        .ok_or("the read-back has no argv")?
        .iter()
        .filter_map(Node::as_str)
        .collect();
    if !argv.ends_with(&["ak", "shell", "-c", "import sys; exec(sys.stdin.read())"]) {
        return Err(format!("the read-back argv is {argv:?}"));
    }
    if task.get("when").and_then(Node::as_str) != Some("not ansible_check_mode") {
        return Err("the read-back is not gated on not ansible_check_mode".into());
    }
    if task.get("changed_when") != Some(&Node::Bool(false)) {
        return Err("the read-back lacks changed_when: false".into());
    }
    // A miss is judged in the verdict, so the oidc-config step result names it; skipped in check mode, it counts as 0.
    if task.get("failed_when") != Some(&Node::Bool(false)) {
        return Err("the read-back lacks failed_when: false".into());
    }
    if !playbook.contains(MISS_VERDICT) || !playbook.contains(CRASH_VERDICT) {
        return Err("the verdict does not separate a MISS (exit 3) from any other exit".into());
    }
    if !readback_program(&doc)
        .unwrap_or_default()
        .contains(MISS_EXIT)
    {
        return Err(format!("the read-back does not run `{MISS_EXIT}`"));
    }
    let register = task
        .get("register")
        .and_then(Node::as_str)
        .unwrap_or_default();
    if !register.starts_with('_') {
        return Err(format!("the read-back registers `{register}`"));
    }
    Ok(())
}

const PASSWORD_POLICY: &str = "default-password-change-password-policy";

/// The recovery flow binds no user login stage, and every prompt stage asking for a `password` field validates it
/// with the image's password-change policy (`!Find [authentik_policies_password.passwordpolicy, [name, <policy>]]`;
/// the reader drops the tag and keeps the sequence).
fn recovery_safe(blueprint: &str) -> Check {
    let all = entries(blueprint);
    for ids in all
        .iter()
        .filter(|e| model(e) == "authentik_flows.flowstagebinding")
        .filter_map(|e| e.get("identifiers"))
        .filter(|ids| ids.get("target").and_then(Node::as_str) == Some("agent-cloud-recovery-flow"))
    {
        let stage = ids.get("stage").and_then(Node::as_str).unwrap_or_default();
        if by_id(&all, stage)
            .is_some_and(|s| model(s) == "authentik_stages_user_login.userloginstage")
        {
            return Err(format!("the recovery flow binds the login stage {stage}"));
        }
    }
    let want = Node::Seq(vec![
        Node::Str("authentik_policies_password.passwordpolicy".into()),
        Node::Seq(vec![
            Node::Str("name".into()),
            Node::Str(PASSWORD_POLICY.into()),
        ]),
    ]);
    let mut checked = 0;
    for stage in all
        .iter()
        .filter(|e| model(e) == "authentik_stages_prompt.promptstage")
    {
        let asks_password = attr(stage, "fields")
            .and_then(Node::as_seq)
            .into_iter()
            .flatten()
            .filter_map(Node::as_str)
            .filter_map(|id| by_id(&all, id))
            .any(|f| attr(f, "field_key").and_then(Node::as_str) == Some("password"));
        if !asks_password {
            continue;
        }
        checked += 1;
        let listed = attr(stage, "validation_policies")
            .and_then(Node::as_seq)
            .is_some_and(|p| p.contains(&want));
        if !listed {
            let id = stage.get("id").and_then(Node::as_str).unwrap_or_default();
            return Err(format!(
                "prompt stage {id} does not validate with {PASSWORD_POLICY}"
            ));
        }
    }
    if checked != 2 {
        return Err(format!(
            "want 2 prompt stages asking for a password, found {checked}"
        ));
    }
    Ok(())
}

#[test]
fn recovery_never_logs_in_and_new_passwords_meet_the_policy() {
    let real = text::read(BLUEPRINT);
    recovery_safe(&real).unwrap();
    let login = "  - model: authentik_stages_user_login.userloginstage\n    id: agent-cloud-recovery-user-login\n    identifiers:\n      name: agent-cloud-recovery-user-login\n  - model: authentik_flows.flowstagebinding\n    identifiers:\n      target: !KeyOf agent-cloud-recovery-flow\n      stage: !KeyOf agent-cloud-recovery-user-login\n      order: 100\n";
    // A login stage bound into the recovery flow.
    refuses(
        recovery_safe,
        &real,
        "  # ── Enrollment flow",
        &format!("{login}  # ── Enrollment flow"),
    );
    // The policy missing from either prompt stage, or a different policy named.
    let find = format!(
        "        - !Find [authentik_policies_password.passwordpolicy, [name, {PASSWORD_POLICY}]]\n"
    );
    let recovery = format!(
        "        - !KeyOf agent-cloud-recovery-field-password-repeat\n      validation_policies:\n{find}"
    );
    refuses(
        recovery_safe,
        &real,
        &recovery,
        "        - !KeyOf agent-cloud-recovery-field-password-repeat\n      validation_policies: []\n",
    );
    let enrollment = format!(
        "        - !KeyOf agent-cloud-enrollment-field-password-repeat\n      validation_policies:\n{find}"
    );
    refuses(
        recovery_safe,
        &real,
        &enrollment,
        "        - !KeyOf agent-cloud-enrollment-field-password-repeat\n",
    );
    refuses(
        recovery_safe,
        &real,
        &format!("[name, {PASSWORD_POLICY}]"),
        "[name, default-password-change-password]",
    );
}

const DENY_POLICY: &str = "agent-cloud-recovery-account-unusable";
const DENY_BINDING: &str = "agent-cloud-recovery-binding-deny-unusable";

/// The order of the recovery flow's binding of the stage `stage`, and that binding.
fn recovery_order<'a>(all: &'a [Node], stage: &str) -> Option<(i64, &'a Node)> {
    all.iter()
        .filter(|e| model(e) == "authentik_flows.flowstagebinding")
        .find_map(|b| {
            let ids = b.get("identifiers")?;
            if ids.get("target")?.as_str()? != "agent-cloud-recovery-flow"
                || ids.get("stage")?.as_str()? != stage
            {
                return None;
            }
            Some((ids.get("order")?.as_str()?.parse().ok()?, b))
        })
}

/// Before the user write, the recovery flow reaches a deny stage whose binding is evaluated when the flow gets there
/// (not on plan) and carries the account check: an enabled, not negated binding of an expression policy that is true
/// for a missing or disabled account and reloads an active one (the blueprint's policy comment says why).
fn refuses_unusable_before_write(blueprint: &str) -> Check {
    let all = entries(blueprint);
    let (prompt, _) = recovery_order(&all, "agent-cloud-recovery-prompt-password")
        .ok_or("the recovery flow binds no new-password prompt")?;
    let (write, _) = recovery_order(&all, "agent-cloud-recovery-user-write")
        .ok_or("the recovery flow binds no user write")?;
    let (deny, binding) = recovery_order(&all, "agent-cloud-recovery-deny-unusable")
        .ok_or("the recovery flow binds no deny stage")?;
    if by_id(&all, "agent-cloud-recovery-deny-unusable").map(model)
        != Some("authentik_stages_deny.denystage")
    {
        return Err("agent-cloud-recovery-deny-unusable is not a deny stage".into());
    }
    if !(prompt < deny && deny < write) {
        return Err(format!(
            "the deny stage is at order {deny}, not between the prompt ({prompt}) and the write ({write})"
        ));
    }
    if binding.get("id").and_then(Node::as_str) != Some(DENY_BINDING) {
        return Err(format!("the deny stage's binding is not `{DENY_BINDING}`"));
    }
    if attr(binding, "evaluate_on_plan") != Some(&Node::Bool(false))
        || attr(binding, "re_evaluate_policies") != Some(&Node::Bool(true))
    {
        return Err(
            "the deny binding is not evaluated when the flow reaches it, and only then".into(),
        );
    }
    let bound = all.iter().any(|e| {
        model(e) == "authentik_policies.policybinding"
            && e.get("identifiers").is_some_and(|i| {
                i.get("policy").and_then(Node::as_str) == Some(DENY_POLICY)
                    && i.get("target").and_then(Node::as_str) == Some(DENY_BINDING)
            })
            && attr(e, "negate") == Some(&Node::Bool(false))
            && attr(e, "enabled") == Some(&Node::Bool(true))
            && attr(e, "failure_result") == Some(&Node::Bool(true))
    });
    if !bound {
        return Err(format!(
            "`{DENY_POLICY}` is not bound, enabled, not negated, with failure_result true, to the deny binding"
        ));
    }
    deny_expression(&all).map(|_| ())
}

/// The account check's expression.
fn deny_expression(all: &[Node]) -> Result<&str, String> {
    by_id(all, DENY_POLICY)
        .filter(|e| model(e) == "authentik_policies_expression.expressionpolicy")
        .and_then(|e| attr(e, "expression")?.as_str())
        .ok_or_else(|| format!("no expression policy `{DENY_POLICY}`"))
}

#[test]
fn recovery_refuses_a_disabled_account_before_the_write() {
    let real = text::read(BLUEPRINT);
    refuses_unusable_before_write(&real).unwrap();
    // The policy binding's attrs; `negate: false` and `enabled: true` also appear earlier in the file. The
    // `failure_result: true` line makes an error in the account check deny (the engine uses it instead of dropping the stage).
    let attrs = "deny-unusable\n      order: 0\n    attrs:\n      negate: false\n      enabled: true\n      timeout: 30\n      failure_result: true";
    for (from, to) in [
        // The bound stage not a deny stage; the deny stage after the write, or before the new password is asked.
        (
            "model: authentik_stages_deny.denystage",
            "model: authentik_stages_dummy.dummystage",
        ),
        ("order: 35", "order: 45"),
        ("order: 35", "order: 25"),
        // Evaluated on plan, when no user is known, or never re-evaluated.
        ("evaluate_on_plan: false", "evaluate_on_plan: true"),
        (
            "evaluate_on_plan: false\n      re_evaluate_policies: true",
            "evaluate_on_plan: false\n      re_evaluate_policies: false",
        ),
        // The policy binding negated, disabled, or bound elsewhere.
        (attrs, &attrs.replace("negate: false", "negate: true")),
        (attrs, &attrs.replace("enabled: true", "enabled: false")),
        // An error in the check not made to deny: `failure_result` false, or the line absent (the engine's default).
        (
            attrs,
            &attrs.replace("failure_result: true", "failure_result: false"),
        ),
        (attrs, &attrs.replace("\n      failure_result: true", "")),
        (
            "target: !KeyOf agent-cloud-recovery-binding-deny-unusable",
            "target: !KeyOf agent-cloud-recovery-binding-identification",
        ),
    ] {
        refuses(refuses_unusable_before_write, &real, from, to);
    }
}

/// The account check as it stood before the fix: no `try`, so an error raised inside it stops the expression.
const PRE_FIX_EXPRESSION: &str = "user = request.user\ncurrent = ak_user_by(pk=user.pk) if user.pk else None\nif current is None or not current.is_active:\n    return True\nuser.refresh_from_db()\nreturn False";

/// Runs the account check's expression under `python3` for one account state and returns (result, reloaded):
/// `pk` is the restored user's key, `stored` the account's `is_active` in the database (`None`: no such account).
/// `raises` makes `ak_user_by` (`"lookup"`) or `refresh_from_db` (`"reload"`) raise a `RuntimeError`. `Err` carries
/// the child's output when it exits non-zero, which is what an expression does when it raises and nothing catches it.
fn run_deny_expression(
    expression: &str,
    pk: Option<i64>,
    stored: Option<bool>,
    raises: Option<&str>,
) -> Result<(bool, bool), String> {
    let home = tempfile::TempDir::new().expect("a temp dir");
    let body: String = expression.lines().map(|l| format!("    {l}\n")).collect();
    let pk = pk.map_or("None".to_owned(), |p| p.to_string());
    let stored = stored.map_or("None".to_owned(), |a| {
        if a { "True".into() } else { "False".into() }
    });
    let lookup = if raises == Some("lookup") {
        "    raise RuntimeError('lookup')\n"
    } else {
        ""
    };
    let reload = if raises == Some("reload") {
        "        raise RuntimeError('reload')\n"
    } else {
        ""
    };
    let program = format!(
        "class U:\n    def __init__(self, pk, active): self.pk, self.is_active, self.reloaded = pk, active, False\n    def refresh_from_db(self):\n{reload}        self.reloaded = True\nclass R: pass\nrequest = R()\nrequest.user = U({pk}, True)\nstored = {stored}\ndef ak_user_by(pk):\n{lookup}    return None if stored is None or pk != request.user.pk else U(pk, stored)\ndef check():\n{body}print(check(), request.user.reloaded)\n"
    );
    let mut cmd = process::scrubbed("python3", home.path());
    cmd.args(["-I", "-c", &program]);
    let out = process::run_for(&mut cmd, Duration::from_secs(30));
    if !out.status.success() {
        return Err(process::output_text(&out));
    }
    match String::from_utf8_lossy(&out.stdout).trim() {
        "True False" => Ok((true, false)),
        "False True" => Ok((false, true)),
        "True True" => Ok((true, true)),
        "False False" => Ok((false, false)),
        other => panic!("unexpected output `{other}`"),
    }
}

#[test]
fn the_account_check_denies_a_disabled_or_missing_account_and_reloads_an_active_one() {
    let all = entries(&text::read(BLUEPRINT));
    let expression = deny_expression(&all).unwrap();
    // (restored pk, stored is_active) -> (deny, reloaded)
    for (pk, stored, want) in [
        (Some(7), Some(true), (false, true)),
        (Some(7), Some(false), (true, false)),
        (Some(7), None, (true, false)),
        (None, Some(true), (true, false)),
    ] {
        assert_eq!(
            run_deny_expression(expression, pk, stored, None),
            Ok(want),
            "pk {pk:?}, stored is_active {stored:?}"
        );
    }
    // An error while the account is looked up, or reloaded, denies, even for an active account: the except returns True.
    for raises in ["lookup", "reload"] {
        assert_eq!(
            run_deny_expression(expression, Some(7), Some(true), Some(raises)),
            Ok((true, false)),
            "an active account whose {raises} raises"
        );
    }
    // Near miss: the pre-fix shape has no except, so the raise ends the run and gives no result, which is not a deny
    // either. Without a raise it still answers as before the fix, so the failure comes from the raise alone.
    assert_eq!(
        run_deny_expression(PRE_FIX_EXPRESSION, Some(7), Some(true), None),
        Ok((false, true))
    );
    for raises in ["lookup", "reload"] {
        let err = run_deny_expression(PRE_FIX_EXPRESSION, Some(7), Some(true), Some(raises))
            .expect_err("the pre-fix check gave a result although its lookup or reload raised");
        assert!(
            err.contains(&format!("RuntimeError: {raises}")),
            "the run failed for another reason: {err}"
        );
    }
    // The pre-fix shape: a check that trusts the restored object's own flag would let a disabled account through.
    let trusting = "return not request.user.is_active";
    assert_eq!(
        run_deny_expression(trusting, Some(7), Some(false), None),
        Ok((false, false))
    );
}

#[track_caller]
fn refuses(check: fn(&str) -> Check, real: &str, from: &str, to: &str) {
    assert!(
        real.contains(from),
        "the mutation source `{from}` is not in the file"
    );
    let mutated = real.replacen(from, to, 1);
    assert!(
        check(&mutated).is_err(),
        "the check accepted `{from}` -> `{to}`"
    );
}

#[test]
fn the_blueprint_is_placed_and_applied_first() {
    let real = text::read(PLAYBOOK);
    placed_and_first(&real).unwrap();
    refuses(placed_and_first, &real, &format!("      - {FILE}\n"), "");
    refuses(placed_and_first, &real, &format!("(['{FILE}'] + "), "(");
}

#[test]
fn the_pointers_follow_mail_and_nothing_else() {
    let real = text::read(BLUEPRINT);
    pointers_follow_mail(&real).unwrap();
    // A different condition (the STARTTLS setting decides nothing).
    refuses(
        pointers_follow_mail,
        &real,
        "(smtp_host |",
        "(smtp_starttls |",
    );
    // A pointer set while mail is off.
    refuses(
        pointers_follow_mail,
        &real,
        "recovery_flow: null",
        &format!("recovery_flow: {KEYOF}"),
    );
    refuses(
        pointers_follow_mail,
        &real,
        "flow_recovery: null",
        &format!("flow_recovery: {KEYOF}"),
    );
    // A pointer that is not the recovery flow while mail is on.
    refuses(
        pointers_follow_mail,
        &real,
        &format!("flow_recovery: {KEYOF}"),
        "flow_recovery: null",
    );
    // A pointer outside the span.
    refuses(
        pointers_follow_mail,
        &real,
        "      pretend_user_exists: true\n",
        "      pretend_user_exists: true\n      recovery_flow: null\n",
    );
    // A second if span.
    refuses(
        pointers_follow_mail,
        &real,
        "  # {% else +%}\n",
        "  # {% else +%}\n  # {% if true +%}\n",
    );
}

#[test]
fn every_email_stage_uses_the_global_settings() {
    let real = text::read(BLUEPRINT);
    email_stages(&real).unwrap();
    refuses(
        email_stages,
        &real,
        "      use_global_settings: true",
        "      use_global_settings: false",
    );
    refuses(
        email_stages,
        &real,
        "      activate_user_on_success: false",
        "      activate_user_on_success: true",
    );
}

#[test]
fn enrollment_starts_with_a_required_invitation() {
    let real = text::read(BLUEPRINT);
    invitation_first(&real).unwrap();
    refuses(
        invitation_first,
        &real,
        "      continue_flow_without_invitation: false",
        "      continue_flow_without_invitation: true",
    );
    // The prompt bound before the invitation.
    refuses(
        invitation_first,
        &real,
        "      stage: !KeyOf agent-cloud-enrollment-prompt\n      order: 20",
        "      stage: !KeyOf agent-cloud-enrollment-prompt\n      order: 5",
    );
}

#[test]
fn no_entry_links_an_enrollment_flow() {
    let real = text::read(BLUEPRINT);
    no_enrollment_link(&real).unwrap();
    refuses(
        no_enrollment_link,
        &real,
        "      pretend_user_exists: true\n",
        "      pretend_user_exists: true\n      enrollment_flow: !KeyOf agent-cloud-enrollment-flow\n",
    );
}

#[test]
fn the_readback_is_read_only_and_skipped_in_check_mode() {
    let real = text::read(PLAYBOOK);
    readback_shape(&real).unwrap();
    // A MISS merged back into any non-zero exit, a crash clause that also takes the MISS exit, a MISS exit of 1.
    for (from, to) in [
        (
            MISS_VERDICT,
            "if (_recovery_flows_readback.rc | default(0)) != 0 else [])",
        ),
        (
            CRASH_VERDICT,
            "if (_recovery_flows_readback.rc | default(0)) not in [0] else []) }}",
        ),
        (MISS_EXIT, "sys.exit(1 if misses else 0)"),
    ] {
        refuses(readback_shape, &real, from, to);
    }
    let block = text::task_block(&real, READBACK);
    let mutate = |from: &str, to: &str| {
        assert!(
            block.contains(from),
            "`{from}` is not in the read-back task"
        );
        real.replacen(&block, &block.replacen(from, to, 1), 1)
    };
    for (from, to) in [
        ("ak, shell, -c,", "ak, shell,"),
        ("      when: not ansible_check_mode", "      when: true"),
        ("      changed_when: false", "      changed_when: true"),
        ("register: _recovery", "register: recovery"),
        ("      failed_when: false", "      failed_when: true"),
    ] {
        assert!(
            readback_shape(&mutate(from, to)).is_err(),
            "accepted `{from}` -> `{to}`"
        );
    }
}

/// The two live checkers of Phase 3 and their templates (AC-1159).
const CHECKERS: [(&str, &str); 2] = [
    (
        "Blueprint verify: custom blueprints applied, declared accounts present/absent",
        "verify-users.py.j2",
    ),
    (
        "Promotion verify (prod): live OIDC redirect_uris match intent",
        "verify-oidc.py.j2",
    ),
];

/// Each live checker is rendered by a template lookup onto the exec's stdin and runs in check mode too, so a dry run
/// runs this run's checker; nothing hands it over through a file under /tmp, which a template task skips under --check
/// (AC-1159).
fn checkers_render_onto_stdin(playbook: &str) -> Check {
    if playbook.contains("/tmp/verify-") {
        return Err("a checker is still handed over through /tmp".into());
    }
    for (name, template) in CHECKERS {
        let block = text::task_block(playbook, name);
        let stdin = format!(
            "        stdin: \"{{{{ lookup('ansible.builtin.template', playbook_dir ~ \
             '/../services/authentik/deployment/templates/{template}') }}}}\""
        );
        if !block.lines().any(|l| l == stdin) {
            return Err(format!("`{name}` does not read {template} on stdin"));
        }
        if !block.lines().any(|l| l == "      check_mode: false") {
            return Err(format!("`{name}` lacks check_mode: false"));
        }
    }
    Ok(())
}

#[test]
fn the_live_checkers_render_onto_stdin_in_check_mode() {
    let real = text::read(PLAYBOOK);
    checkers_render_onto_stdin(&real).unwrap();
    for (name, template) in CHECKERS {
        let block = text::task_block(&real, name);
        for (from, to) in [
            ("      check_mode: false", "      # check_mode: false"),
            ("      check_mode: false", "        check_mode: false"),
            (template, "verify-other.py.j2"),
            (
                "        stdin: ",
                "        dest: /tmp/verify-users.py\n        stdin: ",
            ),
        ] {
            assert!(block.contains(from), "`{from}` is not in `{name}`");
            let mutated = real.replacen(&block, &block.replacen(from, to, 1), 1);
            assert!(
                checkers_render_onto_stdin(&mutated).is_err(),
                "accepted `{from}` -> `{to}` in `{name}`"
            );
        }
    }
}
