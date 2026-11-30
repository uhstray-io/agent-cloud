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
import re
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
SHARED_REF = "tasks/connect-with-host-key.yml"
INCLUDE = ("ansible.builtin.include_tasks", "include_tasks", "ansible.builtin.import_tasks", "import_tasks")
KEY_VARS = ("ansible_ssh_private_key_file", "ansible_ssh_extra_args")


def _include_args(task: dict) -> dict:
    """An include's arguments, a bare file name normalised to {"file": name}; {} for any other task."""
    ref = next((task[k] for k in INCLUDE if k in task), None)
    return {"file": ref} if isinstance(ref, str) else (ref if isinstance(ref, dict) else {})


def _always_tagged(task: dict) -> bool:
    return "always" in task.get("tags", []) and "always" in _include_args(task).get("apply", {}).get("tags", [])


def _includers() -> dict[Path, list[dict | None]]:
    """Every playbook or task file that includes or imports the shared task, at any depth, with the
    block each such site opens, or None for a site that opens no block: derived, so a new caller
    (the bundle step of task 10.2) is held to the contract without being listed here."""
    found = {}
    for path in playbook_yaml.files():
        nodes = list(playbook_yaml.tasks(playbook_yaml.load(path)))
        sites = [t for t in nodes if _include_args(t).get("file") == SHARED_REF]
        if sites:
            opened = {id(b["block"][0]): b for b in nodes if isinstance(b.get("block"), list) and b["block"]}
            found[path] = [opened.get(id(site)) for site in sites]
    return found


INCLUDERS = _includers()


def test_issuance_and_renewal_include_the_shared_task():
    assert {PLAYBOOKS / "issue-internal-leaf.yml", PLAYBOOKS / "renew-internal-certs.yml"} <= set(INCLUDERS)


@pytest.mark.parametrize("path", list(INCLUDERS), ids=lambda p: p.name)
def test_every_includer_connects_first_and_wipes_the_key_always(path):
    for block in INCLUDERS[path]:
        assert block is not None, f"{path.name}: the shared task must be the first task of a block"
        # No tags on the block itself: they would be inherited and change what --tags verify runs.
        assert "tags" not in block
        first = block["block"][0]
        assert _include_args(first).get("file") == SHARED_REF, f"{path.name}: the shared task must open its block"
        assert _always_tagged(first), "the connect include must run under --tags verify too"
        wipes = [t for t in block.get("always", []) if _include_args(t).get("file") == "tasks/remove-ssh-key.yml"]
        assert len(wipes) == 1, f"{path.name}: the block's always: must include tasks/remove-ssh-key.yml"
        assert wipes[0].get("vars", {}).get("ssh_key_result_var") == "_chk_ssh"
        assert _always_tagged(wipes[0]), "the wipe include must run under --tags verify too"


@pytest.mark.parametrize("path", [*INCLUDERS, SHARED], ids=lambda p: p.name)
def test_the_connection_key_is_never_set_in_vars(path):
    # A vars: expression is templated for the delegated host too, handing it this host's key.
    for node in playbook_yaml.tasks(playbook_yaml.load(path)):
        scope = node.get("vars") if isinstance(node.get("vars"), dict) else {}
        assert not set(KEY_VARS) & set(scope), f"{path.name}: {sorted(set(KEY_VARS) & set(scope))} in vars:"


def _setters(path: Path) -> list[dict]:
    return [t for t in playbook_yaml.tasks(playbook_yaml.load(path))
            for m in playbook_yaml.SET_FACT if isinstance(t.get(m), dict) and set(KEY_VARS) & set(t[m])]


def test_only_the_shared_task_sets_the_connection_key():
    assert [p for p in playbook_yaml.files() if p != SHARED and _setters(p)] == []
    setters = _setters(SHARED)
    assert len(setters) == 1
    facts = next(setters[0][m] for m in playbook_yaml.SET_FACT if m in setters[0])
    assert facts == {"ansible_ssh_private_key_file": "{{ _chk_ssh.key }}",
                     "ansible_ssh_extra_args": "-o IdentitiesOnly=yes"}


def _task(name: str) -> dict:
    return next(t for t in playbook_yaml.tasks(playbook_yaml.load(SHARED)) if t.get("name") == name)


# Ansible's match test is re.match, so the rule is checked here without a run per name.
@pytest.mark.parametrize(("name", "plain"), [("node-key", True), ("a.b_c-1", True), ("../node-key", False),
                                             ("node key", False), ("-node-key", False), ("", False)])
def test_the_key_name_rule(name, plain):
    check = _task("Require a plain key name")["ansible.builtin.assert"]["that"]
    pattern = next(c for c in check if "match(" in c).split("match('")[1].split("')")[0]
    assert bool(re.match(pattern, name)) is plain


def test_the_key_read_is_hidden_and_runs_in_check_mode():
    read = _task("Read the host's connection key from the secret store")
    assert read.get("no_log") is True
    assert "hashi_vault" in read["ansible.builtin.set_fact"]["_chk_key_material"]
    # A dry run connects too, so nothing may skip the read or simulate it under --check.
    assert not {"when", "check_mode"} & set(read)
    outer = _task("Connect with the host's own key")
    assert outer["when"] == "connection_ssh_key is defined"
    cleared = _task("Drop the key material from the host's facts")
    assert cleared.get("no_log") is True and cleared["ansible.builtin.set_fact"] == {"_chk_key_material": ""}


def test_the_extra_var_refusal_runs_first_for_every_host():
    refuse = _task("Refuse connection_ssh_key set as an extra var")
    assert "when" not in refuse
    assert playbook_yaml.load(SHARED)[0]["name"] == refuse["name"]


def test_the_missing_key_message_names_no_value():
    found = _task("Require the host's connection key")
    assert "{{" not in found["ansible.builtin.assert"]["fail_msg"]


# ── Behavioural: the real playbooks over a logging fake ssh (AC-1042) ──────────────────────────

ISSUE = PLAYBOOKS / "issue-internal-leaf.yml"
NODE, CA, PEER = "node.invalid", "ca.invalid", "peer.invalid"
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
           extra: dict | None = None, key_name: str = "node-key",
           node_exec: Path | None = None, peer_exec: Path | None = None) -> subprocess.CompletedProcess:
    """The real issue-internal-leaf.yml with node and CA both on the fake ssh. With `ca_key` the CA's
    key is the command line's --private-key and the CA host names ca-acct (fact 7, case i); without,
    the CA host has neither (case ii). `node_exec` replaces the node's ssh executable; `peer_exec` adds
    a second host with the same key to the node's group, one the leaf does not name, on that ssh."""
    node = ssh_host(tmp, NODE, ansible_user="node-acct",
                    **({"connection_ssh_key": key_name} if key_name else {}),
                    **({"ansible_ssh_executable": str(node_exec)} if node_exec else {}))
    ca_user = {"ansible_user": "ca-acct"} if ca_key else {}
    ca = ssh_host(tmp, CA, container_engine=str(engine or _stub(tmp)), **ca_user)
    peer = {"peer": ssh_host(tmp, PEER, connection_ssh_key=key_name,
                             ansible_ssh_executable=str(peer_exec))} if peer_exec else {}
    inv = {"all": {"vars": {**SITE, "internal_leaves": [_leaf(tmp)]},
                   "children": {"gw_svc": {"hosts": {"node": node, **peer}}, "step_ca_svc": {"hosts": {"ca": ca}}}}}
    (tmp / "inv.yml").write_text(yaml.safe_dump(inv))
    args = ["-e", "target_service=gw_svc", "-e", json.dumps({"leaf_name": "probe", **(extra or {})}), *args]
    if ca_key:
        (tmp / "ca-key").write_text("synthetic CA key file, never read by the fake ssh\n")
        args += ["--private-key", str(tmp / "ca-key")]
    return harness_sandbox.run_playbook(ISSUE, tmp, *args, inventory=tmp / "inv.yml",
                                        env={**_fake_store(tmp, STORE), "TMPDIR": str(scratch)})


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


def _assert_no_read(tmp: Path, scratch: Path) -> None:
    bao = tmp / "bao.log"
    assert not bao.exists() or bao.read_text() == "", bao.read_text()
    assert list(scratch.glob(".sshkey_*")) == []


def _assert_wiped(scratch: Path, key: str, out: str) -> None:
    assert not Path(key).exists() and not Path(key).parent.exists()
    assert list(scratch.glob(".sshkey_*")) == []
    assert KEY_MATERIAL not in out


def unreachable_ssh(tmp: Path, address: str) -> Path:
    """An ssh that logs its arguments as fake_ssh does, then refuses the connection the way real ssh
    does: a message on stderr and exit status 255, which Ansible reports as UNREACHABLE (AC-1337)."""
    ssh = tmp / "unreachable-ssh"
    ssh.write_text(
        "#!/bin/sh\n"
        'printf \'%s\\n\' "$*" >> "$FAKE_SSH_LOG"\n'
        f"echo 'ssh: connect to host {address} port 22: Connection refused' >&2\n"
        "exit 255\n")
    ssh.chmod(0o755)
    return ssh


@pytest.mark.parametrize("args", [(), ("--check",)], ids=["run", "dry-run"])
def test_an_unreachable_node_fails_its_block_and_wipes_the_key(tmp_path, scratch, args):
    r = _issue(tmp_path, scratch, *args, node_exec=unreachable_ssh(tmp_path, NODE))
    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert "not reachable with its connection key (node-key)" in " ".join(out.split()), out
    # The key was materialised before the connection was refused: the store was read once, and
    # the refused connection attempt carried the key.
    assert (tmp_path / "bao.log").read_text().splitlines().count(KEY_PATH) == 1
    key = _assert_node_connects_with_its_key(tmp_path, scratch)
    assert not (tmp_path / "leaf").exists()
    _assert_wiped(scratch, key, out)


def test_an_unreachable_host_the_leaf_does_not_name_is_left_alone(tmp_path, scratch):
    r = _issue(tmp_path, scratch, peer_exec=unreachable_ssh(tmp_path, PEER))
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    # Only the leaf's host read its key and connected; the peer was never reached.
    assert (tmp_path / "bao.log").read_text().splitlines().count(KEY_PATH) == 1
    assert not ssh_lines(tmp_path / "ssh.log", PEER)
    _assert_wiped(scratch, _assert_node_connects_with_its_key(tmp_path, scratch), out)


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
    _assert_no_read(tmp_path, scratch)


def test_a_key_name_that_is_not_a_plain_name_is_refused_before_any_read(tmp_path, scratch):
    r = _issue(tmp_path, scratch, key_name="../node-key")
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "connection_ssh_key must be a plain key name" in " ".join(out.split()), out
    _assert_no_read(tmp_path, scratch)


def test_a_refused_request_reads_no_key(tmp_path, scratch):
    # An undeclared leaf passes the localhost play and is refused by the request checks that run
    # ahead of the connect block.
    r = _issue(tmp_path, scratch, extra={"leaf_name": "absent"})
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert "Pass -e leaf_name=<a leaf declared once in internal_leaves>" in " ".join(out.split()), out
    _assert_no_read(tmp_path, scratch)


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


# CA bundle on a certificates-only host (decision (c), AC-1136): the issuance writes the bundle
# beside the leaf directory while the key is live; tmp is that directory (the leaf is tmp/leaf).
def test_issuance_writes_the_ca_bundle_beside_the_leaf_on_a_key_declaring_host(tmp_path, scratch):
    tmp_path.chmod(0o700)
    r = _issue(tmp_path, scratch)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    bundle = tmp_path / "step-ca-bundle.crt"
    assert bundle.read_text().count("-----BEGIN CERTIFICATE-----") == 2
    # decision 63: a 0700 certificates directory (issuance makes it under umask 077) keeps its mode.
    assert tmp_path.stat().st_mode & 0o777 == 0o700


def test_issuance_on_a_host_without_the_key_writes_no_ca_bundle(tmp_path, scratch):
    r = _issue(tmp_path, scratch, key_name=None)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert (tmp_path / "leaf/current/cert.pem").exists()
    assert not (tmp_path / "step-ca-bundle.crt").exists()


def test_a_remove_writes_no_ca_bundle(tmp_path, scratch):
    r = _issue(tmp_path, scratch, extra={"leaf_action": "remove"})
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert not (tmp_path / "step-ca-bundle.crt").exists()


def _renewal_hosts(tmp_path: Path, scratch: Path, monkeypatch) -> tuple:
    world = World(tmp_path)
    world.place(caddy=DUE)
    for name, value in {**_fake_store(tmp_path, STORE), "TMPDIR": str(scratch)}.items():
        monkeypatch.setenv(name, value)
    caddy = ssh_host(tmp_path, "caddy.invalid", ansible_user="node-acct", connection_ssh_key="node-key")
    gw = ssh_host(tmp_path, "gw.invalid", ansible_user="gw-acct")
    return world, {"caddy_svc": {"caddy": caddy}, "agentgateway_svc": {"gw": gw}}


def test_an_unreachable_caddy_fails_its_block_and_wipes_its_key_while_the_gateway_still_connects(
        tmp_path, scratch, monkeypatch):
    world, hosts = _renewal_hosts(tmp_path, scratch, monkeypatch)
    hosts["caddy_svc"]["caddy"]["ansible_ssh_executable"] = str(unreachable_ssh(tmp_path, "caddy.invalid"))
    rc, out = world.run(host_over=hosts)
    assert rc != 0, out
    # The fail task names the host and the key; the renewal's rescue records it for the last play.
    assert "caddy: not reachable with its connection key (node-key)" in " ".join(out.split()), out
    key = _key_of(ssh_lines(tmp_path / "ssh.log", "caddy.invalid"))
    assert "/.sshkey_" in key
    _assert_wiped(scratch, key, out)
    # The gateway host has no key and is in its own block: the caddy failure does not stop its connection.
    assert ssh_lines(tmp_path / "ssh.log", "gw.invalid"), "the run never connected to the gateway host"


def _bundle(world, leaf: str) -> Path:
    """The bundle beside a declared leaf's directory: the playbook's own `dir | dirname` rule."""
    return Path(world.leaves[leaf]["dir"]).parent / "step-ca-bundle.crt"


def test_renewal_rewrites_the_ca_bundle_on_a_key_declaring_host_and_keeps_the_others(tmp_path, scratch, monkeypatch):
    world, hosts = _renewal_hosts(tmp_path, scratch, monkeypatch)
    caddy_bundle, gw_bundle = _bundle(world, "caddy"), _bundle(world, "agw-server")
    caddy_bundle.write_text("stale bytes, not a certificate\n")
    # Issuance makes this directory 0700 (umask 077); the world makes it 0755, where keeping
    # the mode and setting 0755 look the same.
    caddy_bundle.parent.chmod(0o700)
    # A comment after the last PEM block: different bytes, same certificates, still verifies.
    gw_bundle.write_text(world.ca["bundle"] + "# seeded by the test, still verifies\n")
    seeded = gw_bundle.read_bytes()
    rc, out = world.run(host_over=hosts)
    assert rc == 0, out
    assert caddy_bundle.read_text() == world.ca["bundle"]
    assert caddy_bundle.parent.stat().st_mode & 0o777 == 0o700
    assert gw_bundle.read_bytes() == seeded


def test_a_failed_bundle_write_replaces_no_leaf(tmp_path, scratch, monkeypatch):
    world, hosts = _renewal_hosts(tmp_path, scratch, monkeypatch)
    # A directory where the bundle goes: the write fails. Its rescue skips the reload, so a leaf
    # replaced before it would sit unused, the old one still loaded, until the next due run.
    _bundle(world, "caddy").unlink()
    _bundle(world, "caddy").mkdir()
    before = world.serials()["caddy"]
    rc, out = world.run(host_over=hosts)
    assert rc != 0, out
    assert world.serials()["caddy"] == before
    assert world.signed() == []


def test_renewal_writes_a_bundle_into_each_parent_that_differs_only_by_case(tmp_path, scratch, monkeypatch):
    world = World(tmp_path)
    world.leaves["agw-verifier"]["dir"] = str(tmp_path / "gw/Certs/agw-verifier")
    world.place()
    for name, value in {**_fake_store(tmp_path, STORE), "TMPDIR": str(scratch)}.items():
        monkeypatch.setenv(name, value)
    gw = ssh_host(tmp_path, "gw.invalid", ansible_user="gw-acct", connection_ssh_key="node-key")
    rc, out = world.run(host_over={"agentgateway_svc": {"gw": gw}})
    assert rc == 0, out
    # The loop items, not the files: a case-insensitive filesystem makes the two one directory.
    for parent in ("gw/certs", "gw/Certs"):
        assert f"(item={tmp_path / parent})" in out, parent
        assert (tmp_path / parent / "step-ca-bundle.crt").read_text() == world.ca["bundle"]


def test_renewal_with_verify_only_writes_no_ca_bundle(tmp_path, scratch, monkeypatch):
    world, hosts = _renewal_hosts(tmp_path, scratch, monkeypatch)
    caddy_bundle = _bundle(world, "caddy")
    # Different bytes that still verify, so the proofs pass and the run reaches its end: an
    # unchanged bundle then shows the write was skipped, not that the run stopped first.
    caddy_bundle.write_text(world.ca["bundle"] + "# seeded by the test, still verifies\n")
    seeded = caddy_bundle.read_bytes()
    rc, out = world.run(tags="verify", host_over=hosts)
    assert rc == 0, out
    assert caddy_bundle.read_bytes() == seeded
