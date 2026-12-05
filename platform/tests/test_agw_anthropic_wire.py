"""The built-in `provider: anthropic` on the pinned agentgateway image, against a local recorder.

No real key is used. A recorder stands in for the Anthropic API, and the gateway is pointed at it with
`params.baseUrl`: crates/agentgateway/src/types/local.rs:929-931 ("Expands to hostOverride, pathPrefix, and tls
for https URLs"), applied by apply_base_url at local.rs:1026 for every model (local.rs:4369). The provider itself
is local.rs:4389-4390. Without a base URL the provider reaches api.anthropic.com (crates/llm/src/anthropic.rs:17,
base path /v1 at :22, path suffix /messages at :24-27). All of this is at tag v1.5.0.

The recorder answers with the Messages replies at tag v1.5.0 in crates/llm/src/tests/response/anthropic/basic.json
(a whole reply) and stream_basic.json (an SSE stream). Both are embedded below, so the test needs no network.

One test per claim: the path the gateway posts to; the anthropic-version header; the header that carries the
gateway's Anthropic key, and whether the client's key leaks; the OpenAI chat to Messages translation; usage
numbers and the per-key budget charge, streamed and not, and what one call is charged; the usage opt-out; the
other OpenAI routes, direct and through a shared pool; and a shared pool's budget. A refusal or an unexpected
answer is a result: each negative check asserts the exact status and the exact recorder call count.
"""

import functools
import json
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from fake_http import DrainingHandler, serve
from test_agw_model_pool import BASE, KEYS
from test_agw_model_pool import _render as _render_pool
from test_agw_stream_usage import IMAGE, _free_port, live

MODEL = "claude-haiku-5-5"
GW_KEY = "anthropic-synthetic-gw-key-7c1a"  # the gateway's own Anthropic key; an env reference, never a real key
CLIENT_KEY = "client-synthetic-key-3b9e"  # the caller's key, checked against the gateway's apiKey policy
POOL_KEY = "anthropic-pool-synthetic-key-4a7e"  # the pool identity's client key
OPENCODE_KEY = KEYS["opencode"]
PATH = "/v1/messages"  # observed on the pinned image (test a)
BUDGET_DB = {"url": "sqlite:///tmp/budget.db"}  # budgets need the gateway's database; sqlite inside the container

# crates/llm/src/tests/response/anthropic/basic.json at tag v1.5.0, verbatim.
BASIC_JSON = r"""{
  "id": "msg_012JYtNYb8sv6Hb67TcGT7xW",
  "type": "message",
  "role": "assistant",
  "model": "claude-haiku-4-5-20251001",
  "content": [
    {
      "type": "text",
      "text": "Hi there! How are you doing today? Is there anything I can help you with?"
    }
  ],
  "stop_reason": "end_turn",
  "stop_sequence": null,
  "usage": {
    "input_tokens": 15,
    "cache_creation_input_tokens": 13,
    "cache_read_input_tokens": 12,
    "output_tokens": 21,
    "service_tier": "standard"
  }
}
"""

# crates/llm/src/tests/response/anthropic/stream_basic.json at tag v1.5.0, verbatim (SSE text).
STREAM_SSE = (
    r"""event: message_start
data: {"type":"message_start","message":{"id":"msg_016wbjv5k86nxxd8CEZwSQnA","type":"message","role":"assistan"""
    r"""t","model":"claude-haiku-4-5-20251001","content":[],"stop_reason":null,"stop_sequence":null,"usage":{"input_to"""
    r"""kens":15,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"cache_creation":{"ephemeral_5m_input_tok"""
    r"""ens":0,"ephemeral_1h_input_tokens":0},"output_tokens":5,"service_tier":"standard"}}    }

event: content_block_start
data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}      }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hi there! How are"}    }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":" you doing today?"}           }

event: ping
data: {"type": "ping"}

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":" Is"}  }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":" there anything I can help"""
    r""""}               }

event: content_block_delta
data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":" you with?"}            }

event: content_block_stop
data: {"type":"content_block_stop","index":0           }

event: message_delta
data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},"usage":{"input_tokens":"""
    r"""15,"cache_creation_input_tokens":0,"cache_read_input_tokens":0,"output_tokens":21}            }

event: message_stop
data: {"type":"message_stop"            }

"""
)
TEXT = json.loads(BASIC_JSON)["content"][0]["text"]


HOLD_TIMEOUT = 30.0  # the longest a holding Recorder waits for its release before it writes the tail anyway
_EVENTS = STREAM_SSE.split("\n\n")  # the last item is "", because the fixture ends with a blank line
_CUT = next(i for i, ev in enumerate(_EVENTS) if ev.startswith("event: content_block_delta")) + 1
_HEAD = "\n\n".join(_EVENTS[:_CUT]) + "\n\n"  # message_start, content_block_start and the first text delta
_TAIL = "\n\n".join(_EVENTS[_CUT:])  # the rest of the stream, ending with the blank line after message_stop


class Recorder:
    """Answers each POST with the Messages reply: the SSE stream when the body asks for one, the whole reply
    otherwise. Every call is kept whole: the path, the header pairs with duplicates, the raw body bytes and the
    parsed body.

    With `hold`, a stream is held back: the SSE events up to and including the first content_block_delta are
    written and flushed, then the recorder waits until the test sets `release` (at most HOLD_TIMEOUT), then
    writes the rest, with no Content-Length. The test sets `release` only after its client has closed, so the
    client has left before the usage in message_delta exists, however slowly the run goes. A write that fails
    because the gateway already closed is ignored."""

    def __init__(self, hold=False):
        self.seen = []
        self.release = threading.Event()
        rec = self

        class Handler(DrainingHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                body = json.loads(raw)
                rec.seen.append({"path": self.path, "headers": list(self.headers.items()), "raw": raw, "body": body})
                if body.get("stream") and hold:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    try:
                        self.wfile.write(_HEAD.encode())
                        self.wfile.flush()
                        rec.release.wait(HOLD_TIMEOUT)
                        self.wfile.write(_TAIL.encode())
                        self.wfile.flush()
                    except OSError:
                        pass  # the gateway closed the connection while the tail was held back
                    return
                if body.get("stream"):
                    data, kind = STREAM_SSE.encode(), "text/event-stream"
                else:
                    data, kind = BASIC_JSON.encode(), "application/json"
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.handler = Handler


# Synthetic only: env.j2 reads secrets.anthropic_api_key, and the rendered value is never a real key.
ANTHROPIC_SYNTH = "anthropic-synthetic-value-wire"


def _base(url):
    """The gateway reaches the recorder through the container's host alias, on the recorder's port."""
    return f"http://host.containers.internal:{urlsplit(url).port}/v1"


def _point_at(entry, base_url):
    """Points one rendered anthropic entry at `base_url`. The template's own baseUrl must be the public Anthropic
    origin (platform/services/agentgateway/deployment/templates/config.yaml.j2, the `provider: anthropic` branch);
    only that value is replaced, so the key stays the template's env reference."""
    assert entry["params"]["baseUrl"] == "https://api.anthropic.com/v1", entry
    entry["params"]["baseUrl"] = base_url
    return entry


@functools.cache
def _rendered_anthropic_entry(name):
    """The template's own built-in anthropic entry for `name` (no pool), rendered once per name and kept as JSON
    text, so no caller can change the cached copy."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg, _ = _render_pool(
            Path(tmp),
            agw_models=[{"name": name, "provider": "anthropic"}],
            secrets={**BASE["secrets"], "anthropic_api_key": ANTHROPIC_SYNTH},
        )
    names = [m["name"] for m in cfg["llm"]["models"]]
    assert names.count(name) == 1, names
    return json.dumps(cfg["llm"]["models"][names.index(name)])


def _anthropic_model(name, base_url):
    """A copy of the template's own anthropic entry for `name`, with only its baseUrl pointed at `base_url`."""
    return _point_at(json.loads(_rendered_anthropic_entry(name)), base_url)


def _config(base_url, budget=None):
    """The hand-written config: one built-in anthropic model, a strict Bearer apiKey policy with one caller key.
    With `budget`, that key carries an hourly Tokens budget of that many tokens, which needs the sqlite database."""
    key = {"key": CLIENT_KEY, "metadata": {"name": "c1"}}
    config = {"adminAddr": "127.0.0.1:15000"}
    if budget is not None:
        config["database"] = BUDGET_DB
        key["budgets"] = [
            {
                "name": "hourly-tokens",
                "limit": {"unit": "Tokens", "amount": budget},
                "window": {"rolling": "1h"},
                "onBudgetExceeded": "Block",
            }
        ]
    return {
        "config": config,
        "gateways": {"default": {"port": 4000}},
        "llm": {
            "gateways": ["default"],
            "models": [_anthropic_model(MODEL, base_url)],
            "policies": {
                "apiKey": {
                    "mode": "strict",
                    "location": {"header": {"name": "authorization", "prefix": "Bearer "}},
                    "keys": [key],
                }
            },
        },
    }


@contextmanager
def _running(tmp_path, config, env):
    """The pinned image running `config` with `env`, on a free loopback port; the container is removed on exit."""
    path = tmp_path / "gateway.yaml"  # not config.yaml: test_agw_model_pool._render writes that name in tmp_path
    path.write_text(yaml.safe_dump(config))
    port = _free_port()
    name = f"agw-anthropic-wire-{port}"
    flags = [item for k, v in env.items() for item in ("-e", f"{k}={v}")]
    subprocess.run(
        [
            "podman",
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            *flags,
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
        yield port
    finally:
        subprocess.run(["podman", "rm", "-f", name], capture_output=True)


def _send(port, path, body, key=CLIENT_KEY):
    """(status, body bytes) of one POST through the gateway. An HTTP error is a result, not an exception."""
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _first_answer(port, body, key):
    """The first call, retried while the gateway's listeners come up (test_agw_model_pool does the same)."""
    deadline = time.time() + 30
    while True:
        try:
            status, raw = _send(port, "/v1/chat/completions", body, key)
        except OSError:
            status, raw = None, b""
        if status not in (None, 502, 503) or time.time() > deadline:
            return status, raw
        time.sleep(0.5)


def _chat(**extra):
    return {
        "model": MODEL,
        "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Say hi."}],
        **extra,
    }


def _values(call, name):
    """Every value the recorder saw for header `name`, duplicates kept."""
    return [v for k, v in call["headers"] if k.lower() == name]


def _sse(raw):
    """The `data:` payloads of a streamed reply, in order."""
    return [ln[len("data: ") :] for ln in raw.decode().splitlines() if ln.startswith("data: ")]


def _counts(usage):
    """(prompt, completion, total) of one usage object."""
    return usage["prompt_tokens"], usage["completion_tokens"], usage["total_tokens"]


def _routes(port, key=CLIENT_KEY):
    """The statuses of one `/v1/responses` and one `/v1/completions` call for MODEL."""
    return (
        _send(port, "/v1/responses", {"model": MODEL, "input": "x"}, key)[0],
        _send(port, "/v1/completions", {"model": MODEL, "prompt": "x"}, key)[0],
    )


ENV = {"ANTHROPIC_API_KEY": GW_KEY}


@live
def test_the_built_in_provider_posts_to_the_messages_path_under_the_base_url(tmp_path):
    """Claim a: with `params.baseUrl` set to a URL ending in /v1, the gateway posts to the path recorded here.
    PATH is the path observed on the pinned image."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url, _running(tmp_path, _config(_base(url)), ENV) as port:
        status, _ = _send(port, "/v1/chat/completions", _chat())
    assert status == 200, status
    assert [c["path"] for c in rec.seen] == [PATH], rec.seen


@live
def test_the_built_in_provider_sends_the_anthropic_version_header_as_observed(tmp_path):
    """Claim a2: the gateway sends `anthropic-version` to the upstream with the value pinned here (observed:
    2023-06-01). The header is read from the recorded header pairs, so a missing header would fail the test."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url, _running(tmp_path, _config(_base(url)), ENV) as port:
        assert _send(port, "/v1/chat/completions", _chat())[0] == 200
    assert len(rec.seen) == 1, rec.seen
    assert _values(rec.seen[0], "anthropic-version") == ["2023-06-01"], rec.seen[0]["headers"]


@live
def test_the_gateway_key_goes_in_a_header_and_the_client_key_goes_nowhere_upstream(tmp_path):
    """Claim b: the gateway's `ANTHROPIC_API_KEY` value (the env reference in `params.apiKey`) reaches the
    upstream in exactly the header named here, and the caller's key is in no header value and not in the body.
    The leak check reads the raw header pairs and the raw body bytes, not a parsed copy."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url, _running(tmp_path, _config(_base(url)), ENV) as port:
        assert _send(port, "/v1/chat/completions", _chat())[0] == 200
    assert len(rec.seen) == 1, rec.seen
    call = rec.seen[0]
    gw_hits = [(k.lower(), v) for k, v in call["headers"] if GW_KEY in v]
    assert gw_hits == [("x-api-key", GW_KEY)], call["headers"]
    assert not [(k, v) for k, v in call["headers"] if CLIENT_KEY in v], call["headers"]
    assert CLIENT_KEY.encode() not in call["raw"], call["raw"]
    assert GW_KEY.encode() not in call["raw"], call["raw"]


@live
def test_an_openai_chat_is_translated_to_a_messages_request_and_answered_as_a_chat_completion(tmp_path):
    """Claim c: the recorder receives a Messages-shaped body (the system prompt moves to `system`, `max_tokens`
    is present), and the caller receives an OpenAI `chat.completion` whose content is the upstream text."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url, _running(tmp_path, _config(_base(url)), ENV) as port:
        status, raw = _send(port, "/v1/chat/completions", _chat())
    assert status == 200, raw
    assert len(rec.seen) == 1, rec.seen
    body = rec.seen[0]["body"]
    assert body["model"] == MODEL and body["system"] == "Be brief.", body
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Say hi."}]}], body
    assert body["max_tokens"] == 4096, body
    answer = json.loads(raw)
    assert answer["object"] == "chat.completion", answer
    assert answer["choices"][0]["message"]["content"] == TEXT, answer


@live
def test_a_non_streamed_call_reports_usage_and_the_budget_blocks_the_second_call(tmp_path):
    """Claim d: the usage the caller receives is the upstream's usage, mapped as observed here (the cache
    fields of the reply are counted as shown). A 10-token budget on the caller's key: the first call passes, and the
    second is blocked with 429 before it reaches the recorder."""
    rec = Recorder()
    with (
        serve(rec.handler, host="0.0.0.0") as url,
        _running(tmp_path, _config(_base(url), budget=10), ENV) as port,
    ):
        status, raw = _send(port, "/v1/chat/completions", _chat())
        assert status == 200, raw
        usage = json.loads(raw)["usage"]
        assert _counts(usage) == (15, 21, 36), usage
        assert usage["prompt_tokens_details"] == {"cached_tokens": 12, "cache_write_tokens": 13}, usage
        second = _send(port, "/v1/chat/completions", _chat())[0]
    assert second == 429, second
    assert len(rec.seen) == 1, rec.seen


@live
@pytest.mark.parametrize(("limit", "second", "calls"), [(60, 429, 1), (62, 200, 2)])
def test_a_non_streamed_call_charges_the_budget_with_the_cache_tokens_as_observed(tmp_path, limit, second, calls):
    """Claim d2: the budget charge of one non-streamed call, bracketed by two limits. The caller's usage says 36,
    but a 60-token budget blocks the second call and a 62-token budget lets it through, so the charge is about 61:
    the input, output, cache read and cache write counts together (design.md, P5)."""
    rec = Recorder()
    with (
        serve(rec.handler, host="0.0.0.0") as url,
        _running(tmp_path, _config(_base(url), budget=limit), ENV) as port,
    ):
        assert _send(port, "/v1/chat/completions", _chat())[0] == 200
        got = _send(port, "/v1/chat/completions", _chat())[0]
    assert got == second, got
    assert len(rec.seen) == calls, rec.seen


@live
def test_a_streamed_call_reports_usage_on_a_chunk_and_the_budget_blocks_the_second_call(tmp_path):
    """Claim e: with `stream_options.include_usage` set by the caller, the recorder gets a streamed Messages
    body, and the caller gets `chat.completion.chunk` lines, then `[DONE]`, with a chunk that carries usage. A
    10-token budget then blocks the second streamed call with 429 before it reaches the recorder."""
    rec = Recorder()
    with (
        serve(rec.handler, host="0.0.0.0") as url,
        _running(tmp_path, _config(_base(url), budget=10), ENV) as port,
    ):
        status, raw = _send(port, "/v1/chat/completions", _chat(stream=True, stream_options={"include_usage": True}))
        assert status == 200, raw
        events = _sse(raw)
        assert events[-1] == "[DONE]", events
        chunks = [json.loads(e) for e in events[:-1]]
        assert all(c["object"] == "chat.completion.chunk" for c in chunks), chunks
        usage = [_counts(c["usage"]) for c in chunks if c.get("usage")]
        assert usage == [(15, 21, 36)], chunks
        second = _send(port, "/v1/chat/completions", _chat(stream=True, stream_options={"include_usage": True}))[0]
    assert rec.seen[0]["body"]["stream"] is True, rec.seen[0]["body"]
    assert second == 429, second
    assert len(rec.seen) == 1, rec.seen


@live
def test_a_caller_who_opts_out_of_usage_still_spends_the_budget_as_observed(tmp_path):
    """Claim e2: the caller sends `stream_options.include_usage: false` on a streamed call. Observed: the client
    stream still carries a usage object, and the second call is blocked with 429, so the opt-out does not bypass
    the budget. The Anthropic usage charges the budget whatever the caller asks for."""
    rec = Recorder()
    with (
        serve(rec.handler, host="0.0.0.0") as url,
        _running(tmp_path, _config(_base(url), budget=10), ENV) as port,
    ):
        status, raw = _send(port, "/v1/chat/completions", _chat(stream=True, stream_options={"include_usage": False}))
        assert status == 200, raw
        chunks = [json.loads(e) for e in _sse(raw)[:-1]]
        # observed: one chunk carries usage despite the opt-out; the others carry "usage": null
        assert [_counts(c["usage"]) for c in chunks if c.get("usage")] == [(15, 21, 36)], chunks
        second = _send(port, "/v1/chat/completions", _chat(stream=True, stream_options={"include_usage": False}))[0]
    assert second == 429, second
    assert len(rec.seen) == 1, rec.seen


@live
def test_the_responses_and_completions_routes_for_the_anthropic_model_as_observed(tmp_path):
    """Claim f: the `/v1/responses` and `/v1/completions` routes for the built-in anthropic model. Each route's
    status and the recorder call count after it are pinned. A route answered without a recorder call is refused by
    the gateway; a route with a recorder call is translated or passed through."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url, _running(tmp_path, _config(_base(url)), ENV) as port:
        r1, r2 = _routes(port)
    assert (r1, r2) == (400, 200), (r1, r2)
    assert [c["path"] for c in rec.seen] == ["/v1/completions"], rec.seen


def _pool(tmp_path, url, pool_budget=10, caller_budget=None):
    """A shared pool (test_agw_model_pool._render, real template) with a 10-token pool budget by default. The template
    renders the hidden `pool/` entry itself, as the built-in anthropic provider, and that entry is kept: only its
    baseUrl is pointed at the recorder. The client-facing entry stays the template's relay. With `caller_budget`, the
    caller `opencode` gets its own hourly figure too. Returns the config and the container env."""
    policies = {"anthropic-pool": {"tokens_per_hour": pool_budget}}
    if caller_budget is not None:
        policies["opencode"] = {"tokens_per_hour": caller_budget}
    cfg, _ = _render_pool(
        tmp_path,
        agw_models=[{"name": MODEL, "provider": "anthropic", "pool_identity": "anthropic-pool"}],
        agw_clients=["opencode", "anthropic-pool"],
        agw_anthropic_identities=["opencode"],
        agw_client_policies=policies,
        _legacy_shared_active=False,
        secrets={**BASE["secrets"], "client_anthropic-pool": POOL_KEY, "anthropic_api_key": ANTHROPIC_SYNTH},
    )
    cfg["config"]["database"] = BUDGET_DB
    names = [m["name"] for m in cfg["llm"]["models"]]
    assert names.count(f"pool/{MODEL}") == 1, names
    _point_at(cfg["llm"]["models"][names.index(f"pool/{MODEL}")], _base(url))
    return cfg, {"AGW_POOL_KEY_ANTHROPIC_POOL": POOL_KEY, **ENV}


@live
def test_a_shared_pool_calls_the_built_in_anthropic_provider_under_the_pool_budget(tmp_path):
    """Claim g: through the pool, the caller's first call reaches the recorder with the same path as claim a, the
    model name and the gateway's key; the second is blocked with 429 by the pool's 10-token budget."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url:
        cfg, env = _pool(tmp_path, url)
        with _running(tmp_path, cfg, env) as port:
            status, raw = _first_answer(port, _chat(), OPENCODE_KEY)
            assert status == 200, raw
            second = _send(port, "/v1/chat/completions", _chat(), OPENCODE_KEY)[0]
    assert second == 429, second
    assert len(rec.seen) == 1, rec.seen
    call = rec.seen[0]
    assert call["path"] == PATH, call["path"]
    assert call["body"]["model"] == MODEL, call["body"]
    assert _values(call, "x-api-key") == [GW_KEY], call["headers"]


@live
def test_the_responses_and_completions_routes_through_the_pool_as_observed(tmp_path):
    """Claim g2: claim f's two routes through the pool, whose client-facing entry is the template's relay (a
    custom provider that lists the completions and responses formats). Each route's status and the recorder call
    count are pinned; a chat call after them proves the pool answers. The chat call comes last, because its charge
    would exhaust the pool's 10-token budget."""
    rec = Recorder()
    with serve(rec.handler, host="0.0.0.0") as url:
        cfg, env = _pool(tmp_path, url)
        with _running(tmp_path, cfg, env) as port:
            r1, r2 = _routes(port, OPENCODE_KEY)
            n = len(rec.seen)
            status, raw = _first_answer(port, _chat(), OPENCODE_KEY)
    assert (r1, r2, n) == (400, 403, 0), (r1, r2, n, [c["path"] for c in rec.seen])
    assert status == 200, raw


def _stream_then_disconnect(port, key):
    """Send a streamed chat as `key`, read until the first answer text arrives, then drop the connection. The
    recorder holds the rest of the stream back until the caller sets its release, after this returns, so the
    close comes before the usage events."""
    body = json.dumps(_chat(stream=True)).encode()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: gw\r\nContent-Type: application/json\r\n"
                  + f"Authorization: Bearer {key}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        buf = b""
        while b"Hi there" not in buf:
            chunk = s.recv(4096)
            assert chunk, buf  # the answer must keep coming until the first text arrives
            buf += chunk
    # The gateway notices the close and settles the request. Nothing outside the gateway shows the settlement:
    # the charge is visible only through the status of the caller's next request, which the test asserts.
    time.sleep(1.5)


@live
@pytest.mark.parametrize(("kind", "limit", "transformed", "expected"), [
    ("caller", 19, False, 200), ("caller", 35, False, 200), ("pool", 19, False, 429), ("pool", 35, False, 200),
    ("caller", 19, True, 200), ("caller", 35, True, 200), ("pool", 19, True, 429), ("pool", 35, True, 200),
])
def test_a_pooled_stream_dropped_mid_reply_charges_the_budgets_as_observed(
    tmp_path, kind, limit, transformed, expected
):
    """Claim h: a pooled streamed call is dropped after the first text delta. The recorder sees exactly one stream
    call, and the caller has received "Hi there" before it closes. The budget under test is set to `limit`, the
    other to 1,000,000. Then one non-streamed call as the same caller is answered with `expected`: 200 if the budget
    passed the charge, 429 if it refused, and a 429 never reaches the recorder. Observed bands, from the brackets of
    19 and 35: the caller budget charge is at most 19 (both limits pass); the pool budget charge is at least 20 and
    at most 35 (19 refuses, 35 passes). The stream reached the caller's first text and the recorder's message_start
    usage (input 15, output 5, total 20) is the likely pool charge, but the brackets do not pin it exactly. The
    full reply (36) was not charged on either budget. `transformed` puts the same stream_options transformation as
    the client-facing relay on the hidden pool entry (the D6 variant); it did not change any status."""
    rec = Recorder(hold=True)
    other = 1_000_000
    with serve(rec.handler, host="0.0.0.0") as url:
        cfg, env = _pool(
            tmp_path,
            url,
            pool_budget=limit if kind == "pool" else other,
            caller_budget=limit if kind == "caller" else other,
        )
        if transformed:
            relay = next(m for m in cfg["llm"]["models"] if m["name"] == MODEL)
            hidden = next(m for m in cfg["llm"]["models"] if m["name"] == f"pool/{MODEL}")
            hidden["transformation"] = relay["transformation"]
        with _running(tmp_path, cfg, env) as port:
            _stream_then_disconnect(port, OPENCODE_KEY)
            rec.release.set()  # the client has closed and the request has settled: let the tail go
            assert [c["body"].get("stream") for c in rec.seen] == [True], rec.seen
            status, raw = _send(port, "/v1/chat/completions", _chat(), OPENCODE_KEY)
    assert status == expected, (status, raw)
    assert len(rec.seen) == (2 if expected == 200 else 1), [c["body"].get("stream") for c in rec.seen]
