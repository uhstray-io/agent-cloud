"""Exact-head Dev merge guard tests; mutations are counted at the fake boundary."""

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/merge-when-green.py"
SPEC = importlib.util.spec_from_file_location("merge_when_green", SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)

WORKFLOW_PATH = SCRIPT.parents[1] / guard.WORKFLOW
CURRENT_WORKFLOW = WORKFLOW_PATH.read_bytes()
PRE_PARTITION_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-pre-partition.txt").read_bytes()
INTERMEDIATE_PARTITIONED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-python-partition.txt").read_bytes()

# The workflow as it stood before the Agentgateway job was split out of Python core.
PARTITIONED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-playbook-safety-partition.txt").read_bytes()

# The workflow as it stood before the Node pi provider job was added.
AGW_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-agw-partition.txt").read_bytes()

# The workflow as it stood before the Rust (console) job was added.
NODE_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-node-partition.txt").read_bytes()

# The workflow as it stood before the Python Playbook Runs job was split out of Python core.
CONSOLE_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-console-partition.txt").read_bytes()

# The workflow as it stood before the Node pi provider job was removed (the provider moved to the harness repo).
RUNS_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-runs-partition.txt").read_bytes()

# The workflow as it stood before ruff was pinned in Static Analysis.
PI_MOVED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-pi-moved.txt").read_bytes()

# The workflow as it stood before the Version job was added (ruff pinned).
RUFF_PINNED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-ruff-pinned.txt").read_bytes()

# The workflow as it stood before the Python jobs installed with uv (Version job added).
VERSIONED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-versioned.txt").read_bytes()

# The workflow as it stood before every job was pinned to ubuntu-24.04 (uv, on ubuntu-latest).
UV_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-uv.txt").read_bytes()

# The workflow as it stood before the six Python jobs became one eight-shard matrix job.
RUNNER_PINNED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-runner-pinned.txt").read_bytes()

# The workflow as it stood before Bash Tests installed bats from its pinned release.
SHARDED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-sharded.txt").read_bytes()

# The workflow dev held before the change detector and the retired jobs were removed (bats-pinned).
BATS_PINNED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-bats-pinned.txt").read_bytes()

# The workflow dev held until the Rust (tests) job was added (retired: no change detector, no Rust (tests)).
RETIRED_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-retired.txt").read_bytes()

# The workflow dev held until the Rust (tests) job installed the locked Python environment.
RUST_TESTS_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-rust-tests.txt").read_bytes()

# The workflow dev held until the shellcheck pin; the predecessor of the shellcheck-pinned transition.
RUST_ANSIBLE_WORKFLOW = Path(__file__).with_name("fixtures").joinpath(
    "lint-and-test-rust-ansible.txt").read_bytes()


def _blob_sha(source):
    return hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()


assert _blob_sha(PRE_PARTITION_WORKFLOW) == guard.PRE_PARTITION_WORKFLOW_BLOB_SHA
assert _blob_sha(INTERMEDIATE_PARTITIONED_WORKFLOW) == "29020efdaa1747bd2dc42d4c6468a96e676d8b4b"
assert _blob_sha(PARTITIONED_WORKFLOW) == guard.PARTITIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(AGW_WORKFLOW) == guard.AGW_PARTITIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(NODE_WORKFLOW) == guard.NODE_PARTITIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(CONSOLE_WORKFLOW) == guard.CONSOLE_PARTITIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(RUNS_WORKFLOW) == guard.RUNS_PARTITIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(PI_MOVED_WORKFLOW) == guard.PI_MOVED_WORKFLOW_BLOB_SHA
assert _blob_sha(RUFF_PINNED_WORKFLOW) == guard.RUFF_PINNED_WORKFLOW_BLOB_SHA
assert _blob_sha(VERSIONED_WORKFLOW) == guard.VERSIONED_WORKFLOW_BLOB_SHA
assert _blob_sha(UV_WORKFLOW) == guard.UV_WORKFLOW_BLOB_SHA
assert _blob_sha(RUNNER_PINNED_WORKFLOW) == guard.RUNNER_PINNED_WORKFLOW_BLOB_SHA
assert _blob_sha(SHARDED_WORKFLOW) == guard.SHARDED_WORKFLOW_BLOB_SHA
assert _blob_sha(BATS_PINNED_WORKFLOW) == guard.BATS_PINNED_WORKFLOW_BLOB_SHA
assert _blob_sha(RETIRED_WORKFLOW) == guard.RETIRED_WORKFLOW_BLOB_SHA
assert _blob_sha(RUST_TESTS_WORKFLOW) == guard.RUST_TESTS_WORKFLOW_BLOB_SHA
assert _blob_sha(RUST_ANSIBLE_WORKFLOW) == guard.RUST_ANSIBLE_WORKFLOW_BLOB_SHA
assert _blob_sha(CURRENT_WORKFLOW) == guard.SHELLCHECK_PINNED_WORKFLOW_BLOB_SHA
# The on-disk workflow carries exactly one Version job; the policy-drift tests below depend on it.
assert CURRENT_WORKFLOW.count(b"\n    name: Version\n") == 1

HEAD = "a" * 40
BASE = "b" * 40
PR = 532


def make_budget(prs, files, transition=False, start="v0.14.0"):
    # The shape semver.release_budget returns; warn and full follow its R6 rule.
    limit_prs, limit_files = guard.semver.LIMIT_PRS, guard.semver.LIMIT_FILES
    return {"from": start, "main_ref": "origin/main", "dev_ref": "e" * 40, "prs": prs, "files": files,
            "limits": {"prs": limit_prs, "files": limit_files},
            "remaining": {"prs": limit_prs - prs, "files": limit_files - files},
            "warn": prs * 5 >= limit_prs * 4 or files * 5 >= limit_files * 4,
            "full": prs > limit_prs or files > limit_files, "transition": transition}


def set_budget(api, before, after, transition=False):
    # before and after are (pull requests, files) pairs.
    api.budget_before = make_budget(*before, transition=transition)
    api.budget_after = make_budget(*after, transition=transition)


class FakeGitHub:
    def __init__(self):
        self.calls = []
        self.merge_calls = []
        self.dev_tip = "e" * 40
        self.budget_dev_sha = None
        self.budget_before = make_budget(prs=5, files=20)
        self.budget_after = make_budget(prs=6, files=21)
        self.budget_calls = []
        self.drift = (0, [])
        self.drift_calls = []
        self.pr = {
            "number": PR, "state": "open", "draft": False, "merged": False,
            "base": {"ref": "dev", "sha": BASE, "repo": {"full_name": guard.REPO}},
            "head": {"sha": HEAD, "repo": {"full_name": guard.REPO}},
            "user": {"login": "author"}, "title": "feat: x",
        }
        self.files = ["docs/change.md"]
        self.reviews = [{"user": {"login": "reviewer"}, "state": "APPROVED",
                         "commit_id": HEAD, "submitted_at": "2026-10-10T12:00:00Z",
                         "html_url": "https://github.com/uhstray-io/agent-cloud/pull/532#pullrequestreview-1"}]
        self.threads = []
        self.comments = [{"id": 1, "body": "Addressed in this review."}]
        self.jobs = {}
        self.extra_jobs = []
        self.runs = [{"id": 900, "workflow_id": 7, "run_number": 4, "run_attempt": 1,
                      "head_sha": HEAD, "event": "pull_request", "path": guard.WORKFLOW + "@refs/pull/532/merge",
                      "pull_requests": [{"number": PR}],
                      "status": "completed", "conclusion": "success"}]
        for index, name in enumerate(sorted(guard.EXPECTED)):
            expected = guard.required_jobs(self.files)[name]
            conclusion = "success" if expected else "skipped"
            self.jobs[name] = {"name": name, "status": "completed", "conclusion": conclusion,
                               "check_run_url": f"https://api.github.com/repos/{guard.REPO}/check-runs/{index + 1}"}
        self.checks = [
            {"id": i + 1, "name": name, "head_sha": HEAD, "status": "completed",
             "conclusion": job["conclusion"], "html_url": f"https://github.com/checks/{i + 1}",
             "app": {"slug": "github-actions"}}
            for i, (name, job) in enumerate(sorted(self.jobs.items()))
        ]
        self.file_pages = None
        self.check_pages = None
        # Both review passes, posted on this head (scripts/merge-when-green.py REVIEW_PASS_STATUSES).
        self.statuses = [{"context": context, "state": "success", "created_at": "2026-10-10T11:00:00Z",
                          "description": "no findings"} for context in guard.REVIEW_PASS_STATUSES]
        self.status_pages = None
        self.thread_page_info = {"hasNextPage": False, "endCursor": None}
        self.workflow_sources = {
            BASE: CURRENT_WORKFLOW,
            HEAD: CURRENT_WORKFLOW,
        }
        self.tree_overrides = {}
        # A kept review (--kept-review-from): the PR's commits and the comparison of the earlier commit with HEAD.
        self.pr_commits = [{"sha": HEAD}]
        self.compare = None
        # GitHub.kept_history: None is case (a); a dict is case (b); a Refusal is raised.
        self.history = None
        self.history_calls = []

    def api(self, endpoint, fields=()):
        self.calls.append((endpoint, tuple(fields)))
        if endpoint.startswith(f"repos/{guard.REPO}/contents/{guard.WORKFLOW}?ref="):
            sha = endpoint.rsplit("=", 1)[1]
            source = self.workflow_sources[sha]
            blob_sha = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()
            return {"type": "file", "path": guard.WORKFLOW, "encoding": "base64", "size": len(source),
                    "sha": blob_sha, "content": base64.encodebytes(source).decode()}
        if endpoint.startswith(f"repos/{guard.REPO}/git/commits/"):
            sha = endpoint.rsplit("/", 1)[1]
            return {"sha": sha, "tree": {"sha": "c" * 40 if sha == BASE else "d" * 40}}
        if endpoint.startswith(f"repos/{guard.REPO}/git/trees/"):
            tree_sha = endpoint.rsplit("/", 1)[1]
            source = self.workflow_sources[BASE if tree_sha == "c" * 40 else HEAD]
            blob_sha = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()
            return self.tree_overrides.get(tree_sha, {
                "sha": tree_sha, "truncated": False,
                "tree": [{"path": guard.WORKFLOW, "mode": "100644", "type": "blob",
                          "sha": blob_sha, "size": len(source)}],
            })
        if endpoint == f"repos/{guard.REPO}/pulls/{PR}":
            return self.pr
        if endpoint == f"repos/{guard.REPO}/pulls/{PR}/files":
            page = int(dict(fields)["page"])
            return self.file_pages[page - 1] if self.file_pages is not None else [
                {"filename": filename, "status": "modified"} for filename in self.files
            ]
        if endpoint == f"repos/{guard.REPO}/pulls/{PR}/reviews":
            return self.reviews
        if endpoint == f"repos/{guard.REPO}/issues/{PR}/comments":
            return self.comments
        if endpoint == f"repos/{guard.REPO}/commits/{HEAD}/check-runs":
            page = int(dict(fields)["page"])
            batch = self.check_pages[page - 1] if self.check_pages is not None else self.checks
            total = sum(map(len, self.check_pages)) if self.check_pages is not None else len(self.checks)
            return {"total_count": total, "check_runs": batch}
        if endpoint == f"repos/{guard.REPO}/commits/{HEAD}/statuses":
            page = int(dict(fields)["page"])
            pages = self.status_pages or [self.statuses]
            return pages[page - 1] if page <= len(pages) else []
        if endpoint.startswith(f"repos/{guard.REPO}/actions/runs?"):
            page = int(dict(fields)["page"])
            return {"total_count": len(self.runs), "workflow_runs": self.runs if page == 1 else []}
        if endpoint == f"repos/{guard.REPO}/actions/runs/900/jobs?filter=latest":
            jobs = list(self.jobs.values()) + self.extra_jobs
            return {"total_count": len(jobs), "jobs": jobs}
        if endpoint == "graphql":
            return {"data": {"repository": {"pullRequest": {"reviewThreads": {
                "nodes": self.threads, "pageInfo": self.thread_page_info,
            }}}}}
        if endpoint == f"repos/{guard.REPO}/git/ref/heads/dev":
            return {"ref": "refs/heads/dev", "object": {"sha": self.dev_tip, "type": "commit"}}
        if endpoint == f"repos/{guard.REPO}/pulls/{PR}/commits":
            return self.pr_commits
        if endpoint.startswith(f"repos/{guard.REPO}/compare/"):
            return self.compare
        raise AssertionError(endpoint)

    @property
    def workflow_source(self):
        return self.workflow_sources[BASE]

    @workflow_source.setter
    def workflow_source(self, value):
        self.workflow_sources[BASE] = value
        self.workflow_sources[HEAD] = value

    def set_legacy_partition_transition(self):
        self.workflow_sources[BASE] = PRE_PARTITION_WORKFLOW
        self.workflow_sources[HEAD] = PARTITIONED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_partition_transition(self):
        self.workflow_sources[BASE] = PARTITIONED_WORKFLOW
        self.workflow_sources[HEAD] = AGW_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_node_transition(self):
        self.workflow_sources[BASE] = AGW_WORKFLOW
        self.workflow_sources[HEAD] = NODE_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_console_transition(self):
        self.workflow_sources[BASE] = NODE_WORKFLOW
        self.workflow_sources[HEAD] = CONSOLE_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_runs_transition(self):
        self.workflow_sources[BASE] = CONSOLE_WORKFLOW
        self.workflow_sources[HEAD] = RUNS_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_pi_moved_transition(self):
        self.workflow_sources[BASE] = RUNS_WORKFLOW
        self.workflow_sources[HEAD] = PI_MOVED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_ruff_pinned_transition(self):
        self.workflow_sources[BASE] = PI_MOVED_WORKFLOW
        self.workflow_sources[HEAD] = RUFF_PINNED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_versioned_transition(self):
        self.workflow_sources[BASE] = RUFF_PINNED_WORKFLOW
        self.workflow_sources[HEAD] = VERSIONED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_uv_transition(self):
        self.workflow_sources[BASE] = VERSIONED_WORKFLOW
        self.workflow_sources[HEAD] = UV_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_runner_pinned_transition(self):
        self.workflow_sources[BASE] = UV_WORKFLOW
        self.workflow_sources[HEAD] = RUNNER_PINNED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_sharded_transition(self):
        self.workflow_sources[BASE] = RUNNER_PINNED_WORKFLOW
        self.workflow_sources[HEAD] = SHARDED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_bats_pinned_transition(self):
        self.workflow_sources[BASE] = SHARDED_WORKFLOW
        self.workflow_sources[HEAD] = BATS_PINNED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_retired_transition(self):
        self.workflow_sources[BASE] = BATS_PINNED_WORKFLOW
        self.workflow_sources[HEAD] = RETIRED_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_rust_tests_transition(self):
        self.workflow_sources[BASE] = RETIRED_WORKFLOW
        self.workflow_sources[HEAD] = RUST_TESTS_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_rust_ansible_transition(self):
        self.workflow_sources[BASE] = RUST_TESTS_WORKFLOW
        self.workflow_sources[HEAD] = RUST_ANSIBLE_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_shellcheck_transition(self):
        self.workflow_sources[BASE] = RUST_ANSIBLE_WORKFLOW
        self.workflow_sources[HEAD] = CURRENT_WORKFLOW
        self.files = [guard.WORKFLOW]

    def set_partition_baseline(self):
        self.workflow_sources[BASE] = PARTITIONED_WORKFLOW
        self.workflow_sources[HEAD] = PARTITIONED_WORKFLOW
        self.files = []

    def corrupt_blob(self, sha):
        original = self.api

        def changed(endpoint, fields=()):
            result = original(endpoint, fields)
            if endpoint.startswith(f"repos/{guard.REPO}/contents/"):
                result["sha"] = sha
            return result

        self.api = changed

    def corrupt_content(self, field, value):
        original = self.api

        def changed(endpoint, fields=()):
            result = original(endpoint, fields)
            if endpoint.startswith(f"repos/{guard.REPO}/contents/"):
                result[field] = value
            return result

        self.api = changed

    def move_dev_after_two_reads(self):
        # Both validations read GitHub's dev at the tip the budget counts; the third read, just before the merge
        # call, sees dev moved. Returns the list of reads, so a test can assert the third one happened.
        original, reads = self.api, []

        def moving(endpoint, fields=()):
            if endpoint == f"repos/{guard.REPO}/git/ref/heads/dev":
                reads.append(endpoint)
                sha = self.dev_tip if len(reads) <= 2 else "f" * 40
                return {"ref": "refs/heads/dev", "object": {"sha": sha, "type": "commit"}}
            return original(endpoint, fields)

        self.api = moving
        return reads

    def merge(self, pr, sha, title):
        self.merge_calls.append(["gh", "pr", "merge", str(pr), "--repo", guard.REPO,
                                 "--merge", "--match-head-commit", sha, "--body", title])
        self.pr["merged"] = True

    def release_budget(self, extra_files):
        self.budget_calls.append(list(extra_files))
        return (self.budget_dev_sha or self.dev_tip, self.budget_before, self.budget_after)

    def dev_drift(self, number, head_sha, dev_sha):
        self.drift_calls.append((number, head_sha, dev_sha))
        return self.drift

    def kept_history(self, kept_sha, head_sha, dev_sha):
        self.history_calls.append((kept_sha, head_sha, dev_sha))
        if isinstance(self.history, guard.Refusal):
            raise self.history
        return self.history


def run_refusal(test, api, expected="", *extra):
    with contextlib.redirect_stderr(io.StringIO()) as stderr:
        result = guard.main(["--pr", str(PR), "--head", HEAD, "--merge", "--feedback-addressed", *extra], api)
    test.assertEqual(result, 1)
    test.assertEqual(api.merge_calls, [])
    if expected:
        test.assertIn(expected, stderr.getvalue())


@contextlib.contextmanager
def receipt_file(verdict, reviewer):
    receipt = {"repository": guard.REPO, "pr": PR, "head_sha": HEAD, "reviewer": reviewer,
               "session": "review-session-1", "verdict": verdict, "evidence": "review-notes.md"}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8") as source:
        json.dump(receipt, source)
        source.flush()
        yield source.name


class MergeGuardTests(unittest.TestCase):
    def test_read_only_validation_passes_without_merging(self):
        api = FakeGitHub()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_explicit_merge_revalidates_and_uses_one_expected_sha(self):
        api = FakeGitHub()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD, "--merge", "--feedback-addressed"], api), 0)
        self.assertEqual(api.merge_calls, [["gh", "pr", "merge", str(PR), "--repo", guard.REPO,
                                            "--merge", "--match-head-commit", HEAD, "--body", "feat: x"]])
        self.assertEqual(sum(endpoint == f"repos/{guard.REPO}/pulls/{PR}" for endpoint, _ in api.calls), 5)

    def test_stale_head_refuses_without_merge(self):
        api = FakeGitHub()
        api.pr["head"]["sha"] = "b" * 40
        run_refusal(self, api, "match --head")

    def test_missing_running_failing_and_unconditional_skipped_jobs_refuse(self):
        changes = [
            (lambda api: api.jobs.pop("Python (1/8)"), "Missing expected Actions jobs"),
            (lambda api: api.jobs.pop("Python (8/8)"), "Missing expected Actions jobs"),
            (lambda api: api.jobs.pop("Rust (console)"), "Missing expected Actions jobs"),
            (lambda api: api.jobs["Rust (console)"].update(conclusion="failure"), "Rust (console) is failure"),
            (lambda api: api.jobs["Rust (console)"].update(conclusion="skipped"), "was skipped"),
            (lambda api: api.jobs.pop("Version"), "Missing expected Actions jobs"),
            (lambda api: api.jobs["Version"].update(conclusion="failure"), "Version is failure"),
            (lambda api: api.jobs["Version"].update(conclusion="skipped"), "was skipped"),
            (lambda api: api.jobs.pop("Python (2/8)"), "Missing expected Actions jobs"),
            (lambda api: api.jobs["Python (2/8)"].update(conclusion="failure"),
             "Python (2/8) is failure"),
            (lambda api: api.jobs["Python (2/8)"].update(conclusion="cancelled"), "is cancelled"),
            (lambda api: api.jobs["Python (2/8)"].update(conclusion="skipped"), "was skipped"),
            (lambda api: api.jobs["Python (3/8)"].update(
                status="in_progress", conclusion=None), "incomplete"),
            (lambda api: api.jobs["Python (3/8)"].update(
                conclusion="cancelled"), "is cancelled"),
            (lambda api: api.jobs["Python (3/8)"].update(
                conclusion="skipped"), "was skipped"),
            (lambda api: api.jobs["Python (4/8)"].update(
                status="in_progress", conclusion=None), "incomplete"),
            (lambda api: api.jobs["Python (4/8)"].update(
                conclusion="cancelled"), "is cancelled"),
            (lambda api: api.jobs["Python (4/8)"].update(
                conclusion="skipped"), "was skipped"),
            (lambda api: api.jobs["Bash Tests"].update(status="in_progress", conclusion=None), "incomplete"),
            (lambda api: api.jobs["Security Scan"].update(conclusion="failure"), "failure"),
            (lambda api: api.jobs["Static Analysis"].update(conclusion="skipped"), "was skipped"),
        ]
        for change, message in changes:
            with self.subTest(message=message):
                api = FakeGitHub()
                change(api)
                by_name = {check["name"]: check for check in api.checks}
                for name, job in api.jobs.items():
                    by_name[name]["conclusion"] = job["conclusion"]
                    by_name[name]["status"] = job["status"]
                run_refusal(self, api, message)

    def test_exact_partition_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_partition_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_legacy_pre_partition_to_playbook_safety_transition_is_still_allowed(self):
        api = FakeGitHub()
        api.set_legacy_partition_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_playbook_safety_partition_unchanged_is_still_allowed(self):
        api = FakeGitHub()
        api.workflow_source = PARTITIONED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_identical_credential_safe_partition_is_allowed(self):
        api = FakeGitHub()
        api.set_partition_baseline()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_partitioned_workflow_is_accepted_for_later_prs(self):
        api = FakeGitHub()
        api.workflow_source = PARTITIONED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_agentgateway_partition_unchanged_passes_the_workflow_check(self):
        # The workflow-change check alone accepts an unchanged Agentgateway partition. This fake still
        # supplies the jobs added after it, which a real run of that workflow never has; see the next test.
        api = FakeGitHub()
        api.workflow_source = AGW_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_agentgateway_partition_pr_without_the_later_jobs_is_refused(self):
        # What happens live to a pull request opened that long ago: its workflow runs none of the jobs
        # added since (Rust (console) among them), so the required-job gate refuses it until it merges dev.
        api = FakeGitHub()
        api.workflow_source = AGW_WORKFLOW
        api.jobs.pop("Rust (console)")
        run_refusal(self, api, "Missing expected Actions jobs")

    def test_node_partition_unchanged_passes_the_workflow_check(self):
        # The workflow-change check alone accepts an unchanged Node partition. This fake still
        # supplies a Rust (console) job, which a real run of that workflow never has; see the next test.
        api = FakeGitHub()
        api.workflow_source = NODE_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_node_partition_pr_without_the_rust_console_job_is_refused(self):
        # What happens live to a pull request opened before the transition: its workflow runs no
        # Rust (console) job, so the required-job gate refuses it until it merges dev.
        api = FakeGitHub()
        api.workflow_source = NODE_WORKFLOW
        api.jobs.pop("Rust (console)")
        run_refusal(self, api, "Missing expected Actions jobs")

    def test_node_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = NODE_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Node pi provider partition may only remain byte-identical")

    def test_console_partition_unchanged_passes_the_workflow_check(self):
        # The workflow-change check alone accepts an unchanged console partition. This fake still
        # supplies a Python Playbook Runs job, which a real run of that workflow never has; see the next test.
        api = FakeGitHub()
        api.workflow_source = CONSOLE_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_console_partition_pr_without_the_playbook_runs_job_is_refused(self):
        # What happens live to a pull request opened before the transition: its workflow runs no
        # Python Playbook Runs job, so the required-job gate refuses it until it merges dev.
        api = FakeGitHub()
        api.workflow_source = CONSOLE_WORKFLOW
        api.jobs.pop("Python (2/8)")
        run_refusal(self, api, "Missing expected Actions jobs")

    def test_console_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = CONSOLE_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Rust console partition may only remain byte-identical")

    def test_runs_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = RUNS_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Playbook Runs partition may only remain byte-identical")

    def test_runs_partition_pr_still_running_the_node_job_is_refused(self):
        # What happens live to a pull request opened before the pi provider moved out: its workflow still
        # runs the Node pi provider job, which the gate no longer knows, so it refuses until it merges dev.
        api = FakeGitHub()
        api.workflow_source = RUNS_WORKFLOW
        api.extra_jobs = [{"name": "Node pi provider", "status": "completed", "conclusion": "success",
                           "check_run_url": f"https://api.github.com/repos/{guard.REPO}/check-runs/99"}]
        run_refusal(self, api, "Unknown or duplicate Actions job")

    def test_pi_moved_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = PI_MOVED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Pi-moved workflow may only remain byte-identical")

    def test_ruff_pinned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = RUFF_PINNED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Ruff-pinned workflow may only remain byte-identical")

    def test_agentgateway_to_node_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_node_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_agentgateway_to_node_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_node_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_node_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_node_transition_or_node_baseline_is_accepted(self):
        cases = [
            ("agentgateway to node with extra byte", lambda api: (
                api.set_node_transition(),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW + b"# extra\n"))),
            ("partitioned base to node head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PARTITIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW))),
            ("pre-partition base to node head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PRE_PARTITION_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW))),
            ("node base to agentgateway head", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW))),
            ("node base to partitioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PARTITIONED_WORKFLOW))),
            ("node base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW))),
            ("node base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW + b"# extra\n"))),
            ("agentgateway base to node head with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW + b"# extra\n"))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api)

    def test_node_to_console_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_console_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_node_to_console_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_console_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_console_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_console_transition_or_console_baseline_is_accepted(self):
        cases = [
            ("node to console with extra byte", lambda api: (
                api.set_console_transition(),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW + b"# extra\n"))),
            ("partitioned base to console head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PARTITIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("pre-partition base to console head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PRE_PARTITION_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("agentgateway base to console head", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("node base to console head with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW + b"# extra\n"))),
            ("node base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("console base to node head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW))),
            ("console base to agentgateway head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW))),
            ("console base to partitioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PARTITIONED_WORKFLOW))),
            ("console base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("console base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW + b"# extra\n"))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api)

    def test_console_to_playbook_runs_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_runs_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_console_to_playbook_runs_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_runs_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_runs_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_playbook_runs_transition_or_runs_baseline_is_accepted(self):
        cases = [
            ("console to runs with extra byte", lambda api: (
                api.set_runs_transition(),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW + b"# extra\n"))),
            ("node base to runs head", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("agentgateway base to runs head", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("partitioned base to runs head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PARTITIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("pre-partition base to runs head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PRE_PARTITION_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("console base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("runs base to console head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("runs base to node head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, NODE_WORKFLOW))),
            ("runs base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("runs base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW + b"# extra\n"))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api)

    def test_runs_to_pi_moved_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_pi_moved_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_runs_to_pi_moved_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_pi_moved_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_pi_moved_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_pi_moved_transition_or_pi_moved_baseline_is_accepted(self):
        cases = [
            ("runs to pi-moved with extra byte", lambda api: (
                api.set_pi_moved_transition(),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW + b"# extra\n"))),
            ("console base to pi-moved head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW))),
            ("node base to pi-moved head", lambda api: (
                api.workflow_sources.__setitem__(BASE, NODE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW))),
            ("runs base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW))),
            ("pi-moved base to runs head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PI_MOVED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNS_WORKFLOW))),
            ("pi-moved base to console head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PI_MOVED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CONSOLE_WORKFLOW))),
            ("pi-moved base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, PI_MOVED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW))),
            ("pi-moved base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PI_MOVED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW + b"# extra\n"))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api)

    def test_pi_moved_to_ruff_pinned_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_ruff_pinned_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_pi_moved_to_ruff_pinned_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_ruff_pinned_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_ruff_pinned_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_ruff_pinned_transition_or_ruff_pinned_baseline_is_accepted(self):
        cases = [
            ("pi-moved to ruff-pinned with extra byte", lambda api: (
                api.set_ruff_pinned_transition(),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW + b"# extra\n"))),
            ("runs base to ruff-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW))),
            ("console base to ruff-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CONSOLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW))),
            ("ruff-pinned base to pi-moved head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUFF_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PI_MOVED_WORKFLOW))),
            ("ruff-pinned base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUFF_PINNED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW))),
            ("ruff-pinned base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUFF_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW + b"# extra\n"))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api)

    def test_ruff_pinned_to_versioned_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_versioned_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_ruff_pinned_to_versioned_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_versioned_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_versioned_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_versioned_transition_or_versioned_baseline_is_accepted(self):
        cases = [
            ("ruff-pinned to versioned with extra byte", lambda api: (
                api.set_versioned_transition(),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed ruff-pinned workflow"),
            ("pi-moved base to versioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PI_MOVED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW)),
             "Workflow head is not the exact reviewed pi-moved workflow"),
            ("runs base to versioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW)),
             "Workflow head is not the exact reviewed Playbook Runs partition"),
            ("versioned base to ruff-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, VERSIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUFF_PINNED_WORKFLOW)),
             "Workflow head is not the exact reviewed versioned workflow"),
            ("versioned base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, VERSIONED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("versioned base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, VERSIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed versioned workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_versioned_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = VERSIONED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_versioned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = VERSIONED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Versioned workflow may only remain byte-identical")

    def test_versioned_to_uv_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_uv_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_versioned_to_uv_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_uv_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_uv_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_uv_transition_or_uv_baseline_is_accepted(self):
        cases = [
            ("versioned to uv with extra byte", lambda api: (
                api.set_uv_transition(),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed versioned workflow"),
            ("ruff-pinned base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUFF_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed ruff-pinned workflow"),
            ("uv base to versioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, UV_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW)),
             "Workflow head is not the exact reviewed uv workflow"),
            ("uv base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, UV_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("uv base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, UV_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed uv workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_bats_pinned_to_retired_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_retired_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_bats_pinned_to_retired_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_retired_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_retired_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_retired_transition_or_retired_baseline_is_accepted(self):
        cases = [
            ("bats-pinned to retired with extra byte", lambda api: (
                api.set_retired_transition(),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed bats-pinned workflow"),
            ("retired base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed retired workflow"),
            ("retired base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("retired base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed retired workflow"),
            ("retired base to versioned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, VERSIONED_WORKFLOW)),
             "Workflow head is not the exact reviewed retired workflow"),
            ("retired base to runner-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW)),
             "Workflow head is not the exact reviewed retired workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_retired_to_rust_tests_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_rust_tests_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_retired_to_rust_tests_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_rust_tests_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_rust_tests_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_rust_tests_transition_or_rust_tests_baseline_is_accepted(self):
        cases = [
            ("retired to rust-tests with extra byte", lambda api: (
                api.set_rust_tests_transition(),
                api.workflow_sources.__setitem__(HEAD, RUST_TESTS_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed retired workflow"),
            ("retired base with extra byte to rust-tests", lambda api: (
                api.set_rust_tests_transition(),
                api.workflow_sources.__setitem__(BASE, RETIRED_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("rust-tests base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_TESTS_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("rust-tests base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_TESTS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUST_TESTS_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed Rust-tests workflow"),
            ("rust-tests base to retired head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_TESTS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW)),
             "Workflow head is not the exact reviewed Rust-tests workflow"),
            ("rust-tests base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_TESTS_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed Rust-tests workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_rust_tests_to_rust_ansible_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_rust_ansible_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_rust_tests_to_rust_ansible_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_rust_ansible_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_rust_ansible_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_rust_ansible_transition_or_rust_ansible_baseline_is_accepted(self):
        cases = [
            ("rust-tests to rust-ansible with extra byte", lambda api: (
                api.set_rust_ansible_transition(),
                api.workflow_sources.__setitem__(HEAD, CURRENT_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed Rust-tests workflow"),
            ("rust-tests to rust-ansible base with extra byte", lambda api: (
                api.set_rust_ansible_transition(),
                api.workflow_sources.__setitem__(BASE, RUST_TESTS_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("rust-ansible base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("rust-ansible base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_ANSIBLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUST_ANSIBLE_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed Rust-ansible workflow"),
            ("rust-ansible base to rust-tests head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_ANSIBLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUST_TESTS_WORKFLOW)),
             "Workflow head is not the exact reviewed Rust-ansible workflow"),
            ("rust-ansible base to retired head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_ANSIBLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW)),
             "Workflow head is not the exact reviewed Rust-ansible workflow"),
            ("rust-ansible base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUST_ANSIBLE_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed Rust-ansible workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_rust_ansible_to_shellcheck_pinned_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_shellcheck_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_rust_ansible_to_shellcheck_pinned_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_shellcheck_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_shellcheck_transition()
        api.files = []
        run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_shellcheck_transition()
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"},
                           {"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "one modified record")

    def test_only_exact_shellcheck_pinned_transition_or_shellcheck_pinned_baseline_is_accepted(self):
        cases = [
            ("rust-ansible to shellcheck-pinned with extra byte", lambda api: (
                api.set_shellcheck_transition(),
                api.workflow_sources.__setitem__(HEAD, CURRENT_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed Rust-ansible workflow"),
            ("rust-ansible to shellcheck-pinned base with extra byte", lambda api: (
                api.set_shellcheck_transition(),
                api.workflow_sources.__setitem__(BASE, RUST_ANSIBLE_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("shellcheck-pinned base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW + b"# extra\n")),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("shellcheck-pinned base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, CURRENT_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed shellcheck-pinned workflow"),
            ("shellcheck-pinned base to rust-ansible head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUST_ANSIBLE_WORKFLOW)),
             "Workflow head is not the exact reviewed shellcheck-pinned workflow"),
            ("shellcheck-pinned base to rust-tests head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUST_TESTS_WORKFLOW)),
             "Workflow head is not the exact reviewed shellcheck-pinned workflow"),
            ("shellcheck-pinned base to retired head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RETIRED_WORKFLOW)),
             "Workflow head is not the exact reviewed shellcheck-pinned workflow"),
            ("shellcheck-pinned base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, CURRENT_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed shellcheck-pinned workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_shellcheck_pinned_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = CURRENT_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_uv_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = UV_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_rust_tests_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = RUST_TESTS_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_rust_ansible_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = RUST_ANSIBLE_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_rust_ansible_job_installs_the_locked_python_environment_at_the_repository_root(self):
        # Playbook-tier Rust tests run ansible-playbook. The job's default directory is platform/tests,
        # so the install step names the repository root, where pyproject.toml, uv.lock and collections/ are.
        text = CURRENT_WORKFLOW.decode()
        job = text[text.index("\n  rust-tests:\n"):text.index("\n  rust-console:\n")]
        setup = "      - uses: astral-sh/setup-uv@v10.3.3\n        with:\n          version: \"0.11.17\"\n"
        step_name = "      - name: Install the locked Python environment and Ansible collections\n"
        assert job.count(setup) == 1
        assert job.count(step_name) == 1
        step = job[job.index(step_name):job.index("      - name: Install Rust 1.96\n")]
        assert job.index(setup) < job.index(step_name)
        assert "\n        working-directory: .\n" in step
        assert "\n          uv sync --locked\n" in step
        assert "\n          echo \"$PWD/.venv/bin\" >> \"$GITHUB_PATH\"\n" in step
        assert "\n          uv run --locked ansible-galaxy collection install -r collections/requirements.yml\n" in step

    def test_retired_workflow_head_without_the_rust_tests_job_is_refused(self):
        # A pull request still on the retired workflow runs no Rust (tests) job, so the required-job gate refuses it.
        api = FakeGitHub()
        api.workflow_source = RETIRED_WORKFLOW
        api.jobs.pop("Rust (tests)")
        run_refusal(self, api, "Missing expected Actions jobs: Rust (tests)")

    def test_uv_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = UV_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "uv workflow may only remain byte-identical")

    def test_uv_to_runner_pinned_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_runner_pinned_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_uv_to_runner_pinned_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_runner_pinned_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_runner_pinned_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_runner_pinned_transition_or_baseline_is_accepted(self):
        cases = [
            ("uv to runner-pinned with extra byte", lambda api: (
                api.set_runner_pinned_transition(),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed uv workflow"),
            ("versioned base to runner-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, VERSIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW)),
             "Workflow head is not the exact reviewed versioned workflow"),
            ("runner-pinned base to uv head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNNER_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, UV_WORKFLOW)),
             "Workflow head is not the exact reviewed runner-pinned workflow"),
            ("runner-pinned base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNNER_PINNED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("runner-pinned base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNNER_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed runner-pinned workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_runner_pinned_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = RUNNER_PINNED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_runner_pinned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = RUNNER_PINNED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Runner-pinned workflow may only remain byte-identical")

    def test_runner_pinned_and_current_workflows_pin_every_job_to_ubuntu_24_04(self):
        for source in (RUNNER_PINNED_WORKFLOW, CURRENT_WORKFLOW):
            text = source.decode()
            assert text.count("\n    runs-on: ubuntu-24.04\n") == text.count("\n    runs-on: ")
            assert "\n    runs-on: ubuntu-latest\n" not in text

    def test_runner_pinned_to_sharded_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_sharded_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_runner_pinned_to_sharded_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_sharded_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_sharded_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_sharded_transition_or_baseline_is_accepted(self):
        cases = [
            ("runner-pinned to sharded with extra byte", lambda api: (
                api.set_sharded_transition(),
                api.workflow_sources.__setitem__(HEAD, SHARDED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed runner-pinned workflow"),
            ("uv base to sharded head", lambda api: (
                api.workflow_sources.__setitem__(BASE, UV_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, SHARDED_WORKFLOW)),
             "Workflow head is not the exact reviewed uv workflow"),
            ("sharded base to runner-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, SHARDED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, RUNNER_PINNED_WORKFLOW)),
             "Workflow head is not the exact reviewed sharded workflow"),
            ("sharded base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, SHARDED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, SHARDED_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("sharded base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, SHARDED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, SHARDED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed sharded workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_sharded_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = SHARDED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_sharded_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = SHARDED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Sharded workflow may only remain byte-identical")

    def test_sharded_to_bats_pinned_transition_is_allowed(self):
        api = FakeGitHub()
        api.set_bats_pinned_transition()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_sharded_to_bats_pinned_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_bats_pinned_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_bats_pinned_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_only_exact_bats_pinned_transition_or_baseline_is_accepted(self):
        cases = [
            ("sharded to bats-pinned with extra byte", lambda api: (
                api.set_bats_pinned_transition(),
                api.workflow_sources.__setitem__(HEAD, BATS_PINNED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed sharded workflow"),
            ("runner-pinned base to bats-pinned head", lambda api: (
                api.workflow_sources.__setitem__(BASE, RUNNER_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, BATS_PINNED_WORKFLOW)),
             "Workflow head is not the exact reviewed runner-pinned workflow"),
            ("bats-pinned base to sharded head", lambda api: (
                api.workflow_sources.__setitem__(BASE, BATS_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, SHARDED_WORKFLOW)),
             "Workflow head is not the exact reviewed bats-pinned workflow"),
            ("bats-pinned base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, BATS_PINNED_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, BATS_PINNED_WORKFLOW)),
             "Workflow base is outside the exact pre-partition or reviewed partition states"),
            ("bats-pinned base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, BATS_PINNED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, BATS_PINNED_WORKFLOW + b"# extra\n")),
             "Workflow head is not the exact reviewed bats-pinned workflow"),
        ]
        for label, change, message in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                change(api)
                run_refusal(self, api, message)

    def test_bats_pinned_workflow_unchanged_passes_the_workflow_check(self):
        api = FakeGitHub()
        api.workflow_source = BATS_PINNED_WORKFLOW
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(api.merge_calls, [])

    def test_bats_pinned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = BATS_PINNED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Bats-pinned workflow may only remain byte-identical")

    def test_bash_tests_installs_bats_from_its_pinned_commit_not_apt(self):
        for source in (BATS_PINNED_WORKFLOW, CURRENT_WORKFLOW):
            text = source.decode()
            bats_job = text[text.index("\n  bats:\n"):text.index("\n  rego:\n")]
            assert "--branch v1.10.0 https://github.com/bats-core/bats-core.git" in bats_job
            assert "= f7defb94362f2053a3e73d13086a167448ea9133" in bats_job  # the tag's commit
            assert "apt-get install -y -qq parallel" in bats_job
            assert "apt-get install -y -qq bats" not in bats_job

    def test_sharded_workflow_names_one_python_matrix_job_and_the_guard_its_eight_legs(self):
        # The policy check compares the literal `name:` line; job evidence compares check-run names.
        guard.check_workflow_policy(SHARDED_WORKFLOW, sharded=True)
        guard.check_workflow_policy(BATS_PINNED_WORKFLOW, sharded=True)
        guard.check_workflow_policy(RETIRED_WORKFLOW, sharded=True, retired=True)
        guard.check_workflow_policy(RUST_TESTS_WORKFLOW, sharded=True, retired=True, rust_tests=True)
        guard.check_workflow_policy(CURRENT_WORKFLOW, sharded=True, retired=True, rust_tests=True)
        for source in (SHARDED_WORKFLOW, BATS_PINNED_WORKFLOW, RETIRED_WORKFLOW, RUST_TESTS_WORKFLOW,
                       CURRENT_WORKFLOW):
            assert source.count(b"\n    name: Python (${{ matrix.shard }}/8)\n") == 1
            assert b"shard: [1, 2, 3, 4, 5, 6, 7, 8]" in source
        assert tuple(f"Python ({k}/8)" for k in range(1, 9)) == guard.PYTHON_SHARDS
        assert set(guard.PYTHON_SHARDS) <= guard.EXPECTED
        assert not {"Python core", "Python NetBox", "Python Semaphore"} & guard.EXPECTED
        assert all(guard.required_jobs([])[name] for name in guard.PYTHON_SHARDS)

    def test_a_pr_still_running_the_six_named_python_jobs_is_refused(self):
        # A pull request opened before the transition runs no shard jobs until it merges dev.
        api = FakeGitHub()
        api.jobs["Python core"] = dict(api.jobs.pop("Python (1/8)"), name="Python core")
        run_refusal(self, api, "Unknown or duplicate Actions job")

    def test_retired_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = RETIRED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Retired workflow may only remain byte-identical")

    def test_rust_tests_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = RUST_TESTS_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Rust-tests workflow may only remain byte-identical")

    def test_shellcheck_pinned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Shellcheck-pinned workflow may only remain byte-identical")

    def test_ruff_pinned_pr_without_the_version_job_is_refused(self):
        # What happens live to a pull request opened before the transition: its workflow runs no
        # Version job, so the required-job gate refuses it until it merges dev.
        api = FakeGitHub()
        api.workflow_source = RUFF_PINNED_WORKFLOW
        api.jobs.pop("Version")
        run_refusal(self, api, "Missing expected Actions jobs: Version")

    def test_only_exact_transition_or_partitioned_baseline_is_accepted(self):
        cases = [
            ("unsupported base", lambda api: api.workflow_sources.__setitem__(BASE, b"other")),
            ("extra candidate byte", lambda api: api.workflow_sources.__setitem__(
                HEAD, AGW_WORKFLOW + b"# extra\n")),
            ("reverse transition", lambda api: (api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                                                  api.workflow_sources.__setitem__(HEAD, PARTITIONED_WORKFLOW))),
            ("reverse to pre-partition", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, PRE_PARTITION_WORKFLOW))),
            ("skip the playbook safety state", lambda api: (
                api.workflow_sources.__setitem__(BASE, PRE_PARTITION_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW))),
            ("agentgateway base with extra byte", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW + b"# extra\n"),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW))),
            ("agentgateway base to different head", lambda api: (
                api.workflow_sources.__setitem__(BASE, AGW_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW + b"# extra\n"))),
            ("playbook safety base to edited head", lambda api: (
                api.workflow_sources.__setitem__(BASE, PARTITIONED_WORKFLOW),
                api.workflow_sources.__setitem__(HEAD, AGW_WORKFLOW + b"# extra\n"))),
            ("old baseline unchanged", lambda api: (api.workflow_sources.__setitem__(BASE, PRE_PARTITION_WORKFLOW),
                                                      api.workflow_sources.__setitem__(HEAD, PRE_PARTITION_WORKFLOW))),
        ]
        for label, change in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                api.set_partition_transition()
                change(api)
                run_refusal(self, api)

    def test_intermediate_partition_is_rejected_as_base_or_head(self):
        cases = (
            ("intermediate head", PRE_PARTITION_WORKFLOW, INTERMEDIATE_PARTITIONED_WORKFLOW),
            ("intermediate base", INTERMEDIATE_PARTITIONED_WORKFLOW, AGW_WORKFLOW),
            ("intermediate head after playbook safety", PARTITIONED_WORKFLOW, INTERMEDIATE_PARTITIONED_WORKFLOW),
        )
        for label, base, head in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                api.set_partition_transition()
                api.workflow_sources[BASE] = base
                api.workflow_sources[HEAD] = head
                run_refusal(self, api)

    def test_partition_transition_requires_one_modified_workflow_record(self):
        for status, previous in (("renamed", "old-workflow.yml"), ("added", None),
                                 ("removed", None), ("copied", None), ("modified", "old-workflow.yml")):
            with self.subTest(status=status, previous=previous):
                api = FakeGitHub()
                api.set_partition_transition()
                api.file_pages = [[{"filename": guard.WORKFLOW, "status": status,
                                    **({"previous_filename": previous} if previous else {})}]]
                run_refusal(self, api, "one modified record")
        api = FakeGitHub()
        api.set_partition_transition()
        api.files = []
        run_refusal(self, api, "one modified record")

    def test_partitioned_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = PARTITIONED_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Credential-safe partition may only remain byte-identical")

    def test_agentgateway_baseline_rejects_misleading_workflow_change_record(self):
        api = FakeGitHub()
        api.workflow_source = AGW_WORKFLOW
        api.file_pages = [[{"filename": guard.WORKFLOW, "status": "modified"}]]
        run_refusal(self, api, "Agentgateway partition may only remain byte-identical")

    def test_agentgateway_job_must_succeed_and_be_present_exactly_once(self):
        api = FakeGitHub()
        api.jobs["Python (4/8)"].update(conclusion="failure")
        next(check for check in api.checks if check["name"] == "Python (4/8)")["conclusion"] = "failure"
        run_refusal(self, api, "Python (4/8) is failure")

        api = FakeGitHub()
        api.jobs.pop("Python (4/8)")
        run_refusal(self, api, "Missing expected Actions jobs")

        api = FakeGitHub()
        api.extra_jobs = [dict(api.jobs["Python (4/8)"])]
        run_refusal(self, api, "Unknown or duplicate Actions job")

        api = FakeGitHub()
        next(check for check in api.checks if check["name"] == "Python (4/8)")["head_sha"] = "f" * 40
        run_refusal(self, api, "missing, stale, or incomplete")

    def test_partition_job_must_succeed_even_when_the_aggregate_run_is_green(self):
        api = FakeGitHub()
        api.jobs["Python (3/8)"].update(conclusion="failure")
        next(check for check in api.checks if check["name"] == "Python (3/8)")["conclusion"] = "failure"
        run_refusal(self, api, "Python (3/8) is failure")

    def test_duplicate_partition_job_refuses_even_when_both_are_green(self):
        api = FakeGitHub()
        api.extra_jobs = [dict(api.jobs["Python (3/8)"])]
        run_refusal(self, api, "Unknown or duplicate Actions job")

    def test_stale_partition_check_run_refuses_even_when_job_is_green(self):
        api = FakeGitHub()
        next(check for check in api.checks if check["name"] == "Python (3/8)")["head_sha"] = "f" * 40
        run_refusal(self, api, "missing, stale, or incomplete")

    def test_other_workflow_path_changes_refuse(self):
        api = FakeGitHub()
        api.files = [".github/workflows/other.yml"]
        run_refusal(self, api, "another protected workflow path")

    def test_release_scripts_refuse_because_they_run_with_a_write_token(self):
        for path in guard.RELEASE_SCRIPTS:
            with self.subTest(path=path):
                api = FakeGitHub()
                api.files = [path]
                run_refusal(self, api, "release script that runs with a write token")

    def test_invalid_live_title_refuses(self):
        for title in ("Feat: x", "frobnicate: x", "feat: x\n", "", None, 7):
            with self.subTest(title=title):
                api = FakeGitHub()
                api.pr["title"] = title
                run_refusal(self, api, "not a Conventional Commits title")

    def test_title_edited_after_a_green_version_run_is_refused_at_merge(self):
        api = FakeGitHub()
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        api.pr["title"] = "Feat: x"
        run_refusal(self, api, "not a Conventional Commits title")

    def test_pinned_workflow_blob_tree_and_mode_evidence_fail_closed(self):
        cases = [
            ("blob SHA", lambda api: api.corrupt_blob("e" * 40)),
            ("size", lambda api: api.corrupt_content("size", 1)),
            ("path", lambda api: api.corrupt_content("path", "elsewhere.yml")),
            ("encoding", lambda api: api.corrupt_content("encoding", "utf-8")),
            ("base64", lambda api: api.corrupt_content("content", "%%%")),
            ("truncated", lambda api: api.tree_overrides.update({"d" * 40: {
                "sha": "d" * 40, "truncated": True, "tree": []}})),
            ("mode", lambda api: api.tree_overrides.update({"d" * 40: {
                "sha": "d" * 40, "truncated": False,
                "tree": [{"path": guard.WORKFLOW, "mode": "100755", "type": "blob",
                          "sha": hashlib.sha1(
                              b"blob " + str(len(api.workflow_sources[HEAD])).encode() + b"\0"
                              + api.workflow_sources[HEAD]).hexdigest(),
                          "size": len(api.workflow_sources[HEAD])}]}})),
        ]
        for label, corrupt in cases:
            with self.subTest(label=label):
                api = FakeGitHub()
                corrupt(api)
                run_refusal(self, api)

    def test_workflow_status_is_required_and_rename_evidence_is_rejected(self):
        for record in ({"filename": guard.WORKFLOW},
                       {"filename": guard.WORKFLOW, "status": "renamed"},
                       {"filename": "other.yml", "status": "renamed", "previous_filename": guard.WORKFLOW}):
            with self.subTest(record=record):
                api = FakeGitHub()
                api.set_partition_transition()
                api.file_pages = [[record]]
                run_refusal(self, api)

    def test_every_expected_job_is_required_on_every_pull_request(self):
        expected = {"Static Analysis", "Security Scan", *(f"Python ({k}/8)" for k in range(1, 9)),
                    "Bash Tests", "Rego Tests", "Unit Tests", "Rust (console)", "Rust (tests)", "Version"}
        self.assertEqual(guard.EXPECTED, expected)
        for files in ([], [guard.WORKFLOW], ["docs/change.md"]):
            with self.subTest(files=files):
                self.assertEqual(guard.required_jobs(files), dict.fromkeys(expected, True))
    def test_pr_base_and_head_movement_during_validation_refuse(self):
        def moving_api(field, api):
            original = api.api
            reads = 0

            def moving(endpoint, fields=()):
                nonlocal reads
                if endpoint == f"repos/{guard.REPO}/pulls/{PR}":
                    reads += 1
                    if reads == 2:
                        if field == "base":
                            api.pr["base"]["sha"] = "e" * 40
                        else:
                            api.pr["head"]["sha"] = "f" * 40
                return original(endpoint, fields)

            return moving

        for field in ("base", "head"):
            with self.subTest(field=field):
                api = FakeGitHub()
                api.api = moving_api(field, api)
                run_refusal(self, api, "match --head" if field == "head"
                            else "moved while collecting")

    def test_pr_base_movement_between_merge_validations_refuses(self):
        api = FakeGitHub()
        api.workflow_sources["e" * 40] = api.workflow_sources[BASE]
        original = api.api
        reads = 0

        def moving(endpoint, fields=()):
            nonlocal reads
            if endpoint == f"repos/{guard.REPO}/pulls/{PR}":
                reads += 1
                if reads == 3:
                    api.pr["base"]["sha"] = "e" * 40
            return original(endpoint, fields)

        api.api = moving
        run_refusal(self, api, "moved between merge-gate validations")

    def test_paginated_changed_files_are_used_for_path_evidence(self):
        api = FakeGitHub()
        api.file_pages = [[{"filename": f"docs/{n}.md", "status": "modified"} for n in range(100)],
                          [{"filename": ".github/workflows/other.yml", "status": "modified"}]]
        run_refusal(self, api, "PR changes another protected workflow path")
        self.assertTrue(any(dict(fields).get("page") == "2" for endpoint, fields in api.calls
                            if endpoint.endswith("/files")))
    def test_renamed_away_workflow_path_remains_in_changed_file_evidence(self):
        api = FakeGitHub()
        api.file_pages = [[{"filename": "docs/moved.md", "status": "renamed",
                            "previous_filename": ".github/workflows/other.yml"}]]
        run_refusal(self, api, "PR changes another protected workflow path")
    def test_renamed_files_require_a_valid_previous_filename(self):
        for previous_filename in ("missing", None, "", 42):
            with self.subTest(previous_filename=previous_filename):
                api = FakeGitHub()
                file = {"filename": "docs/moved.md", "status": "renamed"}
                if previous_filename != "missing":
                    file["previous_filename"] = previous_filename
                api.file_pages = [[file]]
                run_refusal(self, api, "Changed-file rename evidence is incomplete")

    def test_exact_head_commit_status_failure_refuses_and_coderabbit_is_optional(self):
        api = FakeGitHub()
        api.statuses = [
            {"context": "ci/build", "state": "failure", "created_at": "2026-10-10T12:00:00Z"},
            {"context": "CodeRabbit", "state": "error", "created_at": "2026-10-10T12:01:00Z"},
        ] + api.statuses
        run_refusal(self, api, "Latest commit status is not successful")
        api.statuses[0]["state"] = "success"
        self.assertTrue(guard.validate(api, PR, HEAD, None))

    def test_each_review_pass_status_is_required_on_the_exact_head(self):
        for context in guard.REVIEW_PASS_STATUSES:
            with self.subTest(missing=context):
                api = FakeGitHub()
                api.statuses = [status for status in api.statuses if status["context"] != context]
                run_refusal(self, api, f"Review-pass commit status missing on this head: {context}")

    def test_the_review_pass_refusal_names_the_command_that_posts_it(self):
        api = FakeGitHub()
        api.statuses = []
        run_refusal(self, api, f"gh api repos/{guard.REPO}/statuses/{HEAD} -f state=success -f context=simplify")
        run_refusal(self, api, "context=security-review")

    def test_a_review_pass_status_with_no_finding_refuses(self):
        for description in ("", "   ", guard.REVIEW_PASS_PLACEHOLDER, None):
            with self.subTest(description=description):
                api = FakeGitHub()
                next(s for s in api.statuses if s["context"] == "simplify")["description"] = description
                run_refusal(self, api, "Review-pass commit status simplify carries no finding")

    def test_the_newest_review_pass_status_decides(self):
        api = FakeGitHub()
        older = next(s for s in api.statuses if s["context"] == "simplify")
        newer = dict(older, description=guard.REVIEW_PASS_PLACEHOLDER, created_at="2026-10-10T13:00:00Z")
        api.statuses = [newer] + api.statuses
        run_refusal(self, api, "carries no finding")

    def test_commit_statuses_are_paginated_and_latest_state_wins(self):
        api = FakeGitHub()
        api.status_pages = [
            [{"context": "ci/build", "state": "success", "created_at": "2026-10-10T12:01:00Z"}
             for _ in range(100)],
            [{"context": "ci/build", "state": "failure", "created_at": "2026-10-10T12:00:00Z"}] + api.statuses,
        ]
        self.assertTrue(guard.validate(api, PR, HEAD, None))
        self.assertTrue(any(dict(fields).get("page") == "2" for endpoint, fields in api.calls
                            if endpoint.endswith("/statuses")))

    def test_exact_head_check_runs_are_paginated_and_unknown_runs_refuse(self):
        api = FakeGitHub()
        api.check_pages = [api.checks + [dict(api.checks[0], id=i + 1000) for i in range(88)],
                           [dict(api.checks[0], id=2000)]]
        run_refusal(self, api, "Unknown or stale")
        self.assertTrue(any(dict(fields).get("page") == "2" for endpoint, fields in api.calls
                            if endpoint.endswith("check-runs")))

    def test_completed_coderabbit_check_run_passes_and_other_external_runs_refuse(self):
        api = FakeGitHub()
        coderabbit = {"id": 3000, "name": "CodeRabbit", "head_sha": HEAD, "status": "completed",
                      "conclusion": "success", "app": {"slug": "coderabbitai"}}
        api.checks = api.checks + [coderabbit]
        self.assertTrue(guard.validate(api, PR, HEAD, None))
        api.checks[-1] = dict(coderabbit, conclusion="neutral")  # review limit reached
        self.assertTrue(guard.validate(api, PR, HEAD, None))
        api.checks[-1] = dict(coderabbit, conclusion="skipped")  # PR over its file limit
        self.assertTrue(guard.validate(api, PR, HEAD, None))
        for override in ({"conclusion": "failure"}, {"status": "in_progress", "conclusion": None},
                         {"app": {"slug": "other-app"}, "conclusion": "skipped"},
                         {"app": {"slug": "other-app"}}, {"app": None}, {"app": "coderabbitai"}):
            api.checks[-1] = dict(coderabbit, **override)
            run_refusal(self, api, "Unknown external check policy: CodeRabbit")

    def test_successful_dependabot_config_check_passes_and_other_dependabot_runs_refuse(self):
        api = FakeGitHub()
        config_check = {"id": 3001, "name": ".github/dependabot.yml", "head_sha": HEAD,
                        "status": "completed", "conclusion": "success", "app": {"slug": "dependabot"}}
        api.checks = api.checks + [config_check]
        self.assertTrue(guard.validate(api, PR, HEAD, None))
        for override in ({"conclusion": "failure"}, {"conclusion": "neutral"},
                         {"status": "in_progress", "conclusion": None}, {"status": "in_progress"},
                         {"name": "Dependabot updates"}, {"app": {"slug": "dependabot-preview"}},
                         {"app": None}, {"app": "dependabot"}):
            api.checks[-1] = dict(config_check, **override)
            run_refusal(self, api, "Unknown external check policy")

    def test_queued_rerun_supersedes_an_older_successful_workflow_run(self):
        api = FakeGitHub()
        api.runs.append({**api.runs[0], "id": 901, "run_number": 4, "run_attempt": 2,
                         "status": "queued", "conclusion": None})
        run_refusal(self, api, "Latest workflow run 901 is queued")

    def test_unassociated_workflow_run_is_not_used_as_pr_evidence(self):
        api = FakeGitHub()
        api.runs[0]["pull_requests"] = []
        run_refusal(self, api, "Unknown or non-PR workflow")

    def test_stale_review_cannot_approve_the_expected_head(self):
        api = FakeGitHub()
        api.reviews[0]["commit_id"] = "b" * 40
        run_refusal(self, api, "No independent approval")

    def test_equal_timestamp_latest_review_verdict_wins_in_api_order(self):
        api = FakeGitHub()
        api.reviews.append({"user": {"login": "reviewer"}, "state": "CHANGES_REQUESTED",
                            "commit_id": HEAD, "submitted_at": api.reviews[0]["submitted_at"]})
        run_refusal(self, api, "changes-requested")

    def test_structured_sol_receipt_can_supply_final_head_approval(self):
        api = FakeGitHub()
        api.reviews = []
        with receipt_file("APPROVED", "GPT-6.1 Sol") as path:
            evidence = guard.validate(api, PR, HEAD, path)
        self.assertTrue(evidence["receipt"])
        self.assertEqual(evidence["approval"], "receipt")
        self.assertEqual(api.merge_calls, [])

    def test_changes_requested_review_and_unresolved_outdated_threads_refuse(self):
        api = FakeGitHub()
        api.reviews.append({"user": {"login": "reviewer"}, "state": "CHANGES_REQUESTED",
                            "commit_id": HEAD, "submitted_at": "2026-10-10T13:00:00Z"})
        run_refusal(self, api, "changes-requested")
        api = FakeGitHub()
        api.threads = [{"id": "thread-1", "isResolved": False, "isOutdated": True}]
        run_refusal(self, api, "unresolved review thread")

    def test_review_threads_require_boolean_pagination_and_resolution_fields(self):
        invalid = [
            ({}, []),
            ({"hasNextPage": None, "endCursor": None}, []),
            ({"hasNextPage": True, "endCursor": None}, []),
            ({"hasNextPage": False, "endCursor": None}, [{"id": "thread-1"}]),
            ({"hasNextPage": False, "endCursor": None}, [{"id": "thread-1", "isResolved": "false"}]),
        ]
        for page_info, threads in invalid:
            with self.subTest(page_info=page_info, threads=threads):
                api = FakeGitHub()
                api.thread_page_info = page_info
                api.threads = threads
                run_refusal(self, api, "Review-thread")

    def test_workflow_policy_drift_refuses_before_merge(self):
        changed = b"name: Changed\non:\n  pull_request:\n    branches: [dev]\n"
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, partitioned=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, agw=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, node=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, console=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, runs=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, pi_moved=True)
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, versioned=True)

    def test_each_policy_state_requires_exactly_its_own_job_set(self):
        guard.check_workflow_policy(PARTITIONED_WORKFLOW, partitioned=True)
        guard.check_workflow_policy(AGW_WORKFLOW, agw=True)
        guard.check_workflow_policy(NODE_WORKFLOW, node=True)
        guard.check_workflow_policy(CONSOLE_WORKFLOW, console=True)
        guard.check_workflow_policy(RUNS_WORKFLOW, runs=True)
        guard.check_workflow_policy(RUFF_PINNED_WORKFLOW, pi_moved=True)
        guard.check_workflow_policy(RUNNER_PINNED_WORKFLOW, versioned=True)
        guard.check_workflow_policy(SHARDED_WORKFLOW, sharded=True)
        guard.check_workflow_policy(RETIRED_WORKFLOW, sharded=True, retired=True)
        guard.check_workflow_policy(RUST_TESTS_WORKFLOW, sharded=True, retired=True, rust_tests=True)
        guard.check_workflow_policy(CURRENT_WORKFLOW, sharded=True, retired=True, rust_tests=True)
        for label, source, kwargs in (
            ("agentgateway workflow read as playbook safety", AGW_WORKFLOW, {"partitioned": True}),
            ("playbook safety workflow read as agentgateway", PARTITIONED_WORKFLOW, {"agw": True}),
            ("agentgateway workflow read as node", AGW_WORKFLOW, {"node": True}),
            ("node workflow read as agentgateway", NODE_WORKFLOW, {"agw": True}),
            ("node workflow read as console", NODE_WORKFLOW, {"console": True}),
            ("console workflow read as node", CONSOLE_WORKFLOW, {"node": True}),
            ("console workflow read as runs", CONSOLE_WORKFLOW, {"runs": True}),
            ("runs workflow read as console", RUNS_WORKFLOW, {"console": True}),
            ("runs workflow read as pi-moved", RUNS_WORKFLOW, {"pi_moved": True}),
            ("pi-moved workflow read as runs", PI_MOVED_WORKFLOW, {"runs": True}),
            ("agentgateway job renamed", AGW_WORKFLOW.replace(
                b"name: Python Agentgateway", b"name: Python Agw", 1), {"agw": True}),
            ("node job renamed", NODE_WORKFLOW.replace(
                b"name: Node pi provider", b"name: Node pi", 1), {"node": True}),
            ("rust console job renamed", CONSOLE_WORKFLOW.replace(
                b"name: Rust (console)", b"name: Rust console", 1), {"console": True}),
            ("playbook runs job renamed", RUNS_WORKFLOW.replace(
                b"name: Python Playbook Runs", b"name: Python Runs", 1), {"runs": True}),
            ("playbook runs job renamed after the move", RUFF_PINNED_WORKFLOW.replace(
                b"name: Python Playbook Runs", b"name: Python Runs", 1), {"pi_moved": True}),
            ("ruff-pinned workflow read as versioned", RUFF_PINNED_WORKFLOW, {"versioned": True}),
            ("versioned workflow read as pi-moved", RUNNER_PINNED_WORKFLOW, {"pi_moved": True}),
            ("version job renamed", RETIRED_WORKFLOW.replace(
                b"    name: Version\n", b"    name: Versioning\n", 1), {"sharded": True, "retired": True}),
            ("runner-pinned workflow read as sharded", RUNNER_PINNED_WORKFLOW, {"sharded": True}),
            ("sharded workflow read as versioned", SHARDED_WORKFLOW, {"versioned": True}),
            ("python matrix job renamed", SHARDED_WORKFLOW.replace(
                b"name: Python (${{ matrix.shard }}/8)", b"name: Python shard", 1), {"sharded": True}),
            ("sharded workflow read as retired", SHARDED_WORKFLOW, {"sharded": True, "retired": True}),
            ("retired workflow read as sharded", RETIRED_WORKFLOW, {"sharded": True}),
            ("rust-tests workflow read as retired", RUST_TESTS_WORKFLOW, {"sharded": True, "retired": True}),
            ("rust-ansible workflow read as retired", CURRENT_WORKFLOW, {"sharded": True, "retired": True}),
            ("retired workflow read as rust-tests", RETIRED_WORKFLOW,
             {"sharded": True, "retired": True, "rust_tests": True}),
            ("rust-tests job renamed", RUST_TESTS_WORKFLOW.replace(
                b"    name: Rust (tests)\n", b"    name: Rust tests\n", 1),
             {"sharded": True, "retired": True, "rust_tests": True}),
            ("rust-ansible job renamed", CURRENT_WORKFLOW.replace(
                b"    name: Rust (tests)\n", b"    name: Rust tests\n", 1),
             {"sharded": True, "retired": True, "rust_tests": True}),
        ):
            with self.subTest(label=label), self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
                guard.check_workflow_policy(source, **kwargs)

    def test_path_gate_drift_refuses_before_merge(self):
        # The unmodified sharded workflow must pass first, so the refusal below can only come from the filter edit.
        guard.check_workflow_policy(SHARDED_WORKFLOW, sharded=True)
        changed = SHARDED_WORKFLOW.replace(
            b"              - '.github/workflows/lint-and-test.yml'\n",
            b"              - '.github/workflows/lint-and-test.yml'\n              - 'platform/services/other/**'\n",
            1,
        )
        with self.assertRaisesRegex(guard.Refusal, "Dev PR workflow changed"):
            guard.check_workflow_policy(changed, sharded=True)

    def test_ambiguous_merge_response_is_read_back_and_never_retried(self):
        api = FakeGitHub()

        def uncertain(_pr, _sha, _title):
            api.merge_calls.append(["gh", "pr", "merge", str(PR), "--repo", guard.REPO,
                                    "--merge", "--match-head-commit", HEAD, "--body", "feat: x"])
            raise guard.Refusal("merge outcome unavailable")

        api.merge = uncertain
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD, "--merge", "--feedback-addressed"], api), 1)
        self.assertEqual(api.merge_calls, [["gh", "pr", "merge", str(PR), "--repo", guard.REPO,
                                            "--merge", "--match-head-commit", HEAD, "--body", "feat: x"]])

    def test_merge_command_carries_the_validated_title_as_its_body(self):
        # The real command, not the fake: the body is one argv element after --match-head-commit.
        seen = []

        def record(command, **_kwargs):
            seen.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(guard.subprocess, "run", record):
            guard.GitHub().merge(PR, HEAD, "fix(api): trim the route")
        self.assertEqual(seen, [["gh", "pr", "merge", str(PR), "--repo", guard.REPO, "--merge",
                                 "--match-head-commit", HEAD, "--body", "fix(api): trim the route"]])

    def test_merge_body_is_the_title_the_final_validation_pass_read(self):
        # The title changes after the first pass and before the merge pass: the merge carries the new, validated title.
        api = FakeGitHub()
        original = api.api
        reads = 0

        def retitled(endpoint, fields=()):
            nonlocal reads
            if endpoint == f"repos/{guard.REPO}/pulls/{PR}":
                reads += 1
                if reads == 3:  # first read of the merge pass
                    api.pr["title"] = "fix: retitled before the merge"
            return original(endpoint, fields)

        api.api = retitled
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD, "--merge", "--feedback-addressed"], api), 0)
        self.assertEqual(api.merge_calls, [["gh", "pr", "merge", str(PR), "--repo", guard.REPO,
                                            "--merge", "--match-head-commit", HEAD,
                                            "--body", "fix: retitled before the merge"]])

    def test_is_test_path_names_what_the_ci_suites_read(self):
        for path in ("platform/tests/test_x.py", "platform/tests/x.bats",
                     "platform/services/caddy/deployment/tests/test_y.py", "conftest.py", "pyproject.toml"):
            with self.subTest(path=path):
                self.assertTrue(guard.is_test_path(path))
        for path in ("README.md", "scripts/merge-when-green.py", "tests.md", "platform/playbooks/deploy.yml", "uv.lock",
                     "platform/services/console/app/src/probe.rs"):
            with self.subTest(path=path):
                self.assertFalse(guard.is_test_path(path))

    def test_every_pytest_testpath_is_a_test_path(self):
        # The guard's rule and pytest's own list must not drift apart.
        config = tomllib.loads((SCRIPT.parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
        for testpath in config["tool"]["pytest"]["ini_options"]["testpaths"]:
            with self.subTest(testpath=testpath):
                self.assertTrue(guard.is_test_path(f"{testpath}/test_x.py"))

    def test_dev_drift_into_test_paths_refuses(self):
        api = FakeGitHub()
        api.drift = (2, ["README.md", "platform/tests/test_x.py"])
        run_refusal(self, api, "change test paths: platform/tests/test_x.py")
        # The remedy names the passes too: merging dev in makes a new head, which needs them again (5.25).
        run_refusal(self, api, "post their statuses (docs/MISTAKES.md 5.25), get the new head reviewed")

    def test_dev_drift_refusal_lists_five_paths_then_counts(self):
        api = FakeGitHub()
        api.drift = (7, [f"platform/tests/test_{index}.py" for index in range(7)])
        run_refusal(self, api, "platform/tests/test_4.py (+2 more)")

    def test_acknowledged_dev_drift_merges(self):
        api = FakeGitHub()
        api.drift = (2, ["platform/tests/test_x.py"])
        self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD, "--merge", "--feedback-addressed",
                                     "--dev-drift-acknowledged"], api), 0)
        self.assertEqual(len(api.merge_calls), 1)

    def test_dev_drift_outside_tests_merges_and_reports(self):
        api = FakeGitHub()
        api.drift = (3, ["README.md"])
        result, out, _err = run_guard(api, "--merge", "--feedback-addressed")
        self.assertEqual(result, 0)
        self.assertIn("DEV: this head lacks 3 commits", out)
        self.assertEqual(len(api.merge_calls), 1)

    def test_dev_drift_is_read_at_the_budget_dev_tip(self):
        api = FakeGitHub()
        api.drift = (1, ["README.md"])
        self.assertEqual(run_guard(api, "--merge", "--feedback-addressed")[0], 0)
        self.assertEqual(api.drift_calls, [(PR, HEAD, api.budget_after["dev_ref"])] * 2)


def run_guard(api, *extra):
    # Read-only unless extra asks for a merge. Returns (exit code, stdout, stderr), so a test can assert the
    # readout and the refusal apart.
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = guard.main(["--pr", str(PR), "--head", HEAD, *extra], api)
    return result, out.getvalue(), err.getvalue()


class ReleaseBudgetTests(unittest.TestCase):
    def test_readout_prints_on_a_passing_read_only_run(self):
        api = FakeGitHub()
        result, out, _err = run_guard(api)
        self.assertEqual(result, 0)
        self.assertIn("BUDGET: after this merge 6/100 pull requests and 21/150 files since v0.14.0", out)
        self.assertEqual(api.merge_calls, [])

    def test_pull_request_limit_refuses_the_hundred_and_first(self):
        api = FakeGitHub()
        set_budget(api, before=(100, 21), after=(101, 21))
        result, _out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("Release full", err)
        self.assertIn("101 pull requests (limit 100)", err)
        set_budget(api, before=(99, 21), after=(100, 21))
        self.assertEqual(run_guard(api)[0], 0)

    def test_new_path_over_the_file_limit_refuses_and_one_hundred_fifty_passes(self):
        api = FakeGitHub()
        set_budget(api, before=(5, 150), after=(6, 151))
        result, _out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("151 changed files (limit 150)", err)
        self.assertIn("may still merge", err)
        set_budget(api, before=(5, 149), after=(6, 150))
        self.assertEqual(run_guard(api)[0], 0)

    def test_a_pull_request_adding_no_new_path_passes_over_the_file_limit(self):
        # R5: a pull request whose files the release already holds may merge past 150 files, up to the PR limit.
        api = FakeGitHub()
        set_budget(api, before=(99, 155), after=(100, 155))
        self.assertEqual(run_guard(api)[0], 0)
        set_budget(api, before=(100, 155), after=(101, 155))
        result, _out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("101 pull requests (limit 100)", err)

    def test_transition_passes_over_both_limits_and_says_so(self):
        api = FakeGitHub()
        set_budget(api, before=(299, 899), after=(300, 900), transition=True)
        result, out, _err = run_guard(api)
        self.assertEqual(result, 0)
        self.assertIn("BUDGET: after this merge 300/100 pull requests and 900/150 files", out)
        self.assertIn("transition: policy 10 R12", out)

    def test_stale_local_dev_refuses(self):
        api = FakeGitHub()
        api.budget_dev_sha = "f" * 40
        result, _out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("is not GitHub's dev", err)
        self.assertEqual(api.merge_calls, [])

    def test_unreadable_github_dev_ref_refuses(self):
        api = FakeGitHub()
        original = api.api

        def unreadable(endpoint, fields=()):
            if endpoint == f"repos/{guard.REPO}/git/ref/heads/dev":
                return {"object": {"sha": "not-a-sha"}}
            return original(endpoint, fields)

        api.api = unreadable
        run_refusal(self, api, "GitHub's dev ref is unreadable")

    def test_a_null_dev_object_before_the_merge_refuses_without_a_traceback(self):
        # The last read before gh pr merge goes through the same reader, so a malformed answer is a refusal.
        api = FakeGitHub()
        original, reads = api.api, []

        def null_late(endpoint, fields=()):
            if endpoint == f"repos/{guard.REPO}/git/ref/heads/dev":
                reads.append(endpoint)
                if len(reads) > 2:
                    return {"ref": "refs/heads/dev", "object": None}
            return original(endpoint, fields)

        api.api = null_late
        run_refusal(self, api, "GitHub's dev ref is unreadable")

    def test_each_changed_path_is_counted_once_by_its_post_change_name(self):
        records = (
            ({"filename": "new.md", "previous_filename": "old.md", "status": "renamed"}, ["new.md"]),
            ({"filename": "gone.md", "status": "removed"}, ["gone.md"]),
        )
        for record, expected in records:
            with self.subTest(status=record["status"]):
                api = FakeGitHub()
                api.file_pages = [[record]]
                self.assertEqual(run_guard(api)[0], 0)
                self.assertEqual(api.budget_calls, [expected])

    def test_readout_prints_before_a_protected_path_refusal(self):
        api = FakeGitHub()
        api.files = ["scripts/semver.py"]
        result, out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("BUDGET: after this merge", out)
        self.assertIn("release script that runs with a write token", err)

    def test_a_budget_refusal_on_a_protected_path_names_the_operator_merge(self):
        # A release-script PR is the operator's to merge whatever the count says, so that answer comes first.
        api = FakeGitHub()
        api.files = ["scripts/semver.py"]
        api.budget_dev_sha = "f" * 40
        result, _out, err = run_guard(api)
        self.assertEqual(result, 1)
        self.assertIn("release script that runs with a write token", err)
        self.assertNotIn("is not GitHub's dev", err)

    def test_dev_moving_after_the_count_refuses_the_merge(self):
        # Both validations count at the tip GitHub reported; a merge into dev before the merge call is refused.
        api = FakeGitHub()
        reads = api.move_dev_after_two_reads()
        run_refusal(self, api, "dev moved after the release budget was counted")
        self.assertEqual(len(reads), 3)


class BudgetAcknowledgedTests(unittest.TestCase):
    # Policy 10 R10: an operator-approved release may go over a limit at dev intake. The flag passes the budget only;
    # every later gate still runs, and the stale-count refusals stay unconditional.
    SUFFIX = " (over the limit: acknowledged by the operator, policy 10 R10)"
    OVER = {"files": ((5, 150), (6, 151)), "pull requests": ((100, 21), (101, 21))}

    def test_over_a_limit_without_the_flag_refuses(self):
        for limit, (before, after) in self.OVER.items():
            with self.subTest(limit=limit):
                api = FakeGitHub()
                set_budget(api, before=before, after=after)
                result, out, err = run_guard(api)
                self.assertEqual(result, 1)
                self.assertIn("Release full", err)
                self.assertNotIn("acknowledged", out)

    def test_with_the_flag_the_budget_passes_and_the_later_gates_still_run(self):
        for limit, (before, after) in self.OVER.items():
            with self.subTest(limit=limit):
                api = FakeGitHub()
                set_budget(api, before=before, after=after)
                api.statuses = [status for status in api.statuses if status["context"] != "simplify"]
                result, out, err = run_guard(api, "--budget-acknowledged")
                self.assertEqual(result, 1)
                self.assertNotIn("Release full", err)
                self.assertIn("Review-pass commit status missing on this head: simplify", err)
                self.assertIn(f"{after[0]}/100 pull requests and {after[1]}/150 files since v0.14.0", out)
                self.assertIn(self.SUFFIX, out)

    def test_with_the_flag_an_over_budget_head_merges_once(self):
        # Both validations in main carry the flag, or the re-read before the merge call would refuse.
        api = FakeGitHub()
        set_budget(api, before=(5, 150), after=(6, 151))
        result, out, _err = run_guard(api, "--merge", "--feedback-addressed", "--budget-acknowledged")
        self.assertEqual(result, 0)
        self.assertEqual(out.count(self.SUFFIX), 2)
        self.assertEqual(len(api.merge_calls), 1)

    def test_with_the_flag_a_stale_local_dev_still_refuses(self):
        api = FakeGitHub()
        set_budget(api, before=(5, 150), after=(6, 151))
        api.budget_dev_sha = "f" * 40
        result, out, err = run_guard(api, "--budget-acknowledged")
        self.assertEqual(result, 1)
        self.assertIn("is not GitHub's dev", err)
        self.assertNotIn("BUDGET", out)
        self.assertEqual(api.merge_calls, [])

    def test_with_the_flag_dev_moving_after_the_count_still_refuses_the_merge(self):
        # The waiver covers the limits only; a merge into dev after the count would leave it, and drift, stale.
        api = FakeGitHub()
        set_budget(api, before=(5, 150), after=(6, 151))
        reads = api.move_dev_after_two_reads()
        run_refusal(self, api, "dev moved after the release budget was counted", "--budget-acknowledged")
        self.assertEqual(len(reads), 3)

    def test_under_the_limit_or_in_the_transition_the_flag_changes_nothing(self):
        # Under R12's transition no limit applies yet, so there is nothing for the operator to acknowledge.
        for case, (before, after, transition) in {"under": ((5, 149), (6, 150), False),
                                                  "transition": ((299, 899), (300, 900), True)}.items():
            with self.subTest(case=case):
                api = FakeGitHub()
                set_budget(api, before=before, after=after, transition=transition)
                plain = run_guard(api)
                self.assertEqual(run_guard(api, "--budget-acknowledged"), plain)
                self.assertNotIn("acknowledged", plain[1])


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def git_out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def commit_file(repo, name, text, subject):
    (Path(repo) / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", subject)


class GitOriginFixture:
    # A bare origin, a seed that pushes to it, and the checkout the guard reads. Mixed into each class that runs git
    # against these repositories; it holds no tests, so a subclass does not rerun another class's.

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.origin, self.seed, self.clone = root / "origin.git", root / "seed", root / "clone"
        # Git hooks export GIT_DIR and its relatives; without this a call would act on the real checkout.
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                   GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "init", "-q", "-b", "main", str(self.seed))
        git(self.seed, "remote", "add", "origin", str(self.origin))
        commit_file(self.seed, "README.md", "base\n", "chore: base")
        git(self.seed, "tag", "v0.1.0")
        git(self.seed, "push", "-q", "origin", "main", "v0.1.0")
        git(self.seed, "checkout", "-q", "-b", "dev")
        commit_file(self.seed, "app.py", "x = 1\n", "fix: x (#1)")
        git(self.seed, "push", "-q", "origin", "dev")
        git(root, "clone", "-q", str(self.origin), str(self.clone))


class ReleaseBudgetGitTests(GitOriginFixture, unittest.TestCase):
    # GitHub.release_budget against real repositories.

    def test_counts_at_the_fetched_dev_tip_and_fetches_again_on_each_call(self):
        github = guard.GitHub(repo_root=self.clone)
        dev_sha, before, after = github.release_budget(["extra.md"])
        self.assertEqual(dev_sha, git_out(self.seed, "rev-parse", "HEAD"))
        self.assertEqual((before["from"], before["prs"], before["files"]), ("v0.1.0", 1, 1))
        self.assertEqual((after["prs"], after["files"]), (2, 2))
        self.assertTrue(after["transition"])

        commit_file(self.seed, "more.py", "y = 2\n", "fix: y (#2)")
        git(self.seed, "push", "-q", "origin", "dev")
        dev_sha, before, _after = github.release_budget([])
        self.assertEqual(dev_sha, git_out(self.seed, "rev-parse", "HEAD"))
        self.assertEqual((before["prs"], before["files"]), (2, 2))

    def test_fetches_main_and_the_release_tags_it_counts_from(self):
        # A carry-over tag cut after the clone was made must reach the count: without the tag refspec the
        # transition would never end, and without the main refspec the release would start at the old tag.
        github = guard.GitHub(repo_root=self.clone)
        self.assertTrue(github.release_budget([])[1]["transition"])
        git(self.seed, "checkout", "-q", "main")
        git(self.seed, "merge", "-q", "--no-ff", "-m", "Merge pull request #2 from uhstray-io/dev", "dev")
        git(self.seed, "tag", guard.semver.TRANSITION_TAG)
        git(self.seed, "push", "-q", "origin", "main", guard.semver.TRANSITION_TAG)
        _dev_sha, before, _after = github.release_budget([])
        self.assertFalse(before["transition"])
        self.assertEqual(before["from"], guard.semver.TRANSITION_TAG)

    def test_a_missing_checkout_refuses_on_the_fetch(self):
        github = guard.GitHub(repo_root=self.origin.parent / "absent")
        with self.assertRaisesRegex(guard.Refusal, "fetching main, dev and the release tags failed"):
            github.release_budget([])


class DevDriftGitTests(GitOriginFixture, unittest.TestCase):
    # GitHub.dev_drift against the same repositories: a pull request head published at refs/pull/7/head, and dev
    # moved on past the commit that head branched from.

    def start_feature(self):
        git(self.seed, "checkout", "-q", "-b", "feature")
        commit_file(self.seed, "feature.py", "z = 3\n", "fix: z (#3)")
        git(self.seed, "push", "-q", "origin", "feature:refs/pull/7/head")
        feature_sha = git_out(self.seed, "rev-parse", "HEAD")
        git(self.seed, "checkout", "-q", "dev")
        (self.seed / "platform" / "tests").mkdir(parents=True)
        commit_file(self.seed, "platform/tests/test_y.py", "def test_y():\n    pass\n", "test: y (#2)")
        git(self.seed, "push", "-q", "origin", "dev")
        dev_sha = git_out(self.seed, "rev-parse", "HEAD")
        github = guard.GitHub(repo_root=self.clone)
        # The budget read fetches dev into the checkout, as it does in a real run.
        self.assertEqual(github.release_budget([])[0], dev_sha)
        return github, feature_sha, dev_sha

    def test_lists_dev_changes_the_head_lacks_and_none_once_the_head_holds_dev(self):
        github, feature_sha, dev_sha = self.start_feature()
        self.assertEqual(github.dev_drift(7, feature_sha, dev_sha), (1, ["platform/tests/test_y.py"]))
        git(self.seed, "checkout", "-q", "feature")
        git(self.seed, "merge", "-q", "--no-ff", "-m", "Merge dev into feature", "dev")
        git(self.seed, "push", "-q", "origin", "feature:refs/pull/7/head")
        merged_sha = git_out(self.seed, "rev-parse", "HEAD")
        self.assertEqual(github.dev_drift(7, merged_sha, dev_sha), (0, []))

    def test_a_test_path_added_in_a_merge_commit_itself_counts(self):
        # An edit made inside a merge on dev, not in any commit it brings in, is still dev's change.
        github, feature_sha, _dev_sha = self.start_feature()
        git(self.seed, "checkout", "-q", "-b", "side", feature_sha + "~1")
        commit_file(self.seed, "side.md", "s\n", "docs: s (#4)")
        git(self.seed, "checkout", "-q", "dev")
        git(self.seed, "merge", "-q", "--no-ff", "--no-commit", "side")
        commit_file(self.seed, "platform/tests/test_merge_only.py", "def test_m():\n    pass\n", "Merge side")
        git(self.seed, "push", "-q", "origin", "dev")
        dev_sha = github.release_budget([])[0]
        self.assertEqual(github.dev_drift(7, feature_sha, dev_sha),
                         (3, ["platform/tests/test_merge_only.py", "platform/tests/test_y.py", "side.md"]))

    def test_a_test_file_renamed_away_on_dev_counts_under_its_old_name(self):
        # The file exists before the head branches, so only dev's rename can list its old path.
        (self.seed / "tests").mkdir()
        commit_file(self.seed, "tests/test_r.py", "def test_r():\n    pass\n", "test: r (#5)")
        github, feature_sha, _dev_sha = self.start_feature()
        git(self.seed, "mv", "tests/test_r.py", "moved_r.py")
        git(self.seed, "commit", "-q", "-m", "chore: move r (#6)")
        git(self.seed, "push", "-q", "origin", "dev")
        dev_sha = github.release_budget([])[0]
        self.assertEqual(github.dev_drift(7, feature_sha, dev_sha),
                         (2, ["moved_r.py", "platform/tests/test_y.py", "tests/test_r.py"]))

    def test_the_head_is_kept_where_no_fetch_refspec_writes(self):
        # A remote branch named pr/7 reaches refs/remotes/origin/pr/7 on any plain fetch; the pinned head must not live
        # there, or that fetch would replace it.
        github, feature_sha, dev_sha = self.start_feature()
        git(self.seed, "push", "-q", "origin", "dev:refs/heads/pr/7")
        self.assertEqual(github.dev_drift(7, feature_sha, dev_sha), (1, ["platform/tests/test_y.py"]))
        git(self.clone, "fetch", "-q", "origin")
        self.assertEqual(git_out(self.clone, "rev-parse", "refs/merge-guard/pull/7"), feature_sha)
        self.assertEqual(git_out(self.clone, "rev-parse", "refs/remotes/origin/pr/7"), dev_sha)

    def test_a_fetched_head_other_than_the_expected_one_refuses(self):
        github, _feature_sha, dev_sha = self.start_feature()
        with self.assertRaisesRegex(guard.Refusal, "is not the expected head"):
            github.dev_drift(7, dev_sha, dev_sha)

    def test_an_unknown_dev_commit_refuses_on_the_count(self):
        github, feature_sha, _dev_sha = self.start_feature()
        with self.assertRaisesRegex(guard.Refusal, "Dev drift: git failed in"):
            github.dev_drift(7, feature_sha, "c" * 40)

    def test_a_missing_checkout_refuses_on_the_pull_request_fetch(self):
        github = guard.GitHub(repo_root=self.origin.parent / "absent")
        with self.assertRaisesRegex(guard.Refusal, "fetching the pull request head failed"):
            github.dev_drift(7, "a" * 40, "b" * 40)


def conversation_comment(comment_id, body, login):
    return {"id": comment_id, "body": body, "user": {"login": login},
            "html_url": f"https://github.com/uhstray-io/agent-cloud/pull/{PR}#issuecomment-{comment_id}"}


def owner_check(login, sha=HEAD):
    return conversation_comment(11, f"owner check: head `{sha}` answers the review round above.\n\nChecked the fix.",
                                login)


RETURN_COMMENT = conversation_comment(10, "review: changes requested\n\nOne finding remains open.", "reviewer")
NO_RETURN_MESSAGE = 'Owner-check receipt: no "review: changes requested" comment on the PR'
NO_OWNER_CHECK_MESSAGE = ('Owner-check receipt: no "owner check:" comment by the PR author naming --head after the '
                          "last review return")


class OwnerCheckReceiptTests(unittest.TestCase):
    """The forms of the "Owner-check receipt" section of plan/development/dev-merge-guard.md, one test each."""

    def owner_api(self, *comments):
        api = FakeGitHub()
        api.reviews = []
        api.comments = list(comments)
        return api

    def assert_refused(self, api, message=NO_OWNER_CHECK_MESSAGE):
        with receipt_file("OWNER_CHECK", "Claude Opus 5.5 owner") as path:
            run_refusal(self, api, message, "--review-receipt", path)

    def test_owner_check_after_return_supplies_final_head_approval(self):
        check_comment = owner_check("author")
        api = self.owner_api(RETURN_COMMENT, check_comment)
        with receipt_file("OWNER_CHECK", "Claude Opus 5.5 owner") as path:
            evidence = guard.validate(api, PR, HEAD, path)
            self.assertEqual(evidence["approval"], "owner-check")
            self.assertEqual(evidence["approvals"], [RETURN_COMMENT["html_url"], check_comment["html_url"]])
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD, "--review-receipt", path], api), 0)
        self.assertIn("approval=owner-check", output.getvalue())
        self.assertEqual(api.merge_calls, [])

    def test_owner_check_without_return_comment_refuses(self):
        self.assert_refused(self.owner_api(owner_check("author")), NO_RETURN_MESSAGE)

    def test_return_comment_without_owner_check_refuses(self):
        self.assert_refused(self.owner_api(RETURN_COMMENT))

    def test_owner_check_naming_another_sha_refuses(self):
        for sha in ("c" * 40, HEAD.upper()):
            with self.subTest(sha=sha):
                self.assert_refused(self.owner_api(RETURN_COMMENT, owner_check("author", sha)))

    def test_owner_check_by_someone_other_than_the_author_refuses(self):
        self.assert_refused(self.owner_api(RETURN_COMMENT, owner_check("someone-else")))

    def test_owner_check_before_the_last_return_refuses(self):
        self.assert_refused(self.owner_api(RETURN_COMMENT, owner_check("author"),
                                           conversation_comment(12, RETURN_COMMENT["body"], "reviewer")))

    def test_owner_check_sha_extended_by_one_hex_character_refuses(self):
        self.assert_refused(self.owner_api(RETURN_COMMENT, owner_check("author", HEAD + "0")))

    def test_owner_check_with_a_comment_lacking_a_login_refuses(self):
        check_comment = owner_check("author")
        del check_comment["user"]
        self.assert_refused(self.owner_api(RETURN_COMMENT, check_comment), "Conversation comments are incomplete")

    def test_owner_check_is_still_refused_by_an_outstanding_changes_request(self):
        api = self.owner_api(RETURN_COMMENT, owner_check("author"))
        api.reviews.append({"user": {"login": "reviewer"}, "state": "CHANGES_REQUESTED",
                            "commit_id": HEAD, "submitted_at": "2026-10-10T13:00:00Z"})
        self.assert_refused(api, "changes-requested")

    def test_owner_check_without_its_exact_prefix_refuses(self):
        # A reader that lowercases, or strips leading space from, the first line would accept one of these.
        for prefix in ("Owner check:", " owner check:"):
            with self.subTest(prefix=prefix):
                body = f"{prefix} head `{HEAD}` answers the review round above."
                self.assert_refused(self.owner_api(RETURN_COMMENT, conversation_comment(11, body, "author")))

    def test_a_failing_owner_check_refuses_beside_an_exact_head_github_approval(self):
        # The owner check is present but fails the author rule, while FakeGitHub's own approval of HEAD stays.
        api = self.owner_api(RETURN_COMMENT, owner_check("someone-else"))
        api.reviews = FakeGitHub().reviews
        self.assertEqual((api.reviews[0]["state"], api.reviews[0]["commit_id"]), ("APPROVED", HEAD))
        self.assert_refused(api)

    def test_the_owner_check_sha_counts_only_on_the_first_line(self):
        check = conversation_comment(11, f"owner check: head answers the review round above.\n`{HEAD}`", "author")
        self.assert_refused(self.owner_api(RETURN_COMMENT, check))

    def test_the_return_counts_only_as_the_exact_first_line(self):
        for body in ("Round 1 notes.\nreview: changes requested", " review: changes requested",
                     "Review: changes requested"):
            with self.subTest(body=body):
                self.assert_refused(self.owner_api(conversation_comment(10, body, "reviewer"), owner_check("author")),
                                    NO_RETURN_MESSAGE)



KEPT = "9" * 40
KEPT_URL = "https://github.com/uhstray-io/agent-cloud/pull/532#pullrequestreview-2"


MERGE = "7" * 40
DEV_COMMIT = "6" * 40
CASE_B = {"merge": MERGE, "base_commit": DEV_COMMIT, "conflicts": ["docs/LESSONS.md"],
          "files": ["docs/LESSONS.md"]}


def kept_review_api():
    # Shaped like PR #1298: no approval on the head, an approval on the earlier commit, one commit adding a
    # docs/LESSONS.md line since it, and a PR file record for docs/LESSONS.md with 6 additions and 0 deletions.
    api = FakeGitHub()
    api.reviews = [{"user": {"login": "reviewer"}, "state": "APPROVED", "commit_id": KEPT,
                    "submitted_at": "2026-10-10T12:00:00Z", "html_url": KEPT_URL}]
    api.pr_commits = [{"sha": KEPT}, {"sha": HEAD}]
    api.compare = {"status": "ahead", "ahead_by": 1, "behind_by": 0,
                   "files": [{"filename": "docs/LESSONS.md", "status": "modified", "additions": 1, "deletions": 1}]}
    api.file_pages = [[{"filename": "docs/LESSONS.md", "status": "modified", "additions": 6, "deletions": 0}]]
    return api


def kept_endpoints(api):
    return [endpoint for endpoint, _ in api.calls
            if endpoint.startswith(f"repos/{guard.REPO}/compare/") or endpoint.endswith(f"pulls/{PR}/commits")]


class KeptReviewTests(unittest.TestCase):
    def run_kept(self, api):
        return run_guard(api, "--kept-review-from", KEPT)

    def assert_refused(self, api, fragment):
        run_refusal(self, api, fragment, "--kept-review-from", KEPT)

    def test_approval_on_earlier_commit_passes_when_only_lessons_changed(self):
        api = kept_review_api()
        code, out, _ = self.run_kept(api)
        self.assertEqual(code, 0)
        self.assertIn("approval=kept-review", out)
        self.assertIn(f"approval on {KEPT} kept by --head: {KEPT_URL}", out)
        self.assertIn(f"files changed since {KEPT}: docs/LESSONS.md", out)
        self.assertIn(f"MISTAKES: the operator reads the docs/MISTAKES.md diff since {KEPT}", out)
        evidence = guard.validate(api, PR, HEAD, None, kept_review_from=KEPT)
        self.assertEqual(evidence["approval"], "kept-review")
        self.assertEqual(evidence["approvals"], [KEPT_URL])
        self.assertEqual(evidence["kept_review"], {"from": KEPT, "case": "a", "files": ["docs/LESSONS.md"]})

    def test_mistakes_and_lessons_together_pass(self):
        api = kept_review_api()
        api.compare["files"].append({"filename": "docs/MISTAKES.md", "status": "modified"})
        self.assertEqual(self.run_kept(api)[0], 0)

    def test_no_approval_on_kept_commit_refuses(self):
        api = kept_review_api()
        api.reviews[0]["commit_id"] = "8" * 40
        self.assert_refused(api, "no standing independent approval")

    def test_kept_commit_not_in_pr_refuses(self):
        api = kept_review_api()
        api.pr_commits = [{"sha": HEAD}]
        self.assert_refused(api, "not a commit of this PR")

    def test_malformed_commit_list_refuses(self):
        api = kept_review_api()
        api.pr_commits = [{"sha": None}]
        self.assert_refused(api, "commit list is incomplete")

    def test_head_behind_kept_commit_refuses(self):
        api = kept_review_api()
        api.compare["behind_by"] = 1
        self.assert_refused(api, "not strictly ahead")

    def test_compare_status_not_ahead_refuses(self):
        api = kept_review_api()
        api.compare["status"] = "diverged"
        self.assert_refused(api, "not strictly ahead")

    def test_third_file_refuses(self):
        api = kept_review_api()
        api.compare["files"] += [{"filename": "docs/MISTAKES.md", "status": "modified"},
                                 {"filename": "docs/LESSONS.md", "status": "modified"}]
        self.assert_refused(api, "files other than")

    def test_non_doc_file_refuses(self):
        api = kept_review_api()
        api.compare["files"].append({"filename": "scripts/merge-when-green.py", "status": "modified"})
        self.assert_refused(api, "files other than")

    def test_renamed_file_refuses(self):
        api = kept_review_api()
        api.compare["files"] = [{"filename": "docs/LESSONS.md", "status": "renamed",
                                 "previous_filename": "docs/OLD.md"}]
        self.assert_refused(api, "files other than")
        api = kept_review_api()
        api.compare["files"] = [{"filename": "docs/LESSONS.md", "status": "renamed"}]
        self.assert_refused(api, "files other than")

    def test_pr_lessons_deletion_refuses(self):
        api = kept_review_api()
        api.file_pages[0][0]["deletions"] = 1
        self.assert_refused(api, "removes or changes a line")
        api = kept_review_api()
        api.file_pages[0][0]["deletions"] = False
        self.assert_refused(api, "no deletion count")

    def test_pr_renaming_lessons_away_refuses(self):
        # The base's docs/LESSONS.md renamed to another path removes every base lesson, though the record's own
        # filename is not docs/LESSONS.md and its deletions may be 0.
        api = kept_review_api()
        api.file_pages[0][0].update({"filename": "docs/ARCHIVE.md", "previous_filename": "docs/LESSONS.md",
                                     "status": "renamed", "deletions": 0})
        self.assert_refused(api, "is a rename")

    def test_malformed_compare_refuses(self):
        for compare in (["files"], {"status": "ahead", "behind_by": False, "files": []},
                        {"status": "ahead", "behind_by": 0, "files": None},
                        {"status": "ahead", "behind_by": 0, "files": ["docs/LESSONS.md"]}):
            api = kept_review_api()
            api.compare = compare
            self.assert_refused(api, "comparison of --kept-review-from with --head is incomplete")

    def test_changes_requested_still_refuses_first(self):
        api = kept_review_api()
        api.reviews.append({"user": {"login": "other"}, "state": "CHANGES_REQUESTED", "commit_id": KEPT,
                            "submitted_at": "2026-10-10T13:00:00Z"})
        code, _, err = self.run_kept(api)
        self.assertEqual(code, 1)
        self.assertIn("changes-requested", err)

    def test_approval_on_head_ignores_flag(self):
        api = FakeGitHub()
        code, out, _ = self.run_kept(api)
        self.assertEqual(code, 0)
        self.assertIn("approval=GitHub", out)
        self.assertNotIn("KEPT REVIEW", out)
        self.assertEqual(kept_endpoints(api), [])

    def test_flag_absent_makes_no_kept_review_call(self):
        api = FakeGitHub()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(guard.main(["--pr", str(PR), "--head", HEAD], api), 0)
        self.assertEqual(kept_endpoints(api), [])
        api = kept_review_api()
        run_refusal(self, api, "No independent approval is bound to --head")
        self.assertEqual(kept_endpoints(api), [])

    def test_case_a_reads_history_then_compares(self):
        api = kept_review_api()
        code, out, _ = self.run_kept(api)
        self.assertEqual(code, 0)
        self.assertIn(f"case (a), no merge on --head since {KEPT}", out)
        self.assertEqual(api.history_calls[0], (KEPT, HEAD, api.dev_tip))
        self.assertIn(f"repos/{guard.REPO}/compare/{KEPT}...{HEAD}", kept_endpoints(api))

    def test_case_b_passes_without_compare(self):
        api = kept_review_api()
        api.compare = None
        api.history = CASE_B
        code, out, _ = self.run_kept(api)
        self.assertEqual(code, 0)
        self.assertIn(f"case (b), merge {MERGE} brought in dev commit {DEV_COMMIT}", out)
        self.assertIn(f"files conflicting when {DEV_COMMIT} merges into {KEPT}: docs/LESSONS.md", out)
        self.assertIn("files --head changes beyond that merge: docs/LESSONS.md", out)
        self.assertEqual([e for e in kept_endpoints(api) if "/compare/" in e], [])
        evidence = guard.validate(api, PR, HEAD, None, kept_review_from=KEPT)
        self.assertEqual(evidence["kept_review"],
                         {"from": KEPT, "case": "b", "files": ["docs/LESSONS.md"], "merge": MERGE,
                          "base_commit": DEV_COMMIT, "conflicts": ["docs/LESSONS.md"]})

    def test_case_b_pr_lessons_deletion_refuses(self):
        api = kept_review_api()
        api.history = CASE_B
        api.file_pages[0][0]["deletions"] = 1
        self.assert_refused(api, "removes or changes a line")

    def test_case_b_kept_commit_not_in_pr_refuses(self):
        api = kept_review_api()
        api.history = CASE_B
        api.pr_commits = [{"sha": HEAD}]
        self.assert_refused(api, "not a commit of this PR")

    def test_kept_history_refusal_propagates(self):
        api = kept_review_api()
        api.history = guard.Refusal("Kept review: history says no")
        self.assert_refused(api, "history says no")
        self.assertEqual(kept_endpoints(api), [])

    def test_parser_rejects_bad_flag_use(self):
        for extra in (["--kept-review-from", KEPT[:12]], ["--kept-review-from", HEAD],
                      ["--kept-review-from", KEPT, "--review-receipt", "receipt.json"]):
            api = kept_review_api()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit_:
                guard.main(["--pr", str(PR), "--head", HEAD, *extra], api)
            self.assertEqual(exit_.exception.code, 2)
            self.assertEqual(api.calls, [])


class KeptHistoryGitTests(GitOriginFixture, unittest.TestCase):
    # GitHub.kept_history against real repositories. The feature branch starts at dev's tip with commit R (the
    # reviewed commit); dev then gains commit M; the branch merges M with --no-ff, giving head H.

    def setUp(self):
        super().setUp()
        (self.seed / "docs").mkdir()
        commit_file(self.seed, "docs/LESSONS.md", "lesson 1\n", "docs: lesson 1")
        git(self.seed, "push", "-q", "origin", "dev")
        git(self.seed, "checkout", "-q", "-b", "feature")
        commit_file(self.seed, "feature.py", "z = 3\n", "feat: z")
        self.reviewed = git_out(self.seed, "rev-parse", "HEAD")
        self.github = guard.GitHub(repo_root=self.seed)

    def dev_commit(self, name, text, subject="fix: dev"):
        git(self.seed, "checkout", "-q", "dev")
        commit_file(self.seed, name, text, subject)
        sha = git_out(self.seed, "rev-parse", "HEAD")
        git(self.seed, "checkout", "-q", "feature")
        return sha

    def merge(self, *commits):
        subprocess.run(["git", "merge", "-q", "--no-ff", "-m", "Merge dev", *commits], cwd=self.seed,
                       capture_output=True, text=True)
        return git_out(self.seed, "rev-parse", "HEAD")

    def history(self, head=None, dev=None):
        head = head or git_out(self.seed, "rev-parse", "HEAD")
        dev = dev or git_out(self.seed, "rev-parse", "dev")
        return self.github.kept_history(self.reviewed, head, dev)

    def test_clean_merge_then_lessons_change_passes(self):
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        merge_sha = self.merge(dev_sha)
        commit_file(self.seed, "docs/LESSONS.md", "lesson 1\nlesson 2\n", "docs: lesson 2")
        self.assertEqual(self.history(), {"merge": merge_sha, "base_commit": dev_sha, "conflicts": [],
                                          "files": ["docs/LESSONS.md"]})

    def test_merge_with_resolved_lessons_conflict_passes(self):
        commit_file(self.seed, "docs/LESSONS.md", "lesson 1\nfeature lesson\n", "docs: feature lesson")
        self.reviewed = git_out(self.seed, "rev-parse", "HEAD")
        dev_sha = self.dev_commit("docs/LESSONS.md", "lesson 1\ndev lesson\n")
        self.merge(dev_sha)
        # Committing the resolved file concludes the conflicted merge.
        commit_file(self.seed, "docs/LESSONS.md", "lesson 1\nfeature lesson\ndev lesson\n", "Merge dev")
        head = git_out(self.seed, "rev-parse", "HEAD")
        result = self.history(head)
        self.assertEqual(result["base_commit"], dev_sha)
        self.assertEqual(result["conflicts"], ["docs/LESSONS.md"])
        self.assertEqual(result["files"], ["docs/LESSONS.md"])

    def test_no_merge_is_case_a(self):
        commit_file(self.seed, "docs/LESSONS.md", "lesson 1\nlesson 2\n", "docs: lesson 2")
        self.assertIsNone(self.history())

    def test_reviewed_commit_not_an_ancestor_refuses(self):
        git(self.seed, "checkout", "-q", "dev")
        with self.assertRaisesRegex(guard.Refusal, "not an ancestor of --head"):
            self.history()

    def test_octopus_merge_refuses(self):
        # side starts where the feature branch did, so the octopus keeps both heads as parents.
        git(self.seed, "checkout", "-q", "-b", "side", "dev")
        commit_file(self.seed, "side.py", "s = 5\n", "fix: side")
        side = git_out(self.seed, "rev-parse", "HEAD")
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        merged = self.merge(dev_sha, side)
        self.assertEqual(len(git_out(self.seed, "rev-list", "--parents", "-n", "1", merged).split()), 4)
        with self.assertRaisesRegex(guard.Refusal, "exactly two parents"):
            self.history()

    def test_merged_commit_not_on_dev_refuses(self):
        git(self.seed, "checkout", "-q", "-b", "side", "dev")
        commit_file(self.seed, "side.py", "s = 5\n", "fix: side")
        side = git_out(self.seed, "rev-parse", "HEAD")
        git(self.seed, "checkout", "-q", "feature")
        self.merge(side)
        with self.assertRaisesRegex(guard.Refusal, "is not on dev"):
            self.history()

    def test_older_dev_commit_merged_after_a_newer_one_refuses(self):
        # The rollback shape: the branch merges the dev tip, then makes a merge whose second parent is an older dev
        # commit and whose tree is the reviewed commit plus only that older commit. That tree omits the newer dev
        # change, and GitHub's merge into dev, whose merge base is the newer commit, would revert it unreviewed.
        older = self.dev_commit("other.py", "w = 4\n")
        newer = self.dev_commit("app.py", "x = 9\n")
        self.merge(newer)
        updated = git_out(self.seed, "rev-parse", "HEAD")
        tree = git_out(self.seed, "merge-tree", "--write-tree", self.reviewed, older)
        rollback = git_out(self.seed, "commit-tree", tree, "-p", updated, "-p", older, "-m", "Merge older dev")
        with self.assertRaisesRegex(guard.Refusal, "is not the merge base of --head and dev"):
            self.history(head=rollback, dev=newer)

    def test_conflict_in_a_code_file_refuses(self):
        commit_file(self.seed, "app.py", "x = 2\n", "fix: feature x")
        self.reviewed = git_out(self.seed, "rev-parse", "HEAD")
        dev_sha = self.dev_commit("app.py", "x = 3\n")
        self.merge(dev_sha)
        # Committing the resolved file concludes the conflicted merge.
        commit_file(self.seed, "app.py", "x = 3\n", "Merge dev")
        with self.assertRaisesRegex(guard.Refusal, "conflicts on files other than"):
            self.history()

    def test_code_change_after_the_merge_refuses(self):
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        commit_file(self.seed, "feature.py", "z = 4\n", "fix: z again")
        with self.assertRaisesRegex(guard.Refusal, "differ between --head and the merge"):
            self.history()

    def test_code_change_inside_the_merge_commit_refuses(self):
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        (self.seed / "feature.py").write_text("z = 9\n", encoding="utf-8")
        git(self.seed, "commit", "-q", "-a", "--amend", "--no-edit")
        with self.assertRaisesRegex(guard.Refusal, "differ between --head and the merge"):
            self.history()

    def stub_git(self, answer):
        # Replace GitHub._git_status: answer(code, out, args) sees real git's result and returns the one to use.
        original = self.github._git_status

        def stubbed(failure, *args):
            return answer(*original(failure, *args), args)

        self.github._git_status = stubbed

    def test_missing_reviewed_commit_refuses(self):
        # merge-tree exits 1 with empty stdout for a revision it cannot read; the guard must not read that as a
        # conflict. rev-parse --verify refuses first, as in a shallow checkout that lacks the commit.
        self.reviewed = "0123456789abcdef0123456789abcdef01234567"
        with self.assertRaisesRegex(guard.Refusal, "is not a commit in"):
            self.history()

    def test_merge_tree_exit_1_without_a_tree_refuses(self):
        # The exit-1-for-a-bad-revision trap, reached past rev-parse: merge-tree answers 1 with empty stdout.
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        self.stub_git(lambda code, out, args: (1, "") if args[0] == "merge-tree" else (code, out))
        with self.assertRaisesRegex(guard.Refusal, "did not write a result tree"):
            self.history()

    def test_merge_tree_first_line_must_be_a_tree_id(self):
        # Each answer below names a tree or an object to git, but is not a tree id written by merge-tree.
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        for first in ("HEAD^{tree}", dev_sha):
            self.github = guard.GitHub(repo_root=self.seed)
            self.stub_git(lambda code, out, args, first=first:
                          (0, first + "\n") if args[0] == "merge-tree" else (code, out))
            with self.subTest(first=first), self.assertRaisesRegex(guard.Refusal, "did not write a result tree"):
                self.history()

    def test_unreadable_dev_tip_refuses(self):
        # merge-base --is-ancestor exits 128 on an object it cannot read; that is neither "on dev" nor "not on dev".
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        with self.assertRaisesRegex(guard.Refusal, "merge-base --is-ancestor exited 128"):
            self.history(dev="0" * 40)

    def test_unexpected_exit_status_of_each_step_refuses(self):
        # Statuses real git gives only for a broken repository, stubbed per step after rev-parse passed.
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        steps = ((("merge-base", "--is-ancestor", self.reviewed), "merge-base --is-ancestor exited 128"),
                 (("rev-list", "--first-parent"), "rev-list --merges exited 128"),
                 (("diff",), "git diff exited 128"))
        for prefix, message in steps:
            self.github = guard.GitHub(repo_root=self.seed)
            self.stub_git(lambda code, out, args, prefix=prefix:
                          (128, "") if args[:len(prefix)] == prefix else (code, out))
            with self.subTest(step=prefix), self.assertRaisesRegex(guard.Refusal, message):
                self.history()
        # The merge line of rev-list --parents with a third parent added, and with its second parent dropped.
        for change in (lambda out: out.replace("\n", " " + "0" * 40 + "\n", 1), lambda out: out[:81] + out[122:]):
            self.github = guard.GitHub(repo_root=self.seed)
            self.stub_git(lambda code, out, args, change=change:
                          (code, change(out)) if args[:2] == ("rev-list", "--first-parent") else (code, out))
            with self.subTest(change=change), self.assertRaisesRegex(guard.Refusal, "exactly two parents"):
                self.history()

    def test_shallow_checkout_lacking_the_reviewed_commit_refuses(self):
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        git(self.seed, "push", "-q", "origin", "feature", "dev")
        shallow = self.origin.parent / "shallow"
        git(self.origin.parent, "clone", "-q", "--depth", "1", "--branch", "feature", f"file://{self.origin}",
            str(shallow))
        self.github = guard.GitHub(repo_root=shallow)
        with self.assertRaisesRegex(guard.Refusal, "is not a commit in"):
            self.history()

    def test_merge_tree_exit_status_must_match_conflicts(self):
        dev_sha = self.dev_commit("other.py", "w = 4\n")
        self.merge(dev_sha)
        self.stub_git(lambda code, out, args: (1, out) if args[0] == "merge-tree" else (code, out))
        with self.assertRaisesRegex(guard.Refusal, "merge-tree exited 1"):
            self.history()


if __name__ == "__main__":
    unittest.main()
