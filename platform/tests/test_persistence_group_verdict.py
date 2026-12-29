"""Verify Service Persistence records ONE verdict for the whole target group.

D10 review (change service-deployment-workflow, task 7.1): an absent target group exited 0 with
no step result, and the run_once emitter recorded only the first host's verdict. Runs the real
playbook through ansible-playbook with a fake container engine (a script answering `ps` and
`inspect`), so no podman is needed. Its hosts are named -local, so the playbook takes the local-dev branch (no
linger, no boot units); the production tests at the end run on a production inventory.
"""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import forgeries
import harness_sandbox
import pytest
from local_mode_inventories import task_statuses

REPO = Path(__file__).resolve().parents[2]
PLAYBOOK = REPO / "platform/playbooks/verify-service-persistence.yml"
ENSURE = REPO / "platform/playbooks/ensure-service-persistence.yml"
_spec = importlib.util.spec_from_file_location(
    "step_results", REPO / "platform/workflows/service-onboarding/lib/step_results.py"
)
step_results = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(step_results)

pytestmark = pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")

# `ps` lists one container only for a working dir containing "good"; `inspect` reports it on
# restart policy always, running.
FAKE_ENGINE = """#!/bin/sh
if [ "$1" = ps ]; then
  case "$*" in *good*) echo app-1 ;; esac
  exit 0
fi
echo "always running 0 "
"""


def _run(tmp_path, hosts: dict[str, str], *extra) -> subprocess.CompletedProcess:
    engine = tmp_path / "engine"
    engine.write_text(FAKE_ENGINE)
    engine.chmod(0o755)
    lines = ["[demo_svc]"] + [
        f"{h} ansible_connection=local compose_working_dir={wd}" for h, wd in hosts.items()
    ] + ["", "[demo_svc:vars]", "service_name=demo", "local_mode=true", f"container_engine={engine}"]
    inventory = tmp_path / "inventory.ini"
    inventory.write_text("\n".join(lines) + "\n")
    return harness_sandbox.run_playbook(
        PLAYBOOK, tmp_path, "-e", "target_service=demo_svc", *extra, inventory=inventory,
    )


def _result(stdout: str) -> dict:
    found = step_results.results_in(stdout.splitlines())
    assert len(found) == 1, f"expected one step result, got {found!r}\n{stdout[-3000:]}"
    return found[0]


@pytest.mark.parametrize("check", [False, True])
def test_a_failing_second_host_fails_the_recorded_result(tmp_path, check):
    # The first host passes; the old run_once emitter recorded its pass for the group.
    proc = _run(tmp_path, {"alpha-local": "/srv/good", "beta-local": "/srv/empty"}, *(["--check"] if check else []))
    assert proc.returncode != 0
    result = _result(proc.stdout)
    assert result["step"] == "systemd-enablement"
    assert result["status"] == "fail"
    assert result["check_mode"] is check
    assert "beta-local: no containers carry the compose working_dir label" in result["error"]
    assert "alpha-local:" not in result["error"]
    assert result["evidence"]["restart_policies"] == {"alpha-local": {"app-1": "always"}, "beta-local": {}}


def test_every_host_passing_records_a_pass(tmp_path):
    proc = _run(tmp_path, {"alpha-local": "/srv/good-a", "beta-local": "/srv/good-b"})
    assert proc.returncode == 0, proc.stdout[-3000:]
    result = _result(proc.stdout)
    assert result["status"] == "pass" and result["error"] in (None, "")
    assert set(result["evidence"]) == {"linger", "restart_policies", "boot_unit"}
    assert result["evidence"]["linger"] == {"alpha-local": "not-applicable", "beta-local": "not-applicable"}


# --- a name entry must also stand in the template cloud-init rebuilds /etc/hosts from (docs/MISTAKES.md 10.44) ---
ENTRY = "192.0.2.7 api.example.test # agent-cloud-managed: agw-probe (interim, task 7.2)\n"
# The unmarked line is a person's own; this repository answers only for the lines it wrote.
HOSTS = "127.0.0.1 localhost\n192.0.2.9 other.example.test\n"


def _names_run(tmp_path, template: str | None, *extra):
    etc = tmp_path / "root/etc"
    (etc / "cloud/templates").mkdir(parents=True)
    (etc / "hosts").write_text(HOSTS + ENTRY)
    if template is not None:
        (etc / "cloud/templates/hosts.debian.tmpl").write_text(template)
    return _run(tmp_path, {"alpha-local": "/srv/good"}, "-e", f"persistence_etc_prefix={tmp_path / 'root'}", *extra)


@pytest.mark.parametrize("check", [False, True])
@pytest.mark.parametrize("template", ["127.0.0.1 localhost\n", ENTRY.replace("192.0.2.7", "192.0.2.8")])
def test_a_name_entry_the_next_boot_would_remove_fails_and_is_named_without_its_address(tmp_path, template, check):
    proc = _names_run(tmp_path, template, *(["--check"] if check else []))
    assert proc.returncode != 0, proc.stdout[-3000:]
    error = _result(proc.stdout)["error"]
    assert error.startswith("alpha-local: name entry in /etc/hosts but not in the template"), error
    assert error.endswith(": api.example.test"), error
    assert "192.0.2" not in error and "other.example.test" not in error, error


@pytest.mark.parametrize("template", ["127.0.0.1 localhost\n" + ENTRY, None])
def test_a_name_entry_that_survives_a_boot_passes(tmp_path, template):
    # None: a host without cloud-init has no template, and nothing rebuilds its /etc/hosts.
    proc = _names_run(tmp_path, template)
    assert proc.returncode == 0, proc.stdout[-3000:]
    assert _result(proc.stdout)["status"] == "pass"


def test_a_hosts_file_that_cannot_be_read_fails_the_run(tmp_path):
    etc = tmp_path / "root/etc/cloud/templates"
    etc.mkdir(parents=True)
    (etc / "hosts.debian.tmpl").write_text("127.0.0.1 localhost\n")
    proc = _run(tmp_path, {"alpha-local": "/srv/good"}, "-e", f"persistence_etc_prefix={tmp_path / 'root'}")
    assert proc.returncode != 0
    assert "failed: [alpha-local] (item=/etc/hosts)" in proc.stdout, proc.stdout[-3000:]


def test_an_absent_target_group_is_refused_not_a_silent_pass(tmp_path):
    proc = _run(tmp_path, {"alpha-local": "/srv/good"}, "-e", "target_service=no_such_svc")
    assert proc.returncode != 0
    assert "matches no hosts in this inventory" in proc.stdout


# --- production branch: a forged local_mode cannot skip the linger and boot-unit checks (AC-726, plan 24) ----
# sudo for become: drop its flags and run the rest as this user.
SUDO = (
    "#!/bin/sh\n"
    'while [ $# -gt 0 ]; do case "$1" in -H|-S|-n) shift ;; -u) shift 2 ;; --) shift; break ;; *) break ;; esac; done\n'
    'exec "$@"\n'
)


def _doubles(tmp_path: Path, linger: str, docker_enabled: bool = False) -> dict:
    """The env whose PATH starts with test doubles (harness_sandbox.fake_bin): podman and docker answer as
    FAKE_ENGINE, loginctl reports Linger=<linger>, getent names testuser at a home with no boot unit, sudo
    runs its argument, and systemctl reports every unit disabled, except docker.service when docker_enabled."""
    docker_enabled_line = 'if [ "$2" = docker.service ]; then echo enabled; exit 0; fi\n' if docker_enabled else ""
    return harness_sandbox.fake_bin(tmp_path, {
        "podman": FAKE_ENGINE,
        "docker": FAKE_ENGINE,
        "loginctl": f"echo Linger={linger}\n",
        "getent": f'echo "testuser:x:1000:1000::{tmp_path / "home"}:/bin/sh"\n',
        "sudo": SUDO,
        "systemctl": docker_enabled_line + "echo disabled\nexit 1\n",
    })


def _production_run(tmp_path: Path, rootful: bool, *extra: str, playbook: Path = PLAYBOOK, linger: str = "yes",
                    engine: str = "podman", docker_enabled: bool = False, host: str = "alpha"):
    """One host on rootless or rootful podman (or docker, with engine="docker"), with the _doubles on PATH.
    A production host by default; a host named -local makes it a local-dev inventory. Nothing real is
    started or read."""
    env = _doubles(tmp_path, linger, docker_enabled)
    local = host.endswith("-local")
    inventory = tmp_path / "inventory.ini"
    inventory.write_text(
        f"[demo_svc]\n{host} ansible_connection=local compose_working_dir=/srv/good\n\n"
        f"[demo_svc:vars]\nservice_name=demo\nlocal_mode={str(local).lower()}\ncontainer_engine={engine}\n"
        "linger_user=testuser\n" + ("podman_rootful=true\n" if rootful else "")
    )
    return harness_sandbox.run_playbook(
        playbook, tmp_path, "-e", "target_service=demo_svc", *extra, inventory=inventory, env=env,
    )


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("local_mode", honest=False, forged=True)[:2])
@pytest.mark.parametrize(
    "linger, expected",
    [
        ("yes", "podman-restart.service is not enabled for the deploying user"),
        ("no", "linger is off for the deploying user"),
    ],
)
def test_verify_checks_linger_and_the_boot_unit_on_production_under_a_forged_local_mode(
    tmp_path, forge, linger, expected
):
    result = _result(_production_run(tmp_path, False, "-e", forge(tmp_path), linger=linger).stdout)
    assert result["status"] == "fail", result
    assert expected in result["error"], result


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("local_mode", honest=False, forged=True)[:2])
def test_verify_checks_the_system_boot_unit_on_production_under_a_forged_local_mode(tmp_path, forge):
    result = _result(_production_run(tmp_path, True, "-e", forge(tmp_path)).stdout)
    assert result["status"] == "fail", result
    assert "podman-restart.service is not enabled (system unit)" in result["error"], result


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("local_mode", honest=False, forged=True)[:2])
def test_ensure_runs_the_production_system_boot_unit_task_under_a_forged_local_mode(tmp_path, forge):
    # The task's own result depends on the host's systemd, which a test does not control. The claim is that the
    # production branch ran it, so the task is not skipped.
    proc = _production_run(tmp_path, True, "-e", forge(tmp_path), "--check", playbook=ENSURE)
    statuses = task_statuses(proc.stdout)
    assert statuses.get("Rootful podman: the system boot unit") not in (None, "skipping"), proc.stdout[-3000:]


# --- the removed mode variables stay removed (AC-726, plan 24) ----------------------------------------------------
# An underscore extra var is refused by the run-start guard, but a --limit that excludes localhost skips that play,
# so a forged name reaches the gates. Plan 24 inlines the filter at each use: no variable holds the mode, so a
# forged old name is read by nothing. Each forged name runs on a production inventory (no -local host).


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("_local", honest=False, forged=True)[:2])
def test_ensure_forged_local_under_limit_still_runs_the_production_boot_unit(tmp_path, forge):
    proc = _production_run(tmp_path, True, "-e", forge(tmp_path), "--limit", "alpha", "--check", playbook=ENSURE)
    statuses = task_statuses(proc.stdout)
    assert statuses.get("Rootful podman: the system boot unit") not in (None, "skipping"), proc.stdout[-3000:]


@pytest.mark.parametrize("forge", forgeries.by_name("_local", honest=False, forged=True))
def test_ensure_forged_local_without_limit_is_refused_at_run_start(tmp_path, forge):
    proc = _production_run(tmp_path, True, "-e", forge(tmp_path), "--check", playbook=ENSURE)
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "Refusing to run: _local set from outside the playbook" in proc.stdout, proc.stdout[-3000:]
    assert "Rootful podman: the system boot unit" not in task_statuses(proc.stdout), proc.stdout[-3000:]


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("_rootless_podman", honest=True, forged=False)[:2])
def test_verify_forged_rootless_podman_under_limit_still_fails_the_production_linger_check(tmp_path, forge):
    result = _result(_production_run(tmp_path, False, "-e", forge(tmp_path), "--limit", "alpha").stdout)
    assert result["status"] == "fail", result
    assert "podman-restart.service is not enabled for the deploying user" in result["error"], result


@pytest.mark.parametrize("forge", forgeries.by_name("_rootless_podman", honest=True, forged=False))
def test_verify_forged_rootless_podman_without_limit_is_refused_at_run_start(tmp_path, forge):
    proc = _production_run(tmp_path, False, "-e", forge(tmp_path))
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "Refusing to run: _rootless_podman set from outside the playbook" in proc.stdout, proc.stdout[-3000:]


# --- Docker: docker.service must be enabled at boot, read on the target's own unit (AC-1560) -----------------------


def test_verify_docker_passes_when_docker_service_is_enabled_at_boot(tmp_path):
    # The --check case is the failing test below: a probe skipped under --check would pass it.
    proc = _production_run(tmp_path, False, engine="docker", docker_enabled=True)
    result = _result(proc.stdout)
    assert result["status"] == "pass", result
    assert result["evidence"]["boot_unit"] == {"alpha": "enabled"}, result


@pytest.mark.parametrize("check", [False, True])
def test_verify_docker_fails_when_docker_service_is_not_enabled_at_boot(tmp_path, check):
    proc = _production_run(tmp_path, False, *(["--check"] if check else []), engine="docker", docker_enabled=False)
    result = _result(proc.stdout)
    assert result["status"] == "fail", result
    assert "docker.service is not enabled" in result["error"], result
    assert "podman-restart.service" not in result["error"], result
    assert result["evidence"]["boot_unit"] == {"alpha": "disabled"}, result


def test_verify_docker_on_local_dev_does_not_check_the_boot_unit(tmp_path):
    # systemctl reports docker.service disabled, so reading it on local-dev would fail the run.
    proc = _production_run(tmp_path, False, engine="docker", host="alpha-local")
    assert proc.returncode == 0, proc.stdout[-3000:]
    result = _result(proc.stdout)
    assert result["status"] == "pass", result
    assert result["evidence"]["boot_unit"] == {"alpha-local": "not-applicable"}, result


DROP_IN = "podman-restart.service.d/agent-cloud.conf"
USER_DROP_IN = f"home/.config/systemd/user/{DROP_IN}"
NO_BOOT_SETTING = "podman-restart.service has no SuccessExitStatus=125"


@pytest.mark.parametrize("rootful", [False, True])
def test_verify_podman_names_what_its_boot_unit_lacks_and_never_docker(tmp_path, rootful):
    # Every unit is disabled in this run and no drop-in is installed. A test cannot write a rootful
    # host's drop-in, so -v shows which file the playbook asked for.
    if rootful and Path("/etc/systemd/system", DROP_IN).exists():
        pytest.skip(f"this machine has /etc/systemd/system/{DROP_IN}, which the playbook would read")
    proc = _production_run(tmp_path, rootful, "-v")
    result = _result(proc.stdout)
    assert result["status"] == "fail", result
    assert "podman-restart.service is not enabled" in result["error"], result
    assert NO_BOOT_SETTING in result["error"], result
    assert "docker.service" not in result["error"], result
    drop_in = f"/etc/systemd/system/{DROP_IN}" if rootful else tmp_path / USER_DROP_IN
    assert f"not found: {drop_in}" in proc.stdout, proc.stdout[-3000:]


@pytest.mark.parametrize("comment_out", [False, True])
def test_verify_podman_reads_the_setting_in_the_boot_units_drop_in(tmp_path, comment_out):
    text = (REPO / "platform/playbooks/files/podman-restart-drop-in.conf").read_text()
    drop_in = tmp_path / USER_DROP_IN
    drop_in.parent.mkdir(parents=True)
    drop_in.write_text(text.replace("SuccessExitStatus", "#SuccessExitStatus") if comment_out else text)
    error = _result(_production_run(tmp_path, False).stdout)["error"]
    assert (NO_BOOT_SETTING in error) is comment_out, error


# --- Ensure refuses a target group that matches no hosts (AC-1560) ------------------------------------------------

GUARD_TARGETS = [
    pytest.param((), id="unset"),
    pytest.param(("-e", "target_service=no_such_svc"), id="absent"),
    pytest.param(("-e", "target_service=empty_svc"), id="empty"),
]


@pytest.mark.parametrize("target", GUARD_TARGETS)
def test_ensure_refuses_a_target_group_that_matches_no_hosts(tmp_path, target):
    env = _doubles(tmp_path, linger="yes")
    inventory = tmp_path / "inventory.ini"
    inventory.write_text(
        "[demo_svc]\nalpha ansible_connection=local compose_working_dir=/srv/good\n\n"
        "[empty_svc]\n\n"
        "[demo_svc:vars]\nservice_name=demo\nlocal_mode=false\ncontainer_engine=podman\nlinger_user=testuser\n"
    )
    proc = harness_sandbox.run_playbook(ENSURE, tmp_path, *target, inventory=inventory, env=env)
    assert proc.returncode != 0, proc.stdout[-3000:]
    assert "matches no hosts in this inventory" in proc.stdout, proc.stdout[-3000:]
    statuses = task_statuses(proc.stdout)
    for task in (
        "Rootless podman: linger and the user boot unit",
        "Rootful podman: the system boot unit",
        "Docker: the engine starts at boot",
    ):
        assert task not in statuses, proc.stdout[-3000:]
