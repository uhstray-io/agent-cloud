"""converge-boot-fsck-repair.yml: the boot fsck repair drop-in, its refusals, and the template wiring.

What is proven, and by what:
  * The host play, extracted from the real playbook, runs under ansible-playbook against localhost
    with the grub paths pointed at a temporary directory. A stub `update-grub` on PATH logs its
    runs and writes the parameter into the temporary grub.cfg. Idempotency, check mode, the
    "drop-in unchanged but grub.cfg lacks the parameter" case and the refusals run this way.
  * The one read of /proc/cmdline is pointed at a temporary file in the test copy: /proc/cmdline
    does not exist on the darwin test host. Everything else in the play runs as written.
  * The extracted play runs WITHOUT `become`. A stub run without become proves the Jinja, not
    privilege (LESSONS L-021): that the file is created as root, and that the directory and grub
    paths are writable by root on a real host, is UNVERIFIED here and is checked on a host run.
  * The autoinstall late-command and the playbook copy task carry the same two drop-in lines
    (parsed from both YAML files and compared byte for byte).
  * The import order, the `always` tags, and the Semaphore template (dev-bound, both surveys
    required) are read from the YAML.
"""

import copy
import os
import re
import stat
from pathlib import Path

import forgeries
import pytest
import yaml
from ansible_python import needs_ansible
from harness_sandbox import run_playbook

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOK = ROOT / "platform/playbooks/converge-boot-fsck-repair.yml"
AUTOINSTALL = ROOT / "platform/hypervisor/proxmox/cloud-init/autoinstall-user-data.yml"
TEMPLATES = ROOT / "platform/semaphore/templates.yml"
FILTER_DIR = ROOT / "platform/playbooks/filter_plugins"
HOST_PLAY_NAME = "Converge the boot fsck repair drop-in"
COPY_TASK_NAME = "Write the fsck repair drop-in"
TEMPLATE_NAME = "Converge Boot fsck Repair (Dev)"
DROP_IN_BODY = (
    "# agent-cloud: the boot fsck repairs (-y) instead of stopping at the initramfs prompt (converge-boot-fsck-repair.yml)\n"
    'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT fsck.repair=yes"\n'
)
PARAM = "fsck.repair=yes"


def _plays():
    return yaml.safe_load(PLAYBOOK.read_text())


def _host_play():
    return next(p for p in _plays() if p.get("name") == HOST_PLAY_NAME)


def _copy_content():
    task = next(t for t in _host_play()["tasks"] if t.get("name") == COPY_TASK_NAME)
    return task["ansible.builtin.copy"]["content"]


def _test_play(grub_dir: Path, grub_cfg: Path, cmdline: Path) -> dict:
    """The real host play, pointed at localhost, without become, with the grub paths in tmp."""
    play = copy.deepcopy(_host_play())
    play.update(hosts="localhost", connection="local", become=False)
    # The sudo-password resolver reads OpenBao and only matters under become, which this run turns
    # off; test_resolver_opens_host_play_and_refusal_follows keeps it first in the real play.
    play["tasks"] = [t for t in play["tasks"]
                     if t.get("ansible.builtin.include_tasks") != "tasks/resolve-become-password.yml"]
    play["vars"].update(boot_fsck_grub_dir=str(grub_dir), boot_fsck_grub_cfg=str(grub_cfg))
    cmdline_task = next(t for t in play["tasks"] if t.get("name") == "Read the running kernel command line")
    cmdline_task["ansible.builtin.command"]["argv"] = ["cat", str(cmdline)]
    return play


def _stub_bin(tmp_path: Path, log: Path, grub_cfg: Path) -> Path:
    """A stub update-grub: logs one line per run and writes the parameter into the grub.cfg."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "update-grub"
    stub.write_text(
        "#!/bin/sh\n"
        f"echo run >> '{log}'\n"
        f"echo '{PARAM}' >> '{grub_cfg}'\n"
    )
    stub.chmod(0o755)
    return bin_dir


def _run(tmp_path: Path, play: dict, bin_dir: Path, *, extra=(), check=False):
    play_file = tmp_path / "play.yml"
    play_file.write_text(yaml.safe_dump([play], sort_keys=False))
    env = {
        "ANSIBLE_NOCOLOR": "1",
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "ANSIBLE_FILTER_PLUGINS": str(FILTER_DIR),
    }
    args = [*extra, *(["--check"] if check else [])]
    return run_playbook(play_file, tmp_path, *args, env=env)


def _changed(out: str) -> int:
    match = re.search(r"changed=(\d+)", out)
    assert match, f"no PLAY RECAP in output:\n{out}"
    return int(match.group(1))


def _setup(tmp_path: Path, *, grub_cfg_text: str = "menuentry 'x'\n", drop_in: str | None = None):
    grub_dir = tmp_path / "grub.d"
    grub_dir.mkdir()
    grub_cfg = tmp_path / "grub.cfg"
    grub_cfg.write_text(grub_cfg_text)
    if drop_in is not None:
        (grub_dir / "90-agent-cloud-fsck.cfg").write_text(drop_in)
    log = tmp_path / "update-grub.log"
    cmdline = tmp_path / "cmdline"
    cmdline.write_text("BOOT_IMAGE=/vmlinuz root=/dev/sda1 ro\n")
    bin_dir = _stub_bin(tmp_path, log, grub_cfg)
    return _test_play(grub_dir, grub_cfg, cmdline), bin_dir, grub_dir, grub_cfg, log


def _runs(log: Path) -> int:
    return len(log.read_text().splitlines()) if log.exists() else 0


# --- the drop-in and update-grub ------------------------------------------------------------


@needs_ansible
def test_first_run_writes_drop_in_and_regenerates_grub(tmp_path):
    play, bin_dir, grub_dir, grub_cfg, log = _setup(tmp_path)
    proc = _run(tmp_path, play, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    drop_in = grub_dir / "90-agent-cloud-fsck.cfg"
    assert drop_in.read_text() == DROP_IN_BODY
    assert stat.S_IMODE(drop_in.stat().st_mode) == 0o644
    assert _runs(log) == 1
    assert PARAM in grub_cfg.read_text()


@needs_ansible
def test_second_run_changes_nothing_and_runs_no_update_grub(tmp_path):
    play, bin_dir, _, _, log = _setup(tmp_path)
    assert _run(tmp_path, play, bin_dir).returncode == 0
    proc = _run(tmp_path, play, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _changed(proc.stdout) == 0
    assert _runs(log) == 1


@needs_ansible
def test_check_mode_writes_nothing_and_runs_no_update_grub(tmp_path):
    play, bin_dir, grub_dir, grub_cfg, log = _setup(tmp_path, grub_cfg_text="menuentry 'x'\n")
    proc = _run(tmp_path, play, bin_dir, check=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (grub_dir / "90-agent-cloud-fsck.cfg").exists()
    assert _runs(log) == 0
    assert PARAM not in grub_cfg.read_text()


@needs_ansible
def test_unchanged_drop_in_with_grub_lacking_parameter_runs_update_grub_once(tmp_path):
    play, bin_dir, _, grub_cfg, log = _setup(tmp_path, drop_in=DROP_IN_BODY)
    proc = _run(tmp_path, play, bin_dir)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _runs(log) == 1
    assert PARAM in grub_cfg.read_text()


# --- refusals: an extra var that sets a grub path is refused before anything is written -----


def _honest(name):
    return lambda p: str(p / f"honest-{name}")


def _forged(name):
    return lambda p: str(p / f"forged-{name}")


@needs_ansible
@pytest.mark.parametrize(
    "forge", forgeries.templated_forgeries("boot_fsck_grub_dir", _honest("dir"), _forged("dir")))
def test_refuses_grub_dir_extra_var(tmp_path, forge):
    play, bin_dir, grub_dir, _, log = _setup(tmp_path)
    proc = _run(tmp_path, play, bin_dir, extra=["-e", forge(tmp_path)])
    assert proc.returncode != 0
    assert "Refusing" in proc.stdout + proc.stderr
    assert not (tmp_path / "forged-dir").exists()
    assert not (grub_dir / "90-agent-cloud-fsck.cfg").exists()
    assert _runs(log) == 0


@needs_ansible
@pytest.mark.parametrize(
    "forge", forgeries.templated_forgeries("boot_fsck_grub_cfg", _honest("cfg"), _forged("cfg")))
def test_refuses_grub_cfg_extra_var(tmp_path, forge):
    play, bin_dir, grub_dir, grub_cfg, log = _setup(tmp_path)
    proc = _run(tmp_path, play, bin_dir, extra=["-e", forge(tmp_path)])
    assert proc.returncode != 0
    assert "Refusing" in proc.stdout + proc.stderr
    assert not (grub_dir / "90-agent-cloud-fsck.cfg").exists()
    assert _runs(log) == 0
    assert PARAM not in grub_cfg.read_text()


# --- the two copies of the drop-in are equal ------------------------------------------------


def _autoinstall_drop_in() -> str:
    items = yaml.safe_load(AUTOINSTALL.read_text())["autoinstall"]["late-commands"]
    item = next(i for i in items if isinstance(i, str) and "90-agent-cloud-fsck.cfg" in i)
    lines = item.splitlines()
    start = next(n for n, line in enumerate(lines) if "<<'DROPIN'" in line)
    end = next(n for n in range(start + 1, len(lines)) if lines[n] == "DROPIN")
    return "\n".join(lines[start + 1:end]) + "\n"


def test_late_command_drop_in_equals_playbook_copy_content():
    assert _autoinstall_drop_in() == _copy_content()


def test_copy_content_is_the_two_expected_lines():
    assert _copy_content() == DROP_IN_BODY


# --- playbook structure ---------------------------------------------------------------------


def test_resolver_opens_host_play_and_refusal_follows():
    # The escalating play opens with the sudo-password resolver (become_password_resolution.rs);
    # the refusal is the next task, before anything is written.
    tasks = _host_play()["tasks"]
    assert tasks[0]["ansible.builtin.include_tasks"] == "tasks/resolve-become-password.yml"
    assert tasks[1]["name"] == "Refuse extra vars that set the grub paths"
    assert "ansible.builtin.assert" in tasks[1]


def test_imports_run_in_order_and_preflight_is_always_tagged():
    imports = [p for p in _plays() if "ansible.builtin.import_playbook" in p]
    assert [p["ansible.builtin.import_playbook"] for p in imports] == [
        "refuse-internal-extra-vars.yml",
        "preflight-target-group.yml",
        "require-reviewed-checkout.yml",
    ]
    assert imports[0]["tags"] == ["always"]
    assert imports[1]["tags"] == ["always"]
    assert imports[1]["vars"] == {
        "preflight_group": "{{ target_service }}",
        "preflight_group_expected": "{{ target_service }}",
    }


# --- the Semaphore template -----------------------------------------------------------------


def test_template_is_dev_bound_with_both_surveys_required():
    templates = yaml.safe_load(TEMPLATES.read_text())["templates"]
    entry = next(t for t in templates if t["name"] == TEMPLATE_NAME)
    assert entry["playbook"] == "platform/playbooks/converge-boot-fsck-repair.yml"
    assert entry["repository"] == "agent-cloud dev"
    required = {s["name"]: s["required"] for s in entry["survey_vars"]}
    assert required == {"target_service": True, "expected_repository_sha": True}
