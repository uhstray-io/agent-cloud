"""renew-internal-certs.yml and the node leaf classes (AC-1313): the vLLM and image servers' leaves, the
vLLM host's lifecycle client leaf and the gateway's upstream client leaf. Admitted and renewed with
their host while their switch is off, skipped while they hold no certificate, refused when in use
without one. Runs the playbook for real, in test_renew_internal_certs.py's World.
"""

import json
import os
from pathlib import Path

import pytest
from fake_http import refused_port
from test_renew_internal_certs import DUE, ZONE, World, _current_serial, _gateway, _refused, _thread

UPSTREAM_SAN = f"upstream.gateway.{ZONE}"
VLLM_SAN, IMAGE_SAN, LIFECYCLE_SAN = f"vllm-primary.{ZONE}", f"image-primary.{ZONE}", f"lifecycle.vllm.{ZONE}"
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
    assert _proofs(out)["vllm-server"]["proof"] == "not checked: vllm_tls is off"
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

def _listener(world, frozen=False):
    """Serves the vllm-server leaf in `current` (or, `frozen`, the one it started with) and asks for
    no client certificate. `handshakes` counts what reached it."""
    scratch = world.tmp / "node-scratch"
    scratch.mkdir(exist_ok=True)
    world.node_handshakes = []
    return _thread(_gateway(world.ca, world.leaves["vllm-server"], [], scratch, frozen, True, world.node_handshakes))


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
                                              "verified by name against the bundle")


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


def test_in_use_client_leaves_are_renewed_with_no_proof_text_yet(world):
    world.leaves["agw-upstream"]["reload"] = "restart"
    world.place(vllm_server=DUE, agw_upstream=DUE)
    with _listener(world) as listener:
        rc, out = world.run(host_over=_hosts(world, {"vllm_tls": True, "vllm_tls_require_client": True,
                                                     "vllm_port": listener.server_port}))
    assert rc == 0, out
    proofs = _proofs(out)
    assert proofs["vllm-lifecycle"] | {"serial": "", "not_after": 0, "remaining_seconds": 0} == {
        "leaf": "vllm-lifecycle", "host": "head", "profile": "client", "serial": "", "not_after": 0,
        "remaining_seconds": 0, "renewed": True, "proof": ""}
    assert proofs["agw-upstream"]["renewed"] is True and proofs["agw-upstream"]["proof"] == ""
