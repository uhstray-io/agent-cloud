"""Group-member gateway identities (AC-1666): one personal gateway key per member of an Authentik group.

Inventory `agw_group_members` (one mapping per member: username, group, optional agw_identity and key) gives
each member a personal gateway identity: `agw_identity` if set, else the username, as for a platform_admins
entry. Members merge into `agw_identities` after the admin names. The group sets the budget tier, and a
malformed entry is refused by the same deploy and manage assertions that refuse a bad admin list. An empty or
absent list changes nothing. The real vars file, the real guard tasks and the real manage play run through
the helpers of the admin-identity and model-pool test modules, so nothing is written outside the test directory.

What is pinned: members follow the admins in agw_identities and get client_<name> declared; an empty and an
absent list give identical values; each refusal in vars/secret-declarations/agentgateway.yml names the entry
(its key, else its position in the raw list) and the offending name or group, and the real deploy and manage
tasks refuse it; the budget tier of a member and a tier placed on a member's policy are checked; the image
union takes members only when agw_image_members is true; and a member's allowed_models is checked by the
existing undeclared-model guard.
"""

import json
from pathlib import Path

import pytest
from test_agw_admin_identities import MANAGE_PLAY, PHASE1, PROBLEMS_TASK, _ansible, _task, admin
from test_agw_image_route import IMG, SECRETS, URL, VLLM, _allowed
from test_agw_mcp_render import SCHEMA_FILE, SCHEMA_TEXT, TARGETS
from test_agw_model_pool import BASE, _keys, _play, _render

WRONG_TYPE = (
    "agw_group_members must be a list of entries (a YAML sequence), not a string, a mapping or a number"
)
GROUPS = "platform-business, platform-developers, platform-user"
MEMBER_PREFIX = "platform_admins or agw_group_members cannot be turned into gateway identities: "
CHARSET = "is outside ^[a-z0-9][a-z0-9-]*$; set agw_identity to a name that matches"


def _value(tmp: Path, expr: str, **hv):
    out = tmp / "value.json"
    task = {"ansible.builtin.copy": {"content": "{{ " + expr + " | to_json }}", "dest": str(out)}}
    r = _play(tmp, {**BASE, **hv}, [task])
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


ALL = (
    "{'ids': agw_identities, 'defs': _client_defs | map(attribute='name') | list, "
    "'problems': _agw_identity_problems, 'tier': _agw_tier_problems, 'image': _agw_image_identities, "
    "'undeclared': _agw_allowed_models_undeclared}"
)

BOB = {"username": "bob", "group": "platform-user"}
CAROL = {"username": "carol", "group": "platform-developers"}


# ── Derivation ────────────────────────────────────────────────────────────────


def test_members_follow_admins_in_agw_identities_and_get_client_defs(tmp_path):
    got = _value(tmp_path, ALL, agw_group_members=[BOB, CAROL])
    assert got["ids"] == ["opencode", "kimi-pool", "alice", "bob", "carol"]
    assert got["defs"][-2:] == ["client_bob", "client_carol"]
    assert got["problems"] == [] and got["tier"] == [] and got["image"] == []


def test_member_agw_identity_overrides_the_username(tmp_path):
    member = {"username": "bob.smith", "group": "platform-user", "agw_identity": "bob"}
    got = _value(tmp_path, ALL, agw_group_members=[member])
    assert got["ids"][-1] == "bob"
    assert got["problems"] == []


@pytest.mark.parametrize("empty", [[], "absent"])
def test_empty_or_absent_members_leave_every_value_unchanged(tmp_path, empty):
    hv = {} if empty == "absent" else {"agw_group_members": []}
    got = _value(tmp_path, ALL, agw_image_members=False, **hv)
    assert got["ids"] == ["opencode", "kimi-pool", "alice"]
    assert got["defs"][-1] == "client_alice"
    assert got["problems"] == [] and got["tier"] == [] and got["image"] == [] and got["undeclared"] == []


# ── Values read with no assert in front never throw ───────────────────────────


@pytest.mark.parametrize(
    "members", ["bob", {"username": "bob", "group": "platform-user"}, 5, ["oops"], None]
)
def test_malformed_member_lists_evaluate_without_error(tmp_path, members):
    # Five playbooks read agw_identities with no assert first, so these must render a value, never throw.
    got = _value(tmp_path, ALL, agw_group_members=members, agw_tier_tokens_per_hour={"admin": 5000, "business": 1000})
    assert got["ids"] == ["opencode", "kimi-pool", "alice"]
    assert got["image"] == []


def test_a_non_list_members_value_is_refused_by_the_one_sentence(tmp_path):
    for members in ("bob", {"username": "bob"}, 5):
        got = _value(tmp_path, ALL, agw_group_members=members)
        assert got["problems"] == [WRONG_TYPE], members


# ── Refusals: one parametrized case each, exact sentence (entry label and offending name) ──


REFUSALS = [
    pytest.param(
        [{"username": "bob", "group": "platform-user"}, {"username": "x"}],
        ["agw_group_members entry #2: group \"\" is not one of " + GROUPS],
        id="group-missing",
    ),
    pytest.param(
        [{"username": "bob", "group": ["platform-user"]}],
        ["agw_group_members entry #1: group \"['platform-user']\" is not one of " + GROUPS],
        id="group-not-a-string",
    ),
    pytest.param(
        [{"username": "bob", "group": "platform-ops"}],
        ["agw_group_members entry #1: group \"platform-ops\" is not one of " + GROUPS],
        id="group-unknown",
    ),
    pytest.param(
        [{"username": "", "group": "platform-user"}],
        ["agw_group_members entry #1: username is missing or empty"],
        id="username-empty",
    ),
    pytest.param(
        [{"group": "platform-user"}],
        ["agw_group_members entry #1: username is missing or empty"],
        id="username-missing",
    ),
    pytest.param(
        [{"key": "bobk", "username": "Bob_1", "group": "platform-user"}],
        ["agw_group_members entry bobk: the gateway identity \"Bob_1\" " + CHARSET],
        id="name-outside-charset",
    ),
    pytest.param(
        [{"username": "mcp-self", "group": "platform-user"}],
        ["agw_group_members entry #1: the gateway identity \"mcp-self\" "
         "is reserved for an internal identity; set agw_identity"],
        id="reserved-mcp-self",
    ),
    pytest.param(
        [{"username": "legacy-shared", "group": "platform-user"}],
        ["agw_group_members entry #1: the gateway identity \"legacy-shared\" "
         "is reserved for an internal identity; set agw_identity"],
        id="reserved-legacy-shared",
    ),
    pytest.param(
        [{"username": "bob", "group": "platform-user"}, {"username": "bob", "group": "platform-developers"}],
        [
            "agw_group_members entry #1: the gateway identity \"bob\" is used by more than one agw_group_members entry",
            "agw_group_members entry #2: the gateway identity \"bob\" is used by more than one agw_group_members entry",
        ],
        id="name-used-twice",
    ),
    pytest.param(
        [{"username": "kimi-pool", "group": "platform-user"}],
        ["agw_group_members entry #1: the gateway identity \"kimi-pool\" "
         "is already a shared pool identity (agw_models pool_identity)"],
        id="name-is-a-pool-identity",
    ),
    pytest.param(
        [{"username": "opencode", "group": "platform-user"}],
        ["agw_group_members entry #1: the gateway identity \"opencode\" is already an agw_clients entry"],
        id="name-is-an-agw_clients-entry",
    ),
    pytest.param(
        [{"username": "alice", "group": "platform-user"}],
        ["agw_group_members entry #1: the gateway identity \"alice\" is already derived from a platform_admins entry"],
        id="name-is-an-admin-identity",
    ),
    pytest.param(
        [{"username": "bob", "group": "platform-user", "agw_identity": "alice"}],
        ["agw_group_members entry #1: the gateway identity \"alice\" is already derived from a platform_admins entry"],
        id="override-name-is-an-admin-identity",
    ),
    pytest.param(
        [{"username": "bob", "group": "platform-user"}, "oops", {"username": "x", "group": "nope"}],
        [
            "agw_group_members entry #2: the entry is not a mapping; it needs username and group",
            "agw_group_members entry #3: group \"nope\" is not one of " + GROUPS,
        ],
        id="non-mapping-entry-numbers-from-the-raw-list",
    ),
]


@pytest.mark.parametrize("members,expected", REFUSALS)
def test_member_refusal_names_the_entry_and_the_offending_value(tmp_path, members, expected):
    got = _value(tmp_path, ALL, agw_group_members=members)
    assert got["problems"] == expected


def test_member_refusal_stops_the_real_deploy_task(tmp_path):
    hv = {"agw_clients": ["opencode"], "platform_admins": [admin("alice", "alice")],
          "agw_group_members": [{"username": "alice", "group": "platform-user"}]}
    r = _ansible(tmp_path, hv, [_task(PHASE1, PROBLEMS_TASK)])
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert MEMBER_PREFIX in out
    assert "agw_group_members entry #1" in out and "already derived from a platform_admins entry" in out


def test_member_refusal_stops_the_real_manage_task(tmp_path):
    hv = {"agw_clients": ["opencode"], "platform_admins": [admin("alice", "alice")],
          "agw_group_members": [{"username": "alice", "group": "platform-user"}]}
    r = _ansible(tmp_path, hv, [_task(MANAGE_PLAY, PROBLEMS_TASK)])
    out = r.stdout + r.stderr
    assert r.returncode != 0
    assert MEMBER_PREFIX in out
    assert "agw_group_members entry #1" in out and "already derived from a platform_admins entry" in out


# ── Budget tiers ──────────────────────────────────────────────────────────────

TIERS = {"admin": 5000, "business": 1000}


def test_member_tier_with_no_figure_is_refused_by_position_and_group(tmp_path):
    hv = {"agw_tier_tokens_per_hour": TIERS, "agw_group_members": [BOB, CAROL]}
    got = _value(tmp_path, ALL, **hv)
    assert got["tier"] == [
        'agw_group_members entry #2: its tier "developer" (group "platform-developers") '
        'has no figure in agw_tier_tokens_per_hour'
    ]


def test_member_tier_with_figures_for_every_group_is_accepted(tmp_path):
    hv = {"agw_tier_tokens_per_hour": {**TIERS, "developer": 2000}, "agw_group_members": [BOB, CAROL]}
    assert _value(tmp_path, ALL, **hv)["tier"] == []


def test_a_tier_set_on_a_member_policy_is_refused(tmp_path):
    hv = {"agw_tier_tokens_per_hour": TIERS, "agw_group_members": [BOB],
          "agw_client_policies": {"kimi-pool": {"tokens_per_hour": 3000000}, "bob": {"tier": "business"}}}
    assert _value(tmp_path, ALL, **hv)["tier"] == [
        'agw_group_members entry #1: agw_client_policies.bob.tier is set on a group member, whose tier comes from its '
        'group ("platform-user"); use tokens_per_hour to override it'
    ]


def test_tokens_per_hour_on_a_member_policy_is_allowed(tmp_path):
    hv = {"agw_tier_tokens_per_hour": TIERS, "agw_group_members": [BOB],
          "agw_client_policies": {"kimi-pool": {"tokens_per_hour": 3000000}, "bob": {"tokens_per_hour": 5000}}}
    assert _value(tmp_path, ALL, **hv)["tier"] == []


# ── Image union ───────────────────────────────────────────────────────────────


def test_image_members_join_the_image_union_only_when_switched_on(tmp_path):
    members = [BOB, CAROL]
    assert _value(tmp_path, ALL, agw_group_members=members, agw_image_members=True)["image"] == ["bob", "carol"]
    assert _value(tmp_path, ALL, agw_group_members=members, agw_image_members=False)["image"] == []
    assert _value(tmp_path, ALL, agw_group_members=members)["image"] == []


def test_the_image_refusal_names_the_members_switch(tmp_path):
    img = [{"name": "z-image-turbo", "provider": "image"}]
    got = _value(tmp_path, "{'p': _agw_image_problems}", agw_models=BASE["agw_models"] + img,
                 agw_image_base_url="http://img.invalid:9000")
    assert len(got["p"]) == 1
    assert got["p"][0].startswith("no identity may call the image models: ")
    assert got["p"][0].endswith("and/or set agw_image_members to true (group members)")


# ── Allowed models ────────────────────────────────────────────────────────────


def test_a_member_policy_naming_an_undeclared_model_is_in_the_undeclared_guard(tmp_path):
    hv = {"agw_group_members": [BOB],
          "agw_client_policies": {"kimi-pool": {"tokens_per_hour": 3000000},
                                  "bob": {"allowed_models": ["m", "not-declared"]}}}
    assert _value(tmp_path, ALL, **hv)["undeclared"] == [
        'agw_client_policies.bob.allowed_models names "not-declared", which agw_models does not declare'
    ]


# ── Render ──

RENDER_TIERS = {"admin": 111, "developer": 222, "business": 333}
MEMBER_SECRETS = {**SECRETS, "client_bob": "bob-key-4444", "client_carol": "carol-key-5555"}
MEMBER_POLICIES = {"kimi-pool": {"tokens_per_hour": 3000000}}


def _budget(cfg: dict, name: str) -> int:
    return _keys(cfg)[name]["budgets"][0]["limit"]["amount"]


def _text(tmp: Path, **hv) -> tuple[str, str]:
    tmp.mkdir(parents=True, exist_ok=True)
    _render(tmp, **hv)
    return (tmp / "config.yaml").read_text(), (tmp / "env").read_text()


def test_each_member_budget_is_the_figure_of_its_group_tier(tmp_path):
    cfg, _ = _render(tmp_path, agw_group_members=[BOB, CAROL], agw_tier_tokens_per_hour=RENDER_TIERS,
                     agw_client_policies=MEMBER_POLICIES, secrets=MEMBER_SECRETS)
    assert _budget(cfg, "bob") == 333
    assert _budget(cfg, "carol") == 222
    assert _budget(cfg, "alice") == 111


def test_a_members_own_tokens_per_hour_overrides_its_tier_figure(tmp_path):
    policies = {**MEMBER_POLICIES, "bob": {"tokens_per_hour": 444}}
    cfg, _ = _render(tmp_path, agw_group_members=[BOB, CAROL], agw_tier_tokens_per_hour=RENDER_TIERS,
                     agw_client_policies=policies, secrets=MEMBER_SECRETS)
    assert _budget(cfg, "bob") == 444
    assert _budget(cfg, "carol") == 222


def test_a_member_keeps_an_image_model_only_when_agw_image_members_is_true(tmp_path):
    policies = {**MEMBER_POLICIES, "bob": {"allowed_models": [VLLM["name"], IMG["name"]]}}
    common = dict(agw_group_members=[BOB], agw_models=[VLLM, IMG], agw_image_base_url=URL,
                  agw_client_policies=policies, secrets=MEMBER_SECRETS)
    for name in ("on", "off", "absent"):
        (tmp_path / name).mkdir()
    on, _ = _render(tmp_path / "on", agw_image_members=True, **common)
    off, _ = _render(tmp_path / "off", agw_image_members=False, **common)
    absent, _ = _render(tmp_path / "absent", **common)
    assert sorted(_allowed(on, "bob")) == sorted([VLLM["name"], IMG["name"]])
    assert _allowed(off, "bob") == [VLLM["name"]]
    assert _allowed(absent, "bob") == [VLLM["name"]]


def test_mcp_admits_the_admin_and_never_a_group_member(tmp_path):
    secrets = {**MEMBER_SECRETS, "client_mcp-self": "mcp-self-key-6666"}
    cfg, _ = _render(tmp_path, agw_group_members=[BOB, CAROL], secrets=secrets,
                     agw_client_policies=MEMBER_POLICIES, agw_mcp_enabled=True,
                     agw_mcp_openapi_targets=TARGETS, _agw_mcp_schemas={SCHEMA_FILE: SCHEMA_TEXT})
    mcp = [k["metadata"]["name"] for k in cfg["mcp"]["policies"]["apiKey"]["keys"]]
    assert mcp == ["alice"]
    assert "bob" not in mcp and "carol" not in mcp


def test_an_empty_member_list_renders_the_same_bytes_as_an_absent_one(tmp_path):
    assert _text(tmp_path / "absent") == _text(tmp_path / "empty", agw_group_members=[])


def test_an_empty_member_list_renders_the_same_bytes_with_an_image_model(tmp_path):
    image = dict(agw_models=[VLLM, IMG], agw_image_base_url=URL, agw_image_admins=True, secrets=SECRETS)
    absent = _text(tmp_path / "absent", **image)
    empty = _text(tmp_path / "empty", agw_group_members=[], **image)
    assert absent == empty
    assert "z-image-turbo" in absent[0]
