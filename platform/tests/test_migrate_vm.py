"""migrate-vm.yml moves ONE declared VM to its declared node, stopped or running, and refuses before any write.

The decision tests run the playbook's OWN tasks, found by name, through ansible-playbook on localhost
against synthetic cluster, precondition, configuration and recovery data, so a refusal, a no-write
path or a rescue decision is exercised, not only read. The structural pins read the playbook's own
order: every write after a fresh guard and after a dry-run stop, the checks before the first write,
the migrate body of each mode, the bounded waits, and no forced stop. The run tests need ansible-playbook.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path

import forgeries
import playbook_yaml
import pytest
import yaml
from ansible_python import needs_ansible

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOK = ROOT / "platform/playbooks/migrate-vm.yml"
TEMPLATES = ROOT / "platform/semaphore/templates.yml"
FILTER_DIR = ROOT / "platform/playbooks/filter_plugins"
GUARD_INCLUDE = "tasks/guard-o11y-restore-target.yml"
NODE_INCLUDE = "tasks/assert-node-cpu-model.yml"

# The writes, in file order: the already-there start, shut down, migrate, the start after the move,
# and the rescue's start.
WRITE_NAMES = (
    "Start the guest on its declared node (already there, stopped, start_after true)",
    "Shut the guest down cleanly (move_mode stopped)",
    "Migrate the VM to the declared node",
    "Start the guest on its declared node after the move",
    "Recovery: start the guest again where it is",
)
DENIED_HEADER = "PVEAPIToken=fixture-id=fixture-secret-value"
PRE_DENIED = {
    "json": {
        "data": {"allowed_nodes": ["ariel"], "not_allowed_nodes": {"apollo": {"unavailable_storages": ["local-lvm"]}}}
    },
    "invocation": {"module_args": {"headers": {"Authorization": DENIED_HEADER}}},
}
PRE_ALLOWED = {
    "json": {"data": {"allowed_nodes": ["apollo", "ariel"]}},
    "invocation": {"module_args": {"headers": {"Authorization": DENIED_HEADER}}},
}
PRE_CLEAN = {"json": {"data": {"allowed_nodes": ["apollo", "ariel"], "local_resources": [], "local_disks": []}}}
PLANE = {"vmid": 225, "name": "plane"}
PLAY_VARS = next(p for p in playbook_yaml.plays(PLAYBOOK) if "_start_after_text" in p.get("vars", {}))["vars"]


def _flat():
    """Every task of the playbook's own plays in file order, block and rescue children included."""
    return [t for play in playbook_yaml.plays(PLAYBOOK) for t in playbook_yaml.tasks(play.get("tasks", []))]


def find_task(name):
    for task in _flat():
        if task.get("name") == name:
            return task
    raise AssertionError(f"task {name!r} not found in {PLAYBOOK.name}")


def _is_guard(task):
    return task.get("ansible.builtin.include_tasks") == GUARD_INCLUDE


def _is_write(task):
    uri = task.get("ansible.builtin.uri", {})
    return uri.get("method") in {"POST", "PUT", "DELETE"} and "/api2/json/" in str(uri.get("url", ""))


def _touches_proxmox(task):
    return "ansible.builtin.uri" in task or task.get("ansible.builtin.include_tasks") == NODE_INCLUDE


def _is_dry_run_stop(task):
    return task.get("ansible.builtin.meta") == "end_host" and "ansible_check_mode" in str(task.get("when"))


# The names every refusal message renders. A case overrides what it tests; the rest are the
# declaration the playbook would have computed, so a message cannot fail on an undefined name.
DEFAULTS = {
    "target_service": "plane",
    "target_host": "",
    "_decl_host": "plane-1",
    "_group_hosts": ["plane-1"],
    "_name": "plane",
    "_vmid": "225",
    "_dest_node": "apollo",
    "_from_node": "ariel",
    "_storage": "local-lvm",
    "_cpu": "",
    "_was_running": True,
    "_start_after": True,
    "_start_now": True,
    "_live_move": False,
    "_live": {"node": "ariel", "name": "plane", "type": "qemu", "status": "running"},
    "_pre": PRE_CLEAN,
    "_at_dest": {"json": {"data": {"status": "running", "lock": ""}}},
    "_cfg": {"json": {"data": {"cpu": ""}}},
}


def run_play(tmp_path, play_vars, tasks, *, extra=(), filter_path=False):
    """Run tasks as one localhost play. Returns (returncode, stdout+stderr)."""
    play_file = tmp_path / "play.yml"
    play_file.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars": {**DEFAULTS, **play_vars},
                    "tasks": tasks,
                }
            ],
            sort_keys=False,
        )
    )
    env = {
        "ANSIBLE_NOCOLOR": "1",
        "PATH": os.environ["PATH"],
        "ANSIBLE_LOCAL_TEMP": str(tmp_path),
        "ANSIBLE_REMOTE_TEMP": str(tmp_path),
    }
    if filter_path:
        env["ANSIBLE_FILTER_PLUGINS"] = str(FILTER_DIR)
    proc = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", *extra, str(play_file)],
        capture_output=True,
        text=True,
        env=env,
        stdin=subprocess.DEVNULL,
        timeout=180,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


def _sentinel():
    return {"ansible.builtin.debug": {"msg": "WRITE REACHED"}}


def _echo(expr, key="RESULT="):
    return {"ansible.builtin.debug": {"msg": key + "{{ " + expr + " }}"}}


def _result(out, key="RESULT="):
    line = next(ln for ln in out.splitlines() if key in ln)
    return line.split(key, 1)[1].rstrip('"')


def _results(tmp_path, expr, cases):
    """What expr renders for each case's variables, in one run."""
    tasks = [{**_echo(expr, f"CASE-{i}="), "vars": case} for i, case in enumerate(cases)]
    rc, out = run_play(tmp_path, {}, tasks)
    assert rc == 0, out
    return [_result(out, f"CASE-{i}=") for i in range(len(cases))]


# ── structure: the playbook's own order ──────────────────────────────────────────────────────────


def test_the_playbook_imports_the_internal_name_guard_then_the_preflight_first():
    plays = yaml.safe_load(PLAYBOOK.read_text())
    assert plays[0]["ansible.builtin.import_playbook"] == "refuse-internal-extra-vars.yml"
    assert plays[1]["ansible.builtin.import_playbook"] == "preflight-o11y-restore-target-inputs.yml"
    assert plays[2]["ansible.builtin.import_playbook"] == "preflight-target-group.yml"


def test_the_template_is_a_dev_variant_with_its_own_environment_and_no_default_confirm():
    templates = yaml.safe_load(TEMPLATES.read_text())["templates"]
    assert sum(t["name"] == "Migrate VM" for t in templates) == 1
    (tpl,) = (t for t in templates if t["name"] == "Migrate VM")
    assert tpl["playbook"] == "platform/playbooks/migrate-vm.yml"
    assert tpl["dev_variant"] is True
    assert tpl["isolated_environment"] == "Migrate VM inputs"
    survey = {v["name"]: v for v in tpl["survey_vars"]}
    assert set(survey) == {"target_service", "target_host", "confirm_migrate", "move_mode", "start_after"}
    assert survey["target_service"]["required"] is True
    assert survey["target_host"]["required"] is False
    assert survey["confirm_migrate"]["required"] is True
    assert "default_value" not in survey["confirm_migrate"]
    assert survey["move_mode"]["required"] is False
    assert survey["move_mode"]["default_value"] == "stopped"
    assert [v["value"] for v in survey["move_mode"]["values"]] == ["stopped", "running"]
    assert survey["start_after"]["required"] is False
    assert survey["start_after"]["default_value"] == "true"


def test_the_play_defines_the_start_after_text_and_the_bounded_waits():
    assert PLAY_VARS["_start_after_text"] == "{{ (start_after | default('true')) | string | trim | lower }}"
    assert "_start_after" not in PLAY_VARS, "start_after is read as a boolean only after it is validated"
    assert PLAY_VARS["_migrate_wait_retries"] == "{{ (migrate_wait_minutes | default(60) | int) * 6 }}"
    assert PLAY_VARS["_start_wait_retries"] == "{{ start_wait_retries | default(24) | int }}"


START_AFTER_TEXT = PLAY_VARS["_start_after_text"]
START_AFTER_TASKS = (
    "Refuse a start_after that is not true or false",
    "Read start_after as a boolean, now that it has been validated",
)


@needs_ansible
@pytest.mark.parametrize(
    "value, expect",
    [("true", True), ("false", False), ("  TRUE ", True), ("False", False), ("\tfalse\n", False)],
)
def test_a_start_after_of_true_or_false_is_read_as_that_boolean(tmp_path, value, expect):
    tasks = [find_task(n) for n in START_AFTER_TASKS] + [_echo("_start_after | bool")]
    rc, out = run_play(tmp_path, {"start_after": value, "_start_after_text": START_AFTER_TEXT}, tasks)
    assert rc == 0, out
    assert _result(out) == str(expect), out


@needs_ansible
@pytest.mark.parametrize("value", ["yes", "no", "1", "", "on", "truee", "t"])
def test_any_other_start_after_is_refused_by_name_before_it_is_read(tmp_path, value):
    tasks = [find_task(n) for n in START_AFTER_TASKS] + [_sentinel()]
    rc, out = run_play(tmp_path, {"start_after": value, "_start_after_text": START_AFTER_TEXT}, tasks)
    assert rc != 0 and "start_after must be true or false" in out, out
    assert "WRITE REACHED" not in out


def test_every_write_has_a_fresh_guard_after_the_last_proxmox_touch_before_it():
    # The guard reads the reservation, which can change during a poll, so the guard must sit after
    # the last Proxmox read or wait that precedes each write, not merely somewhere above it.
    tasks = _flat()
    writes = [i for i, t in enumerate(tasks) if _is_write(t)]
    assert [tasks[i]["name"] for i in writes] == list(WRITE_NAMES)
    guards = [i for i, t in enumerate(tasks) if _is_guard(t)]
    for index in writes:
        touches = [i for i in range(index) if _touches_proxmox(tasks[i])]
        last_touch = max(touches)
        assert any(last_touch < g < index for g in guards), f"no fresh guard before {tasks[index]['name']!r}"


def test_every_write_follows_a_dry_run_stop_in_the_file():
    tasks = _flat()
    stops = [i for i, t in enumerate(tasks) if _is_dry_run_stop(t)]
    for index in (i for i, t in enumerate(tasks) if _is_write(t)):
        assert any(s < index for s in stops), f"{tasks[index]['name']!r} has no dry-run stop above it"


def test_the_checks_all_run_before_the_first_write_in_this_order():
    names = [t.get("name") for t in _flat()]
    order = [
        "Refuse to migrate a VM that is not the declared guest",
        "Refuse a VM Proxmox manages with HA, before any move or start",
        "Record the source node, whether the guest is running, and whether it is already on the declared node",
        "Work out whether a start is due on the declared node, and whether one is due after the move",
        "End play when the VM is already on the declared node",
        "Refuse to shut down the VM this run depends on",
        "Read Proxmox's migration precondition for the declared destination",
        "Refuse when the migrate precondition reports the VM as HA-managed",
        "Refuse a destination Proxmox does not allow",
        "Read the guest's configuration on its source node (its drives and its CPU model)",
        "Refuse a move that leaves one of the guest's drives behind",
        "Refuse a move that carries a local device or a CD drive other than cloud-init",
        "Refuse a live CPU model the destination node cannot provide",
        "Refuse a named CPU model the destination node cannot provide",
        "Refuse to move this guest while it runs when Proxmox cannot do that",
        "Dry run: report the planned move",
        WRITE_NAMES[1],
    ]
    positions = [names.index(n) for n in order]
    assert positions == sorted(positions), list(zip(order, positions, strict=True))


def test_the_already_there_start_sits_between_its_own_dry_run_and_the_end_play():
    names = [t.get("name") for t in _flat()]
    stop = names.index("Dry run (already there): stop this host")
    start = names.index(WRITE_NAMES[0])
    end = names.index("End play when the VM is already on the declared node")
    assert stop < start < end


def test_a_named_cpu_model_is_checked_on_the_destination_node_when_declared():
    include = find_task("Refuse a named CPU model the destination node cannot provide")
    assert include["ansible.builtin.include_tasks"] == NODE_INCLUDE
    assert include["vars"] == {"_ncm_node": "{{ _dest_node }}", "_ncm_want_cpu": "{{ _cpu }}"}
    assert include["when"] == "_cpu | length > 0"


def test_the_configured_cpu_model_is_checked_on_the_destination_when_it_differs_from_the_declared_one():
    include = find_task("Refuse a live CPU model the destination node cannot provide")
    assert include["ansible.builtin.include_tasks"] == NODE_INCLUDE
    assert include["vars"] == {"_ncm_node": "{{ _dest_node }}", "_ncm_want_cpu": "{{ _live_cpu }}"}
    assert include["when"] == "(_live_cpu | length > 0) and (_live_cpu != _cpu)"


@needs_ansible
def test_the_source_configuration_is_the_one_the_guest_has_during_the_move(tmp_path):
    read = find_task("Read the guest's configuration on its source node (its drives and its CPU model)")
    assert read["check_mode"] is False
    case = {"_pve_host": "https://pve", "_url": read["ansible.builtin.uri"]["url"]}
    stopped, running = _results(tmp_path, "_url", [{**case, "_live_move": live} for live in (False, True)])
    assert stopped.endswith("/qemu/225/config")
    assert running.endswith("/qemu/225/config?current=1")


@needs_ansible
def test_the_migrate_body_asks_for_a_running_move_only_in_that_mode(tmp_path):
    uri = find_task(WRITE_NAMES[2])["ansible.builtin.uri"]
    assert uri["method"] == "POST"
    assert uri["url"] == "{{ _pve_host }}/api2/json/nodes/{{ _from_node }}/qemu/{{ _vmid }}/migrate"
    cases = [{"_body": uri["body"], "_live_move": live} for live in (False, True)]
    stopped, running = (
        json.loads(base64.b64decode(b)) for b in _results(tmp_path, "_body | to_json | b64encode", cases)
    )
    assert stopped == {"target": "apollo", "targetstorage": "local-lvm"}
    assert running == {**stopped, "online": 1, "with-local-disks": 1}


def test_no_forced_stop_is_ever_sent():
    text = json.dumps(_flat())
    assert "status/stop" not in text
    assert "forceStop" not in text


def test_the_shutdown_only_happens_for_a_guest_that_was_running_and_is_moved_stopped():
    when = find_task(WRITE_NAMES[1])["when"]
    assert "_was_running | bool" in when
    assert "not (_live_move | bool)" in when
    # Its guard reads OpenBao, so it runs only when the shutdown does.
    assert find_task("Refresh reserved-target guard before shutdown")["when"] == "not (_live_move | bool)"


def test_the_start_after_the_move_is_due_when_it_was_running_or_start_after_is_set():
    start = find_task(WRITE_NAMES[3])
    assert "_start_now | bool" in start["when"]
    assert "_was_running | bool" not in start["when"]


def test_the_migrate_wait_is_bounded_and_retries_a_failed_poll():
    wait = find_task("Wait for the migrate task")
    assert wait["retries"] == "{{ _migrate_wait_retries }}"
    assert "is succeeded" in wait["until"]


def test_the_start_waits_are_bounded_by_start_wait_retries():
    assert find_task("Wait for the guest to be running on the declared node")["retries"] == "{{ _start_wait_retries }}"
    assert find_task("Wait for the guest to be running on its declared node after the move")["retries"] == (
        "{{ _start_wait_retries }}"
    )


def test_the_write_sequence_is_a_block_whose_rescue_recovers_before_it_fails():
    (block,) = (
        t
        for t in _flat()
        if t.get("name") == "Move the VM: shut down if the mode asks for it, migrate, start after the move when due"
    )
    child_names = [c.get("name") for c in block["block"]]
    assert child_names.index(WRITE_NAMES[2]) < child_names.index("Re-check the VM's identity after the move")
    rescue_names = [c.get("name") for c in block["rescue"]]
    assert rescue_names.index("Recovery: decide whether a start is safe") < rescue_names.index(
        "Fail with the reason, after recovering"
    )


def test_the_rescue_start_is_gated_on_the_safe_decision_and_uses_the_node_it_is_on():
    start = find_task(WRITE_NAMES[4])
    assert "_rescue_start_ok | bool" in start["when"]
    assert start["ansible.builtin.uri"]["url"] == (
        "{{ _pve_host }}/api2/json/nodes/{{ _rescue_node }}/qemu/{{ _vmid }}/status/start"
    )
    assert start["ignore_errors"] is True


def test_the_rescue_reads_the_guests_own_state_on_a_node_this_run_owns():
    read = find_task("Recovery: read the guest's own state on the node it is on")
    assert (
        read["ansible.builtin.uri"]["url"]
        == "{{ _pve_host }}/api2/json/nodes/{{ _rescue_node }}/qemu/{{ _vmid }}/status/current"
    )
    assert read["when"] == "_rescue_node in [_from_node, _dest_node]"
    status = find_task("Recovery: take the guest's state from that read")
    assert "_rescue_cur" in status["ansible.builtin.set_fact"]["_rescue_status"]


def test_the_rescue_waits_boundedly_for_a_started_guest_and_never_fails_on_that_wait_alone():
    wait = find_task("Recovery: wait, bounded, for the started guest to run")
    assert wait["failed_when"] is False
    assert wait["retries"] == "{{ _start_wait_retries }}"


def test_the_playbook_is_documented_with_its_options_and_the_cpu_is_checked_not_written():
    head = PLAYBOOK.read_text().split("\n- name:", 1)[0]
    assert "-e target_service=plane -e confirm_migrate=225" in head
    assert "only CHECKED here, never written" in head
    waits = ("migrate_wait_minutes", "start_wait_retries", "migrate_shutdown_timeout")
    for option in ("move_mode", "start_after", *waits):
        assert option in head, option
    assert "one of the two nodes this run owns" in head


# ── refusals and decisions, run through the playbook's own tasks ─────────────────────────────────


@needs_ansible
@pytest.mark.parametrize("confirm, ok", [("225", True), (225, True), ("999", False), ("", False)])
def test_the_run_must_name_the_declared_vmid(tmp_path, confirm, ok):
    rc, out = run_play(tmp_path, {"confirm_migrate": confirm}, [find_task("Require the run to NAME the vmid it moves")])
    assert (rc == 0) is ok, out
    if not ok:
        assert "Refusing: pass -e confirm_migrate=225" in out


@needs_ansible
@pytest.mark.parametrize(
    "live, ok",
    [
        ({"name": "plane", "type": "qemu", "node": "ariel"}, True),
        ({"name": "other", "type": "qemu", "node": "ariel"}, False),
        ({"name": "plane", "type": "lxc", "node": "ariel"}, False),
        ({"name": "plane", "node": "ariel"}, False),
    ],
)
def test_a_live_vm_that_is_not_the_declared_qemu_guest_is_refused(tmp_path, live, ok):
    rc, out = run_play(tmp_path, {"_live": live}, [find_task("Refuse to migrate a VM that is not the declared guest")])
    assert (rc == 0) is ok, out
    if not ok:
        assert "somebody else" in out


@needs_ansible
def test_an_absent_vmid_is_refused_and_is_not_read_as_a_done_move(tmp_path):
    rc, out = run_play(
        tmp_path, {"_live": {}}, [find_task("Refuse when the vmid is not in the cluster (nothing to migrate)")]
    )
    assert rc != 0 and "is not in the cluster" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "node, status, start_after, converge, text",
    [
        ("apollo", "running", True, False, "Nothing to move (idempotent no-op)."),
        ("apollo", "stopped", True, True, "It is stopped on apollo; it will be started there (start_after is true)."),
        (
            "apollo",
            "stopped",
            False,
            False,
            "Nothing to move; start_after is false, so it stays stopped on apollo.",
        ),
        ("apollo", "running", False, False, "Nothing to move (idempotent no-op)."),
    ],
    ids=["running-start-after", "stopped-start-after", "stopped-no-start-after", "running-no-start-after"],
)
def test_a_vm_already_on_the_declared_node_is_started_only_when_stopped_and_start_after(
    tmp_path, node, status, start_after, converge, text
):
    tasks = [
        find_task(
            "Record the source node, whether the guest is running, and whether it is already on the declared node"
        ),
        find_task("Record the state the guest has on the declared node"),
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        find_task("Already on the declared node: report what is left to do"),
        _echo("_converge | bool"),
        find_task("End play when the VM is already on the declared node"),
        _sentinel(),
    ]
    rc, out = run_play(
        tmp_path,
        {
            "_live": {"node": node, "name": "plane", "type": "qemu", "status": status},
            "_at_dest": {"json": {"data": {"status": status, "lock": ""}}},
            "_start_after": start_after,
        },
        tasks,
    )
    assert rc == 0, out
    assert _result(out) == str(converge), out
    assert text in out, out
    assert "WRITE REACHED" not in out, "the play must end on the declared node, not reach a move"


@needs_ansible
def test_a_check_run_on_a_stopped_guest_already_there_reports_the_start_and_writes_nothing(tmp_path):
    tasks = [
        find_task(
            "Record the source node, whether the guest is running, and whether it is already on the declared node"
        ),
        find_task("Record the state the guest has on the declared node"),
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        find_task("Already on the declared node: report what is left to do"),
        find_task("Dry run (already there): stop this host"),
        _sentinel(),
    ]
    rc, out = run_play(
        tmp_path,
        {
            "_live": {"node": "apollo", "name": "plane", "type": "qemu", "status": "stopped"},
            "_at_dest": {"json": {"data": {"status": "stopped", "lock": ""}}},
        },
        tasks,
        extra=["--check"],
    )
    assert rc == 0, out
    assert "Check mode: it would be started" in out, out
    assert "WRITE REACHED" not in out


@needs_ansible
def test_a_locked_guest_on_the_declared_node_is_not_started(tmp_path):
    tasks = [
        find_task(
            "Record the source node, whether the guest is running, and whether it is already on the declared node"
        ),
        find_task("Record the state the guest has on the declared node"),
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        find_task("Refuse to start a locked guest on the declared node"),
    ]
    rc, out = run_play(
        tmp_path,
        {
            "_live": {"node": "apollo", "name": "plane", "type": "qemu", "status": "stopped"},
            "_at_dest": {"json": {"data": {"status": "stopped", "lock": "migrate"}}},
        },
        tasks,
    )
    assert rc != 0 and "is locked on apollo (migrate), so it was not started" in out, out


@needs_ansible
def test_a_destination_proxmox_does_not_allow_is_refused_with_its_storage_and_no_header(tmp_path):
    tasks = [
        find_task("Work out whether the destination is allowed, and the reason when it is not"),
        find_task("Refuse a destination Proxmox does not allow"),
        _sentinel(),
    ]
    rc, out = run_play(tmp_path, {"_from_node": "ariel", "_pre": PRE_DENIED}, tasks)
    assert rc != 0, out
    assert "lacks the source storage id(s) local-lvm" in out, out
    assert "vm_disk_storage (local-lvm)" in out, out
    assert "Nothing was shut down" in out and "WRITE REACHED" not in out
    assert "fixture-secret-value" not in out and "PVEAPIToken" not in out


@needs_ansible
def test_a_destination_listed_as_allowed_passes(tmp_path):
    tasks = [
        find_task("Work out whether the destination is allowed, and the reason when it is not"),
        find_task("Refuse a destination Proxmox does not allow"),
        _sentinel(),
    ]
    rc, out = run_play(tmp_path, {"_pre": PRE_ALLOWED}, tasks)
    assert rc == 0 and "WRITE REACHED" in out, out


@needs_ansible
def test_a_destination_missing_from_both_lists_is_refused_as_not_allowed(tmp_path):
    pre = {"json": {"data": {"allowed_nodes": ["ariel"], "not_allowed_nodes": {}}}}
    tasks = [
        find_task("Work out whether the destination is allowed, and the reason when it is not"),
        find_task("Refuse a destination Proxmox does not allow"),
    ]
    rc, out = run_play(tmp_path, {"_dest_node": "apolo", "_pre": pre}, tasks)
    assert rc != 0 and "not listed as allowed" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "live, ok",
    [
        ({"name": "plane", "hastate": "started"}, False),
        ({"name": "plane", "hastate": ""}, True),
    ],
    ids=["hastate-set", "not-ha"],
)
def test_a_cluster_listing_that_shows_ha_is_refused_before_any_move_or_start(tmp_path, live, ok):
    rc, out = run_play(
        tmp_path,
        {"_live": live},
        [find_task("Refuse a VM Proxmox manages with HA, before any move or start")],
    )
    assert (rc == 0) is ok, out
    if not ok:
        assert "Remove it from HA first" in out and "Nothing was moved or started" in out, out


@needs_ansible
def test_an_ha_vm_already_on_the_declared_node_is_refused_before_the_start_path_runs(tmp_path):
    # Order, as run: the HA refusal comes before the already-there report and its start.
    tasks = [
        find_task("Refuse a VM Proxmox manages with HA, before any move or start"),
        find_task(
            "Record the source node, whether the guest is running, and whether it is already on the declared node"
        ),
        find_task("Record the state the guest has on the declared node"),
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        find_task("Already on the declared node: report what is left to do"),
        _sentinel(),
    ]
    rc, out = run_play(
        tmp_path,
        {
            "_live": {"node": "apollo", "name": "plane", "type": "qemu", "status": "stopped", "hastate": "started"},
            "_at_dest": {"json": {"data": {"status": "stopped", "lock": ""}}},
        },
        tasks,
    )
    assert rc != 0 and "Remove it from HA first" in out, out
    assert "it will be started there" not in out and "WRITE REACHED" not in out, out


@needs_ansible
@pytest.mark.parametrize(
    "pre",
    [
        {"json": {"data": {"allowed_nodes": ["apollo"], "dependent-ha-resources": []}}},
    ],
    ids=["precondition-reports-ha"],
)
def test_a_precondition_that_reports_ha_resources_is_refused_before_any_shutdown(tmp_path, pre):
    rc, out = run_play(
        tmp_path,
        {"_pre": pre},
        [find_task("Refuse when the migrate precondition reports the VM as HA-managed")],
    )
    assert rc != 0 and "Remove it from HA first" in out, out


@needs_ansible
def test_a_precondition_without_ha_resources_passes_the_ha_check(tmp_path):
    rc, out = run_play(
        tmp_path,
        {"_pre": PRE_CLEAN},
        [find_task("Refuse when the migrate precondition reports the VM as HA-managed"), _sentinel()],
    )
    assert rc == 0 and "WRITE REACHED" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "pre_data, ok, named",
    [
        ({"local_resources": ["usb0"], "local_disks": []}, False, "usb0"),
        (
            {"local_resources": [], "local_disks": [{"volid": "local:iso/tools.iso", "cdrom": True, "size": 1}]},
            False,
            "local:iso/tools.iso",
        ),
        ({"local_resources": [], "local_disks": [{"volid": "local-lvm:vm-225-cloudinit", "cdrom": True}]}, True, None),
        (
            {"local_resources": [], "local_disks": [{"volid": "local-lvm:vm-225-disk-0", "cdrom": False, "size": 1}]},
            True,
            None,
        ),
        ({}, True, None),
    ],
    ids=["local-device", "non-cloudinit-cdrom", "cloudinit-drive-is-carried-by-the-move", "data-disk", "nothing"],
)
def test_a_local_device_or_a_non_cloud_init_cd_drive_is_refused_before_shutdown(tmp_path, pre_data, ok, named):
    tasks = [
        find_task("Work out what on the source blocks an offline move"),
        find_task("Refuse a move that carries a local device or a CD drive other than cloud-init"),
        _sentinel(),
    ]
    rc, out = run_play(tmp_path, {"_pre": {"json": {"data": {"allowed_nodes": ["apollo"], **pre_data}}}}, tasks)
    assert (rc == 0) is ok, out
    if ok:
        assert "WRITE REACHED" in out, out
    else:
        assert named in out and "Nothing was shut down or moved" in out, out
        assert "shut it down cleanly and re-run if those are offline-movable" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "cpu, live",
    [
        ("", ""),
        ("x86-64-v3", "x86-64-v3"),
        ("cputype=host,flags=+aes", "host"),
        ("x86-64-v2-AES,flags=+aes;-md-clear", "x86-64-v2-AES"),
        ("flags=+aes,cputype=x86-64-v3", "x86-64-v3"),
    ],
)
def test_the_configured_cpu_model_is_parsed_the_way_resize_parses_it(tmp_path, cpu, live):
    tasks = [
        find_task("Split the configured CPU property string"),
        find_task("Work out the CPU model the guest is configured with"),
        _echo("_live_cpu"),
    ]
    rc, out = run_play(tmp_path, {"_cfg": {"json": {"data": {"cpu": cpu}}}}, tasks)
    assert rc == 0, out
    assert _result(out) == live, out


@needs_ansible
@pytest.mark.parametrize(
    "live_cpu, declared, include",
    [
        ("x86-64-v3", "", True),
        ("host", "", True),
        ("x86-64-v3", "x86-64-v3", False),
        ("", "", False),
    ],
)
def test_the_live_model_is_checked_only_when_it_is_set_and_differs_from_the_declared_one(
    tmp_path, live_cpu, declared, include
):
    # The playbook's own gating expression, run as written. The node check itself (a status read on
    # the destination) is assert-node-cpu-model.yml's and needs a live node, so it is pinned by the
    # structural test above rather than run here.
    when = find_task("Refuse a live CPU model the destination node cannot provide")["when"]
    rc, out = run_play(
        tmp_path,
        {"_live_cpu": live_cpu, "_cpu": declared},
        [{"ansible.builtin.debug": {"msg": "INCLUDE"}, "when": when}],
    )
    assert rc == 0, out
    assert ("INCLUDE" in out) is include, out


@needs_ansible
@pytest.mark.parametrize("value", ["", "x86-64-v3", "x86-64-v2-AES", "host", "custom-lab_1.0"])
def test_a_bare_cpu_model_name_passes_the_format_check(tmp_path, value):
    rc, out = run_play(tmp_path, {"_cpu": value}, [find_task("Refuse a vm_cpu that is not a bare model name")])
    assert rc == 0, out


@needs_ansible
@pytest.mark.parametrize("value", ["x86-64-v3,flags=+aes", "host,hidden=1", "x86=3", "x86 64", "-x86", "x86-64-v3;x"])
def test_a_cpu_value_that_could_carry_extra_keys_is_refused(tmp_path, value):
    rc, out = run_play(tmp_path, {"_cpu": value}, [find_task("Refuse a vm_cpu that is not a bare model name")])
    assert rc != 0 and "Nothing was moved" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "vmid, name, node, storage, ok",
    [
        ("225", "plane", "apollo", "local-lvm", True),
        ("", "plane", "apollo", "local-lvm", False),
        ("225", "", "apollo", "local-lvm", False),
        ("225", "plane", "", "local-lvm", False),
        ("225", "plane", "apollo", "", False),
    ],
)
def test_a_declaration_missing_any_identity_or_destination_field_is_refused(tmp_path, vmid, name, node, storage, ok):
    rc, out = run_play(
        tmp_path,
        {"_vmid": vmid, "_name": name, "_dest_node": node, "_storage": storage},
        [find_task("Require a complete declaration (vm_vmid, vm_name, vm_node, vm_disk_storage)")],
    )
    assert (rc == 0) is ok, out
    if not ok:
        assert "lacks vm_vmid, vm_name, vm_node or vm_disk_storage" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "group, target_host, decl_host, ok",
    [
        (["plane-1"], "", "plane-1", True),
        (["plane-1", "plane-2"], "", "plane-1", False),
        (["plane-1", "plane-2"], "plane-2", "plane-2", True),
        (["plane-1", "plane-2"], "other-svc", "other-svc", False),
    ],
)
def test_target_host_must_name_one_host_of_the_service_when_it_has_several(tmp_path, group, target_host, decl_host, ok):
    rc, out = run_play(
        tmp_path,
        {"_group_hosts": group, "target_host": target_host, "_decl_host": decl_host},
        [find_task("Require an explicit target_host when the service declares more than one")],
    )
    assert (rc == 0) is ok, out
    if not ok:
        assert "pass -e target_host=<one of those names>" in out, out


@needs_ansible
@pytest.mark.parametrize("exitstatus, ok", [("OK", True), ("migration aborted", False)])
def test_the_move_fails_unless_the_migrate_task_reports_ok(tmp_path, exitstatus, ok):
    task = {"json": {"data": {"status": "stopped", "exitstatus": exitstatus}}}
    rc, out = run_play(tmp_path, {"_migrate_task": task}, [find_task("Verify the migrate task succeeded")])
    assert (rc == 0) is ok, out
    if not ok:
        assert "Migrate to apollo failed: task exit status migration aborted" in out, out


@needs_ansible
@pytest.mark.parametrize(
    "name, node, ok",
    [
        ("plane", "apollo", True),
        ("other", "apollo", False),
        ("plane", "ariel", False),
    ],
)
def test_the_identity_is_rechecked_on_the_declared_node_after_the_move(tmp_path, name, node, ok):
    placed = {"json": {"data": [{"vmid": 225, "name": name, "node": node}]}}
    rc, out = run_play(tmp_path, {"_placed": placed}, [find_task("Re-check the VM's identity after the move")])
    assert (rc == 0) is ok, out
    if not ok:
        assert "after the move" in out, out


# The rescue's decision, as the playbook's own tasks.
RESCUE_DECIDE = (
    "Recovery: work out where the VM is",
    "Recovery: read its node and lock",
    "Recovery: take the guest's state from that read",
    "Recovery: record whether this run delivered a shutdown request",
    "Recovery: decide whether a start is safe",
)


def _rec(node="ariel", **fields):
    return {"json": {"data": [{**PLANE, "node": node, **fields}]}}


@needs_ansible
@pytest.mark.parametrize(
    "live, cur, was_running, expect",
    [
        (_rec("ariel", status="stopped"), {"json": {"data": {"status": "stopped"}}}, True, True),
        (_rec("apollo", status="stopped"), {"json": {"data": {"status": "stopped"}}}, True, True),
        (_rec("ariel", status="running"), {"json": {"data": {"status": "running"}}}, True, False),
        (_rec("ariel", status="stopped"), {"json": {"data": {"status": "running"}}}, True, False),
        (_rec("ariel", status="stopped"), {}, True, False),
        (_rec("ariel", status="stopped"), {"json": {"data": {"status": "stopped"}}}, False, False),
        (_rec("pluto", status="stopped"), {"json": {"data": {"status": "stopped"}}}, True, False),
        (_rec("ariel", status="stopped", lock="migrate"), {"json": {"data": {"status": "stopped"}}}, True, False),
        (_rec("ariel", status="stopped", name="other"), {"json": {"data": {"status": "stopped"}}}, True, False),
        ({}, {"json": {"data": {"status": "stopped"}}}, True, False),
    ],
    ids=[
        "started-back-on-source",
        "started-back-on-destination",
        "still-running",
        "status-read-says-running",
        "status-unreadable",
        "not-running-before",
        "other-node",
        "locked",
        "name-changed",
        "record-unreadable",
    ],
)
def test_the_rescue_starts_a_guest_only_when_it_was_running_and_is_stopped_on_a_node_this_run_owns(
    tmp_path, live, cur, was_running, expect
):
    tasks = [find_task(n) for n in RESCUE_DECIDE] + [_echo("_rescue_start_ok | bool")]
    rc, out = run_play(tmp_path, {"_rescue_live": live, "_rescue_cur": cur, "_was_running": was_running}, tasks)
    assert rc == 0, out
    assert _result(out) == str(expect), out


@needs_ansible
@pytest.mark.parametrize(
    "start_ok, start, wait_state, was_running, node, status, locked, shutdown, text",
    [
        (
            True,
            {},
            "running",
            True,
            "ariel",
            "stopped",
            False,
            False,
            "this run started it there again and it is running. The move did not happen.",
        ),
        (
            True,
            {},
            "running",
            True,
            "apollo",
            "stopped",
            False,
            False,
            "The move itself completed; only the start after it had failed.",
        ),
        (
            True,
            {"failed": True, "msg": "boom"},
            "stopped",
            True,
            "ariel",
            "stopped",
            False,
            False,
            "Starting it on ariel FAILED (boom): start it by hand.",
        ),
        (
            True,
            {},
            "stopped",
            True,
            "ariel",
            "stopped",
            False,
            False,
            "reports 'stopped' and is not running yet: check it by hand.",
        ),
        (
            False,
            {"skipped": True},
            "not read",
            False,
            "ariel",
            "stopped",
            False,
            False,
            "It was not running before this run, so nothing was started.",
        ),
        (
            False,
            {"skipped": True},
            "not read",
            True,
            "pluto",
            "running",
            False,
            False,
            "It is on pluto, neither ariel nor apollo: nothing was started.",
        ),
        (
            False,
            {"skipped": True},
            "not read",
            True,
            "ariel",
            "running",
            False,
            True,
            "A shutdown request was delivered and may still be acted on by the guest; check its state on ariel.",
        ),
        (
            False,
            {"skipped": True},
            "not read",
            True,
            "ariel",
            "running",
            False,
            False,
            "It is running, not stopped, so no start was issued.",
        ),
        (
            False,
            {"skipped": True},
            "not read",
            True,
            "ariel",
            "stopped",
            True,
            False,
            "It is still locked, so no start was issued.",
        ),
    ],
    ids=[
        "started-running-source",
        "started-running-destination",
        "start-failed",
        "start-not-running",
        "not-running-before",
        "other-node",
        "shutdown-may-still-act",
        "running-no-shutdown",
        "locked",
    ],
)
def test_the_failure_note_says_where_the_guest_is_and_what_was_done(
    tmp_path, start_ok, start, wait_state, was_running, node, status, locked, shutdown, text
):
    tasks = [find_task("Recovery: say what was done and what is left to check"), _echo("_start_note")]
    rc, out = run_play(
        tmp_path,
        {
            "_rescue_start_ok": start_ok,
            "_rescue_start": start,
            "_rescue_wait_state": wait_state,
            "_was_running": was_running,
            "_rescue_node": node,
            "_rescue_status": status,
            "_rescue_locked": locked,
            "_shutdown_sent": shutdown,
            "_start_sent": False,
            "_from_node": "ariel",
            "_dest_node": "apollo",
        },
        tasks,
    )
    assert rc == 0, out
    assert text in out, out


@needs_ansible
def test_the_dry_run_reports_the_plan_and_changes_nothing(tmp_path):
    tasks = [find_task("Dry run: report the planned move"), find_task("Dry run: stop this host"), _sentinel()]
    rc, out = run_play(
        tmp_path,
        {
            "_name": "plane",
            "_vmid": "225",
            "_from_node": "ariel",
            "_dest_node": "apollo",
            "_storage": "local-lvm",
            "_was_running": True,
            "_start_now": True,
        },
        tasks,
        extra=["--check"],
    )
    assert rc == 0, out
    assert "would be shut down, moved offline to apollo (disk storage local-lvm), then started on apollo" in out
    assert "Disks Proxmox will copy: none." in out
    assert "Nothing was changed." in out
    assert "WRITE REACHED" not in out


@needs_ansible
@pytest.mark.parametrize(
    "was_running, start_after, start_now",
    [
        (True, True, True),
        (False, True, True),
        (True, False, True),
        (False, False, False),
    ],
)
def test_a_start_after_the_move_is_due_when_it_was_running_or_start_after_is_set(
    tmp_path, was_running, start_after, start_now
):
    tasks = [
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        _echo("_start_now | bool"),
    ]
    rc, out = run_play(
        tmp_path,
        {"_was_running": was_running, "_start_after": start_after, "_already_there": False, "_dest_state": "unknown"},
        tasks,
    )
    assert rc == 0, out
    assert _result(out) == str(start_now), out


PVE_PAUSED = {"failed": True, "status": 500, "json": {"data": None, "message": "VM is paused - cannot shutdown"}}
PVE_FORBIDDEN = {"failed": True, "status": 403, "json": {"data": None, "message": "Permission check failed"}}


@needs_ansible
@pytest.mark.parametrize(
    "shutdown, expect",
    [
        ({"changed": True, "json": {"data": "UPID:ariel:0001:shutdown"}}, True),
        ({"skipped": True}, False),
        (PVE_PAUSED, False),
        (PVE_FORBIDDEN, False),
        ({"failed": True, "msg": "refused"}, False),
        # Each guard on its own: a succeeded answer with no task id, and a failed answer that names one.
        ({"changed": True, "json": {"data": None}}, False),
        ({"failed": True, "json": {"data": "UPID:ariel:0003:shutdown"}}, False),
        (None, False),
    ],
    ids=[
        "accepted-upid",
        "skipped",
        "pve-500-paused",
        "pve-403",
        "failed-no-body",
        "succeeded-without-upid",
        "failed-with-upid",
        "not-run",
    ],
)
def test_a_shutdown_counts_as_sent_only_when_the_request_was_accepted(tmp_path, shutdown, expect):
    tasks = [
        find_task("Recovery: record whether this run delivered a shutdown request"),
        _echo("_shutdown_sent | bool"),
    ]
    play_vars = {} if shutdown is None else {"_shutdown": shutdown}
    rc, out = run_play(tmp_path, play_vars, tasks)
    assert rc == 0, out
    assert _result(out) == str(expect), out


@needs_ansible
@pytest.mark.parametrize(
    "start, status, locked, text",
    [
        (
            {"json": {"data": "UPID:apollo:0002:start"}, "changed": True},
            "running",
            False,
            "The start after the move was sent to apollo and the guest reports running.",
        ),
        (
            {"json": {"data": "UPID:apollo:0002:start"}, "changed": True},
            "stopped",
            True,
            "The start after the move was sent to apollo, but the guest is not confirmed running "
            "(it reports 'stopped')",
        ),
        (PVE_PAUSED, "stopped", False, "Nothing was started."),
    ],
    ids=["start-sent-running", "start-sent-not-confirmed", "start-refused"],
)
def test_a_start_the_move_sent_is_reported_as_sent_not_as_nothing_started(tmp_path, start, status, locked, text):
    tasks = [
        find_task("Recovery: record whether this run's start after the move was accepted"),
        find_task("Recovery: say what was done and what is left to check"),
        _echo("_start_note"),
    ]
    rc, out = run_play(
        tmp_path,
        {
            "_start": start,
            "_rescue_start_ok": False,
            "_rescue_start": {"skipped": True},
            "_rescue_wait_state": "not read",
            "_was_running": True,
            "_rescue_node": "apollo",
            "_rescue_status": status,
            "_rescue_locked": locked,
            "_shutdown_sent": False,
            "_start_sent": False,
            "_from_node": "ariel",
            "_dest_node": "apollo",
        },
        tasks,
    )
    assert rc == 0, out
    assert text in out, out


@needs_ansible
def test_a_shutdown_note_names_the_source_node_only(tmp_path):
    # N2: a delivered shutdown is named as possibly still acting only where the guest is on its source.
    tasks = [find_task("Recovery: say what was done and what is left to check"), _echo("_start_note")]
    rc, out = run_play(
        tmp_path,
        {
            "_rescue_start_ok": False,
            "_rescue_start": {"skipped": True},
            "_rescue_wait_state": "not read",
            "_was_running": True,
            "_rescue_node": "apollo",
            "_rescue_status": "running",
            "_rescue_locked": False,
            "_shutdown_sent": True,
            "_start_sent": False,
            "_from_node": "ariel",
            "_dest_node": "apollo",
        },
        tasks,
    )
    assert rc == 0, out
    assert "may still be acted on" not in out, out
    assert "It is running, not stopped, so no start was issued." in out, out


@needs_ansible
@pytest.mark.parametrize(
    "was_running, start_now, text",
    [
        (True, True, "It was running, so it was shut down for the move and started again on apollo."),
        (False, True, "It was stopped and was started on apollo (start_after is true)."),
        (False, False, "It was stopped before the move and stays stopped (start_after is false)."),
    ],
)
def test_the_report_says_what_became_of_the_guest(tmp_path, was_running, start_now, text):
    rc, out = run_play(
        tmp_path, {"_was_running": was_running, "_start_now": start_now, "_cpu": "x86-64-v3"}, [find_task("Report")]
    )
    assert rc == 0, out
    assert text in out, out
    assert "Run Resize VM to converge vm_cpu (declared: x86-64-v3)" in out


@needs_ansible
def test_the_playbook_passes_ansible_syntax_check():
    proc = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "--syntax-check", str(PLAYBOOK)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={"ANSIBLE_NOCOLOR": "1", "PATH": os.environ["PATH"]},
        stdin=subprocess.DEVNULL,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# The identity guard: refused when a forged value reaches it, passed when nothing is forged.
FORGED_IDENTITY = [
    pytest.param(f.values[0], id=f"{name}-{f.id}")
    for name, honest, forged in (
        ("vm_vmid", "225", "999"),
        ("vm_name", "plane", "other"),
        ("vm_node", "apollo", "ariel"),
        ("vm_disk_storage", "local-lvm", "local"),
        ("vm_cpu", "x86-64-v3", "host"),
    )
    for f in forgeries.templated_forgeries(name, honest, forged)
]


@needs_ansible
def test_the_identity_guard_passes_a_run_that_declares_its_own_identity(tmp_path):
    rc, out = run_play(
        tmp_path, {}, [find_task("Refuse a launch that overrides the declared identity")], filter_path=True
    )
    assert rc == 0, out


@needs_ansible
@pytest.mark.parametrize("forge", FORGED_IDENTITY)
def test_a_forged_declared_identity_value_is_refused(tmp_path, forge):
    rc, out = run_play(
        tmp_path,
        {},
        [find_task("Refuse a launch that overrides the declared identity")],
        extra=["-e", forge(tmp_path)],
        filter_path=True,
    )
    assert rc != 0 and "set as an extra var" in out, out


# ── the offline move's shape, pinned in the playbook's own text ──────────────────────────────────


def test_the_already_there_guard_and_start_are_structurally_gated_on_converge():
    guard = find_task("Refresh reserved-target guard before starting the guest on the declared node")
    start = find_task(WRITE_NAMES[0])
    assert "_converge | bool" in guard["when"]
    assert "_converge | bool" in start["when"]
    assert (
        start["ansible.builtin.uri"]["url"]
        == "{{ _pve_host }}/api2/json/nodes/{{ _dest_node }}/qemu/{{ _vmid }}/status/start"
    )
    wait = find_task("Wait for the guest to be running on the declared node")
    assert wait["retries"] == "{{ _start_wait_retries }}"


# ── the drives a move would leave behind, and the move of a running guest ────────────────────────

LEFT_BEHIND = (
    "Work out which of the guest's drives the move would leave behind",
    "Refuse a move that leaves one of the guest's drives behind",
)
# The answers a real cluster gave on 2026-12-27, reduced to the fields read here: a guest whose disk and
# cloud-init drive are on a node-local storage marked shared, and one on an LVM storage that is not.
MARKED_SHARED = {
    "scsihw": "virtio-scsi-pci",
    "scsi0": "local:212/vm-212-disk-0.qcow2,size=40G",
    "ide0": "local:212/vm-212-cloudinit.qcow2,media=cdrom,size=4M",
    "ide2": "ISOs:iso/installer.iso,media=cdrom,size=3G",
}
NODE_LOCAL = {
    "scsihw": "virtio-scsi-pci",
    "scsi0": "vm-lvms:vm-210-disk-0,size=40G",
    "ide2": "vm-lvms:vm-210-cloudinit,media=cdrom,size=4M",
    "sata1": "none,media=cdrom",
}


@needs_ansible
@pytest.mark.parametrize(
    "config, listed, left",
    [
        (MARKED_SHARED, [], ["local:212/vm-212-cloudinit.qcow2", "local:212/vm-212-disk-0.qcow2"]),
        (NODE_LOCAL, ["vm-lvms:vm-210-disk-0", "vm-lvms:vm-210-cloudinit"], []),
        (NODE_LOCAL, ["vm-lvms:vm-210-disk-0"], ["vm-lvms:vm-210-cloudinit"]),
        ({"virtio1": "file=big:vm-1-disk-1,size=1G"}, [], ["big:vm-1-disk-1"]),
        ({"unused0": "big:vm-1-disk-2"}, [], ["big:vm-1-disk-2"]),
        ({"efidisk0": "big:vm-1-efi,size=4M", "tpmstate0": "big:vm-1-tpm"}, ["big:vm-1-efi"], ["big:vm-1-tpm"]),
    ],
    ids=["marked-shared", "all-listed", "cloud-init-not-listed", "file-key", "unused-disk", "efi-listed-tpm-not"],
)
def test_a_drive_proxmox_does_not_list_for_the_copy_refuses_the_move(tmp_path, config, listed, left):
    pre = {"json": {"data": {"allowed_nodes": ["apollo"], "local_disks": [{"volid": v} for v in listed]}}}
    tasks = [*(find_task(n) for n in LEFT_BEHIND), _sentinel()]
    rc, out = run_play(tmp_path, {"_cfg": {"json": {"data": config}}, "_pre": pre}, tasks)
    assert (rc == 0) is (not left), out
    assert ("WRITE REACHED" in out) is (not left), out
    if left:
        assert f"leave {', '.join(left)} on ariel" in out, out
        assert "ISOs:iso" not in out, "a CD image is not the guest's disk"


@needs_ansible
def test_the_proxmox_login_is_read_from_the_store_once(tmp_path):
    # The play var holds a lookup, which every use runs again. The counter file has one line per run of it.
    counter = tmp_path / "reads"
    stored = tmp_path / "login.json"
    stored.write_text(json.dumps({"url": "https://pve", "api_token": "t"}))
    login = f"{{{{ lookup('pipe', 'echo read >> {counter}; cat {stored}') | from_json }}}}"
    tasks = [find_task("Read the Proxmox login once"), _echo("_pve_host ~ _pve_secret"), _echo("_pve_host", "AGAIN=")]
    rc, out = run_play(
        tmp_path,
        {"_pve_data": login, "_pve_host": PLAY_VARS["_pve_host"], "_pve_secret": PLAY_VARS["_pve_secret"]},
        tasks,
    )
    assert rc == 0, out
    assert _result(out) == "https://pvet", out
    assert counter.read_text().splitlines() == ["read"]
    names = [t.get("name") for t in _flat()]
    assert names.index("Read the Proxmox login once") < names.index("Refuse a cleartext Proxmox endpoint")
    assert find_task("Read the Proxmox login once")["no_log"] is True


MOVE_MODE_TEXT = PLAY_VARS["_move_mode_text"]
MOVE_MODE_TASKS = (
    "Refuse a move_mode that is not stopped or running",
    "Read move_mode, now that it has been validated",
)


@needs_ansible
@pytest.mark.parametrize("value, running", [("running", True), (" Running ", True), ("stopped", False), ("", False)])
def test_move_mode_is_read_by_name_and_blank_means_stopped(tmp_path, value, running):
    tasks = [*(find_task(n) for n in MOVE_MODE_TASKS), _echo("_live_move | bool")]
    rc, out = run_play(tmp_path, {"move_mode": value, "_move_mode_text": MOVE_MODE_TEXT}, tasks)
    assert rc == 0, out
    assert _result(out) == str(running), out


@needs_ansible
@pytest.mark.parametrize("value", ["true", "online", "live", "runing"])
def test_any_other_move_mode_is_refused_by_name(tmp_path, value):
    tasks = [*(find_task(n) for n in MOVE_MODE_TASKS), _sentinel()]
    rc, out = run_play(tmp_path, {"move_mode": value, "_move_mode_text": MOVE_MODE_TEXT}, tasks)
    assert rc != 0 and "move_mode must be stopped or running" in out, out
    assert "WRITE REACHED" not in out


@needs_ansible
@pytest.mark.parametrize(
    "group, live_move, ok",
    [
        ("openbao_svc", False, False),
        ("semaphore_svc", False, False),
        ("openbao_svc", True, True),
        ("plane_svc", False, True),
    ],
)
def test_the_vm_this_run_depends_on_is_never_shut_down_for_a_move(tmp_path, group, live_move, ok):
    inventory = tmp_path / "hosts.yml"
    inventory.write_text(yaml.safe_dump({"all": {"children": {group: {"hosts": {"moved-1": {}}}}}}))
    rc, out = run_play(
        tmp_path,
        {"_decl_host": "moved-1", "_live_move": live_move, "_openbao_hosts": PLAY_VARS["_openbao_hosts"]},
        [find_task("Refuse to shut down the VM this run depends on"), _sentinel()],
        extra=["-i", str(inventory)],
    )
    assert (rc == 0) is ok, out
    if not ok:
        assert "Use move_mode running" in out and "WRITE REACHED" not in out, out


CURRENT = {"name": "current"}


@needs_ansible
@pytest.mark.parametrize(
    "running, snapshots, cpu, ok, named",
    [
        (1, [CURRENT], "x86-64-v2-AES", True, None),
        (1, [CURRENT], "", True, None),
        (0, [CURRENT], "x86-64-v2-AES", False, "running 0, snapshots none"),
        (1, [CURRENT, {"name": "before"}], "x86-64-v2-AES", False, "snapshots before"),
        (1, [CURRENT], "host", False, "CPU model host"),
    ],
    ids=["movable", "default-cpu", "stopped", "snapshot", "host-cpu"],
)
def test_a_guest_proxmox_cannot_move_while_it_runs_is_refused(tmp_path, running, snapshots, cpu, ok, named):
    play_vars = {
        "_live_move": True,
        "_live_cpu": cpu,
        "_pre": {"json": {"data": {"running": running}}},
        "_snaps": {"json": {"data": snapshots}},
    }
    task = find_task("Refuse to move this guest while it runs when Proxmox cannot do that")
    rc, out = run_play(tmp_path, play_vars, [task, _sentinel()])
    assert (rc == 0) is ok, out
    if named:
        assert named in out and "WRITE REACHED" not in out, out


@needs_ansible
def test_a_running_move_starts_nothing_and_says_so(tmp_path):
    tasks = [
        find_task("Work out whether a start is due on the declared node, and whether one is due after the move"),
        _echo("_start_now | bool"),
        find_task("Dry run: report the planned move"),
        find_task("Report"),
    ]
    pre = {"json": {"data": {"local_disks": [{"volid": "vm-lvms:vm-225-disk-0"}]}}}
    rc, out = run_play(
        tmp_path,
        {"_live_move": True, "_already_there": False, "_dest_state": "unknown", "_pre": pre},
        tasks,
        extra=["--check"],
    )
    assert rc == 0, out
    assert _result(out) == "False", out
    assert "would be moved while it runs to apollo (disk storage local-lvm)." in out, out
    assert "Disks Proxmox will copy: vm-lvms:vm-225-disk-0." in out, out
    assert "It kept running during the move and runs on apollo now." in out, out


@needs_ansible
def test_the_wait_before_the_move_ends_on_the_state_the_mode_needs(tmp_path):
    until = find_task("Wait for the guest to stop and the VM to unlock")["until"]
    cases = [
        ({"status": "stopped"}, False, True),
        ({"status": "running"}, False, False),
        ({"status": "running"}, True, True),
        ({"status": "running", "lock": "backup"}, True, False),
    ]
    seen = _results(
        tmp_path, f"({until}) | bool", [{"_cur": {"json": {"data": s}}, "_live_move": live} for s, live, _ in cases]
    )
    assert seen == [str(done) for *_, done in cases]


@needs_ansible
def test_the_run_ends_only_when_the_guest_really_runs_on_the_declared_node(tmp_path):
    wait = find_task("Wait for the guest to be running on its declared node after the move")
    assert "(_start_now | bool) or (_live_move | bool)" in wait["when"]
    cases = [
        ({"status": "running", "qmpstatus": "running"}, True),
        ({"status": "running", "qmpstatus": "paused"}, False),
        ({"status": "stopped", "qmpstatus": "stopped"}, False),
    ]
    seen = _results(tmp_path, f"({wait['until']}) | bool", [{"_start_wait": {"json": {"data": s}}} for s, _ in cases])
    assert seen == [str(done) for _, done in cases]


@needs_ansible
@pytest.mark.parametrize("guard_fails", [True, False])
def test_a_guard_that_fails_in_the_rescue_starts_nothing_and_the_first_failure_is_still_reported(tmp_path, guard_fails):
    # The rescue as it is, with its requests answered from play vars, its guard replaced and its start announced.
    def offline(task):
        if "block" in task:
            return {**task, "block": [offline(t) for t in task["block"]]}
        if _is_guard(task):
            guard = {"fail": {"msg": "OpenBao did not answer"}} if guard_fails else {"meta": "noop"}
            return {"name": task["name"], **guard}
        if _is_write(task):
            return {"name": task["name"], "debug": {"msg": "WRITE REACHED"}, "when": task["when"]}
        return None if "ansible.builtin.uri" in task else task

    rescue = next(t["rescue"] for t in _flat() if t.get("name", "").startswith("Move the VM: shut down"))
    assert next(t for t in rescue if t["name"] == "Recovery: guard the start")["when"] == "_rescue_start_ok | bool"
    # The second case also hides the first failure: what a no_log task said must not reach the report.
    hidden = not guard_fails
    broken = {"name": "Migrate the VM to the declared node", "fail": {"msg": "the node went away"}, "no_log": hidden}
    stopped = {"json": {"data": {"status": "stopped"}}}
    rc, out = run_play(
        tmp_path,
        {
            "_failure_text": PLAY_VARS["_failure_text"],
            "_rescue_live": _rec(status="stopped"),
            "_rescue_cur": stopped,
            "_rescue_start": {},
            "_rescue_wait": stopped,
        },
        [{"block": [broken], "rescue": [t for t in map(offline, rescue) if t]}],
    )
    said = " ".join(out.split())
    assert rc != 0, out
    why = "(details hidden: the task is no_log)" if hidden else "the node went away"
    assert f"failed at 'Migrate the VM to the declared node': {why}." in said, out
    assert ("the node went away" in out) is not hidden, out
    assert ("WRITE REACHED" in out) is not guard_fails, out
    assert ("start vmid 225 on ariel in the Proxmox page" in said) is guard_fails, out
    assert ("nothing was started: OpenBao did not answer" in said) is guard_fails, out
