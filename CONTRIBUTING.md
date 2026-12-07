# Contributing to agent-cloud

Thank you for your interest in contributing to the uhstray-io platform. This guide covers everything you need to get started.

**General contribution guidelines:** [uhstray.io/contributing](https://www.uhstray.io/en/contributing)

**Discord:** [discord.uhstray.io](https://discord.uhstray.io/)

**Contact:** bac@uhstray.io

---

## Development Workflow

All changes go through feature branches and pull requests — never push directly to main.

```text
1. Fork or create a branch     git checkout -b feat/<description>
2. Make your changes            edit files, add tests
3. Update documentation         README.md, relevant CLAUDE.md, sub-READMEs
4. Run linters locally          see "Pre-PR Checklist" below
5. Run /simplify + /security-review  (commit the fixes they make; the number of rounds is fixed by
                                AGENTS.md, Branch Workflow step 4)
6. Push the branch              git push -u origin feat/<description>, then post each pass as a
                                commit status on the pushed head (AGENTS.md, Branch Workflow step 5)
7. Create a PR                  gh pr create
8. Wait for CI checks           lint, security, test jobs must pass
9. Address review findings      CodeRabbit + human review
10. Merge after all checks pass
```

Step 3 ensures documentation stays current with every PR — update the top-level `README.md` if the change adds features or services, the most relevant sub-directory README/CLAUDE.md for the area changed, and the root `CLAUDE.md` if adding new conventions or plans.

### Branch Naming

- `feat/<description>` — new features or functionality
- `fix/<description>` — bug fixes
- `docs/<description>` — documentation only
- `ci/<description>` — CI/CD changes
- `refactor/<description>` — code restructuring without behavior change
- `chore/<description>` — maintenance, cleanup, dependency updates
- `security/<description>` — security fixes or hardening

### Commit Messages

Use conventional commit format:

```text
<type>(<scope>): <description>

Types: feat, fix, refactor, docs, chore, ci, security
Scope: service or component name (netbox, openbao, playbooks, lib, semaphore, k8s)
```

Examples:

- `feat(netbox): add primary IPv4 assignment to discovery workers`
- `fix(playbooks): resolve SC2155 shellcheck warnings`
- `ci(platform): add ansible-lint to CI pipeline`

---

## Pre-PR Checklist

Run these locally before creating a pull request:

```bash
# Python lint
ruff check .

# Shell lint
find . -name '*.sh' ! -path '*/netbox-docker/*' -exec shellcheck -S warning {} +

# Ansible lint
ansible-lint platform/playbooks/

# YAML lint
yamllint -c .yamllint.yml .

# HCL format check (if modifying OpenBao policies)
find platform/services/openbao -name '*.hcl' -exec terraform fmt -check {} +

# Python tests (requires Python 3.12+)
cd platform/services/netbox/deployment
PYTHONPATH=workers/proxmox_discovery:workers/pfsense_sync python3.12 -m pytest tests/ -v
cd -

# Bash tests (CI runs files in parallel; `--jobs` needs GNU parallel, in the Brewfile)
bats --jobs 4 --no-parallelize-within-files platform/tests/

# Go (required for the full Python test/pre-push suite; Go 1.26+)
# The native Podman-template regression in the Python suite executes Go's text/template.
# `brew bundle` from the repository root installs the Go toolchain from Brewfile.

# Secret scan
git diff --staged | grep -iE '^\+.*192\.168\.' | grep -v 'target\|host:\|subnet\|scope\|example'
git diff --staged | grep -iE '^\+.*password\s*[:=]\s*[A-Za-z0-9]{8}|^\+.*secret_id[:=]\s*[a-f0-9-]{30}'
```

### Tool Installation

```bash
# macOS
brew install uv              # Python dependencies and tools are managed with uv
uv tool install ruff && uv tool install ansible-lint && uv tool install yamllint && uv tool install bandit
brew install shellcheck bats-core parallel hadolint
brew install go              # Go 1.26+ for the full test/pre-push suite; also in Brewfile
brew install cargo-nextest   # the Rust suite's runner (plan 24); also in Brewfile
brew install rustup          # also in Brewfile; keg-only, so its bin goes on PATH:
export PATH="$(brew --prefix rustup)/bin:$PATH"   # add to your shell profile; puts cargo, rustc and rustfmt on PATH
# The toolchain comes from platform/tests/rust-toolchain.toml (the version CI pins, with
# rustfmt); rustup installs it on first use there (RUSTUP_AUTO_INSTALL, default 1).

# The test suites' dependencies: pyproject.toml's dependency groups, locked in uv.lock.
# `uv sync --locked` installs Python 3.12 (.python-version) and both groups into .venv,
# exactly as CI does; the pre-push hook runs the same command itself. The `controller`
# group's cryptography is needed by the BATS suite, which signs a real GitHub App
# assertion with a throwaway key; without it those tests SKIP rather than verify.
uv sync --locked
# The playbooks' Ansible collections, as every CI Python shard installs them. Tests that run a
# whole playbook through harness_sandbox.run_playbook resolve them from ~/.ansible/collections.
uv run --locked ansible-galaxy collection install -r collections/requirements.yml
# To run a suite by hand on the locked versions (the playbook tests find ansible-playbook
# on PATH, so swapping the interpreter alone is not enough):
#   PATH="$PWD/.venv/bin:$PATH" pytest -q
#   PATH="$PWD/.venv/bin:$PATH" bats platform/tests/

# The complete BATS suite also requires a usable existing Podman or Docker engine
# for its native PromQL test; do not start a daemon or VM just for the test.

# HCL formatting (optional, for OpenBao policy changes)
brew install terraform

# Go toolchain (required for the Python test suite)
brew install go@1.26
```

---

## CI Pipeline

Every PR triggers these GitHub Actions jobs automatically. The three below are the gates
that must pass; a PR also runs change detection, CodeQL analysis per language, a
CodeRabbit review, and — on a `dev` → `main` PR — a promotion-source check:

| Job | Tools | Fails on |
| --- | ----- | -------- |
| **Static Analysis** | ruff, shellcheck, ansible-lint, yamllint, hadolint, terraform fmt | Any lint error or warning |
| **Security Scan** | trufflehog, bandit, IP/credential grep | Leaked secrets, security issues, hardcoded IPs |
| **Unit Tests** | pytest (`python3 -m pytest --collect-only -q` for the count), BATS (`bats -c platform/tests/*.bats` for the count) | Any test failure |

All three must pass before merging. See `plan/architecture/03-testing-ci-quality.md` for
full details.

**A push ATTEMPTS them too.** `.githooks/pre-push` invokes the BATS suite, and pytest when
it is collectable, with the same test paths, working directory and `PYTHONPATH` as CI. Live
via the repo's `core.hooksPath` with no install step — the commands below are what it runs,
so you do not need to remember them.

The hook runs a **fast lane**, not the full suite (plan 21, D6). pytest runs, by whole file,
every test file the push changes against `<remote>/dev`, every file holding a test the
durations file (`platform/tests/test_durations.json`) does not record, and every file whose
recorded tests all ran under 0.25 s in CI with none skipped (`PYTEST_FAST=1`, selected in
the root `conftest.py`). BATS runs in full, beside pytest, with `--jobs 4
--no-parallelize-within-files` when GNU `parallel` is installed (the Brewfile has it), each
job run through `platform/tests/bin/parallel-job-shell` (GNU parallel starts its jobs with
SIGALRM ignored, which breaks Ansible task timeouts; the wrapper restores it), and serially
otherwise. When the pushed commit has no merge base with `<remote>/dev`, the hook
runs the full Python suite and says why. A change to a playbook or helper therefore runs only
the fast and changed test files here; CI runs everything. Both suites run on the locked environment
when `uv` is installed: the hook runs `uv sync --locked` and puts `.venv/bin` first on
`PATH`, as CI does. Without uv, when the sync fails, or when `UV_PROJECT_ENVIRONMENT` points
outside the checkout's `.venv`, it falls back, with a warning, to whatever `python3` and
tools are on your `PATH`.

**Two different gates, on two different things.** The hook blocks *your push* when a suite
runs and fails. CI blocks *the merge*. Neither substitutes for the other: a green push
means the suites passed on your machine or were skipped, which is not evidence CI will
pass — and CI never sees a push the hook stopped.

It skips, with a message, when `SKIP_TESTS=1` is set, when `bats` is not installed, when
`cargo-nextest` is not installed (the Rust lanes; `lane.sh ci` and `full` fail instead). The
Brewfile installs `cargo-nextest` and `rustup`; rustup's bin must be on `PATH` (Tool
Installation, above), and the toolchain comes from `platform/tests/rust-toolchain.toml`. Without
them the Rust lanes skip the same way. The hook also skips when
the Python suite is not collectable because pytest or a test dependency is missing, and on
a branch-deletion push. Failing open like that is deliberate and the opposite of the
pre-commit secret gate, which fails closed: a leaked secret is irreversible, a skipped test
is not. Escape hatch, for a reason you can defend in review: `SKIP_TESTS=1 git push`.

**One run per branch at a time:** a second push of a branch whose first push is still inside
the hook is refused immediately, naming the push that holds it, while other branches proceed
and a lock left by a push that has exited is reclaimed automatically (`docs/MISTAKES.md` §5.11).

---

## Adding a New Service

Follow the [Service Integration Plan](plan/architecture/02-service-onboarding.md) for the complete onboarding checklist. At minimum:

1. Create `platform/services/<name>/deployment/` with `deploy.sh`, `compose.yml`, and Jinja2 templates
2. `deploy.sh` handles container lifecycle only — no secret generation or OpenBao interaction
3. Create `deploy-<name>.yml` playbook using composable tasks from `platform/playbooks/tasks/`
4. Add Semaphore template to `platform/semaphore/templates.yml`
5. Add tests for any new Python or Bash code
6. All secrets use `{{ variable }}` references — real values live in site-config (private repo)

---

## Writing BATS Tests

The complete `bats platform/tests/` run requires BATS, Python 3.12+ with the test and
controller requirements above, and a usable existing container engine. The native
PromQL regression uses the literal fallback Prometheus image from the committed o11y
Compose file and its `/bin/promtool`; it needs no standalone `promtool` installation
or new engine package. Locally it prefers a usable existing Podman engine; CI uses
Docker. An unavailable engine, image, or evaluator fails the test. The runner is
bounded to 300 seconds total, at most one image acquisition, three evaluator
containers and invocation-owned cleanup. Timeout cleanup verifies each exact
container name and invocation labels before force-removing it with its anonymous
volumes; normal `--rm` evaluation also removes its anonymous storage.

Run the focused native regression with:

```bash
bats platform/tests/test_o11y_native_promql.bats
```

Five conventions, each earned by a defect that reached a pull request. `docs/MISTAKES.md`
records the incident behind each; this is the short form you need while writing one.

**Assert absence with `refute_grep`, never `! grep` or `grep -v`.** Bats runs a test body
under `set -e`, and bash's `set -e` ignores the status of a `!`-inverted command — so
`! grep -q forbidden "$f"` anywhere but the final line **cannot fail**. `grep -v -q` is
worse: it exits 0 when *any* line lacks the string, so it passes with the string present.
`load assert_helpers` and use `assert_grep` / `refute_grep`, which are function calls and
therefore do fail the test. Never write `|| true` near an assertion.

**Scope an assertion to the construct it is about.** A whole-file `grep` can be satisfied
by a comment, or by an unrelated task, while the thing under test is wrong. Extract the
task or function first — `sed -n '/name: X/,/^$/p' "$f" > "$BATS_TEST_TMPDIR/x.yml"` — and
assert on that. This applies especially to counts: comparing two whole-file totals lets an
ungated item pass because enough other items carry the guard.

**Never assert a property of a random value.** A generated secret containing a particular
character class is chance, not behaviour; one such assertion failed roughly 1 run in 193
and did it on unrelated pull requests. Assert the deterministic properties — the length,
and that nothing appears *outside* the intended alphabet — and test the intent at its
source by reading the generator.

**Mutate the thing it guards and watch it fail once.** A test that has never been observed
failing is indistinguishable from a comment. Break the code deliberately, confirm the test
goes red, restore, confirm green. This is the only step that distinguishes a real
assertion from a decorative one, and it is how every defect above was found.

**A rewrite keeps what the old test caught.** A test that replaces, trims or rewrites another
test must fail on every change to the guarded code that the old test fails on, unless another
named test fails on that change. One failing mutation does not show this: list what the old
test catches and run the new test against each. A rewrite that cannot keep this is dropped and
the old test stays (`docs/LESSONS.md` L-055, `docs/MISTAKES.md` 2.47). L-055 is the lesson
recorded after pull request #1262, and 2.47 is the mistake entry for rewrites whose new checks
passed mutants that the old tests failed.

`platform/tests/test_assertions_are_real.bats` ratchets the count of assertions that cannot
fail: it may go down and may not go up. A second check in the same file keeps a ratchet
list of the `grep -v ... -q` form (every spelling, including those flags handed to
`assert_grep`/`refute_grep`) and of `<assertion> || true`, and fails on any new one
("no new grep -v -q or || true assertions outside the ratchet").

## Writing Rust Tests

The Rust suite in `platform/tests/` is replacing pytest and BATS area by area
([plan 24](plan/development/24-rust-test-platform.md)). The rules are
`plan/architecture/03-testing-ci-quality.md` Part 1. In short:

- One module per area: the modules are the files in `platform/tests/suite/`. `build.rs` declares
  them, so there is no list to edit.
- List each new module once, in `platform/tests/areas.yml` or in its own
  `platform/tests/areas.d/<area>.yml` (see that directory's README): under an area's tier, or under
  `always` for the security set. The tier decides which lanes run it (plan 24, D3). The repository
  test `every_suite_module_is_listed_exactly_once_in_areas_yml` fails a module listed nowhere or twice.
- Format suite files with `rustfmt --edition 2024 platform/tests/suite/*.rs`: `cargo fmt` does not
  reach them, and the `rust_format` test checks them.
- A port adds its ledger ratchet lines in `platform/tests/ledger_citation_ratchet.d/<group>.txt`.
  Each line's reason names the replacing test as `suite/<module>.rs::<fn>`. In the same pull
  request it appends an "Enforcement moved" note to each citing entry in `docs/MISTAKES.md`, naming
  those tests (`docs/MISTAKES.md` 5.29, plan 24 D10). The test
  `every_ratchet_line_for_a_deleted_test_has_an_enforcement_moved_note` fails a line without one.
- Read repository YAML with `agent_cloud_tests::yaml`, never a string match. It resolves
  bare `yes`/`no` as YAML 1.1 booleans, as Ansible and podman-compose do, and applies
  anchors and `<<` merge keys. Select a task with `repo::tasks` and assert on that task.
- Start a process only through `agent_cloud_tests::process`: a scrubbed environment and a
  30-second bound.
- A playbook-tier module ends in `_playbook` and runs `ansible-playbook` only through
  `process::ansible_playbook` and `process::run`, which confine and bound it. The `playbook`
  test-group caps those tests at four at a time (`.config/nextest.toml`).
- Playbook tests need `ansible-playbook` on `PATH`: run `uv sync --locked`, then put the
  repository's `.venv/bin` first. They panic without it; they never skip.
- Arrange, Act, Assert; several input cases are one test over a table.
- Mutate the guarded code once and watch the test fail before you merge it.
- **A rewrite keeps what the old test caught.** A test that replaces, trims or rewrites another
  test must fail on every change to the guarded code that the old test fails on, unless another
  named test fails on that change. One failing mutation does not show this: list what the old
  test catches and run the new test against each. A rewrite that cannot keep this is dropped and
  the old test stays (`docs/LESSONS.md` L-055, `docs/MISTAKES.md` 2.47). L-055 is the lesson
  recorded after pull request #1262, and 2.47 is the mistake entry for rewrites whose new checks
  passed mutants that the old tests failed.

```bash
cd platform/tests
cargo nextest run                                  # everything
cargo nextest run -E 'test(/^restart_policy::/)'  # one area
```

## Writing Python Tests

Most of the Python suite's time is spent starting `ansible-playbook`, about a second per
run in CI (plan 21). Four rules keep that cost and its failure modes down:

1. **Run a playbook with `harness_sandbox.run_playbook(playbook, tmp_path, *args)`**, never
   your own `subprocess.run(["ansible-playbook", ...])`. It runs from the repository root, so
   the repository `ansible.cfg` applies. It keeps Ansible's state inside `tmp_path`, gives the
   child no stdin, and stops it after 120 seconds (pass `timeout=` for a longer play). Where
   `sandbox-exec` or `bwrap` exists, it also confines writes to `tmp_path`. CI has neither, so
   a test that writes outside `tmp_path` fails only on a sandboxed workstation.
   `test_playbook_spawns_are_bounded.py` refuses a new direct spawn and a new unbounded one. Its
   lists must match exactly, and adding to them is the change review refuses.
2. **Pick the forgery spellings by what the refusal reads.** A refusal by the run-start guard
   reads names only, so one spelling proves it: `forgeries.by_name(name, honest, forged)`,
   with an assert of the guard's own message. A refusal that reads the value, a gate run
   without the guard, and a connection variable keep all three:
   `forgeries.templated_forgeries(name, honest, forged)`.
   `test_extra_var_refusal_tests.py` enforces which one a test may use.
3. **A playbook wait a test must sit through gets a public knob** with the production default,
   for example `ih_wait_retries` in `instrument-host-o11y.yml`. A shorter wait can only fail
   sooner, so it adds no forgery risk. Underscore names stay internal.
4. **Start a fixture server with `fake_http.serve(handler)`** (`ssl_context=` for HTTPS, `host=` for a
   `0.0.0.0` or IPv6 `::1` bind; read the port with `urlsplit(url).port`), on a
   handler built on `fake_http.DrainingHandler`. It listens on an ephemeral port (loopback unless `host=`
   says otherwise) with a
   deep backlog and stops quickly; `test_fake_http.py` refuses a new hand-built server. The
   handler takes its delays as parameters, so a test can shorten them without a copy of it.

## Code Standards

### Python

- Linted by **ruff** (`pyproject.toml` config)
- Target: Python 3.11+
- Line length: 120 characters
- No blind `except` without documented reason

### Shell Scripts

- Linted by **shellcheck** at warning severity
- Use single-quoted trap strings: `trap 'cleanup' EXIT`
- Declare and assign variables separately: `local x; x=$(cmd)`
- Export cross-file variables: `export DEFAULT_TIMEOUT=300`

### Ansible Playbooks

- Linted by **ansible-lint** (`.ansible-lint` config)
- Jinja2 variables in task names go at the end: `"Deploy service — {{ service_name }}"`
- Use `failed_when` instead of `ignore_errors: true`
- Add `set -o pipefail` to shell tasks with pipes

### YAML

- Linted by **yamllint** (`.yamllint.yml` config)
- No trailing spaces
- Newline at end of file
- Max 200 character lines

### Security

- Never commit IPs, passwords, API tokens, GPS coordinates, or physical location data
- All sensitive values go in site-config (private repo) as inventory variables
- Use `{{ variable }}` Jinja2 references in all templates

---

## Architecture Documentation

| Document | Purpose |
| -------- | ------- |
| `CLAUDE.md` | AI agent guidance (conventions, deployment rules, secrets management) |
| `plan/architecture/01-automation-model.md` | Composable Ansible task architecture |
| `plan/architecture/04-credentials-access.md` | Secret generation, storage, rotation |
| `plan/architecture/02-service-onboarding.md` | New service onboarding checklist |
| `plan/architecture/03-testing-ci-quality.md` | Testing strategy and implementation status |
| `plan/architecture/03-testing-ci-quality.md` (section "Branch Testing Workflow") | Branch deploy and validation workflow |

---

## Code of Conduct

All contributors are expected to follow the [uhstray.io Code of Conduct](https://www.uhstray.io/en/code-of-conduct).
