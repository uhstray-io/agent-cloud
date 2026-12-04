"""Per-model reasoning effort map: inventory `effort_map` on an agw_models entry (AC-1364).

An entry may carry `effort_map`, a mapping from the value a client sends to the value the upstream
accepts. config.yaml.j2 renders it as two more keys under that entry's transformation, on the vLLM
branch only: `reasoning_effort` (chat and Responses) and `reasoning` (Responses, `reasoning.effort`).
The map lives in inventory. The template holds no default, so an entry without `effort_map` renders
exactly as before.

Refusals live in platform/playbooks/vars/secret-declarations/agentgateway.yml (_agw_openrouter_problems):
an OpenRouter entry may not carry a map, and a map must be a non-empty mapping whose keys and values are
all effort names the gateway knows. The live tests run the rendered transformation on the pinned
agentgateway image and assert what the upstream recorder RECEIVED.
"""

import json
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import ExitStack
from urllib.parse import urlsplit

import pytest
import yaml
from fake_http import DrainingHandler, serve
from test_agw_listener_tls import _render
from test_agw_model_pool import _problems as pool_problems
from test_agw_model_pool import _render as pool_render
from test_agw_openrouter import GOOD, OR_MINI, VLLM, evaluate
from test_agw_stream_usage import EXPR, IMAGE, USAGE, _free_port, _image_present, _post

RELAY_EXPR = ('has(llmRequest.messages) && has(llmRequest.stream) && llmRequest.stream == true '
              '? (has(llmRequest.stream_options) && type(llmRequest.stream_options) == map '
              '? llmRequest.stream_options : {}).merge({"include_usage": true}) : llmRequest.stream_options')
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


def _models(cfg):
    return {m["name"]: m for m in cfg["llm"]["models"]}


# -- Render ----------------------------------------------------------------------------------------


def test_an_entry_with_a_map_renders_both_keys_after_stream_options(tmp_path):
    cfg = _render(tmp_path, agw_models=[ENTRY_WITH_MAP])
    t = _models(cfg)["m"]["transformation"]
    assert set(t) == {"stream_options", "reasoning_effort", "reasoning"}
    assert t["stream_options"] == EXPR
    assert t["reasoning_effort"] == RE_EXPR
    assert t["reasoning"] == REASONING_EXPR


def test_an_entry_without_a_map_renders_only_the_existing_stream_options(tmp_path):
    cfg = _render(tmp_path, agw_models=[{"name": "m"}])
    assert _models(cfg)["m"]["transformation"] == {"stream_options": EXPR}


def test_a_pooled_entry_maps_once_on_the_inner_name_and_the_relay_forwards_raw(tmp_path):
    cfg, _env = pool_render(tmp_path, agw_models=[{**ENTRY_WITH_MAP, "pool_identity": "kimi-pool"}])
    models = _models(cfg)
    assert list(models) == ["m", "pool/m"]
    relay, inner = models["m"], models["pool/m"]
    assert relay["transformation"] == {"stream_options": RELAY_EXPR}
    assert inner["transformation"]["reasoning_effort"] == RE_EXPR
    assert inner["transformation"]["reasoning"] == REASONING_EXPR
    assert pool_problems(tmp_path, agw_models=[{**ENTRY_WITH_MAP, "pool_identity": "kimi-pool"}]) == []


def test_an_openrouter_entry_never_gets_the_map_keys(tmp_path):
    cfg = _render(tmp_path, agw_models=[{**OR_MINI, "effort_map": EFFORT}])
    assert _models(cfg)["or-mini"]["transformation"] == {"stream_options": RELAY_EXPR}


# -- Refusals --------------------------------------------------------------------------------------


def _problems(tmp_path, **hv):
    return evaluate(tmp_path, {**GOOD, **hv})["problems"]


def test_a_valid_map_has_no_problem(tmp_path):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": {"medium": "high", "off": "off", "max": "xhigh"}},
                                          OR_MINI])
    assert got == []


def test_a_map_on_an_openrouter_entry_is_refused_with_one_sentence(tmp_path):
    got = _problems(tmp_path, agw_models=[VLLM, {**OR_MINI, "effort_map": EFFORT}])
    assert len(got) == 1, got
    assert 'agw_models entry "or-mini"' in got[0] and "billed per token" in got[0]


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
    for pair in ({False: "low"}, {"medium": False}):
        got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": pair}, OR_MINI])
        assert len(got) == 1, (pair, got)
        assert "'off'" in got[0] and "False" in got[0], got


def test_a_map_with_several_bad_tokens_is_still_one_sentence(tmp_path):
    got = _problems(tmp_path, agw_models=[{**VLLM, "effort_map": {"turbo": "x", "ultra": "y"}}, OR_MINI])
    assert len(got) == 1, got
    assert "turbo" in got[0] and "ultra" in got[0]


# -- Live: the pinned image rewrites what the upstream receives ------------------------------------

live = pytest.mark.skipif(not _image_present(), reason=f"podman or {IMAGE} not available")
CHAT_OK = {"id": "x", "object": "chat.completion", "created": 1, "model": "m", "usage": USAGE,
           "choices": [{"index": 0, "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "hi"}}]}


class Recorder:
    """Records every POST path and body; answers with a chat completion body (status is not asserted)."""

    def __init__(self):
        self.seen = []
        rec = self

        class H(DrainingHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                rec.seen.append({"path": self.path, "body": body})
                data = json.dumps(CHAT_OK).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._serving = ExitStack()
        self.url = self._serving.enter_context(serve(H, host="0.0.0.0"))

    def close(self):
        self._serving.close()


@pytest.fixture
def recorder():
    rec = Recorder()
    try:
        yield rec
    finally:
        rec.close()


@pytest.fixture
def gateway(tmp_path):
    """gateway(recorder) -> port of a running v1.5.0 gateway whose model m carries EFFORT_MAP and the
    transformation RENDERED from the template (not written by hand)."""
    started = []

    def start(rec):
        upstream = f"http://host.containers.internal:{urlsplit(rec.url).port}/v1"
        rendered = _render(tmp_path, agw_upstream_base_url=upstream, agw_models=[ENTRY_WITH_MAP])
        model = dict(rendered["llm"]["models"][0])
        model["params"] = {"baseUrl": upstream}
        config = {"config": {"adminAddr": "127.0.0.1:15000"}, "gateways": {"default": {"port": 4000}},
                  "llm": {"gateways": ["default"], "models": [model]}}
        path = tmp_path / f"effort-{len(started)}.yaml"
        path.write_text(yaml.safe_dump(config))
        port, name = _free_port(), f"agw-effort-map-{_free_port()}"
        started.append(name)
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
        return port

    try:
        yield start
    finally:
        for name in started:
            subprocess.run(["podman", "rm", "-f", name], capture_output=True)


def _received(rec, port, path, body):
    """What the upstream received for one request: the path and the body, exactly one request."""
    rec.seen.clear()
    _post(port, path, {"model": "m", **body})
    assert len(rec.seen) == 1, rec.seen
    return rec.seen[0]


@live
def test_chat_effort_is_mapped_per_the_inventory(gateway, recorder):
    port = gateway(recorder)
    msgs = {"messages": [{"role": "user", "content": "x"}]}
    cases = {"medium": "high", "minimal": "low", "max": "xhigh",
             "high": "high", "low": "low", "xhigh": "xhigh", "none": "none"}
    for sent, want in cases.items():
        got = _received(recorder, port, "/v1/chat/completions", {**msgs, "reasoning_effort": sent})
        assert got["path"] == "/v1/chat/completions"
        assert got["body"]["reasoning_effort"] == want, (sent, got)
    absent = _received(recorder, port, "/v1/chat/completions", msgs)
    assert "reasoning_effort" not in absent["body"], absent


@live
def test_responses_effort_is_mapped_on_both_fields(gateway, recorder):
    port = gateway(recorder)
    for sent, want in {"medium": "high", "minimal": "low", "max": "xhigh", "high": "high"}.items():
        got = _received(recorder, port, "/v1/responses", {"input": "x", "reasoning_effort": sent})
        assert got["body"]["reasoning_effort"] == want, (sent, got)
    got = _received(recorder, port, "/v1/responses", {"input": "x", "reasoning": {"effort": "max", "summary": "auto"}})
    assert got["body"]["reasoning"] == {"effort": "xhigh", "summary": "auto"}, got
    got = _received(recorder, port, "/v1/responses", {"input": "x", "reasoning": {"effort": "high"}})
    assert got["body"]["reasoning"] == {"effort": "high"}, got
    got = _received(recorder, port, "/v1/responses", {"input": "x"})
    assert "reasoning_effort" not in got["body"] and "reasoning" not in got["body"], got


@live
def test_legacy_completions_is_not_rewritten_by_v1_5_0(gateway, recorder):
    # Recording test (AC-1366): agentgateway v1.5.0 does not rewrite the legacy /v1/completions route, and
    # the baseUrl ends in /v1, so the upstream sees /v1/v1/completions. A gateway release that changes this
    # turns this test red on purpose; then update the docs and drop the recording.
    port = gateway(recorder)
    got = _received(recorder, port, "/v1/completions", {"prompt": "x", "reasoning_effort": "medium"})
    assert got["path"] == "/v1/v1/completions", got
    assert got["body"]["reasoning_effort"] == "medium", got
