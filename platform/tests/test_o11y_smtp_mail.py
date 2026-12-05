"""Grafana's SMTP settings and the alert email receiver (AC-1128, plan 29).

The templates are rendered by Ansible through harness_sandbox, as test_agw_mcp_render.py renders its own, so the
`bool` filter here is Ansible's: it reads the string "false" as False. Every case in one render batch is one play, so
one ansible-playbook run covers the matrix. The playbook is read as YAML, and each property a render cannot reach
is pinned by a static check that names the line it reads (L-021).

What is pinned:
- env.j2 renders the GF_SMTP_ lines (the login only with STARTTLS) on the mail-on gate of
  tasks/assert-smtp-settings.yml, and only then, whatever o11y_alerts_enabled is.
- alert-contact.yml.j2 renders each known receiver on its own gate and names every other known uid in
  deleteContactPoints, so every known uid sits in exactly one of the two lists.
- The rendered Discord receiver is byte-identical to origin/dev's render.
- deploy-o11y.yml: the SMTP guard is the only pre_task of Phases 1 and 3, so it runs before every task that reads or
  renders SMTP settings (AC-1192), and the profile-pilot refusal stays the first task of Phase 1; _shared_reads holds
  the smtp entry exactly when mail is on; the local test send has its three gates in one when list; the verify tasks,
  run against stub live contact points, pass and fail as the live set dictates.

Every value is synthetic: example.test addresses and FAKE tokens.
"""

import base64
import json
import re
import sys

import harness_sandbox
import playbook_yaml
import pytest
import yaml
from ansible_python import needs_ansible

REPO = harness_sandbox.REPO
TEMPLATES = REPO / "platform/services/o11y/deployment/templates"
CONTACT = TEMPLATES / "alert-contact.yml.j2"
ENV = TEMPLATES / "env.j2"
DEPLOY = REPO / "platform/playbooks/deploy-o11y.yml"
CLEAN_DEPLOY = REPO / "platform/playbooks/clean-deploy-o11y.yml"
GUARD_PATH = REPO / "platform/playbooks/tasks/assert-smtp-settings.yml"
GUARD = "tasks/assert-smtp-settings.yml"
PROFILE_GUARD = "tasks/assert-o11y-profile-pilot-operation.yml"

# The mail-on expression, verbatim, as the guard states it (assert-smtp-settings.yml:50).
MAIL_ON = "(smtp_host | default('', true) | string) | length > 0"
DISCORD, EMAIL = "o11y_ops_discord", "o11y_ops_email"
ALL_UIDS = [DISCORD, EMAIL]
ADDRESS = "ops@example.test"
# Grafana 11.4.0 runs receiver settings through os.ExpandEnv and reads $$ as a literal dollar
# (pkg/services/provisioning/values/values.go), so a $ in the address must reach the file doubled.
DOLLAR_ADDRESS, DOLLAR_RENDERED = "ops$night@example.test", "ops$$night@example.test"
TOKEN = "FAKE-grafana-smtp-token-for-tests"
SECRETS = {
    "grafana_admin_password": "FAKE-admin-password-for-tests",
    "grafana_oidc_client_secret": "FAKE-oidc-secret-for-tests",
    "alert_discord_webhook_url": "https://discord.example.test/api/webhooks/FAKE",
    "grafana_smtp_token": TOKEN,
}
SMTP_ON = {"smtp_host": "mailpit", "smtp_port": 1025, "smtp_username": "local-dev",
           "smtp_from_address": "agent-cloud@agent-cloud.test"}
ABSENT = object()

# origin/dev's render of alert-contact.yml.j2 with o11y_alerts_enabled: true, byte for byte (read from
# origin/dev on 2026-11-28). The receiver text must survive the change unchanged.
HEADER = (
    "# Grafana resolves this variable from its OpenBao-rendered .env at startup.\n"
    "# The webhook value never enters this provisioned file or the repository.\n"
    "apiVersion: 1\n"
)
ORIGIN_ON_RENDER = HEADER + (
    "contactPoints:\n"
    "  - orgId: 1\n"
    "    name: agent-cloud-ops\n"
    "    receivers:\n"
    "      - uid: o11y_ops_discord\n"
    "        type: discord\n"
    "        settings:\n"
    "          url: $O11Y_ALERT_DISCORD_WEBHOOK_URL\n"
    "          message: |\n"
    "\n"
    "            {{ range .Alerts.Firing }}o11y-delivery-status=firing service={{ index .Labels \"service\" }}\n"
    "            {{ end }}\n"
    "            {{ template \"default.message\" . }}\n"
)
DELETE_EMAIL = "deleteContactPoints:\n  - orgId: 1\n    uid: o11y_ops_email\n"
DELETE_BOTH = ("deleteContactPoints:\n  - orgId: 1\n    uid: o11y_ops_discord\n"
               "  - orgId: 1\n    uid: o11y_ops_email\n")

ALERTS = {"on": True, "off": False, "string-false": "false"}
MAIL = {
    "on": SMTP_ON,
    "undefined": {},
    "false": {"smtp_host": False},
    "zero": {"smtp_host": 0},
    "empty": {"smtp_host": ""},
    "null": {"smtp_host": None},
}
ADDRESSES = {"set": ADDRESS, "undefined": ABSENT, "empty": "", "blank": "  "}
CANARY = {"absent": ABSENT, "true": True, "string-false": "false"}


def _contact_cases():
    """(name, host vars, expected rendered uids, expected deleted uids) for every case of the contact matrix."""
    cases = []
    for a_name, alerts in ALERTS.items():
        for m_name, mail in MAIL.items():
            for d_name, address in ADDRESSES.items():
                cases.append((f"alerts={a_name}|mail={m_name}|address={d_name}|canary=absent",
                              {"o11y_alerts_enabled": alerts, **mail,
                               **({} if address is ABSENT else {"o11y_alert_email": address})},
                              alerts, m_name, d_name, ABSENT))
    for c_name, canary in CANARY.items():
        if c_name == "absent":
            continue
        for a_name in ("on", "off"):
            cases.append((f"alerts={a_name}|mail=on|address=set|canary={c_name}",
                          {"o11y_alerts_enabled": ALERTS[a_name], **SMTP_ON, "o11y_alert_email": ADDRESS,
                           "o11y_canary_preserve_env": canary},
                          ALERTS[a_name], "on", "set", canary))
    cases.append(("alerts=on|mail=on|address=dollar|canary=absent",
                  {"o11y_alerts_enabled": True, **SMTP_ON, "o11y_alert_email": DOLLAR_ADDRESS},
                  True, "on", "set", ABSENT))
    return [(name, host, *expected_contacts(alerts, m, d, c)) for name, host, alerts, m, d, c in cases]


def expected_contacts(alerts, mail, address, canary):
    """The uids the contact file must render and delete, from the spec in the change, not from the template."""
    discord = alerts is True
    email = (canary is not True) and discord and mail == "on" and address == "set"
    rendered = ([DISCORD] if discord else []) + ([EMAIL] if email else [])
    return rendered, [uid for uid in ALL_UIDS if uid not in rendered]


def _env_cases():
    """(name, host vars, expected GF_SMTP_ lines) for the env template."""
    cases = []
    off = {"undefined": {}, "false": {"smtp_host": False}, "zero": {"smtp_host": 0},
           "empty": {"smtp_host": ""}, "null": {"smtp_host": None},
           "near-miss name only": {"smtp_hostname": "mailpit"}}
    for name, host in off.items():
        cases.append((f"mail-off|{name}", {**host, "o11y_alerts_enabled": True}, []))
    policies = {"undefined": (ABSENT, "MandatoryStartTLS"), "true": (True, "MandatoryStartTLS"),
                "string-true": ("true", "MandatoryStartTLS"), "false": (False, "NoStartTLS"),
                "string-false": ("false", "NoStartTLS"), "string-False": ("False", "NoStartTLS")}
    for name, (value, policy) in policies.items():
        host = dict(SMTP_ON, **({} if value is ABSENT else {"smtp_starttls": value}))
        cases.append((f"mail-on|starttls-{name}", host, _smtp_lines(policy)))
    # The alerts switch does not gate the SMTP block: the same lines render with alerts on.
    cases.append(("mail-on|alerts-on", {**SMTP_ON, "o11y_alerts_enabled": True}, _smtp_lines("MandatoryStartTLS")))
    return cases


def _smtp_lines(policy):
    # Grafana sends no login over a connection without STARTTLS: its client refuses it.
    login = ["GF_SMTP_USER=local-dev", f"GF_SMTP_PASSWORD={TOKEN}"] if policy == "MandatoryStartTLS" else []
    return ["GF_SMTP_ENABLED=true", "GF_SMTP_HOST=mailpit:1025", *login,
            "GF_SMTP_FROM_ADDRESS=agent-cloud@agent-cloud.test", f"GF_SMTP_STARTTLS_POLICY={policy}"]


def _run_plays(tmp_path, plays, inventory="localhost,"):
    """One ansible-playbook run of `plays`; the caller decides what its exit status means."""
    playbook = tmp_path / "plays.yml"
    playbook.write_text(yaml.safe_dump(plays), encoding="utf-8")
    # 300 s, not the harness's 120 s: the render run takes 32 s alone and ran past 120 s under
    # the pre-push hook's parallel load.
    result = harness_sandbox.run_playbook(playbook, tmp_path, "-c", "local", inventory=inventory,
                                          env={"ANSIBLE_PYTHON_INTERPRETER": sys.executable}, timeout=300)
    return result.returncode, result.stdout + result.stderr


def _play(host_vars, tasks, hosts="localhost"):
    return {"hosts": hosts, "gather_facts": False, "vars": host_vars, "tasks": tasks}


def _template_play(host, src, dest_name):
    return _play({**host, "secrets": SECRETS},
                 [{"ansible.builtin.template": {"src": str(src), "dest": dest_name, "mode": "0644"}}])


@pytest.fixture(scope="module")
def renders(tmp_path_factory):
    """Every contact and env case rendered once, by one ansible run: {case name: (text, expectation)}."""
    tmp = tmp_path_factory.mktemp("smtp-render")
    plays, names = [], {}
    for index, (name, host, rendered, deleted) in enumerate(_contact_cases()):
        dest = str(tmp / f"contact-{index}.yml")
        plays.append(_template_play(host, CONTACT, dest))
        names[name] = ("contact", dest, rendered, deleted)
    for index, (name, host, lines) in enumerate(_env_cases()):
        dest = str(tmp / f"env-{index}.env")
        # local_mode gives the scrape-limit filter its local defaults; the SMTP block does not depend on it.
        plays.append(_template_play({**host, "local_mode": True}, ENV, dest))
        names[name] = ("env", dest, lines, None)
    rc, output = _run_plays(tmp, plays)
    assert rc == 0, output
    return {name: ((tmp / dest).read_text(encoding="utf-8"), kind, expected, extra)
            for name, (kind, dest, expected, extra) in names.items()}


@needs_ansible
@pytest.mark.parametrize("name", [name for name, *_ in _contact_cases()])
def test_contact_file_renders_each_known_uid_on_its_gate_and_deletes_the_rest(renders, name):
    text, kind, rendered_expected, deleted_expected = renders[name]
    assert kind == "contact"
    doc = yaml.safe_load(text)
    rendered = [r["uid"] for cp in doc.get("contactPoints", []) for r in cp["receivers"]]
    deleted = [d["uid"] for d in doc.get("deleteContactPoints", [])]
    assert rendered == rendered_expected, name
    assert deleted == deleted_expected, name
    # Every known uid sits in exactly one list: the union is the known set, with no duplicate.
    assert sorted(rendered + deleted) == sorted(ALL_UIDS), name
    # The play renders this file with SECRETS in scope; the verify reads it visibly, so it must hold none of them.
    assert not any(value in text for value in SECRETS.values()), name
    assert ("contactPoints" in doc) is bool(rendered), name
    assert ("deleteContactPoints" in doc) is bool(deleted), name
    for cp in doc.get("contactPoints", []):
        assert cp["name"] == "agent-cloud-ops" and cp["orgId"] == 1, name
    if DISCORD in rendered:
        assert "      - uid: o11y_ops_discord\n        type: discord\n" in text, name
    if EMAIL in rendered:
        email = next(r for cp in doc["contactPoints"] for r in cp["receivers"] if r["uid"] == EMAIL)
        assert email["type"] == "email", name
        expected = DOLLAR_RENDERED if "address=dollar" in name else ADDRESS
        assert email["settings"] == {"addresses": expected}, name
    else:
        assert "o11y_ops_email" not in text.split("deleteContactPoints:")[0], name


@needs_ansible
def test_discord_receiver_text_is_the_origin_dev_render(renders):
    text, *_ = renders["alerts=on|mail=false|address=set|canary=absent"]
    assert text == ORIGIN_ON_RENDER + DELETE_EMAIL
    assert text.startswith(ORIGIN_ON_RENDER)


@needs_ansible
def test_restore_render_deletes_both_receivers_with_no_contact_point(renders):
    text, *_ = renders["alerts=off|mail=on|address=set|canary=absent"]
    assert text == HEADER + DELETE_BOTH


@needs_ansible
def test_canary_render_keeps_discord_and_never_renders_the_email_receiver(renders):
    text, *_ = renders["alerts=on|mail=on|address=set|canary=true"]
    doc = yaml.safe_load(text)
    assert [r["uid"] for cp in doc["contactPoints"] for r in cp["receivers"]] == [DISCORD]
    assert doc["deleteContactPoints"] == [{"orgId": 1, "uid": EMAIL}]


@needs_ansible
def test_string_false_canary_flag_is_not_a_canary(renders):
    text, *_ = renders["alerts=on|mail=on|address=set|canary=string-false"]
    doc = yaml.safe_load(text)
    assert [r["uid"] for cp in doc["contactPoints"] for r in cp["receivers"]] == [DISCORD, EMAIL]
    assert "deleteContactPoints" not in doc


@needs_ansible
@pytest.mark.parametrize("name", [name for name, *_ in _env_cases() if name.startswith("mail-off")])
def test_env_renders_no_smtp_line_while_mail_is_off(renders, name):
    text, kind, expected, _ = renders[name]
    assert kind == "env"
    assert [line for line in text.splitlines() if line.startswith("GF_SMTP_")] == expected == []


@needs_ansible
@pytest.mark.parametrize("name", [name for name, *_ in _env_cases() if name.startswith("mail-on")])
def test_env_renders_the_smtp_lines_while_mail_is_on_and_the_login_only_with_starttls(renders, name):
    text, kind, expected, _ = renders[name]
    assert kind == "env"
    assert [line for line in text.splitlines() if line.startswith("GF_SMTP_")] == expected
    assert len(expected) == (4 if "GF_SMTP_STARTTLS_POLICY=NoStartTLS" in expected else 6)
    assert "GF_SECURITY_ADMIN_PASSWORD=FAKE-admin-password-for-tests" in text


# ── deploy-o11y.yml, read as YAML ──────────────────────────────────────────────

def _phase(prefix):
    return next(play for play in playbook_yaml.load(DEPLOY) if str(play.get("name", "")).startswith(prefix))


def _verify_block():
    verify = _phase("Phase 3: Verify o11y")["tasks"]
    name = "Verify Grafana alert provisioning after every real deploy"
    return next(task for task in verify if task.get("name") == name)["block"]


def _reads_smtp(task):
    return bool(re.search(r"smtp_|tasks/o11y-alert-provision\.yml", yaml.safe_dump(task)))


@pytest.mark.parametrize("phase", ["Phase 1:", "Phase 3:"])
def test_smtp_guard_is_the_only_pre_task_of_each_play_that_reads_smtp(phase):
    play = _phase(phase)
    assert [task["ansible.builtin.include_tasks"] for task in play["pre_tasks"]] == [GUARD]
    assert any(_reads_smtp(task) for task in play["tasks"]), f"no task in {phase} reads SMTP settings"


def test_profile_pilot_refusal_stays_the_first_task_of_phase_one():
    assert _phase("Phase 1:")["tasks"][0]["ansible.builtin.include_tasks"] == PROFILE_GUARD


def test_clean_deploy_runs_the_smtp_guard_before_its_teardown():
    clean = next(play for play in playbook_yaml.load(CLEAN_DEPLOY) if play.get("name") == "Clean o11y deployment")
    includes = [task.get("ansible.builtin.include_tasks") for task in clean["tasks"]]
    assert GUARD in includes, "Clean Deploy o11y never runs the SMTP guard"
    assert includes.index(GUARD) < includes.index("tasks/clean-service.yml")


def test_mail_on_expression_is_verbatim_wherever_mail_is_gated():
    for path in (GUARD_PATH, ENV, DEPLOY):
        assert MAIL_ON in path.read_text(encoding="utf-8"), path.name
    send = _send_block()
    assert MAIL_ON in send["when"]


def test_shared_reads_names_the_smtp_token_only_in_the_mail_on_branch_of_its_expression():
    shared = _phase("Phase 1:")["vars"]["_shared_reads"]
    assert "'from_service': 'smtp', 'read_keys': ['grafana_smtp_token']" in shared
    assert shared.count("from_service': 'smtp'") == 1
    assert f"if {MAIL_ON} else []" in shared


@pytest.fixture(scope="module")
def shared_reads(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("smtp-shared")
    raw = _phase("Phase 1:")["vars"]["_shared_reads"]
    cases = {"on": SMTP_ON, "undefined": {}, "false": {"smtp_host": False}, "zero": {"smtp_host": 0},
             "empty": {"smtp_host": ""}, "null": {"smtp_host": None}}
    plays = [_play({**host, "_probe_enabled": False, "_shared_reads": raw},
                   [{"ansible.builtin.copy": {"content": "{{ _shared_reads | to_json }}",
                                              "dest": str(tmp / f"{name}.json")}}])
             for name, host in cases.items()]
    rc, output = _run_plays(tmp, plays)
    assert rc == 0, output
    return {name: json.loads((tmp / f"{name}.json").read_text(encoding="utf-8")) for name in cases}


@needs_ansible
@pytest.mark.parametrize("name", ["on", "undefined", "false", "zero", "empty", "null"])
def test_shared_reads_holds_the_smtp_entry_exactly_when_mail_is_on(shared_reads, name):
    entries = shared_reads[name]
    smtp = [entry for entry in entries if entry["from_service"] == "smtp"]
    if name == "on":
        assert smtp == [{"from_service": "smtp", "read_keys": ["grafana_smtp_token"]}]
    else:
        assert smtp == [], name
    assert {"from_service": "authentik", "read_keys": ["grafana_oidc_client_secret"]} in entries


def _send_block():
    return next(task for task in _phase("Phase 3:")["tasks"]
                if str(task.get("name", "")).startswith("Send one local test mail"))


def test_local_test_send_has_its_three_gates_in_one_when_list():
    send = _send_block()
    assert send["when"] == ["not ansible_check_mode", "groups['all'] | local_dev_inventory", MAIL_ON]
    assert "block" in send


def test_local_test_send_reads_the_catcher_by_its_marker_and_recipient():
    inner = _send_block()["block"]
    include = next(task for task in inner
                   if task.get("ansible.builtin.include_tasks") == "tasks/assert-mail-captured.yml")
    assert include["vars"] == {"mail_captured_api_url": "http://mailpit:8025",
                               "mail_captured_recipient": "{{ _o11y_mail_recipient }}",
                               "mail_captured_subject": "{{ _o11y_mail_marker }}"}
    exec_task = next(task for task in inner
                     if task.get("name") == "Send the test mail through Grafana's email receiver integration")
    assert exec_task["no_log"] is True
    argv = " ".join(exec_task["ansible.builtin.command"]["argv"])
    assert "/api/alertmanager/grafana/config/api/v1/receivers/test" in argv


def test_local_test_send_recipient_is_unique_to_the_run():
    inner = _send_block()["block"]
    facts = [task["ansible.builtin.set_fact"] for task in inner if "ansible.builtin.set_fact" in task]
    marker_at = next(i for i, f in enumerate(facts) if "_o11y_mail_marker" in f)
    recipient_at = next(i for i, f in enumerate(facts) if "_o11y_mail_recipient" in f)
    assert "now(" in facts[marker_at]["_o11y_mail_marker"]
    assert "random" in facts[marker_at]["_o11y_mail_marker"]
    assert recipient_at > marker_at
    assert facts[recipient_at]["_o11y_mail_recipient"].startswith("{{ _o11y_mail_marker }}@")


def test_every_task_that_reads_live_contact_points_is_no_log_and_the_asserts_read_only_derived_lists():
    for task in _verify_block():
        dump = yaml.safe_dump(task)
        if "_active_contacts" in dump:
            assert task.get("no_log") is True, task.get("name")
        if "ansible.builtin.assert" in task:
            assert "_active_contacts" not in dump, task.get("name")


def test_contact_file_slurp_is_visible_and_reads_the_rendered_path():
    slurp = next(task for task in _verify_block()
                 if "ansible.builtin.slurp" in task
                 and task["ansible.builtin.slurp"]["src"].endswith("/alerting/contact.yml"))
    assert slurp["ansible.builtin.slurp"]["src"] == "{{ _deploy_dir }}/config/grafana/provisioning/alerting/contact.yml"
    assert "no_log" not in slurp


def test_email_gate_reads_the_canary_flag_first_in_the_contact_template():
    # Whitespace is normalised: the gate spans lines in the template.
    text = " ".join(CONTACT.read_text(encoding="utf-8").split())
    assert ("{% set _email_on = (not (o11y_canary_preserve_env | default(false) | bool)) and _discord_on and "
            "((smtp_host | default('', true) | string) | length > 0) and "
            "((o11y_alert_email | default('', true) | string | trim) | length > 0) %}") in text


def test_env_gate_is_the_mail_on_expression_and_the_starttls_flag_is_read_with_bool():
    text = ENV.read_text(encoding="utf-8")
    assert "{% if " + MAIL_ON + " %}" in text
    assert "{{ 'MandatoryStartTLS' if (smtp_starttls | default(true) | bool) else 'NoStartTLS' }}" in text


# ── the verify tasks, run against stub live contact points ─────────────────────

VERIFY_TASKS = [
    "Derive the rendered and deleted contact point uids from the rendered file",
    "Derive the live contact point uids without displaying their settings",
    "Require the rendered file to render or delete each o11y contact point exactly once",
    "Require each rendered o11y contact point to be live exactly once",
    "Require each deleted o11y contact point to be live nowhere",
]
RENDER_ONCE = "is not live in Grafana exactly once."
DELETED_LIVE = "is still live in Grafana."
FILE_ONCE = "must render or delete each of o11y_ops_discord and o11y_ops_email exactly once."


def _verify_host_vars(rendered, deleted, live):
    doc = {}
    if rendered:
        doc["contactPoints"] = [{"orgId": 1, "name": "agent-cloud-ops", "receivers": [
            {"uid": uid, "type": "email" if uid == EMAIL else "discord"} for uid in rendered]}]
    if deleted:
        doc["deleteContactPoints"] = [{"orgId": 1, "uid": uid} for uid in deleted]
    return {"_provisioned_contact_file": {"content": base64.b64encode(yaml.safe_dump(doc).encode()).decode()},
        "_active_contacts": {"stdout": json.dumps([{"uid": uid, "name": uid} for uid in live])}}


VERIFY_CASES = [
    ("both rendered and both live", [DISCORD, EMAIL], [], [DISCORD, EMAIL], None),
    ("email deleted and not live", [DISCORD], [EMAIL], [DISCORD], None),
    ("email rendered and missing live", [DISCORD, EMAIL], [], [DISCORD],
     f"Rendered o11y contact point {EMAIL} {RENDER_ONCE}"),
    ("email rendered and live twice", [DISCORD, EMAIL], [], [DISCORD, EMAIL, EMAIL],
     f"Rendered o11y contact point {EMAIL} {RENDER_ONCE}"),
    ("discord rendered and not live", [DISCORD], [EMAIL], [], f"Rendered o11y contact point {DISCORD} {RENDER_ONCE}"),
    ("email deleted but still live", [DISCORD], [EMAIL], [DISCORD, EMAIL],
     f"Deleted o11y contact point {EMAIL} {DELETED_LIVE}"),
    ("near miss o11y_ops_email2 does not count as email", [DISCORD, EMAIL], [], [DISCORD, "o11y_ops_email2"],
     f"Rendered o11y contact point {EMAIL} {RENDER_ONCE}"),
    ("near miss o11y_ops_email2 live does not block a delete", [DISCORD], [EMAIL], [DISCORD, "o11y_ops_email2"], None),
    ("near miss o11y_ops_emai live does not block a delete", [DISCORD], [EMAIL], [DISCORD, "o11y_ops_emai"], None),
    ("file: email absent from both lists", [DISCORD], [], [DISCORD], FILE_ONCE),
    ("file: email present in both lists", [DISCORD, EMAIL], [EMAIL], [DISCORD, EMAIL], FILE_ONCE),
]


@pytest.fixture(scope="module")
def verify_runs(tmp_path_factory):
    """Every verify case in one ansible run, one inventory host per case, so a failing case drops only its own host:
    {case name: (failed task count, its output lines)}."""
    tmp = tmp_path_factory.mktemp("smtp-verify")
    hosts = [f"case{index}" for index in range(len(VERIFY_CASES))]
    inventory = tmp / "inventory.yml"
    inventory.write_text(yaml.safe_dump({"all": {"hosts": {
        host: _verify_host_vars(rendered, deleted, live)
        for host, (_, rendered, deleted, live, _) in zip(hosts, VERIFY_CASES, strict=True)}}}), encoding="utf-8")
    tasks = {task["name"]: task for task in _verify_block()}
    _, output = _run_plays(tmp, [_play({}, [tasks[name] for name in VERIFY_TASKS], hosts="all")], inventory=inventory)
    results = {}
    for host, (name, *_) in zip(hosts, VERIFY_CASES, strict=True):
        recap = re.search(rf"^{host}\s+:.*\bfailed=(\d+)", output, re.M)
        assert recap, output
        results[name] = (int(recap.group(1)), [line for line in output.splitlines() if f"[{host}]" in line])
    return results


@needs_ansible
@pytest.mark.parametrize("name,failure", [(case[0], case[4]) for case in VERIFY_CASES],
                         ids=[case[0] for case in VERIFY_CASES])
def test_verify_passes_for_the_live_set_the_file_names_and_fails_for_the_rest(verify_runs, name, failure):
    failed, lines = verify_runs[name]
    if failure is None:
        assert failed == 0, lines
    else:
        assert failed > 0, name
        assert any(failure in line for line in lines), lines


COMMAND_KEYS = ("ansible.builtin.command", "ansible.builtin.shell", "command", "shell")


def _env_printing_inspects(plays):
    """Names of the visible tasks whose inspect prints the container environment, .env secrets included: an inspect
    with no format flag, or a format that selects Config.Env or the whole Config object, which holds Env."""
    found = []
    for task in playbook_yaml.tasks(plays):
        for key in COMMAND_KEYS:
            command = task.get(key)
            if isinstance(command, str):
                command = {"cmd": command}
            if not command:
                continue
            argv = command.get("argv") or command.get("cmd", "").split()
            text = " ".join(map(str, argv))
            formatted = any(arg in ("--format", "-f") or str(arg).startswith("--format=") for arg in argv)
            prints_env = "Config.Env" in text or re.search(r"\.Config\b(?!\.)", text)
            if "inspect" in argv and (not formatted or prints_env) and not task.get("no_log"):
                found.append(task.get("name"))
    return found


def test_no_visible_container_inspect_in_the_deploy_prints_the_container_environment():
    plays = playbook_yaml.load(DEPLOY)
    assert _env_printing_inspects(plays) == []
    dry = next(task for task in playbook_yaml.tasks(plays)
               if task.get("name") == "Dry run: does o11y-grafana exist yet?")
    assert "{{ '{{' }}.Id{{ '}}' }}" in dry["ansible.builtin.command"]["argv"]
    # Near misses: a bare inspect in a block, a shell one, and ones whose format selects Config.Env or the whole
    # Config object are found; a no_log one, an id-only format and a single Config field are not.
    def inspect(name, fmt):
        return {"name": name, "ansible.builtin.command": {"argv": ["podman", "inspect", "-f", fmt, "x"]}}
    bare = {"name": "bare", "ansible.builtin.command": {"argv": ["podman", "inspect", "o11y-grafana"]}}
    shell = {"name": "shell", "shell": "env=$(podman inspect o11y-grafana)"}
    found = [bare, shell, inspect("env", "{{.Config.Env}}"), inspect("config", "{{.Config}}"),
             inspect("config-json", "{{json .Config}}")]
    assert _env_printing_inspects([{"tasks": [{"block": [found[0]]}, *found[1:]]}]) == [
        "bare", "shell", "env", "config", "config-json"]
    assert _env_printing_inspects([{"tasks": [{**bare, "no_log": True}, inspect("id", "{{.Id}}"),
                                              inspect("image", "{{.Config.Image}}")]}]) == []
