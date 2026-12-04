//! The SMTP guard comes first in every play that reads a mail setting (AC-1192, plan 29).
//!
//! `platform/playbooks/tasks/assert-smtp-settings.yml` refuses an SMTP setting that would send a service's mail token to a
//! host the inventory does not name (AC-1124). Its header says to include it first, in every play that renders those
//! settings. This module reads every playbook of the repository and requires each play that reads a mail setting to start
//! with it.
//!
//! - A play is a top-level list item that is a mapping holding `hosts`. The playbooks are the files `repo::playbook_files()`
//!   lists. A task file holds no play, so the guard itself and `tasks/assert-mail-captured.yml` are not scanned.
//! - YAML is read as the static scans read it (`yaml::load_one`): numeric keys are strings, and a mapping key never counts.
//! - A play READS mail when its own YAML, every value of it (vars, pre_tasks, tasks, post_tasks, handlers and nested blocks),
//!   does one of three things:
//!   (a) it names one of `smtp_host`, `smtp_port`, `smtp_starttls`, `smtp_username` or `smtp_from_address` as a whole word
//!   in Jinja. The string value of `when`, `that`, `failed_when`, `changed_when`, `until` or `var` is bare Jinja, so the
//!   whole string is searched. Every other string contributes only its `{{ }}` and `{% %}` blocks;
//!   (b) it has a mapping key `from_service` whose value is exactly `smtp`;
//!   (c) it has, inside a Jinja block, `from_service` followed by a colon and the quoted literal `'smtp'` or `"smtp"`.
//!   Jinja comments (`{# #}`) are removed first.
//! - A reading play's first task, in run order, is the guard. That is the first task of `pre_tasks` when that list is present
//!   and not empty, else the first task of `tasks`. It must be an include of `tasks/assert-smtp-settings.yml`, read by
//!   `credential_leaks::include_target` under `include_tasks` or `import_tasks` in any spelling that module reads (bare,
//!   `ansible.builtin.` or `ansible.legacy.`), with the path as its value or as the `file` of a mapping. Play vars are
//!   evaluated lazily, so "before the first read" can only be checked as "first task".
//!
//! Ceiling, for review rather than this test: the scan reads a play's own text only. It does not follow the task files a play
//! includes, nor the templates it renders (`templates/env.j2` is covered by `suite/authentik_mail.rs`). It does not see a name
//! built by concatenation or read through another variable, and a `}}` inside a string literal ends a block early, so a name
//! after it is not seen. It does not read `roles:`, which Ansible runs before `tasks:`. A guard that is first but carries a
//! `when:` passes, as the rule is written.

use crate::credential_leaks::{INCLUDE_SHORTS, include_target};
use agent_cloud_tests::repo;
use agent_cloud_tests::yaml::{self, Node};
use regex::Regex;
use std::sync::LazyLock;

/// The five SMTP names of the guard's first rule.
const NAMES: [&str; 5] = [
    "smtp_host",
    "smtp_port",
    "smtp_starttls",
    "smtp_username",
    "smtp_from_address",
];
/// The keys whose string values are bare Jinja: the whole string is searched.
const BARE_KEYS: [&str; 6] = [
    "when",
    "that",
    "failed_when",
    "changed_when",
    "until",
    "var",
];
/// The guard, as an include names it: relative to a playbook's directory.
const GUARD: &str = "tasks/assert-smtp-settings.yml";
const DEPLOY_AUTHENTIK: &str = "platform/playbooks/deploy-authentik.yml";
const BOOTSTRAP: &str = "platform/playbooks/bootstrap-local-dev.yml";
const MAILPIT: &str = "platform/playbooks/deploy-mailpit.yml";

/// A Jinja comment, removed before anything is read.
static COMMENT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?s)\{#.*?#\}").expect("the comment pattern compiles"));
/// A `{{ }}` or `{% %}` block: the shortest run up to its closing delimiter.
static BLOCK: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?s)\{\{.*?\}\}|\{%.*?%\}").expect("the block pattern compiles"));
/// `from_service`, a colon, and the literal `smtp` in quotes. The closing quote keeps `'smtp_relay'` out, and `(?-u:\b)`
/// keeps a longer name such as `x_from_service` out.
static FROM_SMTP: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r#"(?-u:\b)from_service['"]?\s*:\s*['"]smtp['"]"#)
        .expect("the from_service pattern compiles")
});

/// Whether `text` names one of the five SMTP settings as a whole word. An ASCII letter, digit or underscore on either side
/// makes it part of a longer name: `smtp_hostname`, `my_smtp_host` and `mailpit_smtp_port` name no setting.
fn names_a_setting(text: &str) -> bool {
    let bytes = text.as_bytes();
    let word = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
    NAMES.iter().any(|name| {
        text.match_indices(name).any(|(at, _)| {
            let end = at + name.len();
            (at == 0 || !word(bytes[at - 1])) && (end == bytes.len() || !word(bytes[end]))
        })
    })
}

/// The Jinja of a string that is not bare: its `{{ }}` and `{% %}` blocks, one per line, after its comments are removed.
/// Text outside every block is not Jinja, so an INI line such as `smtp_host=mailpit` in a string does not count.
fn jinja_blocks(text: &str) -> String {
    let uncommented = COMMENT.replace_all(text, " ");
    BLOCK
        .find_iter(&uncommented)
        .map(|block| block.as_str())
        .collect::<Vec<_>>()
        .join("\n")
}

/// Whether one string value reads a mail setting. A bare string is searched whole, comments removed; any other string is
/// searched through its blocks only.
fn string_reads(text: &str, bare: bool) -> bool {
    let jinja = if bare {
        COMMENT.replace_all(text, " ").into_owned()
    } else {
        jinja_blocks(text)
    };
    names_a_setting(&jinja) || FROM_SMTP.is_match(&jinja)
}

/// Whether `node` reads a mail setting: rules (a) to (c) of the module doc. A mapping key never counts, and the value under a
/// bare key is bare, however deep it sits in a list.
fn reads_in(node: &Node, bare: bool) -> bool {
    match node {
        Node::Str(text) => string_reads(text, bare),
        Node::Seq(items) => items.iter().any(|item| reads_in(item, bare)),
        Node::Map(entries) => entries.iter().any(|(key, value)| {
            let key = key.as_str();
            (key == Some("from_service") && value.as_str() == Some("smtp"))
                || reads_in(value, key.is_some_and(|k| BARE_KEYS.contains(&k)))
        }),
        Node::Null | Node::Bool(_) => false,
    }
}

/// Whether a play reads a mail setting, by the rules of the module doc. The play's whole value is read, so every task,
/// handler and nested block counts.
fn reads_mail(play: &Node) -> bool {
    reads_in(play, false)
}

/// Whether a play's first task, in run order, is the guard: the first of `pre_tasks` when that list is present and not
/// empty, else the first of `tasks`.
fn first_task_is_guard(play: &Node) -> bool {
    let pre_tasks = play
        .get("pre_tasks")
        .and_then(Node::as_seq)
        .filter(|items| !items.is_empty());
    let first = match pre_tasks {
        Some(items) => items.first(),
        None => play
            .get("tasks")
            .and_then(Node::as_seq)
            .and_then(|items| items.first()),
    };
    first.is_some_and(|task| include_target(task, &INCLUDE_SHORTS) == Some(GUARD))
}

/// The name of a play, for a message.
fn name_of(play: &Node) -> &str {
    play.get("name")
        .and_then(Node::as_str)
        .unwrap_or("<unnamed play>")
}

/// Every play of every playbook in the repository, each with its file. A file whose top level is not a list holds no play,
/// and a list item without `hosts` is not one (an `import_playbook` line, say).
fn repo_plays() -> Vec<(String, Node)> {
    let mut plays = vec![];
    for file in repo::playbook_files() {
        let Some(Node::Seq(items)) = yaml::load_one(&repo::path(&file)) else {
            continue;
        };
        for item in items {
            if item.get("hosts").is_some() {
                plays.push((file.clone(), item));
            }
        }
    }
    plays
}

/// The one play of the YAML list `body` holds, after the name and `hosts` keys this helper adds. `body` starts with a line
/// break and holds the play's keys at two spaces, as a playbook's are.
fn play(body: &str) -> Node {
    let text = format!("- name: fixture\n  hosts: example.test\n{body}");
    let Some(Node::Seq(plays)) = yaml::parse(&text, "<fixture>").into_iter().next() else {
        panic!("a fixture is a list of plays");
    };
    plays
        .into_iter()
        .next()
        .expect("the fixture holds one play")
}

/// A play whose one task holds the keys `task` gives, at the task's indentation.
fn task_play(task: &str) -> Node {
    let keys: String = task.lines().map(|line| format!("      {line}\n")).collect();
    play(&format!("  tasks:\n    - name: fixture task\n{keys}"))
}

#[test]
fn every_play_that_reads_a_mail_setting_starts_with_the_guard() {
    // Arrange: the repository's playbooks are parsed once, and every check below reads this one list.
    let plays = repo_plays();
    let reading: Vec<&(String, Node)> = plays.iter().filter(|(_, play)| reads_mail(play)).collect();

    // Act and Assert: every reading play starts with the guard.
    let offenders: Vec<String> = reading
        .iter()
        .filter(|(_, play)| !first_task_is_guard(play))
        .map(|(file, play)| format!("{file}: {}", name_of(play)))
        .collect();
    assert!(
        offenders.is_empty(),
        "a play reads an SMTP setting without the guard as its first task (AC-1124); include {GUARD} first:\n{}",
        offenders.join("\n")
    );

    // The scan is not vacuous: it finds the two Authentik plays that read a setting.
    for name in [
        "Phase 1: Place repo + manage authentik secrets",
        "Phase 3: Verify authentik",
    ] {
        assert!(
            reading
                .iter()
                .any(|(file, play)| file.as_str() == DEPLOY_AUTHENTIK && name_of(play) == name),
            "{DEPLOY_AUTHENTIK}: `{name}` is not found reading a mail setting; the scan is broken"
        );
    }

    // The bootstrap and mail catcher plays name `mailpit_smtp_port` or INI text, never a setting.
    let stray: Vec<String> = reading
        .iter()
        .filter(|(file, _)| file.as_str() == BOOTSTRAP || file.as_str() == MAILPIT)
        .map(|(file, play)| format!("{file}: {}", name_of(play)))
        .collect();
    assert!(
        stray.is_empty(),
        "a play that reads no mail setting is counted as one:\n{}",
        stray.join("\n")
    );
}

// Counting: each of these reads a mail setting. Each row is (label, fixture); the label names the form in the failure.

#[test]
fn the_scan_counts_each_form_that_reads_a_mail_setting() {
    let reads: Vec<(&str, Node)> = vec![
        (
            "a when that names a setting",
            task_play("when: smtp_host is defined"),
        ),
        (
            "a bare list item naming a setting",
            task_play("ansible.builtin.assert:\n  that: [smtp_starttls | bool]"),
        ),
        (
            "a Jinja block naming a setting",
            play(
                r#"
  vars:
    _port: "{{ smtp_port }}"
  tasks: []
"#,
            ),
        ),
        (
            "a from_service smtp mapping key",
            play(
                r#"
  vars:
    _reads:
      - from_service: smtp
        read_keys: [authentik_smtp_token]
  tasks: []
"#,
            ),
        ),
        (
            "a from_service smtp literal in a block",
            play(
                r#"
  vars:
    _shared: "{{ [{'from_service': 'smtp', 'read_keys': ['x']}] }}"
  tasks: []
"#,
            ),
        ),
        (
            "a double-quoted from_service smtp literal in a block",
            play(
                r#"
  vars:
    _shared: '{{ {"from_service": "smtp"} }}'
  tasks: []
"#,
            ),
        ),
    ];
    for (label, p) in &reads {
        assert!(reads_mail(p), "{label} must read a mail setting");
    }
}

// Not counting: each near-miss fails for one reason only, and sits where every other rule would count it. Each row is
// (label, fixture); the label names the near-miss in the failure.

#[test]
fn the_scan_does_not_count_a_near_miss_of_a_mail_setting() {
    let does_not_read: Vec<(&str, Node)> = vec![
        (
            "a name extended on the left in a when (my_smtp_host)",
            task_play("when: my_smtp_host is defined"),
        ),
        (
            "a name extended on the left in a default (mailpit_smtp_port)",
            play(
                r#"
  tasks:
    - name: fixture task
      when: mailpit_smtp_port | default(1025)
"#,
            ),
        ),
        (
            "a name extended on the right (smtp_hostname)",
            task_play("when: smtp_hostname is defined"),
        ),
        (
            "INI text outside a Jinja block",
            play(
                r#"
  vars:
    _inv: "smtp_host=mailpit\nsmtp_port=1025\nsmtp_from_address=agent-cloud@{{ _dev_zone }}"
  tasks: []
"#,
            ),
        ),
        (
            "a comment naming a setting",
            task_play(r#"when: "{# smtp_host #} true""#),
        ),
        (
            "a mapping key naming a setting",
            play(
                r#"
  vars:
    smtp_host: mailpit
    smtp_port: 1025
  tasks: []
"#,
            ),
        ),
        (
            "numeric mapping keys",
            play(
                r#"
  vars:
    2: refused its input
    3: "a status other than 200"
  tasks: []
"#,
            ),
        ),
        (
            "from_service with a longer value (smtpx)",
            play(
                r#"
  vars:
    _reads:
      from_service: smtpx
  tasks: []
"#,
            ),
        ),
        (
            "from_service with a longer value in a block (smtp_relay)",
            play(
                r#"
  vars:
    _shared: "{{ [{'from_service': 'smtp_relay'}] }}"
  tasks: []
"#,
            ),
        ),
        (
            "a from_service with a longer name (x_from_service)",
            play(
                r#"
  vars:
    _shared: "{{ {'x_from_service': 'smtp'} }}"
  tasks: []
"#,
            ),
        ),
        (
            "from_service smtp outside a block",
            play(
                r#"
  vars:
    _note: "from_service: 'smtp'"
  tasks: []
"#,
            ),
        ),
    ];
    for (label, p) in &does_not_read {
        assert!(!reads_mail(p), "{label} must not read a mail setting");
    }
}

// The first task: the guard, in run order.

#[test]
fn the_guard_first_in_tasks_satisfies_the_rule() {
    let p = play(
        r#"
  tasks:
    - name: guard
      ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml
    - name: read
      when: smtp_port is defined
"#,
    );
    assert!(first_task_is_guard(&p));
    assert!(reads_mail(&p));
}

#[test]
fn the_guard_second_is_a_violation() {
    let p = play(
        r#"
  tasks:
    - name: first
      ansible.builtin.debug: {msg: ok}
    - name: guard
      ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml
"#,
    );
    assert!(!first_task_is_guard(&p));
}

#[test]
fn a_guard_in_tasks_is_not_first_when_pre_tasks_is_not_empty() {
    let p = play(
        r#"
  pre_tasks:
    - name: other
      ansible.builtin.debug: {msg: ok}
  tasks:
    - name: guard
      ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml
"#,
    );
    assert!(!first_task_is_guard(&p));
}

#[test]
fn the_guard_first_in_pre_tasks_satisfies_the_rule() {
    let p = play(
        r#"
  pre_tasks:
    - name: guard
      ansible.builtin.import_tasks: tasks/assert-smtp-settings.yml
  tasks:
    - name: read
      when: smtp_port is defined
"#,
    );
    assert!(first_task_is_guard(&p));
}

#[test]
fn an_empty_pre_tasks_list_falls_through_to_tasks() {
    let p = play(
        r#"
  pre_tasks: []
  tasks:
    - name: guard
      ansible.builtin.include_tasks: tasks/assert-smtp-settings.yml
"#,
    );
    assert!(first_task_is_guard(&p));
}

#[test]
fn the_short_forms_of_include_and_import_count_as_the_guard() {
    let include = task_play("include_tasks: tasks/assert-smtp-settings.yml");
    let import = task_play("import_tasks: tasks/assert-smtp-settings.yml");
    assert!(first_task_is_guard(&include));
    assert!(first_task_is_guard(&import));
}

#[test]
fn a_suffixed_guard_path_is_a_violation() {
    let p = task_play("include_tasks: tasks/assert-smtp-settings.yml.bak");
    assert!(!first_task_is_guard(&p));
}

#[test]
fn an_include_of_another_task_file_is_a_violation() {
    let p = task_play("include_tasks: tasks/assert-mail-captured.yml");
    assert!(!first_task_is_guard(&p));
}
