#!/usr/bin/env python3
"""Place a persistent input in a declared template's ISOLATED Semaphore environment.

A persistent input is a long-lived value a scheduled template reads on every run, such as
the OpenBao unseal key that Unseal OpenBao (Dev) reads. Unlike a seed input, it is never
removed after a task: this script creates it, or replaces it, and never deletes it. The
template's declaration in platform/semaphore/templates.yml lists the allowed names under
`persistent_inputs`; only those names are accepted.

The value arrives on stdin as one line. The operator token is read from a file, never argv.
Without --apply the script resolves and checks everything and changes nothing.

  # dry run: resolve and check everything, change nothing
  scripts/semaphore-persistent-input.py --template "Unseal OpenBao (Dev)" \\
      --input OPENBAO_UNSEAL_KEY --inventory <inventory-id> \\
      --url https://semaphore.example --token-file <token-file> < <value-file>

  # the real placement, with a backup committed to a local site-config clone first
  ... --apply --site-config-dir <site-config-clone> --token-file <token-file> < <value-file>

  # the real placement without a backup (the script warns loudly)
  ... --apply --token-file <token-file> < <value-file>

With --site-config-dir, the value is written to the clone's backup file as a commit on a new
branch named backup/openbao-unseal-key-<UTC date>. The branch is never pushed. The commit is
made before the Semaphore write, so a refused backup stops before Semaphore changes.
"""

import argparse
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from semaphore_seed import (  # noqa: E402
    API,
    Refusal,
    declaration,
    one_line,
    persistent_target,
    place_persistent_input,
    preflight,
)

# The site-config file each persistent input is backed up to, relative to the clone's top.
BACKUP_PATHS = {"OPENBAO_UNSEAL_KEY": "secrets/openbao/unseal_key.txt"}
BACKUP_BRANCH_PREFIX = "backup/openbao-unseal-key-"
BACKUP_MESSAGE = "chore(secrets): back up the OpenBao unseal key"


def utc_today():
    return datetime.now(UTC).strftime("%Y-%m-%d")


def git(site, *args):
    """One git subprocess in the clone. Every GIT_* variable is dropped: a hook exports GIT_DIR
    and friends, and a git command run with them set writes the wrong repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(site), *args], env=env, capture_output=True,
                          text=True, check=False)


def git_step(site, step, *args):
    """A git step that must succeed. A failure is refused by NAME of the step: git's own output
    can carry the clone's path, so it is never printed."""
    if git(site, *args).returncode != 0:
        raise Refusal(f"Site-config backup refused: git step '{step}' failed; nothing was written to Semaphore")
    return None


def backup_plan(site, name, value):
    """Every backup check, read-only. Returns None when the backup file already holds the
    value, or the new branch's name when a backup must be written. Refuses otherwise."""
    site = Path(site)
    branch = BACKUP_BRANCH_PREFIX + utc_today()
    relative = BACKUP_PATHS[name]
    if not site.is_dir():
        raise Refusal("Site-config directory is not a directory")
    top = git(site, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != site.resolve():
        raise Refusal("Site-config directory must be the top of a git work tree")
    if git(site, "status", "--porcelain").stdout.strip():
        raise Refusal("Site-config clone has uncommitted changes; commit or stash them first")
    path = site / relative
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise Refusal("Existing backup path is not a regular file; refused")
        if path.read_text() == value + "\n":
            # The file alone is not a backup: an ignored file passes the clean check above and
            # would never be pushed. Only a committed copy in HEAD counts.
            committed = git(site, "show", f"HEAD:{relative}")
            if committed.returncode != 0 or committed.stdout != value + "\n":
                raise Refusal("Backup file holds the value but HEAD does not; commit it before placing the input")
            print("Site-config backup is already present with the same value; no branch and no commit.")
            return None
        raise Refusal("Existing backup file differs from the value; refused, nothing overwritten")
    # Checked after the file, so a retry from the branch an earlier run made (the Semaphore
    # write failed after the backup commit) finds the same value and goes on.
    if git(site, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0:
        raise Refusal(f"Backup branch {branch} already exists; resolve it before backing up again")
    return branch


def write_backup(site, name, value, branch):
    """Create the branch, write the backup file with mode 0600, and commit it locally. Never pushes."""
    site = Path(site)
    relative = BACKUP_PATHS[name]
    git_step(site, "create backup branch", "switch", "-c", branch)
    try:
        (site / relative).parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(site / relative, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(value + "\n")
    except OSError:
        raise Refusal("Site-config backup refused: writing the backup file failed; "
                      "nothing was written to Semaphore") from None
    git_step(site, "stage backup file", "add", "--", relative)
    git_step(site, "commit backup", "commit", "-m", BACKUP_MESSAGE)
    print(f"Backup committed on branch {branch}; it is NOT pushed. Push it yourself after review.", flush=True)


WARNING = ("WARNING: the value was placed in the isolated environment without a site-config backup "
           "(no --site-config-dir was given). If that environment is lost, the value is lost with it.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", required=True, help="declared base name, e.g. 'Unseal OpenBao (Dev)'")
    parser.add_argument("--input", required=True, help="NAME, one of the template's persistent_inputs")
    parser.add_argument("--token-file", required=True, help="file holding the operator token")
    parser.add_argument("--inventory", type=int, required=True,
                        help="the APPROVED inventory id the template must still be bound to")
    parser.add_argument("--url", required=True, help="the Semaphore origin, HTTPS only")
    parser.add_argument("--project", type=int, default=1)
    parser.add_argument("--site-config-dir", help="local site-config clone for the backup commit")
    parser.add_argument("--apply", action="store_true", help="without it, resolve and check only")
    args = parser.parse_args()
    try:
        decl = declaration(args.template)
        declared = list(decl.get("persistent_inputs") or [])
        if not declared:
            raise Refusal(f"{args.template!r} declares no persistent_inputs; see its own seed script")
        if args.input not in declared:
            raise Refusal(f"--input must be one of {sorted(declared)}")
        if args.site_config_dir and args.input not in BACKUP_PATHS:
            raise Refusal(f"No site-config backup path is declared for {args.input}")
        value = one_line(sys.stdin.read(), "The input value on stdin")
        api = API(args.url, args.project, Path(args.token_file).read_text().strip())
        target = persistent_target(api, decl, args.inventory)
        _template, before = preflight(api, args.project, target, declared)
        if not args.apply:
            verb = "replace" if any(item.get("name") == args.input for item in before.get("secrets", [])) else "create"
            print(f"Template {target.template_name!r} in {target.environment_name!r}: every preflight check passed.")
            if args.site_config_dir:
                branch = backup_plan(args.site_config_dir, args.input, value)
                if branch:
                    print(f"Dry run: would commit the backup on new branch {branch}; nothing changed.")
            print(f"Dry run: would {verb} input {args.input}; nothing changed.")
            return 0
        if args.site_config_dir:
            branch = backup_plan(args.site_config_dir, args.input, value)
            if branch:
                write_backup(args.site_config_dir, args.input, value, branch)
        place_persistent_input(api, args.project, target, declared, before, args.input, value)
        if not args.site_config_dir:
            print(WARNING, file=sys.stderr)
    except Refusal as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print("Input or API shape refused; details suppressed to protect credentials", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
