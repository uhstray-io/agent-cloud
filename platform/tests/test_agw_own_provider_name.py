"""The optional shared provider name for the gateway's own vLLM models (agw_own_provider_name).

With the setting unset, config.yaml.j2 renders each plain vLLM model with its own `custom` provider block, as
before. With it set, one `llm.providers` entry of that name holds the vLLM block (baseUrl, and apiKey when the
vLLM key is set), and each plain vLLM model references it with `provider: {reference: <name>}` and sets only
`params.model`: agentgateway v1.5.0 refuses any other params key on a referencing model. The gateway's admin UI
then shows that name for those models. Pool relays, OpenRouter and Anthropic entries render exactly as before.

What each test pins: the unset render has no providers list; the set render has exactly one provider entry with
the vLLM block and the key only when the key is set; every plain vLLM model (including the hidden pool/<name>
entry) references it with no baseUrl or apiKey; model-level transformation is unchanged; the other entries are
identical to the unset render; a name YAML would read as another type still renders as a string; the local
bootstrap forwards the setting; the deploy refuses a malformed name before any render; and, when the pinned image
is present, the set render passes that image's --validate-only.
"""

import subprocess

import playbook_yaml
import pytest
import yaml
from test_agw_admin_identities import _guard
from test_agw_anthropic import models_by_name
from test_agw_model_pool import BASE, NAMES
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
UNSET = object()  # leaves agw_own_provider_name undefined; any other value (None included) is set as given


@pytest.fixture(scope="module")
def render(tmp_path_factory):
    # One ansible run per distinct input (each render spawns ansible-playbook).
    cache = {}

    def get(own=UNSET, vllm=True):
        key = (own, vllm)
        if key not in cache:
            tmp = tmp_path_factory.mktemp("render")
            secrets = {**BASE["secrets"], **({"vllm_api_key": "upstream-key-7777"} if vllm else {})}
            hv = {"agw_models": MODELS, "secrets": secrets}
            if own is not UNSET:
                hv["agw_own_provider_name"] = own
            cfg, env = pool_render(tmp, **hv)
            cache[key] = (cfg, env, tmp / "config.yaml")
        return cache[key]

    return get


# ── Unset: the render is today's ─────────────────────────────────────────────


def test_unset_renders_no_shared_provider_and_every_vllm_model_carries_its_own_block(render):
    cfg, _, _ = render()
    assert "providers" not in cfg["llm"]
    models = models_by_name(cfg)
    for name in PLAIN:
        assert models[name]["provider"] == {"custom": {"formats": FORMATS}}, name
        assert models[name]["params"]["baseUrl"] == URL, name


@pytest.mark.parametrize("own", ["", None])
def test_empty_or_null_renders_exactly_as_unset(render, own):
    assert render(own)[0] == render()[0]


# ── Set: one shared provider, referenced by every plain vLLM model ───────────


@pytest.mark.parametrize("vllm", [True, False])
def test_set_renders_one_provider_holding_the_vllm_block_and_the_key_only_when_set(render, vllm):
    cfg, env, path = render(NAME, vllm)
    params = {"baseUrl": URL, **({"apiKey": "$VLLM_API_KEY"} if vllm else {})}
    assert cfg["llm"]["providers"] == [{"name": NAME, "provider": {"custom": {"formats": FORMATS}}, "params": params}]
    assert "upstream-key-7777" not in path.read_text()
    assert ("VLLM_API_KEY=upstream-key-7777\n" in env) is vllm


def test_every_plain_vllm_model_references_the_shared_provider_and_sets_only_its_model(render):
    got = models_by_name(render(NAME)[0])
    ref = {"reference": NAME}
    assert {n: (got[n]["provider"], got[n].get("params")) for n in PLAIN} == {
        "plain": (ref, None),
        "short": (ref, {"model": "long/served-name"}),
        "mapped": (ref, None),
        "pool/kimi": (ref, {"model": "kimi"}),
    }


def test_only_the_plain_models_provider_and_params_change(render):
    base, new = models_by_name(render()[0]), models_by_name(render(NAME)[0])
    assert list(new) == list(base)
    for name in base:
        if name in PLAIN:
            assert new[name]["transformation"] == base[name]["transformation"], name
        else:  # the pool relay and the OpenRouter entry
            assert new[name] == base[name], name
    assert "reasoning_effort" in new["mapped"]["transformation"]


# A name that YAML reads as another scalar type passes the guard's pattern; it must still render as a string.
def test_a_scalar_looking_name_renders_as_a_string_in_both_places(render):
    cfg = render("null")[0]
    assert cfg["llm"]["providers"][0]["name"] == "null"
    assert models_by_name(cfg)["plain"]["provider"] == {"reference": "null"}


def test_the_local_bootstrap_forwards_the_setting_into_the_semaphore_inventory():
    # make local-bootstrap writes the inventory local Semaphore runs from (_inv_ini); a setting not forwarded
    # there never reaches Deploy agentgateway (Local). Empty means unset; to_json keeps 123 a string in the INI.
    play = yaml.safe_load((playbook_yaml.REPO / "platform/playbooks/bootstrap-local-dev.yml").read_text())[0]
    task = next(t for t in play["tasks"] if t.get("name") == "Write the local inventory INI source")
    block = task["vars"]["_inv_ini"].split("[agentgateway_svc:vars]")[1].split("\n[")[0]
    line = ("agw_own_provider_name="
            "{{ hostvars['agentgateway-local'].agw_own_provider_name | default('', true) | to_json }}")
    assert line in block.splitlines()


# ── Guard: a malformed name is refused before any render ─────────────────────


def _run_guard(tmp, value):
    return _guard(tmp, {} if value is UNSET else {"agw_own_provider_name": value}, names=(GUARD_TASK,))


def test_the_guard_runs_before_any_render():
    assert NAMES.index(GUARD_TASK) < NAMES.index("Place the monorepo + ensure podman/compose")


@pytest.mark.parametrize("value", [UNSET, None, "", "example-own", "a" + "b" * 62, "0-own"])
def test_the_guard_accepts_unset_empty_null_and_the_charset(tmp_path, value):
    r = _run_guard(tmp_path, value)
    assert r.returncode == 0, r.stdout + r.stderr


# False and 0 are what an unquoted YAML 1.1 `off`/`no` or a bare 0 load as: refused, never read as "unset".
@pytest.mark.parametrize("value", ["Example", "-x", "a_b", "a.b", "a" * 64, 123, 0, False, ["example-own"]])
def test_the_guard_refuses_a_malformed_name_and_names_the_setting(tmp_path, value):
    r = _run_guard(tmp_path, value)
    assert r.returncode != 0, r.stdout
    assert "agw_own_provider_name must be unset, empty or null" in r.stdout, r.stdout


# ── Live: the pinned image accepts the set render ────────────────────────────


@live
def test_the_set_render_passes_the_pinned_images_validator(render, tmp_path):
    _, env, path = render(NAME)
    env_file = tmp_path / "gateway.env"
    env_file.write_text(f"{env}OPENROUTER_API_KEY=or-key-8888\nAGW_DATABASE_URL=postgresql://db/x\n")
    r = subprocess.run(
        ["podman", "run", "--pull=never", "--rm", "--env-file", str(env_file),
         "-v", f"{path}:/config.yaml:ro", IMAGE, "--validate-only", "-f", "/config.yaml"],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0 and "Configuration is valid" in (r.stdout + r.stderr), r.stdout + r.stderr
