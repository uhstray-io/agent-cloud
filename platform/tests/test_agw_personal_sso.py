"""Trust and enrollment validation for personal Agentgateway SSO."""

import base64
import copy
import importlib.util
import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import harness_sandbox
import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from test_agw_admin_identities import _ansible as _run_ansible
from test_agw_unified_provider import _inventory as _unified_inventory
from test_agw_unified_provider import _render_actual, _unified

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


def _b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


@lru_cache
def _jwks():
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_numbers = signing_key.public_key().public_numbers()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "synthetic issuer")])
    certificate = (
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
    sentinel = tmp_path / "must-not-run"
    inv = tmp_path / "inv.yml"
    play = tmp_path / "play.yml"
    host_vars = {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_personal_sso": _declaration(),
        "_existing": stored,
    }
    inv.write_text(yaml.safe_dump({"all": {"hosts": {"gw-local": {"ansible_connection": "local", **host_vars}}}}))
    play.write_text(yaml.safe_dump([{
        "hosts": "all",
        "gather_facts": False,
        "vars_files": [str(FILTER_PATH.parents[1] / "vars/secret-declarations/agentgateway.yml")],
        "tasks": [
            {"ansible.builtin.set_fact": {"definitions": "{{ _secret_definitions }}"}},
            {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}},
        ],
    }]))

    result = harness_sandbox.run(
        ["ansible-playbook", "-i", str(inv), str(play)],
        tmp_path,
        cwd=FILTER_PATH.parents[3],
        env=harness_sandbox.env_for(tmp_path),
    )

    output = result.stdout + result.stderr
    assert result.returncode != 0 and "Invalid personal SSO declaration or stored client keys" in output
    assert not sentinel.exists()
    assert all(
        value not in output
        for value in ["synthetic key with spaces", "synthetic-${SECRET}-key", "synthetic-duplicate-key"]
    )


def test_forged_render_values_cannot_mask_a_missing_stored_personal_key(tmp_path):
    sentinel = tmp_path / "must-not-run"
    inv = tmp_path / "inv.yml"
    play = tmp_path / "play.yml"
    host_vars = {
        "agw_group_members": [{"username": "alice", "group": "platform-developers"}],
        "agw_client_policies": {"alice": {"tokens_per_hour": 10000}},
        "agw_tier_tokens_per_hour": {"admin": 20000, "developer": 10000},
        "agw_personal_sso": _declaration(),
        "_existing": {},
        "secrets": {"client_alice": "synthetic-forged-render-key"},
    }
    inv.write_text(yaml.safe_dump({"all": {"hosts": {"gw-local": {"ansible_connection": "local", **host_vars}}}}))
    play.write_text(yaml.safe_dump([{
        "hosts": "all",
        "gather_facts": False,
        "vars_files": [str(FILTER_PATH.parents[1] / "vars/secret-declarations/agentgateway.yml")],
        "tasks": [
            {"ansible.builtin.set_fact": {"definitions": "{{ _secret_definitions }}"}},
            {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}},
        ],
    }]))

    result = harness_sandbox.run(
        ["ansible-playbook", "-i", str(inv), str(play)],
        tmp_path,
        cwd=FILTER_PATH.parents[3],
        env=harness_sandbox.env_for(tmp_path),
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
    inv = tmp_path / "inv.yml"
    play = tmp_path / "play.yml"
    output = tmp_path / "direct.env"
    inv.write_text(yaml.safe_dump({"all": {"hosts": {"gw-local": {
        "ansible_connection": "local",
        "agw_personal_sso": _declaration(),
    }}}}))
    play.write_text(yaml.safe_dump([{
        "hosts": "all",
        "gather_facts": False,
        "tasks": [{"ansible.builtin.template": {"src": str(
            FILTER_PATH.parents[2] / "services/agentgateway/deployment/templates/env.j2"
        ), "dest": str(output)}}],
    }]))

    result = harness_sandbox.run(
        ["ansible-playbook", "-i", str(inv), str(play)],
        tmp_path,
        cwd=FILTER_PATH.parents[3],
        env=harness_sandbox.env_for(tmp_path),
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
    lambda jwks: jwks["keys"][0].update(x5c=[]),
    lambda jwks: jwks["keys"][0].update(x5c=[123]),
    lambda jwks: jwks["keys"][0].update(x5c=["AA==", "AA=="]),
    lambda jwks: jwks["keys"][0].update(x5c=jwks["keys"][0]["x5c"] * 2),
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
    assert all(path in policy for path in (
        "/v1/sso/models", "/v1/sso/chat/completions", "/v1/sso/responses",
        "/v1/sso/images/generations", "/v1/sso/decide",
    ))
    assert "jwt.aud == \"agentgateway-inference\"" in policy
    assert ALICE_SUBJECT in policy and BOB_SUBJECT in policy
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
    assert routes["personal-selector-alice"]["policies"]["backendAuth"]["key"] == "$AGW_SSO_KEY_ALICE"
    assert routes["personal-selector-bob"]["policies"]["backendAuth"]["key"] == "$AGW_SSO_KEY_BOB"
    assert routes["personal-selector-alice"]["policies"]["transformations"]["request"]["remove"] == [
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

    no_decision = {**base, "agw_unified_provider_enabled": False, "agw_decision_route_enabled": False}
    no_decision_config, _ = _render_actual(tmp_path / "no-decision", host_vars=no_decision)
    sso_policy = next(route for route in no_decision_config["routes"] if route["name"] == "personal-sso")
    assert "/v1/sso/decide" not in sso_policy["policies"]["authorization"]["rules"][0]["require"]
    assert all(route["name"] != "decision" for route in no_decision_config["routes"])
