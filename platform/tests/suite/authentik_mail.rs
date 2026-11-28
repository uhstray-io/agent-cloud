//! The static tier of the authentik outbound mail (AC-1125): the shape of what the deployment renders and checks.
//!
//! - `platform/services/authentik/deployment/templates/env.j2` holds exactly one `{% if <MAIL_ON> %}` span, and the seven
//!   `AUTHENTIK_EMAIL__` names (HOST, PORT, USERNAME, PASSWORD, USE_TLS, FROM, TIMEOUT) appear only inside it. PASSWORD is
//!   `{{ secrets.authentik_smtp_token }}`, and USE_TLS reads `smtp_starttls`, true when the setting is unset.
//! - The username regex that Phase 1 applies to env.j2 (the source of the collision guard's USERNAME declarations) matches no
//!   `AUTHENTIK_EMAIL__` name, because the USERNAME line has no default for it to match.
//! - Phase 1's play vars gate `_shared_reads` on MAIL_ON, reading `authentik_smtp_token` from `smtp` and no other key, and no
//!   secret declaration names that token.
//! - The first task of Phase 1 and of Phase 3 includes the SMTP guard (`tasks/assert-smtp-settings.yml`).
//! - Phase 3's local mail proof runs only on a local-dev inventory, in a real run, while mail is on. Its three tasks run in
//!   order: the time, the send from `authentik-worker`, and the catcher read with the fixed subject and that time. None is
//!   `no_log`.
//! - `compose.local.yml` gives the worker the `local-dev` network, and `compose.yml` names no `local-dev`.
//!
//! Structural only: the files are read as text and as YAML. Each check that matches by an anchor has a near-miss fixture or a
//! mutated copy of the real text or node, and must refuse it. The playbook tier (authentik_mail_playbook.rs) renders the
//! template and runs the proof.

use agent_cloud_tests::text;
use agent_cloud_tests::yaml::{self, Node};
use regex::Regex;
use std::collections::BTreeSet;

const PLAYBOOK: &str = "platform/playbooks/deploy-authentik.yml";
const ENV: &str = "platform/services/authentik/deployment/templates/env.j2";
const COMPOSE: &str = "platform/services/authentik/deployment/compose.yml";
const COMPOSE_LOCAL: &str = "platform/services/authentik/deployment/compose.local.yml";
const DECLARATIONS: &str = "platform/playbooks/vars/secret-declarations/authentik.yml";
const PHASE1: &str = "Phase 1: Place repo + manage authentik secrets";
const PHASE3: &str = "Phase 3: Verify authentik";
const GUARD: &str = "tasks/assert-smtp-settings.yml";
const PROOF: &str = "Local mail proof: send Authentik's test mail and find it in the catcher";
/// The condition that turns mail on: `smtp_host` set and not empty. `default('', true)` reads undefined and null as empty.
const MAIL_ON: &str = "(smtp_host | default('', true) | string) | length > 0";
/// The whole `_shared_reads` expression of Phase 1, after its folded lines are joined with single spaces.
const SHARED_READS: &str = "{{ [{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token']}] if (smtp_host | default('', true) | string) | length > 0 else [] }}";
/// The seven names env.j2 writes inside the mail span, without their prefix.
const MAIL_NAMES: [&str; 7] = [
    "HOST", "PORT", "USERNAME", "PASSWORD", "USE_TLS", "FROM", "TIMEOUT",
];
/// The regex Phase 1 applies to env.j2 (`_uname_decls` in deploy-authentik.yml), as it is written there.
const USERNAME_REGEX: &str =
    r#"([A-Z0-9_]*USERNAME)=\{\{\s*([a-z0-9_]+)\s*\|\s*default\('([^']*)'\)"#;

/// One `{% if <condition> %}` … `{% endif %}` span of a template. `start..end` is the whole span, including the newline after
/// `{% endif %}`, which trim_blocks drops, so cutting the range leaves what the template renders with the span off.
struct Span {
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
fn mail_span(template: &str) -> Span {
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
fn without(template: &str, span: &Span) -> String {
    format!("{}{}", &template[..span.start], &template[span.end..])
}

/// The seven `AUTHENTIK_EMAIL__<NAME>` names in `text`, each once.
fn email_names(text: &str) -> BTreeSet<String> {
    Regex::new(r"AUTHENTIK_EMAIL__([A-Z_]+)")
        .expect("the name pattern compiles")
        .captures_iter(text)
        .map(|c| c[1].to_owned())
        .collect()
}

fn expected_names() -> BTreeSet<String> {
    MAIL_NAMES.iter().map(|name| (*name).to_owned()).collect()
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

/// The file a task includes with `ansible.builtin.include_tasks`, or None.
fn includes(task: &Node) -> Option<&str> {
    task.get("ansible.builtin.include_tasks")
        .and_then(Node::as_str)
}

/// True when the first task of `tasks` includes `file`.
fn first_includes(tasks: &[Node], file: &str) -> bool {
    tasks.first().and_then(includes) == Some(file)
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

/// The problems with the Phase 3 local mail proof: a `when` that lacks a gate, a block that is not the time, the send and the
/// catcher read in that order with the expected arguments, or a `no_log`. Empty when the task is as it must be.
fn proof_problems(task: &Node) -> Vec<String> {
    let mut problems = Vec::new();
    let when = strings(task.get("when"));
    for gate in [
        MAIL_ON,
        "groups['all'] | local_dev_inventory",
        "not ansible_check_mode",
    ] {
        if !when.contains(&gate) {
            problems.push(format!("`when` does not hold `{gate}`"));
        }
    }
    let kids = children(task);
    if kids.len() != 3 {
        problems.push(format!("the block holds {} tasks, not 3", kids.len()));
        return problems;
    }
    let (since, send, read) = (&kids[0], &kids[1], &kids[2]);
    if since
        .get("ansible.builtin.set_fact")
        .and_then(|set| set.get("_authentik_mail_since"))
        .is_none()
    {
        problems.push("the first task is not a set_fact of `_authentik_mail_since`".to_owned());
    }
    let argv = strings(
        send.get("ansible.builtin.command")
            .and_then(|command| command.get("argv")),
    );
    if argv
        != [
            "{{ _engine }}",
            "exec",
            "authentik-worker",
            "ak",
            "test_email",
            "{{ smtp_from_address }}",
        ]
    {
        problems.push(format!("the send's argv is {argv:?}"));
    }
    if includes(read) != Some("tasks/assert-mail-captured.yml") {
        problems.push("the last task does not include tasks/assert-mail-captured.yml".to_owned());
    }
    let var = |key: &str| {
        read.get("vars")
            .and_then(|vars| vars.get(key))
            .and_then(Node::as_str)
    };
    if var("mail_captured_subject") != Some("authentik Test-Email") {
        problems.push(
            "the catcher read does not look for the subject `authentik Test-Email`".to_owned(),
        );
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
        "the mail span holds exactly the seven AUTHENTIK_EMAIL__ names"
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
    let fixture = "{% if (smtp_host | default('', true) | string) | length > 0 and enable %}\nAUTHENTIK_EMAIL__HOST={{ smtp_host }}\n{% endif %}\n";
    assert!(
        if_spans(fixture)
            .iter()
            .all(|span| span.condition != MAIL_ON),
        "a condition that extends MAIL_ON must not count as the mail span"
    );
    let exact = "{% if (smtp_host | default('', true) | string) | length > 0 %}\nAUTHENTIK_EMAIL__HOST={{ smtp_host }}\n{% endif %}\n";
    assert_eq!(
        mail_span(exact).condition,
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

#[test]
fn value_of_matches_the_key_exactly_and_not_a_name_that_extends_it() {
    let suffixed = "AUTHENTIK_EMAIL__PASSWORD_OLD=wrong\n";
    assert_eq!(
        value_of(suffixed, "AUTHENTIK_EMAIL__PASSWORD"),
        None,
        "a key with a suffix is a different key"
    );
    let other_secret = "AUTHENTIK_EMAIL__PASSWORD={{ secrets.smtp_token }}\n";
    assert_ne!(
        value_of(other_secret, "AUTHENTIK_EMAIL__PASSWORD").as_deref(),
        Some("{{ secrets.authentik_smtp_token }}"),
        "a password read from another secret is refused"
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
    assert_eq!(
        shared_reads(play(&plays, PHASE1)).as_deref(),
        Some(SHARED_READS),
        "Phase 1's _shared_reads must read authentik_smtp_token from smtp, gated on MAIL_ON"
    );
    assert!(
        !names_smtp_token(&text::read(DECLARATIONS)),
        "{DECLARATIONS} must not declare the SMTP token: Phase 1 reads it from smtp"
    );
}

#[test]
fn a_shared_read_without_the_mail_gate_or_with_another_key_is_not_the_expression() {
    for expr in [
        "{{ [{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token']}] }}",
        "{{ [{'from_service': 'smtp', 'read_keys': ['authentik_smtp_token', 'other']}] if (smtp_host | default('', true) | string) | length > 0 else [] }}",
        "{{ [{'from_service': 'authentik', 'read_keys': ['authentik_smtp_token']}] if (smtp_host | default('', true) | string) | length > 0 else [] }}",
    ] {
        let fixture = load(&format!("vars:\n  _shared_reads: \"{expr}\"\n"), "fixture");
        assert_ne!(
            shared_reads(&fixture).as_deref(),
            Some(SHARED_READS),
            "`{expr}` is not the gated read of the SMTP token"
        );
    }
}

#[test]
fn a_secret_declaration_that_names_the_smtp_token_is_refused() {
    assert!(
        names_smtp_token("  - name: authentik_smtp_token\n"),
        "a declaration of the token is found"
    );
    assert!(
        !names_smtp_token("  - name: authentik_smtp_host\n"),
        "a different name that shares a prefix is not the token"
    );
}

#[test]
fn the_smtp_guard_is_the_first_task_of_phase1_and_of_phase3() {
    let plays = playbook();
    for name in [PHASE1, PHASE3] {
        assert!(
            first_includes(tasks(play(&plays, name)), GUARD),
            "{name}: the first task must include {GUARD}"
        );
    }
}

#[test]
fn a_guard_that_is_not_first_or_names_another_file_is_not_the_first_include() {
    let guard_second = load(
        "- name: set a fact\n  ansible.builtin.set_fact:\n    x: 1\n- name: guard\n  ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml\n",
        "fixture",
    );
    let guard_first = load(
        "- name: guard\n  ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml\n",
        "fixture",
    );
    let other_file = load(
        "- name: guard\n  ansible.builtin.include_tasks: tasks/assert-smtp.yml\n",
        "fixture",
    );
    let as_seq = |node: &Node| node.as_seq().expect("a task list").to_vec();
    assert!(
        first_includes(&as_seq(&guard_first), GUARD),
        "the positive control"
    );
    assert!(
        !first_includes(&as_seq(&guard_second), GUARD),
        "a guard second is not first"
    );
    assert!(
        !first_includes(&as_seq(&other_file), GUARD),
        "another file name is not the guard"
    );
}

#[test]
fn the_local_mail_proof_is_gated_ordered_and_names_no_secret() {
    let plays = playbook();
    let task = named(tasks(play(&plays, PHASE3)), PROOF);
    assert_eq!(proof_problems(task), Vec::<String>::new());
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

    // The set_fact after the send: the time would be taken after the mail went out.
    let swapped = with_key(
        &good,
        "block",
        Node::Seq(vec![kids[1].clone(), kids[0].clone(), kids[2].clone()]),
    );
    assert!(
        !proof_problems(&swapped).is_empty(),
        "a set_fact that is not first is refused"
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
fn a_worker_without_local_dev_and_a_base_file_that_names_it_are_refused() {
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
    assert!(
        names_local_dev("networks:\n  local-dev:\n    external: true\n"),
        "a base file that names local-dev is found"
    );
}
