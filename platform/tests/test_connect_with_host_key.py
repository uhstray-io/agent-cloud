"""Issuance and renewal connect a certificates-only host with its own key (AC-1042).

tasks/connect-with-host-key.yml reads the key a host's inventory names from OpenBao, writes it
to a runner-local file and points that host's connection at it; the two playbooks include it
first in the block that holds every consumer task and wipe the file in that block's `always:`.
The key is set by set_fact on the host, never in `vars:`, so tasks delegated to the CA or the
runner keep their own host's credentials (openspec production-internal-ca design decision (c)).
The static tests pin that wiring; the behavioural tests below run the real playbooks over a fake
ssh that logs every connection's arguments and then runs the command here (LESSONS L-021: a
local-connection stub proves the Jinja, not the connection arguments).
"""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import forgeries
import harness_sandbox
import playbook_yaml
import pytest
import yaml
from ssh_harness import _fake_store, _stub, ssh_host, ssh_lines
from test_issue_internal_leaf_playbook import _ca_engine, _placed
from test_renew_internal_certs import DUE, World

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
    return ("always" in task.get("tags", []) and isinstance(ref, dict)
            and "always" in ref.get("apply", {}).get("tags", []))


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
    assert facts == {"ansible_ssh_private_key_file": "{{ _chk_ssh.key }}",
                     "ansible_ssh_extra_args": "-o IdentitiesOnly=yes"}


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


# ── Behavioural: the real playbooks over a logging fake ssh (AC-1042) ──────────────────────────

ISSUE = PLAYBOOKS / "issue-internal-leaf.yml"
NODE, CA = "node.invalid", "ca.invalid"
KEY_PATH = "secret/data/services/ssh/node-key"
KEY_MATERIAL = "SYNTHETIC-CONNECTION-KEY-MATERIAL"
SITE = {"dns_site": "dc1", "dns_zone": "example.internal", "openbao_addr": "https://bao.example.test"}
STORE = {KEY_PATH: {"private_key": KEY_MATERIAL},
         "secret/data/services/step-ca": {"issuer_client_password": "synthetic-issuer-client-pw"}}
REFUSAL_MESSAGE = "Refusing to run: connection_ssh_key set as an extra var"


@pytest.fixture
def scratch():
    """The run's TMPDIR, where the key is materialised. Short and outside tmp_path: Ansible's
    controller puts a Unix socket under TMPDIR, and a pytest tmp_path is past the length limit."""
    path = Path(tempfile.mkdtemp(prefix="chk", dir=harness_sandbox.temp_root()))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _leaf(tmp: Path) -> dict:
    return {"name": "probe", "host": "node", "dir": str(tmp / "leaf"), "profile": "client",
            "sans": ["probe.gateway.dc1.example.internal"]}


def _issue(tmp: Path, scratch: Path, *args, ca_key: bool = True, engine: Path | None = None,
           extra: dict | None = None) -> subprocess.CompletedProcess:
    """The real issue-internal-leaf.yml with node and CA both on the fake ssh. With `ca_key` the CA's
    key is the command line's --private-key and the CA host names ca-acct (fact 7, case i); without,
    the CA host has neither (case ii)."""
    node = ssh_host(tmp, NODE, ansible_user="node-acct", connection_ssh_key="node-key")
    ca_user = {"ansible_user": "ca-acct"} if ca_key else {}
    ca = ssh_host(tmp, CA, container_engine=str(engine or _stub(tmp)), **ca_user)
    inv = {"all": {"vars": {**SITE, "internal_leaves": [_leaf(tmp)]},
                   "children": {"gw_svc": {"hosts": {"node": node}}, "step_ca_svc": {"hosts": {"ca": ca}}}}}
    (tmp / "inv.yml").write_text(yaml.safe_dump(inv))
    cmd = ["ansible-playbook", "-i", str(tmp / "inv.yml"), str(ISSUE), "-e", "target_service=gw_svc",
           "-e", json.dumps({"leaf_name": "probe", **(extra or {})}), *args]
    if ca_key:
        (tmp / "ca-key").write_text("synthetic CA key file, never read by the fake ssh\n")
        cmd += ["--private-key", str(tmp / "ca-key")]
    env = harness_sandbox.env_for(tmp)
    env.update(_fake_store(tmp, STORE), TMPDIR=str(scratch))
    return harness_sandbox.run(cmd, tmp, cwd=playbook_yaml.REPO, env=env)


def _key_of(lines: list[str]) -> str:
    keys = {line.split('IdentityFile="')[1].split('"')[0] for line in lines if 'IdentityFile="' in line}
    assert len(keys) == 1, lines
    return keys.pop()


def _assert_node_connects_with_its_key(tmp: Path, scratch: Path) -> str:
    """Every line to the node, the first included, carries one materialised key, node-acct and
    IdentitiesOnly. Returns the key path."""
    lines = ssh_lines(tmp / "ssh.log", NODE)
    assert lines, "the run never connected to the node"
    key = _key_of(lines)
    assert "/.sshkey_" in key and key.startswith(str(scratch.resolve())), key
    for line in lines:
        assert f'IdentityFile="{key}"' in line and 'User="node-acct"' in line and "-o IdentitiesOnly=yes" in line, line
    return key


def _assert_ca_keeps_its_own(tmp: Path, key: str, ca_key: bool) -> None:
    lines = ssh_lines(tmp / "ssh.log", CA)
    assert lines, "the delegated CA step never connected to the CA host"
    for line in lines:
        assert key not in line and ".sshkey_" not in line, line
        assert 'User="node-acct"' not in line and "IdentitiesOnly=yes" not in line, line
        if ca_key:
            assert f'IdentityFile="{tmp / "ca-key"}"' in line and 'User="ca-acct"' in line, line


def _assert_wiped(scratch: Path, key: str, out: str) -> None:
    assert not Path(key).exists() and not Path(key).parent.exists()
    assert list(scratch.glob(".sshkey_*")) == []
    assert KEY_MATERIAL not in out


@pytest.mark.parametrize("ca_key", [True, False], ids=["ca-key-on-command-line", "ca-without-key-or-user"])
def test_the_delegated_signing_step_keeps_the_ca_hosts_credentials(tmp_path, scratch, ca_key):
    r = _issue(tmp_path, scratch, ca_key=ca_key)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert (tmp_path / "leaf/current/cert.pem").exists()
    key = _assert_node_connects_with_its_key(tmp_path, scratch)
    _assert_ca_keeps_its_own(tmp_path, key, ca_key)
    assert (tmp_path / "bao.log").read_text().splitlines().count(KEY_PATH) == 1
    _assert_wiped(scratch, key, out)


def test_a_refused_ca_request_fails_the_run_and_still_wipes_the_key(tmp_path, scratch):
    r = _issue(tmp_path, scratch, engine=_stub(tmp_path, refuse=True))
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "SIGNERR: certificate request does not match the policy" in out, out
    # The failure came after the key was set: the node was reached with it, and so was the CA.
    key = _assert_node_connects_with_its_key(tmp_path, scratch)
    _assert_ca_keeps_its_own(tmp_path, key, True)
    assert not (tmp_path / "leaf/current").exists()
    _assert_wiped(scratch, key, out)


def test_a_dry_run_issue_connects_with_the_key_and_leaves_nothing(tmp_path, scratch):
    r = _issue(tmp_path, scratch, "--check")
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert "check mode: nothing is written" in out
    key = _assert_node_connects_with_its_key(tmp_path, scratch)
    _assert_wiped(scratch, key, out)
    assert not (tmp_path / "leaf").exists()


def test_a_verify_run_connects_with_the_key_and_leaves_nothing(tmp_path, scratch):
    _placed(tmp_path, "clientAuth")
    r = _issue(tmp_path, scratch, "--tags", "verify", engine=_ca_engine(tmp_path), extra={"leaf_action": "inspect"})
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert '"verifies_sslclient": true' in out
    key = _assert_node_connects_with_its_key(tmp_path, scratch)
    _assert_ca_keeps_its_own(tmp_path, key, True)
    _assert_wiped(scratch, key, out)


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("connection_ssh_key", "node-key", "forged-key"))
def test_connection_ssh_key_as_an_extra_var_is_refused(tmp_path, scratch, forge):
    r = _issue(tmp_path, scratch, "-e", forge(tmp_path))
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert REFUSAL_MESSAGE in " ".join(out.split()), out
    bao = tmp_path / "bao.log"
    assert not bao.exists() or KEY_PATH not in bao.read_text().split(), bao.read_text()
    assert list(scratch.glob(".sshkey_*")) == []


# Renewal: an existing-class consumer (caddy) on the fake ssh declares the key; gw is on the fake
# ssh too and declares none, so both hosts connect and only caddy's lines may carry a key.
@pytest.mark.parametrize("tags", [None, "verify"], ids=["renew", "verify"])
def test_renewal_connects_only_the_declaring_host_with_its_key(tmp_path, scratch, monkeypatch, tags):
    world = World(tmp_path)
    world.place(caddy=DUE)
    for name, value in {**_fake_store(tmp_path, STORE), "TMPDIR": str(scratch)}.items():
        monkeypatch.setenv(name, value)
    caddy = ssh_host(tmp_path, "caddy.invalid", ansible_user="node-acct", connection_ssh_key="node-key")
    gw = ssh_host(tmp_path, "gw.invalid", ansible_user="gw-acct")
    rc, out = world.run(tags=tags, host_over={"caddy_svc": {"caddy": caddy}, "agentgateway_svc": {"gw": gw}})
    assert rc == 0, out
    lines = ssh_lines(tmp_path / "ssh.log", "caddy.invalid")
    assert lines, "the run never connected to the caddy host"
    key = _key_of(lines)
    assert "/.sshkey_" in key
    assert all('User="node-acct"' in line and "-o IdentitiesOnly=yes" in line for line in lines), lines
    others = ssh_lines(tmp_path / "ssh.log", "gw.invalid")
    assert others, "the run never connected to the gateway host"
    assert all(".sshkey_" not in line and "IdentitiesOnly=yes" not in line for line in others), others
    _assert_wiped(scratch, key, out)
