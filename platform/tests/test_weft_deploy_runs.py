"""weft's deploy, run for real against a fake container engine.

The structural suite (test_service_weft.bats) reads the playbooks; what a deploy does lives in the
ORDER of its steps, which a grep cannot see (agent-cloud#890):

- B1: the deploy stops the stack before it renders `.env`, and `deploy.sh` reads `.env` for most
  commands, so the first deploy to a fresh host must find nothing to stop rather than fail.
- A host is moved only to the release.json digest a person pinned in site-config, and a failed
  deploy fails the run without rolling anything back by itself: going back is a person's.

So these tests run the real `tasks/weft-deploy.yml`, `tasks/weft-verify-images.yml`,
`tasks/weft-release.yml` and the workspace's `deploy.sh` on this machine. What needs the network
is replaced at its own seam: the release fetch (`tasks/weft-release.yml`, which talks to the
registry) hands over a release.json in the deploy tests, and is run for real against a fake
registry in the fetch tests. `podman` is a script that logs its arguments and answers `inspect`;
its `run` of a `health` one-off fails for one chosen digest, which is how a release is made
unhealthy.
"""

import fcntl
import grp
import hashlib
import ipaddress
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import pytest
import yaml
from ansible_python import needs_ansible
from fake_http import DrainingHandler, serve
from harness_sandbox import run, run_playbook

REPO = Path(__file__).resolve().parents[2]
PLAYBOOKS = REPO / "platform/playbooks"
WS_DIR = REPO / "platform/services/weft-workspace/deployment"
DOOR_DIR = REPO / "platform/services/weft-door/deployment"
REGISTRY = "ghcr.io/uhstray-io"
SIGNER = "https://github.com/uhstray-io/weft/.github/workflows/images.yml@refs/heads/main"
WORKSPACE_IMAGES = ["weft-workspace", "weft-builder", "weft-proxy", "weft-harness-claude-code", "weft-harness-opencode"]
NEW = "a" * 40
OLD = "b" * 40
DIGEST = "sha256:" + "d" * 64
# A local-dev inventory (every host but the controller named <name>-local, plan 24), so the
# release fetch skips the registry login, which reads OpenBao. The plays target localhost alone.
LOCAL_DEV = "localhost,weft-local,"

pytestmark = [needs_ansible]


def _release(commit: str, digit: str, registry: str = REGISTRY, version: str | None = None) -> dict:
    return {"format": 1, "commit": commit, "version": version, "signed_by": {"identity": SIGNER},
            "images": {name: f"{registry}/{name}@sha256:{digit * 64}" for name in WORKSPACE_IMAGES}}


# Run by the fake engine at a read and at the first stop: the host's lock must be held by then, so
# the probe must find it taken. A free lock is logged, and the tests refuse that line.
LOCK_PROBE = """import fcntl, os, sys
if not os.path.exists(sys.argv[1]):
    print("LOCK-FREE-AT-" + sys.argv[2]); sys.exit(0)
f = open(sys.argv[1])
try:
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print("LOCK-HELD-AT-" + sys.argv[2]); sys.exit(0)
print("LOCK-FREE-AT-" + sys.argv[2])
"""

FAKE_PODMAN = """#!/bin/bash
echo "$*" >> "{log}"
case "$1" in
  compose)
    if [[ "$*" == *" stop "* ]]; then
      python3 "{probe}" "{lock}" STOP >> "{log}" || {{ echo LOCK-PROBE-FAILED >> "{log}"; exit 97; }}
    fi ;;
  inspect)
    case "$*" in
      *ImageName*)
        python3 "{probe}" "{lock}" READ >> "{log}" || {{ echo LOCK-PROBE-FAILED >> "{log}"; exit 97; }}
        # What the host runs: the image in {running}, or nothing.
        if [ -s "{running}" ]; then echo "$(cat "{running}") true"; else exit 1; fi ;;
      *Health*) echo healthy ;;
      *RestartCount*) echo 0 ;;
    esac ;;
  run)
    # A health one-off of the image named in {fail} fails: that is the unhealthy release.
    if [ -s "{fail}" ] && [[ "$*" == *"$(cat "{fail}")"* ]] && [[ "$*" == *" health"* ]]; then
      exit 1
    fi
    # A backup one-off runs {on_backup} if a test made one, fails if {backup_fails} exists, and
    # otherwise prints its set's path, as the binary does.
    # A restore one-off fails if {restore_fails} exists: a backup set that does not verify.
    if [[ "$*" == *" restore "* ]] && [ -e "{restore_fails}" ]; then
      exit 1
    fi
    if [[ "$*" == *" backup "* ]]; then
      if [ -x "{on_backup}" ]; then "{on_backup}"; fi
      if [ -e "{backup_fails}" ]; then exit 1; fi
      echo "/srv/weft/ws1/deploys/set-1"
    fi ;;
esac
exit 0
"""

# The fetch talks to a registry; the release arrives as a value instead, and the real image check
# still runs on it.
RELEASE_STUB = [
    {"name": "Stub: the fetched release", "ansible.builtin.set_fact": {
        "_weft_release_json": "{{ test_release }}", "_weft_auth_file": "",
        "_weft_release_digest": DIGEST}},
    {"name": "Stub: its images, checked by the real task",
     "ansible.builtin.include_tasks": "weft-verify-images.yml",
     "vars": {"_wvi_release": "{{ _weft_release_json }}"}},
    {"name": "Stub: take the images",
     "ansible.builtin.set_fact": {"_weft_images": "{{ _weft_release_json.images }}"}},
    # As the real task: the pin's name always, the release's own name only once it is fetched,
    # which --check never does.
    {"name": "Stub: the pin's name", "ansible.builtin.set_fact": {
        "_weft_pinned_name": "{{ weft_release.split('@')[0] }}"}},
    {"name": "Stub: the fetched release's name", "ansible.builtin.set_fact": {
        "_weft_release_name": "{{ _weft_release_json.version or _weft_release_json.commit }}"},
     "when": "not ansible_check_mode"},
    {"name": "Stub: the real header check", "ansible.builtin.include_tasks": "weft-board-header.yml"},
    {"name": "Stub: the real bind check", "ansible.builtin.include_tasks": "weft-bind.yml"},
]
# What a release that carries weft #511 lists among the keys its loader accepts.
HEADER_KEYS = {"deployment_file_keys": ["board", "board.trusted_proxies", "board.client_address_header"]}


@pytest.fixture
def host(tmp_path):
    """A fresh workspace host: no .env, no weft.toml, nothing running."""
    pb = tmp_path / "pb"
    (pb / "tasks").mkdir(parents=True)
    for name in ("weft-deploy.yml", "weft-verify-images.yml", "verify-cosign.yml", "weft-workspace-files.yml",
                 "weft-whisper-model.yml", "weft-board-header.yml", "weft-bind.yml", "weft-host-lock.yml"):
        shutil.copy(PLAYBOOKS / "tasks" / name, pb / "tasks" / name)
    (pb / "tasks" / "weft-release.yml").write_text(yaml.safe_dump(RELEASE_STUB))
    # Templates are read from {{ playbook_dir }}/../services/weft-<role>/deployment/templates.
    (tmp_path / "services").symlink_to(REPO / "platform/services")
    clone = tmp_path / "clone/platform"
    shutil.copytree(WS_DIR, clone / "services/weft-workspace/deployment", ignore=shutil.ignore_patterns(".env"))
    (clone / "lib").symlink_to(REPO / "platform/lib")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (tmp_path / "lock_probe.py").write_text(LOCK_PROBE)
    (bindir / "podman").write_text(FAKE_PODMAN.format(
        log=tmp_path / "engine.log", fail=tmp_path / "unhealthy", running=tmp_path / "running",
        probe=tmp_path / "lock_probe.py", lock=_state(tmp_path) / "deploy.lock",
        on_backup=tmp_path / "on-backup", backup_fails=tmp_path / "backup-fails",
        restore_fails=tmp_path / "restore-fails"))
    (bindir / "podman").chmod(0o755)
    return tmp_path


def _with_model(tmp_path: Path, release: dict) -> dict:
    """The release with the whisper model it pins, served from a file and checked against its sum by
    the real weft-workspace-files.yml, which also renders weft.toml."""
    model = tmp_path / "model.bin"
    model.write_bytes(b"not a real model")
    return {**release, "whisper": {"default": "tiny", "models": {"tiny": {
        "url": model.as_uri(), "file": "model.bin", "sha256": hashlib.sha256(model.read_bytes()).hexdigest()}}}}


def _play_vars(tmp_path: Path, release: dict) -> dict:
    srv = tmp_path / "srv"
    return {
        "weft_release": f"{release.get('version') or release['commit']}@{DIGEST}", "weft_workspace_id": "ws1",
        "weft_root": str(srv / "weft"), "weft_state_root": str(srv / "weft-state"),
        "weft_health_minutes": 0, "weft_watch_minutes": 0, "weft_board_bind": "192.0.2.10",
        # A run that fails before it releases its host's lock leaves the holder asleep for this
        # long: a minute, rather than the default two hours of sleeping processes per failure.
        "weft_host_lock_minutes": 1,
        "_weft_role": "workspace", "_weft_workspace_dir": str(srv / "weft/ws1"),
        "_weft_state_dir": "{{ _weft_workspace_state_dir }}",
        "_weft_deploy_dir": str(tmp_path / "clone/platform/services/weft-workspace/deployment"),
        "_weft_label": "workspace ws1",
        "_weft_podman_socket": "/run/user/0/podman/podman.sock",
        "_weft_deploy_env": {"CONTAINER_ENGINE": "podman", "COMPOSE_CMD": "podman compose", "LOCAL_MODE": ""},
        "_weft_health_argv": ["bash", "deploy.sh", "health"],
        "test_release": release,
        # What weft.toml.j2 reads.
        "weft_domain": "weft.example.test",
        "weft_default_provider": "p", "weft_daily_tokens": 1000, "weft_tracker_bot_login": "bot",
        "weft_providers": {"p": {"name": "p", "endpoint": "https://p.example.test", "wire": "openai",
                                 "budget": 1, "models": {"standard": "m"}}},
        "_shared": {"public_key": "0" * 64},
    }


def _run(tmp_path: Path, play: list, extra: dict | None = None, check: bool = False):
    playbook = tmp_path / "pb/run.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    env = {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "ANSIBLE_NOCOLOR": "1"}
    # The state directory is root's on a VM, written with become. Here the run is a user's: the owner
    # is this user and escalation is off, which a launch cannot do (both are internal names, refused
    # as extra vars by refuse-internal-extra-vars.yml, or connection variables).
    me = {"_weft_state_owner": os.environ.get("USER") or str(os.getuid()),
          "_weft_state_group": grp.getgrgid(os.getgid()).gr_name, "ansible_become": False, **(extra or {})}
    args = ["-e", json.dumps(me), *(["--check"] if check else [])]
    proc = run_playbook(playbook, tmp_path, *args, env=env, timeout=180)
    log = tmp_path / "engine.log"
    return proc, (log.read_text() if log.exists() else "")


def _deploy(tmp_path: Path, release: dict, extra: dict | None = None, check: bool = False):
    release = _with_model(tmp_path, release)
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": _play_vars(tmp_path, release),
        # As weft-workspace.yml does it: the lock taken before anything else is written, the deploy
        # under it, the release in `always`.
        "tasks": [
            {"name": "The directories weft-workspace.yml makes", "ansible.builtin.file": {
                "path": "{{ item }}", "state": "directory", "mode": "0755"},
             "loop": ["{{ _weft_workspace_dir }}", "{{ _weft_state_dir }}"]},
            {"name": "Take the host's lock", "ansible.builtin.include_tasks": "tasks/weft-host-lock.yml",
             "vars": {"_weft_lock_action": "take"}},
            {"name": "Under the host's lock",
             "block": [{"name": "One deploy", "ansible.builtin.include_tasks": "tasks/weft-deploy.yml"}],
             "always": [{"name": "Release the host's lock", "ansible.builtin.include_tasks": "tasks/weft-host-lock.yml",
                         "vars": {"_weft_lock_action": "release"}}]},
        ],
    }, {
        # What Deploy weft Staging does after a deploy that passed, in its own play as the launcher
        # has it: record it on GitHub. A host that failed is out of every later play, so this must
        # never be reached after a failed or refused deploy.
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "tasks": [{"name": "Stand-in for the staging GitHub record", "ansible.builtin.copy": {
            "content": "recorded\n", "dest": str(tmp_path / "github-record"), "mode": "0644"}}],
    }]
    return _run(tmp_path, play, extra, check)


def _state(tmp_path: Path) -> Path:
    return tmp_path / "srv/weft-state/workspaces/ws1"


def _workspace(tmp_path: Path) -> Path:
    return tmp_path / "srv/weft/ws1"


def _env(tmp_path: Path) -> str:
    return (tmp_path / "clone/platform/services/weft-workspace/deployment/.env").read_text()


def _ups(log: str) -> list[str]:
    return [line for line in log.splitlines()
            if line.startswith("compose ") and " up " in line and line.endswith(" board")]


def _stops(log: str) -> list[str]:
    return [line for line in log.splitlines() if line.startswith("compose ") and " stop " in line]


def test_the_first_deploy_to_a_host_with_no_env_reaches_up(host):
    proc, log = _deploy(host, _release(NEW, "a"))
    assert proc.returncode == 0, (
        "a fresh host must deploy: its stop runs before .env exists, and must find nothing to stop "
        "rather than fail (agent-cloud#890 B1)\n" + proc.stdout[-4000:])
    assert not _stops(log), log
    assert len(_ups(log)) == 1, log
    # weft.toml names the agent images and the commands the orchestrator runs: it is rendered into
    # the state directory, and nothing of it lands where the board can write.
    toml = (_state(host) / "weft.toml").read_text()
    assert toml.splitlines()[0] == f"# release.json: {DIGEST}", toml[:200]
    assert f"{REGISTRY}/weft-builder@sha256:{'a' * 64}" in toml, toml
    assert not list(_workspace(host).rglob("weft.toml")), "weft.toml is under the mounted workspace directory"
    env = _env(host)
    assert f"WEFT_WORKSPACE_CONFIG={_state(host) / 'weft.toml'}" in env, env
    assert f"WEFT_RELEASE={NEW}" in env, env
    assert (_state(host) / "deploy.state").read_text() == f"healthy {DIGEST}\n"
    assert (host / "github-record").exists()


@pytest.mark.parametrize("avail, deploys", [("8192", True), ("-8192", False)], ids=["room", "negative"])
def test_the_free_space_is_read_with_its_sign(host, avail, deploys):
    # GNU df prints a negative available count once reserved blocks are in use. Read without its
    # sign, -8192 became 8 MiB free and the backup ran into a full disk.
    df = host / "bin/df"
    df.write_text("#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
                  f"echo '/dev/sda1 958192 950000 {avail} 101% /srv'\n")
    df.chmod(0o755)
    proc, log = _deploy(host, _release(NEW, "a"))
    assert (proc.returncode == 0) is deploys, proc.stdout[-4000:]
    assert len(_ups(log)) == (1 if deploys else 0), log
    if not deploys:
        assert "not enough for the backup copy" in proc.stdout, proc.stdout[-4000:]


def test_a_workspace_holds_no_call_port_while_calls_are_off_on_the_rack(host):
    # weft D578: every weft name is proxied by Cloudflare, which carries no UDP, so live calls are
    # off on the rack until a media route is chosen. A [voice] table would start weft-voice and tell
    # browsers to send audio to a port nothing forwards, and a published UDP port is an opening no
    # firewall rule was made for. The deploy above declares no weft_voice_udp and must still pass.
    proc, _ = _deploy(host, _release(NEW, "a"))
    assert proc.returncode == 0, proc.stdout[-4000:]
    toml = (_state(host) / "weft.toml").read_text()
    assert not [line for line in toml.splitlines() if line.strip().startswith("[voice")], (
        "a rack workspace's weft.toml names no [voice] while calls are off (D578):\n" + toml)
    assert "WEFT_VOICE_UDP" not in _env(host), _env(host)
    ports = yaml.safe_load((WS_DIR / "compose.yml").read_text())["services"]["board"]["ports"]
    assert not [port for port in ports if str(port).endswith("/udp")], (
        "the board publishes no UDP port while calls are off on the rack (D578): " + str(ports))


@pytest.mark.parametrize("bind", ["2001:db8::10", "[2001:db8::10]"])
def test_a_workspace_on_an_ipv6_address_is_published_with_it_bracketed(host, bind):
    # weft #585: compose.yml publishes "${WEFT_BOARD_BIND}:${WEFT_BOARD_PORT}:8080", and podman
    # refuses `2001:db8::10:8080:8080` ("invalid port format"); bracketed it is that address.
    proc, log = _deploy(host, _release(NEW, "a"), {"weft_board_bind": bind})
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert "WEFT_BOARD_BIND=[2001:db8::10]\n" in _env(host), _env(host)
    assert len(_ups(log)) == 1, log


def _board_table(tmp_path: Path) -> list[str]:
    toml = (_state(tmp_path) / "weft.toml").read_text()
    board = toml.split("[board]\n", 1)[1].split("\n[", 1)[0]
    return [line for line in board.splitlines() if line and not line.startswith("#")]


PROXY = {"weft_board_trusted_proxies": ["192.0.2.5/32"]}


def test_trusted_proxies_and_the_client_address_header_are_rendered_together(host):
    # From the weft release that carries weft #511, the board refuses trusted_proxies without
    # client_address_header: one without the other is a workspace that never comes up.
    proc, _ = _deploy(host, {**_release(NEW, "a"), **HEADER_KEYS}, PROXY)
    assert proc.returncode == 0, proc.stdout[-4000:]
    board = _board_table(host)
    assert 'trusted_proxies = ["192.0.2.5/32"]' in board, board
    assert 'client_address_header = "CF-Connecting-IP"' in board, (
        "every weft name is proxied by Cloudflare, so the default header is CF-Connecting-IP:\n" + "\n".join(board))


def test_with_no_trusted_proxies_neither_key_is_rendered(host):
    proc, _ = _deploy(host, {**_release(NEW, "a"), **HEADER_KEYS})
    assert proc.returncode == 0, proc.stdout[-4000:]
    board = _board_table(host)
    assert not [line for line in board if line.startswith(("trusted_proxies", "client_address_header"))], board


def _ingest_from(board: list[str]) -> list[str]:
    [line] = [line for line in board if line.startswith("ingest_from = ")]
    return json.loads(line.removeprefix("ingest_from = "))


@pytest.mark.parametrize("site, expected", [
    ({}, ["127.0.0.1/32", "::1/128"]),
    ({"weft_board_ingest_from": ["127.0.0.1/32", "192.0.2.0/24"]}, ["127.0.0.1/32", "192.0.2.0/24", "::1/128"]),
], ids=["no-site-list", "site-lists-loopback"])
def test_the_board_healthcheck_is_always_admitted_from_loopback(host, site, expected):
    # compose.yml's healthcheck fetches /api/workspace from inside the board's container, so the
    # board sees 127.0.0.1, and weft's gate admits nobody its ingest_from does not name. Without
    # loopback every deploy fails wait_for_healthy; listed twice is noise a reader must explain.
    proc, _ = _deploy(host, _release(NEW, "a"), site)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert _ingest_from(_board_table(host)) == expected, (
        "loopback must be in ingest_from exactly once, beside site-config's list:\n" + "\n".join(_board_table(host)))


@pytest.mark.parametrize("keys", [{"deployment_file_keys": ["board", "board.trusted_proxies"]},
                                  {"deployment_file_keys": None}, {}],
                         ids=["release-before-511", "keys-not-listed", "no-keys-field"])
def test_trusted_proxies_on_a_release_that_cannot_name_the_header_are_refused_before_the_stop(host, keys):
    # A release before weft #511 refuses client_address_header as an unknown key, and without it a
    # release after refuses trusted_proxies: either way the board would not start. null means nobody
    # listed the keys, which is not a yes.
    proc, log = _deploy(host, {**_release(NEW, "a"), **keys}, PROXY)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "predates weft's client-address header" in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), "the host was touched before the refusal:\n" + log


def test_a_release_before_the_header_deploys_when_no_proxy_is_trusted(host):
    proc, _ = _deploy(host, _release(NEW, "a"))
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert not [line for line in _board_table(host) if line.startswith("client_address_header")]


def _door_env(tmp_path: Path, extra: dict, inventory: str = "localhost,") -> tuple:
    """The front door's real header and mail checks, then its real .env template, as weft-release.yml
    and the deploy run them: the checks first, the render only if they passed. `podman` is a script
    that logs what it is asked, in engine.log. `inventory` is where the rack's workspaces are."""
    env_file = tmp_path / "door.env"
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "podman").write_text(f'#!/bin/bash\necho "$*" >> "{tmp_path / "engine.log"}"\n')
    (bindir / "podman").chmod(0o755)
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"_weft_release_name": NEW, "_weft_images": {"weft-door": f"{REGISTRY}/weft-door@{DIGEST}"},
                 "weft_door_dir": "/srv/weft-door", "weft_door_bind": "192.0.2.11",
                 "weft_domain": "weft.example.test", **extra},
        "tasks": [
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-bind.yml"), "vars": {"_weft_role": "door"}},
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-door-header.yml")},
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-door-mail.yml"),
             "vars": {"_weft_role": "door"}},
            {"ansible.builtin.template": {"src": str(DOOR_DIR / "templates/door.env.j2"),
                                          "dest": str(env_file), "mode": "0600"}},
        ],
    }]
    playbook = tmp_path / "door.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "ANSIBLE_NOCOLOR": "1"}
    proc = run_playbook(playbook, tmp_path, inventory=inventory, env=env)
    return proc, env_file


def _rack_inventory(tmp_path: Path, workspaces: dict, door: dict | None = None) -> Path:
    """An inventory with the controller, the rack's workspaces ({host: its vars}) and, given `door`,
    a rack front door with those vars. No play reaches any host but localhost."""
    groups = {"weft_workspaces": {"hosts": workspaces}}
    if door is not None:
        groups["weft_door"] = {"hosts": {"weft-door-svc": door}}
    inventory = {"all": {"hosts": {"localhost": {"ansible_connection": "local",
                                                 "ansible_python_interpreter": "{{ ansible_playbook_python }}"}},
                         "children": groups}}
    path = tmp_path / "inventory.yml"
    path.write_text(yaml.safe_dump(inventory))
    return path


def test_the_front_door_is_told_which_header_names_the_client_and_which_proxy_to_believe(tmp_path):
    # weft #484 retired WEFT_FRONT_DOOR_BEHIND_A_PROXY: a door given it alone refuses to start.
    # What replaced it is a header the edge overwrites and the proxies it is believed from, and the
    # door needs both or refuses to start on the one it got.
    proc, env_file = _door_env(tmp_path, {"weft_door_trusted_proxies": ["192.0.2.5/32", " 192.0.2.6/32 "]})
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = env_file.read_text()
    assert "WEFT_DOOR_CLIENT_ADDRESS_HEADER=CF-Connecting-IP\n" in env, (
        "every weft name is proxied by Cloudflare, so the client is in CF-Connecting-IP:\n" + env)
    assert "WEFT_DOOR_TRUSTED_PROXIES=192.0.2.5/32,192.0.2.6/32\n" in env, env
    compose = yaml.safe_load((DOOR_DIR / "compose.yml").read_text())["services"]["door"]["environment"]
    assert "WEFT_FRONT_DOOR_BEHIND_A_PROXY" not in compose, "a door given it alone refuses to start"
    assert compose["WEFT_FRONT_DOOR_CLIENT_ADDRESS_HEADER"].startswith("${WEFT_DOOR_CLIENT_ADDRESS_HEADER:?"), compose
    assert compose["WEFT_FRONT_DOOR_TRUSTED_PROXIES"].startswith("${WEFT_DOOR_TRUSTED_PROXIES:?"), compose


def test_the_front_door_takes_its_own_scheduled_backups_on_the_workspace_s_policy(tmp_path):
    # weft #556: with WEFT_FRONT_DOOR_BACKUPS set nowhere the door takes no copy and `front-door
    # health` says not_scheduled, so the rack held only the copies taken before a deploy. The
    # workspace's policy is every 24 hours, the newest 7 kept.
    proc, env_file = _door_env(tmp_path, PROXIES)
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = _env_lines(env_file)
    assert env["WEFT_DOOR_BACKUP_EVERY_HOURS"] == "24", env_file.read_text()
    assert env["WEFT_DOOR_BACKUP_KEEP"] == "7", env_file.read_text()
    door = yaml.safe_load((DOOR_DIR / "compose.yml").read_text())["services"]["door"]
    scheduled = door["environment"]
    assert scheduled["WEFT_FRONT_DOOR_BACKUPS"] == "${WEFT_DOOR_DIR}/backups", (
        "the schedule's directory must be under the door's own mounted directory: " + str(scheduled))
    assert scheduled["WEFT_FRONT_DOOR_BACKUP_EVERY_HOURS"] == "${WEFT_DOOR_BACKUP_EVERY_HOURS}", scheduled
    assert scheduled["WEFT_FRONT_DOOR_BACKUP_KEEP"] == "${WEFT_DOOR_BACKUP_KEEP}", scheduled
    assert "${WEFT_DOOR_DIR}:${WEFT_DOOR_DIR}" in door["volumes"], (
        "the backups directory is writable only if the door directory is mounted at the same path")


def test_a_site_may_change_the_front_door_s_backup_interval_and_count(tmp_path):
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_door_backup_every_hours": 6, "weft_door_backup_keep": 14})
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = _env_lines(env_file)
    assert (env["WEFT_DOOR_BACKUP_EVERY_HOURS"], env["WEFT_DOOR_BACKUP_KEEP"]) == ("6", "14"), env_file.read_text()


@pytest.mark.parametrize("extra", [{}, {"weft_door_trusted_proxies": []}, {"weft_door_trusted_proxies": [" "]},
                                   {"weft_door_trusted_proxies": "192.0.2.5/32"}],
                         ids=["unset", "empty", "blank", "a-string-not-a-list"])
def test_a_front_door_with_no_proxy_to_believe_is_refused_before_its_env_is_rendered(tmp_path, extra):
    # Behind Caddy with no proxies, every sign-in counts against Caddy's address and ten failures
    # lock everybody out; with the header and no proxies the door refuses to start. Either way the
    # refusal belongs before the stop, so the running door is left as it is.
    proc, env_file = _door_env(tmp_path, extra)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "has no weft_door_trusted_proxies" in proc.stdout, proc.stdout[-4000:]
    assert not env_file.exists(), "the .env was rendered after the refusal"


PROXIES = {"weft_door_trusted_proxies": ["192.0.2.5/32"]}


@pytest.mark.parametrize("bind, rendered", [("2001:db8::11", "[2001:db8::11]"), ("[2001:db8::11]", "[2001:db8::11]"),
                                            ("192.0.2.11", "192.0.2.11")])
def test_a_front_door_s_bind_is_rendered_as_the_host_before_a_port(tmp_path, bind, rendered):
    # weft #585: compose.yml's port line and deploy.sh's readiness URL both put WEFT_DOOR_BIND
    # before `:port`, so .env carries an IPv6 address bracketed, and never twice.
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_door_bind": bind})
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert _env_lines(env_file)["WEFT_DOOR_BIND"] == rendered, env_file.read_text()


def _env_lines(env_file: Path) -> dict:
    return dict(line.split("=", 1) for line in env_file.read_text().splitlines()
                if line and not line.startswith("#"))


def test_staging_s_front_door_mails_a_catcher_on_its_own_loopback_that_sends_nothing(tmp_path):
    # weft #541: the front door refuses to start without mail, and there is no provider yet. Staging's
    # door hands every message to Mailpit, which keeps it. Its links are working sign-up and reset
    # credentials, so they must reach nobody real, and must not cross a network in the clear: the
    # door allows plain SMTP to its own loopback only, which is why the catcher shares its namespace.
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_environment": "staging", "weft_door_mailpit": True})
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = _env_lines(env_file)
    pinned = yaml.safe_load((PLAYBOOKS / "vars/weft.yml").read_text())["_weft_mailpit_image"]
    assert env["WEFT_DOOR_MAILPIT_IMAGE"] in pinned, env
    assert "@sha256:" in env["WEFT_DOOR_MAILPIT_IMAGE"], "every image a weft host runs is pinned by digest"
    assert env["WEFT_DOOR_URL"] == "https://weft.example.test", "every link points at the door's own https address"
    assert env["WEFT_DOOR_MAIL_FROM"] == "no-reply@weft.example.test", env
    log = (tmp_path / "engine.log").read_text()
    assert f"pull {env['WEFT_DOOR_MAILPIT_IMAGE']}" in log, (
        "the catcher is pulled with the checks, before anything stops: a pull that fails after the "
        "stop leaves no front door\n" + log)
    overlay = yaml.safe_load((DOOR_DIR / "compose.mailpit.yml").read_text())["services"]
    door, catcher = overlay["door"], overlay["mailpit"]
    assert door["environment"]["WEFT_FRONT_DOOR_SMTP_SECURITY"] == "plain"
    assert door["environment"]["WEFT_FRONT_DOOR_SMTP_HOST"] == "127.0.0.1", (
        "plain SMTP to anything but loopback refuses to start the door")
    assert catcher["network_mode"] == "service:door", "the door's loopback is the catcher's only if they share it"
    assert catcher["environment"]["MP_SMTP_BIND_ADDR"].startswith("127.0.0.1:"), catcher
    assert catcher["image"].startswith("${WEFT_DOOR_MAILPIT_IMAGE:?"), "any default would be a tag"
    assert not [key for key in catcher["environment"] if "RELAY" in key or "FORWARD" in key], (
        "a relay or a forward is how a catcher sends real mail")
    assert not [arg for arg in catcher.get("command", []) if "relay" in arg or "forward" in arg], catcher
    assert all(port.startswith("127.0.0.1:") for port in door["ports"]), (
        "the catcher's UI has no sign-in and shows live links: the VM's loopback only\n" + str(door["ports"]))


@pytest.mark.parametrize("environment", ["", "production"], ids=["unset", "neither-staging-nor-rack"])
def test_a_front_door_outside_staging_and_the_rack_with_the_mail_catcher_is_refused_before_its_env_is_rendered(
        tmp_path, environment):
    # A catcher is a front door whose every sign-up and reset reaches nobody. Only staging, and the
    # rack before its first customer, may run one; anything else is refused with the checks, so the
    # running door is untouched.
    extra = {**PROXIES, "weft_door_mailpit": True}
    if environment:
        extra["weft_environment"] = environment
    proc, env_file = _door_env(tmp_path, extra)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "may run it" in proc.stdout and "Nothing has changed" in proc.stdout, proc.stdout[-4000:]
    assert not env_file.exists(), "the .env was rendered after the refusal"
    assert not (tmp_path / "engine.log").exists(), "the catcher was pulled after the refusal"


@pytest.mark.parametrize("workspaces", [{}, {"weft-ws-a": {"weft_workspace_owner": "operator"},
                                             "weft-ws-b": {"weft_workspace_owner": "operator"}}],
                         ids=["no-workspace-yet", "every-workspace-the-operator-s"])
def test_the_rack_s_front_door_keeps_the_mail_catcher_while_no_workspace_is_a_customer_s(tmp_path, workspaces):
    # Jacob, 2026-11-17 (weft #332): the rack's front door serves only the operator's own people until
    # the first customer, so it may mail the catcher, published exactly as staging's is.
    inventory = _rack_inventory(tmp_path, workspaces)
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_environment": "rack", "weft_door_mailpit": True}, inventory)
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = _env_lines(env_file)
    assert "@sha256:" in env["WEFT_DOOR_MAILPIT_IMAGE"], env
    assert f"pull {env['WEFT_DOOR_MAILPIT_IMAGE']}" in (tmp_path / "engine.log").read_text()


@pytest.mark.parametrize("owner", [None, "customer", "Operator", ""], ids=["unmarked", "customer", "miscased", "empty"])
def test_the_rack_s_front_door_is_refused_the_mail_catcher_once_a_workspace_is_a_customer_s(tmp_path, owner):
    # A customer's sign-ups and resets would reach nobody, and their links would sit in a catcher only
    # the operator reads. Fail closed: a workspace nobody marked as the operator's own is a customer's.
    customer = {} if owner is None else {"weft_workspace_owner": owner}
    inventory = _rack_inventory(tmp_path, {"weft-ws-a": {"weft_workspace_owner": "operator"}, "weft-ws-b": customer})
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_environment": "rack", "weft_door_mailpit": True}, inventory)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "workspace weft-ws-b is not marked" in proc.stdout, proc.stdout[-4000:]
    assert "workspace weft-ws-a is not marked" not in proc.stdout, "the operator's own workspace was refused"
    assert not env_file.exists(), "the .env was rendered after the refusal"
    assert not (tmp_path / "engine.log").exists(), "the catcher was pulled after the refusal"


def test_staging_s_front_door_keeps_the_mail_catcher_whoever_the_rack_s_workspaces_belong_to(tmp_path):
    inventory = _rack_inventory(tmp_path, {"weft-ws-b": {}})
    proc, _ = _door_env(tmp_path, {**PROXIES, "weft_environment": "staging", "weft_door_mailpit": True}, inventory)
    assert proc.returncode == 0, proc.stdout[-4000:]


def _workspace_mail_check(tmp_path: Path, workspace: dict, door: dict | None, in_rack_group: bool = False):
    """The real tasks/weft-door-mail.yml as tasks/weft-release.yml includes it for a workspace, with
    localhost as the workspace (in weft_workspaces when `in_rack_group`) and `door` as the rack's
    front door, then a stand-in for the stop."""
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"_weft_role": "workspace", **workspace},
        "tasks": [
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-door-mail.yml")},
            {"name": "Stand-in for the stop", "ansible.builtin.copy": {
                "content": "stopped\n", "dest": str(tmp_path / "stopped"), "mode": "0644"}},
        ],
    }]
    playbook = tmp_path / "mail.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    inventory = _rack_inventory(tmp_path, {}, door)
    if in_rack_group:
        declared = yaml.safe_load(inventory.read_text())
        declared["all"]["children"]["weft_workspaces"]["hosts"] = {"localhost": None}
        inventory.write_text(yaml.safe_dump(declared))
    return run_playbook(playbook, tmp_path, inventory=inventory, env={"ANSIBLE_NOCOLOR": "1"})


@pytest.mark.parametrize("owner, environment, in_rack_group", [
    (None, "rack", False), ("customer", "rack", False),
    # A rack workspace misdeclared as staging: Stand Up and Deploy weft Workspace accept it, so the
    # staging skip must not open for a host in weft_workspaces.
    (None, "staging", True),
], ids=["unmarked", "customer", "rack-host-declared-staging"])
def test_a_customer_s_workspace_is_refused_while_the_rack_s_front_door_has_the_mail_catcher(
        tmp_path, owner, environment, in_rack_group):
    # Standing a customer's workspace up does not redeploy the front door, so the door's own check
    # would not see it: the workspace's deploy refuses instead, before anything stops.
    workspace = {"weft_environment": environment}
    if owner is not None:
        workspace["weft_workspace_owner"] = owner
    proc = _workspace_mail_check(tmp_path, workspace, {"weft_door_mailpit": True}, in_rack_group)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "counts as a customer's workspace" in proc.stdout and "weft-door-svc" in proc.stdout, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


@pytest.mark.parametrize("workspace, door", [
    ({"weft_environment": "rack", "weft_workspace_owner": "operator"}, {"weft_door_mailpit": True}),
    ({"weft_environment": "rack"}, {}),
    ({"weft_environment": "rack"}, None),
    ({"weft_environment": "staging"}, {"weft_door_mailpit": True}),
], ids=["the-operator-s-own", "door-without-the-catcher", "no-rack-door", "staging"])
def test_a_workspace_deploys_when_the_mail_catcher_reaches_no_customer(tmp_path, workspace, door):
    proc = _workspace_mail_check(tmp_path, workspace, door)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()


def test_a_front_door_without_the_mail_catcher_renders_none_of_it(tmp_path):
    proc, env_file = _door_env(tmp_path, {**PROXIES, "weft_environment": "rack"})
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert not [key for key in _env_lines(env_file) if "MAIL" in key or key == "WEFT_DOOR_URL"], (
        "deploy.sh loads the catcher's overlay from .env alone\n" + env_file.read_text())
    assert not (tmp_path / "engine.log").exists(), "nothing of the catcher is pulled"


def _bind_check(tmp_path: Path, role: str, bind: dict, inventory: str = "localhost,"):
    """The real tasks/weft-bind.yml, as tasks/weft-release.yml includes it for every deploy and
    rollback, then a file standing in for the stop that comes after it."""
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"_weft_role": role, **bind},
        "tasks": [
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-bind.yml")},
            {"name": "Stand-in for the stop", "ansible.builtin.copy": {
                "content": "stopped\n", "dest": str(tmp_path / "stopped"), "mode": "0644"}},
        ],
    }]
    playbook = tmp_path / "bind.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    return run_playbook(playbook, tmp_path, inventory=inventory, env={"ANSIBLE_NOCOLOR": "1"})


REFUSED_BINDS = ["0.0.0.0", "::", "[::]", "0:0:0:0:0:0:0:0", "127.0.0.1", "127.1.2.3", "::1", "[::1]",
                 "::ffff:127.0.0.1", "localhost", "LOCALHOST", " ",
                 # weft #582: spellings the text match let through.
                 "::0", "0::0", "0::1", "::ffff:7f00:1",
                 # weft #585: a name, which podman refused at `compose up`, after the stop.
                 "weft-ws1.example.test"]


@pytest.mark.parametrize("role, key", [("workspace", "weft_board_bind"), ("door", "weft_door_bind")])
@pytest.mark.parametrize("bind", REFUSED_BINDS)
def test_a_wildcard_loopback_or_named_bind_is_refused_before_anything_stops(tmp_path, role, key, bind):
    # weft #580: the board and the door run on pasta, which keeps a connection's source address.
    # Published on a wildcard or loopback, a process on the VM connecting to 127.0.0.1 arrives as
    # 127.0.0.1 (measured on podman 4.9.3), and the board's ingest_from always admits loopback for
    # its healthcheck: every local process would be admitted as that healthcheck.
    proc = _bind_check(tmp_path, role, {key: bind})
    assert proc.returncode != 0, f"{key}={bind!r} was accepted\n" + proc.stdout[-4000:]
    assert f"{key} is" in proc.stdout and "Nothing has changed" in proc.stdout, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


@pytest.mark.parametrize("role", ["workspace", "door"])
def test_an_unset_bind_is_the_host_s_address_and_is_held_to_the_same_rule(tmp_path, role):
    # workspace.env.j2 and door.env.j2 publish on ansible_host when no bind is set.
    proc = _bind_check(tmp_path, role, {"ansible_host": "127.0.0.1"})
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists()


@pytest.mark.parametrize("role, key", [("workspace", "weft_board_bind"), ("door", "weft_door_bind")])
def test_an_unset_bind_on_a_host_addressed_by_name_is_refused_naming_ansible_host(tmp_path, role, key):
    # weft #585: with no bind, the env templates publish on ansible_host, which inventory may give as
    # a name. The refusal names where the value came from, so the person knows which line to change.
    proc = _bind_check(tmp_path, role, {"ansible_host": "weft-ws1.example.test"})
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert f"ansible_host ({key} is unset) is 'weft-ws1.example.test'" in proc.stdout, proc.stdout[-4000:]
    assert "not an IP address" in proc.stdout and "Nothing has changed" in proc.stdout, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


def test_local_mode_publishes_on_loopback(tmp_path):
    # A local-dev inventory puts every host at 127.0.0.1, with the edge on the same machine.
    proc = _bind_check(tmp_path, "workspace", {"weft_board_bind": "127.0.0.1"}, inventory=LOCAL_DEV)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()


@pytest.mark.parametrize("role, bind", [
    ("workspace", {"weft_board_bind": "192.0.2.10"}), ("door", {"weft_door_bind": "2001:db8::10"}),
    ("workspace", {"ansible_host": "192.0.2.10"}),
    # Each role reads its own key: the other role's loopback is not this one's bind.
    ("door", {"weft_board_bind": "127.0.0.1", "weft_door_bind": "192.0.2.11"}),
], ids=["board-address", "door-ipv6", "host-address", "own-key"])
def test_the_vm_s_own_address_is_accepted_as_a_bind(tmp_path, role, bind):
    proc = _bind_check(tmp_path, role, bind)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()


def _default_gateway() -> str | None:
    """This machine's IPv4 default gateway, which the real task gathers as the VM's (/proc/net/route)."""
    try:
        lines = Path("/proc/net/route").read_text().splitlines()[1:]
    except OSError:
        return None
    for fields in (line.split() for line in lines):
        if len(fields) > 3 and fields[1] == "00000000" and int(fields[3], 16) & 2:  # RTF_GATEWAY
            return str(ipaddress.IPv4Address(int(fields[2], 16).to_bytes(4, "little")))
    return None


@pytest.mark.parametrize("role, peers", [
    ("workspace", {"weft_board_trusted_proxies": ["192.0.2.0/24"]}),
    ("door", {"weft_door_trusted_proxies": ["192.0.2.0/24"]}),
    ("workspace", {"weft_board_ingest_from": ["169.254.1.2/32"]}),
    ("door", {"weft_door_trusted_proxies": ["169.254.1.2/32"]}),
], ids=["board-range", "door-range", "ingest-pasta-guest", "door-pasta-guest"])
def test_believed_peers_that_hold_the_vm_s_own_processes_are_refused_before_anything_stops(tmp_path, role, peers):
    # weft #582: under pasta a process or container on the VM arrives as the default gateway
    # (podman 4.9.3) or 169.254.1.2 (5.3 on), and a trusted proxy may name any client it likes. A
    # range trusts whatever else is in it, so trusted_proxies is the Caddy host alone, as a /32.
    bind = {"weft_board_bind": "192.0.2.10"} if role == "workspace" else {"weft_door_bind": "192.0.2.11"}
    proc = _bind_check(tmp_path, role, {**bind, **peers})
    assert proc.returncode != 0, f"{peers} was accepted\n" + proc.stdout[-4000:]
    assert "Nothing has changed" in proc.stdout, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


@pytest.mark.parametrize("key", ["weft_board_trusted_proxies", "weft_board_ingest_from"])
def test_the_gateway_the_task_gathers_is_refused_as_a_believed_peer(tmp_path, key):
    # The gateway is read from the host the play runs on, not passed in: every weft play runs
    # gather_facts: false, so a task that only read the fact would never see one.
    gateway = _default_gateway()
    if gateway is None:
        pytest.skip("this machine has no IPv4 default route to stand in for the VM's")
    proc = _bind_check(tmp_path, "workspace", {"weft_board_bind": "192.0.2.10", key: [f"{gateway}/32"]})
    assert proc.returncode != 0, f"{key} holding the gateway {gateway} was accepted\n" + proc.stdout[-4000:]
    assert f"holds {gateway}" in proc.stdout, proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


@pytest.mark.parametrize("role, peers", [
    ("workspace", {"weft_board_trusted_proxies": ["198.51.100.5/32"], "weft_board_ingest_from": ["203.0.113.0/24"]}),
    ("door", {"weft_door_trusted_proxies": ["198.51.100.5/32"]}),
], ids=["board", "door"])
def test_the_caddy_host_alone_and_ingest_sources_clear_of_the_vm_are_accepted(tmp_path, role, peers):
    bind = {"weft_board_bind": "192.0.2.10"} if role == "workspace" else {"weft_door_bind": "192.0.2.11"}
    proc = _bind_check(tmp_path, role, {**bind, **peers})
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()


def test_local_mode_does_not_judge_believed_peers(tmp_path):
    # Local mode is the operator's own machine; its edge and every collector are on it.
    proc = _bind_check(tmp_path, "workspace", {"weft_board_bind": "127.0.0.1",
                                               "weft_board_ingest_from": ["192.0.2.0/24"]}, inventory=LOCAL_DEV)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()


PASTA_ENGINE = """#!/bin/bash
echo "$*" >> "{log}"
printf '%s' "$(cat "{answer}")"
exit {rc}
"""


def _pasta_check(tmp_path: Path, answer: str, rc: int = 0):
    """The real tasks/assert-podman-pasta.yml, as weft-workspace.yml and weft-door.yml include it,
    against a `podman` that prints `answer` for `info` and exits `rc`. A file stands in for the stop
    that tasks/weft-deploy.yml makes after it."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (tmp_path / "answer").write_text(answer)
    (bindir / "podman").write_text(PASTA_ENGINE.format(log=tmp_path / "engine.log", answer=tmp_path / "answer", rc=rc))
    (bindir / "podman").chmod(0o755)
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "tasks": [
            {"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/assert-podman-pasta.yml"),
             "vars": {"_app_for": "weft's board"}},
            {"name": "Stand-in for the stop", "ansible.builtin.copy": {
                "content": "stopped\n", "dest": str(tmp_path / "stopped"), "mode": "0644"}},
        ],
    }]
    playbook = tmp_path / "pasta.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "ANSIBLE_NOCOLOR": "1"}
    return run_playbook(playbook, tmp_path, env=env)


@pytest.mark.parametrize("answer, rc", [("", 0), ("\n", 0), ("", 125)], ids=["no-pasta", "blank", "podman-failed"])
def test_a_host_whose_podman_has_no_pasta_is_refused_before_anything_stops(tmp_path, answer, rc):
    # weft #580: the board and the front door run on pasta so that they see the Caddy host's
    # address; from a rootless bridge every request came from their own bridge address. podman
    # only recommends passt, and without it the new container fails at creation, after the stop
    # has taken the running one away. `podman info` names no pasta when podman could not run one.
    proc = _pasta_check(tmp_path, answer, rc)
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "weft's board runs on podman's pasta network mode" in proc.stdout, proc.stdout[-4000:]
    assert "Run Install Podman" in proc.stdout, "the refusal names the fix:\n" + proc.stdout[-4000:]
    assert not (tmp_path / "stopped").exists(), "the stop was reached after the refusal"


def test_a_host_whose_podman_names_its_pasta_goes_on_to_the_deploy(tmp_path):
    proc = _pasta_check(tmp_path, "/usr/bin/pasta\n")
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert (tmp_path / "stopped").exists()
    assert (tmp_path / "engine.log").read_text() == "info --format {{.Host.Pasta.Executable}}\n", (
        "the read must be podman's own answer, which is what a container's creation will use")


DOOR_ENGINE = """#!/bin/bash
echo "$*" >> "{log}"
case "$1 $2" in
  "container exists") [ -e "{left}" ] ;;
esac
"""


EDGE_INVENTORY = """\
localhost ansible_connection=local
[weft_door]
door1 ansible_host={door}
[weft_workspaces]
ws1 ansible_host=192.0.2.10 weft_workspace_name=acme {board}
"""


def _edge_fragment(tmp_path: Path, door: str, board: str) -> str:
    """caddy-site.j2 rendered as weft-edge.yml renders it, from an inventory of one door and one workspace."""
    inventory = tmp_path / "inventory.ini"
    inventory.write_text(EDGE_INVENTORY.format(door=door, board=board))
    out = tmp_path / "site.caddy"
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {"weft_domain": "weft.example.test", "_weft_door_hosts": "{{ groups['weft_door'] }}",
                 "_weft_workspace_hosts": "{{ groups['weft_workspaces'] }}"},
        "tasks": [{"ansible.builtin.template": {"src": str(DOOR_DIR / "templates/caddy-site.j2"),
                                                "dest": str(out), "mode": "0644"}}],
    }]
    playbook = tmp_path / "edge.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    proc = run_playbook(playbook, tmp_path, inventory=inventory, env={"ANSIBLE_NOCOLOR": "1"})
    assert proc.returncode == 0, proc.stdout[-4000:]
    return out.read_text()


@pytest.mark.parametrize("door, board", [
    ("2001:db8::11", "weft_board_bind=2001:db8::10"),
    ("192.0.2.99 weft_door_bind=[2001:db8::11]", "weft_board_bind=[2001:db8::10]"),
], ids=["bare", "already-bracketed"])
def test_the_edge_reaches_a_door_and_a_workspace_published_on_ipv6(tmp_path, door, board):
    # weft #585: `reverse_proxy 2001:db8::10:8080` is not a host and a port Caddy can split. Each
    # upstream is the host's bind (or ansible_host), bracketed once, whichever way inventory wrote it.
    proxied = sorted(line.strip() for line in _edge_fragment(tmp_path, door, board).splitlines()
                     if line.strip().startswith("reverse_proxy "))
    assert proxied == ["reverse_proxy [2001:db8::10]:8080",
                       "reverse_proxy [2001:db8::11]:8081", "reverse_proxy [2001:db8::11]:8081"], proxied


def test_the_edge_reaches_an_ipv4_host_as_written(tmp_path):
    proxied = sorted(line.strip() for line in _edge_fragment(tmp_path, "192.0.2.11", "").splitlines()
                     if line.strip().startswith("reverse_proxy "))
    assert proxied == ["reverse_proxy 192.0.2.10:8080",
                       "reverse_proxy 192.0.2.11:8081", "reverse_proxy 192.0.2.11:8081"], proxied


def _door_deploy_sh(tmp_path: Path, port: int, catcher: bool, left_behind: bool, command: str,
                    bind: str = "127.0.0.1", drop: str | None = None):
    """The front door's real deploy.sh, against a podman that logs its arguments and says whether a
    catcher container is left on the host."""
    clone = tmp_path / "clone/platform"
    door_dir = clone / "services/weft-door/deployment"
    shutil.copytree(DOOR_DIR, door_dir, ignore=shutil.ignore_patterns(".env", "door.key"))
    (clone / "lib").symlink_to(REPO / "platform/lib")
    env = (f"WEFT_DOOR_IMAGE={REGISTRY}/weft-door@{DIGEST}\nWEFT_DOOR_DIR=/srv/weft-door\n"
           f"WEFT_DOOR_BIND={bind}\nWEFT_DOOR_PORT={port}\n"
           "WEFT_DOOR_WORKSPACE_URL=https://{name}.weft.example.test\n"
           "WEFT_DOOR_CLIENT_ADDRESS_HEADER=CF-Connecting-IP\nWEFT_DOOR_TRUSTED_PROXIES=192.0.2.5/32\n")
    if catcher:
        env += f"WEFT_DOOR_MAILPIT_IMAGE=docker.io/axllent/mailpit@{DIGEST}\n"
    if drop:
        env = "".join(line + "\n" for line in env.splitlines() if not line.startswith(f"{drop}="))
    (door_dir / ".env").write_text(env)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    left = tmp_path / "catcher-left"
    if left_behind:
        left.touch()
    (bindir / "podman").write_text(DOOR_ENGINE.format(log=tmp_path / "engine.log", left=left))
    (bindir / "podman").chmod(0o755)
    proc = subprocess.run(["bash", "deploy.sh", command], cwd=door_dir, capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
                               "CONTAINER_ENGINE": "podman", "COMPOSE_CMD": "podman compose", "LOCAL_MODE": ""})
    log = tmp_path / "engine.log"
    return proc, (log.read_text().splitlines() if log.exists() else [])


class _Page(DrainingHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("command", ["up", "stop"])
def test_the_mail_catcher_stops_and_starts_with_the_door_whose_namespace_it_shares(tmp_path, command):
    # podman refuses to remove a container another shares the network namespace of, so recreating the
    # door alone fails while the catcher exists, and podman-compose still exits 0 and starts the OLD
    # door again: a deploy that reports a release it is not running.
    with serve(_Page) as url:
        proc, log = _door_deploy_sh(tmp_path, int(url.rsplit(":", 1)[1]), True, False, command)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    composed = [line for line in log if line.startswith("compose ")]
    assert composed and all("-f compose.mailpit.yml" in line for line in composed), log
    assert composed[-1].endswith(" door mailpit"), composed


def test_a_front_door_on_an_ipv6_address_passes_its_readiness_check(tmp_path):
    # weft #585: deploy.sh waits on http://${WEFT_DOOR_BIND}:${WEFT_DOOR_PORT}/. With the bind as
    # door.env.j2 writes it, bracketed, that is a URL; bare, `up` would wait out its timeout and fail.
    with ExitStack() as stack:
        try:
            url = stack.enter_context(serve(_Page, host="::1"))
        except OSError as e:
            pytest.skip(f"this machine cannot listen on IPv6 loopback: {e}")
        port = int(url.rsplit(":", 1)[1])
        proc, _ = _door_deploy_sh(tmp_path, port, False, False, "up", bind="[::1]")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"front door at http://[::1]:{port}/" in proc.stdout + proc.stderr, proc.stdout + proc.stderr


def test_a_mail_catcher_the_env_no_longer_names_is_removed_before_the_door_is_recreated(tmp_path):
    # Stopped, it still holds the door's namespace: recreating the door would fail, and the old door
    # would start again on the old image.
    with serve(_Page) as url:
        proc, log = _door_deploy_sh(tmp_path, int(url.rsplit(":", 1)[1]), False, True, "up")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    removed = log.index("rm -f weft-door-mailpit")
    up = next(i for i, line in enumerate(log) if line.startswith("compose ") and " up " in line)
    assert removed < up, log
    assert log[up].endswith(" door") and "compose.mailpit.yml" not in log[up], log


def test_a_host_already_on_its_pin_is_left_alone(host):
    # Waves come from per-host pins, so a rollout reaches hosts whose pins did not change; each of
    # them must be left running, not stopped, backed up and restarted.
    release = _release(NEW, "a")
    proc, _ = _deploy(host, release)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (host / "engine.log").unlink()

    proc, log = _deploy(host, release)

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert "already runs" in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), "a host on its pin was redeployed:\n" + log


def test_a_host_on_its_pin_is_redeployed_when_asked(host):
    release = _release(NEW, "a")
    proc, _ = _deploy(host, release)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (host / "engine.log").unlink()

    proc, log = _deploy(host, release, {"weft_force_redeploy": True})

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert len(_ups(log)) == 1, log


def test_a_redeploy_stops_the_orchestrator_before_capture_and_the_board(host):
    # The orchestrator ends its agent sessions first, so nothing is still writing when capture and
    # then the board people are reading go away. Not the reverse of the start order (board first).
    release = _release(NEW, "a")
    proc, _ = _deploy(host, release)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (host / "engine.log").unlink()

    proc, log = _deploy(host, release, {"weft_force_redeploy": True})

    assert proc.returncode == 0, proc.stdout[-4000:]
    stopped = [line.rsplit(" ", 1)[-1] for line in _stops(log)]
    assert stopped == ["orchestrator", "capture", "board"], log
    # The fake engine tries the host's lock at each stop and at each read of what runs: the real
    # holder must have it every time (a holder that died after the taker returned would not).
    assert "LOCK-FREE-AT-" not in log and "LOCK-PROBE-FAILED" not in log, (
        "the host was read or stopped while its lock was free, or the probe did not run:\n" + log)
    assert log.count("LOCK-HELD-AT-STOP") == 3 and log.count("LOCK-HELD-AT-READ") == 3, log


def test_a_failed_health_check_fails_the_run_and_rolls_nothing_back(host):
    # The release to go back to is the host's previous pin, in site-config's history, and a
    # person chooses it. So the deploy fails, leaves the host as it is, and says how to go back.
    proc, _ = _deploy(host, _release(OLD, "b"))
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(_release(OLD, "b")["images"]["weft-workspace"])
    (_workspace(host) / "weft.db").write_bytes(b"catalog")
    (host / "engine.log").unlink()
    (host / "unhealthy").write_text(f"sha256:{'a' * 64}")

    proc, log = _deploy(host, _release(NEW, "a"))

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert len(_ups(log)) == 1, "only the new release may have been started:\n" + log
    assert " restore " not in log, "a deploy restored by itself:\n" + log
    assert "Roll Back weft Host" in proc.stdout and "/srv/weft/ws1/deploys/set-1" in proc.stdout, proc.stdout[-4000:]
    backups = [line for line in log.splitlines() if " backup " in line]
    assert backups and f"--from {OLD} --to {NEW}" in backups[0], log
    assert f"WEFT_RELEASE={NEW}" in _env(host)
    assert (_state(host) / "deploy.state").read_text() == f"deploying {DIGEST}\n", \
        "a deploy that failed its health check must not leave the host marked healthy"


def test_a_host_that_failed_its_deploy_is_deployed_again_on_relaunch(host):
    # A failed host runs the pinned image, so the image alone cannot say it is done: a re-launch
    # must deploy it again, and the staging GitHub record must still not be written.
    release = _release(NEW, "a")
    (host / "unhealthy").write_text(f"sha256:{'a' * 64}")
    proc, _ = _deploy(host, release)
    assert proc.returncode != 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (host / "engine.log").unlink()

    proc, log = _deploy(host, release)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "already runs" not in proc.stdout, "a host whose deploy failed was taken as done:\n" + proc.stdout[-4000:]
    assert len(_ups(log)) == 1, "the re-launch must deploy the failed host again:\n" + log
    assert not (host / "github-record").exists(), "a failed deploy was followed by the staging GitHub record"


def test_a_host_marked_healthy_at_another_digest_is_deployed(host):
    release = _release(NEW, "a")
    proc, _ = _deploy(host, release)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (_state(host) / "deploy.state").write_text(f"healthy sha256:{'e' * 64}\n")
    (host / "engine.log").unlink()

    proc, log = _deploy(host, release)

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert len(_ups(log)) == 1, log
    assert (_state(host) / "deploy.state").read_text() == f"healthy {DIGEST}\n"


def _lock_file(tmp_path: Path) -> Path:
    return _state(tmp_path) / "deploy.lock"


def _lock_is_free(tmp_path: Path) -> bool:
    with open(_lock_file(tmp_path), "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(f, fcntl.LOCK_UN)
        return True


def test_a_deploy_is_refused_while_another_run_holds_the_host_s_lock(host):
    # Semaphore runs a deploy and a rollback of one host side by side if both are launched; their
    # stop, backup, start and deploy.state writes would interleave. The second run must stop before
    # it touches the host, and say which run holds it.
    _state(host).mkdir(parents=True)
    with open(_lock_file(host), "w") as held:
        held.write("'Roll back one weft host by hand' since 2026-12-02T10:00:00Z\n")
        held.flush()
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)

        proc, log = _deploy(host, _release(NEW, "a"))

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "locked by another deploy or rollback" in proc.stdout, proc.stdout[-4000:]
    assert "Roll back one weft host by hand" in proc.stdout, "the refusal must name the run holding the host"
    assert not _stops(log) and not _ups(log), "a locked host was touched:\n" + log
    assert not (_state(host) / "deploy.state").exists(), "a refused run marked the host deploying"


@pytest.mark.parametrize("healthy", [True, False], ids=["passed", "failed-health"])
def test_a_deploy_releases_the_host_s_lock_however_it_ends(host, healthy):
    # A lock left held by a finished run would refuse every later launch against the host until it
    # lapsed, including the rollback a failed deploy tells the person to launch.
    if not healthy:
        (host / "unhealthy").write_text(f"sha256:{'a' * 64}")

    proc, _ = _deploy(host, _release(NEW, "a"))

    assert (proc.returncode == 0) is healthy, proc.stdout[-4000:]
    assert _lock_is_free(host), "the deploy ended and left its host locked:\n" + proc.stdout[-4000:]


def _lock_scripts() -> dict:
    """The taker and the keeper (renew and release) as weft-host-lock.yml holds them."""
    scripts = {}
    for task in _tasks(yaml.safe_load((PLAYBOOKS / "tasks/weft-host-lock.yml").read_text())):
        for name in ("_weft_lock_taker", "_weft_lock_keeper"):
            if name in (task.get("vars") or {}):
                scripts[name] = task["vars"][name]
    assert set(scripts) == {"_weft_lock_taker", "_weft_lock_keeper"}, scripts
    return scripts


def _run_lock_script(tmp_path: Path, name: str, *args: str, prelude: str = "") -> subprocess.CompletedProcess:
    script = tmp_path / f"{name}.py"
    script.write_text(_lock_scripts()[name])
    runner = f"import os, sys\n{prelude}\nsrc = sys.argv.pop(1)\nexec(compile(open(src).read(), src, 'exec'))"
    return run([sys.executable, "-c", runner, str(script), *args], tmp_path, cwd=tmp_path,
               env={"PATH": os.environ["PATH"]}, timeout=30)


def test_the_lock_is_reported_taken_only_once_its_holder_is_ready(tmp_path):
    # The taker returns the holder's pid, and the run goes on to stop the host on that evidence. A
    # holder that died while it was being set up holds nothing once the taker exits, so the taker
    # must fail without printing a pid, and the lock must be free.
    _state(tmp_path).mkdir(parents=True)
    proc = _run_lock_script(tmp_path, "_weft_lock_taker", str(_lock_file(tmp_path)), "60", "a drill",
                            prelude="os.devnull = '/nonexistent/devnull'")
    assert proc.returncode not in (0, 75), (proc.returncode, proc.stdout, proc.stderr)
    assert not proc.stdout.strip(), "a taker whose holder died reported a holder: " + proc.stdout
    assert "before it was ready" in proc.stderr, proc.stderr
    assert _lock_is_free(tmp_path)


def test_a_renewal_or_release_acts_only_on_this_run_s_holder(tmp_path):
    # The holder is named by pid and token. A run that holds a stale name (its lease lapsed and
    # another run took the host) must neither renew nor stop the holder that is not its own.
    _state(tmp_path).mkdir(parents=True)
    lock = str(_lock_file(tmp_path))
    taken = _run_lock_script(tmp_path, "_weft_lock_taker", lock, "60", "a drill")
    assert taken.returncode == 0, taken.stderr
    pid, token = taken.stdout.split()
    try:
        assert not _lock_is_free(tmp_path)
        stale = _run_lock_script(tmp_path, "_weft_lock_keeper", "release", f"{pid} {'0' * 16}", lock)
        assert stale.returncode == 3 and "another run holds it" in stale.stderr, (stale.returncode, stale.stderr)
        assert not _lock_is_free(tmp_path), "a stale name released another run's lock"

        renewed = _run_lock_script(tmp_path, "_weft_lock_keeper", "renew", f"{pid} {token}", lock)
        assert renewed.returncode == 0, renewed.stderr
        assert "renewed 1 times" in _lock_file(tmp_path).read_text()

        released = _run_lock_script(tmp_path, "_weft_lock_keeper", "release", f"{pid} {token}", lock)
        assert released.returncode == 0 and "released" in released.stdout, released.stderr
        assert _lock_is_free(tmp_path)

        lapsed = _run_lock_script(tmp_path, "_weft_lock_keeper", "renew", f"{pid} {token}", lock)
        assert lapsed.returncode == 3 and "lapsed" in lapsed.stderr, (lapsed.returncode, lapsed.stderr)
    finally:
        try:
            os.kill(int(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_a_lock_that_cannot_be_taken_is_not_reported_as_held_by_another_run(tmp_path):
    # A missing state directory (or a link planted at the lock's name) is not a run to wait for.
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"_weft_state_dir": str(tmp_path / "missing"), "_weft_label": "workspace ws1",
                 "weft_health_minutes": 0, "weft_watch_minutes": 0, "weft_host_lock_minutes": 1},
        "tasks": [{"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-host-lock.yml"),
                   "vars": {"_weft_lock_action": "take"}}],
    }]
    playbook = tmp_path / "take.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    proc = run_playbook(playbook, tmp_path, "-e", json.dumps({"ansible_become": False}), env={"ANSIBLE_NOCOLOR": "1"})
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "lock could not be taken" in proc.stdout and "exists, is root's" in proc.stdout, proc.stdout[-3000:]
    assert "locked by another deploy or rollback" not in proc.stdout, proc.stdout[-3000:]


def test_a_run_that_lost_its_lock_writes_nothing_more(host):
    # The lease lapses if a run outlives it, and another run may then hold the host. The first run
    # must find that out at its next write and stop, not render, start or mark the host.
    proc, _ = _deploy(host, _release(OLD, "b"))
    assert proc.returncode == 0, proc.stdout[-4000:]
    (_workspace(host) / "weft.db").write_bytes(b"catalog")
    (host / "engine.log").unlink()
    # During the backup, the holder goes away as a lapsed lease does.
    hook = host / "on-backup"
    hook.write_text("#!/bin/sh\nexec python3 -c 'import os, re, signal, sys; "
                    "held = open(sys.argv[1]).read(); "
                    "os.kill(int(re.search(r\"[(]pid ([0-9]+),\", held).group(1)), signal.SIGKILL)' "
                    f"'{_lock_file(host)}'\n")
    hook.chmod(0o755)

    proc, log = _deploy(host, _release(NEW, "a"))

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "no longer holds the host's lock" in proc.stdout, proc.stdout[-4000:]
    assert not _ups(log), "a run that lost its lock started the host:\n" + log
    assert f"WEFT_RELEASE={OLD}" in _env(host), "a run that lost its lock rendered .env"
    assert (_state(host) / "deploy.release").read_text() == f"{OLD}\n"
    assert (_state(host) / "deploy.state").read_text() == f"deploying {DIGEST}\n"


def test_the_workspace_play_takes_the_lock_before_it_places_the_monorepo(tmp_path):
    # Every run on a host executes deploy.sh from one checkout, and placing the monorepo updates it
    # with force. A second run that placed it before trying the lock could swap the scripts under
    # the run holding the host, even though it is then refused. So the real play, launched while
    # another run holds the host, must stop before placement.
    srv = tmp_path / "srv"
    state = srv / "weft-state/workspaces/ws1"
    state.mkdir(parents=True)
    clone = tmp_path / "clone-never-placed"
    host_vars = {
        "ansible_connection": "local", "ansible_python_interpreter": "{{ ansible_playbook_python }}",
        "weft_release": f"v1.0.0@{DIGEST}", "weft_workspace_id": "ws1", "weft_workspace_name": "acme",
        "weft_domain": "weft.example.test", "weft_environment": "rack",
        "weft_providers": {"p": {"name": "p", "endpoint": "https://p.example.test", "wire": "openai",
                                 "budget": 1, "models": {"standard": "m"}}},
        "weft_default_provider": "p", "weft_daily_tokens": 1000, "weft_tracker_bot_login": "bot",
        "weft_root": str(srv / "weft"), "weft_state_root": str(srv / "weft-state"),
        "openbao_addr": "http://127.0.0.1:9", "local_monorepo_dir": str(clone),
    }
    inventory = tmp_path / "inventory.yml"
    groups = {"weft_workspaces": {"hosts": {"localhost": host_vars}}}
    inventory.write_text(yaml.safe_dump({"all": {"children": groups}}))
    launch = {"weft_workspace_hosts": "weft_workspaces", "ansible_become": False,
              "_weft_state_owner": os.environ.get("USER") or str(os.getuid()),
              "_weft_state_group": grp.getgrgid(os.getgid()).gr_name}
    # The real play and task library, but for the sudo password lookup, which needs OpenBao.
    pb = tmp_path / "pb"
    (pb / "tasks").mkdir(parents=True)
    shutil.copy(PLAYBOOKS / "weft-workspace.yml", pb / "weft-workspace.yml")
    for name in ("vars", "filter_plugins"):
        (pb / name).symlink_to(PLAYBOOKS / name)
    for task in (PLAYBOOKS / "tasks").iterdir():
        (pb / "tasks" / task.name).symlink_to(task)
    (pb / "tasks/resolve-become-password.yml").unlink()
    (pb / "tasks/resolve-become-password.yml").write_text(yaml.safe_dump([{"ansible.builtin.meta": "noop"}]))
    with open(state / "deploy.lock", "w") as held:
        held.write("'Roll back one weft host by hand' since 2026-12-02T10:00:00Z\n")
        held.flush()
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc = run_playbook(pb / "weft-workspace.yml", tmp_path, "-e", json.dumps(launch),
                            inventory=inventory, env={"ANSIBLE_NOCOLOR": "1"})

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "locked by another deploy or rollback" in proc.stdout, proc.stdout[-4000:]
    assert "Place the monorepo" not in proc.stdout, "the checkout was placed before the lock:\n" + proc.stdout[-4000:]
    assert not clone.exists()


def test_a_lease_not_renewed_in_time_lets_the_lock_go_and_cannot_be_renewed(tmp_path):
    _state(tmp_path).mkdir(parents=True)
    lock = str(_lock_file(tmp_path))
    taken = _run_lock_script(tmp_path, "_weft_lock_taker", lock, "1", "a drill")
    assert taken.returncode == 0, taken.stderr
    holder = taken.stdout.strip()
    for _ in range(50):
        if _lock_is_free(tmp_path):
            break
        time.sleep(0.1)
    assert _lock_is_free(tmp_path), "the holder outlived its lease"
    late = _run_lock_script(tmp_path, "_weft_lock_keeper", "renew", holder, lock)
    assert late.returncode == 3, (late.returncode, late.stderr)


def test_a_failed_backup_starts_nothing_once_the_lock_is_lost(host):
    # The stop and the backup can outlast the lease, and another run may hold the host by the time
    # the backup fails. The rescue checks the lock afresh and starts nothing without it.
    proc, _ = _deploy(host, _release(OLD, "b"))
    assert proc.returncode == 0, proc.stdout[-4000:]
    (_workspace(host) / "weft.db").write_bytes(b"catalog")
    (host / "backup-fails").touch()
    (host / "engine.log").unlink()
    hook = host / "on-backup"
    hook.write_text("#!/bin/sh\nexec python3 -c 'import os, re, signal, sys; "
                    "held = open(sys.argv[1]).read(); "
                    "os.kill(int(re.search(r\"[(]pid ([0-9]+),\", held).group(1)), signal.SIGKILL)' "
                    f"'{_lock_file(host)}'\n")
    hook.chmod(0o755)

    proc, log = _deploy(host, _release(NEW, "a"))

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert not _ups(log), "a run that lost its lock started the old release again:\n" + log
    assert "started nothing and left the host to" in proc.stdout, proc.stdout[-4000:]


STAGING = {"weft_environment": "staging"}


def test_a_staging_host_on_its_pin_is_not_skipped_while_another_run_holds_it(host):
    # A rollback holds the host while it fetches its model, with the old healthy marker and image
    # still in place. A staging deploy that took that for "already on its pin" would record staging
    # healthy on GitHub while the rollback stops the workspace. So the lock comes first: refused and
    # nothing recorded while it is held, skipped and recorded once it is free.
    release = _release(NEW, "a")
    proc, _ = _deploy(host, release, STAGING)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "running").write_text(release["images"]["weft-workspace"])
    (host / "github-record").unlink()
    (host / "engine.log").unlink()

    with open(_lock_file(host), "w") as held:
        held.write("'Roll back one weft host by hand' since 2026-12-02T10:00:00Z\n")
        held.flush()
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc, log = _deploy(host, release, STAGING)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "locked by another deploy or rollback" in proc.stdout, proc.stdout[-4000:]
    assert "already runs" not in proc.stdout, proc.stdout[-4000:]
    assert not (host / "github-record").exists(), "staging was recorded while another run held the host"

    proc, log = _deploy(host, release, STAGING)

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert "already runs" in proc.stdout and not _stops(log), proc.stdout[-4000:]
    assert (host / "github-record").exists()
    assert _lock_is_free(host), "a skipped host was left locked"


RACK = {"weft_environment": "rack"}


def test_a_rack_pin_older_than_the_release_the_host_last_started_is_refused_before_anything_stops(host):
    # The newer release migrated the catalog on its first start, and an older binary cannot open
    # it. Going back is a restore (Roll Back weft Host); a deploy of the older pin must not stop the
    # host to find that out.
    proc, _ = _deploy(host, _release(NEW, "a", version="v1.2.0"), RACK)
    assert proc.returncode == 0, proc.stdout[-4000:]
    (host / "engine.log").unlink()

    proc, log = _deploy(host, _release(OLD, "b", version="v1.1.0"), RACK)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "Roll Back weft Host" in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), "a downgrade touched the host:\n" + log
    assert (_state(host) / "deploy.release").read_text() == "v1.2.0\n"


@pytest.mark.parametrize("last, pin", [("v1.9.0", "v1.10.0"), ("v1.2.0", "v1.2.0")], ids=["newer", "same"])
def test_a_rack_pin_at_or_after_the_release_the_host_last_started_deploys(host, last, pin):
    # Versions compare as numbers: v1.10.0 follows v1.9.0, though it sorts before it as text.
    _state(host).mkdir(parents=True)
    (_state(host) / "deploy.release").write_text(f"{last}\n")

    proc, log = _deploy(host, _release(NEW, "a", version=pin), RACK)

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert len(_ups(log)) == 1, log
    assert (_state(host) / "deploy.release").read_text() == f"{pin}\n"


def test_a_rack_host_with_no_record_is_held_to_the_release_its_env_names(host):
    # A host started before deploy.release existed, or whose state directory came back without it,
    # still names what it last ran in its rendered .env.
    _state(host).mkdir(parents=True)
    (host / "clone/platform/services/weft-workspace/deployment/.env").write_text("WEFT_RELEASE=v1.2.0\n")

    proc, log = _deploy(host, _release(OLD, "b", version="v1.1.0"), RACK)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "last started on v1.2.0" in proc.stdout and "Roll Back weft Host" in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), "a downgrade touched the host:\n" + log


def test_check_mode_refuses_the_rack_downgrade_the_real_run_would(host):
    # A dry run that says "would be deployed" for a pin the real run refuses tells the operator
    # nothing about the Roll Back weft Host they need. The comparison reads only, so it runs.
    _state(host).mkdir(parents=True)
    (_state(host) / "deploy.release").write_text("v1.2.0\n")

    proc, log = _deploy(host, _release(OLD, "b", version="v1.1.0"), RACK, check=True)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "Roll Back weft Host" in proc.stdout, proc.stdout[-4000:]
    assert "would be deployed" not in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), log
    assert not _lock_file(host).exists(), "a dry run took the host's lock"
    assert not (_state(host) / "deploy.state").exists()
    assert (_state(host) / "deploy.release").read_text() == "v1.2.0\n"


@pytest.mark.parametrize("env_release, restarted", [("v1.1.0", False), ("v1.2.0", True)],
                         ids=["env-left-older-by-a-failed-rollback", "env-names-what-last-ran"])
def test_a_failed_backup_starts_the_old_release_again_only_if_it_is_what_last_ran(host, env_release, restarted):
    # A rollback to v1.1.0 whose restore failed leaves v1.1.0's .env beside v1.2.0's catalog and
    # record. Re-pinned to v1.2.0, a deploy whose backup then fails must not start v1.1.0 against
    # that catalog: the host is left stopped and the run says how to recover.
    proc, _ = _deploy(host, _release(NEW, "a", version="v1.2.0"), RACK)
    assert proc.returncode == 0, proc.stdout[-4000:]
    env = host / "clone/platform/services/weft-workspace/deployment/.env"
    env.write_text(env.read_text().replace("WEFT_RELEASE=v1.2.0", f"WEFT_RELEASE={env_release}"))
    (_state(host) / "deploy.state").write_text(f"deploying {DIGEST}\n")
    (_workspace(host) / "weft.db").write_bytes(b"catalog")
    (host / "backup-fails").touch()
    (host / "engine.log").unlink()

    proc, log = _deploy(host, _release(NEW, "a", version="v1.2.0"), RACK)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert len(_ups(log)) == (1 if restarted else 0), log
    if not restarted:
        assert "left STOPPED" in proc.stdout, proc.stdout[-4000:]
    assert (_state(host) / "deploy.release").read_text() == "v1.2.0\n"


@pytest.mark.parametrize("version", [None, "v1.0.0"], ids=["commit", "older-version"])
def test_staging_deploys_whatever_it_is_given(host, version):
    # Staging's pins are commits, which have no order, so the downgrade check is the rack's alone:
    # even a staging pin naming an older version than the record deploys.
    _state(host).mkdir(parents=True)
    (_state(host) / "deploy.release").write_text("v9.0.0\n")

    proc, log = _deploy(host, _release(NEW, "a", version=version), {"weft_environment": "staging"})

    assert proc.returncode == 0, proc.stdout[-4000:]
    assert len(_ups(log)) == 1, log


def _restore_rollback(tmp_path: Path, release: dict):
    """The real rollback-weft-host.yml's steps under the host's lock, from taking it to the end, for
    the deploy fixture's workspace: what comes before them reads OpenBao and the registry, and the
    release arrives as the deploy tests' does."""
    (play,) = [p for p in yaml.safe_load((PLAYBOOKS / "rollback-weft-host.yml").read_text())
               if p.get("name") == "Roll back one weft host by hand"]
    names = [task.get("name", "") for task in play["tasks"]]
    locked = play["tasks"][names.index("Take the host's lock: {{ _weft_label }}"):]
    backup_set = _workspace(tmp_path) / "deploys/set-1"
    backup_set.mkdir(parents=True, exist_ok=True)
    (backup_set / "backup.json").write_text("{}\n")
    release = _with_model(tmp_path, release)
    rollback = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {**_play_vars(tmp_path, release), "weft_restore_from": str(backup_set),
                 "weft_rollback_reason": "a drill"},
        "tasks": [{"name": "The release", "ansible.builtin.include_tasks": "tasks/weft-release.yml"}, *locked],
    }]
    return _run(tmp_path, rollback, RACK)


@pytest.mark.parametrize("record, env_release", [(None, "v1.2.0"), ("v1.2.0", "v1.0.0")],
                         ids=["no-record", "record-kept-over-a-stale-env"])
def test_a_failed_rollback_restore_leaves_the_older_pin_refused(host, record, env_release):
    # A rack host running v1.2.0 from before deploy.release existed is rolled back to v1.1.0 with a
    # backup set that does not verify. The rollback has rendered v1.1.0's .env by then, and the
    # catalog is still v1.2.0's: a deploy with the pin still at v1.1.0 must be refused, not compare
    # v1.1.0 with itself and start the older binary on the newer catalog.
    proc, _ = _deploy(host, _release(NEW, "a", version="v1.2.0"), RACK)
    assert proc.returncode == 0, proc.stdout[-4000:]
    if record is None:
        (_state(host) / "deploy.release").unlink()
    env = host / "clone/platform/services/weft-workspace/deployment/.env"
    env.write_text(env.read_text().replace("WEFT_RELEASE=v1.2.0", f"WEFT_RELEASE={env_release}"))
    (host / "restore-fails").touch()
    (host / "engine.log").unlink()

    proc, log = _restore_rollback(host, _release(OLD, "b", version="v1.1.0"))

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert " restore " in log and not _ups(log), log
    assert "WEFT_RELEASE=v1.1.0" in _env(host), _env(host)
    assert (_state(host) / "deploy.release").read_text() == "v1.2.0\n"
    (host / "engine.log").unlink()

    proc, log = _deploy(host, _release(OLD, "b", version="v1.1.0"), RACK)

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "last started on v1.2.0" in proc.stdout and "Roll Back weft Host" in proc.stdout, proc.stdout[-4000:]
    assert not _stops(log) and not _ups(log), "a downgrade touched the host:\n" + log


def test_a_rollback_keeps_a_record_written_after_it_read_none(host):
    # The rollback reads no record, then, before its copy, another run writes one (its lease lapsed
    # in between). The copy must keep that record rather than put the stale .env release over it.
    proc, _ = _deploy(host, _release(NEW, "a", version="v1.2.0"), RACK)
    assert proc.returncode == 0, proc.stdout[-4000:]
    record = _state(host) / "deploy.release"
    record.unlink()
    # The rollback's read of the record: it finds none, and another run writes one at that moment.
    fake_cat = host / "bin/cat"
    fake_cat.write_text(f"""#!/usr/bin/env bash
if [ "$1" = "{record}" ] && [ ! -e "$1" ]; then
  printf 'v1.3.0\\n' > "$1"
  echo "cat: $1: No such file or directory" >&2
  exit 1
fi
exec /bin/cat "$@"
""")
    fake_cat.chmod(0o755)
    (host / "restore-fails").touch()

    proc, _ = _restore_rollback(host, _release(OLD, "b", version="v1.1.0"))

    assert "Renew the host's lock before recording the release it runs now" in proc.stdout, proc.stdout[-4000:]
    assert record.read_text() == "v1.3.0\n", proc.stdout[-4000:]


def _rollback(tmp_path: Path, rollback_to: str) -> subprocess.CompletedProcess:
    """The real rollback-weft-host.yml against a rack front door pinned to v1.1.0, as far as its first
    checks: OpenBao is not given, so a launch that passes them stops at the transport check."""
    inventory = _rack_inventory(tmp_path, {}, door={
        "ansible_connection": "local", "ansible_python_interpreter": "{{ ansible_playbook_python }}",
        "weft_environment": "rack", "weft_release": f"v1.1.0@{DIGEST}"})
    launch = {"weft_rollback_host": "weft-door-svc", "confirm_rollback": "weft-door-svc",
              "weft_restore_from": "/srv/weft-door/deploys/set-1", "weft_rollback_reason": "a drill",
              "weft_rollback_to": rollback_to}
    return run_playbook(PLAYBOOKS / "rollback-weft-host.yml", tmp_path, "-e", json.dumps(launch),
                        inventory=inventory)


def test_a_rollback_to_a_release_other_than_the_one_named_is_refused(tmp_path):
    # The pin reaches Semaphore by a manual inventory sync, so it may still name the release the host
    # is leaving, or another host may be the one reverted. Restoring a backup onto a release nobody
    # chose is the one outcome a rollback must not reach.
    proc = _rollback(tmp_path, "v1.0.0")

    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "weft_rollback_to names 'v1.0.0'" in proc.stdout, proc.stdout[-4000:]
    assert "Refuse a cleartext OpenBao endpoint" not in proc.stdout, "the rollback went on past the refusal"


def test_a_rollback_to_the_release_the_pin_names_goes_on(tmp_path):
    proc = _rollback(tmp_path, "v1.1.0")

    assert "weft_rollback_to names" not in proc.stdout, proc.stdout[-4000:]
    assert "Refuse a cleartext OpenBao endpoint" in proc.stdout, proc.stdout[-4000:]


def _wiring(tmp_path: Path, playbook: str, play_name: str) -> dict:
    """The state and data directories a real play hands its deploy, evaluated by Ansible from the
    play's own vars and vars/weft.yml, with the inventory's defaults."""
    (play,) = [p for p in yaml.safe_load((PLAYBOOKS / playbook).read_text()) if p.get("name") == play_name]
    probe = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {**play["vars"], "weft_workspace_id": "ws1"},
        "tasks": [{"ansible.builtin.debug": {
            "msg": "WIRING {{ {'state': _weft_state_dir, 'data': _weft_data_dir} | to_json }}"}}],
    }]
    path = tmp_path / f"wiring-{playbook}"
    path.write_text(yaml.safe_dump(probe, width=10**6))
    proc = run_playbook(path, tmp_path, env={"ANSIBLE_NOCOLOR": "1"})
    assert proc.returncode == 0, proc.stdout[-3000:]
    line = next(line for line in proc.stdout.splitlines() if "WIRING " in line)
    return json.loads(line.split("WIRING ", 1)[1].rstrip('"').replace('\\"', '"'))


@pytest.mark.parametrize("playbook,play_name", [
    ("weft-workspace.yml", "Workspaces, one at a time, each to its pin"),
    ("weft-door.yml", "Front door: deploy to its pin"),
    ("rollback-weft-host.yml", "Roll back one weft host by hand"),
])
def test_every_play_that_deploys_or_rolls_back_keeps_weft_toml_outside_the_mounted_directory(
        tmp_path, playbook, play_name):
    # weft.toml decides what the orchestrator runs. The data directory is what the role's
    # containers mount (the board's read-write), so the state directory must be neither it nor
    # under it.
    wiring = _wiring(tmp_path, playbook, play_name)
    state, data = wiring["state"].rstrip("/") + "/", wiring["data"].rstrip("/") + "/"
    assert not state.startswith(data), f"{playbook}: the state directory {state} is inside {data}"


def test_the_containers_mount_nothing_but_the_data_directory_the_socket_the_key_and_weft_toml():
    # The state directory is safe only because no service mounts anything that could contain it,
    # and the one file of it a service needs is read-only.
    allowed = {"${WEFT_WORKSPACE_DIR}", "${WEFT_PODMAN_SOCKET}", "${WEFT_DOOR_DIR}", "./door.key",
               "${WEFT_WORKSPACE_CONFIG}"}
    for compose in (WS_DIR / "compose.yml", DOOR_DIR / "compose.yml"):
        services = yaml.safe_load(compose.read_text())["services"]
        sources = {v.split(":", 1)[0] for svc in services.values() for v in svc.get("volumes", [])}
        assert sources <= allowed, f"{compose} mounts {sorted(sources - allowed)}"
        for name, svc in services.items():
            for v in svc.get("volumes", []):
                if v.startswith("${WEFT_WORKSPACE_CONFIG}"):
                    assert v.endswith(":ro"), f"{compose}: {name} mounts weft.toml writable"
            if (svc.get("environment") or {}).get("WEFT_CONFIG"):
                assert svc["environment"]["WEFT_CONFIG"] == "${WEFT_WORKSPACE_CONFIG}", name
    deploy_sh = (WS_DIR / "deploy.sh").read_text()
    assert '-v "${WEFT_WORKSPACE_CONFIG}:${WEFT_WORKSPACE_CONFIG}:ro"' in deploy_sh
    assert "WEFT_WORKSPACE_CONFIG" in deploy_sh.split("REQUIRED=(WEFT_WORKSPACE_IMAGE", 1)[1].split(")", 1)[0]


STATE_NAMES = ("_weft_state_dir", "_weft_door_state_dir", "_weft_workspace_config")
WRITERS = ("ansible.builtin.copy", "ansible.builtin.template", "ansible.builtin.file")


def _tasks(items):
    for t in items or []:
        if not isinstance(t, dict):
            continue
        yield t
        for key in ("block", "rescue", "always", "tasks"):
            yield from _tasks(t.get(key))


def test_every_write_to_the_state_directory_escalates_and_leaves_it_root_s():
    # The orchestrator holds the deploy user's podman socket, so a file the deploy user can write is
    # one the orchestrator can rewrite: weft.toml would then name its own agent images. Every write
    # into the state directory runs as root and sets root's ownership.
    files = [*sorted(PLAYBOOKS.glob("tasks/weft-*.yml")), PLAYBOOKS / "weft-workspace.yml",
             PLAYBOOKS / "weft-door.yml", PLAYBOOKS / "rollback-weft-host.yml"]
    writes, bad = 0, []
    for f in files:
        for task in _tasks(yaml.safe_load(f.read_text())):
            module = next((m for m in WRITERS if m in task), None)
            if module is None:
                continue
            body = task[module]
            if not any(name in json.dumps(body) for name in STATE_NAMES):
                continue
            writes += 1
            if task.get("become") is not True:
                bad.append(f"{f.name}: {task.get('name')} does not escalate")
            if body.get("owner") != "{{ _weft_state_owner }}":
                bad.append(f"{f.name}: {task.get('name')} does not set the state owner")
            if str(body.get("mode")) not in ("0644", "0755"):
                bad.append(f"{f.name}: {task.get('name')} mode {body.get('mode')}")
    assert writes >= 2, writes
    assert not bad, bad
    weft_vars = yaml.safe_load((PLAYBOOKS / "vars/weft.yml").read_text())
    assert weft_vars["_weft_state_owner"] == "root" and weft_vars["_weft_state_group"] == "root"


def _release_guard(tmp_path: Path, state_dir: str, release: str = f"{NEW}@{DIGEST}", environment: str = "rack"):
    """tasks/weft-release.yml alone, in check mode, which fetches nothing."""
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"weft_release": release, "weft_environment": environment,
                 "_weft_role": "workspace", "_weft_workspace_dir": str(tmp_path / "srv/weft/ws1"),
                 "_weft_state_dir": state_dir},
        "tasks": [{"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-release.yml")}],
    }]
    playbook = tmp_path / "guard.yml"
    playbook.write_text(yaml.safe_dump(play))
    return run_playbook(playbook, tmp_path, "--check", inventory=LOCAL_DEV, env={"ANSIBLE_NOCOLOR": "1"})


@pytest.mark.parametrize("inside", ["srv/weft/ws1", "srv/weft/ws1/state", "srv/weft/ws1/../ws1/x"])
def test_a_state_directory_inside_the_mounted_workspace_directory_is_refused(tmp_path, inside):
    proc = _release_guard(tmp_path, str(tmp_path / inside), release=f"v1.2.3@{DIGEST}")
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "no container may write it" in proc.stdout, proc.stdout[-3000:]


GOOD_STATE = "srv/weft-state/workspaces/ws1"


@pytest.mark.parametrize("pin,environment", [
    (f"v1.2.3@{DIGEST}", "rack"),
    (f"v1.2.3@{DIGEST}", "staging"),
    (f"{NEW}@{DIGEST}", "staging"),
    (NEW, "staging"),
])
def test_a_pin_to_a_signed_digest_is_accepted(tmp_path, pin, environment):
    proc = _release_guard(tmp_path, str(tmp_path / GOOD_STATE), release=pin, environment=environment)
    assert proc.returncode == 0, proc.stdout[-3000:]


@pytest.mark.parametrize("pin,environment", [
    ("v1.2.3", "rack"),               # a tag: a name that can move after the pin
    ("main", "staging"),              # a branch
    (NEW[:12], "staging"),            # a short commit
    (NEW, "rack"),                    # the rack takes a digest, never a bare commit
    (f"{NEW}@{DIGEST}", "rack"),      # the rack runs releases, never a commit
    (f"v1.2.3@sha256:{'D' * 64}", "rack"),
])
def test_a_pin_that_is_not_a_signed_digest_is_refused_before_anything_runs(tmp_path, pin, environment):
    proc = _release_guard(tmp_path, str(tmp_path / GOOD_STATE), release=pin, environment=environment)
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "is a name that can move" in proc.stdout, proc.stdout[-3000:]


# ---------------------------------------------------------------------------------------------
# The verifiers (agent-cloud#743 second review, H1). cosign and oras run from root's image store,
# and what oras fetches is hashed on the controller against the digest it was asked for, so a
# tampered oras, or one in a store the orchestrator can write, cannot hand the deploy a different
# release.json than the one whose signature was verified.

FAKE_ORAS_PODMAN = """#!/bin/bash
echo "$*" >> "{log}"
case "$*" in
  *" resolve "*) cat "{resolved}" ;;
  *" manifest fetch "*) cat "{manifest}" ;;
  *" blob fetch "*) cat "{blob}" ;;
esac
exit 0
"""


def _registry(tmp_path: Path, *, manifest_tamper: bool = False, blob_tamper: bool = False,
              release: dict | None = None) -> tuple[Path, str]:
    """A fake registry behind a fake podman: the honest release.json, its manifest, and the digest
    resolve returns. Tampering changes what is served after the digests were taken. Returns the
    bin directory and the manifest's digest, which is what a pin names."""
    blob = json.dumps(release or _release(NEW, "a")).encode()
    manifest = json.dumps({"schemaVersion": 2, "layers": [{
        "mediaType": "application/json", "digest": "sha256:" + hashlib.sha256(blob).hexdigest(),
        "size": len(blob), "annotations": {"org.opencontainers.image.title": "release.json"}}]}).encode()
    digest = "sha256:" + hashlib.sha256(manifest).hexdigest()
    (tmp_path / "resolved").write_text(digest + "\n")
    # A newline after the JSON is the change the command module would strip; it must still be caught.
    (tmp_path / "manifest").write_bytes(manifest + (b"\n" if manifest_tamper else b""))
    (tmp_path / "blob").write_bytes(blob.replace(b"weft-builder", b"weft-builderX") if blob_tamper else blob)
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "podman").write_text(FAKE_ORAS_PODMAN.format(
        log=tmp_path / "engine.log", resolved=tmp_path / "resolved",
        manifest=tmp_path / "manifest", blob=tmp_path / "blob"))
    (bindir / "podman").chmod(0o755)
    return bindir, digest


def _fetch(tmp_path: Path, bindir: Path, release: str, environment: str = "staging"):
    """tasks/weft-release.yml for real, against the fake registry."""
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"weft_release": release, "weft_environment": environment,
                 "_weft_role": "workspace", "_weft_workspace_dir": str(tmp_path / "srv/weft/ws1"),
                 "_weft_state_dir": str(tmp_path / GOOD_STATE)},
        "tasks": [{"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-release.yml")},
                  {"ansible.builtin.debug": {"msg": "COMMIT {{ _weft_release_json.commit }}"}}],
    }]
    playbook = tmp_path / "fetch.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    env = {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}", "ANSIBLE_NOCOLOR": "1"}
    return run_playbook(playbook, tmp_path, "-e", json.dumps({"ansible_become": False}),
                        inventory=LOCAL_DEV, env=env)


def test_a_pinned_release_json_is_fetched_by_its_digest_and_never_resolved(tmp_path):
    bindir, digest = _registry(tmp_path, release=_release(NEW, "a", version="v1.2.3"))
    proc = _fetch(tmp_path, bindir, f"v1.2.3@{digest}", environment="rack")
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert f"COMMIT {NEW}" in proc.stdout
    log = (tmp_path / "engine.log").read_text()
    assert " resolve " not in log, "a pinned release looked a tag up:\n" + log
    assert f"weft-release@{digest}" in log, log


def test_a_staging_commit_is_resolved_then_verified(tmp_path):
    bindir, _ = _registry(tmp_path)
    proc = _fetch(tmp_path, bindir, NEW)
    assert proc.returncode == 0, proc.stdout[-4000:]
    assert f"COMMIT {NEW}" in proc.stdout


def test_a_pin_whose_release_json_names_another_version_is_refused(tmp_path):
    # The digest is signed, so it is weft's; the version must still be the one the person wrote.
    bindir, digest = _registry(tmp_path, release=_release(NEW, "a", version="v1.2.4"))
    proc = _fetch(tmp_path, bindir, f"v1.2.3@{digest}", environment="rack")
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "does not describe v1.2.3" in proc.stdout, proc.stdout[-4000:]
    assert " pull " not in (tmp_path / "engine.log").read_text()


@pytest.mark.parametrize("tamper", ["manifest", "blob"])
def test_oras_output_that_does_not_match_its_digest_is_refused(tmp_path, tamper):
    bindir, digest = _registry(tmp_path, manifest_tamper=tamper == "manifest", blob_tamper=tamper == "blob")
    proc = _fetch(tmp_path, bindir, f"{NEW}@{digest}")
    assert proc.returncode != 0, proc.stdout[-4000:]
    assert "does not hash to" in proc.stdout, proc.stdout[-4000:]
    assert "COMMIT" not in proc.stdout
    log = (tmp_path / "engine.log").read_text()
    assert " pull " not in log, "an image was pulled on the strength of an unverified release.json:\n" + log


def test_every_verifier_runs_as_root_from_root_s_image_store():
    # A rootless store is writable by anything holding that user's podman socket, and podman does
    # not re-verify a stored digest's layers: a verifier from it could lie.
    cosign = yaml.safe_load((PLAYBOOKS / "tasks/verify-cosign.yml").read_text())
    (verify,) = [t for t in cosign if t.get("name") == "Verify each signature against the pinned identity"]
    assert verify.get("become") is True
    release = yaml.safe_load((PLAYBOOKS / "tasks/weft-release.yml").read_text())
    oras = [t for t in release if "_weft_oras_image" in json.dumps(t)]
    assert len(oras) == 3, [t.get("name") for t in oras]
    assert all(t.get("become") is True for t in oras), [t.get("name") for t in oras if t.get("become") is not True]


def test_a_door_env_missing_a_value_says_which_before_anything_starts(tmp_path):
    # grep exits 1 on an absent key; under pipefail and errexit that once ended deploy.sh silently,
    # and Ansible showed a failed task with nothing on stderr.
    proc, log = _door_deploy_sh(tmp_path, 9, False, False, "up", drop="WEFT_DOOR_PORT")
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "no value for WEFT_DOOR_PORT" in proc.stdout + proc.stderr, proc.stdout + proc.stderr
    assert not [line for line in log if line.startswith("compose ") and " up " in line], log



def _release_task_alone(tmp_path: Path, extra: dict, environment: str = "staging", inventory: dict | None = None):
    """The real tasks/weft-release.yml, which the deploy harness above replaces with a stub. Its
    first checks refuse before anything is fetched, so nothing else needs faking."""
    play = [{
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/weft.yml")],
        "vars": {"weft_release": f"{NEW}@{DIGEST}", "weft_environment": environment,
                 "_weft_role": "workspace", "_weft_state_dir": str(tmp_path / "state"),
                 "_weft_workspace_dir": str(tmp_path / "ws"), **(inventory or {})},
        "tasks": [{"ansible.builtin.include_tasks": str(PLAYBOOKS / "tasks/weft-release.yml")}],
    }]
    playbook = tmp_path / "release.yml"
    playbook.write_text(yaml.safe_dump(play, width=10**6))
    return run_playbook(playbook, tmp_path, "-e", json.dumps(extra), env={"ANSIBLE_NOCOLOR": "1"})


@pytest.mark.parametrize("name,value", [
    ("weft_signer_identity", "https://github.com/uhstray-io/weft/.github/workflows/images.yml@refs/heads/feature"),
    ("weft_registry", "ghcr.io/somebody-else"),
    ("weft_github_repository", "somebody-else/weft"),
    ("weft_oras_image", "ghcr.io/somebody-else/oras@sha256:" + "c" * 64),
])
def test_a_launch_cannot_choose_who_signed_weft_or_where_its_images_live(tmp_path, name, value):
    # An extra var outranks the inventory and a Semaphore launch can carry one: a launch naming a
    # branch's signer or its own registry would deploy images main never built.
    proc = _release_task_alone(tmp_path, {name: value})
    assert proc.returncode != 0, f"{name} set at launch was accepted:\n" + proc.stdout[-4000:]
    assert "never at launch" in proc.stdout, proc.stdout[-4000:]


@pytest.mark.parametrize("environment,refused", [("rack", True), ("staging", False)])
def test_a_rack_host_refuses_a_signer_off_main_even_from_inventory(tmp_path, environment, refused):
    # Another instance may point the signer at its own fork, but the rack runs only what a main
    # branch built. Staging is where a branch's images may be tried, so it is not held to this.
    branch = "https://github.com/uhstray-io/weft/.github/workflows/images.yml@refs/heads/x"
    proc = _release_task_alone(tmp_path, {}, environment, {"weft_signer_identity": branch})
    said = "accepts images signed on main only" in proc.stdout
    assert said == refused, proc.stdout[-4000:]


def test_an_inventory_string_cannot_add_keys_to_weft_toml(host):
    # weft.toml decides what the orchestrator runs ([sessions] orchestrator_command). A value with a
    # quote and a newline, interpolated bare, would close its string and start a table of its own.
    import tomllib
    hostile = 'bot"\n[sessions]\norchestrator_command = ["sh"]\n#'
    proc, _ = _deploy(host, _release(NEW, "a"), {"weft_tracker_bot_login": hostile})
    assert proc.returncode == 0, proc.stdout[-4000:]
    rendered = tomllib.loads((_state(host) / "weft.toml").read_text())
    assert rendered["tracker"]["bot_login"] == hostile, rendered.get("tracker")
    assert rendered["sessions"]["orchestrator_command"] == ["claude-agent-acp"], rendered["sessions"]
