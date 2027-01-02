//! Every deploy playbook that targets an inventory group refuses an empty one first (static
//! tier, security set).
//!
//! A play whose `hosts:` matches nothing prints "skipping: no hosts matched" and exits 0, so
//! Semaphore records a deploy that did nothing as a success. It happened twice (docs/MISTAKES.md
//! 2.21). The guard exists (`preflight-target-group.yml`) but is opt-in per playbook, so this
//! module derives the population from the playbooks themselves instead of naming a few.
//!
//! A deploy playbook is compliant when every play that targets something other than localhost is
//! preceded by a pre-flight covering that target. Accepted forms:
//!
//! 1. `import_playbook: preflight-target-group.yml` with `preflight_group` and
//!    `preflight_group_expected` both set, non-empty and equal. It covers that exact group; a
//!    `hosts: a:b` union needs both covered.
//! 2. An inline localhost play whose assert takes the `length` of a group lookup, and whose lookup
//!    key is the play's target: `groups[<key>]` or `groups.get(<key>, [])`, where `<key>` is one
//!    identifier or quoted name, optionally `| default('<name>')` (`get` takes an empty-list
//!    default only; either takes an optional `| default([])`), piped straight to `length`. It is
//!    compared ONCE, `> 0`, `!= 0`, or `>=`/`==` a positive integer, and has no
//!    `and`/`or`/`not`/`if`/`else` and no backslash.
//!    The key binds to the target (AC-915), and this paragraph is the one statement of the rule:
//!    - A literal target (`app_svc`) is covered by a key that is that quoted name, never by a
//!      variable.
//!    - A templated target is covered only when it is exactly `{{ <identifier> }}` or
//!      `{{ <identifier> | default('<name>') }}`, by a key on that same identifier whose
//!      `| default('<name>')` is absent or empty, or equals the target's default.
//!    - Ansible templates a play's `hosts:` with that play's own `vars:` (ansible-core 2.20.8,
//!      `ansible/executor/playbook_executor.py`, `get_vars(play=play)` before `post_validate`). So
//!      when the target play sets the identifier in `vars` or in a file of `vars_files`, or has
//!      `vars_prompt` or a `vars_files` entry that cannot be read here, only an absent or empty key
//!      default covers it; and a localhost guard play that sets the
//!      identifier itself does not count.
//!    - So a key default of `other_svc` covers neither `{{ target_service }}` nor
//!      `{{ target_service | default('app_svc') }}`, and an empty one covers both. Quoted text is
//!      blanked, length for length, before the shape check (AC-907).
//!    - Known limits, accepted: the check reads `vars:`, not every way a value is set. A value the
//!      guard play sees but `hosts:` does not (an inventory variable, a `set_fact` or `register`
//!      in the guard play, a role default on either play) can still let the guard test one group
//!      while the play runs another group, or none; so can play-level `tags` (other than
//!      `always`) or `ignore_errors` on the guard play. The templated deploys do none of these.
//!      Their guard plays carry only `tags: [always]`. The variable arrives as a survey extra var
//!      (`deploy-github-runner.yml`) or a wrapper's import var (`deploy-service.yml`, through
//!      `deploy-openbao.yml` and `deploy-semaphore.yml`), and both plays see either. Tracked as
//!      follow-ups.
//!
//! An `import_playbook` of anything else is followed, so a thin wrapper over a guarded playbook is
//! judged by the plays it runs.
//!
//! The ratchet (`known_deploy_without_preflight.txt`) is not an allow-list: every offender must be
//! named there, and every name there must still be an offender. It only shrinks.
//!
//! Replaces platform/tests/test_deploy_playbooks_preflight.bats (plan 24, Phase 4). The checker is
//! the Python program the BATS file embedded, ported with its ordering rules: coverage accumulates
//! in play order, and a missing or templated import contributes nothing.
//!
//! Port map (every BATS @test, once):
//!
//! | BATS @test | Rust fn |
//! | --- | --- |
//! | every deploy playbook targeting a group runs the zero-hosts pre-flight first (ratchet) | `every_deploy_playbook_targeting_a_group_is_guarded_or_on_the_ratchet` |
//! | the known compliant deploys are recognised as compliant | `the_known_compliant_deploys_are_not_offenders` |
//! | checker: a deploy with no pre-flight is an offender | `a_deploy_with_no_preflight_is_an_offender` |
//! | checker: a pre-flight imported AFTER the first group play does not count | `a_preflight_imported_after_the_first_group_play_does_not_count` |
//! | checker: a pre-flight for a different group, or with one var, does not count | `a_preflight_for_another_group_or_with_one_var_does_not_count` |
//! | checker: a union target needs every group covered | `a_union_target_needs_every_group_covered` |
//! | checker: both accepted forms, and a wrapper over a guarded playbook, are compliant | `both_accepted_forms_and_a_wrapper_over_a_guarded_playbook_are_compliant` |
//! | ratchet: a new offender not listed fails, and a listed playbook that complies fails | `the_ratchet_fails_a_new_offender_and_a_listed_playbook_that_complies` |
//! | checker: the repository's own inline guards are recognised | `the_repositorys_own_inline_guards_are_recognised` |
//! | checker: an inline assert that an EMPTY group also passes does not count | `inline_asserts_that_are_not_one_accepted_positive_comparison_do_not_count` |
//! | checker: each accepted positive comparison counts | `each_accepted_positive_comparison_counts` |
//!
//! Added after the port, with no BATS row: `a_legacy_key_wrapper_over_an_unguarded_inner_play_is_an_offender`
//! and `a_legacy_key_assert_guard_is_recognised` (the `ansible.legacy.*` spellings ansible-core
//! runs), `the_ratchet_reads_each_name_trimmed_and_skips_blank_and_comment_lines`, the
//! `longer_name` row of `NOT_ACCEPTED` (a key is compared whole, so `target_service_x` is not
//! `target_service`), and for AC-915 `a_guard_keyed_on_another_group_does_not_cover_the_play`,
//! `a_guard_keyed_on_the_literal_group_covers_the_play`,
//! `guard_key_reads_the_key_from_the_original_text`,
//! `a_templated_target_is_covered_only_by_its_own_variable_and_default`,
//! `a_templated_target_with_a_matching_or_empty_key_default_is_covered`,
//! `a_vars_file_that_does_not_set_the_variable_keeps_a_matching_default`,
//! `an_imported_plays_vars_file_is_read_beside_the_playbook_that_declares_it`, the `getdefaultexpr` row
//! of `NOT_ACCEPTED`, `a_variable_the_play_defines_cannot_bind_a_defaulted_guard` and
//! `a_variable_the_play_defines_is_still_covered_by_an_empty_default`.

use std::collections::BTreeSet;
use std::ffi::OsStr;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use agent_cloud_tests::repo;
use agent_cloud_tests::yaml::{self, Node};
use regex::Regex;

// Every spelling ansible-core runs. The playbook key set is `C._ACTION_IMPORT_PLAYBOOK`
// (ansible-core 2.20.8: import_playbook, ansible.builtin.import_playbook, ansible.legacy.import_playbook).
// A task key `ansible.legacy.<action>` resolves to `<action>`: ansible/plugins/loader.py strips the
// prefix. A wrapper written with the legacy spelling must be followed like the others.
const IMPORT_KEYS: [&str; 3] = [
    "ansible.builtin.import_playbook",
    "ansible.legacy.import_playbook",
    "import_playbook",
];
const ASSERT_KEYS: [&str; 3] = ["ansible.builtin.assert", "ansible.legacy.assert", "assert"];
const TASK_LISTS: [&str; 7] = [
    "tasks",
    "pre_tasks",
    "post_tasks",
    "handlers",
    "block",
    "rescue",
    "always",
];
const PREFLIGHT: &str = "preflight-target-group.yml";
const LOCAL: [&str; 2] = ["localhost", "127.0.0.1"];
const PLAYBOOKS: &str = "platform/playbooks";
const RATCHET: &str = "platform/tests/known_deploy_without_preflight.txt";

/// A lookup key, read as one of two forms and shared by the subscript and the `get` form, so the
/// two cannot drift: an identifier (the variable the target comes from), or a quoted name (a group
/// named literally), each optionally followed by `| default('<name>')`. Quoted text is blanked to
/// `'` + underscores + `'` before the match (`blank_quoted`), so a quoted name is `'_*'` here and
/// its name is read back from the original text at the offsets of `_lit`; `_def` is the default's
/// name, read the same way. `tag` names the groups, which Rust requires to be unique in a pattern.
fn key_pattern(tag: &str) -> String {
    format!(
        r"(?:(?P<{tag}_var>[A-Za-z_]\w*)|'(?P<{tag}_lit>_*)')(?:\s*\|\s*default\(\s*'(?P<{tag}_def>_*)'\s*\))?"
    )
}

// The condition must BE a `length` of one group lookup, from its start to its end: a prefix such
// as `1 + (...)`, a list around it, or a subscript inside a string would otherwise pass (AC-907).
// Quoted text is blanked first, so a group name or a `groups` word in a string cannot stand in for
// the lookup; a condition holding a backslash is refused, since `QUOTED` does not model escapes
// and `'\''` would end a span early (#1169 security review). A key is one name: a `get` key that
// could cross `)` lets its `, [])` close another filter, and a subscript built with `~` reads
// another group (#1169 reviews).
// The comparison value must end the condition, closing parentheses and blanks aside:
// anything after it (`> 0 - 1`, `> 0.5`) could change what the comparison tests (#1151 review).
static GROUP_LENGTH: LazyLock<Regex> = LazyLock::new(|| {
    re(&format!(
        r"^\s*\(*\s*groups(?:\[\s*{sub}\s*\]|\.get\(\s*{get}\s*,\s*\[\s*\]\s*\))(?:\s*\|\s*default\(\s*\[\s*\]\s*\))?\s*\|\s*length\s*\)*\s*(?:>\s*0|!=\s*0|(?:>=|==)\s*[1-9]\d*)\s*\)*\s*$",
        sub = key_pattern("sub"),
        get = key_pattern("get"),
    ))
});
static QUOTED: LazyLock<Regex> = LazyLock::new(|| re(r#"'[^']*'|"[^"]*""#));
static COMPARATOR: LazyLock<Regex> = LazyLock::new(|| re(r"[<>!=]=|[<>]"));
static NEUTRALISER: LazyLock<Regex> = LazyLock::new(|| re(r"\b(?:and|or|not|if|else)\b"));
/// A templated target the inline guard can cover: exactly `{{ <identifier> }}` or
/// `{{ <identifier> | default('<name>') }}` (double quotes too), with nothing else in the subject
/// (AC-915). Group 1 is the variable; group 2 or 3 is the target's default.
static HOSTS_TEMPLATE: LazyLock<Regex> = LazyLock::new(|| {
    re(r#"^\{\{\s*([A-Za-z_]\w*)\s*(?:\|\s*default\(\s*(?:'([^']*)'|"([^"]*)")\s*\))?\s*\}\}$"#)
});

fn re(pattern: &str) -> Regex {
    Regex::new(pattern).expect("valid regex")
}

/// `text` with each quoted span replaced by `'` + underscores + `'` of the same byte length, so an
/// offset in the result is the same offset in `text` (AC-915). The shape check reads this form; a
/// key is then read from `text` at the offsets the blanked match gives.
fn blank_quoted(text: &str) -> String {
    QUOTED
        .replace_all(text, |caps: &regex::Captures| {
            format!("'{}'", "_".repeat(caps[0].len() - 2))
        })
        .into_owned()
}

/// What the checker found in one directory of playbooks.
struct Report {
    /// Each offending file with its first reason, in file-name order.
    offenders: Vec<(String, String)>,
    /// Deploy playbooks that target a group other than localhost.
    checked: usize,
}

/// Every `deploy-*.yml` in `dir`, checked in name order.
fn offenders(dir: &Path) -> Report {
    let mut names: Vec<String> = fs::read_dir(dir)
        .unwrap_or_else(|e| panic!("{}: {e}", dir.display()))
        .map(|entry| {
            entry
                .expect("a directory entry")
                .file_name()
                .to_string_lossy()
                .into_owned()
        })
        .filter(|name| name.starts_with("deploy-") && name.ends_with(".yml"))
        .collect();
    names.sort();

    let mut report = Report {
        offenders: vec![],
        checked: 0,
    };
    for name in names {
        let (reason, targets) = check_playbook(&dir.join(&name));
        report.checked += usize::from(targets);
        if let Some(reason) = reason {
            report.offenders.push((name, reason));
        }
    }
    report
}

/// The first reason a playbook is non-compliant (`None` when it is compliant), and whether it
/// targets a group at all.
fn check_playbook(path: &Path) -> (Option<String>, bool) {
    let mut groups: BTreeSet<String> = BTreeSet::new();
    let mut inline: Vec<GuardKey> = vec![];
    let mut reasons: Vec<String> = vec![];
    let mut targets = false;

    for (play, dir) in plays(path, &[]) {
        if import_target(&play).is_some() {
            match preflight_group(&play) {
                Some(group) => {
                    groups.insert(group);
                }
                None => reasons.push(
                    "pre-flight import without preflight_group == preflight_group_expected"
                        .to_owned(),
                ),
            }
            continue;
        }
        let Some(hosts) = hosts_text(&play) else {
            continue;
        };
        if LOCAL.contains(&hosts.trim()) {
            inline.extend(inline_guard_items(&play, &dir));
            continue;
        }
        targets = true;
        for subject in target_parts(&hosts) {
            if !groups.contains(&subject) && !covered_inline(&subject, &inline, &play, &dir) {
                reasons.push(format!(
                    "play {} targets {subject:?} before any pre-flight covers it",
                    play_name(&play)
                ));
            }
        }
    }
    (reasons.into_iter().next(), targets)
}

/// The plays a playbook runs, in order, with every non-pre-flight `import_playbook` expanded. A
/// missing or templated target contributes nothing. `seen` holds the playbooks already on this
/// import chain, so a cycle ends. Each play comes with the directory of the playbook that declares
/// it, which its `vars_files` are relative to.
fn plays(path: &Path, seen: &[PathBuf]) -> Vec<(Node, PathBuf)> {
    if seen.iter().any(|p| p == path) || !path.is_file() {
        return vec![];
    }
    let mut seen = seen.to_vec();
    seen.push(path.to_path_buf());

    let mut out = vec![];
    let Some(Node::Seq(items)) = yaml::load_one(path) else {
        return out;
    };
    let dir = path.parent().unwrap_or(Path::new("."));
    for play in items.iter().filter(|item| item.as_map().is_some()) {
        match import_target(play) {
            Some(target) if Path::new(target).file_name() != Some(OsStr::new(PREFLIGHT)) => {
                out.extend(plays(&dir.join(target), &seen));
            }
            _ => out.push((play.clone(), dir.to_path_buf())),
        }
    }
    out
}

/// The string an import key names, for a play that carries one. The first import key present is
/// the one read, and only a string counts as a target.
fn import_target(play: &Node) -> Option<&str> {
    let key = IMPORT_KEYS
        .into_iter()
        .find(|key| play.get(key).is_some())?;
    play.get(key)?.as_str()
}

/// The group a pre-flight import covers: `preflight_group`, when it equals
/// `preflight_group_expected` and is not empty. A missing, null, empty or mismatched value covers
/// nothing.
fn preflight_group(play: &Node) -> Option<String> {
    let vars = play.get("vars");
    let group = scalar_text(vars?.get("preflight_group")?)?;
    let expected = scalar_text(vars?.get("preflight_group_expected")?)?;
    (!group.trim().is_empty() && group == expected).then_some(group)
}

/// A scalar as Python's `str()` reads it: a bool is `True` or `False`. A null, a list and a
/// mapping are not group names, so they read as missing.
fn scalar_text(node: &Node) -> Option<String> {
    match node {
        Node::Str(text) => Some(text.clone()),
        Node::Bool(true) => Some("True".to_owned()),
        Node::Bool(false) => Some("False".to_owned()),
        Node::Null | Node::Seq(_) | Node::Map(_) => None,
    }
}

/// The `hosts:` value: a list joined by commas, or the scalar text. A null or missing value is
/// `None`, so the play is skipped.
fn hosts_text(play: &Node) -> Option<String> {
    match play.get("hosts")? {
        Node::Seq(items) => Some(
            items
                .iter()
                .map(|item| scalar_text(item).unwrap_or_default())
                .collect::<Vec<_>>()
                .join(","),
        ),
        other => scalar_text(other),
    }
}

/// What a `hosts:` value needs covered: each group of a literal `a:b` or `a,b` union (a `hosts:`
/// list reads as the comma form), or the whole expression when it is templated.
fn target_parts(hosts: &str) -> Vec<String> {
    if hosts.contains("{{") {
        return vec![hosts.to_owned()];
    }
    hosts
        .split([':', ','])
        .map(str::trim)
        .filter(|part| !part.is_empty())
        .map(str::to_owned)
        .collect()
}

fn play_name(play: &Node) -> String {
    let name = play
        .get("name")
        .and_then(scalar_text)
        .unwrap_or_else(|| "None".to_owned());
    format!("{name:?}")
}

/// Whether an inline guard key covers the subject group of the target `play`, by the binding rule
/// in the module doc (point 2).
fn covered_inline(subject: &str, keys: &[GuardKey], play: &Node, dir: &Path) -> bool {
    if !subject.contains("{{") {
        return keys
            .iter()
            .any(|key| matches!(key, GuardKey::Group(group) if group == subject));
    }
    let Some(caps) = HOSTS_TEMPLATE.captures(subject.trim()) else {
        return false;
    };
    let hosts_default = caps.get(2).or(caps.get(3)).map(|m| m.as_str());
    keys.iter().any(|key| match key {
        GuardKey::Var { name, default } => {
            name == &caps[1]
                && (default.as_deref().is_none_or(str::is_empty)
                    || (default.as_deref() == hosts_default && !play_defines(play, &caps[1], dir)))
        }
        GuardKey::Group(_) => false,
    })
}

/// Whether `play` sets `name` itself, so the value its `hosts:` template runs is one another play
/// cannot see. A `vars:` map that names it does, and so does a file in `vars_files` that names it,
/// read beside the playbook in `dir`. What cannot be read counts as setting every name: any
/// `vars_prompt`, a `vars_files` entry that is templated, missing or not a map, and a `vars:` that
/// is neither a map nor null (AC-915).
fn play_defines(play: &Node, name: &str, dir: &Path) -> bool {
    let sets_it = |file: &Node| {
        let Some(path) = file.as_str().filter(|f| !f.contains("{{")) else {
            return true;
        };
        let path = dir.join(path);
        if !path.is_file() {
            return true;
        }
        match yaml::load_one(&path) {
            Some(Node::Map(entries)) => entries.iter().any(|(key, _)| key.as_str() == Some(name)),
            _ => true,
        }
    };
    let by_file = match play.get("vars_files") {
        None => false,
        Some(Node::Seq(files)) => files.iter().any(sets_it),
        Some(_) => true,
    };
    if by_file || play.get("vars_prompt").is_some() {
        return true;
    }
    match play.get("vars") {
        None | Some(Node::Null) => false,
        Some(Node::Map(entries)) => entries.iter().any(|(key, _)| key.as_str() == Some(name)),
        Some(_) => true,
    }
}

/// The lookup key of each assert condition in a localhost play's tasks (nested blocks included)
/// that a populated group alone satisfies, on a task whose own keys, and its blocks' keys, cannot
/// skip or soften it, minus any variable key the play sets itself (its value is not the one the
/// target reads; module doc, point 2). The play's other keys are not read: the repository's guard
/// plays carry `tags: [verify]` (AC-912).
fn inline_guard_items(play: &Node, dir: &Path) -> Vec<GuardKey> {
    let mut out = vec![];
    for task in tasks(play.get("tasks")) {
        for key in ASSERT_KEYS {
            let Some(body) = task.get(key).filter(|body| body.as_map().is_some()) else {
                continue;
            };
            let conditions: Vec<&Node> = match body.get("that") {
                Some(Node::Seq(items)) => items.iter().collect(),
                Some(single) => vec![single],
                None => vec![],
            };
            out.extend(
                conditions
                    .into_iter()
                    .filter_map(Node::as_str)
                    .filter_map(guard_key)
                    .filter(|key| match key {
                        GuardKey::Var { name, .. } => !play_defines(play, name, dir),
                        GuardKey::Group(_) => true,
                    }),
            );
        }
    }
    out
}

/// The group a guard tests, as its lookup key names it. A literal name (`groups['app_svc']`,
/// `groups.get("app_svc", [])`) is a group, and any default on its key is dropped: a literal is
/// always defined, so the default never applies. A bare identifier (`groups[target_service]`) is
/// the variable the target comes from, with the key's default: `None` when it has none, `Some("")`
/// when the default is empty.
#[derive(Debug, PartialEq, Eq)]
enum GuardKey {
    Group(String),
    Var {
        name: String,
        default: Option<String>,
    },
}

/// The lookup key of one condition that a populated group alone satisfies, or `None` for any other.
/// The shape is `GROUP_LENGTH`, read on the blanked text; the key is then read from the original
/// text at the offsets of the blanked match, so a quoted name is the name written (AC-915). A
/// condition is refused with a backslash (`QUOTED` does not model escapes), with
/// `and`/`or`/`not`/`if`/`else` (read with quotes included), or with other than one comparison.
fn guard_key(text: &str) -> Option<GuardKey> {
    if text.contains('\\') || NEUTRALISER.is_match(text) || COMPARATOR.find_iter(text).count() != 1
    {
        return None;
    }
    let blanked = blank_quoted(text);
    let caps = GROUP_LENGTH.captures(&blanked)?;
    // Blanking keeps every offset, so each span is read from the original text: a quoted name
    // comes back as written, and an identifier as it is.
    let read = |name: &str| caps.name(name).and_then(|m| text.get(m.range()));
    if let Some(literal) = read("sub_lit").or_else(|| read("get_lit")) {
        return Some(GuardKey::Group(literal.to_owned()));
    }
    let name = read("sub_var").or_else(|| read("get_var"))?;
    let default = read("sub_def")
        .or_else(|| read("get_def"))
        .map(str::to_owned);
    Some(GuardKey::Var {
        name: name.to_owned(),
        default,
    })
}

/// The only keys a guard task, or a block around one, may carry. The set is closed, as in
/// `destroy_vm.rs`, rather than a list of bad keys: `when` or `tags` can skip an assert, `loop`
/// over an empty list runs it zero times, `ignore_errors` and `failed_when` swallow its failure,
/// and a block's `rescue` catches it (#1151 review). A key outside the set refuses the guard,
/// fail-safe.
const GUARD_KEYS: [&str; 6] = [
    "name",
    "block",
    "always",
    "ansible.builtin.assert",
    "ansible.legacy.assert",
    "assert",
];

/// Every mapping under `node` that holds a task or play and is certain to run and stop the run on
/// failure, depth first (nested block and always children after their parent). A mapping with a
/// key outside `GUARD_KEYS` is left out together with everything under it.
fn tasks(node: Option<&Node>) -> Vec<&Node> {
    fn walk<'a>(node: Option<&'a Node>, out: &mut Vec<&'a Node>) {
        let Some(Node::Seq(items)) = node else {
            return;
        };
        for item in items.iter().filter(|item| item.as_map().is_some()) {
            let closed = item
                .as_map()
                .into_iter()
                .flatten()
                .all(|(key, _)| key.as_str().is_some_and(|key| GUARD_KEYS.contains(&key)));
            if !closed {
                continue;
            }
            out.push(item);
            for key in TASK_LISTS {
                walk(item.get(key), out);
            }
        }
    }
    let mut out = vec![];
    walk(node, &mut out);
    out
}

/// The names a ratchet lists: each line trimmed, with blank lines and `#` comments dropped. The
/// BATS checker read the file with `read -r`, which strips the surrounding whitespace.
fn ratchet_names(ratchet: &str) -> Vec<&str> {
    ratchet
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .collect()
}

/// Each disagreement between the checker and the ratchet; empty when they agree. A new offender
/// must be listed. A listed name must still be an offender, and must still exist.
fn ratchet_disagreements(report: &Report, ratchet: &str, playbooks: &Path) -> Vec<String> {
    let names = ratchet_names(ratchet);
    let mut bad = vec![];
    for (name, reason) in &report.offenders {
        if !names.contains(&name.as_str()) {
            bad.push(format!(
                "NEW deploy playbook without a pre-flight: {name} ({reason})"
            ));
        }
    }
    for listed in names {
        if !playbooks.join(listed).is_file() {
            bad.push(format!(
                "ratchet names a playbook that no longer exists: {listed}"
            ));
            continue;
        }
        if !report.offenders.iter().any(|(name, _)| name == listed) {
            bad.push(format!(
                "{listed} now runs the pre-flight \u{2014} remove it from the ratchet"
            ));
        }
    }
    bad
}

fn playbooks() -> PathBuf {
    repo::path(PLAYBOOKS)
}

fn offender_names(report: &Report) -> Vec<&str> {
    report
        .offenders
        .iter()
        .map(|(name, _)| name.as_str())
        .collect()
}

/// A temporary directory holding the named files.
fn fixture(files: &[(&str, &str)]) -> tempfile::TempDir {
    let dir = tempfile::tempdir().expect("a temporary directory");
    for (name, text) in files {
        fs::write(dir.path().join(name), text).expect("a fixture file");
    }
    dir
}

/// A deploy playbook whose only guard is one inline assert on `condition`, then a play that
/// targets the templated group.
fn inline_playbook(condition: &str) -> String {
    inline_playbook_for("{{ target_service }}", condition)
}

/// As `inline_playbook`, with the target play's `hosts:` value given.
fn inline_playbook_for(hosts: &str, condition: &str) -> String {
    guarded_playbook(
        hosts,
        &format!(
            "    - name: \"Require a populated group\"\n      ansible.builtin.assert:\n        that: \"{condition}\"\n"
        ),
    )
}

/// A localhost play running `tasks` (indented as a play's task list), then a play whose `hosts:`
/// is `hosts` (a YAML double-quoted scalar).
fn guarded_playbook(hosts: &str, tasks: &str) -> String {
    format!(
        "- name: \"Inline guard\"\n  hosts: localhost\n  tasks:\n{tasks}- name: \"Work\"\n  hosts: \"{hosts}\"\n  tasks: []\n"
    )
}

/// One fixture file per `(name, condition)`, named `deploy-<name>.yml`.
fn inline_fixture(cases: &[(&str, &str)]) -> tempfile::TempDir {
    let files: Vec<(String, String)> = cases
        .iter()
        .map(|(name, condition)| (format!("deploy-{name}.yml"), inline_playbook(condition)))
        .collect();
    let refs: Vec<(&str, &str)> = files
        .iter()
        .map(|(name, text)| (name.as_str(), text.as_str()))
        .collect();
    fixture(&refs)
}

/// Inline asserts that are not exactly one accepted positive comparison, or that name a longer
/// identifier than the target. Each leaves its target unguarded, so each file is an offender. A
/// fail-safe checker refuses what it does not recognise.
const NOT_ACCEPTED: &[(&str, &str)] = &[
    ("ge0", "(groups.get(target_service, []) | length) >= 0"),
    // `> 0 - 1` is `> -1`: arithmetic after the value lets an empty group pass (#1151 review).
    ("arith", "(groups.get(target_service, []) | length) > 0 - 1"),
    ("gtneg", "(groups.get(target_service, []) | length) > -1"),
    (
        "or",
        "(groups.get(target_service, []) | length) > 0 or true",
    ),
    (
        "and",
        "(groups.get(target_service, []) | length) >= 0 and ([1] | length) > 0",
    ),
    (
        "twocmp",
        "((groups.get(target_service, []) | length) >= 0) == (([1] | length) > 0)",
    ),
    ("not", "not (groups.get(target_service, []) | length) > 0"),
    ("reversed", "0 < (groups.get(target_service, []) | length)"),
    ("nolen", "groups.get(target_service) is defined"),
    ("othergroup", "(groups.get(other_var, []) | length) > 0"),
    (
        "fraction",
        "(groups.get(target_service, []) | length) > 0.5",
    ),
    // The target is `target_service`; the guard names `target_service_x`. A key is compared whole,
    // so the prefix is not the target and the file stays an offender.
    (
        "longer_name",
        "(groups.get(target_service_x, []) | length) > 0",
    ),
    // AC-907: the condition must be a `length` of one group lookup, from its start to its end.
    // A string, a list, a prefix, a default that is not an empty list, or no default at all each
    // leave the lookup unproven, so each is refused.
    (
        "stringonly",
        "([1, 'groups', 'target_service'] | length) > 0",
    ),
    (
        "getdefault1",
        "(groups.get(target_service, [1]) | length) > 0",
    ),
    ("quoted", "('groups[target_service] | length' | length) > 0"),
    ("listwrap", "[groups[target_service] | length] | length > 0"),
    ("prefixarith", "(1 + (groups[target_service] | length)) > 0"),
    ("nodefault", "(groups.get(target_service) | length) > 0"),
    // The trailing default must be an empty list too: `default([1])` makes a missing group's
    // length 1, so a misspelled target passes (#1169 final-head review).
    (
        "subdefault1",
        "(groups[target_service] | default([1]) | length) > 0",
    ),
    // The `get` key is one name, optionally `| default('')`: a key that could cross `)` lets the
    // `, [])` belong to another filter, and an empty group passes (#1169 review).
    (
        "ziplongest",
        "(groups.get(target_service) | zip_longest(['x'], []) | length) > 0",
    ),
    // A subscript key is one name too: `~` builds another group's name, so an empty target passes
    // when that group is populated (#1169 CodeRabbit review).
    (
        "subconcat",
        "(groups[target_service ~ '_backup'] | length) > 0",
    ),
    // AC-915: the key is the group, not the target. A default is not the key, so `other_svc` is
    // the group this guards and the target stays unguarded.
    (
        "literalindefault",
        "groups['other_svc' | default('target_service')] | length > 0",
    ),
    // AC-915: `get` closes before its empty-list default, so the lookup is not the `get` form.
    ("gettuple", "(groups.get(a) | default(b), []) | length > 0"),
    // AC-915: a quoted name is a group named literally, never the variable `target_service`.
    ("quotedvarname", "(groups['target_service'] | length) > 0"),
    // AC-915: a non-empty key default must equal the target's default, and this target has none.
    // Refused to keep the rule one comparison, not for a known bypass: with the variable unset the
    // guard tests `x_svc`, but `{{ target_service }}` then fails the play outright.
    (
        "getdefaultexpr",
        "(groups.get(target_service | default('x_svc'), []) | length) > 0",
    ),
];

/// Inline asserts with one accepted positive comparison of `length`. Each guards its target.
const ACCEPTED: &[(&str, &str)] = &[
    ("gt0", "(groups.get(target_service, []) | length) > 0"),
    ("ge1", "groups[target_service] | length >= 1"),
    ("eq1", "groups[target_service] | length == 1"),
    ("ne0", "(groups.get(target_service, []) | length) != 0"),
    (
        "subdefault",
        "(groups[target_service] | default([]) | length) > 0",
    ),
];

#[test]
fn every_deploy_playbook_targeting_a_group_is_guarded_or_on_the_ratchet() {
    // Arrange
    let dir = playbooks();
    let ratchet = fs::read_to_string(repo::path(RATCHET)).expect("the ratchet file");

    // Act
    let report = offenders(&dir);
    let disagreements = ratchet_disagreements(&report, &ratchet, &dir);

    // Assert
    assert!(disagreements.is_empty(), "{}", disagreements.join("\n"));
    // Not vacuous: a glob that matched nothing would make the ratchet trivially agree.
    assert!(
        report.checked >= 20,
        "only {} deploy playbooks target a group; the glob is wrong",
        report.checked
    );
}

#[test]
fn the_known_compliant_deploys_are_not_offenders() {
    // Arrange: the three playbooks that carry the form-1 import. They must exist, or the refusal
    // below would pass for the wrong reason.
    let known = [
        "deploy-postiz.yml",
        "deploy-agentgateway.yml",
        "deploy-o11y.yml",
    ];
    for name in known {
        assert!(
            playbooks().join(name).is_file(),
            "{name} is gone; update this test"
        );
    }

    // Act
    let report = offenders(&playbooks());

    // Assert
    let named = offender_names(&report);
    for name in known {
        assert!(
            !named.contains(&name),
            "{name} is named as an offender: the checker stopped recognising its pre-flight import"
        );
    }
}

#[test]
fn a_deploy_with_no_preflight_is_an_offender() {
    // Arrange
    let dir = fixture(&[(
        "deploy-bare.yml",
        r#"- name: "Phase 1"
  hosts: bare_svc
  tasks: []
"#,
    )]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(
        offender_names(&report).contains(&"deploy-bare.yml"),
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_preflight_imported_after_the_first_group_play_does_not_count() {
    // Arrange: the group play comes first, so the later pre-flight covers nothing yet.
    let dir = fixture(&[(
        "deploy-late.yml",
        r#"- name: "Phase 1"
  hosts: late_svc
  tasks: []
- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: late_svc
    preflight_group_expected: late_svc
"#,
    )]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(
        offender_names(&report).contains(&"deploy-late.yml"),
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_preflight_for_another_group_or_with_one_var_does_not_count() {
    // Arrange: one covers a different group; the other has no `_expected` var.
    let dir = fixture(&[
        (
            "deploy-other.yml",
            r#"- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: other_svc
    preflight_group_expected: other_svc
- name: "Phase 1"
  hosts: real_svc
  tasks: []
"#,
        ),
        (
            "deploy-single.yml",
            r#"- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: single_svc
- name: "Phase 1"
  hosts: single_svc
  tasks: []
"#,
        ),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    let named = offender_names(&report);
    assert!(
        named.contains(&"deploy-other.yml"),
        "{:?}",
        report.offenders
    );
    assert!(
        named.contains(&"deploy-single.yml"),
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_union_target_needs_every_group_covered() {
    // Arrange: the pre-flight covers a_svc only; the play targets a_svc:b_svc.
    let dir = fixture(&[(
        "deploy-union.yml",
        r#"- name: "Pre-flight"
  import_playbook: preflight-target-group.yml
  vars:
    preflight_group: a_svc
    preflight_group_expected: a_svc
- name: "Phase 1"
  hosts: a_svc:b_svc
  tasks: []
"#,
    )]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(
        offender_names(&report).contains(&"deploy-union.yml"),
        "{:?}",
        report.offenders
    );
}

#[test]
fn both_accepted_forms_and_a_wrapper_over_a_guarded_playbook_are_compliant() {
    // Arrange: form 1; form 2 (inline); and a wrapper that imports a guarded playbook.
    let dir = fixture(&[
        (
            "deploy-good.yml",
            r#"- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: good_svc
    preflight_group_expected: good_svc
- name: "Local check"
  hosts: localhost
  tasks: []
- name: "Phase 1"
  hosts: good_svc
  tasks: []
"#,
        ),
        (
            "deploy-inline.yml",
            r#"- name: "Refuse a target group that matches no hosts"
  hosts: localhost
  tasks:
    - name: "Require target_service to name a populated group"
      ansible.builtin.assert:
        that: (groups.get(target_service | default(''), []) | length) > 0
- name: "Work"
  hosts: "{{ target_service }}"
  tasks: []
"#,
        ),
        (
            "guarded.yml",
            r#"- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: wrapped_svc
    preflight_group_expected: wrapped_svc
- name: "Phase 1"
  hosts: wrapped_svc
  tasks: []
"#,
        ),
        (
            "deploy-wrapper.yml",
            r#"- name: "Deploy wrapped"
  import_playbook: guarded.yml
"#,
        ),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 3);
}

#[test]
fn the_ratchet_fails_a_new_offender_and_a_listed_playbook_that_complies() {
    // Arrange: one offender and one compliant playbook.
    let dir = fixture(&[
        (
            "deploy-bare.yml",
            r#"- name: "Phase 1"
  hosts: bare_svc
  tasks: []
"#,
        ),
        (
            "deploy-good.yml",
            r#"- name: "Pre-flight"
  ansible.builtin.import_playbook: preflight-target-group.yml
  vars:
    preflight_group: good_svc
    preflight_group_expected: good_svc
- name: "Phase 1"
  hosts: good_svc
  tasks: []
"#,
        ),
    ]);
    let report = offenders(dir.path());

    // Act: an empty ratchet, a ratchet that lists the compliant one, and an exact ratchet.
    let unlisted = ratchet_disagreements(&report, "", dir.path());
    let listed_compliant =
        ratchet_disagreements(&report, "deploy-bare.yml\ndeploy-good.yml\n", dir.path());
    let exact = ratchet_disagreements(&report, "deploy-bare.yml\n", dir.path());

    // Assert
    assert!(
        unlisted
            .iter()
            .any(|m| m.starts_with("NEW deploy playbook without a pre-flight: deploy-bare.yml")),
        "{unlisted:?}"
    );
    assert!(
        listed_compliant
            .iter()
            .any(|m| m.starts_with("deploy-good.yml now runs the pre-flight")),
        "{listed_compliant:?}"
    );
    assert!(exact.is_empty(), "{exact:?}");
}

#[test]
fn the_repositorys_own_inline_guards_are_recognised() {
    // Arrange: the real files, under deploy- names, so the form the repository uses is read.
    let check_secrets =
        fs::read_to_string(playbooks().join("check-secrets.yml")).expect("check-secrets.yml");
    let verify = fs::read_to_string(playbooks().join("verify-service-health.yml"))
        .expect("verify-service-health.yml");
    let dir = fixture(&[
        ("deploy-check-secrets.yml", check_secrets.as_str()),
        ("deploy-verify-service-health.yml", verify.as_str()),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 2);
}

#[test]
fn inline_asserts_that_are_not_one_accepted_positive_comparison_do_not_count() {
    // Arrange: each condition is refused, and each row is named so a miss names its row.
    let dir = inline_fixture(NOT_ACCEPTED);

    // Act
    let report = offenders(dir.path());

    // Assert
    let named = offender_names(&report);
    let counted: Vec<&str> = NOT_ACCEPTED
        .iter()
        .map(|(name, _)| *name)
        .filter(|name| {
            let file = format!("deploy-{name}.yml");
            !named.contains(&file.as_str())
        })
        .collect();
    assert!(
        counted.is_empty(),
        "these inline asserts counted as a pre-flight: {counted:?}"
    );
}

#[test]
fn a_condition_with_a_backslash_is_refused() {
    // Arrange: an escaped quote ends `QUOTED`'s span early, so the blanked text shows a bare
    // `groups[...] | length > 0` while Jinja renders the whole condition true for an empty group
    // (#1169 security review). Asserted on the check itself: the fixture tables embed each
    // condition in a YAML double-quoted string, where a backslash is an escape of its own.
    let bypass = r"groups[('\'' ~ target_service)[1:]] | length + ['\''] | length > 0";

    // Act and assert
    assert!(guard_key(bypass).is_none(), "{bypass}");
    assert_eq!(
        guard_key("(groups.get(target_service, []) | length) > 0"),
        Some(GuardKey::Var {
            name: "target_service".to_owned(),
            default: None,
        })
    );
}

#[test]
fn guard_key_reads_the_key_from_the_original_text() {
    // Arrange and act: a quoted name is read as written, a bare name is the variable with its
    // key's default (AC-915). The blanked text holds no names at all.
    let literal = guard_key("groups.get('opa_svc', []) | length == 1");
    let variable = guard_key("(groups[target_service | default('x')] | length) > 0");
    let empty_default = guard_key("(groups.get(target_service | default(''), []) | length) > 0");
    let double = guard_key(r#"(groups.get("app_svc", []) | length) > 0"#);

    // Assert
    assert_eq!(literal, Some(GuardKey::Group("opa_svc".to_owned())));
    assert_eq!(
        variable,
        Some(GuardKey::Var {
            name: "target_service".to_owned(),
            default: Some("x".to_owned()),
        })
    );
    assert_eq!(
        empty_default,
        Some(GuardKey::Var {
            name: "target_service".to_owned(),
            default: Some(String::new()),
        })
    );
    assert_eq!(double, Some(GuardKey::Group("app_svc".to_owned())));
}

#[test]
fn a_guard_keyed_on_another_group_does_not_cover_the_play() {
    // Arrange: each target is a literal group the guard does not test. The first is the redirect:
    // the guard's default names the target's group, so a checker that reads the name anywhere in
    // the condition counts it as covered (AC-915).
    let redirect = inline_playbook_for(
        "other_svc",
        "(groups.get(target_service | default('other_svc'), []) | length) > 0",
    );
    let subscript = inline_playbook_for("app_svc", "(groups[target_service] | length) > 0");
    let literal = inline_playbook_for("app_svc", "(groups['other_svc'] | length) > 0");
    let dir = fixture(&[
        ("deploy-redirect.yml", redirect.as_str()),
        ("deploy-subscript.yml", subscript.as_str()),
        ("deploy-literal.yml", literal.as_str()),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(
        offender_names(&report),
        [
            "deploy-literal.yml",
            "deploy-redirect.yml",
            "deploy-subscript.yml"
        ],
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_guard_keyed_on_the_literal_group_covers_the_play() {
    // Arrange: the literal target is the group the guard tests, in each accepted spelling.
    let subscript = inline_playbook_for("app_svc", "(groups['app_svc'] | length) > 0");
    let get = inline_playbook_for("app_svc", "(groups.get('app_svc', []) | length) > 0");
    let defaulted = inline_playbook_for(
        "app_svc",
        "groups.get('app_svc' | default(''), []) | length == 1",
    );
    let dir = fixture(&[
        ("deploy-subscript.yml", subscript.as_str()),
        ("deploy-get.yml", get.as_str()),
        ("deploy-defaulted.yml", defaulted.as_str()),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 3);
}

#[test]
fn a_templated_target_is_covered_only_by_its_own_variable_and_default() {
    // Arrange: each guard is an offender (AC-915). (a) the target is `<name>_svc` while the guard
    // tests `<name>`; (b) a filter changes the target's text; (c) the target defaults to app_svc
    // and the key to other_svc, so with the variable undefined the guard passes on other_svc and
    // the play runs app_svc.
    let suffixed = inline_playbook_for(
        "{{ target_service }}_svc",
        "(groups[target_service] | length) > 0",
    );
    let filtered = inline_playbook_for(
        "{{ target_service | lower }}",
        "(groups[target_service] | length) > 0",
    );
    let defaulted = inline_playbook_for(
        "{{ target_service | default('app_svc') }}",
        "(groups.get(target_service | default('other_svc'), []) | length) > 0",
    );
    let dir = fixture(&[
        ("deploy-suffixed.yml", suffixed.as_str()),
        ("deploy-filtered.yml", filtered.as_str()),
        ("deploy-defaulted.yml", defaulted.as_str()),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(
        offender_names(&report),
        [
            "deploy-defaulted.yml",
            "deploy-filtered.yml",
            "deploy-suffixed.yml"
        ],
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_templated_target_with_a_matching_or_empty_key_default_is_covered() {
    // Arrange: each guard is covered (AC-915). The key's default is the group the target defaults
    // to, or empty, and the play sets no variable of its own. With the variable undefined the guard
    // tests the group the play runs, or fails on an empty name.
    let matching = inline_playbook_for(
        "{{ target_service | default('app_svc') }}",
        "(groups.get(target_service | default('app_svc'), []) | length) > 0",
    );
    let empty = inline_playbook_for(
        "{{ target_service | default('app_svc') }}",
        "(groups.get(target_service | default(''), []) | length) > 0",
    );
    let dir = fixture(&[
        ("deploy-matching.yml", matching.as_str()),
        ("deploy-empty.yml", empty.as_str()),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 2);
}

#[test]
fn a_variable_the_play_defines_cannot_bind_a_defaulted_guard() {
    // Arrange: each guard is an offender (AC-915). (a) the target play sets target_service, so the
    // group it runs is app_svc whatever the guard reads, and the guard's other_svc default cannot
    // stand for it. (b) the target play has a vars_files entry that sets the variable, or that is not
    // there to read, so even a default equal to the target's (app_svc) does not cover it. (c) the localhost guard play sets
    // target_service: play vars do not reach the target, so the guard tests other_svc while the
    // target reads its own value, and with no default that value is unset and the play errors
    // (the rule is what is refused here, not a silent run). (c2) the same guard, with the target
    // defaulting to app_svc: the play then runs app_svc with the guard passed on other_svc.
    let target_vars = r#"- name: "Inline guard"
  hosts: localhost
  tasks:
    - name: "Require a populated group"
      ansible.builtin.assert:
        that: "(groups.get(target_service | default('other_svc'), []) | length) > 0"
- name: "Work"
  hosts: "{{ target_service }}"
  vars:
    target_service: app_svc
  tasks: []
"#;
    let vars_files = r#"- name: "Inline guard"
  hosts: localhost
  tasks:
    - name: "Require a populated group"
      ansible.builtin.assert:
        that: "(groups.get(target_service | default('app_svc'), []) | length) > 0"
- name: "Work"
  hosts: "{{ target_service | default('app_svc') }}"
  vars_files:
    - x.yml
  tasks: []
"#;
    let vars_files_set = vars_files.replace("x.yml", "sets.yml");
    let guard_vars = r#"- name: "Inline guard"
  hosts: localhost
  vars:
    target_service: other_svc
  tasks:
    - name: "Require a populated group"
      ansible.builtin.assert:
        that: "(groups.get(target_service, []) | length) > 0"
- name: "Work"
  hosts: "{{ target_service }}"
  tasks: []
"#;
    let guard_vars_default = r#"- name: "Inline guard"
  hosts: localhost
  vars:
    target_service: other_svc
  tasks:
    - name: "Require a populated group"
      ansible.builtin.assert:
        that: "(groups.get(target_service, []) | length) > 0"
- name: "Work"
  hosts: "{{ target_service | default('app_svc') }}"
  tasks: []
"#;
    let dir = fixture(&[
        ("deploy-target-vars.yml", target_vars),
        ("deploy-vars-files.yml", vars_files),
        ("deploy-vars-files-set.yml", &vars_files_set),
        ("sets.yml", "target_service: other_svc\n"),
        ("deploy-guard-vars.yml", guard_vars),
        ("deploy-guard-vars-default.yml", guard_vars_default),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(
        offender_names(&report),
        [
            "deploy-guard-vars-default.yml",
            "deploy-guard-vars.yml",
            "deploy-target-vars.yml",
            "deploy-vars-files-set.yml",
            "deploy-vars-files.yml"
        ],
        "{:?}",
        report.offenders
    );
}

#[test]
fn a_vars_file_that_does_not_set_the_variable_keeps_a_matching_default() {
    // Arrange: deploy-agentgateway.yml's shape. The file is read and sets something else, so the
    // guard and the target both fall back to app_svc.
    let text = inline_playbook_for(
        "{{ target_service | default('app_svc') }}",
        "groups[target_service | default('app_svc')] | default([]) | length > 0",
    )
    .replace(
        "\n  tasks: []",
        "\n  vars_files:\n    - vars/other.yml\n  tasks: []",
    );
    let dir = fixture(&[("deploy-other-vars.yml", text.as_str())]);
    fs::create_dir(dir.path().join("vars")).expect("the vars directory");
    fs::write(dir.path().join("vars/other.yml"), "another: value\n").expect("the vars file");

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 1);
}

#[test]
fn an_imported_plays_vars_file_is_read_beside_the_playbook_that_declares_it() {
    // Arrange: the wrapper's directory has a file of the same name that does not set the variable.
    let inner = inline_playbook_for(
        "{{ target_service | default('app_svc') }}",
        "groups[target_service | default('app_svc')] | default([]) | length > 0",
    )
    .replace(
        "\n  tasks: []",
        "\n  vars_files:\n    - own.yml\n  tasks: []",
    );
    let dir = fixture(&[
        ("deploy-wrapper.yml", "- import_playbook: sub/inner.yml\n"),
        ("own.yml", "another: value\n"),
    ]);
    fs::create_dir(dir.path().join("sub")).expect("the imported playbook's directory");
    fs::write(dir.path().join("sub/inner.yml"), inner).expect("the imported playbook");
    fs::write(
        dir.path().join("sub/own.yml"),
        "target_service: other_svc\n",
    )
    .expect("its vars");

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(report.offenders.len(), 1, "{:?}", report.offenders);
    assert_eq!(report.checked, 1);
}

#[test]
fn a_variable_the_play_defines_is_still_covered_by_an_empty_default() {
    // Arrange: the target play sets target_service to ungrouped and its guard defaults to '', the
    // shape deploy-service.yml uses. The guard then fails on an empty name, so the play's own
    // value is never run unguarded: covered.
    let text = r#"- name: "Inline guard"
  hosts: localhost
  tasks:
    - name: "Require a populated group"
      ansible.builtin.assert:
        that: "(groups.get(target_service | default(''), []) | length) > 0"
- name: "Work"
  hosts: "{{ target_service }}"
  vars:
    target_service: ungrouped
  tasks: []
"#;
    let dir = fixture(&[("deploy-empty-default.yml", text)]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 1);
}

#[test]
fn each_accepted_positive_comparison_counts() {
    // Arrange
    let dir = inline_fixture(ACCEPTED);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, ACCEPTED.len());
}

#[test]
fn a_legacy_key_wrapper_over_an_unguarded_inner_play_is_an_offender() {
    // Arrange: the wrapper uses `ansible.legacy.import_playbook`, which ansible-core runs as an
    // import. It must be followed, so the unguarded play in the inner playbook is refused. Under
    // the short and FQCN keys alone the wrapper reads as a play with no hosts, and nothing counts.
    let dir = fixture(&[
        (
            "inner.yml",
            r#"- name: "Phase 1"
  hosts: inner_svc
  tasks: []
"#,
        ),
        (
            "deploy-legacy-wrapper.yml",
            r#"- name: "Deploy inner"
  ansible.legacy.import_playbook: inner.yml
"#,
        ),
    ]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(
        offender_names(&report).contains(&"deploy-legacy-wrapper.yml"),
        "{:?}",
        report.offenders
    );
    assert_eq!(report.checked, 1);
}

#[test]
fn a_legacy_key_assert_guard_is_recognised() {
    // Arrange: the populated-group guard written with `ansible.legacy.assert`, the spelling that
    // loader.py resolves to the `assert` action. The same guard under the FQCN key is compliant.
    let text = inline_playbook("(groups.get(target_service, []) | length) > 0")
        .replace("ansible.builtin.assert:", "ansible.legacy.assert:");
    let dir = fixture(&[("deploy-legacy-assert.yml", text.as_str())]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert!(report.offenders.is_empty(), "{:?}", report.offenders);
    assert_eq!(report.checked, 1);
}

#[test]
fn the_ratchet_reads_each_name_trimmed_and_skips_blank_and_comment_lines() {
    // Arrange: one offender, listed with surrounding whitespace, a comment and blank lines, as a
    // hand-edited ratchet can be.
    let dir = fixture(&[(
        "deploy-bare.yml",
        r#"- name: "Phase 1"
  hosts: bare_svc
  tasks: []
"#,
    )]);
    let report = offenders(dir.path());
    let padded = "  deploy-bare.yml  \n\n# a comment\n   \n";

    // Act
    let disagreements = ratchet_disagreements(&report, padded, dir.path());

    // Assert
    assert!(disagreements.is_empty(), "{disagreements:?}");
}

#[test]
fn a_hosts_list_is_covered_by_a_preflight_for_each_group() {
    // Arrange: `hosts: [a_svc, b_svc]` reads as `a_svc,b_svc`; both groups have a pre-flight.
    // A second file covers only a_svc, so the split must still name b_svc (#1151 review).
    let preflight = |group: &str| {
        format!(
            "- name: \"Pre-flight {group}\"\n  import_playbook: preflight-target-group.yml\n  vars:\n    preflight_group: {group}\n    preflight_group_expected: {group}\n"
        )
    };
    let work = "- name: \"Work\"\n  hosts: [a_svc, b_svc]\n  tasks: []\n";
    let both = format!("{}{}{work}", preflight("a_svc"), preflight("b_svc"));
    let one = format!("{}{work}", preflight("a_svc"));
    let dir = fixture(&[("deploy-both.yml", &both), ("deploy-one.yml", &one)]);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(
        offender_names(&report),
        vec!["deploy-one.yml"],
        "{:?}",
        report.offenders
    );
}

#[test]
fn an_assert_that_can_be_skipped_or_ignored_is_not_a_guard() {
    // Arrange: an accepted condition on an assert that does not always stop the run.
    let condition = "(groups.get(target_service, []) | length) > 0";
    let single = |extra: &str| {
        guarded_playbook(
            "{{ target_service }}",
            &format!(
                "    - name: \"Require\"\n      ansible.builtin.assert:\n        that: \"{condition}\"\n      {extra}\n"
            ),
        )
    };
    let rescued = guarded_playbook(
        "{{ target_service }}",
        &format!(
            "    - name: \"Block\"\n      block:\n        - name: \"Require\"\n          ansible.builtin.assert:\n            that: \"{condition}\"\n      rescue:\n        - ansible.builtin.debug:\n            msg: caught\n"
        ),
    );
    let cases = [
        ("deploy-when.yml", single("when: false")),
        ("deploy-ignore.yml", single("ignore_errors: true")),
        ("deploy-failed-when.yml", single("failed_when: false")),
        ("deploy-tags.yml", single("tags: [never]")),
        ("deploy-loop.yml", single("loop: []")),
        ("deploy-rescue.yml", rescued),
    ];
    let refs: Vec<(&str, &str)> = cases.iter().map(|(n, t)| (*n, t.as_str())).collect();
    let dir = fixture(&refs);

    // Act
    let report = offenders(dir.path());

    // Assert
    assert_eq!(
        offender_names(&report),
        [
            "deploy-failed-when.yml",
            "deploy-ignore.yml",
            "deploy-loop.yml",
            "deploy-rescue.yml",
            "deploy-tags.yml",
            "deploy-when.yml"
        ],
        "{:?}",
        report.offenders
    );
}
