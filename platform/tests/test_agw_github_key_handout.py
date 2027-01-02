"""A client key handed to a GitHub repository (tasks/agw-seal-client-keys.yml).

The deploy encrypts the key for the repository's GitHub Actions public key and shows only the result. What each
test pins: the shown value opens with the repository's private key and gives the client key; the key itself never
reaches the output at -vvv; a declaration that names anything but a service client, or carries a malformed field, is
refused, and so is one passed as an extra var, before the secrets are read. The real tasks run on localhost through
harness_sandbox, except the package install, which needs root.
"""

import json
import re
import subprocess
import sys
from base64 import b64decode, b64encode

import forgeries
import harness_sandbox
import pytest
import yaml
from nacl.public import PrivateKey, SealedBox
from test_agw_admin_identities import MANAGE, PHASE1, PHASE3, REPO, _ansible, _task, admin

SCRIPT = REPO / "platform/playbooks/files/seal_github_secret.py"
TASKS = yaml.safe_load((REPO / "platform/playbooks/tasks/agw-seal-client-keys.yml").read_text())
REFUSE_EXTRA_VAR = "Refuse the GitHub key handouts as an extra var"
REFUSE_MALFORMED = "Refuse a malformed GitHub key handout"
KEY = "synthetic-client-key-5b21"
REPOSITORY_KEY = PrivateKey(bytes(range(32)))
HANDOUT = {
    "client": "app",
    "repository": "example-org/app",
    "secret": "APP_KEY",
    "key_id": "1234567890",
    "public_key": b64encode(bytes(REPOSITORY_KEY.public_key)).decode(),
}
# No repository: the key pair is someone's own.
OWN_KEY_PAIR = {k: HANDOUT[k] for k in ("client", "public_key")}


def _open(sealed: str) -> str:
    return SealedBox(REPOSITORY_KEY).decrypt(b64decode(sealed)).decode()


def _seal(value: str) -> subprocess.CompletedProcess:
    given = json.dumps({"public_key": HANDOUT["public_key"], "value": value})
    return subprocess.run([sys.executable, str(SCRIPT)], input=given, capture_output=True, text=True, timeout=30)


def test_only_the_repositorys_private_key_opens_the_result():
    r = _seal(KEY)
    assert r.returncode == 0, r.stderr
    assert _open(r.stdout) == KEY


def test_an_empty_value_is_refused():
    r = _seal("")
    assert r.returncode != 0 and r.stdout == ""


@pytest.mark.parametrize("handout", [HANDOUT, OWN_KEY_PAIR], ids=["github", "own-key-pair"])
def test_the_run_shows_the_encrypted_key_and_never_the_key(tmp_path, monkeypatch, handout):
    # -vvv prints every result and argument of a task without no_log.
    monkeypatch.setenv("ANSIBLE_VERBOSITY", "3")
    (tmp_path / "files").symlink_to(SCRIPT.parent)
    tasks = [t for t in TASKS if "ansible.builtin.apt" not in t]
    assert len(tasks) == len(TASKS) - 1
    (command,) = [c for t in tasks if (c := t.get("ansible.builtin.command")) and "stdin" in c]
    command["argv"][0] = sys.executable  # the host's own python3 has the library from the skipped install
    host_vars = {"agw_github_key_handouts": [handout], "_resolved": {"client_app": KEY, "client_other": "other-key"}}
    r = _ansible(tmp_path, host_vars, tasks)
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    (sealed,) = re.findall(r'"encrypted_value": "([^"]+)"', out)
    assert _open(sealed) == KEY
    assert KEY not in out and "other-key" not in out
    assert all(value in out for value in handout.values())


def _guard(tmp_path, handouts, **host_vars):
    declared = {"agw_clients": ["app", "mcp-self"], "agw_github_key_handouts": handouts, **host_vars}
    return _ansible(tmp_path, declared, [_task(PHASE1, REFUSE_MALFORMED)])


@pytest.mark.parametrize("handouts", [[], None, [HANDOUT], [HANDOUT, OWN_KEY_PAIR]])
def test_a_proper_declaration_or_none_passes(tmp_path, handouts):
    r = _guard(tmp_path, handouts)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    ("handouts", "named"),
    [
        ("app", "it must be a list of entries"),
        ([{k: v for k, v in HANDOUT.items() if k != "key_id"}], "entry #1 needs exactly"),
        ([{**HANDOUT, "key_id": 1234567890}], "entry #1 needs exactly"),
        ([HANDOUT, {**HANDOUT, "client": "undeclared"}], 'entry #2 names "undeclared"'),
        ([{**HANDOUT, "client": "mcp-self"}], 'entry #1 names "mcp-self"'),
        ([{**HANDOUT, "client": "alice"}], 'entry #1 names "alice"'),  # a service client and a person
        ([{**OWN_KEY_PAIR, "public_key": "c2hvcnQ="}], "public_key must be"),
        ([{**HANDOUT, "repository": "app"}], "repository must be"),
        ([{**HANDOUT, "secret": "app key"}], "secret must be"),
        ([{**HANDOUT, "key_id": "x"}], "key_id must be"),
        ([{**HANDOUT, "public_key": "c2hvcnQ="}], "public_key must be"),
    ],
)
def test_anything_else_is_refused_by_name(tmp_path, handouts, named):
    clients = ["app", "mcp-self", "alice"]
    r = _guard(tmp_path, handouts, agw_clients=clients, platform_admins=[admin("alice", "alice")])
    assert r.returncode != 0
    # Ansible's JSON output escapes the quotes of a message.
    assert named in (r.stdout + r.stderr).replace('\\"', '"')


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("agw_github_key_handouts", [], [HANDOUT]))
def test_a_handout_passed_as_an_extra_var_is_refused(tmp_path, forge):
    play = [{"hosts": "localhost", "gather_facts": False, "tasks": [_task(PHASE1, REFUSE_EXTRA_VAR)]}]
    (tmp_path / "play.yml").write_text(yaml.safe_dump(play))
    base = ["ansible-playbook", "-i", "localhost,", "-c", "local", str(tmp_path / "play.yml")]
    extra = ["-e", forge(tmp_path)]
    runs = [
        harness_sandbox.run(cmd, tmp_path, cwd=REPO, env=harness_sandbox.env_for(tmp_path))
        for cmd in (base, base + extra)
    ]
    assert runs[0].returncode == 0, runs[0].stdout + runs[0].stderr
    assert runs[1].returncode != 0 and "declared in inventory only" in runs[1].stdout


def test_the_refusals_come_before_the_secrets_and_the_handout_after_the_checked_restart():
    """A handout that fails before the restart would leave a rotated or revoked key accepted."""
    seal = "Encrypt the client keys handed to GitHub repositories"
    names = [t.get("name") for t in PHASE1["tasks"]]
    order = [REFUSE_EXTRA_VAR, REFUSE_MALFORMED, "Manage secrets and render env + config"]
    assert [n for n in names if n in [*order, seal]] == order
    after = [t.get("name") for t in PHASE3["tasks"]]
    assert after.index("Require a completion the upstream produced") < after.index("Report") < after.index(seal)


def test_a_rotate_or_revoke_refuses_the_same_handouts_before_it_changes_the_store():
    plays = yaml.safe_load(MANAGE.read_text())
    play = next(p for p in plays if p.get("name") == "Rotate or revoke one agentgateway client key")
    names = [t.get("name") for t in play["tasks"]]
    for refusal in (REFUSE_EXTRA_VAR, REFUSE_MALFORMED):
        early = f"{refusal} before the store changes"
        assert _task(play, early)["ansible.builtin.assert"] == _task(PHASE1, refusal)["ansible.builtin.assert"]
        assert names.index(early) < names.index("Require an explicit client and action")
