"""The optional shared provider name for the gateway's own vLLM models (agw_own_provider_name).

With the setting unset, config.yaml.j2 renders each plain vLLM model with its own `custom` provider block, as
before. With it set, one `llm.providers` entry of that name holds the vLLM block (baseUrl, and apiKey when the
vLLM key is set), and each plain vLLM model references it with `provider: {reference: <name>}` and sets only
`params.model`: agentgateway v1.5.0 refuses any other params key on a referencing model. The gateway's admin UI
then shows that name for those models. Pool relays, OpenRouter and Anthropic entries render exactly as before.

What each test pins: the unset render has no providers list; the set render has exactly one provider entry with
the vLLM block and the key only when the key is set; every plain vLLM model (including the hidden pool/<name>
entry) references it with no baseUrl or apiKey; model-level transformation is unchanged; the other entries are
identical to the unset render; the deploy refuses a malformed name before any render; and, when the pinned image
is present, the set render passes that image's --validate-only.
"""

import subprocess

import pytest
from test_agw_admin_identities import PHASE1, _ansible, _task
from test_agw_model_pool import BASE
from test_agw_model_pool import _render as pool_render
from test_agw_stream_usage import IMAGE, live

NAME = "example-own"
URL = BASE["agw_upstream_base_url"]
GUARD_TASK = "Refuse a malformed own provider name"
FORMATS = [{"type": "completions"}, {"type": "responses"}]
MODELS = [
    {"name": "plain"},
    {"name": "short", "upstream_model": "long/served-name"},
    {"name": "mapped", "effort_map": {"medium": "high"}},
    {"name": "kimi", "pool_identity": "kimi-pool"},
    {"name": "vendor/or", "provider": "openrouter", "upstream_model": "vendor/or"},
]
PLAIN = {"plain", "short", "mapped", "pool/kimi"}


def _secrets(vllm: bool) -> dict:
    s = dict(BASE["secrets"])
    if vllm:
        s["vllm_api_key"] = "upstream-key-7777"
    return s


def _render(tmp, own=..., vllm=True):
    # `...` leaves the setting undefined; any other value (including None) is set to that value.
    tmp.mkdir(parents=True, exist_ok=True)
    hv = {"agw_models": MODELS, "secrets": _secrets(vllm)}
    if own is not ...:
        hv["agw_own_provider_name"] = own
    return pool_render(tmp, **hv)


def _by_name(cfg: dict) -> dict:
    return {m["name"]: m for m in cfg["llm"]["models"]}


# ── Unset: the render is today's ─────────────────────────────────────────────


def test_unset_renders_no_shared_provider_and_every_vllm_model_carries_its_own_block(tmp_path):
    cfg, _ = _render(tmp_path / "unset")
    assert "providers" not in cfg["llm"]
    models = _by_name(cfg)
    for name in PLAIN:
        assert models[name]["provider"]["custom"]["formats"] == FORMATS, name
        assert models[name]["params"]["baseUrl"] == URL, name
        assert "reference" not in models[name]["provider"], name


@pytest.mark.parametrize("own", ["", None])
def test_empty_or_null_renders_exactly_as_unset(tmp_path, own):
    unset, _ = _render(tmp_path / "unset")
    got, _ = _render(tmp_path / "other", own)
    assert got == unset


# ── Set: one shared provider, referenced by every plain vLLM model ───────────


def test_set_renders_one_provider_holding_the_vllm_block_and_the_key(tmp_path):
    cfg, env = _render(tmp_path / "set", NAME)
    assert cfg["llm"]["providers"] == [{
        "name": NAME,
        "provider": {"custom": {"formats": FORMATS}},
        "params": {"baseUrl": URL, "apiKey": "$VLLM_API_KEY"},
    }]
    assert "VLLM_API_KEY=upstream-key-7777\n" in env
    assert "upstream-key-7777" not in (tmp_path / "set" / "config.yaml").read_text()


def test_set_without_the_vllm_key_renders_the_provider_without_an_api_key(tmp_path):
    cfg, _ = _render(tmp_path / "nokey", NAME, vllm=False)
    assert cfg["llm"]["providers"] == [{
        "name": NAME,
        "provider": {"custom": {"formats": FORMATS}},
        "params": {"baseUrl": URL},
    }]


def test_every_plain_vllm_model_references_the_shared_provider_and_sets_only_its_model(tmp_path):
    set_cfg, _ = _render(tmp_path / "set", NAME)
    got = _by_name(set_cfg)
    assert got["plain"]["provider"] == {"reference": NAME}
    assert "params" not in got["plain"]
    assert got["short"]["params"] == {"model": "long/served-name"}
    assert got["mapped"]["provider"] == {"reference": NAME}
    assert "params" not in got["mapped"]
    assert got["pool/kimi"]["provider"] == {"reference": NAME}
    assert got["pool/kimi"]["params"] == {"model": "kimi"}
    for name in PLAIN:
        assert "baseUrl" not in got[name].get("params", {}), name
        assert "apiKey" not in got[name].get("params", {}), name


def test_transformation_is_unchanged_on_the_plain_models(tmp_path):
    unset, _ = _render(tmp_path / "unset")
    got, _ = _render(tmp_path / "set", NAME)
    base, new = _by_name(unset), _by_name(got)
    for name in PLAIN:
        assert new[name]["transformation"] == base[name]["transformation"], name
    assert "reasoning_effort" in new["mapped"]["transformation"]


def test_pool_relay_and_openrouter_entries_are_identical_to_the_unset_render(tmp_path):
    unset, _ = _render(tmp_path / "unset")
    got, _ = _render(tmp_path / "set", NAME)
    base, new = _by_name(unset), _by_name(got)
    for name in ("kimi", "vendor/or"):
        assert new[name] == base[name], name
    assert new["vendor/or"]["provider"] == "openrouter"


# ── Guard: a malformed name is refused before any render ─────────────────────


def _guard(tmp, value):
    tmp.mkdir(parents=True, exist_ok=True)
    host = {} if value is ... else {"agw_own_provider_name": value}
    return _ansible(tmp, host, [_task(PHASE1, GUARD_TASK)])


def test_the_guard_runs_before_any_render():
    names = [t.get("name") for t in PHASE1["tasks"]]
    assert names.index(GUARD_TASK) < names.index("Place the monorepo + ensure podman/compose")


@pytest.mark.parametrize("value", [..., None, "", "example-own", "a" + "b" * 62, "0-own"])
def test_the_guard_accepts_unset_empty_null_and_the_charset(tmp_path, value):
    r = _guard(tmp_path, value)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("value", ["Example", "-x", "a_b", "a.b", "a" * 64, 123, ["example-own"]])
def test_the_guard_refuses_a_malformed_name_and_names_the_setting(tmp_path, value):
    r = _guard(tmp_path, value)
    assert r.returncode != 0, r.stdout
    assert "agw_own_provider_name must be unset, empty or null" in r.stdout, r.stdout


# ── Live: the pinned image accepts the set render ────────────────────────────


@live
def test_the_set_render_passes_the_pinned_images_validator(tmp_path):
    cfg, env = _render(tmp_path / "live", NAME)
    assert cfg["llm"]["providers"][0]["name"] == NAME
    env_file = tmp_path / "gateway.env"
    env_file.write_text(f"{env}OPENROUTER_API_KEY=or-key-8888\nAGW_DATABASE_URL=postgresql://db/x\n")
    r = subprocess.run(
        ["podman", "run", "--pull=never", "--rm", "--env-file", str(env_file),
         "-v", f"{tmp_path / 'live' / 'config.yaml'}:/config.yaml:ro",
         IMAGE, "--validate-only", "-f", "/config.yaml"],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0 and "Configuration is valid" in (r.stdout + r.stderr), r.stdout + r.stderr
