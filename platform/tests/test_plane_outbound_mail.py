"""Plane's outbound mail (AC-1127), tested from deploy-plane.yml itself.

The expressions and tasks below are read from the playbook's YAML, never copied, so a red test
names the playbook's own text. They run under ansible-playbook on localhost through harness_sandbox,
and each group of cases is one run: every case is a host with its own inventory vars, each host
writes what its tasks render to a file in the run's out directory, and a test reads only its own
host's file, so a red case still names itself.

Three things are stubbed: the worker listing (a `_plane_ps` host var stands in for `podman ps`), the
test-mail command (a `send_argv` host var replaces its argv with printf or sh), and the mail catcher
(not called here). Every value is a placeholder: example.test addresses and a fake token. Nothing
here reaches a container, a mail server or the network.
"""

import copy
import json
import re
from pathlib import Path

import forgeries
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
MARK = "Mark the time just before the test mail, and this run's recipient"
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
# What the mail-settings host renders: the Phase 3 expression, as the playbook writes it.
MAIL_EXPR = "{{ _plane_mail_settings | to_json }}"

# The five inventory names as local-dev sets them, with a mail host that is on.
MAIL = {
    "smtp_host": "mail.example.test",
    "smtp_port": 587,
    "smtp_starttls": True,
    "smtp_username": "plane-mail@example.test",
    "smtp_from_address": "noreply@example.test",
}
MAIL_OTHER = {k: v for k, v in MAIL.items() if k != "smtp_host"}
NO_STARTTLS = {k: v for k, v in MAIL.items() if k != "smtp_starttls"}
# The eight settings mail on writes. Every value is a string, so the port is "587", never 587.
MAIL_SETTINGS = {
    "ENABLE_SMTP": "1",
    "EMAIL_HOST": "mail.example.test",
    "EMAIL_PORT": "587",
    "EMAIL_HOST_USER": "plane-mail@example.test",
    "EMAIL_HOST_PASSWORD": FAKE_TOKEN,
    "EMAIL_USE_TLS": "1",
    "EMAIL_USE_SSL": "0",
    "EMAIL_FROM": "noreply@example.test",
}
AUTH = {"plane_authentik_base": "https://auth.example.test:8443"}
# The inventory vars the converge stdin reads, besides the mail names.
CONVERGE_BASE = {
    "plane_public_url": "https://plane.example.test",
    "plane_automation_email": "automation@example.test",
    "plane_company_name": "Example Co",
    "plane_workspace_slug": "example",
    "plane_workspace_name": "Example",
}


# Group (a), Phase 3: mail is off for every spelling of "not set", and on for the rest.
MAIL_OFF_HOSTS = {
    "off-unset": {},
    "off-false": {"smtp_host": False},
    "off-zero": {"smtp_host": 0},
    "off-blank": {"smtp_host": ""},
    "off-null": {"smtp_host": None},
}
# smtp_starttls as the inventory gives it (UNSET: not given), and the EMAIL_USE_TLS it must map to.
STARTTLS_HOSTS = {
    "starttls-bool-true": (True, "1"),
    "starttls-str-true": ("true", "1"),
    "starttls-str-capitalised-true": ("True", "1"),
    "starttls-unset": (UNSET, "1"),
    "starttls-bool-false": (False, "0"),
    "starttls-str-false": ("false", "0"),
    "starttls-str-capitalised-false": ("False", "0"),
}


def _starttls_host(tls) -> dict:
    return dict(NO_STARTTLS) if tls is UNSET else {**NO_STARTTLS, "smtp_starttls": tls}


MAIL_HOSTS = {
    **{host: {**MAIL_OTHER, **extra} for host, extra in MAIL_OFF_HOSTS.items()},
    "on": MAIL,
    "port-int": {**MAIL, "smtp_port": 1025},
    "port-str": {**MAIL, "smtp_port": "1025"},
    **{host: _starttls_host(tls) for host, (tls, _) in STARTTLS_HOSTS.items()},
}
# Group (a), converge: the stdin the converge task sends, rendered for a host with the base Plane vars.
CONVERGE_HOSTS = {
    "converge-mail-on": {**CONVERGE_BASE, **MAIL},
    "converge-mail-off": {**CONVERGE_BASE},
}
# Group (b): the listed reads for each combination of authentik and mail, as (authentik, mail).
SHARED_READ_CASES = {
    "authentik-off-mail-off": (False, False),
    "authentik-off-mail-on": (False, True),
    "authentik-on-mail-off": (True, False),
    "authentik-on-mail-on": (True, True),
}


def _play(name: str) -> dict:
    return next(p for p in playbook_yaml.load(DEPLOY) if p.get("name") == name)


def _task(play: dict, name: str) -> dict:
    """A task by its exact name, at any depth, as a copy the test may edit."""
    return copy.deepcopy(next(t for t in playbook_yaml.tasks(play.get("tasks")) if t.get("name") == name))


def _phase3_vars() -> dict:
    # The real Phase 3 vars; `_shared` stands in for the fact manage-secrets sets in Phase 1.
    return {**_play(PHASE3)["vars"], "_shared": {"plane_smtp_token": FAKE_TOKEN}}


def _host(case: str) -> str:
    """A plain host name for a case: its label in lower case, each run of other characters a hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", case.lower()).strip("-")


def _emit(content: str) -> dict:
    """A task that writes `content`, rendered for this host, to the run's out directory as <host>.json."""
    return {"ansible.builtin.copy": {"content": content, "dest": "{{ out_dir }}/{{ inventory_hostname }}.json"}}


class _Batch:
    """A finished run: the output of ansible-playbook, and the JSON each host wrote to the out directory."""

    def __init__(self, out: Path, run) -> None:
        self.out = out
        self.run = run

    def result(self, host: str):
        path = self.out / f"{host}.json"
        assert path.exists(), f"host {host} wrote no result\n{self.run.stdout}{self.run.stderr}"
        return json.loads(path.read_text())


def _batch(tmp: Path, hosts: dict, play_vars: dict, tasks: list) -> _Batch:
    """One ansible-playbook run of one play over every host. A host's own vars are its case; the play
    vars and the tasks are shared. The exit status is not asserted here: a host that failed writes no
    result, and its own case reports that with the run's output."""
    out = tmp / "out"
    out.mkdir()
    inventory = {"all": {"hosts": {name: {"ansible_connection": "local", **hv} for name, hv in hosts.items()}}}
    (tmp / "inv.yml").write_text(yaml.safe_dump(inventory))
    play = {"hosts": "all", "gather_facts": False, "vars": {**play_vars, "out_dir": str(out)}, "tasks": tasks}
    (tmp / "play.yml").write_text(yaml.safe_dump([play]))
    run = harness_sandbox.run_playbook(tmp / "play.yml", tmp, inventory=tmp / "inv.yml")
    return _Batch(out, run)


# ── What Plane is told (Phase 3) ─────────────────────────────────────────────


@pytest.fixture(scope="module")
def mail_batch(tmp_path_factory):
    """Group (a): every Phase 3 mail case and both converge stdins, one run."""
    stdin = _task(_play(PHASE3), CONVERGE)["ansible.builtin.command"]["stdin"]
    hosts = {host: {**hv, "_probe": MAIL_EXPR} for host, hv in MAIL_HOSTS.items()}
    hosts |= {host: {**hv, "_probe": stdin} for host, hv in CONVERGE_HOSTS.items()}
    play_vars = {**_phase3_vars(), "_resolved": {"plane_automation_password": "pw-example-not-real"}}
    return _batch(tmp_path_factory.mktemp("mail-settings"), hosts, play_vars, [_emit("{{ _probe }}")])


@pytest.mark.parametrize("host", list(MAIL_OFF_HOSTS))
def test_mail_is_off_when_smtp_host_is_unset_false_zero_blank_or_null(mail_batch, host):
    assert mail_batch.result(host) == {}


def test_mail_on_writes_exactly_the_eight_settings_and_every_value_is_a_string(mail_batch):
    assert mail_batch.result("on") == MAIL_SETTINGS


@pytest.mark.parametrize("host", ["port-int", "port-str"])
def test_the_port_is_a_string_whether_the_inventory_gives_an_int_or_a_string(mail_batch, host):
    assert mail_batch.result(host)["EMAIL_PORT"] == "1025"


@pytest.mark.parametrize(("host", "tls"), [pytest.param(h, tls, id=h) for h, (_, tls) in STARTTLS_HOSTS.items()])
def test_starttls_maps_to_tls_as_a_string_for_every_spelling(mail_batch, host, tls):
    got = mail_batch.result(host)
    assert got["EMAIL_USE_TLS"] == tls
    # SSL is never on: Plane's TLS and SSL are exclusive, and the catcher and the relay both use STARTTLS.
    assert got["EMAIL_USE_SSL"] == "0"


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("converge-mail-on", {"IS_OIDC_ENABLED": "0", **MAIL_SETTINGS}),
        ("converge-mail-off", {"IS_OIDC_ENABLED": "0"}),
    ],
)
def test_the_converge_stdin_carries_the_oidc_settings_and_the_mail_settings_only_while_mail_is_on(
    mail_batch, host, expected
):
    task = _task(_play(PHASE3), CONVERGE)
    assert "_plane_oidc_settings | combine(_plane_mail_settings)" in task["ansible.builtin.command"]["stdin"]
    assert mail_batch.result(host)["settings"] == expected


# ── What the deploy reads (Phase 1) ──────────────────────────────────────────


@pytest.fixture(scope="module")
def shared_batch(tmp_path_factory):
    """Group (b): the Phase 1 listed reads for every combination of authentik and mail, one run."""
    hosts = {
        host: {**(AUTH if auth else {}), **(MAIL if mail else {})} for host, (auth, mail) in SHARED_READ_CASES.items()
    }
    play_vars = {"_shared_reads": _play(PHASE1)["vars"]["_shared_reads"]}
    return _batch(tmp_path_factory.mktemp("shared-reads"), hosts, play_vars, [_emit("{{ _shared_reads | to_json }}")])


@pytest.mark.parametrize("host", list(SHARED_READ_CASES))
def test_the_token_is_a_listed_read_only_while_mail_is_on(shared_batch, host):
    auth, mail = SHARED_READ_CASES[host]
    got = shared_batch.result(host)
    authentik = [e for e in got if e["from_service"] == "authentik"]
    smtp = [e for e in got if e["from_service"] == "smtp"]
    assert authentik == ([{"from_service": "authentik", "read_keys": ["plane_oidc_client_secret"]}] if auth else [])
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


@pytest.fixture(scope="module")
def worker_batch(tmp_path_factory):
    """Group (c): the real worker selection and the real assert, one host per container listing, one run."""
    hosts = {
        _host(label): {"_plane_ps": {"stdout": json.dumps(containers)}} for label, containers, _, _ in WORKER_CASES
    }
    assertion = _task(_play(PHASE4), WORKER_ASSERT)
    assertion |= {"register": "_plane_assert", "ignore_errors": True}
    probe = (
        "{{ {'names': _plane_worker_names,"
        " 'failed': _plane_assert is failed,"
        " 'msg': _plane_assert.msg | default('')} | to_json }}"
    )
    return _batch(tmp_path_factory.mktemp("worker"), hosts, _play(PHASE4)["vars"], [assertion, _emit(probe)])


@pytest.mark.parametrize(
    ("host", "passes", "names"),
    [pytest.param(_host(label), passes, names, id=label) for label, _, passes, names in WORKER_CASES],
)
def test_exactly_one_worker_is_selected_by_its_compose_service_label(worker_batch, host, passes, names):
    got = worker_batch.result(host)
    assert got["names"] == names
    assert (not got["failed"]) is passes, got
    if not passes:
        assert f"found {len(names)}" in got["msg"], got


SEND_CASES = [
    # label, stub argv, its rc, its stdout lines, whether the send passes
    (
        "the exact success line",
        ["printf", "%s\n", "Trying to send test email...", "Email successfully sent"],
        0,
        ["Trying to send test email...", "Email successfully sent"],
        True,
    ),
    (
        "an error line with exit 0",
        ["printf", "%s\n", "Error: Email could not be delivered due to x"],
        0,
        ["Error: Email could not be delivered due to x"],
        False,
    ),
    (
        "a line that only contains the success text",
        ["printf", "%s\n", "Not: Email successfully sent yet"],
        0,
        ["Not: Email successfully sent yet"],
        False,
    ),
    (
        "the success line with exit 1",
        ["sh", "-c", "echo 'Email successfully sent'; exit 1"],
        1,
        ["Email successfully sent"],
        False,
    ),
]


@pytest.fixture(scope="module")
def send_batch(tmp_path_factory):
    """Group (d): the real send task judged on each stub, and the time the mail check marks, one run."""
    hosts = {_host(label): {"send_argv": argv} for label, argv, *_ in SEND_CASES}
    send = _task(_play(PHASE4), SEND)
    send["ansible.builtin.command"] = {"argv": "{{ send_argv }}"}
    send |= {"ignore_errors": True}
    probe = (
        "{{ {'failed': _plane_test_mail is failed, 'rc': _plane_test_mail.rc | default(none),"
        " 'stdout_lines': _plane_test_mail.stdout_lines | default(none), 'since': _plane_mail_since,"
        " 'recipient': _plane_mail_recipient} | to_json }}"
    )
    tasks = [_task(_play(PHASE4), MARK), send, _emit(probe)]
    return _batch(tmp_path_factory.mktemp("send"), hosts, {"smtp_from_address": MAIL["smtp_from_address"]}, tasks)


@pytest.mark.parametrize(
    ("host", "rc", "lines", "passes"),
    [pytest.param(_host(label), rc, lines, passes, id=label) for label, _, rc, lines, passes in SEND_CASES],
)
def test_the_test_mail_is_judged_by_its_exact_success_line_and_its_exit_status(send_batch, host, rc, lines, passes):
    got = send_batch.result(host)
    # The stub ran and printed what the case says, so a failure is the judgement's, not a skipped command.
    assert (got["rc"], got["stdout_lines"]) == (rc, lines)
    assert (not got["failed"]) is passes


def test_the_since_time_is_the_fixed_utc_form_the_catcher_check_accepts(send_batch):
    for label, *_ in SEND_CASES:
        since = send_batch.result(_host(label))["since"]
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", since), since


def test_each_run_sends_to_its_own_recipient_at_the_from_domain(send_batch):
    # Decision 40: the catcher check matches this run's message, not an earlier one from the same second.
    recipients = [send_batch.result(_host(label))["recipient"] for label, *_ in SEND_CASES]
    for recipient in recipients:
        assert re.fullmatch(r"mail-proof-\d{20}-\d+@example\.test", recipient), recipient
    assert len(set(recipients)) == len(recipients)


# ── Static: the shape of the plays and the block ─────────────────────────────


def test_every_play_that_renders_a_mail_setting_starts_with_the_guard():
    plays = {p["name"]: p for p in playbook_yaml.load(DEPLOY) if "tasks" in p}
    mail_plays = sorted(name for name, p in plays.items() if "smtp_" in json.dumps(p))
    assert mail_plays == sorted([PHASE1, PHASE3, PHASE4])
    for name in mail_plays:
        first = plays[name]["tasks"][0]
        assert first.get("name") == GUARD, name
        assert first.get("ansible.builtin.include_tasks") == GUARD_FILE, name


@pytest.mark.parametrize(
    "forge", forgeries.templated_forgeries("mail_captured_recipient", "mail-proof-1@example.test", "old@example.test")
)
def test_phase_1_refuses_extra_vars_for_the_catcher_inputs_right_after_the_guard(tmp_path, forge):
    # assert-mail-captured.yml cannot guard its own inputs; an extra var outranks its include vars.
    tasks = _play(PHASE1)["tasks"]
    assert tasks[0].get("name") == GUARD
    refuse = copy.deepcopy(tasks[1])
    assert refuse.get("ansible.builtin.include_tasks") == "tasks/refuse-var-overrides.yml"
    assert refuse.get("loop_control") == {"loop_var": "_rvo_name"}
    assert sorted(refuse.get("loop")) == sorted(
        ["mail_captured_api_url", "mail_captured_recipient", "mail_captured_subject", "mail_captured_since"]
    )
    refuse["ansible.builtin.include_tasks"] = str(REPO / "platform/playbooks/tasks/refuse-var-overrides.yml")
    (tmp_path / "play.yml").write_text(
        yaml.safe_dump([{"hosts": "localhost", "gather_facts": False, "tasks": [refuse]}])
    )
    run = harness_sandbox.run_playbook(tmp_path / "play.yml", tmp_path, "-c", "local", "-e", forge(tmp_path))
    out = run.stdout + run.stderr
    assert run.returncode != 0, out
    assert "Refusing to run: mail_captured_recipient is internal to this play" in out, out


def test_the_local_mail_check_follows_the_containers_check_and_precedes_the_report():
    tasks = _play(PHASE4)["tasks"]
    names = [t.get("name") for t in tasks]
    assert names.index(CONTAINERS_STABLE) < names.index(MAIL_BLOCK) < names.index("Report")
    assert names[-1] == RECORD


def test_the_mail_block_is_gated_and_runs_its_tasks_in_order_without_no_log():
    block = _task(_play(PHASE4), MAIL_BLOCK)
    assert sorted(block["when"]) == sorted(MAIL_ON_WHEN)
    inner = [t.get("name") for t in block["block"]]
    assert inner == [FIND, WORKER_ASSERT, MARK, SEND, CATCHER]
    assert not any(t.get("no_log") for t in block["block"])


def test_the_catcher_check_reads_the_mailpit_api_and_this_runs_since_the_mark():
    catcher = _task(_play(PHASE4), CATCHER)
    assert catcher["ansible.builtin.include_tasks"] == "tasks/assert-mail-captured.yml"
    assert catcher["vars"]["mail_captured_api_url"] == "http://mailpit:8025"
    assert catcher["vars"]["mail_captured_since"] == "{{ _plane_mail_since }}"
    assert catcher["vars"]["mail_captured_subject"] == "Test email"


def test_the_test_mail_goes_to_the_run_recipient_and_the_catcher_looks_for_it():
    send = _task(_play(PHASE4), SEND)
    assert send["ansible.builtin.command"]["argv"][-1] == "{{ _plane_mail_recipient }}"
    catcher = _task(_play(PHASE4), CATCHER)
    assert catcher["vars"]["mail_captured_recipient"] == "{{ _plane_mail_recipient }}"


def test_the_catcher_inputs_are_set_only_as_the_include_vars_of_the_catcher_check():
    # assert-mail-captured.yml takes its inputs as include vars or play vars. Here they are include
    # vars of the one catcher task and nothing else defines them: a play var, a block var, a set_fact
    # or a register would be a second source the shared task's own extra-var refusal does not cover.
    found = set()
    for node in playbook_yaml.tasks(playbook_yaml.load(DEPLOY)):
        names = [*(node.get("vars") or {}), node.get("register")]
        names += [name for module in playbook_yaml.SET_FACT for name in node.get(module) or {}]
        found |= {(node.get("name"), name) for name in names if str(name).startswith("mail_captured_")}
    expected = {"mail_captured_api_url", "mail_captured_recipient", "mail_captured_subject", "mail_captured_since"}
    assert found == {(CATCHER, name) for name in expected}


def test_the_local_worker_joins_the_local_dev_network_for_the_catcher():
    compose = yaml.safe_load(COMPOSE_LOCAL.read_text())
    assert "local-dev" in compose["services"]["worker"]["networks"]
