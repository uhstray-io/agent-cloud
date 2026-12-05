//! The static tier of the authentik outbound mail (AC-1125): the shape of what the deployment renders and checks.
//!
//! - `platform/services/authentik/deployment/templates/env.j2` holds exactly one `{% if <MAIL_ON> %}` span, and the seven
//!   `AUTHENTIK_EMAIL__` names (HOST, PORT, USERNAME, PASSWORD, USE_TLS, FROM, TIMEOUT) appear only inside it. PASSWORD is
//!   `{{ secrets.authentik_smtp_token }}`, and USE_TLS reads `smtp_starttls`, true when the setting is unset.
//! - The username regex that Phase 1 applies to env.j2 (the source of the collision guard's USERNAME declarations) matches no
//!   `AUTHENTIK_EMAIL__` name, because the USERNAME line has no default for it to match.
//! - Phase 1's play vars gate `_shared_reads` on MAIL_ON, reading `authentik_smtp_token` from `smtp` and no other key, and no
//!   secret declaration names that token.
//! - The SMTP guard as the first task of every play that reads a mail setting is checked repo-wide by
//!   `suite/smtp_guard_coverage.rs`, not here.
//! - Phase 3's local mail proof runs only on a local-dev inventory, in a real run, while mail is on, and not on the
//!   workstation-direct genesis path (`local_compose_cmd` set). Its three tasks run in order: the time, the send from
//!   `authentik-worker`, and the catcher read with the fixed URL, subject and that time. None is `no_log`. The skip report
//!   right before it names the genesis path and carries the same mail, inventory and check-mode gates, with
//!   `local_compose_cmd is defined`.
//! - Phase 3's production test mail (AC-1486) sits right after the local proof. Its block runs only while mail is on,
//!   `mail_test_send` is true and the inventory is not local-dev. Inside, in order: an assert that `smtp_test_recipient`
//!   is not blank (no `when`, so it runs in check mode too), a check-mode report, the send from `authentik-worker` to
//!   `smtp_test_recipient` gated on `not ansible_check_mode`, and a result line with the same gate. None is `no_log`.
//! - `compose.local.yml` gives the worker the `local-dev` network, and `compose.yml` names no `local-dev`.
//!
//! Structural only: the files are read as text and as YAML. Each check that matches by an anchor has a near-miss fixture or a
//! mutated copy of the real text or node, and must refuse it. The playbook tier (authentik_mail_playbook.rs) renders the
//! template and runs the proof.

use crate::credential_leaks::{INCLUDE_SHORTS, include_target};
use agent_cloud_tests::text;
use agent_cloud_tests::yaml::{self, Node};
use regex::Regex;

pub(crate) const PLAYBOOK: &str = "platform/playbooks/deploy-authentik.yml";
pub(crate) const ENV: &str = "platform/services/authentik/deployment/templates/env.j2";
const COMPOSE: &str = "platform/services/authentik/deployment/compose.yml";
const COMPOSE_LOCAL: &str = "platform/services/authentik/deployment/compose.local.yml";
const DECLARATIONS: &str = "platform/playbooks/vars/secret-declarations/authentik.yml";
const PHASE1: &str = "Phase 1: Place repo + manage authentik secrets";
pub(crate) const PHASE3: &str = "Phase 3: Verify authentik";
pub(crate) const PROOF: &str =
    "Local mail proof: send Authentik's test mail and find it in the catcher";
/// The production test mail block (AC-1486), right after the proof: one opt-in send to the inventory's recipient.
pub(crate) const PROD: &str =
    "Production test mail: send Authentik's test mail to the inventory's recipient";
/// The three gates of the production block, in the order the playbook writes them: mail on, opted in, not local-dev.
const PROD_GATES: [&str; 3] = [
    MAIL_ON,
    "mail_test_send | default(false) | bool",
    "not (groups['all'] | local_dev_inventory)",
];
/// The production send's argv: from the worker, to the inventory's recipient.
const PROD_ARGV: [&str; 6] = [
    "{{ _engine }}",
    "exec",
    "authentik-worker",
    "ak",
    "test_email",
    "{{ smtp_test_recipient | string | trim }}",
];
/// The skip report that sits right before the proof: the proof is skipped on the workstation-direct genesis path.
pub(crate) const SKIP: &str = "Local mail proof: skipped on the workstation-direct genesis path";
/// The genesis gate of the proof: absent on the workstation-direct genesis path, which passes `local_compose_cmd`.
const NOT_GENESIS: &str = "local_compose_cmd is not defined";
/// The four gates of the skip report: the proof's three, and the genesis path it reports.
const SKIP_GATES: [&str; 4] = [
    MAIL_ON,
    "groups['all'] | local_dev_inventory",
    "not ansible_check_mode",
    "local_compose_cmd is defined",
];
/// The condition that turns mail on: `smtp_host` set and not empty. `default('', true)` reads undefined and null as empty.
const MAIL_ON: &str = "(smtp_host | default('', true) | string) | length > 0";
/// The whole `_shared_reads` expression of Phase 1, after its folded lines are joined with single spaces: the SMTP token,
/// read only while mail is on.
fn shared_reads_expr() -> String {
    format!(
        "{{{{ [{{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token']}}] if {MAIL_ON} else [] }}}}"
    )
}
/// The four gates of the proof, in the order the playbook writes them.
const PROOF_GATES: [&str; 4] = [
    MAIL_ON,
    "groups['all'] | local_dev_inventory",
    "not ansible_check_mode",
    NOT_GENESIS,
];
/// The recipient the proof makes for its run: unique to the run, so a message an earlier or another run left in the shared
/// catcher, to the sender or to another proof recipient, does not match.
const RECIPIENT_EXPR: &str = "mail-proof-{{ now(utc=true).strftime('%Y%m%d%H%M%S%f') }}-{{ 1000000 | random }}@{{ smtp_from_address | string | split('@') | last }}";
/// The send's argv: from the worker, to the recipient made for the run.
const SEND_ARGV: [&str; 6] = [
    "{{ _engine }}",
    "exec",
    "authentik-worker",
    "ak",
    "test_email",
    "{{ _authentik_mail_recipient }}",
];
/// The seven names env.j2 writes inside the mail span, without their prefix.
const MAIL_NAMES: [&str; 7] = [
    "HOST", "PORT", "USERNAME", "PASSWORD", "USE_TLS", "FROM", "TIMEOUT",
];
/// The regex Phase 1 applies to env.j2 (`_uname_decls` in deploy-authentik.yml), as it is written there.
const USERNAME_REGEX: &str =
    r#"([A-Z0-9_]*USERNAME)=\{\{\s*([a-z0-9_]+)\s*\|\s*default\('([^']*)'\)"#;

/// One `{% if <condition> %}` … `{% endif %}` span of a template. `start..end` is the whole span, including the newline after
/// `{% endif %}`, which trim_blocks drops, so cutting the range leaves what the template renders with the span off.
pub(crate) struct Span {
    condition: String,
    body: String,
    start: usize,
    end: usize,
}

fn if_spans(template: &str) -> Vec<Span> {
    let re = Regex::new(r"(?s)\{%\s*if\s+(.*?)\s*%\}(.*?)\{%\s*endif\s*%\}\n?")
        .expect("the span pattern compiles");
    re.captures_iter(template)
        .map(|c| {
            let whole = c.get(0).expect("a match has a whole");
            Span {
                condition: c[1].to_owned(),
                body: c[2].to_owned(),
                start: whole.start(),
                end: whole.end(),
            }
        })
        .collect()
}

/// The one span of `template` whose condition is exactly MAIL_ON; panics when there is not exactly one.
pub(crate) fn mail_span(template: &str) -> Span {
    let mut spans: Vec<Span> = if_spans(template)
        .into_iter()
        .filter(|span| span.condition == MAIL_ON)
        .collect();
    assert_eq!(
        spans.len(),
        1,
        "the template must hold exactly one span whose condition is `{MAIL_ON}`"
    );
    spans.remove(0)
}

/// The template with `span` cut out: what it renders with the mail condition false.
pub(crate) fn without(template: &str, span: &Span) -> String {
    format!("{}{}", &template[..span.start], &template[span.end..])
}

/// Every `AUTHENTIK_EMAIL__<NAME>` name in `text`, sorted, one entry per occurrence: a name written twice appears twice,
/// so the list equals [`expected_names`] only when each of the seven is written exactly once.
fn email_names(text: &str) -> Vec<String> {
    let mut names: Vec<String> = Regex::new(r"AUTHENTIK_EMAIL__([A-Z_]+)")
        .expect("the name pattern compiles")
        .captures_iter(text)
        .map(|c| c[1].to_owned())
        .collect();
    names.sort();
    names
}

fn expected_names() -> Vec<String> {
    let mut names: Vec<String> = MAIL_NAMES.iter().map(|name| (*name).to_owned()).collect();
    names.sort();
    names
}

/// The text after the first `=` on the line whose key is exactly `key`, or None. Exact: a name that only starts with
/// `key` (a suffix such as `_OLD`) is another key.
fn value_of(text: &str, key: &str) -> Option<String> {
    text.lines().find_map(|line| {
        let (name, value) = line.split_once('=')?;
        (name == key).then(|| value.to_owned())
    })
}

/// The env names the Phase 1 username regex captures from `template`, in order.
fn username_names(template: &str) -> Vec<String> {
    Regex::new(USERNAME_REGEX)
        .expect("the username pattern compiles")
        .captures_iter(template)
        .map(|c| c[1].to_owned())
        .collect()
}

/// A YAML document, its first one; `Null` when there is none.
fn load(text: &str, origin: &str) -> Node {
    yaml::parse(text, origin)
        .into_iter()
        .next()
        .unwrap_or(Node::Null)
}

fn playbook() -> Node {
    load(&text::read(PLAYBOOK), PLAYBOOK)
}

/// The play of the deploy playbook called `name`.
fn play<'a>(plays: &'a Node, name: &str) -> &'a Node {
    plays
        .as_seq()
        .unwrap_or_else(|| panic!("{PLAYBOOK}: not a play list"))
        .iter()
        .find(|play| play.get("name").and_then(Node::as_str) == Some(name))
        .unwrap_or_else(|| panic!("{PLAYBOOK}: no play named `{name}`"))
}

fn tasks(play: &Node) -> &[Node] {
    play.get("tasks")
        .and_then(Node::as_seq)
        .unwrap_or_else(|| panic!("a play has no task list"))
}

fn task_name(task: &Node) -> Option<&str> {
    task.get("name").and_then(Node::as_str)
}

/// The task called `name`; panics when no task of `tasks` has that name.
fn named<'a>(tasks: &'a [Node], name: &str) -> &'a Node {
    tasks
        .iter()
        .find(|task| task_name(task) == Some(name))
        .unwrap_or_else(|| panic!("no task named `{name}`"))
}

/// `text` with each run of whitespace (a folded scalar's line breaks included) written as one space.
fn squash(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// The `_shared_reads` value of a play or mapping, squashed, or None when it has none.
fn shared_reads(play: &Node) -> Option<String> {
    play.get("vars")
        .and_then(|vars| vars.get("_shared_reads"))
        .and_then(Node::as_str)
        .map(squash)
}

fn strings(node: Option<&Node>) -> Vec<&str> {
    node.and_then(Node::as_seq)
        .map(|items| items.iter().filter_map(Node::as_str).collect())
        .unwrap_or_default()
}

fn children(task: &Node) -> Vec<Node> {
    task.get("block")
        .and_then(Node::as_seq)
        .map(<[Node]>::to_vec)
        .unwrap_or_default()
}

/// `node` with `key` set to `value`: replaced when present, added at the end when not.
fn with_key(node: &Node, key: &str, value: Node) -> Node {
    let Node::Map(entries) = node else {
        panic!("a task is a mapping");
    };
    let mut entries = entries.clone();
    match entries.iter_mut().find(|(k, _)| k.as_str() == Some(key)) {
        Some(slot) => slot.1 = value,
        None => entries.push((Node::Str(key.to_owned()), value)),
    }
    Node::Map(entries)
}

/// A YAML sequence of the strings `items`.
fn seq_of(items: &[&str]) -> Node {
    Node::Seq(
        items
            .iter()
            .map(|item| Node::Str((*item).to_owned()))
            .collect(),
    )
}

/// The problems with the Phase 3 local mail proof: a `when` that lacks a gate, a block that does not take the time, send and
/// read in that order with the expected arguments and the fixed catcher URL, or a `no_log`. Empty when the task is as it
/// must be.
fn proof_problems(task: &Node) -> Vec<String> {
    let mut problems = Vec::new();
    let when = strings(task.get("when"));
    for gate in PROOF_GATES {
        if !when.contains(&gate) {
            problems.push(format!("`when` does not hold `{gate}`"));
        }
    }
    // The whole list, read raw: a condition beyond the four gates (an always-false one would skip the proof) and an entry
    // that is not a string are refused, not filtered out.
    let raw = task.get("when").and_then(Node::as_seq).unwrap_or_default();
    if raw.len() != PROOF_GATES.len() || raw.iter().any(|gate| gate.as_str().is_none()) {
        problems.push(format!(
            "`when` holds {} entries, not exactly the {} gates",
            raw.len(),
            PROOF_GATES.len()
        ));
    }
    let kids = children(task);
    if kids.len() != 3 {
        problems.push(format!("the block holds {} tasks, not 3", kids.len()));
        return problems;
    }
    let (since, send, read) = (&kids[0], &kids[1], &kids[2]);
    let fact = |key: &str| {
        since
            .get("ansible.builtin.set_fact")
            .and_then(|set| set.get(key))
    };
    if fact("_authentik_mail_since").is_none() {
        problems.push("the first task is not a set_fact of `_authentik_mail_since`".to_owned());
    }
    if fact("_authentik_mail_recipient").and_then(Node::as_str) != Some(RECIPIENT_EXPR) {
        problems.push(format!(
            "the first task does not set `_authentik_mail_recipient` to `{RECIPIENT_EXPR}`"
        ));
    }
    let argv = strings(
        send.get("ansible.builtin.command")
            .and_then(|command| command.get("argv")),
    );
    if argv != SEND_ARGV {
        problems.push(format!("the send's argv is {argv:?}"));
    }
    let expand = send
        .get("ansible.builtin.command")
        .and_then(|command| command.get("expand_argument_vars"));
    if !matches!(expand, Some(Node::Bool(false))) {
        problems.push("the send does not set `expand_argument_vars: false`".to_owned());
    }
    if include_target(read, &INCLUDE_SHORTS) != Some("tasks/assert-mail-captured.yml") {
        problems.push("the last task does not include tasks/assert-mail-captured.yml".to_owned());
    }
    let var = |key: &str| {
        read.get("vars")
            .and_then(|vars| vars.get(key))
            .and_then(Node::as_str)
    };
    if var("mail_captured_recipient") != Some("{{ _authentik_mail_recipient }}") {
        problems.push(
            "the catcher read does not look for the recipient `_authentik_mail_recipient`"
                .to_owned(),
        );
    }
    if var("mail_captured_subject") != Some("authentik Test-Email") {
        problems.push(
            "the catcher read does not look for the subject `authentik Test-Email`".to_owned(),
        );
    }
    if var("mail_captured_api_url") != Some("http://mailpit:8025") {
        problems.push("the catcher read does not take the URL `http://mailpit:8025`".to_owned());
    }
    if var("mail_captured_since") != Some("{{ _authentik_mail_since }}") {
        problems.push(
            "the catcher read does not take the time from `_authentik_mail_since`".to_owned(),
        );
    }
    for node in std::iter::once(task).chain(kids.iter()) {
        if node.get("no_log").is_some() {
            problems.push(format!(
                "`no_log` on `{}`",
                task_name(node).unwrap_or("a task")
            ));
        }
    }
    problems
}

/// The problems with the Phase 3 skip report: a task that is not a debug, a `when` other than the four `SKIP_GATES` in
/// order, a message that does not name the workstation-direct genesis path, or a `no_log`. Empty when it is as it must be.
fn skip_problems(task: &Node) -> Vec<String> {
    let mut problems = Vec::new();
    let Some(debug) = task.get("ansible.builtin.debug") else {
        problems.push("the skip report is not an `ansible.builtin.debug` task".to_owned());
        return problems;
    };
    let when = strings(task.get("when"));
    if when != SKIP_GATES {
        problems.push(format!(
            "the skip report's `when` is {when:?}, not the four gates ending in `local_compose_cmd is defined`"
        ));
    }
    let msg = debug.get("msg").and_then(Node::as_str).unwrap_or_default();
    if !msg.starts_with("Local mail proof skipped: workstation-direct genesis") {
        problems
            .push("the skip report does not name the workstation-direct genesis path".to_owned());
    }
    if task.get("no_log").is_some() {
        problems.push("`no_log` on the skip report".to_owned());
    }
    problems
}

/// The problems with the production test mail block: a `when` other than exactly the three `PROD_GATES`, a block that does
/// not hold the recipient assert, the check-mode report, the send and the result in that order with their gates, a send
/// whose argv does not read `smtp_test_recipient`, or a `no_log`. Empty when it is as it must be.
fn prod_problems(task: &Node) -> Vec<String> {
    let mut problems = Vec::new();
    let raw = task.get("when").and_then(Node::as_seq).unwrap_or_default();
    let when = strings(task.get("when"));
    if when != PROD_GATES || raw.len() != PROD_GATES.len() {
        problems.push(format!(
            "the block's `when` is {when:?}, not exactly {PROD_GATES:?}"
        ));
    }
    let kids = children(task);
    if kids.len() != 4 {
        problems.push(format!("the block holds {} tasks, not 4", kids.len()));
        return problems;
    }
    let (check, report, send, result) = (&kids[0], &kids[1], &kids[2], &kids[3]);
    let that = strings(
        check
            .get("ansible.builtin.assert")
            .and_then(|assert| assert.get("that")),
    );
    if that != ["(smtp_test_recipient | default('', true) | string | trim) | length > 0"] {
        problems.push(format!(
            "the first task does not assert a non-blank `smtp_test_recipient`: {that:?}"
        ));
    }
    if check.get("when").is_some() {
        problems
            .push("the recipient assert has a `when`: it must run in check mode too".to_owned());
    }
    let fail_msg = check
        .get("ansible.builtin.assert")
        .and_then(|assert| assert.get("fail_msg"))
        .and_then(Node::as_str)
        .unwrap_or_default();
    if !fail_msg.contains("smtp_test_recipient") {
        problems
            .push("the recipient assert's message does not name `smtp_test_recipient`".to_owned());
    }
    let when_of = |node: &Node| node.get("when").and_then(Node::as_str).map(str::to_owned);
    if report.get("ansible.builtin.debug").is_none()
        || when_of(report).as_deref() != Some("ansible_check_mode")
    {
        problems.push("the second task is not a debug gated on `ansible_check_mode`".to_owned());
    }
    let argv = strings(
        send.get("ansible.builtin.command")
            .and_then(|command| command.get("argv")),
    );
    if argv != PROD_ARGV {
        problems.push(format!("the send's argv is {argv:?}"));
    }
    let expand = send
        .get("ansible.builtin.command")
        .and_then(|command| command.get("expand_argument_vars"));
    if !matches!(expand, Some(Node::Bool(false))) {
        problems.push("the send does not set `expand_argument_vars: false`".to_owned());
    }
    if when_of(send).as_deref() != Some("not ansible_check_mode") {
        problems.push("the send is not gated on `not ansible_check_mode`".to_owned());
    }
    if result.get("ansible.builtin.debug").is_none()
        || when_of(result).as_deref() != Some("not ansible_check_mode")
    {
        problems.push("the last task is not a debug gated on `not ansible_check_mode`".to_owned());
    }
    for node in std::iter::once(task).chain(kids.iter()) {
        if node.get("no_log").is_some() {
            problems.push(format!(
                "`no_log` on `{}`",
                task_name(node).unwrap_or("a task")
            ));
        }
    }
    problems
}

/// True when service `service` of compose file `doc` lists the network `network`.
fn joins(doc: &Node, service: &str, network: &str) -> bool {
    doc.get("services")
        .and_then(|services| services.get(service))
        .and_then(|svc| svc.get("networks"))
        .and_then(Node::as_seq)
        .is_some_and(|nets| nets.iter().any(|net| net.as_str() == Some(network)))
}

/// True when `text` names the SMTP token anywhere.
fn names_smtp_token(text: &str) -> bool {
    text.contains("authentik_smtp_token")
}

/// True when `text` names the `local-dev` network anywhere.
fn names_local_dev(text: &str) -> bool {
    text.contains("local-dev")
}

#[test]
fn the_mail_settings_sit_in_one_span_on_the_mail_condition_and_nowhere_else() {
    let env = text::read(ENV);
    let span = mail_span(&env);
    assert_eq!(
        email_names(&span.body),
        expected_names(),
        "the mail span holds each of the seven AUTHENTIK_EMAIL__ names exactly once"
    );
    assert!(
        email_names(&without(&env, &span)).is_empty(),
        "an AUTHENTIK_EMAIL__ name is written outside the mail span"
    );
}

#[test]
fn the_password_is_the_smtp_token_and_starttls_is_read_with_true_by_default() {
    let env = text::read(ENV);
    let body = mail_span(&env).body;
    assert_eq!(
        value_of(&body, "AUTHENTIK_EMAIL__PASSWORD").as_deref(),
        Some("{{ secrets.authentik_smtp_token }}")
    );
    assert_eq!(
        value_of(&body, "AUTHENTIK_EMAIL__USE_TLS").as_deref(),
        Some("{{ smtp_starttls | default(true) | bool | lower }}")
    );
}

#[test]
fn a_span_whose_condition_only_extends_the_mail_condition_is_not_the_mail_span() {
    let fixture = format!(
        "{{% if {MAIL_ON} and enable %}}\nAUTHENTIK_EMAIL__HOST={{{{ smtp_host }}}}\n{{% endif %}}\n"
    );
    assert!(
        if_spans(&fixture)
            .iter()
            .all(|span| span.condition != MAIL_ON),
        "a condition that extends MAIL_ON must not count as the mail span"
    );
    let exact =
        format!("{{% if {MAIL_ON} %}}\nAUTHENTIK_EMAIL__HOST={{{{ smtp_host }}}}\n{{% endif %}}\n");
    assert_eq!(
        mail_span(&exact).condition,
        MAIL_ON,
        "the exact condition is found"
    );
}

#[test]
fn a_name_with_one_underscore_or_in_lower_case_is_not_a_mail_name() {
    let fixture = "AUTHENTIK_EMAIL_HOST={{ smtp_host }}\nauthentik_email__port=587\n";
    assert!(
        email_names(fixture).is_empty(),
        "a single underscore or a lower-case prefix is not an AUTHENTIK_EMAIL__ name"
    );
}

/// A setting written twice is refused: `value_of` reads the first line only, so a second PASSWORD line would otherwise go
/// unseen.
#[test]
fn a_mail_setting_written_twice_is_refused() {
    let body = mail_span(&text::read(ENV)).body;
    let doubled = format!("{body}AUTHENTIK_EMAIL__PASSWORD=wrong\n");
    let names = email_names(&doubled);
    assert_eq!(
        names.iter().filter(|name| *name == "PASSWORD").count(),
        2,
        "the list keeps both PASSWORD lines"
    );
    assert_ne!(
        names,
        expected_names(),
        "a duplicate AUTHENTIK_EMAIL__PASSWORD must not pass as the seven names"
    );
}

/// The exact-key anchor of `value_of`. The real render holds PASSWORD once, so only this near-miss sees a prefix match.
#[test]
fn value_of_matches_the_key_exactly_and_not_a_name_that_extends_it() {
    let suffixed = "AUTHENTIK_EMAIL__PASSWORD_OLD=wrong\n";
    assert_eq!(
        value_of(suffixed, "AUTHENTIK_EMAIL__PASSWORD"),
        None,
        "a key with a suffix is a different key"
    );
}

#[test]
fn the_username_regex_the_collision_guard_uses_matches_no_mail_name() {
    assert!(
        text::read(PLAYBOOK).contains(USERNAME_REGEX),
        "{PLAYBOOK} must hold the username regex this test applies"
    );
    let captured = username_names(&text::read(ENV));
    assert!(
        captured.contains(&"ANDREW_USERNAME".to_owned()),
        "the regex must match the existing USERNAME lines, or this check is vacuous: {captured:?}"
    );
    assert!(
        captured
            .iter()
            .all(|name| !name.starts_with("AUTHENTIK_EMAIL__")),
        "the regex captures a mail name: {captured:?}"
    );
}

#[test]
fn the_username_regex_does_capture_a_mail_username_that_had_a_default() {
    let fixture = "AUTHENTIK_EMAIL__USERNAME={{ smtp_username | default('x') }}\n";
    assert_eq!(
        username_names(fixture),
        vec!["AUTHENTIK_EMAIL__USERNAME".to_owned()],
        "a USERNAME line with a default is what the collision guard would read"
    );
}

#[test]
fn phase1_reads_only_the_smtp_token_and_only_while_mail_is_on() {
    let plays = playbook();
    let want = shared_reads_expr();
    assert_eq!(
        shared_reads(play(&plays, PHASE1)).as_deref(),
        Some(want.as_str()),
        "Phase 1's _shared_reads must read authentik_smtp_token from smtp, gated on MAIL_ON"
    );
    assert!(
        !names_smtp_token(&text::read(DECLARATIONS)),
        "{DECLARATIONS} must not declare the SMTP token: Phase 1 reads it from smtp"
    );
}

#[test]
fn a_shared_read_without_the_mail_gate_or_with_another_key_is_not_the_expression() {
    let want = shared_reads_expr();
    let ungated =
        "{{ [{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token']}] }}".to_owned();
    let other_key = format!(
        "{{{{ [{{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token', 'other']}}] if {MAIL_ON} else [] }}}}"
    );
    let other_service = format!(
        "{{{{ [{{'from_service': 'authentik', 'read_keys': ['authentik_smtp_token']}}] if {MAIL_ON} else [] }}}}"
    );
    for expr in [ungated, other_key, other_service] {
        let fixture = load(&format!("vars:\n  _shared_reads: \"{expr}\"\n"), "fixture");
        assert_ne!(
            shared_reads(&fixture).as_deref(),
            Some(want.as_str()),
            "`{expr}` is not the gated read of the SMTP token"
        );
    }
}

#[test]
fn the_local_mail_proof_is_gated_ordered_and_names_no_secret() {
    let plays = playbook();
    let task = named(tasks(play(&plays, PHASE3)), PROOF);
    assert_eq!(proof_problems(task), Vec::<String>::new());
}

#[test]
fn the_skip_report_sits_right_before_the_proof_and_is_gated_on_the_genesis_path() {
    let plays = playbook();
    let all = tasks(play(&plays, PHASE3));
    let at = all
        .iter()
        .position(|task| task_name(task) == Some(PROOF))
        .unwrap_or_else(|| panic!("no task named `{PROOF}`"));
    assert!(at > 0, "no skip report comes before the proof");
    assert_eq!(
        task_name(&all[at - 1]),
        Some(SKIP),
        "the task right before the proof is not the skip report"
    );
    assert_eq!(skip_problems(&all[at - 1]), Vec::<String>::new());
}

#[test]
fn the_skip_check_refuses_each_break_it_guards_against() {
    let plays = playbook();
    let good = named(tasks(play(&plays, PHASE3)), SKIP).clone();
    assert_eq!(skip_problems(&good), Vec::<String>::new());

    // The genesis gate inverted: the report would print on every local run and not on the genesis path.
    let inverted: Vec<Node> = strings(good.get("when"))
        .into_iter()
        .map(|gate| Node::Str(gate.replace("local_compose_cmd is defined", NOT_GENESIS)))
        .collect();
    let inverted_skip = with_key(&good, "when", Node::Seq(inverted));
    assert!(
        skip_problems(&inverted_skip)
            .iter()
            .any(|p| p.contains("`when`")),
        "an inverted genesis gate is refused"
    );

    // Each of the other gates dropped in turn.
    for dropped in SKIP_GATES {
        let kept: Vec<Node> = strings(good.get("when"))
            .into_iter()
            .filter(|gate| *gate != dropped)
            .map(|gate| Node::Str(gate.to_owned()))
            .collect();
        let short = with_key(&good, "when", Node::Seq(kept));
        assert!(
            skip_problems(&short).iter().any(|p| p.contains("`when`")),
            "a skip report without `{dropped}` is refused"
        );
    }

    // Not a debug task: the report must print its line.
    let Node::Map(entries) = &good else {
        panic!("a task is a mapping");
    };
    let not_debug = Node::Map(
        entries
            .iter()
            .filter(|(k, _)| k.as_str() != Some("ansible.builtin.debug"))
            .cloned()
            .collect(),
    );
    assert!(
        skip_problems(&not_debug)
            .iter()
            .any(|p| p.contains("ansible.builtin.debug")),
        "a skip report that is not a debug task is refused"
    );

    // A message that does not name the genesis path.
    let other_msg = with_key(
        &good,
        "ansible.builtin.debug",
        Node::Map(vec![(
            Node::Str("msg".to_owned()),
            Node::Str("Local mail proof skipped.".to_owned()),
        )]),
    );
    assert!(
        skip_problems(&other_msg)
            .iter()
            .any(|p| p.contains("workstation-direct genesis path")),
        "a message that does not name the genesis path is refused"
    );

    // A no_log on the report.
    let logged = with_key(&good, "no_log", Node::Bool(true));
    assert!(
        skip_problems(&logged).iter().any(|p| p.contains("no_log")),
        "a no_log on the skip report is refused"
    );
}

#[test]
fn the_proof_check_refuses_each_break_it_guards_against() {
    let plays = playbook();
    let good = named(tasks(play(&plays, PHASE3)), PROOF).clone();
    let kids = children(&good);

    // A gate removed: the proof would run under --check.
    let gates = strings(good.get("when"))
        .into_iter()
        .filter(|gate| *gate != "not ansible_check_mode")
        .map(|gate| Node::Str(gate.to_owned()))
        .collect();
    let no_check_gate = with_key(&good, "when", Node::Seq(gates));
    assert!(
        proof_problems(&no_check_gate)
            .iter()
            .any(|p| p.contains("not ansible_check_mode")),
        "a dropped check-mode gate is refused"
    );

    // A near-miss gate: `local_dev_inventor` is not `local_dev_inventory`.
    let near_gate = strings(good.get("when"))
        .into_iter()
        .map(|gate| Node::Str(gate.replace("local_dev_inventory", "local_dev_inventor")))
        .collect();
    let near = with_key(&good, "when", Node::Seq(near_gate));
    assert!(
        proof_problems(&near)
            .iter()
            .any(|p| p.contains("local_dev_inventory")),
        "a near-miss local-dev gate is refused"
    );

    // A dropped mail gate: the proof would run while mail is off.
    let without_mail: Vec<Node> = strings(good.get("when"))
        .into_iter()
        .filter(|gate| *gate != MAIL_ON)
        .map(|gate| Node::Str(gate.to_owned()))
        .collect();
    let no_mail_gate = with_key(&good, "when", Node::Seq(without_mail));
    assert!(
        proof_problems(&no_mail_gate)
            .iter()
            .any(|p| p.contains(MAIL_ON)),
        "a dropped mail gate is refused"
    );

    // The set_fact after the send: the time would be taken after the mail went out.
    let swapped = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[1].clone(), kids[0].clone(), kids[2].clone()]),
    );
    assert!(
        proof_problems(&swapped)
            .iter()
            .any(|p| p.contains("_authentik_mail_since")),
        "a set_fact that is not first is refused"
    );

    // A send from another container: the proof sends from the worker.
    let command = kids[1]
        .get("ansible.builtin.command")
        .expect("the send's command");
    let mut server_argv = SEND_ARGV;
    server_argv[2] = "authentik-server";
    let server_send = with_key(
        &kids[1],
        "ansible.builtin.command",
        with_key(command, "argv", seq_of(&server_argv)),
    );
    let from_server = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[0].clone(), server_send, kids[2].clone()]),
    );
    assert!(
        proof_problems(&from_server)
            .iter()
            .any(|p| p.contains("send's argv")),
        "a send from a container other than the worker is refused"
    );

    // An include whose name is a suffixed copy of the catcher task.
    let suffixed = with_key(
        &kids[2],
        "ansible.builtin.include_tasks",
        Node::Str("tasks/assert-mail-captured.yml.bak".to_owned()),
    );
    let suffixed_read = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[0].clone(), kids[1].clone(), suffixed]),
    );
    assert!(
        proof_problems(&suffixed_read)
            .iter()
            .any(|p| p.contains("does not include")),
        "an include of a suffixed copy of the catcher task is refused"
    );

    // A no_log on the send.
    let logged_send = with_key(&kids[1], "no_log", Node::Bool(true));
    let logged = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[0].clone(), logged_send, kids[2].clone()]),
    );
    assert!(
        proof_problems(&logged).iter().any(|p| p.contains("no_log")),
        "a no_log on the send is refused"
    );

    // A subject that differs only in case.
    let subject = with_key(
        &kids[2],
        "vars",
        Node::Map(vec![(
            Node::Str("mail_captured_subject".to_owned()),
            Node::Str("authentik test-email".to_owned()),
        )]),
    );
    let wrong_subject = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[0].clone(), kids[1].clone(), subject]),
    );
    assert!(
        proof_problems(&wrong_subject)
            .iter()
            .any(|p| p.contains("authentik Test-Email")),
        "a subject that differs in case is refused"
    );

    // The genesis gate dropped: the proof would run on the workstation-direct genesis path, where the catcher is not up.
    let without_genesis: Vec<Node> = strings(good.get("when"))
        .into_iter()
        .filter(|gate| *gate != NOT_GENESIS)
        .map(|gate| Node::Str(gate.to_owned()))
        .collect();
    let no_genesis_gate = with_key(&good, "when", Node::Seq(without_genesis));
    assert!(
        proof_problems(&no_genesis_gate)
            .iter()
            .any(|p| p.contains(NOT_GENESIS)),
        "a dropped genesis gate is refused"
    );

    // A condition beyond the four gates: an always-false one would skip the proof on every run.
    let mut extra: Vec<Node> = strings(good.get("when"))
        .into_iter()
        .map(|gate| Node::Str(gate.to_owned()))
        .collect();
    extra.push(Node::Str("false".to_owned()));
    assert!(
        proof_problems(&with_key(&good, "when", Node::Seq(extra)))
            .iter()
            .any(|p| p.contains("not exactly the 4 gates")),
        "an extra condition in `when` is refused"
    );

    // An entry that is not a string: it would be dropped by a string-only read, not refused.
    let mut non_string: Vec<Node> = strings(good.get("when"))
        .into_iter()
        .map(|gate| Node::Str(gate.to_owned()))
        .collect();
    non_string.push(Node::Bool(false));
    assert!(
        proof_problems(&with_key(&good, "when", Node::Seq(non_string)))
            .iter()
            .any(|p| p.contains("not exactly the 4 gates")),
        "a non-string entry in `when` is refused"
    );

    // The recipient back to the sender: a message an earlier run left to the sender would match.
    let sender_fact = with_key(
        kids[0]
            .get("ansible.builtin.set_fact")
            .expect("the first task's set_fact"),
        "_authentik_mail_recipient",
        Node::Str("{{ smtp_from_address }}".to_owned()),
    );
    let sender_first = with_key(&kids[0], "ansible.builtin.set_fact", sender_fact);
    let sender_recipient = with_key(
        &good,
        "block",
        Node::Seq(vec![sender_first, kids[1].clone(), kids[2].clone()]),
    );
    assert!(
        proof_problems(&sender_recipient)
            .iter()
            .any(|p| p.contains("does not set `_authentik_mail_recipient`")),
        "a recipient that is not made for the run is refused"
    );

    // The send to the sender address, not to the run's recipient.
    let mut sender_argv = SEND_ARGV;
    sender_argv[5] = "{{ smtp_from_address }}";
    let to_sender = with_key(
        &kids[1],
        "ansible.builtin.command",
        with_key(command, "argv", seq_of(&sender_argv)),
    );
    assert!(
        proof_problems(&with_key(
            &good,
            "block",
            Node::Seq(vec![kids[0].clone(), to_sender, kids[2].clone()]),
        ))
        .iter()
        .any(|p| p.contains("send's argv")),
        "a send to the sender address is refused"
    );

    // The read looking for the sender address, not the run's recipient.
    let sender_vars = with_key(
        kids[2].get("vars").expect("the catcher read has vars"),
        "mail_captured_recipient",
        Node::Str("{{ smtp_from_address }}".to_owned()),
    );
    let sender_read = with_key(&kids[2], "vars", sender_vars);
    assert!(
        proof_problems(&with_key(
            &good,
            "block",
            Node::Seq(vec![kids[0].clone(), kids[1].clone(), sender_read]),
        ))
        .iter()
        .any(|p| p.contains("recipient `_authentik_mail_recipient`")),
        "a read for the sender address is refused"
    );

    // The send without `expand_argument_vars: false`: a `$` in the recipient would be expanded on the controller.
    let Node::Map(command_entries) = command else {
        panic!("the send's command is a mapping");
    };
    let expanding = Node::Map(
        command_entries
            .iter()
            .filter(|(k, _)| k.as_str() != Some("expand_argument_vars"))
            .cloned()
            .collect(),
    );
    let expanding_send = with_key(&kids[1], "ansible.builtin.command", expanding);
    assert!(
        proof_problems(&with_key(
            &good,
            "block",
            Node::Seq(vec![kids[0].clone(), expanding_send, kids[2].clone()]),
        ))
        .iter()
        .any(|p| p.contains("expand_argument_vars")),
        "a send that expands its arguments is refused"
    );

    // A catcher URL other than the one the deploy names: the proof would read another catcher. The read keeps its other
    // three inputs, so the URL is the only problem.
    let read_vars = kids[2].get("vars").expect("the catcher read has vars");
    let other_url_vars = with_key(
        read_vars,
        "mail_captured_api_url",
        Node::Str("http://mailpit:8026".to_owned()),
    );
    let other_url = with_key(&kids[2], "vars", other_url_vars);
    let other_url_proof = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[0].clone(), kids[1].clone(), other_url]),
    );
    assert_eq!(
        proof_problems(&other_url_proof),
        vec!["the catcher read does not take the URL `http://mailpit:8025`".to_owned()],
        "a catcher URL other than http://mailpit:8025 is refused, and nothing else is"
    );
}

#[test]
fn the_worker_joins_local_dev_in_the_local_overlay_and_the_base_file_names_no_local_dev() {
    let local = load(&text::read(COMPOSE_LOCAL), COMPOSE_LOCAL);
    assert!(
        joins(&local, "worker", "local-dev"),
        "{COMPOSE_LOCAL}: the worker must join local-dev, to reach the mail catcher"
    );
    assert!(
        !names_local_dev(&text::read(COMPOSE)),
        "{COMPOSE} must not name local-dev: the base file runs in production"
    );
}

#[test]
fn a_worker_without_local_dev_is_refused_and_the_lookup_is_by_service() {
    let server_only = load(
        "services:\n  server:\n    networks:\n      - local-dev\n  worker:\n    networks:\n      - authentik\n",
        "fixture",
    );
    assert!(
        !joins(&server_only, "worker", "local-dev"),
        "a worker that lacks local-dev is refused"
    );
    assert!(
        joins(&server_only, "server", "local-dev"),
        "the same network on the server is found, so the lookup is by service"
    );
}

#[test]
fn the_production_test_mail_sits_right_after_the_proof_and_holds_its_gates() {
    let plays = playbook();
    let all = tasks(play(&plays, PHASE3));
    let at = all
        .iter()
        .position(|task| task_name(task) == Some(PROOF))
        .unwrap_or_else(|| panic!("no task named `{PROOF}`"));
    assert_eq!(
        all.get(at + 1).and_then(task_name),
        Some(PROD),
        "the task right after the proof is not the production test mail"
    );
    assert_eq!(prod_problems(&all[at + 1]), Vec::<String>::new());
}

#[test]
fn the_production_check_refuses_each_break_it_guards_against() {
    let plays = playbook();
    let good = named(tasks(play(&plays, PHASE3)), PROD).clone();
    let kids = children(&good);
    assert_eq!(prod_problems(&good), Vec::<String>::new());

    // Each gate dropped in turn.
    for gate in PROD_GATES {
        let rest: Vec<&str> = PROD_GATES.iter().copied().filter(|g| *g != gate).collect();
        let broken = with_key(&good, "when", seq_of(&rest));
        assert!(
            !prod_problems(&broken).is_empty(),
            "a dropped gate `{gate}` is refused"
        );
    }
    // A fourth gate added: an always-false one would skip the send.
    let mut more: Vec<&str> = PROD_GATES.to_vec();
    more.push("false");
    assert!(
        !prod_problems(&with_key(&good, "when", seq_of(&more))).is_empty(),
        "an extra gate is refused"
    );
    // A near-miss gate: the local-dev gate without its `not`.
    let near = with_key(
        &good,
        "when",
        seq_of(&[
            MAIL_ON,
            PROD_GATES[1],
            "groups['all'] | local_dev_inventory",
        ]),
    );
    assert!(
        !prod_problems(&near).is_empty(),
        "a local-dev gate without `not` is refused"
    );

    // The send without its check-mode gate.
    let mut ungated = kids.clone();
    ungated[2] = with_key(&kids[2], "when", Node::Str("true".to_owned()));
    assert!(
        prod_problems(&with_key(&good, "block", Node::Seq(ungated)))
            .iter()
            .any(|p| p.contains("not ansible_check_mode")),
        "a send without `not ansible_check_mode` is refused"
    );

    // The send to another recipient.
    let mut other = kids.clone();
    let mut argv: Vec<&str> = PROD_ARGV.to_vec();
    argv[5] = "{{ _authentik_mail_recipient }}";
    let command = with_key(
        kids[2]
            .get("ansible.builtin.command")
            .expect("the send is a command"),
        "argv",
        seq_of(&argv),
    );
    other[2] = with_key(&kids[2], "ansible.builtin.command", command);
    assert!(
        prod_problems(&with_key(&good, "block", Node::Seq(other)))
            .iter()
            .any(|p| p.contains("argv")),
        "a send that does not read `smtp_test_recipient` is refused"
    );

    // The recipient assert after the send, or gone.
    let swapped = vec![
        kids[2].clone(),
        kids[1].clone(),
        kids[0].clone(),
        kids[3].clone(),
    ];
    assert!(
        !prod_problems(&with_key(&good, "block", Node::Seq(swapped))).is_empty(),
        "a send before the assert is refused"
    );
    let dropped = Node::Seq(kids[1..].to_vec());
    assert!(
        !prod_problems(&with_key(&good, "block", dropped)).is_empty(),
        "a block without the assert is refused"
    );

    // A `no_log` on the result.
    let mut hidden = kids.clone();
    hidden[3] = with_key(&kids[3], "no_log", Node::Bool(true));
    assert!(
        prod_problems(&with_key(&good, "block", Node::Seq(hidden)))
            .iter()
            .any(|p| p.contains("no_log")),
        "a `no_log` is refused"
    );
}
