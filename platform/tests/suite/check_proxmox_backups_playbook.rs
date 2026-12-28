//! The playbook tier of `platform/playbooks/check-proxmox-backups.yml` (AC-858).
//!
//! The play runs through ansible-playbook on localhost with one fake server as Proxmox and Discord. The two OpenBao
//! reads are replaced by fixed values, and the transport, HTTPS and webhook-address refusals by no-ops, because the
//! fake speaks HTTP on loopback; the webhook refusal is run on its own below.
//!
//! - Fresh backups: green, and nothing is posted.
//! - An old backup: red, with one Discord message naming the guest. Check mode is red too and posts nothing.
//! - A Proxmox read that fails: red, with one message naming the read, because no news is not good news.
//! - A storage that only a disabled job names answers 500 on every run: it never decides one.
//! - The Proxmox secret and the webhook's own secret never appear in the output or in the message.

use agent_cloud_tests::http::{Mock, Server, matchers};
use agent_cloud_tests::{playbook, process, repo, seed, text};
use serde_json::{Value, json};
use std::time::{SystemTime, UNIX_EPOCH};
use tempfile::TempDir;

const PLAYBOOK: &str = "platform/playbooks/check-proxmox-backups.yml";
const SECRET: &str = "SENTINEL-PVE-SECRET";
const HOOK_SECRET: &str = "SENTINEL-WEBHOOK-SECRET";

fn check_play() -> Value {
    playbook::plays(PLAYBOOK)
        .into_iter()
        .find(|p| p.get("tasks").is_some())
        .expect("the check play")
}

/// Replaces the OpenBao reads and the address refusals in `tasks`, the tasks of a block included.
fn stub(tasks: &mut Value, url: &str) {
    for task in tasks.as_array_mut().expect("tasks") {
        if task.get("block").is_some() {
            stub(&mut task["block"], url);
        }
        let name = task["name"].as_str().unwrap_or_default().to_owned();
        let fact =
            |fact: Value| json!({"name": name, "ansible.builtin.set_fact": fact, "no_log": true});
        match name.as_str() {
            "Read the alert webhook from OpenBao" => {
                *task = fact(json!({"_webhook": format!("{url}/api/webhooks/1/{HOOK_SECRET}")}));
            }
            "Read Proxmox API credentials from OpenBao" => {
                *task = fact(
                    json!({"_pve_data": {"url": url, "token_id": "t@pve!x", "api_token": SECRET}}),
                );
            }
            "Refuse public cleartext OpenBao transport"
            | "Require a Discord webhook to report through"
            | "Require Proxmox API over HTTPS" => {
                *task = json!({"name": name, "ansible.builtin.meta": "noop"});
            }
            _ => {}
        }
    }
}

/// Runs `play` on localhost; returns (green, output).
fn exec(play: Value, check: bool) -> (bool, String) {
    let tmp = TempDir::new().unwrap();
    // The play finds its helpers through playbook_dir, which is this directory.
    std::os::unix::fs::symlink(
        repo::path("platform/playbooks/files"),
        tmp.path().join("files"),
    )
    .unwrap();
    let inv = playbook::write(
        tmp.path(),
        "inv.json",
        &json!({"all": {"hosts": {"localhost": {"ansible_connection": "local"}}}}),
    );
    let path = playbook::write(tmp.path(), "play.json", &json!([play]));
    let mut cmd = process::ansible_playbook(
        tmp.path(),
        &inv.display().to_string(),
        &path.display().to_string(),
    );
    if check {
        cmd.arg("--check");
    }
    let output = process::run(&mut cmd);
    (output.status.success(), process::output_text(&output))
}

/// One run against a cluster whose only backed-up guest has an archive of `hours` ago, and whose job list answers
/// `jobs_status`. Returns (green, output, the bodies posted to Discord).
fn run(hours: u64, jobs_status: u16, check: bool) -> (bool, String, Vec<Value>) {
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    let server = Server::start();
    for (path, status, data) in [
        ("nodes", 200, json!([{"node": "n1", "status": "online"}])),
        (
            "storage",
            200,
            json!([{"storage": "backups", "type": "cephfs", "content": "backup"},
                   {"storage": "old", "type": "dir", "content": "backup"}]),
        ),
        (
            "cluster/backup",
            jobs_status,
            json!([{"id": "j1", "type": "vzdump", "storage": "backups", "vmid": "100"},
                   {"id": "j0", "type": "vzdump", "storage": "old", "vmid": "100", "enabled": 0}]),
        ),
        (
            "cluster/resources",
            200,
            json!([{"vmid": 100, "name": "vault", "node": "n1"}]),
        ),
        (
            "nodes/n1/storage",
            200,
            json!([{"storage": "backups", "active": 1, "shared": 1, "content": "backup", "total": 100, "used": 50},
                   {"storage": "old", "active": 1, "content": "backup", "total": 100, "used": 50}]),
        ),
        ("nodes/n1/storage/old/content", 500, json!(null)),
        (
            "nodes/n1/storage/backups/content",
            200,
            json!([{"content": "backup", "vmid": 100, "ctime": now - hours * 3600}]),
        ),
        (
            "cluster/ceph/status",
            200,
            json!({"health": {"status": "HEALTH_WARN", "checks": {"BLUESTORE_SLOW_OP_ALERT": {"severity": "HEALTH_WARN"}}}}),
        ),
        (
            "nodes/n1/ceph/osd",
            200,
            json!({"root": {"children": [{"type": "host", "name": "n1", "children": [
                {"type": "osd", "name": "osd.1", "status": "up"}]}]}}),
        ),
    ] {
        server.mount(
            Mock::given(matchers::method("GET"))
                .and(matchers::path(format!("/api2/json/{path}")))
                .respond_with(seed::reply(status, &json!({"data": data}))),
        );
    }
    server.mount(
        Mock::given(matchers::method("POST"))
            .and(matchers::path(format!("/api/webhooks/1/{HOOK_SECRET}")))
            .respond_with(seed::reply(200, &json!({}))),
    );
    let mut play = check_play();
    stub(&mut play["tasks"], &server.url());
    let (green, out) = exec(play, check);
    seed::assert_never_printed(&out, &[("api_token", SECRET), ("webhook", HOOK_SECRET)]);
    let posts: Vec<Value> = server
        .requests()
        .iter()
        .filter(|r| r.method.as_str() != "GET")
        .map(seed::json_body)
        .collect();
    let sent = json!(posts).to_string();
    assert!(!sent.contains(SECRET) && !sent.contains(HOOK_SECRET));
    (green, out, posts)
}

#[test]
fn fresh_backups_are_green_and_post_nothing() {
    let (green, out, posts) = run(5, 200, false);
    assert!(green, "{out}");
    assert!(posts.is_empty(), "{posts:?}");
}

#[test]
fn an_old_backup_is_red_and_posts_one_message_naming_the_guest() {
    let (green, out, posts) = run(48, 200, false);
    assert!(!green, "{out}");
    let expected = "Proxmox backups: vault (100) was last backed up 2.0 days ago";
    assert_eq!(posts.len(), 1, "{out}");
    assert_eq!(posts[0]["content"], expected);
    assert_eq!(posts[0]["allowed_mentions"], json!({"parse": []}));
    assert!(out.contains(expected), "{out}");
}

#[test]
fn check_mode_reports_an_old_backup_and_posts_nothing() {
    let (green, out, posts) = run(48, 200, true);
    assert!(!green, "{out}");
    assert!(out.contains("vault (100) was last backed up"), "{out}");
    assert!(posts.is_empty(), "{posts:?}");
}

#[test]
fn a_proxmox_read_that_fails_is_red_and_posts_its_name() {
    let (green, out, posts) = run(5, 500, false);
    assert!(!green, "{out}");
    assert_eq!(posts.len(), 1, "{out}");
    assert_eq!(
        posts[0]["content"],
        "Proxmox backups: the check did not finish: 'Read the cluster's nodes, storage configuration, backup jobs \
         and guests' failed"
    );
}

#[test]
fn only_a_discord_webhook_over_https_is_accepted() {
    let refusal = check_play()["tasks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == "Require a Discord webhook to report through")
        .expect("the webhook refusal")
        .clone();
    for (webhook, accepted) in [
        ("https://discord.com/api/webhooks/1/x", true),
        ("https://discordapp.com/api/v10/webhooks/1/x", true),
        ("http://discord.com/api/webhooks/1/x", false),
        ("https://discord.com.example.test/api/webhooks/1/x", false),
        ("", false),
    ] {
        let play = json!({"hosts": "localhost", "gather_facts": false, "vars": {"_webhook": webhook},
                          "tasks": [refusal]});
        let (green, out) = exec(play, false);
        assert_eq!(green, accepted, "{webhook}: {out}");
    }
    // The play's default skips certificate checks for Proxmox; the webhook URL is a credential and must not inherit it.
    let tasks = &check_play()["tasks"];
    let post = tasks
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == "Post the failures to Discord")
        .expect("the Discord post");
    assert_eq!(post["ansible.builtin.uri"]["validate_certs"], true);
}

#[test]
fn it_runs_every_day_from_dev() {
    let templates = playbook::loads(&text::read("platform/semaphore/templates.yml"));
    let entries: Vec<&Value> = templates["templates"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|t| t["playbook"] == PLAYBOOK)
        .collect();
    assert_eq!(entries.len(), 1);
    assert_eq!(entries[0]["repository"], "agent-cloud dev");
    let cron = entries[0]["schedule"]["cron"].as_str().unwrap();
    assert!(cron.ends_with(" * * *"), "{cron}");
}
