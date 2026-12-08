"""Execute the real controller playbook against disposable provider fixtures."""

import contextlib
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "platform/tests"))
from fake_http import DrainingHandler, serve  # noqa: E402 - the shared fake-server base
from fake_semaphore import template_write  # noqa: E402 - the shared v2.19 template-write rule

sys.path.insert(0, str(ROOT / "platform/semaphore/filter_plugins"))
from publication import survey_enum_option_problems  # noqa: E402

NAME = "Store Postiz API Key (Dev)"
CONFORMANCE_NAME = "Collect Service Conformance (Dev)"
TEMPLATE = {
    "id": 206,
    "name": NAME,
    "project_id": 1,
    "repository_id": 5,
    "inventory_id": 37,
    "environment_id": 42,
    "environment_ids": [42],
    "playbook": "platform/playbooks/store-postiz-api-key.yml",
    "app": "ansible",
    "arguments": '["--limit", "postiz"]',
    "autorun": False,
    "view_id": 9,
    "survey_vars": [],
}


# The survey tests publish one declared survey whose first default is "true". The real
# catalog declares NAME without a survey, so they pass
# this declaration explicitly through _all_templates.
SURVEY_DECLARATION = {
    "name": NAME,
    "repository": "agent-cloud dev",
    "playbook": TEMPLATE["playbook"],
    "survey_vars": [{"name": "fixture_validate_only", "title": "Validate existing token only",
                     "description": "fixture: prove the stored value and stop", "type": "string",
                     "required": False, "default_value": "true"}],
}


class ScopedPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.access_value = "fixture-" + "access-value"
        cls.login_value = "fixture-" + "login-value"

        class Handler(DrainingHandler):
            def log_message(self, *_args):
                pass

            def reply(self, value, status=200):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_GET(self):  # noqa: N802
                cls.requests.append(("GET", self.path))
                if self.path == "/v1/secret/data/services/semaphore":
                    if cls.deny_secret or self.headers.get("X-Vault-Token") != cls.login_value:
                        return self.reply({"errors": [cls.login_value]}, 403)
                    return self.reply({"data": {"data": {"api_token": cls.access_value}}})
                if self.headers.get("Authorization") != f"Bearer {cls.access_value}":
                    return self.reply({}, 403)
                if self.path.endswith("/repositories"):
                    return self.reply(cls.repositories)
                if self.path.endswith("/environment"):
                    return self.reply(cls.environments)
                if self.path.endswith("/tasks/last"):
                    return self.reply(cls.active_tasks)
                for row in cls.environments:
                    if self.path == f"/api/project/1/environment/{row['id']}":
                        # v2.18.12 omits an empty `secrets` slice on single GET (omitempty).
                        return self.reply({k: v for k, v in row.items() if k != "secrets" or v != []})
                if self.path.endswith("/templates"):
                    # List projections need not contain the complete writable record.
                    return self.reply([{k: v for k, v in row.items() if k not in {"description", "survey_vars"}}
                                       for row in cls.records])
                for row in cls.records:
                    if self.path == f"/api/project/1/templates/{row['id']}":
                        return self.reply(row)
                if self.path.endswith("/schedules"):
                    return self.reply(cls.schedules)
                return self.reply({}, 404)

            def do_POST(self):  # noqa: N802
                # Read the body BEFORE any reply, on every path. Replying and closing with
                # the request body still unread makes the kernel answer with a TCP reset,
                # and the client sees "Connection reset by peer" — a race that loses more
                # often on a loaded machine. The AppRole login used to reply unread, and
                # under a parallel run it failed a different test every time.
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                cls.requests.append(("POST", self.path))
                if self.path == "/v1/auth/approle/login":
                    return self.reply({"auth": {"client_token": cls.login_value}})
                cls.writes.append(("POST", self.path))
                if self.path == "/api/project/1/environment":
                    value = json.loads(body)
                    value["id"] = 500 + len(cls.environments)
                    cls.environments.append(value)
                    return self.reply(value, 201)
                if self.path == "/api/project/1/schedules":
                    value = json.loads(body)
                    cls.schedules.append(value | {"id": 400})
                    return self.reply({}, 201)
                if self.path == "/api/project/1/templates":
                    value = json.loads(body)
                    value["id"] = 300
                    cls.records.append(value)
                    return self.reply({}, 201)
                return self.reply({}, 405)

            def do_PUT(self):  # noqa: N802
                cls.requests.append(("PUT", self.path))
                cls.writes.append(("PUT", self.path))
                value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                for index, row in enumerate(cls.environments):
                    if self.path == f"/api/project/1/environment/{row['id']}":
                        if cls.ignore_write:
                            return self.reply({})
                        # Semaphore v2.17.31 api/projects/environment.go:
                        # updateEnvironmentSecrets applies explicit operations; [] does nothing.
                        existing = copy.deepcopy(row.get("secrets", []))
                        for operation in value["secrets"]:
                            if operation["operation"] != "create":
                                return self.reply({}, 400)
                            cls.auth_values[operation["name"]] = operation["secret"]
                            existing.append({"id": 700 + len(existing), "name": operation["name"], "type": "env"})
                        cls.environments[index] = value | {"secrets": existing}
                        if cls.template_drift:
                            cls.records[0]["description"] = "fixture-sensitive-description"
                        return self.reply({})
                if self.path == "/api/project/1/schedules/400":
                    cls.schedules[0] = value
                    return self.reply({})
                if self.path != "/api/project/1/templates/206":
                    return self.reply({}, 400)
                cls.template_payloads.append(copy.deepcopy(value))
                if not cls.ignore_write:
                    # Match SurveyVar's Go serialization: title is always present;
                    # only the optional fields omit zero values.
                    value["survey_vars"] = [
                        {k: v for k, v in survey.items()
                         if k not in ("required", "type", "description", "values", "default_value")
                         or v not in (False, "", None, [])}
                        | {"title": survey.get("title", "")}
                        for survey in value.get("survey_vars", [])
                    ]
                    if cls.drop_setting:
                        value.pop("description", None)
                    value = template_write(value)
                    cls.records[0] = value
                return self.reply({})

        # serve() listens with a 128-deep backlog (socketserver's default of 5 let a playbook's
        # request bursts be reset on a loaded machine), and DrainingHandler reads each request
        # body before dispatch (the unread login body was the rest of that flake). A fixture
        # must not be the flaky part of the test.
        cls.servers = contextlib.ExitStack()
        cls.endpoint = cls.servers.enter_context(serve(Handler))

    @classmethod
    def tearDownClass(cls):
        cls.servers.close()
        cls.scratch.cleanup()

    def setUp(self):
        cls = type(self)
        cls.records = [copy.deepcopy(TEMPLATE), {"id": 99, "name": "Unrelated", "environment_id": 0,
                                                    "survey_vars": [{"name": "keep"}]}]
        cls.repositories = [
            {"id": 1, "name": "agent-cloud", "git_branch": "main",
             "git_url": "https://github.com/uhstray-io/agent-cloud.git"},
            {"id": 5, "name": "agent-cloud dev", "git_branch": "dev",
             "git_url": "https://github.com/uhstray-io/agent-cloud.git"},
        ]
        cls.requests = []
        cls.writes = []
        cls.template_payloads = []
        cls.schedules = []
        cls.ignore_write = False
        cls.drop_setting = False
        cls.template_drift = False
        cls.deny_secret = False
        cls.environments = []
        cls.active_tasks = []
        cls.auth_values = {}

    def run_play(self, selection=None, bootstrap=False, controller_wrapper=False, full_catalog=False,
                 provision=False, provision_wrapper=False, check_mode=False, **overrides):
        extra = {
            "_semaphore_url": self.endpoint,
            "semaphore_template_names_json": json.dumps([NAME] if selection is None else selection),
            "semaphore_template_names": [NAME] if selection is None else selection,
            "openbao_addr": self.endpoint,
        } | overrides
        if full_catalog:
            extra.pop("semaphore_template_names")
        if (controller_wrapper or provision_wrapper) and "_semaphore_url" not in overrides:
            # A launched wrapper refuses any underscore extra var in its first play
            # (refuse-internal-extra-vars.yml); its loopback destination is fixed in the file.
            extra.pop("_semaphore_url")
        env = os.environ.copy()
        env.update(
            SEMAPHORE_TOKEN="",
            BAO_ROLE_ID="fixture-role",
            BAO_SECRET_ID="fixture-secret",
            BAO_TOKEN="fixture-unusable-workstation-login",
            BAO_ADDR=self.endpoint,
            ANSIBLE_LOCAL_TEMP=self.scratch.name,
            ANSIBLE_REMOTE_TEMP=self.scratch.name,
            # Stock output on purpose: stricter than production's redact_requests, so a play
            # that loops over a secret-bearing result still fails here (MISTAKES 4.6).
            ANSIBLE_STDOUT_CALLBACK="default",
            ANSIBLE_NOCOLOR="1",
        )
        playbook = ("platform/semaphore/bootstrap-survey-publisher.yml" if bootstrap
                    else "platform/semaphore/setup-templates.yml")
        if controller_wrapper:
            playbook = "platform/playbooks/publish-semaphore-templates.yml"
        if provision:
            directory = "playbooks" if provision_wrapper else "semaphore"
            playbook = f"platform/{directory}/provision-seed-environment.yml"
            extra.update(semaphore_project_id=1, semaphore_inventory_id=37, semaphore_source_environment_id=42)
            extra.setdefault("seed_template", "Seed Postiz Secrets")
        command = ["ansible-playbook", "-i", "localhost,", playbook]
        if check_mode:
            command.append("--check")
        command.extend(["-e", json.dumps(extra)])
        result = subprocess.run(
            command,
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
        )
        output = result.stdout + result.stderr
        for secret in (self.access_value, self.login_value, env["BAO_SECRET_ID"]):
            self.assertNotIn(secret, output)
        return result.returncode, output

    def test_catalog_enum_options_match_semaphore_api_objects_and_o11y_values(self):
        catalog = yaml.safe_load((ROOT / "platform/semaphore/templates.yml").read_text())
        self.assertEqual(survey_enum_option_problems(catalog["templates"]), [])

        wrapper = next(
            template for template in catalog["templates"]
            if template["name"] == "Provision o11y Workflow Environment (Dev)"
        )
        survey = next(row for row in wrapper["survey_vars"] if row["name"] == "o11y_workflow_target")
        expected = [
            "Verify o11y Restore Coordination Capabilities (Dev)",
            "Preflight o11y Restore Target (Dev)",
            "Provision PBS Debian Cloud Template (Dev)",
            "Attach PBS Data Disk (Dev)",
            "Provision PBS VM (Dev)",
        ]
        self.assertEqual([option["name"] for option in survey["values"]], expected)
        self.assertEqual([option["value"] for option in survey["values"]], expected)

    def test_malformed_selected_enum_refuses_before_any_api_request(self):
        declaration = {
            "name": NAME,
            "repository": "agent-cloud dev",
            "playbook": TEMPLATE["playbook"],
            "survey_vars": [{"name": "target", "type": "enum", "values": ["wrong shape"]}],
        }
        code, output = self.run_play(selection=[NAME], _all_templates=[declaration])

        self.assertNotEqual(code, 0, output)
        self.assertIn("enum option 0 must have string name and value fields", output)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.writes, [])

    def test_full_catalog_always_publishes_templates_and_upserts_schedules(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "survey_vars": [], "schedule": {"cron": "*/45 * * * *"}}
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("PUT", "/api/project/1/templates/206"),
                                       ("POST", "/api/project/1/schedules")])
        self.assertEqual(self.schedules[0]["template_id"], 206)
        self.assertEqual(self.schedules[0]["cron_format"], "*/45 * * * *")
        declaration["schedule"]["cron"] = "*/30 * * * *"
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes[2:], [("PUT", "/api/project/1/templates/206"),
                                         ("PUT", "/api/project/1/schedules/400")])
        self.assertEqual(len(self.schedules), 1)
        self.assertEqual(self.schedules[0]["cron_format"], "*/30 * * * *")

    def test_bootstrap_installs_only_publisher_with_explicit_bindings(self):
        original = copy.deepcopy(self.records)
        bindings = {"semaphore_project_id": 1, "semaphore_inventory_id": 37, "semaphore_environment_id": 42}
        code, output = self.run_play(bootstrap=True, **bindings)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("POST", "/api/project/1/templates")])
        self.assertEqual(self.records[:2], original)
        self.assertEqual(self.records[2]["name"], "Publish Semaphore Template Surveys (Dev)")
        self.assertEqual(self.records[2]["repository_id"], 5)
        self.assertEqual(self.records[2]["inventory_id"], 37)
        self.assertEqual(self.records[2]["environment_id"], 42)
        code, output = self.run_play(bootstrap=True, **bindings)
        self.assertEqual(code, 0, output)
        self.assertEqual(len(self.writes), 1)

    def test_declared_environment_survives_full_publication_without_credential_changes(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs"}
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], 500)
        self.assertEqual(self.environments[0]["json"], "{}")
        self.assertEqual(self.environments[0]["secrets"], [])
        # A provisioned environment: both AppRole inputs (one alone is refused as unsafe).
        self.environments[0]["secrets"] = [{"id": 70, "name": "BAO_SECRET_ID", "type": "env"},
                                           {"id": 71, "name": "BAO_ROLE_ID", "type": "env"}]
        before = copy.deepcopy(self.environments)
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], 500)
        self.assertEqual(self.environments, before)
        self.assertEqual(self.writes.count(("POST", "/api/project/1/environment")), 1)

    def test_isolated_environment_refuses_other_owner_and_active_work_before_writes(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs"}
        type(self).environments = [{"id": 500, "project_id": 1, "name": "Isolated inputs",
                                    "json": "{}", "env": "{}", "secrets": []}]
        self.records[1]["environment_id"] = 500
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("ambiguous or used by another template", output)
        self.assertEqual(self.writes, [])
        self.records[1].pop("environment_id")
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("Incomplete or multi-environment ownership metadata", output)
        self.assertEqual(self.writes, [])

        self.records[1]["environment_id"] = 0
        self.active_tasks.append({"template_id": 206, "status": "rejected"})
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("unfinished work", output)
        self.assertEqual(self.writes, [])

    def test_isolated_environment_accepts_matching_list_and_refuses_multiple_bindings(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs"}
        for row in self.records:
            row["environment_ids"] = [row["environment_id"]]
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], self.environments[0]["id"])

        self.setUp()
        self.records[0]["environment_ids"] = [42, 500]
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("Incomplete or multi-environment ownership metadata", output)
        self.assertEqual(self.writes, [])

        self.setUp()
        self.records[0]["environment_ids"] = [43]
        self.records[0]["arguments"] = "fixture-sensitive-arguments"
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("Incomplete or multi-environment ownership metadata", output)
        self.assertNotIn("fixture-sensitive-arguments", output)
        self.assertEqual(self.writes, [])

        self.setUp()
        self.records[0]["environment_id"] = None
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0)
        self.assertIn("Incomplete or multi-environment ownership metadata", output)
        self.assertEqual(self.writes, [])

    def test_full_publication_refuses_to_bind_an_isolated_environment_that_is_not_clean(self):
        # Review of PR #205: an existing environment with the declared name was bound as-is.
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs"}
        # One refusal per problem class proves publication applies the shared rule; every
        # variant of the rule is tested directly in test_seed_environment_rule.py.
        cases = {"leftover inputs: BAO_VALUE": [{"id": 1, "name": "BAO_VALUE", "type": "env"}]}
        # An address pin in the environment would override the inventory's address, which is
        # where the seed run takes it from (2026-09-25): refused before binding.
        endpoint_case = {"id": 500, "project_id": 1, "name": "Isolated inputs", "env": "{}",
                         "json": '{"openbao_addr":"https://elsewhere.example:8200"}',
                         "secrets": [{"id": 1, "name": "BAO_ROLE_ID", "type": "env"},
                                     {"id": 2, "name": "BAO_SECRET_ID", "type": "env"}]}
        with self.subTest(message="endpoint"):
            self.setUp()
            type(self).environments = [endpoint_case]
            before = copy.deepcopy(self.records)
            code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
            self.assertNotEqual(code, 0, output)
            self.assertIn("OpenBao address pinned in the environment", output)
            self.assertEqual(self.writes, [])
            self.assertEqual(self.records, before)
        for message, secrets in cases.items():
            with self.subTest(message=message):
                self.setUp()
                type(self).environments = [{"id": 500, "project_id": 1, "name": "Isolated inputs",
                                            "json": "{}", "env": "{}", "secrets": secrets}]
                before = copy.deepcopy(self.records)
                code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
                self.assertNotEqual(code, 0, output)
                self.assertIn(message, output)
                self.assertEqual(self.writes, [])
                self.assertEqual(self.records, before)

    def test_full_publication_binds_a_persistent_environment_that_holds_only_its_declared_input(self):
        # persistent_inputs: a template that keeps a long-lived input never takes the AppRole
        # pair, so the declared name is the one input the clean rule allows.
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs", "persistent_inputs": ["FIXTURE_KEEP"]}
        type(self).environments = [{"id": 500, "project_id": 1, "name": "Isolated inputs",
                                    "json": "{}", "env": "{}",
                                    "secrets": [{"id": 1, "name": "FIXTURE_KEEP", "type": "env"}]}]
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], 500)

    def test_full_publication_refuses_a_persistent_environment_holding_an_undeclared_input(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs", "persistent_inputs": ["FIXTURE_KEEP"]}
        type(self).environments = [{"id": 500, "project_id": 1, "name": "Isolated inputs",
                                    "json": "{}", "env": "{}",
                                    "secrets": [{"id": 1, "name": "FIXTURE_OTHER", "type": "env"}]}]
        before = copy.deepcopy(self.records)
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertNotEqual(code, 0, output)
        self.assertIn("leftover inputs: FIXTURE_OTHER", output)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.records, before)

    def test_full_publication_refuses_a_malformed_persistent_declaration_before_any_write(self):
        base = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                "isolated_environment": "Isolated inputs"}
        cases = {
            "string": {"persistent_inputs": "FIXTURE_KEEP"},
            "app role": {"persistent_inputs": ["BAO_ROLE_ID"]},
            "lower-case": {"persistent_inputs": ["fixture_keep"]},
            "beside seed_inputs": {"persistent_inputs": ["FIXTURE_KEEP"], "seed_inputs": ["FIXTURE_SEED"]},
        }
        for label, extra in cases.items():
            with self.subTest(declaration=label):
                self.setUp()
                before = copy.deepcopy(self.records)
                code, output = self.run_play(full_catalog=True, _all_templates=[base | extra])
                self.assertNotEqual(code, 0, output)
                self.assertIn("persistent_inputs must be a nonempty list", output)
                self.assertEqual(self.writes, [])
                self.assertEqual(self.records, before)

    def test_generated_variant_gets_distinct_declared_environment(self):
        declaration = {"name": "Seed fixture", "repository": "agent-cloud dev",
                       "playbook": TEMPLATE["playbook"], "_generated": True,
                       "isolated_environment": "Isolated inputs"}
        code, output = self.run_play(full_catalog=True, _all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.environments[0]["name"], "Isolated inputs (Dev)")
        self.assertEqual(self.records[-1]["environment_id"], self.environments[0]["id"])

    def test_semaphore_policy_catalog_keeps_a_dev_variant(self):
        declarations = yaml.safe_load((ROOT / "platform/semaphore/templates.yml").read_text())["templates"]
        policy = next(template for template in declarations if template["name"] == "Apply Policy - Semaphore")
        self.assertEqual(policy["playbook"], "platform/playbooks/apply-policy-semaphore.yml")
        self.assertIs(policy.get("dev_variant"), True)

    def test_authentik_dev_variant_targets_dev_and_base_targets_main(self):
        for name, repository_id, expected_branch in (
            ("Deploy Authentik", 1, "main"),
            ("Deploy Authentik (Dev)", 5, "dev"),
        ):
            with self.subTest(name=name):
                self.setUp()
                self.records[0].update(
                    name=name, repository_id=repository_id,
                    playbook="platform/playbooks/deploy-authentik.yml",
                    survey_vars=[{"name": "service_branch", "type": "string", "default_value": "main"}],
                )
                code, output = self.run_play(selection=[name])
                self.assertEqual(code, 0, output)
                branch = next(v for v in self.records[0]["survey_vars"]
                              if v["name"] == "service_branch")
                self.assertEqual(branch["default_value"], expected_branch)

    def test_dev_branch_survey_set_includes_github_runner(self):
        names = {template["name"] for template in _dev_branch_declarations()}
        self.assertTrue(names, "no Dev-branch survey declarations found")
        self.assertIn("Deploy GitHub Runner", names)

    def test_scoped_surveys_do_not_create_or_change_declared_environment(self):
        declaration = {"name": NAME, "repository": "agent-cloud dev", "playbook": TEMPLATE["playbook"],
                       "isolated_environment": "Isolated inputs", "survey_vars": []}
        code, output = self.run_play(_all_templates=[declaration])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], TEMPLATE["environment_id"])
        self.assertEqual(self.environments, [])
        self.assertFalse(any(path.endswith("/environment") for _, path in self.requests))

    def prepare_seed_template(self):
        self.records[0].update(name="Seed Postiz Secrets (Dev)",
                               playbook="platform/playbooks/seed-postiz-secrets.yml", arguments="[]")
        self.records[0]["description"] = "preserve this detail-only field"
        self.records[0]["survey_vars"] = [{"name": "postiz_verify_access_only", "title": "", "type": "string"}]
        self.environments.append({"id": 42, "project_id": 1, "name": "shared", "json": '{"unrelated":"keep"}',
                                  "env": "{}", "secrets": [{"id": 71, "name": "UNRELATED", "type": "env"}]})

    def test_provisioner_encrypts_runtime_auth_preserves_source_and_converges(self):
        self.prepare_seed_template()
        # A template read back without environment_ids (an older record shape); the v2.19 test
        # below starts from the list.
        self.records[0].pop("environment_ids")
        original = copy.deepcopy(self.records[0])
        source = copy.deepcopy(self.environments[0])
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        target = self.environments[1]
        self.assertEqual(self.environments[0], source)
        self.assertEqual(json.loads(target["json"] or "{}"), {})  # no pin: the address is the inventory's
        self.assertEqual(self.auth_values, {"BAO_ROLE_ID": "fixture-role", "BAO_SECRET_ID": "fixture-secret"})
        self.assertEqual(self.records[0], original | {
            "environment_id": target["id"],
            "environment_ids": [target["id"]],
        })
        writes = copy.deepcopy(self.writes)
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, writes)

    def test_provisioner_binds_through_environment_ids_on_semaphore_v2_19(self):
        self.prepare_seed_template()
        original = copy.deepcopy(self.records[0])  # TEMPLATE carries environment_ids, as v2.19 does
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        target = self.environments[1]
        self.assertEqual(self.records[0],
                         original | {"environment_id": target["id"], "environment_ids": [target["id"]]})
        writes = copy.deepcopy(self.writes)
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, writes)

    def test_provisioner_refuses_a_template_without_isolated_environment(self):
        self.prepare_seed_template()
        code, output = self.run_play(provision=True, seed_template="Deploy agentgateway")
        self.assertNotEqual(code, 0)
        self.assertIn("seed_template must name a templates.yml entry that declares", output)
        self.assertEqual(self.writes, [])

    def test_provisioner_refuses_a_template_that_keeps_persistent_inputs(self):
        # Unseal OpenBao (Dev) declares persistent_inputs, so the provisioner never takes the
        # AppRole pair for it, whatever its isolated environment holds.
        code, output = self.run_play(provision=True, seed_template="Unseal OpenBao (Dev)")
        self.assertNotEqual(code, 0, output)
        self.assertIn("seed_template names a template that keeps persistent inputs", output)
        self.assertEqual(self.writes, [])

    def test_provisioner_isolates_the_openbao_key_seed(self):
        self.prepare_seed_template()
        self.records[0].update(name="Seed OpenBao Key (Dev)", playbook="platform/playbooks/seed-openbao-key.yml")
        self.records[0]["survey_vars"] = [{"name": n, "type": "string", "values": None}
                                          for n in ("bao_path", "bao_key", "bao_verify_access_only")]
        source = copy.deepcopy(self.environments[0])
        code, output = self.run_play(provision=True, seed_template="Seed OpenBao Key")
        self.assertEqual(code, 0, output)
        target = self.environments[1]
        self.assertEqual(target["name"], "OpenBao key seed inputs (Dev)")
        self.assertEqual(self.environments[0], source)
        self.assertEqual(self.auth_values, {"BAO_ROLE_ID": "fixture-role", "BAO_SECRET_ID": "fixture-secret"})
        self.assertEqual(self.records[0]["environment_id"], target["id"])
        self.assertIn("bao_verify_access_only=true", output)

    def test_provisioner_main_variant_resolves_repository_without_shadowing(self):
        self.prepare_seed_template()
        self.records[0].update(name="Seed Postiz Secrets", repository_id=1)
        code, output = self.run_play(provision=True, seed_variant="main")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["environment_id"], 501)
        self.assertEqual(self.environments[1]["name"], "Postiz seed inputs")

    def test_provisioner_main_variant_targets_explicit_dev_name_without_adding_suffix(self):
        target_name = "Verify o11y Restore Coordination Capabilities (Dev)"
        declaration = next(
            row for row in yaml.safe_load((ROOT / "platform/semaphore/templates.yml").read_text())["templates"]
            if row["name"] == target_name
        )
        self.prepare_seed_template()
        self.records[0].update(
            name=target_name,
            repository_id=5,
            playbook=declaration["playbook"],
            environment_id=42,
            arguments="[]",
        )
        code, output = self.run_play(
            provision=True,
            seed_template=target_name,
            seed_variant="main",
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(self.records[0]["name"], target_name)
        self.assertEqual(self.records[0]["repository_id"], 5)
        self.assertEqual(self.environments[1]["name"], declaration["isolated_environment"])
        self.assertEqual(self.records[0]["environment_id"], self.environments[1]["id"])

    def test_provisioner_leaves_a_clean_provisioned_environment_untouched(self):
        self.prepare_seed_template()
        secrets = [{"id": 700 + i, "name": name, "type": "env"}
                   for i, name in enumerate(["BAO_ROLE_ID", "BAO_SECRET_ID"])]
        self.environments.append({"id": 501, "project_id": 1, "name": "Postiz seed inputs (Dev)",
                                  "json": "{}", "env": "{}", "secrets": copy.deepcopy(secrets)})
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.environments[1]["secrets"], secrets)
        self.assertEqual(self.auth_values, {})
        self.assertEqual(json.loads(self.environments[1]["json"]), {})
        self.assertNotIn(("PUT", "/api/project/1/environment/501"), self.writes)

    def test_provisioner_removes_a_legacy_address_pin_and_keeps_auth(self):
        # Earlier versions pinned openbao_addr in the environment; the seed run now takes it from
        # the inventory, so the provisioner (and only it) accepts the pin in order to remove it.
        self.prepare_seed_template()
        secrets = [{"id": 700 + i, "name": name, "type": "env"}
                   for i, name in enumerate(["BAO_ROLE_ID", "BAO_SECRET_ID"])]
        self.environments.append({"id": 501, "project_id": 1, "name": "Postiz seed inputs (Dev)",
                                  "json": '{"openbao_addr":"https://different.example.com"}', "env": "{}",
                                  "secrets": copy.deepcopy(secrets)})
        code, output = self.run_play(provision=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(self.environments[1]["json"]), {})
        self.assertEqual(self.environments[1]["secrets"], secrets)
        self.assertEqual(self.auth_values, {})  # authentication preserved, never rotated
        self.assertIn(("PUT", "/api/project/1/environment/501"), self.writes)

    def test_provisioner_reports_template_drift_without_sensitive_values(self):
        for before_binding in [True, False]:
            with self.subTest(before_binding=before_binding):
                self.setUp()
                self.prepare_seed_template()
                self.records[0]["description"] = "fixture-original-description"
                type(self).template_drift = before_binding
                type(self).drop_setting = not before_binding
                code, output = self.run_play(provision=True)
                self.assertNotEqual(code, 0)
                message = ("Seed template changed; binding refused." if before_binding
                           else "Seed binding readback differs; reconcile before any credential import.")
                failure = output.split("fatal: [localhost]: FAILED! => ", 1)[1]
                result, _ = json.JSONDecoder().raw_decode(failure)
                self.assertEqual(result.get("msg"), message)
                self.assertNotIn("fixture-sensitive-description", output)
                self.assertNotIn("fixture-original-description", output)
                self.assertEqual(("PUT", "/api/project/1/templates/206") in self.writes, not before_binding)

    def test_provisioner_requires_credential_readback_before_rebinding(self):
        self.prepare_seed_template()
        self.ignore_write = True
        type(self).ignore_write = True
        code, _ = self.run_play(provision=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.records[0]["environment_id"], 42)
        self.assertIn(("PUT", "/api/project/1/environment/501"), self.writes)
        self.assertNotIn(("PUT", "/api/project/1/templates/206"), self.writes)

    def test_provisioner_refuses_staged_or_partial_credentials_before_writes(self):
        # Wiring only: the variants are test_seed_environment_rule.py's.
        for name in ["BAO_ROLE_ID"]:
            with self.subTest(name=name):
                self.setUp()
                self.prepare_seed_template()
                self.environments.append({"id": 501, "project_id": 1, "name": "Postiz seed inputs (Dev)",
                                          "json": "{}", "env": "{}",
                                          "secrets": [{"id": 700, "name": name, "type": "env"}]})
                code, output = self.run_play(provision=True)
                self.assertNotEqual(code, 0)
                self.assertIn("is not safe to bind", output)
                self.assertIn(("GET", "/api/project/1/environment/501"), self.requests)
                self.assertEqual(self.writes, [])

    def test_provisioner_refuses_explicit_null_secret_metadata_before_writes(self):
        self.prepare_seed_template()
        self.environments.append({"id": 501, "project_id": 1, "name": "Postiz seed inputs (Dev)",
                                  "json": "{}", "env": "{}", "secrets": None})
        code, output = self.run_play(provision=True)
        self.assertNotEqual(code, 0)
        self.assertIn("no secrets list; contents cannot be established", output)
        self.assertEqual(self.writes, [])

    def test_provisioner_refuses_a_leftover_seed_value_of_any_name(self):
        # Review of PR #205: only SEED_* was refused, so an interrupted OpenBao-key seed's
        # BAO_VALUE could stay in the environment the template is then bound to. A
        # dedicated seed environment holds exactly the two AppRole inputs; anything else
        # is a leftover.
        # Wiring only (the OpenBao-key template): other names are test_seed_environment_rule.py's.
        for leftover in ["BAO_VALUE"]:
            with self.subTest(leftover=leftover):
                self.setUp()
                self.prepare_seed_template()
                self.records[0].update(name="Seed OpenBao Key (Dev)",
                                       playbook="platform/playbooks/seed-openbao-key.yml")
                self.records[0]["survey_vars"] = [{"name": n, "type": "string", "values": None}
                                                  for n in ("bao_path", "bao_key", "bao_verify_access_only")]
                self.environments.append({"id": 501, "project_id": 1, "name": "OpenBao key seed inputs (Dev)",
                                          "json": "{}", "env": "{}",
                                          "secrets": [{"id": 700, "name": leftover, "type": "env"}]})
                code, output = self.run_play(provision=True, seed_template="Seed OpenBao Key")
                self.assertNotEqual(code, 0, output)
                self.assertIn(f"leftover inputs: {leftover}", output)
                self.assertEqual(self.writes, [])

    def test_controller_provisioner_refuses_destination_override_before_auth(self):
        code, output = self.run_play(provision=True, provision_wrapper=True,
                                     _semaphore_url="https://collector.example.test")
        self.assertNotEqual(code, 0)
        # Refused by name in the wrapper's first play, before its own loopback check.
        self.assertIn("Refusing to run: _semaphore_url set from outside the playbook", output)
        self.assertEqual(self.requests, [])

    def test_bootstrap_without_explicit_bindings_refuses_before_network(self):
        code, _ = self.run_play(bootstrap=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.requests, [])

    def test_scoped_create_registers_only_one_declared_template_and_reruns_cleanly(self):
        original = copy.deepcopy(self.records)
        selected = ["Audit o11y Containers (Dev)"]
        bindings = {
            "semaphore_allow_scoped_create": "true",
            "semaphore_project_id": "1",
            "semaphore_inventory_id": "37",
            "semaphore_environment_id": "42",
        }
        code, output = self.run_play(selection=selected, **bindings)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("POST", "/api/project/1/templates")])
        self.assertEqual(self.records[:2], original)
        created = self.records[2]
        self.assertEqual(created["name"], selected[0])
        self.assertEqual(created["repository_id"], 5)
        self.assertEqual(created["inventory_id"], 37)
        self.assertEqual(created["environment_id"], 42)
        self.assertEqual(created["playbook"], "platform/playbooks/audit-o11y-containers.yml")
        code, output = self.run_play(selection=selected, **bindings)
        self.assertEqual(code, 0, output)
        self.assertEqual(len(self.writes), 1)

    def test_scoped_create_of_an_isolated_seed_binds_its_declared_environment(self):
        # Review of PR #205: scoped create skipped isolated-environment resolution, so
        # the create body indexed environment IDs that were never resolved.
        selected = ["Seed OpenBao Key (Dev)"]
        bindings = {"semaphore_allow_scoped_create": True, "semaphore_project_id": 1,
                    "semaphore_inventory_id": 37, "semaphore_environment_id": 42}
        code, output = self.run_play(selection=selected, **bindings)
        self.assertEqual(code, 0, output)
        created = [r for r in self.records if r["name"] == selected[0]]
        self.assertEqual(len(created), 1, output)
        self.assertEqual([e["name"] for e in self.environments], ["OpenBao key seed inputs (Dev)"])
        self.assertEqual(created[0]["environment_id"], self.environments[0]["id"])
        self.assertNotEqual(created[0]["environment_id"], 42)
        self.assertEqual(json.loads(self.environments[0]["json"] or "{}"), {})
        self.assertEqual(self.environments[0]["secrets"], [])

    def test_scoped_create_needs_explicit_bindings_before_network(self):
        code, _ = self.run_play(selection=["Audit o11y Containers (Dev)"],
                                semaphore_allow_scoped_create=True)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.requests, [])

    def test_controller_publishes_one_survey_and_rerun_is_noop(self):
        self.records[0]["description"] = "preserve detail-only setting"
        original = copy.deepcopy(self.records)
        code, output = self.run_play(semaphore_project_id="", semaphore_inventory_id="",
                                     semaphore_environment_id="", _all_templates=[SURVEY_DECLARATION])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("PUT", "/api/project/1/templates/206")])
        self.assertEqual(self.records[1], original[1])
        self.assertEqual(self.records[0] | {"survey_vars": []}, original[0])
        self.assertEqual(self.records[0]["survey_vars"][0]["default_value"], "true")
        self.assertIn(("POST", "/v1/auth/approle/login"), self.requests)
        self.assertIn(("GET", "/v1/secret/data/services/semaphore"), self.requests)
        self.assertFalse(any("schedules" in path for _, path in self.requests))
        code, output = self.run_play(_all_templates=[SURVEY_DECLARATION])
        self.assertEqual(code, 0, output)
        self.assertEqual(len(self.writes), 1, "Identical second publication must perform no writes")

    def test_controller_scoped_schedule_opt_in_is_exact_and_verified(self):
        self.records[0].update(name=CONFORMANCE_NAME, playbook="platform/playbooks/collect-service-conformance.yml")
        unrelated_schedule = {"id": 401, "project_id": 1, "template_id": 99,
                              "name": "Unrelated schedule", "cron_format": "0 2 * * *", "active": True}
        type(self).schedules = [copy.deepcopy(unrelated_schedule)]
        code, output = self.run_play(selection=[CONFORMANCE_NAME],
                                     semaphore_allow_scoped_schedule="true")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("POST", "/api/project/1/schedules")])
        self.assertEqual(self.schedules[0], unrelated_schedule)
        self.assertEqual(self.schedules[1]["template_id"], 206)
        self.assertEqual(self.schedules[1]["name"], CONFORMANCE_NAME)
        self.assertEqual(self.schedules[1]["cron_format"], "*/15 * * * *")
        self.assertTrue(self.schedules[1]["active"])

        self.setUp()
        self.records[0].update(name=CONFORMANCE_NAME, playbook="platform/playbooks/collect-service-conformance.yml")
        type(self).schedules = [{"id": 400, "project_id": 1, "template_id": 206,
                                 "name": CONFORMANCE_NAME, "cron_format": "0 * * * *", "active": False}]
        code, output = self.run_play(selection=[CONFORMANCE_NAME],
                                     semaphore_allow_scoped_schedule="true")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [("PUT", "/api/project/1/schedules/400")])
        self.assertEqual(self.schedules[0]["cron_format"], "*/15 * * * *")
        self.assertTrue(self.schedules[0]["active"])

        self.setUp()
        self.records[0].update(name=CONFORMANCE_NAME, playbook="platform/playbooks/collect-service-conformance.yml")
        type(self).schedules = [{"id": 400, "project_id": 1, "template_id": 999,
                                 "name": CONFORMANCE_NAME, "cron_format": "0 * * * *", "active": True}]
        code, output = self.run_play(selection=[CONFORMANCE_NAME],
                                     semaphore_allow_scoped_schedule="true")
        self.assertNotEqual(code, 0)
        self.assertIn("already belongs to a different template", output)
        self.assertEqual(self.writes, [])

    def test_controller_scoped_schedule_refuses_non_dev_multi_missing_and_generated(self):
        invalid_cases = ((["Deploy NetBox"], {}),
                         ([CONFORMANCE_NAME, "Deploy NetBox"], {}),
                         ([CONFORMANCE_NAME], {"semaphore_allow_scoped_create": "true"}))
        for selection, extra in invalid_cases:
            with self.subTest(selection=selection, extra=extra):
                self.setUp()
                code, output = self.run_play(controller_wrapper=True, selection=selection,
                                             semaphore_allow_scoped_schedule="true", **extra)
                self.assertNotEqual(code, 0)
                self.assertIn("Scoped schedule publication requires one existing (Dev) template", output)
                self.assertEqual(self.requests, [])

        self.setUp()
        self.records.clear()
        code, _ = self.run_play(selection=[CONFORMANCE_NAME],
                                semaphore_allow_scoped_schedule="true")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.writes, [])

        self.setUp()
        # A generated Dev variant inherits schedules but is not the directly
        # Dev-bound declaration that this opt-in is designed to publish.
        code, output = self.run_play(selection=["Collect Service Conformance (Dev)"],
                                     semaphore_allow_scoped_schedule="true",
                                     _base_templates=[{"name": "Collect Service Conformance",
                                                      "playbook": "platform/playbooks/collect-service-conformance.yml",
                                                      "dev_variant": True,
                                                      "schedule": {"cron": "*/15 * * * *"}}])
        self.assertNotEqual(code, 0)
        self.assertIn("directly Dev-bound", output)
        self.assertEqual(self.writes, [])

    def test_scoped_schedule_check_mode_skips_readback_without_writing(self):
        self.setUp()
        self.records[0].update(name=CONFORMANCE_NAME,
                               playbook="platform/playbooks/collect-service-conformance.yml")
        code, output = self.run_play(selection=[CONFORMANCE_NAME], check_mode=True,
                                     semaphore_allow_scoped_schedule="true")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.writes, [])
        self.assertIn("schedule publication enabled for one selected template", output)

        self.setUp()
        code, output = self.run_play(controller_wrapper=True, selection=["Deploy NetBox"],
                                     check_mode=True, semaphore_allow_scoped_schedule="true")
        self.assertNotEqual(code, 0)
        self.assertIn("Scoped schedule publication requires one existing (Dev) template", output)
        self.assertEqual(self.requests, [])

    def test_invalid_scope_refuses_before_network(self):
        for selection in ([], "all", [NAME, NAME], ["missing"]):
            with self.subTest(selection=selection):
                code, _ = self.run_play(selection)
                self.assertNotEqual(code, 0)
                self.assertEqual(self.requests, [])

    def test_ambiguous_missing_and_wrong_bindings_refuse_before_write(self):
        for change in ("duplicate", "missing", "repository", "playbook"):
            with self.subTest(change=change):
                self.setUp()
                if change == "duplicate":
                    self.records.append(copy.deepcopy(TEMPLATE))
                elif change == "missing":
                    self.records.pop(0)
                elif change == "repository":
                    self.records[0]["repository_id"] = 1
                else:
                    self.records[0]["playbook"] = "unrelated.yml"
                code, _ = self.run_play(_all_templates=[SURVEY_DECLARATION])
                self.assertNotEqual(code, 0)
                self.assertEqual(self.writes, [])

    def test_repository_branch_drift_refuses_before_write(self):
        self.repositories[1]["git_branch"] = "main"
        code, output = self.run_play(_all_templates=[SURVEY_DECLARATION])
        self.assertNotEqual(code, 0)
        self.assertIn("differs from repositories.yml", output)
        self.assertEqual(self.writes, [])

    def test_success_response_without_saved_survey_fails_readback(self):
        type(self).ignore_write = True
        code, output = self.run_play(_all_templates=[SURVEY_DECLARATION])
        self.assertNotEqual(code, 0)
        self.assertIn("Scoped publication readback failed", output)

    def test_lost_detail_only_setting_fails_readback(self):
        self.records[0]["description"] = "preserve this setting"
        type(self).drop_setting = True
        code, output = self.run_play(_all_templates=[SURVEY_DECLARATION])
        self.assertNotEqual(code, 0)
        self.assertIn("Scoped publication readback failed", output)

    def test_controller_rejects_https_destination_override_before_network(self):
        code, output = self.run_play(controller_wrapper=True, _semaphore_url="https://collector.example.test")
        self.assertNotEqual(code, 0)
        # Refused by name in the wrapper's first play, before its own loopback check.
        self.assertIn("Refusing to run: _semaphore_url set from outside the playbook", output)
        self.assertEqual(self.requests, [])

    def test_controller_refuses_create_bindings_on_survey_update(self):
        code, output = self.run_play(controller_wrapper=True,
                                     semaphore_allow_scoped_create="false", semaphore_project_id="2")
        self.assertNotEqual(code, 0)
        self.assertIn("accepted only for one-template creation", output)
        self.assertEqual(self.requests, [])

    def test_controller_refuses_main_bound_template_creation(self):
        code, output = self.run_play(controller_wrapper=True,
                                     selection=["Deploy NetBox"], semaphore_allow_scoped_create="true")
        self.assertNotEqual(code, 0)
        self.assertIn("one declared (Dev) template", output)
        self.assertEqual(self.requests, [])

    def test_denied_runtime_read_is_named_and_secret_free(self):
        type(self).deny_secret = True
        code, output = self.run_play(_all_templates=[SURVEY_DECLARATION])
        self.assertNotEqual(code, 0)
        self.assertIn("Runtime Semaphore access is unavailable", output)
        self.assertEqual(self.writes, [])

    def test_public_cleartext_refuses_before_authentication(self):
        code, _ = self.run_play(_semaphore_url="http://semaphore.example.test", _all_templates=[SURVEY_DECLARATION])
        self.assertNotEqual(code, 0)
        self.assertEqual(self.requests, [])


def _dev_branch_declarations():
    """Base templates whose generated (Dev) variant takes a service_branch survey."""
    declarations = yaml.safe_load((ROOT / "platform/semaphore/templates.yml").read_text())["templates"]
    return [
        template for template in declarations
        if template.get("dev_variant")
        and any(survey["name"] == "service_branch" for survey in template.get("survey_vars", []))
    ]


def _dev_branch_slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower())


def _make_case(base):
    """One Dev-branch survey case: publish the (Dev) variant and check the saved survey."""
    def case(self):
        surveys = base.get("survey_vars", [])
        name = base["name"] + " (Dev)"
        self.records[0].update(name=name, repository_id=5, playbook=base["playbook"],
                               survey_vars=copy.deepcopy(surveys))
        expected = copy.deepcopy(surveys)
        branch = next(v for v in expected if v["name"] == "service_branch")
        self.assertEqual(branch["default_value"], "main")
        branch.update(default_value="dev",
                      description="Target branch for this Dev-bound template (use dev for reviewed Dev code)")
        code, output = self.run_play(selection=[name])
        self.assertEqual(code, 0, output)
        self.assertEqual(len(self.template_payloads), 1)
        self.assertEqual(self.template_payloads[0]["survey_vars"], expected)

    case.__name__ = f"test_dev_branch_survey_preserved_{_dev_branch_slug(base['name'])}"
    return case


# One test method per declaration, so pytest-xdist spreads the (slow, one-ansible-run-each) cases.
_DEV_BRANCH_CASES = [_make_case(base) for base in _dev_branch_declarations()]
_DEV_BRANCH_NAMES = [case.__name__ for case in _DEV_BRANCH_CASES]
assert len(set(_DEV_BRANCH_NAMES)) == len(_DEV_BRANCH_NAMES), "Dev-branch survey test names collide"
for _case in _DEV_BRANCH_CASES:
    setattr(ScopedPublicationTests, _case.__name__, _case)


if __name__ == "__main__":
    unittest.main()
