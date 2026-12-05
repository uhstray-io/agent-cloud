"""Anthropic models on the agentgateway (change: agentgateway-anthropic, tasks 2.8, 2.10 and 2.11).

An `agw_models` entry with `provider: anthropic` is served by the gateway's built-in `anthropic`
provider. Every such model sits behind a shared pool, so the client-facing entry is the pool relay
and the entry that calls Anthropic is the hidden `pool/<name>` entry. The real vars file, the real
guard tasks of deploy-agentgateway.yml and the real config and env templates run on localhost
through harness_sandbox, so nothing is written outside the test's directory.

What each test pins: an inventory without the provider renders as before; the shape of the hidden
entry (the key is an env reference only, never in config.yaml) and of the pool relay; which
identities may call the Anthropic models (the union of the explicit list and the admin-derived
identities, the `legacy-shared` identity, the pool identity and the intersection with an existing
allow-list); every refusal, with the exact list it produces; the deploy order of the two guard
tasks; and, when the pinned image is present, that the render passes `--validate-only`.
"""

import json
import subprocess

import pytest
import yaml
from test_agw_admin_identities import PHASE1, PHASE3, SECRETS, _ansible, _guard, _task, admin
from test_agw_openrouter import (
    CONFORMANCE,
    ENV_TEMPLATE,
    ISOLATION,
    OR_MINI,
    VLLM,
    _mcp_model,
    _probe_out,
    _templar,
    _template,
    keys,
    picked,
    render,
    render_text,
)
from test_agw_stream_usage import IMAGE, live
from test_console_phase3_creds import GW_ADMIN, _gw_body, _gw_client

HAIKU = {"name": "claude-haiku-5-5", "provider": "anthropic", "pool_identity": "anthropic-pool"}
OPUS = {"name": "claude-opus-5-5", "provider": "anthropic", "pool_identity": "anthropic-pool"}
# Synthetic values only: visibly fake, and no key-like shape a secret scanner would match.
SYNTH_ANTHROPIC = "anthropic-synthetic-value-7f3a"
SYNTH_VLLM = "vllm-synthetic-value-0a"
SYNTH_POOL = "synthetic-pool-identity-9d"
STORE = {
    **SECRETS,
    "openrouter_api_key": "openrouter-synthetic-value-91c4",
    "anthropic_api_key": SYNTH_ANTHROPIC,
    "client_ws": "synthetic-client-ws-5e",
    "client_pi": "synthetic-client-pi-6a",
    "client_opencode": "synthetic-client-opencode-3b",
    "client_anthropic-pool": SYNTH_POOL,
    "client_alice": "synthetic-client-alice-2c",
}
GOOD = {
    "agw_models": [VLLM, HAIKU, OPUS],
    "agw_clients": ["opencode", "ws", "anthropic-pool"],
    "agw_anthropic_identities": ["ws"],
    "agw_client_policies": {"anthropic-pool": {"tokens_per_hour": 100000000}},
    "secrets": STORE,
}
CLAUDE = ["claude-haiku-5-5", "claude-opus-5-5"]
POOL_CLAUDE = ["pool/claude-haiku-5-5", "pool/claude-opus-5-5"]
GUARD_TASK = "Refuse a malformed Anthropic declaration"
GLOB_TASK = "Refuse a glob in an identity's allowed models"
PLACE_TASK = "Place the monorepo + ensure podman/compose"
PROBLEM_LISTS = ["anthropic", "openrouter", "allowed", "effort", "pool"]


def checks(tmp, host_vars: dict) -> dict:
    """The vars file's refusal lists and secret declarations for one inventory."""
    out = tmp / "checks.json"
    expr = (
        "{{ {'anthropic': _agw_anthropic_problems, 'openrouter': _agw_openrouter_problems, "
        "'allowed': _agw_allowed_models_problems, 'effort': _agw_effort_map_problems, "
        "'pool': _agw_pool_problems, 'defs': _secret_definitions, "
        "'required': _required_existing_secrets} | to_json }}"
    )
    r = _ansible(tmp, host_vars, [{"ansible.builtin.copy": {"content": expr, "dest": str(out)}}])
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def refusals(tmp, host_vars: dict) -> list:
    """Every refusal the five problem lists produce, in order."""
    got = checks(tmp, host_vars)
    return [p for k in PROBLEM_LISTS for p in got[k]]


def env_text(tmp, **hv) -> str:
    (tmp / "env").mkdir(exist_ok=True)
    return _template(tmp / "env", ENV_TEMPLATE, ".env", **hv)


def models_by_name(cfg: dict) -> dict:
    return {m["name"]: m for m in cfg["llm"]["models"]}


@pytest.fixture(scope="module")
def good_text(tmp_path_factory) -> str:
    """The config.yaml text for GOOD, rendered once for the tests that only read it."""
    return render_text(tmp_path_factory.mktemp("good"), **GOOD)


# -- Without an Anthropic model the deployment is what it was ---------------------------------------


def test_no_anthropic_model_renders_no_trace_of_it(tmp_path):
    text = render_text(tmp_path, agw_clients=["ws"])
    assert "anthropic" not in text.lower()
    assert "ANTHROPIC" not in env_text(tmp_path, agw_clients=["ws"])


def test_declared_anthropic_callers_change_nothing_while_no_model_is_anthropic(tmp_path):
    hv = {"agw_clients": ["ws"], "platform_admins": [admin("alice", "alice")]}
    base = render_text(tmp_path, **hv)
    d = tmp_path / "b"
    d.mkdir()
    again = render_text(d, **hv, agw_anthropic_identities=["ws"], agw_anthropic_admins=True)
    assert again == base
    assert "anthropic" not in again.lower()


# -- Both models: the hidden pool entry and the relay ------------------------------------------------


@pytest.mark.parametrize("model", [HAIKU, OPUS], ids=["haiku", "opus"])
def test_the_hidden_pool_entry_calls_anthropic_with_an_env_reference_only(good_text, model):
    models = models_by_name(yaml.safe_load(good_text))
    hidden = f"pool/{model['name']}"
    assert models[hidden] == {
        "name": hidden,
        "provider": "anthropic",
        "params": {
            "baseUrl": "https://api.anthropic.com/v1",
            "model": model["name"],
            "apiKey": "$ANTHROPIC_API_KEY",
        },
    }


@pytest.mark.parametrize("model", [HAIKU, OPUS], ids=["haiku", "opus"])
def test_the_pool_relay_keeps_its_formats_and_transformation(good_text, model):
    relay = models_by_name(yaml.safe_load(good_text))[model["name"]]
    assert relay["provider"] == {"custom": {"formats": [{"type": "completions"}, {"type": "responses"}]}}
    assert relay["params"]["baseUrl"].startswith("http://127.0.0.1:") and relay["params"]["baseUrl"].endswith("/v1")
    assert relay["params"]["model"] == f"pool/{model['name']}"
    assert "transformation" in relay


def test_the_key_is_never_written_into_the_config(good_text):
    assert SYNTH_ANTHROPIC not in good_text


# -- Who may call the Anthropic models ----------------------------------------------------------------


def test_a_caller_in_the_union_with_no_list_of_its_own_gets_every_model_but_the_pool_names(good_text):
    got = keys(yaml.safe_load(good_text))
    assert got["ws"]["allowedModels"] == ["gpt-oss-120b", *CLAUDE]


def test_a_caller_in_the_union_keeps_the_claude_names_in_its_own_list(tmp_path):
    hv = {
        **GOOD,
        "agw_client_policies": {**GOOD["agw_client_policies"], "ws": {"allowed_models": ["gpt-oss-120b", *CLAUDE]}},
    }
    got = keys(render(tmp_path, **hv))
    assert got["ws"]["allowedModels"] == ["gpt-oss-120b", *CLAUDE]


def test_an_identity_in_neither_union_loses_the_claude_and_the_openrouter_names(tmp_path):
    hv = {**GOOD, "agw_models": [VLLM, OR_MINI, HAIKU, OPUS], "agw_openrouter_identities": ["ws"]}
    got = keys(render(tmp_path, **hv))
    assert got["opencode"]["allowedModels"] == ["gpt-oss-120b"]
    assert "or-mini" not in got["opencode"]["allowedModels"]


def test_an_identity_in_neither_union_loses_the_paid_names_from_its_own_list(tmp_path):
    policies = {**GOOD["agw_client_policies"], "opencode": {"allowed_models": ["gpt-oss-120b", "or-mini", *CLAUDE]}}
    hv = {
        **GOOD,
        "agw_models": [VLLM, OR_MINI, HAIKU, OPUS],
        "agw_openrouter_identities": ["ws"],
        "agw_client_policies": policies,
    }
    got = keys(render(tmp_path, **hv))
    assert got["opencode"]["allowedModels"] == ["gpt-oss-120b"]


def test_the_shared_key_identity_is_denied_the_claude_names(tmp_path):
    hv = {**GOOD, "_legacy_shared_active": True, "legacy_shared_expires": "2999-01-01"}
    got = keys(render(tmp_path, **hv))
    assert got["legacy-shared"]["allowedModels"] == ["gpt-oss-120b"]


def test_the_pool_identity_is_allowed_only_the_pool_names(good_text):
    got = keys(yaml.safe_load(good_text))
    assert got["anthropic-pool"]["allowedModels"] == POOL_CLAUDE


def test_the_admin_flag_defaults_off_and_adds_the_admin_identities_when_on(tmp_path):
    hv = {**GOOD, "platform_admins": [admin("alice", "alice")]}
    off = keys(render(tmp_path, **hv))
    assert off["alice"]["allowedModels"] == ["gpt-oss-120b"]
    d = tmp_path / "on"
    d.mkdir()
    on = keys(render(d, **{**hv, "agw_anthropic_admins": True}))
    assert on["alice"]["allowedModels"] == ["gpt-oss-120b", *CLAUDE]


# -- The secret --------------------------------------------------------------------------------------


def test_the_anthropic_key_is_an_existing_secret_required_only_with_a_model(tmp_path):
    got = checks(tmp_path, GOOD)
    defs = {d["name"]: d for d in got["defs"]}
    assert defs["anthropic_api_key"] == {"name": "anthropic_api_key", "type": "existing"}  # never generated
    assert got["required"] == ["vllm_api_key", "anthropic_api_key"]
    d = tmp_path / "without"
    d.mkdir()
    without = checks(d, {**GOOD, "agw_models": [VLLM], "agw_anthropic_identities": []})
    assert "anthropic_api_key" not in [x["name"] for x in without["defs"]]
    assert without["required"] == ["vllm_api_key"]


def test_the_env_file_holds_the_key_only_while_an_anthropic_model_is_declared(tmp_path):
    env = env_text(tmp_path, **GOOD)
    assert f"ANTHROPIC_API_KEY={SYNTH_ANTHROPIC}\n" in env
    d = tmp_path / "without"
    d.mkdir()
    assert "ANTHROPIC" not in env_text(d, **{**GOOD, "agw_models": [VLLM], "agw_anthropic_identities": []})


# -- Refusals: each one produces exactly its message --------------------------------------------------


def test_a_complete_declaration_has_no_refusal(tmp_path):
    assert refusals(tmp_path, GOOD) == []


REFUSALS = [
    pytest.param(
        {"agw_models": [VLLM, {**HAIKU, "name": "claude haiku"}]},
        ['agw_models entry "claude haiku": the name must match ^[A-Za-z0-9][A-Za-z0-9._:-]*$ (an Anthropic model id)'],
        id="name-outside-the-charset",
    ),
    pytest.param(
        {"agw_models": [VLLM, {**HAIKU, "upstream_model": "x/y"}]},
        [
            'agw_models entry "claude-haiku-5-5": an Anthropic model takes no upstream_model; its name is sent to'
            " Anthropic as declared"
        ],
        id="upstream-model",
    ),
    pytest.param(
        {"agw_models": [VLLM, {k: v for k, v in HAIKU.items() if k != "pool_identity"}]},
        [
            'agw_models entry "claude-haiku-5-5": an Anthropic model must name a pool_identity, so every call is'
            " charged to one shared hourly cap"
        ],
        id="no-pool-identity",
    ),
    pytest.param(
        {
            "agw_models": [VLLM, HAIKU, {**OPUS, "pool_identity": "synthetic-second-pool"}],
            "agw_clients": ["opencode", "ws", "anthropic-pool", "synthetic-second-pool"],
            "agw_client_policies": {
                "anthropic-pool": {"tokens_per_hour": 100000000},
                "synthetic-second-pool": {"tokens_per_hour": 100000000},
            },
        },
        ["every Anthropic model must name the same pool_identity, so one shared hourly cap bounds their spend"],
        id="two-pool-identities",
    ),
    pytest.param(
        {"agw_models": [VLLM, HAIKU, HAIKU]},
        [
            'agw_models entry "claude-haiku-5-5": the name is declared more than once',
            'agw_models entry "claude-haiku-5-5": the name is declared more than once',
        ],
        id="duplicated-name",
    ),
    pytest.param(
        {"agw_anthropic_identities": []},
        [
            "no identity may call the Anthropic models: declare agw_anthropic_identities and/or set"
            " agw_anthropic_admins with admin identities enabled (agw_admin_identities_enabled)"
        ],
        id="no-caller",
    ),
    pytest.param(
        {"agw_anthropic_identities": "ws"},
        [
            "no identity may call the Anthropic models: declare agw_anthropic_identities and/or set"
            " agw_anthropic_admins with admin identities enabled (agw_admin_identities_enabled)",
            "agw_anthropic_identities must be a list of identity names",
        ],
        id="not-a-list",
    ),
    pytest.param(
        {"agw_anthropic_identities": ["ws", "legacy-shared"]},
        ['agw_anthropic_identities names "legacy-shared", an internal identity that is never granted Anthropic models'],
        id="internal-identity",
    ),
    pytest.param(
        {"agw_anthropic_identities": ["ws", "typo"]},
        ['agw_anthropic_identities names "typo", which is not a declared gateway identity'],
        id="undeclared-identity",
    ),
    pytest.param(
        {"agw_anthropic_identities": ["ws", "anthropic-pool"]},
        [
            'agw_anthropic_identities names "anthropic-pool", an internal identity that is never granted Anthropic'
            " models",
            "agw_models entry claude-haiku-5-5: pool_identity anthropic-pool must not be in agw_anthropic_identities"
            " (or admins when agw_anthropic_admins is true)",
            "agw_models entry claude-opus-5-5: pool_identity anthropic-pool must not be in agw_anthropic_identities"
            " (or admins when agw_anthropic_admins is true)",
        ],
        id="pool-identity-as-caller",
    ),
    pytest.param(
        {"agw_models": [VLLM, {**HAIKU, "effort_map": {"high": "high"}}]},
        [
            'agw_models entry "claude-haiku-5-5": effort_map is refused on an Anthropic model (it is billed per token,'
            " and no one asked to change those requests); remove effort_map"
        ],
        id="effort-map",
    ),
    pytest.param(
        {"agw_models": [VLLM, {**HAIKU, "name": "claude-*"}]},
        [
            'agw_models entry "claude-*": the name must match ^[A-Za-z0-9][A-Za-z0-9._:-]*$ (an Anthropic model id)',
        ],
        id="glob-name-refused-once-by-the-model-id-pattern",
    ),
    pytest.param(
        {"agw_models": [VLLM, {**HAIKU, "provider": "Anthropic"}]},
        [
            'agw_models entry "claude-haiku-5-5": provider "Anthropic" is not supported; the values are openrouter and'
            " anthropic, omit it for the vLLM upstream"
        ],
        id="capitalised-provider",
    ),
    pytest.param(
        {
            "agw_client_policies": {
                "anthropic-pool": {"tokens_per_hour": 100000000},
                "ws": {"allowed_models": ["claude-*"]},
            }
        },
        [
            'agw_client_policies.ws.allowed_models names "claude-*", a glob pattern; list model names literally (no *'
            " ? [ ])"
        ],
        id="glob-in-an-identitys-allowed-models",
    ),
    pytest.param(
        {
            "agw_client_policies": {
                "anthropic-pool": {"tokens_per_hour": 100000000},
                "ws": {"allowed_models": "*"},
            }
        },
        ["agw_client_policies.ws.allowed_models must be a list of model names"],
        id="allowed-models-not-a-list",
    ),
]


@pytest.mark.parametrize("change, expected", REFUSALS)
def test_each_refusal_produces_exactly_its_message(tmp_path, change, expected):
    assert refusals(tmp_path, {**GOOD, **change}) == expected


# -- The deploy refuses before anything is rendered ---------------------------------------------------


def test_the_two_guard_tasks_run_before_the_monorepo_is_placed(tmp_path):
    names = [t.get("name") for t in PHASE1["tasks"]]
    assert names.index(GUARD_TASK) < names.index(PLACE_TASK)
    assert names.index(GLOB_TASK) < names.index(PLACE_TASK)


@pytest.mark.parametrize(
    "task, bad, message",
    [
        pytest.param(
            GUARD_TASK,
            {"agw_models": [VLLM, {**HAIKU, "upstream_model": "x/y"}]},
            "takes no upstream_model",
            id="guard",
        ),
        pytest.param(
            GLOB_TASK,
            {"agw_client_policies": {"ws": {"allowed_models": ["claude-*"]}}},
            "a glob pattern",
            id="glob",
        ),
    ],
)
def test_each_guard_task_refuses_its_declaration_and_passes_a_good_one(tmp_path, task, bad, message):
    r = _guard(tmp_path, {**GOOD, **bad}, names=(task,))
    assert r.returncode != 0 and message in r.stdout
    d = tmp_path / "ok"
    d.mkdir()
    ok = _guard(d, GOOD, names=(task,))
    assert ok.returncode == 0, ok.stdout + ok.stderr


# -- On the pinned image -----------------------------------------------------------------------------


@live
def test_the_render_passes_the_pinned_images_validator(tmp_path, good_text):
    (tmp_path / "config.yaml").write_text(good_text)
    env = tmp_path / "gateway.env"
    env.write_text(
        f"VLLM_API_KEY={SYNTH_VLLM}\n"
        f"ANTHROPIC_API_KEY={SYNTH_ANTHROPIC}\n"
        f"AGW_POOL_KEY_ANTHROPIC_POOL={SYNTH_POOL}\n"
        "AGW_DATABASE_URL=postgresql://db/x\n"
    )
    r = subprocess.run(
        [
            "podman",
            "run",
            "--pull=never",
            "--rm",
            "--env-file",
            str(env),
            "-v",
            f"{tmp_path / 'config.yaml'}:/config.yaml:ro",
            IMAGE,
            "--validate-only",
            "-f",
            "/config.yaml",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0 and "Configuration is valid" in (r.stdout + r.stderr), r.stdout + r.stderr


# -- The verify, the opt-in completion and the probes never pick a Claude model ----------------------

PICK_TASK = "Keyed probes: pick the verifying identity, its models and the gateway URL"
NON_OR_TASK = "Keyed probes: the identity may use a model that is not an OpenRouter one"
PICK_OR_TASK = "Keyed probes: pick the OpenRouter model for the opt-in completion"
AN_PICK_TASK = "Keyed probes: pick an Anthropic model the verifying identity may not use"
AN_PROBE_TASK = "A service identity is refused an Anthropic model"
AN_KEEP_TASK = "Keyed probes: keep the Anthropic refusal's status, error code and bucket flag"
AN_ASSERT_TASK = "Require the gateway to refuse an Anthropic model the identity may not use"


def run_pick(tmp, host_vars: dict, tasks=(PICK_TASK,)) -> dict:
    """The keys the pick tasks left behind: the verify's models and the opt-in's OpenRouter model."""
    r = picked(tmp, host_vars, tasks)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads((tmp / "picked.json").read_text())


def test_the_verify_orders_a_vllm_model_first_and_lists_claude_names_only_for_an_anthropic_caller(tmp_path):
    hv = {
        "agw_models": [HAIKU, OR_MINI, VLLM],
        "agw_clients": ["ws", "opencode"],
        "agw_anthropic_identities": ["ws"],
        "agw_verify_client": "ws",
    }
    assert run_pick(tmp_path, hv)["models"] == ["gpt-oss-120b", "claude-haiku-5-5"]
    d = tmp_path / "other"
    d.mkdir()
    assert run_pick(d, {**hv, "agw_verify_client": "opencode"})["models"] == ["gpt-oss-120b"]


def test_the_not_a_paid_model_assert_fails_an_identity_allowed_only_claude_models(tmp_path):
    hv = {
        "agw_models": [VLLM, HAIKU, OPUS],
        "agw_anthropic_identities": ["ws"],
        "agw_verify_client": "ws",
        "agw_client_policies": {"ws": {"allowed_models": CLAUDE}},
    }
    r = picked(tmp_path, hv, (PICK_TASK, NON_OR_TASK))
    assert r.returncode != 0 and "allowed only OpenRouter models or Anthropic models, both paid per token" in r.stdout
    d = tmp_path / "ok"
    d.mkdir()
    ok_hv = {**hv, "agw_client_policies": {"ws": {"allowed_models": ["gpt-oss-120b", *CLAUDE]}}}
    ok = picked(d, ok_hv, (PICK_TASK, NON_OR_TASK))
    assert ok.returncode == 0, ok.stdout + ok.stderr


def test_the_opt_in_completion_never_picks_a_claude_model(tmp_path):
    both = {
        "agw_models": [HAIKU, OR_MINI],
        "agw_openrouter_identities": ["ws"],
        "agw_anthropic_identities": ["ws"],
        "agw_verify_client": "ws",
        "agw_verify_openrouter": True,
    }
    assert run_pick(tmp_path, both, (PICK_TASK, PICK_OR_TASK))["or"] == "or-mini"
    d = tmp_path / "claude-only"
    d.mkdir()
    claude_only = {**both, "agw_models": [HAIKU, OPUS], "agw_openrouter_identities": []}
    assert run_pick(d, claude_only, (PICK_TASK, PICK_OR_TASK))["or"] == ""


def test_the_anthropic_refusal_probe_expects_a_refusal_for_a_non_anthropic_identity_only():
    probe = _task(PHASE3, AN_PROBE_TASK)
    assert probe["vars"]["_agwp_status"] == [403, 429]  # only the gateway's refusal and its own bucket
    assert probe["vars"]["_agwp_body"]["max_tokens"] == 8
    assert probe["vars"]["_agwp_body"]["model"] == "{{ _verify_an_denied_model }}"
    for name in (AN_PICK_TASK, AN_PROBE_TASK, AN_KEEP_TASK, AN_ASSERT_TASK):
        when = _task(PHASE3, name)["when"]
        assert "_verify_client not in (_agw_anthropic_identities | default([]))" in when, name
        assert "_an_all | length > 0" in when, name


def test_the_isolation_burst_and_control_never_pick_a_claude_model():
    play = next(p for p in yaml.safe_load(ISOLATION.read_text()) if "_burst_models" in p.get("vars", {}))
    names = ["_openrouter_names", "_burst_models", "_control_models"]
    inputs = {"agw_models": [HAIKU, OR_MINI, VLLM, OPUS], "_burst": "b", "_control": "c"}
    got = _templar(play, names, inputs)
    assert got["_burst_models"] == ["gpt-oss-120b"] == got["_control_models"]
    policy = {"agw_client_policies": {"b": {"allowed_models": ["claude-opus-5-5", "or-mini", "gpt-oss-120b"]}}}
    assert _templar(play, names, {**inputs, **policy})["_burst_models"] == ["gpt-oss-120b"]


def test_the_conformance_run_never_picks_a_claude_model():
    play = next(p for p in yaml.safe_load(CONFORMANCE.read_text()) if "_client_models" in p.get("vars", {}))
    inputs = {"agw_models": [HAIKU, OR_MINI, VLLM, OPUS], "_client": "ws", "agw_clients": ["ws"]}
    assert _templar(play, ["_client_models"], inputs)["_client_models"] == ["gpt-oss-120b"]


def test_the_mcp_verify_never_asks_a_claude_model():
    assert _mcp_model([HAIKU, OPUS, VLLM]) == "gpt-oss-120b"
    assert _mcp_model([HAIKU, OPUS]) == ""
    policy = {"mcp-self": {"allowed_models": ["claude-opus-5-5", "gpt-oss-120b"]}}
    assert _mcp_model([HAIKU, OPUS, VLLM], policy) == "gpt-oss-120b"


# One gateway inventory for the console tests: `stranger` is in neither union, `ws` is the Anthropic caller.
CONSOLE_GW = {
    "agw_clients": ["opencode", "stranger", "ws"],
    "agw_models": [VLLM, OR_MINI, HAIKU, OPUS],
    "agw_openrouter_identities": ["opencode"],
    "agw_anthropic_identities": ["ws"],
}


def test_an_identity_in_neither_union_is_listed_without_openrouter_or_claude_names(tmp_path):
    # The console file drops both kinds for an identity outside both unions, as config.yaml.j2:156 does for the gateway.
    assert _gw_client(_gw_body(tmp_path, CONSOLE_GW), "stranger")["allowed_models"] == ["gpt-oss-120b"]


def test_an_anthropic_identity_keeps_the_claude_names(tmp_path):
    # The Claude names are removed only for an identity outside agw_anthropic_identities (or admin-derived).
    assert _gw_client(_gw_body(tmp_path, CONSOLE_GW), "ws")["allowed_models"] == sorted([*CLAUDE, "gpt-oss-120b"])


def test_the_console_file_agrees_with_the_gateway_on_a_pooled_claude_model(tmp_path, good_text):
    # Differential, the shape of test_the_console_file_agrees_with_the_gateways_own_render
    # (platform/tests/test_console_phase3_creds.py:1321): the console's allowed lists against the gateway's own
    # render of the same vars, here with the pooled Claude models that the template renders itself.
    body = _gw_body(
        tmp_path,
        {
            "agw_clients": ["opencode", "ws", "anthropic-pool"],
            "agw_models": GOOD["agw_models"],
            "agw_anthropic_identities": ["ws"],
            "agw_client_policies": GOOD["agw_client_policies"],
        },
    )
    got = keys(yaml.safe_load(good_text))
    all_models = sorted(m["name"] for m in GOOD["agw_models"])
    assert sorted(c["name"] for c in body["clients"]) == ["opencode", "ws"]
    for client in body["clients"]:
        assert sorted(got[client["name"]].get("allowedModels", all_models)) == client["allowed_models"], client
    assert body["models"] == all_models


def test_anthropic_admins_extends_the_console_list_to_the_admin_overlap(tmp_path):
    # The console's admin branch (gateway.json.j2, `_console_gw_anthropic_admins`) follows the gateway's union rule.
    base = {
        **GW_ADMIN,
        "agw_clients": ["ops-user", "anthropic-pool"],
        "agw_models": [VLLM, HAIKU, OPUS],
        "agw_client_policies": GOOD["agw_client_policies"],
    }
    on = _gw_client(_gw_body(tmp_path, {**base, "agw_anthropic_admins": True}), "ops-user")
    off = _gw_client(_gw_body(tmp_path, {**base, "agw_anthropic_admins": False}), "ops-user")
    assert on["allowed_models"] == sorted([*CLAUDE, "gpt-oss-120b"])
    assert off["allowed_models"] == ["gpt-oss-120b"]



@pytest.mark.parametrize(
    "out, verified",
    [
        (_probe_out(403, code="model_not_allowed"), True),  # a refusal the gateway made is proof
        (_probe_out(429, "rate limit exceeded"), False),  # its own bucket, accepted as unproven, is not
    ],
)
def test_the_run_is_unverified_when_the_anthropic_refusal_was_only_the_gateways_bucket(tmp_path, out, verified):
    """The real keep, assert and result tasks run on a probe answer: no expression is re-typed."""
    want = {"ansible.builtin.assert": {"that": ["(_service_deploy_result.verified | bool) == (_want_verified | bool)"]}}
    tasks = [_task(PHASE3, n) for n in (AN_KEEP_TASK, AN_ASSERT_TASK, "Gather this host's service-deploy result")]
    play_vars = {
        "_agwp_out": out,
        "_verify_client": "ws",
        "_verify_refused": False,
        "_an_all": [HAIKU["name"]],
        "_verify_an_denied_model": HAIKU["name"],
        "_deploy": {"changed": True},
        "_want_verified": verified,
    }
    r = _ansible(tmp_path, {"agw_verify_allow_unproven": True}, [*tasks, want], play_vars)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_report_names_the_anthropic_refusal_and_says_when_it_was_not_proven():
    msg = _task(PHASE3, "Report")["ansible.builtin.debug"]["msg"]
    assert "{% if _keyed_an_refused_bucket | default(false) | bool %}The Anthropic refusal for" in msg
    assert "{% elif _keyed_an_refused is defined %}The" in msg
