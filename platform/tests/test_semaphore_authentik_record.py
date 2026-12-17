import copy
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/semaphore-authentik-record.py"
SPEC = importlib.util.spec_from_file_location("semaphore_authentik_record", SCRIPT)
record_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(record_cli)

TASK_ID = 42
PROJECT_ID = 1
INVENTORY_ID = 3
COMMIT = "a" * 40
SYNTHETIC_CANARY = "synthetic-user-token-error-body-canary"
RECORD = (
    "inference-record:11111111-1111-1111-1111-111111111111:" + "b" * 128
    + ":22222222-2222-2222-2222-222222222222:17:"
    "33333333-3333-3333-3333-333333333333:"
    "44444444-4444-4444-4444-444444444444:"
    "55555555-5555-5555-5555-555555555555:"
    "66666666-6666-6666-6666-666666666666"
)


def output_row(value, task_id=TASK_ID):
    return {"task_id": task_id, "output": value}


class FakeAPI:
    def __init__(self, *, task=None, template=None, output=None):
        self.task = task or {
            "id": TASK_ID,
            "project_id": PROJECT_ID,
            "template_id": 7,
            "status": "success",
            "params": {"dry_run": True},
            "commit_hash": COMMIT,
            "environment": json.dumps({"service_branch": "dev"}),
            "inventory_id": None,
        }
        self.template = template or {
            "id": 7,
            "name": "Deploy Authentik (Dev)",
            "playbook": "platform/playbooks/deploy-authentik.yml",
            "inventory_id": INVENTORY_ID,
            "git_branch": "dev",
            "limit": None,
            "arguments": [],
        }
        self.output = output if output is not None else [
            output_row(f'\x1b[32mok\x1b[0m: [localhost] => {{\n  "msg": "inference-recovery-candidate:{RECORD}"\n}}')
        ]
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path == f"/tasks/{TASK_ID}":
            return copy.deepcopy(self.task)
        if path == "/templates":
            return [{"id": 7, "name": "Deploy Authentik (Dev)"}]
        if path == "/templates/7":
            return copy.deepcopy(self.template)
        if path == f"/tasks/{TASK_ID}/output":
            return copy.deepcopy(self.output)
        raise AssertionError(path)


@pytest.fixture
def site_config(tmp_path):
    root = tmp_path / "site-config"
    root.mkdir()
    (root / "inventory").mkdir()
    (root / "inventory/production.yml").write_text("synthetic: fixture\n")
    subprocess.run(["git", "init", "--quiet", "--initial-branch=feat/record-backup", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Synthetic Fixture",
                    "-c", "user.email=synthetic@example.invalid", "commit", "--quiet", "--allow-empty",
                    "-m", "fixture"], check=True)
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin",
                    "https://example.invalid/uhstray-io/site-config.git"], check=True)
    return root


def invoke(monkeypatch, capsys, api, *extra):
    monkeypatch.setattr(record_cli, "API", lambda _url, _project, _token: api)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--url", "https://semaphore.example",
                                      "--project", str(PROJECT_ID), "--task", str(TASK_ID),
                                      "--inventory", str(INVENTORY_ID), "--commit", COMMIT, *extra])
    monkeypatch.setattr(sys, "stdin", io.StringIO("synthetic-token\n"))
    status = record_cli.main()
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def test_default_is_read_only_and_prints_only_the_canonical_record_digest(monkeypatch, capsys):
    api = FakeAPI()
    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 0
    assert out == f"Record SHA512: {hashlib.sha512(RECORD.encode()).hexdigest()}\n"
    assert err == ""
    assert api.calls == [f"/tasks/{TASK_ID}", "/templates", "/templates/7",
                         f"/tasks/{TASK_ID}/output"]
    assert not any(path.endswith("/stop") or path == "/tasks" for path in api.calls)


@pytest.mark.parametrize(("field", "value"), [
    ("id", TASK_ID + 1),
    ("project_id", PROJECT_ID + 1),
    ("template_id", 8),
    ("status", "error"),
    ("commit_hash", "c" * 40),
    ("inventory_id", INVENTORY_ID + 1),
    ("inventory_id", True),
    ("params", {"dry_run": 1}),
    ("params", {"dry_run": False}),
    ("environment", "not-json"),
    ("environment", json.dumps({"service_branch": "main"})),
    ("git_branch", "dev"),
])
def test_task_metadata_mismatch_refuses_without_echoing_response(monkeypatch, capsys, field, value):
    task = copy.deepcopy(FakeAPI().task)
    task[field] = value
    api = FakeAPI(task=task)

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert SYNTHETIC_CANARY not in out + err
    assert "/tasks" not in api.calls


@pytest.mark.parametrize(("field", "value"), [
    ("id", 8),
    ("name", "Deploy Authentik"),
    ("playbook", "platform/playbooks/other.yml"),
    ("inventory_id", INVENTORY_ID + 1),
])
def test_template_binding_mismatch_refuses(monkeypatch, capsys, field, value):
    template = copy.deepcopy(FakeAPI().template)
    template[field] = value
    api = FakeAPI(template=template)

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert out == ""
    assert err
    assert f"/tasks/{TASK_ID}/output" not in api.calls


def test_task_with_conflicting_non_null_inventory_refuses(monkeypatch, capsys):
    task = copy.deepcopy(FakeAPI().task)
    task["inventory_id"] = INVENTORY_ID + 1
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(task=task))
    assert status == 1
    assert not out
    assert "inventory override" in err


def test_every_semaphore_request_uses_the_shared_clients_default_get(monkeypatch):
    api = record_cli.API("https://semaphore.example", PROJECT_ID, "synthetic-token")
    seen = []

    def response(request, timeout):
        seen.append((request.get_method(), request.full_url, timeout))
        return io.BytesIO(b"{}")

    monkeypatch.setattr(api, "open", response)
    assert api(f"/tasks/{TASK_ID}") == {}
    assert seen == [("GET", f"https://semaphore.example/api/project/{PROJECT_ID}/tasks/{TASK_ID}", 30)]


@pytest.mark.parametrize("source", ["task", "params", "environment"])
@pytest.mark.parametrize("field", ["playbook", "git_branch", "limit", "arguments"])
def test_any_nonempty_runtime_override_refuses(monkeypatch, capsys, source, field):
    task = copy.deepcopy(FakeAPI().task)
    if source == "task":
        task[field] = "synthetic-override"
    elif source == "params":
        task["params"][field] = "synthetic-override"
    else:
        environment = json.loads(task["environment"])
        environment[field] = "synthetic-override"
        task["environment"] = json.dumps(environment)
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(task=task))
    assert status == 1
    assert not out
    assert "override" in err


@pytest.mark.parametrize("output", [
    [output_row("ordinary output with no candidate")],
    [output_row(f'msg: "inference-recovery-candidate:{RECORD}"')],
    [output_row(f'msg: inference-recovery-candidate:{RECORD}')],
])
def test_no_candidate_or_yaml_msg_wrapper_does_not_export(monkeypatch, capsys, output):
    api = FakeAPI(output=output)
    status, out, err = invoke(monkeypatch, capsys, api)
    if output[0]["output"].startswith("ordinary"):
        assert status == 0
        assert out == "No matching recovery record found; no file written.\n"
        assert not err
    else:
        assert status == 0
        assert out == f"Record SHA512: {hashlib.sha512(RECORD.encode()).hexdigest()}\n"
        assert not err


@pytest.mark.parametrize("output", [
    f"prefix inference-recovery-candidate:{RECORD}",
    '"msg": "inference-recovery-candidate:inference-record:malformed"',
    f'"msg": "inference-recovery-candidate:{RECORD[:-1]}Z"',
])
def test_malformed_or_unanchored_candidate_refuses_without_output_leak(monkeypatch, capsys, output):
    api = FakeAPI(output=[output_row(output), output_row(SYNTHETIC_CANARY)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert SYNTHETIC_CANARY not in out + err
    assert "Record SHA512:" not in out


def test_multiple_candidates_refuse(monkeypatch, capsys):
    pair = f'"msg": "inference-recovery-candidate:{RECORD}"'
    api = FakeAPI(output=[output_row(pair + "\n" + pair)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert "ambiguous" in err
    assert "Record SHA512:" not in out


def test_output_from_another_task_refuses(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(f'"msg": "inference-recovery-candidate:{RECORD}"', TASK_ID + 1)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert not out
    assert "output metadata" in err


def test_review_mismatch_does_not_write(monkeypatch, capsys, site_config):
    api = FakeAPI()
    status, out, err = invoke(monkeypatch, capsys, api, "--site-config", str(site_config),
                              "--reviewed-sha512", "0" * 128)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "does not match" in err
    assert SYNTHETIC_CANARY not in out + err


def test_reviewed_backup_without_a_fresh_candidate_refuses_without_writing_or_leaking(
        monkeypatch, capsys, site_config):
    api = FakeAPI(output=[output_row("ordinary output with no candidate"), output_row(SYNTHETIC_CANARY)])
    status, out, err = invoke(
        monkeypatch, capsys, api, "--site-config", str(site_config),
        "--reviewed-sha512", hashlib.sha512(RECORD.encode()).hexdigest())

    assert status == 1
    assert "no backup was written" in err
    assert not (site_config / "records").exists()
    assert SYNTHETIC_CANARY not in out + err
    assert "No matching recovery record found" not in out


def test_backup_writes_exact_yaml_bytes_at_0600_and_reruns_without_overwrite(
        monkeypatch, capsys, site_config):
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    args = ("--site-config", str(site_config), "--reviewed-sha512", digest)
    first = invoke(monkeypatch, capsys, FakeAPI(), *args)
    path = site_config / "records" / f"inference-oauth-recovery-{digest}.yml"
    expected = f'{record_cli.RECORD_KEY}: {json.dumps(RECORD)}\n'.encode()
    assert first[0] == 0
    assert path.read_bytes() == expected
    assert path.stat().st_mode & 0o777 == 0o600
    before = path.read_bytes()

    api2 = FakeAPI()
    second = invoke(monkeypatch, capsys, api2, *args)
    assert second[0] == 0
    assert "already matches" in second[1]
    assert path.read_bytes() == before
    assert api2.calls == [f"/tasks/{TASK_ID}", "/templates", "/templates/7",
                          f"/tasks/{TASK_ID}/output"]


def test_existing_destination_with_different_bytes_is_never_overwritten(
        monkeypatch, capsys, site_config):
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    path = site_config / "records"
    path.mkdir()
    destination = path / f"inference-oauth-recovery-{digest}.yml"
    destination.write_bytes(b"synthetic existing content\n")
    destination.chmod(0o600)
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert destination.read_bytes() == b"synthetic existing content\n"
    assert "different contents" in err


def test_symlinked_records_destination_is_refused(monkeypatch, capsys, site_config, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    (site_config / "records").symlink_to(other, target_is_directory=True)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert list(other.iterdir()) == []
    assert "symlinks" in err


def test_symlinked_backup_file_is_refused_without_touching_its_target(
        monkeypatch, capsys, site_config, tmp_path):
    other = tmp_path / "existing.yml"
    other.write_bytes(b"synthetic target\n")
    records = site_config / "records"
    records.mkdir()
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    (records / f"inference-oauth-recovery-{digest}.yml").symlink_to(other)
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert other.read_bytes() == b"synthetic target\n"
    assert "symlinks" in err


@pytest.mark.parametrize("origin", [
    "https://example.invalid/uhstray-io/agent-cloud.git",
    "https://example.invalid/uhstray-io/site-config-public.git",
])
def test_non_site_config_origin_is_refused(monkeypatch, capsys, site_config, origin):
    subprocess.run(["git", "-C", str(site_config), "remote", "set-url", "origin", origin], check=True)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "origin must name the site-config" in err


def test_detached_site_config_checkout_is_refused(monkeypatch, capsys, site_config):
    subprocess.run(["git", "-C", str(site_config), "checkout", "--quiet", "--detach"], check=True)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "checkout metadata" in err


def test_main_site_config_branch_is_refused(monkeypatch, capsys, site_config):
    subprocess.run(["git", "-C", str(site_config), "branch", "-M", "main"], check=True)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "feature checkout" in err


def test_site_config_must_be_the_checkout_root(monkeypatch, capsys, site_config):
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config",
                              str(site_config / "inventory"), "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "checkout root" in err


def test_existing_production_inventory_is_required(monkeypatch, capsys, site_config):
    (site_config / "inventory/production.yml").unlink()
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "production.yml" in err


def test_symlinked_production_inventory_is_refused(monkeypatch, capsys, site_config, tmp_path):
    production = site_config / "inventory/production.yml"
    production.unlink()
    target = tmp_path / "production.yml"
    target.write_text("synthetic: target\n")
    production.symlink_to(target)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(site_config),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert "symlinks" in err
    assert not (site_config / "records").exists()


def test_symlinked_site_config_root_is_refused(monkeypatch, capsys, site_config, tmp_path):
    alias = tmp_path / "site-config-alias"
    alias.symlink_to(site_config, target_is_directory=True)
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(alias),
                              "--reviewed-sha512", digest)
    assert status == 1
    assert not (site_config / "records").exists()
    assert "symlinks" in err


def test_relative_site_config_path_is_supported(monkeypatch, capsys, site_config, tmp_path):
    monkeypatch.chdir(tmp_path)
    relative = Path(os.path.relpath(site_config, Path.cwd()))
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(), "--site-config", str(relative),
                              "--reviewed-sha512", digest)
    assert status == 0
    assert not err
    assert (site_config / "records" / f"inference-oauth-recovery-{digest}.yml").is_file()


def test_create_race_never_unlinks_the_existing_file(monkeypatch, site_config, tmp_path):
    digest = hashlib.sha512(RECORD.encode()).hexdigest()
    records = site_config / "records"
    records.mkdir()
    destination = records / f"inference-oauth-recovery-{digest}.yml"
    created_by_racer = b"created by concurrent process\n"
    real_open = os.open

    def racing_open(path, flags, mode=0o777):
        if Path(path) == destination:
            destination.write_bytes(created_by_racer)
            raise FileExistsError(path)
        return real_open(path, flags, mode)

    monkeypatch.setattr(record_cli.os, "open", racing_open)
    with pytest.raises(record_cli.Refusal, match="backup could not be written"):
        record_cli._backup(site_config, digest, RECORD)
    assert destination.read_bytes() == created_by_racer


def test_help_documents_review_and_separate_authorization(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--help"])
    with pytest.raises(SystemExit) as exit_info:
        record_cli.main()
    assert exit_info.value.code == 0
    output = capsys.readouterr().out
    assert "--reviewed-sha512" in output
    assert "separate authorization" in record_cli.__doc__
    assert "does not publish or load" in " ".join(record_cli.__doc__.split())
    assert "independently verify" in " ".join(record_cli.__doc__.split())
    assert "match only" in output
