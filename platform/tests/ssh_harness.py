"""Test doubles shared by the tests that run playbooks over a fake ssh and a fake OpenBao.

- FAKE_SSH_EXEC: an ssh executable that logs its arguments and then runs the remote command on
  this machine, so a run both connects "remotely" and leaves a record of every connection's
  arguments (IdentityFile, User, IdentitiesOnly). Used with `ansible_ssh_pipelining: true`.
- FAKE_LOOKUP and _fake_store: a community.hashi_vault lookup that answers from a JSON file.
- _stub: a container engine standing in for the CA's `exec -i` signing call.
"""

import json
import sys
from pathlib import Path

# Logs "$*" to FAKE_SSH_LOG, then runs the last argument (the remote command) here.
FAKE_SSH_EXEC = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_SSH_LOG"
for last; do :; done
exec /bin/sh -c "$last"
"""


def fake_ssh(tmp: Path) -> Path:
    """FAKE_SSH_EXEC written under tmp, executable."""
    ssh = tmp / "fake-ssh"
    ssh.write_text(FAKE_SSH_EXEC)
    ssh.chmod(0o755)
    return ssh


def ssh_host(tmp: Path, address: str, **over) -> dict:
    """Inventory vars for a host reached through fake_ssh(tmp) at `address`."""
    return {"ansible_connection": "ssh", "ansible_host": address, "ansible_ssh_executable": str(fake_ssh(tmp)),
            "ansible_ssh_pipelining": True, "ansible_python_interpreter": sys.executable,
            # Ansible refuses a control-path directory it cannot write; the default is under ~.
            "ansible_control_path_dir": str(tmp / "ssh-cp"), **over}


def ssh_lines(log: Path, address: str) -> list[str]:
    """The logged ssh argument lines that connect to `address` (a whole argument)."""
    lines = log.read_text().splitlines() if log.exists() else []
    return [line for line in lines if f" {address} " in f" {line} "]


# A stand-in for community.hashi_vault.hashi_vault, found first on ANSIBLE_COLLECTIONS_PATH
# (the real lookup needs hvac, which the test environment does not install). It answers from
# a JSON file of secret paths, returns '' for a missing path or field as `errors='ignore'`
# does, and logs every read so a test can prove which secrets a mode reads.
FAKE_LOOKUP = """
import json
import os

from ansible.plugins.lookup import LookupBase

DOCUMENTATION = "name: hashi_vault\\nshort_description: test stand-in\\n"


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        store = json.load(open(os.environ["FAKE_BAO_STORE"]))
        out = []
        for term in terms:
            path, _, field = term.partition(":")
            with open(os.environ["FAKE_BAO_LOG"], "a") as log:
                log.write(path + "\\n")
            out.append(store.get(path, {}).get(field, "") if field else store.get(path, {}))
        return out
"""


def _fake_store(tmp_path, store):
    coll = tmp_path / "collections/ansible_collections/community/hashi_vault"
    (coll / "plugins/lookup").mkdir(parents=True)
    (coll / "meta").mkdir()
    (coll / "galaxy.yml").write_text("namespace: community\nname: hashi_vault\nversion: 0.0.0\n")
    (coll / "meta/runtime.yml").write_text('requires_ansible: ">=2.14"\n')
    (coll / "plugins/lookup/hashi_vault.py").write_text(FAKE_LOOKUP)
    (tmp_path / "store.json").write_text(json.dumps(store))
    return {"ANSIBLE_COLLECTIONS_PATH": str(tmp_path / "collections"),
            "FAKE_BAO_STORE": str(tmp_path / "store.json"), "FAKE_BAO_LOG": str(tmp_path / "bao.log"),
            "FAKE_SSH_LOG": str(tmp_path / "ssh.log"),
            "BAO_ROLE_ID": "synthetic-role", "BAO_SECRET_ID": "synthetic-role-secret"}


def _stub(tmp: Path, refuse: bool = False) -> Path:
    """An engine whose `exec -i` keeps its stdin and prints a freshly made certificate."""
    stub = tmp / "engine"
    answer = 'echo "SIGNERR: certificate request does not match the policy"; exit 1' if refuse else (
        f'n=$(ls "{tmp}"/stdin.* 2>/dev/null | wc -l | tr -d " "); '
        f'openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 '
        f'-subj /CN=stub -keyout /dev/null -out /dev/stdout -set_serial "0x$(( n + 10 ))" 2>/dev/null')
    # `exec step-ca cat` (no -i) reads the CA's root then intermediate: two certificates.
    two_certs = '' if refuse else (
        'if [ "$1" = exec ] && [ "$2" = step-ca ] && [ "$3" = cat ]; then '
        'for s in 1 2; do openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 '
        '-subj /CN=stub -keyout /dev/null -out /dev/stdout -set_serial "0x$s" 2>/dev/null; done; exit 0; fi\n')
    stub.write_text(
        "#!/bin/sh\n"
        f'{two_certs}'
        f'if [ "$1" = exec ]; then cat > "{tmp}/stdin.$$"; {answer}; fi\n'
    )
    stub.chmod(0o755)
    return stub
