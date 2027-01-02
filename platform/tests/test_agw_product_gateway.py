"""The second agentgateway, for products outside the team (deploy-product-gateway.yml).

What each test pins: every play of the shared deploy follows the group the launcher names; that group cannot be set
from outside; a declaration that would mix the two gateways is refused; the upstream key is read from the team
gateway's path, is not stored again, and its absence is refused by the path it was read from.
"""

import json

import harness_sandbox
import pytest
import yaml
from test_agw_admin_identities import DEPLOY, PHASE1, REPO, _ansible, _task

PRODUCT = yaml.safe_load((REPO / "platform/playbooks/deploy-product-gateway.yml").read_text())
PLAYS = yaml.safe_load(DEPLOY.read_text())
GROUP = "agentgateway_product_svc"
GUARD = next(p for p in PRODUCT if p.get("hosts") == GROUP)
PREFLIGHT = next(p for p in PLAYS if p.get("hosts") == "localhost")
NO_KEY = "Refuse to deploy without the upstream key when the upstream requires one"
DECLARED = {
    "service_name": "agentgateway-product",
    "agw_ui_enabled": False,
    "agw_models": [{"name": "m"}],
    "agw_clients": ["app"],
}


def test_the_launcher_sends_every_play_of_the_deploy_to_the_group_it_checked():
    hosts = [p["hosts"] for p in PLAYS if "hosts" in p and p is not PREFLIGHT]
    assert len(hosts) == 4
    assert set(hosts) == {"{{ agw_hosts | default('agentgateway_svc') }}"}
    checked, deploy = (p["vars"] for p in PRODUCT if "vars" in p)
    assert checked == {"preflight_group": GROUP, "preflight_group_expected": GROUP}
    assert deploy["agw_hosts"] == GROUP


@pytest.mark.parametrize(
    ("group", "extra", "said"),
    [
        ("agentgateway_svc", {}, None),
        ("other_svc", {}, "agentgateway_svc is not a populated inventory group"),
        ("other_svc", {"agw_hosts": "other_svc"}, "never as an extra var"),
    ],
)
def test_the_deploys_own_group_guard(tmp_path, group, extra, said):
    (tmp_path / "inv.yml").write_text(yaml.safe_dump({"all": {"children": {group: {"hosts": {"gw": {}}}}}}))
    tasks = [t for t in PREFLIGHT["tasks"] if "ansible.builtin.include_tasks" not in t]
    (tmp_path / "play.yml").write_text(yaml.safe_dump([{**PREFLIGHT, "tasks": tasks}]))
    cmd = ["ansible-playbook", "-i", str(tmp_path / "inv.yml"), str(tmp_path / "play.yml"), "-e", json.dumps(extra)]
    r = harness_sandbox.run(cmd, tmp_path, cwd=REPO, env=harness_sandbox.env_for(tmp_path))
    out = " ".join((r.stdout + r.stderr).split())
    assert (r.returncode == 0) is (said is None), out
    assert said is None or said in out


def test_a_product_only_declaration_passes(tmp_path):
    r = _ansible(tmp_path, DECLARED, GUARD["tasks"])
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "mixed",
    [
        {"service_name": "agentgateway"},
        {"agw_ui_enabled": None},  # left out: it defaults to on
        {"agw_mcp_enabled": True},
        {"agw_skynet_route_enabled": True},
        {"agw_decision_route_enabled": True},
        {"agw_unified_provider_enabled": True},
        {"agw_admin_identities_enabled": True},
        {"agw_group_members": [{"username": "a", "group": "g"}]},
        {"agw_personal_sso": {"enabled": False}},
        {"legacy_shared_expires": "2099-01-01"},
        {"agw_models": [{"name": "m"}, {"name": "x", "provider": "openrouter"}]},
    ],
    ids=lambda m: next(iter(m)),
)
def test_a_declaration_that_mixes_the_two_gateways_is_refused(tmp_path, mixed):
    host_vars = {k: v for k, v in {**DECLARED, **mixed}.items() if v is not None}
    r = _ansible(tmp_path, host_vars, GUARD["tasks"])
    assert r.returncode != 0
    assert "Nothing was changed" in " ".join(r.stdout.split())


@pytest.mark.parametrize("shared", [False, True])
def test_a_shared_upstream_key_is_read_from_the_other_path_and_not_stored_again(tmp_path, shared):
    out = tmp_path / "value.json"
    expr = (
        "{{ {'stored': _secret_definitions | map(attribute='name') | list, 'required': _required_existing_secrets, "
        "'read': _shared_reads} | to_json }}"
    )
    host_vars = {**DECLARED, **({"agw_upstream_key_service": "agentgateway"} if shared else {})}
    play_vars = {"_shared_reads": PHASE1["vars"]["_shared_reads"]}
    r = _ansible(tmp_path, host_vars, [{"ansible.builtin.copy": {"content": expr, "dest": str(out)}}], play_vars)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(out.read_text())
    assert ("vllm_api_key" in got["stored"]) is not shared
    assert got["required"] == ([] if shared else ["vllm_api_key"])
    assert got["read"] == ([{"from_service": "agentgateway", "read_keys": ["vllm_api_key"]}] if shared else [])
    assert "client_app" in got["stored"] and "agw_db_password" in got["stored"]


@pytest.mark.parametrize("key", ["synthetic-upstream-key", ""])
def test_an_empty_shared_upstream_key_is_refused_by_its_path(tmp_path, key):
    host_vars = {**DECLARED, "agw_upstream_key_service": "agentgateway"}
    facts = {"_resolved": {"client_app": "k"}, "_shared": {"vllm_api_key": key}}
    r = _ansible(tmp_path, host_vars, [_task(PHASE1, NO_KEY)], facts)
    assert (r.returncode == 0) is bool(key), r.stdout + r.stderr
    assert key or "secret/services/agentgateway:vllm_api_key is empty" in " ".join(r.stdout.split())
