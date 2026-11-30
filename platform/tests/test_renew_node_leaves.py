"""renew-internal-certs.yml and the node leaf classes (AC-1313): the vLLM and image servers' leaves, the
vLLM host's lifecycle client leaf and the gateway's upstream client leaf. Admitted and renewed with
their host while their switch is off, skipped while they hold no certificate, refused when in use
without one. A switched-off server leaf's files and address are checked; one that demands a client
certificate is proven with its host's own client leaf, and the gateway's upstream leaf by the gateway's
restart and at the address it dials. Runs the playbook for real, in
test_renew_internal_certs.py's World, and the two proof scripts on their own.
"""

import datetime
import errno
import json
import os
import re
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import playbook_yaml
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fake_http import refused_port, serve
from test_renew_internal_certs import (
    DUE,
    FRESH,
    PLAYBOOK,
    ZONE,
    World,
    _ca,
    _current_serial,
    _gateway,
    _nocert_script,
    _place,
    _PlainHTTP,
    _refused,
    _server_ctx,
    _thread,
)

UPSTREAM_SAN = f"upstream.gateway.{ZONE}"
VLLM_SAN, IMAGE_SAN, LIFECYCLE_SAN = f"vllm-primary.{ZONE}", f"image-primary.{ZONE}", f"lifecycle.vllm.{ZONE}"
OFF_PROOF = "files checked; the declared address serves no TLS: vllm_tls is off"
SKIPPED = "skipped, first issued by Issue Internal Leaf (Dev)"
RESTART = ["restart", "agentgateway"]
VLLM_SHAPE = ("vllm-server: the vLLM server leaf is admitted only as the vllm_primary_svc host's own "
              "(vllm_server_leaf, reload none, dir leaf_certs_dir/<leaf>, SAN vllm_tls_server_name, "
              "vllm_bind and vllm_port declared)")
IMAGE_SHAPE = ("image-server: the image server server leaf is admitted only as the image_primary_svc host's own "
               "(image_server_leaf, reload none, dir leaf_certs_dir/<leaf>, SAN image_tls_server_name, "
               "image_bind and image_port declared)")
LIFECYCLE = "vllm-lifecycle: the vLLM client leaf is admitted only beside its server leaf; it needs "
UPSTREAM = "agw-upstream: the gateway upstream client leaf is admitted only in its own shape; it needs "


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    for name, host, profile, san, certs in [
            ("vllm-server", "head", "server", VLLM_SAN, "head/certs"),
            ("vllm-lifecycle", "head", "client", LIFECYCLE_SAN, "head/certs"),
            ("image-server", "second", "server", IMAGE_SAN, "second/certs"),
            ("agw-upstream", "gw", "client", UPSTREAM_SAN, "gw/certs")]:
        w.leaves[name] = {"name": name, "host": host, "dir": str(tmp_path / certs / name),
                          "profile": profile, "sans": [san], "reload": "none"}
    return w


def _hosts(world, head=None, second=None, gw=None) -> dict:
    """The node hosts' inventory, every switch off. The declared ports refuse connections. An
    override of `...` leaves the variable undeclared."""
    def made(base, over):
        return {k: v for k, v in {**base, **(over or {})}.items() if v is not ...}
    return {
        "vllm_primary_svc": {"head": made({"leaf_certs_dir": str(world.tmp / "head/certs"),
                                           "vllm_bind": "127.0.0.1", "vllm_port": refused_port()}, head)},
        "image_primary_svc": {"second": made({"leaf_certs_dir": str(world.tmp / "second/certs"),
                                              "image_bind": "127.0.0.1", "image_port": refused_port()}, second)},
        "agentgateway_svc": {"gw": made({}, gw)},
    }


def _absent(world, *names):
    for name in names:
        os.unlink(Path(world.leaves[name]["dir"]) / "current")


def _signed_sans(world) -> list:
    return sorted(c["sans"][0] for c in world.signed())


def _proofs(out) -> dict:
    """The recorded result of each leaf (set_stats, printed under CUSTOM STATS)."""
    [line] = [x for x in out.splitlines() if '"renewal"' in x]
    return {x["leaf"]: x for x in json.loads(line[line.index("{"):])["renewal"]["leaves"]}


# ── Admission ──────────────────────────────────────────────────────────────────

def test_four_fresh_leaves_with_every_switch_off_are_admitted_and_left_alone(world):
    world.place()
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert world.signed() == [] and world.reloads() == []
    for name, cls in [("vllm-server", "vllm-server"), ("vllm-lifecycle", "node-client"),
                      ("image-server", "image-server"), ("agw-upstream", "gateway-upstream")]:
        assert f"{name} ({cls}): serial" in out
        assert _proofs(out)[name]["proof"] == "left alone"


@pytest.mark.parametrize("change,head,second,text", [
    (None, {"vllm_bind": ...}, {}, VLLM_SHAPE),
    (None, {"vllm_bind": None}, {}, VLLM_SHAPE),
    (None, {"vllm_bind": "  "}, {}, VLLM_SHAPE),
    (None, {"vllm_port": ...}, {}, VLLM_SHAPE),
    (None, {"vllm_port": ""}, {}, VLLM_SHAPE),
    (None, {}, {"image_bind": ...}, IMAGE_SHAPE),
    (None, {"leaf_certs_dir": ...}, {}, VLLM_SHAPE),
    (None, {}, {"leaf_certs_dir": ...}, IMAGE_SHAPE),
    # Blank: the dir is then exactly "<blank>/<leaf>", so only the blank condition refuses it.
    (lambda lv, tmp: lv["image-server"].update(dir="/image-server"), {}, {"leaf_certs_dir": ""}, IMAGE_SHAPE),
    (lambda lv, tmp: lv["vllm-server"].update(dir=str(tmp / "elsewhere/vllm-server")), {}, {}, VLLM_SHAPE),
    (lambda lv, tmp: lv["vllm-server"].update(reload="restart"), {}, {}, VLLM_SHAPE),
    (lambda lv, tmp: lv["vllm-server"].update(sans=[f"other.{ZONE}"]), {}, {}, VLLM_SHAPE),
    (lambda lv, tmp: lv["vllm-lifecycle"].update(host="gw"), {}, {}, LIFECYCLE + "a host in vllm_primary_svc"),
    (lambda lv, tmp: lv["vllm-lifecycle"].update(host="second", dir=str(tmp / "second/certs/vllm-lifecycle")), {}, {},
     LIFECYCLE + "a host in vllm_primary_svc"),
    (lambda lv, tmp: lv.pop("vllm-server"), {}, {},
     LIFECYCLE + "vllm-server (vllm_server_leaf) declared as a server leaf on the same host"),
    (lambda lv, tmp: lv["vllm-lifecycle"].update(dir=str(tmp / "elsewhere/vllm-lifecycle")), {}, {},
     LIFECYCLE + "dir leaf_certs_dir/vllm-lifecycle"),
    (lambda lv, tmp: lv["vllm-lifecycle"].update(reload="restart"), {}, {}, LIFECYCLE + "reload none"),
    (lambda lv, tmp: lv["vllm-lifecycle"].update(profile="server"), {}, {}, LIFECYCLE + "profile client"),
    (lambda lv, tmp: lv["agw-upstream"].update(host="caddy"), {}, {}, UPSTREAM + "the one agentgateway_svc host"),
    (lambda lv, tmp: lv["agw-upstream"].update(profile="server"), {}, {}, UPSTREAM + "profile client"),
    (lambda lv, tmp: lv["agw-upstream"].update(reload="caddy reload --force"), {}, {},
     UPSTREAM + "reload none or restart"),
    (None, {"vllm_tls": True, "vllm_tls_require_client": True}, {},
     UPSTREAM + "reload restart while vllm_tls_require_client is on on head"),
    (lambda lv, tmp: lv["agw-upstream"].update(reload="restart"), {"vllm_tls_require_client": True}, {},
     "head: vllm_tls_require_client is on while vllm_tls is off"),
    (lambda lv, tmp: [lv.pop(n) for n in ("vllm-server", "vllm-lifecycle", "agw-upstream")],
     {"vllm_tls_require_client": True}, {}, "head: vllm_tls_require_client is on while vllm_tls is off"),
], ids=["bind-undeclared", "bind-null", "bind-blank", "port-undeclared", "port-blank", "image-bind-undeclared",
        "certs-dir-undeclared", "image-certs-dir-undeclared", "certs-dir-blank", "dir-elsewhere", "reload-restart",
        "san-missing", "lifecycle-on-gateway", "lifecycle-on-second", "lifecycle-without-server",
        "lifecycle-dir-elsewhere", "lifecycle-reload-restart", "lifecycle-server-profile", "upstream-off-gateway",
        "upstream-server-profile", "upstream-caddy-reload", "upstream-reload-none-required", "require-without-tls",
        "require-without-tls-no-leaf"])
def test_a_node_leaf_outside_its_declared_shape_is_refused_before_issuance(world, change, head, second, text):
    world.place(agw_server=DUE, vllm_server=DUE)
    leaves = {k: dict(v) for k, v in world.leaves.items()}
    if change:
        change(leaves, world.tmp)
    rc, out = world.run(leaves=list(leaves.values()), host_over=_hosts(world, head, second))
    # The first error, and not one of another leaf's that the same change also caused.
    _refused(world, out, rc, "Nothing was issued. " + text)


@pytest.mark.parametrize("heads", [0, 2])
def test_the_upstream_leaf_needs_exactly_one_head_host(world, heads):
    world.place(agw_upstream=DUE)
    hosts = _hosts(world)
    [(_name, head)] = hosts.pop("vllm_primary_svc").items()
    leaves = dict(world.leaves)
    if heads:
        hosts["vllm_primary_svc"] = {"head": head, "head2": head}
    else:
        del leaves["vllm-server"], leaves["vllm-lifecycle"]
    rc, out = world.run(leaves=list(leaves.values()), host_over=hosts)
    _refused(world, out, rc,
             f"Nothing was issued. {UPSTREAM}exactly one vllm_primary_svc host (there are {heads})")


# ── Renewed with the host while the switch is off ──────────────────────────────

def test_with_the_switches_off_a_due_server_leaf_renews_every_leaf_on_its_host(world):
    world.place(vllm_server=DUE)
    before = world.serials()
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    after = world.serials()
    assert {n for n in before if after[n] != before[n]} == {"vllm-server", "vllm-lifecycle"}
    assert _signed_sans(world) == [LIFECYCLE_SAN, VLLM_SAN]
    assert world.reloads() == []
    assert _proofs(out)["vllm-server"]["proof"] == OFF_PROOF
    assert _proofs(out)["vllm-lifecycle"]["proof"] == "not checked: vllm_tls_require_client is off"


def test_a_due_client_leaf_renews_its_host_too(world):
    world.place(vllm_lifecycle=DUE)
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert _signed_sans(world) == [LIFECYCLE_SAN, VLLM_SAN]


def test_the_upstream_leaf_is_renewed_while_the_gateway_listener_tls_is_off(world):
    world.place(agw_upstream=DUE, agw_server=DUE, agw_verifier=DUE)
    before = world.serials()
    rc, out = world.run(host_over=_hosts(world, gw={"agw_listener_tls": False}))
    assert rc == 0, out
    after = world.serials()
    assert {n for n in before if after[n] != before[n]} == {"agw-upstream"}
    assert world.reloads() == [], "the reload of a leaf that takes no part was run"
    proofs = _proofs(out)
    assert proofs["agw-upstream"]["proof"] == "not checked: vllm_tls_require_client is off"
    assert proofs["agw-server"]["proof"] == "not in use: gateway listener TLS off, left alone"


@pytest.mark.parametrize("gw_tls", [True, False])
def test_the_upstream_leaf_with_reload_restart_restarts_the_gateway_once(world, gw_tls):
    world.leaves["agw-upstream"]["reload"] = "restart"
    world.leaves["agw-server"]["reload"] = "none"
    world.place(agw_upstream=DUE)
    rc, out = world.run(host_over=_hosts(world, gw={"agw_listener_tls": gw_tls}))
    assert rc == 0, out
    assert UPSTREAM_SAN in _signed_sans(world)
    assert world.reloads() == [RESTART]


def test_the_upstream_leaf_with_reload_none_restarts_nothing(world):
    world.leaves["agw-server"]["reload"] = "none"
    world.place(agw_upstream=DUE)
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert UPSTREAM_SAN in _signed_sans(world)
    assert world.reloads() == []


# ── No current certificate ─────────────────────────────────────────────────────

def test_an_absent_leaf_is_not_issued_with_its_host(world):
    world.place(vllm_server=DUE)
    _absent(world, "vllm-lifecycle")
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert _signed_sans(world) == [VLLM_SAN]
    assert SKIPPED in out
    done = _proofs(out)["vllm-lifecycle"]
    assert done["renewed"] is False
    assert done["proof"] == "skipped: no current certificate, first issued by Issue Internal Leaf (Dev)"


def test_an_absent_leaf_alone_is_not_a_trigger(world):
    world.place()
    _absent(world, "image-server")
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert world.signed() == []
    assert f"image-server (image-server): no current certificate (No such file or directory): {SKIPPED}" in out


def test_an_absent_upstream_leaf_neither_triggers_nor_restarts(world):
    world.leaves["agw-upstream"]["reload"] = "restart"
    world.leaves["agw-server"]["reload"] = "none"
    world.place(agw_server=DUE)
    _absent(world, "agw-upstream")
    rc, out = world.run(host_over=_hosts(world))
    assert rc == 0, out
    assert UPSTREAM_SAN not in _signed_sans(world) and len(world.signed()) == 2
    assert world.reloads() == []


_IN_USE = [
    ("vllm-server", {"vllm_tls": True}, {}),
    ("image-server", {}, {"image_server_tls": True}),
    ("vllm-lifecycle", {"vllm_tls": True, "vllm_tls_require_client": True}, {}),
    ("agw-upstream", {"vllm_tls": True, "vllm_tls_require_client": True}, {}),
]


@pytest.mark.parametrize("mode", [{}, {"check": True}, {"tags": "verify"}], ids=["nothing-due", "check", "verify"])
@pytest.mark.parametrize("name,head,second", _IN_USE, ids=[c[0] for c in _IN_USE])
def test_a_leaf_in_use_with_no_current_certificate_fails_the_run(world, name, head, second, mode):
    world.leaves["agw-upstream"]["reload"] = "restart"
    world.place()
    _absent(world, name)
    rc, out = world.run(host_over=_hosts(world, head, second), extra={"renew_proof_retries": 1}, **mode)
    assert rc != 0
    assert (f"'Refuse a leaf in use with no current certificate' failed: In use with no current certificate: "
            f"{name} ({world.leaves[name]['dir']}). Issue it with Issue Internal Leaf (Dev).") in out, out
    assert world.signed() == [] and world.reloads() == []


def test_a_leaf_in_use_with_no_certificate_does_not_stop_its_hosts_other_leaves(world):
    world.leaves["agw-upstream"]["reload"] = "restart"
    world.place(vllm_server=DUE)
    _absent(world, "vllm-lifecycle")
    rc, out = world.run(host_over=_hosts(world, {"vllm_tls": True, "vllm_tls_require_client": True}))
    assert rc != 0
    # The carried failure, not the task's banner, which every run prints.
    assert ("'Refuse a leaf in use with no current certificate' failed: In use with no current certificate: "
            f"vllm-lifecycle ({world.leaves['vllm-lifecycle']['dir']}). "
            "Issue it with Issue Internal Leaf (Dev).") in out
    assert _signed_sans(world) == [VLLM_SAN]


# ── A server leaf in use is proven on its declared address ─────────────────────

def _listener(world, frozen=False, leaf="vllm-server", demand=False, trust=None):
    """Serves `leaf` in `current` (or, `frozen`, the one it started with). Asks for no client
    certificate unless `demand`, admitting the lifecycle leaf's SAN; `trust` is the CA it verifies
    one against (default the world's). `handshakes` counts what reached it."""
    scratch = world.tmp / "node-scratch"
    scratch.mkdir(exist_ok=True)
    world.node_handshakes = []
    return _thread(_gateway(trust or world.ca, world.leaves[leaf], [LIFECYCLE_SAN], scratch, frozen, not demand,
                            world.node_handshakes))


@pytest.mark.parametrize("bind", ["127.0.0.1", "0.0.0.0"])
def test_a_server_leaf_in_use_is_proven_on_its_declared_bind_and_port(world, bind):
    world.place(vllm_server=DUE)
    before = _current_serial(world.leaves["vllm-server"])
    with _listener(world) as listener:
        rc, out = world.run(host_over=_hosts(world, {"vllm_tls": True, "vllm_bind": bind,
                                                     "vllm_port": listener.server_port}))
    assert rc == 0, out
    assert _current_serial(world.leaves["vllm-server"]) != before
    assert world.node_handshakes, "the proof never connected to the declared port"
    proofs = _proofs(out)
    assert proofs["vllm-server"]["proof"] == ("vLLM listener served the expected serial, "
                                              "verified by name against the bundle; "
                                              "a client without a certificate is served")


def test_a_listener_still_serving_the_old_leaf_fails_the_run(world):
    world.place(vllm_server=DUE)
    with _listener(world, frozen=True) as listener:
        rc, out = world.run(extra={"renew_proof_retries": 1},
                            host_over=_hosts(world, {"vllm_tls": True, "vllm_port": listener.server_port}))
    assert rc != 0
    assert world.node_handshakes
    assert "head: 'Prove OPA serves the new server leaf, and each other self-reloading listener its own' failed" in out


def test_the_proof_connects_to_the_declared_bind_not_the_loopback_fallback(world):
    world.place(vllm_server=DUE)
    with _listener(world) as listener:
        rc, out = world.run(extra={"renew_proof_retries": 1},
                            host_over=_hosts(world, {"vllm_tls": True, "vllm_bind": "::1",
                                                     "vllm_port": listener.server_port}))
    assert rc != 0
    assert "head: 'Prove OPA serves the new server leaf, and each other self-reloading listener its own' failed" in out
    assert world.node_handshakes == []


# ── The switch-off probe script ────────────────────────────────────────────────

def _probe_script():
    return playbook_yaml.load(PLAYBOOK.parent / "vars/renew-node-probe.yml")["_renew_tls_probe"]


def _probe(port, script=None, addr="127.0.0.1", name="localhost"):
    r = subprocess.run([sys.executable, "-c", script or _probe_script(), addr, str(port), name],
                       check=False, capture_output=True, text=True, timeout=30)
    assert r.stderr == ""
    assert r.returncode == (0 if r.stdout.startswith("CLEAR ") else 1), r.stdout
    return r.stdout


def _reset(sock):
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    sock.close()


@contextmanager
def _raw(behave):
    """A TCP listener that runs `behave(sock)` on each connection, then closes it. Yields
    (port, connections), one entry per connection accepted."""
    seen = []

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            seen.append(1)
            behave(self.request)

    with _thread(socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)) as server:
        yield server.server_address[1], seen


def _answers(data):
    """Reads the ClientHello, so the close that follows is a FIN, then answers `data`."""
    def behave(sock):
        sock.recv(65536)
        sock.sendall(data)
    return behave


def test_the_probe_passes_a_refused_port():
    assert _probe(refused_port()) == "CLEAR refused\n"


@pytest.mark.parametrize("behave,line", [
    (_answers(b""), "CLEAR closed"),
    (lambda sock: (sock.recv(65536), _reset(sock)), "CLEAR closed"),
    (_answers(b"HTTP/1.1 400 Bad Request\r\n\r\n"), "CLEAR not TLS"),
    (_answers(b"H"), "CLEAR not TLS"),
    (_answers(b"\x16\x02"), "CLEAR not TLS"),
    (_answers(b"\x15\x02"), "CLEAR not TLS"),
    (_answers(b"\x17\x03"), "CLEAR not TLS"),
    (_answers(b"\x15\x03\x03\x00\x02\x02\x28"), "TLS alert"),
    (_answers(b"\x15"), "TLS alert"),
    (_answers(b"\x16"), "TLS handshake"),
], ids=["close", "reset", "http", "one-byte", "0x16-other", "0x15-other", "0x17", "alert", "one-0x15", "one-0x16"])
def test_the_probe_names_what_the_address_answered(behave, line):
    with _raw(behave) as (port, seen):
        assert _probe(port) == line + "\n"
    assert len(seen) == 1, "more than one connection"


@pytest.mark.parametrize("error", ["ConnectionResetError", "BrokenPipeError"])
def test_the_probe_passes_a_close_while_it_is_sending(error):
    broken = f"import socket\ndef _s(*a):\n    raise {error}()\nsocket.socket.sendall = _s\n" + _probe_script()
    with _raw(lambda sock: None) as (port, _seen):
        assert _probe(port, broken) == "CLEAR closed\n"


def test_the_probe_fails_a_tls_listener_and_presents_no_certificate(tmp_path):
    ca = _ca(tmp_path)
    leaf = {"dir": str(tmp_path / "gw"), "sans": ["localhost"], "profile": "server"}
    _place(ca, leaf, FRESH)
    ctx = _server_ctx(leaf)
    ctx.verify_mode = ssl.CERT_OPTIONAL
    ctx.load_verify_locations(cadata=ca["bundle"])
    peers = []

    def behave(sock):
        tls = ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False)
        try:
            tls.do_handshake()
        except OSError:
            pass  # the probe leaves after two bytes
        try:
            peers.append(tls.getpeercert())
        except ValueError:
            peers.append(None)
        tls.close()

    with _raw(behave) as (port, seen):
        assert _probe(port) == "TLS handshake\n"
        deadline = time.monotonic() + 10
        while not peers and time.monotonic() < deadline:
            time.sleep(0.01)
    assert len(seen) == 1 and not any(peers) and len(peers) == 1


def test_the_probe_fails_a_silent_listener():
    cut = _probe_script().replace("LIMIT = 10", "LIMIT = 1")
    assert cut != _probe_script()
    with _raw(lambda sock: threading.Event().wait(5)) as (port, seen):
        assert _probe(port, cut) == "ERROR no answer\n"
    assert len(seen) == 1


def test_the_probe_dials_one_address_once():
    with _raw(_answers(b"\x16\x03")) as (port, seen):
        prefix = ("import socket\ndef _g(*a, **k):\n    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', "
                  f"('127.0.0.1', p)) for p in ({refused_port()}, {port})]\nsocket.getaddrinfo = _g\n")
        assert _probe(port, prefix + _probe_script()) == "CLEAR refused\n"
    assert seen == []


@pytest.mark.parametrize("code", [errno.EHOSTUNREACH, errno.ENETUNREACH])
def test_the_probe_fails_an_unreachable_address(code):
    prefix = ("import socket\ndef _c(*a, **k):\n    raise OSError(" + str(code) + ", 'x')\n"
              "socket.socket.connect = _c\n")
    assert _probe(refused_port(), prefix + _probe_script()) == "ERROR unreachable\n"


@pytest.mark.parametrize("port,addr,line", [
    ("nope", "127.0.0.1", "ERROR ValueError"),
    ("", "127.0.0.1", "ERROR ValueError"),
    ("0", "127.0.0.1", "ERROR ValueError"),
    ("65536", "127.0.0.1", "ERROR ValueError"),
    ("1", "no-such-host.invalid", "ERROR gaierror"),
], ids=["word", "empty", "zero", "too-large", "unresolvable"])
def test_the_probe_fails_an_address_it_cannot_use(port, addr, line):
    assert _probe(port, addr=addr) == line + "\n"


def test_the_node_proof_scripts_never_print_a_key():
    assert "key.pem" not in _probe_script() and "PRIVATE" not in _probe_script()
    for task in playbook_yaml.tasks(playbook_yaml.load(PLAYBOOK.parent / "tasks/prove-node-server-leaf.yml")):
        assert "no_log" not in task, task.get("name")


# ── The prover, in its address form ────────────────────────────────────────────

NODE = f"node.{ZONE}"


@pytest.fixture
def node(tmp_path):
    ca = _ca(tmp_path)
    leaf = {"dir": str(tmp_path / "gw"), "sans": [NODE], "profile": "server"}
    _place(ca, leaf, FRESH)
    return ca, leaf


def _prove(port, ca, *pair, name=NODE, script=None):
    r = subprocess.run([sys.executable, "-c", script or _nocert_script(), "127.0.0.1", str(port), name,
                        str(ca["dir"] / "bundle.crt"), *map(str, pair)],
                       check=False, capture_output=True, text=True, timeout=30)
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, r.stdout.strip()


def _client(ca, at: Path) -> tuple:
    leaf = {"dir": str(at), "sans": [f"c.{ZONE}"], "profile": "client"}
    _place(ca, leaf, FRESH)
    return at / "current/cert.pem", at / "current/key.pem"


def _serial_of(line) -> int:
    return int(re.fullmatch(r"SERVED [0-9]+ serial=([0-9A-F]+)", line)[1], 16)


def test_the_prover_verifies_a_name_other_than_the_dialled_address_and_prints_the_serial(node, tmp_path):
    ca, leaf = node
    with _thread(_gateway(ca, leaf, [], tmp_path, cert_optional=True)) as server:
        rc, line = _prove(server.server_port, ca)
        wrong = _prove(server.server_port, ca, name=f"other.{ZONE}")
    assert rc == 0 and line.startswith("SERVED 401 ") and _serial_of(line) == _current_serial(leaf), line
    assert wrong == (1, "ERROR server not verified: SSLCertVerificationError")


def test_the_prover_is_refused_without_and_served_with_a_client_leaf(node, tmp_path):
    ca, leaf = node
    pair = _client(ca, tmp_path / "c")
    with _thread(_gateway(ca, leaf, [f"c.{ZONE}"], tmp_path)) as server:
        refused = _prove(server.server_port, ca)
        rc, line = _prove(server.server_port, ca, *pair)
    assert refused[0] == 0 and refused[1].startswith("REFUSED "), refused
    assert rc == 0 and line.startswith("SERVED 401 ") and _serial_of(line) == _current_serial(leaf), line


@pytest.mark.parametrize("version,alert", [(ssl.TLSVersion.TLSv1_2, "handshake"),
                                           (ssl.TLSVersion.TLSv1_3, "after handshake")], ids=["1.2", "1.3"])
def test_a_client_leaf_of_a_foreign_ca_is_an_error(node, tmp_path, version, alert):
    ca, leaf = node
    (tmp_path / "foreign").mkdir()
    pair = _client(_ca(tmp_path / "foreign"), tmp_path / "c")
    ctx = _server_ctx(leaf, version)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=ca["bundle"])
    with serve(_PlainHTTP, ssl_context=ctx) as url:
        rc, line = _prove(urlsplit(url).port, ca, *pair)
    assert rc == 1 and line == f"ERROR {alert}: SSLError TLSV1_ALERT_UNKNOWN_CA", line


@pytest.mark.parametrize("method,where", [("do_handshake", "handshake"), ("recv", "after handshake"),
                                          ("sendall", "after request")])
def test_a_reset_is_an_error_at_every_point(node, tmp_path, method, where):
    # Injected: macOS reports the reset of a real listener as an end of file.
    ca, leaf = node
    script = (f"import ssl\ndef _r(*a, **k):\n    raise ConnectionResetError()\nssl.SSLSocket.{method} = _r\n"
              + _nocert_script())
    with _thread(_gateway(ca, leaf, [], tmp_path, cert_optional=True)) as server:
        assert _prove(server.server_port, ca, script=script) == (1, f"ERROR {where}: ConnectionResetError")


def test_a_client_leaf_that_cannot_be_loaded_is_an_error_before_any_connection(node, tmp_path):
    ca, _leaf = node
    cert, _key = _client(ca, tmp_path / "c")
    (tmp_path / "bad.pem").write_text("not a key")
    with _raw(lambda sock: None) as (port, seen):
        assert _prove(port, ca, cert, tmp_path / "absent.pem") == (1, "ERROR no client leaf: FileNotFoundError")
        assert _prove(port, ca, cert, tmp_path / "bad.pem") == (1, "ERROR no client leaf: SSLError")
    assert seen == []


# ── A server leaf whose switch is off ──────────────────────────────────────────

VERIFY = {"tags": "verify"}


def _answered(port, name="vllm-server", var="vllm_tls", host="head", ip="127.0.0.1"):
    return (f"{name}: {ip}:{port} answered TLS handshake while {var} is off on {host}; "
            f"turn {var} on once the listener serves this leaf.")


def _run_errors(out) -> list:
    """Each host's carried failure (set_stats)."""
    [line] = [x for x in out.splitlines() if '"renewal"' in x]
    return json.loads(line[line.index("{"):])["renewal"]["errors"]


@pytest.mark.parametrize("mode", [{}, VERIFY], ids=["renewed", "verify"])
def test_off_plain_http_passes(world, mode):
    world.place(vllm_server=DUE)
    with serve(_PlainHTTP) as url:
        rc, out = world.run(host_over=_hosts(world, {"vllm_port": urlsplit(url).port}), **mode)
    assert rc == 0, out
    assert _proofs(out)["vllm-server"]["proof"] == OFF_PROOF


def test_off_a_tls_listener_fails_the_run_naming_the_switch(world):
    world.place(vllm_server=DUE)
    with _listener(world) as listener:
        rc, out = world.run(host_over=_hosts(world, {"vllm_port": listener.server_port}))
    assert rc != 0
    assert len(world.node_handshakes) == 1
    [error] = _run_errors(out)
    assert error == ("head: 'Refuse TLS, or no answer, at the address of a switched-off server leaf' failed: "
                     + _answered(listener.server_port))
    assert _signed_sans(world) == [LIFECYCLE_SAN, VLLM_SAN], "the checks run after issuance"


def test_off_the_image_server_names_its_own_switch(world):
    world.place(image_server=DUE)
    with _listener(world, leaf="image-server") as listener:
        rc, out = world.run(host_over=_hosts(world, second={"image_port": listener.server_port}))
    assert rc != 0
    [error] = _run_errors(out)
    assert error.endswith("failed: " + _answered(listener.server_port, "image-server", "image_server_tls", "second"))


def test_off_a_silent_listener_fails_the_run_naming_the_address(world):
    world.place(vllm_server=DUE)
    with _raw(lambda sock: threading.Event().wait(15)) as (port, _seen):
        rc, out = world.run(host_over=_hosts(world, {"vllm_port": port}))
    assert rc != 0
    [error] = _run_errors(out)
    assert error.endswith(f"failed: vllm-server: 127.0.0.1:{port} gave ERROR no answer; "
                          "the switch-off check needs an answer, a refusal or a close.")


def test_off_a_wildcard_bind_is_asked_on_loopback(world):
    world.place()
    # `::` dialled as itself would reach ::1, where nothing listens, and pass.
    with _listener(world) as listener:
        rc, out = world.run(tags="verify", host_over=_hosts(world, {"vllm_bind": "::",
                                                                    "vllm_port": listener.server_port}))
    assert rc != 0
    [error] = _run_errors(out)
    assert error.endswith("failed: " + _answered(listener.server_port))


def _loose_mode(world, leaf):
    os.chmod(Path(leaf["dir"]) / "current/key.pem", 0o644)


def _other_key(world, leaf):
    key = ec.generate_private_key(ec.SECP256R1())
    (Path(leaf["dir"]) / "current/key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def _client_profile(world, leaf):
    os.unlink(Path(leaf["dir"]) / "current")
    _place(world.ca, {**leaf, "profile": "client"}, FRESH)


@pytest.mark.parametrize("spoil,wrong", [
    (_loose_mode, {"key_mode": "0o644"}),
    (_other_key, {"key_matches": False}),
    (_client_profile, {"verifies_sslclient": True, "verifies_sslserver": False}),
], ids=["key-mode", "key-of-another", "client-profile"])
def test_off_files_that_are_not_the_declared_leaf_fail_a_verify_run(world, spoil, wrong):
    world.place()
    spoil(world, world.leaves["vllm-server"])
    rc, out = world.run(tags="verify", host_over=_hosts(world))
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith("head: 'Refuse a switched-off server leaf that is not what its declaration says' failed: "
                            "vllm-server does not match its server declaration: ")
    # The whole inspection, from the task's own failure (the carried one is cut): wrong only where spoiled.
    seen = re.search(r'"msg": "vllm-server does not match its server declaration: (\{.*?\})"', out)[1]
    good = {"current": True, "key_matches": True, "key_mode": "0o600", "verifies_sslclient": False,
            "verifies_sslserver": True}
    for key, value in {**good, **wrong}.items():
        assert re.search(rf"'{key}': '?{value}'?[,}}]", seen), f"{key} in {seen}"


@pytest.mark.parametrize("mode", [{}, {"check": True}], ids=["nothing-due", "check"])
def test_off_nothing_is_asked_when_nothing_is_proven(world, mode):
    world.place(**({"vllm_server": DUE} if mode else {}))
    with _listener(world) as listener:
        rc, out = world.run(host_over=_hosts(world, {"vllm_port": listener.server_port}), **mode)
    assert rc == 0, out
    assert world.node_handshakes == []
    assert _proofs(out)["vllm-server"]["proof"] == ("check mode" if mode else "left alone")


# ── A server leaf in use whose row can demand a client certificate ─────────────

DEMAND = "Refuse a listener whose client certificate demand is not the declared one"
OWN_CLIENT = "Prove the listener serves the new server leaf to its host's own client leaf"
SHARED = "Prove OPA serves the new server leaf, and each other self-reloading listener its own"


def _required(world, listener, **head):
    world.leaves["agw-upstream"]["reload"] = "restart"
    return _hosts(world, {"vllm_tls": True, "vllm_tls_require_client": True, "vllm_port": listener.server_port, **head})


def _demand_error(port, line, value):
    return (rf"head: '{DEMAND}' failed: vllm-server: 127\.0\.0\.1:{port} gave {line} to a client without a certificate "
            rf"while vllm_tls_require_client is {value} on head\.")


def test_require_off_a_listener_that_demands_a_certificate_fails(world):
    world.place(vllm_server=DUE)
    with _listener(world, demand=True) as listener:
        rc, out = world.run(host_over=_hosts(world, {"vllm_tls": True, "vllm_port": listener.server_port}),
                            extra={"renew_proof_retries": 1})
    assert rc != 0
    [error] = _run_errors(out)
    assert re.fullmatch(_demand_error(listener.server_port, r"REFUSED \w+", "False"), error), error


@pytest.mark.parametrize("bind", ["127.0.0.1", "::"])
def test_require_on_the_lifecycle_leaf_proves_the_listener(world, bind):
    world.place(vllm_server=DUE)
    with _listener(world, demand=True) as listener:
        rc, out = world.run(host_over=_required(world, listener, vllm_bind=bind))
    assert rc == 0, out
    proofs = _proofs(out)
    assert proofs["vllm-server"]["proof"] == (
        "vLLM listener served the expected serial to vllm-lifecycle, verified by name against the bundle; "
        "a client without a certificate is refused")
    assert proofs["vllm-lifecycle"]["renewed"] is True
    assert proofs["vllm-lifecycle"]["proof"] == (
        "presented to the vLLM listener and accepted; the same connection without it is refused")
    # The shared proof says nothing about a listener that demands a certificate: it skips this leaf.
    shared = out.split(f"TASK [{SHARED}]", 1)[1].split("TASK [", 1)[0]
    assert "vllm-server" not in shared


def test_require_on_a_verify_run_says_so(world):
    world.place()
    with _listener(world, demand=True) as listener:
        rc, out = world.run(host_over=_required(world, listener), tags="verify",
                            leaves=[v for k, v in world.leaves.items() if k != "agw-upstream"])
    assert rc == 0, out
    for name in ("vllm-server", "vllm-lifecycle"):
        assert _proofs(out)[name]["proof"].startswith("verified in use: ")
    assert world.signed() == []


def test_require_on_a_listener_that_serves_everyone_fails(world):
    world.place(vllm_server=DUE)
    with _listener(world) as listener:
        rc, out = world.run(host_over=_required(world, listener), extra={"renew_proof_retries": 1})
    assert rc != 0
    [error] = _run_errors(out)
    assert re.fullmatch(_demand_error(listener.server_port, r"SERVED 401 serial=[0-9A-F]+", "True"), error), error


def test_require_on_a_listener_still_serving_the_old_leaf_fails(world):
    world.place(vllm_server=DUE)
    old = _current_serial(world.leaves["vllm-server"])
    with _listener(world, frozen=True, demand=True) as listener:
        rc, out = world.run(host_over=_required(world, listener), extra={"renew_proof_retries": 1})
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith(f"head: '{OWN_CLIENT}' failed"), error
    served = re.search(r"SERVED 401 serial=([0-9A-F]+)", out)
    assert served and int(served[1], 16) == old, out


def test_require_on_a_listener_that_rejects_the_lifecycle_leaf_fails(world):
    (world.tmp / "foreign").mkdir()
    world.place(vllm_server=DUE)
    with _listener(world, demand=True, trust=_ca(world.tmp / "foreign")) as listener:
        rc, out = world.run(host_over=_required(world, listener), extra={"renew_proof_retries": 1})
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith(f"head: '{OWN_CLIENT}' failed"), error
    assert "ERROR after handshake: SSLError TLSV1_ALERT_UNKNOWN_CA" in out


# ── The gateway's upstream client leaf ─────────────────────────────────────────

ADDR = "192.0.2.7"
READY = "Prove the gateway is ready after its restart"
STARTED = "Refuse a gateway that did not start after the swap of its upstream leaf"
PRESENTED = "Prove the upstream answers a request that presents the leaf"
UNPRESENTED = "Refuse an upstream that does not refuse a request without the leaf"
DEPLOY = "platform/services/agentgateway/deployment"

# The gateway host's engine: the two containers the proof asks about, and a restart that moves the
# start time. Anything else is handed to the world's engine, which also records the restart.
GW_ENGINE = """#!{python}
import datetime, json, os, sys
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:1] == ["inspect"] and "agentgateway-db" in args:
    print("agw_net ")
elif args == ["inspect", "agentgateway", "--format",
              '{{{{(index .NetworkSettings.Networks "agw_net").IPAddress}}}}']:
    print({addr!r})
elif args == ["inspect", "--format", "{{{{json .State.StartedAt}}}}", "agentgateway"]:
    sys.stdout.write(open({started!r}).read())
elif args == ["exec", "agentgateway-db", "wget", "-q", "-O", "-", "-T", "5",
              "http://{addr}:19001/healthz/ready"]:
    sys.exit(0 if {ready!r} else 1)
else:
    if args == ["restart", "agentgateway"]:
        with open({started!r}, "w") as f:
            f.write(json.dumps(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f789Z")))
    os.execv({engine!r}, [{engine!r}] + args)
"""


def _moment(**ago) -> str:
    """A start time as podman prints one: nanoseconds and an offset."""
    zone = datetime.timezone(-datetime.timedelta(hours=7))
    at = datetime.datetime.now(zone) - datetime.timedelta(**ago)
    return json.dumps(at.strftime("%Y-%m-%dT%H:%M:%S.%f123-07:00"))


class Upstream:
    """The gateway host with its engine and its deployment directory. Every other leaf of the head
    host is left undeclared, so the head host proves nothing of its own."""

    def __init__(self, world, started, ready=True):
        self.world = world
        self.log = world.tmp / "gw-engine.log"
        started_file = world.tmp / "gw-started"
        started_file.write_text(started)
        self.engine = world.tmp / "gw-engine"
        self.engine.write_text(GW_ENGINE.format(python=sys.executable, log=str(self.log), addr=ADDR, ready=ready,
                                                started=str(started_file), engine=str(world.engine)))
        self.engine.chmod(0o755)
        deploy = world.tmp / "gw-monorepo" / DEPLOY
        deploy.mkdir(parents=True)
        shutil.copy(PLAYBOOK.parents[2] / DEPLOY / "gateway-addr.sh", deploy)
        world.leaves["agw-upstream"]["reload"] = "restart"
        world.leaves["agw-server"]["reload"] = "none"

    def run(self, listener, on=True, head=None, url=None, **kw):
        port = listener.server_port
        gw = {"container_engine": str(self.engine), "local_monorepo_dir": str(self.world.tmp / "gw-monorepo"),
              "monorepo_deploy_path": DEPLOY, "agw_upstream_base_url": url or f"https://127.0.0.1:{port}"}
        hosts = _hosts(self.world, {"vllm_tls": on, "vllm_tls_require_client": on, **(head or {})}, gw=gw)
        leaves = [v for k, v in self.world.leaves.items() if not k.startswith(("vllm-", "image-"))]
        return self.world.run(host_over=hosts, leaves=leaves, **kw)

    def calls(self) -> list:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def inspected(self) -> list:
        return [c for c in self.calls() if c[:1] == ["inspect"]]


def _upstream_proof(listener) -> str:
    return (f"gateway ready, started after the swap; presented to 127.0.0.1:{listener.server_port} and answered, "
            "refused without it; the leaf the process presents is not read")


ONCE = {"extra": {"renew_proof_retries": 1}}


def test_the_renewed_upstream_leaf_is_proven_after_one_restart(world):
    world.place(agw_upstream=DUE)
    up = Upstream(world, _moment(days=30))
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener)
    assert rc == 0, out
    assert world.reloads() == [RESTART]
    done = _proofs(out)["agw-upstream"]
    assert done["renewed"] is True and done["proof"] == _upstream_proof(listener)
    # The proof follows the restart, with the leaf and then without it.
    assert len(world.node_handshakes) == 2
    calls = up.calls()
    assert calls.index(RESTART) < min(i for i, c in enumerate(calls) if c[:1] == ["inspect"])


def test_verify_proves_the_upstream_leaf_in_place_and_restarts_nothing(world):
    world.place()
    up = Upstream(world, _moment())
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, tags="verify")
    assert rc == 0, out
    assert world.reloads() == [] and world.signed() == []
    assert RESTART not in up.calls()
    assert _proofs(out)["agw-upstream"]["proof"] == "verified in use: " + _upstream_proof(listener)


@pytest.mark.parametrize("started,line", [(_moment(hours=1), "STARTED_BEFORE_SWAP"), ("", "ERROR JSONDecodeError")],
                         ids=["before-swap", "unreadable"])
def test_a_gateway_not_started_after_the_swap_fails_a_verify_run(world, started, line):
    world.place()
    up = Upstream(world, started)
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert error == (f"gw: '{STARTED}' failed: agw-upstream: the start of the gateway container gave {line}; "
                     "the container agentgateway must be restarted to present this leaf.")
    assert RESTART not in up.calls()
    assert world.node_handshakes == []


def test_a_gateway_that_is_not_ready_fails(world):
    world.place()
    up = Upstream(world, _moment(), ready=False)
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith(f"gw: '{READY}' failed"), error
    assert world.node_handshakes == []


def test_an_upstream_that_demands_no_certificate_fails(world):
    world.place()
    up = Upstream(world, _moment())
    with _listener(world) as listener:
        rc, out = up.run(listener, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert re.fullmatch(rf"gw: '{UNPRESENTED}' failed: agw-upstream: 127\.0\.0\.1:{listener.server_port} gave "
                        r"SERVED 401 serial=[0-9A-F]+ to a client without a certificate; only a refusal proves the "
                        r"leaf\.", error), error
    assert len(world.node_handshakes) == 2, "the request with the leaf did not pass first"


def test_an_upstream_that_trusts_another_ca_fails(world):
    (world.tmp / "foreign").mkdir()
    world.place()
    up = Upstream(world, _moment())
    with _listener(world, demand=True, trust=_ca(world.tmp / "foreign")) as listener:
        rc, out = up.run(listener, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith(f"gw: '{PRESENTED}' failed"), error
    assert "ERROR after handshake: SSLError TLSV1_ALERT_UNKNOWN_CA" in out


def test_an_upstream_of_another_name_fails(world):
    world.place()
    up = Upstream(world, _moment())
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, head={"vllm_tls_server_name": f"other.{ZONE}"}, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert error.startswith(f"gw: '{PRESENTED}' failed"), error
    assert "ERROR server not verified: SSLCertVerificationError" in out


@pytest.mark.parametrize("url", [..., "http://127.0.0.1:8000"], ids=["unset", "http"])
def test_an_upstream_url_that_is_not_https_is_refused_by_name(world, url):
    world.place()
    up = Upstream(world, _moment())
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, url=url, tags="verify", **ONCE)
    assert rc != 0
    [error] = _run_errors(out)
    assert error == ("gw: 'Refuse a gateway upstream that is not an https URL' failed: agw_upstream_base_url on gw "
                     "must be an https:// URL while vllm_tls_require_client is on on head; "
                     "agw-upstream is proven at the address it names.")
    assert up.inspected() == [] and world.node_handshakes == []


@pytest.mark.parametrize("mode", [{}, VERIFY], ids=["renewed", "verify"])
def test_with_the_switch_off_the_upstream_leaf_is_not_proven(world, mode):
    world.place(agw_upstream=DUE)
    up = Upstream(world, "")
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, on=False, url=..., **mode)
    assert rc == 0, out
    assert up.inspected() == [] and world.node_handshakes == []
    assert _proofs(out)["agw-upstream"]["proof"] == "not checked: vllm_tls_require_client is off"


@pytest.mark.parametrize("mode", [{}, {"check": True}], ids=["nothing-due", "check"])
def test_the_upstream_leaf_is_not_proven_when_nothing_is_proven(world, mode):
    world.place(**({"agw_upstream": DUE} if mode else {}))
    up = Upstream(world, "")
    with _listener(world, demand=True) as listener:
        rc, out = up.run(listener, **mode)
    assert rc == 0, out
    assert up.calls() == [] and world.node_handshakes == []
    assert _proofs(out)["agw-upstream"]["proof"] == ("check mode" if mode else "left alone")


def _upstream_tasks():
    return playbook_yaml.load(PLAYBOOK.parent / "tasks/prove-gateway-upstream.yml")


SWAP = 1_700_000_000 * 10**9 + 500_000_000  # 2023-11-14T22:13:20.5Z


@pytest.mark.parametrize("started,line", [
    ('"2023-11-14T22:13:20.500001Z"', "STARTED_AFTER_SWAP"),
    ('"2023-11-14T22:13:21Z"', "STARTED_AFTER_SWAP"),
    ('"2023-11-14T15:13:20.6-07:00"', "STARTED_AFTER_SWAP"),
    ('"2023-11-14T22:13:20.5Z"', "STARTED_BEFORE_SWAP"),
    ('"2023-11-14T22:13:20.500000999Z"', "STARTED_BEFORE_SWAP"),
    ('"2023-11-14T23:13:20.6+01:30"', "STARTED_BEFORE_SWAP"),
    ('"0001-01-01T00:00:00Z"', "STARTED_BEFORE_SWAP"),
    ('"2023-11-14T22:13:21"', "ERROR AttributeError"),
    ('"2023-13-14T22:13:21Z"', "ERROR ValueError"),
    ("[]", "ERROR TypeError"),
    ("not json", "ERROR JSONDecodeError"),
], ids=["just-after", "no-fraction", "offset", "equal", "cut-to-equal", "offset-before", "never-started", "no-zone",
        "no-month", "not-a-string", "not-json"])
def test_the_start_is_compared_with_the_swap_of_the_link(tmp_path, started, line):
    (tmp_path / "serial").mkdir()
    (tmp_path / "current").symlink_to("serial")
    os.utime(tmp_path / "current", ns=(SWAP, SWAP), follow_symlinks=False)
    assert _start(tmp_path, started) == line


def test_a_current_that_is_not_a_link_is_an_error(tmp_path):
    (tmp_path / "current").mkdir()
    assert _start(tmp_path, '"2099-01-01T00:00:00Z"') == "ERROR ValueError"
    assert _start(tmp_path / "absent", '"2099-01-01T00:00:00Z"') == "ERROR FileNotFoundError"


def _start(directory, started) -> str:
    script = _upstream_tasks()[0]["vars"]["_up_start_check"]
    r = subprocess.run([sys.executable, "-c", script, str(directory)], input=started,
                       check=False, capture_output=True, text=True, timeout=30)
    assert r.stderr == ""
    assert r.returncode == (0 if r.stdout == "STARTED_AFTER_SWAP\n" else 1), r.stdout
    return r.stdout.strip()


def test_the_upstream_proof_hides_nothing_it_prints():
    for task in playbook_yaml.tasks(_upstream_tasks()):
        assert "no_log" not in task, task.get("name")
