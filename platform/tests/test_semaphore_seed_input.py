"""Generic isolated-environment seeding: allowlists, binding checks, lifecycle.

All values are synthetic. The shared lifecycle core is also covered through the
Postiz CLI in test_postiz_seed_input.py; these tests cover what the generic CLI adds.
"""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/semaphore-seed-input.py"
SPEC = importlib.util.spec_from_file_location("semaphore_seed_input", SCRIPT)
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)
import semaphore_seed as core  # noqa: E402  (on sys.path once the CLI is loaded)

# The seed target as seed_target() resolves it for FakeAPI (repository 5, inventory 2).
TARGET = core.Target(301, 9, "Seed OpenBao Key (Dev)", "OpenBao key seed inputs (Dev)",
                     "platform/playbooks/seed-openbao-key.yml", 5, 2)

SECRET = "synthetic-value-never-printed"


def test_catalog_declares_the_openbao_seed_as_isolated():
    decl = cli.declaration("Seed OpenBao Key")
    assert decl["seed_inputs"] == ["BAO_VALUE"]
    assert decl["isolated_environment"] == "OpenBao key seed inputs"
    assert decl["seed_access_check"] in {v["name"] for v in decl["survey_vars"]}
    assert core.resolve_names(decl, "dev") == ("Seed OpenBao Key (Dev)", "OpenBao key seed inputs (Dev)")


def test_a_template_without_isolation_is_refused():
    with pytest.raises(cli.Refusal):
        cli.declaration("Deploy agentgateway")


def test_inputs_are_allowlisted_single_lines(tmp_path):
    good = tmp_path / "v"
    good.write_text(SECRET + "\n")
    assert cli.read_inputs([f"BAO_VALUE={good}"], {"BAO_VALUE"}) == {"BAO_VALUE": SECRET}
    two = tmp_path / "two"
    two.write_text("a\nb\n")
    empty = tmp_path / "empty"
    empty.write_text("")
    for bad in [f"OTHER={good}", f"BAO_VALUE={two}", f"BAO_VALUE={empty}", "BAO_VALUE", f"BAO_VALUE={good}"]:
        pairs = [bad, bad] if bad == f"BAO_VALUE={good}" else [bad]
        with pytest.raises(cli.Refusal):
            cli.read_inputs(pairs, {"BAO_VALUE"})


def test_settings_exclude_the_access_switch_and_require_declared_fields():
    decl = cli.declaration("Seed OpenBao Key")
    assert cli.read_settings(["bao_path=services/x", "bao_key=k"], decl) == {"bao_path": "services/x", "bao_key": "k"}
    for bad in (["bao_path=services/x"], ["bao_path=a", "bao_key=b", "bao_verify_access_only=true"],
                ["bao_path=a", "bao_key=b", "unknown=1"]):
        with pytest.raises(cli.Refusal):
            cli.read_settings(bad, decl)


class FakeAPI:
    """Semaphore with one seed template bound to its isolated environment."""

    def __init__(self, bound_env=9, status="success"):
        self.template = {"id": 301, "name": "Seed OpenBao Key (Dev)",
                         "playbook": "platform/playbooks/seed-openbao-key.yml",
                         "environment_id": bound_env, "environment_ids": [bound_env],
                         "app": "ansible", "arguments": None,
                         "repository_id": 5, "inventory_id": 2}
        self.env = {"id": 9, "project_id": 1, "name": "OpenBao key seed inputs (Dev)", "json": "{}",
                    "env": "{}", "secrets": [{"id": 1, "name": "BAO_ROLE_ID", "type": "env"},
                                             {"id": 2, "name": "BAO_SECRET_ID", "type": "env"}]}
        self.shared = {"id": 2, "project_id": 1, "name": "local-dev"}
        self.repos = [{"id": 4, "name": "agent-cloud", "git_url": "https://github.com/uhstray-io/agent-cloud.git",
                       "git_branch": "main"},
                      {"id": 5, "name": "agent-cloud dev", "git_url": "https://github.com/uhstray-io/agent-cloud.git",
                       "git_branch": "dev"}]
        self.status = status
        self.calls = []
        self.extra_templates = []
        self.active_tasks = []

    def __call__(self, path, body=None):
        self.calls.append((path, copy.deepcopy(body)))
        if path == "/templates":
            return [copy.deepcopy(self.template), {"id": 5, "name": "Deploy Postiz", "environment_id": 2,
                                                   "environment_ids": [2]},
                    *copy.deepcopy(self.extra_templates)]
        if path == "/templates/301":
            return copy.deepcopy(self.template)
        if path == "/environment":
            return [copy.deepcopy(self.env), copy.deepcopy(self.shared)]
        if path == "/repositories":
            return copy.deepcopy(self.repos)
        if path == "/environment/9":
            if body:
                for op in body["secrets"]:
                    if op["operation"] == "create":
                        self.env["secrets"].append({"id": 50, "name": op["name"], "type": "env"})
                    else:
                        self.env["secrets"] = [s for s in self.env["secrets"] if s["id"] != op["id"]]
            return copy.deepcopy(self.env)
        if path == "/tasks/last":
            return copy.deepcopy(self.active_tasks)
        if path == "/tasks":
            return {"id": 900, "status": self.status}
        if path == "/tasks/900":
            return {"id": 900, "status": self.status}
        raise AssertionError(path)


def test_locate_resolves_names_and_preflight_requires_the_isolated_binding():
    assert core.locate(FakeAPI(), "Seed OpenBao Key (Dev)", "OpenBao key seed inputs (Dev)") == (301, 9)
    # The binding is preflight's to check, once, before any write (not a second copy in locate).
    api = FakeAPI(bound_env=2)
    with pytest.raises(cli.Refusal, match="Provision Seed Environment"):
        cli.preflight(api, 1, TARGET)
    assert not any(body for _, body in api.calls)


@pytest.mark.parametrize("response", [None, [], {}, {"id": 0}, {"id": True}, {"id": "900"}])
def test_malformed_task_submission_response_is_uncertain_and_not_retried(response):
    calls = []

    def api(path, body=None):
        calls.append((path, body))
        return response

    with pytest.raises(core.Refusal, match="Seed fixture: submission outcome uncertain.*no valid task id") as error:
        core.submit(api, {"project_id": 1}, "Seed fixture")
    assert "check the template's tasks before launching again" in str(error.value)
    assert calls == [("/tasks", {"project_id": 1})]


def test_seed_stages_runs_once_with_settings_and_removes_only_its_input(capsys):
    api = FakeAPI()
    cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET},
                       extra={"bao_path": "services/x", "bao_key": "k"})
    submissions = [body for path, body in api.calls if path == "/tasks" and body]
    assert len(submissions) == 1
    assert json.loads(submissions[0]["environment"]) == {"bao_path": "services/x", "bao_key": "k"}
    assert SECRET not in submissions[0]["environment"]
    assert [s["name"] for s in api.env["secrets"]] == ["BAO_ROLE_ID", "BAO_SECRET_ID"]
    assert SECRET not in capsys.readouterr().out


def test_seed_refuses_a_leftover_staged_input_before_any_write():
    api = FakeAPI()
    api.env["secrets"].append({"id": 7, "name": "BAO_VALUE", "type": "env"})
    with pytest.raises(cli.Refusal):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(body for path, body in api.calls if path in ("/environment/9", "/tasks"))


def test_verify_only_stages_nothing_and_sets_only_the_access_switch():
    api = FakeAPI()
    cli.verify_access(api, 1, TARGET, "bao_verify_access_only", {"bao_path": "services/x", "bao_key": "k"})
    writes = [(path, body) for path, body in api.calls if body]
    assert [path for path, _ in writes] == ["/tasks"]
    assert json.loads(writes[0][1]["environment"])["bao_verify_access_only"] == "true"
    with pytest.raises(cli.Refusal):
        cli.verify_access(FakeAPI(status="error"), 1, TARGET, "bao_verify_access_only", {})


# ── the CLI end to end: every mode runs the same read-only preflight first ──────

def run_cli(monkeypatch, tmp_path, api, *mode):
    value = tmp_path / "value"
    value.write_text(SECRET + "\n")
    monkeypatch.setattr(cli, "API", lambda url, project, token: api)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("synthetic-token"))
    monkeypatch.setattr("sys.argv", ["semaphore-seed-input.py", "--template", "Seed OpenBao Key",
                                     "--set", "bao_path=services/x", "--set", "bao_key=k",
                                     "--input", f"BAO_VALUE={value}", "--inventory", "2",
                                     "--url", "https://semaphore.example", *mode])
    return cli.main()


def writes_of(api):
    return [path for path, body in api.calls if body is not None]


@pytest.mark.parametrize("mode", [(), ("--verify-only", "--apply"), ("--apply",)])
def test_a_consistent_seed_passes_every_mode(monkeypatch, tmp_path, capsys, mode):
    api = FakeAPI()
    assert run_cli(monkeypatch, tmp_path, api, *mode) == 0, capsys.readouterr().err
    assert SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("mode", [(), ("--verify-only", "--apply"), ("--apply",)])
@pytest.mark.parametrize("drift", [{"repository_id": 4}, {"inventory_id": 7}, {"arguments": '["-e","x=1"]'},
                                   {"app": "terraform"}, {"environment_ids": [2]},
                                   {"environment_ids": []}, {"environment_ids": [True]},
                                   {"environment_ids": "9"},
                                   {"environment_ids": [9, 9]},
                                   {"_env_json": '{"openbao_addr":"https://elsewhere.example"}'}])
def test_a_rebound_or_reshaped_template_is_refused_before_any_write(monkeypatch, tmp_path, capsys, mode, drift):
    # Review of PR #205: a template rebound to another repository or inventory after
    # provisioning, or given arguments, must get no staged input and no task, in any mode.
    api = FakeAPI()
    if "_env_json" in drift:  # an address pin added to the environment after provisioning
        api.env["json"] = drift["_env_json"]
    else:
        api.template.update(drift)
    assert run_cli(monkeypatch, tmp_path, api, *mode) == 1
    assert writes_of(api) == []
    assert SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("mode", [(), ("--verify-only", "--apply")])
def test_a_leftover_input_fails_dry_run_and_verify_not_only_apply(monkeypatch, tmp_path, capsys, mode):
    api = FakeAPI()
    api.env["secrets"].append({"id": 7, "name": "BAO_VALUE", "type": "env"})
    assert run_cli(monkeypatch, tmp_path, api, *mode) == 1
    assert "reconciliation" in capsys.readouterr().err
    assert writes_of(api) == []


def test_a_repository_record_that_drifted_from_its_declaration_is_refused(monkeypatch, tmp_path):
    api = FakeAPI()
    api.repos[1]["git_branch"] = "feature/unreviewed"
    assert run_cli(monkeypatch, tmp_path, api, "--apply") == 1
    assert writes_of(api) == []


def test_a_leftover_input_of_another_seed_refuses_the_seed_before_any_write():
    # Review of PR #205: the preflight checked only this seed's input names, so an unrelated
    # leftover (another seed's SEED_* value) let the seed launch with it present.
    api = FakeAPI()
    api.env["secrets"].append({"id": 8, "name": "SEED_X_API_KEY", "type": "env"})
    with pytest.raises(cli.Refusal, match="leftover inputs: SEED_X_API_KEY"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(body for path, body in api.calls if path in ("/environment/9", "/tasks"))


def test_secondary_environment_group_owner_refuses_before_staging():
    api = FakeAPI()
    api.extra_templates = [{"id": 7, "name": "Other", "environment_id": 2, "environment_ids": [2, 9]}]
    with pytest.raises(cli.Refusal, match="other templates"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert writes_of(api) == []


def test_contradictory_legacy_scalar_and_array_refuse_before_staging():
    api = FakeAPI()
    api.template["environment_id"] = 10
    with pytest.raises(cli.Refusal, match="environment binding"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert writes_of(api) == []


def test_effective_legacy_scalar_only_binding_remains_supported():
    api = FakeAPI()
    api.template.pop("environment_ids")
    template, _ = core.preflight(api, 1, TARGET)
    assert template["environment_id"] == 9


def test_seed_preflight_allows_unrelated_unbound_template_without_writes():
    api = FakeAPI()
    api.extra_templates = [{"id": 7, "name": "Unbound unrelated template",
                            "environment_id": 0, "environment_ids": []}]

    template, _ = core.preflight(api, 1, TARGET)

    assert template["id"] == TARGET.template_id
    assert writes_of(api) == []


def test_seed_submission_ignores_active_task_on_unrelated_unbound_template(capsys):
    api = FakeAPI()
    api.extra_templates = [{"id": 7, "name": "Unbound unrelated template",
                            "environment_id": 0, "environment_ids": []}]
    api.active_tasks = [{"id": 901, "template_id": 7, "status": "running"}]

    cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})

    submissions = [body for path, body in api.calls if path == "/tasks" and body]
    assert len(submissions) == 1
    assert submissions[0]["template_id"] == TARGET.template_id
    assert [item["name"] for item in api.env["secrets"]] == ["BAO_ROLE_ID", "BAO_SECRET_ID"]
    assert SECRET not in capsys.readouterr().out


def test_selected_unbound_seed_binding_refuses_before_staging():
    api = FakeAPI()
    api.template.update(environment_id=0, environment_ids=[])

    with pytest.raises(cli.Refusal, match="environment binding"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})

    assert not any(body for path, body in api.calls if path in ("/environment/9", "/tasks"))


def test_array_drift_immediately_before_submission_retains_encrypted_inputs(monkeypatch):
    api = FakeAPI()
    original = FakeAPI.__call__
    staged = False

    def drift_on_template_read(self, path, body=None):
        nonlocal staged
        if path == "/environment/9" and body is not None:
            staged = True
        if path == "/templates/301" and body is None and staged:
            self.template["environment_ids"] = [9, 10]
        return original(self, path, body)

    monkeypatch.setattr(FakeAPI, "__call__", drift_on_template_read)
    with pytest.raises(cli.Refusal, match="template changed"):
        core.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(path == "/tasks" and body for path, body in api.calls)


def test_secondary_owner_added_after_staging_blocks_task_submission(monkeypatch):
    api = FakeAPI()
    original = FakeAPI.__call__
    staged = False

    def owner_after_staging(self, path, body=None):
        nonlocal staged
        result = original(self, path, body)
        if path == "/environment/9" and body is not None:
            staged = True
        if path == "/templates" and staged:
            self.extra_templates = [{"id": 7, "name": "Other", "environment_id": 2, "environment_ids": [2, 9]}]
            result = [*result, *copy.deepcopy(self.extra_templates)]
        return result

    monkeypatch.setattr(FakeAPI, "__call__", owner_after_staging)
    with pytest.raises(cli.Refusal, match="other templates"):
        core.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(path == "/tasks" and body for path, body in api.calls)


def test_the_clean_environment_rule_refuses_any_address_pin():
    # The seed run takes its address from the inventory; a pin would override it.
    rule = cli.stage_and_seed.__globals__["seed_environment_problems"]
    env = {"json": '{"openbao_addr":"https://bao.example:8200"}', "env": "{}", "secrets": []}
    assert any("OpenBao address pinned" in p for p in rule(env))
    assert rule(env, legacy_pin_ok=True) == []  # the provisioner, which removes it
    assert rule(dict(env, json="{}")) == []
    assert rule({"json": "{}", "env": "{}"}) == []  # upstream omits an empty secrets list
    assert "no secrets list; contents cannot be established" in rule({"json": "{}", "env": "{}", "secrets": None})


def test_seed_refuses_an_empty_isolated_environment_before_writes():
    api = FakeAPI()
    del api.env["secrets"]  # v2.18.12 single GET omits an empty loaded list
    with pytest.raises(cli.Refusal, match="Provision both AppRole inputs"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(body for path, body in api.calls if path in ("/environment/9", "/tasks"))


@pytest.mark.parametrize("mode", [(), ("--verify-only", "--apply"), ("--apply",)])
def test_every_mode_runs_the_preflight_exactly_once(monkeypatch, tmp_path, mode):
    # Preflight reads the template list once per run; a second preflight doubles it.
    api = FakeAPI()
    calls = []
    real = cli.preflight
    monkeypatch.setattr(cli, "preflight", lambda *a, **k: calls.append(1) or real(*a, **k))
    import semaphore_seed
    monkeypatch.setattr(semaphore_seed, "preflight", cli.preflight)
    assert run_cli(monkeypatch, tmp_path, api, *mode) == 0
    assert len(calls) == 1


def test_an_environment_changed_after_preflight_is_refused_before_staging(monkeypatch):
    api = FakeAPI()
    reads = []
    real = FakeAPI.__call__

    def changing(self, path, body=None):
        if path == "/environment/9" and body is None:
            reads.append(1)
            if len(reads) == 2:  # the re-read before staging sees another writer's change
                self.env["json"] = '{"openbao_addr":"https://elsewhere.example:8200"}'
        return real(self, path, body)
    monkeypatch.setattr(FakeAPI, "__call__", changing)
    with pytest.raises(cli.Refusal, match="changed during preflight"):
        cli.stage_and_seed(api, 1, TARGET, {"BAO_VALUE": SECRET})
    assert not any(body for path, body in api.calls if path in ("/environment/9", "/tasks"))


@pytest.mark.parametrize("reply", [None, [], "running"])
def test_an_unreadable_poll_names_the_task(monkeypatch, reply):
    import semaphore_seed
    monkeypatch.setattr(semaphore_seed.time, "sleep", lambda _s: None)
    with pytest.raises(cli.Refusal, match="task 900 status unreadable"):
        semaphore_seed.wait(lambda path, body=None: reply, {"id": 900, "status": "waiting"}, "Access check")


def test_a_target_cannot_be_built_without_both_bindings():
    with pytest.raises(TypeError):
        core.Target(301, 9, "Seed OpenBao Key (Dev)", "OpenBao key seed inputs (Dev)",
                    "platform/playbooks/seed-openbao-key.yml", 5)


def test_a_template_that_keeps_persistent_inputs_is_refused_before_any_api_call():
    # api is None: any call the target resolver makes would fail with a different error.
    decl = {"name": "Seed fixture", "playbook": "platform/playbooks/seed-fixture.yml",
            "repository": "agent-cloud", "isolated_environment": "Fixture inputs",
            "persistent_inputs": ["FIXTURE_KEEP"]}
    with pytest.raises(core.Refusal, match="semaphore-persistent-input.py"):
        core.seed_target(None, decl, "main", 2)
