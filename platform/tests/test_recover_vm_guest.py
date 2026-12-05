"""recover-vm-guest.yml hard-resets ONE declared VM through Proxmox, and refuses before any write.

The decision tests run the playbook's OWN refusal tasks, found by name, through ansible-playbook on
localhost, with the declaration and the live cluster record given as literals: each refusal and the
honest pass are exercised, not only read. The structural pins read the playbook's own order: the
imports, the guard before the reset, the no_log uri tasks, and play 2's first task. The check-mode
gates are held by test_check_mode_contract.py, which reads every playbook. The run tests need
ansible-playbook.
"""

from __future__ import annotations

from pathlib import Path

import forgeries
import playbook_yaml
import pytest
import yaml
from ansible_python import needs_ansible
from harness_sandbox import run_playbook

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOK = ROOT / "platform/playbooks/recover-vm-guest.yml"
TEMPLATES = ROOT / "platform/semaphore/templates.yml"
FILTER_DIR = ROOT / "platform/playbooks/filter_plugins"
GUARD_INCLUDE = "tasks/guard-o11y-restore-target.yml"
RESET_URL = "status/reset"

PLAYS = yaml.safe_load(PLAYBOOK.read_text())
PLAY_VARS = PLAYS[3]["vars"]
SSH_PLAY = PLAYS[4]

# The honest declaration (synthetic): one host, vmid 101, named svc-a, on node pve1. The live cluster agrees.
HONEST = {
    "target_service": "svc-a",
    "target_host": "",
    "confirm_recover": "101",
    "_group_hosts": ["svc-a-1"],
    "_vmid": "101",
    "_name": "svc-a",
    "_node": "pve1",
    "_all": {"json": {"data": [{"vmid": 101, "name": "svc-a", "node": "pve1", "type": "qemu"}]}},
    "_cur": {"json": {"data": {"status": "running", "qmpstatus": "running", "lock": ""}}},
}


def _flat():
    """Every task of the playbook's own plays in file order, block and rescue children included."""
    return [t for play in playbook_yaml.plays(PLAYBOOK) for t in playbook_yaml.tasks(play.get("tasks", []))]


def find_task(name):
    for task in _flat():
        if task.get("name") == name:
            return task
    raise AssertionError(f"task {name!r} not found in {PLAYBOOK.name}")


def _is_uri(task):
    return "ansible.builtin.uri" in task


def _is_reset(task):
    return _is_uri(task) and str(task["ansible.builtin.uri"].get("url", "")).endswith(RESET_URL)


def run_play(tmp_path, overrides, tasks, *, extra=(), filter_path=False):
    """Run the given tasks as one localhost play that uses the playbook's own vars. Returns (rc, output)."""
    play_file = tmp_path / "play.yml"
    play_file.write_text(
        yaml.safe_dump(
            [{"hosts": "localhost", "connection": "local", "gather_facts": False,
              "vars": {**PLAY_VARS, **overrides}, "tasks": tasks}],
            sort_keys=False,
        )
    )
    env = {"ANSIBLE_FILTER_PLUGINS": str(FILTER_DIR)} if filter_path else {}
    proc = run_playbook(play_file, tmp_path, *extra, env=env)
    return proc.returncode, proc.stdout + proc.stderr


def _honest(**changes):
    return {**HONEST, **changes}


DECLARATION_TASKS = [
    "Require an explicit target_host when the service declares more than one",
    "Require a complete declaration (vm_vmid, vm_name, vm_node)",
    "Require the run to NAME the vmid it resets",
]
LIVE_TASKS = [
    "Resolve the live record",
    "Refuse: the vmid is not in the cluster",
    "Refuse to reset a VM that is not the declared one",
    "Refuse to reset a VM that is not running",
]


# ── structure: the playbook's own order ──────────────────────────────────────────────────────────


def test_the_playbook_imports_the_internal_name_guard_then_the_inputs_preflight_then_the_group_preflight():
    assert PLAYS[0]["ansible.builtin.import_playbook"] == "refuse-internal-extra-vars.yml"
    assert PLAYS[1]["ansible.builtin.import_playbook"] == "preflight-o11y-restore-target-inputs.yml"
    assert PLAYS[2]["ansible.builtin.import_playbook"] == "preflight-target-group.yml"
    assert PLAYS[2]["tags"] == ["always"], "the group preflight must run under every tag"


def test_the_template_is_the_dev_repository_with_its_own_environment_and_no_default_confirm():
    templates = yaml.safe_load(TEMPLATES.read_text())["templates"]
    assert sum(t["name"] == "Recover VM Guest (Dev)" for t in templates) == 1
    (tpl,) = (t for t in templates if t["name"] == "Recover VM Guest (Dev)")
    assert tpl["playbook"] == "platform/playbooks/recover-vm-guest.yml"
    assert tpl["repository"] == "agent-cloud dev"
    assert "dev_variant" not in tpl
    assert tpl["isolated_environment"] == "Recover VM Guest inputs (Dev)"
    survey = {v["name"]: v for v in tpl["survey_vars"]}
    assert set(survey) == {"target_service", "target_host", "confirm_recover"}
    assert survey["target_service"]["required"] is True
    assert survey["target_host"]["required"] is False
    assert survey["confirm_recover"]["required"] is True
    assert "default_value" not in survey["confirm_recover"]


def test_a_guard_sits_after_the_last_proxmox_touch_and_before_the_reset_post():
    tasks = _flat()
    reset = next(i for i, t in enumerate(tasks) if _is_reset(t))
    guards = [i for i, t in enumerate(tasks) if t.get("ansible.builtin.include_tasks") == GUARD_INCLUDE]
    touches = [i for i in range(reset) if _is_uri(tasks[i])]
    assert any(max(touches) < g < reset for g in guards), "no fresh guard between the last read and the reset POST"
    assert any(g < min(touches) for g in guards), "the guard must run before the first Proxmox read"


def test_every_uri_task_is_no_log_so_no_token_or_whole_result_is_printed():
    uri_tasks = [t for t in _flat() if _is_uri(t)]
    assert uri_tasks
    for task in uri_tasks:
        assert task.get("no_log") is True, f"{task['name']!r} is a uri task without no_log"


def test_play_two_starts_with_an_unconditional_assert_of_the_host_play_one_named():
    first = SSH_PLAY["tasks"][0]
    assert first["name"] == "Assert the declared host from play 1 is known"
    assert "ansible.builtin.assert" in first
    assert "when" not in first


def test_the_ssh_play_targets_the_service_group_with_the_no_target_placeholder():
    assert SSH_PLAY["hosts"] == "{{ (target_service | default('__recover_vm_guest_no_target__')) ~ '_svc' }}"


def test_the_reset_is_the_proxmox_status_reset_call():
    reset = next(t for t in _flat() if _is_reset(t))
    assert reset["ansible.builtin.uri"]["method"] == "POST"
    assert "/qemu/{{ _vmid }}/status/reset" in reset["ansible.builtin.uri"]["url"]


# ── behaviour: the refusals, each with an honest pass ────────────────────────────────────────────


@needs_ansible
def test_the_honest_declaration_passes_every_declaration_check(tmp_path):
    rc, out = run_play(tmp_path, HONEST, [find_task(n) for n in DECLARATION_TASKS + LIVE_TASKS])
    assert rc == 0, out


@needs_ansible
def test_a_one_host_group_with_an_empty_target_host_passes_the_declaration_check(tmp_path):
    # An unfilled optional survey field arrives as "": the play's own default must still pick the one host.
    rc, out = run_play(tmp_path, _honest(target_host="", _group_hosts=["svc-a-1"]),
                       [find_task("Require an explicit target_host when the service declares more than one")])
    assert rc == 0, out


@needs_ansible
def test_a_reset_task_that_finished_ok_passes_the_exit_status_check(tmp_path):
    result = {"json": {"data": {"status": "stopped", "exitstatus": "OK"}}}
    rc, out = run_play(tmp_path, _honest(_reset_task=result),
                       [find_task("Refuse: the reset task did not succeed")])
    assert rc == 0, out


@needs_ansible
@pytest.mark.parametrize("data, shown", [
    ({"status": "stopped", "exitstatus": "VM 101 not running"}, "VM 101 not running"),
    ({"status": "stopped"}, "not reported"),
])
def test_a_reset_task_that_did_not_finish_ok_is_refused(tmp_path, data, shown):
    rc, out = run_play(tmp_path, _honest(_reset_task={"json": {"data": data}}),
                       [find_task("Refuse: the reset task did not succeed")])
    assert rc != 0 and shown in out and "nothing was recovered" in out, out


@needs_ansible
def test_a_run_with_no_confirm_is_refused(tmp_path):
    overrides = _honest()
    overrides.pop("confirm_recover")
    rc, out = run_play(tmp_path, overrides, [find_task("Require the run to NAME the vmid it resets")])
    assert rc != 0 and "pass -e confirm_recover=101" in out, out


@needs_ansible
# The stateful form serves the honest value on its first read, and this assert reads confirm once, so
# it cannot show the refusal. The plain and context forms both serve the wrong value at the check.
@pytest.mark.parametrize("forge", [p for p in forgeries.templated_forgeries("confirm_recover", "101", "999")
                                   if p.id != "stateful"])
def test_a_confirm_for_the_wrong_vmid_is_refused(tmp_path, forge):
    rc, out = run_play(tmp_path, HONEST, [find_task("Require the run to NAME the vmid it resets")],
                       extra=["-e", forge(tmp_path)])
    assert rc != 0 and "pass -e confirm_recover=101" in out, out


@needs_ansible
def test_an_empty_group_with_no_declared_host_is_refused(tmp_path):
    rc, out = run_play(tmp_path, _honest(_group_hosts=[], _decl_host=""),
                       [find_task("Require an explicit target_host when the service declares more than one")])
    assert rc != 0 and "declares 0 host(s)" in out, out


@needs_ansible
def test_two_declared_hosts_with_no_target_host_are_refused(tmp_path):
    rc, out = run_play(tmp_path, _honest(_group_hosts=["svc-a-1", "svc-a-2"]),
                       [find_task("Require an explicit target_host when the service declares more than one")])
    assert rc != 0 and "pass -e target_host=" in out, out


@needs_ansible
def test_two_declared_hosts_with_their_own_target_host_pass(tmp_path):
    rc, out = run_play(tmp_path, _honest(_group_hosts=["svc-a-1", "svc-a-2"], target_host="svc-a-1"),
                       [find_task("Require an explicit target_host when the service declares more than one")])
    assert rc == 0, out


@needs_ansible
def test_a_target_host_outside_the_service_group_is_refused(tmp_path):
    rc, out = run_play(tmp_path,
                       _honest(_group_hosts=["svc-a-1", "svc-a-2"], target_host="other-1", _decl_host="other-1"),
                       [find_task("Require an explicit target_host when the service declares more than one")])
    assert rc != 0 and "pass -e target_host=" in out, out


@needs_ansible
def test_a_declaration_missing_its_vmid_is_refused(tmp_path):
    rc, out = run_play(tmp_path, _honest(_vmid=""),
                       [find_task("Require a complete declaration (vm_vmid, vm_name, vm_node)")])
    assert rc != 0 and "lacks vm_vmid/vm_name/vm_node" in out, out


@needs_ansible
def test_a_vmid_absent_from_the_cluster_is_a_failure_not_a_skip(tmp_path):
    # Only the resolve and its own refusal: ansible-core 2.19 quotes the lines around a failing task,
    # so a later task's failure would print this refusal's fail_msg and pass the test without it.
    rc, out = run_play(tmp_path, _honest(_all={"json": {"data": []}}),
                       [find_task(n) for n in LIVE_TASKS[:2]])
    assert rc != 0 and "does not exist in the cluster" in out, out


@needs_ansible
@pytest.mark.parametrize("live", [
    {"vmid": 101, "name": "other", "node": "pve1", "type": "qemu"},
    {"vmid": 101, "name": "svc-a", "node": "pve2", "type": "qemu"},
], ids=["name", "node"])
def test_a_live_vm_that_does_not_match_the_declaration_is_refused(tmp_path, live):
    rc, out = run_play(tmp_path, _honest(_all={"json": {"data": [live]}}),
                       [find_task(n) for n in LIVE_TASKS])
    assert rc != 0 and "somebody else's VM" in out, out


@needs_ansible
@pytest.mark.parametrize("status", ["stopped", "paused"])
def test_a_vm_that_is_not_running_is_refused_and_told_to_start_it(tmp_path, status):
    rc, out = run_play(tmp_path, _honest(_cur={"json": {"data": {"status": status}}}),
                       [find_task("Refuse to reset a VM that is not running")])
    assert rc != 0 and "Start it through Proxmox first" in out, out


EXTRA_NAMES = ["vm_vmid", "vm_name", "vm_node", "target_vmid", "target_node"]
EXTRA_FORGERIES = [pytest.param(n, f.values[0], id=f"{n}-{f.id}")
                   for n in EXTRA_NAMES for f in forgeries.templated_forgeries(n, "honest", "999")]


@needs_ansible
@pytest.mark.parametrize("name, forge", EXTRA_FORGERIES)
def test_an_extra_var_that_names_the_vm_identity_is_refused_before_any_request(tmp_path, name, forge):
    # The refusal keys on the NAME the -e JSON carries, so every templated form is refused the same way.
    tasks = [find_task("Refuse extra vars that name the VM identity")]
    rc, out = run_play(tmp_path, _honest(), tasks, extra=["-e", forge(tmp_path)], filter_path=True)
    assert rc != 0 and "passed as extra vars" in out and name in out, out


@needs_ansible
def test_no_extra_identity_var_passes_the_extra_var_refusal(tmp_path):
    rc, out = run_play(tmp_path, _honest(), [find_task("Refuse extra vars that name the VM identity")],
                       filter_path=True)
    assert rc == 0, out
