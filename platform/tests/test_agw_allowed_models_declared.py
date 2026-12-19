"""An identity's allowed_models may name only models that agw_models declares (plan R1, AC-1662).
The verify used to drop an undeclared name silently while the render still wrote it into config.yaml,
so the deploy now refuses it before anything is rendered. Each guard below is the rule the deploy relies on."""

import json
from pathlib import Path

from test_agw_admin_identities import PHASE1, _ansible, _task
from test_agw_anthropic import GLOB_TASK, PLACE_TASK
from test_agw_model_pool import BASE, _play

TASK = "Refuse an allowed model that agw_models does not declare"
# Names only, visibly fake: BASE declares "m" and "vendor/kimi".
DECLARED = {"ws": {"allowed_models": ["m", "vendor/kimi"]}}


def _undeclared(tmp: Path, host_vars: dict) -> list[str]:
    out = tmp / "undeclared.json"
    r = _play(
        tmp,
        host_vars,
        [{"ansible.builtin.copy": {"content": "{{ _agw_allowed_models_undeclared | to_json }}", "dest": str(out)}}],
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(out.read_text())


def _with(**policies) -> dict:
    return {**BASE, "agw_client_policies": policies}


def test_every_name_declared_in_agw_models_is_accepted(tmp_path):
    assert _undeclared(tmp_path, _with(**DECLARED)) == []


def test_one_undeclared_name_gives_exactly_one_sentence_naming_identity_and_model(tmp_path):
    got = _undeclared(tmp_path, _with(ws={"allowed_models": ["m", "gone-model"]}))
    assert got == ['agw_client_policies.ws.allowed_models names "gone-model", which agw_models does not declare']


def test_a_pool_prefixed_name_is_refused_like_any_undeclared_name(tmp_path):
    got = _undeclared(tmp_path, _with(ws={"allowed_models": ["pool/vendor/kimi"]}))
    assert len(got) == 1 and '"pool/vendor/kimi"' in got[0]


def test_legacy_shared_and_mcp_self_keys_are_checked_too(tmp_path):
    got = _undeclared(
        tmp_path,
        _with(**{"legacy-shared": {"allowed_models": ["nope-1"]}, "mcp-self": {"allowed_models": ["nope-2"]}}),
    )
    assert sorted(got) == [
        'agw_client_policies.legacy-shared.allowed_models names "nope-1", which agw_models does not declare',
        'agw_client_policies.mcp-self.allowed_models names "nope-2", which agw_models does not declare',
    ]


def test_no_client_policies_gives_an_empty_list(tmp_path):
    host_vars = {k: v for k, v in BASE.items() if k != "agw_client_policies"}
    assert _undeclared(tmp_path, host_vars) == []


def test_a_string_allowed_models_is_left_to_the_glob_guard(tmp_path):
    assert _undeclared(tmp_path, _with(ws={"allowed_models": "*"})) == []


def test_the_task_refuses_an_undeclared_name_and_passes_a_declared_one(tmp_path):
    bad = _ansible(tmp_path, _with(ws={"allowed_models": ["gone-model"]}), [_task(PHASE1, TASK)])
    assert bad.returncode != 0 and "does not declare" in bad.stdout and "gone-model" in bad.stdout
    good = _ansible(tmp_path, _with(**DECLARED), [_task(PHASE1, TASK)])
    assert good.returncode == 0, good.stdout + good.stderr


def test_the_task_sits_in_phase_one_after_the_glob_guard_and_before_placement_with_no_when():
    names = [t.get("name") for t in PHASE1["tasks"]]
    assert names.index(GLOB_TASK) < names.index(TASK) < names.index(PLACE_TASK)
    assert "when" not in _task(PHASE1, TASK)
