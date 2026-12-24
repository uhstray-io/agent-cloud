"""Image models (AC-787, U4a): an `agw_models` entry with `provider: image` is served by the image server with its own
key. Identities outside the image union are denied it, a chat picker never picks it, and with no image model the
rendered config and env stay what they were before."""

import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from fake_http import DrainingHandler, serve
from test_agw_admin_identities import DEPLOY, PHASE1, PHASE3, _ansible, _task
from test_agw_anthropic import PICK_TASK, PLACE_TASK, checks, run_pick
from test_agw_model_pool import BASE, _keys, _play, _render
from test_agw_openrouter import CONFORMANCE, ISOLATION, _mcp_model, _templar
from test_agw_stream_usage import IMAGE, _free_port, _post, live

URL = "http://img.invalid:9000"
IMG = {"name": "z-image-turbo", "provider": "image"}
VLLM = {"name": "gpt-oss-120b"}
ANTHROPIC = {"name": "claude-haiku-5-5", "provider": "anthropic", "pool_identity": "anthropic-pool"}
PROVIDER = "uhstray-io-image"
# Synthetic values only, visibly fake.
SECRETS = {
    **BASE["secrets"],
    "client_ws": "ws-key-2222",
    "client_imgonly": "img-only-3333",
    "image_api_key": "img-secret-9",
    "vllm_api_key": "vllm-key-4444",
    "anthropic_api_key": "anth-key-5555",
    "client_anthropic-pool": "anth-pool-6666",
}
IMAGE_PATH = "/v1/images/generations"
GUARD = "Refuse a malformed image model declaration"
TRANSPORT = "Refuse a cleartext image server outside the private network"


def _vars_value(tmp: Path, expr: str, **hv):
    out = tmp / "value.json"
    r = _play(
        tmp, {**BASE, **hv}, [{"ansible.builtin.copy": {"content": "{{ " + expr + " | to_json }}", "dest": str(out)}}]
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def _image_problems(tmp: Path, **hv) -> list[str]:
    return _vars_value(tmp, "_agw_image_problems", **hv)


def _good(**extra) -> dict:
    return {"agw_models": [VLLM, IMG], "agw_image_base_url": URL, "agw_image_identities": ["opencode"], **extra}


def _allowed(cfg: dict, name: str):
    return _keys(cfg)[name].get("allowedModels")


def _image_entries(cfg: dict) -> list:
    return [m for m in cfg["llm"]["models"] if m["name"] == IMG["name"]]


# ── Render ────────────────────────────────────────────────────────────────────


def test_no_image_model_means_no_image_provider_and_no_image_key(tmp_path):
    cfg, env = _render(tmp_path, agw_models=[VLLM])
    assert "providers" not in cfg["llm"]
    assert "IMAGE_API_KEY" not in env
    assert _image_entries(cfg) == []


def test_image_settings_without_an_image_model_render_byte_for_byte_the_same(tmp_path):
    plain, with_settings = tmp_path / "plain", tmp_path / "settings"
    plain.mkdir()
    with_settings.mkdir()
    _render(plain, agw_models=[VLLM], agw_own_provider_name="own-vllm", secrets=SECRETS)
    _render(
        with_settings,
        agw_models=[VLLM],
        agw_own_provider_name="own-vllm",
        agw_image_base_url=URL,
        agw_image_identities=["opencode"],
        agw_image_provider_name=PROVIDER,
        secrets=SECRETS,
    )
    for name in ("config.yaml", "env"):
        assert (plain / name).read_text() == (with_settings / name).read_text(), name


@pytest.fixture(scope="module")
def inline(tmp_path_factory):
    """One inline-mode render shared by the tests that read it: (config, env text, config.yaml text)."""
    tmp = tmp_path_factory.mktemp("inline")
    cfg, env = _render(
        tmp, agw_models=[VLLM, IMG], agw_image_base_url=URL, agw_image_identities=["opencode"], secrets=SECRETS
    )
    return cfg, env, (tmp / "config.yaml").read_text()


def test_inline_mode_renders_the_image_entry_with_its_own_key_and_no_transformation(inline):
    cfg, env, text = inline
    assert _image_entries(cfg) == [
        {
            "name": "z-image-turbo",
            "provider": {"custom": {"formats": [{"type": "completions"}]}},
            "params": {"baseUrl": URL, "apiKey": "$IMAGE_API_KEY"},
        }
    ]
    assert "providers" not in cfg["llm"]
    assert "IMAGE_API_KEY=img-secret-9\n" in env
    assert "img-secret-9" not in text


def test_an_image_name_ending_in_a_colon_renders_as_that_name(tmp_path):
    # The image name pattern accepts ':', and a plain `- name: z-image:` does not parse as YAML.
    colon = {"name": "z-image:", "provider": "image"}
    assert _image_problems(tmp_path, **_good(agw_models=[VLLM, colon])) == []
    cfg, _ = _render(
        tmp_path, agw_models=[VLLM, colon], agw_image_base_url=URL, agw_image_identities=["opencode"], secrets=SECRETS
    )
    assert [m["name"] for m in cfg["llm"]["models"]] == ["gpt-oss-120b", "z-image:"]


def test_named_mode_renders_one_providers_list_with_the_vllm_entry_first(tmp_path):
    for own in (None, "own-vllm"):
        d = tmp_path / str(own)
        d.mkdir()
        hv = {
            "agw_models": [VLLM, IMG],
            "agw_image_base_url": URL,
            "agw_image_identities": ["opencode"],
            "agw_image_provider_name": PROVIDER,
            "secrets": SECRETS,
        }
        if own:
            hv["agw_own_provider_name"] = own
        cfg, _ = _render(d, **hv)
        providers = cfg["llm"]["providers"]
        assert [p["name"] for p in providers] == ([own] if own else []) + [PROVIDER]
        assert providers[-1] == {
            "name": PROVIDER,
            "provider": {"custom": {"formats": [{"type": "completions"}]}},
            "params": {"baseUrl": URL, "apiKey": "$IMAGE_API_KEY"},
        }
        assert _image_entries(cfg) == [{"name": "z-image-turbo", "provider": {"reference": PROVIDER}}]


# ── Allow lists ───────────────────────────────────────────────────────────────


def test_an_identity_outside_the_union_loses_the_image_name_from_its_allowed_models(tmp_path):
    hv = {
        "agw_models": [VLLM, IMG, {"name": "other"}],
        "agw_image_base_url": URL,
        "agw_clients": ["opencode", "ws"],
        "agw_image_identities": ["opencode"],
        "secrets": SECRETS,
        "agw_client_policies": {"ws": {"allowed_models": ["z-image-turbo", "other"]}},
    }
    cfg, _ = _render(tmp_path, **hv)
    assert _allowed(cfg, "ws") == ["other"]


def test_an_identity_outside_both_unions_loses_the_image_and_the_anthropic_names(tmp_path):
    cfg, _ = _render(
        tmp_path,
        agw_models=[VLLM, IMG, ANTHROPIC],
        agw_image_base_url=URL,
        agw_clients=["opencode", "ws"],
        agw_image_identities=["opencode"],
        agw_anthropic_identities=["opencode"],
        secrets=SECRETS,
    )
    assert _allowed(cfg, "ws") == ["gpt-oss-120b"]


def test_legacy_shared_loses_the_image_name_when_it_is_outside_the_union(inline):
    cfg = inline[0]
    legacy = next(k for k in cfg["llm"]["policies"]["apiKey"]["keys"] if k["metadata"]["name"] == "legacy-shared")
    assert legacy.get("allowedModels") == ["gpt-oss-120b"]


def test_image_admins_adds_the_admin_identities_to_the_union(tmp_path):
    # alice is in the union through the admin list: unrestricted, so no allowedModels key and the image name is kept.
    cfg, _ = _render(tmp_path, **_good(agw_image_identities=[], agw_image_admins=True, secrets=SECRETS))
    assert _allowed(cfg, "alice") is None
    off = tmp_path / "off"
    off.mkdir()
    cfg, _ = _render(off, **_good(agw_image_identities=[], agw_image_admins=False, secrets=SECRETS))
    assert "z-image-turbo" not in _allowed(cfg, "alice")


def test_uses_vllm_key_renders_the_vllm_key_as_the_image_key(tmp_path):
    secrets = {k: v for k, v in SECRETS.items() if k != "image_api_key"}
    cfg, env = _render(tmp_path, **_good(agw_image_uses_vllm_key=True), secrets=secrets)
    assert _image_entries(cfg)[0]["params"]["apiKey"] == "$IMAGE_API_KEY"
    assert f"IMAGE_API_KEY={SECRETS['vllm_api_key']}\n" in env
    assert SECRETS["vllm_api_key"] not in (tmp_path / "config.yaml").read_text()


# ── Secrets ───────────────────────────────────────────────────────────────────


def test_the_image_key_is_declared_only_while_an_image_model_exists(tmp_path):
    with_image = checks(tmp_path, {**BASE, **_good()})
    without = tmp_path / "without"
    without.mkdir()
    plain = checks(without, {**BASE, "agw_models": [VLLM]})
    assert {"name": "image_api_key", "type": "existing"} in with_image["defs"]
    assert "image_api_key" in with_image["required"]
    assert not any(d["name"] == "image_api_key" for d in plain["defs"])
    assert "image_api_key" not in plain["required"]


def test_uses_vllm_key_neither_declares_nor_requires_the_image_key(tmp_path):
    got = checks(tmp_path, {**BASE, **_good(agw_image_uses_vllm_key=True)})
    assert not any(d["name"] == "image_api_key" for d in got["defs"])
    assert "image_api_key" not in got["required"]
    assert "vllm_api_key" in got["required"]


# ── Refusals ──────────────────────────────────────────────────────────────────


def test_a_good_image_declaration_has_no_problems(tmp_path):
    assert _image_problems(tmp_path, **_good()) == []


REFUSALS = [
    ("bad-name", {"agw_models": [VLLM, {"name": "z image", "provider": "image"}]}, "the name must match"),
    ("upstream-model", {"agw_models": [VLLM, {**IMG, "upstream_model": "x"}]}, "takes no upstream_model"),
    ("pool-identity", {"agw_models": [VLLM, {**IMG, "pool_identity": "kimi-pool"}]}, "takes no pool_identity"),
    ("duplicate", {"agw_models": [VLLM, IMG, IMG]}, "declared more than once"),
    ("base-path", {"agw_image_base_url": "http://img.invalid:9000/v1"}, "must be the image server origin only"),
    ("base-query", {"agw_image_base_url": "http://img.invalid:9000?x=1"}, "must be the image server origin only"),
    ("base-userinfo", {"agw_image_base_url": "http://u@img.invalid:9000"}, "must be the image server origin only"),
    ("no-identities", {"agw_image_identities": []}, "no identity may call the image models"),
    ("identities-not-a-list", {"agw_image_identities": "opencode"}, "must be a list of identity names"),
    ("internal-identity", {"agw_image_identities": ["mcp-self"]}, "an internal identity"),
    ("undeclared-identity", {"agw_image_identities": ["nobody"]}, "not a declared gateway identity"),
    (
        "vllm-key-not-required",
        {"agw_image_uses_vllm_key": True, "agw_upstream_requires_key": False},
        "agw_image_uses_vllm_key needs the vLLM key",
    ),
    ("provider-malformed", {"agw_image_provider_name": "Image_Name"}, "must be unset, empty or null"),
    ("provider-not-a-string", {"agw_image_provider_name": 5}, "must be unset, empty or null"),
    (
        "provider-is-own",
        {"agw_own_provider_name": PROVIDER, "agw_image_provider_name": PROVIDER},
        "must differ from agw_own_provider_name",
    ),
]


@pytest.mark.parametrize("case,delta,needle", REFUSALS, ids=[c[0] for c in REFUSALS])
def test_each_image_refusal_is_said_in_one_sentence(tmp_path, case, delta, needle):
    got = _image_problems(tmp_path, **{**_good(), **delta})
    assert got and any(needle in p for p in got), got


def test_the_guard_runs_before_anything_is_placed(tmp_path):
    names = [t.get("name") for t in PHASE1["tasks"]]
    assert names.index(GUARD) < names.index(PLACE_TASK)
    r = _ansible(tmp_path, {**BASE, **_good(agw_image_base_url="http://img.invalid:9000/v1")}, [_task(PHASE1, GUARD)])
    assert r.returncode != 0 and "must be the image server origin only" in r.stdout


def test_the_transport_check_names_the_image_server_and_runs_only_with_an_image_model():
    task = _task(PHASE1, TRANSPORT)
    assert task["vars"]["_assert_url_label"] == "image server"
    assert "_agw_image_models | length > 0" in task["when"]


# ── Pickers and probes ────────────────────────────────────────────────────────


def test_the_verify_picks_a_chat_model_first_and_drops_the_image_for_an_outside_identity(tmp_path):
    hv = {
        "agw_models": [IMG, VLLM],
        "agw_clients": ["ws", "opencode"],
        "agw_image_identities": ["ws"],
        "agw_image_base_url": URL,
        "agw_verify_client": "ws",
    }
    assert run_pick(tmp_path, hv, (PICK_TASK,))["models"] == ["gpt-oss-120b", "z-image-turbo"]
    d = tmp_path / "other"
    d.mkdir()
    assert run_pick(d, {**hv, "agw_verify_client": "opencode"}, (PICK_TASK,))["models"] == ["gpt-oss-120b"]


def test_the_mcp_verify_never_asks_an_image_model():
    assert _mcp_model([IMG, VLLM]) == "gpt-oss-120b"


def test_the_conformance_run_never_picks_an_image_model():
    play = next(p for p in yaml.safe_load(CONFORMANCE.read_text()) if "_client_models" in p.get("vars", {}))
    got = _templar(play, ["_client_models"], {"agw_models": [IMG, VLLM], "_client": "ws", "agw_clients": ["ws"]})
    assert got["_client_models"] == ["gpt-oss-120b"]


def test_the_isolation_burst_and_control_never_pick_an_image_model():
    play = next(p for p in yaml.safe_load(ISOLATION.read_text()) if "_burst_models" in p.get("vars", {}))
    got = _templar(
        play,
        ["_openrouter_names", "_burst_models", "_control_models"],
        {"agw_models": [IMG, VLLM], "_burst": "b", "_control": "c"},
    )
    assert got["_burst_models"] == ["gpt-oss-120b"] == got["_control_models"]


# ── Live: the pinned image routes image models to the image server ───────────


def _recorder(seen: list):
    """A fake server that records each POST's path, Authorization and JSON body, then answers 200 with a small body."""

    class H(DrainingHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def do_POST(self):
            # DrainingHandler has already read the body into self.rfile.
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "body": json.loads(raw) if raw else None,
                }
            )
            data = b'{"created": 1, "data": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return H


def _wait_up(port: int) -> None:
    """Return once the gateway answers at all (a 401 from a bad key is an answer, sent without any upstream); fail
    after 30 s, so a gateway that never starts is named here rather than by a later assertion."""
    deadline = time.time() + 30
    while True:
        try:
            _post(port, IMAGE_PATH, {"model": "x"}, key="not-a-key")
            return
        except OSError:
            if time.time() > deadline:
                raise
        time.sleep(0.5)


@live
@pytest.mark.parametrize("named", [False, True], ids=["inline", "named-and-own"])
def test_the_pinned_image_sends_image_models_only_to_the_image_server(tmp_path, named):
    image_seen, chat_seen = [], []
    with (
        serve(_recorder(image_seen), host="0.0.0.0") as image_url,
        serve(_recorder(chat_seen), host="0.0.0.0") as chat_url,
    ):
        image_port, chat_port = urlsplit(image_url).port, urlsplit(chat_url).port
        hv = {
            "agw_models": [VLLM, IMG],
            "agw_clients": ["opencode", "ws", "imgonly"],
            "secrets": SECRETS,
            "agw_upstream_base_url": f"http://host.containers.internal:{chat_port}/v1",
            "agw_image_base_url": f"http://host.containers.internal:{image_port}",
            "agw_image_identities": ["opencode", "imgonly"],
            "agw_client_policies": {"imgonly": {"allowed_models": ["z-image-turbo"]}},
        }
        if named:
            hv.update(agw_image_provider_name=PROVIDER, agw_own_provider_name="own-vllm")
        cfg, _ = _render(tmp_path, **hv)
        cfg["config"]["database"] = {"url": "sqlite:///tmp/budget.db"}
        path = tmp_path / "live.yaml"
        path.write_text(yaml.safe_dump(cfg))
        validate = subprocess.run(
            [
                "podman",
                "run",
                "--pull=never",
                "--rm",
                "-e",
                f"IMAGE_API_KEY={SECRETS['image_api_key']}",
                "-e",
                f"VLLM_API_KEY={SECRETS['vllm_api_key']}",
                "-v",
                f"{path}:/config.yaml:ro",
                IMAGE,
                "-f",
                "/config.yaml",
                "--validate-only",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = validate.stdout + validate.stderr
        assert validate.returncode == 0 and "Configuration is valid" in out, out
        port, name = _free_port(), f"agw-image-route-{_free_port()}"
        subprocess.run(
            [
                "podman",
                "run",
                "-d",
                "--rm",
                "--name",
                name,
                "-e",
                f"IMAGE_API_KEY={SECRETS['image_api_key']}",
                "-e",
                f"VLLM_API_KEY={SECRETS['vllm_api_key']}",
                "-p",
                f"127.0.0.1:{port}:4000",
                "-v",
                f"{path}:/config.yaml:ro",
                IMAGE,
                "-f",
                "/config.yaml",
            ],
            check=True,
            capture_output=True,
        )
        try:
            _wait_up(port)
            keys = {n: SECRETS[f"client_{n}"] for n in ("opencode", "ws", "imgonly")}
            image = {"model": "z-image-turbo", "prompt": "x", "num_inference_steps": 9, "guidance_scale": 0}
            assert _post(port, IMAGE_PATH, image, key=keys["opencode"]) == 200
            assert len(image_seen) == 1
            assert {k: image_seen[0][k] for k in ("path", "auth")} == {
                "path": IMAGE_PATH,
                "auth": f"Bearer {SECRETS['image_api_key']}",
            }
            # The gateway must pass the probe's step count and guidance through to the image server unchanged.
            assert image_seen[0]["body"]["num_inference_steps"] == 9
            assert image_seen[0]["body"]["guidance_scale"] == 0
            assert _post(port, IMAGE_PATH, image, key=keys["ws"]) == 403
            assert _post(port, IMAGE_PATH, {"prompt": "x"}, key=keys["opencode"]) == 400
            assert _post(port, IMAGE_PATH, {"model": "gpt-oss-120b", "prompt": "x"}, key=keys["imgonly"]) == 403
            assert len(image_seen) == 1 and chat_seen == []
        finally:
            subprocess.run(["podman", "rm", "-f", name], capture_output=True)


# ── The image verify (AC-1662): the image identity, the denied identity and the opt-in request ──

IMG_PICK = "Image probes: pick the image identity and the image models it may use"
IMG_ENROLLED = "Image probes: the image identity is an image identity and an enrolled one"
IMG_MODELS = "Image probes: the image identity may use at least one declared image model"
IMG_BODY = "Image probes: set the request body"
IMG_OPT_IN = "Image probes: one real image request (agw_verify_image)"
IMG_DENY_PICK = "Image probes: pick an identity outside the image union"
IMG_TASKS = [
    IMG_PICK,
    IMG_ENROLLED,
    IMG_MODELS,
    IMG_BODY,
    "An unenrolled image request is refused at the gateway (401, never reaches the image server)",
    "Require the keyless image refusal",
    "An image identity lists the image models it may use",
    "Image probes: keep the image listing's status, listed ids and bucket flag",
    "Require the image identity to list every image model it may use",
    IMG_OPT_IN,
    "Image probes: keep the real request's status, image count and bucket flag",
    "Require one real image request to answer 200 with an image",
    IMG_DENY_PICK,
    "An identity outside the image union is refused an image model (403 model_not_allowed)",
    "Image probes: keep the refusal's status, error code and bucket flag",
    "Require the gateway to refuse an image model an outside identity may not use",
]
HOST_IMG = {"agw_models": [VLLM, IMG], "agw_clients": ["ws", "opencode", "plain"], "agw_image_base_url": URL}


def image_picked(tmp: Path, host_vars: dict, names=(PICK_TASK, *IMG_TASKS[:4], IMG_DENY_PICK)):
    """Run the verify's pick tasks and keep only the client, its models, the body and the denied identity."""
    out = tmp / "image.json"
    keep = (
        "{{ {'client': _verify_image_client | default(''), 'models': _verify_image_models | default([]), "
        "'body': _verify_image_body | default({}), 'denied': _verify_image_denied | default('')} | to_json }}"
    )
    run = [
        *[_task(PHASE3, n) for n in names],
        {"ansible.builtin.copy": {"content": keep, "dest": str(out)}},
    ]
    r = _ansible(
        tmp,
        host_vars,
        run,
        {
            "_verify_default": PHASE3["vars"]["_verify_default"],
            "_agwp_base": "http://gw.invalid",
            "_img_all": PHASE3["vars"]["_img_all"],
        },
    )
    return r, (json.loads(out.read_text()) if out.exists() else None)


def test_the_image_client_is_the_verifier_when_it_is_an_image_identity_else_the_first_image_identity(tmp_path):
    hv = {**HOST_IMG, "agw_image_identities": ["ws", "opencode"], "agw_verify_client": "opencode"}
    r, got = image_picked(tmp_path, hv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["client"] == "opencode"
    d = tmp_path / "other"
    d.mkdir()
    r, got = image_picked(d, {**hv, "agw_verify_client": "plain"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["client"] == "ws"


def test_an_explicit_image_client_outside_the_union_fails_its_assert(tmp_path):
    hv = {**HOST_IMG, "agw_image_identities": ["ws"], "agw_verify_client": "ws", "agw_verify_image_client": "plain"}
    r, _ = image_picked(tmp_path, hv)
    assert r.returncode != 0 and "must be in the image union" in r.stdout


def test_the_denied_identity_is_the_verifier_outside_the_union_else_the_first_other_enrolled_identity(tmp_path):
    hv = {**HOST_IMG, "agw_image_identities": ["ws"], "agw_verify_client": "plain"}
    r, got = image_picked(tmp_path, hv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["denied"] == "plain"
    d = tmp_path / "other"
    d.mkdir()
    r, got = image_picked(d, {**hv, "agw_verify_client": "ws"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["denied"] == "opencode"


def test_the_denied_identity_is_empty_when_every_enrolled_identity_is_an_image_one(tmp_path):
    hv = {**HOST_IMG, "agw_clients": ["ws"], "agw_image_identities": ["ws"], "agw_verify_client": "ws"}
    r, got = image_picked(tmp_path, hv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["denied"] == ""


def test_no_image_model_leaves_every_image_task_skipped(tmp_path):
    hv = {"agw_models": [VLLM], "agw_clients": ["ws"], "agw_verify_client": "ws"}
    r, got = image_picked(tmp_path, hv)
    assert r.returncode == 0, r.stdout + r.stderr
    assert got == {"client": "", "models": [], "body": {}, "denied": ""}


def test_every_image_task_runs_only_when_not_in_check_mode_and_an_image_model_is_declared():
    for name in IMG_TASKS:
        assert _task(PHASE3, name)["when"][:2] == ["not ansible_check_mode", "_img_all | length > 0"], name


def test_the_image_request_is_opt_in_timed_for_a_slow_render_and_sends_one_small_image(tmp_path):
    task = _task(PHASE3, IMG_OPT_IN)
    assert "agw_verify_image | default(false) | bool" in task["when"]
    assert task["vars"]["_agwp_timeout"] >= 60
    assert re.search(r"agw_verify_image\s+\(default false\)", DEPLOY.read_text())
    r, got = image_picked(tmp_path, {**HOST_IMG, "agw_image_identities": ["ws"], "agw_verify_client": "ws"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert got["body"] == {
        "model": "z-image-turbo",
        "prompt": "a small red square",
        "n": 1,
        "size": "1024x1024",
        "num_inference_steps": 9,
        "guidance_scale": 0,
    }


def test_no_image_probe_keeps_the_whole_response():
    for name in IMG_TASKS:
        task = _task(PHASE3, name)
        if "ansible.builtin.set_fact" not in task:
            continue
        for value in task["ansible.builtin.set_fact"].values():
            text = str(value)
            assert not re.search(r"_agwp_out(?![.\w])", text), name
            assert not re.search(r"_agwp_out\.(json|content)\s*(\}\}|\|\s*to_json)", text), name


GATHER_TASK = "Gather this host's service-deploy result"


@pytest.mark.parametrize("flag", ["_keyed_img_bucket", "_keyed_img_gen_bucket", "_keyed_img_refused_bucket"])
def test_an_image_probe_accepted_unproven_is_not_recorded_as_verified(tmp_path, flag):
    """An image probe refused by the gateway's request bucket and accepted with agw_verify_allow_unproven proved
    nothing, so the step result must not record it as verified."""
    out = tmp_path / "verified.json"
    run = [
        {"ansible.builtin.set_fact": {flag: True}},
        _task(PHASE3, GATHER_TASK),
        {
            "ansible.builtin.copy": {
                "content": "{{ _service_deploy_result.verified | bool | to_json }}",
                "dest": str(out),
            }
        },
    ]
    r = _ansible(tmp_path, HOST_IMG, run)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(out.read_text()) is False
