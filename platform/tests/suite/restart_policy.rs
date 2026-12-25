//! Containers must come back on their own after a host reboot (static tier).
//!
//! Podman has no daemon. At boot, `podman-restart.service` (system unit for rootful, user
//! unit for rootless) runs `podman start --all --filter restart-policy=always` on podman
//! 4.9.3, so it starts ONLY `restart: always` containers. A container declared
//! `unless-stopped` stays down: production OpenBao sat stopped for three days after the
//! 2026-09-19 reboot this way (docs/MISTAKES.md 10.15). Docker honours `always` too, so one
//! policy is correct on both engines.
//!
//! Replaces `platform/tests/test_restart_policy.bats` (plan 24, Phase 1 pilot).

use std::collections::{BTreeMap, BTreeSet};

use agent_cloud_tests::process;
use agent_cloud_tests::repo;
use agent_cloud_tests::text;
use agent_cloud_tests::yaml::{self, Node};

const COMPOSE_SPECS: [&str; 4] = [
    "platform/**/*compose*.yml",
    "platform/**/*compose*.yaml",
    "agents/**/*compose*.yml",
    "agents/**/*compose*.yaml",
];

const BASE_NAMES: [&str; 4] = [
    "compose.yml",
    "compose.yaml",
    "docker-compose.yml",
    "docker-compose.yaml",
];

/// One service's effective restart policy and labels after the overlays of its directory.
#[derive(Default)]
struct Effective {
    restart: Option<Node>,
    file: String,
    /// Values kept as YAML nodes: a bare `true` is a boolean, not the string "true".
    labels: BTreeMap<String, Node>,
}

/// Compose merges a directory's overlays over its base file. A service with no `restart`
/// key keeps Compose's default ("no" restart), labels merge by key.
fn effective_services(files: &[String]) -> BTreeMap<(String, String), Effective> {
    let mut by_dir: BTreeMap<String, Vec<(bool, String, Node)>> = BTreeMap::new();
    for file in files {
        let Some(doc) = yaml::load_one(&repo::path(file)) else {
            continue;
        };
        // A task list with "compose" in its name is not a compose file.
        let Some(services) = doc
            .get("services")
            .filter(|s| s.as_map().is_some())
            .cloned()
        else {
            continue;
        };
        let (dir, name) = file.rsplit_once('/').unwrap_or(("", file));
        let is_overlay = !BASE_NAMES.contains(&name);
        by_dir
            .entry(dir.to_owned())
            .or_default()
            .push((is_overlay, file.clone(), services));
    }

    let mut out = BTreeMap::new();
    for (dir, mut docs) in by_dir {
        docs.sort_by(|a, b| (a.0, &a.1).cmp(&(b.0, &b.1))); // base first, then overlays by name
        for (_, file, services) in docs {
            for (name, svc) in services.as_map().unwrap_or_default() {
                // A bare `yes`/`no`/`null` service name is a YAML 1.1 boolean or null, not text.
                let Some(name) = name.as_str().map(str::to_owned) else {
                    panic!("{file}: service name {name:?} is not a string");
                };
                let entry: &mut Effective = out.entry((dir.clone(), name)).or_default();
                if svc.get("restart").is_some() || entry.file.is_empty() {
                    entry.restart = svc.get("restart").cloned();
                    entry.file = file.clone();
                }
                match svc.get("labels") {
                    Some(Node::Map(pairs)) => {
                        for (k, v) in pairs {
                            if let Some(k) = k.as_str() {
                                entry.labels.insert(k.to_owned(), v.clone());
                            }
                        }
                    }
                    Some(Node::Seq(items)) => {
                        for item in items {
                            if let Some((k, v)) = item.as_str().and_then(|s| s.split_once('=')) {
                                entry.labels.insert(k.to_owned(), Node::Str(v.to_owned()));
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    out
}

#[test]
fn every_services_effective_policy_is_always_or_a_labelled_one_shot_no() {
    // Arrange
    let files = repo::ls_files(&COMPOSE_SPECS);
    assert!(
        files.len() > 10,
        "found only {} compose files; the glob is wrong",
        files.len()
    );
    let services = effective_services(&files);

    // Act
    let bad: Vec<String> = services
        .iter()
        .filter_map(|((_, name), eff)| {
            // Exactly the string "true", as the BATS original required (`str(v) != 'true'`): a
            // bare `true` is a YAML 1.1 boolean and is refused, like a bare `no` below.
            let labelled =
                eff.labels.get("agent-cloud.one-shot") == Some(&Node::Str("true".into()));
            match &eff.restart {
                Some(Node::Str(p)) if p == "always" => None,
                // "no" is for one-shot init containers, which must declare themselves: the
                // persistence check accepts "no" only from a labelled container that exited 0.
                Some(Node::Str(p)) if p == "no" && labelled => None,
                Some(Node::Str(p)) if p == "no" => Some(format!(
                    "{}: service {name}: restart 'no' without label agent-cloud.one-shot: \"true\"",
                    eff.file
                )),
                // A bare `no` is YAML 1.1 false to PyYAML and podman-compose, not the policy "no".
                other => Some(format!("{}: service {name}: restart={other:?}", eff.file)),
            }
        })
        .collect();

    // Assert
    assert!(
        bad.is_empty(),
        "services podman will not start at boot:\n{}",
        bad.join("\n")
    );
}

#[test]
fn no_container_is_started_with_restart_unless_stopped() {
    // This file names the flag, so it excludes itself.
    let hits = repo::grep(
        "--restart[= ]+unless-stopped",
        &[
            "platform",
            "agents",
            "scripts",
            ":!platform/tests/suite/restart_policy.rs",
        ],
    );
    assert!(hits.is_empty(), "{}", hits.join("\n"));
}

/// A container started by hand with `run -d` declares its policy on the command line; with none it
/// stays down after a reboot. The NetBox orb agent was down for 17 days this way (docs/MISTAKES.md
/// 10.15, occurrence 2). The local-dev bootstrap is exempt: it runs on a workstation, and starts its
/// own stopped containers when run again.
#[test]
fn every_detached_run_names_restart_always() {
    let hits = repo::grep(
        "run (-d|--detach)",
        &[
            "platform",
            ":!platform/tests",
            ":!platform/playbooks/bootstrap-local-dev.yml",
            ":!*.md",
        ],
    );
    assert!(!hits.is_empty(), "no detached container start was found");

    let files: BTreeSet<&str> = hits
        .iter()
        .filter_map(|hit| hit.split(':').next())
        .collect();
    let mut missing = Vec::new();
    for file in files {
        // One line per command, its backslash continuations joined.
        let commands = text::read(file).replace("\\\n", " ");
        for command in commands.lines() {
            if text::any_line(command, "run (-d|--detach)")
                && !text::any_line(command, "--restart[= ]+always")
            {
                missing.push(format!("{file}: {}", command.trim()));
            }
        }
    }

    assert!(missing.is_empty(), "no `--restart always`: {missing:#?}");
}

#[test]
fn the_shared_preamble_includes_the_linger_task() {
    let tasks = repo::tasks("platform/playbooks/tasks/place-monorepo.yml");

    let includes_linger = tasks.iter().any(|t| {
        ["ansible.builtin.include_tasks", "include_tasks"]
            .iter()
            .any(|m| t.get(m).and_then(Node::as_str) == Some("enable-linger.yml"))
    });

    assert!(
        includes_linger,
        "place-monorepo.yml does not include_tasks enable-linger.yml"
    );
}

/// The block that holds `task`: it sets the container user and the unit directories.
fn block_of<'a>(tasks: &'a [Node], task: &Node) -> &'a Node {
    tasks
        .iter()
        .find(|t| {
            t.get("block")
                .and_then(Node::as_seq)
                .is_some_and(|b| b.contains(task))
        })
        .expect("the task sits in a block")
}

#[test]
fn the_linger_task_links_podmans_user_boot_unit_as_the_container_user() {
    // Linger alone starts an empty user manager: the unit ships disabled.
    let tasks = repo::tasks("platform/playbooks/tasks/enable-linger.yml");
    let link = tasks
        .iter()
        .find(|t| {
            t.get("ansible.builtin.file")
                .and_then(|f| f.get("src"))
                .and_then(Node::as_str)
                == Some("/usr/lib/systemd/user/podman-restart.service")
        })
        .expect("a file task linking /usr/lib/systemd/user/podman-restart.service");
    let block = block_of(&tasks, link);

    let file = link.get("ansible.builtin.file").unwrap();
    assert_eq!(file.get("state").and_then(Node::as_str), Some("link"));
    assert_eq!(
        file.get("dest").and_then(Node::as_str),
        Some("{{ _unit_dir }}/default.target.wants/podman-restart.service")
    );
    let unit_dir = block
        .get("vars")
        .and_then(|v| v.get("_unit_dir"))
        .and_then(Node::as_str)
        .unwrap_or_default();
    assert!(
        unit_dir.ends_with("/.config/systemd/user"),
        "_unit_dir = {unit_dir:?}"
    );
    // Owned by the container user, not root, so their systemd reads it.
    assert_eq!(
        block.get("become_user").and_then(Node::as_str),
        Some("{{ linger_user | default(ansible_user) }}")
    );
}

/// Starts the containers podman 4.9.3 leaves down after a crash or a failed start (docs/LESSONS.md L-082).
const RETRY_UNIT: &str = "platform/playbooks/files/agent-cloud-container-retry.service";

/// Runs the unit's own shell command against fake `podman`, `sleep` and `systemd-run`, and
/// returns the commands `systemd-run` was given. `states` is what `podman ps` prints on the first
/// and on the later checks (state, id) for the `restart: always` containers, `held` the ids a person
/// stopped or that never ran, and `needs` the ids a container requires. An id named only in `needs` is
/// a container with another restart policy. `podman inspect` fails, as podman does, when
/// an id is `gone`.
fn retry_starts(states: [&str; 2], held: &[&str], needs: &[(&str, &str)]) -> Vec<String> {
    let unit = text::read(RETRY_UNIT);
    let command = unit
        .lines()
        .find_map(|l| l.strip_prefix("ExecStart=/bin/sh -c '"))
        .and_then(|l| l.strip_suffix('\''))
        .expect("ExecStart runs one single-quoted /bin/sh command");
    // systemd rewrites these before the shell sees them, and this test does not.
    for special in ["%", "${", "$$", "\\"] {
        assert!(!command.contains(special), "{special} in ExecStart");
    }
    let dir = tempfile::tempdir().unwrap();
    for (n, text) in states.iter().enumerate() {
        std::fs::write(dir.path().join(format!("state{n}")), text).unwrap();
    }
    for id in held {
        std::fs::write(dir.path().join(format!("held-{id}")), "").unwrap();
    }
    for (id, requires) in needs {
        std::fs::write(dir.path().join(format!("needs-{id}")), requires).unwrap();
    }
    let all: BTreeSet<&str> = states
        .iter()
        .flat_map(|s| s.lines().filter_map(|l| l.split(' ').nth(1)))
        .chain(needs.iter().flat_map(|(id, requires)| [*id, *requires]))
        .collect();
    std::fs::write(dir.path().join("all"), Vec::from_iter(all).join("\n")).unwrap();
    std::fs::write(dir.path().join("starts"), "").unwrap();
    let path = process::fake_bin(
        dir.path(),
        &[
            (
                "podman",
                "case \"$*\" in\n\
                 'ps -aq --no-trunc') cat \"$FAKE/all\" ;;\n\
                 'ps -a --no-trunc --filter restart-policy=always '*)\n\
                 cat \"$FAKE/state0\"; mv \"$FAKE/state1\" \"$FAKE/state0\" 2>/dev/null; : ;;\n\
                 'inspect --format {{if not .State.Running}}{{or .State.StoppedByUser .State.StartedAt.IsZero}} {{.Id}} {{.Dependencies}}{{end}} '*)\n\
                 shift 3; for i; do [ \"$i\" != gone ] || exit 125\n\
                 if grep -qx \"running $i\" \"$FAKE/state0\"; then echo; continue; fi\n\
                 held=false; [ -e \"$FAKE/held-$i\" ] && held=true\n\
                 echo \"$held $i [$(cat \"$FAKE/needs-$i\" 2>/dev/null)]\"; done ;;\n\
                 *) exit 9 ;; esac\n",
            ),
            ("sleep", "exit 0\n"),
            ("systemd-run", "echo \"$*\" >> \"$FAKE/starts\"\n"),
        ],
    );
    process::scrubbed("/bin/sh", dir.path())
        .args(["-c", command])
        .env("PATH", path)
        .env("FAKE", dir.path())
        .assert()
        .success();
    std::fs::read_to_string(dir.path().join("starts"))
        .unwrap()
        .lines()
        .map(str::to_owned)
        .collect()
}

const START: &str = "--user --scope --quiet podman start";

#[test]
fn the_retry_unit_starts_only_containers_podman_left_down_on_both_checks() {
    // aaa crashed, and bbb failed to start at boot. ccc came back between the checks, and ddd went
    // down only after the first one, so both may still be mid-restart.
    // Its own scope: a `podman start` in the oneshot's cgroup dies when ExecStart returns.
    assert_eq!(
        retry_starts(
            [
                "stopped aaa\ncreated bbb\nstopped ccc\n",
                "stopped aaa\ncreated bbb\nrunning ccc\nstopped ddd\n",
            ],
            &[],
            &[]
        ),
        [format!("{START} aaa"), format!("{START} bbb")]
    );
}

#[test]
fn the_retry_unit_leaves_what_a_person_stopped_and_what_never_ran() {
    // A person stopped aaa. bbb never ran, so a deploy may be holding it back. ccc is down for neither reason.
    let states = "exited aaa\ncreated bbb\nexited ccc\n";
    assert_eq!(
        retry_starts([states, states], &["aaa", "bbb"], &[]),
        [format!("{START} ccc")]
    );
}

#[test]
fn the_retry_unit_leaves_a_container_that_reaches_a_held_one_through_any_requirement() {
    // `podman start` starts what a container requires, at any depth. aaa reaches ddd, which is held, through
    // bbb, and eee needs fff, which is held and has another restart policy, so all three wait. ggg needs ccc,
    // and podman does not look past a running requirement, so ggg starts although ccc needs ddd.
    let states = "stopped aaa\nstopped bbb\nrunning ccc\nexited ddd\nstopped eee\nstopped ggg\n";
    let needs = [
        ("aaa", "bbb"),
        ("bbb", "ddd"),
        ("ccc", "ddd"),
        ("eee", "fff"),
        ("ggg", "ccc"),
    ];
    assert_eq!(
        retry_starts([states, states], &["ddd", "fff"], &needs),
        [format!("{START} ggg")]
    );
}

#[test]
fn the_retry_unit_starts_nothing_when_podman_cannot_say_who_stopped_what() {
    // `gone` was removed after `podman ps`, so `podman inspect` prints aaa and still fails.
    let states = "stopped aaa\nstopped gone\n";
    assert!(retry_starts([states, states], &[], &[]).is_empty());
}

#[test]
fn the_retry_unit_starts_nothing_when_no_container_was_down_at_the_first_check() {
    assert!(retry_starts(["running aaa\n", "stopped aaa\n"], &[], &[]).is_empty());
}

#[test]
fn the_linger_task_installs_links_and_starts_the_retry_timer_as_the_container_user() {
    let tasks = repo::tasks("platform/playbooks/tasks/enable-linger.yml");
    let named = |name: &str| {
        tasks
            .iter()
            .find(|t| t.get("name").and_then(Node::as_str) == Some(name))
            .unwrap_or_else(|| panic!("no task named {name:?}"))
    };
    let arg = |t: &Node, module: &str, key: &str| -> String {
        t.get(module)
            .and_then(|m| m.get(key))
            .and_then(Node::as_str)
            .unwrap_or_default()
            .to_owned()
    };
    let install = named("Install the container retry service and timer");
    let link = named("Link the container retry timer into timers.target");
    let start = named("Start the container retry timer");

    let installed: Vec<&str> = install
        .get("loop")
        .and_then(Node::as_seq)
        .unwrap_or_default()
        .iter()
        .filter_map(Node::as_str)
        .collect();
    assert_eq!(
        installed,
        [
            "agent-cloud-container-retry.service",
            "agent-cloud-container-retry.timer"
        ]
    );
    assert_eq!(
        arg(link, "ansible.builtin.file", "dest"),
        "{{ _unit_dir }}/timers.target.wants/agent-cloud-container-retry.timer"
    );
    assert_eq!(arg(link, "ansible.builtin.file", "state"), "link");
    assert_eq!(
        arg(link, "ansible.builtin.file", "force"),
        "{{ ansible_check_mode }}"
    );
    // The live start runs outside check mode, on the user's own systemd.
    let systemd = "ansible.builtin.systemd_service";
    assert_eq!(
        arg(start, systemd, "name"),
        "agent-cloud-container-retry.timer"
    );
    assert_eq!(arg(start, systemd, "scope"), "user");
    assert_eq!(
        start.get("when").and_then(Node::as_str),
        Some("not ansible_check_mode")
    );
    for task in [install, link, start] {
        assert_eq!(
            block_of(&tasks, task)
                .get("become_user")
                .and_then(Node::as_str),
            Some("{{ linger_user | default(ansible_user) }}")
        );
    }
}

#[test]
fn one_container_that_cannot_start_at_boot_does_not_take_the_others_down() {
    // `podman start` ends with 125 then; a failed unit loses the monitors of what did start (L-084).
    const DROP_IN: &str = "files/podman-restart-drop-in.conf";
    let conf = std::fs::read_to_string(repo::path("platform/playbooks").join(DROP_IN)).unwrap();
    assert!(
        conf.contains("\n[Service]\nSuccessExitStatus=125\n"),
        "{conf}"
    );

    for (playbook, unit_dir) in [
        (
            "platform/playbooks/tasks/enable-linger.yml",
            "{{ _unit_dir }}",
        ),
        (
            "platform/playbooks/ensure-service-persistence.yml",
            "/etc/systemd/system",
        ),
    ] {
        let dest = format!("{unit_dir}/podman-restart.service.d/agent-cloud.conf");
        assert!(
            repo::tasks(playbook).iter().any(|t| {
                let arg = |key| {
                    t.get("ansible.builtin.copy")
                        .and_then(|c| c.get(key))
                        .and_then(Node::as_str)
                };
                arg("dest") == Some(dest.as_str())
                    && arg("src").is_some_and(|src| src.ends_with(DROP_IN))
            }),
            "{playbook} does not install {dest}"
        );
    }
}
