"""Placing a persistent input: create or replace one declared name in an isolated environment.

All values are synthetic. The fake Semaphore refuses any `delete` operation with an AssertionError,
so a delete anywhere in these tests fails the test. Names and lists are read from the catalog
(platform/semaphore/templates.yml) and the repository declarations, never hand-typed, except the
one catalog entry test that pins the catalog itself.
"""

import copy
import importlib.util
import io
import os
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/semaphore-persistent-input.py"
SPEC = importlib.util.spec_from_file_location("semaphore_persistent_input", SCRIPT)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)
import semaphore_seed as core  # noqa: E402  (on sys.path once the CLI is loaded)

SECRET = "synthetic-value-never-printed"
TOKEN = "synthetic-operator-token"
NAME = "OPENBAO_UNSEAL_KEY"
TEMPLATE = "Unseal OpenBao (Dev)"
DECL = cli.declaration(TEMPLATE)
# A fixed date: the CLI's own clock could pass UTC midnight between a test's setup and its run.
TODAY = "2026-01-02"
BACKUP_BRANCH = cli.BACKUP_BRANCH_PREFIX + TODAY
BACKUP_FILE = cli.BACKUP_PATHS[NAME]


@pytest.fixture(autouse=True)
def fixed_utc_day(monkeypatch):
    monkeypatch.setattr(cli, "utc_today", lambda: TODAY)


def declared_repositories():
    return yaml.safe_load(core.REPOSITORIES.read_text())["repositories"]


class FakeAPI:
    """Semaphore with the persistent template bound to its isolated environment (id 9)."""

    def __init__(self, secrets=(), template_overrides=None, readback_fault=False):
        self.repos = [{"id": i, "name": r["name"], "git_url": r["git_url"], "git_branch": r["git_branch"]}
                      for i, r in enumerate(declared_repositories(), start=4)]
        dev_repo = next(r["id"] for r in self.repos if r["name"] == "agent-cloud dev")
        self.template = {"id": 401, "name": DECL["name"], "playbook": DECL["playbook"],
                         "environment_id": 9, "environment_ids": [9], "app": "ansible", "arguments": None,
                         "repository_id": dev_repo, "inventory_id": 2, **(template_overrides or {})}
        self.env = {"id": 9, "project_id": 1, "name": DECL["isolated_environment"], "json": "{}",
                    "env": "{}", "secrets": [dict(s) for s in secrets]}
        self.shared = {"id": 2, "project_id": 1, "name": "local-dev"}
        self.next_id = 50
        self.readback_fault = readback_fault
        self.calls = []

    def __call__(self, path, body=None):
        self.calls.append((path, copy.deepcopy(body)))
        if path == "/templates":
            return [copy.deepcopy(self.template),
                    {"id": 5, "name": "Deploy Postiz", "environment_id": 2, "environment_ids": [2]}]
        if path == "/templates/401":
            return copy.deepcopy(self.template)
        if path == "/environment":
            return [copy.deepcopy(self.env), copy.deepcopy(self.shared)]
        if path == "/repositories":
            return copy.deepcopy(self.repos)
        if path == "/environment/9":
            if body is not None:
                self.apply(body)
            return copy.deepcopy(self.env)
        if path == "/tasks/last":
            return []
        raise AssertionError(path)

    def apply(self, body):
        secrets = [dict(s) for s in self.env["secrets"]]
        for op in body["secrets"]:
            if op["operation"] == "create":
                secrets.append({"id": self.next_id, "name": op["name"], "type": op["type"]})
                self.next_id += 1
            elif op["operation"] == "update":
                for entry in secrets:
                    if entry["id"] == op["id"]:
                        entry["name"], entry["type"] = op["name"], op["type"]
            else:
                raise AssertionError(f"unexpected operation {op['operation']!r} in the fake")
        if self.readback_fault:
            secrets = [s for s in secrets if s["name"] != NAME]
        self.env["secrets"] = secrets


def run_cli(monkeypatch, tmp_path, api, *mode, value=SECRET + "\n", template=TEMPLATE, input_name=NAME):
    token = tmp_path / "token"
    token.write_text(TOKEN + "\n")
    monkeypatch.setattr(cli, "API", lambda url, project, token_: api)
    monkeypatch.setattr("sys.stdin", io.StringIO(value))
    monkeypatch.setattr("sys.argv", ["semaphore-persistent-input.py", "--template", template,
                                     "--input", input_name, "--inventory", "2",
                                     "--url", "https://semaphore.example", "--token-file", str(token), *mode])
    code = cli.main()
    assert_no_delete(api)
    return code


def writes_of(api):
    return [(path, body) for path, body in api.calls if body is not None]


def assert_no_delete(api):
    for _path, body in writes_of(api):
        for op in body.get("secrets", []):
            assert op["operation"] != "delete", "a delete operation was sent"


def captured(capsys):
    """Every line the run printed; the value and the token never appear in any of it."""
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    assert TOKEN not in out.out + out.err
    return out


def names(api):
    return [(s["id"], s["name"], s["type"]) for s in api.env["secrets"]]


# ── the catalog and the dry run ────────────────────────────────────────────────────────

def test_catalog_entry_declares_the_unseal_input_as_isolated_and_scheduled():
    decl = cli.declaration(TEMPLATE)
    assert decl["persistent_inputs"] == ["OPENBAO_UNSEAL_KEY"]
    assert decl["schedule"] == {"cron": "4-59/5 * * * *", "active": True}
    assert decl["repository"] == "agent-cloud dev"
    for absent in ("dev_variant", "survey_vars", "seed_inputs"):
        assert absent not in decl


def cron_minutes(field):
    """The minutes a cron minute field fires at: `*`, `n`, `a-b`, each with an optional `/step`, in a list."""
    minutes = set()
    for part in field.split(","):
        span, _, step = part.partition("/")
        low, _, high = span.partition("-")
        start, end = (0, 59) if span == "*" else (int(low), int(high or low))
        if step and not high and span != "*":
            end = 59
        minutes.update(range(start, end + 1, int(step or 1)))
    return minutes


def test_unseal_schedule_starts_at_no_minute_another_declared_schedule_uses():
    # Concurrent tasks share one inventory file, and the first to finish removes it before
    # another has parsed it (docs/MISTAKES.md 3.20), so the unseal runs start apart.
    templates = yaml.safe_load(core.CATALOG.read_text())["templates"]
    others = {t["name"]: cron_minutes(t["schedule"]["cron"].split()[0])
              for t in templates if t.get("schedule") and t["name"] != TEMPLATE}
    unseal = cron_minutes(DECL["schedule"]["cron"].split()[0])
    assert unseal == set(range(4, 60, 5))
    assert others, "no other declared schedule found"
    assert {name: sorted(unseal & m) for name, m in others.items() if unseal & m} == {}


def test_dry_run_writes_nothing_and_says_would_create(monkeypatch, tmp_path, capsys):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api) == 0
    assert writes_of(api) == []
    assert "would create input OPENBAO_UNSEAL_KEY" in captured(capsys).out


def test_dry_run_says_would_replace_when_the_input_exists(monkeypatch, tmp_path, capsys):
    api = FakeAPI(secrets=[{"id": 77, "name": NAME, "type": "env"}])
    assert run_cli(monkeypatch, tmp_path, api) == 0
    assert writes_of(api) == []
    assert "would replace input OPENBAO_UNSEAL_KEY" in captured(capsys).out


# ── apply: create, replace, read-back ─────────────────────────────────────────────────

def test_apply_creates_with_one_create_operation_and_reads_it_back(monkeypatch, tmp_path, capsys):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 0
    puts = writes_of(api)
    assert len(puts) == 1 and puts[0][0] == "/environment/9"
    ops = puts[0][1]["secrets"]
    assert len(ops) == 1
    assert ops[0]["operation"] == "create" and ops[0]["name"] == NAME and ops[0]["type"] == "env"
    assert ops[0]["secret"] == SECRET
    assert "id" not in ops[0]
    assert [n for _, n, _ in names(api)] == [NAME]
    out = captured(capsys)
    assert "created" in out.out
    assert "WARNING" in out.err


def test_apply_replaces_with_one_update_operation_and_keeps_the_id(monkeypatch, tmp_path, capsys):
    api = FakeAPI(secrets=[{"id": 77, "name": NAME, "type": "env"}])
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 0
    puts = writes_of(api)
    assert len(puts) == 1
    ops = puts[0][1]["secrets"]
    assert len(ops) == 1
    assert ops[0]["operation"] == "update" and ops[0]["id"] == 77 and ops[0]["name"] == NAME
    assert ops[0]["secret"] == SECRET
    assert names(api) == [(77, NAME, "env")]
    assert "replaced" in captured(capsys).out


# ── refusals before any write ─────────────────────────────────────────────────────────

def test_an_input_name_outside_the_declaration_is_refused_before_any_api_call(monkeypatch, tmp_path, capsys):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", input_name="BAO_VALUE") == 1
    assert api.calls == []
    assert "must be one of" in captured(capsys).err


def test_a_template_without_persistent_inputs_is_refused_before_any_api_call(monkeypatch, tmp_path, capsys):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", template="Seed OpenBao Key") == 1
    assert api.calls == []
    assert "declares no persistent_inputs" in captured(capsys).err


@pytest.mark.parametrize("extra", [["BAO_ROLE_ID", "BAO_SECRET_ID"], ["BAO_VALUE"]])
def test_an_environment_holding_another_input_is_refused_before_any_write(monkeypatch, tmp_path, capsys, extra):
    api = FakeAPI(secrets=[{"id": 3 + i, "name": n, "type": "env"} for i, n in enumerate(extra)])
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 1
    assert writes_of(api) == []
    assert "requires reconciliation" in captured(capsys).err


def test_a_template_rebound_to_another_inventory_is_refused_before_any_write(monkeypatch, tmp_path, capsys):
    api = FakeAPI(template_overrides={"inventory_id": 7})
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 1
    assert writes_of(api) == []
    assert "inventory_id differs" in captured(capsys).err


@pytest.mark.parametrize("value", ["", "\n", "a\nb\n", "a\rb\n", "a\x00b\n", f"{SECRET}\n\n"])
def test_an_empty_or_multiline_value_is_refused_before_any_api_call(monkeypatch, tmp_path, capsys, value):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", value=value) == 1
    assert api.calls == []
    captured(capsys)


def test_a_failed_readback_is_refused_and_prints_no_value(monkeypatch, tmp_path, capsys):
    api = FakeAPI(readback_fault=True)
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 1
    assert len(writes_of(api)) == 1
    assert "Read-back" in captured(capsys).err


# ── the site-config backup ────────────────────────────────────────────────────────────

def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run_git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], env=clean_env(), capture_output=True,
                          text=True, check=True, timeout=60).stdout


def branches(clone):
    return run_git(clone, "branch", "--format=%(refname:short)")


def snapshot(clone):
    return run_git(clone, "rev-parse", "HEAD"), run_git(clone, "status", "--porcelain"), branches(clone)


def refs(remote):
    return run_git(remote, "for-each-ref", "--format=%(refname) %(objectname)")


def make_clone(tmp_path):
    """A clone of a local bare remote, with its own identity, no GPG signing and no user hooks."""
    hooks = tmp_path / "no-hooks"
    hooks.mkdir()
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "-q", "--bare", str(remote))
    clone = tmp_path / "site-config"
    clone.mkdir()
    run_git(clone, "init", "-q")
    run_git(clone, "symbolic-ref", "HEAD", "refs/heads/main")
    for key, value in [("user.name", "Test Operator"), ("user.email", "test-operator@example.invalid"),
                       ("commit.gpgsign", "false"), ("core.hooksPath", str(hooks))]:
        run_git(clone, "config", key, value)
    (clone / "README.md").write_text("synthetic\n")
    run_git(clone, "add", "--", "README.md")
    run_git(clone, "commit", "-q", "-m", "test: seed the clone")
    run_git(clone, "remote", "add", "origin", str(remote))
    run_git(clone, "push", "-q", "origin", "main")
    return clone, remote, hooks


def write_backup_file(clone, content):
    (clone / BACKUP_FILE).parent.mkdir(parents=True)
    (clone / BACKUP_FILE).write_text(content)


def commit_backup(clone, content):
    write_backup_file(clone, content)
    run_git(clone, "add", "--", BACKUP_FILE)
    run_git(clone, "commit", "-q", "-m", "test: an existing backup")


def test_backup_writes_mode_0600_on_a_new_branch_and_pushes_nothing(monkeypatch, tmp_path, capsys):
    clone, remote, _hooks = make_clone(tmp_path)
    before_refs = refs(remote)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "wrong-repository"))
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 0
    backup = clone / BACKUP_FILE
    assert backup.read_text() == SECRET + "\n"
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert run_git(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == BACKUP_BRANCH
    assert run_git(clone, "rev-list", "--count", "HEAD").strip() == "2"
    assert run_git(clone, "show", "--name-only", "--format=", "HEAD").split() == [BACKUP_FILE]
    assert run_git(clone, "log", "-1", "--format=%s").strip() == cli.BACKUP_MESSAGE
    assert refs(remote) == before_refs
    out = captured(capsys)
    assert "NOT pushed" in out.out and str(clone) not in out.out + out.err
    assert "without a site-config backup" not in out.err


def test_an_identical_existing_backup_makes_no_branch_and_no_commit(monkeypatch, tmp_path, capsys):
    clone, _remote, _hooks = make_clone(tmp_path)
    commit_backup(clone, SECRET + "\n")
    head = run_git(clone, "rev-parse", "HEAD")
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 0
    assert run_git(clone, "rev-parse", "HEAD") == head
    assert branches(clone).split() == ["main"]
    assert len(writes_of(api)) == 1
    assert "already present" in captured(capsys).out


def test_an_identical_backup_that_head_does_not_hold_is_refused_with_no_semaphore_write(monkeypatch, tmp_path, capsys):
    # An ignored file passes the clean check, yet it is not a backup: nothing would push it.
    clone, _remote, _hooks = make_clone(tmp_path)
    (clone / ".git/info/exclude").write_text("secrets/\n")
    write_backup_file(clone, SECRET + "\n")
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 1
    assert writes_of(api) == []
    assert branches(clone).split() == ["main"]
    assert "HEAD does not" in captured(capsys).err


def test_a_differing_existing_backup_is_refused_with_no_semaphore_write(monkeypatch, tmp_path, capsys):
    clone, _remote, _hooks = make_clone(tmp_path)
    commit_backup(clone, "a different value\n")
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 1
    assert writes_of(api) == []
    assert (clone / BACKUP_FILE).read_text() == "a different value\n"
    assert branches(clone).split() == ["main"]
    captured(capsys)


def test_a_dirty_clone_is_refused_with_no_semaphore_write(monkeypatch, tmp_path, capsys):
    clone, _remote, _hooks = make_clone(tmp_path)
    (clone / "scratch.txt").write_text("untracked\n")
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 1
    assert writes_of(api) == []
    assert branches(clone).split() == ["main"]
    assert not (clone / "secrets").exists()
    assert "uncommitted changes" in captured(capsys).err


def test_an_existing_branch_of_that_name_is_refused_with_no_semaphore_write(monkeypatch, tmp_path, capsys):
    clone, _remote, _hooks = make_clone(tmp_path)
    run_git(clone, "branch", BACKUP_BRANCH)
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 1
    assert writes_of(api) == []
    assert not (clone / "secrets").exists()
    assert "already exists" in captured(capsys).err


def test_a_retry_from_the_backup_branch_with_the_same_value_goes_on(monkeypatch, tmp_path, capsys):
    # An earlier run committed the backup on today's branch, then its Semaphore write failed.
    clone, _remote, _hooks = make_clone(tmp_path)
    run_git(clone, "switch", "-q", "-c", BACKUP_BRANCH)
    commit_backup(clone, SECRET + "\n")
    head = run_git(clone, "rev-parse", "HEAD")
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 0
    assert run_git(clone, "rev-parse", "HEAD") == head
    assert len(writes_of(api)) == 1
    assert "already present" in captured(capsys).out


def test_a_failed_commit_step_is_named_and_stops_before_semaphore(monkeypatch, tmp_path, capsys):
    clone, _remote, hooks = make_clone(tmp_path)
    hook = hooks / "pre-commit"
    hook.write_text("#!/bin/sh\necho leaked-hook-text\nexit 1\n")
    hook.chmod(0o755)
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(clone)) == 1
    assert writes_of(api) == []
    err = captured(capsys).err
    assert "git step 'commit backup' failed" in err and "leaked-hook-text" not in err


def test_a_directory_that_is_not_a_work_tree_is_refused_with_no_semaphore_write(monkeypatch, tmp_path, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--apply", "--site-config-dir", str(plain)) == 1
    assert writes_of(api) == []
    captured(capsys)


def test_a_dry_run_with_site_config_writes_nothing_in_the_clone(monkeypatch, tmp_path, capsys):
    clone, _remote, _hooks = make_clone(tmp_path)
    before = snapshot(clone)
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, "--site-config-dir", str(clone)) == 0
    assert snapshot(clone) == before
    assert not (clone / "secrets").exists()
    assert writes_of(api) == []
    captured(capsys)
