"""Unified provider inventory validation, template routing and secret lifecycle guards."""

import hashlib
import json
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from agw_local_podman import local_podman
from fake_http import DrainingHandler, serve
from seed_harness import LOGIN, FakeBao
from test_agw_admin_identities import MANAGE_PLAY, PHASE1, REPO, SECRETS, _ansible, _task
from test_agw_decision_route import BODY
from test_agw_decision_route import Backend as DecisionBackend
from test_agw_image_route import _recorder
from test_agw_stream_usage import IMAGE, _free_port

UNIFIED_GUARD = "Refuse a malformed unified provider declaration"
ROTATION_GUARD = "Refuse a malformed unified provider declaration before key rotation"
PROVIDER = "example-provider"
CALLER_KEY = "synthetic-caller-key-001"
RESTRICTED_KEY = "synthetic-restricted-key-002"
POOL_KEY = "synthetic-pool-key-003"
HOP_KEY = "synthetic-private-hop-key-004"
TEXT_KEY = "synthetic-text-upstream-key-005"
IMAGE_KEY = "synthetic-image-upstream-key-006"
DECISION_KEY = "synthetic-decision-upstream-key-007"
CONFIG_TEMPLATE = REPO / "platform/services/agentgateway/deployment/templates/config.yaml.j2"
ENV_TEMPLATE = CONFIG_TEMPLATE.with_name("env.j2")


def _userinfo_upstream():
    scheme = "http"
    return f"{scheme}://user:pass@host.containers.internal:1234/v1"


def _inventory(tmp_path: Path, host_vars: dict, host="gw-local") -> dict:
    out = tmp_path / "unified.json"
    task = {
        "ansible.builtin.copy": {
            "content": "{{ {'problems': _agw_unified_problems, 'defs': _secret_definitions} | to_json }}",
            "dest": str(out),
        }
    }
    r = _ansible(tmp_path, host_vars, [task], host=host)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def _unified(**extra) -> dict:
    return {
        "agw_unified_provider_enabled": True,
        "agw_own_provider_name": PROVIDER,
        "agw_ui_enabled": False,
        "agw_models": [
            {"name": "chat"},
            {"name": "image", "provider": "image"},
            {"name": "pooled", "pool_identity": "pool-test"},
        ],
        "agw_upstream_base_url": "http://host.containers.internal:1234/v1",
        "agw_image_base_url": "http://host.containers.internal:5678",
        "agw_clients": ["opencode", "restricted", "pool-test"],
        "agw_client_policies": {
            "opencode": {"tokens_per_hour": 1000},
            "restricted": {"allowed_models": ["chat"], "tokens_per_hour": 1000},
            "pool-test": {"tokens_per_hour": 60},
        },
        "agw_image_identities": ["opencode"],
        "agw_decision_route_enabled": True,
        "agw_decision_backend": "host.containers.internal:8888",
        "agw_decision_route_identities": ["opencode"],
        "agw_upstream_requires_key": True,
        "secrets": {
            **SECRETS,
            "client_opencode": CALLER_KEY,
            "client_restricted": RESTRICTED_KEY,
            "client_pool-test": POOL_KEY,
            "vllm_api_key": TEXT_KEY,
            "image_api_key": IMAGE_KEY,
            "decision_api_key": DECISION_KEY,
            "agw_unified_hop_key": HOP_KEY,
        },
        **extra,
    }


def _private_addresses():
    # Build synthetic RFC1918 values from parts so they are not mistaken for site inventory.
    return (".".join(["10", "42", "0", "11"]), ".".join(["192", "168", "20", "9"]), ".".join(["172", "16", "4", "2"]))


def _render_actual(tmp_path: Path, *, host_vars: dict | None = None, **overrides) -> tuple[dict, str]:
    host_vars = {**(_unified() if host_vars is None else host_vars), **overrides}
    tasks = [
        {"ansible.builtin.template": {"src": str(source), "dest": str(tmp_path / dest), "mode": "0600"}}
        for source, dest in ((CONFIG_TEMPLATE, "config.yaml"), (ENV_TEMPLATE, "env"))
    ]
    result = _ansible(tmp_path, host_vars, tasks, host="gw-local")
    assert result.returncode == 0, result.stdout + result.stderr
    return yaml.safe_load((tmp_path / "config.yaml").read_text()), (tmp_path / "env").read_text()


def _wait_gateway(port: int) -> None:
    deadline = time.time() + 30
    while True:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
            return
        except urllib.error.HTTPError:
            return
        except OSError:
            if time.time() >= deadline:
                raise
            time.sleep(0.25)


def _start_gateway(config_path: Path, env_path: Path, podman, *, direct_port: int | None = None) -> tuple[str, int]:
    port = _free_port()
    name = "agw-unified-" + uuid.uuid4().hex[:12]
    command = [
        "run",
        "-d",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "-p",
        f"127.0.0.1:{port}:4000",
    ]
    if direct_port is not None:
        command.extend(["-p", f"127.0.0.1:{direct_port}:4003"])
    command.extend(
        [
            "--env-file",
            str(env_path),
            "--env",
            "AGW_DATABASE_URL=sqlite:///tmp/budget.db",
            "-v",
            f"{config_path}:/config.yaml:ro",
            IMAGE,
            "-f",
            "/config.yaml",
        ]
    )
    try:
        started = podman.run(command, timeout=60)
        assert started.returncode == 0, "pinned unified gateway did not start"
        _wait_gateway(port)
    except BaseException as primary_error:
        try:
            podman.remove_container(name)
        except BaseException:
            if hasattr(primary_error, "add_note"):
                primary_error.add_note("unified gateway startup cleanup failed")
        raise
    return name, port


def _request(port: int, method: str, path: str, key: str, body: dict | None = None) -> tuple[int, bytes]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def _models(port: int, key: str) -> list[str]:
    status, body = _request(port, "GET", "/v1/models", key)
    assert status == 200, body
    return [model["id"] for model in json.loads(body)["data"]]


class _TextBackend:
    """Record text and Responses traffic, including the replacement key and canceled streams."""

    def __init__(self, stack):
        self.seen = []
        self.cancel_seen = False
        owner = self

        class Handler(DrainingHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.seen.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
                if self.path == "/v1/responses":
                    payload = {
                        "id": "response_synthetic",
                        "object": "response",
                        "status": "completed",
                        "model": "chat",
                        "output": [
                            {
                                "id": "msg_synthetic",
                                "type": "message",
                                "status": "completed",
                                "role": "assistant",
                                "content": [{"type": "output_text", "annotations": [], "text": "native response"}],
                            }
                        ],
                        "usage": {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50},
                    }
                    data = json.dumps(payload).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                if body.get("stream"):
                    options = body.get("stream_options") or {}
                    answer = {
                        "id": "synthetic",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "chat",
                        "choices": [{"index": 0, "delta": {"content": "ok"}, "finish_reason": None}],
                    }
                    if options.get("continuous_usage_stats"):
                        answer["usage"] = {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50}
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    try:
                        for index in range(30):
                            answer["choices"][0]["delta"]["content"] = "ok" if index == 0 else "x"
                            self.wfile.write(f"data: {json.dumps(answer)}\n\n".encode())
                            self.wfile.flush()
                            time.sleep(0.05)
                        self.wfile.write(b"data: [DONE]\n\n")
                        self.wfile.flush()
                    except OSError:
                        owner.cancel_seen = True
                    return
                payload = {
                    "id": "synthetic",
                    "object": "chat.completion",
                    "created": 1,
                    "model": body.get("model", "chat"),
                    "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
                    "choices": [
                        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}
                    ],
                }
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.url = stack.enter_context(serve(Handler, host="0.0.0.0"))


def _disconnect_stream(port: int, key: str) -> None:
    body = json.dumps(
        {
            "model": "chat",
            "messages": [{"role": "user", "content": "synthetic"}],
            "stream": True,
            "stream_options": {"include_usage": False},
        }
    ).encode()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as connection:
        connection.sendall(
            b"POST /v1/chat/completions HTTP/1.1\r\nHost: gateway\r\nContent-Type: application/json\r\n"
            + f"Authorization: Bearer {key}\r\nContent-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        received = b""
        while b'"delta"' not in received:
            chunk = connection.recv(4096)
            assert chunk, received
            received += chunk


def test_disabled_by_default_does_not_declare_the_unified_hop_key(tmp_path):
    got = _inventory(tmp_path, {"agw_models": [{"name": "m"}]})

    assert got["problems"] == []
    assert not any(d["name"] == "agw_unified_hop_key" for d in got["defs"])


def test_valid_unified_inventory_declares_a_distinct_managed_hop_key(tmp_path):
    got = _inventory(tmp_path, _unified())

    assert got["problems"] == []
    assert {"name": "agw_unified_hop_key", "type": "random", "length": 48} in got["defs"]


def test_private_ipv4_upstreams_pass_the_existing_transport_rule(tmp_path):
    text_ip, image_ip, decision_ip = _private_addresses()
    got = _inventory(
        tmp_path,
        _unified(
            agw_upstream_base_url=f"http://{text_ip}:1234/v1",
            agw_image_base_url=f"http://{image_ip}:5678",
            agw_decision_backend=f"{decision_ip}:8888",
        ),
        host="gw",
    )

    assert got["problems"] == []


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({"agw_unified_provider_enabled": "true"}, "native boolean"),
        ({"agw_models": [{"name": "chat"}]}, "image model"),
        ({"agw_loopback_port": "04003"}, "agw_loopback_port"),
        ({"agw_own_provider_name": ""}, "agw_own_provider_name"),
        ({"agw_image_provider_name": "image-name"}, "agw_image_provider_name"),
        (
            {"agw_models": [{"name": "chat", "provider": "future-provider"}, {"name": "image", "provider": "image"}]},
            "unsupported provider",
        ),
        ({"agw_upstream_base_url": "https://localhost:1234/v1"}, "private HTTP"),
        ({"agw_upstream_base_url": _userinfo_upstream()}, "userinfo"),
        ({"agw_upstream_base_url": "http://host.containers.internal:1234/v1?x=1"}, "query"),
        ({"agw_image_base_url": "http://host.containers.internal:5678/v1"}, "origin only"),
        ({"agw_decision_route_enabled": False}, "decision catalog"),
        ({"agw_upstream_requires_key": False}, "keyed"),
    ],
)
def test_invalid_unified_inventory_is_refused(tmp_path, changes, expected):
    got = _inventory(tmp_path, _unified(**changes))

    assert any(expected in problem for problem in got["problems"]), got["problems"]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:1234/v1",
        "http://127.0.0.1:4000/v1",
        "http://localhost:4003/v1",
        "http://agentgateway:4003/v1",
        "http://host.containers.internal:4002/v1",
        "http://host.containers.internal:4003/v1",
        "http://agentgateway:4002/v1",
        "http://host.containers.internal/v1",
        "http://host.containers.internal:70000/v1",
        "http://host.containers.internal:1234/v1/#fragment",
        "http://host.containers.internal:1234/v1\n",
    ],
)
def test_unsafe_or_unbounded_text_upstreams_are_refused(tmp_path, url):
    got = _inventory(tmp_path, _unified(agw_upstream_base_url=url))

    assert got["problems"], url


def test_pooled_text_without_an_unpooled_first_party_model_is_refused(tmp_path):
    got = _inventory(
        tmp_path,
        _unified(
            agw_models=[{"name": "chat", "pool_identity": "pool-a"}, {"name": "image", "provider": "image"}],
        ),
    )

    assert any("unpooled" in problem for problem in got["problems"])


def test_local_hostnames_require_local_inventory(tmp_path):
    got = _inventory(tmp_path, _unified(), host="gw")
    assert sum("private HTTP host" in problem for problem in got["problems"]) == 3


def test_decision_backend_must_be_private_http(tmp_path):
    got = _inventory(tmp_path, _unified(agw_decision_backend="example.com:8888"))

    assert any("decision" in problem and "private HTTP" in problem for problem in got["problems"])


def test_decision_backend_refusal_does_not_echo_userinfo(tmp_path):
    refusal = _ansible(
        tmp_path,
        _unified(agw_decision_backend="username:password@host.containers.internal:8888"),
        [_task(PHASE1, UNIFIED_GUARD)],
        host="gw-local",
    )

    assert refusal.returncode != 0
    assert "username:password" not in refusal.stdout + refusal.stderr


def test_fixed_private_hop_port_cannot_be_configured_for_another_listener(tmp_path):
    got = _inventory(tmp_path, _unified(agw_loopback_port=4003))

    assert any("fixed unified provider listener port 4003" in problem for problem in got["problems"])


def test_unused_loopback_port_is_not_reserved_from_local_upstream(tmp_path):
    got = _inventory(
        tmp_path,
        _unified(
            agw_models=[{"name": "chat"}, {"name": "image", "provider": "image"}],
            agw_loopback_port=4002,
            agw_upstream_base_url="http://host.containers.internal:4002/v1",
            agw_mcp_enabled=False,
        ),
    )

    assert not any("agw_upstream_base_url must not target a gateway listener" in p for p in got["problems"])


def test_image_key_sharing_still_omits_the_separate_image_key(tmp_path):
    got = _inventory(tmp_path, _unified(agw_image_uses_vllm_key=True))

    assert got["problems"] == []
    assert not any(d["name"] == "image_api_key" for d in got["defs"])


@pytest.mark.parametrize(
    "play,guard,barriers",
    [
        (
            PHASE1,
            UNIFIED_GUARD,
            ["Manage secrets and render env + config", "Place the monorepo + ensure podman/compose"],
        ),
        (
            MANAGE_PLAY,
            ROTATION_GUARD,
            [
                "Authenticate to OpenBao",
                "Rotate: merge the new value into the client field (siblings preserved, write verified)",
                "Revoke: remove the client field (shared merge task, merge-patch null, absence verified)",
            ],
        ),
    ],
    ids=["deploy", "rotate-or-revoke"],
)
@pytest.mark.parametrize(
    "changes",
    [
        {"agw_upstream_base_url": "http://example.com:1234/v1"},
        {"agw_image_identities": ["missing"]},
        {"agw_decision_route_identities": ["missing"]},
        {"agw_models": [{"name": "chat*"}, {"name": "image", "provider": "image"}]},
    ],
)
def test_refuse_bad_declarations_before_mutation(tmp_path, play, guard, barriers, changes):
    names = [task.get("name") for task in play["tasks"]]
    assert all(names.index(guard) < names.index(step) for step in barriers)
    sentinel = tmp_path / "after-guard"
    result = _ansible(
        tmp_path,
        _unified(**changes),
        [
            _task(play, guard),
            {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}},
        ],
        host="gw-local",
    )
    assert result.returncode != 0 and "The unified provider cannot be rendered" in result.stdout
    assert not sentinel.exists()


@pytest.mark.parametrize("action", ["rotate", "revoke"])
@pytest.mark.parametrize("enabled,hop,valid", [(True, TEXT_KEY, False), (True, HOP_KEY, True), (False, TEXT_KEY, True)])
def test_key_management_checks_stored_credentials_before_either_write(tmp_path, action, enabled, hop, valid):
    hv = _unified(agw_unified_provider_enabled=enabled)
    stored = hv.pop("secrets")
    stored["agw_unified_hop_key"] = hop

    class Store(FakeBao):
        requests = []

        def do_GET(self):
            self.record("GET")
            self.reply({"data": {"data": stored}})

    names = [task.get("name") for task in MANAGE_PLAY["tasks"]]
    guard = "Validate stored unified provider credentials before changing a client key"
    write = next(name for name in names if name and name.startswith(action.title() + ": ") and "field" in name)
    assert names.index("Authenticate to OpenBao") < names.index(guard) < names.index(write)
    sentinel = tmp_path / "before-write"
    with serve(Store) as address:
        result = _ansible(
            tmp_path,
            hv,
            [_task(MANAGE_PLAY, guard), {"ansible.builtin.file": {"path": str(sentinel), "state": "touch"}}],
            {
                "_action": action,
                "_bao_url": address,
                "service_name": "agentgateway",
                "_bao_auth": {"json": {"auth": {"client_token": LOGIN}}},
            },
            host="gw-local",
        )
    assert Store.requests == ([("GET", "/v1/secret/data/services/agentgateway")] if enabled else [])
    assert (result.returncode == 0) == valid
    assert sentinel.exists() == valid
    assert all(value not in result.stdout + result.stderr for value in [LOGIN, TEXT_KEY, HOP_KEY, CALLER_KEY])


@pytest.mark.parametrize("source", [CONFIG_TEMPLATE, ENV_TEMPLATE], ids=["config", "env"])
@pytest.mark.parametrize("change", ["string-flag", "public", "missing", "blank", "collision", "missing-text", "glob"])
def test_direct_render_fails_closed(tmp_path, source, change):
    hv = _unified()
    if change == "string-flag":
        hv["agw_unified_provider_enabled"] = "false"
    elif change == "glob":
        hv["agw_models"][0]["name"] = "chat*"
    elif change == "public":
        hv["agw_image_base_url"] = "http://example.com:8080"
    elif change == "missing":
        del hv["secrets"]["agw_unified_hop_key"]
    elif change == "missing-text":
        del hv["secrets"]["vllm_api_key"]
    else:
        hv["secrets"]["agw_unified_hop_key"] = " " if change == "blank" else CALLER_KEY
    dest = tmp_path / "render"
    result = _ansible(
        tmp_path, hv, [{"ansible.builtin.template": {"src": str(source), "dest": str(dest)}}], host="gw-local"
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0 and "Invalid unified provider" in output, output
    assert not dest.exists()
    assert all(key not in output for key in [CALLER_KEY, HOP_KEY, TEXT_KEY, IMAGE_KEY, DECISION_KEY])


@pytest.mark.parametrize("hop", [None, HOP_KEY, TEXT_KEY])
def test_stored_hop_is_generated_or_reused_but_never_shared(tmp_path, hop):
    hv = _unified()
    keys = hv.pop("secrets")
    keys.pop("agw_unified_hop_key")
    if hop:
        keys["agw_unified_hop_key"] = hop
    hv["_existing"] = keys
    result = _ansible(
        tmp_path,
        hv,
        [
            {
                "ansible.builtin.assert": {
                    "that": "'agw_unified_hop_key' in _secret_definitions | map(attribute='name') | list"
                }
            }
        ],
        host="gw-local",
    )
    output = result.stdout + result.stderr
    assert (result.returncode == 0) == (hop != TEXT_KEY), output
    assert TEXT_KEY not in output


def test_unified_provider_off_preserves_the_existing_named_provider_render(tmp_path):
    omitted, explicit = tmp_path / "omitted", tmp_path / "explicit"
    omitted.mkdir()
    explicit.mkdir()
    host_vars = _unified(agw_image_provider_name="named-image")
    host_vars.pop("agw_unified_provider_enabled")
    _render_actual(omitted, host_vars=host_vars)
    _render_actual(explicit, host_vars={**host_vars, "agw_unified_provider_enabled": False})

    omitted_bytes = (omitted / "config.yaml").read_bytes() + b"\0" + (omitted / "env").read_bytes()
    explicit_bytes = (explicit / "config.yaml").read_bytes() + b"\0" + (explicit / "env").read_bytes()
    assert omitted_bytes == explicit_bytes


def test_unified_provider_render_references_one_hop_and_preserves_other_routes(tmp_path):
    hv = _unified()
    hv["agw_models"][0]["upstream_model"] = "served-chat"
    hv["agw_models"].extend(
        [
            {"name": "remote", "provider": "openrouter", "upstream_model": "vendor/model"},
            {"name": "external", "provider": "anthropic", "pool_identity": "pool-test"},
        ]
    )
    hv["agw_openrouter_identities"] = hv["agw_anthropic_identities"] = ["opencode"]
    hv["secrets"].update(openrouter_api_key="synthetic-router", anthropic_api_key="synthetic-vendor")
    config, env = _render_actual(tmp_path, host_vars=hv)
    models = {model["name"]: model for model in config["llm"]["models"]}
    assert models["chat"]["params"] == {"model": "served-chat"}
    assert models["remote"]["provider"] == "openrouter"
    assert models["pool/external"]["provider"] == "anthropic"
    assert "authorization" not in models["external"]
    for name in ("chat", "image", "elephant-1", "pool/pooled"):
        assert models[name]["provider"] == {"reference": PROVIDER}
        assert "params" not in models[name] or set(models[name]["params"]) == {"model"}

    assert config["llm"]["providers"] == [
        {
            "name": PROVIDER,
            "provider": {"custom": {"formats": [{"type": "completions"}, {"type": "responses"}]}},
            "params": {"baseUrl": "http://127.0.0.1:4003", "apiKey": "$AGW_UNIFIED_HOP_KEY"},
        }
    ]
    private = config["gateways"]["private"]
    assert private == {
        "port": 4003,
        "authorization": {"rules": [{"require": 'source.address == "127.0.0.1"'}]},
    }
    assert "private" not in config["llm"]["gateways"]
    assert config["gateways"]["loopback"]["port"] == 4002
    assert models["chat"]["transformation"]["stream_options"]
    assert models["elephant-1"]["authorization"]["rules"] == [
        {"require": 'request.method == "GET" && request.path == "/v1/models"'}
    ]
    routes = {route["name"]: route for route in config["routes"]}
    assert routes["private-chat"]["matches"] == [
        {"method": "POST", "path": {"exact": "/v1/chat/completions"}},
        {"method": "POST", "path": {"exact": "/v1/responses"}},
    ]
    assert routes["private-image"]["matches"] == [{"method": "POST", "path": {"exact": "/v1/images/generations"}}]
    hop_hash = "sha256:" + hashlib.sha256(HOP_KEY.encode()).hexdigest()
    for route in ("private-chat", "private-image"):
        assert routes[route]["gateways"] == ["private"]
        assert routes[route]["policies"]["apiKey"] == {
            "mode": "strict",
            "location": {"header": {"name": "authorization", "prefix": "Bearer "}},
            "keys": [{"keyHash": hop_hash, "metadata": {"name": "private-hop"}}],
        }
    assert routes["private-chat"]["policies"]["backendAuth"]["key"] == "$VLLM_API_KEY"
    assert routes["private-image"]["policies"]["backendAuth"]["key"] == "$IMAGE_API_KEY"
    assert "AGW_UNIFIED_HOP_KEY=" + HOP_KEY + "\n" in env
    rendered = (tmp_path / "config.yaml").read_text()
    for secret in (HOP_KEY, TEXT_KEY, IMAGE_KEY, DECISION_KEY):
        assert secret not in rendered
    public_names = {key["metadata"]["name"] for key in config["llm"]["policies"]["apiKey"]["keys"]}
    assert "private-hop" not in public_names
    assert config["routes"][-1]["name"] == "decision"


def test_the_original_unified_render_routes_on_the_pinned_image(tmp_path):
    podman = local_podman()
    if podman is None:
        pytest.skip("Podman is unavailable; local pinned gateway proof requires the cached image")
    podman.require_images((IMAGE,))
    with ExitStack() as stack:
        chat = _TextBackend(stack)
        image_seen = []
        image_url = stack.enter_context(serve(_recorder(image_seen), host="0.0.0.0"))
        DecisionBackend.seen = []
        decision_url = stack.enter_context(serve(DecisionBackend, host="0.0.0.0"))
        hv = _unified(
            agw_upstream_base_url=f"http://host.containers.internal:{urlsplit(chat.url).port}/v1",
            agw_image_base_url=f"http://host.containers.internal:{urlsplit(image_url).port}",
            agw_decision_backend=f"host.containers.internal:{urlsplit(decision_url).port}",
            agw_client_policies={
                "opencode": {"tokens_per_hour": 1000},
                "restricted": {"allowed_models": ["chat"], "tokens_per_hour": 30},
                "pool-test": {"tokens_per_hour": 30},
            },
        )
        _render_actual(tmp_path, **hv)
        direct_port = _free_port()
        name, port = _start_gateway(tmp_path / "config.yaml", tmp_path / "env", podman, direct_port=direct_port)
        direct_before = (len(chat.seen), len(image_seen), len(DecisionBackend.seen))
        try:
            assert set(_models(port, CALLER_KEY)) == {"chat", "image", "pooled", "elephant-1"}
            assert _models(port, RESTRICTED_KEY) == ["chat"]

            denied = [
                ("POST", "/v1/chat/completions", {"model": "image", "messages": []}, CALLER_KEY),
                ("POST", "/v1/images/generations", {"model": "chat", "prompt": "synthetic"}, CALLER_KEY),
                ("GET", "/v1/images/generations", {"model": "image"}, CALLER_KEY),
                ("POST", "/v1/chat/completions/extra", {"model": "chat", "messages": []}, CALLER_KEY),
                ("POST", "/v1/chat/completions", {"model": "elephant-1", "messages": []}, CALLER_KEY),
                ("POST", "/v1/responses", {"model": "elephant-1", "input": "synthetic"}, CALLER_KEY),
                ("POST", "/v1/images/generations", {"model": "elephant-1", "prompt": "synthetic"}, CALLER_KEY),
                ("POST", "/v1/responses", {"model": "image", "input": "synthetic"}, CALLER_KEY),
                ("POST", "/v1/embeddings", {"model": "elephant-1", "input": "synthetic"}, CALLER_KEY),
                ("POST", "/v1/images/generations", {"model": "image", "prompt": "synthetic"}, RESTRICTED_KEY),
            ]
            assert _request(port, "GET", "/v1/models", HOP_KEY)[0] == 401
            assert _request(port, "POST", "/v1/decide", RESTRICTED_KEY, BODY)[0] == 401
            for method, path, body, key in denied:
                status, _ = _request(port, method, path, key, body)
                assert status in (403, 404, 405), (method, path, status)
            assert (len(chat.seen), len(image_seen), len(DecisionBackend.seen)) == direct_before

            status, _ = _request(
                port,
                "POST",
                "/v1/chat/completions",
                CALLER_KEY,
                {"model": "chat", "messages": [{"role": "user", "content": "synthetic"}]},
            )
            assert status == 200
            status, response = _request(
                port, "POST", "/v1/responses", CALLER_KEY, {"model": "chat", "input": "synthetic"}
            )
            assert status == 200
            assert json.loads(response)["output"][0]["content"][0]["text"] == "native response"
            status, _ = _request(
                port, "POST", "/v1/images/generations", CALLER_KEY, {"model": "image", "prompt": "synthetic"}
            )
            assert status == 200
            status, _ = _request(port, "POST", "/v1/decide", CALLER_KEY, BODY)
            assert status == 200
            assert [entry["path"] for entry in chat.seen] == ["/v1/chat/completions", "/v1/responses"]
            assert {entry["auth"] for entry in chat.seen} == {f"Bearer {TEXT_KEY}"}
            assert chat.seen[1]["body"] == {"model": "chat", "input": "synthetic"}
            assert image_seen == [{"path": "/v1/images/generations", "auth": f"Bearer {IMAGE_KEY}"}]
            assert DecisionBackend.seen == [{"method": "POST", "path": "/v1/decide", "auth": f"Bearer {DECISION_KEY}"}]

            status, _ = _request(
                direct_port, "POST", "/v1/chat/completions", HOP_KEY, {"model": "chat", "messages": []}
            )
            assert status == 403
            assert len(chat.seen) == 2

            status, stream = _request(
                port,
                "POST",
                "/v1/chat/completions",
                CALLER_KEY,
                {"model": "chat", "messages": [], "stream": True, "stream_options": {"include_usage": False}},
            )
            assert status == 200 and b"[DONE]" in stream and b'"usage"' in stream
            assert chat.seen[-1]["body"]["stream_options"] == {
                "include_usage": True,
                "continuous_usage_stats": True,
            }

            _disconnect_stream(port, RESTRICTED_KEY)
            deadline = time.time() + 5
            while not chat.cancel_seen and time.time() < deadline:
                time.sleep(0.05)
            assert chat.cancel_seen
            before_cancelled_budget = len(chat.seen)
            status, _ = _request(
                port, "POST", "/v1/chat/completions", RESTRICTED_KEY, {"model": "chat", "messages": []}
            )
            assert status == 429
            assert len(chat.seen) == before_cancelled_budget

            pool_before = len(chat.seen)
            for expected in (200, 429):
                status, _ = _request(
                    port, "POST", "/v1/chat/completions", CALLER_KEY, {"model": "pooled", "messages": []}
                )
                assert status == expected
            assert len(chat.seen) == pool_before + 1
        finally:
            primary_error = sys.exc_info()[1]
            try:
                podman.remove_container(name)
            except Exception as cleanup_error:
                if primary_error is not None and hasattr(primary_error, "add_note"):
                    primary_error.add_note("unified gateway fixture cleanup failed")
                else:
                    raise RuntimeError("unified gateway fixture cleanup failed") from cleanup_error

        limited = tmp_path / "limited"
        limited.mkdir()
        _render_actual(limited, **{**hv, "agw_rate_requests_per_minute_total": 2})
        limit_name, limit_port = _start_gateway(limited / "config.yaml", limited / "env", podman)
        try:
            for expected in (200, 200, 429):
                status, _ = _request(
                    limit_port, "POST", "/v1/chat/completions", CALLER_KEY, {"model": "chat", "messages": []}
                )
                assert status == expected
            assert len(chat.seen) == pool_before + 3
        finally:
            primary_error = sys.exc_info()[1]
            try:
                podman.remove_container(limit_name)
            except Exception as cleanup_error:
                if primary_error is not None and hasattr(primary_error, "add_note"):
                    primary_error.add_note("limited gateway fixture cleanup failed")
                else:
                    raise RuntimeError("limited gateway fixture cleanup failed") from cleanup_error
