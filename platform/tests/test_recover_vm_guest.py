"""recover-vm-guest.yml hard-resets ONE declared VM through Proxmox, and refuses before any write.

The decision tests run the playbook's OWN refusal tasks, found by name, through ansible-playbook on
localhost, with the declaration and the live cluster record given as literals: each refusal and the
honest pass are exercised, not only read. The structural pins read the playbook's own order: the
imports, the guard before the reset, the no_log uri tasks, and play 2's first task. The check-mode
gates are held by test_check_mode_contract.py, which reads every playbook. The run tests need
ansible-playbook.
"""

from __future__ import annotations

import importlib.util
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
    # An unfilled optional survey field may arrive as "": the play's own default(..., true) must still pick the
    # one host, which the honest test proves because no _decl_host is given here.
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
    assert set(survey) == {"target_service", "target_host", "confirm_recover", "repair_root_at_initramfs"}
    assert survey["target_service"]["required"] is True
    repair = survey["repair_root_at_initramfs"]
    assert repair["required"] is False and repair["default_value"] == "false"
    assert {v["value"] for v in repair["values"]} == {"false", "true"}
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
    rc, out = run_play(tmp_path, _honest(_group_hosts=[]),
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
                       _honest(_group_hosts=["svc-a-1", "svc-a-2"], target_host="other-1"),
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


# ── repair mode: type the fsck line at the (initramfs) prompt through sendkey, no reset ──────────

EXPECTED_LINE = ("fsck.ext4 -fy /dev/mapper/ubuntu--vg-ubuntu--lv; "
                 "fsck.ext4 -fy /dev/mapper/ubuntu--vg-ubuntu--lv; exit")
SENDKEY_TASK = "Repair mode: type the fsck line through Proxmox sendkey"
# The QKeyCode names this line needs, copied from QEMU's enum (qapi/ui.json, QEMU v8.2.2, lines 957-980). A name
# outside the enum would make Proxmox refuse the key mid-line, so every name the filter returns must be here.
QKEYCODE = set("abcdefghijklmnopqrstuvwxyz1234567890") | {"dot", "minus", "slash", "spc", "semicolon", "ret"}

_spec = importlib.util.spec_from_file_location("qemu_sendkey", FILTER_DIR / "qemu_sendkey.py")
qemu_sendkey = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qemu_sendkey)


def _when(task):
    when = task.get("when", [])
    return when if isinstance(when, list) else [when]


def _blocks():
    return {t["name"]: t for t in PLAYS[3]["tasks"] if "block" in t}


def test_the_typed_line_is_the_decided_constant_and_no_variable_reaches_it():
    assert PLAY_VARS["_initramfs_fsck_line"] == EXPECTED_LINE
    assert find_task("Repair mode: turn the fixed line into key names")["ansible.builtin.set_fact"] == {
        "_initramfs_fsck_keys": "{{ (_initramfs_fsck_line ~ '\n') | qemu_sendkeys }}"}  # YAML decodes \\n


def test_the_key_names_decode_back_to_exactly_the_line_and_enter():
    keys = qemu_sendkey.qemu_sendkeys(EXPECTED_LINE + "\n")
    assert set(keys) <= QKEYCODE, set(keys) - QKEYCODE
    decode = {**{c: c for c in qemu_sendkey._PLAIN}, **{v: k for k, v in qemu_sendkey._NAMED.items()}}
    assert "".join(decode[k] for k in keys) == EXPECTED_LINE + "\n"
    assert keys[-1] == "ret"


def test_each_punctuation_key_has_its_own_qemu_name():
    # Written out here, not built from the filter's table: two swapped names would type a wrong device path.
    assert qemu_sendkey.qemu_sendkeys("a.-/ ;9\n") == ["a", "dot", "minus", "slash", "spc", "semicolon", "9", "ret"]


@pytest.mark.parametrize("char", ["A", "|", "$", "{", "\t"])
def test_a_character_without_a_key_name_fails_before_any_key(char):
    from ansible.errors import AnsibleFilterError
    with pytest.raises(AnsibleFilterError, match="nothing was typed"):
        qemu_sendkey.qemu_sendkeys("fsck" + char)


def test_off_by_default_and_the_reset_and_the_repair_are_exclusive_blocks():
    assert PLAY_VARS["_repair"] == "{{ repair_root_at_initramfs | default(false) | bool }}"
    blocks = _blocks()
    assert blocks["Reset the VM"]["when"] == "not _repair"
    assert any(_is_reset(t) for t in blocks["Reset the VM"]["block"])
    for name in ("Repair mode: refuse unless the console can take the keys and the guest is stuck",
                 "Repair mode: type the fixed line"):
        assert blocks[name]["when"] == "_repair"
        assert not any(_is_reset(t) for t in blocks[name]["block"])


def test_sendkey_is_one_put_per_key_over_the_key_list_with_no_log():
    task = find_task(SENDKEY_TASK)
    uri = task["ansible.builtin.uri"]
    assert uri["method"] == "PUT" and uri["url"].endswith("/qemu/{{ _vmid }}/sendkey")
    assert uri["body"] == {"key": "{{ item }}"}
    assert task["loop"] == "{{ _initramfs_fsck_keys }}"
    assert task["no_log"] is True
    assert "not ansible_check_mode" in _when(find_task("Repair mode: type, stopping at the first failed key"))


def test_typing_stops_at_the_first_failed_key_and_the_rescue_says_so():
    # A loop goes on after a failed item (ansible-core 2.20.8); break_when stops it, so no key after the
    # failed one, Enter included, is sent.
    task = find_task(SENDKEY_TASK)
    assert task["register"] == "_typed"
    assert task["loop_control"]["break_when"] == ["(_typed.status | default(-1)) != 200"]
    block = find_task("Repair mode: type, stopping at the first failed key")
    assert block["block"] == [task]
    rescue = block["rescue"]
    assert len(rescue) == 1 and "ansible.builtin.fail" in rescue[0]
    assert "clear the line by hand" in rescue[0]["ansible.builtin.fail"]["msg"]


def test_a_guard_sits_between_the_last_proxmox_read_and_the_first_key():
    tasks = _flat()
    typing = next(i for i, t in enumerate(tasks) if t.get("name") == SENDKEY_TASK)
    guards = [i for i, t in enumerate(tasks) if t.get("ansible.builtin.include_tasks") == GUARD_INCLUDE]
    touches = [i for i in range(typing) if _is_uri(tasks[i])]
    assert any(max(touches) < g < typing for g in guards)


VGA_TASKS = ["Repair mode: record the display type and the agent setting",
             "Repair mode: refuse a VM whose display is a serial port"]
HELD = {"json": {"data": {"/vms/101": {"VM.Console": 1, "VM.Audit": 1}}}}


@needs_ansible
@pytest.mark.parametrize("config, passes", [
    ({}, True),
    ({"vga": "qxl,memory=32"}, True),
    ({"vga": "memory=32"}, True),
    ({"vga": "serial0"}, False),
    ({"vga": "type=serial0,memory=32"}, False),
    ({"vga": "serial3"}, False),
], ids=["absent", "qxl", "type-omitted", "serial0", "type-key", "serial3"])
def test_repair_mode_refuses_only_a_serial_display(tmp_path, config, passes):
    rc, out = run_play(tmp_path, _honest(_repair=True, _vm_config={"json": {"data": config}}, _vm_perms=HELD),
                       [find_task(n) for n in VGA_TASKS])
    assert (rc == 0) is passes, out
    if not passes:
        assert "sendkey cannot reach a serial-only display" in out, out


@needs_ansible
@pytest.mark.parametrize("config, passes", [
    ({"agent": "1"}, True),
    ({"agent": "enabled=1,fstrim_cloned_disks=1"}, True),
    ({"agent": "fstrim_cloned_disks=1,enabled=1"}, True),
    ({}, False),
    ({"agent": "0"}, False),
    ({"agent": "enabled=0,fstrim_cloned_disks=1"}, False),
], ids=["bare", "enabled-key", "enabled-later", "absent", "off", "enabled-0"])
def test_repair_mode_refuses_a_vm_whose_guest_agent_is_off(tmp_path, config, passes):
    # A booted VM with the agent off fails every ping just as a stuck one does.
    rc, out = run_play(tmp_path, _honest(_repair=True, _vm_config={"json": {"data": config}}, _vm_perms=HELD),
                       [find_task(VGA_TASKS[0]), find_task("Repair mode: refuse a VM whose guest agent is off")])
    assert (rc == 0) is passes, out
    if not passes:
        assert "guest agent off" in out and "Nothing was typed" in out, out


@needs_ansible
@pytest.mark.parametrize("perms, passes", [
    (HELD, True),
    ({"json": {"data": {"/vms/101": {"VM.Audit": 1}}}}, False),
    ({"json": {"data": {}}}, False),
], ids=["held", "audit-only", "no-path"])
def test_repair_mode_refuses_a_token_without_vm_console(tmp_path, perms, passes):
    rc, out = run_play(tmp_path, _honest(_repair=True, _vm_config={"json": {"data": {}}}, _vm_perms=perms),
                       [find_task(VGA_TASKS[0]), find_task("Repair mode: refuse without VM.Console on the VM")])
    assert (rc == 0) is passes, out
    if not passes:
        assert "does not hold VM.Console" in out, out


@needs_ansible
@pytest.mark.parametrize("statuses, passes", [
    ([500, 500, -1], True),
    ([596, 500, 500], True),
    ([500, 200, 500], False),
    ([403, 403, 403], False),
    ([500, 404, 500], False),
], ids=["stuck", "stuck-596", "answered-once", "ping-refused", "wrong-path"])
def test_repair_mode_refuses_a_guest_whose_agent_answers_any_ping(tmp_path, statuses, passes):
    pings = {"results": [{"status": s} for s in statuses]}
    rc, out = run_play(tmp_path, _honest(_repair=True, _stuck_pings=pings),
                       [find_task("Repair mode: refuse a guest whose agent answers")])
    assert (rc == 0) is passes, out
    if not passes:
        assert "Nothing was typed" in out, out


@needs_ansible
def test_the_key_list_is_built_by_the_play_with_the_filter(tmp_path):
    tasks = [find_task("Repair mode: turn the fixed line into key names"),
             {"name": "show", "ansible.builtin.debug": {"msg": "KEYS={{ _initramfs_fsck_keys | join(',') }}"}}]
    rc, out = run_play(tmp_path, _honest(_repair=True), tasks, filter_path=True)
    assert rc == 0, out
    assert "KEYS=" + ",".join(qemu_sendkey.qemu_sendkeys(EXPECTED_LINE + "\n")) in out, out


def test_the_template_root_uses_the_lvm_layout():
    # The typed device is the root LV of this layout. Its VG and LV names are the installer's, which the
    # repo does not declare, so only the layout is pinned here; the names are checked at the console.
    autoinstall = playbook_yaml.load(ROOT / "platform/hypervisor/proxmox/cloud-init/autoinstall-user-data.yml")
    assert autoinstall["autoinstall"]["storage"]["layout"]["name"] == "lvm"
