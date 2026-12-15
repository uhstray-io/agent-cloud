"""Trust and enrollment validation for personal Agentgateway SSO."""

import base64
import copy
import importlib.util
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

FILTER_PATH = Path(__file__).resolve().parents[1] / "playbooks/filter_plugins/agw_personal_sso.py"
SPEC = importlib.util.spec_from_file_location("agw_personal_sso", FILTER_PATH)
FILTER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FILTER)

SUBJECT = "550e8400-e29b-41d4-a716-446655440000"
ISSUER = "https://issuer.invalid/application/o/inference/"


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
