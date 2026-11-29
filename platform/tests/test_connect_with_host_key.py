"""Issuance and renewal connect a certificates-only host with its own key (AC-1042).

tasks/connect-with-host-key.yml reads the key a host's inventory names from OpenBao, writes it
to a runner-local file and points that host's connection at it; the two playbooks include it
first in the block that holds every consumer task and wipe the file in that block's `always:`.
The key is set by set_fact on the host, never in `vars:`, so tasks delegated to the CA or the
runner keep their own host's credentials (openspec production-internal-ca design decision (c)).
These tests pin that wiring statically.
"""

from pathlib import Path

import playbook_yaml
import pytest

REPO = Path(__file__).resolve().parents[2]
PLAYBOOKS = REPO / "platform/playbooks"
SHARED = PLAYBOOKS / "tasks/connect-with-host-key.yml"
CONSUMER_PLAYS = {
    PLAYBOOKS / "issue-internal-leaf.yml": "Issue or remove a declared internal leaf",
    PLAYBOOKS / "renew-internal-certs.yml": "Renew each consumer host's leaves, reload once, prove them in use",
}
INCLUDE = ("ansible.builtin.include_tasks", "include_tasks")
KEY_VARS = ("ansible_ssh_private_key_file", "ansible_ssh_extra_args")


def _include_ref(task: dict):
    for key in INCLUDE:
        ref = task.get(key)
        if ref is not None:
            return ref.get("file") if isinstance(ref, dict) else ref
    return None


def _always_tagged(task: dict) -> bool:
    ref = next(task[k] for k in INCLUDE if k in task)
    return "always" in task.get("tags", []) and isinstance(ref, dict) and "always" in ref.get("apply", {}).get("tags", [])


def _consumer_block(path: Path) -> dict:
    play = next(p for p in playbook_yaml.load(path) if p.get("name") == CONSUMER_PLAYS[path])
    assert len(play["tasks"]) == 1, f"{path.name}: every consumer task must sit in the one block"
    assert "block" in play["tasks"][0], f"{path.name}: the consumer play's task is not a block"
    return play["tasks"][0]


@pytest.mark.parametrize("path", list(CONSUMER_PLAYS), ids=lambda p: p.name)
def test_the_consumer_block_connects_first_and_wipes_the_key_always(path):
    block = _consumer_block(path)
    # No tags on the block itself: they would be inherited and change what --tags verify runs.
    assert "tags" not in block
    first = block["block"][0]
    assert _include_ref(first) == "tasks/connect-with-host-key.yml"
    assert _always_tagged(first), "the connect include must run under --tags verify too"
    wipes = [t for t in block.get("always", []) if _include_ref(t) == "tasks/remove-ssh-key.yml"]
    assert len(wipes) == 1, f"{path.name}: the block's always: must include tasks/remove-ssh-key.yml"
    assert wipes[0].get("vars", {}).get("ssh_key_result_var") == "_chk_ssh"
    assert _always_tagged(wipes[0]), "the wipe include must run under --tags verify too"


def _vars_scopes(node):
    """Every play, block and task `vars:` mapping under a parsed playbook or task file."""
    if isinstance(node, list):
        for item in node:
            yield from _vars_scopes(item)
    elif isinstance(node, dict):
        if isinstance(node.get("vars"), dict):
            yield node["vars"]
        for key in playbook_yaml.TASK_LISTS:
            yield from _vars_scopes(node.get(key))


@pytest.mark.parametrize("path", [*CONSUMER_PLAYS, SHARED], ids=lambda p: p.name)
def test_the_connection_key_is_never_set_in_vars(path):
    # A vars: expression is templated for the delegated host too, handing it this host's key.
    for scope in _vars_scopes(playbook_yaml.load(path)):
        assert not set(KEY_VARS) & set(scope), f"{path.name}: {sorted(set(KEY_VARS) & set(scope))} in vars:"


def _setters(path: Path) -> list[dict]:
    return [t for t in playbook_yaml.tasks(playbook_yaml.load(path))
            for m in playbook_yaml.SET_FACT if isinstance(t.get(m), dict) and set(KEY_VARS) & set(t[m])]


def test_only_the_shared_task_sets_the_connection_key():
    for path in CONSUMER_PLAYS:
        assert _setters(path) == [], path.name
    setters = _setters(SHARED)
    assert len(setters) == 1
    facts = next(setters[0][m] for m in playbook_yaml.SET_FACT if m in setters[0])
    assert facts == {"ansible_ssh_private_key_file": "{{ _chk_ssh.key }}", "ansible_ssh_extra_args": "-o IdentitiesOnly=yes"}


def _task(name: str) -> dict:
    return next(t for t in playbook_yaml.tasks(playbook_yaml.load(SHARED)) if t.get("name") == name)


def test_the_key_read_is_hidden_and_runs_in_check_mode():
    read = _task("Read the host's connection key from the secret store")
    assert read.get("no_log") is True
    assert "hashi_vault" in read["ansible.builtin.set_fact"]["_chk_key_material"]
    # A dry run connects too, so the read must not be skipped under --check.
    assert "ansible_check_mode" not in str(read.get("when", ""))
    outer = _task("Connect with the host's own key")
    assert outer["when"] == "connection_ssh_key is defined"
    cleared = _task("Drop the key material from the host's facts")
    assert cleared.get("no_log") is True and cleared["ansible.builtin.set_fact"] == {"_chk_key_material": ""}


def test_the_extra_var_refusal_runs_for_every_host():
    refuse = _task("Refuse connection_ssh_key set as an extra var")
    assert "when" not in refuse
    assert refuse["ansible.builtin.assert"]["that"] == "'connection_ssh_key' not in ('' | extra_var_names)"
    # First, before anything reads the name.
    assert playbook_yaml.load(SHARED)[0]["name"] == refuse["name"]


def test_the_key_name_and_the_key_are_required():
    name = _task("Require a plain key name")
    assert "connection_ssh_key is match('^[A-Za-z0-9][A-Za-z0-9._-]*$')" in name["ansible.builtin.assert"]["that"]
    found = _task("Require the host's connection key")
    assert found["ansible.builtin.assert"]["that"] == "(_chk_key_len | int) > 0"
    # The message names the path pattern, never a value.
    assert "{{" not in found["ansible.builtin.assert"]["fail_msg"]
