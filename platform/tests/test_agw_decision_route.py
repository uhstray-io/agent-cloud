"""The decision route on the agentgateway (U5): `/v1/decide` and `/v1/decide/info` reach the decision server.

With `agw_decision_route_enabled`, config.yaml's top-level `routes:` gains a `decision` route on the default gateway,
admitted only to `agw_decision_route_identities` by its own strict key policy, with backendAuth swapping the caller's
key for the decision server's own (`decision_api_key`, an `existing` secret, written to .env only while the route is
on). Off (the default), the render is byte-for-byte what it was. The real vars file, refusal, render-check and verify
tasks of deploy-agentgateway.yml and the real templates run on localhost through harness_sandbox; the live test runs
the pinned image when it is present.
"""

import json
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from fake_http import serve
from test_agw_admin_identities import DEPLOY, PHASE1, PHASE3, REPO, SECRETS, _ansible, _task
from test_agw_skynet_route import ENV_TEMPLATE, Backend, _call, _strict_key_hash, _template, live
from test_agw_stream_usage import IMAGE, _free_port

KEY = "decision-synthetic-key-4c1a"
STORE = {**SECRETS, "decision_api_key": KEY}
BACKEND = "host.containers.internal:18557"
ROUTE_HV = {
    "agw_clients": ["alice", "bob"],
    "agw_decision_route_enabled": True,
    "agw_decision_backend": BACKEND,
    "agw_decision_route_identities": ["alice"],
}
CATALOG_HV = {
    **ROUTE_HV,
    "agw_models": [{"name": "m"}],
    "agw_client_policies": {"alice": {"allowed_models": ["m"]}, "bob": {"allowed_models": ["m"]}},
}
GUARD = "Refuse a malformed decision route declaration"
TRANSPORT = "Refuse a cleartext decision route backend outside the private network"
READ_TASK = "Read the identity names and key-entry count the render wrote"
CHECKS = [
    READ_TASK,
    "Require the rendered decision route to match agw_decision_route_enabled",
    "Require the rendered decision route to carry its own strict key policy",
    "Require the decision route's key policy to enrol exactly the declared route identities",
]
PICK = "Decision probes: pick the admitted identity, an identity outside the route and the request body"
OPT_IN = "Decision probes: one real decision (agw_verify_decision)"
KEEP = "Decision probes: keep the real decision's status and shape checks"
SHAPE = "Require one real decision to answer 200 with a choice among the options and two probabilities"
DENIED = "An identity outside the decision route is refused (401, never reaches the decision server)"
KEY_PROBE = "The decision server accepts the gateway's decision key (a body it refuses before any decision)"
KEY_ASSERT = "Require the decision server to accept the gateway's decision key"
VERIFY_TASKS = [
    PICK,
    "A keyless decision request is refused at the gateway (401, never reaches the decision server)",
    "Require the keyless decision refusal",
    "An admitted identity reaches the decision server's info endpoint",
    "Require the decision info endpoint to answer the admitted identity",
    KEY_PROBE,
    KEY_ASSERT,
    DENIED,
    "Require the gateway to refuse the decision route to an identity it does not admit",
    OPT_IN,
    KEEP,
    SHAPE,
]
BODY = {"kind": "choice", "state": "a gateway check", "question": "which way?", "options": ["left", "right"]}


def render_text(tmp: Path, **hv) -> str:
    hv.setdefault("secrets", STORE)
    return _template(tmp, ENV_TEMPLATE.with_name("config.yaml.j2"), "config.yaml", **hv)


def render(tmp: Path, **hv) -> dict:
    return yaml.safe_load(render_text(tmp, **hv))


def env_text(tmp: Path, **hv) -> str:
    hv.setdefault("secrets", STORE)
    return _template(tmp, ENV_TEMPLATE, ".env", **hv)


def _value(tmp: Path, expr: str, **hv):
    out = tmp / "value.json"
    task = {"ansible.builtin.copy": {"content": "{{ " + expr + " | to_json }}", "dest": str(out)}}
    r = _ansible(tmp, {"agw_clients": ["alice", "bob"], **hv}, [task])
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def problems(tmp: Path, **hv) -> list:
    return _value(tmp, "_agw_decision_problems", **hv)


def _decision(cfg: dict) -> dict:
    (route,) = [r for r in cfg["routes"] if r["name"] == "decision"]
    return route


# -- Off by default: the render is what it was ---------------------------------------------------------


@pytest.mark.parametrize("flag", [None, False])
def test_off_renders_byte_for_byte_the_same_config_and_env(tmp_path, flag):
    declared = {k: v for k, v in ROUTE_HV.items() if k != "agw_decision_route_enabled"}
    if flag is not None:
        declared["agw_decision_route_enabled"] = flag
    bare = {"agw_clients": ROUTE_HV["agw_clients"]}
    assert render_text(tmp_path, **declared) == render_text(tmp_path, **bare)
    assert env_text(tmp_path, **declared) == env_text(tmp_path, **bare)
    text = render_text(tmp_path, **declared)
    assert "routes" not in yaml.safe_load(text) and "DECISION_API_KEY" not in text
    assert "DECISION_API_KEY" not in env_text(tmp_path, **declared)


# -- The route itself -----------------------------------------------------------------------------------


def test_on_renders_the_decision_route_with_its_own_strict_key_policy(tmp_path):
    route = _decision(render(tmp_path, **ROUTE_HV))
    assert route["gateways"] == ["default"]
    assert route["matches"] == [{"path": {"pathPrefix": "/v1/decide"}}]
    assert route["backends"] == [{"host": BACKEND}]
    policy = route["policies"]["apiKey"]
    assert policy["mode"] == "strict"
    assert policy["location"] == {"header": {"name": "authorization", "prefix": "Bearer "}}
    # Not an LLM surface: no budget, no model list.
    assert policy["keys"] == [{"keyHash": _strict_key_hash("alice"), "metadata": {"name": "alice"}}]
    assert set(route) == {"name", "gateways", "matches", "policies", "backends"}  # no path rewrite


def test_the_key_policy_names_exactly_the_declared_identities(tmp_path):
    route = _decision(render(tmp_path, **{**ROUTE_HV, "agw_decision_route_identities": ["bob", "alice"]}))
    assert [k["metadata"]["name"] for k in route["policies"]["apiKey"]["keys"]] == ["bob", "alice"]


def test_the_elephant_catalog_entry_is_deny_only_and_visible_to_route_identities(tmp_path):
    cfg = render(tmp_path, **CATALOG_HV)
    alice, bob = cfg["llm"]["policies"]["apiKey"]["keys"]
    (model,) = [m for m in cfg["llm"]["models"] if m["name"] == "elephant-1"]
    assert alice["allowedModels"] == ["m", "elephant-1"]
    assert bob["allowedModels"] == ["m"]
    assert model["provider"]["custom"]["formats"] == [{"type": "completions"}, {"type": "responses"}]
    assert model["params"]["baseUrl"] == "http://elephant.invalid:1/v1"
    assert model["authorization"]["rules"] == [{"require": 'request.method == "GET" && request.path == "/v1/models"'}]


def test_the_elephant_catalog_is_absent_and_does_not_change_llm_allow_lists_when_route_is_off(tmp_path):
    hv = {**CATALOG_HV, "agw_decision_route_enabled": False}
    cfg = render(tmp_path, **hv)
    assert all(m["name"] != "elephant-1" for m in cfg["llm"]["models"])
    assert [key["allowedModels"] for key in cfg["llm"]["policies"]["apiKey"]["keys"]] == [["m"], ["m"]]


def test_the_elephant_name_is_reserved_from_regular_model_inventory(tmp_path):
    assert problems(tmp_path, **{**ROUTE_HV, "agw_decision_route_enabled": False,
                                 "agw_models": [{"name": "elephant-1"}]}) == [
        'agw_models reserves "elephant-1" for the decision server catalog, remove that model entry'
    ]


def test_backend_auth_is_the_env_reference_and_the_value_is_only_in_env(tmp_path):
    assert _decision(render(tmp_path, **ROUTE_HV))["policies"]["backendAuth"] == {"key": "$DECISION_API_KEY"}
    assert KEY not in render_text(tmp_path, **ROUTE_HV)
    assert f"\nDECISION_API_KEY={KEY}\n" in env_text(tmp_path, **ROUTE_HV)


def test_with_skynet_on_too_there_is_one_routes_key_holding_both(tmp_path):
    hv = {
        **ROUTE_HV,
        "agw_clients": ["alice", "bob", "skynet"],
        "agw_skynet_route_enabled": True,
        "agw_skynet_backend": "host.containers.internal:18556",
        "agw_skynet_route_identities": ["skynet"],
    }
    text = render_text(tmp_path, **{**hv, "secrets": {**STORE, "api_token": "t"}})
    assert text.count("\nroutes:\n") == 1
    assert [r["name"] for r in yaml.safe_load(text)["routes"]] == ["skynet", "decision"]


# -- The secret ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("on", [True, False])
def test_the_decision_key_is_an_existing_secret_required_only_while_the_route_is_on(tmp_path, on):
    hv = {**ROUTE_HV, "agw_decision_route_enabled": on}
    defs = [d for d in _value(tmp_path, "_secret_definitions", **hv) if d["name"] == "decision_api_key"]
    required = _value(tmp_path, "_required_existing_secrets", **hv)
    assert defs == ([{"name": "decision_api_key", "type": "existing"}] if on else [])
    assert ("decision_api_key" in required) is on


# -- Refusals, before anything is rendered ---------------------------------------------------------------


def test_a_complete_declaration_has_no_problem(tmp_path):
    assert problems(tmp_path, **ROUTE_HV) == []


def test_a_bad_declaration_is_not_read_while_the_route_is_off(tmp_path):
    bad = {"agw_decision_backend": "", "agw_decision_route_identities": ["ghost"]}
    assert problems(tmp_path, agw_decision_route_enabled=False, **bad) == []


@pytest.mark.parametrize(
    "bad, needle",
    [
        ({"agw_decision_backend": ""}, "host:port"),
        ({"agw_decision_backend": "http://host:8000"}, "host:port"),
        ({"agw_decision_backend": "host"}, "host:port"),
        ({"agw_decision_route_identities": []}, "at least one identity"),
        ({"agw_decision_route_identities": "alice"}, "must be a list"),
        ({"agw_decision_route_identities": ["ghost"]}, '"ghost", which is not a declared gateway identity'),
        ({"agw_decision_route_identities": ["mcp-self"]}, '"mcp-self", an internal identity'),
        ({"agw_decision_route_identities": ["legacy-shared"]}, '"legacy-shared", an internal identity'),
        ({"agw_decision_route_identities": ["alice", "alice"]}, "more than once"),
    ],
)
def test_each_bad_declaration_is_refused_in_one_sentence(tmp_path, bad, needle):
    got = problems(tmp_path, **{**ROUTE_HV, **bad})
    assert len(got) == 1 and needle in got[0], got


def test_an_unset_backend_and_identities_are_two_problems(tmp_path):
    assert len(problems(tmp_path, agw_decision_route_enabled=True)) == 2


def test_the_guard_and_transport_check_run_before_anything_is_rendered():
    names = [t.get("name") for t in PHASE1["tasks"]]
    for name in (GUARD, TRANSPORT):
        assert names.index(name) < names.index("Manage secrets and render env + config")
        assert names.index(name) < names.index("Place the monorepo + ensure podman/compose")
    task = _task(PHASE1, TRANSPORT)
    assert task["ansible.builtin.include_tasks"] == "tasks/assert-bao-transport.yml"
    assert task["vars"]["_assert_bao_url"] == "http://{{ agw_decision_backend }}"
    assert task["when"] == "agw_decision_route_enabled | default(false) | bool"


def test_the_guard_fails_the_play_on_a_bad_declaration(tmp_path):
    r = _ansible(tmp_path, {**ROUTE_HV, "agw_decision_route_identities": ["ghost"]}, [_task(PHASE1, GUARD)])
    assert r.returncode != 0 and "ghost" in r.stdout


@pytest.mark.parametrize(
    "backend, passes",
    [
        ("decide.example.com:8000", False),  # a public name: the key would cross in cleartext
        (".".join(["10", "20", "30", "40"]) + ":8000", True),  # synthetic RFC1918, built so no literal sits here
        ("127.0.0.1:8000", True),
    ],
)
def test_a_cleartext_backend_is_refused_unless_private(tmp_path, backend, passes):
    task = dict(_task(PHASE1, TRANSPORT))
    task["ansible.builtin.include_tasks"] = str(REPO / "platform/playbooks" / task["ansible.builtin.include_tasks"])
    r = _ansible(tmp_path, {**ROUTE_HV, "agw_decision_backend": backend}, [task])
    assert (r.returncode == 0) is passes, r.stdout[-2000:]


# -- The render check ------------------------------------------------------------------------------------


def _check(tmp: Path, text: str, host_vars: dict):
    (tmp / "config.yaml").write_text(text)
    play_vars = {"_deploy_dir": str(tmp), "_legacy_shared_active": False}
    return _ansible(tmp, host_vars, [_task(PHASE1, n) for n in CHECKS], play_vars)


def test_the_render_check_passes_for_the_declared_route(tmp_path):
    r = _check(tmp_path, render_text(tmp_path, **ROUTE_HV), ROUTE_HV)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_render_check_refuses_a_decision_route_with_no_strict_key_policy(tmp_path):
    text = render_text(tmp_path, **ROUTE_HV).replace("      mode: strict", "      mode: loose")
    r = _check(tmp_path, text, ROUTE_HV)
    assert r.returncode != 0 and "no strict apiKey policy" in r.stdout


def test_the_render_check_refuses_a_route_the_flag_does_not_want(tmp_path):
    r = _check(tmp_path, render_text(tmp_path, **ROUTE_HV), {**ROUTE_HV, "agw_decision_route_enabled": False})
    assert r.returncode != 0 and "agw_decision_route_enabled is False" in r.stdout


def test_the_render_check_names_a_missing_route_identity(tmp_path):
    r = _check(
        tmp_path, render_text(tmp_path, **ROUTE_HV), {**ROUTE_HV, "agw_decision_route_identities": ["alice", "bob"]}
    )
    assert r.returncode != 0 and "missing bob" in r.stdout


# -- The deploy verify -----------------------------------------------------------------------------------


def picked(tmp: Path, hv: dict) -> dict:
    out = tmp / "picked.json"
    keep = (
        "{{ {'client': _verify_decision_client | default(''), 'denied': _verify_decision_denied | default(''), "
        "'body': _verify_decision_body | default({})} | to_json }}"
    )
    r = _ansible(tmp, hv, [_task(PHASE3, PICK), {"ansible.builtin.copy": {"content": keep, "dest": str(out)}}])
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def test_the_verify_admits_the_first_route_identity_and_denies_one_outside_the_route(tmp_path):
    assert picked(tmp_path, ROUTE_HV) == {"client": "alice", "denied": "bob", "body": BODY}


def test_no_identity_outside_the_route_leaves_the_denied_probe_unpicked(tmp_path):
    got = picked(tmp_path, {**ROUTE_HV, "agw_decision_route_identities": ["alice", "bob"]})
    assert got["denied"] == ""
    assert "_verify_decision_denied | length > 0" in _task(PHASE3, DENIED)["when"]


def test_the_route_off_leaves_every_decision_task_skipped(tmp_path):
    assert picked(tmp_path, {"agw_clients": ["alice"]}) == {"client": "", "denied": "", "body": {}}
    for name in VERIFY_TASKS:
        when = _task(PHASE3, name)["when"]
        assert when[:2] == ["not ansible_check_mode", "agw_decision_route_enabled | default(false) | bool"], name


def test_the_real_decision_is_opt_in_and_checks_choice_and_probabilities():
    for name in (OPT_IN, KEEP, SHAPE):
        assert "agw_verify_decision | default(false) | bool" in _task(PHASE3, name)["when"], name
    assert re.search(r"agw_verify_decision\s+\(default false\)", DEPLOY.read_text())


@pytest.mark.parametrize(
    "reply, ok",
    [
        ({"choice": "left", "probabilities": [0.6, 0.4]}, (True, True)),
        ({"choice": "up", "probabilities": [0.6, 0.4]}, (False, True)),
        ({"choice": "right", "probabilities": [1]}, (True, False)),
        ({"choice": "right", "probabilities": "0.5,0.5"}, (True, False)),
        ({}, (False, False)),
    ],
)
def test_the_shape_checks_read_choice_and_probabilities(tmp_path, reply, ok):
    out = tmp_path / "shape.json"
    keep = "{{ [_keyed_decide_choice_ok | bool, _keyed_decide_probs_ok | bool] | to_json }}"
    task = {**_task(PHASE3, KEEP), "when": True}
    play_vars = {"_agwp_out": {"status": 200, "json": reply}, "_verify_decision_body": BODY}
    r = _ansible(tmp_path, ROUTE_HV, [task, {"ansible.builtin.copy": {"content": keep, "dest": str(out)}}], play_vars)
    assert r.returncode == 0, r.stdout + r.stderr
    assert tuple(json.loads(out.read_text())) == ok


def test_the_key_probe_posts_a_body_the_server_refuses_before_any_decision():
    task = _task(PHASE3, KEY_PROBE)
    assert task["vars"]["_agwp_path"] == "/v1/decide" and task["vars"]["_agwp_method"] == "POST"
    assert task["vars"]["_agwp_body"]["kind"] != "choice"


@pytest.mark.parametrize(
    "out, passes",
    [
        ({"status": 400, "json": {"error": 'kind is not "choice"'}, "msg": ""}, True),
        ({"status": 401, "json": {"error": "unauthorized"}, "msg": ""}, False),
        ({"status": 400, "json": {"error": "body is not JSON"}, "msg": ""}, False),
    ],
)
def test_the_key_assert_passes_only_on_the_servers_400_for_the_body(tmp_path, out, passes):
    task = {**_task(PHASE3, KEY_ASSERT), "when": True}
    r = _ansible(tmp_path, ROUTE_HV, [task], {"_agwp_out": out, "_verify_decision_client": "opencode"})
    assert (r.returncode == 0) == passes, r.stdout + r.stderr


def test_keys_reach_only_the_no_log_probe_and_no_task_keeps_the_whole_response():
    probe = yaml.safe_load((REPO / "platform/playbooks/tasks/agw-probe.yml").read_text())
    assert all(t.get("no_log") is True for t in probe if "_agwp_key" in json.dumps(t))
    for name in VERIFY_TASKS:
        task = _task(PHASE3, name)
        text = json.dumps(task)
        if "_resolved" in text:
            assert task.get("ansible.builtin.include_tasks") == "tasks/agw-probe.yml", name
            assert set(re.findall(r'"(_agwp_\w+)": "[^"]*_resolved', text)) == {"_agwp_key"}, name
        for value in task.get("ansible.builtin.set_fact", {}).values():
            assert not re.search(r"_agwp_out(?![.\w])", str(value)), name
            assert not re.search(r"_agwp_out\.(json|content)\s*(\}\}|\|\s*to_json)", str(value)), name


# -- On the pinned image ---------------------------------------------------------------------------------


@live
def test_the_pinned_image_admits_only_the_route_identity_and_sends_only_the_decision_key(tmp_path):
    """The real render with the backend pointed at a local stand-in and the llm keys' budgets dropped (they need a
    database this check does not start)."""
    Backend.seen = []
    with serve(Backend, host="0.0.0.0") as backend_url:
        backend = f"host.containers.internal:{urlsplit(backend_url).port}"
        name = f"agw-decision-{_free_port()}"
        try:
            cfg = render(tmp_path, **{**ROUTE_HV, "agw_decision_backend": backend})
            cfg["config"] = {"adminAddr": "127.0.0.1:15000"}
            for entry in cfg["llm"]["policies"]["apiKey"]["keys"]:
                entry.pop("budgets", None)
            (tmp_path / "live.yaml").write_text(yaml.safe_dump(cfg))
            port = _free_port()
            subprocess.run(
                ["podman", "run", "-d", "--rm", "--pull=never", "--name", name, "-p", f"127.0.0.1:{port}:4000",
                 "-e", f"DECISION_API_KEY={KEY}", "-e", "VLLM_API_KEY=vllm-synthetic",
                 "-v", f"{tmp_path / 'live.yaml'}:/config.yaml:ro", IMAGE, "-f", "/config.yaml"],
                check=True,
                capture_output=True,
            )  # fmt: skip
            deadline = time.time() + 30
            while True:
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
                    break
                except urllib.error.HTTPError:
                    break
                except OSError:
                    if time.time() > deadline:
                        raise
                    time.sleep(0.5)
            assert _call(port, "POST", "/v1/decide", None, BODY) == 401
            assert _call(port, "GET", "/v1/decide/info", STORE["client_bob"]) == 401  # enrolled, not on the route
            assert Backend.seen == []
            assert _call(port, "GET", "/v1/decide/info", STORE["client_alice"]) == 200
            assert _call(port, "POST", "/v1/decide", STORE["client_alice"], BODY) == 200
            assert [s["path"] for s in Backend.seen] == ["/v1/decide/info", "/v1/decide"]
            assert {s["auth"] for s in Backend.seen} == {f"Bearer {KEY}"}
            for client, visible in (("alice", True), ("bob", False)):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/models",
                    headers={"Authorization": f"Bearer {STORE[f'client_{client}']}"},
                )
                with urllib.request.urlopen(req, timeout=15) as response:
                    assert response.status == 200
                    models = {model["id"] for model in json.load(response)["data"]}
                assert ("elephant-1" in models) is visible
            for path, body in (
                ("/v1/chat/completions", {"model": "elephant-1", "messages": [{"role": "user", "content": "x"}]}),
                ("/v1/responses", {"model": "elephant-1", "input": "x"}),
            ):
                assert _call(port, "POST", path, STORE["client_alice"], body) == 403
            assert [s["path"] for s in Backend.seen] == ["/v1/decide/info", "/v1/decide"]
        finally:
            subprocess.run(["podman", "rm", "-f", name], capture_output=True)
