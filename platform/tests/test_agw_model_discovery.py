"""Personal SSO model discovery response contracts."""

import json
from contextlib import ExitStack

import pytest
from agw_local_podman import local_podman
from test_agw_personal_sso import (
    ALICE_SUBJECT,
    BOB_SUBJECT,
    _access_token,
    _personal_gateway_vars,
    _personal_request,
    _PersonalTextBackend,
    _start_personal_gateway,
)
from test_agw_stream_usage import IMAGE
from test_agw_unified_provider import _render_actual


def test_personal_model_discovery_is_scoped_to_identity_and_get(tmp_path):
    host_vars = _personal_gateway_vars("http://127.0.0.1:49100/v1", "http://127.0.0.1:49101", "127.0.0.1:49102")
    config, _ = _render_actual(tmp_path, host_vars=host_vars)
    routes = {route["name"]: route for route in config["routes"]}

    assert "personal-selector-models-alice" in routes
    assert "personal-selector-models-bob" in routes
    for identity in ("alice", "bob"):
        route = routes[f"personal-selector-models-{identity}"]
        assert route["matches"][0]["path"] == {"exact": "/v1/models"}
        assert route["matches"][0]["method"] == "GET"
        assert route["policies"]["transformations"]["response"]["body"].startswith("response.code == 200 ?")
        assert route["policies"]["backendAuth"]["key"] == f"$AGW_SSO_KEY_{identity.upper()}"


def test_discovery_catalog_excludes_image_and_anthropic_from_responses(tmp_path):
    podman = local_podman()
    if podman is None:
        pytest.skip("No local Podman executable or running machine is available for the pinned gateway proof")
    podman.require_images((IMAGE,))
    with ExitStack() as stack:
        chat = _PersonalTextBackend(stack)
        host_vars = _personal_gateway_vars(
            f"http://host.containers.internal:{chat.url.rsplit(':', 1)[1]}/v1",
            "http://127.0.0.1:49101",
            "127.0.0.1:49102",
        )
        host_vars["agw_models"].extend(
            [
                {"name": "vendor/team-b", "provider": "openrouter", "upstream_model": "vendor/team-b"},
                {"name": "external-chat", "provider": "anthropic", "pool_identity": "pool-test"},
            ]
        )
        host_vars["agw_openrouter_identities"] = ["alice"]
        host_vars["agw_anthropic_identities"] = ["alice"]
        host_vars["secrets"].update(
            openrouter_api_key="synthetic-router-key", anthropic_api_key="synthetic-anthropic-key"
        )
        _render_actual(tmp_path, host_vars=host_vars)
        container, ports = _start_personal_gateway(tmp_path / "config.yaml", tmp_path / "env", podman)
        try:
            alice = _access_token(ALICE_SUBJECT)
            bob = _access_token(BOB_SUBJECT)
            alice_status, alice_body = _personal_request(ports[4000], "GET", "/v1/sso/models", alice)
            bob_status, bob_body = _personal_request(ports[4000], "GET", "/v1/sso/models", bob)
            assert alice_status == bob_status == 200
            alice_catalog, bob_catalog = json.loads(alice_body), json.loads(bob_body)
            assert {model["id"] for model in alice_catalog["data"]} == {
                "chat",
                "image",
                "pooled",
                "elephant-1",
                "vendor/team-b",
                "external-chat",
            }
            assert {model["slug"] for model in alice_catalog["models"]} == {"chat", "pooled", "vendor/team-b"}
            assert set(alice_catalog["chat_models"]) == {"chat", "pooled", "vendor/team-b", "external-chat"}
            assert [model["id"] for model in bob_catalog["data"]] == ["chat"]
            assert [model["slug"] for model in bob_catalog["models"]] == ["chat"]
        finally:
            podman.remove_container(container)
