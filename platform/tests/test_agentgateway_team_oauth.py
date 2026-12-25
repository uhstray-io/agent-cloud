"""Offline contract checks for the inventory-gated team-inference OAuth client."""

import copy
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import forgeries
import harness_sandbox
import pytest
import yaml
from agw_local_podman import local_podman
from ansible_python import needs_ansible
from jinja2 import Environment, StrictUndefined

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "platform/services/authentik/deployment/templates/inference-oauth.yaml.j2"
DEPLOY = REPO / "platform/playbooks/deploy-authentik.yml"
CATALOG = REPO / "platform/services/authentik/deployment/app-catalog.yml"
IMAGE = "ghcr.io/goauthentik/server:2024.12.3"
POSTGRES_IMAGE = "docker.io/library/postgres:16-alpine"
VALKEY_IMAGE = "docker.io/valkey/valkey:8-alpine"
CALLBACK = "http://127.0.0.1:43127/callback"
CLIENT_ID = "agentgateway-inference"
APPLICATION_READBACK_PATH = "/api/v3/core/applications/?slug=inference&superuser_full_list=true&page_size=50"
APPLICATION_PK = "123e4567-e89b-42d3-a456-426614174000"
PROVIDER_PK = 101
PLAYBOOKS = REPO / "platform/playbooks"
DEPLOYMENT = REPO / "platform/services/authentik/deployment"

pytestmark = needs_ansible


class BlueprintLoader(yaml.SafeLoader):
    """Load Authentik's tagged references as values for structural assertions."""


def _tag_value(loader, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


for _tag in ("!Find", "!KeyOf", "!Env", "!Context", "!Condition"):
    BlueprintLoader.add_constructor(_tag, _tag_value)


@pytest.fixture
def rendered_blueprint():
    template = Environment(undefined=StrictUndefined).from_string(TEMPLATE.read_text())
    rendered = template.render(
        _inference_oauth_state="present",
        _inference_oauth_usernames=["offline-inference-proof"],
    )
    return rendered, yaml.load(rendered, Loader=BlueprintLoader)


def _entries(document):
    return {entry.get("id"): entry for entry in document["entries"] if entry.get("id")}


def test_template_renders_a_public_client_with_a_fixed_redirect(rendered_blueprint):
    rendered, document = rendered_blueprint
    entries = _entries(document)
    provider = entries["provider-inference"]
    attrs = provider["attrs"]

    assert document["version"] == 1
    assert provider["model"] == "authentik_providers_oauth2.oauth2provider"
    assert attrs["client_type"] == "public"
    assert attrs["client_id"] == CLIENT_ID
    assert "client_secret" not in attrs
    assert attrs["redirect_uris"] == [{"matching_mode": "strict", "url": CALLBACK}]
    assert attrs["authorization_flow"] == "inference-authorization"
    assert attrs["sub_mode"] == "user_uuid"
    assert attrs["issuer_mode"] == "per_provider"
    assert attrs["signing_key"] == [
        "authentik_crypto.certificatekeypair",
        ["name", "authentik Self-signed Certificate"],
    ]
    assert "!Env" not in rendered


def test_s256_policy_is_narrowly_bound_and_fails_closed(rendered_blueprint):
    _, document = rendered_blueprint
    entries = _entries(document)
    policy = entries["inference-require-s256"]
    bindings = [e for e in document["entries"] if e["model"] == "authentik_policies.policybinding"]

    assert policy["model"] == "authentik_policies_expression.expressionpolicy"
    expression = policy["attrs"]["expression"]
    assert "params.response_type" in expression
    assert "request.context.get('oauth_response_type')" in expression
    assert "method == 'S256'" in expression
    assert "bool(challenge)" in expression
    s256_bindings = [b for b in bindings if b["identifiers"]["policy"] == "inference-require-s256"]
    assert len(s256_bindings) == 2
    assert {b["identifiers"]["target"] for b in s256_bindings} == {
        "inference-authorization",
        "inference-app",
    }
    app_binding = next(b for b in s256_bindings if b["identifiers"]["target"] == "inference-app")
    assert app_binding["attrs"]["failure_result"] is False

    authorization = next(e for e in document["entries"] if e.get("id") == "inference-authorized-users")
    assert authorization["model"] == "authentik_policies_expression.expressionpolicy"
    assert 'allowed_usernames = ["offline-inference-proof"]' in authorization["attrs"]["expression"]
    assert "request.user.is_active" in authorization["attrs"]["expression"]
    user_binding = next(b for b in bindings if b["identifiers"]["policy"] == "inference-authorized-users")
    assert user_binding["identifiers"]["target"] == "inference-app"
    assert user_binding["attrs"]["failure_result"] is False


def test_provider_uses_only_explicit_inference_and_refresh_scopes(rendered_blueprint):
    _, document = rendered_blueprint
    entries = _entries(document)
    provider = entries["provider-inference"]["attrs"]
    scope = entries["inference-scope"]

    assert scope["model"] == "authentik_providers_oauth2.scopemapping"
    assert scope["identifiers"]["name"] == "agentgateway-inference-scope"
    assert scope["attrs"]["scope_name"] == "inference"
    assert scope["attrs"]["expression"].strip() == 'return {"scope": "inference"}'
    assert provider["include_claims_in_id_token"] is True
    assert provider["property_mappings"] == [
        [
            "authentik_providers_oauth2.scopemapping",
            ["managed", "goauthentik.io/providers/oauth2/scope-openid"],
        ],
        [
            "authentik_providers_oauth2.scopemapping",
            ["managed", "goauthentik.io/providers/oauth2/scope-offline_access"],
        ],
        "inference-scope",
    ]
    assert entries["inference-app"]["attrs"]["policy_engine_mode"] == "all"


def test_template_is_placed_only_by_the_inventory_opt_in():
    rendered_path = "inference-oauth.yaml.j2"
    catalog = yaml.safe_load(CATALOG.read_text())["authentik_app_catalog"]
    assert all(entry["file"] != rendered_path for entry in catalog.values())
    assert "inference" not in catalog


def _phase_one_tasks():
    plays = yaml.safe_load(DEPLOY.read_text())
    return next(play["tasks"] for play in plays if play.get("name") == "Phase 1: Place repo + manage authentik secrets")


def _task_slice(first, last):
    tasks = _phase_one_tasks()
    names = [task.get("name", "") for task in tasks]
    return tasks[names.index(first): names.index(last) + 1]


def _ansible(tmp_path, play, extra=None, inventory=None, *, check=False, pilot=False,
             pilot_sha="fixture", dirty_controller=False):
    controller = tmp_path / "controller" if pilot else tmp_path
    playbooks = controller / "platform" / "playbooks" if pilot else controller / "playbooks"
    playbooks.mkdir(parents=True, exist_ok=True)
    for link, target in (("vars", PLAYBOOKS / "vars"), ("tasks", PLAYBOOKS / "tasks")):
        if not (playbooks / link).exists():
            (playbooks / link).symlink_to(target)
    services_link = controller / "platform" / "services" if pilot else controller / "services"
    services_link.parent.mkdir(parents=True, exist_ok=True)
    if not services_link.exists():
        services_link.symlink_to(REPO / "platform/services")
    play_path = playbooks / "play.yml"
    play_path.write_text(yaml.safe_dump([play]))
    if pilot:
        git_env = {key: value for key, value in harness_sandbox.env_for(tmp_path).items()
                   if not key.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", str(controller)], check=True, env=git_env)
        subprocess.run(["git", "-C", str(controller), "add", "-A"], check=True, env=git_env)
        subprocess.run(["git", "-C", str(controller), "-c", "core.hooksPath=/dev/null", "-c",
                        "commit.gpgsign=false", "-c", "user.name=fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "-qm", "fixture"],
                       check=True, env=git_env)
        extra = {**(extra or {}), "service_branch": "dev"}
        if pilot_sha != "omit":
            extra["expected_repository_sha"] = (
                subprocess.check_output(["git", "-C", str(controller), "rev-parse", "HEAD"],
                                        text=True, env=git_env).strip()
                if pilot_sha == "fixture" else pilot_sha)
        if dirty_controller:
            (controller / "uncommitted").write_text("dirty\n")
    inventory_path = tmp_path / "inventory.yml"
    group = "authentik_svc" if pilot else "all"
    inventory_path.write_text(yaml.safe_dump({group: {"hosts": {"localhost": {}}, "vars": inventory or {}}}))
    env = harness_sandbox.env_for(tmp_path)
    env = {key: value for key, value in env.items() if not key.startswith("GIT_")}
    env["ANSIBLE_FILTER_PLUGINS"] = str(PLAYBOOKS / "filter_plugins")
    if pilot:
        env["ANSIBLE_SHOW_CUSTOM_STATS"] = "true"
    command = ["ansible-playbook", "-i", str(inventory_path), str(play_path)]
    if extra:
        command.extend(("-e", json.dumps(extra)))
    if check:
        command.append("--check")
    return harness_sandbox.run(command, tmp_path, cwd=tmp_path, env=env)


@pytest.mark.parametrize("case", ["omitted", "malformed", "different", "inventory", "dirty"])
def test_pilot_selector_refuses_an_unreviewed_controller(tmp_path, case):
    tasks = _task_slice("Validate the inference subject survey value", "Select the single declared inference pilot")
    play = {"hosts": "localhost", "connection": "local", "gather_facts": False,
            "vars": {"_inference_oauth_state": "present", "_inference_oauth_usernames": ["pilot"]},
            "tasks": tasks}
    inventory = {"platform_admins": [{"username": "pilot", "email": "pilot@example.invalid"}]}
    extra = {"authentik_inference_subject_check": "true"}
    kwargs = {}
    if case == "omitted":
        kwargs["pilot_sha"] = "omit"
    elif case == "malformed":
        kwargs["pilot_sha"] = "A" * 40
    elif case == "different":
        kwargs["pilot_sha"] = "0" * 40
    elif case == "inventory":
        kwargs["pilot_sha"] = "omit"
        inventory["expected_repository_sha"] = "a" * 40
    elif case == "dirty":
        kwargs["dirty_controller"] = True
    done = _ansible(tmp_path, play, extra=extra, inventory=inventory, check=True, pilot=True, **kwargs)
    assert done.returncode != 0, done.stdout + done.stderr
    assert "Read the reviewed controller checkout revision" not in done.stdout or case in ("different", "dirty")


def _oauth_guard(tmp_path, declaration=None, *, include_declaration=True, recovery_record=None, check=False):
    tasks = _task_slice(
        "Read the username declarations out of env.j2",
        "Refuse to silently unmanage inference OAuth",
    )
    facts = tmp_path / "facts.json"
    tasks.append({
        "ansible.builtin.copy": {
            "dest": str(facts),
            "content": "{{ {'state': _inference_oauth_state, 'usernames': _inference_oauth_usernames} | to_json }}",
        }
    })
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars_files": [
            str(PLAYBOOKS / "vars/platform-admins.yml"),
            str(PLAYBOOKS / "vars/secret-declarations/authentik.yml"),
        ],
        "vars": {"_deploy_dir": str(tmp_path / "deploy")},
        "tasks": tasks,
    }
    inventory = {"andrew_username": "offline-inference-personal"}
    if include_declaration:
        inventory["authentik_inference_oauth"] = declaration
    if recovery_record is not None:
        inventory["authentik_inference_oauth_recovery_record"] = recovery_record
    done = _ansible(tmp_path, play, inventory=inventory, check=check)
    return done, (yaml.safe_load(facts.read_text()) if facts.exists() else None)


def test_omitted_inventory_is_an_unmanaged_noop(tmp_path):
    done, facts = _oauth_guard(tmp_path, include_declaration=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert facts == {"state": "unmanaged", "usernames": []}


def test_valid_opt_in_accepts_an_exact_declared_active_human(tmp_path):
    done, facts = _oauth_guard(
        tmp_path,
        {"state": "present", "usernames": ["offline-inference-personal"]},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert facts == {"state": "present", "usernames": ["offline-inference-personal"]}


def test_valid_retirement_requires_explicit_primary_key_identifiers(tmp_path):
    done, facts = _oauth_guard(
        tmp_path,
        {"state": "absent", "application_pk": APPLICATION_PK, "provider_pk": PROVIDER_PK},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert facts == {"state": "absent", "usernames": []}


@pytest.mark.parametrize(
    ("declaration", "record"),
    [
        (None, "inference-record:synthetic-record"),
        ({"state": "present", "usernames": ["offline-inference-personal"]}, "bad-record"),
        ({"state": "absent", "application_pk": APPLICATION_PK, "provider_pk": PROVIDER_PK},
         "inference-record:synthetic-record"),
    ],
    ids=["omitted-enrollment", "malformed-record", "wrong-state"],
)
def test_recovery_record_is_refused_when_malformed_or_enrollment_is_not_present(tmp_path, declaration, record):
    done, facts = _oauth_guard(
        tmp_path, declaration, include_declaration=declaration is not None,
        recovery_record=record,
    )

    assert done.returncode != 0, done.stdout
    assert "malformed or misplaced inference OAuth recovery records" in done.stdout
    assert facts is None


def test_exact_reviewed_record_can_be_revalidated_in_check_mode(tmp_path):
    done, facts = _oauth_guard(
        tmp_path,
        {"state": "present", "usernames": ["offline-inference-personal"]},
        recovery_record="inference-record:synthetic-reviewed-record",
        check=True,
    )

    assert done.returncode == 0, done.stdout + done.stderr


def test_recovery_record_is_inventory_only(tmp_path):
    tasks = _task_slice(
        "Refuse command-line Authentik inference OAuth enrollment",
        "Refuse command-line Authentik inference OAuth enrollment",
    )
    marker = tmp_path / "after-preflight"
    tasks.append({"ansible.builtin.copy": {"dest": str(marker), "content": "unexpected"}})
    play = {"hosts": "localhost", "connection": "local", "gather_facts": False, "tasks": tasks}
    done = _ansible(tmp_path, play, extra={"authentik_inference_oauth_recovery_record": "inference-record:synthetic"})

    assert done.returncode != 0, done.stdout
    assert "inventory-only" in done.stdout
    assert not marker.exists()


@pytest.mark.parametrize(
    "declaration",
    [
        [],
        {"state": "enabled", "usernames": ["developer"]},
        {"state": "present", "usernames": []},
        {"state": "present", "usernames": [""]},
        {"state": "present", "usernames": ["developer", "developer"]},
        {"state": "present", "usernames": ["not-declared"]},
        {"state": "present", "usernames": ["svc-automation"]},
        {"state": "present", "usernames": ["developer' or True #"]},
        {"state": "absent", "usernames": []},
        {"state": "present", "usernames": ["developer"], "extra": True},
        {"state": "absent", "application_pk": True, "provider_pk": PROVIDER_PK},
        {"state": "absent", "application_pk": APPLICATION_PK, "provider_pk": True},
        {"state": "absent", "application_pk": "not-a-uuid", "provider_pk": PROVIDER_PK},
        {"state": "absent", "application_pk": APPLICATION_PK + "\n", "provider_pk": PROVIDER_PK},
    ],
    ids=[
        "non-mapping", "unknown-state", "empty-list", "empty-name", "duplicate-name",
        "unknown-user", "service-account", "unsafe-name", "absent-extra-field", "unknown-field",
        "boolean-application-id", "boolean-provider-id", "malformed-application-id",
        "newline-application-id",
    ],
)
def test_invalid_enrollment_is_refused_before_any_following_write(tmp_path, declaration):
    done, facts = _oauth_guard(tmp_path, declaration)
    assert done.returncode != 0, done.stdout
    assert "malformed or unauthorized inference OAuth enrollment" in done.stdout
    assert facts is None


@pytest.mark.parametrize(
    "forge",
    forgeries.templated_forgeries(
        "authentik_inference_oauth",
        {"state": "absent"},
        {"state": "present", "usernames": ["developer"]},
    ),
)
def test_inventory_declaration_is_refused_as_a_command_line_extra_var(tmp_path, forge):
    tasks = _task_slice(
        "Refuse command-line Authentik inference OAuth enrollment",
        "Refuse command-line Authentik inference OAuth enrollment",
    )
    marker = tmp_path / "after-preflight"
    tasks.append({"ansible.builtin.copy": {"dest": str(marker), "content": "unexpected"}})
    play = {"hosts": "localhost", "connection": "local", "gather_facts": False, "tasks": tasks}
    done = _ansible(tmp_path, play, json.loads(forge(tmp_path)))
    assert done.returncode != 0, done.stdout
    assert "inventory-only" in done.stdout
    assert not marker.exists()


def _assembly(tmp_path, state, usernames=(), *, application_pk=APPLICATION_PK, provider_pk=PROVIDER_PK):
    (tmp_path / "deploy").mkdir(exist_ok=True)
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars_files": [str(PLAYBOOKS / "vars/platform-admins.yml")],
        "vars": {
            "_deploy_dir": str(tmp_path / "deploy"),
            "_authentik_tpls": str(DEPLOYMENT),
            "_shared_blueprints": ["platform-groups.yaml"],
            "_enabled_apps": [],
            "authentik_app_catalog": {},
            "_retired_blueprints": [],
            "_platform_retired_accounts": [],
            "_inference_oauth_state": state,
            "_inference_oauth_usernames": list(usernames),
            "_inference_oauth_application_pk": application_pk,
            "_inference_oauth_provider_pk": provider_pk,
        },
        "tasks": _task_slice(
            "Ensure the active-blueprints dir exists",
            "Render platform-retired from the retired-account list",
        ),
    }
    return _ansible(tmp_path, play)


def test_opt_in_placement_is_idempotent_and_retirement_is_explicit(tmp_path):
    assert _assembly(tmp_path, "unmanaged").returncode == 0
    path = tmp_path / "deploy/blueprints-active/inference-oauth.yaml"
    assert not path.exists()

    present = _assembly(tmp_path, "present", ["developer"])
    assert present.returncode == 0, present.stdout + present.stderr
    document = yaml.load(path.read_text(), Loader=BlueprintLoader)
    assert any(entry.get("id") == "inference-app" for entry in document["entries"])
    repeated = _assembly(tmp_path, "present", ["developer"])
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert re.search(r"changed=0\b", repeated.stdout), repeated.stdout

    retired = _assembly(tmp_path, "absent")
    assert retired.returncode == 0, retired.stdout + retired.stderr
    retired_entries = yaml.load(path.read_text(), Loader=BlueprintLoader)["entries"]
    assert retired_entries == [
        {
            "model": "authentik_core.application",
            "state": "absent",
            "conditions": [[
                "authentik_core.application",
                ["pk", APPLICATION_PK],
                ["slug", "inference"],
                ["provider", PROVIDER_PK],
                ["backchannel_providers__isnull", True],
            ]],
            "identifiers": {"pk": APPLICATION_PK},
        },
        {
            "model": "authentik_providers_oauth2.oauth2provider",
            "state": "absent",
            "conditions": [["NOR", ["authentik_core.application", ["pk", APPLICATION_PK]]], [
                "authentik_providers_oauth2.oauth2provider",
                ["pk", PROVIDER_PK],
                ["name", "agentgateway-inference"],
                ["client_id", "agentgateway-inference"],
                ["application__isnull", True],
            ]],
            "identifiers": {"pk": PROVIDER_PK},
        },
    ]
    repeated = _assembly(tmp_path, "absent")
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert re.search(r"changed=0\b", repeated.stdout), repeated.stdout

    forgotten, _ = _oauth_guard(tmp_path, include_declaration=False)
    assert forgotten.returncode != 0, forgotten.stdout
    assert "previously managed" in forgotten.stdout


def _render_verify(tmp_path, state=None, *, check=False, recovery_discovery=False, recovery_record=None, pilot=False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    vars = {
        "_shared_blueprints": ["platform-groups.yaml"],
        "_enabled_apps": [],
        "authentik_app_catalog": {},
        "_inference_oauth_state": state,
        "_inference_oauth_usernames": ["developer"] if state == "present" else [],
        "_inference_oauth_recovery_discovery": recovery_discovery,
        "_active_usernames": ["developer"],
        "_retired_usernames": [],
        "_retired_blueprints": [],
    }
    if pilot:
        vars.update(authentik_inference_subject_check="true", _enabled_apps=["console"],
                    authentik_app_catalog={"console": {"file": "console-oidc.yaml"}})
    if recovery_record is not None:
        vars["authentik_inference_oauth_recovery_record"] = recovery_record
    destination = tmp_path / "verify-users.py"
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars": vars,
        "tasks": [{
            "name": "Render verifier",
            "ansible.builtin.template": {
                "src": str(DEPLOYMENT / "templates/verify-users.py.j2"),
                "dest": str(destination),
                "mode": "0644",
            },
            "check_mode": False,
        }],
    }
    done = _ansible(tmp_path, play, check=check)
    assert done.returncode == 0, done.stdout + done.stderr
    return destination.read_text()


def _render_preflight(
    state, *, application_pk="", provider_pk=0, source_file_exists=False,
    recovery_discovery=False, recovery_record="", check_mode=False, pilot=None,
):
    task = next(
        task for task in _phase_one_tasks()
        if task.get("name") == "Preflight managed inference OAuth ownership and collisions"
    )
    source = task["ansible.builtin.command"]["stdin"]
    env = Environment(undefined=StrictUndefined)
    env.filters["to_json"] = json.dumps
    return env.from_string(source).render(
        _inference_oauth_state=state,
        _inference_oauth_application_pk=application_pk,
        _inference_oauth_provider_pk=provider_pk,
        _inference_oauth_previous_file={"stat": {"exists": source_file_exists}},
        _inference_oauth_recovery_discovery=recovery_discovery,
        _inference_oauth_recovery_record=recovery_record,
        _inference_oauth_record={"stat": {"exists": False}},
        _inference_oauth_pending={"stat": {"exists": False}},
        _inference_oauth_proposed_hash="", ansible_check_mode=check_mode, _inference_pilot=pilot,
    )


def test_managed_preflight_is_bounded_read_only_and_precedes_placement():
    tasks = _phase_one_tasks()
    preflight = next(
        task for task in tasks
        if task.get("name") == "Preflight managed inference OAuth ownership and collisions"
    )
    names = [task.get("name") for task in tasks]

    assert preflight["ansible.builtin.command"]["argv"][0] == "{{ container_engine | default('podman') }}"
    assert preflight["check_mode"] is False
    assert preflight["changed_when"] is False
    assert preflight["timeout"] == 45
    assert names.index(preflight["name"]) < names.index("Place the monorepo + ensure podman/compose")
    compile(_render_preflight("present"), "authentik-preflight.py", "exec")
    compile(_render_preflight("absent", application_pk=APPLICATION_PK, provider_pk=PROVIDER_PK),
            "authentik-retirement-preflight.py", "exec")


def test_recovery_discovery_is_gated_by_absent_receipts_and_successful_readback():
    tasks = _phase_one_tasks()
    names = [task.get("name") for task in tasks]
    discovery = tasks[names.index("Select the narrow read-only inference OAuth recovery discovery path")]
    probe = tasks[names.index("Preflight managed inference OAuth ownership and collisions")]
    assert names.index("Read the inference OAuth last-applied record checksum") < names.index(discovery["name"])
    assert names.index("Read the inference OAuth pending transition checksum") < names.index(discovery["name"])
    assert names.index(discovery["name"]) < names.index(probe["name"])
    discovery_predicate = discovery["ansible.builtin.set_fact"]["_inference_oauth_recovery_discovery"]
    assert "not (_inference_oauth_record.stat.exists | default(false))" in discovery_predicate
    assert "not (_inference_oauth_pending.stat.exists | default(false))" in discovery_predicate

    all_tasks = [task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])]
    assert not any(task.get("name") == "Report the verified read-only inference OAuth recovery candidate"
                   for task in all_tasks)
    assert "print(\"inference-recovery-candidate:\" + record)" in probe["ansible.builtin.command"]["stdin"]
    assert 'flow.designation == expected_flow_designation' in probe["ansible.builtin.command"]["stdin"]
    assert 'flow.authentication == expected_flow_authentication' in probe["ansible.builtin.command"]["stdin"]
    assert "CONFIRM = True" not in _render_preflight("present", check_mode=True)
    result = next(task for task in all_tasks if task.get("name") == "Record the step result")
    evidence = result["vars"]["step_result_evidence"]
    failed_result = next(task for task in all_tasks
                         if task.get("name") == "Record the step result (verify failed)")
    assert "inference_oauth_recovery_candidate" not in str(
        failed_result["vars"]["step_result_evidence"]
    )
    assert isinstance(evidence, dict)
    assert set(evidence) == {
        "blueprint_status", "redirect_verified", "inference_oauth_recovery_candidate"
    }
    candidate = evidence["inference_oauth_recovery_candidate"]
    assert isinstance(candidate, str)
    assert "else omit" in candidate
    assert "ansible_check_mode | bool" in candidate
    assert "ansible_play_hosts_all | length == 1" in candidate
    assert "_inference_oauth_recovery_discovery" in candidate
    assert "_users_verify.rc | default(1) == 0" in candidate
    assert "_oidc_redirect_verified | default('not-checked') != 'not-checked'" in candidate
    probe_source = probe["ansible.builtin.command"]["stdin"]
    binding_guard = probe_source.index("if any(row.policy_id is None for row in bindings + flow_bindings):")
    assert binding_guard < probe_source.index("row.policy.name", binding_guard)


def test_reviewed_confirmation_rechecks_and_verifies_the_private_receipt():
    confirm = next(
        task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
        if task.get("name") == "Confirm the applied inference OAuth objects and record their identities"
    )
    block = confirm["block"]
    names = [task.get("name") for task in block]
    probe_index = names.index("Check the successfully applied inference OAuth identifiers")
    receipt_check = block[names.index("Refuse inference OAuth recovery if a receipt or pending transition appeared")]
    save = block[names.index("Save the verified inference OAuth record outside the watched directory")]
    publish = block[names.index("Publish the reviewed inference OAuth receipt without replacement")]
    saved_stat = block[names.index("Read back the saved inference OAuth recovery receipt checksum")]
    saved_assert = block[names.index("Require the saved inference OAuth recovery receipt to match confirmation")]

    assert names.index("Recheck inference OAuth recovery receipt before confirmation") < probe_index
    assert names.index("Recheck inference OAuth pending transition before confirmation") < probe_index
    assert len(receipt_check["ansible.builtin.assert"]["that"]) == 2
    assert "authentik_inference_oauth_recovery_record is not defined" in save["when"]
    assert publish["ansible.builtin.command"]["argv"][:2] == ["python3", "-c"]
    assert len(publish["ansible.builtin.command"]["argv"]) == 4
    assert "tempfile.NamedTemporaryFile" in publish["ansible.builtin.command"]["argv"][2]
    assert "dir=directory" in publish["ansible.builtin.command"]["argv"][2]
    assert "delete=True" in publish["ansible.builtin.command"]["argv"][2]
    assert "os.fchmod(temporary.fileno(), 0o600)" in publish["ansible.builtin.command"]["argv"][2]
    assert "os.fsync(temporary.fileno())" in publish["ansible.builtin.command"]["argv"][2]
    assert "os.link(temporary.name, destination)" in publish["ansible.builtin.command"]["argv"][2]
    assert publish["ansible.builtin.command"]["stdin_add_newline"] is False
    assert publish["ansible.builtin.command"]["argv"][3] == (
        "{{ _deploy_dir }}/.inference-oauth.last-applied"
    )
    assert "inference-record:" not in " ".join(publish["ansible.builtin.command"]["argv"])
    assert saved_stat["ansible.builtin.stat"]["checksum_algorithm"] == "sha512"
    readback_checks = saved_assert["ansible.builtin.assert"]["that"]
    assert "_inference_oauth_recovery_saved_record.stat.isreg" in readback_checks
    assert "_inference_oauth_recovery_saved_record.stat.mode == '0600'" in readback_checks
    assert any("stat.checksum ==" in check for check in readback_checks)
    assert confirm["vars"]["_deploy_dir"] == "{{ _monorepo_dir }}/{{ monorepo_deploy_path }}"


def test_confirmation_retires_only_the_unchanged_matching_pending_transition():
    tasks = _phase_one_tasks()
    names = [task.get("name") for task in tasks]
    staged = names.index("Stage the expected outcome for an already owned inference OAuth change")
    observed = tasks[names.index("Observe the pending inference OAuth transition after staging")]
    assert staged < names.index(observed["name"])
    assert observed["ansible.builtin.stat"]["checksum_algorithm"] == "sha512"

    confirm = next(
        task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
        if task.get("name") == "Confirm the applied inference OAuth objects and record their identities"
    )
    block = confirm["block"]
    names = [task.get("name") for task in block]
    retire = block[names.index("Retire only the exactly confirmed inference OAuth transition")]
    assert names.index("Require the saved inference OAuth recovery receipt to match confirmation") < names.index(
        retire["name"]
    )
    assert "authentik_inference_oauth_recovery_record is not defined" in retire["when"]
    assert retire["ansible.builtin.command"]["expand_argument_vars"] is False
    assert retire["changed_when"] == "_inference_oauth_transition_retirement.stdout == 'retired'"


@pytest.mark.parametrize(
    "case",
    [
        "valid", "malformed", "unrelated", "unsafe_mode", "changed_checksum",
        "receipt_mismatch", "missing_receipt", "symlink", "rollback", "rollback_mismatch",
    ],
)
def test_transition_removal_checks_synthetic_file_evidence(tmp_path, case):
    task = next(
        task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
        if task.get("name") == "Confirm the applied inference OAuth objects and record their identities"
        for task in task["block"]
        if task.get("name") == "Retire only the exactly confirmed inference OAuth transition"
    )
    code = task["ansible.builtin.command"]["argv"][2]
    marker = tmp_path / ".inference-oauth.pending"
    receipt = tmp_path / ".inference-oauth.last-applied"
    confirmed = b"inference-record:synthetic-confirmed"
    prior = b"a" * 128
    pending = b"inference-pending:" + prior + b":" + confirmed
    marker.write_bytes(pending)
    receipt.write_bytes(confirmed)
    marker.chmod(0o600)
    receipt.chmod(0o600)
    expected = hashlib.sha512(pending).hexdigest()
    if case == "malformed":
        marker.write_bytes(b"inference-pending:malformed:" + confirmed)
        expected = hashlib.sha512(marker.read_bytes()).hexdigest()
    elif case == "unrelated":
        marker.write_bytes(b"inference-pending:" + prior + b":inference-record:other")
        expected = hashlib.sha512(marker.read_bytes()).hexdigest()
    elif case == "unsafe_mode":
        marker.chmod(0o640)
    elif case == "changed_checksum":
        marker.write_bytes(b"inference-pending:" + b"b" * 128 + b":" + confirmed)
    elif case == "symlink":
        marker.unlink()
        target = tmp_path / "target"
        target.write_bytes(pending)
        marker.symlink_to(target)
    elif case == "receipt_mismatch":
        receipt.write_bytes(b"inference-record:other")
        receipt.chmod(0o600)
    elif case == "missing_receipt":
        receipt.unlink()
    elif case in {"rollback", "rollback_mismatch"}:
        pending = b"inference-pending:" + (
            hashlib.sha512(confirmed).hexdigest().encode() if case == "rollback" else prior
        ) + b":inference-record:synthetic-older-target"
        marker.write_bytes(pending)
        expected = hashlib.sha512(pending).hexdigest()
    wrapper = (
        "import subprocess,sys; p=subprocess.run([sys.executable,'-c',sys.argv[1],*sys.argv[2:-1]], "
        "input=sys.argv[-1].encode(),capture_output=True,timeout=30); "
        "sys.stdout.buffer.write(p.stdout); sys.stderr.buffer.write(p.stderr); sys.exit(p.returncode)"
    )
    environment = {key: value for key, value in harness_sandbox.env_for(tmp_path).items()
                   if not key.startswith("GIT_")}
    result = harness_sandbox.run(
        [sys.executable, "-c", wrapper, code, str(marker), str(receipt), expected, confirmed.decode()],
        tmp_path, cwd=tmp_path, env=environment, timeout=30,
    )
    if case == "valid":
        assert result.returncode == 0
        assert not marker.exists()
        assert result.stdout == "retired\n"
    elif case == "rollback":
        assert result.returncode == 0
        assert marker.read_bytes() == pending
        assert result.stdout == "preserved\n"
    elif case == "symlink":
        assert result.returncode != 0
        assert marker.is_symlink()
    else:
        assert result.returncode != 0
        assert marker.exists()
        assert "inference OAuth transition" in result.stderr
        assert confirmed.decode() not in result.stderr


def test_pending_transition_survives_check_then_retires_idempotently(tmp_path, monkeypatch):
    tasks = _phase_one_tasks()
    observe = next(task for task in tasks
                   if task.get("name") == "Observe the pending inference OAuth transition after staging")
    confirm = next(task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
                   if task.get("name") == "Confirm the applied inference OAuth objects and record their identities")
    save = next(task for task in confirm["block"]
                if task.get("name") == "Save the verified inference OAuth record outside the watched directory")
    retire = next(task for task in confirm["block"]
                  if task.get("name") == "Retire only the exactly confirmed inference OAuth transition")
    record = "inference-record:synthetic-confirmed"
    directory = tmp_path / "$HOME-deploy"
    directory.mkdir()
    marker = directory / ".inference-oauth.pending"
    receipt = directory / ".inference-oauth.last-applied"
    pending = f"inference-pending:{hashlib.sha512(record.encode()).hexdigest()}:{record}"
    marker.write_text(pending)
    receipt.write_text(record)
    marker.chmod(0o600)
    receipt.chmod(0o600)
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "_deploy_dir": str(directory),
            "_inference_oauth_state": "present",
            "_users_verify": {"rc": 0},
            "_inference_oauth_verified": {"stdout_lines": [record]},
        },
        "tasks": [observe, {"block": [save, retire], "when": confirm["when"]}],
    }
    collections_path = os.environ.get(
        "ANSIBLE_COLLECTIONS_PATH", f"{Path.home()}/.ansible/collections:/usr/share/ansible/collections"
    )
    monkeypatch.setenv("HOME", "$HOME")
    monkeypatch.setenv("ANSIBLE_COLLECTIONS_PATH", collections_path)
    preview = _ansible(tmp_path, play, check=True)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "changed=0" in preview.stdout
    assert marker.exists()

    applied = _ansible(tmp_path, play)
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert "changed=1" in applied.stdout
    assert not marker.exists()

    repeated = _ansible(tmp_path, play)
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert "changed=0" in repeated.stdout
    assert not marker.exists()


@pytest.mark.parametrize(("verify_rc", "reported"), [(0, True), (2, False)])
def test_recovery_candidate_is_reported_only_after_managed_verifier_success(tmp_path, verify_rc, reported):
    report = next(task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
                  if task.get("name") == "Require one successful inference OAuth recovery candidate")
    candidate = "inference-record:synthetic-reviewed-shape"
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "_inference_oauth_recovery_discovery": True,
        **({"_inference_oauth_recovery_candidate": candidate} if reported else {}),
            "_users_verify": {"rc": verify_rc},
        },
        "tasks": [report],
    }
    done = _ansible(tmp_path, play, check=True)

    if reported:
        assert done.returncode == 0, done.stdout + done.stderr
    else:
        assert done.returncode != 0
    assert "inference-recovery-candidate:" not in done.stdout


@pytest.mark.parametrize(
    "candidate",
    [None, "not-an-inference-record", "inference-record:first\ninference-record:second"],
)
def test_recovery_candidate_assert_refuses_zero_or_multiple_records(tmp_path, candidate):
    tasks = {
        task.get("name"): task
        for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
    }
    vars = {"_users_verify": {"rc": 0}, "_inference_oauth_recovery_discovery": True}
    if candidate is not None:
        vars["_inference_oauth_recovery_candidate"] = candidate
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": vars,
        "tasks": [tasks["Require one successful inference OAuth recovery candidate"]],
    }
    done = _ansible(tmp_path, play, check=True)

    assert done.returncode != 0, done.stdout
    assert "did not produce one verified candidate" in done.stdout
    assert "inference-recovery-candidate:" not in done.stdout


def test_ownership_record_requires_successful_readback_and_survives_repeated_runs(tmp_path):
    directory = tmp_path / "deploy"
    directory.mkdir()
    record_file = directory / ".inference-oauth.last-applied"
    record = f"inference-record:{APPLICATION_PK}:{'a' * 128}:{APPLICATION_PK}:{PROVIDER_PK}"
    check = next(task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
                 if task.get("name") == "Confirm the applied inference OAuth objects and record their identities")
    preflight = next(task for task in _phase_one_tasks()
                     if task.get("name") == "Preflight managed inference OAuth ownership and collisions")
    confirmation_probe = next(task for task in check["block"]
                              if task.get("name") == "Check the successfully applied inference OAuth identifiers")
    assert confirmation_probe["ansible.builtin.command"] == preflight["ansible.builtin.command"]
    engine = tmp_path / "fake engine"
    engine.write_text(f"#!/bin/sh\ngrep -q '^CONFIRM = True' || exit 3\nprintf '%s' {shlex.quote(record)}\n")
    engine.chmod(0o700)

    def invoke(*, check_mode=False, status=0):
        play = {
            "hosts": "localhost", "connection": "local", "gather_facts": False,
            "vars": {
                "container_engine": str(engine), "local_monorepo_dir": str(tmp_path), "monorepo_deploy_path": "deploy",
                "_inference_oauth_state": "present", "_inference_oauth_application_pk": "",
                "_inference_oauth_provider_pk": 0, "_inference_oauth_record": {"stat": {}},
                "_inference_oauth_pending": {"stat": {}}, "_inference_oauth_proposed_hash": "",
                "_inference_oauth_previous_file": {"stat": {"exists": False}}, "_users_verify": {"rc": status},
            },
            "tasks": [check],
        }
        result = _ansible(tmp_path, play, check=check_mode)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    invoke(check_mode=True)
    invoke(status=2)
    assert not record_file.exists()
    invoke()
    assert record_file.read_text() == record
    assert record_file.stat().st_mode & 0o777 == 0o600
    assert re.search(r"changed=0\b", invoke())
    engine.write_text("#!/bin/sh\nexit 1\n")
    invoke(status=2)
    assert record_file.read_text() == record


@pytest.mark.parametrize("existing_path", [".inference-oauth.last-applied", ".inference-oauth.pending"])
def test_reviewed_recovery_refuses_new_local_receipt_or_pending_before_confirmation(tmp_path, existing_path):
    directory = tmp_path / "deploy"
    directory.mkdir()
    sentinel = b"preserve the interrupted recovery state\n"
    (directory / existing_path).write_bytes(sentinel)
    tasks = next(
        task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
        if task.get("name") == "Confirm the applied inference OAuth objects and record their identities"
    )
    block = tasks["block"]
    marker = tmp_path / "probe-ran"
    engine = tmp_path / "fake engine"
    engine.write_text(f"#!/bin/sh\ntouch {shlex.quote(str(marker))}\ngrep -q '^CONFIRM = True' || exit 3\n")
    engine.chmod(0o700)
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "container_engine": str(engine), "local_monorepo_dir": str(tmp_path),
            "monorepo_deploy_path": "deploy", "_inference_oauth_state": "present",
            "_inference_oauth_application_pk": "", "_inference_oauth_provider_pk": 0,
            "_inference_oauth_record": {"stat": {}}, "_inference_oauth_pending": {"stat": {}},
            "_inference_oauth_proposed_hash": "", "_inference_oauth_previous_file": {"stat": {"exists": True}},
            "_users_verify": {"rc": 0},
            "authentik_inference_oauth_recovery_record": "inference-record:synthetic-reviewed-value",
        },
        "tasks": [{**tasks, "when": [], "block": block}],
    }
    done = _ansible(tmp_path, play)

    assert done.returncode != 0, done.stdout
    assert "appeared before recovery confirmation" in done.stdout
    assert not marker.exists(), "confirmation probe ran despite an appeared local record"
    assert (directory / existing_path).read_bytes() == sentinel


@pytest.mark.parametrize(("receipt_mode", "expected_success"), [("0600", True), ("0644", False)])
def test_reviewed_recovery_saves_and_checks_the_exact_private_record(tmp_path, receipt_mode, expected_success):
    directory = tmp_path / "deploy"
    directory.mkdir()
    record_file = directory / ".inference-oauth.last-applied"
    record = "inference-record:synthetic-reviewed-value"
    tasks = next(
        task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])
        if task.get("name") == "Confirm the applied inference OAuth objects and record their identities"
    )
    block = tasks["block"]
    publisher = next(task for task in block
                     if task.get("name") == "Publish the reviewed inference OAuth receipt without replacement")
    if receipt_mode != "0600":
        publisher["ansible.builtin.command"]["argv"][2] = publisher["ansible.builtin.command"]["argv"][2].replace(
            "os.fchmod(temporary.fileno(), 0o600)", "os.fchmod(temporary.fileno(), 0o644)",
        )
    engine = tmp_path / "fake engine"
    engine.write_text(f"#!/bin/sh\ngrep -q '^CONFIRM = True' || exit 3\nprintf '%s' {shlex.quote(record)}\n")
    engine.chmod(0o700)
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "container_engine": str(engine), "local_monorepo_dir": str(tmp_path),
            "monorepo_deploy_path": "deploy", "_inference_oauth_state": "present",
            "_inference_oauth_application_pk": "", "_inference_oauth_provider_pk": 0,
            "_inference_oauth_record": {"stat": {}}, "_inference_oauth_pending": {"stat": {}},
            "_inference_oauth_proposed_hash": "", "_inference_oauth_previous_file": {"stat": {"exists": True}},
            "_users_verify": {"rc": 0},
            "authentik_inference_oauth_recovery_record": record,
        },
        "tasks": [{**tasks, "when": [], "block": block}],
    }
    done = _ansible(tmp_path, play)

    if expected_success:
        assert done.returncode == 0, done.stdout + done.stderr
    else:
        assert done.returncode != 0, done.stdout
        assert "does not match the confirmed record" in done.stdout
    assert record_file.read_text() == record
    assert record_file.stat().st_mode & 0o777 == int(receipt_mode, 8)
    assert hashlib.sha512(record_file.read_bytes()).hexdigest() == hashlib.sha512(record.encode()).hexdigest()
    assert [path.name for path in directory.iterdir()] == [record_file.name]


def _publisher_task():
    tasks = [task for play in yaml.safe_load(DEPLOY.read_text()) for task in play.get("tasks", [])]
    confirm = next(task for task in tasks
                   if task.get("name") == "Confirm the applied inference OAuth objects and record their identities")
    return next(task for task in confirm["block"]
                if task.get("name") == "Publish the reviewed inference OAuth receipt without replacement")


@pytest.mark.parametrize("existing_content", [b"different receipt", b"inference-record:synthetic-reviewed-value"])
def test_atomic_publisher_refuses_preexisting_receipts_even_when_identical(tmp_path, existing_content):
    destination = tmp_path / ".inference-oauth.last-applied"
    destination.write_bytes(existing_content)
    record = b"inference-record:synthetic-reviewed-value"
    code = _publisher_task()["ansible.builtin.command"]["argv"][2]
    result = subprocess.run(
        [sys.executable, "-c", code, str(destination)], input=record,
        cwd=tmp_path, capture_output=True, check=False, timeout=30,
    )

    assert result.returncode != 0
    assert destination.read_bytes() == existing_content
    assert sorted(path.name for path in tmp_path.iterdir()) == [destination.name]


def test_atomic_publisher_refuses_identical_receipt_created_at_link_time(tmp_path, monkeypatch):
    destination = tmp_path / ".inference-oauth.last-applied"
    record = b"inference-record:synthetic-reviewed-value"
    code = _publisher_task()["ansible.builtin.command"]["argv"][2]
    original_link = os.link

    def compete_with_publication(source, target):
        Path(target).write_bytes(record)
        return original_link(source, target)

    monkeypatch.setattr(os, "link", compete_with_publication)
    monkeypatch.setattr(sys, "argv", ["-c", str(destination)])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(record)))
    with pytest.raises(FileExistsError):
        exec(compile(code, "inference-oauth-publisher.py", "exec"), {"__name__": "__main__"})

    assert destination.read_bytes() == record
    assert sorted(path.name for path in tmp_path.iterdir()) == [destination.name]


def test_pending_change_uses_actual_rendered_hash_and_never_writes_in_check_mode(tmp_path):
    done = _assembly(tmp_path, "present", ["developer"])
    assert done.returncode == 0, done.stdout
    directory = tmp_path / "deploy"
    target = directory / "blueprints-active/inference-oauth.yaml"
    pending = directory / ".inference-oauth.pending"
    digest = hashlib.sha512(target.read_bytes()).hexdigest()
    marker = "inference-pending:" + digest
    names = [t.get("name") for t in _phase_one_tasks()]
    compute_name = "Compute the exact intended inference OAuth blueprint hash"
    stage_name = "Stage the expected outcome for an already owned inference OAuth change"
    assert names.index(compute_name) < names.index("Preflight managed inference OAuth ownership and collisions")
    assert names.index(stage_name) < names.index("Place the monorepo + ensure podman/compose")
    tasks = _phase_one_tasks()
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "_deploy_dir": str(directory), "_authentik_tpls": str(DEPLOYMENT),
            "_inference_oauth_state": "present", "_inference_oauth_usernames": ["developer"],
            "_inference_oauth_collision_preflight": {"stdout_lines": [marker]},
        },
        "tasks": [
            tasks[names.index(compute_name)],
            {"ansible.builtin.assert": {"that": [f"_inference_oauth_proposed_hash == '{digest}'"]}},
            tasks[names.index(stage_name)],
        ],
    }
    dry_run = _ansible(tmp_path, play, check=True)
    assert dry_run.returncode == 0, dry_run.stdout + dry_run.stderr
    assert not pending.exists()
    run = _ansible(tmp_path, play)
    assert run.returncode == 0, run.stdout + run.stderr
    assert pending.read_text() == marker and pending.stat().st_mode & 0o777 == 0o600
    assert re.search(r"changed=0\b", _ansible(tmp_path, play).stdout)


def test_managed_preflight_runs_in_check_mode_and_refuses_before_sentinel(tmp_path):
    task = next(task for task in _phase_one_tasks()
                if task.get("name") == "Preflight managed inference OAuth ownership and collisions")
    invoked = tmp_path / "mock-engine-invoked"
    engine = tmp_path / "mock-container-engine"
    engine.write_text(f"#!/bin/sh\nprintf invoked > {shlex.quote(str(invoked))}\ncat >/dev/null\nexit 3\n")
    engine.chmod(0o700)
    sentinel = tmp_path / "must-not-run"
    tasks = [copy.deepcopy(task), {
        "name": "Synthetic sentinel after preflight",
        "ansible.builtin.file": {"path": str(sentinel), "state": "touch"},
        "check_mode": False,
    }]
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars": {
            "container_engine": str(engine),
            "_inference_oauth_state": "present",
            "_inference_oauth_application_pk": "",
            "_inference_oauth_provider_pk": 0,
            "_inference_oauth_previous_file": {"stat": {"exists": False}},
            "_inference_oauth_record": {"stat": {}},
            "_inference_oauth_pending": {"stat": {}}, "_inference_oauth_proposed_hash": "",
        },
        "tasks": tasks,
    }
    result = _ansible(tmp_path, play, check=True)

    assert result.returncode != 0
    assert invoked.exists(), result.stdout + result.stderr
    assert invoked.read_text() == "invoked"
    assert not sentinel.exists()


def test_verify_tracks_only_managed_registration_and_skips_first_check_mode(tmp_path):
    unmanaged = _render_verify(tmp_path / "unmanaged")
    state = _render_verify(tmp_path / "present", "present")
    check = _render_verify(tmp_path / "check", "present", check=True)
    discovery = _render_verify(tmp_path / "discovery", "present", check=True, recovery_discovery=True)
    reviewed = _render_verify(
        tmp_path / "reviewed", "present", check=True,
        recovery_record="inference-record:synthetic-reviewed-value",
    )
    def state_value(source):
        return json.loads(re.search(r"^INFERENCE_STATE = (.+)$", source, re.M).group(1))

    assert state_value(unmanaged) == "unmanaged"
    assert state_value(state) == "present"
    assert state_value(check) == "skip"
    assert state_value(discovery) == state_value(reviewed) == "recovery"
    assert '"custom/inference-oauth.yaml"' in state
    assert '"custom/inference-oauth.yaml"' not in check
    assert '"custom/inference-oauth.yaml"' in discovery and '"custom/inference-oauth.yaml"' in reviewed
    assert 'provider.get("client_type") != "public"' in state
    assert '"matching_mode": "strict"' in state


def test_pilot_verifier_keeps_console_reads_without_writes(tmp_path):
    source = _render_verify(tmp_path, "present", check=True, pilot=True)
    compile(source, "pilot-verify.py", "exec")
    assert "custom/inference-oauth.yaml" in source
    assert 'call("GET"' in source
    assert 'call("POST"' not in source and 'call("DELETE"' not in source


@pytest.mark.parametrize("case", [
    "selected", "off", "inventory", "boolean", "real", "override", "multiple", "service", "no-email",
    "member", "member-ambiguous", "member-not-enrolled", "selector-override", "username-override", "email-override",
    "unenrolled-conflicting-email", "missing-username-email-conflict", "implicit-member",
    "default-username-collision", "default-email-collision", "default-unrelated", "padded-username-collision",
    "missing-admin-list",
    "recovery", "redirect", "users", "missing", "duplicate", "zero", "invalid", "mismatch", "registration",
    "runtime", "replaced",
])
def test_pilot_selector_and_operator_only_publication(tmp_path, case):
    subject = "123e4567-e89b-42d3-a456-426614174123"
    selector = "authentik_inference_subject_check"
    admin = {"username": "pilot", "email": "pilot@example.invalid"}
    inventory = {"platform_admins": [admin]}
    extra = {selector: "true"}
    member_subject = "123e4567-e89b-42d3-a456-426614174124"
    lines = ["inference-pilot:" + (member_subject if case == "member" else subject)]
    if case == "off":
        extra[selector] = "false"
    elif case == "inventory":
        inventory[selector] = extra.pop(selector)
    elif case == "boolean":
        extra[selector] = True
    elif case == "override":
        extra["platform_admins"] = [admin]
    elif case == "service":
        admin["type"] = "service_account"
    elif case == "no-email":
        del admin["email"]
    elif case == "missing-admin-list":
        inventory.pop("platform_admins")
    elif case in (
        "member", "member-ambiguous", "member-not-enrolled", "selector-override", "username-override", "email-override",
        "unenrolled-conflicting-email", "implicit-member", "missing-username-email-conflict",
        "default-username-collision", "default-email-collision", "default-unrelated", "padded-username-collision",
    ):
        inventory.update(member_username="member", member_email="member@example.invalid")
        users = ["pilot", "member", "other"] if case == "member-ambiguous" else ["pilot", "member"]
        inventory["authentik_inference_oauth"] = {"state": "present", "usernames": users}
        inventory["authentik_inference_subject_username"] = "member"
        inventory["_uname_decls"] = [["MEMBER_USERNAME", "member_username", "developer"]]
        inventory["_email_decls"] = [["MEMBER_EMAIL", "member_email", "member@example.invalid"]]
        if case == "member-ambiguous":
            inventory.update(other_username="other", other_email="member@example.invalid")
            inventory["_uname_decls"].append(["OTHER_USERNAME", "other_username", "developer"])
            inventory["_email_decls"].append(["OTHER_EMAIL", "other_email", "member@example.invalid"])
        if case == "unenrolled-conflicting-email":
            inventory["authentik_inference_oauth"]["usernames"] = ["pilot", "member"]
            inventory.update(other_username="other", other_email="member@example.invalid")
            inventory["_uname_decls"].append(["OTHER_USERNAME", "other_username", "developer"])
            inventory["_email_decls"].append(["OTHER_EMAIL", "other_email", "member@example.invalid"])
        if case == "missing-username-email-conflict":
            inventory["_uname_decls"].append(["OTHER_USERNAME", "other_username", ""])
            inventory["_email_decls"].append(["OTHER_EMAIL", "other_email", "other@example.invalid"])
            inventory["other_email"] = "member@example.invalid"
        if case == "default-username-collision":
            inventory["authentik_inference_oauth"] = {"state": "present", "usernames": ["pilot"]}
            inventory["authentik_inference_subject_username"] = "pilot"
            inventory["_uname_decls"] = [["OTHER_USERNAME", "other_username", "PILOT"]]
            inventory["_email_decls"] = [["OTHER_EMAIL", "other_email", "other@example.invalid"]]
        if case == "default-email-collision":
            inventory["authentik_inference_oauth"] = {"state": "present", "usernames": ["pilot"]}
            inventory["authentik_inference_subject_username"] = "pilot"
            inventory["_uname_decls"] = [["OTHER_USERNAME", "other_username", "other"]]
            inventory["_email_decls"] = [["OTHER_EMAIL", "other_email", "PILOT@example.invalid "]]
        if case == "default-unrelated":
            inventory["authentik_inference_oauth"] = {"state": "present", "usernames": ["pilot"]}
            inventory["authentik_inference_subject_username"] = "pilot"
            inventory["_uname_decls"] = [["OTHER_USERNAME", "other_username", "other"]]
            inventory["_email_decls"] = [["OTHER_EMAIL", "other_email", "other@example.invalid"]]
        if case == "padded-username-collision":
            inventory["authentik_inference_oauth"] = {"state": "present", "usernames": ["pilot"]}
            inventory["authentik_inference_subject_username"] = "pilot"
            inventory["_uname_decls"] = [["MEMBER_USERNAME", "member_username", "developer"]]
            inventory["_email_decls"] = [["MEMBER_EMAIL", "member_email", "member@example.invalid"]]
            inventory.update(member_username=" pilot ", member_email="member@example.invalid")
        if case == "implicit-member":
            inventory.pop("member_username")
            inventory["authentik_inference_oauth"]["usernames"] = ["pilot", "developer"]
            inventory["authentik_inference_subject_username"] = "developer"
        if case == "member-not-enrolled":
            inventory["authentik_inference_oauth"]["usernames"] = ["pilot"]
        if case == "selector-override":
            extra["authentik_inference_subject_username"] = "pilot"
        if case == "username-override":
            extra["member_username"] = "spoofed"
        if case == "email-override":
            extra["member_email"] = "spoofed@example.invalid"
    if case in ("selected", "member"):
        inventory["platform_admins"].append({"username": "service-fixture", "type": "service_account"})
    elif case == "recovery":
        inventory["authentik_inference_oauth_recovery_record"] = "synthetic"
    elif case == "missing":
        lines.clear()
    elif case == "duplicate":
        lines *= 2
    elif case == "zero":
        lines = ["inference-pilot:" + str(uuid.UUID(int=0))]
    elif case == "invalid":
        lines = ["inference-pilot:invalid"]
    tasks = _task_slice("Validate the inference subject survey value", "Select the single declared inference pilot")
    publish = next(t for play in yaml.safe_load(DEPLOY.read_text()) for t in play.get("tasks", [])
                   if t.get("name") == "Publish the verified inference pilot subject only to the operator")
    initial = next(t for play in yaml.safe_load(DEPLOY.read_text()) for t in play.get("tasks", [])
                   if t.get("register") == "_pilot_initial")
    # Replace only the private container command. Exercise the real result checks and publication.
    lookup = publish["block"][1]
    initial_subject = subject[:-1] + "4" if case == "replaced" else member_subject if case == "member" else subject
    probe = next(t for t in _phase_one_tasks() if t.get("register") == "_inference_oauth_collision_preflight")
    assert not probe.get("no_log")
    assert lookup["ansible.builtin.command"]["argv"] == probe["ansible.builtin.command"]["argv"]
    assert initial["ansible.builtin.command"] == lookup["ansible.builtin.command"]
    for task in (initial, lookup):
        assert task["no_log"] is True and task["check_mode"] is False
    initial["ansible.builtin.command"] = {
        "argv": [sys.executable, "-c", "import sys; print(sys.argv[1])", "inference-pilot:" + initial_subject],
    }
    rc = {"mismatch": 3, "registration": 4, "runtime": 1}.get(case, 0)
    lookup["ansible.builtin.command"] = {
        "argv": [sys.executable, "-c", "import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))",
                 "\n".join(lines), str(rc)],
    }
    play = {
        "hosts": "localhost", "connection": "local", "gather_facts": False,
        "vars": {
            "_inference_oauth_state": "present",
            "_inference_oauth_usernames": inventory.get("authentik_inference_oauth", {}).get(
                "usernames", ["pilot", "other"] if case == "multiple" else ["pilot"]
            ),
            "_uname_decls": inventory.get("_uname_decls", []),
            "_email_decls": inventory.get("_email_decls", []),
            "_active_usernames": [
                row["username"].strip()
                for row in inventory.get("platform_admins", [])
                if isinstance(row, dict) and isinstance(row.get("username"), str)
            ] + [
                str(inventory.get(declaration[1], declaration[2])).strip()
                for declaration in inventory.get("_uname_decls", [])
                if not declaration[0].endswith("LEGACY_USERNAME")
                and str(inventory.get(declaration[1], declaration[2])).strip()
            ],
            "member_username": inventory.get("member_username", ""),
            "member_email": inventory.get("member_email", ""),
            "other_username": inventory.get("other_username", ""),
            "other_email": inventory.get("other_email", ""),
            "_users_verify": {"rc": 2 if case == "users" else 0},
            "_oidc_redirect_verified": case != "redirect",
            "_inference_oauth_collision_preflight": {"rc": 0},
        },
        "tasks": [
            *tasks,
            {"name": "Assert selected synthetic member", "ansible.builtin.assert": {
                "that": ["_inference_pilot.username == 'member'", "_inference_pilot.email == 'member@example.invalid'"],
                "quiet": True,
            }, "when": case == "member"},
            initial,
            publish,
        ],
    }
    if case in ("default-username-collision", "default-email-collision", "default-unrelated"):
        play["vars"].pop("other_username", None)
        play["vars"].pop("other_email", None)
    elif case == "missing-username-email-conflict":
        play["vars"].pop("other_username", None)
    elif case == "implicit-member":
        play["vars"].pop("member_username", None)
    if "authentik_inference_subject_username" in inventory:
        play["vars"]["authentik_inference_subject_username"] = inventory["authentik_inference_subject_username"]
    done = _ansible(tmp_path, play, extra=extra, inventory=inventory, check=case != "real", pilot=True)
    assert (done.returncode == 0) == (case in ("selected", "off", "member", "default-unrelated")), (
        done.stdout + done.stderr
    )
    if case in (
        "member-not-enrolled", "selector-override", "username-override", "email-override",
        "missing-username-email-conflict", "implicit-member", "default-username-collision",
        "default-email-collision", "padded-username-collision", "missing-admin-list",
    ):
        assert "failed=1" in done.stdout
    if case == "replaced":
        assert "changed during verification" in done.stdout
        assert subject[:-1] + "4" not in done.stdout + done.stderr
    if case == "mismatch":
        assert "Pilot identity did not match" in done.stdout
    if case == "registration":
        assert "no longer linked to its registered user_uuid provider" in done.stdout
    if case == "runtime":
        assert "Check the Authentik runtime" in done.stdout
    selected_subject = member_subject if case == "member" else subject
    assert ("inference_oauth_pilot_subject" in done.stdout) == (case in ("selected", "member", "default-unrelated"))
    assert done.stdout.count(selected_subject) == int(case in ("selected", "member", "default-unrelated"))
    if case == "member":
        assert "member" in done.stdout
    assert "pilot@example.invalid" not in done.stdout + done.stderr
    assert "member@example.invalid" not in done.stdout + done.stderr
    assert "other@example.invalid" not in done.stdout + done.stderr


def test_recovery_verifier_suppresses_account_and_policy_details(tmp_path, monkeypatch, capsys):
    source = _render_verify(tmp_path / "recovery", "present", check=True, recovery_discovery=True)
    code, captured = _run_rendered_verifier(source, monkeypatch, capsys, mutation="missing-binding")

    assert code == 2
    assert "VERIFY FAILED (inference OAuth recovery readback did not match)" in captured.out
    assert "developer" not in captured.out
    assert "agentgateway-inference" not in captured.out


def _run_rendered_verifier(source, monkeypatch, capsys, mutation=None):
    app_pk = "123e4567-e89b-42d3-a456-426614174001"
    flow_pk = "123e4567-e89b-42d3-a456-426614174002"
    app = {"pk": app_pk, "slug": "inference", "provider": "101", "policy_engine_mode": "all"}
    provider = {
        "pk": 101,
        "name": "agentgateway-inference",
        "client_id": "agentgateway-inference",
        "client_type": "confidential" if mutation == "client-type" else "public",
        "redirect_uris": [{"matching_mode": "strict", "url": CALLBACK + ("/other" if mutation == "callback" else "")}],
        "authorization_flow": "123e4567-e89b-42d3-a456-426614174002",
    }
    flow = {
        "pk": flow_pk,
        "policybindingmodel_ptr_id": flow_pk,
        "slug": "inference-authorization",
    }
    app_bindings = [
        {"target": app_pk, "policy_obj": {"name": "agentgateway-inference-require-s256"},
         "order": 0, "enabled": True, "negate": False, "failure_result": False},
        {"target": app_pk, "policy_obj": {"name": "agentgateway-inference-authorized-users"},
         "order": 1, "enabled": True, "negate": False, "failure_result": False},
    ]
    flow_bindings = [
        {"target": flow_pk, "policy_obj": {"name": "agentgateway-inference-require-s256"},
         "order": 0, "enabled": True, "negate": False, "failure_result": False},
    ]
    blueprints = [
        {"path": path, "status": "successful"}
        for path in ("custom/platform-groups.yaml", "custom/zz-sso-bindings.yaml",
                     "custom/platform-admins.yaml", "custom/inference-oauth.yaml")
    ]

    def results(path):
        parsed = urlsplit(path)
        query = parse_qs(parsed.query)
        if parsed.path == "/api/v3/managed/blueprints/":
            return blueprints
        if parsed.path == "/api/v3/core/users/":
            return [{"username": "developer", "is_active": mutation != "inactive-user",
                     "groups_obj": [{"name": "platform-developers"}]}]
        if parsed.path == "/api/v3/core/groups/":
            return [{"name": "platform-admins", "users_obj": []}]
        if parsed.path == "/api/v3/core/applications/":
            if path != APPLICATION_READBACK_PATH:
                return []
            if mutation == "missing-application":
                return []
            if mutation == "ambiguous-application":
                return [app, {**app, "pk": "123e4567-e89b-42d3-a456-426614174099"}]
            return [app]
        if parsed.path == "/api/v3/providers/oauth2/":
            if "name" in query:
                if mutation == "ambiguous-provider":
                    return [provider, {**provider, "pk": 102}]
                return [provider]
            if mutation == "stale-provider":
                return []
            if mutation == "ambiguous-provider":
                return [provider, {**provider, "pk": 102}]
            return [provider]
        if parsed.path == "/api/v3/flows/instances/":
            return [flow]
        if parsed.path == "/api/v3/policies/bindings/":
            rows = app_bindings if query.get("target") == [app_pk] else flow_bindings
            rows = [dict(row) for row in rows]
            if mutation == "missing-binding" and query.get("target") == [app_pk]:
                rows.pop()
            if mutation == "disabled-binding" and rows:
                rows[0]["enabled"] = False
            if mutation == "wrong-binding" and rows:
                rows[0]["target"] = flow_pk
            return rows
        return []

    class Response:
        status = 200

        def __init__(self, rows):
            self.body = json.dumps({"results": rows}).encode()

        def read(self):
            return self.body

    class Connection:
        def __init__(self, *_args, **_kwargs):
            self.path = None

        def request(self, _method, path, **_kwargs):
            self.path = path

        def getresponse(self):
            return Response(results(self.path))

    monkeypatch.setenv("AUTHENTIK_BOOTSTRAP_TOKEN", "synthetic-local-token")
    monkeypatch.setattr(http.client, "HTTPConnection", Connection)
    try:
        exec(compile(source, "verify-users.py", "exec"), {"__name__": "__main__"})
        code = 0
    except SystemExit as error:
        code = error.code
    return code, capsys.readouterr()


@pytest.mark.parametrize(
    "mutation",
    [
        "callback",
        "client-type",
        "missing-application",
        "ambiguous-application",
        "stale-provider",
        "ambiguous-provider",
        "missing-binding",
        "disabled-binding",
        "wrong-binding",
        "inactive-user",
    ],
)
def test_rendered_verifier_refuses_provider_and_binding_drift(tmp_path, monkeypatch, capsys, mutation):
    source = _render_verify(tmp_path / mutation, "present")
    code, captured = _run_rendered_verifier(source, monkeypatch, capsys, mutation)

    assert code == 2
    assert "VERIFY FAILED" in captured.out


def test_rendered_verifier_accepts_exact_registration_and_bindings(tmp_path, monkeypatch, capsys):
    source = _render_verify(tmp_path / "valid", "present")
    code, captured = _run_rendered_verifier(source, monkeypatch, capsys)

    assert code == 0, captured.out
    assert "VERIFY OK" in captured.out


def test_local_podman_pins_host_engine_and_clears_foreign_connection_settings(monkeypatch):
    inherited = {"PATH": "/local/bin", "CONTAINER_HOST": "tcp://foreign.invalid", "CONTAINER_CONNECTION": "foreign"}
    linux = local_podman(system="Linux", which=lambda _name: "/local/bin/podman", env=inherited)
    assert linux.prefix == ("--remote=false",)
    assert "CONTAINER_HOST" not in linux.env and "CONTAINER_CONNECTION" not in linux.env

    calls = []

    def inspect(args, **kwargs):
        calls.append((args, kwargs))
        if args[2] == "list":
            result = machines
        else:
            result = [{"Name": args[3], "State": "running",
                       "ConnectionInfo": {"PodmanSocket": {"Path": "/tmp/podman.sock"}}}]
        return subprocess.CompletedProcess(args, 0, json.dumps(result), "")

    for name in ("podman-machine-default", "fixture-vm"):
        machines = [{"Name": name, "Running": True}]
        if name != "podman-machine-default":
            machines.append({"Name": "podman-machine-default", "Running": False})
        mac = local_podman(system="Darwin", which=lambda _name: "/local/bin/podman", run=inspect, env=inherited)
        assert mac.prefix == ("--url", "unix:///tmp/podman.sock")
        assert calls[-2][0] == ["/local/bin/podman", "machine", "list", "--format", "json"]
        assert calls[-1][0] == ["/local/bin/podman", "machine", "inspect", name]
        assert all("CONTAINER_HOST" not in opts["env"] and "CONTAINER_CONNECTION" not in opts["env"]
                   for _, opts in calls)
    machines = [{"Name": "stopped", "Running": False}]
    assert local_podman(system="Darwin", which=lambda _name: "/local/bin/podman", run=inspect, env=inherited) is None
    machines = [{"Name": "unknown", "Running": "false"}]
    with pytest.raises(RuntimeError, match="exactly one running machine"):
        local_podman(system="Darwin", which=lambda _name: "/local/bin/podman", run=inspect, env=inherited)
    machines = [{"Name": "one", "Running": True}, {"Name": "two", "Running": True}]
    with pytest.raises(RuntimeError, match="exactly one running machine"):
        local_podman(system="Darwin", which=lambda _name: "/local/bin/podman", run=inspect, env=inherited)

    assert local_podman(system="Linux", which=lambda _name: None) is None

    class CacheFailure:
        returncode = 125
        stdout = ""
        stderr = "synthetic diagnostic"

    linux.run = lambda *_args, **_kwargs: CacheFailure()
    with pytest.raises(RuntimeError, match="image-cache check failed"):
        linux.image_exists("synthetic-image")


def test_pinned_authentik_imports_and_enforces_the_public_client(rendered_blueprint):
    podman = local_podman()
    if podman is None:
        pytest.skip("No local Podman executable or running machine is available for the issuer proof")
    podman.require_images((IMAGE, POSTGRES_IMAGE, VALKEY_IMAGE))

    runtime_rendered = Environment(undefined=StrictUndefined).from_string(TEMPLATE.read_text()).render(
        _inference_oauth_state="present",
        _inference_oauth_usernames=["offline-inference-proof", "offline-inactive-proof"],
    )
    preflight_initial = _render_preflight("present")
    preflight_active = _render_preflight("present", source_file_exists=True)
    pilot_source = _render_preflight(
        "present", source_file_exists=True, check_mode=True,
        pilot={"username": "offline-inference-proof", "email": "proof@example.invalid"},
    )
    publication = next(t for play in yaml.safe_load(DEPLOY.read_text()) for t in play.get("tasks", [])
                       if t.get("name") == "Publish the verified inference pilot subject only to the operator")
    env = Environment(undefined=StrictUndefined)
    env.filters["to_json"] = json.dumps
    lookup_source = env.from_string(publication["block"][1]["ansible.builtin.command"]["stdin"]).render(
        _inference_pilot={"username": "offline-inference-proof", "email": "proof@example.invalid"},
    )
    assert "proof@example.invalid" not in pilot_source
    preflight_discovery = _render_preflight(
        "present", source_file_exists=True, recovery_discovery=True, check_mode=True,
    )
    preflight_absent = _render_preflight(
        "absent", application_pk=APPLICATION_PK, provider_pk=PROVIDER_PK, source_file_exists=True,
    )
    retired_rendered = Environment(undefined=StrictUndefined).from_string(TEMPLATE.read_text()).render(
        _inference_oauth_state="absent",
        _inference_oauth_usernames=[],
        _inference_oauth_application_pk=APPLICATION_PK,
        _inference_oauth_provider_pk=PROVIDER_PK,
    )
    suffix = uuid.uuid4().hex[:10]
    network = f"ac1691-{suffix}"
    postgres = f"ac1691-postgres-{suffix}"
    redis = f"ac1691-redis-{suffix}"
    server = f"ac1691-server-{suffix}"
    worker = f"ac1691-worker-{suffix}"
    password = secrets.token_urlsafe(32)
    fixture_env = {
        **os.environ,
        "POSTGRES_DB": "authentik",
        "POSTGRES_USER": "authentik",
        "POSTGRES_PASSWORD": password,
        "AUTHENTIK_SECRET_KEY": secrets.token_urlsafe(64),
        "AUTHENTIK_POSTGRESQL__HOST": "postgresql",
        "AUTHENTIK_POSTGRESQL__NAME": "authentik",
        "AUTHENTIK_POSTGRESQL__USER": "authentik",
        "AUTHENTIK_POSTGRESQL__PASSWORD": password,
        "AUTHENTIK_REDIS__HOST": "redis",
        "DJANGO_SETTINGS_MODULE": "authentik.root.settings",
        "AUTHENTIK_ERROR_REPORTING__ENABLED": "false",
        "AUTHENTIK_DISABLE_UPDATE_CHECK": "true",
        "AUTHENTIK_LISTEN__HTTP": "0.0.0.0:9000",
        "AUTHENTIK_LOG_LEVEL": "error",
    }

    def run(args, *, input_text=None, timeout=60, env=None):
        return podman.run(args, input=input_text, timeout=timeout, env=env)

    started = []

    def start(name, image, *, options=(), command=()):
        started.append(name)
        result = run(
            [
                "run",
                "--pull=never",
                "--detach",
                "--rm",
                "--log-driver=none",
                "--name",
                name,
                "--network",
                network,
                "--env",
                "POSTGRES_DB",
                "--env",
                "POSTGRES_USER",
                "--env",
                "POSTGRES_PASSWORD",
                "--env",
                "AUTHENTIK_SECRET_KEY",
                "--env",
                "AUTHENTIK_POSTGRESQL__HOST",
                "--env",
                "AUTHENTIK_POSTGRESQL__NAME",
                "--env",
                "AUTHENTIK_POSTGRESQL__USER",
                "--env",
                "AUTHENTIK_POSTGRESQL__PASSWORD",
                "--env",
                "AUTHENTIK_REDIS__HOST",
                "--env",
                "DJANGO_SETTINGS_MODULE",
                "--env",
                "AUTHENTIK_ERROR_REPORTING__ENABLED",
                "--env",
                "AUTHENTIK_DISABLE_UPDATE_CHECK",
                "--env",
                "AUTHENTIK_LISTEN__HTTP",
                "--env",
                "AUTHENTIK_LOG_LEVEL",
                *options,
                image,
                *command,
            ],
            env=fixture_env,
        )
        assert result.returncode == 0, "isolated Authentik fixture container did not start"

    try:
        created = run(["network", "create", "--internal", network])
        assert created.returncode == 0, "isolated Authentik network did not start"
        start(postgres, POSTGRES_IMAGE, options=("--network-alias", "postgresql"))
        start(redis, VALKEY_IMAGE, options=("--network-alias", "redis"))
        start(server, IMAGE, options=("--tmpfs", "/blueprints/custom:rw,mode=1777"), command=("server",))
        start(worker, IMAGE, command=("worker",))

        deadline = time.monotonic() + 180

        def wait_for_readiness(args, probe_timeout):
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    if run(args, timeout=min(probe_timeout, remaining)).returncode == 0:
                        return True
                except subprocess.TimeoutExpired:
                    continue
                time.sleep(min(2, max(0, deadline - time.monotonic())))
            return False

        assert wait_for_readiness(["exec", server, "ak", "healthcheck"], 10), (
            "isolated Authentik server did not become ready"
        )
        assert wait_for_readiness(
            [
                "exec",
                server,
                "python3",
                "-c",
                (
                    "import django; django.setup(); "
                    "from authentik.flows.models import Flow; "
                    "assert Flow.objects.filter(slug='default-provider-authorization-implicit-consent').exists()"
                ),
            ],
            60,
        ), "isolated Authentik default blueprint was not applied"

        runtime = f'''import base64, hashlib, uuid
import django
import yaml
import io
from contextlib import redirect_stdout
stage = "Django setup"
try:
    django.setup()
    from django.test import Client, RequestFactory, override_settings
    from django.urls import reverse
    from authentik.blueprints.v1.importer import Importer
    from authentik.blueprints.models import BlueprintInstance
    from authentik.blueprints.v1.tasks import apply_blueprint
    from authentik.core.models import User, Group, Application
    from authentik.events.signals import SESSION_LOGIN_EVENT, on_user_logged_in
    from authentik.providers.oauth2.models import AuthorizationCode, OAuth2Provider, ScopeMapping
    from authentik.providers.oauth2.models import RefreshToken
    from authentik.flows.models import FlowStageBinding
    from authentik.policies.expression.models import ExpressionPolicy
    from authentik.policies.models import PolicyBinding
    from django.db import connection, transaction
    from django.test.utils import CaptureQueriesContext
    from authentik.policies.denied import AccessDeniedResponse
    from authentik.policies.types import PolicyRequest
    import jwt
    from urllib.parse import parse_qs, urlencode, urlsplit

    test_settings = override_settings(TEST=True)
    test_settings.enable()

    def run_preflight(source):
        output = io.StringIO()
        try:
            with redirect_stdout(output):
                exec(compile(source, "authentik-preflight.py", "exec"), {{"__name__": "__main__"}})
        except SystemExit as result:
            return result.code, output.getvalue()
        return 0, output.getvalue()

    class RollbackSyntheticChange(Exception):
        pass

    stage = "first-use collision refusal"
    unrelated = Application.objects.create(name="unrelated synthetic app", slug="inference")
    collision_result, _ = run_preflight({preflight_initial!r})
    assert collision_result == 3
    assert Application.objects.filter(pk=unrelated.pk, slug="inference").exists()
    unrelated.delete()
    stage = "first-use authorization helper collision refusal"
    from authentik.flows.models import Flow
    from authentik.core.models import Provider, PropertyMapping
    from authentik.policies.expression.models import ExpressionPolicy
    for create_collision in (
        lambda: Flow.objects.create(name="other", slug="inference-authorization", designation="authorization"),
        lambda: ExpressionPolicy.objects.create(name="agentgateway-inference-require-s256", expression="return False"),
        lambda: ExpressionPolicy.objects.create(
            name="agentgateway-inference-authorized-users", expression="return False",
        ),
        lambda: PropertyMapping.objects.create(name="agentgateway-inference-scope", expression="return None"),
    ):
        collision = create_collision()
        assert run_preflight({preflight_initial!r})[0] == 3
        collision.delete()
    stage = "first-use empty preflight"
    clean_result, _ = run_preflight({preflight_initial!r})
    assert clean_result == 0

    stage = "blueprint parsing"
    importer = Importer.from_string({runtime_rendered!r})
    stage = "blueprint validation"
    valid_blueprint, _ = importer.validate()
    assert valid_blueprint
    stage = "blueprint apply"
    from pathlib import Path
    blueprint_path = Path("/blueprints/custom/inference-oauth.yaml")
    blueprint_path.parent.mkdir(parents=True, exist_ok=True)
    blueprint_path.write_text({runtime_rendered!r})
    blueprint_instance, _ = BlueprintInstance.objects.get_or_create(
        path="custom/inference-oauth.yaml",
        defaults={{"name": "agent-cloud - team inference OAuth"}},
    )
    apply_blueprint(str(blueprint_instance.pk))
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.status == "successful"
    assert blueprint_instance.last_applied_hash == hashlib.sha512(blueprint_path.read_text().encode()).hexdigest()
    stage = "read-only recovery discovery"
    proposed_hash = hashlib.sha512(blueprint_path.read_bytes()).hexdigest()
    discovery_source = {preflight_discovery!r}.replace('PROPOSED_HASH = ""', 'PROPOSED_HASH = %r' % proposed_hash)
    discovery_code, discovery_output = run_preflight(discovery_source)
    assert discovery_code == 0, discovery_output
    candidate_lines = [line for line in discovery_output.splitlines()
                       if line.startswith("inference-recovery-candidate:inference-record:")]
    assert len(candidate_lines) == 1, discovery_output
    candidate_record = candidate_lines[0].removeprefix("inference-recovery-candidate:")
    assert candidate_record.startswith("inference-record:")
    assert not Path("/blueprints/custom/.inference-oauth.last-applied").exists()
    assert not Path("/blueprints/custom/.inference-oauth.pending").exists()
    stage = "managed repeat preflight"
    def confirm(source):
        target = hashlib.sha512(blueprint_path.read_bytes()).hexdigest()
        return run_preflight(source.replace("CONFIRM = False", "CONFIRM = True").replace(
            'PROPOSED_HASH = ""', 'PROPOSED_HASH = %r' % target,
        ))

    assert run_preflight({preflight_active!r})[0] == 3
    active_preflight, active_output = confirm({preflight_active!r})
    assert active_preflight == 0
    record = active_output.strip()
    assert record.startswith("inference-record:")
    assert candidate_record == record
    checksum = hashlib.sha512(record.encode()).hexdigest()

    stage = "unapproved real recovery refusal"
    assert run_preflight(discovery_source.replace("RECOVERY_DISCOVERY = True", "RECOVERY_DISCOVERY = False"))[0] == 3

    def reviewed_source(reviewed_record, *, proposed=proposed_hash, discovery=False):
        return {preflight_discovery!r}.replace(
            "RECOVERY_DISCOVERY = True", "RECOVERY_DISCOVERY = %s" % discovery,
        ).replace(
            'RECOVERY_RECORD = ""', 'RECOVERY_RECORD = %r' % reviewed_record,
        ).replace('PROPOSED_HASH = ""', 'PROPOSED_HASH = %r' % proposed)

    stage = "separately reviewed check-mode revalidation"
    reviewed_check_source = reviewed_source(candidate_record)
    reviewed_check_code, reviewed_check_output = run_preflight(reviewed_check_source)
    assert reviewed_check_code == 0 and "inference-recovery-candidate:" not in reviewed_check_output
    stage = "separately reviewed real-mode preflight"
    reviewed_real_source = reviewed_source(candidate_record)
    assert run_preflight(reviewed_real_source)[0] == 0
    assert run_preflight(reviewed_source(candidate_record + "stale"))[0] == 3
    assert run_preflight(reviewed_source(candidate_record, proposed="0" * 128))[0] == 3
    assert run_preflight(
        reviewed_source(candidate_record).replace("SOURCE_FILE_EXISTS = True", "SOURCE_FILE_EXISTS = False")
    )[0] == 3
    assert run_preflight(
        reviewed_source(candidate_record).replace("RECORD_EXISTS = False", "RECORD_EXISTS = True")
    )[0] == 3
    assert run_preflight(
        reviewed_source(candidate_record).replace("PENDING_EXISTS = False", "PENDING_EXISTS = True")
    )[0] == 3
    stage = "ambiguous registration lookup refusal"
    from unittest.mock import patch
    original_filter = Application.objects.__class__.filter
    def duplicate_inference_application(manager, *args, **kwargs):
        rows = original_filter(manager, *args, **kwargs)
        return list(rows) + list(rows) if manager.model is Application and kwargs == {{"slug": "inference"}} else rows
    with patch.object(Application.objects.__class__, "filter", duplicate_inference_application):
        assert run_preflight(reviewed_real_source)[0] == 3
    stage = "changed application-provider linkage refusal"
    managed_app = Application.objects.get(slug="inference")
    managed_provider = OAuth2Provider.objects.get(client_id={CLIENT_ID!r})
    try:
        with transaction.atomic():
            alternate_provider = OAuth2Provider.objects.get(pk=managed_provider.pk)
            alternate_provider.pk = None
            alternate_provider.name = "synthetic alternate inference provider"
            alternate_provider.client_id = "synthetic-alternate-inference"
            alternate_provider.save()
            managed_app.provider = alternate_provider
            managed_app.save()
            linkage_code, linkage_output = run_preflight(reviewed_real_source)
            assert linkage_code == 3, linkage_output
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    managed_app.refresh_from_db()
    assert managed_app.provider_id == managed_provider.pk, "synthetic linkage mutation did not roll back"
    stage = "changed authorization flow designation refusal"
    managed_flow = Flow.objects.get(slug="inference-authorization")
    original_designation = managed_flow.designation
    try:
        with transaction.atomic():
            managed_flow.designation = "authentication"
            managed_flow.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    managed_flow.refresh_from_db()
    assert managed_flow.designation == original_designation
    stage = "changed authorization flow authentication refusal"
    original_authentication = managed_flow.authentication
    try:
        with transaction.atomic():
            managed_flow.authentication = "none"
            managed_flow.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    managed_flow.refresh_from_db()
    assert managed_flow.authentication == original_authentication
    stage = "disabled inference OAuth blueprint refusal"
    original_blueprint_enabled = blueprint_instance.enabled
    try:
        with transaction.atomic():
            blueprint_instance.enabled = False
            blueprint_instance.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.enabled is original_blueprint_enabled
    stage = "unexpected inference authorization flow stage refusal"
    existing_stage_binding = FlowStageBinding.objects.exclude(target=managed_flow).first()
    assert existing_stage_binding is not None, "the pinned image has no synthetic stage binding to reuse"
    try:
        with transaction.atomic():
            FlowStageBinding.objects.create(
                target=managed_flow, stage=existing_stage_binding.stage, order=0,
            )
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    assert not FlowStageBinding.objects.filter(target=managed_flow).exists()
    stage = "changed managed scope identifier refusal"
    openid_scope = ScopeMapping.objects.get(managed="goauthentik.io/providers/oauth2/scope-openid")
    original_managed_scope = openid_scope.managed
    try:
        with transaction.atomic():
            openid_scope.managed = "synthetic-scope-with-the-same-name"
            openid_scope.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    openid_scope.refresh_from_db()
    assert openid_scope.managed == original_managed_scope
    stage = "changed policy expression refusal"
    s256_policy = ExpressionPolicy.objects.get(name="agentgateway-inference-require-s256")
    original_expression = s256_policy.expression
    try:
        with transaction.atomic():
            s256_policy.expression = original_expression.replace("method == 'S256'", "method == 'plain'")
            s256_policy.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    s256_policy.refresh_from_db()
    assert s256_policy.expression == original_expression
    stage = "changed policy binding refusal"
    s256_binding = PolicyBinding.objects.get(
        target=Application.objects.get(slug="inference"),
        policy__name="agentgateway-inference-require-s256",
    )
    original_enabled = s256_binding.enabled
    try:
        with transaction.atomic():
            s256_binding.enabled = False
            s256_binding.save()
            assert run_preflight(reviewed_real_source)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    s256_binding.refresh_from_db()
    assert s256_binding.enabled is original_enabled
    stage = "direct user application binding refusal"
    direct_user_binding = PolicyBinding.objects.get(
        target=Application.objects.get(slug="inference"),
        policy__name="agentgateway-inference-require-s256",
    )
    direct_user = User.objects.order_by("pk").first()
    assert direct_user is not None, "the pinned image has no user to bind directly"
    try:
        with transaction.atomic():
            direct_user_binding.policy = None
            direct_user_binding.user = direct_user
            direct_user_binding.save()
            direct_user_result, direct_user_output = run_preflight(reviewed_real_source)
            assert direct_user_result == 3 and "a policy binding is missing its policy" in direct_user_output
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    direct_user_binding.refresh_from_db()
    assert direct_user_binding.policy_id is not None and direct_user_binding.user_id is None
    stage = "direct group flow binding refusal"
    direct_group_binding = PolicyBinding.objects.get(
        target=managed_flow,
        policy__name="agentgateway-inference-require-s256",
    )
    direct_group = Group.objects.order_by("pk").first()
    if direct_group is None:
        direct_group = Group.objects.create(name="synthetic-direct-binding-group")
    try:
        with transaction.atomic():
            direct_group_binding.policy = None
            direct_group_binding.group = direct_group
            direct_group_binding.save()
            direct_group_result, direct_group_output = run_preflight(reviewed_real_source)
            assert direct_group_result == 3 and "a policy binding is missing its policy" in direct_group_output
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    direct_group_binding.refresh_from_db()
    assert direct_group_binding.policy_id is not None and direct_group_binding.group_id is None
    stage = "reviewed confirmation matches candidate"
    reviewed_confirm_source = reviewed_real_source.replace("CONFIRM = False", "CONFIRM = True")
    confirm_code, confirm_output = run_preflight(reviewed_confirm_source)
    assert confirm_code == 0 and confirm_output.strip() == candidate_record

    def retry_preflight(source, checksum=checksum, pending="", target=None):
        expected = hashlib.sha512((target.encode() if target else blueprint_path.read_bytes())).hexdigest()
        return run_preflight(source.replace('RECORD_CHECKSUM = ""', 'RECORD_CHECKSUM = %r' % checksum).replace(
            'PENDING_CHECKSUM = ""', 'PENDING_CHECKSUM = %r' % pending,
        ).replace('PROPOSED_HASH = ""', 'PROPOSED_HASH = %r' % expected))

    stage = "provider readback"
    provider = OAuth2Provider.objects.get(client_id={CLIENT_ID!r})
    flow = provider.authorization_flow
    assert flow.slug == "inference-authorization"
    stage = "application lookup"
    app = Application.objects.get(slug="inference")
    original_app_pk = app.pk
    original_provider_pk = provider.pk
    preflight_absent_actual = {preflight_absent!r}.replace(
        'APPLICATION_PK = "123e4567-e89b-42d3-a456-426614174000"',
        "APPLICATION_PK = %r" % str(app.pk),
    ).replace("PROVIDER_PK = 101", "PROVIDER_PK = %r" % provider.pk)
    stage = "exact retirement preflight"
    assert retry_preflight({preflight_active!r})[0] == 0
    exact_absent_preflight, _ = retry_preflight(preflight_absent_actual)
    assert exact_absent_preflight == 0
    wrong_provider_preflight = preflight_absent_actual.replace(
        "PROVIDER_PK = %r" % provider.pk, "PROVIDER_PK = %r" % (provider.pk + 1),
    )
    stage = "mismatched retirement identifier refusal"
    assert retry_preflight(wrong_provider_preflight)[0] == 3
    stage = "interrupted active update"
    original_contents = blueprint_path.read_text()
    blueprint_path.write_text(original_contents.replace("offline-inactive-proof", "different-enrollment"))
    assert blueprint_path.read_text() != original_contents
    assert run_preflight({preflight_active!r})[0] == 3
    assert retry_preflight({preflight_active!r}, "0" * 128)[0] == 3
    retry_code, retry_output = retry_preflight({preflight_active!r})
    assert retry_code == 0
    assert not retry_output.startswith("inference-record:")
    assert retry_preflight(wrong_provider_preflight)[0] == 3
    assert retry_output.startswith("inference-pending:")
    update_transition = hashlib.sha512(retry_output.strip().encode()).hexdigest()
    stage = "failed apply retains the prior successful hash"
    changed_contents = blueprint_path.read_text()
    blueprint_path.write_text(original_contents.replace("designation: authorization", "designation: unsupported"))
    prior_hash = blueprint_instance.last_applied_hash
    apply_blueprint(str(blueprint_instance.pk))
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.status == "error" and blueprint_instance.last_applied_hash == prior_hash
    assert confirm({preflight_active!r})[0] == 3
    assert retry_preflight({preflight_active!r}, target=changed_contents)[0] == 0
    assert retry_preflight({preflight_active!r}, "0" * 128, target=changed_contents)[0] == 3
    stage = "applied update awaiting receipt"
    blueprint_path.write_text(changed_contents)
    apply_blueprint(str(blueprint_instance.pk))
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.status == "successful"
    assert retry_preflight({preflight_active!r})[0] == 3
    assert retry_preflight({preflight_active!r}, pending=update_transition)[0] == 0
    assert retry_preflight({preflight_active!r}, pending=update_transition, target=original_contents)[0] == 3
    assert retry_preflight({preflight_active!r}, "0" * 128, pending=update_transition)[0] == 3
    assert retry_preflight({preflight_active!r}, "", pending=update_transition)[0] == 3
    stage = "same-name replacement during an interrupted update"
    try:
        with transaction.atomic():
            Application.objects.filter(pk=original_app_pk).delete()
            replacement = Application.objects.create(name="different", slug="inference", provider=provider)
            assert replacement.pk != original_app_pk
            assert retry_preflight({preflight_active!r}, pending=update_transition)[0] == 3
            assert retry_preflight({preflight_active!r})[0] == 3
            assert retry_preflight(preflight_absent_actual)[0] == 3
            assert Application.objects.filter(pk=replacement.pk).exists()
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    blueprint_path.write_text(original_contents)
    apply_blueprint(str(blueprint_instance.pk))
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.status == "successful" and blueprint_instance.last_applied_hash == prior_hash
    assert retry_preflight({preflight_active!r})[0] == 0
    stage = "one-sided retirement refusal"
    try:
        with transaction.atomic():
            Application.objects.filter(pk=app.pk).delete()
            assert retry_preflight(preflight_absent_actual)[0] == 3
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    assert Application.objects.filter(pk=app.pk, slug="inference").exists()
    stage = "application provider binding"
    assert app.provider_id == provider.pk
    assert isinstance(app.pk, uuid.UUID)
    assert type(provider.pk) is int
    assert provider.client_type == "public"
    stage = "application policy engine mode readback"
    assert app.policy_engine_mode == "all"
    stage = "application policy fail-closed binding readback"
    app_policy_binding = PolicyBinding.objects.get(
        target=app,
        policy__name="agentgateway-inference-require-s256",
    )
    assert app_policy_binding.failure_result is False
    assert app_policy_binding.enabled is True and app_policy_binding.negate is False and app_policy_binding.order == 0
    stage = "application active-human policy readback"
    user_policy_binding = PolicyBinding.objects.get(
        target=app,
        policy__name="agentgateway-inference-authorized-users",
    )
    assert user_policy_binding.failure_result is False
    assert (
        user_policy_binding.enabled is True
        and user_policy_binding.negate is False
        and user_policy_binding.order == 1
    )
    flow_bindings = list(PolicyBinding.objects.filter(target=provider.authorization_flow))
    assert [
        (binding.policy.name, binding.order, binding.enabled, binding.negate, binding.failure_result)
        for binding in flow_bindings
    ] == [("agentgateway-inference-require-s256", 0, True, False, False)]
    stage = "pinned Authentik API serializer fields"
    api_client = Client()
    admin_user = User.objects.get(username="akadmin")
    assert admin_user.is_superuser
    api_client.force_login(admin_user)
    stage = "ordinary application list remains user-filtered"
    ordinary_app_response = api_client.get(
        "/api/v3/core/applications/?slug=inference&page_size=50"
    )
    assert ordinary_app_response.status_code == 200
    assert ordinary_app_response.json()["results"] == []
    stage = "superuser administrative application list query"
    admin_app_response = api_client.get({APPLICATION_READBACK_PATH!r})
    assert admin_app_response.status_code == 200
    admin_app_rows = admin_app_response.json()["results"]
    admin_app_matches = [row for row in admin_app_rows if row.get("slug") == "inference"]
    assert len(admin_app_matches) == 1
    admin_app = admin_app_matches[0]
    assert {{"pk", "slug", "provider", "policy_engine_mode"}} <= set(admin_app)
    assert str(admin_app["pk"]) == str(app.pk)
    assert str(admin_app["provider"]) == str(provider.pk)
    assert admin_app["policy_engine_mode"] == "all"
    stage = "pinned provider name and client-id queries"
    named_provider_response = api_client.get("/api/v3/providers/oauth2/?name=agentgateway-inference&page_size=50")
    client_provider_response = api_client.get("/api/v3/providers/oauth2/?client_id=agentgateway-inference&page_size=50")
    assert named_provider_response.status_code == client_provider_response.status_code == 200
    stage = "pinned provider name query result"
    assert [row["pk"] for row in named_provider_response.json()["results"]] == [provider.pk]
    stage = "pinned provider client-id query result"
    assert [row["pk"] for row in client_provider_response.json()["results"]] == [provider.pk]
    api_provider = named_provider_response.json()["results"][0]
    stage = "pinned provider serializer fields"
    assert api_provider["name"] == "agentgateway-inference"
    assert api_provider["client_id"] == "agentgateway-inference"
    stage = "pinned provider authorization-flow serializer field"
    assert api_provider["authorization_flow"] == str(flow.pk)
    stage = "pinned application policy binding target query"
    app_binding_response = api_client.get("/api/v3/policies/bindings/?target=%s&page_size=100" % app.pk)
    assert app_binding_response.status_code == 200, (
        "application target query HTTP status " + str(app_binding_response.status_code)
    )
    flow_api_response = api_client.get("/api/v3/flows/instances/?slug=inference-authorization&page_size=50")
    assert flow_api_response.status_code == 200
    flow_api_rows = [
        row for row in flow_api_response.json()["results"]
        if row.get("slug") == "inference-authorization"
    ]
    assert len(flow_api_rows) == 1
    flow_target_pk = flow_api_rows[0].get("policybindingmodel_ptr_id")
    assert flow_api_rows[0].get("pk") == str(flow.pk) and flow_target_pk is not None
    stage = "pinned flow policy binding target query"
    flow_binding_response = api_client.get("/api/v3/policies/bindings/?target=%s&page_size=100" % flow_target_pk)
    assert flow_binding_response.status_code == 200, (
        "flow target query HTTP status " + str(flow_binding_response.status_code)
    )
    stage = "pinned application policy binding count"
    app_api_bindings = app_binding_response.json()["results"]
    flow_api_bindings = flow_binding_response.json()["results"]
    assert len(app_api_bindings) == 2
    stage = "pinned flow policy binding count"
    assert len(flow_api_bindings) == 1
    assert str(flow_api_bindings[0]["target"]) == str(flow.pk)
    stage = "pinned policy binding serializer fields"
    for binding in app_api_bindings + flow_api_bindings:
        assert {{"target", "policy_obj", "enabled", "negate", "order", "failure_result"}} <= set(binding)
        assert isinstance(binding["policy_obj"], dict) and binding["policy_obj"].get("name")
    scopes = set(ScopeMapping.objects.filter(provider__in=[provider]).values_list("scope_name", flat=True))
    stage = "openid scope readback"
    assert "openid" in scopes
    stage = "offline-access scope readback"
    assert "offline_access" in scopes
    stage = "inference scope readback"
    assert scopes == {{"openid", "offline_access", "inference"}}
    stage = "synthetic user session"
    user = User.objects.create(username="offline-inference-proof", email="proof@example.invalid", is_active=True)
    stage = "read-only pilot subject"
    pilot_probe = {pilot_source!r}.replace("RECORD_EXISTS = False", "RECORD_EXISTS = True")
    assert retry_preflight(pilot_probe) == (0, "")
    assert retry_preflight({pilot_source!r})[0] == 3
    assert retry_preflight(pilot_probe.replace("PENDING_EXISTS = False", "PENDING_EXISTS = True"))[0] == 3
    status, failure = retry_preflight(pilot_probe, checksum="0" * 128)
    assert status == 3 and "current ownership receipt" in failure
    lookup = {lookup_source!r}
    with CaptureQueriesContext(connection) as lookup_queries:
        code, result = run_preflight(lookup)
    assert code == 0 and result.strip() == "inference-pilot:" + str(user.uuid)
    assert len(lookup_queries) == 1
    lookup_sql = lookup_queries[0]["sql"].lower()
    assert lookup_sql.lstrip().startswith("select")
    assert all(table in lookup_sql for table in (
        User._meta.db_table.lower(), Application._meta.db_table.lower(), OAuth2Provider._meta.db_table.lower(),
    ))
    try:
        with transaction.atomic():
            alternate_provider = OAuth2Provider.objects.get(pk=provider.pk)
            alternate_provider.pk = None
            alternate_provider.name = "synthetic alternate inference provider"
            alternate_provider.client_id = "synthetic-alternate-inference"
            alternate_provider.save()
            Application.objects.filter(pk=app.pk).update(provider=alternate_provider)
            assert run_preflight(lookup) == (4, "")
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    assert run_preflight(lookup) == (code, result)
    try:
        with transaction.atomic():
            OAuth2Provider.objects.filter(pk=provider.pk).update(sub_mode="user_username")
            assert run_preflight(lookup) == (4, "")
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    assert run_preflight(lookup) == (code, result)
    assert run_preflight(lookup.replace("proof@example.invalid", "different@example.invalid")) == (3, "")
    assert run_preflight(lookup.replace("offline-inference-proof", "missing-pilot")) == (3, "")
    for change in ({{"is_active": False}}, {{"type": "service_account"}}):
        try:
            with transaction.atomic():
                User.objects.filter(pk=user.pk).update(**change)
                assert run_preflight(lookup) == (3, "")
                raise RollbackSyntheticChange
        except RollbackSyntheticChange:
            pass
    try:
        with transaction.atomic():
            User.objects.create(username="duplicate-email", email=user.email)
            assert run_preflight(lookup) == (3, "")
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    stage = "synthetic user session"
    client = Client()
    client.force_login(user)
    host = "authentik.example.test"
    callback = {CALLBACK!r}
    if not client.session.get(SESSION_LOGIN_EVENT):
        login_request = RequestFactory().get("/", secure=True, HTTP_HOST=host)
        login_request.user = user
        login_request.session = client.session
        on_user_logged_in(sender=User, request=login_request, user=user)
    assert client.session.get(SESSION_LOGIN_EVENT)
    verifier = "proof-verifier-that-never-leaves-this-container"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

    def auth_request(
        response_type="code", method="S256", include_challenge=True, redirect_uri=callback, prompt=None
    ):
        params = {{
            "client_id": {CLIENT_ID!r},
            "redirect_uri": redirect_uri,
            "response_type": response_type,
            "scope": "openid inference offline_access",
            "state": "synthetic-state",
        }}
        if prompt:
            params["prompt"] = prompt
        if include_challenge:
            params["code_challenge"] = challenge
            params["code_challenge_method"] = method
        return client.get("/application/o/authorize/?" + urlencode(params), secure=True, HTTP_HOST=host)

    stage = "valid S256 authorization request"
    valid = auth_request(prompt="consent")
    assert not isinstance(valid, AccessDeniedResponse)
    stage = "valid S256 request user authenticated"
    assert valid.wsgi_request.user.is_authenticated
    stage = "valid S256 request login event present"
    assert valid.wsgi_request.session.get(SESSION_LOGIN_EVENT)
    stage = "valid S256 authorization request status"
    assert valid.status_code == 302
    location = urlsplit(valid["Location"])
    expected_flow_path = reverse("authentik_core:if-flow", kwargs={{"flow_slug": "inference-authorization"}})
    assert (location.scheme, location.netloc) in (("", ""), ("https", host))
    assert location.path == expected_flow_path

    stage = "unenrolled user refusal"
    unenrolled_user = User.objects.create(
        username="offline-unenrolled-proof", email="unenrolled@example.invalid", is_active=True
    )
    unenrolled_client = Client()
    unenrolled_client.force_login(unenrolled_user)
    if not unenrolled_client.session.get(SESSION_LOGIN_EVENT):
        login_request = RequestFactory().get("/", secure=True, HTTP_HOST=host)
        login_request.user = unenrolled_user
        login_request.session = unenrolled_client.session
        on_user_logged_in(sender=User, request=login_request, user=unenrolled_user)
    denied = unenrolled_client.get(
        "/application/o/authorize/?" + urlencode({{
            "client_id": {CLIENT_ID!r},
            "redirect_uri": callback,
            "response_type": "code",
            "scope": "openid inference offline_access",
            "state": "synthetic-denied-state",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }}),
        secure=True,
        HTTP_HOST=host,
    )
    assert isinstance(denied, AccessDeniedResponse)
    assert denied.policy_result is not None and not denied.policy_result.passing

    stage = "inactive user refusal"
    inactive_user = User.objects.create(
        username="offline-inactive-proof", email="inactive@example.invalid", is_active=False
    )
    inactive_client = Client()
    inactive_client.force_login(inactive_user)
    inactive_request = RequestFactory().get("/", secure=True, HTTP_HOST=host)
    inactive_request.user = inactive_user
    inactive_request.session = inactive_client.session
    on_user_logged_in(sender=User, request=inactive_request, user=inactive_user)
    inactive_code_count = AuthorizationCode.objects.filter(provider=provider, user=inactive_user).count()
    inactive = inactive_client.get(
        "/application/o/authorize/?" + urlencode({{
            "client_id": {CLIENT_ID!r},
            "redirect_uri": callback,
            "response_type": "code",
            "scope": "openid inference offline_access",
            "state": "synthetic-inactive-state",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }}),
        secure=True,
        HTTP_HOST=host,
    )
    from authentik.flows.views.executor import SESSION_KEY_PLAN
    if isinstance(inactive, AccessDeniedResponse):
        assert inactive.policy_result is not None and not inactive.policy_result.passing
    else:
        assert inactive.status_code == 302
        assert urlsplit(inactive["Location"]).path == reverse("authentik_flows:default-authentication")
        assert SESSION_KEY_PLAN not in inactive_client.session
        active_human_policy = user_policy_binding.policy
        inactive_result = active_human_policy.passes(PolicyRequest(inactive_user))
        active_result = active_human_policy.passes(PolicyRequest(user))
        assert inactive_result is not None and not inactive_result.passing
        assert active_result is not None and active_result.passing
    assert AuthorizationCode.objects.filter(provider=provider, user=inactive_user).count() == inactive_code_count
    from authentik.stages.consent.stage import SESSION_KEY_CONSENT_TOKEN
    executor_path = reverse("authentik_api:flow-executor", kwargs={{"flow_slug": "inference-authorization"}})
    executor_url = executor_path + "?" + urlencode({{"query": location.query}})
    stage = "authorization consent challenge"
    consent = client.get(executor_url, secure=True, HTTP_HOST=host)
    assert consent.status_code == 200
    consent_challenge = consent.json()
    assert consent_challenge["component"] == "ak-stage-consent"
    assert consent_challenge["token"] == client.session[SESSION_KEY_CONSENT_TOKEN]
    stage = "authorization consent and callback traversal"
    result = client.post(
        executor_url,
        {{"component": "ak-stage-consent", "token": consent_challenge["token"]}},
        content_type="application/json", secure=True, HTTP_HOST=host,
    )
    for _ in range(3):
        assert result.status_code in (200, 302)
        step = urlsplit(result["Location"] if result.status_code == 302 else result.json()["to"])
        if (step.scheme, step.netloc, step.path) == ("http", "127.0.0.1:43127", "/callback"):
            break
        assert step.scheme in ("", "https")
        assert step.netloc in ("", host)
        assert step.path == executor_path
        result = client.get(
            step.path + ("?" + step.query if step.query else ""),
            secure=True, HTTP_HOST=host,
        )
    else:
        raise AssertionError("authorization flow did not reach the fixed callback within three steps")
    callback_query = parse_qs(step.query)
    assert callback_query.get("state") == ["synthetic-state"]
    assert len(callback_query.get("code", [])) == 1
    code = callback_query["code"][0]

    # Native clients exchange and renew without the browser's authenticated cookies.
    public_client = Client()
    stage = "authorization-code exchange requires verifier"
    missing_verifier = public_client.post(
        "/application/o/token/",
        {{
            "grant_type": "authorization_code",
            "client_id": "agentgateway-inference",
            "redirect_uri": callback,
            "code": code,
        }},
        secure=True,
        HTTP_HOST=host,
    )
    assert missing_verifier.status_code == 400
    stage = "authorization-code exchange"
    token = public_client.post(
        "/application/o/token/",
        {{
            "grant_type": "authorization_code",
            "client_id": "agentgateway-inference",
            "redirect_uri": callback,
            "code": code,
            "code_verifier": verifier,
        }},
        secure=True,
        HTTP_HOST=host,
    )
    assert not token.wsgi_request.user.is_authenticated
    assert token.status_code == 200
    first = token.json()
    assert first["token_type"].lower() == "bearer"
    assert first.get("refresh_token")
    issuer = provider.get_issuer(valid.wsgi_request)
    key = provider.signing_key.public_key
    access = jwt.decode(
        first["access_token"], key, algorithms=["RS256"], audience="agentgateway-inference", issuer=issuer
    )
    identity = jwt.decode(
        first["id_token"], key, algorithms=["RS256"], audience="agentgateway-inference", issuer=issuer
    )
    assert access["sub"] == str(user.uuid) == identity["sub"]
    assert "exp" in access and "exp" in identity
    assert issuer == "https://authentik.example.test/application/o/inference/"
    assert access["azp"] == "agentgateway-inference" and access["uid"]
    assert "azp" not in identity and "uid" not in identity
    assert access["scope"] == "inference" == identity["scope"]
    assert jwt.get_unverified_header(first["access_token"])["alg"] == "RS256"
    assert jwt.get_unverified_header(first["id_token"])["alg"] == "RS256"

    stage = "refresh-token renewal"
    renewed = public_client.post(
        "/application/o/token/",
        {{
            "grant_type": "refresh_token",
            "client_id": "agentgateway-inference",
            "refresh_token": first["refresh_token"],
        }},
        secure=True,
        HTTP_HOST=host,
    )
    assert not renewed.wsgi_request.user.is_authenticated
    assert renewed.status_code == 200
    second = renewed.json()
    access2 = jwt.decode(
        second["access_token"], key, algorithms=["RS256"], audience="agentgateway-inference", issuer=issuer
    )
    assert access2["sub"] == access["sub"]
    assert "exp" in access2
    assert access2["scope"] == "inference"
    assert access2["azp"] == "agentgateway-inference" and access2["uid"] and access2["uid"] != access["uid"]
    assert second.get("id_token") and second.get("refresh_token")
    assert second["refresh_token"] != first["refresh_token"]
    identity2 = jwt.decode(
        second["id_token"], key, algorithms=["RS256"], audience="agentgateway-inference", issuer=issuer
    )
    assert identity2["sub"] == access2["sub"]
    assert "exp" in identity2
    assert identity2["scope"] == "inference"
    assert "azp" not in identity2 and "uid" not in identity2

    stage = "public client refresh-token revocation response"
    public_revoke = public_client.post(
        "/application/o/revoke/",
        {{"client_id": "agentgateway-inference", "token": second["refresh_token"]}},
        secure=True, HTTP_HOST=host,
    )
    assert public_revoke.status_code == 401
    assert public_revoke.json().get("error") == "invalid_client"
    stage = "synthetic provider-side refresh-token revocation"
    revoked_count = RefreshToken.objects.filter(provider=provider, token=second["refresh_token"]).update(revoked=True)
    assert revoked_count == 1
    stage = "revoked refresh-token renewal refusal"
    revoked_renewal = public_client.post(
        "/application/o/token/",
        {{
            "grant_type": "refresh_token",
            "client_id": "agentgateway-inference",
            "refresh_token": second["refresh_token"],
        }},
        secure=True,
        HTTP_HOST=host,
    )
    assert revoked_renewal.status_code == 400
    assert revoked_renewal.json().get("error") == "invalid_grant"

    prior = AuthorizationCode.objects.filter(provider=provider, user=user).count()
    stage = "plain PKCE refusal after warm cache"
    plain = auth_request(method="plain")
    assert isinstance(plain, AccessDeniedResponse)
    assert plain.policy_result is not None and not plain.policy_result.passing
    stage = "missing PKCE refusal after warm cache"
    missing = auth_request(include_challenge=False)
    assert isinstance(missing, AccessDeniedResponse)
    assert missing.policy_result is not None and not missing.policy_result.passing
    stage = "hybrid grant refusal"
    hybrid = auth_request(response_type="code token")
    assert isinstance(hybrid, AccessDeniedResponse)
    assert hybrid.policy_result is not None and not hybrid.policy_result.passing
    stage = "mismatched redirect refusal"
    mismatch = auth_request(redirect_uri=callback + "/other")
    assert mismatch.status_code == 400
    stage = "negative authorization code count"
    assert AuthorizationCode.objects.filter(provider=provider, user=user).count() == prior

    stage = "managed registration retirement"
    signing_key = provider.signing_key
    retirement_contents = {retired_rendered!r}.replace(
        "123e4567-e89b-42d3-a456-426614174000", str(app.pk),
    ).replace("[pk, 101]", "[pk, %d]" % provider.pk).replace(
        "[provider, 101]", "[provider, %d]" % provider.pk,
    ).replace("pk: 101", "pk: %d" % provider.pk)
    retirement = Importer.from_string(retirement_contents)
    valid_retirement, _ = retirement.validate()
    assert valid_retirement
    stage = "backchannel cascade refusal in preflight and the importer"
    dependent = Provider.objects.create(name="other-backchannel", backchannel_application=app, is_backchannel=True)
    assert retry_preflight(preflight_absent_actual)[0] == 3
    guarded = Importer.from_string(retirement_contents)
    assert guarded.validate()[0]
    assert guarded.apply()
    assert Application.objects.filter(pk=original_app_pk).exists()
    assert Provider.objects.filter(pk=original_provider_pk).exists()
    assert Provider.objects.filter(pk=dependent.pk).exists()
    dependent.delete()
    stage = "provider reassigned between preflight and deletion"
    try:
        with transaction.atomic():
            Application.objects.filter(pk=original_app_pk).update(provider=None)
            other = Application.objects.create(name="other", slug="other-app", provider=provider)
            moved = Importer.from_string(retirement_contents)
            assert moved.validate()[0]
            assert moved.apply()
            other.refresh_from_db()
            assert other.provider_id == original_provider_pk
            assert Provider.objects.filter(pk=original_provider_pk).exists()
            raise RollbackSyntheticChange
    except RollbackSyntheticChange:
        pass
    blueprint_path.write_text(retirement_contents)
    stage = "interrupted retirement"
    assert run_preflight(preflight_absent_actual)[0] == 3
    assert retry_preflight(preflight_absent_actual, "0" * 128)[0] == 3
    retry_code, retry_output = retry_preflight(preflight_absent_actual)
    assert retry_code == 0
    assert not retry_output.startswith("inference-record:")
    assert retry_output.startswith("inference-pending:")
    retirement_transition = hashlib.sha512(retry_output.strip().encode()).hexdigest()
    stage = "apply resumed retirement"
    apply_blueprint(str(blueprint_instance.pk))
    blueprint_instance.refresh_from_db()
    assert blueprint_instance.status == "successful"
    assert blueprint_instance.last_applied_hash == hashlib.sha512(retirement_contents.encode()).hexdigest()
    assert not Application.objects.filter(slug="inference").exists()
    assert not OAuth2Provider.objects.filter(client_id="agentgateway-inference").exists()
    stage = "applied retirement awaiting receipt"
    assert retry_preflight(preflight_absent_actual)[0] == 3
    assert retry_preflight(preflight_absent_actual, pending=retirement_transition)[0] == 0
    assert retry_preflight(preflight_absent_actual, pending=update_transition)[0] == 3
    assert retry_preflight(preflight_absent_actual, "0" * 128, pending=retirement_transition)[0] == 3
    stage = "repeat retirement preflight"
    absent_preflight, absent_output = confirm(preflight_absent_actual)
    assert absent_preflight == 0
    absent_checksum = hashlib.sha512(absent_output.strip().encode()).hexdigest()
    assert retry_preflight(preflight_absent_actual, absent_checksum)[0] == 0
    assert retry_preflight({preflight_active!r}, absent_checksum)[0] == 0
    stage = "renamed registration survivors are detected by reviewed primary key"
    for survivor in (
        Application.objects.create(pk=original_app_pk, name="moved", slug="renamed"),
        Provider.objects.create(pk=original_provider_pk, name="other-provider-name"),
    ):
        assert confirm(preflight_absent_actual)[0] == 3
        survivor.delete()
    stage = "same-name replacement preservation"
    replacement_importer = Importer.from_string({runtime_rendered!r})
    valid_replacement, _ = replacement_importer.validate()
    assert valid_replacement
    assert replacement_importer.apply()
    replacement_provider = OAuth2Provider.objects.get(client_id={CLIENT_ID!r})
    replacement_app = Application.objects.get(slug="inference")
    assert replacement_app.pk != original_app_pk
    assert replacement_provider.pk != original_provider_pk
    assert run_preflight(preflight_absent_actual)[0] == 3
    assert retry_preflight(preflight_absent_actual)[0] == 3
    assert retry_preflight({preflight_active!r}, absent_checksum)[0] == 3
    assert retry_preflight({preflight_active!r}, pending=retirement_transition)[0] == 3
    assert blueprint_path.read_text() == retirement_contents
    replay_contents = retirement_contents + "\\n# synthetic repeated retirement\\n"
    blueprint_path.write_text(replay_contents)
    apply_blueprint(str(blueprint_instance.pk))
    replacement_app.refresh_from_db()
    replacement_provider.refresh_from_db()
    blueprint_instance.refresh_from_db()
    assert blueprint_path.read_text() == replay_contents
    assert blueprint_instance.status == "successful"
    assert blueprint_instance.last_applied_hash == hashlib.sha512(replay_contents.encode()).hexdigest()
    assert replacement_app.slug == "inference"
    assert replacement_provider.name == "agentgateway-inference"
    assert signing_key.pk is not None and signing_key.__class__.objects.filter(pk=signing_key.pk).exists()
    assert User.objects.get(pk=user.pk).is_active

    print("offline Authentik OAuth proof passed")
except Exception as failure:
    import traceback
    print("FAIL_STAGE:" + stage)
    print("FAIL_TYPE:" + type(failure).__name__)
    if stage in ("read-only recovery discovery", "changed application-provider linkage refusal"):
        print("FAIL_REASON:" + str(failure))
    frame = traceback.extract_tb(failure.__traceback__)[-1]
    print("FAIL_LOCATION:%s:%d" % (frame.filename.rsplit("/", 1)[-1], frame.lineno))
    raise SystemExit(1)
'''
        proof = run(
            ["exec", "--interactive", server, "python3", "-c", "import sys; exec(sys.stdin.read())"],
            input_text=runtime,
            timeout=180,
        )
        # Pytest assertion rewriting would include unexpected provider output in failures.
        if proof.returncode or proof.stdout.splitlines() != ["offline Authentik OAuth proof passed"]:
            stages = re.findall(r'^ *stage = "([^"]+)"$', runtime, re.MULTILINE)
            lines = proof.stdout.splitlines()
            failed = next((name for name in stages if f"FAIL_STAGE:{name}" in lines), "unknown")
            details = " ".join(line for line in lines if line.startswith((
                "FAIL_TYPE:", "FAIL_LOCATION:", "FAIL_REASON:"
            )))
            pytest.fail(f"Offline Authentik OAuth proof failed at {failed}. {details}", pytrace=False)
    finally:
        primary_error = sys.exc_info()[1]
        cleanup_errors = []
        for name in reversed(started):
            try:
                podman.remove_container(name)
            except (RuntimeError, subprocess.TimeoutExpired):
                cleanup_errors.append(name)
        try:
            podman.remove_network(network)
        except (RuntimeError, subprocess.TimeoutExpired):
            cleanup_errors.append(network)
        if cleanup_errors:
            message = f"Isolated Authentik fixture cleanup failed for {cleanup_errors}"
            if primary_error is not None and hasattr(primary_error, "add_note"):
                primary_error.add_note(message)
            else:
                raise AssertionError(message)
