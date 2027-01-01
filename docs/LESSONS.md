# Lessons

Author: Joseph A. Wisneski IV

Constraints learned from accepted work, one per entry, newest last, so the next plan starts where the last one ended; failures go in [`docs/MISTAKES.md`](MISTAKES.md). An entry lands in the pull request that taught it and is never rewritten: a later entry supersedes it, and the old one gains a `Superseded by L-NNN` line. The format lives here: a `### L-NNN · date · area` heading, then ACCEPTED (the work and its pull request), DERIVED (the constraint, stated so a planner can apply it without this context) and APPLIES TO (the work or paths it constrains).

### L-001 · 2026-11-17 · tests

- **ACCEPTED:** #1199 (AC-968).
- **DERIVED:** When the code under test splits a wall-clock deadline into reserves, size the test's deadline from the smallest window the split leaves, not from the total. When the code only caps each call, pass its production budget constant, so only those caps bind.
- **APPLIES TO:** tests that pass `deadline=`, `timeout=` or a budget to runner or helper code under `platform/tests/` and `platform/playbooks/files/`.

### L-002 · 2026-11-17 · tests

- **ACCEPTED:** #1199 (AC-968).
- **DERIVED:** Prove a fix for a test that fails only under load by injecting the delay into the code path (a late wake-up, a slow child start): the old budget must fail and the new one pass. Passes under a CPU busy-loop are not evidence.
- **APPLIES TO:** fixes for timing-dependent tests.

### L-003 · 2026-11-17 · playbooks

- **ACCEPTED:** #1193 (AC-856).
- **DERIVED:** A playbook that reads Proxmox's Ceph endpoints reports a field an older release lacks as unknown or partial, never as empty, and states the release range a figure's unit holds for. Proxmox passes Ceph's values through unscaled and changes their shape between releases: `percent_used` is a fraction of 1 only from Ceph 13 on, and the filesystem listing names every data pool only from pve-manager `fbb0eb7657`.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that read `nodes/<node>/ceph/*` or other Proxmox endpoints passing Ceph data through.

### L-004 · 2026-11-17 · tooling

- **ACCEPTED:** #1200 (AC-965).
- **DERIVED:** rustup gives a directory override precedence over a `rust-toolchain.toml` in the same directory, so CI's `rustup override set` decides CI's compiler and the toolchain file decides only a workstation's. A Rust version change moves the file's `channel`, `Cargo.toml`'s `rust-version` and every `rustup toolchain install` and `rustup override set` in the Rust (tests) job together; `local_dev_setup::the_rust_toolchain_file_matches_cargo_and_ci` refuses a mismatch.
- **APPLIES TO:** Rust version bumps: `platform/tests/rust-toolchain.toml`, `platform/tests/Cargo.toml` and the Rust (tests) job in `.github/workflows/lint-and-test.yml`.

### L-005 · 2026-11-17 · tests

- **ACCEPTED:** #1195 (AC-951).
- **DERIVED:** The Rust test crate's library target sets `test = false` (`platform/tests/Cargo.toml`), so a `#[cfg(test)]` test inside `platform/tests/src/` never runs. Test every branch of a shared helper from a `suite/support_*.rs` module through its public API; a branch that real repository input cannot reach needs a public entry that takes made-up input, or it stays untested.
- **APPLIES TO:** shared support code in `platform/tests/src/` and the support PRs that add or change it.

### L-006 · 2026-11-17 · tests

- **ACCEPTED:** #1196 (AC-961, AC-963).
- **DERIVED:** A Rust test helper that replaces a Python or BATS one names in its doc every way its output differs from the original, found by running both on the same input; "same as the Python tests" is never written without that run. Python's `text=True` (`harness_sandbox.py`'s `run`) turns `\r\n` and a lone `\r` into `\n` and raises on bytes the locale's encoding cannot decode, so a port that assumes the two agree passes or fails on line endings alone.
- **APPLIES TO:** helpers in `platform/tests/src/` that stand in for a Python fixture or a BATS helper, and the port briefs that cite them.

### L-007 · 2026-11-17 · playbooks

- **ACCEPTED:** #1206 (AC-856).
- **DERIVED:** Proxmox's `GET /access/permissions` maps each held privilege to its propagate flag, so a privilege is held when its key is present, whatever the value (0 included); Proxmox's own permission check tests only that the key is defined. A check that reads the value as the grant refuses a token Proxmox would allow.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that read `access/permissions` to decide whether a token may act.

### L-008 · 2026-11-17 · playbooks

- **ACCEPTED:** #1206 (AC-856).
- **DERIVED:** A vmid that this cluster does not know is "gone" only on a storage no other cluster can write to: node-local storage, or CephFS on this cluster's own Ceph (no monitor list). On shared NFS, CIFS, PBS or an external CephFS the vmid may be another cluster's guest, and a storage whose sharing is unknown counts as shared. Work that deletes by "guest no longer exists" restricts itself the same way, or needs the operator to declare each pair. That no client outside this cluster's storage configuration mounts its own CephFS comes from the operator (operator, 2026-11-18), not from a Proxmox or Ceph read: no read the run makes shows such a mount, so the work states it as an assumption the operator confirms.
- **APPLIES TO:** playbooks that remove or prune Proxmox volumes because their guest is missing.

Superseded by L-033

### L-009 · 2026-11-18 · tests

- **ACCEPTED:** #1186 (AC-949).
- **DERIVED:** On macOS (Darwin 25.5, 2026-11-18), `mktemp -d` ignores TMPDIR, both with no template and with `-t`: the directory is made under the per-user temporary directory. A test that points a script's temporary files at a scratch directory through TMPDIR puts a stand-in `mktemp` first on the script's PATH, one that passes an explicit template under `$TMPDIR` (`FAKE_MKTEMP` in `suite/pre_push_uv.rs`). Without it, a check that the script cleaned up reads a directory the script never used, and passes.
- **APPLIES TO:** port and hook tests that run a shell script under a scratch TMPDIR, such as `.githooks/pre-push` and the scripts it calls.

### L-010 · 2026-11-18 · tests

- **ACCEPTED:** #1204 (AC-972).
- **DERIVED:** A guard that recognises a whole template expression by regex anchors both ends and refuses, in any free-form tail, every character that could open another expression or call: `{`, `}`, `(` and `)`. Each refused character has a fixture that must fail.
- **APPLIES TO:** regex-based checks in `platform/tests/suite/` that accept a templated value only when it is exactly one expression (store lookups, guard bindings).

### L-011 · 2026-11-19 · o11y

- **ACCEPTED:** #1211 (AC-999).
- **DERIVED:** A Grafana alert whose query joins branches with `or` (the macro `inference_rule` in `alerts.yml.j2`: query A, then a threshold on A with reducer `last`) wraps the whole union in `count()` and thresholds it `gt 0` when the branches return different kinds of value. Without the wrap, `gt 0` compares each branch's own value: a hit ratio of exactly 0 is a firing branch and fails `gt 0`, so the stop line is missed (checked with promtool 3.1.0 on 2026-11-19: the raw union returned 288, 0.95 and 0.5 for three firing cases, and its zero-ratio case returned 0, which `> 0` dropped). `count()` returns a positive count for a non-empty union and no sample for an empty one, so the `gt 0` threshold passes exactly when any branch returns a series; the empty result is then the rule's no-data state, which must be `OK`.
- **APPLIES TO:** Grafana alert rules in `platform/services/o11y/deployment/templates/alerts.yml.j2` whose expression is an `or` of conditions that return different values (a count, a peak, a ratio). An `or` of indicators that each return 1 needs no wrap.

### L-012 · 2026-11-19 · tests

- **ACCEPTED:** #1212 (AC-997).
- **DERIVED:** `cargo fmt --check` does not check the modules under `platform/tests/suite/`: `build.rs` writes their `mod` lines to `$OUT_DIR/suite_modules.rs`, which `suite/main.rs` pulls in with `include!`, and `cargo fmt` does not follow an `include!` (`platform/tests/build.rs:3-9`), so it passes a misformatted one. A brief or DONE WHEN that proves a suite module's formatting names `rustfmt --check --edition 2024 platform/tests/suite/<module>.rs`, the check `suite/rust_format.rs` runs.
- **APPLIES TO:** briefs, DONE WHEN lines and local checks for any change under `platform/tests/suite/`.

### L-013 · 2026-11-21 · process

- **ACCEPTED:** #1214 (AC-1026).
- **DERIVED:** A ledger candidate is written down with the source that proves it (a PR comment or review id, a Plane comment's item and time, or a batch-index decision number). The ledger writer checks every fact at its source, and a chat message or a session's memory cannot be checked later.
- **APPLIES TO:** batch coordinators and owners keeping a ledger candidate list for a closing ledger pass.

### L-014 · 2026-11-26 · process

- **ACCEPTED:** #1226 (AC-1034).
- **DERIVED:** A review pass costs about the same whatever the size of the diff, because each pass agent starts with about 130k tokens of context before it reads the change. A two-line docs pull request took 1,524,367 reported tokens for two `/simplify` rounds, one `/security-review` and one review (coordinator's sum; `docs/MISTAKES.md` 5.25). Estimate pass cost as rounds × agents × that starting context, with the round counts of `AGENTS.md` Branch Workflow step 4.
- **APPLIES TO:** briefs and batch plans that estimate or cap review-pass tokens; any rule that sets how many `/simplify` or `/security-review` rounds a pull request runs.

### L-015 · 2026-11-26 · platform

- **ACCEPTED:** #1218 (AC-1025).
- **DERIVED:** An internal-CA leaf for a listener that another repository starts must exist, and stay current, before that listener serves TLS, because its launcher refuses to start TLS without the files (declared by that repository, not checked by this one). The renewal's "not in use, left alone" rule for a leaf nothing uses yet (`platform/playbooks/renew-internal-certs.yml:70-72`) would let such a leaf expire before the other side switches. A plan for such a leaf gives it an inventory switch meaning "the listener serves TLS now", and renews it with its host while the switch is off. The switch is declared, not read from the node, so the plan says that while it is off nothing compares the served leaf with the issued one, and how the build will close that gap (`production-internal-ca` design, decision 2 of 2026-11-21).
- **APPLIES TO:** planning any leaf in `internal_leaves` whose user is not deployed by this repository (the DGX Spark nodes today), and any change to the renewal's proof classes.

### L-016 · 2026-11-26 · tests

- **ACCEPTED:** #1219 (AC-1029).
- **DERIVED:** An "Enforcement moved" note names only the replacing Rust tests in code spans, as `platform/tests/suite/<module>.rs::<fn>`, and refers to the deleted file in plain words ("the BATS file this entry cites"). The ledger citation check reads every code span shaped like a test path or a `test_` name as a citation (`platform/tests/suite/ledger.rs`, parse rule in its module comment) and compares the unresolved ones against the ratchet as a multiset, so a deleted file's name put in a code span again is one more unresolved citation, and the check fails.
- **APPLIES TO:** any edit to `docs/MISTAKES.md` that mentions a deleted or renamed test, notes written by a port pull request included.

### L-017 · 2026-11-26 · playbooks

- **ACCEPTED:** #1221 (AC-924).
- **DERIVED:** A guard that reads a fact set by another play of the same playbook (`hostvars[...]._fact`) asserts the fact's full shape as its first task, with no `when` the fact's own value can skip. A `--limit` that leaves the setting play with no host, or a `--start-at-task` past it, skips that play without an error, so the fact arrives empty; a guard gated on `_fact | length > 0` then skips itself, and the writes in the plays that still run go ahead unchecked.
- **APPLIES TO:** multi-play playbooks under `platform/playbooks/` whose checks read a fact another play sets, before any write.

### L-018 · 2026-11-26 · playbooks

- **ACCEPTED:** #1217 (AC-930).
- **DERIVED:** A probe that must prove a TLS listener refuses a client without a certificate reads from the socket right after the handshake, before it writes anything, and counts only the alert itself (`certificate_required` under TLS 1.3, `handshake_failure` in a TLS 1.2 handshake) as the refusal. A request written after the listener has sent its alert and closed meets a closed socket, and the client then sees a reset, an EOF or a broken pipe, which one depending on the platform and on timing (a broken pipe on macOS, a reset or EOF on Linux, for the same Python `ssl` server). None of these says why the connection closed, and a listener that does not ask for a certificate can close the same way, so neither "count it as a refusal" nor "count it as an error" is right.
- **APPLIES TO:** any playbook or test under `platform/playbooks/` or `platform/tests/` that classifies a TLS failure as a client-certificate refusal.

### L-019 · 2026-11-26 · ci

- **ACCEPTED:** #1233 (AC-1095).
- **DERIVED:** Prove a fix for a CodeQL finding against CodeQL before the `dev` → `main` promotion. CodeQL runs here as GitHub's default setup, which analyses pull requests into `main` and not into `dev`, so a feature pull request gets no analysis of its own, and a finding first appears on the promotion as a review thread that must be resolved before the merge. A green CodeQL check on a pull request into `dev` is no proof: it can be the result of another pull request's analysis of the same head commit. To prove the fix, open a draft pull request into `main` from the branch (a pull request into `main` that is not a promotion needs the operator's OK), read its CodeQL check and the open alerts for `refs/pull/<n>/head` once every `Analyze` job has finished (the check can conclude early as neutral, "configurations not found", while an analysis still runs), then close it unmerged.
- **APPLIES TO:** a fix for a CodeQL finding, and a change that adds credential-like literals or names (a parameter or constant named like a password, secret or token), test fixtures included.

### L-020 · 2026-11-26 · playbooks

- **ACCEPTED:** #1228 (AC-1060).
- **DERIVED:** Raising a version default in an agent-cloud playbook (`github_runner_version | default(...)` in `deploy-github-runner.yml`) changes nothing on a host whose site-config inventory pins its own value, and production pins the runner version there. A version bump that must reach production plans the site-config pin change as its own pull request, and the deploy run follows that one, not the agent-cloud merge.
- **APPLIES TO:** version pins and other defaults in `platform/playbooks/` that site-config can override, and the plans that bump them.

### L-021 · 2026-11-26 · tests

- **ACCEPTED:** #1234 (AC-1100).
- **DERIVED:** A playbook-tier test that lifts a play's vars and `when` lists and runs them against stub hosts on a local connection proves the Jinja, not the privilege change: the stub run has no `become`, so a task's `become_user` (and anything else it does only under `become`) is never exercised, and reverting it passes. Pair such a test with a static check on the lifted task's `become_user`, and mutate that line once to watch the check go red.
- **APPLIES TO:** playbook-tier modules under `platform/tests/suite/` that lift tasks carrying `become` or `become_user`, such as `inspect_host_containers_playbook.rs`.

### L-022 · 2026-11-27 · playbooks

- **ACCEPTED:** #1235 (AC-1107).
- **DERIVED:** Upload an ISO or any other binary through an HTTP API with `curl --form`, never with the `uri` module's `form-multipart` body. In that body (`ansible.module_utils.urls.prepare_multipart`, read on ansible-core 2.20.8) a part given as `content` has its line endings rewritten to `\r\n`; a part given as a `filename` alone is sent base64-encoded, which arrives as the file only if the receiver decodes `Content-Transfer-Encoding` (not verified for Proxmox), or, with `multipart_encoding: 7or8bit`, has its line endings rewritten too.
- **APPLIES TO:** playbooks under `platform/playbooks/` that upload binary files through an HTTP API, such as the Windows seed upload in `provision-template.yml`. The Ubuntu seed upload in the same playbook still uses the `uri` body and is existing debt (AC-1110).

### L-023 · 2026-11-27 · playbooks

- **ACCEPTED:** #1239 (AC-927).
- **DERIVED:** A preview of what a Proxmox backup job will prune follows vzdump's `remove` option, not the job's keep-* settings alone. vzdump prunes only when `remove` is on (pve-manager `PVE/VZDump.pm:1233` at `e5ac6d6f`). A job without its own `remove` takes its node's `/etc/vzdump.conf` value, and the schema default (on) when that file sets none (`:597-606`; pve-guest-common `PVE/VZDump/Common.pm:352-357` at `17c2695a`). So the preview reads `GET nodes/<node>/vzdump/defaults` on each node, and a value it cannot read leaves the need unknown, never assumed on.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that forecast backup retention or free space from Proxmox backup jobs, such as `survey-proxmox-backup-storage.yml`.

### L-024 · 2026-11-27 · playbooks

- **ACCEPTED:** #1239 (AC-927).
- **DERIVED:** A guest that no longer exists in this cluster is never pruned by this cluster's backup jobs. A job that still lists it fails with "unable to find VM" (pve-manager `PVE/VZDump.pm:908` at `e5ac6d6f`) inside the same `eval` that holds the prune (`:907-1272`), so its archives stay until someone deletes them. On shared storage the vmid can belong to another cluster's guest, which that cluster's jobs do prune, so the rule holds only for this cluster's jobs.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that forecast backup retention or free space, or choose archives to delete.

### L-025 · 2026-11-28 · playbooks

- **ACCEPTED:** #1241 (AC-1135).
- **DERIVED:** On the pinned Authentik image (2024.12.3), a blueprint that reads `successful` does not prove the work its saves trigger. Outpost saves and provider changes queue `outpost_post_save` with `.delay()` (`authentik/outposts/signals.py:49,67` at `version/2024.12.3`). A blueprint is applied inside `atomic()` twice, once as a validation that is always rolled back (`authentik/blueprints/v1/importer.py:148-150,371`). So a queued task can run against rows that are not committed yet, and can miss them. A deploy that depends on such an effect reads that effect back from the live database before it relies on it. When it must repair the effect, it calls Authentik's own update path, which also pushes the change to the outpost. Granting alone left the outpost serving 404 until its next refresh.
- **APPLIES TO:** `platform/playbooks/deploy-authentik.yml` and the blueprints under `platform/services/authentik/deployment/`, wherever a later step needs an outpost, a provider binding or a permission that a blueprint's saves produce. That includes the enrollment and recovery flows of brief S5.

### L-026 · 2026-11-28 · playbooks

- **ACCEPTED:** #1246 (AC-1124).
- **DERIVED:** A value in the local bootstrap's INI inventory reaches every `(Local)` template with the type `ansible-inventory --export` gives it, not the type a YAML inventory would. The bootstrap writes `_inv_ini`, exports it with `ansible-inventory --list --yaml --export`, and Semaphore stores that YAML (`platform/playbooks/bootstrap-local-dev.yml`, "Convert the local inventory to the static-yaml shape prod uses"). In the stored `local` inventory read on 2026-11-28, `smtp_port=1025` is an integer but `smtp_starttls=false` is the string `"false"`, which is truthy. So a playbook or template reads every boolean switch with `| bool`, and a test of a guard covers the INI string spellings (`"false"`, `"no"`) as well as YAML booleans.
- **APPLIES TO:** playbooks and templates that read a boolean from the inventory, and their tests, such as the mail settings that plan 29 units S4, S6 and S7 render from `smtp_starttls`.

### L-027 · 2026-11-28 · playbooks

- **ACCEPTED:** #1245 (AC-1147), the o11y receiver's Proxmox metric listener.
- **DERIVED:** A new compose overlay or a new published port on the o11y receiver's Alloy container is not done until the availability verifier accepts it. `platform/playbooks/files/summarize-o11y-scrape-baseline.py` refuses any overlay outside its allowlist and any Alloy port outside the ones it knows (`namespace_provider_unverified`, `namespace_candidate_ports`), and the deploy's post-apply check runs it whenever availability or a reviewed Alloy target is on. Every `COMPOSE_OVERLAYS` list that renders the Proxmox overlay must name it under the same switch, or the verifier computes a different compose than the one running. There are seven such lists. Six render `compose.otlp-http-tls.yml`: two in `deploy-o11y.yml`, two in `tasks/prepare-o11y-availability.yml`, and one each in `survey-o11y-scrape-baseline.yml` and `survey-o11y-expected-metrics-targets.yml`. The seventh, in `survey-o11y-availability-gate.yml`, is the fixed `compose.availability.yml` and never renders the Proxmox overlay. A switch-off render cannot show either refusal.
- **APPLIES TO:** changes under `platform/services/o11y/deployment/` that add a compose overlay or publish a port on the Alloy container.

### L-028 · 2026-11-28 · playbooks

- **ACCEPTED:** #1251 (AC-989, AC-1141), the backup-storage survey's scale and preview fixes.
- **DERIVED:** Two Proxmox backup storages hold the same files only when they share a filesystem, and a path prefix or a server and share does not show that. pve-storage does not tie a dir storage's files to its `is_mountpoint`: the files stay at its `path` (`DirPlugin.pm` at `3ac027fd`). So a dir storage inside another's path can be its own filesystem only when its mount point is its own path or an ancestor of it, and that mount point lies strictly inside the outer path. A mount point beside its path, below it, or at or above the outer path rules that out. Even the right mount point is not proof: pve-storage checks `is_mountpoint` only against the mount point names in `/proc/mounts`, and a bind mount of a directory of the outer storage passes while sharing its filesystem. Treat such a pair as unknown, never as proven separate, and never delete on the strength of it. Two CIFS storages on one share mount different directories when their `subdir` differs. A trailing slash on an NFS `export` or a CIFS `subdir` names the same directory, so compare them without it. `platform/playbooks/files/survey_backup_storage.py` applies these rules when it pairs storages.
- **APPLIES TO:** the backup-storage survey, and any playbook or helper under `platform/playbooks/` that later pairs, de-duplicates or deletes across Proxmox backup storages.

### L-029 · 2026-11-29 · playbooks

- **ACCEPTED:** #1254 (AC-857).
- **DERIVED:** A Proxmox backup job pinned to a node backs up only the listed guests that live on that node, and skips the others without an error or a failed task (pve-manager `PVE/VZDump.pm:1606` at `e5ac6d6f`; `PVE/Jobs.pm:322` runs a pinned job on its node alone). An unpinned job runs on every node, and each node backs up its own listed guests (`PVE/API2/VZDump.pm:103-107`). So a playbook that pins a job checks that every declared guest lives on that node now, and a guest that migrates later drops out of its backups until the declaration changes. The per-job "no success in 26 hours" signal does not see it, because the job itself still succeeds.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that declare or change Proxmox backup jobs, and alerts that judge backup coverage from job results.

### L-030 · 2026-11-29 · playbooks

- **ACCEPTED:** PR #1256 (AC-1002): the backup cleanup's helpers run from the reviewed bytes.
- **DERIVED:** A playbook that runs a helper reading its JSON input on stdin cannot run the reviewed bytes the way `survey-o11y-alloy-health.yml` does, by piping the code to `python3 -` on stdin. It writes the `_reviewed_checkout_payloads` it needs into a per-run directory and runs them from there with `python3 -I`. If the dry run runs the helper too, those writes run in check mode, and `platform/tests/test_check_mode_contract.py` then allows them only in RELEASE's shape. That means a `tempfile` with its own prefix under the pinned temp root, `delegate_to: localhost`, literal destinations, the directory removed in `always:`, and no play-level `vars:`. It also needs that playbook's constants, `SCRATCH_TARGETS` entry, `PINNED_DEFINITIONS` entry and `_in_runner_scratch` branch in the test. A helper that loads a sibling module by path, as `cleanup_backup_archives.py` loads `survey_backup_storage.py`, needs both files in that directory.
- **APPLIES TO:** playbooks under `platform/playbooks/` that import `require-reviewed-checkout.yml` and run a Python helper, such as the survey and retention playbooks of AC-1255.

### L-031 · 2026-11-29 · playbooks

- **ACCEPTED:** #1257 (AC-1042).
- **DERIVED:** A connection variable that a play sets with `set_fact` on a host stays with that host: a task delegated from it to another host connects with the other host's own user and key, on ansible-core 2.20.8 and 2.21.0 (`platform/tests/test_connect_with_host_key.py:226-235`, a real issuance through a logging ssh). The same variable in play, block or task `vars:` written through `hostvars[inventory_hostname]` is templated for the delegated task too and hands it the first host's key; the fault drill relies on that on purpose (`platform/playbooks/o11y-fault-drill.yml:390-399`, proven by `platform/tests/test_o11y_fault_drill.py:357`). So a per-host connection key that delegated steps must not inherit is set by `set_fact` on the host, and a connection that a delegated step must use is set in that task's `vars:`.
- **APPLIES TO:** playbooks under `platform/playbooks/` that set `ansible_ssh_private_key_file`, `ansible_user` or other connection variables for some hosts and delegate tasks from them (`tasks/connect-with-host-key.yml`, issuance and renewal, the o11y fault drill).

### L-032 · 2026-11-29 · playbooks

- **ACCEPTED:** #1258 (AC-1003, with AC-981).
- **DERIVED:** A Proxmox storage's `shared` flag says the storage is the same on every node only for the types Proxmox shares by itself: pve-storage `src/PVE/Storage/Plugin.pm` `@SHARED_STORAGE` (iscsi, nfs, cifs, rbd, cephfs, iscsidirect, zfs, drbd, pbs, nvmeof), for which `parse_config` sets it. For any other type, `dir` included, `storage_info` reports what the operator wrote in `storage.cfg`, so `shared` there is the operator's word. Code that drops a node from an identity or a confirmation because a storage is shared checks the type against that list first (`platform/playbooks/files/cleanup_backup_archives.py` `SHARED_TYPES`), and keeps the node otherwise.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that read `nodes/<node>/storage` or `storage` and decide by `shared` (the backup cleanup, survey and retention).

### L-033 · 2026-11-29 · playbooks

- **ACCEPTED:** #1263 (AC-1004). Supersedes L-008.
- **DERIVED:** No Proxmox read shows that another cluster cannot write to a storage. A `dir` storage on a network share mounted by one node reports `shared` 0, and two storage IDs can expose one backup directory (AC-1004). So "node-local, or this cluster's own CephFS" does not establish that a missing vmid's archive is ours. Work that deletes because a guest no longer exists does so only on storages the operator names as exclusive to this cluster in inventory (`proxmox_backup_exclusive_storages`, refused as an extra var), and counts every other storage's archives without deleting them. An undeclared list deletes no such archive at all.
- **APPLIES TO:** playbooks and helpers under `platform/playbooks/` that remove or prune Proxmox volumes because their guest is missing.

### L-034 · 2026-11-29 · playbooks

- **ACCEPTED:** #1259 (AC-1136).
- **DERIVED:** `ansible.builtin.file` with `state: directory` and a `mode` sets that mode on a directory that already exists, on every run, not only when it creates it: without its new input, `tasks/distribute-ca-root.yml` turns a pre-made `0700` bundle directory into `0755` (`platform/tests/test_distribute_ca_root.py`, the `default` case of `test_an_existing_private_bundle_directory_is_left_alone_only_with_keep_dir_mode`). Issuance makes a leaf's certificates directory under `umask 077`, so it is `0700` (`platform/playbooks/tasks/issue-internal-leaf.yml`, "Generate the key and the certificate request on the consumer"). So a shared task that writes a file into a directory another step or another team created passes no mode for that directory, unless the task owns the directory: the bundle task's `_ca_bundle_keep_dir_mode` leaves the mode alone, and its default keeps the old `0755` for the callers that own their `certs/` directory.
- **APPLIES TO:** shared tasks under `platform/playbooks/tasks/` that create or ensure a directory before writing into it (`distribute-ca-root.yml`, `mint-internal-cert.yml`, `issue-internal-leaf.yml`), and their callers on certificates-only hosts.

### L-035 · 2026-11-30 · playbooks

- **ACCEPTED:** the pull request titled with AC-1313 (production-internal-ca task 10.3).
- **DERIVED:** A TLS proof that ends at the client's handshake does not show that the server accepted a client certificate. Under TLS 1.3 the client's handshake ends before the server judges the certificate it presented, so `wrap_socket` returns, and the server's certificate is readable, for a client the server is about to refuse; a foreign-CA leaf then shows as an alert on the next read (`platform/tests/test_renew_node_leaves.py`, `test_a_client_leaf_of_a_foreign_ca_is_an_error`: the alert comes inside the handshake under TLS 1.2 and after it under 1.3). So a proof that a listener accepts a client leaf sends a request and reads the answer, and it has a control: the same request without the leaf must be refused, because a listener that ignores client certificates answers both (`platform/playbooks/tasks/prove-node-server-leaf.yml`, `platform/playbooks/tasks/prove-gateway-upstream.yml`). A proof that only reads the served serial is kept off listeners that demand a certificate.
- **APPLIES TO:** playbooks and tasks under `platform/playbooks/` that prove mutual TLS, and any new proof class of `renew-internal-certs.yml`.

### L-036 · 2026-11-30 · playbooks

- **ACCEPTED:** the pull request titled with AC-1337 (unit U13b of batch v0.18.0).
- **DERIVED:** Ansible skips a block's `rescue:` and `always:` for a host that goes UNREACHABLE (ansible-core 2.20.8 drops the host from the play), so a cleanup in `always:` does not run for a host that never answered, and a later cleanup play does not run when every host of the play is unreachable. A block that writes something the run must remove (a runner-local key file, a temporary credential) reaches the host before anything else, with a task that sets `ignore_unreachable: true` and registers its result, followed by a `fail` when the result `is unreachable`: the host stays in the play, the failure is an ordinary one, and `always:` runs (`platform/playbooks/tasks/connect-with-host-key.yml`, `platform/tests/test_connect_with_host_key.py`). Use `ansible.builtin.ping` for that first reach, because it runs in check mode and `raw` and `wait_for_connection` are skipped there. This covers a host lost at its first connection only: a host lost at a later task in the block still skips `always:`.
- **APPLIES TO:** playbooks and tasks under `platform/playbooks/` that materialise a key or credential on the runner and remove it in `always:` (`tasks/materialise-ssh-key.yml` callers, `tasks/connect-with-host-key.yml` callers).

### L-037 · 2026-11-30 · playbooks

- **ACCEPTED:** the pull request titled with AC-1149 (batch v0.18.0, unit U16c).
- **DERIVED:** Proxmox runs a connection test inside every create and update of a metric server, and the write is refused when that test fails: `POST` and `PUT` `/cluster/metrics/server/{id}` both call `test_connection` before saving (pve-manager `PVE/API2/Cluster/MetricServer.pm`, `master`, :178 and :252), and the OpenTelemetry plugin's test posts an empty metrics payload to the declared URL with the certificate checked by host name (`PVE/Status/OpenTelemetry.pm`, :665-670). So a declared metric server can be written only after its receiver answers from the cluster: the receiver's listener is deployed, the node trusts the receiver's CA and resolves its name, and the receiver's firewall admits the node. A plan that converges a metric server orders its real run after those steps, and a dry run cannot show that the write will succeed.
- **APPLIES TO:** `platform/playbooks/converge-proxmox-metric-server.yml` and any later converge of a Proxmox metric server, and the order of production runs that bring up the o11y Proxmox listener.

### L-038 · 2026-12-02 · playbooks

- **ACCEPTED:** the pull request titled with AC-1346 (batch proton-smtp, unit 11).
- **DERIVED:** A blueprint file's name does not order when Authentik applies it: the `zz-` prefix on the SSO bindings blueprint did not keep it from running before the app blueprints that create the providers it `!Find`s, and Authentik tries a failed blueprint again only at its next discovery, which the worker schedules hourly (`/authentik/blueprints/settings.py:9-10` in the deployed image). A deploy that needs one blueprint applied after another applies them itself, in that order, in-process (`authentik.blueprints.v1.tasks.apply_blueprint` through `ak shell -c`), and skips a blueprint whose stored status is `successful` with the current file's sha512 as its last applied hash, so a second deploy changes nothing.
- **APPLIES TO:** `platform/playbooks/deploy-authentik.yml`, and any Authentik blueprint that refers to an object another blueprint file creates.

### L-039 · 2026-12-04 · playbooks

- **ACCEPTED:** the pull request titled with AC-1363 (batch agentgateway-updates, unit U0).
- **DERIVED:** `platform/playbooks/vars/declared-vm.yml` is the resolver for the VM-writing playbooks, not a general way to name a VM: it takes the bare service name and appends `_svc`, and it lets `target_host`, `target_vmid` and `target_node` from the launch win over the inventory. A playbook whose VM must come from the inventory alone reads the one host's `vm_vmid` and `vm_node` from `hostvars`, and refuses those five names when `'' | extra_var_names` lists them, because an extra var outranks the inventory.
- **APPLIES TO:** any playbook that selects a Proxmox VM from inventory without launch overrides.

### L-040 · 2026-12-04 · playbooks

- **ACCEPTED:** the pull request titled with AC-1363 (batch agentgateway-updates, unit U0).
- **DERIVED:** In a Proxmox `access/permissions` reply, a privilege is held when its key is present; the value is only the propagate flag (`platform/playbooks/files/cleanup_backup_archives.py`, `missing_privileges`). A check that filters on the value treats a held, non-propagating privilege as missing.
- **APPLIES TO:** any playbook or helper that reads `GET /api2/json/access/permissions`.

### L-041 · 2026-12-04 · agentgateway

- **ACCEPTED:** the pull request titled with AC-1364 (batch agentgateway-updates, unit U1).
- **DERIVED:** On agentgateway v1.5.0 a per-model `transformation` in `config.yaml.j2` changes only requests on the routes the gateway parses as an LLM format: `/v1/chat/completions` and `/v1/responses` are transformed, while legacy `/v1/completions` is passed through with its body untouched and its path appended to the model's `baseUrl`, so a `baseUrl` ending in `/v1` sends it to `/v1/v1/completions` (`platform/tests/test_agw_effort_map.py`, `test_legacy_completions_is_not_rewritten_by_v1_5_0`; tracked as AC-1366). So a change that relies on rewriting a request body, or on forcing a field such as `stream_options`, names the routes it covers and proves each one live on the pinned image; it never assumes the legacy completions route is covered.
- **APPLIES TO:** `platform/services/agentgateway/deployment/templates/config.yaml.j2` model `transformation` keys, and any plan that rewrites or forces a request field at the gateway.

### L-042 · 2026-12-04 · process

- **ACCEPTED:** #1284 (AC-1380, batch agentgateway-updates, unit U8).
- **DERIVED:** When a pull request into `dev` merges after one review round that asked for changes and one correction, `scripts/merge-when-green.py` accepts the corrected head without a new approving review only through an owner-check receipt (`"verdict": "OWNER_CHECK"`), and it reads the evidence for that receipt from the pull request's comments by the exact forms in `plan/development/dev-merge-guard.md`, Owner-check receipt. So a plan or brief that ends in a correction and an owner check has the round's result posted as a pull request conversation comment in its form, by any account, and the owner check posted after it, in its form, from the pull request author's account and naming the final head; a result kept only as a GitHub review, a reworded first line or a short SHA leaves the guard nothing to accept.
- **APPLIES TO:** owner sessions and briefs that close a pull request into `dev` after one review round and one correction; the review-round and owner-check comments they post.

### L-043 · 2026-11-28 · playbooks

- **ACCEPTED:** #1247 (AC-1125).
- **DERIVED:** On the pinned Authentik image (2024.12.3), flow mail is sent by the worker, and `ak test_email` sends from whichever container runs it; both were read in the running local Authentik on 2026-11-28 for this unit. So a mail proof runs `ak test_email` in `authentik-worker` (`platform/playbooks/deploy-authentik.yml:678`), and the local overlay joins the worker to the network the catcher is on (`platform/services/authentik/deployment/compose.local.yml:31`). A send from `authentik-server` would pass while the worker that sends enrollment and recovery mail cannot reach the catcher.
- **APPLIES TO:** Authentik's mail settings, its local compose overlay and any check that proves Authentik mail, such as the enrollment and recovery flows of plan 29 unit S5.

### L-044 · 2026-12-04 · playbooks

- **ACCEPTED:** the pull request titled with AC-1151 (batch v0.18.0, unit U16e, row 18).
- **DERIVED:** A play that pins an SSH host key for an Ansible connection sets `ansible_host_key_checking: true` on that host as well as `ansible_ssh_common_args` with `-o StrictHostKeyChecking=yes -o UserKnownHostsFile=<file>`. Semaphore runs Ansible with host-key checking off, and then the ssh connection plugin puts `-o StrictHostKeyChecking=no` before the common arguments (ansible-core 2.20.8 `plugins/connection/ssh.py:877-879`, common arguments at `:925`), and ssh keeps the first value of an option. A host variable outranks the environment setting (`config/manager.py:587-590` before `:620-624`). Without the host variable the pin is silently ignored (`platform/playbooks/bootstrap-proxmox-node-trust.yml`).
- **APPLIES TO:** any playbook that connects as an Ansible host with a pinned host key or with a password, under Semaphore.

### L-045 · 2026-12-04 · playbooks

- **ACCEPTED:** the pull request titled with AC-1363 that records each guest-agent exec submit's status (batch agentgateway-updates, unit U0, decision 27).
- **DERIVED:** The Proxmox API reads a form-urlencoded key sent once as a plain string and a key sent more than once as an array (pve-http-server `decode_urlencoded`), and a parameter of type `array` refuses a plain string (pve-common `JSONSchema.pm`). ansible-core's `uri` with `body_format: form-urlencoded` sends a list as one key per element. So a playbook that passes an array parameter to the Proxmox API, such as `agent/exec`'s `command`, sends a list of at least two elements or a different body format, and its test fake answers a key sent once with Proxmox's array refusal, so a one-element list fails the real-run test (`platform/tests/test_diagnose_vm_guest.py`, `ARRAY_REFUSAL`). A one-element argv is refused with a parameter error, not run.
- **APPLIES TO:** any playbook that calls a Proxmox API endpoint with an `array` parameter through `ansible.builtin.uri`, `agent/exec` first.

### L-046 · 2026-12-04 · docs

- **ACCEPTED:** #1281 (AC-1365).
- **DERIVED:** `openspec validate <change>` checks a change in a worktree only when it runs from that worktree's `plan/development` directory. From the repository root it stops with "No OpenSpec root found", and `--store agent-cloud` reads the registered store, which is another checkout's `plan/development` at whatever branch that checkout is on: on 2026-12-03 it answered "Unknown item 'agentgateway-openrouter'" for a change this worktree holds. A brief or a check that validates a new or changed OpenSpec change runs `cd plan/development && openspec validate <change> --strict`.
- **APPLIES TO:** every new or changed change under `plan/development/openspec/changes/`, and any brief, hook or CI step that validates one.

### L-047 · 2026-12-04 · playbooks

- **ACCEPTED:** the pull request titled with AC-1127 (unit 06 of batch proton-smtp, #1249).
- **DERIVED:** Plane's `manage.py test_email` exits 0 when delivery fails: it catches the send exception and prints an `Error: Email could not be delivered` line instead (`apps/api/plane/db/management/commands/test_email.py`, makeplane/plane default branch, :64-67). A task that sends a test mail through it judges the exact line `Email successfully sent` in its output and then the delivery itself (the local catcher, or the relay), never the exit code alone.
- **APPLIES TO:** any playbook or test under `platform/playbooks/` and `platform/tests/` that proves Plane's outbound mail by running its test-mail command (the local verify of `deploy-plane.yml` and the production test send, plan 29 unit S9).

### L-048 · 2026-12-04 · o11y

- **ACCEPTED:** #1250 (AC-1128, batch proton-smtp, unit S7).
- **DERIVED:** Grafana 11.4.0 refuses to send an SMTP login over a connection without TLS: a send with `GF_SMTP_USER` set and `GF_SMTP_STARTTLS_POLICY=NoStartTLS` fails with "failed to send email: unencrypted connection" and never reaches the server. A Grafana mail path that runs without STARTTLS (the local-dev Mailpit catcher) must render no login at all, and the login lines must sit behind the same STARTTLS read as the policy line. Other services' SMTP clients may send a login over plain text, so a Mailpit proof that passes for one service does not show that Grafana's send works.
- **APPLIES TO:** `platform/services/o11y/deployment/templates/env.j2` SMTP block; any service whose mail client is written in Go and that a local-dev plan sends through a catcher without TLS.

### L-049 · 2026-12-05 · platform

- **ACCEPTED:** #1293 (AC-1126, unit S5 of batch proton-smtp).
- **DERIVED:** An Authentik blueprint entry that changes one field of an object that already exists is applied as a partial update (`authentik/blueprints/v1/importer.py:313-314` in `ghcr.io/goauthentik/server:2024.12.3`), and the model serializer's `validate()` still runs on the attributes the entry lists, not on the stored object. The identification stage refuses an entry that lists neither `user_fields` nor `sources` (`authentik/stages/identification/api.py:15-22`), so an entry that only sets its `recovery_flow` fails. An entry that changes a field of a default object also carries every field that serializer's `validate()` reads, with the value the image's default blueprint sets, so the two blueprints do not rewrite each other. Prove such an entry with `Importer.from_string(...).apply()` inside `authentik.blueprints.v1.importer.transaction_rollback()` in the running image before relying on it.
- **APPLIES TO:** every blueprint under `platform/services/authentik/deployment/blueprints/` and `platform/services/authentik/deployment/templates/` that updates an object an Authentik default blueprint creates (a default stage, flow or brand).

### L-050 · 2026-12-05 · platform

- **ACCEPTED:** #1293 (AC-1126, unit S5 of batch proton-smtp).
- **DERIVED:** In Authentik, MFA is checked by the authenticator-validate stage of the flow that signs a user in (`default-authentication-mfa-validation` in `/blueprints/default/flow-default-authentication-flow.yaml`). Any other flow that ends with a user login stage signs the user in without that check. The image's own recovery example (`/blueprints/example/flows-recovery-email-verification.yaml`) ends with one, so a reset link alone would sign a user in past MFA. A recovery or other non-authentication flow that signs in an account that already exists ends without a user login stage, or carries its own authenticator-validate stage before it. An enrollment flow is the exception: its login stage signs in only the account it just created, which has no MFA device yet.
- **APPLIES TO:** every Authentik flow declared under `platform/services/authentik/deployment/` whose designation is not `authentication`, in particular recovery flows.

### L-051 · 2026-12-04 · platform

- **ACCEPTED:** the pull request titled with AC-1414 (unit U3 of batch agentgateway-updates).
- **DERIVED:** On agentgateway v1.5.0 only a `Preset` provider gets a default base URL (`crates/agentgateway/src/types/local.rs:1014-1023`); a `Builtin` provider such as `anthropic` (`:872-887`) gets none, so an `agw_models` entry served by a built-in provider renders its `params.baseUrl` explicitly, and an `https` base URL is what turns on backend TLS (`:1062-1064`). A design that leaves the base URL to the provider's default host is checked against `apply_provider_defaults` for that provider kind before it is written.
- **APPLIES TO:** every new provider branch in `platform/services/agentgateway/deployment/templates/config.yaml.j2`, and the design of any change that serves a model through a built-in agentgateway provider.

### L-052 · 2026-12-04 · tests

- **ACCEPTED:** the pull request titled with AC-1414 (unit U3 of batch agentgateway-updates).
- **DERIVED:** A test of what a gateway charges when a caller drops a stream needs an upstream that holds the stream's tail back (write the first events, flush, and hold the rest until the caller has closed, with no `Content-Length`). An upstream that writes the whole stream in one write lets the gateway read all of it before the caller closes, and the test then measures a complete stream: with the hold-back set to 0 s, three of the four cases of `test_a_pooled_stream_dropped_mid_reply_charges_the_budgets_as_observed` changed outcome. Such a test also asserts that the caller received the first text before closing and that the upstream saw exactly one stream call.
- **APPLIES TO:** live tests under `platform/tests/` that measure budget or usage charging on a dropped or interrupted stream.

### L-053 · 2026-12-05 · playbooks

- **ACCEPTED:** #1291 (AC-1419, batch agentgateway-updates, unit U9).
- **DERIVED:** A Proxmox API write that answers with a task id (a UPID: `status/reset`, `migrate` and the other asynchronous calls) has only queued the work. The playbook polls `/nodes/<node>/tasks/<upid>/status` until `status` is `stopped` and refuses unless `exitstatus` is `OK` (`platform/playbooks/migrate-vm.yml:546-563`, `platform/playbooks/recover-vm-guest.yml:272-291`). A missing `exitstatus` is a refusal, never a default of `OK`.
- **APPLIES TO:** every playbook under `platform/playbooks/` that calls a Proxmox endpoint returning a UPID, and the tests that stand in for that endpoint (each needs a case with an `exitstatus` other than `OK`, and one with none). Five checks in Destroy VM, Provision VM and Create VM Template still default a missing `exitstatus` to `OK`: AC-1450.

### L-054 · 2026-12-05 · platform

- **ACCEPTED:** #1298 (AC-1453, unit 17 of batch proton-smtp), which makes the recovery flow's account check deny when it errors.
- **DERIVED:** In Authentik, a `PolicyException` that a policy raises is answered with the policy binding's `failure_result`, and every exception raised while an expression policy runs becomes one: the base evaluator calls `handle_error` (`/authentik/lib/expression/evaluator.py:220-227` in `ghcr.io/goauthentik/server:2024.12.3`), the policy evaluator turns it into a `PolicyException` (`/authentik/policies/expression/evaluator.py:56-58`), and the policy process returns the binding's `failure_result` for it (`/authentik/policies/process.py:95-103`). `failure_result` defaults to false (`/authentik/policies/models.py:98-99`). So a binding whose passing result keeps a protective stage in the plan, such as a deny stage or a stage that must not be skipped, sets `failure_result: true`; otherwise any error in its policy drops that stage. `failure_result` is used as the final result, without the binding's `negate` (`/authentik/policies/process.py:83-87` inverts only a result the policy returned), so a negated binding also sets the value that keeps the stage, not its inverse. A test that only runs the expression outside Authentik cannot show this, so the binding's `failure_result` is asserted on the blueprint itself.
- **APPLIES TO:** every policy binding in a blueprint under `platform/services/authentik/deployment/` whose target is a flow-stage binding, in particular bindings that gate a deny stage.

### L-055 · 2026-12-06 · tests

- **ACCEPTED:** #1262 (AC-1263, unit U01 of batch prune-tests), which deletes, trims or rewrites duplicate and unfailable tests in the Dispatch Console crate.
- **DERIVED:** A test that is trimmed or rewritten must still fail on every mutation of the guarded code that the test it replaces fails on, or on a mutation that another named test then fails on. One red mutation per rewrite does not show this. Before such a pull request merges, apply each mutation the old test catches to the same product line in a worktree of the base (old tests) and in the head (the whole crate suite), and restore any assert that leaves a mutation green on the head, or replace it with a test that fails on it. On #1262, 22 such mutations left 4 green on the head after one review round had passed it. Asserts that pinned an exact string or constant were the ones that mattered: a delay moved out of the timer call, a group prefix match, a printable key separator, and a retry sentence with fixed seconds.
- **APPLIES TO:** every pull request that trims, rewrites or deletes tests (the prune-tests batch and any later test-pruning work), in any test suite of this repository.

### L-056 · 2026-12-06 · playbooks

- **ACCEPTED:** #1299 (AC-1486, unit 18 of batch proton-smtp), the opt-in production test mail of Deploy Authentik, Deploy Plane and Deploy o11y.
- **DERIVED:** `ansible.builtin.command` expands `$NAME` in each argument on the target before it runs, unless the task sets `expand_argument_vars: false`. So a value from the inventory or a survey that reaches an argv element, such as a mail address, is rewritten by the target's environment, and the task still reports the value it was given. A `command` task written or changed to pass such a value sets `expand_argument_vars: false`; a `$` meant for a shell inside a container (an `sh -c` script) then reaches that shell unchanged. Existing tasks do not all follow this yet (`restore-plane-db.yml` passes `plane_dump_file` without it), and no test enforces it: AC-1505.
- **APPLIES TO:** every `ansible.builtin.command` task under `platform/playbooks/` whose `argv` or `cmd` carries an inventory, survey or extra-var value.

### L-057 · 2026-12-06 · tests

- **ACCEPTED:** #1301 (AC-1493, brief 22, queue order 20 of batch proton-smtp).
- **DERIVED:** A Rego test that checks several input values writes `every v in [...] { ... }`. In a test body, `some v in [...]` succeeds as soon as one value satisfies the rest of the body, so a policy that is wrong for the other values still passes. Checked with OPA 1.0.0: with the rule's lower-casing removed, a `some` test over `"false"` and `"FALSE"` passed and the `every` form failed. Check each such test with a mutation run that breaks only one of its values.
- **APPLIES TO:** Rego tests under `platform/services/opa/deployment/policies/` that loop over a list of inputs.

### L-058 · 2026-12-06 · tests

- **ACCEPTED:** #1260 (AC-1264, unit U02 of batch prune-tests), which deletes or rewrites tests in the Rust suite that guard no behavior.
- **DERIVED:** A folded block scalar (`>-`) keeps the line breaks before lines indented more than its first line, so its parsed value can hold newlines. The freeze task's `_sc_branch` (`platform/playbooks/tasks/site-config-clone.yml:93-96`) parses to a string with two of them, all inside the Jinja expression, where they render to nothing. A test that guards the choice of that scalar (`docs/MISTAKES.md` 10.8) therefore cannot assert "the parsed value has no newline". It asserts what the choice protects: the parsed value starts with `{{` and ends with `}}`, so no newline follows the expression. A literal block that also strips (`|-`) passes that test and renders the same value, so the test guards the rendered result, not the indicator. Read a block scalar's parsed value before writing an assert about it.
- **APPLIES TO:** tests under `platform/tests/` that assert on a YAML block scalar of a playbook or task file, and briefs that ask for such an assert.

### L-059 · 2026-12-07 · tests

- **ACCEPTED:** #1264 (AC-1265, unit U03 of batch prune-tests), which deletes or rewrites tests in the Rust suite that pinned text or repeated another test.
- **DERIVED:** A test that asks git whether a `.gitignore` rule covers a shape (`git check-ignore --no-index` on sample paths) proves the rule only for samples that no other ignore file also covers. `platform/.gitignore` repeats `secrets/`, and the NetBox deployment's `.gitignore` repeats `__pycache__/`, so a sample under those directories stays ignored after the root rule is narrowed or deleted. Put samples outside `platform/`, at the repository root and nested at least two directories deep with a different basename, and check with `git check-ignore -v` that the root rule is the one that decides each. A rule anchored to the root (`/*.key`), narrowed to one directory, or reduced to a literal name then fails the test. Where samples cannot reach every edit an exact-line pin refuses, keep the pin (L-055).
- **APPLIES TO:** tests under `platform/tests/` that check `.gitignore` rules, and any test that samples paths to prove an ignore or path-matching rule.

### L-060 · 2026-12-07 · tests

- **ACCEPTED:** #1261 (AC-1267, unit U05 of batch prune-tests), which deletes or rewrites tests in the Rust suite that pinned text.
- **DERIVED:** A pin on a variable or register name of a playbook also guards every other place in the play that uses that name. A rewrite that finds the name from the task it reads accepts a rename that the other users miss: another task still on the old name, or a later `set_fact` that writes the new one. On #1261 both happened (`enable-linger.yml:93`, `survey-proxmox-backup-storage.yml:210`) and the pins were restored. Before rewriting such a pin, list every task that reads or writes the name; when the test cannot read them all, keep the pin. This is an instance of L-055.
- **APPLIES TO:** tests under `platform/tests/` that pin a variable, register or fact name of a playbook or task file.

### L-061 · 2026-12-07 · tests

- **ACCEPTED:** #1302 (AC-1513, unit U08 of batch prune-tests), which deletes or rewrites BATS asserts in the Semaphore, agentgateway and Authentik suites that guarded no behavior.
- **DERIVED:** When a rewrite narrows presence asserts to one construct (`docs/MISTAKES.md` 2.15), an absence assert beside them keeps the whole span the old assert refused. Narrowed with its neighbours, it lets the forbidden value back in everywhere else: on #1302, `platform-user` added to the admin-tier policy of `zz-sso-bindings.yaml.j2` passed until the file-wide refute was restored. This is the narrowing failure of L-060, for a forbidden value instead of a name.
- **APPLIES TO:** tests under `platform/tests/` that rewrite a `refute_grep` or `! grep` beside presence asserts, and briefs that ask for such a rewrite.

### L-062 · 2026-12-07 · tests

- **ACCEPTED:** #1304 (AC-1514, unit U09 of batch prune-tests), which rewrites BATS tests in four service files to run the code.
- **DERIVED:** In a BATS helper function, every check that is not the helper's last statement ends `|| return 1`, whatever calls the helper. BATS stops a test at a failing command only while errexit is on, and errexit is off inside a helper run through `run`, inside `$( )`, on the left of `||` or `&&`, or as an `if` condition: there a bare `[ … ]` fails and the helper goes on. Measured with bats 1.13.0: in each of those five, a helper ran past its failing check; as a plain statement, as the last element of `&&` and in a loop body, it stopped.
- **APPLIES TO:** BATS helper functions in `platform/tests/*.bats`.

### L-063 · 2026-12-07 · tests

- **ACCEPTED:** #1305 (AC-1515, unit U10 of batch prune-tests), which replaces text pins of the skynet access play's project resolution with runs of the play.
- **DERIVED:** A test that runs a playbook and reads a value from its output matches the value up to a delimiter that cannot continue it (`assert_contains "$output" '"msg": "PID=1"'`, ending at the closing quote), never the bare text (`PID=1`), which `PID=10` also contains. This is `docs/MISTAKES.md` 2.15's rule (occurrence 6) for printed output. No check enforces it; the class guard is AC-1160, and the console test's bare `PID=` checks are AC-1544.
- **APPLIES TO:** BATS and pytest tests that run an Ansible play and check its printed output, in `platform/tests/`.

### L-064 · 2026-12-07 · tests

- **ACCEPTED:** #1305 (AC-1515, unit U10 of batch prune-tests), whose skynet access test now runs a two-host `skynet_svc` group.
- **DERIVED:** When the code under test picks one item of a list (`groups['skynet_svc'][0]`), the test's input holds at least two items with different values, and the test checks that the intended item's value wins. With one item, reading another index either returns the same value or fails with an index error, and both leave the selection untested (`docs/MISTAKES.md` 2.47, occurrence 16). Two exceptions: code that first checks the list holds exactly one item is tested with one item and with two, and the two-item case must be refused; a play that refuses more than one host is tested on that refusal. No check enforces this rule.
- **APPLIES TO:** Tests in `platform/tests/` whose product code indexes a host group, a list variable or a loop result.

### L-065 · 2026-12-07 · docs

- **ACCEPTED:** #1307 (AC-1549, unit U28 of batch prune-tests), which adds the parity rule for rewritten tests to Part 1 of `plan/architecture/03-testing-ci-quality.md` as a paragraph under rule 9.
- **DERIVED:** The Part 1 rules of `plan/architecture/03-testing-ci-quality.md` are cited by number from code comments, not only from Markdown: `platform/tests/src/lib.rs:8`, `platform/tests/src/lib.rs:571`, `platform/tests/suite/support.rs:182` and `platform/tests/suite/support_process.rs:3` cite "03 Part 1, rule 11". A new rule therefore goes as a paragraph under an existing rule or as the next number after the last one, never as an inserted number that renumbers the rules after it. Before renumbering any numbered rule list, search every tracked file, not only `*.md`, and ignore case, because a code comment may write "Rule 11" (`git grep -n -i 'rule <n>'`). No check enforces this.
- **APPLIES TO:** Edits to numbered rule lists in `plan/architecture/` and `AGENTS.md`, in particular Part 1 of `plan/architecture/03-testing-ci-quality.md`.

### L-066 · 2026-12-07 · playbooks

- **ACCEPTED:** #1308 (AC-1557, unit U10 of batch agentgateway-updates), which types a fixed fsck line into a VM console through Proxmox `sendkey`, one key per request.
- **DERIVED:** An Ansible task with `loop:` runs every item even after one fails, and fails only at the end. Where a later item must not run after an earlier one failed, the task registers its result and stops with `loop_control.break_when` on it (ansible-core 2.18 or later). Only the `sendkey` loop of `recover-vm-guest.yml` is pinned, by `test_typing_stops_at_the_first_failed_key_and_the_rescue_says_so`; no check covers the rule in general.
- **APPLIES TO:** Loops in `platform/playbooks/` where an item depends on the ones before it: keys typed into a console, dependent writes.

### L-067 · 2026-12-08 · o11y

- **ACCEPTED:** #1310 (AC-1561, unit U4 of batch power-outage), which adds the `inference_vllm_not_recovered` alert and keeps three vLLM alerts quiet during a planned DGX maintenance hold read from the vLLM lifecycle journal in Loki.
- **DERIVED:** An alert that treats a log line as "planned maintenance" must count only lines that nothing else produces. The dgx-spark lifecycle daemon logs `UNKNOWN`/`busy` whenever another process holds its lock: an operator command (a planned hold, one line per 20-second tick), and also the five-minute heavy inference check (unplanned, one line per collision). So the hold accepts `busy` only at 4 or more lines in 2 minutes, while `maintenance_owned`, which only a held operation logs, counts at one line. Before using a log line as a hold or a suppression signal, list every writer of that line in the source of the service that logs it, and set a count that the unplanned writers cannot reach. The thresholds of `alerts.yml.j2` are pinned by `test_service_o11y.bats` ("DGX vLLM recovery alert and planned-hold suppression"); no check covers the rule in general.
- **APPLIES TO:** Grafana alert rules in `platform/services/o11y/deployment/templates/alerts.yml.j2` that read Loki to suppress or hold other alerts.

### L-068 · 2026-12-08 · playbooks

- **ACCEPTED:** #1311 (AC-1562, unit U6a of batch power-outage), which adds `reboot-proxmox-node.yml`: it reboots one Proxmox node with Ceph `noout` set around it and proves that the node rebooted and that its declared onboot VMs run again.
- **DERIVED:** An uptime read through an API that may serve a cached sample (Proxmox `GET /nodes`) does not prove a reboot by "uptime at or below the seconds since the request" alone. A stale sample from a node that booted shortly before the request passes that test before the node goes down. Read the uptime once before the request, and accept only a later reading below it: one boot never reports less uptime in a later sample, so only a newer boot can. Keep the elapsed-time test beside it, which rejects a boot made before the request. Pinned by `a_stale_small_uptime_from_the_old_boot_does_not_prove_a_reboot` in `platform/tests/suite/reboot_proxmox_node_playbook.rs`; no check covers the rule in general.
- **APPLIES TO:** Playbooks under `platform/playbooks/` that prove a host or a node restarted from an uptime or boot-time value read through an API rather than from the host itself.

### L-069 · 2026-12-08 · playbooks

- **ACCEPTED:** #1315 (AC-1554, unit U8 of batch power-outage), which adds `unseal-openbao.yml`. The play sends the OpenBao unseal key, read from an isolated environment secret, to `sys/unseal` in a `no_log` `uri` task.
- **DERIVED:** A run test that proves a `uri` task's `no_log` keeps a secret out of the output runs the play at `-vvv` on the locked ansible-core, never at the default verbosity or at `-v`. Measured with `no_log` removed from the unseal POST: ansible-core 2.20.8, the version `uv.lock` pins, printed the key at `-vvv` and not at `-v`, and ansible-core 2.21.0 printed it at neither. A run test alone therefore does not hold the rule on every version. Keep the static check `test_no_visible_task_reads_a_secret` in `platform/tests/test_no_request_in_loop_items.py`, which fails on the same change whatever the version. Pinned for this play by `a_sealed_instance_is_unsealed_with_the_key_and_the_run_proves_it` in `platform/tests/suite/unseal_openbao_playbook.rs`; no check covers the rule in general.
- **APPLIES TO:** Tests in `platform/tests/` that run a playbook to prove that a credential task prints no secret.

### L-070 · 2026-12-09 · process

- **ACCEPTED:** #1321 (AC-1629, unit U5 of batch agentgateway-updates), which applies the fixes of the batch's closing `/simplify` and `/security-review` runs over `dev` `1ea78d84..72a653b1`.
- **DERIVED:** The `/security-review` skill builds its own header (files, commits, diff) from a base it picks, not from a range named in its arguments. In this run the header's file list matched `git diff --name-only origin/main...HEAD` (167 files), while the batch range held 212: the v0.18.0 promotion had already carried part of the batch to `main`. A closing run over a batch range therefore writes the range's diff to a file, names the range in the skill's arguments, and has the finder sub-task read that file; the report names the range the sub-task read, never the header's. `/simplify` reviews the target its arguments name. No check covers this.
- **APPLIES TO:** Owner sessions running a batch's closing review row with `/security-review` over a range that `main` already partly holds.

### L-071 · 2026-12-09 · docs

- **ACCEPTED:** the pull request titled with AC-1641 (unit U6 of batch agentgateway-updates), which adds the direct Anthropic and reasoning effort map variables to the agentgateway variable table.
- **DERIVED:** The operator-facing list of agentgateway inventory variables is the table under "MCP and the declared admin list: variables" in `platform/services/agentgateway/deployment/README.md`, not `platform/services/agentgateway/context/architecture.md`. Two pull requests of the batch added inventory variables (#1282 `agw_models[].effort_map`, #1290 `agw_anthropic_identities` and `agw_anthropic_admins`) and described them in `architecture.md` only, so the table went without them until the closing documentation row. A pull request that adds, renames or removes an `agw_*` inventory variable or an `agw_models[]` key changes that table in the same pull request. No check enforces this.
- **APPLIES TO:** Pull requests that change the inventory variables read by `platform/playbooks/deploy-agentgateway.yml` or `platform/playbooks/vars/secret-declarations/agentgateway.yml`.

### L-072 · 2026-12-09 · playbooks

- **ACCEPTED:** the pull request titled with AC-1643 (unit U6c of batch power-outage), which lets `reboot-proxmox-node.yml` accept offline nodes named in the inventory list `proxmox_nodes_kept_off` and adds a quorum-margin refusal.
- **DERIVED:** A safety refusal that requires every member of the estate to be healthy (every Proxmox node online) blocks every run while the operator keeps members down on purpose: the first production dry run of the reboot play (Semaphore task 28530) refused on four nodes kept off. Such a refusal takes a declared exception list that lives in inventory only and is refused as an extra var, so a launcher cannot widen it. The exception must not weaken the property the refusal stood for: here a quorum margin, (online nodes - 1) * 2 above every node `GET /nodes` lists, kept-off nodes counted, together with the cluster's own `quorate` reading. Pinned by `too_few_online_nodes_for_the_quorum_margin_are_refused_before_any_write` and `an_offline_node_listed_as_kept_off_does_not_refuse_a_dry_run` in `platform/tests/suite/reboot_proxmox_node_playbook.rs`; no check covers the rule in general.
- **APPLIES TO:** Playbooks under `platform/playbooks/` whose refusals read the state of every node, host or member of a group (for example `cleanup-proxmox-backup-archives.yml`, which refuses while any node is not online).

### L-073 · 2026-12-11 · agentgateway

- **ACCEPTED:** the pull request titled with AC-1657 (batch agw-model-list, unit U3), which adds the optional `agw_own_provider_name` shared provider to `config.yaml.j2`.
- **DERIVED:** On agentgateway v1.5.0 one `llm.providers` entry holds one upstream. A model that references a provider (`provider: {reference: <name>}`) may set only `params.model`; `baseUrl` or `apiKey` on it is refused (`references provider X and can only set params.model`), and two providers with one name are refused (`llm.providers contains duplicate provider names`). The admin UI's provider column shows a referenced provider's name, while a bare custom provider's `providerOverride` changes only telemetry and the column still reads `Custom`. So a model behind another upstream cannot show the same provider name: it needs a second provider with a distinct name. Seen on the pinned image with `--validate-only`, live calls and the UI's models page (the pull request's description holds the outputs); pinned for the vLLM provider by `platform/tests/test_agw_own_provider_name.py`.
- **APPLIES TO:** `platform/services/agentgateway/deployment/templates/config.yaml.j2` provider blocks, and any later unit that adds a model with its own upstream (the image model) and wants a declared provider name for it.

### L-074 · 2026-12-11 · agentgateway

- **ACCEPTED:** the pull request titled with AC-787 (batch agw-model-list, unit U4a), which adds `provider: image` models served by a second upstream to `config.yaml.j2`.
- **DERIVED:** On agentgateway v1.5.0 the images routes (`/v1/images/generations`, `/edits`, `/variations`) are passthrough routes: the gateway picks the model by the body's `model` and applies the key's allow list, then sends the client's own path to the upstream after the base URL's path. A chat model is sent to `<baseUrl>/chat/completions`, so its base URL ends in `/v1`. The same `/v1` on an image server's base URL makes the request arrive at `/v1/v1/images/generations`, so that base URL must be the origin only; a trailing `/` arrives correctly. The passthrough also means a key allowed a vLLM model can send an images request naming it, which reaches vLLM at the doubled path (AC-1658). Seen on the pinned image against stand-in servers (batch evidence `u4a-q1-proof.txt`); pinned by `test_the_pinned_image_sends_image_models_only_to_the_image_server` and the `base-path` refusal in `platform/tests/test_agw_image_route.py`.
- **APPLIES TO:** Any agentgateway model whose upstream serves a non-chat OpenAI route (images, audio, embeddings) through `config.yaml.j2`, and the base URL declared for it in site-config.

### L-075 · 2026-12-11 · agentgateway

- **ACCEPTED:** the pull request titled with AC-1662 (batch agw-model-list, unit U4b), which adds the image model checks to the `Deploy agentgateway` verify and refuses an `allowed_models` name that `agw_models` does not declare.
- **DERIVED:** A verify probe that accepts the gateway's request-bucket 429 under `agw_verify_allow_unproven` proves nothing on that run. The run still passes, so the only record of the gap is the `verified` flag of the service-deploy result and the WARNING in the `Report` task of `platform/playbooks/deploy-agentgateway.yml`. Both list every such probe by its bucket fact, and a new probe that leaves itself out of both records an unproven run as verified. This unit's three image probes did, until the security review pass found it. Pinned for the image probes by `test_an_image_probe_accepted_unproven_is_not_recorded_as_verified` in `platform/tests/test_agw_image_route.py`; no check covers a probe added later.
- **APPLIES TO:** Any probe added to the verify of `platform/playbooks/deploy-agentgateway.yml` that accepts a 429 under `agw_verify_allow_unproven`.

### L-076 · 2026-12-11 · agentgateway

- **ACCEPTED:** the pull request titled with AC-1666 (batch agw-model-list, unit U8), which adds `agw_group_members` personal gateway keys and their refusals to `platform/playbooks/vars/secret-declarations/agentgateway.yml`.
- **DERIVED:** In a Jinja expression of an Ansible vars file, a Python list method on a list built with filters does not give the Python answer. On ansible-core 2.20.8 (the version `uv.lock` pins), `(_agw_member_identities | map(attribute='name') | list).count('bob')` returned 0 for a list that held `bob` twice, while `... | select('equalto', 'bob') | list | length` returned 2. A duplicate-name refusal written with `.count(nm) > 1` therefore passed silently; only its test caught it. Count, search and test list contents with Jinja filters (`select`, `selectattr`, `length`, `in`), never with a list method. Pinned for the member duplicate check by the `name-used-twice` case of `test_member_refusal_names_the_entry_and_the_offending_value` in `platform/tests/test_agw_group_members.py`; no check covers the rule in general.
- **APPLIES TO:** Jinja in `platform/playbooks/vars/` declarations and in playbook `vars:` and `set_fact` expressions that count or search a list.

### L-077 · 2026-12-12 · playbooks

- **ACCEPTED:** the pull request titled with AC-1671 (batch mac-win-runners, unit U09e), which lets `platform/playbooks/cleanup-proxmox-backup-archives.yml` run while nodes named in `proxmox_nodes_kept_off` are offline.
- **DERIVED:** An exception list that lets a safety refusal pass (a node kept off on purpose) also lets through every later check that trusted what the refusal guaranteed. In this cleanup, "every node online" stood for "the guest listing shows every guest". With a node off, three checks lost that ground: the `gone` source (a guest the listing does not show is gone), the enabled-job check of a declared pair, which takes the guests of `all` and pool jobs from the same listing, and storage reads through an offline node. Granting the exception therefore means walking every reader of the guarded data and turning off or tightening each one that infers from it: here `gone` is only counted (`gone_while_node_off`), and a declared pair whose guest the listing does not show is refused under an `all` or pool job not pinned to an online node. Pinned by `a_declared_pair_an_unpinned_all_job_may_back_up_unseen_is_refused_while_a_node_is_off`, `a_declared_pair_an_unpinned_pool_job_may_back_up_unseen_is_refused_while_a_node_is_off` and `a_kept_off_offline_node_lists_only_the_declared_pairs` in `platform/tests/suite/cleanup_backup_archives.rs`; no check covers the rule in general.
- **APPLIES TO:** Any playbook that adds an inventory exception to a "every node or host is healthy" refusal, such as `proxmox_nodes_kept_off`.

### L-078 · 2026-12-14 · observability

- **ACCEPTED:** #1337 (DGXSPARK-11).
- **DERIVED:** Preparation, startup and surveys must agree on the Compose files defining the running stack. Load the image TLS switch in each play and admit the public CA overlay in the verifier.
- **APPLIES TO:** Changes to Compose overlays in the o11y deployment and readback playbooks.

### L-079 · 2026-12-20 · agentgateway

- **ACCEPTED:** AC-1723 and AC-1725 check the Authentik inference registration and pilot account together before and after account verification.
- **DERIVED:** Separate reads can combine the application link from one registration state with the subject mode from another. Each lookup uses one database statement to check the application link, client identifier, UUID subject mode and account. The test verifies the statement count and the tables read.
- **DERIVED:** A check-mode pilot lookup must require an explicit reviewed controller commit and verify the clean controller checkout before querying the subject. Check mode has no newly placed target checkout to compare.
- **APPLIES TO:** Check-mode publication of an Authentik `user_uuid` subject for the agentgateway inference pilot.

### L-080 · 2026-12-23 · agentgateway

- **ACCEPTED:** AC-1727 records the protected gateway workflow launch contract and the check-mode failure in Semaphore task 39965.
- **DERIVED:** A declared `isolated_environment` does not provision or bind a live environment. The existing Dev catalog entries can be read by the seed task directly, so separate template publication is not required to provision them. Full-catalog publication is separate and can bind empty environments.
- **DERIVED:** Keep `openbao_addr` in inventory. Passing it with the OpenBao role and secret identifiers as environment extra vars triggers the personal SSO guard.
- **DERIVED:** Clean Deploy agentgateway authenticates to OpenBao before cleanup regardless of personal SSO state. It reads stored keys only when personal SSO is enabled. Use the ordinary Deploy agentgateway (Dev) workflow for check-mode verification.
- **APPLIES TO:** Agentgateway workflow publication, isolated environment provisioning and personal SSO preflight.

### L-081 · 2026-12-23 · agentgateway

- **ACCEPTED:** AC-1728, which adds per-user model discovery for the gateway's Codex-compatible clients.
- **DERIVED:** Client catalogs have distinct contracts: the OpenAI `data[]` list carries visible models, Codex `models[]` lists only Responses-capable models, and `chat_models[]` lists models that support chat. Derive each from the caller-filtered data and keep image and decision models outside both text catalogs. The isolated Codex CLI fixture confirmed that the catalog fields and refresh behavior were accepted; this is local fixture evidence, not a live client or service claim.
- **APPLIES TO:** Agentgateway model-discovery transformations and fixtures that expose model catalogs to clients with different endpoint capabilities.

### L-082 · 2026-12-24 · playbooks

- **ACCEPTED:** #1352 (AC-1738), proven on a throwaway Ubuntu 24.04 container with rootless podman 4.9.3 under systemd: a `restart: always` container with a published port and `keep-id` stayed stopped after one restart attempt, and a retry unit recovered it.
- **DERIVED:** Podman 4.9.3 does not restart a rootless `keep-id` container that publishes a port; it makes one attempt and leaves the container `stopped`. Check `podman inspect --format '{{.State.Status}}'`, where `stopped` means podman never finished handling the exit, because `podman ps --filter status=stopped` also matches `exited`. `running` in `podman inspect` does not prove the port is served. A unit that starts a container must run `podman start` in its own scope (`systemd-run --user --scope`), or systemd stops conmon and rootlessport when the unit's `ExecStart` returns. A start that fails, for example because a published port is not free yet at boot, leaves the container `created`, and what requires it too; podman's boot unit does not try again. `StoppedByUser` in `podman inspect` is the flag podman's own restart policy reads, so a retry unit reads it instead of guessing from the state (a reboot clears it, and podman's boot unit then starts that container too), and a zero `StartedAt` marks a container that never ran. `podman start` also starts what a container requires, at any depth, until it meets one that is running, while `podman inspect` lists only the direct requirements. So a retry unit must follow the chain the same way and skip a container that reaches one a person stopped, or it restarts a database stopped for maintenance.
- **APPLIES TO:** Rootless podman container persistence in `platform/playbooks/tasks/enable-linger.yml`, the retry unit under `platform/playbooks/files/` and the compose stacks that combine `restart: always` with `keep-id`. The retry timer is interim: it goes when each service gets its own Quadlet or systemd unit (`plan/architecture/01-automation-model.md`, section 7, item 6).

### L-083 · 2026-12-24 · agentgateway

- **ACCEPTED:** #1352 (AC-1738), which makes the probe name mapping survive a reboot.
- **DERIVED:** Proxmox sets `manage_etc_hosts: true` on every VM, so cloud-init re-renders `/etc/hosts` from `/etc/cloud/templates/hosts.debian.tmpl` at each boot. A line written only to `/etc/hosts` lasts until the next reboot. Write the same line to the template too, when it exists. A container run with cloud-init 26.2 confirmed both halves: the task's template line survived `cloud-init single --name update_etc_hosts --frequency always`, and a marker placed only in `/etc/hosts` with a clean template was removed by the same run.
- **APPLIES TO:** `tasks/agw-probe-resolution.yml` and any task that writes `/etc/hosts` on a cloud-init VM.

### L-084 · 2026-12-25 · playbooks

- **ACCEPTED:** the pull request titled with AC-1747, proven on podman 4.9.3 under systemd, rootless and rootful: with one container that could not start, the boot unit ended `failed` and the monitor of the container that did start was gone; with `SuccessExitStatus=125` the unit stayed active, the monitor lived and `podman exec` worked.
- **DERIVED:** A container started by `podman start` inside a systemd service keeps its monitor (conmon) and, rootless, its port forwarder in that service's own control group. `podman start` ends with 125 when any container fails to start, systemd then calls the oneshot unit failed and kills everything left in the group, so one bad container breaks the healthy ones: they still show as running, but nothing watches them, and a rootless published port is dead. Set `SuccessExitStatus=125` on every unit that keeps more than one container in its own control group (the retry service does not: it starts each one in a scope of its own). Every start failure tried on podman 4.9.3 ended with 125: a port already taken, a missing mount source, a missing or non-executable program, a container that does not exist. Podman failing as a whole ended with 125 too (tried: an unusable storage path, a storage driver that does not match). The unit then stays active in both cases. On rootless podman the retry timer starts it again, unless it never ran before. On rootful podman nothing does, and only `Verify Service Health` can show it, when the health URL depends on that container: `Verify Service Persistence` judges boot settings and does not flag a stopped `restart: always` container.
- **APPLIES TO:** podman's own `podman-restart.service` (user and system, through the drop-in `platform/playbooks/files/podman-restart-drop-in.conf`) and the `agent-cloud-boot-<service>.service` that `ensure-service-persistence.yml` writes.

### L-085 · 2026-12-25 · proxmox

- **ACCEPTED:** #1355 (AC-858, AC-1736), which reports failed backups every day and starts Ceph disk services that are down.
- **DERIVED:** The kernel's CephFS client makes every write synchronous while any one Ceph disk is over the near-full mark, 85% by default (`IOCB_DSYNC` in Linux `fs/ceph/file.c`), far below the 95% at which Ceph refuses writes. On 2026-12-25 one disk at 85.3% took the nightly backups from about 80 MiB/s to between 1 and 4. A slow backup holds more than itself: the next job on the same node waits for the node's lock, and the machine being copied writes slowly too, here the orchestrator, whose scheduled runs then collided. Plan the space so that no disk passes 85% with the largest one missing, not so that the total fits. Ceph's health names a dead disk only until Ceph marks it out, so a check must read every disk itself.
- **APPLIES TO:** backup storage on CephFS, the retention and the number of guests in the Proxmox backup jobs, and playbooks that read `nodes/<node>/ceph/osd`.

### L-086 · 2026-12-27 · proxmox

- **ACCEPTED:** the pull request titled with AC-1735 that adds `Converge Proxmox Storage Shared Mark (Dev)`, found while planning to move two service VMs to other nodes.
- **DERIVED:** Proxmox decides which disks to copy during a move from the storage's `shared` mark, never from where the files are. The built-in directory storage was marked shared on this cluster, so the move's own pre-check answered with an empty `local_disks` for two guests whose disks exist on one node only. That answer is not an error: Proxmox would have moved the settings and left the disk. Before moving a guest, compare the disks in its config with `local_disks`, and treat a disk that is missing there as a refusal. Proxmox checks nothing when the mark is set or removed, so a play that changes it checks each guest's volume on the guest's own node first.
- **APPLIES TO:** `migrate-vm.yml`, `provision-vm.yml` where it moves a clone, and any storage declared in the Proxmox cluster configuration.

### L-087 · 2026-12-27 · netbox

- **ACCEPTED:** the pull request titled with AC-1733 that names the tenant in every reference of the Proxmox discovery.
- **DERIVED:** Diode has no "just a reference": every object an entity names is matched and written like the entity itself. NetBox identifies a device by name, site and tenant and a virtual machine by name, cluster and tenant, and Diode's matcher (NetBox plugin 1.18.0) reads an absent tenant as "has no tenant". A reference that leaves the tenant out therefore never finds a record that has one: Diode creates a second, empty virtual machine beside the real one, and refuses each interface and address of a device, because the device it would have to create has no role. Name every identifying field in a reference and nothing else, since any further field is written over the real record. The discovery log shows none of this, because it counts what was sent: read the failed rows of Diode's `ingestion_logs` table.
- **APPLIES TO:** the discovery workers under `platform/services/netbox/deployment/workers/`, and any new code that sends entities to Diode.

### L-088 · 2026-12-28 · proxmox

- **ACCEPTED:** the pull request titled with AC-1825 that lets `Converge Proxmox VM Boot (Dev)` empty a CD drive on shared storage.
- **DERIVED:** Proxmox checks every volume a guest names when it starts it, and an attached ISO counts. It tries each start-at-boot guest once per node boot, and the node's start task ends as OK whatever happened to the guests. After a full power cut the cluster's own Ceph serves files only one to two minutes after the nodes have their votes, so a guest that names anything there loses the race, and a longer `startall-onboot-delay` does not help: the delay is used up while the node still waits for the votes. A reboot of one node cannot show this, because the other nodes keep Ceph up. To learn which guests failed, compare the running guests with the declared ones, never the task status. In a guest's config a cloud-init drive also carries `media=cdrom`, so tell the two apart by the volume name before emptying a drive.
- **APPLIES TO:** guests with `onboot` set, `platform/playbooks/files/vm_boot.py`, and any playbook that attaches or removes a drive.

### L-089 · 2026-12-28 · playbooks

- **ACCEPTED:** the pull request titled with AC-1828 that adds the boot watcher and the removal of retired Proxmox nodes. Adds to L-031 and L-036.
- **DERIVED:** The first reach of L-036 (`ping` with `ignore_unreachable: true`, then a refusal) does not work in a play that sets `any_errors_fatal: true`: the linear strategy of ansible-core 2.20.8 fails the host at the ping although the task ignores it, so the refusal after it never runs and the reader sees no reason. `always:` still runs and the run still ends red, which hides the gap. Leave the keyword out of a play that runs on one host, where it decides nothing; in a play with more, set `any_errors_fatal: false` on that one task. And in a task with `delegate_to`, a plain `ansible_host` is the address of the host it is delegated to, so a file written on the runner for a node (a `known_hosts` line, for one) names the runner; write `hostvars[inventory_hostname].ansible_host`. A test whose node uses the `local` connection shows neither: put a fake `ssh` first on `PATH` and read its arguments (`first_contact` in `platform/tests/suite/proxmox_node_trust_bootstrap_playbook.rs`).
- **APPLIES TO:** plays under `platform/playbooks/` with `any_errors_fatal: true` that handle an unreachable host themselves, and tasks delegated to `localhost` that use a connection variable of the play's host.

### L-090 · 2026-12-28 · cloudflare

- **ACCEPTED:** the pull request titled with AC-1828, which also corrects the health check of #1366 (AC-1829).
- **DERIVED:** A plan for a resource that does not exist yet shows only what the code asks for. It cannot show a value the API fills in by itself: the provider reads it back at the next refresh, and when the attribute is optional but not marked computed, every later plan wants to clear it. The health check of #1366 passed `tofu validate` and a plan with the real provider, and still left one pending change after its first production apply. The run names only the resource; a stand-in API that fills in `check_regions` gives the same pending change with provider 5.21.1. To see this before production, run the real provider against a small stand-in API that adds such a value: point `CLOUDFLARE_BASE_URL` at it, apply, then plan again with `-detailed-exitcode`. Leave a value the API may choose to it with `ignore_changes`, limited to that one attribute, and check that a real change is still planned.
- **APPLIES TO:** new resources under `platform/infra/cloudflare/`, and any other OpenTofu root whose apply must end with no pending change.

### L-091 · 2027-01-01 · tooling

- **ACCEPTED:** the pull request titled with AC-1843 that keeps each set of agent rules in `AGENTS.md` and imports it from `CLAUDE.md`.
- **DERIVED:** Claude Code 2.1.358 loads the rules of a subdirectory when it reads a file there, but only through a `CLAUDE.md`: in a repository whose root has a `CLAUDE.md`, a nested `AGENTS.md` with none beside it was not loaded in any of 3 runs, and with the one line `@AGENTS.md` beside it, it was loaded in all 3. To test what a session loaded, read the `nested_memory` entries of its transcript, not its answer. One question here was answerable from the file the session had just read, and one session opened the same file in another checkout, so both answers said the opposite of what the layout does.
- **APPLIES TO:** new directories with agent rules, and any test of what an agent session has loaded.
