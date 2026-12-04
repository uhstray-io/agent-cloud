"""Diagnose VM Guest: the playbook's structure, and its behaviour against a fake Proxmox API.

Structure checks read the playbook YAML. Behaviour runs the playbook for real against a synthetic
Proxmox API (https, self-signed). The OpenBao lookup is the shared stand-in from ssh_harness, which
answers the Proxmox secret from a JSON store and logs each path it reads. All values are synthetic.
"""

import json
import re
import ssl
from urllib.parse import parse_qs, parse_qsl, urlsplit

import forgeries
import pytest
import yaml
from fake_http import DrainingHandler, serve
from harness_sandbox import run_playbook
from seed_harness import ROOT
from ssh_harness import _fake_store
from test_pve_pinned_get import _generate_leaf

PLAYBOOK = "platform/playbooks/diagnose-vm-guest.yml"
TEMPLATES = ROOT / "platform/semaphore/templates.yml"
TEMPLATE_NAME = "Diagnose VM Guest (Dev)"
VMID = "101"
NODE = "pve1"
VM_PATH = f"/vms/{VMID}"
API_TOKEN = "synthetic-pve-api-token-value"
TOKEN_ID = "synthetic@pve!diagnose"
ROLE_ID = "synthetic-role-id"
ROLE_SECRET = "synthetic-role-secret"
# The value is the propagate flag, not whether the privilege is held: 0 here still grants it.
FULL_PERMS = {VM_PATH: {"VM.GuestAgent.Audit": 1, "VM.GuestAgent.Unrestricted": 0}}
EXIT_CODES = {"/usr/bin/dmesg": 3}
GROUP = "agentgateway_svc"
# Proxmox's reply when a form key it types as an array arrives once: decode_urlencoded (pve-http-server
# APIServer/AnyEvent.pm) keeps a single key as a plain string, and the array type check (pve-common
# JSONSchema.pm) refuses it with this message (JSONSchema.pm "Parameter verification failed.").
ARRAY_REFUSAL = {"data": None, "errors": {"command": "type check ('array') failed"},
                 "message": "Parameter verification failed.\n"}
BASE = f"/api2/json/nodes/{NODE}/qemu/{VMID}/agent/"


def _playbook():
    return yaml.safe_load((ROOT / PLAYBOOK).read_text())


def _localhost_play():
    return next(p for p in _playbook() if isinstance(p, dict) and p.get("hosts") == "localhost")


def _leaf(directory):
    leaf = _generate_leaf(directory)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(leaf.cert_path), str(leaf.key_path))
    return ctx


def make_proxmox(*, perms=FULL_PERMS, ping_status=200, ping_message="QEMU guest agent is not running",
                 exec_status=200, exec_reply=None, perm_status=200):
    class Pve(DrainingHandler):
        requests = []
        pids = {}

        def _reply(self, payload, status=200):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            return self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()

        def do_POST(self):
            cls = type(self)
            url = urlsplit(self.path)
            cls.requests.append(("POST", url.path))
            if url.path == BASE + "ping":
                if ping_status == 200:
                    return self._reply({"data": {}})
                return self._reply({"message": ping_message}, ping_status)
            if url.path == BASE + "exec":
                pairs = parse_qsl(self._body(), keep_blank_values=True)
                argv = [value for key, value in pairs if key == "command"]
                cls.requests[-1] = ("POST", url.path, argv, pairs)
                if len(argv) < 2:
                    return self._reply(ARRAY_REFUSAL, 400)
                if exec_status != 200:
                    return self._reply(exec_reply or {"message": "guest agent refused"}, exec_status)
                pid = 1000 + len(cls.pids)
                cls.pids[pid] = argv
                return self._reply({"data": {"pid": pid}})
            return self._reply({}, 404)

        def do_GET(self):
            cls = type(self)
            url = urlsplit(self.path)
            cls.requests.append(("GET", url.path))
            if url.path == "/api2/json/version":
                return self._reply({"data": {"version": "9.0.3", "release": "9.0"}})
            if url.path == "/api2/json/access/permissions":
                if perm_status != 200:
                    # An error body that still lists privileges must not count as a grant.
                    return self._reply({"message": "permission read failed", "data": perms}, perm_status)
                return self._reply({"data": perms})
            if url.path == BASE + "exec-status":
                pid = int(parse_qs(url.query)["pid"][0])
                argv = cls.pids.get(pid, [])
                return self._reply({"data": {
                    "exited": 1, "exitcode": EXIT_CODES.get(argv[0] if argv else "", 0),
                    "out-data": f"synthetic output for {' '.join(argv)}\n", "err-data": "",
                    "out-truncated": False, "err-truncated": False}})
            if url.path == BASE + "get-fsinfo":
                return self._reply({"data": {"result": [
                    {"mountpoint": "/", "type": "ext4", "total-bytes": 100, "used-bytes": 40,
                     "name": "vda1", "disk": []}]}})
            return self._reply({}, 404)

    return Pve


def run(tmp_path, *, perms=FULL_PERMS, ping_status=200, exec_status=200, exec_reply=None,
        perm_status=200, extra=None, forged=None, check=False):
    """Run the playbook once. Returns (returncode, output, proxmox requests, OpenBao paths read)."""
    pve = make_proxmox(perms=perms, ping_status=ping_status, exec_status=exec_status,
                       exec_reply=exec_reply, perm_status=perm_status)
    with serve(pve, ssl_context=_leaf(tmp_path)) as pve_url:
        bao_env = _fake_store(tmp_path, {"secret/data/services/proxmox": {
            "url": pve_url, "token_id": TOKEN_ID, "api_token": API_TOKEN}})
        inventory = tmp_path / "inventory.yml"
        inventory.write_text(json.dumps({"all": {
            "vars": {"openbao_addr": "http://127.0.0.1:8200"},
            "children": {GROUP: {"hosts": {"localhost": {
                "ansible_connection": "local", "vm_vmid": VMID, "vm_node": NODE}}}},
        }}))
        # The playbook reads these only through lookup('env', ...), which yields "" when unset.
        env = {"OPENBAO_ADDR": "", "BAO_ROLE_ID": "", "BAO_SECRET_ID": "", **bao_env,
               "ANSIBLE_STDOUT_CALLBACK": "default", "ANSIBLE_NOCOLOR": "1"}
        extra_vars = {"bao_role_id": ROLE_ID, "bao_secret_id": ROLE_SECRET,
                      "target_service": GROUP, **(extra or {})}
        forged_args = ["-e", forged] if forged else []
        result = run_playbook(
            PLAYBOOK, tmp_path, "-v", *(["--check"] if check else []), "-e", json.dumps(extra_vars),
            *forged_args, inventory=inventory, env=env,
        )
    log = tmp_path / "bao.log"
    bao_reads = log.read_text().splitlines() if log.exists() else []
    out = result.stdout + result.stderr
    for secret in (API_TOKEN, ROLE_SECRET):
        assert secret not in out
    return result.returncode, out, pve.requests, bao_reads


def exec_posts(requests):
    return [r for r in requests if r[0] == "POST" and r[1].endswith("/agent/exec")]


def test_refuses_when_token_lacks_guest_agent_unrestricted(tmp_path):
    perms = {VM_PATH: {"VM.GuestAgent.Audit": 1}}
    rc, out, pve_requests, _ = run(tmp_path, perms=perms)
    assert rc != 0, out
    assert "VM.GuestAgent.Unrestricted" in out
    assert exec_posts(pve_requests) == []


def test_refuses_when_guest_agent_ping_is_not_200(tmp_path):
    rc, out, pve_requests, _ = run(tmp_path, ping_status=500)
    assert rc != 0, out
    assert "ping answered HTTP 500" in out
    assert exec_posts(pve_requests) == []


def test_real_run_submits_fixed_commands_in_order_and_prints_exit_codes(tmp_path):
    rc, out, pve_requests, _ = run(tmp_path)
    assert rc == 0, out
    expected = _localhost_play()["vars"]["_commands"]
    submitted = [r[2] for r in exec_posts(pve_requests)]
    assert submitted == expected
    # One form key per argv element and nothing else, the form Proxmox decodes into an array.
    for post, argv in zip(exec_posts(pve_requests), expected, strict=True):
        assert post[3] == [("command", a) for a in argv]
    assert '"exitcode": 3' in out
    assert "synthetic output for /usr/bin/dmesg" in out
    assert '"submit_status": 200' in out
    assert re.search(r'"ansible_version": "\d+\.\d+\.\d+', out)
    # Output that ends in a newline is not reported as cut.
    assert '"truncated": false' in out
    assert '"truncated": true' not in out


def test_check_mode_submits_no_command_but_still_checks_permission_and_ping(tmp_path):
    rc, out, pve_requests, _ = run(tmp_path, check=True)
    assert rc == 0, out
    assert exec_posts(pve_requests) == []
    assert ("GET", "/api2/json/access/permissions") in pve_requests
    assert ("POST", BASE + "ping") in pve_requests


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("vm_vmid", VMID, "999"))
def test_extra_var_that_sets_the_vm_is_refused_before_any_request(tmp_path, forge):
    rc, out, pve_requests, bao_reads = run(tmp_path, forged=forge(tmp_path))
    assert rc != 0, out
    assert "vm_vmid" in out
    assert pve_requests == [] and bao_reads == []


def test_extra_target_node_is_refused_before_any_request(tmp_path):
    rc, out, pve_requests, bao_reads = run(tmp_path, extra={"target_node": "pve9"})
    assert rc != 0, out
    assert "target_node" in out
    assert pve_requests == [] and bao_reads == []


def test_every_command_element_is_a_plain_string_with_no_jinja():
    commands = _localhost_play()["vars"]["_commands"]
    assert commands, "the playbook declares no commands"
    for argv in commands:
        assert isinstance(argv, list) and argv, argv
        assert argv[0].startswith("/"), argv
        for element in argv:
            assert isinstance(element, str), element
            assert "{{" not in element and "{%" not in element, element


def test_template_is_declared_with_one_required_target_service():
    templates = yaml.safe_load(TEMPLATES.read_text())
    entry = next(t for t in templates["templates"] if t.get("name") == TEMPLATE_NAME)
    assert entry["playbook"] == PLAYBOOK
    assert entry["repository"] == "agent-cloud dev"
    survey = entry["survey_vars"]
    assert [v["name"] for v in survey] == ["target_service"]
    assert survey[0]["required"] is True and survey[0]["type"] == "string"


def test_a_failed_permissions_read_is_reported_as_unknown_not_as_missing(tmp_path):
    rc, out, pve_requests, _ = run(tmp_path, perm_status=500)
    assert rc != 0, out
    assert "access/permissions answered HTTP 500" in out
    assert "token does not hold" not in out
    assert exec_posts(pve_requests) == []


@pytest.mark.parametrize(("status", "reply", "reasons"), [
    # A long message proves the 300-character cut: the reason ends at the cut, before the marker.
    (500, {"message": "guest agent refused " + "x" * 400 + "END-OF-LONG-MESSAGE"}, ["guest agent refused"]),
    (400, ARRAY_REFUSAL, ["Parameter verification failed", "type check ('array') failed"]),
])
def test_a_command_the_agent_refuses_to_start_fails_the_run_after_the_summary(tmp_path, status, reply, reasons):
    rc, out, pve_requests, _ = run(tmp_path, exec_status=status, exec_reply=reply)
    assert rc != 0, out
    assert len(exec_posts(pve_requests)) == 7
    assert '"started": false' in out
    assert f'"submit_status": {status}' in out
    for reason in reasons:
        assert reason in out
    assert "END-OF-LONG-MESSAGE" not in out
    messages = re.findall(r'"submit_message": "((?:[^"\\]|\\.)*)"', out)
    assert messages, out
    assert all(len(json.loads(f'"{m}"')) <= 300 for m in messages)
    assert "commands not started or not exited" in out
    assert out.index('"started": false') < out.index("commands not started or not exited")
