"""Offline contract checks for the inert team-inference OAuth template."""

import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml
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


class BlueprintLoader(yaml.SafeLoader):
    """Load Authentik's tagged references as values for structural assertions."""


def _tag_value(loader, node):
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


for _tag in ("!Find", "!KeyOf", "!Env", "!Context"):
    BlueprintLoader.add_constructor(_tag, _tag_value)


@pytest.fixture
def rendered_blueprint():
    template = Environment(undefined=StrictUndefined).from_string(TEMPLATE.read_text())
    rendered = template.render()
    return rendered, yaml.load(rendered, Loader=BlueprintLoader)


def _entries(document):
    return {entry.get("id"): entry for entry in document["entries"] if entry.get("id")}


def test_template_renders_an_inert_public_client_with_a_fixed_redirect(rendered_blueprint):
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
    assert len(bindings) == 2
    assert {b["identifiers"]["target"] for b in bindings} == {
        "inference-authorization",
        "inference-app",
    }
    assert all(b["identifiers"]["policy"] == "inference-require-s256" for b in bindings)
    app_binding = next(b for b in bindings if b["identifiers"]["target"] == "inference-app")
    assert app_binding["attrs"]["failure_result"] is False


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


def test_template_is_not_placed_or_enabled_by_any_deployment_path():
    rendered_path = "inference-oauth.yaml.j2"
    catalog = yaml.safe_load(CATALOG.read_text())["authentik_app_catalog"]
    deploy_roots = [REPO / "platform/playbooks", REPO / "platform/services/authentik/deployment"]
    deploy_sources = [
        path
        for root in deploy_roots
        for path in root.rglob("*")
        if path.is_file() and path != TEMPLATE and path.suffix in {".yml", ".yaml", ".j2"}
    ]

    assert all(rendered_path not in path.read_text() for path in deploy_sources)
    assert all(entry["file"] != rendered_path for entry in catalog.values())
    assert "inference" not in catalog
    assert "_enabled_apps" in DEPLOY.read_text()


def test_pinned_authentik_imports_and_enforces_the_public_client(rendered_blueprint):
    podman = shutil.which("podman")
    if not podman:
        pytest.skip("Podman is unavailable; local proof requires the cached Authentik image")
    for image in (IMAGE, POSTGRES_IMAGE, VALKEY_IMAGE):
        check = subprocess.run([podman, "image", "exists", image], capture_output=True, timeout=15)
        if check.returncode == 1:
            pytest.skip(f"{image} is not cached. The proof does not pull images.")
        if check.returncode:
            pytest.fail("Podman could not check the local image cache", pytrace=False)

    rendered, _ = rendered_blueprint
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
        return subprocess.run(
            [podman, *args], input=input_text, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, check=False, timeout=timeout, env=env
        )

    started = []

    def start(name, image, *, options=(), command=()):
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
        started.append(name)

    created = run(["network", "create", "--internal", network])
    assert created.returncode == 0, "isolated Authentik network did not start"
    try:
        start(postgres, POSTGRES_IMAGE, options=("--network-alias", "postgresql"))
        start(redis, VALKEY_IMAGE, options=("--network-alias", "redis"))
        start(server, IMAGE, command=("server",))
        start(worker, IMAGE, command=("worker",))

        deadline = time.monotonic() + 180
        ready = False
        while time.monotonic() < deadline:
            health = run(["exec", server, "ak", "healthcheck"], timeout=10)
            if health.returncode == 0:
                ready = True
                break
            time.sleep(2)
        assert ready, "isolated Authentik server did not become ready"

        defaults_ready = False
        while time.monotonic() < deadline:
            defaults = run(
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
                timeout=10,
            )
            if defaults.returncode == 0:
                defaults_ready = True
                break
            time.sleep(2)
        assert defaults_ready, "isolated Authentik default blueprint was not applied"

        runtime = f'''import base64, hashlib
import django
stage = "Django setup"
try:
    django.setup()
    from django.test import Client, RequestFactory, override_settings
    from django.urls import reverse
    from authentik.blueprints.v1.importer import Importer
    from authentik.core.models import User, Application
    from authentik.events.signals import SESSION_LOGIN_EVENT, on_user_logged_in
    from authentik.providers.oauth2.models import AuthorizationCode, OAuth2Provider, ScopeMapping
    from authentik.providers.oauth2.models import RefreshToken
    from authentik.policies.models import PolicyBinding
    from authentik.policies.denied import AccessDeniedResponse
    import jwt
    from urllib.parse import parse_qs, urlencode, urlsplit

    test_settings = override_settings(TEST=True)
    test_settings.enable()

    stage = "blueprint parsing"
    importer = Importer.from_string({rendered!r})
    stage = "blueprint validation"
    valid_blueprint, _ = importer.validate()
    assert valid_blueprint
    stage = "blueprint apply"
    assert importer.apply()
    stage = "provider readback"
    provider = OAuth2Provider.objects.get(client_id={CLIENT_ID!r})
    stage = "application lookup"
    app = Application.objects.get(slug="inference")
    stage = "application provider binding"
    assert app.provider_id == provider.pk
    assert provider.client_type == "public"
    stage = "application policy engine mode readback"
    assert app.policy_engine_mode == "all"
    stage = "application policy fail-closed binding readback"
    app_policy_binding = PolicyBinding.objects.get(
        target=app,
        policy__name="agentgateway-inference-require-s256",
    )
    assert app_policy_binding.failure_result is False
    scopes = set(ScopeMapping.objects.filter(provider__in=[provider]).values_list("scope_name", flat=True))
    stage = "openid scope readback"
    assert "openid" in scopes
    stage = "offline-access scope readback"
    assert "offline_access" in scopes
    stage = "inference scope readback"
    assert scopes == {{"openid", "offline_access", "inference"}}
    stage = "synthetic user session"
    user = User.objects.create(username="offline-inference-proof", email="proof@example.invalid", is_active=True)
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

    print("offline Authentik OAuth proof passed")
except Exception:
    print("FAIL_STAGE:" + stage)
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
            pytest.fail(f"Offline Authentik OAuth proof failed at {failed}", pytrace=False)
    finally:
        cleanup_errors = []
        cleanup = [["rm", "--force", name] for name in reversed(started)]
        cleanup.append(["network", "rm", network])
        for args in cleanup:
            try:
                if run(args, timeout=30).returncode:
                    cleanup_errors.append(args[-1])
            except subprocess.TimeoutExpired:
                cleanup_errors.append(args[-1])
        assert not cleanup_errors, f"Isolated Authentik fixture cleanup failed for {cleanup_errors}"
