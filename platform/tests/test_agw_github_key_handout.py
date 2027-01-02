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
from test_agw_admin_identities import MANAGE_PLAY, PHASE1, PHASE3, REPO, _ansible, _task, admin

SCRIPT = REPO / "platform/playbooks/files/seal_github_secret.py"
TASKS = yaml.safe_load((REPO / "platform/playbooks/tasks/agw-seal-client-keys.yml").read_text())
REFUSE_EXTRA_VAR, REFUSE_MALFORMED = yaml.safe_load(
    (REPO / "platform/playbooks/tasks/agw-handout-inputs.yml").read_text()
)
REFUSE = "Refuse GitHub key handouts that cannot be used"
SEAL = "Encrypt the client keys handed to GitHub repositories"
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


def test_a_proper_declaration_or_none_passes(tmp_path):
    declarations = [[], None, [HANDOUT], [HANDOUT, OWN_KEY_PAIR]]
    tasks = [{**REFUSE_MALFORMED, "vars": {"agw_github_key_handouts": d}} for d in declarations]
    r = _ansible(tmp_path, {"agw_clients": ["app", "mcp-self"]}, tasks)
    assert r.returncode == 0, r.stdout + r.stderr


def _refusal(tmp_path, handouts) -> str:
    # alice is a service client and a person.
    declared = {"agw_clients": ["app", "mcp-self", "alice"], "platform_admins": [admin("alice", "alice")]}
    r = _ansible(tmp_path, {**declared, "agw_github_key_handouts": handouts}, [REFUSE_MALFORMED])
    assert r.returncode != 0
    # Ansible's JSON output escapes the quotes of a message.
    return (r.stdout + r.stderr).replace('\\"', '"')


def test_anything_else_is_refused_by_name(tmp_path):
    bad = [
        ({k: v for k, v in HANDOUT.items() if k != "key_id"}, " needs exactly"),
        ({**HANDOUT, "key_id": 1234567890}, " needs exactly"),
        ({**HANDOUT, "client": "undeclared"}, ' names "undeclared"'),
        ({**HANDOUT, "client": "mcp-self"}, ' names "mcp-self"'),
        ({**HANDOUT, "client": "alice"}, ' names "alice"'),
        ({**OWN_KEY_PAIR, "public_key": "c2hvcnQ="}, ": public_key must be"),
        ({**HANDOUT, "repository": "app"}, ": repository must be"),
        ({**HANDOUT, "secret": "app key"}, ": secret must be"),
        ({**HANDOUT, "key_id": "x"}, ": key_id must be"),
        ({**HANDOUT, "public_key": "c2hvcnQ="}, ": public_key must be"),
    ]
    out = _refusal(tmp_path, [entry for entry, _ in bad] + [HANDOUT])
    for number, (_, reason) in enumerate(bad, start=1):
        assert f"entry #{number}{reason}" in out
    assert set(re.findall(r"entry #(\d+)", out)) == {str(n) for n in range(1, len(bad) + 1)}


def test_a_declaration_that_is_no_list_is_refused(tmp_path):
    assert "it must be a list of entries" in _refusal(tmp_path, "app")


def _refuse_extra_var(tmp_path, *args):
    play = [{"hosts": "localhost", "gather_facts": False, "tasks": [REFUSE_EXTRA_VAR]}]
    (tmp_path / "play.yml").write_text(yaml.safe_dump(play))
    return harness_sandbox.run_playbook(tmp_path / "play.yml", tmp_path, "-c", "local", *args)


def test_without_an_extra_var_the_refusal_passes(tmp_path):
    r = _refuse_extra_var(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("agw_github_key_handouts", [], [HANDOUT]))
def test_a_handout_passed_as_an_extra_var_is_refused(tmp_path, forge):
    r = _refuse_extra_var(tmp_path, "-e", forge(tmp_path))
    assert r.returncode != 0 and "declared in inventory only" in r.stdout


def test_the_refusals_come_before_the_store_changes_and_the_handout_after_the_checked_restart():
    """A handout that fails before the restart would leave a rotated or revoked key accepted."""
    for play, later in (
        (PHASE1, "Manage secrets and render env + config"),
        (MANAGE_PLAY, "Require an explicit client and action"),
    ):
        names = [t.get("name") for t in play["tasks"]]
        assert names.index("Load the shared platform admin list") < names.index(REFUSE) < names.index(later)
        assert _task(play, REFUSE)["ansible.builtin.include_tasks"] == "tasks/agw-handout-inputs.yml"
        assert SEAL not in names
    after = [t.get("name") for t in PHASE3["tasks"]]
    assert after.index("Require a completion the upstream produced") < after.index("Report") < after.index(SEAL)


def test_a_failed_handout_warns_and_the_run_goes_on(tmp_path):
    """What follows records the deploy and, on a rotate or revoke, removes the config with the old key."""
    block = _task(PHASE3, SEAL)
    (step,) = block["block"]
    assert step.pop("ansible.builtin.include_tasks") == "tasks/agw-seal-client-keys.yml"
    step["ansible.builtin.fail"] = {"msg": "no package"}
    r = _ansible(tmp_path, {"agw_github_key_handouts": [HANDOUT]}, [block])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "were NOT handed out" in " ".join(r.stdout.split())
