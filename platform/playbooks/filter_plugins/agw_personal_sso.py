"""Validate optional personal SSO trust and enrollment without reflecting input."""

import base64
import re
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit
from uuid import UUID

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import rsa

_FAILURE = "invalid agw_personal_sso declaration"
# The pinned gateway represents integral amounts with a 96-bit decimal mantissa.
_MAX_TOKENS_PER_HOUR = (1 << 96) - 1
_CONTEXT_KEYS = {
    "raw_admins",
    "admin_identities",
    "raw_members",
    "member_identities",
    "member_tiers",
    "clients",
    "pools",
    "policies",
    "tier_budgets",
    "global_budget",
    "plaintext_keys",
}
_IDENTITY = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_KID = re.compile(r"^[a-f0-9]{32}$")
_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")
_HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")


def _invalid():
    raise ValueError(_FAILURE)


def _sequence(value):
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _decode_base64url(value):
    if not isinstance(value, str) or not _B64URL.fullmatch(value):
        _invalid()
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError):
        _invalid()
    if not raw or base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != value:
        _invalid()
    return raw


def _positive_integer(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 < value <= _MAX_TOKENS_PER_HOUR else None
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
        if len(value) > len(str(_MAX_TOKENS_PER_HOUR)):
            return None
        parsed = int(value)
        return parsed if parsed <= _MAX_TOKENS_PER_HOUR else None
    return None


def _public_number(value, max_length):
    if not isinstance(value, str) or len(value) > max_length:
        _invalid()
    return int.from_bytes(_decode_base64url(value), "big")


def _issuer(value):
    if not isinstance(value, str) or not value or value != value.strip():
        _invalid()
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        _invalid()
    host = parsed.hostname
    port_text = parsed.netloc.rpartition(":")[2]
    if (
        parsed.scheme != "https"
        or not host
        or len(host) > 253
        or not _HOST.fullmatch(host)
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or parsed.path != "/application/o/inference/"
        or (port == 443)
        or (port is not None and port < 1)
        or (port is not None and port_text != str(port))
        or parsed.netloc.endswith(":")
        or value != parsed.geturl()
    ):
        _invalid()
    return value


def _jwks(value):
    if not isinstance(value, Mapping) or set(value) != {"keys"}:
        _invalid()
    keys = value["keys"]
    if not _sequence(keys) or not keys:
        _invalid()
    result = []
    kids = set()
    required = {"kty", "kid", "alg", "use", "n", "e"}
    optional = {"x5c", "x5t", "x5t#S256"}
    for key in keys:
        if not isinstance(key, Mapping) or not required <= set(key) or set(key) - required - optional:
            _invalid()
        kid = key["kid"]
        if (
            key["kty"] != "RSA"
            or key["alg"] != "RS256"
            or key["use"] != "sig"
            or not isinstance(kid, str)
            or not _KID.fullmatch(kid)
            or kid in kids
        ):
            _invalid()
        modulus = _public_number(key["n"], 1366)
        exponent = _public_number(key["e"], 8)
        if modulus.bit_length() < 2048 or modulus.bit_length() > 8192 or not modulus & 1:
            _invalid()
        if exponent < 3 or exponent > 0xFFFFFFFF or not exponent & 1:
            _invalid()
        if "x5c" in key:
            chain = key["x5c"]
            if not _sequence(chain) or len(chain) != 1 or not isinstance(chain[0], str):
                _invalid()
            try:
                certificate = base64.b64decode(chain[0], validate=True)
            except (ValueError, TypeError):
                _invalid()
            try:
                certificate_key = x509.load_der_x509_certificate(certificate).public_key()
            except (ValueError, UnsupportedAlgorithm):
                _invalid()
            if not isinstance(certificate_key, rsa.RSAPublicKey):
                _invalid()
            certificate_numbers = certificate_key.public_numbers()
            if certificate_numbers.n != modulus or certificate_numbers.e != exponent:
                _invalid()
        for thumbprint, size in (("x5t", 20), ("x5t#S256", 32)):
            if thumbprint in key and len(_decode_base64url(key[thumbprint])) != size:
                _invalid()
        kids.add(kid)
        result.append({"kty": "RSA", "kid": kid, "alg": "RS256", "use": "sig", "n": key["n"], "e": key["e"]})
    return {"keys": result}


def _name(value):
    return isinstance(value, str) and bool(_IDENTITY.fullmatch(value))


def _human_identities(context):
    if set(context) != _CONTEXT_KEYS:
        _invalid()
    if type(context["plaintext_keys"]) is not bool or context["plaintext_keys"]:
        _invalid()

    raw_admins = context["raw_admins"]
    admin_identities = context["admin_identities"]
    raw_members = context["raw_members"]
    member_identities = context["member_identities"]
    member_tiers = context["member_tiers"]
    clients = context["clients"]
    pools = context["pools"]
    policies = context["policies"]
    tier_budgets = context["tier_budgets"]
    global_budget = _positive_integer(context["global_budget"])
    if (
        not _sequence(raw_admins)
        or not _sequence(admin_identities)
        or not _sequence(raw_members)
        or not _sequence(member_identities)
        or not isinstance(member_tiers, Mapping)
        or not _sequence(clients)
        or not _sequence(pools)
        or not isinstance(policies, Mapping)
        or not isinstance(tier_budgets, Mapping)
        or global_budget is None
    ):
        _invalid()
    if any(not isinstance(client, str) or not client for client in clients):
        _invalid()
    if any(not isinstance(pool, str) or not pool for pool in pools):
        _invalid()
    if len(set(clients)) != len(clients) or len(set(pools)) != len(pools):
        _invalid()

    people = {}
    usernames = set()
    admin_names = set()
    expected_admins = []
    for entry in raw_admins:
        if not isinstance(entry, Mapping):
            _invalid()
        username = entry.get("username")
        kind = entry.get("type", "user")
        override = entry.get("agw_identity", "")
        if not isinstance(override, str):
            _invalid()
        identity = override or username
        if (
            not isinstance(username, str)
            or not username
            or kind not in {"user", "service_account"}
            or not _name(identity)
        ):
            _invalid()
        if username in usernames or identity in admin_names:
            _invalid()
        usernames.add(username)
        admin_names.add(identity)
        if kind == "user":
            people[identity] = "admin"
        expected_admins.append(identity)
    if any(not isinstance(entry, Mapping) or not _name(entry.get("name")) for entry in admin_identities):
        _invalid()
    # Keep both comparisons: validate raw declarations independently of derived inventory values.
    if [entry["name"] for entry in admin_identities] != expected_admins:
        _invalid()

    expected_members = []
    for entry in raw_members:
        if not isinstance(entry, Mapping):
            _invalid()
        username = entry.get("username")
        group = entry.get("group")
        if "type" in entry:
            _invalid()
        override = entry.get("agw_identity", "")
        if not isinstance(override, str):
            _invalid()
        identity = override or username
        tier = member_tiers.get(group) if isinstance(group, str) else None
        if (
            not isinstance(username, str)
            or not username
            or not isinstance(group, str)
            or group not in member_tiers
            or not isinstance(tier, str)
            or not tier
            or not _name(identity)
        ):
            _invalid()
        if username in usernames or identity in people or identity in admin_names:
            _invalid()
        usernames.add(username)
        people[identity] = tier
        expected_members.append({"username": username, "name": identity, "group": group, "tier": tier})
    actual_members = []
    for entry in member_identities:
        if not isinstance(entry, Mapping):
            _invalid()
        actual_members.append({key: entry.get(key) for key in ("username", "name", "group", "tier")})
    if actual_members != expected_members:
        _invalid()

    budgeted = set()
    for identity, tier in people.items():
        if identity in clients or identity in pools or identity in {"legacy-shared", "mcp-self"}:
            continue
        policy = policies.get(identity, {})
        if not isinstance(policy, Mapping):
            continue
        if tier == "admin" and policy.get("tier") is not None:
            _invalid()
        if "tokens_per_hour" in policy:
            if _positive_integer(policy["tokens_per_hour"]) is None:
                _invalid()
        elif tier in tier_budgets and _positive_integer(tier_budgets[tier]) is None:
            _invalid()
        budgeted.add(identity)
    return budgeted


def agw_personal_sso(value, enrollment):
    """Return normalized public trust data or fail with a constant safe error."""
    try:
        if not isinstance(value, Mapping):
            _invalid()
        enabled = value.get("enabled")
        if type(enabled) is not bool:
            _invalid()
        if not enabled:
            if set(value) != {"enabled"}:
                _invalid()
            return {"enabled": False}
        if set(value) != {"enabled", "issuer", "audience", "jwks", "subjects"}:
            _invalid()
        issuer = _issuer(value["issuer"])
        audience = value["audience"]
        if audience != "agentgateway-inference":
            _invalid()
        jwks = _jwks(value["jwks"])
        budgeted = _human_identities(enrollment)
        rows = value["subjects"]
        if not _sequence(rows) or not rows:
            _invalid()
        subjects = []
        seen_subs = set()
        seen_identities = set()
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != {"sub", "identity"}:
                _invalid()
            sub = row["sub"]
            identity = row["identity"]
            if not isinstance(sub, str) or not _name(identity):
                _invalid()
            try:
                parsed_sub = UUID(sub)
            except (ValueError, AttributeError, TypeError):
                _invalid()
            if str(parsed_sub) != sub or parsed_sub.int == 0:
                _invalid()
            if sub in seen_subs or identity in seen_identities or identity not in budgeted:
                _invalid()
            seen_subs.add(sub)
            seen_identities.add(identity)
            subjects.append({"sub": sub, "identity": identity})
        return {"enabled": True, "issuer": issuer, "audience": audience, "jwks": jwks, "subjects": subjects}
    except Exception:
        raise ValueError(_FAILURE) from None


class FilterModule:
    def filters(self):
        return {"agw_personal_sso": agw_personal_sso}
