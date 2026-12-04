"""Per-model reasoning effort map: inventory `effort_map` on an agw_models entry (AC-1364).

An entry may carry `effort_map`, a mapping from the value a client sends to the value the upstream
accepts. config.yaml.j2 renders it as two more keys under that entry's transformation, on the vLLM
branch only: `reasoning_effort` (chat and Responses) and `reasoning` (Responses, `reasoning.effort`).
The map lives in inventory. The template holds no default, so an entry without `effort_map` renders
exactly as before.

Refusals live in platform/playbooks/vars/secret-declarations/agentgateway.yml (_agw_effort_map_problems),
asserted by deploy-agentgateway.yml before any render: an OpenRouter entry may not carry a map, and a
map must be a non-empty mapping whose keys and values are all effort names the gateway knows. The live
tests run the rendered transformation on the pinned agentgateway image and assert what the upstream
recorder RECEIVED.
"""

import json
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import pytest
import yaml
from test_agw_admin_identities import PHASE1, _ansible, _task
from test_agw_listener_tls import _render
from test_agw_model_pool import _problems as pool_problems
from test_agw_model_pool import _render as pool_render
from test_agw_openrouter import GOOD, OR_EXPR, OR_MINI, VLLM, evaluate
from test_agw_stream_usage import EXPR, IMAGE, Upstream, _free_port, _post, live

EFFORT = {"medium": "high", "minimal": "low", "max": "xhigh"}
# to_json renders the map with sorted keys; the expected strings below are copied from that output.
M = '{"max": "xhigh", "medium": "high", "minimal": "low"}'
RE_EXPR = ('has(llmRequest.reasoning_effort) && llmRequest.reasoning_effort in ' + M + ' ? ' + M
           + '[llmRequest.reasoning_effort] : llmRequest.reasoning_effort')
REASONING_EXPR = ('has(llmRequest.reasoning) && type(llmRequest.reasoning) == map && '
                  'has(llmRequest.reasoning.effort) && llmRequest.reasoning.effort in ' + M
                  + ' ? llmRequest.reasoning.merge({"effort": ' + M
                  + '[llmRequest.reasoning.effort]}) : llmRequest.reasoning')
ENTRY_WITH_MAP = {"name": "m", "effort_map": EFFORT}
REFUSE_TASK = "Refuse a malformed reasoning effort map"


def _models(cfg):
    return {m["name"]: m for m in cfg["llm"]["models"]}


# -- Render ----------------------------------------------------------------------------------------
# An entry without a map rendering only stream_options is pinned by test_agw_stream_usage.py
# (test_every_model_forces_usage_on_streams).


def test_an_entry_with_a_map_renders_both_keys_after_stream_options(tmp_path):
    cfg = _render(tmp_path, agw_models=[ENTRY_WITH_MAP])
    t = _models(cfg)["m"]["transformation"]
    assert set(t) == {"stream_options", "reasoning_effort", "reasoning"}
    assert t["stream_options"] == EXPR
    assert t["reasoning_effort"] == RE_EXPR
    assert t["reasoning"] == REASONING_EXPR


def test_a_pooled_entry_maps_once_on_the_inner_name_and_the_relay_forwards_raw(tmp_path):
    entry = {**ENTRY_WITH_MAP, "pool_identity": "kimi-pool"}
    cfg, _env = pool_render(tmp_path, agw_models=[entry])
    models = _models(cfg)
    assert list(models) == ["m", "pool/m"]
    relay, inner = models["m"], models["pool/m"]
    assert relay["transformation"] == {"stream_options": OR_EXPR}
    assert inner["transformation"]["reasoning_effort"] == RE_EXPR
    assert inner["transformation"]["reasoning"] == REASONING_EXPR
    assert pool_problems(tmp_path, agw_models=[entry]) == []


def test_an_openrouter_entry_never_gets_the_map_keys(tmp_path):
    cfg = _render(tmp_path, agw_models=[{**OR_MINI, "effort_map": EFFORT}])
    assert _models(cfg)["or-mini"]["transformation"] == {"stream_options": OR_EXPR}


# -- Refusals --------------------------------------------------------------------------------------


def _problems(tmp_path, **hv):
    out = tmp_path / "effort.json"
    task = {"ansible.builtin.copy": {"content": "{{ _agw_effort_map_problems | to_json }}", "dest": str(out)}}
    r = _ansible(tmp_path, {**GOOD, **hv}, [task])
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def test_a_valid_map_has_no_problem(tmp_path):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": {"medium": "high", "off": "off", "max": "xhigh"}},
                                          OR_MINI])
    assert got == []


def test_a_map_on_an_openrouter_entry_is_refused_here_and_not_as_an_openrouter_problem(tmp_path):
    models = [VLLM, {**OR_MINI, "effort_map": EFFORT}]
    got = _problems(tmp_path, agw_models=models)
    assert len(got) == 1, got
    assert 'agw_models entry "or-mini"' in got[0] and "billed per token" in got[0]
    d = tmp_path / "or"
    d.mkdir()
    assert evaluate(d, {**GOOD, "agw_models": models})["problems"] == []


@pytest.mark.parametrize("value", ["high", ["medium"], 3])
def test_a_map_that_is_not_a_mapping_is_refused_with_one_sentence(tmp_path, value):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": value}, OR_MINI])
    assert len(got) == 1, got
    assert 'agw_models entry "gpt-oss-120b"' in got[0] and "must be a mapping" in got[0]


def test_an_empty_map_is_refused_with_one_sentence(tmp_path):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": {}}, OR_MINI])
    assert len(got) == 1, got
    assert "must not be empty" in got[0]


@pytest.mark.parametrize("pair", [{"medium": "turbo"}, {"ultra": "high"}, {"medium": "HIGH"}])
def test_a_value_or_key_outside_the_known_efforts_is_refused_with_one_sentence(tmp_path, pair):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": pair}, OR_MINI])
    assert len(got) == 1, got
    assert "not one of none, minimal, low, medium, high, xhigh, max, off" in got[0]
    assert "quoted as the string 'off'" in got[0]


def test_an_unquoted_off_loads_as_false_and_is_refused(tmp_path):
    # YAML 1.1: an unquoted off is the boolean false. Both the key and the value are checked.
    for i, pair in enumerate(({False: "low"}, {"medium": False})):
        d = tmp_path / str(i)
        d.mkdir()
        got = _problems(d, agw_models=[{**VLLM, "effort_map": pair}, OR_MINI])
        assert len(got) == 1, (pair, got)
        assert "'off'" in got[0] and "False" in got[0], got


def test_a_map_with_several_bad_tokens_is_still_one_sentence(tmp_path):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": {"turbo": "x", "ultra": "y"}}, OR_MINI])
    assert len(got) == 1, got
    assert "turbo" in got[0] and "ultra" in got[0]


def test_the_deploy_refuses_a_malformed_map_before_any_render(tmp_path):
    names = [t.get("name") for t in PHASE1["tasks"]]
    assert names.index(REFUSE_TASK) < names.index("Place the monorepo + ensure podman/compose")
    bad = {**GOOD, "agw_models": [{**VLLM, "effort_map": {"medium": "turbo"}}, OR_MINI]}
    r = _ansible(tmp_path, bad, [_task(PHASE1, REFUSE_TASK)])
    assert r.returncode != 0 and "The reasoning effort maps cannot be rendered" in r.stdout, r.stdout
    d = tmp_path / "ok"
    d.mkdir()
    ok = _ansible(d, {**GOOD, "agw_models": [{**VLLM, "effort_map": EFFORT}, OR_MINI]}, [_task(PHASE1, REFUSE_TASK)])
    assert ok.returncode == 0, ok.stdout + ok.stderr


# -- Live: the pinned image rewrites what the upstream receives ------------------------------------
# One gateway for the module: every case clears the recorder first and names itself in its assertion.


@pytest.fixture(scope="module")
def gw(tmp_path_factory):
    """(port, upstream) of a running v1.5.0 gateway whose model m carries EFFORT and the transformation
    RENDERED from the template (not written by hand). Upstream answers a chat completion to every POST;
    the status is not asserted, only what the upstream received."""
    tmp = tmp_path_factory.mktemp("effort-live")
    up = Upstream()
    url = f"http://host.containers.internal:{urlsplit(up.url).port}/v1"
    model = dict(_render(tmp, agw_upstream_base_url=url, agw_models=[ENTRY_WITH_MAP])["llm"]["models"][0])
    model["params"] = {"baseUrl": url}
    path = tmp / "effort.yaml"
    path.write_text(yaml.safe_dump({"config": {"adminAddr": "127.0.0.1:15000"}, "gateways": {"default": {"port": 4000}},
                                    "llm": {"gateways": ["default"], "models": [model]}}))
    port, name = _free_port(), f"agw-effort-map-{_free_port()}"
    try:
        subprocess.run(["podman", "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:4000",
                        "-v", f"{path}:/config.yaml:ro", IMAGE, "-f", "/config.yaml"],
                       check=True, capture_output=True)
        deadline = time.time() + 30
        while True:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
                break
            except urllib.error.HTTPError:
                break  # the listener answers
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.5)
        yield port, up
    finally:
        subprocess.run(["podman", "rm", "-f", name], capture_output=True)
        up.close()


def _received(gw, path, body):
    """What the upstream received for one request: the path and the body, exactly one request."""
    port, up = gw
    up.seen.clear()
    _post(port, path, {"model": "m", **body})
    assert len(up.seen) == 1, up.seen
    return up.seen[0]


@live
def test_chat_effort_is_mapped_per_the_inventory(gw):
    msgs = {"messages": [{"role": "user", "content": "x"}]}
    cases = {"medium": "high", "minimal": "low", "max": "xhigh",
             "high": "high", "low": "low", "xhigh": "xhigh", "none": "none"}
    for sent, want in cases.items():
        got = _received(gw, "/v1/chat/completions", {**msgs, "reasoning_effort": sent})
        assert got["path"] == "/v1/chat/completions"
        assert got["body"]["reasoning_effort"] == want, (sent, got)
    absent = _received(gw, "/v1/chat/completions", msgs)
    assert "reasoning_effort" not in absent["body"], absent


@live
def test_responses_effort_is_mapped_on_both_fields(gw):
    for sent, want in {"medium": "high", "minimal": "low", "max": "xhigh", "high": "high"}.items():
        got = _received(gw, "/v1/responses", {"input": "x", "reasoning_effort": sent})
        assert got["body"]["reasoning_effort"] == want, (sent, got)
    got = _received(gw, "/v1/responses", {"input": "x", "reasoning": {"effort": "max", "summary": "auto"}})
    assert got["body"]["reasoning"] == {"effort": "xhigh", "summary": "auto"}, got
    got = _received(gw, "/v1/responses", {"input": "x", "reasoning": {"effort": "high"}})
    assert got["body"]["reasoning"] == {"effort": "high"}, got
    got = _received(gw, "/v1/responses", {"input": "x"})
    assert "reasoning_effort" not in got["body"] and "reasoning" not in got["body"], got
    # null is outside the map, so it is left as sent: measured on v1.5.0, a Responses request keeps a null
    # effort at the top level and inside `reasoning` (other `reasoning` keys kept).
    got = _received(gw, "/v1/responses", {"input": "x", "reasoning_effort": None})
    assert "reasoning_effort" in got["body"] and got["body"]["reasoning_effort"] is None, got
    got = _received(gw, "/v1/responses", {"input": "x", "reasoning": {"effort": None, "summary": "auto"}})
    assert got["body"]["reasoning"] == {"effort": None, "summary": "auto"}, got


@live
def test_legacy_completions_is_not_rewritten_by_v1_5_0(gw):
    # Recording test (AC-1366): agentgateway v1.5.0 does not rewrite the legacy /v1/completions route, and
    # the baseUrl ends in /v1, so the upstream sees /v1/v1/completions. A gateway release that changes this
    # turns this test red on purpose; then update the docs and drop the recording.
    got = _received(gw, "/v1/completions", {"prompt": "x", "reasoning_effort": "medium"})
    assert got["path"] == "/v1/v1/completions", got
    assert got["body"]["reasoning_effort"] == "medium", got


@live
@pytest.mark.parametrize("bad, forwarded", [(["medium"], False), ({"x": 1}, False), (3, False), (None, True)])
def test_a_malformed_effort_never_drops_the_forced_stream_usage(gw, bad, forwarded):
    # The token budget relies on stream_options being forced on every streamed chat request
    # (test_agw_stream_usage.py). Measured on v1.5.0: a list, map or number is refused before the upstream;
    # a chat request with a null effort is forwarded without the field (the cause is not established
    # here; Responses keeps a null as sent, test_responses_effort_is_mapped_on_both_fields), and the usage
    # options stay forced.
    port, up = gw
    up.seen.clear()
    _post(port, "/v1/chat/completions", {"model": "m", "messages": [{"role": "user", "content": "x"}],
                                         "stream": True, "reasoning_effort": bad})
    assert len(up.seen) == int(forwarded), up.seen
    if forwarded:
        body = up.seen[0]["body"]
        assert body["stream_options"] == {"include_usage": True, "continuous_usage_stats": True}, body
        assert "reasoning_effort" not in body, body
