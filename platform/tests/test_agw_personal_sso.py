"""Trust and enrollment validation for personal Agentgateway SSO."""

import base64
import copy
import importlib.util
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import forgeries
import harness_sandbox
import pytest
import yaml
from agw_local_podman import local_podman
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from fake_http import DrainingHandler, serve
from test_agw_admin_identities import _ansible as _run_ansible
from test_agw_decision_route import BODY
from test_agw_decision_route import Backend as DecisionBackend
from test_agw_image_route import _recorder
from test_agw_stream_usage import IMAGE, _free_port
from test_agw_unified_provider import _inventory as _unified_inventory
from test_agw_unified_provider import _render_actual, _unified
from test_check_secrets_verdict import _verdict as _check_secrets_verdict

FILTER_PATH = Path(__file__).resolve().parents[1] / "playbooks/filter_plugins/agw_personal_sso.py"
SPEC = importlib.util.spec_from_file_location("agw_personal_sso", FILTER_PATH)
FILTER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FILTER)

SUBJECT = "550e8400-e29b-41d4-a716-446655440000"
ISSUER = "https://issuer.invalid/application/o/inference/"
ALICE_SUBJECT = "550e8400-e29b-41d4-a716-446655440000"
BOB_SUBJECT = "550e8400-e29b-41d4-a716-446655440001"
ALICE_KEY = "synthetic-alice-key-0123456789abcdef"
BOB_KEY = "synthetic-bob-key-0123456789abcdef"
SERVICE_KEY = "synthetic-service-key-0123456789abcdef"
POSTGRES_IMAGE = "docker.io/library/postgres:16-alpine"


def _b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@lru_cache
def _signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _certificate_for(signing_key):
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "synthetic issuer")])
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(signing_key.public_key())
        .serial_number(1)
        .not_valid_before(datetime(2020, 1, 1))
        .not_valid_after(datetime(2040, 1, 1))
        .sign(signing_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.DER)
    )


@lru_cache
def _jwks():
    signing_key = _signing_key()
    public_numbers = signing_key.public_key().public_numbers()
    certificate = _certificate_for(signing_key)
    return {
        "keys": [{
            "kty": "RSA",
            "kid": "0123456789abcdef0123456789abcdef",
            "alg": "RS256",
            "use": "sig",
            "n": _b64url(public_numbers.n.to_bytes((public_numbers.n.bit_length() + 7) // 8, "big")),
            "e": _b64url(public_numbers.e.to_bytes((public_numbers.e.bit_length() + 7) // 8, "big")),
            "x5c": [base64.b64encode(certificate).decode("ascii")],
            "x5t": _b64url(b"\x01" * 20),
            "x5t#S256": _b64url(b"\x02" * 32),
        }]
    }


def _public_jwks():
    fields = {"kty", "kid", "alg", "use", "n", "e"}
    return {"keys": [{key: value for key, value in _jwks()["keys"][0].items() if key in fields}]}


def _enrollment():
    return {
        "raw_admins": [{"username": "admin", "type": "user"}],
        "admin_identities": [{"name": "admin"}],
        "raw_members": [{"username": "alice", "group": "platform-developers"}],
        "member_identities": [{
            "username": "alice", "name": "alice", "group": "platform-developers", "tier": "developer"
        }],
        "member_tiers": {"platform-developers": "developer"},
        "clients": ["service-client"],
        "pools": ["pool-client"],
        "policies": {"admin": {}, "alice": {}},
        "tier_budgets": {"admin": 20000, "developer": 10000},
        "global_budget": 30000,
        "plaintext_keys": False,
    }


def _declaration():
    return {
        "enabled": True,
        "issuer": ISSUER,
        "audience": "agentgateway-inference",
        "jwks": copy.deepcopy(_jwks()),
        "subjects": [{"sub": SUBJECT, "identity": "alice"}],
    }


_DEFAULT = object()


def _validate(value=_DEFAULT, enrollment=None):
    if value is _DEFAULT:
        value = _declaration()
    if enrollment is None:
        enrollment = _enrollment()
    return FILTER.agw_personal_sso(value, enrollment)


def _inventory(tmp_path, *, include_definitions=True, **extra):
    tmp_path.mkdir(parents=True, exist_ok=True)
    output = tmp_path / "personal-sso.json"
    content = (
        "{{ {'sso': _agw_personal_sso, 'problems': _agw_personal_sso_problems, "
        "'definitions': _secret_definitions} | to_json }}"
        if include_definitions
        else "{{ {'sso': _agw_personal_sso, 'problems': _agw_personal_sso_problems} | to_json }}"
    )
    result = _run_ansible(
        tmp_path,
        {
            "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
            "agw_clients": ["service-client", "pool-client"],
            "agw_models": [{"name": "pooled", "pool_identity": "pool-client"}],
            "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
            "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
            "agw_rate_tokens_per_hour": 30000,
            **extra,
        },
        [{"ansible.builtin.copy": {
            "content": content,
            "dest": str(output),
        }}],
        host="gw-local",
    )
    return result, output


def _render_env(tmp_path, **extra):
    tmp_path.mkdir(parents=True, exist_ok=True)
    output = tmp_path / "agentgateway.env"
    host_vars = {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_clients": ["service-client", "pool-client"],
        "agw_models": [{"name": "pooled", "pool_identity": "pool-client"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_rate_tokens_per_hour": 30000,
        "agw_ui_enabled": False,
        "secrets": {
            "agw_db_password": "synthetic-db-password",
            "vllm_api_key": "synthetic-vllm-key",
            "client_alice": "synthetic-alice-key-0123456789abcdef",
            "client_service-client": "synthetic-service-key-0123456789abcdef",
            "client_pool-client": "synthetic-pool-key-0123456789abcdef",
        },
        **extra,
    }
    result = _run_ansible(
        tmp_path,
        host_vars,
        [{"ansible.builtin.template": {
            "src": str(FILTER_PATH.parents[2] / "services/agentgateway/deployment/templates/env.j2"),
            "dest": str(output),
        }}],
        host="gw-local",
    )
    return result, output


def _isolated_task(tmp_path, task, host_vars=None, *, extra_vars=None, play_vars=None, vars_file=True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    sentinel = tmp_path / "must-not-run"
    tasks = [task, {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}}]
    inv = tmp_path / "guard-inventory.yml"
    play = tmp_path / "guard-play.yml"
    inv.write_text(yaml.safe_dump({"all": {"hosts": {"gw-local": {
        "ansible_connection": "local", **(host_vars or {})
    }}}}))
    spec = {"hosts": "all", "gather_facts": False, "tasks": tasks, "vars": play_vars or {}}
    if vars_file:
        spec["vars_files"] = [str(FILTER_PATH.parents[1] / "vars/secret-declarations/agentgateway.yml")]
    play.write_text(yaml.safe_dump([spec]))
    argv = ["ansible-playbook", "-i", str(inv), str(play)]
    if extra_vars is not None:
        extras = tmp_path / "extra-vars.yml"
        extras.write_text(yaml.safe_dump(extra_vars))
        argv += ["-e", f"@{extras}"]
    result = harness_sandbox.run(
        argv,
        tmp_path,
        cwd=FILTER_PATH.parents[3],
        env=harness_sandbox.env_for(tmp_path),
    )
    return result, sentinel


def _valid_sso_inventory(**extra):
    return {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_clients": ["service-client"],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_rate_tokens_per_hour": 30000,
        "agw_personal_sso": _declaration(),
        **extra,
    }


@contextmanager
def _fake_openbao(stored, *, login_status=200, login_payload=None):
    requests = []
    token = "synthetic-openbao-token"
    role_id = "synthetic-openbao-role"
    secret_id = "synthetic-openbao-secret"

    class Handler(DrainingHandler):
        def log_message(self, *_args):
            pass

        def _json(self, payload, status=200):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            matched = payload == {"role_id": role_id, "secret_id": secret_id}
            requests.append((self.path, matched))
            if self.path != "/v1/auth/approle/login":
                self.send_error(404)
                return
            if not matched:
                self._json({"errors": ["synthetic rejection"]}, status=403)
                return
            self._json(login_payload if login_payload is not None else {"auth": {"client_token": token}},
                       status=login_status)

        def do_GET(self):
            requests.append((self.path, self.headers.get("X-Vault-Token") == token))
            if self.path != "/v1/secret/data/services/agentgateway":
                self.send_error(404)
                return
            self._json({"data": {"data": stored}})

    with serve(Handler) as url:
        yield url, requests, role_id, secret_id


def _clean_preflight(tmp_path, inventory, *, extra_vars=None, role_id="synthetic-openbao-role",
                     secret_id="synthetic-openbao-secret"):
    clean = FILTER_PATH.parents[1] / "clean-deploy-agentgateway.yml"
    play = copy.deepcopy(next(item for item in yaml.safe_load(clean.read_text())
                              if item.get("name") == "Clean agentgateway deployment"))
    sentinel = tmp_path / "cleanup-reached"
    play["vars_files"] = [str(clean.parent / path) for path in play.get("vars_files", [])]
    tasks = []
    for task in play["tasks"]:
        include = task.get("ansible.builtin.include_tasks", "")
        if include == "tasks/clean-service.yml":
            tasks.append({"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}})
        else:
            if include.startswith("tasks/"):
                task["ansible.builtin.include_tasks"] = str(clean.parent / include)
            tasks.append(task)
    play["tasks"] = tasks
    play_path = tmp_path / "clean-preflight.yml"
    inventory_path = tmp_path / "inventory.yml"
    play_path.write_text(yaml.safe_dump([play]))
    inventory_path.write_text(yaml.safe_dump({"all": {"children": {"agentgateway_svc": {"hosts": {
        "agentgateway-local": {
        "ansible_connection": "local", "service_name": "agentgateway", "agw_admin_identities_enabled": False,
        **inventory,
    }}}}}}))
    argv = ["ansible-playbook", "-i", str(inventory_path), str(play_path)]
    if extra_vars is not None:
        extras = tmp_path / "extra-vars.yml"
        extras.write_text(yaml.safe_dump(extra_vars))
        argv += ["-e", f"@{extras}"]
    env = harness_sandbox.env_for(tmp_path)
    env.update(BAO_ROLE_ID=role_id, BAO_SECRET_ID=secret_id)
    return harness_sandbox.run(argv, tmp_path, cwd=FILTER_PATH.parents[3], env=env), sentinel


@pytest.mark.parametrize("stored,accepted", [
    ({"client_alice": ALICE_KEY}, True),
    ({}, False),
], ids=["valid-key", "missing-key"])
def test_clean_preflight_checks_synthetic_stored_keys_before_cleanup(tmp_path, stored, accepted):
    with _fake_openbao(stored) as (url, requests, role_id, secret_id):
        inventory = {**_valid_sso_inventory(), "openbao_addr": url}
        result, sentinel = _clean_preflight(
            tmp_path, inventory, role_id=role_id, secret_id=secret_id,
            extra_vars={"confirm_reset": "agentgateway-local", "service_branch": "dev"},
        )

    assert (result.returncode == 0) is accepted, result.stdout + result.stderr
    assert sentinel.exists() is accepted
    if not accepted:
        assert "TASK [Validate enrolled personal SSO keys before cleanup]" in result.stdout
    assert [path for path, _ in requests] == [
        "/v1/auth/approle/login", "/v1/secret/data/services/agentgateway"
    ]
    assert all(matched for _, matched in requests)
    assert all(value not in result.stdout + result.stderr for value in (ALICE_KEY, role_id, secret_id,
                                                                         "synthetic-openbao-token"))


def test_clean_preflight_disabled_logs_in_without_reading_keys(tmp_path):
    with _fake_openbao({"client_alice": ALICE_KEY}) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {"agw_personal_sso": {"enabled": False}, "openbao_addr": url},
            role_id=role_id, secret_id=secret_id, extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert sentinel.exists()
    assert [path for path, _ in requests] == ["/v1/auth/approle/login"]
    assert all(matched for _, matched in requests)


def test_clean_preflight_omitted_sso_logs_in_without_reading_keys(tmp_path):
    with _fake_openbao({"client_alice": ALICE_KEY}) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {"openbao_addr": url}, role_id=role_id, secret_id=secret_id,
            extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert sentinel.exists()
    assert [path for path, _ in requests] == ["/v1/auth/approle/login"]
    assert all(matched for _, matched in requests)


@pytest.mark.parametrize("status,payload", [
    (403, {"errors": ["synthetic rejection"]}),
    (200, {}),
    (200, {"auth": {"client_token": "   "}}),
    (200, {"auth": {"client_token": 42}}),
], ids=["rejected", "missing-token", "blank-token", "non-string-token"])
def test_clean_preflight_requires_login_before_cleanup_even_without_personal_sso(tmp_path, status, payload):
    with _fake_openbao({}, login_status=status, login_payload=payload) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {"agw_personal_sso": {"enabled": False}, "openbao_addr": url},
            role_id=role_id, secret_id=secret_id, extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode != 0, result.stdout + result.stderr
    assert not sentinel.exists()
    assert [path for path, _ in requests] == ["/v1/auth/approle/login"]
    assert all(value not in result.stdout + result.stderr for value in (role_id, secret_id, "synthetic-openbao-token"))


def test_clean_preflight_rejects_unmatched_approle_credentials_before_cleanup(tmp_path):
    with _fake_openbao({}) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {"agw_personal_sso": {"enabled": False}, "openbao_addr": url},
            role_id="synthetic-wrong-role", secret_id=secret_id,
            extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode != 0, result.stdout + result.stderr
    assert not sentinel.exists()
    assert requests == [("/v1/auth/approle/login", False)]


def test_clean_preflight_requires_confirmation_before_openbao_or_cleanup(tmp_path):
    with _fake_openbao({"client_alice": ALICE_KEY}) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {**_valid_sso_inventory(), "openbao_addr": url}, role_id=role_id, secret_id=secret_id)
    assert result.returncode != 0
    assert "Refusing: pass -e confirm_reset=agentgateway-local" in result.stdout + result.stderr
    assert not requests and not sentinel.exists()


def test_clean_preflight_rejects_shared_extra_vars_before_cleanup(tmp_path):
    result, sentinel = _clean_preflight(
        tmp_path, {**_valid_sso_inventory(), "openbao_addr": "https://bao.invalid"},
        extra_vars={"confirm_reset": "agentgateway-local", "bao_role_id": "injected"})
    assert result.returncode != 0
    assert not sentinel.exists()
    assert "Personal SSO enrollment" in result.stdout + result.stderr


def test_clean_preflight_rejects_injected_declaration_before_cleanup(tmp_path):
    result, sentinel = _clean_preflight(
        tmp_path, {}, extra_vars={"confirm_reset": "agentgateway-local", "agw_personal_sso": {"enabled": False}})
    assert result.returncode != 0
    assert not sentinel.exists()
    assert "agw_personal_sso must be declared in inventory" in result.stdout + result.stderr


def test_clean_preflight_rejects_malformed_declaration_before_cleanup(tmp_path):
    with _fake_openbao({"client_alice": ALICE_KEY}) as (url, requests, role_id, secret_id):
        result, sentinel = _clean_preflight(
            tmp_path, {"agw_personal_sso": {"enabled": True, "issuer": "invalid"}, "openbao_addr": url},
            role_id=role_id, secret_id=secret_id, extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode != 0
    assert not sentinel.exists() and not requests
    assert "personal SSO declaration cannot be rendered" in result.stdout + result.stderr


def test_clean_preflight_rejects_unsafe_transport_before_cleanup(tmp_path):
    result, sentinel = _clean_preflight(
        tmp_path, {**_valid_sso_inventory(), "openbao_addr": "http://public.invalid"},
        extra_vars={"confirm_reset": "agentgateway-local"})
    assert result.returncode != 0
    assert not sentinel.exists()
    assert "Refusing to send secret material" in result.stdout + result.stderr


def _named_task(path, task_name, play_name=None):
    plays = yaml.safe_load(path.read_text())
    for play in plays:
        if play_name is not None and play.get("name") != play_name:
            continue
        tasks = list(play.get("tasks", []))
        while tasks:
            task = tasks.pop(0)
            if task.get("name") == task_name:
                include = task.get("ansible.builtin.include_tasks")
                if include:
                    nested = yaml.safe_load((path.parent / include).read_text()) or []
                    result = copy.deepcopy(nested[0])
                    if task.get("when"):
                        result["when"] = task["when"]
                    return result
                return copy.deepcopy(task)
            include = task.get("ansible.builtin.include_tasks")
            if include in {"tasks/agw-personal-inputs.yml", "tasks/agw-personal-keys.yml"}:
                included = path.parent / include
                tasks[0:0] = yaml.safe_load(included.read_text()) or []
    raise AssertionError(f"task not found: {task_name}")


def _bootstrap_guard(tmp_path, inventory_hosts, *, extra_vars=None):
    path = FILTER_PATH.parents[1] / "bootstrap-local-dev.yml"
    task = _named_task(path, "Refuse personal SSO in plaintext local bootstrap inventories")
    direct = _named_task(path, "Refuse agw_personal_sso as a command-line extra var")
    tmp_path.mkdir(parents=True, exist_ok=True)
    sentinel = tmp_path / "must-not-run"
    inv = tmp_path / "bootstrap-inventory.yml"
    play = tmp_path / "bootstrap-guard.yml"
    hosts = {name: {"ansible_connection": "local", **vars_} for name, vars_ in inventory_hosts.items()}
    inv.write_text(yaml.safe_dump({"all": {"hosts": hosts}}))
    play.write_text(yaml.safe_dump([{
        "hosts": "localhost",
        "gather_facts": False,
        "tasks": [direct, task, {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}}],
    }]))
    argv = ["ansible-playbook", "-i", str(inv), str(play)]
    if extra_vars is not None:
        extras = tmp_path / "extra-vars.yml"
        extras.write_text(yaml.safe_dump(extra_vars))
        argv += ["-e", f"@{extras}"]
    result = harness_sandbox.run(argv, tmp_path, cwd=FILTER_PATH.parents[3], env=harness_sandbox.env_for(tmp_path))
    return result, sentinel


@pytest.mark.parametrize(
    "path,play_name",
    [
        (FILTER_PATH.parents[1] / "deploy-agentgateway.yml", "Phase 1: Place repo + manage agentgateway secrets"),
        (FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml", "Rotate or revoke one agentgateway client key"),
    ],
    ids=["deploy", "key-management"],
)
@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(forgery.values[0], id=f"{declaration['enabled']}-{forgery.id}")
        for declaration in ({"enabled": False}, {"enabled": True})
        for forgery in forgeries.templated_forgeries(
            "agw_personal_sso", {"enabled": not declaration["enabled"]}, declaration
        )
    ],
)
def test_direct_personal_sso_extra_var_is_refused_even_when_disabled(tmp_path, path, play_name, forge):
    task = _named_task(path, "Refuse agw_personal_sso as a command-line extra var", play_name)
    result, sentinel = _isolated_task(
        tmp_path,
        task,
        host_vars=_valid_sso_inventory(agw_personal_sso={"enabled": False}),
        extra_vars=json.loads(forge(tmp_path)),
    )

    assert result.returncode != 0
    assert not sentinel.exists()
    assert "agw_personal_sso must be declared in inventory" in result.stdout + result.stderr


@pytest.mark.parametrize(
    "path,play_name",
    [
        (FILTER_PATH.parents[1] / "deploy-agentgateway.yml", "Phase 1: Place repo + manage agentgateway secrets"),
        (FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml", "Rotate or revoke one agentgateway client key"),
    ],
    ids=["deploy", "key-management"],
)
@pytest.mark.parametrize(
    "extra_vars",
    [
        {"agw_group_members": []},
        {"agw_client_policies": {}},
        {"agw_models": [{"name": "synthetic-model"}]},
        {"platform_admins": []},
        {"secrets": {"client_alice": "synthetic-forged-key"}},
        {"openbao_addr": "https://synthetic.invalid"},
        {"service_name": "forged-service"},
        {"client_alice": "synthetic-forged-key"},
    ],
    ids=["enrollment", "budget", "models", "admins", "secrets", "secret-source", "credential-path", "direct-key"],
)
def test_enabled_sso_rejects_extra_vars_that_override_enrollment_or_keys(tmp_path, path, play_name, extra_vars):
    task = _named_task(path, "Refuse extra vars that can override enrolled personal SSO inputs", play_name)
    result, sentinel = _isolated_task(tmp_path, task, _valid_sso_inventory(), extra_vars=extra_vars)

    assert result.returncode != 0
    assert not sentinel.exists()
    assert "must come from inventory and OpenBao" in result.stdout + result.stderr
    assert "synthetic-forged-key" not in result.stdout + result.stderr


def test_absent_sso_allows_ordinary_key_management_extra_vars(tmp_path):
    path = FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml"
    task = _named_task(path, "Refuse extra vars that can override enrolled personal SSO inputs",
                       "Rotate or revoke one agentgateway client key")
    inventory = _valid_sso_inventory()
    inventory.pop("agw_personal_sso")
    result, sentinel = _isolated_task(
        tmp_path,
        task,
        inventory,
        extra_vars={"client": "alice", "action": "rotate"},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sentinel.exists()


@pytest.mark.parametrize(
    "path,play_name",
    [
        (FILTER_PATH.parents[1] / "deploy-agentgateway.yml", "Phase 1: Place repo + manage agentgateway secrets"),
        (FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml", "Rotate or revoke one agentgateway client key"),
    ],
    ids=["deploy", "key-management"],
)
def test_exact_unproven_verification_flag_is_allowed_but_prefix_is_not(tmp_path, path, play_name):
    task = _named_task(path, "Refuse extra vars that can override enrolled personal SSO inputs", play_name)
    accepted, accepted_sentinel = _isolated_task(
        tmp_path / "accepted", task, _valid_sso_inventory(),
        extra_vars={"agw_verify_allow_unproven": True},
    )
    refused, refused_sentinel = _isolated_task(
        tmp_path / "refused", task, _valid_sso_inventory(),
        extra_vars={"agw_verify_allow_unproven_suffix": True},
    )

    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert accepted_sentinel.exists()
    assert refused.returncode != 0
    assert not refused_sentinel.exists()


@pytest.mark.parametrize(
    "path,play_name,task_name",
    [
        (
            FILTER_PATH.parents[1] / "deploy-agentgateway.yml",
            "Phase 1: Place repo + manage agentgateway secrets",
            "Refuse malformed personal SSO declaration",
        ),
        (
            FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml",
            "Rotate or revoke one agentgateway client key",
            "Refuse malformed personal SSO declaration before key rotation",
        ),
    ],
    ids=["deploy", "key-management"],
)
def test_malformed_personal_sso_declaration_stops_before_following_mutation(tmp_path, path, play_name, task_name):
    task = _named_task(path, task_name, play_name)
    result, sentinel = _isolated_task(
        tmp_path,
        task,
        _valid_sso_inventory(agw_personal_sso={"enabled": True}),
    )

    assert result.returncode != 0
    assert not sentinel.exists()
    assert "invalid agw_personal_sso declaration" in result.stdout + result.stderr


@pytest.mark.parametrize(
    "budget_override",
    [
        {"agw_client_policies": {"alice": {"tokens_per_hour": 1 << 96}}},
        {"agw_client_policies": {}, "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 1 << 96}},
        {"agw_rate_tokens_per_hour": 1 << 96},
    ],
    ids=["explicit-budget", "tier-budget", "global-budget"],
)
def test_unrepresentable_budget_stops_before_key_management_mutation(tmp_path, budget_override):
    path = FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml"
    task = _named_task(
        path,
        "Refuse malformed personal SSO declaration before key rotation",
        "Rotate or revoke one agentgateway client key",
    )
    result, sentinel = _isolated_task(
        tmp_path,
        task,
        _valid_sso_inventory(**budget_override),
    )

    assert result.returncode != 0
    assert not sentinel.exists()
    assert "invalid agw_personal_sso declaration" in result.stdout + result.stderr


@pytest.mark.parametrize(
    "stored",
    [
        {},
        {"client_alice": "synthetic key with spaces"},
        {"client_alice": "synthetic-${SECRET}-key"},
        {"client_alice": "synthetic-duplicate-key", "unrelated": "synthetic-duplicate-key"},
    ],
    ids=["missing", "spaces", "interpolation", "duplicate"],
)
def test_key_management_actual_preflight_assert_rejects_bad_stored_personal_keys(tmp_path, stored):
    path = FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml"
    plays = yaml.safe_load(path.read_text())
    play = next(play for play in plays if play.get("name") == "Rotate or revoke one agentgateway client key")
    block = next(
        task for task in play["tasks"]
        if task.get("name") == "Validate stored unified provider credentials before changing a client key"
    )
    task = copy.deepcopy(next(
        item for item in block["block"]
        if item.get("name") == "Require enrolled personal keys before changing a client key"
    ))
    task["vars"] = {"_existing": stored}
    result, sentinel = _isolated_task(tmp_path, task, _valid_sso_inventory())

    assert result.returncode != 0
    assert not sentinel.exists()
    assert all(value not in result.stdout + result.stderr for value in stored.values())


@pytest.mark.parametrize(
    "stored,accepted",
    [
        ({"client_alice": "synthetic-openbao-key-0123456789abcdef"}, True),
        ({}, False),
    ],
    ids=["valid-response", "missing-personal-key"],
)
def test_deploy_openbao_preflight_block_gates_placement(tmp_path, stored, accepted):
    path = FILTER_PATH.parents[1] / "deploy-agentgateway.yml"
    task = _named_task(
        path,
        "Validate enrolled personal SSO keys before gateway placement",
        "Phase 1: Place repo + manage agentgateway secrets",
    )
    inventory = _valid_sso_inventory(service_name="agentgateway")
    with _fake_openbao(stored) as (url, requests, role_id, secret_id):
        result, sentinel = _isolated_task(
            tmp_path,
            task,
            inventory,
            play_vars={"_bao_url": url, "_bao_role_id": role_id, "_bao_secret_id": secret_id},
        )

    assert [path for path, _ in requests] == [
        "/v1/auth/approle/login",
        "/v1/secret/data/services/agentgateway",
    ]
    assert all(token_matched for _, token_matched in requests)
    assert (result.returncode == 0) is accepted
    assert sentinel.exists() is accepted
    output = result.stdout + result.stderr
    assert all(value not in output for value in (
        "synthetic-openbao-key-0123456789abcdef", role_id, secret_id, "synthetic-openbao-token",
    ))


def test_key_management_actual_preflight_assert_skips_stored_sso_check_when_disabled(tmp_path):
    path = FILTER_PATH.parents[1] / "manage-agentgateway-client-key.yml"
    plays = yaml.safe_load(path.read_text())
    play = next(play for play in plays if play.get("name") == "Rotate or revoke one agentgateway client key")
    block = next(
        task for task in play["tasks"]
        if task.get("name") == "Validate stored unified provider credentials before changing a client key"
    )
    task = copy.deepcopy(next(
        item for item in block["block"]
        if item.get("name") == "Require enrolled personal keys before changing a client key"
    ))
    task["vars"] = {"_existing": {}}
    result, sentinel = _isolated_task(
        tmp_path,
        task,
        {"agw_personal_sso": {"enabled": False}},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sentinel.exists()


@pytest.mark.parametrize("host", ["local", "agentgateway-local"])
@pytest.mark.parametrize(
    "value",
    [True, {"enabled": True}, {"enabled": 0}, None, {"enabled": False, "extra": "synthetic"}],
    ids=["boolean", "enabled", "integer-is-not-false", "null", "extra-field"],
)
def test_plaintext_bootstrap_rejects_enabled_or_malformed_inventory_sso(tmp_path, host, value):
    result, sentinel = _bootstrap_guard(tmp_path, {"localhost": {}, host: {"agw_personal_sso": value}})

    assert result.returncode != 0
    assert not sentinel.exists()


def test_plaintext_bootstrap_accepts_absent_and_explicitly_disabled_inventory_sso(tmp_path):
    result, sentinel = _bootstrap_guard(
        tmp_path,
        {"localhost": {}, "local": {"agw_personal_sso": {"enabled": False}},
         "agentgateway-local": {"agw_personal_sso": {"enabled": False}}},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert sentinel.exists()


def test_plaintext_bootstrap_rejects_even_disabled_personal_sso_extra_var(tmp_path):
    result, sentinel = _bootstrap_guard(
        tmp_path, {"localhost": {}}, extra_vars={"agw_personal_sso": {"enabled": False}}
    )

    assert result.returncode != 0
    assert not sentinel.exists()


@pytest.mark.parametrize(
    "check_name,keep_name,stats_name",
    [
        (
            "Does the interrupted run's staged copy carry a raw client key or JWT trust?",
            "Keep the interrupted run's staged copy as config.yaml.previous",
            "_cfg_before",
        ),
        (
            "Does the staged copy carry a raw client key or JWT trust?",
            "Keep the replaced config as config.yaml.previous (only when the render changed it)",
            "_cfg_after",
        ),
    ],
    ids=["interrupted-before-render", "staged-after-render"],
)
def test_jwt_bearing_replaced_config_is_never_promoted_to_previous(tmp_path, check_name, keep_name, stats_name):
    path = FILTER_PATH.parents[1] / "deploy-agentgateway.yml"
    d = tmp_path / "deploy"
    d.mkdir()
    (d / "config.yaml").write_text("llm: {}\n")
    replaced = d / "config.yaml.replaced"
    replaced.write_text("jwtAuth:\n  issuer: https://issuer.invalid/application/o/inference/\n")
    phase_name = "Phase 1: Place repo + manage agentgateway secrets"
    check = _named_task(path, check_name, phase_name)
    keep = _named_task(path, keep_name, phase_name)
    stats = {"results": [
        {"stat": {"exists": True, "checksum": "new-config"}},
        {"stat": {"exists": True, "checksum": "old-config"}},
    ]}
    inv = tmp_path / "rollback-inventory.yml"
    play = tmp_path / "rollback-guard.yml"
    inv.write_text(yaml.safe_dump({"all": {"hosts": {"gw-local": {"ansible_connection": "local"}}}}))
    play.write_text(yaml.safe_dump([{
        "hosts": "all", "gather_facts": False,
        "vars": {"_deploy_dir": str(d), "_keep_previous": True, stats_name: stats},
        "tasks": [check, keep],
    }]))

    result = harness_sandbox.run(
        ["ansible-playbook", "-i", str(inv), str(play)],
        tmp_path,
        cwd=FILTER_PATH.parents[3],
        env=harness_sandbox.env_for(tmp_path),
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert replaced.exists()
    assert not (d / "config.yaml.previous").exists()


def test_absent_inventory_default_is_explicitly_disabled():
    assert FILTER.agw_personal_sso({"enabled": False}, object()) == {"enabled": False}


def test_valid_declaration_returns_only_sanitized_public_configuration():
    declaration = _declaration()

    result = _validate(declaration)

    assert result == {
        "enabled": True,
        "issuer": ISSUER,
        "audience": "agentgateway-inference",
        "jwks": _public_jwks(),
        "subjects": [{"sub": SUBJECT, "identity": "alice"}],
    }
    assert set(result) == {"enabled", "issuer", "audience", "jwks", "subjects"}


def test_real_inventory_keeps_absent_and_disabled_sso_out_of_key_definitions(tmp_path):
    absent, absent_output = _inventory(tmp_path / "absent")
    disabled, disabled_output = _inventory(tmp_path / "disabled", agw_personal_sso={"enabled": False})

    assert absent.returncode == disabled.returncode == 0, (
        absent.stdout + absent.stderr + disabled.stdout + disabled.stderr
    )
    absent_data = json.loads(absent_output.read_text())
    disabled_data = json.loads(disabled_output.read_text())
    assert absent_data == disabled_data
    assert absent_data["sso"] == {"enabled": False}
    assert next(item for item in absent_data["definitions"] if item["name"] == "client_alice")["type"] == "random"


def test_real_inventory_maps_enabled_sso_to_an_existing_client_key(tmp_path):
    key = "synthetic-alice-key-0123456789abcdef"
    result, output = _inventory(
        tmp_path,
        agw_personal_sso=_declaration(),
        _existing={"client_alice": key, "unrelated": "synthetic-other-value"},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(output.read_text())
    assert data["sso"]["subjects"] == [{"sub": SUBJECT, "identity": "alice"}]
    alice_key = next(item for item in data["definitions"] if item["name"] == "client_alice")
    assert alice_key["type"] == "existing"


@pytest.mark.parametrize("stored", [
    {},
    {"client_alice": "synthetic key with spaces"},
    {"client_alice": "synthetic-${SECRET}-key"},
    {"client_alice": "synthetic-duplicate-key", "unrelated": "synthetic-duplicate-key"},
])
def test_bad_stored_personal_keys_stop_before_following_mutation(tmp_path, stored):
    host_vars = {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_personal_sso": _declaration(),
        "_existing": stored,
    }
    result, sentinel = _isolated_task(
        tmp_path,
        {"ansible.builtin.set_fact": {"definitions": "{{ _secret_definitions }}"}},
        host_vars=host_vars,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0 and "Invalid personal SSO declaration or stored client keys" in output
    assert not sentinel.exists()
    assert all(
        value not in output
        for value in ["synthetic key with spaces", "synthetic-${SECRET}-key", "synthetic-duplicate-key"]
    )


@pytest.mark.parametrize(
    "forge",
    forgeries.templated_forgeries("secrets", {}, {"client_alice": "synthetic-forged-render-key"}),
)
def test_forged_render_values_cannot_mask_a_missing_stored_personal_key(tmp_path, forge):
    host_vars = {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_personal_sso": _declaration(),
        "_existing": {},
        **json.loads(forge(tmp_path)),
    }
    result, sentinel = _isolated_task(
        tmp_path,
        {"ansible.builtin.set_fact": {"definitions": "{{ _secret_definitions }}"}},
        host_vars=host_vars,
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0 and "Invalid personal SSO declaration or stored client keys" in output
    assert not sentinel.exists()
    assert "synthetic-forged-render-key" not in result.stdout + result.stderr


def test_real_env_render_emits_one_reference_per_enabled_subject(tmp_path):
    result, output = _render_env(tmp_path, agw_personal_sso=_declaration())

    assert result.returncode == 0, result.stdout + result.stderr
    rendered = output.read_text()
    assert rendered.count("AGW_SSO_KEY_ALICE=") == 1
    assert "AGW_SSO_KEY_ALICE=synthetic-alice-key-0123456789abcdef" in rendered
    assert "AGW_SSO_KEY_SERVICE_CLIENT=" not in rendered


@pytest.mark.parametrize("client_key", [None, "synthetic value with spaces", "synthetic-${SECRET}-key"])
def test_real_env_render_rejects_missing_or_unsafe_personal_key(tmp_path, client_key):
    secrets = {
        "agw_db_password": "synthetic-db-password",
        "vllm_api_key": "synthetic-vllm-key",
        "client_service-client": "synthetic-service-key-0123456789abcdef",
        "client_pool-client": "synthetic-pool-key-0123456789abcdef",
    }
    if client_key is not None:
        secrets["client_alice"] = client_key
    result, output = _render_env(tmp_path, agw_personal_sso=_declaration(), secrets=secrets)

    command_output = result.stdout + result.stderr
    assert result.returncode != 0 and "Invalid personal SSO declaration or stored client keys" in command_output
    assert not output.exists()
    assert all(value not in command_output for value in ["synthetic value with spaces", "synthetic-${SECRET}-key"])


@pytest.mark.parametrize("port", [4004, 4005])
def test_unified_listener_ports_are_reserved_from_loopback_and_local_upstreams(tmp_path, port):
    personal = {
        "agw_personal_sso": _declaration(),
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 1000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
    }
    upstream = _unified_inventory(
        tmp_path,
        _unified(agw_upstream_base_url=f"http://127.0.0.1:{port}/v1", **personal),
    )

    assert any(
        "agw_upstream_base_url must not target a gateway listener" in problem for problem in upstream["problems"]
    )


@pytest.mark.parametrize("port", [4004, 4005])
def test_personal_sso_reserves_private_ports_without_unified_mode(tmp_path, port):
    result, output = _inventory(
        tmp_path,
        include_definitions=False,
        agw_personal_sso=_declaration(),
        agw_loopback_port=port,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert any("private SSO listeners" in problem for problem in json.loads(output.read_text())["problems"])


def test_unified_listener_port_is_available_to_personal_loopback_when_unified_is_off(tmp_path):
    result, output = _inventory(
        tmp_path,
        include_definitions=False,
        agw_personal_sso=_declaration(),
        agw_loopback_port=4003,
        agw_unified_provider_enabled=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    problems = json.loads(output.read_text())["problems"]
    assert not any("agw_loopback_port" in problem for problem in problems)


def test_real_env_render_keeps_absent_and_disabled_output_byte_stable(tmp_path):
    absent_dir = tmp_path / "absent"
    disabled_dir = tmp_path / "disabled"
    absent_dir.mkdir()
    disabled_dir.mkdir()
    absent, absent_output = _render_env(absent_dir)
    disabled, disabled_output = _render_env(disabled_dir, agw_personal_sso={"enabled": False})

    assert absent.returncode == disabled.returncode == 0, (
        absent.stdout + absent.stderr + disabled.stdout + disabled.stderr
    )
    assert absent_output.read_bytes() == disabled_output.read_bytes()


def test_direct_env_render_rejects_opt_in_without_shared_declarations(tmp_path):
    output = tmp_path / "direct.env"
    result, _ = _isolated_task(
        tmp_path,
        {"ansible.builtin.template": {"src": str(
            FILTER_PATH.parents[2] / "services/agentgateway/deployment/templates/env.j2"
        ), "dest": str(output)}},
        host_vars={"agw_personal_sso": _declaration()},
        vars_file=False,
    )

    assert result.returncode != 0 and "Invalid personal SSO declaration" in result.stdout + result.stderr
    assert not output.exists()


@pytest.mark.parametrize("value", [
    None,
    [],
    "enabled",
    {"enabled": "true"},
    {"enabled": 1},
    {"enabled": False, "issuer": "https://secret.invalid"},
    {"enabled": True},
    {"enabled": True, "extra": "sensitive-input-marker"},
])
def test_malformed_opt_in_declarations_fail_with_constant_message(value):
    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$") as error:
        _validate(value)

    assert "sensitive-input-marker" not in str(error.value)


@pytest.mark.parametrize("issuer", [
    "http://issuer.invalid/application/o/inference/",
    "https://user:" + "pass@issuer.invalid/application/o/inference/",
    "https://user@issuer.invalid/application/o/inference/",
    "https://@issuer.invalid/application/o/inference/",
    "https://issuer.invalid/application/o/inference",
    "https://issuer.invalid/application/o/inference/?query=1",
    "https://issuer.invalid/application/o/inference/?",
    "https://issuer.invalid/application/o/inference/#fragment",
    "https://issuer.invalid/application/o/inference/#",
    "https://issuer.invalid/application/o/other/",
    "https://-issuer.invalid/application/o/inference/",
    "https://issuer.invalid/application/o/inference/%2e%2e/",
    "https://issuer.invalid:443/application/o/inference/",
    "https://issuer.invalid:08443/application/o/inference/",
    "https://issuer.invalid:/application/o/inference/",
    "https://issuer.invalid:0/application/o/inference/",
    " https://issuer.invalid/application/o/inference/",
    7,
])
def test_issuer_must_be_an_unambiguous_inference_https_url(issuer):
    declaration = _declaration()
    declaration["issuer"] = issuer

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration)


def test_audience_must_be_the_expected_public_client():
    declaration = _declaration()
    declaration["audience"] = "another-client"

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration)


def test_enabled_must_be_the_boolean_true():
    declaration = _declaration()
    declaration["enabled"] = "true"

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration)


def test_issuer_allows_an_explicit_nondefault_https_port():
    declaration = _declaration()
    declaration["issuer"] = "https://issuer.invalid:8443/application/o/inference/"

    assert _validate(declaration)["issuer"] == declaration["issuer"]


@pytest.mark.parametrize("change", [
    lambda jwks: jwks.update(extra="private-input-marker"),
    lambda jwks: jwks.update(keys=()),
    lambda jwks: jwks.update(keys=[{"kty": "RSA", "kid": "0123456789abcdef0123456789abcdef", "alg": "RS256",
                                  "use": "sig", "n": "AQ", "e": "Aw"}]),
    lambda jwks: jwks["keys"][0].update(d="private-input-marker"),
    lambda jwks: jwks["keys"][0].update(x5u="https://keys.invalid/jwks"),
    lambda jwks: jwks["keys"][0].update(jku="https://keys.invalid/jwks"),
    lambda jwks: jwks["keys"][0].update(alg="HS256"),
    lambda jwks: jwks["keys"][0].update(use="enc"),
    lambda jwks: jwks["keys"].append(dict(jwks["keys"][0])),
    lambda jwks: jwks["keys"][0].update(kid="unsafe kid"),
    lambda jwks: jwks["keys"][0].update(kid="short"),
    lambda jwks: jwks["keys"][0].update(n=23),
    lambda jwks: jwks["keys"][0].update(n=_b64url((1 << 2047).to_bytes(256, "big"))),
    lambda jwks: jwks["keys"][0].update(e=_b64url((2).to_bytes(1, "big"))),
    lambda jwks: jwks["keys"][0].update(x5c="not-a-chain"),
    lambda jwks: jwks["keys"][0].update(x5c={"0": "synthetic-certificate"}),
    lambda jwks: jwks["keys"][0].update(x5c=[]),
    lambda jwks: jwks["keys"][0].update(x5c=[123]),
    lambda jwks: jwks["keys"][0].update(x5c=["AA==", "AA=="]),
    lambda jwks: jwks["keys"][0].update(x5c=jwks["keys"][0]["x5c"] * 2),
    lambda jwks: jwks["keys"][0].update(
        x5c=[base64.b64encode(
            _certificate_for(rsa.generate_private_key(public_exponent=65537, key_size=2048))
        ).decode("ascii")]
    ),
    lambda jwks: jwks["keys"][0].update(x5c=[base64.b64encode(b"\x30\x03\x02\x01\x01").decode("ascii")]),
    lambda jwks: jwks["keys"][0].update(x5t="not-a-thumbprint"),
    lambda jwks: jwks["keys"][0].update(x5t=_b64url(b"\x01" * 19)),
    lambda jwks: jwks["keys"][0].update(**{"x5t#S256": 32}),
    lambda jwks: jwks["keys"][0].update(**{"x5t#S256": _b64url(b"\x02" * 31)}),
])
def test_jwks_must_contain_only_unique_valid_public_rs256_signing_keys(change):
    declaration = _declaration()
    change(declaration["jwks"])

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$") as error:
        _validate(declaration)

    assert "private-input-marker" not in str(error.value)


@pytest.mark.parametrize("subjects", [
    None,
    "not-a-list",
    [{"sub": SUBJECT, "identity": "alice", "email": "private@example.invalid"}],
    [{"sub": SUBJECT.upper(), "identity": "alice"}],
    [{"sub": "00000000-0000-0000-0000-000000000000", "identity": "alice"}],
    [{"sub": SUBJECT, "identity": "legacy-shared"}],
    [{"sub": SUBJECT, "identity": "mcp-self"}],
    [{"sub": SUBJECT, "identity": "service-client"}],
    [{"sub": SUBJECT, "identity": "pool-client"}],
    [{"sub": SUBJECT, "identity": "missing-person"}],
    [{"sub": SUBJECT, "identity": "Alice"}],
    [{"sub": SUBJECT, "identity": 23}],
    [{"sub": SUBJECT, "identity": "alice"}, {"sub": SUBJECT, "identity": "admin"}],
    [{"sub": SUBJECT, "identity": "alice"}, {"sub": "550e8400-e29b-41d4-a716-446655440001", "identity": "alice"}],
])
def test_subject_rows_require_unique_canonical_subjects_for_enrolled_people(subjects):
    declaration = _declaration()
    declaration["subjects"] = subjects

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration)


@pytest.mark.parametrize("change", [
    lambda enrollment: enrollment.update(raw_admins="not-a-list"),
    lambda enrollment: enrollment.update(raw_admins=[{"username": "admin", "type": "unexpected"}]),
    lambda enrollment: enrollment.update(raw_admins=[{"username": "admin", "agw_identity": []}]),
    lambda enrollment: enrollment.update(raw_admins=[{"username": "admin", "type": "user"},
                                                      {"username": "admin", "type": "user",
                                                       "agw_identity": "admin-two"}],
                                         admin_identities=[{"name": "admin"}, {"name": "admin-two"}]),
    lambda enrollment: enrollment.update(raw_members="not-a-list"),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "unknown"}],
                                         member_identities=[{"username": "alice", "name": "alice", "group": "unknown",
                                                             "tier": "developer"}]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers",
                                                        "type": "service_account"}]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers",
                                                        "agw_identity": []}]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers"},
                                                      {"username": "alice", "group": "platform-developers"}]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers"},
                                                      {"username": "alice", "group": "platform-developers",
                                                       "agw_identity": "alice-two"}],
                                         member_identities=[
                                             {"username": "alice", "name": "alice", "group": "platform-developers",
                                              "tier": "developer"},
                                             {"username": "alice", "name": "alice-two", "group": "platform-developers",
                                              "tier": "developer"},
                                         ]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers",
                                                      "agw_identity": "different"}]),
    lambda enrollment: enrollment.update(raw_members=[{"username": "alice", "group": "platform-developers"},
                                                      {"username": "other", "group": "platform-developers",
                                                       "agw_identity": "alice"}],
                                         member_identities=[
                                             {"username": "alice", "name": "alice", "group": "platform-developers",
                                              "tier": "developer"},
                                             {"username": "other", "name": "alice", "group": "platform-developers",
                                              "tier": "developer"},
                                         ]),
    lambda enrollment: enrollment.update(admin_identities=[{"name": "alice"}]),
    lambda enrollment: enrollment.update(clients="service-client"),
    lambda enrollment: enrollment.update(pools={"pool-client"}),
    lambda enrollment: enrollment.update(plaintext_keys=True),
    lambda enrollment: enrollment.update(policies={"alice": {"tokens_per_hour": 0}}),
    lambda enrollment: enrollment.update(policies={"alice": {"tokens_per_hour": "unbounded"}}),
    lambda enrollment: enrollment.update(tier_budgets={"developer": 0}),
    lambda enrollment: enrollment.update(global_budget=-1),
    lambda enrollment: enrollment.update(policies={"alice": {"tokens_per_hour": 1 << 96}}),
    lambda enrollment: enrollment.update(tier_budgets={"developer": 1 << 96}),
    lambda enrollment: enrollment.update(global_budget=1 << 96),
])
def test_malformed_or_unbudgeted_enrollment_fails_closed(change):
    enrollment = _enrollment()
    declaration = _declaration()
    change(enrollment)

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$") as error:
        _validate(declaration, enrollment)

    assert "alice" not in str(error.value)


def test_enrollment_context_rejects_unrecognized_fields():
    enrollment = _enrollment()
    enrollment["unexpected"] = "private-input-marker"

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$") as error:
        _validate(enrollment=enrollment)

    assert "private-input-marker" not in str(error.value)


def test_personal_identity_uses_its_explicit_per_identity_budget():
    enrollment = _enrollment()
    enrollment["policies"]["alice"] = {"tokens_per_hour": 1234}

    assert _validate(enrollment=enrollment)["enabled"] is True


def test_personal_identity_accepts_the_maximum_supported_budget():
    enrollment = _enrollment()
    enrollment["policies"]["alice"] = {"tokens_per_hour": (1 << 96) - 1}

    assert _validate(enrollment=enrollment)["enabled"] is True


def test_personal_identity_uses_its_member_tier_budget():
    enrollment = _enrollment()
    enrollment["tier_budgets"]["developer"] = 2345

    assert _validate(enrollment=enrollment)["enabled"] is True


def test_personal_identity_uses_the_global_budget_when_no_tier_budget_exists():
    enrollment = _enrollment()
    enrollment["tier_budgets"] = {}

    assert _validate(enrollment=enrollment)["enabled"] is True


def test_personal_admin_identity_uses_the_admin_tier_budget():
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "admin"}]

    assert _validate(declaration)["subjects"] == [{"sub": SUBJECT, "identity": "admin"}]


def test_personal_admin_must_match_its_raw_declaration():
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "admin"}]
    enrollment = _enrollment()
    enrollment["admin_identities"] = [{"name": "other-admin"}]

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def test_personal_admin_requires_a_valid_admin_tier_budget():
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "admin"}]
    enrollment = _enrollment()
    enrollment["tier_budgets"]["admin"] = 0

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def test_personal_admin_rejects_a_policy_tier_override():
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "admin"}]
    enrollment = _enrollment()
    enrollment["policies"]["admin"] = {"tier": "developer"}

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def test_service_account_is_not_a_personal_admin_identity():
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "bot"}]
    enrollment = _enrollment()
    enrollment["raw_admins"].append({"username": "bot", "type": "service_account"})
    enrollment["admin_identities"].append({"name": "bot"})
    enrollment["policies"]["bot"] = {}

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def test_unrelated_service_account_does_not_block_a_valid_person():
    enrollment = _enrollment()
    enrollment["raw_admins"].append({"username": "bot", "type": "service_account"})
    enrollment["admin_identities"].append({"name": "bot"})

    assert _validate(enrollment=enrollment)["subjects"] == [{"sub": SUBJECT, "identity": "alice"}]


def test_personal_member_must_match_its_derived_identity():
    enrollment = _enrollment()
    enrollment["member_identities"][0]["name"] = "other-person"

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(enrollment=enrollment)


@pytest.mark.parametrize("identity,field", [
    ("alice", "clients"),
    ("alice", "pools"),
])
def test_personal_enrollment_cannot_overlap_services_or_pools(identity, field):
    enrollment = _enrollment()
    enrollment[field].append(identity)
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": identity}]

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def test_personal_enrollment_cannot_overlap_legacy_reserved_identity():
    enrollment = _enrollment()
    enrollment["raw_members"] = [{"username": "legacy-shared", "group": "platform-developers"}]
    enrollment["member_identities"] = [{
        "username": "legacy-shared", "name": "legacy-shared", "group": "platform-developers", "tier": "developer"
    }]
    declaration = _declaration()
    declaration["subjects"] = [{"sub": SUBJECT, "identity": "legacy-shared"}]

    with pytest.raises(ValueError, match="^invalid agw_personal_sso declaration$"):
        _validate(declaration, enrollment)


def _access_token(subject, *, claims=None, header=None, signing_key=None, omit_claims=()):
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(b"=").decode()

    payload = {
        "iss": ISSUER,
        "aud": "agentgateway-inference",
        "azp": "agentgateway-inference",
        "scope": "inference",
        "exp": int(time.time()) + 3600,
        "sub": subject,
        "uid": "synthetic-uid-" + subject[-4:],
    }
    payload.update(claims or {})
    for claim in omit_claims:
        payload.pop(claim, None)
    token_header = {"alg": "RS256", "kid": "0123456789abcdef0123456789abcdef", "typ": "JWT"}
    token_header.update(header or {})
    signing_input = f"{encode(token_header)}.{encode(payload)}".encode()
    signature = (signing_key or _signing_key()).sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def _personal_request(port, method, path, credential, body=None, *, scheme="Bearer", headers=None):
    data = json.dumps(body).encode() if body is not None else None
    request_headers = {"Content-Type": "application/json", "Authorization": f"{scheme} {credential}"}
    request_headers.update(headers or {})
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=request_headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _personal_gateway_vars(chat_url, image_url, decision_url):
    return _unified(
        agw_clients=["service-client", "pool-test"],
        agw_group_members=[
            {"username": "alice", "group": "platform-developers"},
            {"username": "bob", "group": "platform-developers"},
        ],
        agw_client_policies={
            "alice": {"tokens_per_hour": 99},
            "bob": {"allowed_models": ["chat"], "tokens_per_hour": 49},
            "service-client": {"allowed_models": ["chat"], "tokens_per_hour": 1000},
            "pool-test": {"tokens_per_hour": 1000},
        },
        agw_tier_tokens_per_hour={"admin": 20000, "developer": 10000},
        agw_image_identities=["alice"],
        agw_decision_route_identities=["alice"],
        agw_upstream_base_url=chat_url,
        agw_image_base_url=image_url,
        agw_decision_backend=decision_url,
        agw_personal_sso={
            **_declaration(),
            "subjects": [
                {"sub": ALICE_SUBJECT, "identity": "alice"},
                {"sub": BOB_SUBJECT, "identity": "bob"},
            ],
        },
        secrets={
            **_unified()["secrets"],
            "client_alice": ALICE_KEY,
            "client_bob": BOB_KEY,
            "client_service-client": SERVICE_KEY,
        },
    )


def _start_personal_gateway(config_path, env_path, podman):
    ports = {port: _free_port() for port in (4000, 4003, 4004, 4005)}
    container = "agw-personal-" + uuid.uuid4().hex[:12]
    command = ["run", "-d", "--rm", "--pull=never", "--name", container]
    for container_port, host_port in ports.items():
        command.extend(["-p", f"127.0.0.1:{host_port}:{container_port}"])
    command.extend([
        "--env-file", str(env_path), "--env", "AGW_DATABASE_URL=sqlite:///tmp/budget.db",
        "-v", f"{config_path}:/config.yaml:ro", IMAGE, "-f", "/config.yaml",
    ])
    try:
        started = podman.run(command, timeout=60)
        output = started.stdout + started.stderr
        for secret in (ALICE_KEY, BOB_KEY, SERVICE_KEY):
            output = output.replace(secret, "[redacted]")
        assert started.returncode == 0, f"pinned gateway failed to start: {output}"
        deadline = time.time() + 30
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{ports[4000]}/", timeout=2).close()
                break
            except urllib.error.HTTPError:
                break
            except OSError:
                if time.time() >= deadline:
                    logs = podman.run(["logs", container], timeout=15)
                    output = logs.stdout + logs.stderr
                    for secret in (ALICE_KEY, BOB_KEY, SERVICE_KEY):
                        output = output.replace(secret, "[redacted]")
                    pytest.fail(f"pinned gateway did not open the public listener: {output}")
                time.sleep(0.25)
    except BaseException as primary_error:
        try:
            podman.remove_container(container)
        except BaseException as cleanup_error:
            if hasattr(primary_error, "add_note"):
                primary_error.add_note(
                    "personal gateway startup cleanup failed with " + type(cleanup_error).__name__
                )
        raise
    return container, ports


class _PersonalTextBackend:
    def __init__(self, stack):
        self.seen = []
        owner = self

        class Handler(DrainingHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                owner.seen.append({
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "selector": self.headers.get("x-agw-personal-subject"),
                })
                if self.path == "/v1/responses":
                    payload = {
                        "id": "response_synthetic", "object": "response", "status": "completed",
                        "model": "chat", "output": [{"id": "message_synthetic", "type": "message",
                            "status": "completed", "role": "assistant", "content": [{
                                "type": "output_text", "annotations": [], "text": "synthetic",
                            }]}], "usage": {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50},
                    }
                else:
                    payload = {
                        "id": "chat_synthetic", "object": "chat.completion", "created": 1, "model": "chat",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": "synthetic"},
                                     "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
                    }
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.url = stack.enter_context(serve(Handler, host="0.0.0.0"))


def test_personal_sso_real_render_and_pinned_gateway(tmp_path):
    podman = local_podman()
    if podman is None:
        pytest.skip("No local Podman executable or running machine is available for the pinned gateway proof")
    podman.require_images((IMAGE, POSTGRES_IMAGE))
    with ExitStack() as stack:
        chat = _PersonalTextBackend(stack)
        image_seen = []
        image_url = stack.enter_context(serve(_recorder(image_seen), host="0.0.0.0"))
        DecisionBackend.seen = []
        decision_url = stack.enter_context(serve(DecisionBackend, host="0.0.0.0"))
        host_vars = _personal_gateway_vars(
            f"http://host.containers.internal:{chat.url.rsplit(':', 1)[1]}/v1",
            f"http://host.containers.internal:{image_url.rsplit(':', 1)[1]}",
            f"host.containers.internal:{decision_url.rsplit(':', 1)[1]}",
        )
        # Enable both log emitters on the pin. The unused OTLP destination is
        # loopback inside the disposable gateway and cannot reach an external collector.
        host_vars.update(agw_otlp_logs=True, agw_otlp_traces=True, agw_otlp_host="127.0.0.1:4317")
        config, env = _render_actual(tmp_path, host_vars=host_vars)
        access_log = config["frontendPolicies"]["accessLog"]
        assert "jwt.sub" in config["frontendPolicies"]["tracing"]["remove"]
        assert "jwt.sub" in access_log["remove"]
        assert "jwt.sub" in access_log["otlp"]["fields"]["remove"]
        route_map = {route["name"]: route for route in config["routes"]}
        public = route_map["personal-sso"]
        assert public["policies"]["urlRewrite"]["path"]["prefix"] == "/v1/"
        assert public["policies"]["jwtAuth"]["issuer"] == ISSUER
        assert public["policies"]["jwtAuth"]["audiences"] == ["agentgateway-inference"]
        assert public["policies"]["authorization"]["rules"]
        for port in ("personal-selector", "personal-inner"):
            assert config["gateways"][port]["authorization"]["rules"] == [
                {"require": 'source.address == "127.0.0.1"'}
            ]
        assert config["llm"]["gateways"] == ["default", "loopback", "personal-inner"]
        assert route_map["decision"]["gateways"] == ["default", "personal-inner"]
        rendered = (tmp_path / "config.yaml").read_text()
        for secret in (ALICE_KEY, BOB_KEY, SERVICE_KEY):
            assert secret not in rendered
        assert "AGW_SSO_KEY_ALICE=" + ALICE_KEY in env
        assert "AGW_SSO_KEY_BOB=" + BOB_KEY in env

        container = None
        try:
            container, ports = _start_personal_gateway(tmp_path / "config.yaml", tmp_path / "env", podman)
            alice = _access_token(ALICE_SUBJECT)
            bob = _access_token(BOB_SUBJECT)
            status, body = _personal_request(ports[4000], "GET", "/v1/sso/models", alice)
            assert status == 200, (status, body)
            alice_models = json.loads(body)
            assert {row["id"] for row in alice_models["data"]} == {
                "chat", "image", "pooled", "elephant-1"
            }
            assert {row["slug"] for row in alice_models["models"]} == {"chat", "pooled"}
            assert set(alice_models["chat_models"]) == {"chat", "pooled"}
            status, body = _personal_request(ports[4000], "GET", "/v1/sso/models", bob)
            assert status == 200, (status, body)
            bob_models = json.loads(body)
            assert [row["id"] for row in bob_models["data"]] == ["chat"]
            assert {row["slug"] for row in bob_models["models"]} == {"chat"}
            assert set(bob_models["chat_models"]) == {"chat"}

            for port, headers in (
                (4003, {}),
                (4004, {"x-agw-personal-subject": ALICE_SUBJECT}),
                (4005, {}),
            ):
                assert _personal_request(
                    ports[port], "POST", "/v1/chat/completions", ALICE_KEY,
                    {"model": "chat", "messages": []}, headers=headers,
                )[0] == 403

            wrong_signature = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            invalid = [
                ("invalid signature", _access_token(ALICE_SUBJECT, signing_key=wrong_signature), "Bearer"),
                ("wrong issuer", _access_token(ALICE_SUBJECT, claims={"iss": "https://other.invalid/"}), "Bearer"),
                ("wrong audience", _access_token(ALICE_SUBJECT, claims={"aud": "other"}), "Bearer"),
                ("wrong azp", _access_token(ALICE_SUBJECT, claims={"azp": "other"}), "Bearer"),
                ("wrong scope", _access_token(ALICE_SUBJECT, claims={"scope": "openid inference"}), "Bearer"),
                ("null expiry", _access_token(ALICE_SUBJECT, claims={"exp": None}), "Bearer"),
                ("missing expiry", _access_token(ALICE_SUBJECT, omit_claims=("exp",)), "Bearer"),
                ("expired", _access_token(ALICE_SUBJECT, claims={"exp": int(time.time()) - 300}), "Bearer"),
                ("null uid", _access_token(ALICE_SUBJECT, claims={"uid": None}), "Bearer"),
                ("missing uid", _access_token(ALICE_SUBJECT, omit_claims=("uid",)), "Bearer"),
                ("empty uid", _access_token(ALICE_SUBJECT, claims={"uid": ""}), "Bearer"),
                ("id token", _access_token(ALICE_SUBJECT, claims={"azp": None, "uid": None}), "Bearer"),
                ("unmapped subject", _access_token("550e8400-e29b-41d4-a716-446655440009"), "Bearer"),
                ("refresh token", "synthetic-refresh-token", "Bearer"),
                ("wrong authorization type", alice, "Basic"),
            ]
            before = (len(chat.seen), len(image_seen), len(DecisionBackend.seen))
            for label, token, scheme in invalid:
                status, _ = _personal_request(ports[4000], "GET", "/v1/sso/models", token, scheme=scheme)
                assert status in (401, 403), (label, status)
            for method, path in (
                ("GET", "/v1/sso/models/extra"),
                ("POST", "/v1/sso/embeddings"),
                ("GET", "/v1/sso/images/generations"),
            ):
                assert _personal_request(ports[4000], method, path, alice)[0] in (401, 403, 404, 405)
            assert _personal_request(
                ports[4000], "POST", "/v1/sso/images/generations", bob,
                {"model": "image", "prompt": "synthetic"},
            )[0] in (401, 403, 404)
            assert _personal_request(ports[4000], "POST", "/v1/sso/decide", bob, BODY)[0] in (401, 403, 404)
            assert (len(chat.seen), len(image_seen), len(DecisionBackend.seen)) == before

            assert _personal_request(
                ports[4000], "POST", "/v1/sso/images/generations", alice,
                {"model": "image", "prompt": "synthetic"},
                headers={"x-agw-personal-subject": BOB_SUBJECT},
            )[0] == 200
            assert _personal_request(ports[4000], "POST", "/v1/sso/decide", alice, BODY)[0] == 200
            status, response = _personal_request(
                ports[4000], "POST", "/v1/sso/chat/completions", alice,
                {"model": "chat", "messages": [{"role": "user", "content": "synthetic"}]},
            )
            assert status == 200 and json.loads(response)["usage"]["total_tokens"] == 50
            renewed = _access_token(ALICE_SUBJECT, claims={"uid": "synthetic-refreshed-uid"})
            assert renewed != alice
            status, response = _personal_request(
                ports[4000], "POST", "/v1/sso/chat/completions", renewed,
                {"model": "chat", "messages": [{"role": "user", "content": "synthetic"}]},
            )
            assert status == 200 and json.loads(response)["usage"]["total_tokens"] == 50
            assert _personal_request(
                ports[4000], "POST", "/v1/chat/completions", ALICE_KEY,
                {"model": "chat", "messages": []},
            )[0] == 429
            status, response = _personal_request(
                ports[4000], "POST", "/v1/sso/responses", bob,
                {"model": "chat", "input": "synthetic"},
            )
            assert status == 200 and json.loads(response)["usage"]["total_tokens"] == 50
            assert _personal_request(
                ports[4000], "POST", "/v1/chat/completions", BOB_KEY,
                {"model": "chat", "messages": []},
            )[0] == 429
            assert _personal_request(
                ports[4000], "POST", "/v1/chat/completions", SERVICE_KEY,
                {"model": "chat", "messages": []},
            )[0] == 200
            assert all(row["auth"] == "Bearer " + _unified()["secrets"]["vllm_api_key"] for row in chat.seen)
            assert all(row["selector"] is None for row in chat.seen)
            assert image_seen == [{
                "path": "/v1/images/generations",
                "auth": "Bearer " + _unified()["secrets"]["image_api_key"],
            }]
            assert DecisionBackend.seen == [{
                "method": "POST",
                "path": "/v1/decide",
                "auth": "Bearer " + _unified()["secrets"]["decision_api_key"],
            }]

            dump = podman.run(
                ["run", "--rm", "--pull=never", "--network", f"container:{container}",
                 POSTGRES_IMAGE, "wget", "-T", "3", "-qO-", "http://127.0.0.1:15000/config_dump"],
                timeout=30,
            )
            logs = podman.run(["logs", container], timeout=15, text=False)
            assert dump.returncode == 0, "gateway config dump command failed"
            assert logs.returncode == 0, "gateway log retrieval failed"
            dump_text = json.dumps(json.loads(dump.stdout))
            for secret in (ALICE_KEY, BOB_KEY, SERVICE_KEY):
                assert secret not in dump_text and secret.encode() not in logs.stdout + logs.stderr
            for subject in (ALICE_SUBJECT, BOB_SUBJECT):
                assert subject.encode() not in logs.stdout + logs.stderr

            podman.remove_container(container)
            container = None
            removed = copy.deepcopy(host_vars)
            removed["agw_personal_sso"]["subjects"] = [{"sub": BOB_SUBJECT, "identity": "bob"}]
            removed_root = tmp_path / "subject-removed"
            removed_root.mkdir()
            _render_actual(removed_root, host_vars=removed)
            container, removed_ports = _start_personal_gateway(
                removed_root / "config.yaml", removed_root / "env", podman,
            )
            before = (len(chat.seen), len(image_seen), len(DecisionBackend.seen))
            assert _personal_request(
                removed_ports[4000], "POST", "/v1/sso/chat/completions", alice,
                {"model": "chat", "messages": []},
            )[0] in (401, 403, 404)
            assert (len(chat.seen), len(image_seen), len(DecisionBackend.seen)) == before
            assert _personal_request(
                removed_ports[4000], "POST", "/v1/sso/chat/completions", bob,
                {"model": "chat", "messages": []},
            )[0] == 200
            assert _personal_request(
                removed_ports[4000], "POST", "/v1/chat/completions", SERVICE_KEY,
                {"model": "chat", "messages": []},
            )[0] == 200
        finally:
            primary_error = sys.exc_info()[1]
            if container:
                try:
                    podman.remove_container(container)
                except (RuntimeError, subprocess.TimeoutExpired) as cleanup_error:
                    if primary_error is not None and hasattr(primary_error, "add_note"):
                        primary_error.add_note("personal SSO fixture container cleanup failed")
                    else:
                        raise RuntimeError("personal SSO fixture container cleanup failed") from cleanup_error


def test_personal_sso_real_render_is_opt_in_and_isolated_from_ui(tmp_path):
    subjects = [
        {"sub": ALICE_SUBJECT, "identity": "alice"},
        {"sub": BOB_SUBJECT, "identity": "bob"},
    ]
    base = _unified(
        agw_group_members=[
            {"username": "alice", "group": "platform-developers"},
            {"username": "bob", "group": "platform-developers"},
        ],
        agw_client_policies={
            "opencode": {"tokens_per_hour": 1000},
            "restricted": {"tokens_per_hour": 1000},
            "alice": {"tokens_per_hour": 120},
            "bob": {"allowed_models": ["chat"], "tokens_per_hour": 1000},
            "pool-test": {"tokens_per_hour": 1000},
        },
        agw_image_identities=["alice"],
        agw_decision_route_identities=["alice"],
        agw_ui_enabled=True,
        agw_personal_sso={**_declaration(), "subjects": subjects},
        secrets={
            **_unified()["secrets"],
            "client_alice": ALICE_KEY,
            "client_bob": BOB_KEY,
            "agentgateway_oidc_client_secret": "synthetic-ui-client-secret",
            "agw_oidc_cookie_seed": "synthetic-ui-cookie-seed",
        },
    )
    for name in ("enabled", "implicit", "explicit", "no-decision"):
        (tmp_path / name).mkdir()
    config, env = _render_actual(tmp_path / "enabled", host_vars=base)

    routes = {route["name"]: route for route in config["routes"]}
    public = routes["personal-sso"]
    assert public["gateways"] == ["default"]
    assert public["policies"]["urlRewrite"]["path"]["prefix"] == "/v1/"
    assert public["policies"]["jwtAuth"]["issuer"] == ISSUER
    assert public["policies"]["jwtAuth"]["audiences"] == ["agentgateway-inference"]
    public_jwks = json.loads(public["policies"]["jwtAuth"]["jwks"])
    assert set(public_jwks["keys"][0]) == {"kty", "kid", "alg", "use", "n", "e"}
    policy = public["policies"]["authorization"]["rules"][0]["require"]
    assert policy == (
        '((request.method == "GET" && request.path == "/v1/sso/models") || '
        '(request.method == "POST" && (request.path == "/v1/sso/chat/completions" || '
        'request.path == "/v1/sso/responses" || request.path == "/v1/sso/images/generations" || '
        'request.path == "/v1/sso/decide"))) && has(jwt.exp) && has(jwt.uid) && '
        'type(jwt.uid) == string && jwt.uid != "" && jwt.azp == "agentgateway-inference" && '
        'jwt.aud == "agentgateway-inference" && jwt.scope == "inference" && '
        f'jwt.sub in ["{ALICE_SUBJECT}", "{BOB_SUBJECT}"]'
    )
    assert public["policies"]["transformations"]["request"]["set"] == {
        "x-agw-personal-subject": "jwt.sub"
    }
    assert public["policies"]["transformations"]["request"]["remove"] == ["authorization"]
    assert config["gateways"]["ui"]["port"] == 4001
    assert config["ui"]["gateways"] == "ui"
    assert config["llm"]["gateways"] == ["default", "ui", "loopback", "personal-inner"]
    assert all("ui" not in route["gateways"] for route in routes.values())
    assert config["gateways"]["personal-selector"]["authorization"]["rules"] == [
        {"require": 'source.address == "127.0.0.1"'}
    ]
    assert config["gateways"]["personal-inner"]["authorization"]["rules"] == [
        {"require": 'source.address == "127.0.0.1"'}
    ]
    for identity, subject, key in (
        ("alice", ALICE_SUBJECT, "$AGW_SSO_KEY_ALICE"),
        ("bob", BOB_SUBJECT, "$AGW_SSO_KEY_BOB"),
    ):
        selector = routes[f"personal-selector-{identity}"]
        assert selector["matches"][0]["headers"] == [{
            "name": "x-agw-personal-subject", "value": {"exact": subject}
        }]
        assert selector["policies"]["backendAuth"]["key"] == key
        assert selector["policies"]["transformations"]["request"]["remove"] == [
            "x-agw-personal-subject"
        ]
    assert routes["decision"]["gateways"] == ["default", "personal-inner"]
    assert {model["name"] for model in config["llm"]["models"]} >= {"chat", "image", "pooled"}
    assert len(routes) == len(config["routes"])
    rendered = (tmp_path / "enabled" / "config.yaml").read_text()
    assert all(secret not in rendered for secret in (ALICE_KEY, BOB_KEY, "synthetic-ui-client-secret"))
    assert "AGW_SSO_KEY_ALICE=" + ALICE_KEY in env
    assert "AGW_SSO_KEY_BOB=" + BOB_KEY in env

    no_sso = _unified()
    explicit_disabled = _unified(agw_personal_sso={"enabled": False})
    implicit_config, _ = _render_actual(tmp_path / "implicit", host_vars=no_sso)
    explicit_config, _ = _render_actual(tmp_path / "explicit", host_vars=explicit_disabled)
    assert implicit_config == explicit_config
    assert (tmp_path / "implicit" / "config.yaml").read_text() == (
        tmp_path / "explicit" / "config.yaml"
    ).read_text()
    assert "personal-selector" not in implicit_config["gateways"]
    assert "personal-inner" not in implicit_config["gateways"]

    skynet_dir = tmp_path / "skynet-disabled-sso"
    skynet_dir.mkdir()
    skynet_host_vars = _unified(
        agw_personal_sso={"enabled": False},
        agw_skynet_route_enabled=True,
        agw_skynet_backend="host.containers.internal:9000",
        agw_skynet_route_identities=["opencode"],
        secrets={**_unified()["secrets"], "api_token": "synthetic-skynet-token"},
    )
    _render_actual(skynet_dir, host_vars=skynet_host_vars)
    raw_skynet = (skynet_dir / "config.yaml").read_text()
    skynet_comment = raw_skynet.index("# The skynet orchestration route")
    routes_key = raw_skynet.index("\nroutes:\n")
    skynet_route = raw_skynet.index("\n- name: skynet\n")
    assert skynet_comment < routes_key < skynet_route
    assert raw_skynet.count("\nroutes:\n") == 1

    no_decision = {**base, "agw_unified_provider_enabled": False, "agw_decision_route_enabled": False}
    no_decision_config, _ = _render_actual(tmp_path / "no-decision", host_vars=no_decision)
    sso_policy = next(route for route in no_decision_config["routes"] if route["name"] == "personal-sso")
    assert "/v1/sso/decide" not in sso_policy["policies"]["authorization"]["rules"][0]["require"]
    assert all(route["name"] != "decision" for route in no_decision_config["routes"])


def test_enrolled_sso_keys_are_required_by_check_secrets(tmp_path):
    vars_file = FILTER_PATH.parents[1] / "vars/secret-declarations/agentgateway.yml"
    inventory = _valid_sso_inventory()
    required = {"vllm_api_key": "synthetic-upstream-key", "client_alice": ALICE_KEY}
    for name in ("complete", "missing", "empty", "disabled"):
        (tmp_path / name).mkdir()
    complete = _check_secrets_verdict(
        tmp_path / "complete", service="agentgateway", vars_file=vars_file,
        host_vars=inventory, stored=required,
    )
    assert complete["status"] == "pass", complete

    missing = _check_secrets_verdict(
        tmp_path / "missing", service="agentgateway", vars_file=vars_file,
        host_vars=inventory, stored={"vllm_api_key": "synthetic-upstream-key"},
    )
    assert missing["status"] == "fail" and missing["evidence"]["missing"] == ["client_alice"], missing

    empty = _check_secrets_verdict(
        tmp_path / "empty", service="agentgateway", vars_file=vars_file,
        host_vars=inventory, stored={**required, "client_alice": ""},
    )
    assert empty["status"] == "fail" and empty["evidence"]["empty"] == ["client_alice"], empty

    no_sso_inventory = _valid_sso_inventory()
    no_sso_inventory.pop("agw_personal_sso")
    no_sso = _check_secrets_verdict(
        tmp_path / "disabled", service="agentgateway", vars_file=vars_file,
        host_vars=no_sso_inventory, stored={"vllm_api_key": "synthetic-upstream-key"},
    )
    assert no_sso["status"] == "pass", no_sso


def test_enrolled_sso_keys_are_checked_before_placement_with_synthetic_stored_data(tmp_path):
    deploy = FILTER_PATH.parents[1] / "deploy-agentgateway.yml"
    play = next(item for item in yaml.safe_load(deploy.read_text())
                if item.get("name") == "Phase 1: Place repo + manage agentgateway secrets")
    tasks = play["tasks"]
    guard = next(task for task in tasks
                 if task.get("name") == "Validate enrolled personal SSO keys before gateway placement")
    nested = yaml.safe_load((deploy.parent / guard["ansible.builtin.include_tasks"]).read_text())[0]["block"]
    assertion = next(task for task in nested
                     if task.get("name") == "Require enrolled personal keys before gateway placement")
    names = [task.get("name") for task in tasks]
    assert names.index("Refuse a cleartext OpenBao endpoint") < names.index(guard["name"])
    assert names.index(guard["name"]) < names.index("Place the monorepo + ensure podman/compose")
    assert names.index(guard["name"]) < names.index("Stage the config.yaml this render may replace")

    registration = "_agw_personal_sso_preflight"
    (tmp_path / "valid").mkdir()
    (tmp_path / "invalid-missing").mkdir()
    (tmp_path / "invalid-empty").mkdir()
    valid = _run_ansible(
        tmp_path / "valid", _valid_sso_inventory(), [assertion],
        play_vars={registration: {"json": {"data": {"data": {"client_alice": ALICE_KEY}}}}},
    )
    assert valid.returncode == 0, valid.stdout + valid.stderr
    for dirname, stored in (("invalid-missing", {}), ("invalid-empty", {"client_alice": ""})):
        result = _run_ansible(
            tmp_path / dirname,
            _valid_sso_inventory(), [assertion],
            play_vars={registration: {"json": {"data": {"data": stored}}}},
        )
        assert result.returncode != 0
