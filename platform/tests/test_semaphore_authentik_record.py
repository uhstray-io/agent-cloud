import copy
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import harness_sandbox
import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/semaphore-authentik-record.py"
REPO = SCRIPT.parents[1]
DEPLOY = REPO / "platform/playbooks/deploy-authentik.yml"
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


def structured_result(record=RECORD, *, service="authentik", step="oidc-config", status="pass",
                      check_mode=True, evidence=True):
    return {
        "schema": "agentcloud/step-result/v1",
        "workflow_id": "",
        "service": service,
        "step": step,
        "status": status,
        "check_mode": check_mode,
        "evidence": ({"inference_oauth_recovery_candidate": record} if evidence else {}),
        "error": None,
        "undo": "none",
    }


def stats_output(results, *, singular=None):
    if singular is None and results:
        singular = results[-1]
    stats = {"step_results": results}
    if singular is not None:
        stats["step_result"] = singular
    return "CUSTOM STATS: **************************************************\n\tRUN: " + json.dumps(stats)


def checkout_task_diff(hunk, *, ansi=False):
    task = "TASK [Clone or update agent-cloud monorepo] ************************"
    if ansi:
        task = f"\x1b[36m{task}\x1b[0m"
    return task + "\n" + checkout_diff(hunk)


def checkout_diff(hunk, *, path="platform/playbooks/deploy-authentik.yml", new_file=False,
                  deleted_file=False):
    if new_file:
        index, mode, old_path, new_path = (
            "000000000..89abcde 100755", "new file mode 100755\n", "/dev/null", f"b/{path}")
    elif deleted_file:
        index, mode, old_path, new_path = (
            "89abcde..000000000 100644", "deleted file mode 100644\n", f"a/{path}", "/dev/null")
    else:
        index, mode, old_path, new_path = (
            "1234567..89abcde 100644", "", f"a/{path}", f"b/{path}")
    return (
        f"diff --git a/{path} b/{path}\n"
        f"{mode}"
        f"index {index}\n"
        f"--- {old_path}\n"
        f"+++ {new_path}\n"
        f"{hunk}\n"
    )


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
        result = structured_result()
        self.output = output if output is not None else [output_row(stats_output([result]))]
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


def _real_oidc_step_output(tmp_path, *, discovery, check=True, verify_rc=0, redirect="verified",
                           host_names=("localhost",)):
    tasks = [task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])]
    result_task = next(task for task in tasks if task.get("name") == "Record the step result")
    playbook_dir = tmp_path / "playbooks"
    playbook_dir.mkdir(exist_ok=True)
    task_dir = playbook_dir / "tasks"
    if not task_dir.exists():
        task_dir.symlink_to(REPO / "platform/playbooks/tasks")
    host_vars = {
        "_oidc_blueprint_status": "successful",
        "_oidc_redirect_verified": redirect,
        "_inference_oauth_recovery_discovery": discovery,
        "_users_verify": {"rc": verify_rc},
        "_inference_oauth_recovery_candidate": RECORD,
    }
    inventory = tmp_path / "inventory.yml"
    hosts = dict.fromkeys(host_names, host_vars)
    inventory_data = ({"all": {"hosts": hosts}} if host_names == ("localhost",) else
                      {"all": {"children": {"synthetic": {"hosts": hosts}}}})
    inventory.write_text(yaml.safe_dump(inventory_data))
    play = {
        "name": "Emit the real Authentik OIDC step result",
        "hosts": "localhost" if host_names == ("localhost",) else "synthetic",
        "connection": "local",
        "gather_facts": False,
        "vars": {"service_name": "authentik"},
        "tasks": [result_task],
    }
    path = playbook_dir / "play.yml"
    path.write_text(yaml.safe_dump([play]))
    return harness_sandbox.run_playbook(
        path, tmp_path, "-i", inventory, *(["--check"] if check else []), timeout=90)


@pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")
def test_real_check_mode_emitter_round_trips_structured_recovery_evidence(monkeypatch, capsys, tmp_path):
    emitted = _real_oidc_step_output(tmp_path, discovery=True)
    assert emitted.returncode == 0, emitted.stdout + emitted.stderr
    assert record_cli.LEGACY_MARKER not in emitted.stdout
    results = record_cli.step_results.results_in(emitted.stdout.splitlines())
    assert len(results) == 1
    assert results[0]["schema"] == "agentcloud/step-result/v1"
    assert results[0]["service"] == "authentik"
    assert results[0]["step"] == "oidc-config"
    assert results[0]["status"] == "pass"
    assert results[0]["check_mode"] is True
    assert results[0]["evidence"]["blueprint_status"] == {"localhost": "successful"}
    assert results[0]["evidence"]["redirect_verified"] == {"localhost": "verified"}
    assert results[0]["evidence"]["inference_oauth_recovery_candidate"] == RECORD

    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(emitted.stdout)]))
    assert status == 0
    assert out == f"Record SHA512: {hashlib.sha512(RECORD.encode()).hexdigest()}\n"
    assert RECORD not in out + err
    assert not err


@pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")
@pytest.mark.parametrize(("discovery", "verify_rc", "redirect"), [
    (False, 0, "verified"),
    (True, 2, "verified"),
    (True, 0, "not-checked"),
])
def test_real_emitter_omits_recovery_evidence_outside_passing_discovery(
        monkeypatch, capsys, tmp_path, discovery, verify_rc, redirect):
    emitted = _real_oidc_step_output(
        tmp_path, discovery=discovery, verify_rc=verify_rc, redirect=redirect)
    assert emitted.returncode == 0, emitted.stdout + emitted.stderr
    results = record_cli.step_results.results_in(emitted.stdout.splitlines())
    assert len(results) == 1
    assert results[0]["evidence"]["blueprint_status"] == {"localhost": "successful"}
    assert results[0]["evidence"]["redirect_verified"] == {"localhost": redirect}
    assert "inference_oauth_recovery_candidate" not in results[0]["evidence"]
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(emitted.stdout)]))
    assert status == 0
    assert out == "No matching recovery record found; no file written.\n"
    assert not err


@pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")
def test_real_multi_host_emitter_omits_candidate_and_preserves_per_host_evidence(
        monkeypatch, capsys, tmp_path):
    emitted = _real_oidc_step_output(
        tmp_path, discovery=True, host_names=("synthetic-a", "synthetic-b"))
    assert emitted.returncode == 0, emitted.stdout + emitted.stderr
    results = record_cli.step_results.results_in(emitted.stdout.splitlines())
    assert len(results) == 1
    assert results[0]["evidence"]["blueprint_status"] == {
        "synthetic-a": "successful", "synthetic-b": "successful",
    }
    assert results[0]["evidence"]["redirect_verified"] == {
        "synthetic-a": "verified", "synthetic-b": "verified",
    }
    assert "inference_oauth_recovery_candidate" not in results[0]["evidence"]
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(emitted.stdout)]))
    assert status == 0
    assert out == "No matching recovery record found; no file written.\n"
    assert not err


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
    [output_row(stats_output([structured_result(evidence=False)]))],
])
def test_no_structured_candidate_is_a_read_only_noop(monkeypatch, capsys, output):
    api = FakeAPI(output=output)
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 0
    assert out == "No matching recovery record found; no file written.\n"
    assert not err


def test_legacy_debug_candidate_spoof_is_refused(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(f'msg: "{record_cli.LEGACY_MARKER}{RECORD}"'),
                          output_row(SYNTHETIC_CANARY)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert SYNTHETIC_CANARY not in out + err
    assert "Record SHA512:" not in out
    assert "obsolete debug" in err


def test_legacy_marker_in_counted_checkout_diff_is_ignored_with_structured_stats(
        monkeypatch, capsys):
    api = FakeAPI(output=[
        output_row(checkout_task_diff("@@ -584,2 +584,2 @@", ansi=True)),
        output_row(
            " \x1b[90m                  print(\"inference-recovery-candidate:\" + record)\x1b[0m\n"
            "-                  print(\"inference-recovery-candidate:\" + record)\n"
            "+                  print(\"inference-recovery-candidate:\" + record)\n"
            + checkout_diff("@@ -0,0 +1 @@", path="scripts/semaphore-authentik-record.py",
                            new_file=True)),
        output_row('+LEGACY_MARKER = "inference-recovery-candidate:"\n'
                   "changed: [localhost]\n" + stats_output([structured_result()])),
    ])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 0
    assert out == f"Record SHA512: {hashlib.sha512(RECORD.encode()).hexdigest()}\n"
    assert not err


@pytest.mark.parametrize("mode", ["100644", "100648"])
def test_run_stats_in_checkout_source_hunk_cannot_supply_recovery_candidate(monkeypatch, capsys, mode):
    source_stats = " RUN: " + json.dumps({"step_results": [structured_result()]})
    expected_record = RECORD[:-1] + "7"
    actual_stats = " RUN: " + json.dumps({"step_results": [structured_result(record=expected_record)]})
    diff = checkout_task_diff("@@ -1 +1 @@").replace("100644", mode)
    api = FakeAPI(output=[output_row(
        diff + source_stats + "\nCUSTOM STATS: ************************\n" + actual_stats)])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 0
    assert out == f"Record SHA512: {hashlib.sha512(expected_record.encode()).hexdigest()}\n"
    assert not err


def test_checkout_source_diff_after_stats_boundary_cannot_hide_legacy_marker(monkeypatch, capsys):
    output = (checkout_task_diff("@@ -1 +1 @@") + " context source line\n"
              + stats_output([structured_result(evidence=False)]) + "\n"
              + checkout_diff("@@ -0,0 +1 @@", path="scripts/later.py", new_file=True)
              + "+inference-recovery-candidate: source literal\n")
    lines = output.splitlines()
    marker_index = lines.index("+inference-recovery-candidate: source literal")
    assert all(start > marker_index or end <= marker_index
               for start, end in record_cli._checkout_source_ranges(lines))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize("prior_complete_hunk", [False, True])
def test_truncated_checkout_hunk_run_stats_cannot_supply_recovery_candidate(
        monkeypatch, capsys, prior_complete_hunk):
    source_stats = " RUN: " + json.dumps({"step_results": [structured_result()]})
    if prior_complete_hunk:
        output = (checkout_task_diff("@@ -1 +1 @@")
                  + " inference-recovery-candidate: source literal\n"
                  + "@@ -1,2 +1,2 @@\n" + source_stats)
    else:
        output = checkout_task_diff("@@ -1,2 +1,2 @@") + source_stats
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 0
    assert out == "No matching recovery record found; no file written.\n"
    assert not err


def test_invalid_run_stats_at_truncated_hunk_end_are_validated_before_later_stats(
        monkeypatch, capsys):
    output = (checkout_task_diff("@@ -1,2 +1,2 @@")
              + " context source line\n"
              + "\tRUN: {\"step_results\": []}\n"
              + stats_output([structured_result()]))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 1
    assert not out
    assert "step result list is empty" in err


def test_marker_outside_counted_hunk_is_refused_even_with_valid_stats(monkeypatch, capsys):
    api = FakeAPI(output=[
        output_row(checkout_task_diff("@@ -584,1 +584,1 @@") +
            "-                  print(\"inference-recovery-candidate:\" + record)\n"
            "+                  print(\"inference-recovery-candidate:\" + record)\n"
            "changed: [localhost]\n"
            "+ inference-recovery-candidate:" + RECORD),
        output_row(stats_output([structured_result()])),
    ])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize("later_marker", ["plain-output", "counted-diff"])
def test_legacy_marker_after_later_task_is_refused_after_valid_stats(
        monkeypatch, capsys, later_marker):
    later_output = ("msg: inference-recovery-candidate:" + RECORD if later_marker == "plain-output"
                    else checkout_diff("@@ -584,0 +584,1 @@")
                    + "+                  print(\"inference-recovery-candidate:\" + record)\n")
    api = FakeAPI(output=[
        output_row(checkout_task_diff("@@ -584,1 +584,1 @@") +
            "-                  print(\"inference-recovery-candidate:\" + record)\n"
            "+                  print(\"inference-recovery-candidate:\" + record)\n"
            "changed: [localhost]\n" + stats_output([structured_result()]) + "\n"
            "TASK [Read Authentik state] ****************************************\n"
            + later_output),
    ])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize("malformation", ["both-null", "path-mismatch", "new-file-operation"])
def test_malformed_diff_headers_cannot_exempt_legacy_marker_and_valid_stats(
        monkeypatch, capsys, malformation):
    path = "scripts/semaphore-authentik-record.py"
    diff = checkout_diff("@@ -0,0 +1 @@", path=path, new_file=True)
    marker = "+LEGACY_MARKER = \"inference-recovery-candidate:\"\n"
    if malformation == "both-null":
        diff = diff.replace(f"+++ b/{path}", "+++ /dev/null")
    elif malformation == "path-mismatch":
        diff = diff.replace(f"+++ b/{path}", "+++ b/scripts/other.py")
    else:
        diff = diff.replace("--- /dev/null", f"--- a/{path}")
    api = FakeAPI(output=[
        output_row("TASK [Clone or update agent-cloud monorepo] ************************\n"
                   + diff + marker),
        output_row(stats_output([structured_result()])),
    ])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize(("new_file", "deleted_file", "hunk"), [
    (True, False, "@@ -1 +1 @@"),
    (False, True, "@@ -1 +1 @@"),
])
def test_file_creation_and_deletion_require_empty_absent_hunk_side(
        monkeypatch, capsys, new_file, deleted_file, hunk):
    diff = checkout_diff(hunk, path="scripts/fixture.py", new_file=new_file,
                         deleted_file=deleted_file)
    marker = " inference-recovery-candidate: source literal\n"
    output = ("TASK [Clone or update agent-cloud monorepo] ************************\n"
              + diff + marker + stats_output([structured_result()]))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 1
    assert not out
    assert "obsolete debug" in err


def test_legacy_marker_in_deleted_file_diff_with_empty_new_side_is_ignored(monkeypatch, capsys):
    diff = checkout_diff("@@ -1 +0,0 @@", path="scripts/retired.py", deleted_file=True)
    output = ("TASK [Clone or update agent-cloud monorepo] ************************\n"
              + diff + "-inference-recovery-candidate: source literal\n"
              + "changed: [localhost]\n" + stats_output([structured_result()]))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 0
    assert out == f"Record SHA512: {hashlib.sha512(RECORD.encode()).hexdigest()}\n"
    assert not err


@pytest.mark.parametrize("is_new", [True, False])
@pytest.mark.parametrize("mode", ["invalid", "100648", "10064", "100755 trailing"])
def test_malformed_file_operation_mode_cannot_exempt_legacy_marker_and_valid_stats(
        monkeypatch, capsys, is_new, mode):
    path = "scripts/fixture.py"
    if is_new:
        diff = checkout_diff("@@ -0,0 +1 @@", path=path, new_file=True)
        mode_line = "new file mode 100755"
        marker = "+ inference-recovery-candidate: source literal\n"
    else:
        diff = checkout_diff("@@ -1 +0,0 @@", path=path, deleted_file=True)
        mode_line = "deleted file mode 100644"
        marker = "-inference-recovery-candidate: source literal\n"
    diff = diff.replace(mode_line, f"{mode_line.rsplit(' ', 1)[0]} {mode}")
    output = ("TASK [Clone or update agent-cloud monorepo] ************************\n"
              + diff + marker
              + stats_output([structured_result()]))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize("is_new", [True, False])
@pytest.mark.parametrize("mode", ["100648", "10064", "100755 trailing"])
def test_malformed_index_mode_cannot_exempt_legacy_marker_and_valid_stats(
        monkeypatch, capsys, is_new, mode):
    path = "scripts/fixture.py"
    if is_new:
        diff = checkout_diff("@@ -0,0 +1 @@", path=path, new_file=True)
        index_line = "index 000000000..89abcde 100755"
        marker = "+ inference-recovery-candidate: source literal\n"
    else:
        diff = checkout_diff("@@ -1 +0,0 @@", path=path, deleted_file=True)
        index_line = "index 89abcde..000000000 100644"
        marker = "-inference-recovery-candidate: source literal\n"
    diff = diff.replace(index_line, f"{index_line.rsplit(' ', 1)[0]} {mode}")
    output = ("TASK [Clone or update agent-cloud monorepo] ************************\n"
              + diff + marker
              + stats_output([structured_result()]))
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(output)]))

    assert status == 1
    assert not out
    assert "obsolete debug" in err


def test_legacy_marker_after_malformed_diff_hunk_is_refused(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(
        checkout_task_diff("@@ invalid hunk @@") +
        "+ inference-recovery-candidate:" + RECORD)])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert not out
    assert "obsolete debug" in err


def test_legacy_marker_in_truncated_diff_hunk_is_refused(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(
        checkout_task_diff("@@ -584,1 +584,2 @@")
        + "-                  print(\"inference-recovery-candidate:\" + record)\n")])

    status, out, err = invoke(monkeypatch, capsys, api)

    assert status == 1
    assert not out
    assert "obsolete debug" in err


@pytest.mark.parametrize("candidate", [None, "inference-record:malformed", RECORD + "suffix"])
def test_malformed_structured_candidate_refuses_without_output_leak(monkeypatch, capsys, candidate):
    result = structured_result(record=candidate)
    api = FakeAPI(output=[output_row(stats_output([result])), output_row(SYNTHETIC_CANARY)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert SYNTHETIC_CANARY not in out + err
    assert "Record SHA512:" not in out


def test_multiple_candidates_refuse(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(stats_output([structured_result(), structured_result()]))])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert "ambiguous" in err
    assert "Record SHA512:" not in out


def test_duplicate_oidc_step_with_one_candidate_refuses(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(stats_output([structured_result(), structured_result(evidence=False)]))])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert not out
    assert "ambiguous" in err


def test_output_from_another_task_refuses(monkeypatch, capsys):
    api = FakeAPI(output=[output_row(stats_output([structured_result()]), TASK_ID + 1)])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert not out
    assert "output metadata" in err


@pytest.mark.parametrize("field,value", [
    ("service", "netbox"),
    ("step", "provision-vm"),
    ("status", "skip"),
    ("check_mode", False),
    ("schema", "other/v1"),
])
def test_candidate_on_an_unrelated_or_unverified_step_refuses(monkeypatch, capsys, field, value):
    result = structured_result()
    result[field] = value
    status, out, err = invoke(monkeypatch, capsys, FakeAPI(output=[output_row(stats_output([result]))]))
    assert status == 1
    assert not out
    assert "unrelated or did not pass" in err


def test_conflicting_step_result_mirror_refuses(monkeypatch, capsys):
    plural = structured_result()
    singular = structured_result(record=RECORD[:-1] + "7")
    status, out, err = invoke(
        monkeypatch, capsys, FakeAPI(output=[output_row(stats_output([plural], singular=singular))]))
    assert status == 1
    assert not out
    assert "mirrors conflict" in err


def test_malformed_run_stats_refuses(monkeypatch, capsys):
    api = FakeAPI(output=[output_row("RUN: {bad json}")])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert not out
    assert "stats are malformed" in err


@pytest.mark.parametrize("plural", [[], {"malformed": True}])
def test_empty_or_malformed_step_results_cannot_fall_back_to_a_candidate_mirror(
        monkeypatch, capsys, plural):
    stats = {"step_results": plural, "step_result": structured_result()}
    api = FakeAPI(output=[output_row("RUN: " + json.dumps(stats))])
    status, out, err = invoke(monkeypatch, capsys, api)
    assert status == 1
    assert not out
    assert "step result" in err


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
