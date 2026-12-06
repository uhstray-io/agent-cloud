"""renew-internal-certs.yml, run for real (openspec production-internal-ca tasks 6.1 and 6.2).

Every inventory host (CA, gateway, Caddy, o11y) uses the local connection. The playbook's own
issuance path runs: keys and requests are made by openssl on the "consumer", a stub container
engine signs them with a test intermediate (cryptography) and records reloads and restarts, and
the placement and the `current` swap are the real ones. Around it, in this process:

- the issuer-password read from OpenBao replaced by a fixed synthetic value (the issuance
  task's own tests own that read; the test suites carry no OpenBao client library): the
  playbook and its task files run from a copy in the test directory, with that one task
  swapped, exactly as test_issue_internal_leaf.py lifts it;
- a TLS "gateway" that requires a client certificate from the test CA, admits only allowlisted
  SANs (403 otherwise), answers a keyless request 401, and serves its server leaf from
  `current/` on every connection (or, "frozen", the leaf it started with);
- a TLS "Caddy" on its HTTPS port answering two routes (the inference route and the gateway
  UI's) each with a chosen status, recording what it was asked;
- a Loki that records every push.

The gateway's server-leaf name is resolved to loopback for the probe path's `uri` call by a
`sitecustomize` on PYTHONPATH (the deploy's interim hosts line does this in production). Runs
through harness_sandbox, so no write leaves the test directory. All values are synthetic.
"""

import datetime
import json
import os
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import harness_sandbox
import playbook_yaml
import pytest
import seed_harness
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fake_http import SHUTDOWN_POLL_SECONDS, DrainingHandler, refused_port, serve

PLAYBOOK = playbook_yaml.REPO / "platform/playbooks/renew-internal-certs.yml"
TEMPLATES = playbook_yaml.REPO / "platform/semaphore/templates.yml"
ZONE = "dc1.example.internal"
ROUTE = "inference.example.test"
ADMIN = "admin.inference.example.test"
ISSUER_PW = {"server": "synthetic-issuer-server-pw", "client": "synthetic-issuer-client-pw"}
NOW = datetime.datetime.now(datetime.UTC)
DAY = datetime.timedelta(days=1)
HIDDEN_MARKER = "synthetic_hidden_failure_marker"
# The interim line Deploy agentgateway places (tasks/agw-probe-resolution.yml); renewal only reads it.
HOSTS_LINE = f"127.0.0.1 gateway.{ZONE} # agent-cloud-managed: agw-probe (interim, task 7.2)\n"
FRESH = (NOW - DAY, NOW + 29 * DAY)      # 29 of 30 days left: outside the window
DUE = (NOW - 25 * DAY, NOW + 5 * DAY)    # 5 of 30 days left: inside the last third


def _copy_playbook(tmp: Path, password_fails: bool = False) -> Path:
    """The playbook and its task files, with the issuer-password read made a fixed value (or,
    `password_fails`, a hidden failure whose message names HIDDEN_MARKER)."""
    dest = tmp / "pb"
    shutil.copytree(playbook_yaml.REPO / "platform/playbooks/tasks", dest / "tasks")
    shutil.copy(PLAYBOOK, dest / PLAYBOOK.name)
    # The run's first play, imported by name next to the playbook.
    shutil.copy(PLAYBOOK.parent / playbook_yaml.OVERRIDE_GUARD, dest / playbook_yaml.OVERRIDE_GUARD)
    # What the plays load with vars_files: the self-reloading listener table, the leaf inspector and
    # the node probe.
    shutil.copytree(PLAYBOOK.parent / "vars", dest / "vars")
    issue = dest / "tasks/issue-internal-leaf.yml"
    tasks = yaml.safe_load(issue.read_text())
    swapped = 0
    for task in tasks:
        for i, inner in enumerate(task.get("block", [])):
            if inner["name"] == "Read the issuing provisioner's password":
                task["block"][i] = {"name": inner["name"], "no_log": True, "ansible.builtin.set_fact": {
                    "_leaf_issuer_pw": ("{{ " + HIDDEN_MARKER + " }}") if password_fails
                    else "synthetic-issuer-{{ _leaf.profile }}-pw"}}
                swapped += 1
    assert swapped == 1, "the issuer-password task was not found to swap"
    issue.write_text(yaml.safe_dump(tasks, sort_keys=False))
    return dest / PLAYBOOK.name


# ── A test CA ──────────────────────────────────────────────────────────────────

def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca(tmp: Path) -> dict:
    root_key, int_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    def build(subject, issuer, key, signer, path_len):
        return (x509.CertificateBuilder().subject_name(_name(subject)).issuer_name(_name(issuer))
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(NOW - 30 * DAY).not_valid_after(NOW + 365 * DAY)
                .add_extension(x509.BasicConstraints(ca=True, path_length=path_len), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False)
                .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                             content_commitment=False, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False,
                                             encipher_only=False, decipher_only=False), critical=True)
                .sign(signer, hashes.SHA256()))
    root = build("Test Root", "Test Root", root_key, root_key, 1)
    inter = build("Test Intermediate", "Test Root", int_key, root_key, 0)
    d = tmp / "ca"
    d.mkdir()
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM).decode()  # noqa: E731
    (d / "int.crt").write_text(pem(inter))
    (d / "int.key").write_bytes(int_key.private_bytes(serialization.Encoding.PEM,
                                                      serialization.PrivateFormat.PKCS8,
                                                      serialization.NoEncryption()))
    (d / "bundle.crt").write_text(pem(root) + pem(inter))
    return {"dir": d, "inter": inter, "int_key": int_key, "bundle": pem(root) + pem(inter)}


def _sign(ca, key_or_pub, sans, profile, validity):
    eku = ExtendedKeyUsageOID.SERVER_AUTH if profile == "server" else ExtendedKeyUsageOID.CLIENT_AUTH
    pub = key_or_pub.public_key() if hasattr(key_or_pub, "public_key") else key_or_pub
    return (x509.CertificateBuilder().subject_name(_name(sans[0])).issuer_name(ca["inter"].subject)
            .public_key(pub).serial_number(x509.random_serial_number())
            .not_valid_before(validity[0]).not_valid_after(validity[1])
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(pub), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca["int_key"].public_key()),
                           critical=False)
            .sign(ca["int_key"], hashes.SHA256()))


def _place(ca, leaf: dict, validity) -> str:
    """A leaf as issuance leaves it: <dir>/<SERIAL>/{cert,key}.pem, `current` -> SERIAL, and the
    bundle beside the leaf directory. Returns the serial."""
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _sign(ca, key, leaf["sans"], leaf["profile"], validity)
    d = Path(leaf["dir"])
    serial = format(cert.serial_number, "X")
    serial = serial if len(serial) % 2 == 0 else "0" + serial
    (d / serial).mkdir(parents=True)
    (d / serial / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (d / serial / "key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                           serialization.PrivateFormat.PKCS8,
                                                           serialization.NoEncryption()))
    os.chmod(d / serial / "key.pem", 0o600)
    (d / "current").symlink_to(serial)
    (d.parent / "step-ca-bundle.crt").write_text(ca["bundle"])
    return serial


def _current_serial(leaf) -> int:
    pem = (Path(leaf["dir"]) / "current" / "cert.pem").read_bytes()
    return x509.load_pem_x509_certificate(pem).serial_number


# ── The stub engine: signing, the intermediate, reloads and restarts ───────────

STUB = """#!{python}
import datetime, json, sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ExtendedKeyUsageOID
ca = {ca!r}
args = sys.argv[1:]
log = open({log!r}, "a")
if args[:3] == ["exec", "-i", "step-ca"]:
    pw, csr = sys.stdin.read().split("\\n", 1)
    profile = args[-1].split("-", 1)[1]
    req = x509.load_pem_x509_csr(csr.encode())
    inter = x509.load_pem_x509_certificate(open(ca + "/int.crt", "rb").read())
    key = serialization.load_pem_private_key(open(ca + "/int.key", "rb").read(), None)
    eku = ExtendedKeyUsageOID.SERVER_AUTH if profile == "server" else ExtendedKeyUsageOID.CLIENT_AUTH
    now = datetime.datetime.now(datetime.timezone.utc)
    san = req.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    cert = (x509.CertificateBuilder().subject_name(req.subject).issuer_name(inter.subject)
            .public_key(req.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=1)).not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(san, critical=False).add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(req.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    log.write(json.dumps({{"sign": profile, "pw": pw, "sans": [n.value for n in san]}}) + "\\n")
    sys.stdout.write(cert.public_bytes(serialization.Encoding.PEM).decode())
elif args[:3] == ["exec", "step-ca", "cat"]:
    # The CA-bundle read names the root too: answer root then intermediate (bundle.crt).
    sys.stdout.write(open(ca + ("/bundle.crt" if "/home/step/certs/root_ca.crt" in args else "/int.crt")).read())
elif args[:1] == ["restart"] or (args[:1] == ["exec"] and "reload" in args):
    log.write(json.dumps({{"reload": args}}) + "\\n")
else:
    log.write(json.dumps({{"unexpected": args}}) + "\\n")
    sys.exit(2)
"""


# ── In-process servers ─────────────────────────────────────────────────────────

@contextmanager
def _thread(server):
    t = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": SHUTDOWN_POLL_SECONDS}, daemon=True)
    t.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


class _TLSServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, context_for, handler):
        self.context_for = context_for
        super().__init__(("127.0.0.1", 0), handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        try:
            return self.context_for().wrap_socket(sock, server_side=True), addr
        except (ssl.SSLError, OSError):
            sock.close()
            raise


def _gateway(ca, server_leaf, allowed, scratch: Path, frozen=False, cert_optional=False, handshakes=None):
    """`cert_optional`: a listener that does not demand a client certificate and answers a
    request without one 401, the shape a probe proof must not accept."""
    d = Path(server_leaf["dir"])
    held = {}
    def load():
        cur = d / "current"
        held["files"] = ((cur / "cert.pem").read_bytes(), (cur / "key.pem").read_bytes())
    if frozen:
        load()  # the leaf it started with, whatever is swapped in later
    def context():
        if handshakes is not None:
            handshakes.append(1)
        if not frozen:
            load()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        cert_f, key_f = scratch / ".gw-cert.pem", scratch / ".gw-key.pem"
        cert_f.write_bytes(held["files"][0])
        key_f.write_bytes(held["files"][1])
        ctx.load_cert_chain(cert_f, key_f)
        ctx.verify_mode = ssl.CERT_OPTIONAL if cert_optional else ssl.CERT_REQUIRED
        ctx.load_verify_locations(cadata=ca["bundle"])
        return ctx

    class Handler(DrainingHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):  # noqa: N802
            peer = self.connection.getpeercert()
            sans = [v for k, v in (peer or {}).get("subjectAltName", ()) if k == "DNS"]
            status = 401 if (set(sans) & set(allowed) or not peer) else 403
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return _TLSServer(context, Handler)


def _caddy(ca, tmp: Path, status: dict, asked: list):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _sign(ca, key, [ROUTE, ADMIN], "server", (NOW - DAY, NOW + 30 * DAY))
    cert_f, key_f = tmp / ".caddy-cert.pem", tmp / ".caddy-key.pem"
    cert_f.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_f.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    def context():
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert_f, key_f)
        return ctx

    class Handler(DrainingHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):  # noqa: N802
            host = self.headers.get("Host")
            asked.append((host, self.path))
            ok = host in status and self.headers.get("Authorization", "").startswith("Bearer ")
            self.send_response(status[host] if ok else 400)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return _TLSServer(context, Handler)


def _loki_handler(pushes: list):
    class Handler(DrainingHandler):
        def log_message(self, *_a):
            pass

        def do_POST(self):  # noqa: N802
            pushes.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(204)
            self.end_headers()

    return Handler


@contextmanager
def _o11y_tls_receiver(ca, server_leaf, scratch: Path, client_behaviors=None, server_frames=None,
                       split_reads=False, expect_ack=True, server_alpn=("h2",), observed_requests=None):
    """Small TLS 1.3 / HTTP2 fixture for the o11y-specific renewal proof."""
    d = Path(server_leaf["dir"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(d / "current/cert.pem", d / "current/key.pem")
    context.verify_mode = ssl.CERT_REQUIRED if client_behaviors is None else ssl.CERT_NONE
    context.load_verify_locations(cadata=ca["bundle"])
    context.set_alpn_protocols(list(server_alpn))
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    listener.settimeout(0.2)
    port = listener.getsockname()[1]
    behaviors = list(client_behaviors or ["settings", "settings", "settings"])
    frames = list(server_frames or [b"\x00\x00\x00\x04\x00\x00\x00\x00\x00"] * len(behaviors))
    fixture_errors = []
    stop = threading.Event()

    def read_exact(sock, size):
        result = bytearray()
        while len(result) < size:
            chunk = sock.recv(size - len(result))
            if not chunk:
                break
            result.extend(chunk)
        return bytes(result)

    def _accept_loop():
        for behavior, frame in zip(behaviors, frames, strict=True):
            while not stop.is_set():
                try:
                    raw, _address = listener.accept()
                    break
                except TimeoutError:
                    continue
                except OSError:
                    return
            else:
                break
            if behavior == "plaintext_auth_alert":
                # A raw TLS alert without ServerHello/certificate must not prove refusal.
                raw.sendall(b"\x15\x03\x03\x00\x02\x02\x74")
                raw.close()
                continue
            try:
                with context.wrap_socket(raw, server_side=True) as tls:
                    tls.settimeout(2)
                    request = bytearray()
                    if behavior in ("early_data", "early_eof"):
                        if behavior == "early_data":
                            tls.sendall(b"x")
                        try:
                            request.extend(tls.recv(1))
                        except TimeoutError:
                            pass
                        if observed_requests is not None:
                            observed_requests.append(bytes(request))
                        continue
                    while len(request) < 33:
                        chunk = tls.recv(33 - len(request))
                        if not chunk:
                            break
                        request.extend(chunk)
                    if observed_requests is not None:
                        observed_requests.append(bytes(request))
                    if behavior == "settings":
                        if split_reads:
                            for byte in frame:
                                tls.sendall(bytes([byte]))
                        else:
                            tls.sendall(frame)
                        if expect_ack:
                            ack = read_exact(tls, 9)
                            if ack != b"\x00\x00\x00\x04\x01\x00\x00\x00\x00":
                                raise RuntimeError("client did not acknowledge valid SETTINGS")
                    elif behavior == "short":
                        tls.sendall(b"\x00\x00")
                    elif behavior == "unexpected":
                        tls.sendall(b"\x00\x00\x00\x01\x00\x00\x00\x00\x00")
                    elif behavior == "stall":
                        tls.recv(1)
            except (OSError, ssl.SSLError):
                raw.close()
            except RuntimeError as exc:
                fixture_errors.append(str(exc))
                raw.close()
        listener.close()

    thread = threading.Thread(target=_accept_loop, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=3)
        assert not thread.is_alive(), "TLS fixture thread did not stop"
        assert not fixture_errors, "; ".join(fixture_errors)


def _settings_frame(settings=(), *, stream_id=0, reserved=False):
    payload = b"".join(setting.to_bytes(2, "big") + value.to_bytes(4, "big")
                       for setting, value in settings)
    encoded_stream = stream_id | (0x80000000 if reserved else 0)
    return (len(payload).to_bytes(3, "big") + b"\x04\x00" +
            encoded_stream.to_bytes(4, "big") + payload)


# Shadowing the interpreter's own sitecustomize would drop what it does (Homebrew's adds its
# site-packages), so the next one on sys.path is run first.
SITECUSTOMIZE = f"""import os, socket, sys
_here = os.path.dirname(os.path.abspath(__file__))
for _p in sys.path:
    _f = os.path.join(_p or ".", "sitecustomize.py")
    if os.path.abspath(_p or ".") != _here and os.path.isfile(_f):
        exec(compile(open(_f).read(), _f, "exec"), {{"__file__": _f, "__name__": "sitecustomize"}})
        break
_gai = socket.getaddrinfo
def getaddrinfo(host, *a, **k):
    if isinstance(host, str) and host.endswith(".{ZONE}"):
        host = "127.0.0.1"
    return _gai(host, *a, **k)
socket.getaddrinfo = getaddrinfo
"""


# ── The world: declared leaves, placed certificates, inventory, a run ──────────

def _leaves(tmp: Path) -> dict:
    return {
        "agw-server": {"name": "agw-server", "host": "gw", "dir": str(tmp / "gw/certs/agw-server"),
                       "profile": "server", "sans": [f"vm01.gateway.{ZONE}", f"gateway.{ZONE}"], "reload": "restart"},
        "agw-verifier": {"name": "agw-verifier", "host": "gw", "dir": str(tmp / "gw/certs/agw-verifier"),
                         "profile": "client", "sans": [f"verifier.gateway.{ZONE}"], "reload": "none"},
        "caddy": {"name": "caddy", "host": "caddy", "dir": str(tmp / "caddy/certs/caddy"),
                  "profile": "client", "sans": [f"caddy.{ZONE}"], "reload": "caddy reload --force"},
    }


class World:
    def __init__(self, tmp: Path, password_fails: bool = False):
        self.tmp = tmp
        self.ca = _ca(tmp)
        self.leaves = _leaves(tmp)
        self.log = tmp / "engine.log"
        self.engine = tmp / "engine"
        self.engine.write_text(STUB.format(python=sys.executable, ca=str(self.ca["dir"]), log=str(self.log)))
        self.engine.chmod(0o755)
        (tmp / "site").mkdir()
        (tmp / "site/sitecustomize.py").write_text(SITECUSTOMIZE)
        self.pushes: list = []
        self.caddy_status = {ROUTE: 401, ADMIN: 302}
        self.caddy_asked: list = []
        self.gw_handshakes: list = []
        self.allowed = [f"verifier.gateway.{ZONE}", f"caddy.{ZONE}"]
        self.playbook = _copy_playbook(tmp, password_fails)

    def place(self, **validity):
        """Place each declared leaf with the validity named for it (default FRESH)."""
        for name, leaf in self.leaves.items():
            _place(self.ca, leaf, validity.get(name.replace("-", "_"), FRESH))

    def calls(self) -> list:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def run(self, *, check=False, extra=None, frozen=False, host_over=None, leaves=None, tags=None,
            cert_optional=False):
        host = {"ansible_connection": "local", "ansible_python_interpreter": sys.executable,
                "container_engine": str(self.engine)}
        with ExitStack() as stack:
            gw = stack.enter_context(_thread(_gateway(self.ca, self.leaves["agw-server"], self.allowed,
                                                      self.tmp, frozen, cert_optional, self.gw_handshakes)))
            caddy = stack.enter_context(_thread(_caddy(self.ca, self.tmp, self.caddy_status, self.caddy_asked)))
            loki_url = stack.enter_context(serve(_loki_handler(self.pushes)))
            hosts = {
                "step_ca_svc": {"ca": dict(host)},
                "agentgateway_svc": {"gw": {**host, "_agwr_hosts_file": str(self.tmp / "hosts"),
                                            "agw_listener_tls": True, "agw_bind": "127.0.0.1",
                                            "agw_port": str(gw.server_port), "agw_ui_enabled": False}},
                "caddy_svc": {"caddy": {**host, "inference_route_address": ROUTE,
                                        "caddy_https_port": str(caddy.server_port)}},
                "o11y_svc": {"o11y": {**host, "o11y_loki_bind": "127.0.0.1",
                                      "o11y_loki_port": str(urlsplit(loki_url).port)}},
            }
            for group, over in (host_over or {}).items():
                hosts.setdefault(group, {})
                for name, value in over.items():
                    if value is None:
                        hosts[group].pop(name, None)
                    else:
                        hosts[group][name] = {**hosts[group].get(name, host), **value}
            # site-config's shape: the declaration is a var of the group holding every host, NOT
            # of `all`, so the implicit localhost the planning play runs on cannot see it.
            group_vars = {"openbao_addr": "https://openbao.example.test", "dns_site": "dc1",
                          "dns_zone": "example.internal",
                          "internal_leaves": list(self.leaves.values()) if leaves is None else leaves}
            inv = {"all": {"children": {"agent_cloud": {
                "vars": group_vars, "children": {g: {"hosts": h} for g, h in hosts.items()}}}}}
            (self.tmp / "inv.yml").write_text(yaml.safe_dump(inv))
            hosts_file = self.tmp / "hosts"
            if not hosts_file.exists():
                hosts_file.write_text(HOSTS_LINE)
            args = {**seed_harness.ROLE, "renew_proof_retries": 2, "renew_proof_delay": 1, **(extra or {})}
            cmd = ["ansible-playbook", "-i", str(self.tmp / "inv.yml"), str(self.playbook), "-e", json.dumps(args),
                   *(["--check"] if check else []), *(["--tags", tags] if tags else [])]
            env = harness_sandbox.env_for(self.tmp)
            env.update(ANSIBLE_STDOUT_CALLBACK="default", PYTHONPATH=str(self.tmp / "site"))
            r = harness_sandbox.run(cmd, self.tmp, cwd=playbook_yaml.REPO, env=env, timeout=300)
        out = r.stdout + r.stderr
        for value in (*ISSUER_PW.values(), *seed_harness.NEVER_PRINTED, "PRIVATE KEY"):
            assert value not in out, f"{value[:14]}... reached the output"
        for leaf in self.leaves.values():
            for key in Path(leaf["dir"]).glob("*/key.pem"):
                body = key.read_text().splitlines()[1]
                assert body not in out, f"{leaf['name']}'s key reached the output"
        return r.returncode, out

    def serials(self) -> dict:
        return {n: _current_serial(leaf) for n, leaf in self.leaves.items()}

    def reloads(self) -> list:
        return [c["reload"] for c in self.calls() if "reload" in c]

    def signed(self) -> list:
        return [c for c in self.calls() if "sign" in c]

    def streams(self) -> list:
        return [s for _path, body in self.pushes for s in body["streams"]]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def _o11y_leaves(world):
    deployment = world.tmp / "o11y-agent-cloud/platform/services/o11y/deployment"
    certs = deployment / "certs"
    leaves = [
        {"name": "o11y-otlp-server", "host": "o11y", "dir": str(certs / "o11y-otlp-server"),
         "profile": "server", "sans": ["otlp.dc1.example.internal"], "reload": "none"},
        {"name": "o11y-journal", "host": "o11y", "dir": str(certs / "o11y-journal"),
         "profile": "client", "sans": ["journal.dc1.example.internal"], "reload": "none"},
        {"name": "o11y-inference-probe", "host": "o11y",
         "dir": str(world.tmp / "o11y-probe/certs/o11y-inference-probe"),
         "profile": "client", "sans": ["probe.dc1.example.internal"], "reload": "none"},
    ]
    serials = {leaf["name"]: _place(world.ca, leaf, FRESH) for leaf in leaves}
    return leaves, deployment, serials


# ── Threshold and the per-host decision ────────────────────────────────────────

def test_fresh_leaves_are_left_alone(world):
    world.place()
    before = world.serials()
    rc, out = world.run()
    assert rc == 0, out
    assert world.serials() == before
    assert world.signed() == [] and world.reloads() == []
    assert out.count("left alone") >= 3


def test_one_leaf_inside_its_window_renews_every_leaf_on_its_host_and_reloads_once(world):
    world.place(agw_verifier=DUE)
    before = world.serials()
    rc, out = world.run()
    assert rc == 0, out
    after = world.serials()
    assert after["agw-server"] != before["agw-server"] and after["agw-verifier"] != before["agw-verifier"]
    assert after["caddy"] == before["caddy"], "a host with no leaf in its window was renewed"
    assert sorted(c["sign"] for c in world.signed()) == ["client", "server"]
    # Each request was signed under its own profile's issuer password.
    assert all(c["pw"] == ISSUER_PW[c["sign"]] for c in world.signed())
    assert world.reloads() == [[ "restart", "agentgateway"]]


def test_a_missing_certificate_puts_its_host_in_the_window(world):
    world.place()
    for leaf in ("agw-server", "agw-verifier"):
        os.unlink(Path(world.leaves[leaf]["dir"]) / "current")
    rc, out = world.run(extra={"renew_proof_retries": 4})
    # The fresh gateway in this harness serves `current`, which is gone until issuance: it
    # proves the new leaf only after the swap, which is what the run waits for.
    assert rc == 0, out
    assert len(world.signed()) == 2


def test_the_caddy_host_reloads_once_for_two_leaves(world):
    second = {**world.leaves["caddy"], "name": "caddy-two", "dir": str(world.tmp / "caddy/certs/caddy-two"),
              "sans": [f"two.caddy.{ZONE}"]}
    world.leaves["caddy-two"] = second
    world.place(caddy=DUE)
    rc, out = world.run()
    assert rc == 0, out
    assert len(world.signed()) == 2
    reloads = world.reloads()
    assert len(reloads) == 1 and reloads[0][-3:] == ["--config", "/etc/caddy/Caddyfile", "--force"], reloads


def test_the_drill_threshold_renews_every_leaf(world):
    world.place()
    before = world.serials()
    rc, out = world.run(extra={"renew_threshold": "1"})
    assert rc == 0, out
    after = world.serials()
    assert all(after[n] != before[n] for n in before)
    assert sorted(r[0] for r in world.reloads()) == ["exec", "restart"]


def test_a_leaf_in_use_is_proven_with_its_new_serial(world):
    world.place(agw_server=DUE)
    rc, out = world.run()
    assert rc == 0, out
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    body = json.loads(run["values"][0][1])
    assert sorted(body["renewed"]) == ["agw-server", "agw-verifier"]


def test_renewal_never_escalates_nor_reads_the_sudo_password():
    # Ratchet: the daily renewal must not gain sudo or OpenBao dependencies; Deploy agentgateway
    # is the one hosts-line writer, renewal only reads (tasks/agw-probe-resolution.yml check-only).
    text = PLAYBOOK.read_text()
    assert "resolve-become-password" not in text
    assert "become: true" not in text
    inc = next(t for p in yaml.safe_load(text) for t in _walk(p.get("tasks", []))
               if "agw-probe-resolution" in str(t.get("ansible.builtin.include_tasks", "")))
    assert inc["vars"]["_agwr_check_only"] is True


def _walk(tasks):
    for t in tasks:
        yield t
        for key in ("block", "rescue", "always"):
            yield from _walk(t.get(key, []))


def test_the_proof_reads_the_hosts_line_and_writes_nothing(world):
    world.place(agw_server=DUE)
    rc, out = world.run()
    assert rc == 0, out
    assert (world.tmp / "hosts").read_text() == HOSTS_LINE


def test_a_missing_hosts_line_fails_the_proof_and_names_the_deploy(world):
    (world.tmp / "hosts").write_text("127.0.0.1 localhost\n")
    world.place(agw_server=DUE)
    rc, out = world.run()
    assert rc != 0
    assert "Run Deploy agentgateway" in out
    assert (world.tmp / "hosts").read_text() == "127.0.0.1 localhost\n"


# ── Proof failures fail the run, and still report ──────────────────────────────

def test_a_gateway_still_serving_the_old_leaf_fails_the_run(world):
    world.place(agw_server=DUE)
    rc, out = world.run(frozen=True, extra={"renew_proof_retries": 1})
    assert rc != 0
    assert "Prove the gateway serves the new server leaf" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


def test_a_per_call_leaf_the_gateway_refuses_fails_the_run(world):
    world.allowed = [f"caddy.{ZONE}"]
    world.place(agw_verifier=DUE)
    rc, out = world.run()
    assert rc != 0
    assert "Refuse a per-call client leaf the gateway did not admit" in out and "403" in out


def test_a_route_that_does_not_reach_the_upstream_fails_the_run(world):
    world.caddy_status[ROUTE] = 502
    world.place(caddy=DUE)
    rc, out = world.run(extra={"renew_proof_retries": 1})
    assert rc != 0
    assert "Prove one request through a Caddy route that presents the leaf" in out


def test_the_caddy_proof_asks_the_inference_route_for_401_by_default(world):
    world.place(caddy=DUE)
    rc, out = world.run()
    assert rc == 0, out
    assert set(world.caddy_asked) == {(ROUTE, "/v1/models")}
    assert f"{ROUTE} answered 401" in out


def test_the_caddy_proof_can_target_the_route_that_carries_the_leaf(world):
    # Before the gateway route switch only the UI route presents Caddy's leaf: the gateway's
    # OIDC redirect (302) is the status only a request across the mutual-TLS hop gets.
    world.caddy_status[ROUTE] = 502  # the inference route must not be what passes the proof
    world.place(caddy=DUE)
    proof = {"renew_caddy_proof_host": ADMIN, "renew_caddy_proof_status": 302, "renew_caddy_proof_path": "/ui"}
    rc, out = world.run(host_over={"caddy_svc": {"caddy": proof}})
    assert rc == 0, out
    assert set(world.caddy_asked) == {(ADMIN, "/ui")}
    assert f"{ADMIN} answered 302" in out


def test_a_caddy_proof_route_answering_another_status_fails_the_run(world):
    world.place(caddy=DUE)
    rc, out = world.run(host_over={"caddy_svc": {"caddy": {"renew_caddy_proof_host": ADMIN}}},
                        extra={"renew_proof_retries": 1})
    assert rc != 0, "302 from the UI route passed a proof that expects 401"
    assert "Prove one request through a Caddy route that presents the leaf" in out


def test_with_listener_tls_off_the_gateway_leaves_are_left_alone_and_never_counted(world):
    # Nothing presents or verifies the gateway leaves without listener TLS, so their use could
    # not be proven: they are not re-issued even inside their window, and the run is not a
    # renewal of them. Caddy's leaf, provable, still renews.
    world.place(agw_server=DUE, agw_verifier=DUE, caddy=DUE)
    before = world.serials()
    rc, out = world.run(host_over={"agentgateway_svc": {"gw": {"agw_listener_tls": False}}})
    assert rc == 0, out
    after = world.serials()
    assert after["agw-server"] == before["agw-server"] and after["agw-verifier"] == before["agw-verifier"]
    assert after["caddy"] != before["caddy"]
    assert [c["sans"] for c in world.signed()] == [[f"caddy.{ZONE}"]]
    assert [r[0] for r in world.reloads()] == ["exec"], "the gateway was restarted"
    assert out.count("not in use: gateway listener TLS off, left alone") >= 2
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "success"
    assert json.loads(run["values"][0][1])["renewed"] == ["caddy"]


def test_with_listener_tls_on_the_same_gateway_leaves_are_renewed(world):
    world.place(agw_server=DUE, agw_verifier=DUE)
    rc, out = world.run()
    assert rc == 0, out
    assert sorted(c["sign"] for c in world.signed()) == ["client", "server"]
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert sorted(json.loads(run["values"][0][1])["renewed"]) == ["agw-server", "agw-verifier"]


def test_a_probe_listener_that_does_not_demand_a_client_certificate_fails_the_proof(world):
    world.place(agw_verifier=DUE)
    rc, out = world.run(cert_optional=True)
    assert rc != 0
    assert "Prove the probe listener refuses a request without a client certificate" in out
    assert "SERVED 401" in out


def test_a_plain_probe_url_is_refused_with_listener_tls_on(world):
    world.place(agw_verifier=DUE)
    rc, out = world.run(host_over={"agentgateway_svc": {"gw": {"agw_verify_base_url": "http://127.0.0.1:4000"}}})
    _refused(world, out, rc, "must be https:// with the gateway's listener TLS on")


# ── --tags verify: prove what is in place, change nothing ──────────────────────

def test_a_verify_run_proves_every_leaf_in_use_and_issues_nothing(world):
    world.place(agw_server=DUE, agw_verifier=DUE, caddy=DUE)
    before = world.serials()
    rc, out = world.run(tags="verify")
    assert rc == 0, out
    assert world.serials() == before
    assert world.signed() == [] and world.reloads() == [] and world.pushes == []
    # The served-serial proof, the probe and the no-certificate request each reached the gateway.
    assert len(world.gw_handshakes) >= 3
    assert world.caddy_asked == [(ROUTE, "/v1/models")]
    assert out.count("verified in use") >= 3
    assert "probe path answered 401, refused without a client certificate" in out
    assert '"status": "success"' in out


def test_a_verify_run_fails_on_a_leaf_not_in_use(world):
    world.allowed = [f"caddy.{ZONE}"]
    world.place()
    rc, out = world.run(tags="verify")
    assert rc != 0
    assert "Refuse a per-call client leaf the gateway did not admit" in out
    assert world.signed() == [] and world.pushes == []


def test_a_hidden_task_failure_is_reported_by_name_only(tmp_path):
    world = World(tmp_path, password_fails=True)
    world.place(caddy=DUE)
    rc, out = world.run()
    assert rc != 0
    assert "caddy: 'Read the issuing provisioner's password' failed" in out
    # Ansible's own display of the hidden task's templating error is not this playbook's to
    # control; what the playbook carries onward (the failure, the stats, the Loki line) is.
    carried = [line for line in out.splitlines() if "did not finish" in line or '"renewal"' in line
               or "failed:" in line and "caddy:" in line]
    assert carried and not any(HIDDEN_MARKER in line for line in carried), carried
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "failure" and HIDDEN_MARKER not in run["values"][0][1]


# ── Refusals: nothing reaches the CA ───────────────────────────────────────────

def _refused(world, out, rc, text):
    assert rc != 0 and text in out, out
    assert world.signed() == [], "the CA was reached by a refused run"
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}], runs


@pytest.mark.parametrize("threshold", ["0", "0.0", "1.5", "-0.2", "a third"])
def test_a_threshold_outside_zero_to_one_is_refused(world, threshold):
    world.place(caddy=DUE)
    rc, out = world.run(extra={"renew_threshold": threshold})
    _refused(world, out, rc, "renew_threshold is the fraction")


@pytest.mark.parametrize("change,text", [
    (lambda lv: lv["agw-server"].update(host="caddy"), "a server leaf can be proven only as the gateway"),
    (lambda lv: lv["agw-server"].update(reload="caddy reload --force"), "a server leaf can be proven only"),
    (lambda lv: lv["agw-verifier"].update(reload="restart"), "no proof path for profile client"),
    (lambda lv: lv["caddy"].update(host="gw"), "a caddy-reloaded leaf must be on the one caddy_svc host"),
    (lambda lv: lv["agw-verifier"].update(host="caddy"), "a per-call client leaf is proven through the gateway probe"),
    (lambda lv: lv.pop("agw-verifier"), "the gateway server leaf is proven by connecting with the verifier"),
    (lambda lv: lv["caddy"].update(host="nowhere"), "its host nowhere is not in the inventory"),
    (lambda lv: lv["caddy"].update(name="agw-verifier"), "a leaf must be named, and declared once"),
], ids=["server-off-gateway", "server-caddy-reload", "client-restart", "caddy-leaf-off-caddy",
        "per-call-off-gateway", "no-verifier", "unknown-host", "duplicate-name"])
def test_a_leaf_with_no_proof_path_is_refused_before_any_issuance(world, change, text):
    world.place(agw_server=DUE, agw_verifier=DUE, caddy=DUE)
    leaves = {k: dict(v) for k, v in world.leaves.items()}
    change(leaves)
    rc, out = world.run(leaves=list(leaves.values()))
    _refused(world, out, rc, text)


def test_the_declaration_is_read_from_the_ca_host_not_the_planning_host(world):
    # A group var of the hosts' parent group, as in production: dry run 2511 read none of it
    # from localhost, reported "0 declared leaf/leaves" and passed.
    world.place()
    rc, out = world.run()
    assert rc == 0, out
    assert "3 declared leaf/leaves on gw, caddy" in out


def test_an_empty_declaration_is_refused_not_passed(world):
    world.place()
    rc, out = world.run(leaves=[])
    _refused(world, out, rc, "declares no leaf: there is nothing")


def test_two_per_call_leaves_on_one_host_are_refused(world):
    world.place(agw_verifier=DUE)
    extra = {**world.leaves["agw-verifier"], "name": "bench", "sans": [f"bench.gateway.{ZONE}"]}
    rc, out = world.run(leaves=[*world.leaves.values(), extra])
    _refused(world, out, rc, "more than one per-call client leaf")


def test_a_caddy_without_the_route_address_is_refused(world):
    world.place(caddy=DUE)
    rc, out = world.run(host_over={"caddy_svc": {"caddy": {"inference_route_address": ""}}})
    _refused(world, out, rc, "which must declare inference_route_address (or renew_caddy_proof_host)")


@pytest.mark.parametrize("over", [{"renew_caddy_proof_status": "ok"}, {"renew_caddy_proof_status": 999},
                                  {"renew_caddy_proof_path": "v1/models"}, {"renew_caddy_proof_path": "/a b"}],
                         ids=["status-word", "status-999", "relative-path", "path-space"])
def test_a_malformed_caddy_proof_is_refused(world, over):
    world.place(caddy=DUE)
    rc, out = world.run(host_over={"caddy_svc": {"caddy": over}})
    _refused(world, out, rc, "renew_caddy_proof_status an HTTP status")


# ── Check mode ─────────────────────────────────────────────────────────────────

def test_check_mode_reads_and_decides_but_writes_nothing(world):
    world.place(agw_server=DUE, agw_verifier=DUE, caddy=DUE)
    before = world.serials()
    tree = sorted(p.relative_to(world.tmp) for p in world.tmp.rglob("*") if "certs" in p.parts)
    rc, out = world.run(check=True)
    assert rc == 0, out
    assert world.serials() == before
    assert sorted(p.relative_to(world.tmp) for p in world.tmp.rglob("*") if "certs" in p.parts) == tree
    assert world.signed() == [] and world.reloads() == [] and world.pushes == []
    assert "host renews (check mode: nothing is issued)" in out


# ── The Loki contract the o11y alert rules select on ───────────────────────────

def test_the_lines_carry_exactly_the_alert_rules_labels(world):
    world.place(caddy=DUE)
    rc, out = world.run()
    assert rc == 0, out
    streams = world.streams()
    # Pushed through push-loki-lines.yml: the push API, and the run line in the LAST push.
    assert {path for path, _ in world.pushes} == {"/loki/api/v1/push"}
    assert [s["stream"]["kind"] for s in world.pushes[-1][1]["streams"]] == ["run"]
    certs = [s for s in streams if s["stream"]["kind"] == "cert"]
    labels = sorted((s["stream"]["role"], s["stream"]["host"], s["stream"]["leaf"]) for s in certs)
    assert labels == [("intermediate", "ca", "intermediate"), ("leaf", "caddy", "caddy"),
                      ("leaf", "gw", "agw-server"), ("leaf", "gw", "agw-verifier")]
    serials = world.serials()
    for s in certs:
        assert set(s["stream"]) == {"job", "kind", "role", "host", "leaf"}
        assert s["stream"]["job"] == "renew-internal-certs"
        [[ts, line]] = s["values"]
        body = json.loads(line)
        assert set(body) == {"not_after", "remaining_seconds", "serial"}
        assert isinstance(body["not_after"], int) and isinstance(body["remaining_seconds"], int)
        assert abs(body["not_after"] - body["remaining_seconds"] - int(ts) // 10**9) <= 1
        if s["stream"]["role"] == "leaf":
            assert int(body["serial"], 16) == serials[s["stream"]["leaf"]]
    caddy_line = json.loads(next(s for s in certs if s["stream"]["leaf"] == "caddy")["values"][0][1])
    assert caddy_line["remaining_seconds"] > 29 * 86400, "the renewed leaf's expiry was not the one pushed"
    [run] = [s for s in streams if s["stream"]["kind"] == "run"]
    assert run["stream"] == {"job": "renew-internal-certs", "kind": "run", "status": "success"}


def test_a_failed_host_pushes_only_the_certificates_it_read(world):
    world.place()
    Path(world.leaves["caddy"]["dir"], "current").unlink()
    (Path(world.leaves["caddy"]["dir"]) / "current").symlink_to("missing")
    world.caddy_status[ROUTE] = 502
    rc, out = world.run(extra={"renew_proof_retries": 1})
    assert rc != 0
    certs = {s["stream"]["leaf"] for s in world.streams() if s["stream"]["kind"] == "cert"}
    # The caddy leaf was issued (its host had no current certificate) and read again, so it is
    # reported with its new expiry even though the route proof failed.
    assert certs == {"agw-server", "agw-verifier", "caddy", "intermediate"}
    assert [s["stream"]["status"] for s in world.streams() if s["stream"]["kind"] == "run"] == ["failure"]


# ── Task 6.2: the schedule is code ─────────────────────────────────────────────

def test_the_template_runs_daily_from_dev_right_after_issue_internal_leaf():
    names = [t["name"] for t in yaml.safe_load(TEMPLATES.read_text())["templates"]]
    tpl = next(t for t in yaml.safe_load(TEMPLATES.read_text())["templates"]
               if t["name"] == "Renew Internal Certs (Dev)")
    assert names.index("Renew Internal Certs (Dev)") == names.index("Issue Internal Leaf (Dev)") + 1
    assert tpl["playbook"] == "platform/playbooks/renew-internal-certs.yml"
    assert tpl["repository"] == "agent-cloud dev" and "dev_variant" not in tpl
    minute, hour, dom, month, dow = tpl["schedule"]["cron"].split()
    assert minute.isdigit() and hour.isdigit() and (dom, month, dow) == ("*", "*", "*")


def test_the_proof_scripts_never_print_a_key():
    play_vars = {**playbook_yaml.plays(PLAYBOOK)[1]["vars"],
                 **yaml.safe_load((PLAYBOOK.parent / "vars/renew-node-probe.yml").read_text())}
    for name in ("_renew_reader", "_renew_server_prover", "_renew_o11y_tls_prover", "_renew_route_prover",
                 "_renew_nocert_prover", "_renew_tls_probe"):
        script = play_vars[name]
        assert "key.pem" not in script and "PRIVATE" not in script, name
    # No task in the renewal itself is hidden: secrets live only inside the issuance task.
    for path in (PLAYBOOK, *(PLAYBOOK.parent / "tasks").glob("prove-*.yml")):
        for task in playbook_yaml.tasks(playbook_yaml.load(path)):
            assert "no_log" not in task, task.get("name")


def test_o11y_tls_proof_requires_valid_client_http2_and_refuses_missing_and_foreign_clients(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    server_serial = _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    cert = Path(journal_leaf["dir"]) / "current/cert.pem"
    key = Path(journal_leaf["dir"]) / "current/key.pem"
    ca_bundle = Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"
    with _o11y_tls_receiver(ca, server_leaf, tmp_path) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(ca_bundle), str(cert), str(key)],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == f"O11Y_MTLS_PROVEN:{server_serial}"
    assert result.stderr == ""


@pytest.mark.parametrize(("reason", "phase", "expected_rc", "expected_stdout", "expected_diag"), [
    ("SSLV3_ALERT_BAD_CERTIFICATE", "AUTH_ALERT_READ", 0, "O11Y_MTLS_PROVEN:", ""),
    ("SSLV3_ALERT_CERTIFICATE_UNKNOWN", "AUTH_ALERT_READ", 0, "O11Y_MTLS_PROVEN:", ""),
    ("SSLV3_ALERT_UNSUPPORTED_CERTIFICATE", "AUTH_ALERT_READ", 1, "UNVERIFIED_NO_CLIENT_AUTH",
     "O11Y_MTLS_DIAG:NO_CLIENT_AUTH_ALERT_READ"),
    ("TLSV13_ALERT_CERTIFICATE_REQUIRED", "TLS_HANDSHAKE", 1, "UNVERIFIED_NO_CLIENT_AUTH",
     "O11Y_MTLS_DIAG:NO_CLIENT_TLS_HANDSHAKE"),
])
def test_o11y_tls_proof_classifies_only_explicit_certificate_alert_reasons(
    tmp_path, reason, phase, expected_rc, expected_stdout, expected_diag
):
    """Exercise auth-alert classification before and after verified TLS/ALPN."""
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    script = script.replace(
        "def probe(cert=None, key=None, expect_rejection=False):",
        f"class _SyntheticSSLAlert(ssl.SSLError):\n    reason = {reason!r}\n"
        "def probe(cert=None, key=None, expect_rejection=False):",
        1,
    )
    if phase == "AUTH_ALERT_READ":
        script = script.replace(
            "                    if tls.recv(1):",
            "                    raise _SyntheticSSLAlert()\n                    if tls.recv(1):",
            1,
        )
    else:
        script = script.replace(
            "            with ctx.wrap_socket(raw, server_hostname=name) as tls:",
            "            if cert is None:\n                raise _SyntheticSSLAlert()\n"
            "            with ctx.wrap_socket(raw, server_hostname=name) as tls:",
            1,
        )
    assert "_SyntheticSSLAlert" in script
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    server_serial = _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == expected_rc
    assert result.stdout.startswith(expected_stdout)
    if expected_rc == 0:
        assert result.stdout.strip().endswith(server_serial)
        assert result.stderr == ""
    else:
        assert result.stdout.strip() == expected_stdout
        assert result.stderr.strip() == expected_diag


@pytest.mark.parametrize("frame,split_reads", [
    (_settings_frame(), False),
    (_settings_frame([(1, 0xffffffff), (2, 0), (3, 0xffffffff),
                      (4, 0x7fffffff), (5, 16384), (5, 16777215), (6, 0xffffffff),
                      (65000, 0xffffffff)], reserved=True), True),
])
def test_o11y_tls_proof_accepts_valid_settings_and_unknown_ids(tmp_path, frame, split_reads):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    server_serial = _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, server_frames=[frame] * 3,
                            split_reads=split_reads) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == f"O11Y_MTLS_PROVEN:{server_serial}"
    assert result.stderr == ""


@pytest.mark.parametrize("frame", [
    _settings_frame(stream_id=1),
    _settings_frame([(2, 1)]),
    _settings_frame([(4, 0x80000000)]),
    _settings_frame([(5, 16383)]),
    _settings_frame([(5, 16777216)]),
    _settings_frame([(5, 16383), (5, 16384)]),
    b"\x00\x00\x00\x04\x01\x00\x00\x00\x00",
    b"\x00\x00\x00\x01\x00\x00\x00\x00\x00",
    b"\x00\x00\x01\x04\x00\x00\x00\x00\x00x",
])
def test_o11y_tls_proof_does_not_accept_malformed_valid_client_settings(tmp_path, frame):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, server_frames=[frame] * 3,
                            expect_ack=False) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_VALID_CLIENT_HTTP2"
    assert "O11Y_MTLS_PROVEN" not in result.stdout
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:SETTINGS_INVALID"


def test_o11y_tls_proof_deadline_expiry_during_frame_read_is_unverified(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    fake_clock = (
        "import time\n"
        "_ticks = iter([0, 0, 0, 0, 8])\n"
        "time.monotonic = lambda: next(_ticks, 8)\n"
    )
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, expect_ack=False) as port:
        result = subprocess.run(
            [sys.executable, "-c", fake_clock + script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=10,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_VALID_CLIENT_HTTP2"
    assert "O11Y_MTLS_PROVEN" not in result.stdout
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:DEADLINE"


@pytest.mark.parametrize(("failure", "reason"), [("short", "SETTINGS_READ"), ("alpn", "ALPN")])
def test_o11y_tls_proof_reports_fixed_reason_for_settings_or_alpn_failure(tmp_path, failure, reason):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    receiver = {"client_behaviors": ["short"], "expect_ack": False} if failure == "short" else {
        "client_behaviors": ["settings"], "expect_ack": False, "server_alpn": ("http/1.1",),
    }
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, **receiver) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_VALID_CLIENT_HTTP2"
    assert result.stderr.strip() == f"O11Y_MTLS_DIAG:{reason}"
    assert "o11y.internal.test" not in result.stderr
    assert str(tmp_path) not in result.stderr


def test_o11y_tls_proof_reports_connect_failure_without_exception_details(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    result = subprocess.run(
        [sys.executable, "-c", script, "127.0.0.1", str(refused_port()), "o11y.internal.test",
         str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
         str(Path(journal_leaf["dir"]) / "current/cert.pem"),
         str(Path(journal_leaf["dir"]) / "current/key.pem")],
        check=False, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_VALID_CLIENT_HTTP2"
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:CONNECT"
    assert "o11y.internal.test" not in result.stderr
    assert str(tmp_path) not in result.stderr


def test_o11y_tls_proof_reports_tls_handshake_failure_without_exception_details(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    untrusted_dir = tmp_path / "untrusted"
    untrusted_dir.mkdir()
    untrusted_ca = _ca(untrusted_dir)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(untrusted_ca["dir"] / "bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=10,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_VALID_CLIENT_HTTP2"
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:TLS_HANDSHAKE"
    assert "o11y.internal.test" not in result.stderr
    assert str(tmp_path) not in result.stderr


@pytest.mark.parametrize(("failure", "reason"), [
    ("early_data", "NO_CLIENT_AUTH_DATA"),
    ("early_eof", "NO_CLIENT_AUTH_EOF"),
])
def test_o11y_tls_proof_does_not_treat_no_client_data_or_eof_as_rejection(
    tmp_path, failure, reason
):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    observed_requests = []
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, ["settings", failure],
                            observed_requests=observed_requests) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=20,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_NO_CLIENT_AUTH"
    assert result.stderr.strip() == f"O11Y_MTLS_DIAG:{reason}"
    assert observed_requests[0] == b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n\x00\x00\x00\x04\x00\x00\x00\x00\x00"
    assert observed_requests[1] == b""


def test_o11y_tls_proof_does_not_accept_plaintext_auth_alert_without_server_identity(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"]
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path, ["settings", "plaintext_auth_alert"]) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=20,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_NO_CLIENT_AUTH"
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:NO_CLIENT_TLS_HANDSHAKE"
    assert "O11Y_MTLS_PROVEN" not in result.stdout


def test_o11y_tls_proof_reports_foreign_ca_unverified_result_without_details(tmp_path):
    play = playbook_yaml.plays(PLAYBOOK)[1]
    script = play["vars"]["_renew_o11y_tls_prover"].replace(
        "foreign, _, foreign_reason = probe(foreign_cert, foreign_key, expect_rejection=True)",
        "foreign, _, foreign_reason = ('unverified', None, 'TLS_HANDSHAKE')",
        1,
    )
    assert "foreign, _, foreign_reason = ('unverified', None, 'TLS_HANDSHAKE')" in script
    ca = _ca(tmp_path)
    server_leaf = {"dir": str(tmp_path / "o11y-server"), "sans": ["o11y.internal.test"], "profile": "server"}
    journal_leaf = {"dir": str(tmp_path / "o11y-journal"), "sans": ["journal.internal.test"], "profile": "client"}
    _place(ca, server_leaf, FRESH)
    _place(ca, journal_leaf, FRESH)
    with _o11y_tls_receiver(ca, server_leaf, tmp_path) as port:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(port), "o11y.internal.test",
             str(Path(server_leaf["dir"]).parent / "step-ca-bundle.crt"),
             str(Path(journal_leaf["dir"]) / "current/cert.pem"),
             str(Path(journal_leaf["dir"]) / "current/key.pem")],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode != 0
    assert result.stdout.strip() == "UNVERIFIED_FOREIGN_CA_AUTH"
    assert result.stderr.strip() == "O11Y_MTLS_DIAG:FOREIGN_CA_TLS_HANDSHAKE"
    assert "o11y.internal.test" not in result.stderr
    assert str(tmp_path) not in result.stderr


def test_o11y_probe_client_keeps_legacy_classification_when_receiver_tls_is_off(world):
    probe = {"name": "o11y-inference-probe", "host": "o11y",
             "dir": str(world.tmp / "o11y-probe/certs/o11y-inference-probe"),
             "profile": "client", "sans": ["probe.dc1.example.internal"], "reload": "none"}
    _place(world.ca, probe, FRESH)
    rc, out = world.run(
        check=True,
        leaves=[*world.leaves.values(), probe],
        host_over={
            "agentgateway_svc": {"gw": {"agw_listener_tls": False}},
            "o11y_svc": {"o11y": {"agw_verify_base_url": "https://gateway.dc1.example.internal:4000"}},
        },
    )
    assert rc == 0, out
    assert "o11y-inference-probe (probe-client)" in out
    assert "not in use: gateway listener TLS off, left alone" in out


def test_declared_fixed_o11y_tls_leaves_are_skipped_while_receiver_tls_is_off(world):
    world.place()
    o11y_leaves, deployment, _serials = _o11y_leaves(world)
    rc, out = world.run(
        check=True,
        leaves=[*world.leaves.values(), *o11y_leaves],
        host_over={"o11y_svc": {"o11y": {
            "local_monorepo_dir": str(deployment.parents[3]),
            "o11y_otlp_tls_enabled": False,
            "agw_verify_base_url": "https://gateway.dc1.example.internal:4000",
        }}},
    )
    assert rc == 0, out
    assert "o11y-otlp-server" not in out and "o11y-journal (o11y-journal-client)" not in out
    assert "o11y-inference-probe (probe-client)" in out
    assert "agw-server (gateway-server)" in out and "caddy (caddy-client)" in out
    assert world.signed() == [] and world.reloads() == []


def test_malformed_fixed_o11y_tls_leaf_is_still_refused_while_tls_is_off(world):
    world.place()
    o11y_leaves, deployment, _serials = _o11y_leaves(world)
    leaves = [*world.leaves.values(), *(dict(leaf) for leaf in o11y_leaves)]
    next(leaf for leaf in leaves if leaf["name"] == "o11y-journal")["dir"] += "/wrong"
    rc, out = world.run(
        leaves=leaves,
        host_over={"o11y_svc": {"o11y": {
            "local_monorepo_dir": str(deployment.parents[3]),
            "o11y_otlp_tls_enabled": False,
            "agw_verify_base_url": "https://gateway.dc1.example.internal:4000",
        }}},
    )
    _refused(world, out, rc, "an inactive o11y TLS leaf must be the fixed same-host leaf")


def test_o11y_receiver_leaves_are_proved_in_verify_mode_when_gateway_tls_is_off(world):
    world.place()
    o11y_leaves, deployment, serials = _o11y_leaves(world)
    server_leaf = o11y_leaves[0]
    server_serial = _current_serial(server_leaf)
    server_name = server_leaf["sans"][0]
    host_vars = {
        "local_monorepo_dir": str(deployment.parents[3]),
        "o11y_otlp_tls_enabled": True,
        "o11y_otlp_tls_server_name": server_name,
        "o11y_otlp_bind": "127.0.0.1",
        "o11y_verify_base_url": "https://gateway.dc1.example.internal:4000",
        "agw_verify_base_url": "https://gateway.dc1.example.internal:4000",
    }
    host_vars["o11y_otlp_port"] = "0"
    # Point the play at the fixture's ephemeral listener; the server name and certificate SAN
    # remain the fixed declared receiver identity.
    with _o11y_tls_receiver(world.ca, server_leaf, world.tmp) as port:
        host_vars["o11y_otlp_port"] = str(port)
        rc, out = world.run(
            tags="verify",
            leaves=[*world.leaves.values(), *o11y_leaves],
            host_over={
                "agentgateway_svc": {"gw": {"agw_listener_tls": False}},
                "o11y_svc": {"o11y": host_vars},
            },
        )
    assert rc == 0, out
    assert "o11y-otlp-server (o11y-server)" in out
    assert "o11y-journal (o11y-journal-client)" in out
    assert "o11y-inference-probe (probe-client)" in out
    assert "not in use: gateway listener TLS off, left alone" in out
    assert "TASK [Prove receiver HTTP/2, the issued server leaf, and client-auth enforcement]" in out
    expected_server_serial = format(server_serial, "X")
    if len(expected_server_serial) % 2:
        expected_server_serial = "0" + expected_server_serial
    assert f'"serial": "{expected_server_serial}"' in out
    assert (
        "receiver TLS 1.3/h2 complete SETTINGS; server serial matched; journal client accepted; "
        "missing and foreign-CA clients refused"
    ) in out
    assert (
        "journal client accepted by receiver TLS 1.3/h2 complete SETTINGS; server serial matched; "
        "missing and foreign-CA clients refused"
    ) in out
    assert "_renew_after" not in out
    assert world.signed() == [] and world.reloads() == []
    assert int(server_serial) == _current_serial(server_leaf)
    assert _current_serial(o11y_leaves[1]) == int(serials["o11y-journal"], 16)


# ── The no-certificate probe: REFUSED only for a client-certificate refusal ───────

class _PlainHTTP(socketserver.StreamRequestHandler):
    """A listener without TLS: it reads what arrives and answers with an HTTP status line."""

    def handle(self):
        self.connection.recv(4096)
        self.wfile.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")


def _nocert_script():
    return playbook_yaml.plays(PLAYBOOK)[1]["vars"]["_renew_nocert_prover"]


def _run_nocert(port, bundle, script=None, timeout=30):
    return subprocess.run([sys.executable, "-c", script or _nocert_script(), f"https://localhost:{port}", str(bundle)],
                          check=False, capture_output=True, text=True, timeout=timeout)


def _localhost_leaf(ca, tmp: Path) -> dict:
    leaf = {"dir": str(tmp / "gw"), "sans": ["localhost"], "profile": "server"}
    _place(ca, leaf, FRESH)
    return leaf


def _server_ctx(leaf, maximum=ssl.TLSVersion.TLSv1_3):
    """A TLS listener serving the leaf; it demands no client certificate unless the caller sets one."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.maximum_version = maximum
    ctx.load_cert_chain(Path(leaf["dir"]) / "current/cert.pem", Path(leaf["dir"]) / "current/key.pem")
    return ctx


def test_a_refusal_from_a_client_certificate_listener_is_refused(tmp_path):
    ca = _ca(tmp_path)
    leaf = _localhost_leaf(ca, tmp_path)
    with _thread(_gateway(ca, leaf, [], tmp_path)) as server:
        result = _run_nocert(server.server_port, ca["dir"] / "bundle.crt")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("REFUSED "), result.stdout


def test_a_plain_http_port_is_an_error_not_a_refusal(tmp_path):
    ca = _ca(tmp_path)
    with serve(_PlainHTTP) as url:
        result = _run_nocert(urlsplit(url).port, ca["dir"] / "bundle.crt")
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.startswith("ERROR "), result.stdout


def test_a_missing_ca_bundle_is_an_error_not_a_refusal(tmp_path):
    # The bundle is read before any connection, so no listener is needed.
    result = _run_nocert(refused_port(), tmp_path / "absent.crt")
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.startswith("ERROR no CA bundle"), result.stdout


def test_a_port_that_never_answers_is_an_error_not_a_refusal(tmp_path):
    ca = _ca(tmp_path)
    # The connect timeout, which also bounds the handshake, cut from 10 s to 1 s; the child's own
    # deadline (10 s) is ten times that window.
    one_second = _nocert_script().replace("timeout=10", "timeout=1")
    assert one_second.count("timeout=1)") == 1
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(1)  # the kernel accepts the connection; nothing ever answers it
    try:
        result = _run_nocert(silent.getsockname()[1], ca["dir"] / "bundle.crt", one_second, timeout=10)
    finally:
        silent.close()
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.startswith("ERROR "), result.stdout


def test_a_listener_that_closes_after_the_handshake_is_an_error_not_a_refusal(tmp_path):
    ca = _ca(tmp_path)
    leaf = _localhost_leaf(ca, tmp_path)

    class Closes(socketserver.StreamRequestHandler):
        """Reads the whole request, then closes with no status line: no certificate was demanded."""

        def handle(self):
            while self.rfile.readline() not in (b"\r\n", b""):
                pass

    with serve(Closes, ssl_context=_server_ctx(leaf)) as url:
        result = _run_nocert(urlsplit(url).port, ca["dir"] / "bundle.crt")
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.strip() == "ERROR after request: RemoteDisconnected", result.stdout


@pytest.mark.parametrize("version", [ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3])
def test_a_reset_after_the_handshake_is_an_error_not_a_refusal(tmp_path, version):
    ca = _ca(tmp_path)
    leaf = _localhost_leaf(ca, tmp_path)

    class ResetsAtOnce(socketserver.BaseRequestHandler):
        """Resets the connection (an RST, not a FIN) as soon as the handshake is done."""

        def handle(self):
            self.request.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.request.close()

    # No client certificate demanded: the handshake completes, then the listener resets with no
    # alert. A reset says nothing about why, under either version, so it is never a refusal.
    server_ctx = _server_ctx(leaf, version)
    server_ctx.verify_mode = ssl.CERT_OPTIONAL
    server_ctx.load_verify_locations(cadata=ca["bundle"])
    with serve(ResetsAtOnce, ssl_context=server_ctx) as url:
        result = _run_nocert(urlsplit(url).port, ca["dir"] / "bundle.crt")
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stdout.startswith("ERROR after handshake: "), result.stdout


def test_the_serial_python_reports_is_the_serial_openssl_prints(tmp_path):
    # The server proof compares Python's getpeercert() serial with openssl's `-serial`, as
    # integers; a leading-zero difference between the two must not read as a mismatch.
    ca = _ca(tmp_path)
    leaf = {"dir": str(tmp_path / "l"), "sans": [f"gateway.{ZONE}"], "profile": "server"}
    serial = _place(ca, leaf, FRESH)
    srv = _thread(_gateway(ca, leaf, [], tmp_path))
    with srv as server:
        ctx = ssl.create_default_context(cadata=ca["bundle"])
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        client = {"dir": str(tmp_path / "c"), "sans": [f"c.{ZONE}"], "profile": "client"}
        _place(ca, client, FRESH)
        ctx.load_cert_chain(Path(client["dir"]) / "current/cert.pem", Path(client["dir"]) / "current/key.pem")
        with (socket.create_connection(("127.0.0.1", server.server_port)) as raw,
              ctx.wrap_socket(raw, server_hostname=f"gateway.{ZONE}") as tls):
            assert int(tls.getpeercert()["serialNumber"], 16) == int(serial, 16)


# ── The OPA listener's server leaf (opa_svc: deploy-opa.yml's TLS listener) ────

def _opa_leaf(tmp: Path) -> dict:
    """The OPA host's server leaf, at the path the TLS deploy gives it (<deploy>/certs/<leaf>)."""
    return {"name": "opa-server", "host": "opa", "dir": str(tmp / "opa-root/opa-deploy/certs/opa-server"),
            "profile": "server", "sans": [f"opa.{ZONE}"], "reload": "none"}


def _opa_host(tmp: Path, port, **over) -> dict:
    """The opa_svc host's vars: TLS on, the default name (dns_site/dns_zone), the deploy dir under
    the test root."""
    host = {"opa_tls": True, "opa_bind": "127.0.0.1", "opa_port": str(port),
            "local_monorepo_dir": str(tmp / "opa-root"), "monorepo_deploy_path": "opa-deploy"}
    return {**host, **over}


def _opa_listener(world, leaf, frozen=False):
    """An OPA-shaped listener: serves the leaf in `current` on every connection (or, `frozen`, the
    one it started with) and asks for no client certificate."""
    scratch = world.tmp / "opa-scratch"
    scratch.mkdir(exist_ok=True)
    return _thread(_gateway(world.ca, leaf, [], scratch, frozen, True))


def test_an_opa_server_leaf_is_admitted_renewed_and_proven_by_its_name(world):
    opa = _opa_leaf(world.tmp)
    _place(world.ca, opa, DUE)
    world.place()
    before = _current_serial(opa)
    with _opa_listener(world, opa) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), opa],
                            host_over={"opa_svc": {"opa": _opa_host(world.tmp, listener.server_port)}})
    assert rc == 0, out
    assert "opa-server (opa-server)" in out and "host renews" in out
    assert "OPA listener served the expected serial, verified by name against the bundle" in out
    assert _current_serial(opa) != before
    assert [c["sans"] for c in world.signed()] == [[f"opa.{ZONE}"]]
    assert world.reloads() == [], "OPA re-reads its leaf itself: nothing is reloaded or restarted"
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "success"
    assert json.loads(run["values"][0][1])["renewed"] == ["opa-server"]


def test_an_opa_listener_still_serving_the_old_leaf_fails_the_run(world):
    opa = _opa_leaf(world.tmp)
    _place(world.ca, opa, DUE)
    world.place()
    with _opa_listener(world, opa, frozen=True) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), opa], extra={"renew_proof_retries": 1},
                            host_over={"opa_svc": {"opa": _opa_host(world.tmp, listener.server_port)}})
    assert rc != 0
    assert "Prove OPA serves the new server leaf" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


@pytest.mark.parametrize("change,host_over", [
    (lambda leaf, tmp: None, {"opa_tls": False}),
    (lambda leaf, tmp: leaf.update(reload="restart"), {}),
    (lambda leaf, tmp: leaf.update(dir=str(tmp / "opa-root/elsewhere/opa-server")), {}),
    (lambda leaf, tmp: leaf.update(sans=[f"other.{ZONE}"]), {}),
], ids=["opa-tls-off", "reload-restart", "dir-off-deploy", "name-not-in-sans"])
def test_an_opa_server_leaf_outside_its_declared_shape_is_refused_before_issuance(world, change, host_over):
    opa = _opa_leaf(world.tmp)
    change(opa, world.tmp)
    _place(world.ca, opa, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), opa],
                        host_over={"opa_svc": {"opa": _opa_host(world.tmp, 8281, **host_over)}})
    _refused(world, out, rc, "the OPA server leaf is admitted only as the opa_svc host's own")


def test_the_server_proof_presents_a_client_leaf_only_when_one_is_given(tmp_path):
    # The OPA listener asks for no client certificate, so the proof must not load one from an
    # empty path (the gateway's callers still pass theirs).
    script = playbook_yaml.plays(PLAYBOOK)[1]["vars"]["_renew_server_prover"]
    ca = _ca(tmp_path)
    leaf = {"dir": str(tmp_path / "opa/certs/opa-server"), "sans": [f"opa.{ZONE}"], "profile": "server"}
    serial = _place(ca, leaf, FRESH)
    bundle = Path(leaf["dir"]).parent / "step-ca-bundle.crt"
    with _thread(_gateway(ca, leaf, [], tmp_path, cert_optional=True)) as server:
        result = subprocess.run(
            [sys.executable, "-c", script, "127.0.0.1", str(server.server_port), f"opa.{ZONE}",
             str(bundle), "", ""],
            check=False, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert int(result.stdout.strip(), 16) == int(serial, 16)


def test_the_opa_refusal_names_the_declared_shape_word_for_word(world):
    # Byte-identity pin for the OPA admission message: the refusals above match only its opening
    # words, so a change to the tail would pass them. Written against the pre-table playbook.
    opa = _opa_leaf(world.tmp)
    opa.update(reload="restart")
    _place(world.ca, opa, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), opa],
                        host_over={"opa_svc": {"opa": _opa_host(world.tmp, 8281)}})
    _refused(world, out, rc, "opa-server: the OPA server leaf is admitted only as the opa_svc host's own "
                             "(opa_tls on, opa_server_leaf, reload none, dir <deploy>/certs/<leaf>, "
                             "SAN opa_tls_server_name)")


# ── The launch gate's server leaf (launch_gate_svc: platform/services/launch-gate) ─

def _gate_leaf(tmp: Path) -> dict:
    """The launch gate host's server leaf, at the path its TLS deploy gives it (<deploy>/certs/<leaf>)."""
    return {"name": "launch-gate-server", "host": "gate",
            "dir": str(tmp / "gate-root/gate-deploy/certs/launch-gate-server"),
            "profile": "server", "sans": [f"launch-gate.{ZONE}"], "reload": "none"}


def _gate_host(tmp: Path, port, **over) -> dict:
    """The launch_gate_svc host's vars: the bind and port the proof connects to, the deploy dir
    under the test root. The gate has no TLS switch (HTTPS-only), so none is set; its name defaults
    to launch-gate.<dns_site>.<dns_zone>."""
    host = {"launch_gate_bind": "127.0.0.1", "launch_gate_port": str(port),
            "local_monorepo_dir": str(tmp / "gate-root"), "monorepo_deploy_path": "gate-deploy"}
    return {**host, **over}


def _gate_listener(world, leaf, frozen=False):
    """A gate-shaped listener: the gate reloads its TLS context on every connection, so it serves
    `current` on each handshake (or, `frozen`, the leaf it started with) and requires no client
    certificate (its context leaves verify_mode at the default, CERT_NONE)."""
    scratch = world.tmp / "gate-scratch"
    scratch.mkdir(exist_ok=True)
    return _thread(_gateway(world.ca, leaf, [], scratch, frozen, True))


def test_a_launch_gate_server_leaf_is_admitted_renewed_and_proven_by_its_name(world):
    gate = _gate_leaf(world.tmp)
    _place(world.ca, gate, DUE)
    world.place()
    before = _current_serial(gate)
    with _gate_listener(world, gate) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), gate],
                            host_over={"launch_gate_svc": {"gate": _gate_host(world.tmp, listener.server_port)}})
    assert rc == 0, out
    assert "launch-gate-server (launch-gate-server)" in out and "host renews" in out
    assert "launch gate listener served the expected serial, verified by name against the bundle" in out
    assert _current_serial(gate) != before
    assert [c["sans"] for c in world.signed()] == [[f"launch-gate.{ZONE}"]]
    assert world.reloads() == [], "the gate re-reads its leaf itself: nothing is reloaded or restarted"
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "success"
    assert json.loads(run["values"][0][1])["renewed"] == ["launch-gate-server"]


def test_a_launch_gate_listener_still_serving_the_old_leaf_fails_the_run(world):
    gate = _gate_leaf(world.tmp)
    _place(world.ca, gate, DUE)
    world.place()
    with _gate_listener(world, gate, frozen=True) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), gate], extra={"renew_proof_retries": 1},
                            host_over={"launch_gate_svc": {"gate": _gate_host(world.tmp, listener.server_port)}})
    assert rc != 0
    assert "Prove OPA serves the new server leaf, and each other self-reloading listener its own" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


@pytest.mark.parametrize("change", [
    lambda leaf, tmp: leaf.update(reload="restart"),
    lambda leaf, tmp: leaf.update(dir=str(tmp / "gate-root/elsewhere/launch-gate-server")),
    lambda leaf, tmp: leaf.update(sans=[f"other.{ZONE}"]),
    lambda leaf, tmp: leaf.update(name="gate-server", dir=str(tmp / "gate-root/gate-deploy/certs/gate-server")),
], ids=["reload-restart", "dir-off-deploy", "name-not-in-sans", "wrong-leaf-name"])
def test_a_launch_gate_server_leaf_outside_its_declared_shape_is_refused_before_issuance(world, change):
    gate = _gate_leaf(world.tmp)
    change(gate, world.tmp)
    _place(world.ca, gate, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), gate],
                        host_over={"launch_gate_svc": {"gate": _gate_host(world.tmp, 8443)}})
    _refused(world, out, rc, "the launch gate server leaf is admitted only as the launch_gate_svc host's own")


def test_a_server_leaf_on_a_host_in_no_listener_group_keeps_the_gateway_refusal(world):
    # Neither a table group nor the gateway's host: the gateway's message, as before the table.
    stray = {"name": "stray-server", "host": "stray", "dir": str(world.tmp / "stray-root/certs/stray-server"),
             "profile": "server", "sans": [f"stray.{ZONE}"], "reload": "none"}
    _place(world.ca, stray, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), stray],
                        host_over={"unlisted_svc": {"stray": {}}})
    _refused(world, out, rc,
             "a server leaf can be proven only as the gateway's own (agentgateway_svc, agw_server_leaf)")


# ── The skynet API's HTTPS listener leaf (skynet_svc: deploy-skynet.yml's skynet_tls listener) ──

def _skynet_leaf(tmp: Path) -> dict:
    """The skynet host's server leaf, at the path the TLS deploy gives it (<deploy>/certs/<leaf>)."""
    return {"name": "skynet-server", "host": "skynet",
            "dir": str(tmp / "skynet-root/skynet-deploy/certs/skynet-server"),
            "profile": "server", "sans": [f"skynet.{ZONE}"], "reload": "none"}


def _skynet_host(tmp: Path, port, **over) -> dict:
    """The skynet_svc host's vars: the TLS switch on, the bind and port the proof connects to, the deploy dir under
    the test root. The name defaults to skynet.<dns_site>.<dns_zone>."""
    host = {"skynet_tls": True, "skynet_bind": "127.0.0.1", "skynet_port": str(port),
            "local_monorepo_dir": str(tmp / "skynet-root"), "monorepo_deploy_path": "skynet-deploy"}
    return {**host, **over}


def _skynet_listener(world, leaf, frozen=False):
    """A skynet-shaped listener: it serves `current` on each new connection (or, `frozen`, the leaf it started with)
    and asks for no client certificate."""
    scratch = world.tmp / "skynet-scratch"
    scratch.mkdir(exist_ok=True)
    return _thread(_gateway(world.ca, leaf, [], scratch, frozen, True))


def test_a_skynet_server_leaf_is_admitted_renewed_and_proven_by_its_name(world):
    skynet = _skynet_leaf(world.tmp)
    _place(world.ca, skynet, DUE)
    world.place()
    before = _current_serial(skynet)
    with _skynet_listener(world, skynet) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), skynet],
                            host_over={"skynet_svc": {"skynet": _skynet_host(world.tmp, listener.server_port)}})
    assert rc == 0, out
    assert "skynet-server (skynet-server)" in out and "host renews" in out
    assert "skynet listener served the expected serial, verified by name against the bundle" in out
    assert _current_serial(skynet) != before
    assert [c["sans"] for c in world.signed()] == [[f"skynet.{ZONE}"]]
    assert world.reloads() == [], "skynet re-reads its leaf itself: nothing is reloaded or restarted"
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "success"
    assert json.loads(run["values"][0][1])["renewed"] == ["skynet-server"]


def test_a_skynet_listener_still_serving_the_old_leaf_fails_the_run(world):
    skynet = _skynet_leaf(world.tmp)
    _place(world.ca, skynet, DUE)
    world.place()
    with _skynet_listener(world, skynet, frozen=True) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), skynet], extra={"renew_proof_retries": 1},
                            host_over={"skynet_svc": {"skynet": _skynet_host(world.tmp, listener.server_port)}})
    assert rc != 0
    assert "Prove OPA serves the new server leaf, and each other self-reloading listener its own" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


@pytest.mark.parametrize("change,host_over", [
    (lambda leaf, tmp: None, {"skynet_tls": False}),
    (lambda leaf, tmp: leaf.update(reload="restart"), {}),
    (lambda leaf, tmp: leaf.update(dir=str(tmp / "skynet-root/elsewhere/skynet-server")), {}),
    (lambda leaf, tmp: leaf.update(sans=[f"other.{ZONE}"]), {}),
    (lambda leaf, tmp: leaf.update(name="skynet-api", dir=str(tmp / "skynet-root/skynet-deploy/certs/skynet-api")), {}),
], ids=["skynet-tls-off", "reload-restart", "dir-off-deploy", "name-not-in-sans", "wrong-leaf-name"])
def test_a_skynet_server_leaf_outside_its_declared_shape_is_refused_before_issuance(world, change, host_over):
    skynet = _skynet_leaf(world.tmp)
    change(skynet, world.tmp)
    _place(world.ca, skynet, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), skynet],
                        host_over={"skynet_svc": {"skynet": _skynet_host(world.tmp, 8443, **host_over)}})
    _refused(world, out, rc, "the skynet server leaf is admitted only as the skynet_svc host's own")


def test_the_skynet_refusal_names_the_declared_shape_word_for_word(world):
    # Byte-identity pin for the skynet admission message, as the OPA and launch-gate pins above: a change to the tail
    # of the message would pass the prefix-only refusals.
    skynet = _skynet_leaf(world.tmp)
    skynet.update(reload="restart")
    _place(world.ca, skynet, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), skynet],
                        host_over={"skynet_svc": {"skynet": _skynet_host(world.tmp, 8443)}})
    _refused(world, out, rc, "skynet-server: the skynet server leaf is admitted only as the skynet_svc host's own "
                             "(skynet_tls on, skynet_server_leaf, reload none, dir <deploy>/certs/<leaf>, "
                             "SAN skynet_tls_server_name)")


# ── The Proxmox metric listener leaf (o11y_svc: deploy-o11y.yml's o11y_otlp_http_tls listener) ──

def _o11y_http_leaf(tmp: Path) -> dict:
    """The o11y host's Proxmox metric listener leaf, at the path the deploy mounts it from (<deploy>/certs/<leaf>)."""
    return {"name": "o11y-otlp-http-server", "host": "o11y",
            "dir": str(tmp / "o11y-agent-cloud/platform/services/o11y/deployment/certs/o11y-otlp-http-server"),
            "profile": "server", "sans": [f"otlp-http.{ZONE}"], "reload": "none"}


def _o11y_http_host(tmp: Path, port, **over) -> dict:
    """The o11y host's vars for the listener: the switch on, the declared server name, the shared bind
    (o11y_otlp_bind) and the port (o11y_otlp_http_tls_port) that the proof must read, and the deploy dir under the
    test root. The decoys on the prefixed names (o11y_otlp_http_bind, o11y_otlp_http_port) point at an address and a
    port nothing serves, so a proof that ignored bind_var or port_var would fail here."""
    host = {"o11y_otlp_http_tls_enabled": True, "o11y_otlp_http_tls_server_name": f"otlp-http.{ZONE}",
            "o11y_otlp_bind": "127.0.0.1", "o11y_otlp_http_tls_port": str(port),
            "o11y_otlp_http_bind": "::1", "o11y_otlp_http_port": str(refused_port()),
            "local_monorepo_dir": str(tmp / "o11y-agent-cloud"),
            "monorepo_deploy_path": "platform/services/o11y/deployment"}
    return {**host, **over}


def _o11y_http_listener(world, leaf, frozen=False):
    """An Alloy-shaped listener: it serves `current` on each new connection (or, `frozen`, the leaf it started with)
    and asks for no client certificate."""
    scratch = world.tmp / "o11y-http-scratch"
    scratch.mkdir(exist_ok=True)
    return _thread(_gateway(world.ca, leaf, [], scratch, frozen, True))


def test_an_o11y_otlp_http_server_leaf_is_admitted_renewed_and_proven_on_its_bind_and_port(world):
    leaf = _o11y_http_leaf(world.tmp)
    _place(world.ca, leaf, DUE)
    world.place()
    before = _current_serial(leaf)
    with _o11y_http_listener(world, leaf) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), leaf],
                            host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, listener.server_port)}})
    assert rc == 0, out
    assert "o11y-otlp-http-server (o11y-otlp-http-server)" in out and "host renews" in out
    assert "o11y OTLP/HTTP listener served the expected serial, verified by name against the bundle" in out
    assert _current_serial(leaf) != before
    assert [c["sans"] for c in world.signed()] == [[f"otlp-http.{ZONE}"]]
    assert world.reloads() == [], "the listener re-reads its leaf itself: nothing is reloaded or restarted"
    [run] = [s for s in world.streams() if s["stream"]["kind"] == "run"]
    assert run["stream"]["status"] == "success"
    assert json.loads(run["values"][0][1])["renewed"] == ["o11y-otlp-http-server"]


def test_an_o11y_otlp_http_listener_still_serving_the_old_leaf_fails_the_run(world):
    leaf = _o11y_http_leaf(world.tmp)
    _place(world.ca, leaf, DUE)
    world.place()
    with _o11y_http_listener(world, leaf, frozen=True) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), leaf], extra={"renew_proof_retries": 1},
                            host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, listener.server_port)}})
    assert rc != 0
    assert "Prove OPA serves the new server leaf, and each other self-reloading listener its own" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


@pytest.mark.parametrize("change,host_over", [
    (lambda leaf, tmp: None, {"o11y_otlp_http_tls_enabled": False}),
    (lambda leaf, tmp: leaf.update(reload="restart"), {}),
    (lambda leaf, tmp: leaf.update(dir=str(tmp / "o11y-agent-cloud/elsewhere/o11y-otlp-http-server")), {}),
    (lambda leaf, tmp: leaf.update(sans=[f"other.{ZONE}"]), {}),
    (lambda leaf, tmp: leaf.update(name="o11y-otlp-http-alt",
                                   dir=str(tmp / "o11y-agent-cloud/platform/services/o11y/deployment/certs"
                                           "/o11y-otlp-http-alt")), {}),
], ids=["o11y-http-off", "reload-restart", "dir-off-deploy", "name-not-in-sans", "wrong-leaf-name"])
def test_an_o11y_otlp_http_server_leaf_outside_its_declared_shape_is_refused_before_issuance(world, change, host_over):
    leaf = _o11y_http_leaf(world.tmp)
    change(leaf, world.tmp)
    _place(world.ca, leaf, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), leaf],
                        host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, 4319, **host_over)}})
    _refused(world, out, rc, "the o11y OTLP/HTTP server leaf is admitted only as the o11y_svc host's own")


def test_the_o11y_otlp_http_refusal_names_the_declared_shape_word_for_word(world):
    # Byte-identity pin for the listener's admission message, as the OPA, launch-gate and skynet pins above: a change
    # to the tail of the message would pass the prefix-only refusal.
    leaf = _o11y_http_leaf(world.tmp)
    leaf.update(reload="restart")
    _place(world.ca, leaf, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), leaf],
                        host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, 4319)}})
    _refused(world, out, rc, "o11y-otlp-http-server: the o11y OTLP/HTTP server leaf is admitted only as the o11y_svc "
                             "host's own (o11y_otlp_http_tls_enabled on, o11y_otlp_http_server_leaf, reload none, "
                             "dir <deploy>/certs/<leaf>, SAN o11y_otlp_http_tls_server_name)")


def test_an_o11y_server_leaf_matching_neither_o11y_name_is_refused_by_the_listener_row(world):
    # Neither the fixed receiver leaf nor the listener's own name: the row refuses it, and the receiver's refusal
    # text (which the narrowed branch no longer reaches) must not appear.
    leaf = _o11y_http_leaf(world.tmp)
    leaf.update(name="o11y-metrics-server",
                dir=str(world.tmp / "o11y-agent-cloud/platform/services/o11y/deployment/certs/o11y-metrics-server"))
    _place(world.ca, leaf, DUE)
    world.place()
    rc, out = world.run(leaves=[*world.leaves.values(), leaf],
                        host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, 4319)}})
    _refused(world, out, rc, "o11y-metrics-server: the o11y OTLP/HTTP server leaf is admitted only as the o11y_svc "
                             "host's own")
    assert "admitted only as the fixed enabled receiver leaf" not in out


def test_an_o11y_otlp_http_wildcard_bind_is_proven_on_loopback(world):
    # The listener publishes on the wildcard 0.0.0.0 (o11y_otlp_bind); the proof connects to 127.0.0.1 for it, as the
    # listener table does for every wildcard bind.
    leaf = _o11y_http_leaf(world.tmp)
    _place(world.ca, leaf, DUE)
    world.place()
    with _o11y_http_listener(world, leaf) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), leaf],
                            host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, listener.server_port,
                                                                           o11y_otlp_bind="0.0.0.0")}})
    assert rc == 0, out
    assert "o11y OTLP/HTTP listener served the expected serial, verified by name against the bundle" in out


def test_an_o11y_otlp_http_proof_connects_to_the_declared_bind_not_the_loopback_fallback(world):
    # The declared bind (o11y_otlp_bind) is ::1, where nothing listens; the listener is on 127.0.0.1. The proof must
    # fail there: a proof that read an undeclared bind variable would fall back to 127.0.0.1 and pass.
    leaf = _o11y_http_leaf(world.tmp)
    _place(world.ca, leaf, DUE)
    world.place()
    with _o11y_http_listener(world, leaf) as listener:
        rc, out = world.run(leaves=[*world.leaves.values(), leaf], extra={"renew_proof_retries": 1},
                            host_over={"o11y_svc": {"o11y": _o11y_http_host(world.tmp, listener.server_port,
                                                                           o11y_otlp_bind="::1")}})
    assert rc != 0
    assert "Prove OPA serves the new server leaf, and each other self-reloading listener its own" in out
    runs = [s["stream"] for s in world.streams() if s["stream"]["kind"] == "run"]
    assert runs == [{"job": "renew-internal-certs", "kind": "run", "status": "failure"}]


def test_an_o11y_otlp_http_listener_without_a_declared_name_is_proven_on_its_default_name(world):
    # With no o11y_otlp_http_tls_server_name, admission and proof both use the row's name_prefix:
    # o11y-otlp-http.<dns_site>.<dns_zone>.
    leaf = _o11y_http_leaf(world.tmp)
    leaf.update(sans=[f"o11y-otlp-http.{ZONE}"])
    _place(world.ca, leaf, DUE)
    world.place()
    with _o11y_http_listener(world, leaf) as listener:
        host = _o11y_http_host(world.tmp, listener.server_port)
        host.pop("o11y_otlp_http_tls_server_name")
        rc, out = world.run(leaves=[*world.leaves.values(), leaf], host_over={"o11y_svc": {"o11y": host}})
    assert rc == 0, out
    assert "o11y OTLP/HTTP listener served the expected serial, verified by name against the bundle" in out


# ── The listener table's fallbacks match each service's own compose default ──
# A row's default_port is what the proof connects to when the host declares no port. If it drifted from
# the port the service publishes, a host relying on the default would fail its proof every day, and the
# behaviour tests (which all set the port) would not notice. Review of PR 842.
# Each entry: the file that holds the service's default port, the text that comes just before the default, and the
# character that ends it. skynet's compose.tls.yml defaults its port too (teardown needs it), but the deploy always
# renders SKYNET_TLS_PUBLISH_PORT, so the default that matters is the one the env template renders.
_LISTENER_DEFAULTS = {
    "opa-server": ("platform/services/opa/deployment/compose.yml", "${OPA_PORT:-", "}"),
    "launch-gate-server": ("platform/services/launch-gate/deployment/compose.yml", "${LAUNCH_GATE_PORT:-", "}"),
    "skynet-server": ("platform/services/skynet/deployment/templates/env.j2", "skynet_port | default(", ")"),
    "o11y-otlp-http-server": ("platform/services/o11y/deployment/compose.otlp-http-tls.yml",
                              "${O11Y_OTLP_HTTP_TLS_PORT:-", "}"),
}


def test_each_listener_row_defaults_to_its_services_published_port():
    table = yaml.safe_load((playbook_yaml.REPO / "platform/playbooks/vars/renew-listener-servers.yml").read_text())
    rows = {row["class"]: row for row in table["_renew_listener_servers"]}
    assert sorted(c for c, row in rows.items() if "default_port" in row) == sorted(_LISTENER_DEFAULTS)
    # The node rows publish no default: admission refuses a host that leaves the bind or the port undeclared.
    assert sorted(c for c, row in rows.items() if "default_port" not in row) == ["image-server", "vllm-server"]
    for cls, (path, marker, end) in _LISTENER_DEFAULTS.items():
        text = (playbook_yaml.REPO / path).read_text()
        start = text.index(marker) + len(marker)
        published = text[start:text.index(end, start)]
        assert rows[cls]["default_port"] == published, (cls, rows[cls]["default_port"], published)
