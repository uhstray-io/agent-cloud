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
//!   and not empty, else the first task of `tasks`. It must be `ansible.builtin.include_tasks` or `ansible.builtin.import_tasks`
//!   (or `include_tasks` or `import_tasks`) whose value is exactly `tasks/assert-smtp-settings.yml`. Play vars are evaluated
//!   lazily, so "before the first read" can only be checked as "first task".
//!
//! Ceiling, for review rather than this test: the scan reads a play's own text only. It does not follow the task files a play
//! includes, nor the templates it renders (`templates/env.j2` is covered by `suite/authentik_mail.rs`). It does not see a name
//! built by concatenation or read through another variable, and a `}}` inside a string literal ends a block early, so a name
//! after it is not seen. It does not read `roles:`, which Ansible runs before `tasks:`. A guard that is first but carries a
//! `when:` passes, as the rule is written.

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
/// The actions that include a file of tasks, in their long and short spellings.
const INCLUDES: [&str; 4] = [
    "ansible.builtin.include_tasks",
    "ansible.builtin.import_tasks",
    "include_tasks",
    "import_tasks",
];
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
pub fn reads_mail(play: &Node) -> bool {
    reads_in(play, false)
}

/// Whether a play's first task, in run order, is the guard: the first of `pre_tasks` when that list is present and not
/// empty, else the first of `tasks`.
pub fn first_task_is_guard(play: &Node) -> bool {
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
    first.is_some_and(is_guard_include)
}

/// Whether a task includes the guard file: one of the include actions, with exactly the guard's path as its value.
fn is_guard_include(task: &Node) -> bool {
    INCLUDES
        .iter()
        .any(|action| task.get(action).and_then(Node::as_str) == Some(GUARD))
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

/// The reading plays of the repository, as (file, play name).
fn reading_plays() -> Vec<(String, String)> {
    repo_plays()
        .into_iter()
        .filter(|(_, play)| reads_mail(play))
        .map(|(file, play)| (file, name_of(&play).to_owned()))
        .collect()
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
    // Arrange
    let plays = repo_plays();

    // Act
    let offenders: Vec<String> = plays
        .iter()
        .filter(|(_, play)| reads_mail(play) && !first_task_is_guard(play))
        .map(|(file, play)| format!("{file}: {}", name_of(play)))
        .collect();

    // Assert
    assert!(
        offenders.is_empty(),
        "a play reads an SMTP setting without the guard as its first task (AC-1124); include {GUARD} first:\n{}",
        offenders.join("\n")
    );
}

#[test]
fn the_real_scan_finds_the_authentik_reading_plays_and_no_bootstrap_or_mailpit_play() {
    // Arrange
    let reading = reading_plays();

    // Act and Assert: the scan finds the two Authentik plays that read a setting, or it is broken
    for name in [
        "Phase 1: Place repo + manage authentik secrets",
        "Phase 3: Verify authentik",
    ] {
        assert!(
            reading
                .iter()
                .any(|(file, play)| file.as_str() == DEPLOY_AUTHENTIK && play == name),
            "{DEPLOY_AUTHENTIK}: `{name}` is not found reading a mail setting; the scan is broken"
        );
    }

    // The bootstrap and mail catcher plays name `mailpit_smtp_port` or INI text, never a setting
    let stray: Vec<String> = reading
        .iter()
        .filter(|(file, _)| file.as_str() == BOOTSTRAP || file.as_str() == MAILPIT)
        .map(|(file, play)| format!("{file}: {play}"))
        .collect();
    assert!(
        stray.is_empty(),
        "a play that reads no mail setting is counted as one:\n{}",
        stray.join("\n")
    );
}

// Counting: each of these reads a mail setting.

#[test]
fn a_when_that_names_a_setting_reads_mail() {
    let p = task_play("when: smtp_host is defined");
    assert!(reads_mail(&p));
}

#[test]
fn a_bare_list_item_naming_a_setting_reads_mail() {
    let p = task_play("ansible.builtin.assert:\n  that: [smtp_starttls | bool]");
    assert!(reads_mail(&p));
}

#[test]
fn a_jinja_block_naming_a_setting_reads_mail() {
    let p = play(
        r#"
  vars:
    _port: "{{ smtp_port }}"
  tasks: []
"#,
    );
    assert!(reads_mail(&p));
}

#[test]
fn a_from_service_smtp_mapping_key_reads_mail() {
    let p = play(
        r#"
  vars:
    _reads:
      - from_service: smtp
        read_keys: [authentik_smtp_token]
  tasks: []
"#,
    );
    assert!(reads_mail(&p));
}

#[test]
fn a_from_service_smtp_literal_in_a_block_reads_mail() {
    let p = play(
        r#"
  vars:
    _shared: "{{ [{'from_service': 'smtp', 'read_keys': ['x']}] }}"
  tasks: []
"#,
    );
    assert!(reads_mail(&p));
}

#[test]
fn a_double_quoted_from_service_smtp_literal_in_a_block_reads_mail() {
    let p = play(
        r#"
  vars:
    _shared: '{{ {"from_service": "smtp"} }}'
  tasks: []
"#,
    );
    assert!(reads_mail(&p));
}

// Not counting: each near-miss fails for one reason only, and sits where every other rule would count it.

#[test]
fn a_name_extended_on_the_left_does_not_read() {
    let p = task_play("when: my_smtp_host is defined");
    assert!(!reads_mail(&p));
    let q = play(
        r#"
  tasks:
    - name: fixture task
      when: mailpit_smtp_port | default(1025)
"#,
    );
    assert!(!reads_mail(&q));
}

#[test]
fn a_name_extended_on_the_right_does_not_read() {
    let p = task_play("when: smtp_hostname is defined");
    assert!(!reads_mail(&p));
}

#[test]
fn ini_text_outside_a_jinja_block_does_not_read() {
    let p = play(
        r#"
  vars:
    _inv: "smtp_host=mailpit\nsmtp_port=1025\nsmtp_from_address=agent-cloud@{{ _dev_zone }}"
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn a_comment_naming_a_setting_does_not_read() {
    let p = task_play(r#"when: "{# smtp_host #} true""#);
    assert!(!reads_mail(&p));
}

#[test]
fn a_mapping_key_naming_a_setting_does_not_read() {
    let p = play(
        r#"
  vars:
    smtp_host: mailpit
    smtp_port: 1025
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn numeric_mapping_keys_load_and_do_not_read() {
    let p = play(
        r#"
  vars:
    2: refused its input
    3: "a status other than 200"
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn from_service_with_a_longer_value_does_not_read() {
    let p = play(
        r#"
  vars:
    _reads:
      from_service: smtpx
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn from_service_with_a_longer_value_in_a_block_does_not_read() {
    let p = play(
        r#"
  vars:
    _shared: "{{ [{'from_service': 'smtp_relay'}] }}"
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn a_from_service_with_a_longer_name_does_not_read() {
    let p = play(
        r#"
  vars:
    _shared: "{{ {'x_from_service': 'smtp'} }}"
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
}

#[test]
fn from_service_smtp_outside_a_block_does_not_read() {
    let p = play(
        r#"
  vars:
    _note: "from_service: 'smtp'"
  tasks: []
"#,
    );
    assert!(!reads_mail(&p));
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
