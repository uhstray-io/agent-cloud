"""Plane's outbound mail (AC-1127), tested from deploy-plane.yml itself.

The expressions and tasks below are read from the playbook's YAML, never copied, so a red test
names the playbook's own text. Jinja runs under ansible-playbook on localhost through harness_sandbox.
Three things are stubbed: the worker listing (a `_plane_ps` play var stands in for `podman ps`), the
test-mail command (its argv is replaced by printf), and the mail catcher (not called here). Every value
is a placeholder: example.test addresses and a fake token. Nothing here reaches a container, a mail
server or the network.
"""

import copy
import json
import re
from pathlib import Path

import harness_sandbox
import playbook_yaml
import pytest
import yaml

REPO = playbook_yaml.REPO
DEPLOY = REPO / "platform/playbooks/deploy-plane.yml"
COMPOSE_LOCAL = REPO / "platform/services/plane/deployment/compose.local.yml"

PHASE1 = "Phase 1: Place repo + manage plane secrets"
PHASE3 = "Phase 3: Configure plane"
PHASE4 = "Phase 4: Verify plane"
GUARD = "Refuse SMTP settings that would send the mail token somewhere it must not go"
GUARD_FILE = "tasks/assert-smtp-settings.yml"
CONVERGE = "Converge instance setup, invitation-only sign-up and the workspace"
CONTAINERS_STABLE = "Every container is running and stable (no crash loop)"
MAIL_BLOCK = "Local mail check: a test mail from the Plane worker reaches the local catcher"
FIND = "Find the Plane worker container (local mail check)"
WORKER_ASSERT = "Require exactly one Plane worker container"
MARK = "Mark the time just before the test mail"
SEND = "Send a test mail from the Plane worker"
CATCHER = "The test mail reached the local mail catcher"
RECORD = "Record the service-deploy step result"
MAIL_ON_WHEN = [
    "(smtp_host | default('', true) | string) | length > 0",
    "groups['all'] | local_dev_inventory",
    "not ansible_check_mode",
]
FAKE_TOKEN = "tok-example-not-real"
UNSET = object()

# The five inventory names as local-dev sets them, with a mail host that is on.
MAIL = {
    "smtp_host": "mail.example.test",
    "smtp_port": 587,
    "smtp_starttls": True,
    "smtp_username": "plane-mail@example.test",
    "smtp_from_address": "noreply@example.test",
}
MAIL_OTHER = {k: v for k, v in MAIL.items() if k != "smtp_host"}
OFF_HOST_VARS = [{}, {"smtp_host": False}, {"smtp_host": 0}, {"smtp_host": ""}, {"smtp_host": None}]
AUTH = {"plane_authentik_base": "https://auth.example.test:8443"}


def _play(name: str) -> dict:
    return next(p for p in playbook_yaml.load(DEPLOY) if p.get("name") == name)


def _task(play: dict, name: str) -> dict:
    """A task by its exact name, at any depth, as a copy the test may edit."""
    return copy.deepcopy(next(t for t in playbook_yaml.tasks(play.get("tasks")) if t.get("name") == name))


def _phase3_vars() -> dict:
    # The real Phase 3 vars; `_shared` stands in for the fact manage-secrets sets in Phase 1.
    return {**_play(PHASE3)["vars"], "_shared": {"plane_smtp_token": FAKE_TOKEN}}


def _run(tmp: Path, host_vars: dict, play_vars: dict, tasks: list, host: str = "plane"):
    inv = {"all": {"hosts": {host: {"ansible_connection": "local", **host_vars}}}}
    (tmp / "inv.yml").write_text(yaml.safe_dump(inv))
    (tmp / "play.yml").write_text(
        yaml.safe_dump([{"hosts": "all", "gather_facts": False, "vars": play_vars, "tasks": tasks}])
    )
    return harness_sandbox.run(
        ["ansible-playbook", "-i", str(tmp / "inv.yml"), str(tmp / "play.yml")],
        tmp,
        cwd=REPO,
        env=harness_sandbox.env_for(tmp),
    )


def _value(tmp: Path, expr: str, host_vars: dict, play_vars: dict, host: str = "plane"):
    """The JSON value of a Jinja expression, evaluated by ansible-playbook on a real play."""
    out = tmp / "value.json"
    copy_task = {"ansible.builtin.copy": {"content": expr, "dest": str(out)}}
    r = _run(tmp, host_vars, play_vars, [copy_task], host)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def _mail_settings(tmp: Path, host_vars: dict) -> dict:
    return _value(tmp, "{{ _plane_mail_settings | to_json }}", host_vars, _phase3_vars())


# ── What Plane is told (Phase 3) ─────────────────────────────────────────────


@pytest.mark.parametrize("host_vars", OFF_HOST_VARS)
def test_mail_is_off_when_smtp_host_is_unset_false_zero_blank_or_null(tmp_path, host_vars):
    assert _mail_settings(tmp_path, {**MAIL_OTHER, **host_vars}) == {}


def test_mail_on_writes_exactly_the_eight_settings_and_every_value_is_a_string(tmp_path):
    got = _mail_settings(tmp_path, MAIL)
    assert got == {
        "ENABLE_SMTP": "1",
        "EMAIL_HOST": "mail.example.test",
        "EMAIL_PORT": "587",
        "EMAIL_HOST_USER": "plane-mail@example.test",
        "EMAIL_HOST_PASSWORD": FAKE_TOKEN,
        "EMAIL_USE_TLS": "1",
        "EMAIL_USE_SSL": "0",
        "EMAIL_FROM": "noreply@example.test",
    }
    assert all(isinstance(v, str) for v in got.values())


@pytest.mark.parametrize("port", [1025, "1025"])
def test_the_port_is_a_string_whether_the_inventory_gives_an_int_or_a_string(tmp_path, port):
    assert _mail_settings(tmp_path, {**MAIL, "smtp_port": port})["EMAIL_PORT"] == "1025"


@pytest.mark.parametrize(
    ("starttls", "expected"),
    [
        (True, "1"),
        ("true", "1"),
        ("True", "1"),
        (UNSET, "1"),
        (False, "0"),
        ("false", "0"),
        ("False", "0"),
    ],
)
def test_starttls_maps_to_tls_as_a_string_for_every_spelling(tmp_path, starttls, expected):
    host = {k: v for k, v in MAIL.items() if k != "smtp_starttls"}
    if starttls is not UNSET:
        host["smtp_starttls"] = starttls
    got = _mail_settings(tmp_path, host)
    assert got["EMAIL_USE_TLS"] == expected
    # SSL is never on: Plane's TLS and SSL are exclusive, and the catcher and the relay both use STARTTLS.
    assert got["EMAIL_USE_SSL"] == "0"


def test_the_converge_stdin_carries_the_oidc_settings_combined_with_the_mail_settings(tmp_path):
    task = _task(_play(PHASE3), CONVERGE)
    assert "_plane_oidc_settings | combine(_plane_mail_settings)" in task["ansible.builtin.command"]["stdin"]
    base = {
        "plane_public_url": "https://plane.example.test",
        "plane_automation_email": "automation@example.test",
        "plane_company_name": "Example Co",
        "plane_workspace_slug": "example",
        "plane_workspace_name": "Example",
    }
    play_vars = {**_phase3_vars(), "_resolved": {"plane_automation_password": "pw-example-not-real"}}
    got = _value(tmp_path, task["ansible.builtin.command"]["stdin"], {**base, **MAIL}, play_vars)["settings"]
    combined = _value(
        tmp_path,
        "{{ (_plane_oidc_settings | combine(_plane_mail_settings)) | to_json }}",
        {**base, **MAIL},
        play_vars,
    )
    assert got == combined
    assert got["ENABLE_SMTP"] == "1" and got["IS_OIDC_ENABLED"] == "0"


def test_with_mail_off_the_converge_stdin_sends_no_mail_key(tmp_path):
    task = _task(_play(PHASE3), CONVERGE)
    base = {
        "plane_public_url": "https://plane.example.test",
        "plane_automation_email": "automation@example.test",
        "plane_company_name": "Example Co",
        "plane_workspace_slug": "example",
        "plane_workspace_name": "Example",
    }
    play_vars = {**_phase3_vars(), "_resolved": {"plane_automation_password": "pw-example-not-real"}}
    got = _value(tmp_path, task["ansible.builtin.command"]["stdin"], base, play_vars)["settings"]
    assert got == {"IS_OIDC_ENABLED": "0"}


# ── What the deploy reads (Phase 1) ──────────────────────────────────────────


@pytest.mark.parametrize("auth", [False, True])
@pytest.mark.parametrize("mail", [False, True])
def test_the_token_is_a_listed_read_only_while_mail_is_on(tmp_path, auth, mail):
    host_vars = {**(AUTH if auth else {}), **(MAIL if mail else {})}
    shared_reads = _play(PHASE1)["vars"]["_shared_reads"]
    got = _value(tmp_path, "{{ _shared_reads | to_json }}", host_vars, {"_shared_reads": shared_reads})
    authentik = [e for e in got if e["from_service"] == "authentik"]
    smtp = [e for e in got if e["from_service"] == "smtp"]
    assert authentik == (
        [{"from_service": "authentik", "read_keys": ["plane_oidc_client_secret"]}] if auth else []
    )
    assert smtp == ([{"from_service": "smtp", "read_keys": ["plane_smtp_token"]}] if mail else [])
    assert len(got) == int(auth) + int(mail)


# ── The worker and the test mail (Phase 4 local mail check) ──────────────────


def _container(name: str, service: str) -> dict:
    return {"Names": [name], "Labels": {"com.docker.compose.service": service}}


WORKER_CASES = [
    (
        "one worker beside beat-worker",
        [_container("plane_worker_1", "worker"), _container("plane_beat-worker_1", "beat-worker")],
        True,
        ["plane_worker_1"],
    ),
    ("the name is not the selector", [_container("plane_worker_10", "worker")], True, ["plane_worker_10"]),
    (
        "a worker2 service beside the worker",
        [_container("plane_worker2_1", "worker2"), _container("plane_worker_1", "worker")],
        True,
        ["plane_worker_1"],
    ),
    ("no worker", [_container("plane_beat-worker_1", "beat-worker")], False, []),
    ("no containers", [], False, []),
    (
        "two workers",
        [_container("plane_worker_1", "worker"), _container("plane_worker_2", "worker")],
        False,
        ["plane_worker_1", "plane_worker_2"],
    ),
    ("a worker without a compose label", [{"Names": ["plane_worker_1"]}], False, []),
]


@pytest.mark.parametrize(("label", "containers", "passes", "names"), WORKER_CASES, ids=[c[0] for c in WORKER_CASES])
def test_exactly_one_worker_is_selected_by_its_compose_service_label(tmp_path, label, containers, passes, names):
    play_vars = {**_play(PHASE4)["vars"], "_plane_ps": {"stdout": json.dumps(containers)}}
    assert _value(tmp_path, "{{ _plane_worker_names | to_json }}", {}, play_vars) == names
    r = _run(tmp_path, {}, play_vars, [_task(_play(PHASE4), WORKER_ASSERT)])
    assert (r.returncode == 0) is passes, r.stdout + r.stderr
    if not passes:
        assert f"found {len(names)}" in r.stdout


SEND_CASES = [
    (
        "the exact success line",
        ["printf", "%s\n", "Trying to send test email...", "Email successfully sent"],
        True,
    ),
    (
        "an error line with exit 0",
        ["printf", "%s\n", "Error: Email could not be delivered due to x"],
        False,
    ),
    (
        "a line that only contains the success text",
        ["printf", "%s\n", "Not: Email successfully sent yet"],
        False,
    ),
    (
        "the success line with exit 1",
        ["sh", "-c", "echo 'Email successfully sent'; exit 1"],
        False,
    ),
]


@pytest.mark.parametrize(("label", "argv", "passes"), SEND_CASES, ids=[c[0] for c in SEND_CASES])
def test_the_test_mail_is_judged_by_its_exact_success_line_and_its_exit_status(tmp_path, label, argv, passes):
    task = _task(_play(PHASE4), SEND)
    task["ansible.builtin.command"] = {"argv": argv}
    r = _run(tmp_path, {}, {}, [task])
    assert (r.returncode == 0) is passes, r.stdout + r.stderr


def test_the_since_time_is_the_fixed_utc_form_the_catcher_check_accepts(tmp_path):
    out = tmp_path / "since.txt"
    copy_task = {"ansible.builtin.copy": {"content": "{{ _plane_mail_since }}", "dest": str(out)}}
    r = _run(tmp_path, {}, _play(PHASE4)["vars"], [_task(_play(PHASE4), MARK), copy_task])
    assert r.returncode == 0, r.stdout + r.stderr
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", out.read_text())


# ── Static: the shape of the plays and the block ─────────────────────────────


def test_every_play_that_renders_a_mail_setting_starts_with_the_guard():
    plays = {p["name"]: p for p in playbook_yaml.load(DEPLOY) if "tasks" in p}
    mail_plays = sorted(name for name, p in plays.items() if "smtp_" in json.dumps(p))
    assert mail_plays == sorted([PHASE1, PHASE3, PHASE4])
    for name in mail_plays:
        first = plays[name]["tasks"][0]
        assert first.get("name") == GUARD, name
        assert first.get("ansible.builtin.include_tasks") == GUARD_FILE, name


def test_the_local_mail_check_follows_the_containers_check_and_precedes_the_report():
    tasks = _play(PHASE4)["tasks"]
    names = [t.get("name") for t in tasks]
    assert names.index(CONTAINERS_STABLE) < names.index(MAIL_BLOCK) < names.index("Report")
    assert names[-1] == RECORD


def test_the_mail_block_is_gated_and_runs_its_tasks_in_order_without_no_log():
    block = _task(_play(PHASE4), MAIL_BLOCK)
    assert block["when"] == MAIL_ON_WHEN
    inner = [t.get("name") for t in block["block"]]
    assert inner == [FIND, WORKER_ASSERT, MARK, SEND, CATCHER]
    assert not any(t.get("no_log") for t in block["block"])


def test_the_catcher_check_reads_the_mailpit_api_and_this_runs_since_the_mark():
    catcher = _task(_play(PHASE4), CATCHER)
    assert catcher["ansible.builtin.include_tasks"] == "tasks/assert-mail-captured.yml"
    assert catcher["vars"]["mail_captured_api_url"] == "http://mailpit:8025"
    assert catcher["vars"]["mail_captured_since"] == "{{ _plane_mail_since }}"
    assert catcher["vars"]["mail_captured_subject"] == "Test email"


def test_the_local_worker_joins_the_local_dev_network_for_the_catcher():
    compose = yaml.safe_load(COMPOSE_LOCAL.read_text())
    assert "local-dev" in compose["services"]["worker"]["networks"]
