#!/usr/bin/env python3
"""Review one successful Authentik check-mode record and optionally back it up locally.

Read-only by default. The record is non-secret, but the operator must independently
verify that --site-config names a private site-config feature checkout and obtain
separate authorization and review before integrating the backup. The digest argument
checks a match only; it is not evidence of review or authorization. This command does
not publish or load the backup; separate integration is required.

The operator token is read from stdin. A backup requires both --site-config and
--reviewed-sha512; each invocation validates a fresh task read before creating one 0600 file.
"""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "platform/workflows/service-onboarding/lib"))
import step_results  # noqa: E402
from semaphore_seed import API, Refusal  # noqa: E402

TEMPLATE_NAME = "Deploy Authentik (Dev)"
PLAYBOOK = "platform/playbooks/deploy-authentik.yml"
RECORD_KEY = "authentik_inference_oauth_recovery_record"
CANDIDATE_KEY = "inference_oauth_recovery_candidate"
LEGACY_MARKER = "inference-recovery-candidate:"
CHECKOUT_TASK = "Clone or update agent-cloud monorepo"
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
RECORD_PATTERN = re.compile(
    r"inference-record:"
    rf"({UUID}):"
    r"([0-9a-f]{128}):"
    rf"({UUID}):"
    r"([1-9][0-9]*):"
    rf"({UUID}):"
    rf"({UUID}):"
    rf"({UUID}):"
    rf"({UUID})"
)
SHA512_PATTERN = re.compile(r"[0-9a-f]{128}\Z")
GIT_DIFF = re.compile(r"diff --git a/(\S+) b/(\S+)\Z")
GIT_FILE_MODE = re.compile(r"(new file mode|deleted file mode) [0-7]{6}\Z")
GIT_INDEX = re.compile(r"index ([0-9a-f]+)\.\.([0-9a-f]+)(?: [0-7]{6})?\Z")
GIT_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?\Z")
def _positive_id(value, label):
    if not value.isdecimal() or int(value) <= 0:
        raise argparse.ArgumentTypeError(f"{label} must be a positive decimal integer")
    return int(value)


def _git(root, *args):
    try:
        result = subprocess.run(["git", "-C", str(root), *args], check=True,
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        raise Refusal("site-config checkout metadata could not be verified") from None
    return result.stdout.strip()


def _no_symlink_components(path):
    path = Path(os.path.abspath(path))
    current = Path(path.anchor)
    for component in path.parts[1:]:
        current /= component
        try:
            if stat.S_ISLNK(current.lstat().st_mode):
                raise Refusal("site-config paths may not traverse symlinks")
        except FileNotFoundError:
            break


def _validate_checkout(root):
    root = Path(os.path.abspath(root))
    _no_symlink_components(root)
    if not root.is_dir():
        raise Refusal("site-config root must be an existing Git checkout")
    top = _git(root, "rev-parse", "--show-toplevel")
    if os.path.abspath(top) != str(root):
        raise Refusal("--site-config must name the Git checkout root")
    branch = _git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch in {"main", "dev"}:
        raise Refusal("backup is allowed only in a site-config feature checkout")
    origin = _git(root, "remote", "get-url", "origin")
    origin_path = urlsplit(origin).path if "://" in origin else origin
    if origin_path.rstrip("/").split("/")[-1].removesuffix(".git") != "site-config":
        raise Refusal("origin must name the site-config repository")

    inventory = root / "inventory"
    production = inventory / "production.yml"
    _no_symlink_components(production)
    if (inventory.is_symlink() or not inventory.is_dir() or production.is_symlink()
            or not production.is_file()):
        raise Refusal("site-config checkout lacks a regular inventory/production.yml")
    return root


def _template(api):
    rows = api("/templates")
    if not isinstance(rows, list):
        raise Refusal("Semaphore template list is unreadable")
    matches = [row for row in rows if isinstance(row, dict) and row.get("name") == TEMPLATE_NAME]
    if len(matches) != 1 or type(matches[0].get("id")) is not int or matches[0]["id"] <= 0:
        raise Refusal("Expected one exact Deploy Authentik (Dev) template")
    template = api(f"/templates/{matches[0]['id']}")
    if (not isinstance(template, dict) or template.get("id") != matches[0]["id"]
            or template.get("name") != TEMPLATE_NAME or template.get("playbook") != PLAYBOOK):
        raise Refusal("Deploy Authentik (Dev) template binding differs")
    return template


def _check_overrides(task, params, environment):
    for source in (task, params, environment):
        for key in ("playbook", "git_branch", "limit", "arguments"):
            if key not in source or source[key] in (None, "", [], {}):
                continue
            raise Refusal("Task contains a playbook, branch, limit or arguments override")


def _task_record(api, project, task_id, inventory_id, commit):
    task = api(f"/tasks/{task_id}")
    if (not isinstance(task, dict) or type(task.get("id")) is not int or task["id"] != task_id
            or type(task.get("project_id")) is not int or task["project_id"] != project
            or task.get("status") != "success"):
        raise Refusal("Selected task is not a successful task in the requested project")
    template = _template(api)
    if type(task.get("template_id")) is not int or task["template_id"] != template["id"]:
        raise Refusal("Selected task did not use Deploy Authentik (Dev)")
    if type(template.get("inventory_id")) is not int or template["inventory_id"] != inventory_id:
        raise Refusal("Current template inventory differs from --inventory")
    if task.get("inventory_id") is not None and (
            type(task.get("inventory_id")) is not int or task["inventory_id"] != inventory_id):
        raise Refusal("Selected task has a conflicting inventory override")
    params = task.get("params")
    if not isinstance(params, dict) or params.get("dry_run") is not True:
        raise Refusal("Selected task did not record check mode")
    if task.get("commit_hash") != commit:
        raise Refusal("Selected task commit differs from --commit")
    try:
        environment = json.loads(task.get("environment"))
    except (TypeError, ValueError):
        raise Refusal("Selected task environment is unreadable") from None
    if not isinstance(environment, dict) or environment.get("service_branch") != "dev":
        raise Refusal("Selected task did not record service_branch=dev")
    _check_overrides(task, params, environment)

    rows = api(f"/tasks/{task_id}/output")
    if not isinstance(rows, list):
        raise Refusal("Selected task output is unreadable")
    return _parse_output(rows, task_id)


def _checkout_source_ranges(lines):
    ranges = []
    checkout_task = False
    diff_phase = None
    diff_paths = None
    diff_hashes = None
    file_operation = None
    hunk_remaining = None
    hunk_start = None
    for index, line in enumerate(lines):
        if line.startswith("TASK [") and "]" in line:
            if hunk_remaining is not None and hunk_start < index:
                ranges.append((hunk_start, index, False))
            checkout_task = line[6:line.index("]")] == CHECKOUT_TASK
            diff_phase = None
            diff_paths = None
            diff_hashes = None
            file_operation = None
            hunk_remaining = None
            hunk_start = None
        elif checkout_task and (diff_match := GIT_DIFF.fullmatch(line)):
            if hunk_remaining is not None and hunk_start < index:
                ranges.append((hunk_start, index, False))
            diff_phase = "index"
            diff_paths = diff_match.groups()
            diff_hashes = None
            file_operation = None
            hunk_remaining = None
            hunk_start = None
        elif checkout_task and diff_phase == "index":
            if line.startswith(("new file mode", "deleted file mode")):
                mode_match = GIT_FILE_MODE.fullmatch(line)
                if mode_match is None or file_operation is not None:
                    diff_phase = None
                else:
                    file_operation = "new" if mode_match.group(1) == "new file mode" else "deleted"
                continue
            index_match = GIT_INDEX.fullmatch(line)
            if index_match:
                diff_hashes = index_match.groups()
                diff_phase = "old"
            else:
                diff_phase = None
        elif checkout_task and diff_phase == "old":
            old_hash, new_hash = diff_hashes
            zero_old = not old_hash.strip("0")
            zero_new = not new_hash.strip("0")
            if ((line == "--- /dev/null" and file_operation == "new" and zero_old and not zero_new)
                    or (line == f"--- a/{diff_paths[0]}" and file_operation != "new" and not zero_old)):
                diff_phase = "new"
            else:
                diff_phase = None
        elif checkout_task and diff_phase == "new":
            old_hash, new_hash = diff_hashes
            zero_new = not new_hash.strip("0")
            if ((line == "+++ /dev/null" and file_operation == "deleted" and zero_new)
                    or (line == f"+++ b/{diff_paths[1]}" and file_operation != "deleted" and not zero_new)):
                diff_phase = "hunks"
            else:
                diff_phase = None
        elif checkout_task and diff_phase == "hunks" and hunk_remaining is None:
            match = GIT_HUNK.fullmatch(line)
            if match:
                old_start, new_start = int(match.group(1)), int(match.group(3))
                old_count = int(match.group(2)) if match.group(2) is not None else 1
                new_count = int(match.group(4)) if match.group(4) is not None else 1
                if ((file_operation == "new" and (old_start != 0 or old_count != 0))
                        or (file_operation == "deleted" and (new_start != 0 or new_count != 0))):
                    diff_phase = None
                else:
                    hunk_remaining = [old_count, new_count]
                    hunk_start = index + 1
                    if hunk_remaining == [0, 0]:
                        hunk_remaining = None
                        hunk_start = None
            else:
                diff_phase = None
        elif checkout_task and diff_phase == "hunks" and hunk_remaining is not None:
            if line == r"\ No newline at end of file":
                continue
            if line.startswith(" ") and hunk_remaining[0] and hunk_remaining[1]:
                hunk_remaining[0] -= 1
                hunk_remaining[1] -= 1
            elif line.startswith("-") and hunk_remaining[0]:
                hunk_remaining[0] -= 1
            elif line.startswith("+") and hunk_remaining[1]:
                hunk_remaining[1] -= 1
            else:
                if hunk_start < index:
                    ranges.append((hunk_start, index, False))
                diff_phase = None
                hunk_remaining = None
                hunk_start = None
            if hunk_remaining == [0, 0]:
                ranges.append((hunk_start, index + 1, True))
                hunk_remaining = None
                hunk_start = None
    if hunk_remaining is not None and hunk_start < len(lines):
        ranges.append((hunk_start, len(lines), False))
    return ranges


def _parse_output(rows, task_id):
    lines = []
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("task_id")) is not int
                or row["task_id"] != task_id or not isinstance(row.get("output"), str)):
            raise Refusal("Selected task output metadata is malformed")
        output_lines = step_results.ANSI.sub("", row["output"]).splitlines()
        lines.extend(output_lines)

    source_ranges = _checkout_source_ranges(lines)
    source_range_index = 0
    evidence_lines = []
    for index, line in enumerate(lines):
        while source_range_index < len(source_ranges) and source_ranges[source_range_index][1] <= index:
            source_range_index += 1
        in_diff_range = (source_range_index < len(source_ranges)
                         and source_ranges[source_range_index][0] <= index)
        source_line = in_diff_range and source_ranges[source_range_index][2]
        incomplete_line = in_diff_range and not source_ranges[source_range_index][2]
        if source_line:
            continue
        if LEGACY_MARKER in line:
            raise Refusal("Selected task contains obsolete debug recovery evidence")
        if incomplete_line:
            continue
        evidence_lines.append(line)
        match = step_results.RUN.match(line)
        if not match:
            continue
        try:
            stats = json.loads(match.group(1))
        except ValueError:
            raise Refusal("Selected task step result stats are malformed") from None
        if not isinstance(stats, dict):
            raise Refusal("Selected task step result stats are malformed")
        plural = stats.get("step_results")
        singular = stats.get("step_result")
        if isinstance(plural, list):
            if not plural:
                raise Refusal("Selected task step result list is empty")
            if any(not isinstance(result, dict) for result in plural):
                raise Refusal("Selected task step result list is malformed")
            if "step_result" in stats and not isinstance(singular, dict):
                raise Refusal("Selected task step result mirror is malformed")
            if "step_result" in stats and singular != plural[-1]:
                raise Refusal("Selected task step result mirrors conflict")
        elif ("step_results" in stats and not isinstance(plural, list)
              or "step_result" in stats and not isinstance(singular, dict)):
            raise Refusal("Selected task step result mirror is malformed")
    results = step_results.results_in(evidence_lines)
    candidates = []
    oidc_steps = [result for result in results
                  if result.get("service") == "authentik" and result.get("step") == "oidc-config"]
    for result in results:
        evidence = result.get("evidence")
        if not isinstance(evidence, dict):
            if result.get("service") == "authentik" and result.get("step") == "oidc-config":
                raise Refusal("Selected task OIDC step evidence is malformed")
            continue
        if CANDIDATE_KEY not in evidence:
            continue
        if (result.get("schema") != "agentcloud/step-result/v1"
                or result.get("service") != "authentik"
                or result.get("step") != "oidc-config"
                or result.get("status") != "pass"
                or result.get("check_mode") is not True):
            raise Refusal("Selected task recovery evidence is unrelated or did not pass in check mode")
        record = evidence[CANDIDATE_KEY]
        if not isinstance(record, str) or RECORD_PATTERN.fullmatch(record) is None:
            raise Refusal("Selected task recovery evidence is malformed")
        candidates.append(record)
    if candidates and len(oidc_steps) != 1:
        raise Refusal("Selected task contains ambiguous Authentik OIDC step records")
    if len(candidates) > 1:
        raise Refusal("Selected task contains ambiguous recovery records")
    return candidates[0] if candidates else None


def _digest(record):
    return hashlib.sha512(record.encode("utf-8")).hexdigest()


def _backup(root, digest, record):
    root = _validate_checkout(root)
    records = root / "records"
    _no_symlink_components(records)
    if records.exists():
        if records.is_symlink() or not records.is_dir():
            raise Refusal("records destination must be a regular directory")
    else:
        try:
            records.mkdir(mode=0o700)
        except OSError:
            raise Refusal("records destination could not be created") from None
    destination = records / f"inference-oauth-recovery-{digest}.yml"
    _no_symlink_components(destination)
    content = f"{RECORD_KEY}: {json.dumps(record)}\n".encode()
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or not destination.is_file():
            raise Refusal("backup destination is not a regular file")
        if destination.read_bytes() != content or stat.S_IMODE(destination.stat().st_mode) != 0o600:
            raise Refusal("backup destination exists with different contents or permissions")
        return destination, False
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    created = False
    identity = None
    try:
        fd = os.open(destination, flags, 0o600)
        created = True
        metadata = os.fstat(fd)
        identity = (metadata.st_dev, metadata.st_ino)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as backup:
            backup.write(content)
            backup.flush()
            os.fsync(backup.fileno())
    except OSError:
        if created:
            try:
                current = destination.lstat()
                if (current.st_dev, current.st_ino) == identity:
                    destination.unlink()
            except OSError:
                pass
        raise Refusal("backup could not be written") from None
    if stat.S_IMODE(destination.stat().st_mode) != 0o600:
        raise Refusal("backup permissions are not 0600")
    return destination, True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="Semaphore HTTPS origin")
    parser.add_argument("--project", required=True, type=lambda x: _positive_id(x, "--project"))
    parser.add_argument("--task", required=True, type=lambda x: _positive_id(x, "--task"))
    parser.add_argument("--inventory", required=True, type=lambda x: _positive_id(x, "--inventory"))
    parser.add_argument("--commit", required=True, help="full lowercase Agent Cloud commit SHA")
    parser.add_argument("--site-config", help="private site-config feature checkout root; optional local backup")
    parser.add_argument("--reviewed-sha512", help="record digest match only; required with --site-config")
    args = parser.parse_args()
    if re.fullmatch(r"[0-9a-f]{40}", args.commit) is None:
        parser.error("--commit must be a full lowercase SHA-1")
    if (args.site_config is None) != (args.reviewed_sha512 is None):
        parser.error("--site-config and --reviewed-sha512 must be supplied together")
    if args.reviewed_sha512 is not None and SHA512_PATTERN.fullmatch(args.reviewed_sha512) is None:
        parser.error("--reviewed-sha512 must be 128 lowercase hexadecimal characters")
    try:
        api = API(args.url, args.project, sys.stdin.read().strip())
        record = _task_record(api, args.project, args.task, args.inventory, args.commit)
        if record is None:
            if args.site_config is not None:
                raise Refusal("No matching recovery record remains in fresh task output; no backup was written")
            print("No matching recovery record found; no file written.")
            return 0
        digest = _digest(record)
        print(f"Record SHA512: {digest}")
        if args.site_config is None:
            return 0
        if digest != args.reviewed_sha512:
            raise Refusal("Fresh record digest does not match --reviewed-sha512")
        destination, created = _backup(args.site_config, digest, record)
        print(f"Backup {'written' if created else 'already matches'}: records/{destination.name}")
        print("Separate authorization, review and integration are still required; nothing was published.")
        return 0
    except Refusal as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("site-config checkout or backup could not be verified", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
