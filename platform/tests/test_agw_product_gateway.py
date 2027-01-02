"""The second agentgateway, for products outside the team (deploy-product-gateway.yml).

What each test pins: every play of the shared deploy follows the group the launcher names; a declaration that would
mix the two gateways is refused, and so is one passed as extra vars; the upstream key is read from the team gateway's
path, is not stored again, and its absence is refused by the path it was read from.
"""

import json

import forgeries
import harness_sandbox
import pytest
import yaml
from test_agw_admin_identities import DEPLOY, PHASE1, REPO, _ansible, _task

PRODUCT = yaml.safe_load((REPO / "platform/playbooks/deploy-product-gateway.yml").read_text())
PLAYS = yaml.safe_load(DEPLOY.read_text())
GROUP = "agentgateway_product_svc"
GUARD = next(p for p in PRODUCT if p.get("hosts") == GROUP)
PREFLIGHT = next(p for p in PLAYS if p.get("ansible.builtin.import_playbook") == "preflight-target-group.yml")
NO_KEY = "Refuse to deploy without the upstream key when the upstream requires one"
BORROWED = "Refuse a borrowed upstream key that is optional or also enrolled as the shared client key"
DECLARED = {
    "service_name": "agentgateway-product",
    "agw_ui_enabled": False,
    "agw_models": [{"name": "m"}],
    "agw_clients": ["app"],
}


def test_the_launcher_sends_every_play_of_the_deploy_to_the_group_it_checked():
    target = "{{ _agw_hosts | default('agentgateway_svc') }}"
    assert [p["hosts"] for p in PLAYS if "hosts" in p] == [target] * 4
    assert PREFLIGHT["vars"] == {"preflight_group": target, "preflight_group_expected": target}
    checked, deploy = (p["vars"] for p in PRODUCT if "vars" in p)
    assert checked == {"preflight_group": GROUP, "preflight_group_expected": GROUP}
    assert deploy["_agw_hosts"] == GROUP


@pytest.mark.parametrize("group", [GROUP, "agentgateway_svc"])
def test_the_launchers_group_reaches_the_deploys_own_group_check(tmp_path, group):
    """Two imports deep: with only the team's group declared, the check must still ask for the product's."""
    (tmp_path / "inv.yml").write_text(yaml.safe_dump({"all": {"children": {group: {"hosts": {"gw": {}}}}}}))
    shared = str(REPO / "platform/playbooks/preflight-target-group.yml")
    (tmp_path / "deploy.yml").write_text(yaml.safe_dump([{**PREFLIGHT, "ansible.builtin.import_playbook": shared}]))
    launcher = [{"ansible.builtin.import_playbook": "deploy.yml", "vars": {"_agw_hosts": GROUP}}]
    (tmp_path / "play.yml").write_text(yaml.safe_dump(launcher))
    r = harness_sandbox.run_playbook(tmp_path / "play.yml", tmp_path, inventory=tmp_path / "inv.yml")
    assert (r.returncode == 0) is (group == GROUP), r.stdout + r.stderr
    assert f"{GROUP}' " in r.stdout


def _guard(tmp_path, children, args):
    (tmp_path / "inv.yml").write_text(yaml.safe_dump({"all": {"children": children}}))
    (tmp_path / "play.yml").write_text(yaml.safe_dump([GUARD]))
    return harness_sandbox.run_playbook(tmp_path / "play.yml", tmp_path, *args, inventory=tmp_path / "inv.yml")


def test_a_product_only_declaration_passes(tmp_path):
    r = _ansible(tmp_path, DECLARED, GUARD["tasks"])
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "mixed",
    [
        {"service_name": "agentgateway"},
        {"service_name": "netbox"},
        {"agw_otlp_host": "receiver:4317"},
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


@pytest.mark.parametrize(
    "team", [{"team": {"ansible_host": "127.0.0.1"}}, {"127.0.0.1": {}}], ids=["ansible_host", "inventory-name"]
)
def test_the_team_gateways_address_under_another_name_is_refused(tmp_path, team):
    children = {
        "agentgateway_svc": {"hosts": team},
        GROUP: {"hosts": {"product": {"ansible_host": "127.0.0.1", "ansible_connection": "local", **DECLARED}}},
    }
    r = _guard(tmp_path, children, [])
    assert r.returncode != 0 and "neither the team gateway's host nor its" in " ".join(r.stdout.split())


@pytest.mark.parametrize("forge", forgeries.templated_forgeries("service_name", "agentgateway-product", "agentgateway"))
def test_the_declaration_is_refused_as_an_extra_var(tmp_path, forge):
    children = {GROUP: {"hosts": {"product": {"ansible_connection": "local", **DECLARED}}}}
    r = _guard(tmp_path, children, ["-e", forge(tmp_path)])
    assert r.returncode != 0 and "never by extra vars" in " ".join(r.stdout.split())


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


@pytest.mark.parametrize(
    ("declared", "refused"),
    [
        ({"agw_upstream_key_service": "agentgateway"}, False),
        ({"agw_upstream_key_service": "agentgateway", "agw_upstream_requires_key": False}, True),
        ({"agw_upstream_key_service": "agentgateway", "legacy_shared_expires": "2099-01-01"}, True),
        ({"agw_upstream_key_service": "agentgateway", "legacy_shared_expires": ""}, False),  # no grace period
        ({"agw_upstream_requires_key": False, "legacy_shared_expires": "2099-01-01"}, False),  # its own key
    ],
)
def test_a_borrowed_upstream_key_is_neither_optional_nor_the_shared_client_key(tmp_path, declared, refused):
    play_vars = {"_legacy_expires": PHASE1["vars"]["_legacy_expires"]}
    r = _ansible(tmp_path, {**DECLARED, **declared}, [_task(PHASE1, BORROWED)], play_vars)
    assert (r.returncode != 0) is refused, r.stdout + r.stderr
    assert not refused or "cannot be combined with" in " ".join(r.stdout.split())


@pytest.mark.parametrize("key", ["synthetic-upstream-key", ""])
def test_an_empty_shared_upstream_key_is_refused_by_its_path(tmp_path, key):
    host_vars = {**DECLARED, "agw_upstream_key_service": "agentgateway"}
    facts = {"_resolved": {"client_app": "k"}, "_shared": {"vllm_api_key": key}}
    r = _ansible(tmp_path, host_vars, [_task(PHASE1, NO_KEY)], facts)
    assert (r.returncode == 0) is bool(key), r.stdout + r.stderr
    assert key or "secret/services/agentgateway:vllm_api_key is empty" in " ".join(r.stdout.split())
