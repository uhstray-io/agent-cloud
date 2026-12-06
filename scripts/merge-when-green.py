#!/usr/bin/env python3
"""Dev PR merge gate, read-only toward GitHub; --merge performs one explicit, SHA-bound merge.

The release-budget count fetches main, dev and the v* tags into this checkout (remote-tracking refs and
tags, shared by every worktree of the clone); nothing else is written locally.
"""

import argparse
import base64
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode

REPO = "uhstray-io/agent-cloud"
WORKFLOW = ".github/workflows/lint-and-test.yml"
PRE_PARTITION_WORKFLOW_BLOB_SHA = "da998c35a6bc5d3ea7eedc72ea228e48f9fc6b38"
PARTITIONED_WORKFLOW_BLOB_SHA = "a4bd0d3db1de56fb2d7e0cf53fbbd879490838a0"
AGW_PARTITIONED_WORKFLOW_BLOB_SHA = "0756135a07f33f103b1ea4b4bdd44f03e9af31a8"
NODE_PARTITIONED_WORKFLOW_BLOB_SHA = "159efa1d6d6e2048a0d2cd84f8f185a92580a232"
CONSOLE_PARTITIONED_WORKFLOW_BLOB_SHA = "ccd27624f66f4923bacea51976f708fa4b870a33"
RUNS_PARTITIONED_WORKFLOW_BLOB_SHA = "466828e11b7bf29958d7de7a505dad908ae8b3cd"
PI_MOVED_WORKFLOW_BLOB_SHA = "15a15a96bad6b35ee53d36ac7a37deea9cf298d0"
RUFF_PINNED_WORKFLOW_BLOB_SHA = "98e7aca96851979464f36bffc48444eba93d39f0"
VERSIONED_WORKFLOW_BLOB_SHA = "96632a06997d38434f41dab6f1b1f217411d4730"
UV_WORKFLOW_BLOB_SHA = "d7c68269b4a60aa560a3e6d3c6c57d78328d7a18"
RUNNER_PINNED_WORKFLOW_BLOB_SHA = "7e7cc79402c43d48a5433f56db15daa94c13435e"
SHARDED_WORKFLOW_BLOB_SHA = "2edf7439bd09c9c229b8ae042c4b9410fc58fd9b"
BATS_PINNED_WORKFLOW_BLOB_SHA = "87c6b28357f59a84ae8d98f6f193c246ef4ac882"
# The bats-pinned workflow once the change detector and the retired jobs were removed; dev held it until Rust (tests).
RETIRED_WORKFLOW_BLOB_SHA = "fea12801a1909ba4707d5e50c32ddeb30b164b27"
# The retired workflow plus the Rust (tests) job (plan 24); dev held it until the job's Python setup.
RUST_TESTS_WORKFLOW_BLOB_SHA = "fec0139560a9b9e845e1e7cc524b59489a980fff"
# Rust (tests) plus the locked Python environment and Ansible collections (plan 24);
# dev held it until the shellcheck pin.
RUST_ANSIBLE_WORKFLOW_BLOB_SHA = "bc97004798ad7e65c9b1b394fc39410068985547"
# Rust (ansible) plus the shellcheck action pinned to v0.11.0 (AC-1350); dev holds it after this merge.
SHELLCHECK_PINNED_WORKFLOW_BLOB_SHA = "e8184eeb0eabfc82d1669f9240e4bc5bb84cd816"
# The eight legs of the one `python` matrix job; each is its own check run under this name.
PYTHON_SHARDS = tuple(f"Python ({shard}/8)" for shard in range(1, 9))
EXPECTED = {
    "Static Analysis", "Security Scan", *PYTHON_SHARDS,
    "Bash Tests", "Rego Tests", "Unit Tests", "Rust (console)", "Rust (tests)", "Version",
}
# Paths of the pinned historical workflow states only; the current workflow has no such job.
GO_PATH = "platform/services/uhhcraft/deployment/"
GO_WORKFLOW = WORKFLOW
SHA = re.compile(r"^[0-9a-f]{40}$")
# The one rule set for pull request titles (plan 20), loaded from the sibling script so the two cannot disagree.
SEMVER = Path(__file__).resolve().with_name("semver.py")
_semver_spec = importlib.util.spec_from_file_location("semver_for_merge_guard", SEMVER)
semver = importlib.util.module_from_spec(_semver_spec)
_semver_spec.loader.exec_module(semver)
# The Semaphore release templates run these with a GitHub App token that can push tags (plan 20), so a
# pull request that changes any of them is merged by the operator, never through this gate. The release playbook
# and the files it includes or runs while that token is live (the release-notes tasks and their helper) are listed
# with it, so none of them can change without the operator.
RELEASE_SCRIPTS = (
    "scripts/semver.py",
    "scripts/semver-backfill.tsv",
    "platform/playbooks/release-version.yml",
    "platform/playbooks/tasks/release-notes-body.yml",
    "platform/playbooks/tasks/release-notes-from-task.yml",
    "platform/playbooks/files/release_notes_from_task.py",
)


class Refusal(Exception):
    pass


class GitHub:
    def __init__(self, repo_root=None):
        self.calls = []
        self.repo_root = repo_root or Path(__file__).resolve().parents[1]

    def api(self, endpoint, fields=()):
        command = ["gh", "api", endpoint]
        if fields and endpoint == "graphql":
            for key, value in fields:
                command.extend(["-F", f"{key}={value}"])
        elif fields:
            command[2] += ("&" if "?" in endpoint else "?") + urlencode(fields)
        self.calls.append(command)
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
            raise Refusal(f"GitHub read failed for {endpoint}") from error

    def merge(self, pr, sha, title):
        # --body is the title this run validated. semver reads the merge body for the version, and GitHub's
        # default body carries the title as it stands when the merge happens, so an edit after the last read
        # would reach history unchecked. The title is one argv element, never a shell string.
        command = ["gh", "pr", "merge", str(pr), "--repo", REPO,
                   "--merge", "--match-head-commit", sha, "--body", title]
        self.calls.append(command)
        try:
            return subprocess.run(command, capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise Refusal("SHA-bound merge command returned an error; read PR state before retrying") from error

    def _git(self, failure, *args):
        # Every local-git read: an argv list run in this checkout, recorded in calls; a failure is the caller's refusal.
        command = ["git", "-C", str(self.repo_root), *args]
        self.calls.append(command)
        try:
            return subprocess.run(command, capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError, UnicodeDecodeError) as error:
            raise Refusal(failure) from error

    def _git_status(self, failure, *args):
        # A local-git read whose exit status carries meaning (merge-base --is-ancestor, merge-tree): returns the
        # status and stdout for the caller to check. Only a git that cannot run, or unreadable output, refuses here.
        command = ["git", "-C", str(self.repo_root), *args]
        self.calls.append(command)
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        except (OSError, UnicodeDecodeError) as error:
            raise Refusal(failure) from error
        return result.returncode, result.stdout

    def kept_history(self, kept_sha, head_sha, dev_sha):
        # Which kept-review case the history of --head is (plan/development/dev-merge-guard.md "Kept review"),
        # read from local git only; dev_drift has already fetched --head. None is case (a): no merge on --head's
        # first-parent chain since kept_sha. A dict is case (b): the newest such merge, the dev commit it brought
        # in, the files a merge of that commit into kept_sha conflicts on, and the files --head differs from that
        # merge in. Any exit status or output not listed here refuses.
        failed = f"Kept review: git failed in {self.repo_root}"

        def status(*args):
            return self._git_status(failed, *args)

        def unexpected(step, code):
            return Refusal(f"Kept review: git {step} exited {code}, which the guard does not expect")

        for name, commit in (("--kept-review-from", kept_sha), ("--head", head_sha)):
            code, out = status("rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}")
            if code != 0 or out.strip() != commit:
                raise Refusal(f"Kept review: {name} {commit[:12]} is not a commit in {self.repo_root}; a shallow "
                              "checkout lacks it")
        code, _ = status("merge-base", "--is-ancestor", kept_sha, head_sha)
        if code == 1:
            raise Refusal("Kept review: --kept-review-from is not an ancestor of --head")
        if code != 0:
            raise unexpected("merge-base --is-ancestor", code)
        code, out = status("rev-list", "--first-parent", "--merges", f"{kept_sha}..{head_sha}")
        if code != 0:
            raise unexpected("rev-list --merges", code)
        merges = out.split()
        if not merges:
            return None
        merge = merges[0]
        code, out = status("rev-list", "--parents", "-n", "1", merge)
        parents = out.split()
        if code != 0 or len(parents) != 3 or parents[0] != merge:
            raise Refusal(f"Kept review: merge {merge[:12]} does not have exactly two parents")
        base_commit = parents[2]
        code, _ = status("merge-base", "--is-ancestor", base_commit, dev_sha)
        if code == 1:
            raise Refusal(f"Kept review: commit {base_commit[:12]} merged by {merge[:12]} is not on dev")
        if code != 0:
            raise unexpected("merge-base --is-ancestor", code)
        # merge-tree exits 1 both for conflicts and for a revision it cannot read (with empty stdout), so the exit
        # status alone does not tell a conflict; the tree id line and the conflicted names must agree with it.
        code, out = status("merge-tree", "--write-tree", "--name-only", kept_sha, base_commit)
        lines = out.split("\n")
        tree = lines[0]
        if code not in (0, 1) or not SHA.fullmatch(tree):
            raise Refusal("Kept review: git merge-tree did not write a result tree")
        kind = self._git_status(failed, "cat-file", "-t", tree)
        if kind != (0, "tree\n"):
            raise Refusal("Kept review: git merge-tree did not write a result tree")
        conflicts = []
        for line in lines[1:]:
            if not line:
                break
            conflicts.append(line)
        if (code == 0) != (not conflicts):
            raise unexpected("merge-tree", code)
        if any(path not in KEPT_REVIEW_FILES for path in conflicts):
            raise Refusal(f"Kept review: merging {base_commit[:12]} into --kept-review-from conflicts on files "
                          "other than docs/LESSONS.md and docs/MISTAKES.md")
        code, out = status("diff", "--name-only", "--no-renames", tree, head_sha)
        if code != 0:
            raise unexpected("diff", code)
        changed = [path for path in out.split("\n") if path]
        if any(path not in KEPT_REVIEW_FILES for path in changed):
            raise Refusal(f"Kept review: files other than docs/LESSONS.md and docs/MISTAKES.md differ between "
                          f"--head and the merge of {base_commit[:12]} into --kept-review-from")
        return {"merge": merge, "base_commit": base_commit, "conflicts": conflicts, "changed": changed}

    def release_budget(self, extra_files):
        # The one local-git read of the intake. It updates this checkout's remote-tracking refs and its release
        # tags; it writes nothing to GitHub. Returns the fetched dev tip with the budget before and after this PR.
        # The caller compares that tip with GitHub's live dev ref.
        failed = f"Release budget: git failed in {self.repo_root}"
        self._git("Release budget: fetching main, dev and the release tags failed",
                  "fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main",
                  "+refs/heads/dev:refs/remotes/origin/dev", "+refs/tags/v*:refs/tags/v*")
        dev_sha = self._git(failed, "rev-parse", "--verify", "origin/dev^{commit}").strip()
        try:
            before = semver.release_budget(self.repo_root, "origin/main", dev_sha)
            after = semver.release_budget(self.repo_root, "origin/main", dev_sha,
                                          extra_prs=1, extra_files=extra_files)
        except (OSError, subprocess.CalledProcessError) as error:
            raise Refusal(failed) from error
        return dev_sha, before, after

    def dev_drift(self, number, head_sha, dev_sha):
        # 5.23: CI proves the pull request head, not that head merged into the current dev. This reads dev's changes
        # the head lacks from local git, after fetching the head itself; it writes nothing to GitHub. dev_sha is
        # already local: validate runs the release budget's fetch first. The head goes to its own namespace, which
        # no fetch refspec of the checkout writes to.
        failed = f"Dev drift: git failed in {self.repo_root}"
        self._git("Dev drift: fetching the pull request head failed",
                  "fetch", "--no-tags", "origin", f"+refs/pull/{number}/head:refs/merge-guard/pull/{number}")
        fetched = self._git(failed, "rev-parse", "--verify", f"refs/merge-guard/pull/{number}^{{commit}}").strip()
        if fetched != head_sha:
            raise Refusal(f"Dev drift: the fetched pull request head {fetched[:12]} is not the expected head "
                          f"{head_sha[:12]}")
        behind = self._git(failed, "rev-list", "--count", f"{head_sha}..{dev_sha}").strip()
        if not behind.isdigit():
            raise Refusal(failed)
        # The paths changed by the same commits the count reads, <head>..<dev>. A three-dot diff would use one merge
        # base where there are several, and list files this head already holds. --diff-merges=combined lists only what a
        # merge commit changed beyond all its parents (a conflict fix or an edit made in the merge); the commits it
        # brings in list their own. --no-renames lists both names of a rename, so a moved test file counts. -z keeps
        # names unquoted: without it git quotes a path with unusual characters, which is_test_path would misread.
        log = self._git(failed, "log", "--format=", "--name-only", "--no-renames", "--diff-merges=combined", "-z",
                        f"{head_sha}..{dev_sha}")
        return int(behind), sorted({path for path in log.split("\0") if path})


def paged(api, endpoint, key):
    values = []
    expected_total = None
    for page in range(1, 101):
        data = api.api(endpoint, (("per_page", "100"), ("page", str(page))))
        batch = data.get(key) if key and isinstance(data, dict) else data if not key else None
        if not isinstance(batch, list):
            raise Refusal(f"Incomplete {key} pagination for {endpoint}")
        if key and isinstance(data, dict) and "total_count" not in data:
            raise Refusal(f"Pagination count is missing for {endpoint}")
        if isinstance(data, dict) and "total_count" in data:
            count = data["total_count"]
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise Refusal(f"Invalid pagination count for {endpoint}")
            if expected_total is not None and count != expected_total:
                raise Refusal(f"Pagination count changed for {endpoint}")
            expected_total = count
        values.extend(batch)
        if key == "" and len(values) >= 3000:
            raise Refusal(f"GitHub's changed-file limit prevents complete evidence for {endpoint}")
        if expected_total is not None and len(values) > expected_total:
            raise Refusal(f"Pagination exceeded the reported count for {endpoint}")
        if len(batch) < 100 or expected_total is not None and len(values) == expected_total:
            if expected_total is not None and len(values) != expected_total:
                raise Refusal(f"Pagination is incomplete for {endpoint}")
            return values
    raise Refusal(f"Pagination limit reached for {endpoint}")


def get_pr(api, number):
    return api.api(f"repos/{REPO}/pulls/{number}")


def check_title(pr):
    # The Version job reads the title when it runs, and a title edit does not run it again, so the guard
    # reads the live title at merge: a title edited after a green Version run is refused here.
    title = pr.get("title")
    try:
        if not isinstance(title, str):
            raise semver.InvalidTitle("the title is missing or is not text")
        semver.classify_title(title)
    except semver.InvalidTitle as error:
        raise Refusal(f"PR title is not a Conventional Commits title ({error}); "
                      "fix the title and re-run the Version job") from error


def check_pr(pr, number, sha):
    if not isinstance(pr, dict):
        raise Refusal("PR response is incomplete")
    base, head, author = pr.get("base"), pr.get("head"), pr.get("user")
    if (not isinstance(author, dict) or not isinstance(author.get("login"), str)
            or not isinstance(base, dict) or not isinstance(base.get("repo"), dict)
            or not isinstance(head, dict) or not isinstance(head.get("repo"), dict)
            or pr.get("number") != number or pr.get("state") != "open" or pr.get("draft") is not False
            or base["repo"].get("full_name") != REPO or base.get("ref") != "dev"
            or not isinstance(base.get("sha"), str) or not SHA.fullmatch(base["sha"])
            or head["repo"].get("full_name") != REPO or head.get("sha") != sha):
        raise Refusal("PR must be open, ready, same-repository, target dev, and match --head with a pinned base SHA")
    check_title(pr)
    return base["sha"]


def changed_files(api, number):
    files = paged(api, f"repos/{REPO}/pulls/{number}/files", "")
    if any(not isinstance(f, dict) or not isinstance(f.get("filename"), str) or not f["filename"]
           for f in files):
        raise Refusal("Changed-file evidence is incomplete")
    if any(not isinstance(f.get("status"), str) or not f["status"] for f in files):
        raise Refusal("Changed-file status evidence is incomplete")
    if any(f.get("previous_filename") is not None
           and (not isinstance(f.get("previous_filename"), str) or not f["previous_filename"])
           for f in files):
        raise Refusal("Changed-file rename evidence is incomplete")
    if any(f.get("status") == "renamed" and not f.get("previous_filename") for f in files):
        raise Refusal("Changed-file rename evidence is incomplete")
    paths = [path for f in files for path in (f.get("previous_filename"), f["filename"]) if path]
    return paths, files


def check_protected_paths(paths):
    if any(path.startswith(".github/workflows/") and path != WORKFLOW for path in paths):
        raise Refusal("PR changes another protected workflow path")
    if any(path in RELEASE_SCRIPTS for path in paths):
        raise Refusal("PR changes a release script that runs with a write token; the operator merges it")


def required_jobs(files):
    # Every expected job is required on every pull request; none is path-gated now. A future path-gated
    # job would return False here for the files that prove it absent.
    return dict.fromkeys(EXPECTED, True)


def workflow_bytes(api, commit_sha):
    data = api.api(f"repos/{REPO}/contents/{WORKFLOW}?ref={commit_sha}")
    if (not isinstance(data, dict) or data.get("type") != "file" or data.get("path") != WORKFLOW
            or data.get("encoding") != "base64" or not isinstance(data.get("content"), str)
            or not isinstance(data.get("size"), int) or isinstance(data.get("size"), bool)
            or data["size"] < 0 or not isinstance(data.get("sha"), str) or not SHA.fullmatch(data["sha"])):
        raise Refusal("Pinned workflow content response is incomplete")
    encoded = data["content"]
    if not re.fullmatch(r"[A-Za-z0-9+/=]*(?:\n[A-Za-z0-9+/=]*)*", encoded):
        raise Refusal("Pinned workflow content encoding is malformed")
    try:
        source = base64.b64decode(encoded.replace("\n", ""), validate=True)
    except (ValueError, base64.binascii.Error) as error:
        raise Refusal("Pinned workflow content encoding is malformed") from error
    if len(source) != data["size"]:
        raise Refusal("Pinned workflow content size does not match decoded bytes")
    blob_sha = hashlib.sha1(b"blob " + str(len(source)).encode() + b"\0" + source).hexdigest()
    if blob_sha != data["sha"]:
        raise Refusal("Pinned workflow content does not match its reported blob SHA")

    commit = api.api(f"repos/{REPO}/git/commits/{commit_sha}")
    commit_tree = commit.get("tree") if isinstance(commit, dict) else None
    tree_sha = commit_tree.get("sha") if isinstance(commit_tree, dict) else None
    if (not isinstance(commit, dict) or commit.get("sha") != commit_sha
            or not isinstance(tree_sha, str) or not SHA.fullmatch(tree_sha)):
        raise Refusal("Pinned workflow commit tree evidence is incomplete")
    tree = api.api(f"repos/{REPO}/git/trees/{tree_sha}", (("recursive", "1"),))
    entries = tree.get("tree") if isinstance(tree, dict) else None
    if (not isinstance(tree, dict) or tree.get("sha") != tree_sha or tree.get("truncated") is not False
            or not isinstance(entries, list)
            or any(not isinstance(entry, dict) or not isinstance(entry.get("path"), str) for entry in entries)):
        raise Refusal("Pinned workflow tree evidence is incomplete or truncated")
    matches = [entry for entry in entries if isinstance(entry, dict) and entry.get("path") == WORKFLOW]
    if (len(matches) != 1 or matches[0].get("mode") != "100644" or matches[0].get("type") != "blob"
            or matches[0].get("sha") != data["sha"] or matches[0].get("size") != len(source)):
        raise Refusal("Pinned workflow tree entry is missing, ambiguous, or not a regular 100644 blob")
    return source, blob_sha


def check_workflow_policy(source, partitioned=False, agw=False, node=False, console=False, runs=False,
                          pi_moved=False, versioned=False, sharded=False, retired=False, rust_tests=False):
    try:
        source = source.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refusal("Cannot verify pinned Dev PR workflow policy") from error
    expected = {
        "changes": "Detect changes", "lint": "Static Analysis", "security": "Security Scan",
        "python-core": "Python core", "python-semaphore": "Python Semaphore",
        "python-netbox": "Python NetBox", "bats": "Bash Tests", "rego": "Rego Tests",
        "test": "Unit Tests", "go-lint": "Go lint (uhhcraft)",
        "go-test": "Go test (uhhcraft)", "go-build": "Go build (uhhcraft image)",
    }
    if partitioned or agw or node or console or runs or pi_moved or versioned:
        expected["python-playbook-safety"] = "Python Playbook Safety"
    if agw or node or console or runs or pi_moved or versioned:
        expected["python-agentgateway"] = "Python Agentgateway"
    if node or console or runs:
        expected["node-pi-provider"] = "Node pi provider"
    if console or runs or pi_moved or versioned or sharded:
        expected["rust-console"] = "Rust (console)"
    if rust_tests:
        expected["rust-tests"] = "Rust (tests)"
    if runs or pi_moved or versioned:
        expected["python-playbook-runs"] = "Python Playbook Runs"
    if versioned or sharded:
        expected["version"] = "Version"
    if sharded:
        # The six named Python jobs become one matrix job, its name templated per shard.
        for job in ("python-core", "python-semaphore", "python-netbox"):
            del expected[job]
        expected["python"] = "Python (${{ matrix.shard }}/8)"
    if retired:
        # The current workflow: the change detector and the Go jobs it gated are gone.
        for job in ("changes", "go-lint", "go-test", "go-build"):
            del expected[job]
    jobs = {}
    current = None
    in_jobs = False
    for line in source.splitlines():
        if line == "jobs:":
            in_jobs = True
            continue
        if in_jobs and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*:", line):
            break
        if not in_jobs:
            continue
        start = re.fullmatch(r"  ([a-zA-Z0-9_-]+):", line)
        if start:
            current = start.group(1)
            jobs[current] = {}
        elif current and (name := re.fullmatch(r"    name: (.+)", line)):
            jobs[current]["name"] = name.group(1)
        elif current and (condition := re.fullmatch(r"    if: (.+)", line)):
            jobs[current]["if"] = condition.group(1)
    conditions = {"test": "always()"}
    if not retired:
        conditions.update({
            "go-lint": "needs.changes.outputs.go == 'true'",
            "go-test": "needs.changes.outputs.go == 'true'",
            "go-build": "needs.changes.outputs.go == 'true' || needs.changes.outputs.dockerfiles == 'true'",
        })
    filters = {}
    inside_filters = False
    current_filter = None
    for line in source.splitlines():
        indent = len(line) - len(line.lstrip())
        if line.strip() == "filters: |":
            inside_filters = True
            continue
        if not inside_filters:
            continue
        if line.strip() and indent < 12:
            break
        content = line.strip()
        if indent == 12 and content.endswith(":"):
            current_filter = content[:-1]
            filters[current_filter] = []
        elif indent >= 14 and content.startswith("- ") and current_filter:
            path = re.fullmatch(r"- ['\"](.+)['\"]", content)
            if not path:
                raise Refusal("Dev PR workflow path filters changed; review the merge gate policy first")
            filters[current_filter].append(path.group(1))
    expected_filters = {} if retired else {
        "go": [GO_PATH + "**", GO_WORKFLOW],
        "python_inference": ["platform/services/inference-comfyui/deployment/**",
                             "platform/services/inference-hunyuan3d/deployment/**", WORKFLOW],
        "dockerfiles": ["platform/services/uhhcraft/deployment/Dockerfile",
                        "platform/services/inference-comfyui/deployment/Dockerfile",
                        "platform/services/inference-hunyuan3d/deployment/Dockerfile"],
    }
    required = ["name: Lint and Test", "pull_request:", "branches: [main, dev]"]
    if not retired:
        required += [
            "platform/services/uhhcraft/deployment/**",
            GO_WORKFLOW,
            "platform/services/uhhcraft/deployment/Dockerfile",
            "platform/services/inference-comfyui/deployment/Dockerfile",
            "platform/services/inference-hunyuan3d/deployment/Dockerfile",
        ]
    if (jobs.keys() != expected.keys()
            or any(jobs[job].get("name") != name for job, name in expected.items())
            or any(jobs[job].get("if") != condition for job, condition in conditions.items())
            or filters != expected_filters
            or any(item not in source for item in required)):
        raise Refusal("Dev PR workflow changed; review and update the merge gate policy first")


def check_workflow_change(api, base_sha, head_sha, files):
    base, base_blob_sha = workflow_bytes(api, base_sha)
    candidate, candidate_blob_sha = workflow_bytes(api, head_sha)
    workflow_records = [f for f in files if f["filename"] == WORKFLOW or f.get("previous_filename") == WORKFLOW]
    if base_blob_sha == PRE_PARTITION_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha != PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact credential-safe Python Playbook Safety partition")
        check_workflow_policy(base)
        check_workflow_policy(candidate, partitioned=True)
        if base == candidate:
            raise Refusal("Pre-partition workflow must transition to the exact credential-safe partition blob")
        if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                or workflow_records[0]["filename"] != WORKFLOW
                or workflow_records[0].get("previous_filename") is not None):
            raise Refusal("Workflow transition requires one modified record at the protected path")
        return
    if base_blob_sha == PARTITIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == AGW_PARTITIONED_WORKFLOW_BLOB_SHA:
            check_workflow_policy(base, partitioned=True)
            check_workflow_policy(candidate, agw=True)
            if base == candidate:
                raise Refusal("Partitioned workflow must transition to the exact Agentgateway partition blob")
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed credential-safe partition")
        check_workflow_policy(base, partitioned=True)
        if base != candidate or workflow_records:
            raise Refusal("Credential-safe partition may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == AGW_PARTITIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == NODE_PARTITIONED_WORKFLOW_BLOB_SHA:
            check_workflow_policy(base, agw=True)
            check_workflow_policy(candidate, node=True)
            if base == candidate:
                raise Refusal("Agentgateway partition must transition to the exact Node pi provider partition blob")
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != AGW_PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Agentgateway partition")
        check_workflow_policy(base, agw=True)
        if base != candidate or workflow_records:
            raise Refusal("Agentgateway partition may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == NODE_PARTITIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == CONSOLE_PARTITIONED_WORKFLOW_BLOB_SHA:
            check_workflow_policy(base, node=True)
            check_workflow_policy(candidate, console=True)
            if base == candidate:
                raise Refusal("Node pi provider partition must transition to the exact Rust console partition blob")
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != NODE_PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Node pi provider partition")
        check_workflow_policy(base, node=True)
        if base != candidate or workflow_records:
            raise Refusal("Node pi provider partition may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == CONSOLE_PARTITIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RUNS_PARTITIONED_WORKFLOW_BLOB_SHA:
            check_workflow_policy(base, console=True)
            check_workflow_policy(candidate, runs=True)
            if base == candidate:
                raise Refusal("Rust console partition must transition to the exact Playbook Runs partition blob")
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != CONSOLE_PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Rust console partition")
        check_workflow_policy(base, console=True)
        if base != candidate or workflow_records:
            raise Refusal("Rust console partition may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RUNS_PARTITIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == PI_MOVED_WORKFLOW_BLOB_SHA:
            check_workflow_policy(base, runs=True)
            check_workflow_policy(candidate, pi_moved=True)
            if base == candidate:
                raise Refusal("Playbook Runs partition must transition to the exact pi-moved workflow blob")
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RUNS_PARTITIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Playbook Runs partition")
        check_workflow_policy(base, runs=True)
        if base != candidate or workflow_records:
            raise Refusal("Playbook Runs partition may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == PI_MOVED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RUFF_PINNED_WORKFLOW_BLOB_SHA:
            # Same job set as pi-moved: only the ruff step gains its pinned version.
            check_workflow_policy(base, pi_moved=True)
            check_workflow_policy(candidate, pi_moved=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != PI_MOVED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed pi-moved workflow")
        check_workflow_policy(base, pi_moved=True)
        if base != candidate or workflow_records:
            raise Refusal("Pi-moved workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RUFF_PINNED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == VERSIONED_WORKFLOW_BLOB_SHA:
            # Same job set as ruff-pinned plus the Version job; each side is checked against its own state.
            check_workflow_policy(base, pi_moved=True)
            check_workflow_policy(candidate, versioned=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RUFF_PINNED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed ruff-pinned workflow")
        check_workflow_policy(base, pi_moved=True)
        if base != candidate or workflow_records:
            raise Refusal("Ruff-pinned workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == VERSIONED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == UV_WORKFLOW_BLOB_SHA:
            # Same job set as versioned: the Python jobs install the uv lock instead of pip.
            check_workflow_policy(base, versioned=True)
            check_workflow_policy(candidate, versioned=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != VERSIONED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed versioned workflow")
        check_workflow_policy(base, versioned=True)
        if base != candidate or workflow_records:
            raise Refusal("Versioned workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == UV_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RUNNER_PINNED_WORKFLOW_BLOB_SHA:
            # Same job set as uv: every job runs on ubuntu-24.04 instead of ubuntu-latest.
            check_workflow_policy(base, versioned=True)
            check_workflow_policy(candidate, versioned=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != UV_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed uv workflow")
        check_workflow_policy(base, versioned=True)
        if base != candidate or workflow_records:
            raise Refusal("uv workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RUNNER_PINNED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == SHARDED_WORKFLOW_BLOB_SHA:
            # The six Python jobs become one eight-shard matrix job (plan 21 phase 2); each side is
            # checked against its own job set.
            check_workflow_policy(base, versioned=True)
            check_workflow_policy(candidate, sharded=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RUNNER_PINNED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed runner-pinned workflow")
        check_workflow_policy(base, versioned=True)
        if base != candidate or workflow_records:
            raise Refusal("Runner-pinned workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == SHARDED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == BATS_PINNED_WORKFLOW_BLOB_SHA:
            # Same job set as sharded: Bash Tests installs bats from its pinned release, not apt.
            check_workflow_policy(base, sharded=True)
            check_workflow_policy(candidate, sharded=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != SHARDED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed sharded workflow")
        check_workflow_policy(base, sharded=True)
        if base != candidate or workflow_records:
            raise Refusal("Sharded workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == BATS_PINNED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RETIRED_WORKFLOW_BLOB_SHA:
            # Same jobs as bats-pinned minus the change detector and the retired jobs.
            check_workflow_policy(base, sharded=True)
            check_workflow_policy(candidate, sharded=True, retired=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != BATS_PINNED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed bats-pinned workflow")
        check_workflow_policy(base, sharded=True)
        if base != candidate or workflow_records:
            raise Refusal("Bats-pinned workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RETIRED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RUST_TESTS_WORKFLOW_BLOB_SHA:
            # Same jobs as retired plus the Rust (tests) job.
            check_workflow_policy(base, sharded=True, retired=True)
            check_workflow_policy(candidate, sharded=True, retired=True, rust_tests=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RETIRED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed retired workflow")
        check_workflow_policy(base, sharded=True, retired=True)
        if base != candidate or workflow_records:
            raise Refusal("Retired workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RUST_TESTS_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == RUST_ANSIBLE_WORKFLOW_BLOB_SHA:
            # Same jobs as Rust (tests); the job's setup steps install the locked Python environment.
            check_workflow_policy(base, sharded=True, retired=True, rust_tests=True)
            check_workflow_policy(candidate, sharded=True, retired=True, rust_tests=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RUST_TESTS_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Rust-tests workflow")
        check_workflow_policy(base, sharded=True, retired=True, rust_tests=True)
        if base != candidate or workflow_records:
            raise Refusal("Rust-tests workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == RUST_ANSIBLE_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha == SHELLCHECK_PINNED_WORKFLOW_BLOB_SHA:
            # Same jobs as Rust (ansible); the lint step gains the shellcheck version pin.
            check_workflow_policy(base, sharded=True, retired=True, rust_tests=True)
            check_workflow_policy(candidate, sharded=True, retired=True, rust_tests=True)
            if (len(workflow_records) != 1 or workflow_records[0].get("status") != "modified"
                    or workflow_records[0]["filename"] != WORKFLOW
                    or workflow_records[0].get("previous_filename") is not None):
                raise Refusal("Workflow transition requires one modified record at the protected path")
            return
        if candidate_blob_sha != RUST_ANSIBLE_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed Rust-ansible workflow")
        check_workflow_policy(base, sharded=True, retired=True, rust_tests=True)
        if base != candidate or workflow_records:
            raise Refusal("Rust-ansible workflow may only remain byte-identical on subsequent PRs")
        return
    if base_blob_sha == SHELLCHECK_PINNED_WORKFLOW_BLOB_SHA:
        if candidate_blob_sha != SHELLCHECK_PINNED_WORKFLOW_BLOB_SHA:
            raise Refusal("Workflow head is not the exact reviewed shellcheck-pinned workflow")
        check_workflow_policy(base, sharded=True, retired=True, rust_tests=True)
        if base != candidate or workflow_records:
            raise Refusal("Shellcheck-pinned workflow may only remain byte-identical on subsequent PRs")
        return
    raise Refusal("Workflow base is outside the exact pre-partition or reviewed partition states")


def check_runs(api, sha):
    runs, total = [], None
    for page in range(1, 101):
        data = api.api(f"repos/{REPO}/commits/{sha}/check-runs",
                       (("per_page", "100"), ("page", str(page))))
        batch = data.get("check_runs") if isinstance(data, dict) else None
        if not isinstance(batch, list):
            raise Refusal("Incomplete exact-head check-run response")
        total = data.get("total_count")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            raise Refusal("Exact-head check-run count is invalid")
        runs.extend(batch)
        if len(runs) >= total or len(batch) < 100:
            break
    else:
        raise Refusal("Exact-head check-run pagination limit reached")
    if total is None or len(runs) != total:
        raise Refusal("Exact-head check-run pagination is incomplete")
    return runs


# The branch workflow's two review passes (AGENTS.md, Branch Workflow step 5; docs/MISTAKES.md 5.25), posted
# by hand as commit statuses on the pushed head they covered, so a later push needs them again.
REVIEW_PASS_STATUSES = ("simplify", "security-review")
REVIEW_PASS_PLACEHOLDER = "<one line: what it found, fixed or deferred>"


def check_commit_statuses(api, sha):
    statuses = paged(api, f"repos/{REPO}/commits/{sha}/statuses", "")
    latest = {}
    for status in statuses:
        if (not isinstance(status, dict) or not isinstance(status.get("context"), str)
                or not status["context"] or not isinstance(status.get("state"), str)
                or status["state"] not in ("error", "failure", "pending", "success")):
            raise Refusal("Exact-head commit status is incomplete")
        latest.setdefault(status["context"].casefold(), status)
    failed = [status["context"] for context, status in latest.items()
              if context != "coderabbit" and status["state"] != "success"]
    if failed:
        raise Refusal(f"Latest commit status is not successful: {', '.join(sorted(failed))}")
    missing = [context for context in REVIEW_PASS_STATUSES if context not in latest]
    if missing:
        posts = "; ".join(
            f"gh api repos/{REPO}/statuses/{sha} -f state=success -f context={context} "
            f"-f description='{REVIEW_PASS_PLACEHOLDER}'" for context in missing)
        raise Refusal(f"Review-pass commit status missing on this head: {', '.join(missing)}. Run the pass "
                      f"on this exact head, then post its result: {posts}")
    for context in REVIEW_PASS_STATUSES:
        description = latest[context].get("description")
        if not isinstance(description, str) or not description.strip() or description.lstrip().startswith("<"):
            raise Refusal(f"Review-pass commit status {context} carries no finding: its description is empty "
                          "or the unfilled placeholder")


def workflow_runs(api, sha, number):
    runs = paged(api, f"repos/{REPO}/actions/runs?head_sha={sha}&event=pull_request", "workflow_runs")
    if not runs:
        raise Refusal("No pull_request workflow execution exists for this head")
    by_workflow = {}
    for run in runs:
        if not isinstance(run, dict):
            raise Refusal("Workflow execution response contains an invalid item")
        associated = run.get("pull_requests")
        run_path = run.get("path")
        path = run_path.split("@", 1)[0] if isinstance(run_path, str) else ""
        if (run.get("head_sha") != sha or run.get("event") != "pull_request" or path != WORKFLOW
                or not isinstance(associated, list)
                or not any(isinstance(pr, dict) and pr.get("number") == number for pr in associated)):
            raise Refusal("Unknown or non-PR workflow execution applies to this head")
        workflow_id = run.get("workflow_id")
        rank_values = (run.get("run_number"), run.get("run_attempt"), run.get("id"))
        if (not isinstance(workflow_id, int) or isinstance(workflow_id, bool)
                or any(not isinstance(value, int) or isinstance(value, bool) for value in rank_values)):
            raise Refusal("Workflow execution has no stable identity")
        previous = by_workflow.get(workflow_id)
        rank = rank_values
        previous_rank = ((previous["run_number"], previous["run_attempt"], previous["id"])
                         if previous else None)
        if previous_rank is None or rank > previous_rank:
            by_workflow[workflow_id] = run
    if len(by_workflow) != 1:
        raise Refusal("Unexpected Dev PR workflow policy or multiple workflow identities")
    return list(by_workflow.values())


def check_job_evidence(api, number, sha, files):
    check_commit_statuses(api, sha)
    runs = check_runs(api, sha)
    by_id = {}
    external = []
    for run in runs:
        if (not isinstance(run, dict) or not isinstance(run.get("app"), dict)
                or run["app"].get("slug") != "github-actions"):
            external.append(run)
            continue
        if (not isinstance(run.get("id"), int) or isinstance(run.get("id"), bool)
                or not isinstance(run.get("name"), str)):
            raise Refusal("Exact-head check run has an invalid identity")
        by_id[str(run["id"])] = run
    for run in external:
        # CodeRabbit posts a review check run beside its commit status: `success` when it
        # reviewed, `neutral` when its review limit skipped the PR (#749), `skipped` when it skips
        # the review for any reason, a PR over its file limit among them (#1043). None is CI
        # evidence; the approval is enforced separately below. Identified by the GitHub-assigned
        # app slug, which another app cannot claim; any other state still refuses.
        if (isinstance(run, dict) and isinstance(run.get("app"), dict)
                and run["app"].get("slug") == "coderabbitai"
                and run.get("status") == "completed"
                and run.get("conclusion") in ("success", "neutral", "skipped")):
            continue
        # Dependabot validates its own config on any commit that changes .github/dependabot.yml
        # (so on every head that merges such a dev change in). Only its successful config check is
        # accepted; a failed validation, or any other Dependabot run, still refuses.
        if (isinstance(run, dict) and isinstance(run.get("app"), dict)
                and run["app"].get("slug") == "dependabot"
                and run.get("name") == ".github/dependabot.yml"
                and run.get("status") == "completed"
                and run.get("conclusion") == "success"):
            continue
        name = run.get("name", "<unnamed>") if isinstance(run, dict) else "<unnamed>"
        raise Refusal(f"Unknown external check policy: {name}")
    latest = workflow_runs(api, sha, number)
    evidence = {}
    matched_ids = set()
    for workflow in latest:
        if workflow.get("status") != "completed" or workflow.get("conclusion") != "success":
            raise Refusal(f"Latest workflow run {workflow.get('id')} is "
                          f"{workflow.get('status')}/{workflow.get('conclusion')}")
        jobs = paged(api, f"repos/{REPO}/actions/runs/{workflow['id']}/jobs?filter=latest", "jobs")
        expected = required_jobs(files)
        found = set()
        for job in jobs:
            if not isinstance(job, dict):
                raise Refusal("Workflow job response contains an invalid item")
            name = job.get("name")
            if name not in EXPECTED or name in found:
                raise Refusal(f"Unknown or duplicate Actions job: {name!r}")
            found.add(name)
            check_url = job.get("check_run_url")
            match = re.search(r"/(\d+)$", check_url) if isinstance(check_url, str) else None
            check = by_id.get(match.group(1)) if match else None
            if (not check or check.get("head_sha") != sha or check.get("name") != name
                    or check.get("status") != "completed" or check.get("conclusion") != job.get("conclusion")
                    or job.get("status") != "completed"):
                raise Refusal(f"Check run for {name} is missing, stale, or incomplete")
            matched_ids.add(match.group(1))
            if job.get("conclusion") == "skipped" and expected[name]:
                raise Refusal(f"Required job {name} was skipped")
            if expected[name] and job.get("conclusion") != "success":
                raise Refusal(f"Required job {name} is {job.get('conclusion')}")
            if not expected[name] and job.get("conclusion") not in ("success", "skipped"):
                raise Refusal(f"Path-gated job {name} is {job.get('conclusion')}")
            evidence[name] = check.get("html_url", "")
        missing = EXPECTED - found
        if missing:
            raise Refusal(f"Missing expected Actions jobs: {', '.join(sorted(missing))}")
    if matched_ids != set(by_id):
        raise Refusal("Unknown or stale GitHub Actions check run exists on --head")
    return evidence


def valid_receipt(path, number, sha):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as source:
            receipt = json.load(source)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Refusal("Review receipt is unreadable JSON") from error
    required = {"repository", "pr", "head_sha", "reviewer", "session", "verdict", "evidence"}
    if (not isinstance(receipt, dict) or set(receipt) != required or receipt.get("repository") != REPO
            or receipt.get("pr") != number or receipt.get("head_sha") != sha
            or receipt.get("verdict") not in ("APPROVED", "OWNER_CHECK")
            or any(not isinstance(receipt.get(k), str) or not receipt[k].strip()
                   for k in ("reviewer", "session", "evidence"))
            or not receipt["reviewer"].lower().startswith(("gpt-6.1 sol", "claude"))):
        raise Refusal("Review receipt must attest this repository, PR, head, reviewer, session, and approval "
                      "or owner check")
    return receipt


OWNER_CHECK_RETURN = "review: changes requested"
OWNER_CHECK_PREFIX = "owner check:"


def first_line(comment):
    lines = comment["body"].splitlines()
    return lines[0] if lines else ""


def owner_check_urls(comments, sha, author):
    # The closed list of recognised forms is in the "Owner-check receipt" section of
    # plan/development/dev-merge-guard.md. The guard reads these comments from GitHub; the receipt's own text is
    # never read for them. Returns the URLs of the last return and of the owner check that answers it.
    for comment in comments:
        user = comment.get("user")
        if not isinstance(user, dict) or not isinstance(user.get("login"), str):
            raise Refusal("Conversation comments are incomplete")
    heads = [first_line(comment) for comment in comments]
    returns = [index for index, line in enumerate(heads) if line.startswith(OWNER_CHECK_RETURN)]
    if not returns:
        raise Refusal(f'Owner-check receipt: no "{OWNER_CHECK_RETURN}" comment on the PR')
    last_return = returns[-1]
    # The sha is matched as a whole token: a longer hex string that starts or ends with it does not name the head.
    named = re.compile(rf"(?<![0-9a-f]){re.escape(sha)}(?![0-9a-f])")
    for index in range(last_return + 1, len(comments)):
        if (comments[index]["user"]["login"] == author and heads[index].startswith(OWNER_CHECK_PREFIX)
                and named.search(heads[index])):
            return [comments[last_return].get("html_url", ""), comments[index].get("html_url", "")]
    raise Refusal(f'Owner-check receipt: no "{OWNER_CHECK_PREFIX}" comment by the PR author naming --head after '
                  "the last review return")


KEPT_REVIEW_FILES = ("docs/LESSONS.md", "docs/MISTAKES.md")


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool)


def approved_on(latest, commit):
    # The standing approvals bound to one commit: each non-author reviewer's latest review, APPROVED on that commit.
    return [r for r in latest.values() if r.get("state") == "APPROVED" and r.get("commit_id") == commit]


def kept_review(api, number, sha, kept_sha, latest, file_records, dev_sha):
    # A head that keeps its review (plan/development/dev-merge-guard.md "Kept review"): the approval on an earlier
    # commit of this PR stands when, in case (a), only docs/LESSONS.md and docs/MISTAKES.md changed since it, or, in
    # case (b), the branch merged a dev commit since it and --head differs from merging that commit into the earlier
    # commit only in those two files. Local git history picks the case (GitHub.kept_history). In both cases the PR
    # removes or changes no line of the base's docs/LESSONS.md. The docs/MISTAKES.md diff is the operator's to read.
    # Ordered cheapest first: the local approval read, the local history read, one compare in case (a), then the
    # paged commit list.
    approvals = approved_on(latest, kept_sha)
    if not approvals:
        raise Refusal("Kept review: no standing independent approval is bound to --kept-review-from")
    history = api.kept_history(kept_sha, sha, dev_sha)
    if history is None:
        compare = api.api(f"repos/{REPO}/compare/{kept_sha}...{sha}")
        files = compare.get("files") if isinstance(compare, dict) else None
        if (not isinstance(compare, dict) or not is_count(compare.get("behind_by")) or not isinstance(files, list)
                or any(not isinstance(f, dict) or not isinstance(f.get("filename"), str) for f in files)):
            raise Refusal("Kept review: the comparison of --kept-review-from with --head is incomplete")
        if compare.get("status") != "ahead" or compare["behind_by"] != 0:
            raise Refusal("Kept review: --head is not strictly ahead of --kept-review-from")
        if (len(files) > len(KEPT_REVIEW_FILES) or any(f["filename"] not in KEPT_REVIEW_FILES for f in files)
                or any(f.get("previous_filename") is not None or f.get("status") == "renamed" for f in files)):
            raise Refusal("Kept review: files other than docs/LESSONS.md and docs/MISTAKES.md changed since "
                          "--kept-review-from")
        kept = {"from": kept_sha, "case": "a", "files": [f["filename"] for f in files]}
    else:
        kept = {"from": kept_sha, "case": "b", "files": history["changed"], "merge": history["merge"],
                "base_commit": history["base_commit"], "conflicts": history["conflicts"]}
    for record in file_records:
        # Both names, as changed_files reads them: a rename away from docs/LESSONS.md removes the base's lessons.
        if "docs/LESSONS.md" in (record.get("filename"), record.get("previous_filename")):
            if record.get("filename") != "docs/LESSONS.md" or not is_count(record.get("deletions")):
                raise Refusal("Kept review: the PR file record for docs/LESSONS.md is a rename or has no deletion "
                              "count")
            if record["deletions"] != 0:
                raise Refusal("Kept review: the PR removes or changes a line of the base's docs/LESSONS.md")
    commits = paged(api, f"repos/{REPO}/pulls/{number}/commits", "")
    if any(not isinstance(c, dict) or not isinstance(c.get("sha"), str) for c in commits):
        raise Refusal("Kept review: the PR commit list is incomplete")
    if kept_sha not in {c["sha"] for c in commits}:
        raise Refusal("Kept review: --kept-review-from is not a commit of this PR")
    return kept, [r.get("html_url", "") for r in approvals]


def review_evidence(api, number, sha, author, receipt_path, comments, *, file_records, dev_sha,
                    kept_review_from=None):
    reviews = paged(api, f"repos/{REPO}/pulls/{number}/reviews", "")
    latest = {}
    for review in reviews:
        if not isinstance(review, dict):
            raise Refusal("Review response contains an invalid item")
        reviewer = review.get("user")
        if reviewer is not None and not isinstance(reviewer, dict):
            raise Refusal("Review response contains an invalid reviewer")
        login = (reviewer or {}).get("login")
        if login is not None and not isinstance(login, str):
            raise Refusal("Review response contains an invalid reviewer")
        if not login or login == author or review.get("state") not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            continue
        submitted = review.get("submitted_at") or ""
        if not isinstance(submitted, str):
            raise Refusal("Review response has an invalid submission time")
        # GitHub returns reviews chronologically, so the later item wins timestamp ties.
        if login not in latest or submitted >= (latest[login].get("submitted_at") or ""):
            latest[login] = review
    if any(r.get("state") == "CHANGES_REQUESTED" for r in latest.values()):
        raise Refusal("An outstanding changes-requested review remains")
    approvals = approved_on(latest, sha)
    receipt = valid_receipt(receipt_path, number, sha)
    kept = None
    if receipt and receipt["verdict"] == "OWNER_CHECK":
        # An owner-check receipt replaces the approval requirement; it never waives the other gates below.
        kind, approval_urls = "owner-check", owner_check_urls(comments, sha, author)
    elif approvals or receipt:
        kind, approval_urls = "receipt" if receipt else "GitHub", [r.get("html_url", "") for r in approvals]
    elif kept_review_from:
        kept, approval_urls = kept_review(api, number, sha, kept_review_from, latest, file_records, dev_sha)
        kind = "kept-review"
    else:
        raise Refusal("No independent approval is bound to --head")
    query = ("query($owner:String!, $name:String!, $number:Int!, $endCursor:String) {"
             "repository(owner:$owner,name:$name){pullRequest(number:$number){reviewThreads(first:100,after:$endCursor){"
             "nodes{id isResolved isOutdated} pageInfo{hasNextPage endCursor}}}}}")
    cursor, unresolved = None, []
    for _ in range(100):
        fields = (("query", query), ("owner", "uhstray-io"), ("name", "agent-cloud"),
                  ("number", str(number)), ("endCursor", cursor or "null"))
        data = api.api("graphql", fields)
        try:
            threads = data["data"]["repository"]["pullRequest"]["reviewThreads"]
        except (KeyError, TypeError) as error:
            raise Refusal("Review-thread response is incomplete") from error
        nodes, page_info = threads.get("nodes"), threads.get("pageInfo")
        if not isinstance(nodes, list) or not isinstance(page_info, dict):
            raise Refusal("Review-thread response is incomplete")
        for node in nodes:
            if not isinstance(node, dict) or not isinstance(node.get("isResolved"), bool):
                raise Refusal("Review-thread resolution evidence is incomplete")
            if not node["isResolved"]:
                unresolved.append(node)
        has_next = page_info.get("hasNextPage")
        if not isinstance(has_next, bool):
            raise Refusal("Review-thread pagination metadata is incomplete")
        if not has_next:
            break
        cursor = page_info.get("endCursor")
        if not isinstance(cursor, str) or not cursor:
            raise Refusal("Review-thread pagination is incomplete")
    else:
        raise Refusal("Review-thread pagination limit reached")
    if unresolved:
        raise Refusal(f"{len(unresolved)} unresolved review thread(s) remain")
    return kind, approval_urls, receipt, kept


def live_dev_sha(api):
    """The commit GitHub's dev ref points at now. Refuses an unreadable answer rather than raising."""
    live = api.api(f"repos/{REPO}/git/ref/heads/dev")
    live_object = live.get("object") if isinstance(live, dict) else None
    live_sha = live_object.get("sha") if isinstance(live_object, dict) else None
    if not isinstance(live_sha, str) or not SHA.fullmatch(live_sha):
        raise Refusal("Release budget: GitHub's dev ref is unreadable")
    return live_sha


def check_release_budget(api, file_records, acknowledged=False):
    # Policy 10 R4, R5: a merge may not take its release past 100 pull requests, or past 120 changed files when it
    # adds a path; R12 suspends both until the carry-over tag exists. The count is taken at the dev tip GitHub
    # reports now. The pull request's base.sha is not that tip: it was stale on each of the 8 open pull
    # requests that `gh pr list -L 8` returned (2026-11-12).
    live_sha = live_dev_sha(api)
    # The post-change path of each file: a rename counts once, under its new name; a deletion under its old one.
    dev_sha, before, after = api.release_budget([f["filename"] for f in file_records])
    if dev_sha != live_sha:
        raise Refusal(f"Release budget: local origin/dev {dev_sha[:12]} is not GitHub's dev {live_sha[:12]}; "
                      "refusing to count a stale release")
    limits = after["limits"]
    since = after["from"] or "the first commit"
    readout = (f"BUDGET: after this merge {after['prs']}/{limits['prs']} pull requests and "
               f"{after['files']}/{limits['files']} files since {since}")
    if after["transition"]:
        readout += f" (transition: policy 10 R12, no limit applies before {semver.TRANSITION_TAG})"
    elif after["warn"]:
        readout += " (warn: 80% of a limit)"
    # R5: a pull request adding no new path may pass the file limit; only the pull request limit binds it.
    over_prs = after["prs"] > limits["prs"]
    over_files = after["files"] > limits["files"] and after["files"] > before["files"]
    # R10: the operator may approve a named release going over a limit at dev intake (--budget-acknowledged).
    waived = acknowledged and not after["transition"] and (over_prs or over_files)
    if waived:
        readout += " (over the limit: acknowledged by the operator, policy 10 R10)"
    print(readout)
    if after["transition"] or waived:
        return after
    if over_prs:
        raise Refusal(f"Release full: this merge makes {after['prs']} pull requests (limit {limits['prs']}) "
                      f"since {since}; promote the release first (policy 10 R4, R5)")
    if over_files:
        raise Refusal(f"Release full: this merge makes {after['files']} changed files (limit {limits['files']}) "
                      f"since {since}; promote the release first (policy 10 R4, R5). A pull request that adds no "
                      "new path, such as a revert, may still merge")
    return after


def is_test_path(path):
    # The paths counted as test code: any tests/ directory (each pytest testpath and the BATS suite), any conftest.py,
    # and pyproject.toml. Not counted: uv.lock, and Rust tests written in src/ (#[cfg(test)]), which cargo test runs.
    posix = PurePosixPath(path)
    return "tests" in posix.parts[:-1] or posix.name == "conftest.py" or path == "pyproject.toml"


def check_dev_drift(api, number, sha, dev_sha, acknowledged):
    # docs/MISTAKES.md 5.23: a green head that lacks test-path changes already on dev is merged into dev untested.
    behind, paths = api.dev_drift(number, sha, dev_sha)
    tests = sorted(path for path in paths if is_test_path(path))
    print(f"DEV: this head lacks {behind} commits of dev {dev_sha[:12]}; {len(tests)} test paths among their changes")
    if tests and not acknowledged:
        shown = ", ".join(tests[:5]) + (f" (+{len(tests) - 5} more)" if len(tests) > 5 else "")
        raise Refusal(f"dev {dev_sha[:12]} holds {behind} commits this head lacks, and they change test paths: "
                      f"{shown}. Merge origin/dev into the branch, run both review passes on the new head and post "
                      "their statuses (docs/MISTAKES.md 5.25), get the new head reviewed, and let CI run on it, or "
                      "pass --dev-drift-acknowledged (docs/MISTAKES.md 5.23)")


def validate(api, number, sha, receipt_path, *, dev_drift_acknowledged=False, budget_acknowledged=False,
             kept_review_from=None):
    pr = get_pr(api, number)
    base_sha = check_pr(pr, number, sha)
    files, file_records = changed_files(api, number)
    # The readout prints on every run that reaches the count, release-script PRs included, so the budget comes before
    # the path refusals. A budget refusal still names a protected path first: that is the operator-merge answer.
    try:
        budget = check_release_budget(api, file_records, budget_acknowledged)
    except Refusal:
        check_protected_paths(files)
        raise
    check_protected_paths(files)
    check_dev_drift(api, number, sha, budget["dev_ref"], dev_drift_acknowledged)
    check_workflow_change(api, base_sha, sha, file_records)
    comments = paged(api, f"repos/{REPO}/issues/{number}/comments", "")
    if any(not isinstance(comment, dict) or not isinstance(comment.get("body"), str) for comment in comments):
        raise Refusal("Conversation comments are incomplete")
    checks = check_job_evidence(api, number, sha, files)
    approval, approvals, receipt, kept = review_evidence(api, number, sha, pr["user"]["login"], receipt_path,
                                                         comments, file_records=file_records,
                                                         dev_sha=budget["dev_ref"],
                                                         kept_review_from=kept_review_from)
    current_pr = get_pr(api, number)
    current_base_sha = check_pr(current_pr, number, sha)
    if current_base_sha != base_sha or current_pr["head"]["sha"] != pr["head"]["sha"]:
        raise Refusal("PR base or head moved while collecting merge evidence")
    return {"checks": checks, "approval": approval, "approvals": approvals, "receipt": receipt,
            "comments": len(comments), "base_sha": base_sha, "head_sha": sha, "title": current_pr["title"],
            "budget": budget, "kept_review": kept}


def main(argv=None, api=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", required=True, type=int, help="pull request number")
    parser.add_argument("--head", required=True, help="full expected head commit SHA")
    parser.add_argument("--merge", action="store_true", help="perform one SHA-bound merge after all gates pass")
    parser.add_argument("--feedback-addressed", action="store_true",
                        help="attest actionable review and ordinary-comment feedback is addressed")
    parser.add_argument("--review-receipt", help="JSON receipt for an independent Sol/Claude review or owner check")
    parser.add_argument("--dev-drift-acknowledged", action="store_true",
                        help="merge although dev holds test-path changes this head lacks (docs/MISTAKES.md 5.23)")
    parser.add_argument("--budget-acknowledged", action="store_true",
                        help="merge although the release is over a policy 10 limit; the operator approves it per "
                             "release (R10)")
    parser.add_argument("--kept-review-from", metavar="SHA",
                        help="full SHA of an earlier commit of this PR whose standing approval --head keeps, when "
                             "only docs/LESSONS.md and docs/MISTAKES.md changed since it")
    args = parser.parse_args(argv)
    if not SHA.fullmatch(args.head):
        parser.error("--head must be a full 40-character lowercase SHA")
    if args.kept_review_from is not None:
        if not SHA.fullmatch(args.kept_review_from):
            parser.error("--kept-review-from must be a full 40-character lowercase SHA")
        if args.kept_review_from == args.head:
            parser.error("--kept-review-from must name an earlier commit than --head")
        if args.review_receipt:
            parser.error("--kept-review-from and --review-receipt cannot be combined")
    if args.merge and not args.feedback_addressed:
        parser.error("--merge requires --feedback-addressed attestation")
    api = api or GitHub()

    def gate():
        return validate(api, args.pr, args.head, args.review_receipt,
                        dev_drift_acknowledged=args.dev_drift_acknowledged,
                        budget_acknowledged=args.budget_acknowledged, kept_review_from=args.kept_review_from)

    try:
        evidence = gate()
        print(f"PASS: PR {args.pr} head {args.head}; {len(evidence['checks'])} expected checks; "
              f"approval={evidence['approval']}; "
              f"{evidence['comments']} conversation comments read")
        kept = evidence.get("kept_review")
        if kept:
            print(f"KEPT REVIEW: approval on {kept['from']} kept by --head: {', '.join(evidence['approvals'])}")
            if kept["case"] == "a":
                print(f"KEPT REVIEW: case (a), no merge on --head since {kept['from']}")
                print(f"KEPT REVIEW: files changed since {kept['from']}: {', '.join(kept['files']) or 'none'}")
            else:
                print(f"KEPT REVIEW: case (b), merge {kept['merge']} brought in dev commit {kept['base_commit']}")
                print(f"KEPT REVIEW: files conflicting when {kept['base_commit']} merges into {kept['from']}: "
                      f"{', '.join(kept['conflicts']) or 'none'}")
                print(f"KEPT REVIEW: files --head changes beyond that merge: {', '.join(kept['files']) or 'none'}")
            print(f"MISTAKES: the operator reads the docs/MISTAKES.md diff since {kept['from']}; "
                  "the guard does not check it")
        if not args.merge:
            print("Read-only validation only; no feedback attestation supplied and no merge attempted.")
            return 0
        # Re-read every gate immediately before the single mutating command.
        refreshed = gate()
        if (refreshed["base_sha"] != evidence["base_sha"]
                or refreshed["head_sha"] != evidence["head_sha"]):
            raise Refusal("PR base or head moved between merge-gate validations")
        # The budget was counted at one dev tip; a merge into dev since then would count against it unseen, and
        # gh pr merge cannot pin the base. One last read narrows that window to this call.
        if live_dev_sha(api) != refreshed["budget"]["dev_ref"]:
            raise Refusal("dev moved after the release budget was counted; run the guard again")
        try:
            api.merge(args.pr, args.head, refreshed["title"])
        except Refusal:
            pr = get_pr(api, args.pr)
            if (isinstance(pr, dict) and pr.get("merged")
                    and isinstance(pr.get("head"), dict) and pr["head"].get("sha") == args.head):
                print(f"PASS: PR {args.pr} is merged at expected head {args.head}")
                return 0
            raise
        pr = get_pr(api, args.pr)
        if (not isinstance(pr, dict) or not pr.get("merged")
                or not isinstance(pr.get("head"), dict) or pr["head"].get("sha") != args.head):
            raise Refusal("Merge command returned; read-back does not confirm this PR/head merged")
        print(f"PASS: PR {args.pr} merged at expected head {args.head}")
        return 0
    except Refusal as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
