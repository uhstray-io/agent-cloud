"""Offline contract checks for the inventory-gated team-inference OAuth client."""

import json
import os
import re
import secrets
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import harness_sandbox
import pytest
import yaml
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


for _tag in ("!Find", "!KeyOf", "!Env", "!Context"):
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
    play = DEPLOY.read_text()
    assert "authentik_inference_oauth" in play
    assert "extra_var_names" in play
    assert "inference-oauth.yaml" in play
    assert "Refuse to silently unmanage inference OAuth" in play


def _phase_one_tasks():
    plays = yaml.safe_load(DEPLOY.read_text())
    return next(play["tasks"] for play in plays if play.get("name") == "Phase 1: Place repo + manage authentik secrets")


def _task_slice(first, last):
    tasks = _phase_one_tasks()
    names = [task.get("name", "") for task in tasks]
    return tasks[names.index(first): names.index(last) + 1]


def _ansible(tmp_path, play, extra=None, inventory=None, *, check=False):
    playbooks = tmp_path / "playbooks"
    playbooks.mkdir(exist_ok=True)
    for link, target in (("vars", PLAYBOOKS / "vars"), ("tasks", PLAYBOOKS / "tasks")):
        if not (playbooks / link).exists():
            (playbooks / link).symlink_to(target)
    if not (tmp_path / "services").exists():
        (tmp_path / "services").symlink_to(REPO / "platform/services")
    play_path = playbooks / "play.yml"
    play_path.write_text(yaml.safe_dump([play]))
    inventory_path = tmp_path / "inventory.yml"
    inventory_path.write_text(yaml.safe_dump({"all": {"hosts": {"localhost": {}}, "vars": inventory or {}}}))
    env = {key: value for key, value in os.environ.items() if key != "ANSIBLE_CONFIG"}
    env["ANSIBLE_NOCOLOR"] = "1"
    env["ANSIBLE_FILTER_PLUGINS"] = str(PLAYBOOKS / "filter_plugins")
    command = ["ansible-playbook", "-i", str(inventory_path), str(play_path)]
    if extra:
        command.extend(("-e", json.dumps(extra)))
    if check:
        command.append("--check")
    return subprocess.run(
        command,
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=harness_sandbox.DEFAULT_TIMEOUT_SECONDS,
    )


def _oauth_guard(tmp_path, declaration=None, *, include_declaration=True):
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
    done = _ansible(tmp_path, play, inventory=inventory)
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
    ],
    ids=[
        "non-mapping", "unknown-state", "empty-list", "empty-name", "duplicate-name",
        "unknown-user", "service-account", "unsafe-name", "absent-extra-field", "unknown-field",
    ],
)
def test_invalid_enrollment_is_refused_before_any_following_write(tmp_path, declaration):
    done, facts = _oauth_guard(tmp_path, declaration)
    assert done.returncode != 0, done.stdout
    assert "malformed or unauthorized inference OAuth enrollment" in done.stdout
    assert facts is None


def test_inventory_declaration_is_refused_as_a_command_line_extra_var(tmp_path):
    tasks = _task_slice(
        "Refuse command-line Authentik inference OAuth enrollment",
        "Refuse command-line Authentik inference OAuth enrollment",
    )
    marker = tmp_path / "after-preflight"
    tasks.append({"ansible.builtin.copy": {"dest": str(marker), "content": "unexpected"}})
    play = {"hosts": "localhost", "connection": "local", "gather_facts": False, "tasks": tasks}
    done = _ansible(tmp_path, play, {"authentik_inference_oauth": {"state": "present", "usernames": ["developer"]}})
    assert done.returncode != 0, done.stdout
    assert "inventory-only" in done.stdout
    assert not marker.exists()


def _assembly(tmp_path, state, usernames=()):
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
    assert yaml.safe_load(path.read_text())["entries"] == [
        {"model": "authentik_core.application", "state": "absent", "identifiers": {"slug": "inference"}},
        {
            "model": "authentik_providers_oauth2.oauth2provider",
            "state": "absent",
            "identifiers": {"name": "agentgateway-inference"},
        },
    ]
    repeated = _assembly(tmp_path, "absent")
    assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    assert re.search(r"changed=0\b", repeated.stdout), repeated.stdout

    forgotten, _ = _oauth_guard(tmp_path, include_declaration=False)
    assert forgotten.returncode != 0, forgotten.stdout
    assert "previously managed" in forgotten.stdout


def _render_verify(tmp_path, state=None, *, check=False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    vars = {
        "_shared_blueprints": ["platform-groups.yaml"],
        "_enabled_apps": [],
        "authentik_app_catalog": {},
        "_inference_oauth_state": state,
        "_inference_oauth_usernames": ["developer"] if state == "present" else [],
        "_active_usernames": ["developer"],
        "_retired_usernames": [],
        "_retired_blueprints": [],
    }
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


def test_verify_tracks_only_managed_registration_and_skips_first_check_mode(tmp_path):
    unmanaged = _render_verify(tmp_path / "unmanaged")
    state = _render_verify(tmp_path / "present", "present")
    check = _render_verify(tmp_path / "check", "present", check=True)
    def state_value(source):
        return json.loads(re.search(r"^INFERENCE_STATE = (.+)$", source, re.M).group(1))

    assert state_value(unmanaged) == "unmanaged"
    assert state_value(state) == "present"
    assert state_value(check) == "skip"
    assert '"custom/inference-oauth.yaml"' in state
    assert '"custom/inference-oauth.yaml"' not in check
    assert 'provider.get("client_type") != "public"' in state
    assert '"matching_mode": "strict"' in state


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
    retired_rendered = Environment(undefined=StrictUndefined).from_string(TEMPLATE.read_text()).render(
        _inference_oauth_state="absent",
        _inference_oauth_usernames=[],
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
    stage = "application active-human policy readback"
    user_policy_binding = PolicyBinding.objects.get(
        target=app,
        policy__name="agentgateway-inference-authorized-users",
    )
    assert user_policy_binding.failure_result is False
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
    assert (not isinstance(inactive, AccessDeniedResponse)
            or inactive.policy_result is not None and not inactive.policy_result.passing)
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
    retirement = Importer.from_string({retired_rendered!r})
    valid_retirement, _ = retirement.validate()
    assert valid_retirement and retirement.apply()
    assert not Application.objects.filter(slug="inference").exists()
    assert not OAuth2Provider.objects.filter(client_id="agentgateway-inference").exists()
    assert signing_key.pk is not None and signing_key.__class__.objects.filter(pk=signing_key.pk).exists()
    assert User.objects.get(pk=user.pk).is_active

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
