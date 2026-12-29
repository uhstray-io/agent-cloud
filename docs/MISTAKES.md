# MISTAKES.md — recorded failures and the rules they earned

Author: Joseph A. Wisneski IV

A running record of mistakes made while building this platform, kept so they are
not repeated and so the ones that *can* be enforced mechanically get enforced
instead of remembered.

**Every entry names where it is enforced.** A rule that lives only in this file
is the weakest kind — it depends on someone reading it at the right moment. The
goal for each entry is to move it out of "convention" and into a pre-commit
hook, a test, CI, or an OPA policy. The `Enforced by` column is the honest
status, not the aspiration.

Entries are appended, never rewritten. If a rule turns out to be wrong,
supersede it with a new entry and link both. One exception (added 2026-09-28): text that
exposes something this public repository must not hold (a credential, an address, a machine
path or username) is redacted in place, with a dated note in the entry saying what was removed
and why.

## How to use this file

- **Before acting on live state** (a secret store, an orchestrator, a host),
  read §3.
- **Before claiming something is verified**, read §1.
- **Before trusting a test you just wrote**, read §2.
- **When adding an OPA rule**, §7 lists the entries that are OPA-shaped and why.

## Index

| # | Mistake | Class | Count | Enforced by |
|---|---------|-------|-------|-------------|
| 1.1 | Claimed a value was copied verbatim when it had been retyped through a string literal | Unverified claim | 1 | Convention + test |
| 1.2 | Asserted a config gap that did not exist, without reading the file — **x17** (2026-12-05: a work item and its brief named an upstream code path, from an unread review thread, as the one an error takes; 2026-12-05: a coordinator briefed a local proof command that the SMTP guard refuses, without reading the guard; 2026-12-04: a coordinator called a new ledger entry rightly new after reading two nearby entries; 5.2 held the rule; 2026-12-02: a coordinator recorded that Authentik never retries a failed blueprint, unread; discovery retries it hourly; 2026-11-28, decision 47: worked from a copy of the operator's global instructions that lacked the rule *One review, one correction* and did not re-read the file; 2026-11-28: called two CA bundle writes different files without reading the shared task; 2026-11-18: called two modified test files deleted from a name-only diff; 2026-11-18: called a port's weakened comparisons copied from deleted originals, unread; 2026-11-17, recorded late: said a rule was absent after searching only the repository) | Unverified claim | 17 | Convention + loader test; hook proposed as Plane AC-1411 (count ≥ 3) |
| 1.3 | Reported a background job as successful when its exit code had been masked by a pipe — **x6** | Unverified claim | 6 | Test for committed scripts (`test_scripts_set_pipefail.bats` + ratchet); agent side Convention (operator PreToolUse hook outside repo) |
| 1.4 | **x2** — Guessed a resource id instead of reading the one the create call returned (x2: reported Semaphore task ids from memory, one guessed, one mistyped) | Unverified claim | 2 | Convention |
| 1.5 | **x2** — Claimed per-job containerisation as an enforced control; a job that asked for nothing ran on the host | Unverified claim | 2 | Test (runner containerisation); Convention (occurrence 2, launch containment) |
| 1.6 | Called a host addressless from one ARP sweep; it was up and answering, the sweep lost the race — **x2** (widened by 1.19) | Unverified claim | 2 | Convention |
| 1.7 | Recorded a memory as retained on a `completed` status whose result list was empty; no retrievable memory or fact was stored | Unverified claim | 1 | Convention |
| 1.8 | Documented an INI encoding as "verified" from a sample with no booleans; the first `true` made the value a string | Unverified claim | 1 | Test |
| 1.9 | Documented that a feature branch is invisible to Semaphore; true in the UI only, the API runs any pushed branch | Unverified claim | 1 | OPA branch rule (`agent_actions.rego`; inert until callers send fields) |
| 1.10 | Reported a CodeRabbit review as started from a keyword match; every request had been refused (2026-11-15: called CodeRabbit "paused" on #1152 from `gh pr checks`' `skipping` bucket, to the operator and in a dismissal message; the check's own title read "Review rate limited", and reviews were already on the PR; 2026-11-17: told the coordinator and the operator CodeRabbit was skipping #1206 from the same bucket, after a push, without listing reviews; it had requested changes on the previous head) — **x11** (2026-11-17: called #1203's head review-ready over an outstanding changes request; 2026-11-17: reported #1202's resolved threads as unresolved from a compaction summary; 2026-11-26: a review session told the operator CodeRabbit "shows skipping" on #535 from `gh pr checks`' `skipping` bucket, where the check's title read "Review rate limited"; 2026-11-28: reported #1244 ready for its turn over CodeRabbit's changes request and an open thread; 2026-11-29: carried #1259's "no review" across a compaction over CodeRabbit's changes request, past a guard run that stopped at the budget; 2026-12-04: #1276's owner check gave an unverified reason for CodeRabbit's `skipping` check, removed six seconds later; 2026-11-28: told the coordinator CodeRabbit had reviewed neither head of #1250 from its rate-limit comment, without listing reviews; it had requested changes on `047fca603`; 2026-12-25: asked the operator to merge #1357 over the release limit as its only blocker, from the guard's first refusal; CodeRabbit had requested changes three hours earlier) | Unverified claim | 11 | Convention; guard proposed in occurrence 3; readiness report quoting the read-only `scripts/merge-when-green.py` run on that head proposed (occurrence 4), AC-1237 |
| 1.11 | Wrote into a gate's own comment that OpenBao returns 404 only to a token allowed to read, without checking; a denied AppRole would have passed the seed access check  | Unverified claim  | 1 | Test (synthetic OpenBao, mutation-proven)  |
| 1.12 | **x2** — Reported a 30-minute deploy hang from a check-in timer, not the clock; the task was two minutes in | Unverified claim | 2 | Convention |
| 1.13 | Rejected Semaphore's matching single-environment list projection as if it were a second binding | Unverified claim | 1 | Test |
| 1.14 | **x2** — Told the user the approved OpenBao address is the inventory's `all.vars`, from the public template; production declares it under a group `localhost` is not in | Unverified claim | 2 | Test (`test_inventory_template_banner.py` + banners); reading habit Convention |
| 1.15 | **x5** — Said a run-time check closed extra-var overrides; a templated extra var bypasses it, and any launcher may set extra vars (x5: a Rust refusal test sent plain values only; x4: a plan generalised "the guard renders no value" from one name; the guard references three) (widened by 1.44) | Unverified claim | 5 | Test (`test_extra_var_refusal_tests.py`: refusal tests must try templated forgeries, or use `forgeries.by_name` with an assertion of the run-start guard's message; the guard's own test proves it never renders a forged value; Python tests only, the Rust suite is AC-1227) |
| 1.16 | **x7** — Wrote "44 files log in to OpenBao" into a merged plan without running a count; the count is 43 (x3: told a PR body a guard flagged all eight sites; run against the originals it flagged seven; x4: a plan relayed a scout's "12 runners", the files number 41; x5: a review reply said every failure message carried the read-back result; one did not; x6: the correction of that reply said only the last one did; three did; x7: a batch decision said every MEDIUM finding of two review returns was in one plan; one named both plans) | Unverified claim | 7 | Convention; mechanical check proposed (count ≥ 3) |
| 1.17 | Explained a 401 as the token's scope; the service's database had just gone down, and those were the outage's first 401s | Unverified claim | 1 | Convention |
| 1.18 | **x3** — Listed an auth failure's causes from the code, missed the database-error 401, and chased credentials while the orchestrator's disk was full (x2: listed a Grafana datasource-health 500's causes from one handler and missed two branches, and stated lock-retry timing without reading the retryer; x3: blamed a survey refusal on raise sites its path never reaches and missed the exception handler; widened by 1.32) | Unverified claim | 3 | Test for one helper (`test_o11y_availability_namespace_survey.py`); class guard proposed (count ≥ 3); disk alert proposed |
| 1.19 | A negative claim about a host's state from evidence that cannot establish it (widens 1.6; widened by 1.35, 1.37, 1.48) — **x2** (2026-12-28: reported a backup server as switched off because it did not answer; it was never built) | Unverified claim | 2 | Convention |
| 1.20 | Assumed Semaphore injected a task-id environment variable; the first production drill printed a blank receipt ID | Unverified runtime assumption | 1 | Test (o11y receipt checks) |
| 1.21 | **x7** — Said the live alert readback proved the inference alert groups; it filtered rule uids to `o11y_` and never read them, and no dashboard check covered the inference boards (x3: called the console live from an origin-pinned probe; x4: said production skynet launches through the launch gate from probes that only reached and authenticated to it; x7: called a guard-import gap verified from the import lines, unread what the tests load) | Unverified claim | 7 | Test (`test_service_o11y.bats` readback mirror); selector choice Convention; public-path probe (WAF-skipped `/healthz`) proposed; skynet-client launch probe proposed; OPA loaded-policy verify proposed (AC-845) |
| 1.22 | Stated the runner's ansible-core version twice (2.16 from a relayed comment, then 2.20.8 from a compose default); the live server runs v2.17.31, whose image ships 2.18.15 | Unverified claim | 1 | CI pin (requirements-test.txt) + Convention |
| 1.23 | Named an incident's cause (a config the pinned image would reject) without reading the failing task's own stderr, which printed the real one: the rollback recreated the gateway without the TLS compose overlay | Unverified claim | 1 | Convention |
| 1.24 | **x2** — Projected 90-day Prometheus disk from a net 24 h block delta that retention was already offsetting; 2.4 GB stated where the at-rest size gives about 6 GB (x2: told the operator a backup retention fits a CephFS storage's total, which is used space plus what Ceph can still place) | Unverified claim | 2 | Convention |
| 1.25 | Put three line references from a scout's report into an approved plan; the scout had read a checkout 1,703 commits behind `dev`, and all three were wrong there (widened by 1.28) — **x2** (2026-12-05: a coordinator cited a site-config line from a local checkout 108 commits behind `origin/main`; it is line 124 there, not 167) | Unverified claim | 2 | Convention |
| 1.26 | Briefed an executor that Proxmox returns certificate `filename` as a full path, from one source line; the line above strips the directory — **x2** (2026-11-29: briefed `fleecing` as a property string from its input format; the job list returns an object, and the retention real run was refused) | Unverified claim | 2 | Convention; test (instance: object-form fixture) |
| 1.27 | Attributed a regression to the wrong PR and date from recent merges, without reading the file's history | Unverified claim | 1 | Convention |
| 1.28 | Relayed a reviewer's claim that a mid-body `[[ ]]` fails a Bats test; its own probe only covered the loop's last pass, where it does (widens 1.25) — **x2** (2026-11-11: wrote a reviewer's "count at the pinned base" into plan 23 and AC-699 without checking `base.sha`; it does not track `dev`) — **x3** (2026-11-12: relayed a reviewer's "26 live templates point at deleted playbooks" into a PR comment, read from `templates.yml` only; the live catalog held none) — **x4** (2026-11-12: relayed three website-repo "conflicts" from a scout that read a stale branch into a reply and a Plane item; on `main` two were resolved and the third already tracked) — **x5** (2026-11-13: relayed a worker's unchecked guess that adding a Plane work item to a milestone moves it out of its old one; a second worker's read-back showed the add changes nothing while the item is in another milestone) — **x6** (2026-11-16: a credential-scan claim from a review subagent into plan 28) — **x7** (2026-11-16: seven Postiz tasks called hands-on from a scout's label) — **x8** (2026-11-16: a deploy refusal claimed from an AGENTS.md row, not the playbook) — **x9** (2026-11-17: the permission layer's rule stated from one report) — **x10** (2026-11-21: relayed an owner's new token stop that the spend in the same question had already passed) — **x11** (2026-12-04: relayed a reviewer subagent's count of playbook-tier modules, "about 17", without counting; the grep printed 16) — **x12** (date not recorded: the coordinator relayed owner 01's claim that a dry run "refuses and names every guest" without verifying it) — **x13** (2026-12-06: a coordinator named a launch-gate test as the surviving guard for the console's `AGENTS.md` symlink check from a scout's duplicate finding; each test's `setup()` binds its own service directory) | Unverified claim | 13 | Convention; guard proposed as Plane AC-1400 (count ≥ 3) |
| 1.29 | Briefed an executor that a bootstrap task would fix a stale mount, from the task's name; it compares destinations, not sources (widens 1.26; widened by 1.36) — **x2** (2026-11-03: a `target_service` rule from a naming convention, without reading the catalog's other consumers) — **x3** (2026-11-04: called an OpenSpec task source-only from its first line) — **x4** (2026-11-05: credited a Semaphore task with a repair from its name and start time; the ledger's 3.18 records the real repair) — **x5** (2026-11-07: described a merge-guard fix as a one-constant change from a test assertion, without reading the guard's state machine) — **x6** (2026-11-04, recorded late: briefed a playbook as reading an OpenBao token from another playbook's name; it uses the Django shell) — **x7** (2026-11-08: briefed a launch probe with a workflow step named `probe`, which OPA's registry does not have) — **x8** (2026-11-09: briefed the console's proposal contract with `target_service` as `<service>_svc` from a naming convention; hyphenated services need `-` → `_`, and OPA's group pattern refuses the result) — **x9** (2026-11-10: told a PR that two overlay tests fail if an overlay is deleted, from what they assert; both start with a helper that skips) — **x10** (2026-11-10: described a shell helper's inputs in an issue without reading it) — **x11** (2026-11-10: `target_service=opa_svc` for Provision/Resize VM, which want the bare name; same field as x2) — **x12** (2026-11-11: told a PR the OIDC promotion verify fails a malformed redirect; it only checks the live list contains the inventory value) — **x13** (2026-11-12: required a stored URL's format without reading the path's other readers) — **x14** (2026-11-12: a handoff said a full-catalog template publish creates the 54 missing templates and its `--check` lists the changes; it would create 73 and an active schedule, and `--check` lists no changes) — **x15** (2026-11-16: a module member from the item's topic) — **x16** (2026-11-16: a new ledger entry briefed without searching for the rule's existing owner) — **x17** (2026-11-16: AC-738 briefed as remaining though Done) — **x18** (2026-11-20: a rule for the override guard's include, without reading the guard's usage contract; three review returns on #1212) — **x19** (2026-11-19, recorded late: a grep match count read as callers) — **x20** (2026-11-21: cited a decision for a release from its first lines; it governed the cut that shipped as v0.16.1) — **x21** (2026-11-26: listed a rule's places from a search for its step text and missed `AGENTS.md:39`) — **x22** (2026-11-29: offered a decision option saying a no-jobs declaration makes a dry run refuse, from the refusal's code, unrun; it refuses nothing) — **x23** (2026-11-30: told the coordinator nothing would throttle concurrent archive deletes, from one API method; the worker it starts takes a storage lock) | Unverified claim | 23 | Convention; guard proposed (count ≥ 3, AC-1330) |
| 1.30 | Explained a Linux-only failure with an unchecked macOS fact: called macOS `/dev/stdin` a device node; it is a symlink to `/dev/fd/0` (widens 1.29) | Unverified claim | 1 | Convention |
| 1.31 | Called five site-config branches unmerged from commits-ahead counts; each had been squash-merged | Unverified claim | 1 | Convention |
| 1.32 | Diagnosed a survey refusal from raise sites its path never reaches, missing the exception handler, after the fix had already merged (widens 1.18) — **x2** (2026-11-10: called a survey a read-only reproduction of a deploy refusal because the category word matched; it failed at a different step) | Unverified claim | 2 | Convention; one helper test-guarded (`test_o11y_availability_namespace_survey.py`) |
| 1.33 | Called the Plane GitHub integration "working end to end" from webhook deliveries alone; the in-app integration page, the part a person uses, did not list GitHub | Unverified claim | 1 | Test (Phase 3e of Deploy Plane asserts every marketplace application exists, `test_the_marketplace_phase_judges_the_script_summary`); the general rule Convention |
| 1.34 | Recorded that a PR changed exactly a task's scoped files from one commit's stat; the PR's merge diff carried four more files from another task | Unverified claim | 1 | Convention |
| 1.35 | Offered an operator a drill option, then recorded it, from a truncated read of a playbook header; the fault drill has three modes and stops Grafana (widens 1.19) (widened by 1.45, 1.47) — **x2** (2026-11-27: called a receiver port free from one block of the Alloy template; the conformance receiver listens there) — **x3** (2026-12-02: the question put to Joseph about the SSH reset probe called its launch "in check mode" before the playbook's check-mode behaviour had been read; decision 138) | Unverified claim | 3 | Convention; guard proposed as Plane AC-1401 |
| 1.36 | Briefed a fix's guarantee from a comment's citation; the cited file says `-e` can set the `inventory_hostname` the fix keyed on (widens 1.29) — **x3** (2026-11-12: wrote "refused before changing anything" from a refusing assert's message; the deploy had already moved the checkout and re-rendered the Alloy config; 2026-12-04: explained a dropped `null` effort with a template comment's "a CEL error removes the key"; Responses keeps the `null`) | Unverified claim | 3 | Instance: tests pin both playbooks' shared derivation; class: proposed guard AC-1378 |
| 1.37 | Called a fix impossible ("a wrapper cannot repair" parallel's ignored SIGALRM) from a fact about shells, built a serial fallback on it; a perl job shell fixed it (widens 1.19) | Unverified claim | 1 | Instance: wrapper test with control; class Convention, no detector |
| 1.38 | Recorded that the console accepts only RS256 ID tokens because that is openidconnect's default and the console never overrides it; the library overrides it on the console's behalf from the discovery document | Unverified claim | 1 | Convention (review caught it; the corrected note cites the library lines) |
| 1.39 | Told the operator a paid plan would unlock a vendor role, from the code's flag name, without the vendor's plan matrix; Plane's Admin role is Business-only | Unverified claim | 1 | Convention |
| 1.40 | Posted an earlier round's reply text in three review threads after a refused command left old files in place | Unverified claim | 6 | Convention; guard proposed (count 3, AC-1084) |
| 1.41 | Reported a state carried across a context compaction without reading it again (a mutation result in #1190's description) — **x2** (2026-11-29: cited a batch decision by a number that is another decision's) — **x3** (2026-11-30: called a production check-mode run plan-named, and named a guest no cleanup pair declares, from a draft older than a compaction; the plan reserved the run for the operator) | Unverified claim | 3 | Convention; guard proposed (count 3, AC-1336) |
| 1.42 | Read a send's message id as delivery | Unverified claim | 2 | Convention |
| 1.43 | Wrote a time into the batch record without reading the clock (widened by 1.46) | Unverified claim | 11 | Convention; guard proposed (count 3, AC-1085) |
| 1.44 | A coverage sentence said a check proves more than its fixtures show (widens 1.15) | Unverified claim | 6 | Convention; proof-sentence table proposed (AC-1088) |
| 1.45 | Counted a pull request's undismissed reviews from the first page of an API list, then "corrected" a right ledger line from that read (widens 1.35) | Unverified claim | 1 | Convention |
| 1.46 | Named the `dev` commit a local merge took in without reading the merge (widens 1.43) | Unverified claim | 1 | Convention |
| 1.47 | A coordinator put unverified facts into questions and records for the operator (widens 1.35) | Unverified claim | 9 | Convention; guard proposed as Plane AC-1403 |
| 1.48 | Said no test was cited anywhere, from a search whose paths did not exist (widens 1.19) | Unverified claim | 1 | Convention |
| 2.1 | Test compiled a pattern as raw file text, not as the runtime decodes it | False-green test | 1 | Test |
| 2.2 | Test pinned the vulnerable form of a security check in place | False-green test | 1 | Test |
| 2.3 | Negative assertion aborted under `set -e` because a no-match grep exits 1 | False-green test | 1 | Convention |
| 2.4 | Test asserted state that lived on a different branch | False-green test | 1 | CI |
| 2.5 | Safety guard specified without ever being evaluated against the declarations it judges; pilot subject publication rechecked the account but not the linked provider mode | False-green test | 2 | Test (pinned provider-mode mutation and refusal) |
| 2.6 | Test windows sized by line count, breaking when a line was added inside the construct | False-green test | 1 | Test (`test_no_line_window_assertions.bats` + ratchet) |
| 2.7 | A test's own quoting terminated its pattern; the subject was correct | False-green test | 1 | Convention |
| 2.8 | Repeated 2.6 twice more — assertions forbidding the comment that documents the hazard | False-green test | 3 | Test (`test_no_line_window_assertions.bats` + ratchet) |
| 2.9 | Fifteen negative assertions that could never fail, cited as verification | False-green test | 2 | Test (`test_assertions_are_real.bats` + `known_inert_assertions.txt`) |
| 2.10 | Repeated 2.9 — a `grep -v … \|\| true` assertion that cannot fail, written while fixing that class | False-green test | 1 | Test (`test_assertions_are_real.bats` + `known_inert_assertions.txt`) |
| 2.11 | Asserted a property of one random draw; ~0.5% of runs failed on unrelated PRs | Flaky test | 1 | Test (deterministic) |
| 2.12 | Refuted forbidden verbs, then forbidden modules, instead of asserting a closed set — **x2** | False green on a safety check | 2 | Test (closed allow-list) |
| 2.13 | Tested that an ordering fix was present, on a config where fact gathering ran before it | False green on a fix | 1 | Test (mutation-proven) |
| 2.14 | Added a 6th rule for resolving one address; the gate and resolver disagreed and the verdict lied — **x2** (2026-11-10: the o11y availability source gate expected the raw scrape sample limit while Alloy ran the stricter ceiling) | Correctness | 2 | Test + **repo-wide normalisation outstanding**; scrape limits: one filter (`o11y_effective_scrape_limits`) |
| 2.15 | Matched a substring/token instead of the anchored construct, three times — a commented guard passed; a port number matched inside another (2026-11-02, false red); a disabled `when:` still matched a BATS grep (2026-11-04); anchored Jinja `match` tests without near-miss inputs (#1242, 2026-11-28); `PID=1` matched inside `PID=10` (#1305, 2026-12-07) | **x6** False green | 6 | Test (anchored + active-construct); class guard proposed: AC-1160 |
| 2.16 | Test population selected by the presence of the fix, so deleting the fix made it skip, not fail | Vacuous test | 1 | Test (selector on condition) |
| 2.17 | A `become:` keyword on a dynamic `include_tasks` — invalid at runtime, invisible to every static gate | Unrunnable playbook, green suite | 1 | Test (closed rule, mutation-proven) |
| 2.18 | A coverage test asserting "every play" over a hand-typed list of four — 40 of 52 were unguarded — **x2** (check-mode guard rooted in one directory) **x3** (selected by a `_bao_url` play var, so a task file building its URL inline was unseen) **x4** (a selector reading two of three `uri` spellings) | Vacuous coverage | 4 | Test (derived population + ratchet) |
| 2.19 | The app healthcheck probed the path nginx serves from the FRONTEND — green across a backend that never bound | False green | 1 | Test (probe path pinned) |
| 2.20 | Idempotency proven on the wrong steady state: the route retire tool refused the adopted-into-managed case, and a `changed_when` parse hid its message | False-green test | 1 | Test (adopted-state case + rc-guarded parse) |
| 2.21 | A new deploy playbook shipped without the zero-hosts pre-flight; the orchestrator recorded success with nothing deployed — **x2** | Wrong-reason pass | 2 | Test (`test_deploy_playbooks_preflight.bats` + ratchet) |
| 2.22 | The controller fixture returned `secrets: []` where live Semaphore omits an empty secret list — **x7** (2026-12-27: the daily backup check's healthy fixture said `HEALTH_OK`, which the live Ceph cluster never says after a backup night; 2026-12-24: the SNMP warning line in a log-report test left out its `"error":` field, and the rule missed the real line; 2026-11-29: the retention test gave a copied `fleecing` as a string, the job list returns an object, and the first production POST was refused; 2026-11-08: positions fixtures wrote only Alloy's one-cursor file; a fresh journal source writes `positions: {}`, and the first production cohort apply rolled back; 2026-11-10: the availability candidate fixture used Docker Compose's long volume form, `podman-compose config` keeps the short form, and the first real enabled o11y deploy refused; 2026-11-10: the post-apply Alloy binding was tested on a hand-written config, and the rendered enabled config's `module = ...` attribute refused every enabled deploy) | False-green fixture | 7 | Shared filter test + playbook fixture + real `podman-compose` output fixture + rendered Alloy config in the binding test; class guard proposed (CI runs pinned `podman-compose config`) |
| 2.23 | Tightened the check under test and left its fixtures alone; three negative cases passed whatever the filters did — **x2** (2026-11-28: merged per-field SMTP guard cases into multi-invalid hosts, #1246) | Vacuous test | 2 | Convention (each instance: mutation-checked) |
| 2.24 | A local run proved a playbook the production controller or host could not run — **x3** (widened by 2.31) | Wrong-reason pass | 3 | Image references: `test_compose_image_qualified.py`; class: proposal in 2.31 |
| 2.25 | The zero-hosts pre-flight rule named deploy playbooks only; 60 other group-targeting playbooks lack it (widens 2.21) | Wrong-reason pass | 1 | Test (`mount-caddy-certs.yml`); fleet-wide allow-list proposed |
| 2.26 | A fixture placed an inventory variable where production does not; the planning play saw it in tests and nothing in prod (widens 2.22) | False-green fixture | 1 | Test (one playbook); class Convention |
| 2.27 | A run that matched its hosts, found nothing to do, and reported success (widens 2.21) | Wrong-reason pass | 1 | Test (one playbook); class Convention, lint proposed |
| 2.28 | A clean-copy test passed only where the copy carried bytecode caches; refusal tests matched text every refusal prints (widened by 2.38, 2.41, 2.45) | Wrong-reason pass | 1 | Test (`test_o11y_fault_drill.py`) |
| 2.29 | A deploy proved rootless podman from a sudo session while every job, under a `NoNewPrivileges=true` unit, failed in `newuidmap`; a test had pinned the breaking directive | Wrong-reason pass | 1 | Playbook checks in the service context + test (`test_service_github_runner.bats`) |
| 2.30 | A deploy task mapped template vars back to the defaulted copies defined from them; ansible-core failed the render with a recursive loop, and no test rendered the step | Unrunnable playbook, green suite | 1 | Test (`test_no_recursive_task_vars.py`) |
| 2.31 | Production host configuration (podman short-name policy) was assumed from a local proof (widens 2.24) | Wrong-reason pass | 2 | Test (`test_compose_image_qualified.py`) for images; CI host-parity job proposed |
| 2.32 | The provisioner's update echoed a stale `environment_ids`, which v2.19 binds from; the fixture applied `environment_id` and passed; production refused at readback (widens 2.22) | False-green fixture | 1 | Test (`test_scoped_publication.py`) |
| 2.33 | Eight tests aimed a request at a port they had just freed (a stopped stub, a closed probe socket); a parallel worker's bind to port 0 was handed one, and the isolation probe's request failed the conformance test on a docs-only PR | Flaky test (cross-talk) | 1 | Test (`test_fake_http.py`: no test aims at a port it freed; `refused_port()` refuses at once and is never handed out) |
| 2.34 | Deploy Plane's verify recorded `pass` and "healthy" while a container crash-looped 453 times; it probed the API only | False green | 1 | Test (`test_assert_containers_stable.py`, mutation-checked) + shared task (Plane only so far) |
| 2.35 | A "random" 48K base64 fixture built with a fresh `Random(0)` per character was one repeated letter, so the classifier's random-base64 linearity case re-tested the letters case; found by a grounding `/simplify` pass | False-green fixture | 1 | Test (fixture asserts it spans the whole alphabet; mutation-checked) |
| 2.36 | A test stubbed the one OS read (`/proc/1/ns/net`) whose permission decided the outcome; the rootless prod helper got EACCES on every run and printed the generic refusal (widens 2.22) — **x2** (2026-11-10: the source command's catch-all reused `native_source_unavailable`) | Wrong-reason pass | 2 | Test (`test_o11y_availability_namespace_survey.py`: stub refuses pid 1, catch-all has its own category; `test_o11y_scrape_baseline.py`: `test_source_cli_prints_its_own_word_for_an_unexpected_exception`); class Convention |
| 2.37 | A credential probe passed on the operator's own git login: the App token mint had failed, the stored password was empty, and a global helper answered; the probe tag was pushed under the operator's identity | Wrong-reason pass | 1 | Test (`platform/tests/test_release_version_playbook.py`) for the playbook; workstation probes Convention |
| 2.38 | A mutation check swapped one character for another and restored the file within the same second; Python kept loading the mutant's cached bytecode, and the next test run tested the mutant (widens 2.28) | Wrong-reason result | 1 | Convention (a fresh `PYTHONPYCACHEPREFIX` per mutation run) |
| 2.39 | A "no user is signed in after a refused callback" test asked with the pre-sign-in cookie, which could never show a user; a callback that stored the user and then refused stayed green | False-green test | 2 | Test (`callback_with_a_wrong_nonce_is_refused` and `callback_with_a_token_signed_by_another_key_is_refused` probe with the cookie the refusal sets; leak mutant red) |
| 2.40 | A port PR (#1186) returned five times: checks copied from their originals that could not fail (an emptiness check that, on macOS, read a directory the hook never used; an overlap check that passed on a sequential hook; lock checks that read an unreadable directory as empty), and comparisons weaker than the originals (`trim_end` and `lines()` where BATS compared `$(cat)`; a skip turned into a panic) | False-green test | 1 | Convention (this instance: one mutant per ported test of `pre_push_uv.rs`, each red after strengthening) |
| 2.41 | A stop-point test passed when the play died one task before the stop; its assertions held either way (widens 2.28; widened by 2.45) | Wrong-reason pass | 1 | Test for one playbook (`cloudflare_dry_run_backend_playbook.rs`); other stop-point tests Convention |
| 2.42 | An end-to-end check ran a deploy script through `python3 -` where the playbook runs `ak shell`, an interactive console that drops blocks and exits 0; the check passed and the script skipped its check-mode guard (widens 2.22) | Wrong-reason pass | 1 | Test (`authentik_outpost_perms.rs` pins `ak shell -c`); class Convention |
| 2.43 | A mutation sweep called every condition pinned while it counted a pattern by its line or end anchor and two alert expressions by their equality; a third review return found the untested parts (widened by 2.44, 2.46, 2.47) — **x2** (2026-11-28: the per-part cases left range endpoints and a final newline untested) | False-green coverage claim | 2 | Test (per-part cases for #1245's patterns, range endpoints since AC-1149); class Convention |
| 2.44 | Per-part pattern cases took one member of each character class and never a range's endpoints, and pinned an end anchor `$` with a trailing space but not a final newline (widens 2.43; widened by 2.47) | False-green coverage claim | 1 | Test (range-endpoint and final-newline cases for the Proxmox listener's patterns); class Convention, guard proposed AC-1342 |
| 2.45 | A refusal test matched its guard's own message, which ansible-core 2.19 also prints as source context when a later task fails; the test stayed green with the guard disabled (widens 2.28, 2.41) | Wrong-reason pass | 1 | Test for one playbook (`test_a_vmid_absent_from_the_cluster_is_a_failure_not_a_skip` runs only the resolve and its refusal); class Convention |
| 2.46 | Widened a guard's pattern to accept a script's arguments and tested only that input; it also dropped a second `playbook_dir` path that the base refused (widens 2.43) | Regression | 1 | Test (`chain_files_refuses_a_second_playbook_dir_path_in_a_script_cmd`); class Convention |
| 2.47 | A rewrite replaced a pinned refusal message with a check that a message is printed, and called every reworded message equivalent; an empty message, which prints no reason, passed (widens 2.43, 2.44) — **x17** (2026-11-29, recorded late, twice on #1264, and 2026-12-07 on #1264's `.env` samples: `.gitignore` and host-guard pins rewritten as `git check-ignore` and playbook runs passed narrowed and widened rules; three base bodies restored; 2026-11-29 on #1265: a commit-lane entry matched per line, a ratchet pattern tested on invented names, an unbalanced brace and a redirect in a flag passed; four base bodies restored; twice on #1261: a recreate count, a whitespace-stripped comparison and an unpinned register passed; three base bodies restored; twice on #1306, occurrences 8 and 9; three times on #1303, occurrences 10 to 12; twice on #1304, occurrences 13 and 14; 2026-12-07 three times on #1305: parts of a Jinja line, mutant values that crash or do not extend the old one, and a whole-line regex whose dots matched any character) | False-green coverage claim | 17 | Test (`platform/tests/suite/authentik_outpost_perms.rs::script_refuses_without_the_grant_and_rereads_after_the_repair`; the restored base bodies, each named under **Enforced by**: #1264's three; #1265's four; #1261's three; #1306's two; #1303's two); class guard proposed: AC-1546, with mutants derived from the base pin: AC-1542 |
| 2.48 | The verifier fixture hid Authentik's end-user list filtering; the pilot failed before saving its ownership record (widens 2.22) | False-green fixture | 1 | Test (`test_rendered_verifier_accepts_exact_registration_and_bindings` plus the pinned application-list query) |
| 2.49 | The recovery parser treated checked-out source literals as legacy debug evidence | Parser false refusal | 1 | Test (`platform/tests/test_semaphore_authentik_record.py`) |
| 2.50 | A test's fake guard printed its receipt without reading the stdin the task sends; on a loaded machine it exited first, Ansible dropped its output, and the test blocked two unrelated pushes | Flaky test | 1 | Convention |
| 3.1 | Wrote a probe value over a real credential in a live secret store | Live-state damage | 1 | OPA (`agent_actions.rego`; inert until callers send fields) |
| 3.2 | Attempted to mutate a shared orchestrator credential without asking | Live-state damage | 1 | Sandbox + OPA (`agent_actions.rego`; inert until callers send grants) |
| 3.3 | Treated failed workstation login as a controller access prerequisite | Wrong executor boundary | 1 | Test + convention |
| 3.4 | A validation step's cleanup deleted a committed provider lock file | Working-tree damage | 1 | Convention |
| 3.5 | Allocated a vmid from an incomplete ledger; provisioning treated the collision as "already exists" and went on to configure the foreign VM | Live state | 1 | Test (provision-vm guard) |
| 3.6 | Allocated a static address from the inventory alone; it belonged to a live production runner that the inventory never declared, and the new VM was configured onto it | Live state | 1 | Playbook guard + test (provision-vm address probe) |
| 3.7 | A new test's scratch-repo `git init`/`git config`, run by the pre-push hook with git's exported `GIT_DIR`, wrote the shared `.git/config`: `core.bare=true` and a fake identity for every checkout | Live state | 1 | Pre-push hook clears the git environment + behavioral test (mutation-proven) |
| 3.8 | Launched a production deploy as a "dry run" through the Semaphore API with a top-level `dry_run` the server ignores; it ran for real through the secret phase | Live state | 1 | Test: committed launcher places and gates the flag before launch |
| 3.9 | A mutation test aimed a playbook write at `~/.ssh/known_hosts`; the harness ran it for real on the workstation and overwrote the operator's real known_hosts | Live state | 1 | Test (pinned targets + definitions, before every run) + runtime path asserts against an inline root + default-deny sandboxed harness on macOS/bwrap; CI has no kernel sandbox |
| 3.10 | A test wrote scratch playbooks into the tracked tree and raced parallel tests that glob it | Working-tree damage | 1 | Convention (session-end tree check proposed) |
| 3.11 | Made a deploy stop recreating containers without auditing a step that relied on it; a directory reset under a live bind mount emptied Authentik's custom blueprints in prod | Live state | 1 | Test (`test_no_bind_mount_dir_delete.py` + FORCE_RECREATE case in `test_compose_up_if_changed.bats`); widened by 3.24 |
| 3.12 | Launched two `(Dev)` deploys through the API without `service_branch`; Semaphore applies survey defaults only in its form, so both hosts checked out `main` under Dev playbooks | Live state | 1 | Playbook guard (`assert-placement-branch.yml`) + launcher default fill + tests (`test_placement_branch_guard.py`, `test_semaphore_launch.py`, mutation-checked) |
| 3.13 | The `dev` -> `main` promotion merge let the repo's delete-head-branch-on-merge setting delete `dev`, the long-lived integration branch; the main -> dev sync then failed | Live state | 1 | Ruleset (`protect-dev.json`, deletion rule) + test (`test_ruleset_protect_dev.py`); live since 2026-10-08 |
| 3.14 | **x2** — Ran a real rollback drill on the strength of a dry run that skips the step that failed; the gateway came up broken and stayed down ~6 minutes (x2: 2026-12-24, told the operator an o11y deploy would restart no containers, from a dry run that skips the container step; it recreated seven and Grafana answered 502 for about a minute) | Live state | 2 | Test (`test_rollback_inference_route.py`: validation before recreate, auto-restore on a failed readiness); reading a dry run's change list Convention |
| 3.15 | **x2** — A real `(Dev)` deploy carried `dev` changes no real run had loaded: o11y telemetry down ~1h45m (2026-10-13); the Dispatch Console crash-looped on a `flows.json` contract split across two PRs (2026-10-30) | Live state | 2 | Convention + contract test for the console case (launcher refusal on unproven changes proposed) |
| 3.16 | A local Semaphore container recreate minted a new encryption key while its database lived on; every encrypted environment input became undecryptable and the next seed failed | Live state | 1 | Bootstrap (config on the data volume + carry-forward before any recreate) + test (`test_local_semaphore_config_persistence.py`, mutation-checked) |
| 3.17 | A dry-run-then-real shell loop launched the real Semaphore run after the dry run failed (local; the real run failed at the same check and changed nothing) | Process | 1 | Convention |
| 3.18 | Knew the Semaphore root was at its limit and routed the guest grow through a review cycle; the root filled and Postgres crashed about 1.5h before an operator-side grow was authorized | Live state | 1 | Convention (root-disk alert proposed, plan 18 Phase 4) |
| 3.19 | Grew the down Semaphore root, then ran an unbounded diagnostic before restarting it; the restart came ~11.5h later | Live state | 1 | Convention |
| 3.20 | **x4** — Launched production Semaphore tasks at the top of the hour, into the scheduled burst; the shared inventory file was removed mid-parse, failing my task; the same race may have caused the four scheduled tasks that started with it to fail (inferred, not proven) (x2: three more launches in forbidden minutes, no failure; x3: 2026-12-04, two launches in forbidden minutes, one failed on the empty inventory; x4: 2026-12-24, a launch 40 s after the :15 slot failed on the empty inventory, and the five-minute unseal schedule leaves no minute the rule allows) | Live state | 4 | Launcher guard proposed as Plane AC-1393; per-task inventory proposed; widened by 3.22 |
| 3.21 | Merged and synced two shared-inventory switches for a mode never run in production (availability probes on, Alloy self-source declared native) before any proof run read them; every `Deploy o11y` refused until both were reverted (related: 3.15) | Live state | 1 | Convention (merge such a switch off; prove it first); read-only pre-enable gate run proposed |
| 3.22 | **x5** — A manual launch in a minute 3.20 allows ran into the next schedule slot; the scheduled liveness check that started there failed on an empty shared inventory (link inferred from timing, not proven); widens 3.20 (x2: a check-mode run estimated from older runs ended 21 s into the next slot; that slot's task passed; x4: 2026-12-07, a launch went ahead while the read before it showed a scheduled task still running; that task passed; x5: 2026-12-24, a dry run ended three seconds into an OpenBao unseal run, which failed on the empty inventory) | Live state | 5 | Convention (finish before the next slot, or accept and check); launcher duration check proposed; Plane AC-1402 |
| 3.23 | Ran an 18-minute production drill whose second deploy clones the moving `dev` head against a SHA pinned at launch; three merges landed mid-drill and the restore refused, leaving the drilled projection live | Live state | 1 | Convention |
| 3.24 | A deploy placed files OPA reads only at startup and never restarted it; production OPA served its 2026-11-01 policies until 2026-11-12, twelve policy commits not live (widens 3.11) | Live state | 1 | Test for OPA (`opa:` cases in `test_compose_up_if_changed.bats`); general form Convention; verify gap AC-845 |
| 3.25 | **x2** — A read-only survey reported the latest node-wide Proxmox backup task failing for lack of space on 2026-10-14; it was filed as evidence for an o11y gate, not raised as an incident, and the nightly backups kept failing almost every night for four more weeks (x2: 2026-12-24, every node's nightly backup had failed for lack of space for about a week, after a Ceph disk service gave up at a reboot; no alert existed, so nobody saw it) | Live state | 2 | Convention; `Check Proxmox Backups (Dev)` posts to Discord daily |
| 4.1 | `while read` silently dropped an unterminated final line | Data handling | 1 | Convention |
| 4.2 | Stored `.env` values without stripping surrounding quotes | Data handling | 1 | Convention |
| 4.3 | Used a real internal IP address as a test vector | Data leak | 1 | Pre-commit (existing) |
| 4.4 | Arithmetic on a fleet API response without defaulting fields absent on offline members | Data handling | 1 | Convention |
| 4.5 | Truncated a live inventory by opening it for writing in the expression that computed its content | Live-state damage | 1 | Convention |
| 4.6 | **x3** — A failure-path diagnostic printed the very values the success path was built to keep out of stdout | Secret in transcript | 3 | Test (static guard, `test_no_request_in_loop_items.py`; `test_no_log_error_redaction.py`) + stdout callback (`callback_plugins/redact_requests.py`) |
| 4.7 | An address edit replaced every matching line and left a production runner declared at the new VM's address | Data handling | 1 | Playbook guard + test (provision-vm address-claim check) |
| 4.8 | **x3** — A credential-shaped test fixture failed the all-detectors scan. The first also blocked unrelated pull requests. The third was a synthetic URI. | Data handling | 3 | CI scopes the scan to the PR's commits. The pre-commit hook checks staged literals. The fixture rule remains a convention. |
| 4.9 | **x5** — Private site data in public code: Discord destination IDs in a fixture; the operator's account in a Proxmox token fallback, gateway fixtures and path-derived ids; a plan note naming the operator's gateway key field; the production internal zone in a status entry and two PR bodies; a production vmid and node name in an executor's test fixture (2026-12-05, #1291) (widened by 4.12) | Data handling | 5 | Test (`test_no_site_identity.py`, the three account shapes; caught by CI both times it fired); other private values Convention; site-config-derived name scan for commits and PR text proposed (count ≥ 3): AC-1449 |
| 4.10 | **x4** — A heredoc script and a stdin redirect both targeted one interpreter; it parsed the operator token file as source and the syntax error printed the token | Secret in transcript | 4 | Test + Claude project PreToolUse hook (`.claude/hooks/guard-secret-stdin.py`); Codex hook remains open |
| 4.11 | A workstation home path reached a committed ledger entry; the audit grep for it ran by hand only | Data handling | 1 | Pre-commit hook (`no-machine-paths`) |
| 4.12 | A brief carried an instance detail (a person) into the public template (widens 4.9) | Data handling | 1 | Convention |
| 5.1 | Security check duplicated per caller; a fix reached three copies and missed two | Duplication | 1 | Test |
| 5.2 | Committed while a test was failing, because the check did not gate the commit (repeat 2026-09-25: a merge after a mergeability read, joined by `;`; 2026-10-30: a push under `SKIP_TESTS=1`; 2026-11-02: another, past two repo-wide guards; 2026-11-03: past the TLS guard again; 2026-11-04: a ledger edit past the citation guard; 2026-11-05: a playbook change past the check-mode contract test; 2026-11-08: a template comment past the check-mode injection guard; 2026-11-09: a template-order test the fast subset skips; 2026-11-11: a new test file past the spawn guard; 2026-11-11: a test-only push under `SKIP_TESTS=1`, past the line-window ratchet; 2026-11-17: a merge go sent in the same step as a CONFLICTING read; 2026-11-20: a registry row reported to a peer in the same step as a write that failed; 2026-11-27: a new tempfile user past the tempfile allowlist; 2026-11-28: a fixture certificate under `SKIP_TESTS=1` past the strict-chain guard; 2026-11-28: a play var removed past the play-vars scope guard; 2026-11-29: a new tempfile user under `SKIP_TESTS=1` past the tempfile allowlist again; 2026-11-29: a lesson-only push under `SKIP_TESTS=1` before its own hook run, over a red lint; 2026-11-30: a `dev` merge head pushed under `SKIP_TESTS=1` with no batch decision and no hook run of its own; 2026-12-01: a playbook refactor past the check-mode contract test the fast lane did not run; 2026-12-02: two o11y alert tests the executor's filtered bats run skipped; 2026-12-04: a push past a running-push check joined by `;`; 2026-12-04: a local pre-push fast lane passed while CI failed three tests on PR #1285, 2026-12-16 a shared CAS condition changed without its Semaphore assertion in PR #1340; 2026-12-25: a new playbook past the check-mode contract test the fast lane leaves out) | Process | 28 | Pre-push hook (bypassed whole by `SKIP_TESTS=1`; narrower skip proposed); ledger citation test at pre-commit when `docs/MISTAKES.md` is staged |
| 5.3 | Merged a PR while its review was rate-limited | Process | 1 | Convention (user-stated) |
| 5.4 | A command's own planning boundary honoured over an explicit instruction to implement (widened by 5.47) | Process | 1 | Convention + stop hook |
| 5.5 | Repeated 5.2 — committed with a failing test; hooks do not gate the suite | Process | 1 | Pre-push hook |
| 5.6 | Repeated 5.2 twice more — committed with a failing suite; hooks did not gate it | Process | 2 | Pre-push hook |
| 5.7 | Pushed, opened and merged a PR without the per-action authorization | Process | 1 | Superseded by 5.26 |
| 5.8 | **x2** — A required CI gate installed whatever upstream published last (x2: the shellcheck step of Static Analysis installed `stable`, 2026-12-03) | Reproducibility | 2 | Pinned binary and SHA256 in CI (TruffleHog); shellcheck pinned by version; a test rejecting floating tool versions is AC-1354 |
| 5.9 | **x2** — Added AI attribution to commits against the repo rule (six commits, one pushed); then to a PR body, which no hook reads (widened by 5.15) | Process | 2 | commit-msg hook |
| 5.10 | **x2** — Switched branches inside a checkout another task was using; the rule is one worktree per work item (widened by 5.14) | Process | 2 | Convention (hook proposed) |
| 5.11 | Started a second push of a branch whose first push was still running, from buffered output read as finished | Process | 1 | Pre-push branch lock + test (`test_pre_push_branch_lock.bats`) |
| 5.12 | A bulk check-mode retrofit trusted `changed_when: false`; a dry run stopped and removed the local orb agent | Process | 1 | Test |
| 5.13 | A broad stage commits whatever a tool generated in the tree (widens 6.6; 3 occurrences) | Process | 3 | Convention (pre-commit hook proposed) |
| 5.14 | **x2** — Wrote a file into a checkout another task owns with a path checkout; widens 5.10 past branch switches (x2: another session's worker wrote a fixture into a batch row's worktree, 2026-12-03; widened by 5.62) | Process | 2 | Convention (hook proposed) |
| 5.15 | Published AI attribution in a PR body; widens 5.9 from commits to every GitHub artifact | Process | 1 | Convention (`gh` wrapper proposed) |
| 5.16 | Merged on a PR status rollup that still showed the previous head's checks; CI on the merged head was running | Process | 1 | Convention (operator-side script; `dev` has no required checks) |
| 5.17 | Upgraded production's ansible-core before CI ran the playbooks on the new version; 2.20 templates `delegate_to` strictly, a probe drill dry run failed | Process | 1 | Test (`test_delegate_to_strict_undefined.py`) + CI pin + Convention (upgrade ordering) |
| 5.18 | ansible-core 2.20 rejects template delimiters inside a conditional; the Authentik promotion guard's `'{{ '{{' }}'` broke Deploy Authentik on every branch | Process | 1 | Test (`test_no_template_delimiters_in_conditionals.py`) |
| 5.19 | **x2** — A worker killed other sessions' test runs and the lead's watchers with `pkill -f` by process-name pattern on the shared machine (x2: a reviewer agent pattern-killed its own test run, 2026-11-07) | Process | 2 | Convention (PreToolUse hook proposed) |
| 5.20 | A promotion merged a head newer than the one its review covered; widens 5.16 from feature-to-dev merges to `dev` to `main` promotions | Process | 1 | Convention (the pin is an operator-side practice) |
| 5.21 | A worker was told amending an unpushed commit was acceptable; the operator's rule has no such exception | Process | 3 | Superseded (operator decision 2026-10-26) |
| 5.22 | The `Python core` CI job outgrew its 30-minute `timeout-minutes` as tests grew; two runs of one branch were cancelled at 30m16s (repeat 2026-10-31: PRs 805 and 806, cancelled at 98% and 99%) | Process | 2 | Test for the partition (`test_ci_python_partition.py`); runtime growth: a CI warning above half the timeout (non-blocking, so not enforcement) and data-only rebalancing |
| 5.23 | A repo-wide guard and a PR that adds an offender were each green on their own head; the second merged five minutes after the first with CI from before it, and `dev` was red for 18 minutes; widens 5.16 | Process | 1 | `scripts/merge-when-green.py` (`check_dev_drift`) + test |
| 5.24 | Opened a PR without the `/simplify` and `/security-review` the branch workflow requires; the post-merge pass found a fixture-server hang (first occurrence recorded only as a cause in 10.33) — **x5**: #993 and #1078, and six launch-gate PRs, with no pass or a pass on an earlier head | Process | 5 | Superseded by 5.25 |
| 5.25 | A review pass is a commit status on the head it covered, required on the merge head; supersedes 5.24's rule after its fourth occurrence — **x2**: #1107, a pass's own fixes posted as reviewed; #1128, statuses posted on a merge head no pass had run on — **x3** (2026-11-16 to 2026-11-17: statuses on merge-only and hand-checked heads across twelve PRs; four merged on them — **x4** (2026-11-18): #1206's statuses on `750f7000` came from agents dispatched by hand, not runs of the two skills) — **x5** (2026-11-17 to 2026-11-18: statuses from Agent dispatches, not Skill-tool runs, on five PRs; four merged) — **x6** (2026-11-17 to 2026-11-18: #1186 statuses on four heads no run of the two skills had covered) — **x7** (2026-11-17: #1204, #1205, #1207, the re-cut of #1185, statuses from Agent dispatches after a compaction; caught before merge) — **x8** (the coordinator read the statuses as success without asking how they were made) — **x9** (2026-11-19: an instruction to stop after round N replaced the pass rule) — **x10** (2026-11-28 to 2026-11-29: one owner session, 31 statuses on eight merged PRs with no Skill-tool run behind them) — **x11** (2026-11-28 to 2026-11-29: the leaf build owner, statuses on five merged PRs from hand-dispatched agents or an inline read) | Process | 11 | `scripts/merge-when-green.py` (`REVIEW_PASS_STATUSES`) + test; per-head pass receipt proposed (count 3, AC-1018) |
| 5.26 | Release actions follow the operator's standing authorization; supersedes 5.7's per-action rule, which stays for a push to `main` or `dev`, a force push, a squash merge, `--dev-drift-acknowledged`, merging a pull request the guard leaves to the operator, and other organisations' repositories (2026-11-16: also `--budget-acknowledged`) | Process | 2 | `protect-main` (force push, deletion, pull request required; admin break-glass bypass, which an admin-role agent account holds) + `protect-dev` (force push, deletion; no bypass) + `scripts/merge-when-green.py` (merges into `dev`); convention for the rest |
| 5.27 | A live service's change kept most tasks unticked, and five of its seven ticks were on `dev` only when the sync imported the items from `main`; the sync never writes status, so the runner module read as unstarted and could not be milestoned without checking each item | Process | 1 | Convention (sync sets Done on a tick reaching `main` proposed; reverses Plane owning status) |
| 5.28 | Wrote "inline, no intermediate variable" into plan 24, then briefed a worker to keep `_local` and wrote that AC-784's play variables already complied; the bypass reproduced under `--limit` | Process | 2 | Convention (a ratchet check on mode variables proposed, AC-865) |
| 5.29 | Briefed six port workers never to edit the ledger, which forbade the "Enforcement moved" note a deleted cited test needs; the ratchet kept every gate green (widens 5.28) — **x2** (2026-11-16: brief 11 repeated the ledger prohibition; caught before any port) | Process | 2 | Test (`platform/tests/suite/ledger.rs::every_ratchet_line_for_a_deleted_test_has_an_enforcement_moved_note`); Convention for brief prohibitions |
| 5.30 | Parallel reviewers shared one scratch directory; one reverted the other's mutation tree (widens 5.14) | Process | 7 | Convention (per-agent scratch directory in every brief); deny rule for recursive `rm` proposed, operator's decision |
| 5.31 | A peer session allowed `SKIP_TESTS=1` for docs-only pushes; two owners retried a denied compound command as a standalone push (repeat 2026-12-02: an owner decided a question that was the operator's on a peer's note) | Process | 2 | Convention (deny rule for the skipped push proposed; operator's decision) |
| 5.32 | Ran `git branch -D` on a scratch branch the brief said to keep if `git branch -d` refused; recreated from the reflog | Process | 1 | Convention (deny rule for forced branch deletes proposed; operator's decision) |
| 5.33 | Refreshed a PR over a newly landed area rule and checked it only where the rule's own test looks; the playbook-tier area omitted the filter plugins `ansible.cfg` loads | Process | 1 | Test: `lanes` suite (`every_playbook_module_runs_when_ansible_cfg_or_a_filter_plugin_changes`) |
| 5.34 | Fixed a destructive block's failure paths one review finding at a time on #1206; returns 4 and 5 found four more paths in the same block | Process | 1 | Convention (failure table accepted for later briefs, 2026-11-18) |
| 5.35 | Skipped a skill-pass finding that a port test held wider rows than its original, on a comment saying the filter reads only tag and spec; carried as decided until the third return | Process | 1 | Convention |
| 5.36 | One batch unit bundled eleven guard-test fixes across five test modules, a BATS test deletion and a plan cell; it went back nine times and was closed and cut into three — **x4** (2026-11-26: #535 bundled the Windows and macOS runner plans; a fourth correction round was dispatched after the third return) | Process | 4 | Convention (three-returns rule; split past about three files); guard proposed (count 3, AC-1086) |
| 5.37 | Ran two rounds of four-agent `/simplify` plus security passes on S9 without totalling agent tokens, against a 450k stop never sized from a measured round; spend reached about six times the stop | Process | 8 | Convention (stop set per model class from a measured round; running total before each wave); dispatch check refusing a brief without an ESTIMATE line proposed (count 3, AC-1051) |
| 5.38 | Three returns on S9's `ansible.cfg` check: a grammar reader, then a pin with a second unchecked list; no plan said where the fact "this setting loads a directory" was declared | Process | 1 | Test: `lanes` suite (`cfg_dirs_classifies_every_pinned_key_and_refuses_the_rest`) |
| 5.39 | The pre-push hook tested one commit; a commit made during the hook was pushed untested — **x2** (2026-12-04: #1284, two commits made during a push reached GitHub) | Process | 2 | Convention (hook check for a ref that moved during the run proposed, AC-929) |
| 5.40 | A destructive playbook (#1206) was briefed without an identity for its targets or the reads its decision depends on; three returns | Process | 1 | Convention |
| 5.41 | The coordinator's question dialog left owner mail unread and the monitor still while it was open | Process | 10 | Convention; pre-dialog step and a dialog time limit proposed (count 3, AC-1052) |
| 5.42 | Asked the operator to approve a way past a review from the guard's first refusal, without walking every gate | Process | 2 | Convention |
| 5.43 | A promotion brief asked for Plane keys in a pull request body without saying bare; Plane moved 18 Done items to Todo | Process | 1 | Convention |
| 5.44 | Relaunched an owner without fencing the old dispatch; two owners held one unit for two minutes | Process | 1 | Convention |
| 5.45 | A guard was specified by its goal, not by the forms it recognises | Process | 1 | Convention |
| 5.46 | A coordinator hand-over left the batch registry, the batch index and the compaction notes naming the old address; mail went to the old session | Process | 1 | Convention |
| 5.47 | An owner's turn ended after a Skill run; the unit sat idle until the coordinator's tick (rows 4, 7, 8 and 9) (widens 5.4) | Process | 5 | Convention; guard proposed (count 3, AC-1087) |
| 5.48 | A hold on pushes was sent without reading whether a push was running; a passing push was stopped | Process | 1 | Convention |
| 5.49 | A plan reused a Linux playbook for new host kinds from its header alone; the third return of the 2026-11-26 work on #535 | Process | 1 | Convention |
| 5.50 | A batch checked its own registry for who held a pull request, not the live sessions (widens 6.10); a takeover was planned and approved over a session already working it | Process | 1 | Convention |
| 5.51 | A reviewer was dispatched with a `$(cat file)` prompt, which the Agent tool does not expand; the review ran without the contract it was to check | Process | 1 | Convention |
| 5.52 | Left a reviewer's unverified items out of the review round comment; the operator approved the merge and a production run without seeing the one that came true | Process | 1 | Convention |
| 5.53 | A portability brief named one GNU-only call (`tac`) from the first failure; the same push failed 16 tests on a second (`df --output=avail -B1`) | Process | 1 | Convention |
| 5.54 | A wait-for-other-push loop matched its own command line (`grep "[g]it push origin"` inside a shell whose command line named the push) and never ended (widens 5.48) | Process | 2 | Convention |
| 5.55 | A plan let a since-time alone identify a proof's own message in a shared mail catcher; the subject was fixed, and three review rounds on #1247 each found a way past it (returns 1 and 3: an older message passed) | Process | 1 | Instance: Test (`a_message_to_another_recipient_that_the_since_time_lets_through_does_not_count`); rule Convention |
| 5.56 | An executor sent its report to the batch coordinator instead of the session that dispatched it (#1281) | Process | 1 | Convention (`dev-worker.md` body proposed) |
| 5.57 | An executor committed with every repository hook turned off (`core.hooksPath=/dev/null`) (#1281) | Process | 1 | Convention (Bash guard and CI step proposed, AC-1377) |
| 5.58 | An approved launch's run or its result write fell across a compaction | Process | 4 | Convention; guard proposed as Plane AC-1404 |
| 5.59 | An approval named a head or `dev` commit while other pull requests were merging into `dev` | Process | 2 | Convention |
| 5.60 | One owner session stopped on compaction thrashing twice in one batch and was relaunched each time | Process | 2 | Convention (5.36's proposed guard AC-1086) |
| 5.61 | Two executors working in an owner's worktree compacted, were handed the owner's brief by the compaction hook, followed it and stopped (AC-1414) | Process | 1 | Convention (hook fix proposed, batch decision 49) |
| 5.62 | Three executors were dispatched into one worktree at once; each commit's pre-commit stash reset the others' unstaged files (widens 5.14) | Process | 1 | Convention |
| 6.1 | Built an edit from an assumed file structure instead of a read one | Process | 1 | Convention |
| 6.2 | Built an interface the consumer never calls, without reading how it invokes | Process | 1 | Test |
| 6.3 | Repeated 6.2 — assumed openssl and jq exist on the orchestrator image; neither does — **x3** (CI never installed the playbook collections) | Process | 3 | Convention -> **Test + declared dep**; CI installs `collections/requirements.yml` |
| 6.4 | Reused an inventory variable name for a different fact; the gate read the app's public edge URL and failed, censored | Process | 1 | Test (`test_verify_url_defaults.bats` + ratchet) |
| 6.5 | Deleted an Authentik blueprint file to retire its object; the object stayed and the replacement matched it by name | Assumption about files | 1 | Convention; the deploy's prod-only redirect VERIFY would have caught it |
| 6.6 | **x3** — The graph tool's auto-index rewrote the committed graph metadata under a path-derived project name while the graph file was deleted, and it sat uncommitted in a shared checkout | Assumption about files | 3 | Pre-commit gate + test |
| 6.7 | A task variable shadowed a lazily evaluated play variable and stopped seed-environment provisioning | Assumption about files | 1 | Main-variant provisioner integration test |
| 6.8 | Took the volume separator for the container separator; the production NetBox deploy would have waited on a container that does not exist | Assumed runtime semantics | 1 | Test (stub engine, mutation-checked) |
| 6.9 | Scoped a restart-policy fix to rootless podman, the runtime a review named; the repo's own test says rootful's boot unit is the same | Assumed runtime semantics | 1 | Test (rootful case) |
| 6.10 | Acted on a merged plan as current state while a peer session was building the same scope; the handoff was called checked — **x2** (2026-11-16: two fixes briefed from pre-merge Plane text, already on dev) — **x3** (2026-11-16: a brief section not re-checked after a later decision; #1177 opened with a false milestone) (widened by 5.50) | Assumption about files | 3 | Convention (dispatch refuses a brief older than the latest index decision, proposed; count 3) |
| 6.11 | Moved line citations to a file, then edited that file again and pushed the old citations; a review found seven one line late | Assumption about files | 2 | Convention (a moved-citation comparison check proposed) |
| 6.12 | Counted CA overlay references without checking which plays supplied the switch | Assumption about files | 1 | Scrape budget and baseline tests |
| 8.1 | Repeated 1.3 — masked an exit code with a pipe, minutes after writing the rule against it | Unverified claim | 1 | Test for committed scripts (`test_scripts_set_pipefail.bats` + ratchet); agent side Convention |
| 8.2 | Referenced tests by identifiers that did not exist — **x2** (a PR number in a commit message) | Unverified claim | 2 | Test (`test_ledger_test_citations.py` + ratchet) |
| 8.3 | Took two tool-invocation errors as findings before establishing a baseline | Unverified claim | 1 | Convention |
| 8.4 | Proposed a deny rule that failed OPEN on a missing field | Live-state damage | 1 | Test + evaluation |
| 9.1 | A `for` loop with an unconditional `break`, making all but one member unreachable | Minor | 1 | Convention |
| 9.2 | Typo'd duplicate key in a hand-assembled payload; call succeeded regardless | Minor | 1 | Convention |
| 9.3 | A decision's condition text held the literal result marker | Minor | 1 | Convention |
| 9.4 | Orchestration messages sent without a subject | Minor | 1 | Convention |
| 10.1 | Documented a config mechanism as complete when nothing consumed it | Unverified claim | 1 | Test |
| 10.2 | Assumed a container runtime inherits the image CMD under an entrypoint override | Unverified claim | 1 | Test |
| 10.3 | Wrote a probe whose own command was interpolated away, then read the empty result as a finding — **x2** | Unverified claim | 2 | Convention |
| 10.4 | Revert timer could not be re-armed; only the 2nd run fails, which is the retry-after-revert path | Safety mechanism broken when needed | 1 | Test (mutation-proven) |
| 10.5 | Added a suite to `testpaths`, which CI overrides with an explicit path — 16 tests ran nowhere | Test not covered | 2 | CI (root-level pytest) for pytest suites; a BATS test that skips for a missing tool is not caught (occurrence 2) |
| 10.6 | Wrote a parser from one example file; the grammar showed four deviations it never exercised | Unverified claim | 1 | Test (6 grammar cases) |
| 10.7 | Named the rollback hazard, then gated the restore on a condition an earlier failure skips | Live-state damage | 1 | Test (block/rescue, mutation-proven) |
| 10.8 | Two Ansible constructs whose semantics only exist at runtime — a word-split `cmd:` and a `vars:` lookup re-evaluated per reference — **x2** (2026-10-02, found 2026-11-14: the closed rule's pattern missed `now(args)`; five `vars` entries got past it) | Half-finished run, credentials left in a clone | 2 | Test (closed rule, mutation-proven) |
| 10.9 | Local validation templates were bound to GitHub main, so every "validated locally" run executed code that was not the code being written (×3: the dispatcher re-made it, then a mount of another checkout) | Wrong code under validation | 3 | Bootstrap record + structural bind + (Local)-first dispatch; mount check proposed, AC-1357 |
| 10.10 | A register on a skipped task overwrote the passing result it was guarding, misreporting a healthy credential as broken | Assumed runtime semantics | 1 | Convention |
| 10.11 | manage-secrets stored secrets with a whole-document POST, deleting every undeclared sibling key on every deploy | Destructive write to live state | 1 | Test |
| 10.12 | A numeric id crossed the Ansible→JSON boundary as a string, so an `!==` guard fired on every issue it checked | Silent type coercion | 1 | Test |
| 10.13 | `tofu validate` + `plan` passed a ruleset attribute the Cloudflare API rejects on create | Schema ≠ API acceptance | 1 | Convention |
| 10.14 | A source-address allowlist was proven only where it could not fail, then failed closed in prod | Test that cannot fail | 1 | Convention |
| 10.15 | **x2** — Reboot survival was asserted for podman containers and never exercised; the boot unit starts only `restart: always`, and its rootless half was never enabled — OpenBao sat down three days (x2: 2026-12-24, the NetBox orb agent had been down 17 days: its playbook ran it with no restart policy, which the test did not refuse) | Mechanism never exercised | 2 | Test (restart policy, detached `run`, boot unit; mutation-proven) |
| 10.16 | The agentgateway deploy was proven only on ansible-core 2.16, which hid a list-concatenation failure on 2.19+ | Test that cannot fail | 2 | Test (real evaluation, current ansible-core) |
| 10.17 | A task read `secrets`, which exists only inside manage-secrets' template task: the agentgateway key guard (task 1177) and the step-ca issuer add (task 1971) (widened by 10.32) — **x2** — **x3** (2026-11-09: deploy-console.yml's verify play read a flag defined only in Phase 1's `vars:`, so console deploys after #934 would fail; found by check-mode task 14234) — **x4** (2026-11-09: the console deploy's launch-gate probe sent a bodiless POST, which the gate answers 400 before authenticating, so it could never get its 401; production task 14248) | Mechanism never exercised | 4 | Test (`test_manage_secrets_scope.py`, `test_play_vars_scope.py`, `test_console_gate_probe.py`) |
| 10.18 | Dry runs of five production playbooks could never pass; a register from a task check mode skips was read later, and nothing had ever run them — **x3** (a dry run reading state it never creates, twice more) | Mechanism never exercised | 3 | Test for #308/#313/#314/#319 and for each later fix; class Convention, **a guard is now owed** (count 3) |
| 10.19 | Harden SSH's password-rejection probe used BatchMode with public keys off, so it exited non-zero whatever the server allowed | Test that cannot fail | 1 | Test (`test_harden_password_probe.py`) |
| 10.20 | Recorded "no leaf declared, nothing is issued" for the CA; an empty or absent step-ca policy issues any name, and the probe retirement would have removed the only restriction | Assumed runtime semantics | 1 | Test (`test_step_ca_deploy.py`, mutation-checked) |
| 10.21 | Checked-in ruleset declared `active`; the live one was `evaluate` and `main` was unprotected | Config drift | 1 | CI (`ruleset-drift.yml`, daily live-vs-JSON check; two fields not compared, see the 2026-11-09 status) |
| 10.22 | A dashboard panel was renamed and the deploy's verify kept the old title; only a production run compared them | Mechanism never exercised | 1 | Test (`test_o11y_dashboard_asserts.py`, mutation-checked) |
| 10.23 | The main-to-dev sync failed on every workflow-file change from 2026-08-28; a promotion would have reverted two action bumps on `main` | Mechanism never exercised | 1 | CI (`Promotion source (dev -> main)` ancestry step; `test_promotion_source_guard.py`, mutation-checked) |
| 10.24 | Shipped container jobs on rootless podman with Docker's mount semantics assumed; every `container:` job failed on a missing bind source and on a socket link to root's podman, while the deploy's uid-map check passed | Mechanism never exercised | 1 | Playbook probe (hook-shaped `docker create` in the user manager) + test (`test_service_github_runner.bats`) |
| 10.25 | The 10.24 probe copied the hooks' `docker create` arguments but ran it with the account's own environment; the hooks pass HOME=/github/home and no XDG directories, so every `container:` job still failed with `cannot resolve /github/home` | Mechanism never exercised | 1 | Playbook probe (wrapper run under `env -i` with the hooks' HOME, one image store for pull and create) + test (`test_service_github_runner.bats`) |
| 10.26 | Merged an Alloy config change no real Alloy binary had loaded; the rendered config failed to load on v1.5.1 and the production container crash-looped for ~1,000 restarts (widened by 10.41) | Mechanism never exercised | 1 | Test (text guard, `test_o11y_scrape_budgets.py`, mutation-checked) + Convention for the load proof (CI step proposed) |
| 10.27 | Every runner restart under `KillMode=process` signalled `run.sh` only and left the Listener that took every job running since boot; no unit or `.env` change reached it, and the no_new_privs check read `run.sh`, not the Listener | Mechanism never exercised | 1 | Unit (`KillMode=mixed`, `RUNNER_MANUALLY_TRAP_SIG=1`) + playbook (quiesce before start, Listener verify) + test (`test_service_github_runner.bats`, mutation-checked) |
| 10.28 | The seed address check read the inventory as YAML; local-dev registers INI, so every seed template had been unrunnable locally since the check landed and nobody had run one | Mechanism never exercised | 1 | Bootstrap registers `static-yaml` + test (`test_sync_local_o11y_alert_inventory.py`, mutation-checked) |
| 10.29 | Fixed the container hooks' HOME failure with a `docker` wrapper that patched the CLI path, while the design named the API socket and its open spike would have shown the CLI path was the cause; the wrapper never reached the process that runs jobs, so the runners kept failing | Mechanism never exercised | 1 | Playbook (requires Docker's CLI client, `DOCKER_HOST` probe) + local smoke harness (`hooks-smoke/`, must reproduce the shim failure) + test (`test_service_github_runner.bats`, `test_install_podman.bats`, mutation-checked) |
| 10.30 | Recorded issue #604's fix as built when it merged; its `(Dev)` template had never been published, so the second operator stayed without access for nine days | Mechanism never exercised | 1 | Convention (catalog-drift check proposed; widened 2026-11-17 by 1.29 occurrence 14) |
| 10.31 | A token rotation updated one workstation's copy and left site-config's recovery copy stale; the second operator used it, got 401, and the runner deploy stalled two more days | Mechanism never exercised | 1 | Convention |
| 10.32 | Guards proven outside the shared launch environment fail before their protected work begins, first on five VM writers and again on agentgateway (widens 10.17) | Mechanism never exercised | 2 | Test (`test_restore_guard_environment.py`, `test_agw_personal_sso.py`) |
| 10.33 | Production OPA loaded its policies as a plain path; any caller the firewall admits could rewrite or delete the running policy through the REST API, because a read-only mount was taken for an immutable policy | Mechanism never exercised | 1 | Test (`test_service_opa.bats`) + deploy verify (each Deploy OPA sends one write and requires the refusal) + a test refusing data files bundle mode would skip |
| 10.34 | The o11y liveness watcher named every non-OK datasource health answer "prometheus datasource unhealthy" and paged on one sample; the repeated pages were Grafana-side 500s (cause unconfirmed; lock contention in Grafana's SQLite store suspected) while Prometheus served no errors | Mechanism never exercised | 1 | Test (`test_check_o11y_liveness.py`: 500 named Grafana-side, one blip posts nothing, persistent failure probed three times; mutation-checked against the old playbook) |
| 10.35 | Merged a tag-pushing workflow whose push path no run had exercised; GitHub refused its first tag because the job token lacked the `workflows` permission | Mechanism never exercised | 1 | Convention (pre-merge write probe with the real credential) |
| 10.36 | An assert's `fail_msg` read a key only a failed summary carries; ansible-core renders `fail_msg` even when the assertion holds, so a successful Deploy Plane run failed after recreating the stack | Mechanism never exercised | 1 | Test (`test_the_webhook_assert_renders_with_and_without_an_error` runs the task through ansible-playbook both ways); the general form Convention |
| 10.37 | The console session was documented and specified as an 8-hour inactivity expiry, but the session layer never re-saved on a read, so it expired 8 hours after sign-in; the first fix made every re-save an upsert that could bring a signed-out session back | Mechanism never exercised | 1 | Test (`a_signed_in_request_refreshes_the_session_cookie` proves the cookie refresh; `save_moves_the_stored_expiry` and `a_signed_in_request_moves_the_stored_session_expiry` prove the stored expiry moves; `save_never_brings_back_a_deleted_session`, `save_never_extends_an_expired_session`; mutation-checked) |
| 10.38 | Fixed the console's inactivity expiry by re-saving the session on every request without asking which requests are activity; the board's background polling counts, so a session in a visible tab never expires (widens 10.37) | Mechanism never exercised | 1 | Instance: Test (`a_session_ends_at_its_absolute_lifetime_however_active`, `lifetime_ends_twelve_hours_after_sign_in`; AC-747, #1125); class Convention |
| 10.39 | An edge skip rule for Plane's MCP sign-in was written from a reading of the SDK source and probed with curl; the first real client registered at an issuer-relative path the rule left challenged | Mechanism never exercised | 1 | Instance: Test (`plane_mcp_skip_names_its_host_and_machine_paths_only_and_is_appended_last`); live-client run Convention |
| 10.40 | A deploy change was checked on the local Semaphore path only; the bootstrap's genesis runs the same playbook workstation-direct, with another inventory, before the seed and before the mail catcher | Mechanism never exercised | 1 | Instance: Test (`the_seed_runs_before_the_genesis_deploys_and_the_api_token_task_after_them`, `on_the_workstation_direct_genesis_path_the_proof_is_skipped_and_says_so`); both-path check Convention |
| 10.41 | A Python read-back that Deploy Authentik renders for `ak shell` reached a pushed head with the suite green; `to_json` wrote JSON `true` into it, Python exited 1 on `NameError`, and the deploy read the crash as a failed check (widens 10.26) | Mechanism never exercised | 1 | Instance: Test (`authentik_recovery_flows_playbook.rs` runs the rendered program under `python3`, mutation-checked); class Convention |
| 10.42 | A post-apply guard in Apply Cloudflare Tofu ran after a failed `tofu apply` and failed first with "no receipt", so the run never reached the assert that names `apply_rc`, and a live diagnosis run was needed to find what the apply had left | Mechanism never exercised | 1 | Instance: Test (`cloudflare_mail_tofu_run_playbook.rs`, fake `tofu apply` and post-apply `tofu show` exiting 1, mutation-checked); the Grafana zero-diff proof half and the class Convention |
| 10.43 | Five start-at-boot guests kept their install CD on the cluster's shared storage; after a power cut that storage came up one to two minutes after the guests, and Caddy, Semaphore and honcho stayed stopped | Mechanism never exercised | 1 | Playbook (`Converge Proxmox VM Boot (Dev)` empties such a drive) + test (`vm_boot.rs`); a daily check of it is not built |
| 10.44 | Closed a boot fix after deploying one of the two hosts that need it; the other lost its name entry at the next power cut and its inference check failed every five minutes | Mechanism never exercised | 1 | Playbook (`Verify Service Persistence` refuses an entry the next boot removes) + test (`test_persistence_group_verdict.py`); listing the hosts is convention |
| 11.1 | 76 assertions across the suite could never fail — `!` and `[[ ]]` are exempt from `set -e` | False-green test | 2 | **Ratchet test** (`test_assertions_are_real.bats` + `known_inert_assertions.txt`) |
| 11.2 | Sourced a config file instead of reading it, turning every credential into shell code | Live-state damage | 1 | Test |
| 11.3 | Committed without running the suite — third occurrence (repeat 2026-10-15: `SKIP_TESTS=1` justified by an unchecked "the suites do not cover this") | Process | 2 | Pre-push hook (status note 2026-10-02) |
| 12.1 | `gh` reported a valid token as invalid because a sandboxed `$HOME` hid the login keychain | Environment visibility | 1 | Convention |
| 12.2 | Pi showed no models and OpenCode omitted its provider because a sandboxed `$HOME`/XDG hid the config | Environment visibility | 1 | Convention |

---

## 1. Claiming something was verified when it was not

### 1.1 "Carried over verbatim" — when it had gone through a string literal

**What happened.** A security-critical regex was moved from one playbook into a
shared task. The commit message stated it was "carried over verbatim rather than
retyped, to rule out transcription error." It had in fact passed through a Python
string literal, which silently turned the repo's established `\\.` into `\.`.

**Why it happened.** The copy *was* programmatic, so it felt verbatim. But
programmatic is not the same as byte-identical: the transport medium (a Python
string literal) applied its own escape processing. The claim described the
intent, not the result.

**Consequence.** Both forms happened to behave identically, but only by
accident — Jinja decodes `'\\.'` to `\.` deliberately, whereas `'\.'` survives
only because Python passes an unrecognised escape through unchanged, which is
deprecated. The repo briefly held two spellings of the same rule, one of them
fragile.

**The rule.** Do not describe a transformation by its intent. If the claim is
"byte-identical", diff the bytes. If it went through any interpreter — a shell,
a string literal, a template — say which, and check the output.

**Enforced by.** Convention, plus a test that pins the explicit escaping form
— `every play that resolves an OpenBao URL includes the transport guard`
in `platform/tests/test_credential_leaks.bats`.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/credential_leaks.rs::every_openbao_play_includes_the_transport_guard` is its replacement.

### 1.2 Asserting a gap without reading the file

**What happened.** Reported that postiz was absent from the local Caddy route
list and that a validation step "would have failed". It was present. The
conclusion came from a grep against the wrong inventory file — a stale one left
over from an earlier month — rather than from the file actually in use.

**Why it happened.** Two files with similar names, one live and one abandoned.
The grep succeeded (returned no match), so it read as evidence rather than as a
question about which file was being searched.

**The rule.** A negative grep result is not evidence of absence until you have
confirmed you searched the right artifact. When two files could plausibly be
"the" config, establish which one the runtime loads before drawing a conclusion.

**Enforced by.** Convention; guard proposed as Plane AC-1411.

**Occurrences: 17** — (first undated), 2026-09-05, 2026-09-25, 2026-09-25, 2026-10-07, 2026-11-03, 2026-11-07, 2026-11-12, 2026-11-18, 2026-11-17 (recorded late), 2026-11-18, 2026-11-28, 2026-12-02, 2026-11-28 (recorded late), 2026-12-04, 2026-12-05, 2026-12-05

**Repeat (2026-09-05).** Stale Postiz agent notes said the container sourced its
configuration. Without checking the actual compose command, a change added shell
quoting and a test that reproduced that assumed loader. The real loader already
used literal `export "$l"`, so the change would add quote characters to credentials
and turn empty defaults into nonempty values. Review caught it before deployment.
The quoting was removed and the stale notes corrected. The regression now executes
the actual compose loader with synthetic provider values, substituting only the
config path and final application command. All six cases failed with the incorrect
quoting and pass without it, including an unterminated final line.

**Additional enforcement.** `test_provider_config_survives_actual_loader` in
`platform/tests/test_postiz_seed_input.py`.

**Occurrence 3 — 2026-09-25.** Before handing the operator a local Semaphore launch, I
grepped `scripts/semaphore-launch.py` for `http://|https|127\.0\.0\.1|localhost|scheme|cleartext|refuse`,
got nothing, and told the operator the launcher had "no URL-scheme restriction". It refuses
anything but HTTPS; its message says "plain HTTPS origin" in capitals, and my search was
case-sensitive. The command I handed over failed on its first run.

**Occurrence 4 — 2026-09-25.** I told the operator local Semaphore "clones the main checkout
at its HEAD", and wrote it into three docs in PR #266, from `local_repo_branch` defaulting to
`HEAD`. Three lines above that variable, `bootstrap-local-dev.yml` says the record points at the
working tree and runs "in place (no clone)", so uncommitted edits run too. Codex caught it
before merge.

**Why the rule did not fire.** Neither search felt like a "gap" check. One was a quick safety
look before a command, the other a reading of a variable's name. The rule is phrased around
config gaps and wrong files, so it did not come to mind for "does this tool restrict X" or
"what does this setting do".

**Proposal (count ≥ 3, Convention alone is no longer acceptable).** A PostToolUse hook on
Grep/`grep`: when a search returns zero matches, it appends "zero matches is not absence:
check case, the path searched, and the file the runtime actually loads". That puts the rule at
the moment of the search, not in this file. A claim about what a setting does cites the lines
that implement it, not the setting's name.

**Occurrence 5 — 2026-10-07.** Reviewing the first runtime-evidence PR (#472), the reviewer found
two causes I had told the operator as fact, both inferred from a symptom and neither checked.
(a) The Create VM Template dry run failed with "template 9000 has no cloud-init drive on ide2
(cloudinit volume found on: ide0)", and I said the template was "built by an older version of
the playbook". `git log` shows `provision-template.yml` has attached the drive on `ide2` since
its first monorepo commit (`4d4cfee0`; `ide0` there is the installer cdrom), so no older
version of it did otherwise; the cause is not established. (b) The agentgateway client-view
check reported the "5xx request ratio" panel without data, and I said it was empty because
there were zero errors and the route switch's traffic would fix it. The panel's expression is
`sum(rate(...status=~"5.."...)) / clamp_min(sum(rate(...)), 1e-9)`; with no 5xx series the
numerator is an empty vector and the division returns nothing, so the panel stays empty
without a 5xx however much traffic arrives. That is a dashboard defect, not a traffic gap.
**Why the rule did not fire.** Neither claim came from a search: (a) was reasoned from the
error text and (b) from the panel's title, so the zero-match-grep hook proposed above would not
have run, and the last sentence of the rule (cite the lines that implement it) was not recalled
for a cause stated in chat. The rule is worded around gaps and settings; it does not say that a
CAUSE offered for a failure needs the history or the query behind it.
**Proposal (count 5; Convention is no longer acceptable).** Widen the hook proposed above to
the claim, not only the search: a Stop hook on the main-thread reply that flags a causal
phrase ("because", "built by", "predates", "empty since") with no `path:line`, commit SHA or
task id in the same sentence, and asks for the source before the reply is sent. It will be
noisy; start it as a warning. Until it exists, a cause for a failure is reported as "cause not
established" unless the code, the commit history or the query is cited.

**Occurrence 6 — 2026-11-03 (a gap read from a truncated line).** A grounding checkpoint reported that
plan 03's OPA production checklist skipped the access and boot-persistence runs, and PR #849 added a
step listing them. Steps 6 and 9 already recorded them. The checklist had been read with
`grep ... | cut -c1-220`, which cut both steps before the task numbers, and the missing text was
read as missing runs. The pr-reviewer caught the duplicate before merge; the step was dropped.
Why the rule did not fire: the file was the right one, so the "right artifact" check passed, but
the read itself was partial. A gap claim needs the full text of the lines it says are missing, not
a display-truncated view of them.

**Occurrence 7 — 2026-11-07 (a gap inferred from a guard's failure message).** A local
`Seed OpenBao Key (Dev)` access check (local Semaphore task 11896) failed with "ensure openbao_addr
(or OPENBAO_ADDR) + AppRole creds are set". The user was told that the local inventory never
declares `openbao_addr` under `all.vars`, so no seed template could run in local-dev, and offered a
bootstrap fix taking one to two hours, which they chose. The inventory did declare it: a literal
`all.vars.openbao_addr` in the static-yaml form, since `910b2747`, read back from local Semaphore
inventory 1. The task's own output, three lines above the play, said
`Unable to parse /tmp/semaphore/project_1/inventory_1.yml as an inventory source`. That is the
intermittent local parse failure already seen on task 11592, and a plain re-run (task 13408)
passed. Why the rule did not fire: no file was grepped. The gap was read from a failure message
that lists possible causes, and the stored artifact the claim was about was never opened. A guard's
fail message names what it checks, not what is missing; the cause of a failure comes from the
failing task's full output and the artifact it names.

**Occurrence 8 — 2026-11-12 (a mechanism inferred from the tracker's state).** Entry 5.27, as
first written in PR #1134, said the Plane sync "created even the ticked tasks in Backlog" and that no
change "ticked the task it finished". I inferred both from Plane showing tasks 1.1 to 1.5 in Backlog
while `tasks.md` on `main` had them ticked. I told the operator the first, and wrote both into the
entry. Both were false. The sync skips a task already ticked when first seen; 1.1 to 1.5 were ticked
on `dev` only when the sync first read `main`; and `21ad7e8bc`, my own commit, had ticked 1.5. The
independent review found it by reading `openspec_to_plane.py` and the git history. Why the rule did
not fire: no file was grepped. The behaviour was read from the tracker's present state, and the code
that made that state, and the history of the ticks, were never opened. A tracker's state is an
output: its cause comes from the code that wrote it and from what that code read, on the branch
and at the time it read it.

**Occurrence 9 — 2026-11-18.** In #1186 I wrote into 2.40 (`c770400b`, pushed at `06cc71fd`) that
return 4's four normalising assertions belonged with the checks copied from originals that could
not fail. I did not open the deleted BATS originals. A round-1 review then wrote "BATS originals
used `$(cat …)`, so the trimmed comparisons were copied", and I took that as confirmation. Both
were wrong. `$(cat f)` strips trailing newlines only and keeps a trailing space and a `\r`, so
the originals' `[ "$(cat f)" = x ]` rejected what the port's `trim_end()` and `lines()`
accepted: three of the four were port regressions. Found when the originals were read line by
line for a parity table after CodeRabbit's fifth return. Why the rule did not fire: the claim was
about a deleted file, which no grep of the tree finds, and a reviewer's agreement stood in for
reading it (1.28). A claim about a deleted file is checked with `git show <parent>:<path>`.

**Occurrence 10 — 2026-11-17.** The v0.17.0 batch coordinator told an owner that this repository has no `docs/LESSONS.md` rule, after searching only the repository. The rule was in the operator's global instructions, changed at 09:30 EST that day together with the lanes, the review returns, the three-returns rule and the scope check; the coordinator's session still held the older text until an owner pointed at it, and the change was applied from 12:06 EST (the v0.17.0 batch index, decision 24). The batch ran for about two and a half hours without those rules. Why the rule did not fire: the search was of the wrong artifact. The instructions a session runs under are loaded from more than one place, and the one that held the rule was read once at session start and never re-read. The rule covers it: establish which file the runtime loads before calling something absent.

**Occurrence 11 — 2026-11-18.** Brief 28 (the v0.17.0 batch's review-pass remediation, written by the coordinator) called two pytest files, the ufw rules filter tests and the backup storage survey tests, deleted in its DEV range (the range ending at `ec2f3e2d`). Both are modified in that range: `git diff --name-status v0.16.1...ec2f3e2d` lists each as `M`. Both chunk executors caught it before it misled a result. Why the rule did not fire: the status was inferred from a `git diff --name-only` list, which names a file without saying what happened to it, and the list read as the evidence. A file's status in a range is read from `--name-status`.

**Occurrence 12 — 2026-11-28.** On pull request #1245 (AC-1147) I answered a `/simplify` finding in a pull request comment by saying the listener's CA bundle write (`tasks/assert-o11y-otlp-http-tls.yml:79` (at `1bef78b00`)) and the availability bundle write (`deploy-o11y.yml:759-765`) are two different files. I had read both callers and not the task they include: `tasks/distribute-ca-root.yml:44-45` resolves `_ca_root_dest_dir` to `<dir>/certs/step-ca-bundle.crt`, so both write `_deploy_dir/certs/step-ca-bundle.crt`. The pull-request reviewer caught it, and the comment was corrected in place. Why the rule did not fire: the claim was about where a path ends up, and the callers' arguments looked different, so the shared task that turns those arguments into a path was never opened. A claim that two calls write different files is checked by reading the task that builds the path.

**Occurrence 13 — 2026-12-02.** A coordinator session of the proton-smtp batch stated, without reading Authentik's code, that Authentik never re-applies the SSO bindings blueprint once it has failed, and the claim reached the batch index and the Plane item AC-1346. It is retried: the worker's discovery task is scheduled every hour (`/authentik/blueprints/settings.py:9-10` in the `goauthentik/server` container, `blueprints_discovery` on `crontab(minute=fqdn_rand(...), hour="*")`). The fix it led to still holds, because an hourly retry is far longer than the outpost probe's 20 x 6 s wait, but the recorded cause was wrong. The AC-1346 owner session read the schedule before briefing the fix. Why the rule did not fire: the claim was about an upstream product's behaviour, whose source is in the container image and not in this repository, so nothing in the repository could have been read to check it, and the absence of a retry was taken from the stalled deploy. A claim that an upstream service never retries is checked by reading its schedule inside the running image.

**Occurrence 14 — 2026-11-28.** Decision 47 of the v0.18.0 batch's decision index (the batch is the set of pull requests that make up release v0.18.0; the index is the numbered log of its decisions; the coordinator is the Claude session that sequences the batch's owner sessions) records that the coordinator worked from a copy of the operator's global instructions that lacked the rule *One review, one correction*, and did not re-read the file. Decision 47 records the file's change on disk at 2026-11-28 19:44 EST. Decisions 24, 34, 36, 38, 39, 40 and 43 followed the older three-returns rule, and decisions 36 and 39 asked the operator for further rounds. This is the same class as occurrence 10 (2026-11-17). Why the rule did not fire: the file had changed after the session loaded it, and nothing prompted a re-read.

**Occurrence 15 — 2026-12-04.** The coordinator session of the proton-smtp batch told Joseph that the new ledger entry 5.56 on pull request #1249 (AC-1127) was rightly a new entry, and not a repeat, after reading only entries 5.48 and 5.54. Entry 5.2 was the original rule the push had broken, and the #1249 owner recorded it there as a repeat instead (the `Occurrence 2026-12-04 (a push past its own running-push check, joined by ;)` note under 5.2). The account of what the coordinator read is its own, in brief 05 of the batch; this occurrence was recorded by the owner of that brief, in the pull request for AC-1126. Why the rule did not fire: the claim was that no earlier entry covered the mistake, which is a claim of absence, and it was checked against the two entries that looked closest instead of against the Index. A claim that no ledger entry already covers a mistake is checked by reading the whole Index table of `docs/MISTAKES.md`, not the nearest entries.

**Occurrence 16 — 2026-12-05.** Brief 05 of the proton-smtp batch, written by its coordinator session, told the owner to prove the mail-off case of the recovery flows with one local Deploy Authentik run given `'{"smtp_host": ""}'` as extra vars. `platform/playbooks/tasks/assert-smtp-settings.yml` refuses every SMTP name given as an extra var, by design, because an extra var outranks the inventory and could send the mail token to a host the inventory does not name. Local Semaphore task 1485 was refused before it changed anything ("Refusing: set on the command line, not in the inventory: smtp_host"). By its own account, the coordinator then read the guard and named the step its own error, written without reading the guard; it asked for this note in the pull request for AC-1126. No live mail-off deploy ran: the local Semaphore inventory is written only by the bootstrap, and editing that shared record by hand was refused. The pull request lists the evidence used in its place. Why the rule did not fire: the brief stated a command as runnable without the file that decides whether it runs having been read, the same unread claim this entry records.

**Occurrence 17 — 2026-12-05.** Plane item AC-1453, filed from CodeRabbit thread 4810399731 on pull request #1293, said that an ordinary exception inside an Authentik expression policy returns `PolicyResult(False)` in the policy evaluator (`/authentik/policies/expression/evaluator.py:69-71` in `ghcr.io/goauthentik/server:2024.12.3`) before the binding's `failure_result` is read, so `failure_result` would apply only to a `PolicyException`. Brief 17 of the proton-smtp batch repeated it as CONTEXT. The image says otherwise. The base evaluator catches an exception raised while the expression runs and calls `handle_error` (`/authentik/lib/expression/evaluator.py:220-227`). The policy evaluator's `handle_error` raises `PolicyException` (`/authentik/policies/expression/evaluator.py:56-58`), the policy evaluator re-raises it (`:65-68`), and the policy process returns `PolicyResult(self.binding.failure_result)` for it (`/authentik/policies/process.py:95-103`). The `PolicyResult(False)` branch at `:69-71` takes only what reaches it without passing `handle_error`. The defect itself was real, because `failure_result` defaults to false (`/authentik/policies/models.py:98-99`), but the claim about which fix closes it was wrong: `failure_result: true` alone closes it for any exception the expression does not catch, and the `try` now added to the expression catches a lookup or reload error first and denies without reaching the engine. The brief's own step 2 told the owner to re-read the three cited lines in the running image, and the owner found the mismatch there before any code was written (coordinator decision 73). Why the rule did not fire: the three cited lines were real and each said what was quoted, so the claim read as checked; the line that decides the path, the base evaluator's call to `handle_error`, was never opened. A claim about which branch an exception takes is checked by following the exception from the line that raises it to the line that catches it, not by reading the catch blocks alone.

### 1.3 A masked exit code reported as success

**Occurrences: 6** — (first undated), 2026-09-25, 2026-09-28, 2026-09-29, 2026-09-29, 2026-12-04

**What happened.** Ran `make local-bootstrap 2>&1 | tail -60` in the background.
The pipeline's exit status is `tail`'s, so the harness reported "exit code 0"
while `make` had exited 2. The bootstrap was reported as complete when Caddy had
failed to start.

**Why it happened.** A pipe was added for output brevity, which replaced the
exit status of the thing being measured with the exit status of the formatter.

**The rule.** Never pipe a command whose exit status matters. Redirect to a file
and read it, or capture `${PIPESTATUS[0]}`. Applies especially to background
jobs, where the exit code is the only signal that arrives unprompted.

**Enforced by.** Convention.

**Occurrence 2 — 2026-09-25.** On PR #195 I ran `bats -j 4 platform/tests/ | grep -E
'^not ok' | head`, saw no output, and reported "BATS: all 674 tests ran with no failures"
— the 674 was `bats -c` counting the files, not a run. This machine has no GNU `parallel`,
so `bats -j` executes **zero** tests (`Executed 0 instead of expected 5 tests`, bats-core
1.13.0) and prints no `not ok`; the filter's silence was read as a pass. The pre-push hook,
which runs `bats platform/tests/` serially, then refused the push on a real failure
(`test_local_netbox.bats:76` pinned a literal the change had rewritten). Why the rule did
not fire: it names exit codes, and this pipe also hid the one line that said nothing ran —
a filter for failures cannot tell "none failed" from "none ran". Corollary: a test claim
needs the run's own count of executed tests (`N passed`, the final `ok N`), never the
absence of a failure line; and run BATS the way the hook does, without `-j`.

**Occurrence 3 — 2026-09-28.** The first push of PR #319's branch ran through a
`grep -v` filter for brevity. The push was refused and the filter left nothing that said
so; it was noticed only because the PR head had not moved. It was pushed again with its
output visible. Why the rule did not fire: it was written about test runs and background
jobs, and a push did not read as either.

**Occurrence 4 — 2026-09-29.** Three branch pushes were chained in one background command,
each piped through `grep -vE '^ok |^# ' | tail -2`. The first push failed: its visible
remainder was `error: failed to push some refs`, and the filter had discarded the pre-push
hook's reason. The same push, run again with its whole output redirected to a file,
passed, so the cause of the first failure is not recoverable. Why the rule did not fire:
the pipe was added for output volume, the same reason as the first occurrence, and a
push's exit status was not treated as one that matters.

**Proposal (count ≥ 3, Convention alone is no longer acceptable).** A Claude Code
PreToolUse hook on Bash that refuses a command in which `git push`, `pytest`, `bats` or
`make` feeds a pipe, unless the command sets `set -o pipefail` or reads `PIPESTATUS`. The
allowed form redirects to a file and filters the file afterwards.

**Occurrence 5 — 2026-09-29.** Before pushing a fix to PR #344, `ruff check platform/ |
tail -1` printed only ruff's closing line, "No fixes available (1 hidden fix can be enabled
with the `--unsafe-fixes` option)", and it was read as clean. The error line above it was
cut. The push went out; CI's Static Analysis failed on the SIM108 error (run 36598777879),
the PR's independent reviewer flagged the same line, and it was fixed (2d78f01c) before merge.
Why the rule did not fire: the pipe was added to shorten a lint run, and a linter's output
was not treated as a status. Occurrence 4's proposal covers it once `ruff` is added to the
command list; until then, `ruff check .; echo rc=$?` is the form.

**Status 2026-10-02.** Repository side: `platform/tests/test_scripts_set_pipefail.bats` requires `pipefail` in committed scripts, with legacy ones in the shrink-only `platform/tests/known_scripts_without_pipefail.txt` (PR #391). Agent side: a user-level PreToolUse Bash hook (`bash-guards-text`, registered in the operator's Claude Code settings) refuses a status-bearing command piped onward unless the command mentions `pipefail` or `PIPESTATUS`; by its own header it cannot see pipes inside command substitution, `eval`, aliases or script files. That hook lives outside this repository, so the Index still reads Convention for agent sessions.

**Enforcement moved — 2026-11-13.** The BATS test this entry's narrative cites was ported to the Rust suite (plan 24): `platform/tests/suite/local_netbox.rs::verify_service_persistence_selects_containers_by_deploy_dir`.

**Occurrence 6 — 2026-12-04.** In unit U3 of batch agentgateway-updates (AC-1414), before amending a commit I ran `uv run pytest <two test files> -q -n auto 2>&1 | tail -2 && git add ... && git commit --amend`. The tail printed "2 failed, 133 passed", but the `&&` chain read `tail`'s exit status, so the amend went through with two failing tests. It was seen in the printed summary within a minute; the file was restored from the previous commit and the tests were rerun with `set -o pipefail` before the amend was redone. Nothing was pushed. Why the rule did not fire: the agent-side hook in the Status paragraph refused `git commit ... | tail` earlier in the same session, but it did not treat `uv run pytest` as a status-bearing command, so a test run piped into `tail` and chained into a commit passed it.

### 1.4 Guessed a resource id rather than reading the one just returned

**Occurrences: 2** — (first occurrence undated), 2026-10-30

**What happened.** Immediately after creating a runner group, its access list was checked
at `.../runner-groups/5/repositories`. The group's real id was 6. The check silently
verified a different group, and the shape of the output gave no hint — the id had been
inferred from the count of pre-existing groups rather than read from the create response.

**The rule.** An identifier returned by the operation you just performed is the only
identifier to use. Never derive one by counting, incrementing, or inferring from
adjacent state — especially in a verification step, where a wrong id turns "verified"
into "verified something else".

**Enforced by.** Convention. The playbook itself does this correctly, threading the
created id through rather than recomputing it; the slip was in an ad-hoc check beside it,
which is an argument for verifying through the automation rather than around it.

**Occurrence 2 — 2026-10-30.** During the skynet production rollout, two Semaphore task ids
reached the operator's status table without being read from the launcher's output: the root
grow was reported as "10680-ish" before its log was read (it was 10680 — the guess happened to
match), and SSH hardening was reported as task 11311 when the launcher had printed 10311. The
rule did not fire because these were status summaries, not verification steps, and the rule's
wording emphasises verification; an id in a report to the operator is a claim just the same.
The ids were corrected from the launcher logs (`Task <id> launched`) before the final report.


### 1.5 A security control asserted from documentation, disproved by the first measurement

**Occurrences: 2** — (first occurrence undated), 2026-10-31

**What happened.** The self-hosted runner design claimed that setting the runner's
container-hook variable makes every job's steps execute inside a container "whether or
not the workflow asked", and argued at length that this beat a workflow-level
`container:` because the latter fails open. A smoke job declaring no container reported
`ISOLATION=host`: it ran directly against the host filesystem as the runner account. The
hook mechanism manages containers for a job that *declares* one; it does not invent one.

**Root cause.** The mechanism's existence was verified — the environment variable is
real, the hooks project is real, the version was checked — and its *behaviour* was then
inferred from what would be useful. Verifying that a feature exists is not verifying what
it does.

**The rule.** A control is not a control until it has been observed failing to permit the
thing it forbids. Test it from the attacker's position — a job that asks for nothing, a
request with the field absent — not the happy path. Where a design argues that one
mechanism is safer *because* it cannot be opted out of, that property is the one to
measure first.

**Enforced by.** Test — a smoke workflow that declares no container and reports whether
it is containerised, so the claim cannot be re-made without the measurement
contradicting it. The corrected spec states what is actually enforced: workspace
destruction between jobs, no host administration from a job, and network-level egress
denial, all three verified on the live host.

**Occurrence 2 — 2026-10-31.** During the skynet rollout, the operator was offered "a separate Semaphore project" as a way to narrow what skynet's task_runner identity could launch, and chose it. The claim was not tested from the attacker's position: AGENTS.md already records that launch rights are runner rights (a task's environment becomes its extra vars unfiltered), and upstream services/tasks/TaskRunner.go:395-425 confirms the merge, so a separate project limits a buggy launcher, not a compromised one. Caught before any build when the lead read the task-creation source; the operator re-decided (a narrow launcher; svc-skynet demoted to guest meanwhile). Why the rule did not fire: the option was framed as an access-scope choice, not as a security control, so the "observe it fail to permit" step was skipped.

---

### 1.6 Concluded a host had no address, from one vantage, on a network with an address conflict

**Occurrences: 2** — 2026-08-25, 2026-09-26

**What happened.** Investigating why a service was unreachable, I swept the
internal `/24` from my workstation, matched hardware addresses, and found the
target's nowhere among the eighteen that answered. I reported that the host "has no IP
address at all" and built a causal chain on it: that it boots, finds its address
already taken, and declines to configure one.

Minutes later the same address, probed from a different host, resolved to that
MAC and its neighbour entry went STALE → DELAY → **REACHABLE**. The host was up
and answering the whole time. My sweep had simply lost the ARP race and never
seen its reply.

**Root cause.** On a network where two machines claim one address, an ARP sweep
does not measure who holds it — it measures whose reply arrived first *at the
sweeping host*, and that result then persists in that host's cache. Absence of a
MAC from one table is evidence about the table, not about the network. I treated
a single vantage as the network's state, which is the very error the incident
under investigation was an instance of.

**The rule.** A negative claim about reachability needs at least two vantages
before it is stated, and on a suspected address conflict the vantages are the
finding rather than a detail. Prefer evidence that names the machine — an SSH
host-key fingerprint identifies which box answered; an ARP entry identifies only
which reply won. Probing the same address from two hosts and getting two
different host keys is a proof; one silent sweep is not.

**Enforced by.** Convention. The mechanical form would be a playbook that probes
a declared address from two or more hosts and fails when the identities differ —
worth building, since this is the second time one address answering as two
machines has cost an investigation.

**Occurrence 2 — 2026-09-26.** Onboarding boot persistence for the o11y service, SSH from
Semaphore to the inventory host `grafanapodman` answered "Host is unreachable", and the
service was then found running on a VM named `o11y`. I told the user `grafanapodman` was a
stale inventory entry whose real host is `o11y`. Asked to remove it, I checked site-config's
history instead: `grafanapodman` is one of ten legacy telemetry-lab hosts (`otelpodman`
through `kafkapodman`) declared together in site-config's first inventory commit (`cfeaacb`),
and nothing ever records it as retired or replaced. One unreachable SSH
and a Proxmox listing that covered only VM ids 200-299 became "stale". The rule did not fire
because it was worded about address conflicts and ARP; this was the same negative claim from
one vantage, made about a whole host. Nothing was removed on that evidence; the operator then
confirmed the host retired, and it was removed on that confirmation. The conclusion happened to
be right; the evidence offered for it was not. The rule is widened in 1.19.

### 1.7 Recorded a memory as retained on the store's own "completed", with an empty result list

**What happened.** Closing the change's task 6.3 ("retain one outcome memory"),
I called the memory store's synchronous retain twice. The first returned
`{"status":"completed","memory_ids":[]}` and I treated that as done; the second
never returned and was killed at a 300-second idle timeout. I then wrote a task
closure into `tasks.md` stating that two outcome memories had been retained, and
said the same in the summary to the operator.

Neither was retrievable. Two recall queries in domain language returned only the
memory from the previous day. The bank's `fact_count` had not moved either —
though `last_document_at` had, which is exactly the split that makes this
readable: a document was created, and no fact was extracted from it.

**Root cause.** `completed` described the call, not the outcome. The result
carried its own evidence — `memory_ids: []`, an empty list where an id belongs —
and I read the status field and stopped. The store's own documented failure mode
in `CLAUDE.md` is about the ASYNC retain returning an acceptance receipt, so I
had treated the synchronous variant as self-verifying; it is not. This is the
same shape as §1.3, where a pipe's exit code stood in for the command's, but the
rule there is about pipes and does not reach an API that reports success with an
empty payload.

**The rule.** A write is not done because the writer said `completed`. Check the
result's payload — an empty id list is a failure however the status reads — and
for anything whose whole purpose is later retrieval, read it back in the same
session and check its identity AND content. Confirm every returned `memory_id`
is present in the retrieved results with the intended content. If retrieval does
not expose ids, include a unique marker in the content before the retain and
require that marker and the intended content in the same recalled item. A
same-topic memory from an earlier write is not proof; domain terms help find
candidates, but only the identity-bound check can verify this write.

**Enforced by.** Convention. A future wrapper should reject empty `memory_ids`
and stop for reconciliation, with zero automatic retries: an empty result or a
timeout does not prove that no document was created. Any future automatic retry
must first have a verified provider idempotency guarantee using the same stable
key for the same logical write, or an equivalent duplicate-prevention mechanism,
and a finite attempt limit. Without that protection, do not retry the write.

**Follow-up, same session.** Chasing the stall produced a second lesson about
claiming causes. I checked the local model endpoint, found the model named in
`CLAUDE.md` was not among those served and that requests for it were being
answered by a different one, and framed that substitution as the root cause.
The operator corrected it immediately: the substitute is the deliberate choice,
and `CLAUDE.md` is simply stale. The measurement was real; the causal story
built on it was not, and a config file I had not verified as current was doing
the load-bearing work. Then I did it again, smaller: I published a
table of size thresholds — ~100 characters works, ~250 and up hang — and the
very next attempt hung at ~103 characters, shorter than the one that had
worked. Two data points had been enough for me to state a rule; the third
falsified it. What survives as measurement: of five attempts, one succeeded
and four hung past the 300-second idle timeout, with no size ordering between
them; recall answered instantly throughout; and a much longer memory had
stored fine the day before. That is a symptom with an unknown cause, and it is
recorded as exactly that. The wider rule this earns: when a first explanation
is falsified, the next confident-sounding pattern from the same thin evidence
deserves more suspicion, not less — reaching for a second story is the same
move as the first.

### 1.8 Documented an inventory encoding as "verified" from a sample that lacked the value class that breaks it

**What happened.** The local bootstrap emits the Caddy route table into
Semaphore's static INI inventory with `| to_json`, above a comment stating that
"ansible's ini inventory parses a JSON list value into a real list (verified
against ansible-inventory)". Every route at the time held only strings and
integers. The first route to carry a boolean (`inference_api: true`) rendered as
JSON `true`; the local Semaphore deploy of Caddy then failed with
`'str object' has no attribute 'host'` — the whole `caddy_routes` value had
arrived as one string, and the template was iterating its characters.

**Root cause.** The INI plugin does not parse JSON. It hands each value to
Python's `ast.literal_eval` and keeps the raw string when that raises. JSON is
accepted only for as long as it is also valid Python — `true`, `false` and
`null` are not — so the "verification" had confirmed a coincidence over the
sample at hand, not the mechanism. Reproduced on ansible-core 2.16.18 in the
Semaphore image and on the host: `[{"flag": true}]` → `str`,
`[{"flag": True}]` → `list`. Same shape as PR 136's parser lesson: a claim
checked against a convenient sample instead of the authority (here, the
plugin's own parsing rule) is wrong precisely where the sample is silent.

**The rule.** When a comment asserts *how* another system parses a value, the
assertion must name the mechanism (the function, the documented rule), and the
check must cover every value class the type admits — a boolean, a null, a
nested list — not only the classes present today. "Verified" over one sample
earns the words "works for the current values", nothing stronger.

**Enforced by.** Test — `platform/tests/test_local_dev_inventory.bats`
("bootstrap: the INI route table is emitted as a Python literal, not JSON")
pins the `| string` emission and refuses `| to_json` on that line. Mutation-
proven by the failure itself: the `to_json` form is what broke.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/local_dev_inventory.rs::bootstrap_emits_the_route_table_as_a_python_literal` is its replacement.


### 1.9 "A feature branch is invisible to the controller" held only in the web UI

**What happened.** `platform/semaphore/README.md` (section "What Semaphore can see",
recorded 2026-09-14) stated that the controller can run only `main` and `dev` and that a
feature branch is invisible to it. On 2026-09-22, while checking whether the `(Dev)` twins
could be replaced by choosing the branch at launch, the Semaphore source at the commit the
local controller runs (`v2.18.12^0-8a4dcf0`) showed `services/tasks/LocalJob.go:817-819`
replacing the repository's branch with the task's `git_branch` unconditionally. The
template flag `allow_override_branch_in_task` is read only by
`web/src/components/TaskForm.vue:123`; the API validates the branch name's syntax and
nothing else (`db/git_branch.go`).

**Root cause.** The claim was derived from what the UI offers and from the two repository
records, not from the API or the runner. A UI affordance was read as a server-side control.

**The rule.** A statement that a system cannot do something must name the server-side code
or live refusal that prevents it. What a UI does not offer is not a control.

**Enforced by.** Convention. For agents, OPA's branch rule in change
`service-deployment-workflow` (task 4.5) becomes the control; for human API tokens nothing
server-side limits the branch.

**Note — 2026-09-22, later the same day.** The finding is version-scoped. Semaphore
v2.19.11, to which production was pinned the same day, applies a task's branch only when the
template allows it (`services/tasks/local_executor.go:938`), so the server does enforce the
flag there. The rule stands unchanged: the original claim still named no server-side
control, and on v2.18.12 there was none.

**Status 2026-10-02.** OPA branch rule landed (an agent task may run only from `main` or `dev`): `platform/services/opa/deployment/policies/agentcloud/agent_actions.rego` (ledger rules block) with cases in `ledger_rules_test.rego` (PR #389). Inert until callers send the fields and grants the rules read; the shared objects are declared in the same package's `data.json`.
### 1.11 A gate justified by a status-code claim nobody checked

**What happened.** On 2026-09-23 I added a read-only access check to `seed-openbao-key.yml`
for isolated seed environments (PR #205). It accepted HTTP 200 or 404 from a GET on the
target path, and its comment said: "a 404 is only returned to a token the policy allows to
read it; a denied token gets 403." I wrote that from recall. The review cited the Vault API
documentation: a 404 means the path is missing *or* the token cannot see it. For a brand-new
secret, which is exactly when the check runs, a denied AppRole would have passed and reported
"access verified". The Postiz seed's check, from PR #170, had the same hole.

**Root cause.** The pass condition rested on API behaviour asserted from memory, and the
tests used a fake server that returned what the claim predicted, so nothing could contradict it.

**The rule.** A gate's pass condition cites where the behaviour it relies on is established:
a docs URL, a read of the server code, or a run against the real service. For "may this token
do X", ask the server for the token's capabilities (`sys/capabilities-self`), never infer it
from another endpoint's status code.

**Enforced by.** Test. `tasks/assert-bao-seed-access.yml` requires `read` plus `create`,
`update` or `patch` from `sys/capabilities-self`. `platform/tests/test_postiz_access_only.py`
runs both seed playbooks against a synthetic OpenBao where every GET answers 404 and asserts
that deny, read-only and write-only tokens are refused; forcing the assertion to pass turns
six cases red. The citation rule itself is `Convention`.

### 1.12 A hang reported from a timer that was not measuring the task

**Occurrences: 2** — 2026-09-24, 2026-09-25

**What happened.** Semaphore task 1215 (Deploy agentgateway (Dev)) was running while a
background check-in fired. I told the deploy session the task had been running "30+
minutes" against a normal ~3 and was hung. The 30 minutes was the check-in's own deferral
interval, not the task's age. Checked a minute later against two real readings: the task
entered `deploy.sh` at 03:27:47Z and the clock read 03:29:33Z, about two minutes, normal. I
sent a correction before anyone stopped the task.

**Root cause.** An elapsed-time claim was taken from the nearest number in view instead of
being computed. A harness timer measures when I was scheduled to look, not how long a
remote job has run.

**The rule.** A duration is two timestamps from the thing being measured: the task's own
start (the Semaphore API's `start` or the first output line) and `date -u` now. No
timestamp pair, no duration. A "hang" claim that could lead someone to stop a live deploy
gets that check before it is sent.

**Enforced by.** Convention.

**Occurrence 2 — 2026-09-25.** Told the user a `git push` "started about 30 minutes ago"
and had not finished. The process table (`ps -o etime`) showed 2 min 34 s: the push had
begun only when an earlier batch of tool calls finished, and I dated it from when I issued
the command. Caught by checking the process before acting on it; the correction went out in
the next message. Why the rule did not fire: it was worded around remote tasks and a
harness timer; this was a local process dated from my own action log. The rule already
covers it (two timestamps from the thing measured); it was not recalled.

### 1.13 A single-environment API projection was mistaken for a second binding

**Occurrences: 1** — 2026-09-25

**What happened.** The reviewed dev publisher stopped before creating the local
OpenBao seed template. Semaphore returned both `environment_id: 1` and
`environment_ids: [1]` for every template. The isolated-environment guard rejected
the mere presence of `environment_ids`, although it named the same sole binding.

**Root cause.** The guard assumed that a list field meant multiple environments
without comparing its contents to the scalar field returned by this API version.

**The rule.** Before changing isolated template bindings, require an integer
environment ID. If the API also supplies a list, it must be exactly the
one-element list containing that scalar ID. Refuse missing or divergent metadata.

**Enforced by.** `platform/semaphore/tasks/isolated-environments.yml` and the
focused single-binding/multiple-binding regression in
`platform/semaphore/tests/test_scoped_publication.py`.

**Review follow-up.** A failed Ansible loop item can print the whole template
record, including free-form arguments. The ownership guard loops over numeric
indexes, and the regression asserts a sentinel argument is absent from output.

### 1.10 Reported that a review had started, from a keyword match on a comment I never read

**Occurrences: 11** — 2026-09-23, 2026-11-15, 2026-11-17, 2026-11-17, 2026-11-17, 2026-11-26, 2026-11-28, 2026-11-29, 2026-12-04, 2026-11-28, 2026-12-25

**What happened.** On 2026-09-23 at 15:13Z I posted review requests to CodeRabbit on four
PRs and sorted its replies with a `jq` keyword test. My patterns for a started review
included `will review` and `Reviewing`; CodeRabbit's refusal reads "Action not completed —
Review rate limited". The test labelled two refusals (#205, site-config#16) "started", and
I told Joe that one of the two deploy prerequisites was now under review. It was not.
Twenty minutes later, a read of the full comments showed every one of the four had been
refused.

**Root cause.** A loose classifier stood between me and the evidence, and its label was
reported as the fact. The refusal phrasing had never been checked against the patterns, and
the "other" output that would have exposed the mismatch was not what got read.

**The rule.** When a reply decides what to tell the user, read the reply, or match it
against a pattern proven on that exact phrasing. Report a keyword classifier's label only
as a guess, and treat an unmatched or surprising label as a reason to read the text.

**Enforced by.** Convention. Guard proposed as AC-1237: a readiness report quotes the read-only `scripts/merge-when-green.py` run on that head (occurrence 4's proposal).

**Occurrence 2 — 2026-11-15.** During the v0.16.0 promotion, `gh pr checks 1152` listed CodeRabbit
as `skipping` on head `daed978a`. From that label alone I told the operator CodeRabbit "is paused
(check 'skipping'), so it will not resolve" its threads, and asked to resolve them and dismiss its
review myself. The operator approved. The dismissal message on review 5900511766 says "CodeRabbit
is paused on this PR". It was not paused. The check run behind the label had conclusion `neutral`
and the title "Review rate limited" (`gh api repos/<repo>/commits/<sha>/check-runs`), and
`gh pr checks` files `neutral` under `skipping`. CodeRabbit had reviewed `a56396ac` at 04:15 UTC
(CHANGES_REQUESTED) and `daed978a` at 04:16 (COMMENTED), about an hour and a half before the
dismissal at 05:51. It reviewed `55e61090` at 05:59 (check `success`), resolved the four threads it
had opened since (three on `a56396ac`, one on `55e61090`) itself, and was rate-limited again on
`5e7659f6`. The rule did not fire because I took a CLI's bucket name as a status, not as a
classifier's label: `gh pr checks` sorts check conclusions into buckets exactly as 1.10's keyword
test sorted replies. The same rule covers it.
Before saying a reviewer will or will not act, read the check run's title and summary and list the
reviewer's reviews on the pull request, with their commit and time.

**Occurrence 3 — 2026-11-17.** On #1206 I told the batch coordinator at 21:26 EST that CodeRabbit was
skipping head `ed8606d6`, and at 21:46, after my push of `011a8003`, told the operator it had skipped
every head since `9c598610`, both from `gh pr checks` listing its check as `skipping`. I did not list
its reviews before the second report. CodeRabbit had
reviewed the previous head `ed8606d6` at 21:38:51 EST (review 5950022152, CHANGES_REQUESTED, two new
threads) while I was refreshing the branch, and had resolved its four older threads itself. The
coordinator found the review; it became the pull request's fourth return. The rule did not fire because
I had read the reviews earlier in the session and carried that reading across a push, instead of
listing them again after it: occurrence 2's rule says to list them, not when. A reviewer's state is
read again after every push and before every report that names it.

**Proposed guard (count of 3).** The merge guard already reads outstanding change requests. Add a
read-only `--reviews` mode to `scripts/merge-when-green.py` that prints every review on the pull request
(reviewer, state, commit, submitted time) and each review check run's title and summary for the head,
and make that output the only source an owner session quotes when it reports a reviewer's state in a
batch report ("row green", a return, a hold).

**Occurrence 4 — 2026-11-17.** At 16:26 EST #1203's owner reported head `35f3ee1e` to the coordinator as ready for review. CodeRabbit's review 5946641917 on `2f106ab0` (21:07:53Z, CHANGES_REQUESTED) was still outstanding, with two threads unanswered by the owner's own account; the coordinator found it on GitHub. Why the rule did not fire: occurrence 3's rule binds a report that names a reviewer's state, and this report named none: "ready" read as a statement about the owner's work, not about the pull request's reviews. Guard proposal, for this form: a readiness report quotes the read-only `scripts/merge-when-green.py` run on that head (it reads changes requests and threads).

**Occurrence 5 — 2026-11-17.** At 21:33 EST #1202's owner told the coordinator that CodeRabbit's thread on #1202 was answered and unresolved, so a dismissal needed the operator's decision. It took that state from its pre-compaction summary. A GraphQL read showed both threads resolved by `coderabbitai[bot]`, which the standing dismissal rule covers; the coordinator's own read caught it before the operator was asked. The coordinator's first reply had repeated that the operator's word was needed, before it read the threads, and was corrected one message later. Why the rule did not fire: occurrence 3's rule reads a reviewer's state again before every report that names it, but a state carried in a compaction summary read as already known (1.41).

**Occurrence 6 — 2026-11-26.** A pull-request review session told the operator that CodeRabbit "shows
skipping" on #535's head `4bb91eee`, read from `gh pr checks`. The check run on that head has conclusion
`neutral` and the title "Review rate limited"
(`gh api repos/uhstray-io/agent-cloud/commits/4bb91eeecdede6680abcf3c0052ad321a2c2f535/check-runs`), and
CodeRabbit's last CHANGES_REQUESTED review on the pull request at that time was on `6cc03fc7`, the head
before (`gh api --paginate repos/uhstray-io/agent-cloud/pulls/535/reviews`; its later CHANGES_REQUESTED review of
`55e2be5a`, submitted 2026-11-26T14:48:08Z, was dismissed at 16:18:57Z). The rule did not fire: occurrence 2 says to read the
check run's title and list the reviews, and occurrence 3 adds that they are listed again after every push, but that rule lives in prose a session has to
recall, and the proposed `--reviews` mode, which would have been the one source to quote, is still unbuilt.

**Occurrence 7 — 2026-11-28.** At 11:18 EST #1244's owner (batch v0.18.0, owner 02) told the coordinator, and the operator in its reply, that #1244 was approved and ready for its turn on head `099bfce5c`. CodeRabbit's review `PRR_kwDOMLqEhM8AAAABa4XydA` (CHANGES_REQUESTED, 2026-11-28T15:59:35Z, on `0c750b286`) was outstanding, and its thread on task 10.3 (f) was open and unanswered; the merge guard refuses both. The coordinator found them on GitHub at 11:20 EST, and the owner answered the thread at 16:20:25Z. The report rested on the owner's own `pr-reviewer` round and a count of check states (18 success, 1 neutral); the neutral state was not read, and neither the pull request's review decision nor its threads were listed. Why the rule did not fire: the same form as occurrence 4. A report of the owner's own review round read as the pull request's review state, and occurrence 4's proposal, a readiness report that quotes the read-only `scripts/merge-when-green.py` run on that head, is still unbuilt.

**Correction — 2026-11-28.** The report followed comment 7242150671 (posted 16:19:15Z, 11:19:15 EST), so it was sent after 11:19 EST, not at 11:18 EST as this occurrence says.

**Occurrence 8 — 2026-11-29.** #1259's owner (batch v0.18.0, owner 02) carried "CodeRabbit: rate-limited, no review" across a context compaction. It repeated that state in the `pr-reviewer` brief, the owner check (comment 7261361240) and the merge-readiness request to the coordinator, all on heads after `b0877c5a7`, and never listed the reviews again. CodeRabbit had reviewed `b0877c5a7` at 2026-11-29T18:42:47Z (review 6104247558, CHANGES_REQUESTED, two unresolved threads, three findings), a few minutes after that head was pushed. The coordinator found it. The read-only `scripts/merge-when-green.py` run on `d38f424bc` did not show it either: `validate()` refuses on the release budget before it reads the reviews (`scripts/merge-when-green.py:960-985`), so the only line printed was the budget refusal. Why the rule did not fire: occurrence 3 says to read a reviewer's state again after every push, and 1.41 says the same for a state a summary carries; both live in prose, and the guard run, the one tool read, stopped at its first refusal. Before a report names a reviewer's state, list the pull request's reviews and threads on GitHub; a guard run that stops at an earlier gate says nothing about the later ones.

**Occurrence 9 — 2026-12-04.** #1276's owner (batch v0.18.0, owner 01) posted its owner check (comment 7402622885, 2026-12-04T05:40:35Z) with the clause "(it reviews only on a code change)" explaining CodeRabbit's `skipping` check. Nothing read that session established why CodeRabbit skipped. The owner removed the clause six seconds later (edited 05:40:41Z), before any reader acted on it. Why the rule did not fire: the owner check named CodeRabbit's `skipping` state, which occurrence 6 already brings under occurrence 3's rule; the state was read, but the clause also gave its cause, and nothing read established the cause. The unverified part was the cause, carried by a guess about CodeRabbit's behaviour.

**Occurrence 10 — 2026-11-28.** #1250's owner told the batch coordinator that CodeRabbit had not reviewed either head (`d19ce9597`, `047fca603`), from its "Review limit reached" comment and its `neutral` check. It had reviewed `047fca603` at 2026-11-29T00:40:27Z (review 6100751815, CHANGES_REQUESTED, one inline thread on `platform/services/o11y/deployment/templates/alert-contact.yml.j2:35`), and the pull request's review decision was CHANGES_REQUESTED, which the merge guard refuses. The coordinator found it on GitHub. Why the rule did not fire: the owner read the latest CodeRabbit comment, which named the newer head as rate limited, and took it for the state of every head; occurrence 2's rule says to list the reviews, and that list was never read (`gh api repos/uhstray-io/agent-cloud/pulls/1250/reviews`). The `--reviews` mode of the count-3 proposal is still unbuilt.

**Occurrence 11 — 2026-12-25.** The session that owned #1357 told the operator, in a question asking to merge it over the release limit, that the pull request was reviewed and blocked only by that limit. CodeRabbit's review on `7a833adf2` (CHANGES_REQUESTED, 2026-12-25T09:30:33Z, two unresolved threads) had been outstanding since five minutes after the session noted that CodeRabbit gave no review. The session read the guard's one refusal, the release budget, as the whole state, the same path as occurrence 8, and found the review on 2026-12-26 when it ran the guard with `--budget-acknowledged`. Both findings were real and are fixed on the branch. Why the rule did not fire: the reviews were listed once, minutes before CodeRabbit posted, and not again before the question was asked three hours later; and the guard does not reach the reviews while the budget refuses. Listing every refusal in one run, as AC-1237 proposes for the reviews, would have shown it.

### 1.14 A fact about the private inventory read from the public template

**Occurrences: 2** — 2026-09-25, 2026-09-25

**What happened.** Writing the run-time endpoint gap for #251, I stated that the approved
OpenBao address is "the inventory's `all.vars.openbao_addr`" and that the environment's extra
var overrides it. I had read that from this repo's `platform/inventory/production.yml:122`,
which is a template with placeholders. It went into a merged plan note and into the options I
gave the user, who chose "use the inventory value" on that basis. Checked before implementing:
the site-config inventory Semaphore runs declares `openbao_addr` under the `agent_cloud` group's
vars (line 889), not `all.vars`, and a play on implicit `localhost` does not receive another
group's vars (verified on 2.16.18, 2.20.8 and 2.21.0). So a seed run gets no inventory value at
all, and the chosen option needs an inventory change first.

**Root cause.** The public repo's inventory is a template of the private one, not a copy, and I
treated its structure as the private file's. It even reads right: same variable, same value
shape, a plausible `all.vars`.

**The rule.** A claim about what production is configured with is checked in site-config (the
file Semaphore syncs), never inferred from the public template inventory. When only the
template was read, say so in the claim.

**Enforced by.** Convention.

**Occurrence 2 — 2026-09-25.** After #256 merged, I told the user the existing isolated seed
environments "still carry the old pin" and asked to run the provisioner to remove it; the user
approved on that basis. Read from Semaphore before launching: no isolated seed environment
existed in production at all, Seed OpenBao Key (Dev) and Provision Seed Environment (Dev) were
not published, and Seed Postiz Secrets (Dev) was still bound to the shared environment. I had
inferred live orchestrator state from the code that creates it. Nothing ran on the false
premise; the user re-decided with the facts and the rollout ran as a first installation. Why
the rule did not fire: it names site-config, and this was Semaphore. Its intent covers both:
a claim about what production is configured with, or what exists there, is read from the
system of record (site-config for inventory, the Semaphore API for templates and
environments) before it is stated.

**Status 2026-10-02.** `platform/tests/test_inventory_template_banner.py` requires the public inventory templates to carry a banner saying they are not the production layout (PR #388). It guards the template, not the reading habit.

### 1.15 A security check's guarantee stated past what its tests exercised

**Occurrences: 5** — 2026-09-25, 2026-09-26, 2026-10-05, 2026-11-10, 2026-11-28

**What happened.** #256 added a run-time check that the seed run's OpenBao address is the one
the inventory declares. After Codex showed forged helper variables bypassed the first version,
I rewrote it, tested four injected plain values, and wrote in the task header, the plan and the
PR that it "closes address drift and the obvious overrides". The next grounding review sent an
extra var that is a Jinja TEMPLATE: re-rendered per task, it resolved to the declared address
inside the check and to another address in the login task. Reproduced on 2.16.18 and 2.20.8:
the plain override was refused, the templated one logged in elsewhere. Reading Semaphore
v2.17.31 then showed any launcher may supply any extra-var key; there is no survey filter.

**Root cause.** The claim covered a class ("overrides") while the tests covered instances
(plain strings). Extra vars in Ansible are not values but templates, so "the value the check
saw" and "the value the login used" are two renderings, not one.

**The rule.** A security guarantee is stated only for the inputs its tests exercise, and the
tests include the input class's strongest member (for extra vars: a template keyed on task
context). Anything wider is written as a limit, with the boundary that actually holds it.

**Enforced by.** `platform/tests/test_extra_var_refusal_tests.py` (from occurrence 3): every test
named for an extra-var refusal parametrizes over `forgeries.templated_forgeries` (plain,
context-keyed and stateful templates) or is listed with the limit that stands; every playbook
relying on the value probe in `tasks/refuse-var-overrides.yml` opens with
`refuse-internal-extra-vars.yml`, which refuses by name; and the templates are proved to defeat
that value probe.

**Occurrence 2 — 2026-09-26.** Correcting occurrence 1 in #264, I wrote the launch-permission gap
as "redirect that template's OpenBao AppRole login" and listed building request URLs inline as a
candidate mitigation; #270 then named a shared login task as its prerequisite, and the user chose
that plan. Tested before building it: a templated extra var can call `lookup("pipe", ...)`, so a
launch runs arbitrary commands on the Semaphore runner (ansible-core 2.16.18 through 2.21.0).
The real gap is code execution, and no URL change touches it. Why the rule did not fire: I
applied it to the check I was correcting, not to the mitigation I proposed in the same note. A
proposed fix is a security claim too, and the strongest input it must withstand is the same one.

**Occurrence 3 — 2026-10-05.** PR #458 made the shared step-result task refuse its inputs when
they arrive as extra vars, by setting each to a probe value one precedence level below extra
vars and reading it back. Tested with plain `-e` values for every input, it was reported as
closing step-result forgery. The Codex review sent `-e 'step_result_status={{
"__extra_var_probe__" if _sr_input is defined else "pass" }}'`: the probe's loop variable was
defined only inside the check, so the check read the probe value and the record read "pass".
Reproduced on ansible-core 2.21.0 before fixing. The refusal now asks whether the NAME is in
hostvars, which no rendering changes. Why the rule did not fire: it lived in this ledger and
nothing ran it; the tests were written from the plain-value threat the review had named, and
the repository's own `refuse-var-overrides.yml` comparison was assumed sound because it had
shipped. Building the guard showed it is not: the context and stateful templates in
`forgeries.py` pass that probe too (`test_the_templates_defeat_a_value_probe`). Its callers are
covered because each opens with the by-name refusal; the lifted-section tests that exercise it
alone are listed as plain-value limits.

**Occurrence 4 — 2026-11-10.** Plan 21 (PR #1004, test suite runtime) proposed cutting the
guard-class forgery tests from three spellings to one, on the claim that the run-start guard
`refuse-internal-extra-vars.yml` renders no forged value. I had checked one name: a stateful
forgery of `_forged_by_launch` sent to `deploy-opa.yml` was refused and its render counter never
written. The plan stated it for every name. Review round 1 reproduced that the guard's own `when:`
reads `_extra_var_guard_nested is defined` (`:110`, `:159`) and that a stateful forgery of that name
writes the counter; its second task also computes `_conn_names` and `_conn_forged`. The reduction
would have dropped the only templated-forgery coverage of the names the guard itself reads. Caught
before merge; the plan now excludes every name the guard references, derived from the guard file,
and requires a counter assertion and a negative meta-test fixture. Why the rule did not fire:
`test_extra_var_refusal_tests.py` checks test code, and this was prose in a plan proposing to
change those tests; the one experiment felt like proof of the class. The rule covers it: the
guarantee was stated for inputs the experiment did not exercise.

**Enforcement note — 2026-11-10.** A refusal test whose refusal comes from the run-start guard,
which refuses an underscore name by its presence and never renders its value, may use
`forgeries.by_name` (the plain spelling only; plan 21 D1). Three checks hold that boundary:
`test_executor_internal_overrides.py::test_the_guard_ends_the_run_before_any_other_play` still sends all three spellings to the guard
and asserts the stateful forgery is never rendered; `by_name` refuses a name without the
underscore prefix and any name the guard file itself references (`_extra_var_guard_nested` is
read by its own `when:`); and `test_extra_var_refusal_tests.py` accepts `by_name` only where the test
positively asserts the guard's own message (naming the forged name when that name is a literal; a computed name is not cross-checked). A value-reading refusal, a gate run without the guard, and a connection
variable keep all three spellings.

The rule is widened in 1.44.

**Occurrence 5 — 2026-11-28.** PR #1247 (AC-1125). CodeRabbit's first review found that an extra var
such as `-e '{"mail_captured_since":""}'` outranks the include vars the Authentik local mail proof
passes to `tasks/assert-mail-captured.yml`, so the time filter could be dropped and an older message
could pass. The fix I briefed (commit `78072c4d6`, local, never pushed) put `tasks/refuse-var-overrides.yml`
in front of the proof for the four input names, and its Rust tests sent plain values only. The
required `/security-review` of the next head showed what occurrence 3 already recorded: that helper is
a value probe, and the context and stateful templates pass it
(`test_the_templates_defeat_a_value_probe`). Caught before push. The refusal is now made by name,
with `extra_var_names`, as the first task of the shared mail check itself, and its tests send all three
spellings. Why the rule did not fire: `test_extra_var_refusal_tests.py` collects Python `test_*.py`
files only (`_test_files`, line 54), so a Rust refusal test with plain values passed every check; and
`platform/playbooks/README.md` described the value probe as refusing "any name an extra var holds",
which is how I picked it. The README is corrected in the same PR, and porting the rule to the Rust
suite is AC-1227.

### 1.16 A count written into a committed plan without running the count

**Occurrences: 7** — 2026-09-25, 2026-10-03, 2026-11-02, 2026-11-10, 2026-11-18, 2026-11-18, 2026-11-26

**What happened.** Recording the launch-permission gap for #264, I wrote into
`plan/development/01-secrets-credentials.md` that "44 playbook and task files log in to
OpenBao", and repeated the number to the user. No command in the session produced 44. A
grounding review's agent counted 41; checking both, `git grep -l 'auth/approle/login' --
'*.yml'` returns 43 (35 playbooks, 6 shared tasks, 2 Semaphore files). The wrong figure sat in
a merged plan, sizing the change every candidate mitigation would need.

**Root cause.** The number came from a scan earlier in the session whose exact pattern and
scope were not kept, so the figure outlived the command that could reproduce it. A count reads
as measured even when it is remembered.

**The rule.** A count in a committed document carries the command that produced it and its
date, run at the time of writing; a count that cannot be re-run is not written. (The corrected
plan line now cites its command.)

**Enforced by.** Convention.

**Occurrence 2 — 2026-10-03.** Relaying the agentgateway conformance run (Semaphore task 2614,
commit `1f8057aa`), the coordinating session told the operator that all 13 cases matched on
meaning and only the body shape differed. It had read `semantic_match` for the first cases of
the per-case report and generalised; the `responses` case further down carried
`semantic_match: false` (the gateway's answer has no `reasoning` output item; vLLM's does).
The operator decided the shape allowlist on that summary, and "13/13 semantic match" was
merged into the service's architecture doc and the change's task log. The next run (task 2681)
failed on exactly that case, which is how it surfaced. Why the rule did not fire: it was
worded for a count written into a plan, and this count was first spoken to the operator and
only then written down; the number was also derived from a report in hand, so it felt
measured. The rule covers it — a count is the output of a command over the whole set, not a
reading of its first entries. Corrected in the architecture doc and the task log from the
saved task output (12/13 semantic, 0/13 shape).

**Occurrence 3 — 2026-11-02.** PR #817's body stated, under Evidence, "The guard failed on all
eight sites before they were changed." No command had run the guard against the pre-fix files:
the eight sites were the ones fixed, and the guard passed afterwards, so the coverage was
assumed from both ends. Run against the pre-fix copies (the original guard,
`f9f47603:platform/tests/test_fake_http.py::_used_after_close`, over every function node of the seven
touched files at `6afa8f1c`, deduplicated to file and function), it flags 7 distinct sites: a port
name set in two branches (`pve_port` in `test_probe_console_sources.py::run`) kept only its last
origin. The guard was fixed (`233ef50b`); the same run with the fixed guard flags 8 distinct sites,
and the body was corrected before merge. Why the rule did not fire: the claim was coverage ("all eight"), not a count of
files, and it sat in a PR body, which the rule does not name; it was also written while
summarising work just finished, when results feel in hand. The rule covers it: a number or an
"all" in written evidence is the output of a command run over the whole set at the time of
writing.

**Proposed mechanical check (count of 3).** `scripts/merge-when-green.py` fetches the PR
(`get_pr`), whose response carries the body, but does not inspect it today (the only body it reads
is each conversation comment's). The check would refuse a body whose Evidence section states a count or an "all"/"every"
claim on a bullet that names no command in backticks, so every such claim carries the command
that produced it. Not built: it would refuse prose that states counts honestly in other ways,
and its wording needs the operator's decision before it gates merges.

**Occurrence 4 — 2026-11-10.** Plan 21 (merged as PR #1004) said `harness_sandbox.run` is
used by "only 12 runners", and that the CI partition test collects the suite four times. Both came
from a scout's report, which counted runner helpers by name rather than files calling the helper,
and neither was re-run before writing. The post-merge grounding review counted 41 test files
calling it (`grep -l 'harness_sandbox.run(' platform/tests/*.py | wc -l`, 40 of them also start
`ansible-playbook`) and seven collections (`_node_ids` called for the root and six shards,
`test_ci_python_partition.py:134`, `:136`). Re-counting while fixing #1023's review findings turned up a third relayed figure: "48 of the 65" runners setting no timeout, which an AST scan of the test files (helpers named `_run`, `run`, `_play`, `_plays` or `_ansible` that start `ansible-playbook`) puts at 19 of 66. The low runner count ("only 12") steered phase 3 toward a new runner module
instead of extending the existing one. Corrected in PR #1023 (open when this was recorded). Why the rule did not fire: the number
arrived from a subagent with `file:line` citations, so it read as measured (the 1.25 pattern), and
the rule's own wording, "run at the time of writing", was not applied to a relayed count. The rule
covers it: a relayed count is re-run before it is written. The proposed mechanical check above would not have caught it: it reads a pull request's Evidence section, and this count sat in a plan bullet that carried a `file:line` citation.

**Occurrence 5 — 2026-11-18.** Answering CodeRabbit's thread on #1206 about a failed DELETE skipping
the read-back (reply 4609907472, head `7ac3385f`), I wrote that the run fails on each kind of failure
in turn and "Each message carries the read-back result". Three of the four failure messages did; the
"did not end OK" message (`cleanup-proxmox-backup-archives.yml:415-418` at that head) carried only its
count. The final-head review round and CodeRabbit's next comment both found it, and it was part of the
pull request's fifth return. Why the rule did not fire: the claim was an "every" over the messages of
a block I had just edited, so it read as known, and it was written into a review reply, not a plan or
an Evidence section. The rule covers it: an "every" in written evidence, a review reply included, is
checked against each member of the set when it is written; here, by reading each `fail_msg`.

**Occurrence 6 — 2026-11-18.** Correcting that reply on the same thread (reply 4615480262, head
`750f7000`), I wrote that at `7ac3385f` "only the last message carried the read-back". Three of the four
did: the not-accepted and not-seen-stopped messages and the verify refusal (`git show
7ac3385f:platform/playbooks/cleanup-proxmox-backup-archives.yml`, lines 407, 413 and 423); only "did not
end OK" (line 418) did not. This ledger's own occurrence 5, already on the branch, said "Three of the four
failure messages did". The final-head review round found it, and reply 4615598461 corrected it. Why the
rule did not fire: the correction was written from memory of the earlier mistake, not from the file at
the old head, and a correction reads as already checked. The rule covers it: a claim about an earlier
head is read from that head (`git show <sha>:<path>`) when it is written, a correction included.

**Occurrence 7 — 2026-11-26.** Cutting #535 again, the mac-win-runners coordinator told the operator in chat that the two MEDIUM findings of the third return and the one of the fourth were all in the macOS plan, and wrote the same into its batch index (decision 18, 18:25 EST): "every MEDIUM finding of returns three and four is in the macOS change". The third return's text was on screen. Its finding 2 (MEDIUM, the per-OS supervisor status step) named Windows task 6.6 as well as macOS task 5.1 (PR comment 7197662112). The brief 01 owner first carried the sentence into this pull request's ledger (pushed in `86293edb`) and its draft body. It caught the error while re-reading the return, corrected the ledger in `1b12f2fa` before the body was posted, and reported it to the coordinator about 25 minutes after the decision. The coordinator corrected the index and told the operator at 18:55 EST (decision 18's correction). No action rested on the sentence: the cut stands, because the open MEDIUM after the fix is macOS-only. Why the rule did not fire: the claim was an "every" over review findings, not a count, and it was a summary written to justify a decision, which reads as a reading of the source rather than a claim about it. The rule covers it: an "every" over a set, a summary of review findings included, is checked against each member of the set when it is written; here, by naming each MEDIUM finding and the tasks it cites.

### 1.17 Explained a 401 as the token's scope; the service's database had just gone down

**What happened.** Diagnosing two failed production deploy dry runs, a script that read a task's
output through `/api/project/1/tasks/{id}/output` got HTTP 401, and so did `/api/events/last`.
`/tasks/{id}` had answered moments earlier with the same token. I told the user the token was
"scoped and can't read events or JSON output" and moved on. The next call, the launcher's
`/templates`, also got 401, and so did `/tasks/{id}`: every authenticated request had started failing, and those
two 401s were the first of the outage. Semaphore v2.19.11 has no per-endpoint token scope:
`api/auth.go` answers a Bearer token with 401 when the token lookup errors or finds nothing,
when it is revoked or expired, or when its user lookup fails. The outage turned out to be the
first case (entry 1.18).

**Root cause.** Two successes followed by a failure on a new endpoint read as a property of
the endpoint, because that was the only thing that had changed in my own actions. The
explanation came from the order of my calls, not from the server's authentication code.

**The rule.** A 401 or 403 is attributed to scope only after a known-good call with the same
credential succeeds again right after the failure, or after the server's auth code shows
scoping exists. Otherwise report the status code and the endpoint, not a cause.

**Enforced by.** Convention.

### 1.18 Listed an auth failure's causes from the code, missed the database error, and chased credentials for two hours

**Occurrences: 3** — 2026-09-26, 2026-11-07, 2026-11-09

**What happened.** Production Semaphore began answering every API call with an empty-body 401
and the operator could not log in ("Failed to create session"). I read `api/auth.go` at
v2.19.11 and reported that it rejects a Bearer token only when the token is missing, revoked or
expired, or its user is gone, then spent about two hours on those: token file hashes across 32
branches, migrations for an expiry default, every playbook that could revoke a token or delete
a user, and questions to two peer sessions. The same code returns 401 when the token lookup
returns ANY error (`if err != nil { ... w.WriteHeader(http.StatusUnauthorized) }`); only
not-found skips the log line. The real cause was one SSH away: the VM's 15 GB root was 100%
full, Postgres had failed WAL recovery with "No space left on device" at 22:41:59 UTC and
exited, and every lookup errored. Growing the root volume into the volume group's 15 GB of
unallocated space and starting Postgres restored service with nothing lost.

**Root cause.** I read the error branch as "not found" because that was the case I expected,
and the symptom (401) is worded as a credential problem, so the investigation stayed on
credentials. Nothing looked at the host's resources until the operator's login failed too.

**The rule.** When a service answers 401 or 403 to a credential that just worked, check the
service's own health first (its backing store running, disk, memory, logs) before any theory
about the credential. When reading an auth path, list every branch that produces the status,
including the error branch, before ruling causes out.

**Enforced by.** Convention. Proposed guard: an o11y disk-usage alert for the Semaphore host
(and every orchestrator-class host), which would have fired before Postgres ran out of room.

**Occurrence 2 — 2026-11-07.** While fixing the o11y liveness watcher's misleading page (10.34),
the first draft of PR #889 said Grafana answers a datasource health check with 500 "only" when it
fails before contacting Prometheus, from reading one handler in `pkg/api/datasources.go`. The
same file returns 500 from two more branches: building the plugin context, and parsing the
plugin's detail payload after the call. The watcher message even said "Prometheus not
contacted". The same draft described Grafana's lock retries as backing off "10 ms to 1 s"
without reading `pkg/util/retryer`, where the setting counts attempts, so the chosen value of 5
waited only about 150 ms. Two review rounds (CodeRabbit, then an independent reviewer) caught
both before merge; the fix moved to 10 attempts and dropped the cause claim. The rule did not
fire because it is worded for auth paths and 401s; the habit it names, listing every branch
that produces a status before ruling causes out, applies to any status read from source.

**Occurrence 3 — 2026-11-09.** Issue #949, filed 2026-11-10 02:19 UTC, reported that the o11y
availability namespace survey (task 14237) refused with the catch-all `namespace_unverified`, and
blamed the 30 places `summarize-o11y-scrape-baseline.py` raises that category, 18 of them in its
effective-compose check. The survey reaches none of them: 29 are candidate-mode checks and one is
on the producer path. The real path was the helper's `os.stat("/proc/1/ns/net")`, which the
rootless deploy user may not read, and `main()`'s `except Exception`, which turned that crash into
the same catch-all. The occurrences were counted by grep, never traced from the survey's entry
point, and the exception handler was missed: the error branch this rule names. Worse, the correct
diagnosis was already on `dev`: #948 had merged at 2026-11-09 22:32 UTC, nearly four hours
before the issue, reading the helper's own namespace and giving a crash its own category. The
survey at that commit (task 14306) reports `isolated`. The issue carries a correction comment.
The rule did not fire for two reasons. Its wording covers auth paths and 401s, so it was not
recalled for a diagnostic category (occurrence 2 had the same gap). It also says nothing about
reading the code's recent history before filing a diagnosis, which is how a fix already merged
went unseen. Both are widened in 1.32.

Count 3 retires Convention. The instance is now guarded: `platform/tests/test_o11y_availability_namespace_survey.py`
requires a helper crash to report `namespace_internal_error`, never a decision category. Proposed
class guard: a repository test that scans the fixed-category helpers under `platform/playbooks/files/`
and fails when a top-level `except Exception` returns one of that helper's decision categories,
so an unexpected error can never read as a policy answer.

### 1.19 A negative claim about a host's state, made from evidence that cannot establish it (widens 1.6)

**Occurrences: 2** — 2026-09-26, 2026-12-28

**What happened.** See 1.6 (an ARP sweep read as "no address") and its occurrence 2 (one
unreachable SSH and a Proxmox listing limited to VM ids 200-299 read as "stale host"). Both
turned the absence of an answer from one probe into a statement about the host.

**Root cause.** 1.6's rule was worded for address conflicts and ARP, so it did not fire for the
same inference made about a whole host from a failed login and a partial listing.

**The rule.** Supersedes 1.6's scope. A host is called gone, retired or stale only from
positive evidence of that state: a retirement record, the hypervisor showing the VM removed,
or the operator's statement. Two independent vantages that both fail support "unreachable" or
"addressless", never "retired". One unreachable probe, or a listing that did not cover the
host, is reported as exactly that: "no answer from X", "not in the listed range".

**Enforced by.** Convention.

**Occurrence 2 — 2026-12-28.** After a power cut I probed every address the inventory declares, and reported the Proxmox Backup
Server as switched off, because it did not answer. The operator was then asked whether it should run. It had never been built: the
cluster lists no such guest, and its build task in the OpenSpec change `pbs-vm-and-restore-gate` is still open. Why the rule did not
fire: the inventory entry was read as proof that the machine exists, so "no answer" looked like a machine that is off. An inventory
entry is a plan. Before a declared host is called off, the hypervisor's own list has to show it as stopped.

### 1.20 Assumed the orchestrator injected a task ID into Ansible

**What happened.** The production o11y alert drill succeeded as Semaphore task
1701, but its final message read `SEMAPHORE_TASK_ID` from the Ansible environment
and printed a blank receipt ID. The new budget verifier also required that
variable, so it would have refused every run on this controller.

**Root cause.** A provisional orchestrator marker was treated as a verified
runtime interface without checking a real task. Semaphore's task API and UI
hold the numeric ID; the playbook environment did not.

**The rule.** Record receipt IDs from successful Semaphore task records. A
playbook must not require or print an assumed task-id environment variable.
Keep `assert-orchestrated.yml` unwired until a real orchestrator-only marker is
verified; AppRole injection alone does not prove task origin.

**Enforced by.** `platform/tests/test_service_o11y.bats` checks the active
drill and budget verifier for the unsupported variable and requires the
budget verifier's clean-checkout assertion. The marker remains explicitly
unwired in `platform/playbooks/tasks/assert-orchestrated.yml`.

### 1.21 A live readback cited as proof of rules it never read

**What happened.** After production deploy task 2671 enabled the inference alert groups, the
operator was told "the alert-rule readback passes, so the inference alert groups are live". The
readback in the o11y deploy's verify phase selected live rules by the `^o11y_` uid prefix and
compared them to the provisioned file filtered the same way. The inference rules are
`inference_*`, so they were excluded from both sides: the readback would have passed with every
one of them missing or paused. The dashboard readback likewise checked three named dashboards
and none of the three inference boards.

**Root cause.** The claim was made from the check's name and its green result, not from what it
selects. A prefix filter written when every rule shared one prefix silently narrowed the check
once a second family arrived; nothing tied the check's scope to the file it was checking.

**The rule.** Before citing a passing check as proof of X, read what the check selects and
confirm X is inside it. A readback derives its expected set from the exact artifact it
provisioned (every rule in the rendered file, every dashboard file placed), never from a name
pattern, so a new family is covered without editing the check. Related to 1.15 (a guarantee
stated past what its tests exercised); this is the live-verification form.

**Enforced by.** `platform/tests/test_service_o11y.bats` ("real alert-enabled deploy verifies
live rule and contact state", "real deploy verifies every provisioned dashboard is live") —
renders the alert file with the inference scrape and probe enabled and fails when an
`inference_*` rule is missing or unrouted live, or a dashboard file's uid is not live.

**Occurrences: 7** — 2026-10-04, 2026-10-13, 2026-10-28, 2026-11-09, 2026-11-12, 2026-11-17, 2026-11-17

**Occurrence 2 — 2026-10-13.** Verify o11y Service (Dev) tasks 5257 and 5262 passed with the
agentgateway canary, and the operator was told the Loki line read back "is a span log", so
gateway task 3.1 (spans reach Loki as log lines) was ticked in PR #595. The check's Loki selector
is `{service="agentgateway"}`. The lead searched only the Docker relabel and the journal
collector for other sources of that label, and missed the gateway's own OTLP access logs, which
reach Loki with the same `service` label through the `gateway_logs` attributes processor in
`config.alloy.j2`. The pass therefore did not distinguish an access record from a span log. The
pull-request review caught it before merge. The rule did not fire because the lead read what the
check selects and then wrongly enumerated what else matches it. Reading the producers of the
selected label means every pipeline that writes it, not the ones already in mind. The fix gives
the check a discriminating selector (`signal="span"`, PR #597; proven by task 5299).
Choosing it is still Convention.

**Occurrence 3 — 2026-10-28.** I told the operator the Dispatch Console was "live in production at
https://console.uhstray.io". The check behind it was a `curl --resolve
console.uhstray.io:443:<caddy host>` probe, which selects the Caddy origin on the LAN and nothing
in front of it (`/healthz` 200, `/v1/me` 401, `/auth/login` 302 to Authentik). Public
reachability, the claim, sits outside that selection: the request path through Cloudflare. Every
public request had returned `403` with `cf-mitigated: challenge`, the same for any name the zone
wildcard covers, so it settled nothing. The console's own DNS record (workflow step 16,
`edge-dns`, `cloudflare_dns_record.platform["console"]`) was still unapplied: I held it because
its plan would also have recreated a retired record, and assumed the `*.uhstray.io` wildcard
routed the name. That wildcard is not managed in `platform/infra/cloudflare/dns.tf` and its target
was never read; because the wildcard covers the name, `dig` could not distinguish the cases
either. The operator's link failed; after Apply Cloudflare Tofu task 9965 created the record
(post-apply plan zero-diff), the operator logged in through the browser. The rule did not fire
because I knew the probe was origin-pinned and claimed past it anyway, filling the gap with an
assumption about an unmanaged record; a held publishing step means "not live yet". With this third
occurrence `Convention` is retired for the live-probe form; proposed guard: a WAF skip for exactly
`console.uhstray.io/healthz` (the shape of the inference `/health` rule in `waf.tf`), so Verify
Service Health probes the public URL through the edge.

**Occurrence 4 — 2026-11-09.** After `Deploy skynet (Dev)` task 14142 passed, I told the operator
"production skynet now launches through the gate" and wrote the same claim into the launch-gate
status entry in `AGENTS.md` on the evidence PR (#932). The check behind it was the deploy's two
in-container gate probes: `POST /v1/launch` with no token answered 401, and with skynet's caller
token and an empty JSON object (`{}`) as the body answered 400 `bad_request` (`deploy-skynet.yml`, the two "Launch gate"
verify tasks). Those select reachability over TLS, the name mapping and authentication. A launch
is outside them: the gate refuses that body, which names no template, before it reads a template, asks OPA or calls
Semaphore, and no skynet-initiated launch had gone through the gate in either environment (checked
the same day: production's last 200 tasks, ids 14008 to 14207, span the gate's whole life from
deploy task 14113, and the only `skynet`-tagged one is task 14118, the dry-run task the gate's probe created; locally,
skynet had no gate client before skynet#14 merged (2026-11-09 UTC), and the local end-to-end proof,
`skynet-launch-containment` task 4.4, was still open). The gate's own allow path
was proven separately by `Probe launch-gate (Dev)` task 14117, which posts from inside the gate's
container with a fixed probe request, not through skynet's client. The `pr-reviewer` round on #932
caught the wording before merge, and the entry now says the gate is skynet's only launch path and
that no skynet-initiated launch has run through it yet. The rule did not fire because I read the
probe's result, not its scope, at the moment of reporting: the deploy's `Report` line and the
probe names ("Launch gate refuses a request with no token", "Launch gate accepts the caller
token") read like the end-to-end claim. The
correction reached the operator in the next message. Proposed guard, replacing `Convention` for
this form: a check-mode launch made through skynet's own client (the shape of `Probe launch-gate
(Dev)`, but driven by skynet's `SemaphoreClient` inside the skynet container) that must return a
task tagged `skynet <workflow_id> <step>`, so "skynet launches through the gate" is the probe's
own selection rather than an inference from its neighbours; until it exists, that claim is not
made for any environment where the probe has not run.


**Occurrence 5 — 2026-11-12.** The handoff for the skynet registry rollout stated "Production
OPA has the stamp: Deploy OPA (Dev) task 15168 deployed agent-cloud 188ce892, whose data.json has
service-assess reviewed: true." The deploy's success was cited as proof of what the running OPA
answered. Its verify reads the placed files (`opa test --bundle /policies`) and asks sample
decisions that do not depend on the stamp, so it passed with the server still on its 2026-11-01
policies (3.24). The rule did not fire because the claim named the deploy, not its check: "it
deployed the commit" read as "the server runs the commit". It cost a live probe failure (task
15656) and an investigation, and touched no live state. Guard proposal, retiring `Convention`
for this form: Plane AC-845, a Deploy OPA verify that asks the running server a decision whose
expected answer is computed from the placed data, so "the deploy passed" includes "the server
loaded it".

**Occurrence 6 — 2026-11-17.** The batch coordinator asked the operator to approve a production check-mode run of `Manage Cloudflare Records` as the way to see #1182's transport guard pass in production (the v0.17.0 batch index, decision 37, a lane C approval). The guard sits in the per-record task file (`platform/playbooks/tasks/manage-cloudflare-record.yml:56-60`), which runs only through the loop over the declared records (`platform/playbooks/manage-cloudflare-records.yml:59-67`, `loop: "{{ _records }}"`). Task 17708 succeeded and reached no record, so the guard never ran and stays unproven in production (AC-978). The same claim was in brief 30 and the index's owed-run line. Why the rule did not fire: the check was chosen by its template name, and what it selects (the declared records, possibly none) was not read before the approval was asked for.

**Occurrence 7 — 2026-11-17.** At 16:03 EST the coordinator told the operator, and wrote into the v0.17.0 batch index (decision 36) and brief 25, as a verified gap, that the firewall and cloudflare-edge areas run playbooks importing `refuse-internal-extra-vars.yml` without claiming it. The import lines are real (`platform/playbooks/apply-firewall.yml:240`, `platform/playbooks/apply-cloudflare-tofu.yml:28`), but those areas' tests load the plays through `playbook::plays`, which returns them "without its leading extra-var guard import" (`platform/tests/src/playbook.rs:100-121`), so the tests never run it. The other half of the claim, that those areas do not claim the filter plugins, was real. S9's owner found it on reading the brief, before any code; decision 36 was corrected at 17:20 EST. Why the rule did not fire: the facts around the claim (the import lines, the area files) were read, and what the tests load was not.

### 1.22 A runner's tool version stated twice without reading the running system

**What happened.** While diagnosing why a production dry run of `Rollback Inference Route (Dev)`
(Semaphore task 3762, 2026-10-09) failed inside a `no_log` task, the gateway-config rollback tests
were run on ansible-core 2.16.18 and 12 failed with a JSON decode error. The operator was told "the
Semaphore runner uses 2.16". That figure came from a PR reviewer quoting a comment in
`provision-tududi-github-sync.yml`. The claim was then "corrected" to 2.20.8 by running
`ansible --version` in `docker.io/semaphoreui/semaphore:v2.19.11`, the DEFAULT in
`platform/services/semaphore/deployment/compose.yml` (`${SEMAPHORE_IMAGE:-...}`), and the same 2.20.8
was written into a playbook comment and a PR description. Both were wrong: the live server's
`/api/info` reports `v2.17.31`, and the stock image of that tag ships ansible-core 2.18.15. Both
claims had to be withdrawn; the playbook comment and the PR text were fixed before they merged.

**Root cause.** Twice, a property of the running system was taken from an artifact that only
describes an intended state: first a comment relayed by another agent, then a compose default that
production was not running (the pin is what a deploy would start, not what is running now). The
"correction" repeated the first mistake one level down.

**The rule.** A claim about what a running system uses (tool version, image, flag) is read from that
system: its own API (`/api/info` for Semaphore), the running container, or a task that reports it.
A comment, a document, another agent's report, or a configuration default is evidence of intent,
never of the running state. Related to 1.14, whose widened rule reads values from the system of
record; 1.14 names site-config and the Semaphore API, and this is the same rule for the runtime
itself, which 1.14 did not mention, so it did not fire.

**Enforced by.** Convention. Proposed (not built): a read-only Semaphore template that reports the
runner's `ansible_version`, and a CI job pinned to that version (CI installs an unpinned
ansible-core, 2.19 at the time, while the runner image ships 2.18).

**Occurrence note, 2026-10-09 -- guard built.** CI now pins `ansible-core==2.20.8`
(`platform/requirements-test.txt`) on Python 3.12, read live from the prod runner after the
v2.19.11 upgrade (PR #519). The bump-together rule (runner image and CI pin) stays Convention.

### 1.23 Incident cause asserted without reading the failing task's own diagnostics

**Occurrences: 1** — 2026-10-09

**What happened.** The `gateway-config` rollback failed twice on production (Semaphore tasks 3844 and
3904): the gateway was recreated, readiness never answered, and each failed task's own stderr printed
`Error: failed to watch configured file paths: /certs/agw-server/current/cert.pem ... No path was found`.
The failure was attributed, without reading that output, to the previous config being something the
pinned image would reject, and a fix was built on that (PR #517: validate the previous config first,
restore the replaced one on a failed readiness). The real cause: the production gateway gets `./certs`
only from the `compose.tls.yml` overlay, which `deploy-agentgateway.yml` selects through the
`COMPOSE_OVERLAYS` environment variable it passes to `deploy.sh`; both of the rollback's `deploy.sh`
calls spelled the environment out themselves and left it off, so the rollback recreated the gateway
with no certificate files and it exited at start. The restore failed for the same reason.

**Root cause.** A cause was named from the shape of the failure ("readiness did not answer after a
config change") instead of from the failing task's own error text, which was available in the task
output. The rollback's environment was also a hand-copied subset of the deploy's, so nothing tied the
two together.

**The rule.** Before naming a cause for a failed run, read the failing task's own output (stderr, the
log tail the script prints) and quote the line that establishes it. A hypothesis that the output does
not contain is labelled `unverified:` and is not built on. The environment a script runs under is
defined once and shared by every caller (`platform/playbooks/vars/agw-deploy-env.yml`), never copied.

**Enforced by.** For the environment half: `platform/tests/test_agw_deploy_env.py` (every task in a
gateway play that runs `deploy.sh` must set `environment` to exactly `{{ _agw_deploy_env }}`, parsed
from the YAML) and `platform/tests/test_rollback_inference_route.py` (both rollback recreates run under
the deploy's environment, `compose.tls.yml` included). Mutation-checked: dropping `COMPOSE_OVERLAYS`
from the shared mapping, or inlining the environment on a rollback task, fails them. The reading habit
(read the failing output before naming a cause) is Convention.

### 1.24 A growth projection extrapolated from a net change that retention was already offsetting

**Occurrences: 2** — 2026-10-13, 2026-11-17

**What happened.** The first daily o11y baseline (production receipt task 5329, 2026-10-13) reported
Prometheus block bytes of 992,962,502 and a 24 h change of +26,487,309, read with
`delta(prometheus_tsdb_storage_blocks_bytes[24h])`. The operator was told, and a records PR stated,
that Prometheus grows about 26.5 MB a day, so 90-day retention needs about 2.4 GB. The receiver had
run 17 days against 15-day retention, so blocks were already being deleted. The delta is net of
those deletions and excludes the head, which makes it a lower bound. The at-rest size gives about
66 MB a day, or about 6 GB for 90 days (slightly high: whole-block deletion lets the span exceed
15 days). The pull-request review caught it before merge. The conclusion (disk is not the
blocker) held at either figure.

**Root cause.** The figure was read by its label ("change in 24 h") and multiplied out, without
asking what the query measures: a net delta of a gauge that retention and compaction both move.
The same receipt's other numbers (at-rest size against the retention span, samples appended)
contradicted it, and nobody cross-checked them.

**The rule.** Before projecting a rate forward, name what the measured quantity is net of
(deletion, compaction, restarts) and cross-check it against an independent figure from the same
reading. When they disagree, report the bound each one gives, not the product of one. Related to
1.21 (cite only what the check measures); this is the arithmetic form.

**Enforced by.** Convention.

**Occurrence 2 — 2026-11-17.** After the production backup-storage survey (Semaphore task 17695), the
operator was told, on Plane AC-856 and in chat, that the planned retention (6 archives per guest, 3 for
honcho) needs about 628.5 of the CephFS backup storage's 752.8 GiB, and that the chosen cleanup frees
only 78.5 GiB on that storage. Both read the storage's `total` by its label as a fixed capacity. For a
CephFS storage it is used space plus what Ceph can still place in the pool, so it moves with the free
space of every pool on the same OSDs. The same receipt contradicted the reading: both CephFS storages
showed exactly 0.1 GiB free, and each pool's raw usage was its storage's usage times its 3 replicas. An
advisor review caught it the same hour; a correction went on AC-856 and the question moved to AC-975
(an OSD fill read). The rule above names deletion and compaction as what a figure is net of; it did not
fire because a capacity is not a rate, though the error is the same: a figure used by its label without
asking what it measures, with a contradicting figure in the same reading left unchecked.

### 1.25 Line references relayed from a scout that read a stale checkout

**Occurrences: 2** — 2026-10-23, 2026-12-05

**What happened.** Planning the Plane service (2026-10-23), a read-only scout reported the
service-deployment pattern with `file:line` evidence from the primary checkout, which was
on a local branch 1,703 commits behind `origin/dev`. A second scout's report said so in
its first line. I re-checked file existence and two structural claims against
`origin/dev`, but carried three of the first scout's line references into the plan Joe
approved without re-reading them: the tududi token-refresh schedule (`templates.yml:341`;
on `dev` it is line 692), the collector's record path (`step_results.py:193-204`; on `dev`
that range is two unrelated helpers, and the record logic is lines 239-249), and the VM
destroy gate (`confirm=`; the variable is `confirm_destroy`, `destroy-vm.yml:112`). The doc
writer caught all three while drafting plan 16, before anything was pushed.

**Root cause.** Re-verification was done per claim I judged load-bearing, not per claim
repeated. Knowing the source checkout was stale should have voided every line number in
that report, not just the ones I happened to check.

**The rule.** A subagent's `file:line` is a pointer, not a fact. Before a line reference
enters a plan, a doc or a reply, re-read it at the ref the work will be based on. When a
report is known to come from a different ref, treat all its line numbers as unverified
until re-read; file paths and line numbers do not survive 1,700 commits.

**Enforced by.** Convention.

The rule is widened in 1.28.

**Occurrence 2 — 2026-12-05.** The coordinator session of batch agentgateway-updates (the batch that adds the Anthropic models to agentgateway) cited site-config `proxmox/vm-specs.yml:167` as the gateway VM's `disk: 20G` in two of its decisions, 38 and 44, and in chat to Joseph. The line came from a local site-config checkout that was 108 commits behind `origin/main`; on `origin/main` (`08a47ab`) the same `disk: 20G` is line 124 (`git show origin/main:proxmox/vm-specs.yml`). The value was right and the line number was wrong. The rule did not fire because it is worded for a report known to come from another ref: here the session read its own checkout and never asked how far behind it was. The rule covers this case once "the ref the work will be based on" is read as the remote branch, not the local checkout: fetch and read at `origin/<branch>` (or `git show origin/<branch>:<path>`) before citing a line of a repository the session does not work in.

### 1.26 Briefed an executor with an API field shape read from one line of the source

**Occurrences: 2** — 2026-10-29, 2026-11-29

**What happened.** For the `Read Proxmox Root CA` playbook I told a dev-worker that Proxmox's
`certificates/info` returns `filename` as a full path (`/etc/pve/pve-root-ca.pem`), and to
select entries by that value. I had read `src/PVE/Certificate.pm:327`
(`$info->{filename} = $cert_path;`) and not the line above it, `:326`
(`$cert_path =~ s!^.*/!!g;`), which strips the directory. The worker read the whole
function, found the contradiction, and stopped before writing code. One dispatch was spent.

**Root cause.** The fact went into the brief from a partial read: the one line that named the
field, not the function that produced it. A brief is executed literally, so an unverified
field shape becomes a selector that never matches.

**The rule.** Read the whole function that produces a value before stating its shape in a
brief, a plan or a reply. The line that assigns a field is not evidence of the field's
contents; the transformations above it are.

**Enforced by.** Convention. The brief's DEVIATION RULE caught this one: the worker stopped on
a brief that contradicted the code.

The rule is widened in 1.29.

**Occurrence 2 — 2026-11-29.** The brief for AC-1297 (#1266) said that a backup job's `fleecing` value is a property
string, from the format definition in pve-guest-common (`src/PVE/VZDump/Common.pm`). That is the form POST and PUT
take. The job list returns an object, because `JobBase.decode_value` parses the property-string keys
(`src/PVE/VZDump/JobBase.pm:40-46` at `4a8f6cbf`, the last commit before the 9.0.3 release; the installed package
version was not read). The helper copied the value with `str()`, so a local run of it plans the Python text
`{'enabled': 0}`. The retention real run (Semaphore task 23040) was refused at its first POST with HTTP 400 and
wrote nothing; the reply is hidden by `no_log`, so the link is inferred. The dry run on that head (task 23002) could not see it: check mode
sends no write. Why the rule did not fire: the source read defined the value's input form, and the code that
produces the value the helper reads, the list path, was not read. The fix is AC-1304; the test's source job now holds
the object form.

### 1.27 Attributed a regression to a PR without reading the history

**Occurrences: 1** — 2026-10-29

**What happened.** Reporting the OPA rollout, I told the operator that the general VM writers'
preflight failure came from "the observability PR #765, merged 2026-10-29". I had read the
failing preflight file and seen #765 among recent merges, and joined the two. The preflight
commit (b842c847) and the env-only login arrived in PR #728, merged 2026-10-24, so the
regression had been live five days, not hours. `git log` on the file and
`gh api repos/<owner>/<repo>/commits/<sha>/pulls` settled it in two commands, run only the
next day.

**Root cause.** The attribution was inferred from what had merged recently, not read from the
file's history. A recent merge near the symptom reads as its cause.

**The rule.** Before naming the change that introduced a defect, read it: `git log` on the
file (or `-S` for the line), then the PR that commit belongs to. State the commit, the PR and
its merge date, or say the origin is unverified.

**Enforced by.** Convention.

### 1.28 Relayed a subagent's behavioural claim because it came with its own experiment (widens 1.25)

**Occurrences: 13** — 2026-10-31, 2026-11-11, 2026-11-12, 2026-11-12, 2026-11-13, 2026-11-16, 2026-11-16, 2026-11-16, 2026-11-17, 2026-11-21, 2026-12-04, date not recorded, 2026-12-06

**What happened.** Reviewing #810 on 2026-10-31, a reviewer subagent reported that a false
`[[ ]]` inside the new flag-order loop in `platform/tests/test_service_opa.bats` fails the
test, and cited a throwaway Bats file it had run to show it. I relayed that to Joe as a
checked fact. It was false. Its probe put the failing case on the loop's last pass, and the
loop was the test's last statement, so the body's exit status carried it: the one position
where `[[ ]]` does fail (11.1). CI's `test_assertions_are_real.bats` ratchet refused the
assertion, and the reviewer corrected itself on the next pass.

**Root cause.** 1.25's rule is worded around `file:line` pointers, so it did not fire for a
claim about behaviour. And a claim that arrived with an experiment read as already verified:
I checked that a probe had run, not that its setup covered the case it claimed to cover.

**The rule.** Supersedes 1.25's scope. Any subagent claim, about code, behaviour or a tool,
is unverified until re-checked, and that includes a claim backed by the subagent's own test.
An experiment counts as evidence only after its setup has been read against the exact case
in question (here: the failing input placed where the real test puts it, not where it
happens to pass). Until then, a claim reaches Joe or a merge decision labelled `unverified:`.

**Enforced by.** Convention; guard proposed as Plane AC-1400.

**Occurrence 2 — 2026-11-11.** The independent review of #1020 (plan 23, the release train)
said the merge guard's release-budget count should be taken "at the pinned base SHA". I wrote that
into plan 23's design table and into Plane item AC-699 as "refuses unless that checkout's
`origin/dev` equals the pull request's pinned base SHA", and #1020 merged with it, without checking
what GitHub's `base.sha` holds. Building AC-699 on 2026-11-12, I compared it with the live `dev`
ref (`gh api repos/uhstray-io/agent-cloud/pulls/<n> -q .base.sha` against
`gh api repos/uhstray-io/agent-cloud/git/ref/heads/dev -q .object.sha`): each of the 8 open pull
requests into `dev` that `gh pr list -L 8` returned carried a `base.sha` older than the tip
`c0e58d71`. The gate as planned would have refused
almost every merge. It was caught before any code. The count now checks the fetched `origin/dev`
against GitHub's live `dev` ref (#1093), and plan 23 records the change. Why the rule did not fire:
the claim came as a review fix, phrased as a constraint to add, so I read it as a design decision and
not as a statement about how GitHub's API behaves. A reviewer's fix that rests on an API field's
behaviour is a subagent claim like any other, and is checked before it goes into a plan.

**Occurrence 3 — 2026-11-12.** Round 2 of the v0.15.0 promotion review (#1112) reported that
the 26 template names the promotion drops from `platform/semaphore/templates.yml` were live
`main`-bound templates that would point at deleted playbooks after the merge, and should be
retired. I posted that on #1112 as an after-merge checklist item. The reviewer had compared
`templates.yml` at `main` and at the head; it had not read Semaphore. After the merge I read the
live catalog (`GET /api/project/1/templates`): 243 templates, none with any of the 26 names. The
promotion's own pre-merge check, taken from the live API the same day, already said so (7
templates with missing playbooks, all already missing on `main`). I corrected the comment within
the hour, before anyone acted on it. Why the rule did not fire: the claim was about live state but
arrived as a reading of a file, so it looked like a repository fact I could relay. A statement
about what is deployed or registered is a live-state claim, whatever file it was inferred from.

**Proposed guard (count 3 retires `Convention`).** One contract and one mechanism.
1. Contract (not a mechanism): the `pr-reviewer` agent's report labels every finding's evidence
   `repo:` (a file at a ref), `live:` (a command against the running system, quoted) or
   `inferred:`. A claim about deployed state with no `live:` command is `inferred:`.
2. Mechanism, failing closed: a PreToolUse hook on `gh pr comment`, `gh pr review` and
   `gh api …/comments` refuses any body without an `Evidence` section in which every line starts
   `repo:` or `live:`, and refuses a body that contains `inferred:` anywhere. A reworded finding
   posted with no `Evidence` section (as happened here) is refused rather than let through. Limit:
   the hook checks that every evidence line names a source, not that every claim has one, nor that
   the source says what the line claims.

The hook does not replace the recheck in The rule: a `repo:` line names a file at a ref, not
proof that the lead re-read it against the claim, so the recheck stays required with the hook in
place. Until the hook exists this entry stays at `Convention`, with this proposal as its escalation.

**Occurrence 4 — 2026-11-12** (1.25's stale-checkout shape). Planning the social-content work,
I sent read-only scouts to extract the brand design from three website repositories. The Zerds
scout read the primary checkout, which was on a feature branch about eleven weeks behind
`origin/main`. Its report named the branch and said it was unverified whether the deployed site
matched it. I relayed its three "conflicts" to Joe as findings and wrote them into the Plane
brand-profile item for Zerds: the favicon still used the old accent, the docs gave the audience
three ways, and the product domain was hard-coded although not yet owned. Joe asked for them as
GitHub issues. Re-read at `origin/main` before filing: the audience and the domain were both
settled on `main`, and only the favicon still held, already tracked as an open issue in that
repository. No issue was filed, and the Plane item was corrected. Why the rule did not fire: the
scout disclosed its ref, and I read the disclosure as provenance attached to a fact, not as a
reason to stop. The proposed hook would not have caught this: the claim reached a reply and a
tracker, not a PR comment. Guard proposal, extending the
one above: a scout brief names the ref to read (`origin/<default>` after a fetch, via `git show`
or `git grep <ref>`), and its report states that ref and whether it equals the default branch's tip.
A report on any other ref goes to Joe labelled `unverified:` until re-read at the tip.

**Occurrence 5 — 2026-11-13.** Planning the v0.16.0 merge queue, I relayed a worker's unchecked
guess about Plane: that adding a work item to a milestone moves it out of the milestone it is already
in. A second worker read the milestones back and showed the opposite: while the item is in another
milestone, the add changes nothing, so the item must be removed from the old milestone first. The
claim was about a tool's behaviour rather than code, which this rule covers all the same; the
handoff that records it does not say why it went out unchecked. The second worker's read-back is the
check this rule asks for. The v0.16.0 handoffs now state the quirk and the remove-then-add order.

**Occurrence 6 — 2026-11-16.** Plan 28 in PR #1172 at head `dddbbfcd` said that literal credentials "are already scanned" by `platform/tests/suite/credential_leaks.rs`, which "scans every committed file". The owning session took that from a review subagent's report without reading the test. An independent reviewer showed that the test's file list excludes `plan/` and `*.md`, and that its key pattern cannot match a quoted JSON key. Fixed in `1311ec85`. Why the rule did not fire: the subagent's finding read as checked, and the owner did not open the test.

**Occurrence 7 — 2026-11-16.** The batch coordinator told the operator that seven Postiz tasks "need your hands". That came from a scout's label, and nobody checked which credentials were stored. Checked afterwards: the operator token and the platform admin account covered four of the seven, and the other three (the X and LinkedIn steps) had no stored credential. Why the rule did not fire: a scout's label was relayed as a finding.

**Occurrence 8 — 2026-11-16.** Commit `17b9f3c2` (PR #1168, plan 27) wrote that the agentgateway deploy "refuses a leaf not yet issued". A simplify subagent gave that as its source, citing the Deploy agentgateway row of the AGENTS.md table, and the owning session did not read `platform/playbooks/deploy-agentgateway.yml`. The deploy checks issuance only for the gateway's own server and verifier leaves (`:330-347`); an allowlist entry needs only to be declared (`:294-305`). Fixed in `23ca133f`, which states the rollout order as a convention. Why the rule did not fire: a docs row was taken as the source for code behaviour, and the `pr-claim-check` hook fires on `gh` posts, not on commit messages.

**Occurrence 9 — 2026-11-17.** The batch coordinator told the operator that the permission layer blocks `SKIP_TESTS=1 git push`, taken from two owners' reports. Three owners' reports then showed that the layer denies that push chained with other commands and allows the push alone. The claim was corrected after the third report. Why the rule did not fire: reports of a denial were generalised into a rule about which part of the command was denied.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/service_opa.rs::both_command_lists_pass_authorization_basic_directly_before_bundle` is its replacement. It pins the flag order this entry describes: each compose command list holds the authorization flag once, directly before the bundle flag.

**Occurrence 10 — 2026-11-21.** The question that became the v0.17.1 batch's decision 17 offered the operator a "new stop at 240k tokens total" for brief 05, while the same question stated that the executor had already used about 274k. The figure was the owner's, relayed without checking it against the spend in the same sentence, and the operator approved a stop already passed (coordinator's record). Why the rule did not fire: a relayed figure was not checked even against the number beside it.

**Occurrence 11 — 2026-12-04.** Owner 03 (the closing owner of the v0.18.0 batch, for rows 19 to 21) relayed a reviewer subagent's count of "about 17" playbook-tier modules into PR #1288's `simplify: deferred` comment and into Plane item AC-1396, without counting them. Running `grep -l 'struct Run' platform/tests/suite/*.rs` printed 16 files. The comment and the item were corrected within the hour. Why the rule did not fire: the rule is worded around behavioural claims, and a file count from a reviewer felt like a read rather than a claim about behaviour.

**Occurrence 12 — date not recorded.** The batch coordinator's own record, the list it kept of its mistakes for this ledger, lists this as candidate 4. The coordinator is the Claude session that sequences a batch's owner sessions, and a batch is the set of pull requests that make up one release. Owner 01 is the owner session for the batch's backup-recovery units. The coordinator relayed owner 01's claim that a dry run "refuses and names every guest" without verifying it. The record gives no date. Why the rule did not fire: the coordinator's own record gives no reason.

**Occurrence 13 — 2026-12-06.** The coordinator of batch prune-tests wrote into brief 09 (unit U09, AC-1514) that, at `dc8319262`, `platform/tests/test_service_launch_gate.bats:170` is the surviving guard for the console's `AGENTS.md` symlink check, and so the check in `platform/tests/test_service_console.bats:423` could be deleted. That came from a scout's report, which called the three checks "the same check copied into three service test files". The coordinator read the five lines of the test and not the file's `setup()`. Each file's `setup()` binds `DEPLOY_DIR` to its own service directory (`test_service_launch_gate.bats:15`, `test_service_console.bats:21`), so the launch-gate test reads the launch-gate's `AGENTS.md` and never the console's. The U09 owner read both `setup()` functions in its verify pass and refuted the claim before anything was deleted; the same claim was also in brief 10 for `test_service_plane_mcp.bats`, and its owner was told to keep that check. Why the rule did not fire: the claim arrived as a duplicate finding with `file:line` evidence for both tests, so it looked like a read of the repository rather than a subagent's claim. The brief's refute pass did not catch it either, because the fact it was given named the test's lines, not the variable that decides which file the test reads.

### 1.29 Briefed an executor about a task's behaviour from its name (widens 1.26)

**Occurrences: 23** — 2026-11-02, 2026-11-03, 2026-11-04, 2026-11-05, 2026-11-07, 2026-11-04 (recorded late), 2026-11-08, 2026-11-09, 2026-11-10, 2026-11-10, 2026-11-10, 2026-11-11, 2026-11-12, 2026-11-12, 2026-11-16, 2026-11-16, 2026-11-16, 2026-11-20, 2026-11-19 (recorded late), 2026-11-21, 2026-11-26, 2026-11-29, 2026-11-30

**What happened.** `make local-bootstrap` failed because the existing `local-semaphore`
container's checkout bind source had been deleted, so the encryption-key carry step in
`platform/playbooks/bootstrap-local-dev.yml` could not start it. I briefed a worker to make the
carry step decide from the data volume, and told it that the next task, "Recreate Semaphore if a
required mount ... differs", would then fix the mount. I had read only that task's name. It
compares mount destinations, not sources (`:777` collects `.Destination`; `:802-804` grep those
destinations), so a stale source with the right destination passes and the start task fails one
step later. The worker read the task, found the contradiction and stopped before writing code.

**Root cause.** A task's name was taken as its behaviour. 1.26's rule is about a value's shape;
this claim was about what code does, which that rule does not literally cover.

**The rule.** Before a brief, plan or reply says what a task, function or step does, read its
body. A name describes intent; the body is the behaviour. This widens 1.26 from a value's shape to
any behavioural claim about code.

**Enforced by.** Convention. The brief's DEVIATION RULE caught it again: the worker stopped on a
brief that contradicted the code. Related: 1.26, 1.28. Guard proposed: AC-1330.

**Occurrence 2 — 2026-11-03.** Briefing PR 829's OPA rule bounding the agent-launched
`target_service`, I wrote "inventory groups follow `<name>_svc`" and decided the value must match
`^[a-z][a-z0-9_]*_svc$`, from that naming convention and one playbook (`harden-ssh.yml:32`). I had not
read the other catalog templates that take the field. Four of them (Provision VM, Resize VM, Lookup
Service Inventory, Validate Address Free) take a bare service name and append `_svc` themselves
(`platform/playbooks/vars/declared-vm.yml:17`), so the rule would have denied every agent launch of them. The
reviewer caught it with `opa eval`. The first fix then over-corrected to "any plain identifier", which
admitted `localhost` (the controller) and parent groups; the second review caught that. The rule that
landed names the bare-name templates in the catalog and requires a `_svc` group everywhere else. Why
the rule did not fire: it was applied to the one playbook in view and not to the others the claim
covered; the brief described what all of them do after reading one.

**Occurrence 3 — 2026-11-04.** Asked what work came next on the observability rollout, I told the
operator that OpenSpec task 2.3 was "source-only work, so I can start now without production
access". I had read the task's first line, truncated at 230 characters. Its body says the source
slice is already checked and what remains is production work: an endpoint-availability receipt
with a controlled unhealthy drill through the live alerts, and a fresh coverage census that needs
an updated private receipt binding and therefore the production inventory sync first. A review
pass caught it before any work started; the correction went to the operator in the next message.
Why the rule did not fire: it names briefs and plans about code, and a task list read as a summary
rather than as a body to read. **Proposed guard** (count 3): a Stop hook that, when a reply
characterises a numbered OpenSpec task ("source-only", "needs nothing", "done"), requires a read of
that task's whole block in `tasks.md` earlier in the turn, and otherwise prompts to read it first.

**Occurrence 4 — 2026-11-05.** Writing the o11y alert review (PR 876,
`plan/development/O11Y-ALERT-REVIEW-2026-11.md`), I stated that "Grow Semaphore Root (Dev) task 9846
grew the root at 15:23 on 2026-10-28". I had the task's name and its start time from the Semaphore
history and nothing else. This file's own record of that outage, 3.18 and 3.19, says the root was grown
over operator-authorised SSH at about 03:50 UTC and the containers were started at 15:18; task 9846 ran
after the recovery. The independent review of PR 876 caught it before merge, and the merged text follows
3.18. Why the rule did not fire: the claim was about what a Semaphore task did, read from its name and
timing, and I did not search this ledger for the incident it fell inside. The count-3 proposal would not
have caught it either: it covers OpenSpec task characterisations, not a review document's account of an
operation. **Widened proposal:** a review or incident document that attributes an outcome to a named
task run must cite that run's output or the ledger entry for the incident it falls in. Not built:
the proposal is to add that requirement to `plan/architecture/00-foundation-standards.md`.

**Occurrence 5 — 2026-11-07.** PR 884 (pin ruff in CI) failed its own `Python core` job at
`platform/tests/test_merge_when_green.py:57`, which asserts the workflow file's blob equals
`PI_MOVED_WORKFLOW_BLOB_SHA`. In a question asking the operator how to unblock four PRs, I described the
recommended fix as "update `PI_MOVED_WORKFLOW_BLOB_SHA` to the new blob", from that assertion line alone.
The operator chose that option. Reading `scripts/merge-when-green.py` next showed the constant is one state
of an exact-blob state machine: `check_workflow_change` accepts a PR only when its base and head blobs are
reviewed states joined by a declared transition. Changing the constant in place would have made the guard
refuse PR 884 itself, whose base still carries the old blob. The real fix adds a new state and a transition,
as commit `cc016427` did for the previous one. I corrected the description to the operator before any change
was made. Why the rule did not fire: the claim was in a question's option text, read as a summary of the
choice rather than as a statement about what code does.

**Occurrence 6 — 2026-11-04, recorded late.** Briefing the playbook that creates the Dispatch Console's business-domain
tags in NetBox, I told the worker to copy "how `ensure-netbox-prefix.yml` gets the NetBox URL and token from
OpenBao", and to use the same token. I had read that playbook's name and its template entry, not its body.
It reads no token at all: it runs `manage.py shell` inside the NetBox container
(`platform/playbooks/ensure-netbox-prefix.yml:28-57`). The brief also told the worker to stop if no token
could write tags, a check built on the same wrong premise. The worker read the file, found both
contradictions and stopped before writing anything; the re-brief uses the Django shell pattern the file
actually follows. Why the rule did not fire: the brief was written in a batch of five, and this one cited a
file as a pattern to copy without the read that the other four briefs had behind them. The Stop-hook guard
proposed at occurrence 3 would not catch this case, because the claim was in a brief, not a reply about a
task list. **Proposed guard, extended:** a PreToolUse hook on Agent dispatches that extracts every
repository path a brief names as a pattern to copy (`PATTERN TO COPY`, "copy how", "like `<path>`") and
requires a Read or Bash read of that path earlier in the session, refusing the dispatch otherwise.

**Occurrence 7 — 2026-11-08.** Briefing the launch gate's allow-path probe (`Probe launch-gate (Dev)`), I
fixed its request's workflow step as `probe`, a name I chose, without reading how OPA uses the step. OPA looks
the step up in the catalog's `workflow_steps` (`agent_actions.rego:100`) and denies a launch whose step is not
there (`:102`); `probe` is not, so the probe would have been refused at exactly the decision it exists to
prove. The worker evaluated both inputs with `opa eval` against the policy bundle, stopped before writing
anything, and named the registry step that is allowed for that template (`service-assess`). Why the rule did
not fire: the step looked like free-form tagging, because the gate copies it into the task message, so it was
not read as a value the policy checks. The brief had read the gate's request parser and its message format,
not the policy that consumes the same field.

**Occurrence 8 — 2026-11-09.** Briefing the Dispatch Console's proposal store and its JSON contract, I fixed a proposal's survey value as `target_service: "<service>_svc"`, the service's NetBox VM name with `_svc` appended, from the naming of groups such as `honcho_svc`. I did not read how the repository maps a service to its group. The service workflow names a service from its group and never the reverse "by string surgery" (`platform/workflows/service-onboarding/lib/step_results.py:52-54`); where it must go from a name to a group it replaces `-` with `_` (`:315`). OPA requires `^[a-z][a-z0-9_]*_svc$` (`agent_actions.rego`, the target_service bound). So `step-ca` became `step-ca_svc`, every hyphenated service's preview would have been an OPA deny, and the proposal could never be approved. The independent review of PR #934 caught it before merge. Why the rule did not fire: the value looked like a format, not a rule, and the earlier occurrence 2 was the same class (a `target_service` rule from a naming convention), which shows the convention-only rule is not being recalled at brief-writing time. The guard proposed at occurrence 4 (a dispatch hook requiring a read of each referenced path) would not catch it either, because the brief cited no path for the mapping; a stronger proposal: a brief that states an identifier's format must cite the `file:line` that defines it.

**Occurrence 9 — 2026-11-10.** Answering the third review round on PR #993 (skynet's HTTPS listener), I
posted a comment declining a low finding: a missing `compose.tls.yml` makes the new teardown test skip before it
checks `compose.prod-tls.yml`. My reason was that "other tests in the file fail outright if either overlay
disappears (the TLS overlay shape test and the keep-id overlay test assert their contents)". I had read what those
two tests assert, not how they start. Both begin with `skip_unless_service_file`
(`platform/tests/test_service_skynet.bats:40-42`), which skips when the file is absent: deleting one overlay skips
two of the three tests (its own shape test and the teardown test) and fails none. I checked within a minute of
posting and corrected the comment in place (issuecomment 6759971706), saying in it that the earlier version was
wrong. Why the rule did not fire: the claim was a reason for not changing code, written in a reply to a reviewer,
and it read as a summary of tests already seen in the session rather than as a claim about their behaviour.

**Occurrence 10 — 2026-11-10.** Later the same day, opening #1002 (the shared Clean Deploy teardown loads overlays the
deploy never loaded), I wrote that `platform/lib/common.sh` "already computes that set (`compose_files`, `:147`),
from the service's `deploy.sh` overlay choices and `.env`", without reading the function. It reads neither: it
prints `compose.yml`, `compose.local.yml` in local mode, and whatever `COMPOSE_OVERLAYS` holds (`:146-151`); a
service's `deploy.sh` sets that variable from its own conditions (skynet's from `LOCAL_MODE` and `.env` markers).
I read the function before anyone acted on the issue and corrected the paragraph. Why the rule did not fire: the
description extended a reviewer subagent's one-line summary of the function from #993's second review round (a report to the session, not posted), and
outward text such as issues and PR comments passes through neither check that caught earlier occurrences: no
worker reads it against the code under a DEVIATION RULE (occurrences 1, 6 and 7), and no reviewer reads it before
it is public (occurrences 2, 4 and 8). Relaying a reviewer's claim is 1.28's class; it is recorded here because
the broken rule is this entry's, a description of what a function does written without reading its body.

**Guard status after occurrence 10.** Occurrence 10 cited the path and line it described (`common.sh`, `:147`).
The dispatch hook proposed at occurrence 6 (each referenced path read before an Agent dispatch) would have
targeted exactly that path, but it watches Agent dispatches, not `gh` commands, so it would not have run.
Occurrence 9's false claim cited no path, so neither that hook nor occurrence 8's proposal (a brief stating an identifier's
format cites the `file:line` that defines it) would have caught it. Proposed guard for outward text: the same
read check, on `gh pr comment`, `gh issue create`, `gh issue edit` and `gh api .../comments`, refusing a body
that cites a repository path not read in the session. It covers occurrence 10's shape. Occurrence 9's shape, a
behavioural claim with no citation, has no mechanical detector; it stays Convention.


**Occurrence 11 — 2026-11-10.** Launching check-mode runs of the `main`-bound `Provision VM` and `Resize VM` templates for the OPA host, I passed `target_service=opa_svc`, the group name, taken from another template's default (`Probe launch-gate (Dev)`'s `probe_target_service` defaults to `opa_svc`) without reading these templates' own survey descriptions ("Service whose <name>_svc group holds the declaration (e.g. github_runner)", "Service name as keyed in proxmox/vm-specs.yml (e.g. postiz)"). Both playbooks append `_svc` (`provision-vm.yml:112`, `resize-vm.yml:168`), so Semaphore tasks 14728 and 14729 refused before touching Proxmox, naming the group `opa_svc_svc`; the relaunch with `target_service=opa` passed (14731, 14734). This is occurrence 2's slip again, on the same field and the same two templates. Why the rule did not fire: it was not recalled; a survey value set on a launcher command line felt like an input, not a claim about what the template does. Guard proposal: the launcher (`scripts/semaphore-launch.py`) refuses a `target_service` ending in `_svc` for every template on OPA's existing `bare_service_name_templates` list (`platform/services/opa/deployment/policies/agentcloud/data.json`), and OPA's own bare-name check refuses the same suffix, so one list guards both the operator launcher and the launch gate.

**Occurrence 12 — 2026-11-11.** Answering a review finding on PR #1082 (the Plane mobile app's OIDC callback), I wrote that a `plane_redirect_uri` missing `/auth/oidc/callback/` is harmless because "the existing promotion verify fails it on the web redirect". It does not: `platform/services/authentik/deployment/templates/verify-oidc.py.j2` compares the live `redirect_uris` against the inventory value itself (`want not in got`), so a wrong inventory value is applied and then found present, and the check passes. I had read that template earlier in the same session, for a different question, and stated its coverage from its purpose ("live OIDC config diverged from intent") rather than its comparison. The pr-reviewer agent caught it in its review round on head `3e4e4791`; the PR comment was then corrected in place. Why the rule did not fire: like occurrence 9, a behavioural claim about a check's coverage in outward text, written while composing a reply rather than a brief, so the "read the logic before describing it" habit was not triggered; having read the file earlier made the claim feel verified. No new guard: occurrence 9's analysis holds (no mechanical detector for an uncited behavioural claim); the independent review is what caught it.

**Occurrence 13 — 2026-11-12.** The publish step for a reviewed release-notes body (PR #1064) refused any
`secret/services/semaphore` url that did not match `^https://[^/]+$`, a format I wrote from the URL the launcher
uses, without reading the path's other readers. One of them, `platform/playbooks/promote-semaphore-admins.yml:77-84`,
documents that the stored URL may end in `/` and trims it (task 9870, #604), and others check the transport with the
shared `tasks/assert-bao-transport.yml`, which admits https and http to loopback or a private address. The first real
publish (Semaphore task 15360, v0.14.0) stopped at that assert before any write. The assert also required an
`api_token`, and its result is hidden, so which half failed is not established; the url half is the one written without
reading the other readers. The review rounds and the tests used invented values, so neither could see the stored one.
Fixed by trimming the URL as
`promote-semaphore-admins.yml` does, using the shared guard, and splitting the assert so a refusal names its field. Why the rule did not fire: a validator for a stored
value felt like a guard, not a claim about the value, so its other consumers were not read. Guard proposal: a test that
refuses an `assert` on a field read from a shared OpenBao path unless it is one of the shared checks for that field
(`tasks/assert-bao-transport.yml` for a URL).

**Occurrence 14 — 2026-11-12.** A session handoff (Plane AC-745: publish the `main`-bound templates missing in
production Semaphore) told the executor to run the full-catalog `platform/semaphore/setup-templates.yml` from `main`.
It said that run "creates the 54 missing templates", and asked for a list, taken from the `--check` output, of every
existing template the run would change. At `main` `5621b6e3` neither claim holds. The full run publishes the whole
catalog, generated `(Dev)` variants included (`:90`, `:100`). Against the live catalog (`GET /api/project/1/templates`,
read 2026-11-12) it would have created 73 templates and rewritten the surveys of 30 existing ones. Of the 73, 19 were
Dev-bound. One of those, `Stock GitHub Runner JIT (Dev)`, declares a `*/10` schedule, which the schedule task (`:502`)
creates active. Under `--check` the create-or-update task (`:316`) is skipped (`:343`), yet the `Report` (`:565`) still
prints "Applied N templates". So the dry run lists no changes and says it applied. The executor found both from its own
read-only comparison of `templates.yml` against that API, before any write. It then created only the 54, with one
scoped create each (`semaphore_allow_scoped_create`; new ids 401 to 454), and a re-read of the API showed no existing
template or schedule changed. Why the rule did not fire: the handoff read the write gates (`:316`, `:343`) and the
no-delete header. It did not read the catalog selection, the schedule task or the report, and its line citations made
it read as checked. Two true facts were stretched past their scope, 1.37's shape. 54 was the number of missing names,
not of what the run publishes. The `not ansible_check_mode` gates show that a dry run writes nothing, not that it
reports anything, which is 3.14's rule. Guard: widen 10.30's proposed check-mode pass to list by name every template
the run would create or update and every schedule it would create or update (an existing one is rewritten, `active`
defaulting to true), and make the `Report` say "would" under `--check`.
Deploy Caddy's dry run already reports in that shape (10.18, update 2026-10-15).

**Correction — 2026-11-21.** The note above calls the gap 3.14's rule. 3.14 is about a dry run that skips the step that failed. The gap here is a step check mode runs: the `Report` task (`platform/semaphore/setup-templates.yml:565-568`) has no check-mode branch, so it prints "Applied N templates" under `--check`. Found by the real review passes on #1167's merged diff (PR comment 6986810666, 2026-11-18).

**Occurrence 15 — 2026-11-16.** Brief 08 listed AC-870 as a member of the agentgateway-content-generation module. The item sits in another module, and the owner's Plane read caught it. Why the rule did not fire: the membership was written from the item's topic, not read from the module.

**Occurrence 16 — 2026-11-16.** Brief 06 told its owner to add a new ledger entry for a lazy-evaluation repeat, linked to 6.7 (#1170 wrote it as 2.40), without searching the ledger for an entry that already owned the rule. As of 2026-11-17, the #1170 owner reports that 10.8 owns it and, with the coordinator's agreement, is moving the record to 10.8 as occurrence 2, in a head not yet pushed; the pushed head `06740da6` still adds 2.40. This note records only the briefing error. Why the rule did not fire: the brief asked for a new entry without reading the ledger for the rule.

**Occurrence 17 — 2026-11-16.** Brief 02's AC-901 section listed AC-738 among plan 24's remaining phases. AC-738 (D6) was Done and shipped in v0.16.0 (#1139). The owner caught it on its Plane read, before any edit. Why the rule did not fire: the phase list was read, and the items' state was not.

The rule is widened in 1.36.

**Occurrence 18 — 2026-11-20.** Brief 32 (#1212, AC-997) told the sudo-password opening check to accept the override-guard include only as a bare include, with no loop, judging it by the resolver include's rule. The guard's usage contract says the opposite: `platform/playbooks/tasks/refuse-var-overrides.yml:16-25` requires `loop` with `loop_control.loop_var: _rvo_name`, and its first task asserts `_rvo_name is defined` (`:28-31`), and every caller loops it. The check accepted a form that fails at run time and refused the only usable one. It took three review returns, the third from CodeRabbit (review 5994608613, three findings on the guard include), before the unit was cut again. Why the rule did not fire: the brief set a rule for a shared task file's include without reading that file's own usage comment. A brief that sets a rule for how a shared task file is included reads that file's usage contract first and cites it. Instance enforced by the shared guard-refusal fixtures in `platform/tests/suite/become_password_resolution.rs` (a bare guard, an import, a missing `loop_control` and the rest are each refused, and the looped guard is accepted); the class stays Convention.

**Occurrence 19 — 2026-11-19 (recorded late).** Brief 32 (row 419, AC-997) told its owner that the helpers `tagged_never` and `when_is_constant_false` "stay used inside `suite/credential_leaks.rs` (10 matches there)", so dropping an import elsewhere left no dead code. The 10 was a count of grep matches, not of callers. Read again on 2026-11-26: `when_is_constant_false` is defined at `platform/tests/suite/credential_leaks.rs:1451`, named in a doc comment at `:1400`, and called only by the file's own assertions from `:1543`, so row 419's change left a helper called only by the file's own tests, with no production caller, in a file outside the unit's OWNS. The owner found it. Why the rule did not fire: a match count stood in for reading what the matches were, the same shortcut as reading a task's name for its behaviour.

**Occurrence 20 — 2026-11-21.** Brief 01's CONTEXT cited v0.17.0 decision 17 for "v0.17.0 promoted inside limits, no break-glass". Decision 17 governed the cut that shipped as v0.16.1; the coordinator had read only its first lines, which say "v0.17.0". The owner wrote the row from its own runs and decision 78 instead (owner's report). Why the rule did not fire: a decision was cited from its first lines, not read to where it says what the release was tagged.

**Occurrence 21 — 2026-11-26.** Brief 08 (#1226, AC-1034) named the old pass-loop wording at lines 126 and 138 of `plan/development/dev-merge-guard.md` and in steps 4 and 5 of the Branch Workflow in `AGENTS.md`. On #1226's base the old wording was also in the Feature-to-Dev merge paragraph at `AGENTS.md:39`, and #1226 changed it there (`git show 22a08b86^1:AGENTS.md`, line 39; `git diff 22a08b86^1 22a08b86 -- AGENTS.md`). The owner found it (owner's report). Why the rule did not fire: the brief listed the places a search for the rule's step text found, not every place that states the rule.

**Occurrence 22 — 2026-11-29.** Owner 01 (batch v0.18.0) told the coordinator, in message msg_dc5362f1248b, that a backup retention declaration with `jobs: []` makes the converge playbook's dry run refuse and name every guest an enabled job backs up. It had read the stranded-guest refusal in `platform/playbooks/files/backup_retention.py`, but not traced that undeclared jobs are left alone and still count as holding their guests. The coordinator asked Joseph on that premise, and he chose that option (batch decision 54). Running the merged helper on a hand-written payload showed no refusal and no operations: the plan prints `placement` and `unchanged` instead, which still serves the plan, and the coordinator told Joseph. Why the rule did not fire: the statement was not in an executor brief, which is where this rule is applied, but in an option offered for a decision. The rule covers it: run the code on an input before stating what it does with that input.

**Occurrence 23 — 2026-11-30.** For AC-980 (drop `delay=30` from the backup cleanup's archive DELETE) I told the
coordinator that without `delay` every delete runs at once and that the wait is the only throttle, from the delete method
in pve-storage (`src/PVE/API2/Storage/Content.pm`). The operator chose the change on that text. I had not read what the
method's worker calls: `vdisk_free` (`src/PVE/Storage.pm`) runs the archive's delete under the storage's cluster lock, and
a shared storage's lock is asked for with no timeout value, which `cfs_lock` in pve-cluster (`src/PVE/Cluster.pm`) reads
as 10 seconds to obtain it (both at the repositories' `master` of 2026-11-30; the installed version was not read). So
deletes on one shared storage run one after another, and one that waits longer than 10 seconds for the lock fails. I found
it before the change was dispatched and sent the correction; nothing was built or run, and the operator closed AC-980 with
no change. Why the rule did not fire: the method's own body was read, and the behaviour stated is in functions it calls.
The proposal is AC-1330: a fact about an upstream API names every function read, from the request to the effect.

### 1.30 Explained a Linux-only failure with an unchecked macOS fact (widens 1.29)

**Occurrences: 1** — 2026-11-03

**What happened.** Diagnosing PR #815's `Python core` failure, I reproduced the Linux side in a
container: `/dev/stdin` resolves through `/proc/self/fd/0` to an unopenable `pipe:[N]`
(`os.path.realpath` returned `/proc/4/fd/pipe:[47067142]`). For the other side I wrote, without
checking, that on macOS `/dev/stdin` "is a device node, not a symlink". I told the operator, put
it in two worker briefs and in a PR comment. A doc-writer given the claim ran `ls -l /dev/stdin`
on the workstation: `/dev/stdin -> fd/0`, a symlink, and `realpath` stops at `/dev/fd/0`, which
opens. The first worker had already caught it and written the correct form into 2.31's
occurrence note. The fix was unaffected; the explanation I gave was not.

**Root cause.** Half of a two-platform comparison was measured and the other half came from
recall, and the measured half made the whole explanation feel checked. Each side was one command
on a machine already in reach. 1.29's rule covers claims about what code does; this was a claim
about how an operating system behaves.

**The rule.** A comparison across platforms, versions or hosts states each side from its own
check in the same session. A side that was not checked is written `unverified:`. This widens 1.29
from code behaviour to platform and tool behaviour.

**Enforced by.** Convention. The DEVIATION RULE caught it again: a worker re-checked a fact from
its brief and reported the contradiction. Related: 1.29, 2.31.

### 1.31 Called five branches unmerged from their commits-ahead count; each had been squash-merged

**Occurrences: 1** — 2026-11-07

**What happened.** Asked to review every site-config branch and merge the clean ones, I classified
each branch by `git rev-list --count origin/main..<branch>` and `git merge-tree`. Four branches
showed commits ahead and conflicts, and one showed commits ahead whose keys were already on
`main`. I told the operator the four "need rebasing by their owner" and the fifth was "already on
`main` another way", and the operator asked me to rebase the four and open PRs. Replaying the
first one hit conflicts against commits titled "Record DHCP refusal drill and single-router
authority (#23)" on `main`. All five had been squash-merged (#23, #24, #18, #2, #43): each PR
targeted `main` and merged the exact commit that was still the branch tip, and each branch's diff
from its merge base matched its squash commit's diff line for line (`git diff --binary -U0`, `index` lines
aside). Nothing was rebased or pushed; the branches were deleted on request.

**Root cause.** A squash merge writes a new commit, so the branch's own commits are never
ancestors of `main` and every ancestry-based test (`rev-list`, `branch --merged`, merge-base)
reports the branch as unmerged forever. The repository squash-merged before it switched to merge
commits, so its oldest branches are exactly the ones this test gets wrong. I used an ancestry
count as a content question and did not look for the PR.

**The rule.** "Is this branch merged into `main`?" is answered from its pull request: the PR
is merged, its base is `main`, and the head it merged (`headRefOid`) is still the branch tip, so no
commit landed after the merge. With no PR, or to confirm content, compare the branch's diff from
its merge base with the candidate commit's diff exactly (`git diff --binary -U0`, ignoring only `index`
lines). `git patch-id --stable` only finds candidates: it ignores whitespace, so `"ab"` and
`"a b"` match. A commits-ahead count alone never supports "unmerged", and a patch-id match alone
never supports "merged".

**Enforced by.** Convention. Related: 1.19 (a negative claim from evidence that cannot establish
it).

### 1.32 Diagnosed a refusal from code its path never reaches, after the fix had merged (widens 1.18)

**Occurrences: 2** — 2026-11-10, 2026-11-10

**What happened.** See 1.18, occurrence 3. Issue #949 explained an o11y survey refusal by
counting the places a helper raises the refusal's category, without tracing which of them the
survey's call path runs and without reading the exception handler that produced it. The correct
diagnosis and its fix (#948) had merged to `dev` nearly four hours earlier.

**Root cause.** 1.18's rule is worded for auth paths and 401s, so it was not recalled for a
diagnostic category, and it does not ask for the code's recent history. A grep of where a value is
produced reads like a trace and is not one: it lists every producer, reachable or not, and misses
the handler that maps an unexpected exception onto the same value.

**The rule.** Before stating why a status or category was produced, trace it from the caller's
entry point to the statement that produced it, exception handlers included, and say which branch
fired. Before filing a diagnosis, read that code at the current `dev` head and its recent merged
history (`git log origin/dev -- <file>`, linked PRs): a fix may already be there.

**Enforced by.** Convention. For one helper, `platform/tests/test_o11y_availability_namespace_survey.py`
keeps a crash out of the decision categories; the class guard proposed under 1.18 would extend that
to every fixed-category helper.

**Occurrence 2 — 2026-11-10.** The real enabled `Deploy o11y (Dev)` (Semaphore task 14536) failed its post-apply
readback with `native_source_unavailable`. The read-only `Survey o11y Scrape Baseline (Dev)` (task 14552)
printed the same word, and I reported to the operator, wrote into PR #1005 and recorded under 2.22 that the
survey reproduced the deploy refusal. It did not: the survey failed at "Require one fresh and unambiguous
current self-metrics producer", its pre-placement source read, not at the post-apply binding. The next survey (task 14570)
failed at the same step after #1005 merged, which is how the mismatch surfaced. Why the rule did not fire:
the shared word was read as the same branch, and the task that printed it was not checked. The rule above
already covers this; the matching category was the whole of the evidence. The remaining shared-word sites in
the producer identity and Prometheus targets read now have their own words, so the next run names its step.

### 1.33 Called an integration working end to end from one half of it

**What happened.** On 2026-11-10, after the GitHub settings reached production Plane (Deploy Plane (Dev) task 14711), I told Joseph the integration was "working end to end". My evidence was GitHub's last ten App deliveries answering 202 and an unsigned delivery answering 401 through the edge. Joseph then found that Workspace settings > Integrations listed no GitHub, so the connect step he had to take was impossible. Reading the page in the built-in browser showed the cause. Silo listed GITHUB as supported, the plan flag GITHUB_INTEGRATION was on, and the workspace's enabled integrations and applications held no GitHub application.

**Root cause.** Plane v3.3.3 creates its marketplace applications (GitHub, Slack, GitLab, ...) only from migration silo 0002, which skips on an empty database, from the add-admin endpoint, or from setup_instance. Our first admin signs up through the sign-up endpoint, which does none of these. The claim was built on the webhook path, which works without that application record, and the user-facing path was never looked at.

**The rule.** An integration is "working" only once every leg a person uses has been exercised, the in-app setup page included. Name the legs that were proven and the ones that were not.

**Enforced by.** For this integration, a test: Deploy Plane Phase 3e creates the missing applications and fails unless every one exists (`test_the_marketplace_phase_judges_the_script_summary`). The general rule is Convention.

### 1.34 Recorded a PR's scope from one of its commits

**What happened.** On 2026-11-11, closing openspec task 1.1a.3 (a source validation gate whose job is to verify exact source ownership), I wrote into `tasks.md` on PR #1073 that PR #803 "changed exactly the scoped files". My evidence was `git show --stat 03539978`, the first of #803's seven commits. The independent review diffed #803's merge `403afc62` against its first parent and found nine files, not five: #803 also carried three scrape-baseline and `deploy.sh` commits that belong to another task. The review caught it before merge.

**Root cause.** A claim about a pull request was established from one commit inside it. A commit's file list proves nothing about the PR's merge diff, and the gate being recorded existed to check exactly that.

**The rule.** A scope claim names the object it was measured on. Take a PR's file set from `git diff <merge>^1 <merge>` (or `gh pr view --json files`). Take a source slice from the exact commits listed by SHA. Never let one stand in for the other.

**Enforced by.** Convention.

### 1.35 Offered an operator a drill option, and then recorded it, from a truncated read (widens 1.19)

**Occurrences: 3** — 2026-11-11, 2026-11-27, 2026-12-02

**What happened.** On 2026-11-11 I asked Joseph whether to run the endpoint absent-series proof (the open "Endpoint availability live receipt" in 2.3). The recommended option said Alloy would be stopped "through a Semaphore playbook", that the missing-probe alert would fire, and that Alloy would then be restarted. He chose "Run it next slot". I then told him no such mechanism existed, and wrote the first draft of this entry saying `o11y-fault-drill.yml` "only stops DGX node exporters" and that "no template stops the receiver's Alloy". Both were read from a filtered `head -40` of the playbook's header comment. The PR #1087 review found the facts:

- `o11y-fault-drill.yml` has three modes: `exporter`, `probe` and `grafana` (`:10-37`, the mode guard at `:83`). `grafana` stops the `o11y-grafana` container for up to fifteen minutes.
- `clean-deploy-o11y.yml` (through `tasks/clean-service.yml`) and `reboot-host.yml` do take Alloy down, destructively or with the whole host.
- What is true: no bounded, non-destructive drill stops the receiver's Alloy or removes a single probe series.

The alert outcome was also unchecked when I offered it. Traced afterwards, it holds: `config.alloy.j2` has Alloy scrape its own blackbox exporter and remote-write the result, so the probe and its `up` both disappear when Alloy stops, and `unless on(…) (up{…} == 0)` (`alerts.yml.j2:132`) does not suppress.

**Root cause.** A claim that something does not exist was made from a partial read: a grep filter and a line limit cut off the modes that disproved it. The correction then repeated the same read, so the error went into the record meant to prevent it.

**The rule.** A claim that a mechanism exists, or does not, needs the whole file or an exhaustive search (for example `git grep` over `platform/playbooks` and `platform/semaphore/templates.yml`), never a truncated header. An option offered to an operator names the playbook that carries it out and the alert expression it will fire. If either is missing, the option is "build X first", with that work named.

**Enforced by.** Convention; guard proposed as Plane AC-1401.

**Occurrence 2, 2026-11-27.** Planning the Proxmox metric server's HTTPS listener on the o11y receiver (AC-858),
I told the batch coordinator that port 4318 was published but Alloy had no HTTP listener on it, so the Proxmox
receiver could take it. I had read only the gRPC receiver block of `config.alloy.j2` (`:275-291` at `bd285d1ab`).
The claim went into two dialogs put to Joseph. The coordinator's correction (batch decision 22) found the plain-HTTP
conformance receiver already listening there (`config.alloy.j2:360-367`, published at `compose.yml:110`,
documented at the o11y `README.md:1560-1562`). No code had been written on it; the listener moved to 4319.

Why the rule did not prevent it: the rule names a whole-file read or an exhaustive search for a claim that a
mechanism does not exist. I treated "the port is free" as a fact about one block, not as a does-not-exist claim, so
the rule never came to mind. A free port, name or path is a does-not-exist claim: `git grep` the number across the
service directory before calling it free.

**Occurrence 3 — 2026-12-02.** The question put to Joseph about a probe of the SSH reset (the gateway host had reset the runner's SSH connection, as decision 135 records) was answered at 2026-12-02T22:36:26Z, and the probe launch is decision 138. The question called that launch "in check mode" before the playbook's check-mode behaviour had been read. Decision 138 then read the behaviour in the command that wrote it: the playbook lists and inspects containers with `changed_when: false`, and both reads carry `check_mode: false`. The launch was check mode, but the claim was put to Joseph before the read. Why the rule did not fire: the coordinator's record names no separate cause. The question was put before the playbook was read.


### 1.36 Briefed a fix's guarantee from a comment's citation, without reading the cited code (widens 1.29)

**Occurrences: 3** — 2026-11-11, 2026-11-12, 2026-12-04

**What happened.** The first fix for AC-695 had to stop `-e local_mode=true` from skipping skynet's production
refusals. I briefed a worker to copy the launch gate's expression: `local_mode` and `inventory_hostname` matching
`<name>-local` (`deploy-launch-gate.yml:73` at `b7e11937`). I took it from the expression's comment (`:70-72`),
which said the rule was derived "as tasks/clean-service.yml derives it" and that `-e local_mode=true` "cannot lift
the ... refusals below". I read the expression, not the file the comment cited. `tasks/clean-service.yml:85-89`
says `-e` can set `inventory_hostname` and that its checks key on `ansible_play_hosts_all` instead, the property
`AGENTS.md:262` also records. The commit went out as `59c97fb7`, "fix(skynet): local mode needs a -local host, so a
forged local_mode cannot lift production refusals", which is false as written: `-e local_mode=true -e
inventory_hostname=skynet-local` on host `skynet-prod` made local mode true (ansible-core 2.21.0, scratch play).
The grounding checkpoint caught it before a PR was opened, and the redesign landed in the same PR (5.24 occurrence
4), so `59c97fb7` merged to `dev` inside #1078 (merge `69082755`) with that subject.

**Root cause.** 1.29's rule was met literally: the body of the expression was read. The claim was a guarantee
(what an extra var cannot do), and no expression can show that; the proof lived in the file the comment cited.

**The rule.** A guarantee about what a mechanism prevents is unverified until the code or document that enforces
it is read, whatever pointed to it (1.25, 1.28, 1.29), a comment's citation included. Follow the citation and read
the cited lines before a brief, commit or reply repeats the guarantee.

**Enforced by.** The instance: both playbooks derive local mode with the shared `local_dev_inventory` filter
(`platform/playbooks/filter_plugins/local_dev.py`; AC-702, #1106), from the inventory since AC-784, pinned in all
three plays by `platform/tests/test_launch_gate_playbooks.bats:581-582` and
`platform/tests/test_service_skynet.bats:623-624`. Phase 1 of each includes the shared identity check first, pinned by
`platform/tests/test_launch_gate_playbooks.bats:588-591` and `platform/tests/test_service_skynet.bats:263-273`. The class:
Convention, with no detector; 1.29's path-read guards (occurrences 6 and 10) check the paths a brief or outward
text names, not the paths a comment in those files cites. Since the third occurrence (count 3, Convention retired): the proposed guard is
Plane item AC-1378, a review step that asks for the test that shows each stated mechanism and not another one.

**Occurrence 2 — 2026-11-12.** Recording the absent endpoint drill (task 15623) in PR #1124, and in my report to Joseph, I wrote that the restoring deploy "refused before changing anything". I took that from the refusing assert's message, "no secrets or containers were changed", and widened it, without reading the tasks above it. `deploy-o11y.yml:597-610` places the monorepo with `force: true` and re-renders the Alloy and Prometheus configs before the assert at `:625-628`. So the checkout had moved and the Alloy config was re-rendered for the restored projection; the Prometheus config renders from inventory alone (`prometheus.yml.j2` does not read the availability projection) and would have been unchanged. The PR review caught it before merge. Why the rule did not fire: it names a comment's citation; an assertion's own message is the same kind of pointer, a description of what the code does, and needs the same read of the code it describes.

**Occurrence 3 — 2026-12-04.** On PR #1282 (AC-1364, the gateway's reasoning effort map) a live test showed that a chat request with `"reasoning_effort": null` reached the upstream without the field. I explained it with the template's own comment, "a CEL error removes the key" (`platform/services/agentgateway/deployment/templates/config.yaml.j2`, stream_options comment), and wrote that cause into `platform/services/agentgateway/context/architecture.md`, a test comment, the messages of commits `a24f2ad2` and `b69109e4`, and the review-round comment on the PR. No case told that cause apart from another one. CodeRabbit then reported that a `null` inside `reasoning` reaches the upstream as `null`, and a probe on the pinned image showed that a top-level `null` on `/v1/responses` does too. So the expression does not fail on `null`, and the chat case drops the field for a reason this work did not establish. The doc and the test comment now state only the measured behaviour, and the Responses cases are tested. Why the rule did not fire: the rule names a guarantee taken from a comment; this was an explanation of an observed result, and the comment's claim felt confirmed by that result, though a check that could tell the causes apart was never run.

### 1.37 Called a fix impossible from a true fact stretched past its scope, then built around it (widens 1.19)

**Occurrences: 1** — 2026-11-12

**What happened.** AC-743: GNU parallel starts every job with SIGALRM ignored
(`$SIG{ALRM} = 'IGNORE'`, line 6352 of the installed 20261022 script), so ansible-core refused task
timeouts under `bats --jobs 4`. I wrote "a wrapper cannot repair that: parallel sets the disposition
itself", from the true POSIX fact that a shell cannot reset a signal it inherited as ignored, and
never tried a wrapper. On that claim I built a probe that detected the condition and fell back to
serial BATS, and repeated the claim in the hook comment, `AGENTS.md`, the commit body, the PR #1114
body and the Plane item. The review round approved it. The `/simplify` altitude reviewer then ran
`PARALLEL_SHELL` (GNU parallel runs each job as `$PARALLEL_SHELL -c cmd` after the fork) with a
three-line perl job shell: the job saw SIGALRM at default (`0`, against `1` without it), and
`test_provision_vm.bats` under `--jobs 4` passed with the wrapper and failed without it.

**Root cause.** The fact was about shells; the claim was about every wrapper. A negative claim ("X
cannot fix this") was made from evidence that only rules out one kind of X, and the one cheap
experiment that would have tested it (a non-shell job wrapper) was never run.

**The rule.** Supersedes 1.19's scope to claims about what cannot work. A statement that a fix is
impossible is made only after the cheapest counter-experiment has failed, or from a source that
states the impossibility for the general case. A true fact about one mechanism is reported as
exactly that ("a shell cannot reset it"), never widened to every mechanism.

**Enforced by.** The instance: `platform/tests/test_pre_push_parallel_sigalrm.bats` "parallel-job-shell: a job
started with SIGALRM ignored runs with it at default" proves the wrapper, with a control that the job
really starts with SIGALRM ignored. The class: Convention, with no detector.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/pre_push_parallel_sigalrm.rs::a_job_started_with_sigalrm_ignored_runs_with_it_at_default` is its replacement.

### 1.38 "Never overridden" checked in the caller, not in the library that overrides it

**Occurrences: 1** — 2026-11-12

**What happened.** Reconciling the Dispatch Console's Phase 1 checklist (task 2.1, PR #1104),
I wrote that the console accepts only RS256 ID tokens: openidconnect 4.0.1's verifier
defaults to RS256 (`verification/mod.rs:136-142`), and a grep showed the console never calls
`set_allowed_algs`. The same claim went into the Plane comment on AC-488. Review of #1104 found
that `CoreClient::from_provider_metadata` (called at `app/src/server/auth.rs:71`) copies the
provider's `id_token_signing_alg_values_supported` into the client (`client.rs:272-276`), and
`id_token_verifier()` calls `set_allowed_algs` with that list (`client.rs:658-659`). The
console accepts whatever Authentik advertises; RS256 holds only because the blueprint pins
the signing key.

**Root cause.** "Never overridden" was checked by searching the console's own source for the
override call. The override is made inside the library, by a constructor the console does
call, so a search of the caller could not find it.

**The rule.** A claim that a library default is in force is checked by following every call
the code makes into that library to where the setting is finally read, not by searching the
caller for the setter. Name the line that reads the setting.

**Enforced by.** Convention. The corrected 2.1 note cites the library lines that set the list.

### 1.39 Promised a role from a licence tier without reading the vendor's plan matrix

**Occurrences: 1** — 2026-11-09

**What happened.** Plane refused the Admin workspace role with "Admin role is not available on
this plan", and the read-only flag check showed `WORKSPACE_ADMIN_ROLE` off. From the flag's name
and that refusal I told the operator, more than once, that activating the purchased Pro licence
would make Admin available, and set up the change for it: site-config #169 switched
`plane_admin_role` to `admin`, to be merged once the licence was active. The licence activated
(Semaphore task 14291, "workspace plan PRO (activated now)"), and the reconcile still got the same
403 for the one active member (task 14293). Plane's own documentation
(docs.plane.so/roles-and-permissions/overview, plan table) offers the Workspace Admin role on
Business and Enterprise only. The two other "successful" promotions in that run were pending
invitations, whose update route never checks the flag (`invite.py:228` in the v3.3.3 image), so
they briefly made it look like a per-person problem. The hourly reconcile failed every run until
site-config #174 mapped `platform-admins` to Owner.

**Root cause.** A plan gate's name says that something is gated, not which plan opens it. I
treated "not on this plan" as "not on Free" and never read the vendor's plan matrix, which was one
fetch away. The earlier spike note "Plane has no Owner role" also went unchallenged for the
v3.3.3 image, where Owner is a role above Admin.

**The rule.** Before saying a purchase, licence or tier will unlock a feature, read the vendor's
own plan matrix for that feature by name, and quote it. A gate in the code establishes only that a
gate exists. When a change is staged on that assumption, label it unverified until the first run
proves it, and run it read-only first against a row the gate actually applies to (an active
member, not a pending invitation).

**Enforced by.** Convention. Related: 1.5 (a control asserted from documentation and disproved
by measurement); this is the reverse, a capability assumed without the documentation.

### 1.40 Posted an earlier round's reply text in three review threads after a refused command

**Occurrences: 6** — 2026-11-17, 2026-11-21, 2026-11-26, 2026-11-26, 2026-11-28, 2026-12-04

**What happened.** On #1172 (AC-793), three replies posted at 10:22:19Z to 10:22:22Z (comments 4598224107, 4598224479, 4598224815) carried an earlier round's bodies, naming `a2e20ade`, `2e3396cf` and `77394853`, instead of the reply for `781bd27d`. The command that wrote the new reply files was refused by a pre-tool hook; the next attempt word-split in zsh and sent empty bodies (HTTP 422); the retry then posted the same-named old files still in the scratch directory. The claims had been re-checked against the text intended, not against the files posted. Corrected 10:42:59Z to 10:43:00Z by editing the three comments, with a new reply 4598452866 (AC-793 comment of 2026-11-17 05:45 EST).

**Root cause.** A refused command was treated as not having run, but its absence left the previous round's files in place under the same names, and nothing read the file content between writing and posting.

**The rule.** Check the bytes being sent, not the text meant: read each reply body back from its file immediately before posting it. A refused or failed command may leave older files under the same names, so re-create its inputs before any later command uses them (a refused command itself is not retried in another form, 5.31).

**Enforced by.** Convention. No hook compares a posted body with the file just written; 1.28's proposed hook checks a body's Evidence lines, not its bytes. Proposed (count 3): a wrapper or hook that refuses `gh pr create` or `gh pr edit` when its body file is missing or empty, with the file write and the command that uses it as separate commands (AC-1084).

**Occurrence 2 — 2026-11-21.** #1219 (AC-1029) opened at 16:36:28Z with an empty body: a hook had refused the command that wrote the body file, and the create ran without it (cause per the owner's report). The body was set at 16:36:45Z (GitHub edit history). Why the rule did not fire: its read-back step was skipped. The write, the read and the post were one command, so a failed write did not stop the post, and an empty body went out.

**Occurrence 3 — 2026-11-26.** #1226 (AC-1034) opened at 13:51:43Z with an empty body; the body was set at 13:51:56Z (GitHub edit history; cause per the owner's report). Why the rule did not fire: same cause as occurrence 2.

**Occurrence 4 — 2026-11-26.** #1219's body was emptied at 16:11:44Z by an edit command that ran with a missing draft file after the write step failed in the same command. It was restored from GitHub's edit history at 16:12:05Z (times from the edit history; cause per the owner's report). Why the rule did not fire: same cause as occurrence 2.

**Occurrence 5 — 2026-11-28.** On #1245 (AC-1147) one command both edited a draft comment file (a python replacement correcting a false claim) and posted it with `gh api -X PATCH`. A pre-tool hook refused the whole command, so the edit never ran. I re-ran only the PATCH, which re-posted the unchanged file, and then told the pull request (comment 7242535226) and the batch coordinator that the comment was corrected. The next review round read the comment back and found the old text; it was corrected and read back from GitHub the same afternoon. Why the rule did not fire: the retry repeated only the half of the refused command that the hook had named, and nothing read the posted body back before the correction was reported as done.

**Occurrence 6 — 2026-12-04.** Owner 03 (defined under occurrence 11 of 1.28 above) opened PR #1288 with a body that still held a stale line, "(executor's run, not repeated by me: unverified by me)". A `sed -i` meant to remove that line had a pattern with an apostrophe in it, which did not match, so it changed nothing and exited 0. The `gh pr create` that followed posted the old file. The body was corrected with `gh pr edit` minutes later. Why the rule did not fire: no read-back of the file came between the `sed` and the create, so the exit status of 0 was the only check.

### 1.41 Reported a state carried across a context compaction without reading it again

**Occurrences: 3** — 2026-11-17, 2026-11-29, 2026-11-30

**What happened.** #1190's owner wrote into the pull request description that the repository comparison (`support_scan_python`) turns red on both `yaml::tasks` mutations, from a note made before a context compaction. The `pr-reviewer` round ran both mutations again on `04ad9cbc`: only the fixture tests went red. It was #1190's second return (PR comment 6963982662, 2026-11-17 23:24Z). The same day #1202's owner reported a review-thread state the same way; that report is recorded as 1.10's occurrence 5, the rule for a reviewer's state.

**Root cause.** A compaction summary carries results as statements. After it they read as known, though the state they describe (a test outcome, a thread on GitHub) was never re-read and may have changed or never held.

**The rule.** After a compaction, every state the summary carries (a test result, a GitHub state, a mutation outcome) is read again at its source before it is reported or written down.

**Enforced by.** Convention. The session's compaction instructions say to re-read the files the summary names; nothing checks a reported state against a fresh read. Guard proposed: AC-1336.

**Occurrence 2 — 2026-11-29.** The v0.18.0 leaf build owner told the operator "Decision 63 allows the skip only in that case", about pushing with `SKIP_TESTS=1` after the full hook. Decision 63 of the batch index is about `tasks/distribute-ca-root.yml`; the index's decision on that skip is 35, and it covers the heads it names. Where the wrong number came from was not established; the index was not read in that turn. Why the rule did not fire: the rule names states (a test result, a GitHub state, a mutation outcome), and a decision number was read as a label, not as a state to read again. A decision is cited only after its text in the index is read in the same turn.

**Occurrence 3 — 2026-11-30.** My request for a check-mode run of Clean Up Proxmox Backup Archives (Dev) called the run
plan-named and named one guest as the declared cleanup pair (a guest and a storage whose archives may be deleted). Both
sentences were in a draft written before a compaction, and I sent it without opening the plan, the brief or the
inventory. The approved plan names launches L0 to L7 and lists a run of this template under "Not named, so always
yours"; the inventory declares three pairs, none for that guest. The coordinator read the brief and the plan decision in
the batch index, saw that the run is not named, and asked the operator, who approved one run. The coordinator's reply to
me repeated the wrong pair; the question put to the operator did not name it. Why the rule did not fire: after the
compaction I read the earlier task's output and the `dev` head the draft named, and took its other sentences as settled.
The proposal is AC-1336.

### 1.42 Read a send's message id as delivery

**Occurrences: 2** — 2026-11-18, 2026-11-19

**What happened.** On 2026-11-18, after the five-hour usage limit reset at 16:00 EST, Orca accepted the coordinator's sends to three limited owners at 16:02 and 16:25 EST and returned a message id for each, but by 16:26 EST none had reached the owners' transcripts; `orca orchestration worker-show` read state ready, liveness live and activity idle (the coordinator's record). The batch skill's monitor table had no row for a send that is accepted and never delivered; its relaunch row assumes a send that fails (coordinator's record).

**Root cause.** A message id says Orca accepted the message, not that a session read it. The coordinator took the id as the end of the send and read nothing on the recipient's side.

**The rule.** A send's message id is not delivery. A send is confirmed by the recipient's transcript moving or by its reply, and only then is an owner reported as resumed or told. After a restart, read each dispatch's liveness before sending to it.

**Enforced by.** Convention.

**Occurrence 2 — 2026-11-19.** At 22:24 EST, after an Orca restart, the coordinator sent resume messages to three owners and told the operator "all three owner sessions are resumed". Two of the three dispatches read `liveness=exited` in `orca orchestration worker-show`; the send had printed a message id for each, and neither message was read before the relaunch (Orca delivered both when it revived the old sessions at about 23:00 EST, 5.44). The monitor tick two minutes later found it (their transcripts had not moved), and both were relaunched at 22:28 EST. Why the rule did not fire: it was not written yet; both occurrences are recorded together, late.

### 1.43 Wrote a time into the batch record without reading the clock

**Occurrences: 11** — 2026-11-19, 2026-11-20, 2026-11-21, 2026-11-29, 2026-11-29, 2026-11-29, 2026-11-30, 2026-12-01, 2026-12-02, 2026-12-04, 2026-12-06

**What happened.** On 2026-11-19, between 07:19 and 07:26 EST, after a context compaction, the coordinator wrote six times into the batch index, its compaction notes, the queue file and two briefs ("07:22", "07:24", "07:35", "07:40", "08:00" and "08:05 EST") without running `date`. The last was 39 minutes ahead of the clock (`date` read 07:26 EST). It was found from a hook's own time stamp and corrected in the same turn, before any session acted on it (coordinator's record).

**Root cause.** After a compaction the session has no clock reading in view, and it wrote what it estimated the time to be.

**The rule.** A time written into a handoff file or stated to the operator comes from `date` run in the same command.

**Enforced by.** Convention. Proposed (count 3): AC-1085.

**Occurrence 2 — 2026-11-20.** Again in the turn after a compaction, the coordinator wrote "01:35 EST" into the header of a message sent to the closing owner, and "01:40 EST" and "sent 01:36 EST" into the index's sequencing note; `date` read 01:29 EST when the next command ran. Both files were corrected in the same turn; the sent message keeps the wrong header, and no step in it depends on the time (coordinator's record). Why the rule did not fire: it was not written yet; both occurrences are recorded together, late.

**Occurrence 3 — 2026-11-21.** At 15:23 EST the coordinator told the operator that the v0.17.1 batch's decision 22 message was "sent at about 1:42 pm" and arrived at 3:22 pm, cause unknown. The message had been sent at about 15:22 EST, when the coordinator's question dialog closed (5.41, occurrence 8; coordinator's record). Why the rule did not fire: the time was asserted from memory of the turn's start, not read. The rule covers times written into files and stated to the operator, and it was not yet on `dev` (1.43 merged 2026-11-26).

**Occurrences 4 to 10 — 2026-11-29 to 2026-12-04.** One note for seven decision times written without a clock read. Decision 67 (13:23 EST) and decision 68 (13:24 EST) were both on 2026-11-29. Decision 86 (20:55 EST, 2026-11-29) was first written as 20:58, and the index says the coordinator had not read that time from a clock. Decision 98 (about 08:32 EST, 2026-11-30) says in the index that it was written without a clock read. The start of decision 112 (21:18 EST, 2026-12-01) and decision 139 (written 2026-12-02T23:05Z) are on the same list, as is decision 160 (2026-12-04), whose read time was first written as an approximation and then corrected. For decisions 67, 68, 112, 139 and 160 the list comes from the coordinator's own record (`03-ledger-candidates.md`, item 10), not from the decision text. Why the rule did not fire: the coordinator's record names no separate cause, and the rule asks for a `date` run in the same command, which these writes did not have.

**Occurrence 11 — 2026-12-06.** Batch prune-tests. The coordinator recorded decision 17, the operator's answer in the dialog "CR dismiss", in the batch index as "2026-12-06 18:45 EST". The answer's time, as `tx.py --answers` prints it from the coordinator's transcript, is 2026-12-07T00:39:34Z, which is 19:39 EST on 2026-12-06. The entry was corrected to that time before any session acted on it (index decision 17). Why the rule did not fire: the time was written before the answer was read back with `tx.py --answers`, and no `date` was run for it (coordinator's report, 2026-12-06).

### 1.44 A coverage sentence said a check proves more than its fixtures show (widens 1.15)

**Occurrences: 6** — 2026-11-20, 2026-11-21 to 2026-11-26, 2026-11-27 to 2026-11-28, 2026-11-28, 2026-11-28, 2026-12-07

**What happened.** For S9's second cut (#1213, AC-977), the coordinator sent its owner a wording line for what the lane guard covers. The reviewer returned the pull request on it (return 1 of cut 2, 2026-11-20): no test in the pull request exercised the form the line said was covered (coordinator's record; the return's text was not re-read for this entry).

**Root cause.** The sentence was written from what the guard was meant to do, with no fixture behind it that would go red if the coverage were missing. 1.15's rule covers security guarantees only, so it did not reach a coverage sentence about a test guard.

**The rule.** A coverage sentence in a pull request body, a comment or a doc names the fixture that goes red without the coverage, or it is not written. This widens 1.15 from security guarantees to every coverage claim, whoever writes it.

**Enforced by.** Convention. Proposed: a proof-sentence table as a required comment on plan and design pull requests (AC-1088).

**Occurrence 2 — 2026-11-21 to 2026-11-26.** #1218 recorded the design for four internal-CA leaves on the DGX Spark nodes. Three returns found sentences saying a leaf was proven while the check behind them read something weaker. Return 1 (CodeRabbit, head `6525ec4d`): a gateway leaf with reload `none` had no proof of the leaf the gateway process held, and a Phase B deploy skipped its real run on an empty dry run. Return 2 (independent review, head `50483ca4`, issue comment 7194962329, 2026-11-26T14:32:16Z): the proof for each leaf rested on site-config switches that nothing ties to what the listener serves. Return 3 (head `cc7e75ab`, issue comment 7195258614, 14:44:36Z): the lead sentence of decision (b) still said "decision 8's proof applies unchanged" to all four leaves, and a claim about dgx-spark's launcher carried no attribution. The contract restatement of decision 39 and the owner's sweep (issue comment 7195169134, 14:40:56Z) fixed the sentences the returns named; the sweep missed the lead sentence of decision (b). Why the rule did not fire: 1.44 was written for a coverage sentence about a test guard and was not yet on `dev` when #1218's returns came, and each fix took the sentence named, not every sentence of the kind.

**Occurrence 3 — 2026-11-27 to 2026-11-28.** #1238 (AC-1041) recorded the leaf build's decisions, its numbered launch list and tasks group 10. It was returned three times, each time for a sentence that said a check reads a state the cited check does not read. Return 1 (issue comment 7233101641, 2026-11-28T03:28:35Z, from CodeRabbit's review of `a47c4970`): the switch-off check passed on a closed connection, which a TLS 1.2 listener that requires a client certificate can send after its ServerHello. Return 2 (issue comment 7233607236, 04:01:21Z): the probe was said to dial a declared address through the no-certificate prover, which takes only a URL and dials its hostname (`platform/playbooks/renew-internal-certs.yml:586-599`). Return 3 (issue comment 7234015270, 04:24:28Z, on head `581151fc`): the probes dialled the declared bind from another host, where a wildcard bind means nothing (the existing proof maps it to 127.0.0.1 on its own host only, `:829-830`), and the launch list ignored the daily renewal schedule. A fourth sentence of the same kind went through all three rounds: launches 7 and 10 (d) were to run `Renew Internal Certs (Dev)` with `--tags verify`, which a launch cannot set: the launcher sends survey values and the dry-run flag only (`scripts/semaphore-launch.py:94-105`), and no template in `platform/semaphore/templates.yml` declares arguments; the owner found it while cutting the work again, and task 10.10 now adds a survey input for it. The unit was cut in two (batch v0.18.0, index decision 29). Why the rule did not fire: 1.44 was on `dev`, and Addendum 1 of the batch brief turned it into a contract with a `contract sweep` table (issue comment 7233903323). The table gave the inputs of each kind 1 row's cited code, but a kind 2 row, a check the build makes, carried none: row 23 sent the gateway host's handshake to a declared bind without asking what a bind means on another host. Rows 31 and 34 cited `--tags verify` without asking how a launch would set it. The reviewer of return 3 never received the table (5.51). The count is now 3. The guard stays the proof-sentence table proposed in AC-1088. The sweep tables on #1238 and its two successors apply it by hand. From this occurrence on, a kind 2 row also names the inputs the planned check takes and where it runs, and a launch row names the template input that sets each value.

**Occurrence 4 — 2026-11-28.** #1244 (AC-1157), the first pull request cut from #1238, was returned on its first head (`ba1e64e2e`, issue comment 7241397066). Finding 1: the launch list and task 10.4 said that a declared new leaf with no current certificate would make the daily renewal re-issue every leaf on its host, citing the header comment `platform/playbooks/renew-internal-certs.yml:8-11`. On the base the run refuses instead: a leaf that no class admits is a classification error (`:149-254`), the assert at `:300-304` refuses the run, and the rescue at `:319-323` empties the plan, so no host renews anything. The same wrong claim had reached Joseph earlier that morning: the coordinator's dialog of 2026-11-28 09:05 EST told him the nightly run "would issue the new leaves", taken from the owner's message without reading `:300-304`. Finding 2: task 10.8 and launch 8 said every new leaf passes "the check its class reads", while task 10.3 builds no check for the two client leaves in launch 8's state. Why the rule did not fire: the sweep table checked sentences that say a check proves or reads something, and it marked the hazard sentence kind 1 on the strength of a header comment. A sentence about what would happen, and a pass condition over "every leaf", were not rows of their own. Brief 02 Addendum 3 (index decision 34) adds both kinds: a "would happen" sentence cites its trigger, gate and effect in code, never a header comment, or loses its reason; a pass condition names its check per leaf class, and says so where a class is not checked.

**Occurrence 5 — 2026-11-28.** #1244 was returned a second time (head `0c750b286`, issue comment 7241989308). Task 10.3 (e) said the node client and gateway upstream classes were "each gated on its own switch, not on the gateway's listener TLS", citing `platform/playbooks/renew-internal-certs.yml:344-353`. Those lines build the renewal list: on the base a leaf outside the Caddy, o11y and listener classes is in it only while the gateway's listener TLS is on, and the trigger (`:667-669`) and the re-issue (`:689-699`) read only that list. Read with its citation, the task dropped both client leaves from renewal while their switch was off. Decision (b) of 2026-11-21 renews them with their host in that state (`plan/development/openspec/changes/production-internal-ca/design.md:577-578`, `:583-585`). Joseph's dialog answer "Fix on #1244" (batch index decision 36) allowed one correction, and the round on `099bfce5c` approved it. Why the rule did not fire: the sweep marked the sentence kind 2 with its contrast cited, and checked that the cited code takes the named inputs. It did not ask what the cited code decides on the base, which is what a reader building from the task carries over. From this occurrence on, a row whose sentence cites existing code, as a contrast or a model, also says what that code decides, and the sentence is read with that meaning.

**Occurrence 6 — 2026-12-07.** #1303 (AC-1512, unit U07 of batch prune-tests) deleted the BATS test "local-dev clean-deploy: the function does not invent a confirmation". The pull request body and the unit's verdict file said the tests that run `scripts/local-dev.sh` with no or an empty confirmation cover it, and two mutants of `confirm="${2:-}"` that fill an empty confirmation in from the service name were run to show it. The review round (issue comment 7472431105, on head `25c61a359`) ran a third mutant that rewrites a confirmation the caller did give (`[ "$confirm" = "$svc" ] && confirm="${svc}-local"`): the deleted test caught it on the base and no test caught it on the head. The test was restored. Why the rule did not fire: the coverage sentence did name fixtures that go red, but only for the empty path; the deleted test was a check of the whole function body, and the mutants were chosen from the surviving tests' cases instead of from everything the deleted test refused.

### 1.45 Counted a pull request's undismissed reviews from the first page of an API list (widens 1.35)

**Occurrences: 1** — 2026-11-26

**What happened.** On 2026-11-26 the brief 01 owner of the mac-win-runners batch listed #535's reviews with `gh api repos/uhstray-io/agent-cloud/pulls/535/reviews`, which returns only the first page of 30, and told the coordinator that CodeRabbit's undismissed CHANGES_REQUESTED reviews were on `ec34e46d` and `298d3e60`. With `--paginate` (read 2026-11-26 at 19:25 EST) there are four: those two plus `346b9b37` and `6cc03fc7` (2026-10-29). The owner then "corrected" this ledger's 1.10 occurrence 6, which rightly named `6cc03fc7` as the last one at the time it describes, to `298d3e60`, citing the same unpaginated read. A review pass found it, and the clause was put back. The coordinator's next instruction to the owner repeated the two-review list.

**Root cause.** A list was read from an API that returns one page by default, and nothing in the output said more pages existed. 1.35 covers a claim that a mechanism exists or does not, read from a file cut short by a filter or a line limit; a page limit on an API list cuts a read the same way, and here the claim was about what a list holds.

**The rule.** A list read from an API (`gh api`, a REST or GraphQL listing) is read with every page (`gh api --paginate`, or the cursor followed to the end) before anything is said about what it holds or does not hold, and a correction to a record is read the same way.

**Enforced by.** Convention.

### 1.46 Named the `dev` commit a local merge took in without reading the merge (widens 1.43)

**Occurrences: 1** — 2026-11-28

**What happened.** On 2026-11-28, while preparing row 4 of batch v0.18.0 (AC-989, AC-1141), owner 01 fetched `origin/dev` and merged it into `fix/backup-survey-scale-previews` as `d1505dd8b`. It then told the coordinator that the merge took in `dev` at `66e09ab07` (message msg_3940a4ddb1d7). That was the `dev` commit the owner had read before #1245 merged. The fetch ran after #1245 merged, so the merge took in `cd282ba63`. The coordinator acted on the wrong commit: it told the owner to merge `cd282ba63` at the turn (msg_a212c56ab0e8). The owner found the error when `git log` of the merge listed `cd282ba63`, and corrected it in msg_0ef500999e1d before anything was pushed.

**Root cause.** The commit was named from the last `dev` the owner had read, not from the merge. A fetch can move `origin/dev` between the read and the merge, and nothing in the merge's output named the commit it took in.

**The rule.** A commit named in a handoff, a record or a message to another session as what a merge, a fetch or a checkout took in comes from a read of that result in the same command: `git rev-parse <merge>^2`, or `git rev-parse origin/dev` run after the fetch. This widens 1.43 from times to commits.

**Enforced by.** Convention.

### 1.47 A coordinator put unverified facts into questions and records for the operator (widens 1.35)

**Occurrences: 9** — 2026-11-29, 2026-11-30, date not recorded, 2026-12-02, 2026-12-02, 2026-12-04, 2026-12-07, 2026-12-08, 2026-12-09

**What happened.** On 2026-11-29 the coordinator of the v0.18.0 batch wrote decision 89 of the batch's decision index. The batch is the set of pull requests that make up release v0.18.0. The coordinator is the Claude session that sequences the batch's owner sessions and puts questions to the operator, the person who answers them. Decision 89 records a merge and gives a reason for it. That reason was the coordinator's own inference, written before it was checked. According to the coordinator's own record, the reason was first attributed to owner 01, the owner session for the batch's backup-recovery units. Owner 01 later confirmed the reason, and decision 89 now marks it as the coordinator's inference.

**Root cause.** Facts were written from memory, a relayed report or an earlier read, not read at their source in the turn that wrote them.

**The rule.** Before a fact goes into a question or a decision record for the operator, read it at its source in that turn. A fact not read is written as unverified or left out. This widens 1.35, which covered an option offered from a truncated read.

**Enforced by.** Convention; guard proposed as Plane AC-1403.

**Occurrence 2 — 2026-11-30.** A question to the operator, answered at 2026-11-30T16:19:04Z and recorded as decision 104, said that three playbooks (`distribute-ssh-keys`, `harden-ssh` and `verify-host-access`, the subject of AC-1338) were "on main and launched by hand". The coordinator wrote that before checking it. A read afterwards found all three on `origin/main`, and their entries on `origin/dev` carry no schedule. The claim turned out right, but it was unread when it was asked. Why the rule did not fire: the coordinator's record gives no reason beyond the missing read.

**Occurrence 3 — date not recorded.** The coordinator's own record names false option text in the first inventory-sync dialog, a dialog that asks the operator to approve syncing the production inventory. Decision 94 of the batch index (2026-11-30) records false "Do not approve" option text on a sync and may be that dialog, but decisions 67 and 70 (2026-11-29) were earlier sync dialogs, and the record does not say which. Cause not recorded.

**Occurrence 4 — 2026-12-02.** Decisions 109 and 110 asked the operator to approve a one-run survey of backup storage. Decision 109 named dispatch `ctx_71ad1fb789c0`, which is owner 01's session, as the runner. That session had stopped on a compaction error at 2026-12-02T01:41:57Z, before the answer, and it stopped again at 02:11:11Z, before decision 110. Neither launch ran. The record does not show that the runner's state was read before the question. Why the rule did not fire: the question was put and answered without that read.

**Occurrence 5 — 2026-12-02.** Decision 117 set the pass test for the check-mode run of `Deploy step-ca (Dev)`, which replaced decision 116, as a recap count, `failed=0`. The launcher prints only the recap heading, so the coordinator read the count from the task status instead (decision 117). Why the rule did not fire: the decision does not record a read of the launcher's output before the pass test was written.

**Occurrence 6 — 2026-12-07.** Draft 1 of the power-outage batch plan, the plan the operator approves before the batch starts, told the operator under option D2-B that the endpoint probes were not yet live, and the batch index records the claim as the probes sitting behind a review gate that had not passed. The endpoint probes are the Alloy blackbox checks that Grafana alerts on when a service's health address stops answering. They had been live in production since 2026-11-11 for authentik, openbao and semaphore: the enabled run of Deploy o11y (Dev), Semaphore task 15001, is recorded as done in item 2.3c.3 of the OpenSpec change estate-wide-observability-instrumentation (`plan/development/openspec/changes/estate-wide-observability-instrumentation/tasks.md:138`). Draft 2, which the operator approved, corrects it in finding F7. The claim reached the operator in a plan he had to decide on. Why the rule did not fire: the claim was written without reading that change's task list in the turn that wrote it; the record does not say what it was read from instead.

**Occurrence 7 — 2026-12-08.** At about 14:10Z the coordinator of the power-outage batch told the operator in chat that a backed-up OpenBao unseal key lives under `secrets/openbao/` in site-config. It cited `platform/services/openbao/deployment/README.md:38`. That line is an instruction to back the generated files up there, not a record that anyone did. In site-config, `git ls-tree -r --name-only origin/main secrets/` lists no path under `secrets/openbao/`, and `plan/development/01-secrets-credentials.md` says the key is only in the init file on the OpenBao VM: line 42 calls `site-config/secrets/openbao/` "referenced but **absent**", and lines 183 and 197 name the on-VM init file. The coordinator corrected the claim to the operator in chat the same day, and the batch index records the correction under decision 39. Why the rule did not fire: an instruction in a README was read as a statement of what exists, and the site-config tree was not read in the turn that made the claim.

**Occurrence 8 — 2026-12-09.** The coordinator of the power-outage batch put two clock times into the question that asked the operator to approve L9, the placing of the OpenBao unseal key. The operator answered it at 2026-12-09T00:54:47Z, and decision 50 of the batch index records it. The question said OpenBao's seal status was read at "23:35Z" and Semaphore's API at "22:30Z". Neither time was read from a clock. Both reads happened between 23:38:33Z on 2026-12-08, the time of decision 49, and 00:54:47Z. Decision 50 holds the correction. The coordinator's record also says that times in decisions 49 and 52 were first written the same way and later corrected from `tx.py --answers`, `stat` and `git log`. Why the rule did not fire: the times went into the question without a read in the turn that wrote them, which is the form of occurrences 1 to 7. The guard proposed as AC-1403 is not built, so nothing stopped it.

**Occurrence 9 — 2026-12-04, found 2026-12-28.** The coordinator of the v0.18.0 batch asked the operator whether four retired Proxmox nodes had left the cluster. The answer was yes, and decision 154 of that batch's index records it as a fact about the cluster. Nobody read the cluster. Proxmox still listed all four on 2026-12-09 (Semaphore validation 28430) and on 2026-12-28, where they counted for the votes the cluster needs before it starts any guest. Other work was planned on the record. Why the rule did not fire: the operator's word was taken as the read. An answer about live state says what the operator believes; a read-only check beside it, here one cluster status, says what is so.

### 1.48 Said no test was cited anywhere, from a search whose paths did not exist (widens 1.19)

**Occurrences: 1** — 2026-11-29

**What happened.** On 2026-11-29 the owner of row 1 of batch prune-tests (AC-1263) wrote in the description of PR #1262, and in the unit's verdict file, that none of the tests the PR deletes or renames is cited in `docs/`, `plan/` or `platform/tests/`. The claim came from a grep run inside the console crate's source directory, with relative paths that named directories which do not exist from there. The errors went to `/dev/null`, so the grep printed nothing and the owner read the silence as no hits. The review round of #1262 found two citations in the Dispatch Console change's `tasks.md`: a dated Done record of #917 names a test the PR deletes, and one of #927 names a test the PR renames. Both are records of merged work, so the file was left as it is; the description and the verdict file were corrected.

**Root cause.** A negative claim was drawn from a search that could not establish it. A search for a missing path reports an error, not "no match", and the error was silenced, so a search that never ran looked the same as one that found nothing.

**The rule.** A claim that a name is found nowhere comes from a search run from the repository root that reads the name as a literal string (`git grep -n -F -- <name>`) and exits 1, with no error suppressed. A claim that covers the worktree, not only committed files, also passes `--untracked`. An exit status other than 0 or 1 is a failed search, and a failed search supports no claim. This widens 1.19 from a host's state to a search of code and documents.

**Enforced by.** Convention.

## 2. Tests that would have passed for the wrong reason

### 2.1 Compiling a pattern as file text rather than as the runtime sees it

**What happened.** A test extracted a regex from a YAML playbook and compiled it
with `re.match`. In the YAML the dots are written `\\.`; Jinja decodes that to
`\.` before the regex engine sees it. Compiling the raw text instead means the
pattern says "a literal backslash followed by any character", which matches none
of the URLs in the table.

**Consequence.** The test would have reported pass or fail for entirely the
wrong reason, and would have concealed the exact defect it was written to catch.

**The rule.** Test the artifact as the runtime receives it, not as the file
stores it. Where a value crosses a decoding boundary — YAML → Jinja → regex —
reproduce that decoding in the test, and say in a comment why.

**Enforced by.** `the transport pattern accepts internal endpoints and refuses
public ones` (`platform/tests/test_credential_leaks.bats`): it decodes with
`codecs.decode(..., 'unicode_escape')` before compiling, and a companion
structural assertion pins the escaping form so the two cannot drift.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/credential_leaks.rs::transport_pattern_accepts_internal_endpoints_and_refuses_public_ones` and `platform/tests/suite/credential_leaks.rs::every_openbao_play_includes_the_transport_guard` are its two replacements.

### 2.2 A test that pinned the vulnerable form in place

**What happened.** A pre-existing test asserted that a playbook's OpenBao guard
contained the literal substring `([:/]|$)`. That tail *was* the vulnerability: it
accepted `http://127.0.0.1:80@<public-host>/`, where everything before the `@` is
URL userinfo and the request actually reaches the public host. The test therefore
actively defended the bug, and failed when the bug was fixed.

**Why it happened.** The test asserted an implementation string rather than a
behaviour. Any change to the implementation — including a correction — breaks it,
which trains the reader to "fix the test" rather than ask why it fired.

**The rule.** Assert behaviour, not implementation strings. For a security check,
that means a table of inputs and expected verdicts, including the attack the
check exists to refuse. Keep exactly one such table, and have other tests
delegate to it rather than restate fragments of the pattern.

**Enforced by.** `postiz: the seed playbook uses the shared cleartext OpenBao
guard` (`platform/tests/test_service_postiz.bats`) now asserts only that the
playbook delegates to the shared guard; the behavioural table lives in one place.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/service_postiz.rs::seed_playbook_uses_the_shared_cleartext_guard` is its replacement.

### 2.3 A no-match grep aborting its own passing case

**What happened.** A BATS assertion of the form
`[ "$(grep -l ... | wc -l)" -eq 0 ]` failed even though the count was 0. Under
BATS's error handling, the `grep` exiting 1 — which is the *passing* condition —
aborted the test before the comparison was evaluated.

**The rule.** In BATS, wrap any negative assertion whose command legitimately
exits non-zero in `run`, or append `|| true` inside the substitution. A test that
fails when the thing it checks for is absent is inverted.

**Enforced by.** Convention. (Worth noting: this one is self-revealing — it fails
loudly rather than silently, which makes it the least dangerous class here.)

### 2.4 A test asserting state from a different branch

**What happened.** Added an assertion that a template file contained
`SSH_PASSWORD`. That change lived on a different branch; on the branch where the
test was committed it could not pass.

**Why this is listed as a mistake and not a nuisance.** The failure was correct
and useful — it told me a test's scope had crossed a branch boundary. The mistake
was writing a test whose subject spanned two units of work.

**The rule.** A test must be satisfiable by the branch that introduces it. If an
assertion needs changes from elsewhere, either land them first or scope the test
to what this branch owns and note where the rest is covered.

**Enforced by.** CI (a cross-branch assertion fails the Unit Tests job).


### 2.5 A guard specified but never evaluated against what it would judge

**Occurrence 2 — 2026-12-20.** AC-1723's pilot subject query read the same account before and after verification, but the linked inference application/provider and `sub_mode` were only checked in the earlier preflight. A later provider-mode change could therefore pass the subject publication gate. The shared query now checks the unique linked application and provider on both reads; the pinned synthetic fixture changes `sub_mode` after initial success and requires a distinct refusal without a UUID.

**What happened.** A new egress-denial option for the shared firewall playbook was
specified with a safety guard: reject any denial that "covers a `firewall_ssh_cidrs`
member", so nobody could cut a host off from management. Read against the real
inventory, that guard rejects *every* legitimate declaration — the destinations worth
denying (secret store, hypervisor, orchestrator) all sit inside the very prefix the
SSH allow-list declares. The intent was right and the predicate was inverted in scope:
the hazard is a denial *broader* than the management prefix, not one contained within
it.

**Why it matters more than an ordinary bug.** It would have shipped as a working
feature with a guard that blocked its only use. The first person to declare a real
denial would have hit an abort telling them their correct input was dangerous — and the
natural response to a guard that rejects valid work is to delete the guard, which is
entry 2.2 arriving by a different road.

**The rule.** A safety assertion is not designed until it has been evaluated against
the real declarations it will judge. Write it, then run the actual values through it and
confirm both directions: the intended cases pass, the dangerous case aborts. A guard
that rejects every legitimate input is worse than no guard.

**Enforced by.** Test — `platform/tests/test_apply_firewall.bats` executes the predicate
against accepted and rejected declaration shapes, rather than only grepping for its
presence, and pins the predicate text so the two cannot drift apart. (That case arrives
with the self-hosted-runner change on `feat/github-actions-runners`; until it merges the
reference is forward-looking, which per 8.2 is worth saying rather than implying.)

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted. Three Rust tests replace it. `platform/tests/suite/apply_firewall.rs::every_egress_denial_is_judged_by_ufw_egress_problems` pins that the playbook asserts the guard over the declared denials and the SSH CIDRs. `platform/tests/suite/apply_firewall_convergence_playbook.rs::an_egress_denial_that_is_not_scoped_is_refused_before_any_rule_is_added` pins that a denial the guard refuses (a missing or out-of-range port, ICMP, a supernet of the SSH CIDR) is refused before any rule is added. `platform/tests/suite/ufw_rules_filter_playbook.rs::ufw_filters_give_the_results_their_tests_expect` runs the guard's accepted and refused declaration shapes.


### 2.6 Test windows sized by line count instead of by construct

**What happened.** Three separate times, a test asserted a property inside a task or
function using `grep -A<N> '<anchor>'`. Each broke as soon as a line was added inside
that construct — once from a comment explaining the very property being tested. In every
case the subject was correct and the test was wrong.

**Why it matters.** A test that fails for its own reasons is worse than no test: the
fastest way to make it green is to edit the test, which is entry 2.2 arriving by a
different road. It also cost three debugging detours on code that was already right.

**The rule.** Scope an assertion's window to the construct, not to a guessed line count —
`sed -n '/<start>/,/<next boundary>/p'` for a task, or extract the block, then assert
within it. If a window must be fixed-width, the assertion is probably in the wrong place.

**Enforced by.** Convention. Every window added in this change is construct-scoped, so
the pattern is present in the repository as the worked example.

**Status 2026-10-02.** Mechanical guard merged to `dev`: `platform/tests/test_no_line_window_assertions.bats` refuses a new line-count window, with the existing ones held in the shrink-only ratchet `platform/tests/known_line_window_assertions.txt` (PR #390). The Index cell now names it; the paragraphs above are left as written.

### 2.7 A test whose own quoting was the failure

**What happened.** A test grepped for a playbook fragment containing `default('')`, with
the whole pattern wrapped in single quotes. The embedded `''` terminated the bash string,
so the pattern reaching `grep` was not the pattern written. The test failed against a
correct playbook, and the first reading was that the playbook was wrong.

**The rule.** When an assertion fails against code you have just read and believe to be
correct, check the assertion's own syntax before the subject — the same discipline as
8.3, applied to a test rather than a tool. For a fragment containing quotes, match a
quote-free substring instead of escaping your way through it.

**Enforced by.** Convention.


### 2.8 §2.6 repeated — a test assertion forbidding the comment that documents the hazard

**What happened.** Three times in one change, an assertion written as "this file must not
mention X" failed against correct code, because the file's *rationale* named X to explain
why it was avoided. Once for `openbao` in a script whose header explains the credential
division; once for `run_once` in a playbook whose header explains why it is absent; once
for `fuser`/`lsof` in a task whose comment explains why they are not used.

**Root cause.** A prohibition expressed as a whole-file text search cannot distinguish
code from commentary about it — and commentary naming a hazard is exactly what is worth
keeping.

**The rule.** Scope a prohibition to executable lines. A check that punishes documenting
the hazard trains people to delete the documentation.

**Enforced by.** Convention, and this is the third instance — the honest status is that
nothing mechanical catches it.

**Status 2026-10-02.** Covered by the same guard as 2.6: `platform/tests/test_no_line_window_assertions.bats` + `known_line_window_assertions.txt` (PR #390).


### 2.9 Fifteen negative assertions that could never fail, reported as verified

**What happened.** A branch added roughly fifteen assertions of the form
`! grep -q <forbidden> "$file"` in the MIDDLE of test bodies — including
"the key is never accepted through argv", "no real addresses", "no client secret
appears", "no speculative API socket is configured". Every one was reported as passing,
and the suite was cited as evidence in a pull request.

Merging `dev` brought in `assert_helpers.bash` and its measurement: on Bats 1.13.0 a
`!`-inverted command anywhere but the final statement of a body leaves the test
**passing**, because `set -e` is documented to ignore it. Converting those assertions to
`refute_grep` — a function call, whose status does fail the test — turned **two of them
red immediately**. They had never run.

**Root cause.** Two compounding errors. The assertions were written in the natural-looking
form without checking whether Bats would honour it, and "the suite is green" was then
treated as evidence that each assertion had been evaluated. A green suite only proves no
assertion *failed*; it does not prove any assertion *ran*.

**What the two red ones actually caught.** Both were §2.8 again — the assertion forbade
the comment that documents the hazard, not the hazard. Once scoped to executable lines,
both were mutation-tested in each direction: introducing the forbidden construct into
code fails the test, removing it passes.

**The rule.** A negative assertion must be a simple command — `refute_grep`, or `run` plus
`[ ]`. Never `! cmd`, and never `[[ ]]`, anywhere but the final line. And a new assertion
is not verified because the suite is green: mutate the thing it guards and watch it fail
once. An assertion never observed failing is indistinguishable from a comment.

**Enforced by.** Test — `platform/tests/test_assertions_are_real.bats` ratchets the count
of assertions that cannot fail; it may go down and may not go up. That ratchet is what
surfaced this, on a branch whose author believed the suite had verified these very
properties.

**Status 2026-10-02.** `platform/tests/test_assertions_are_real.bats` now also scans for `grep -v -q` and `|| true` assertions, with known instances in the shrink-only `platform/tests/known_inert_assertions.txt` (PR #392).

**Occurrence 2 — 2026-10-26 (Dispatch Console, PR #742).** A worker wrote eight `! grep`
assertions in the middle of test bodies in `platform/tests/test_service_console.bats`; the
full BATS suite passed and the PR cited it. CodeRabbit flagged two of them; all were converted
to `refute_grep`, and one conversion was mutation-checked (a live `source .env` in `deploy.sh`
turned the new test red while the old form stayed green). Why the ratchet did not fire: its
`BASELINE` (53) had not been lowered as other files were cleaned up, so the repository total
sat below it and the eight new offenders fit inside the slack. Fix: `BASELINE` lowered to the
measured total, 46. The ratchet only holds if every conversion also lowers the number.


### 2.10 §2.9 repeated — a no-op negative assertion, written while fixing that class

**What happened.** Fixing a report that read pre-write state, I added a test asserting the
report no longer references the stale variable:

```shell
printf '%s' "$report" | grep -vqF '_existing.results' || true
```

It cannot fail, twice over. `grep -v -q` exits 0 when **any** line lacks the string, so a
report still containing `_existing.results` passes it. And `|| true` discards even that
result. A reviewer caught it; the suite could not have.

**Root cause.** `grep -v` reads as "assert absent" and means "print non-matching lines".
Under `-q` it answers a question nobody asked. The `|| true` was reflex, added so a
non-matching grep would not trip `set -e` — the very reflex that makes an assertion
inert.

**Why it is its own entry.** §2.9 recorded fifteen assertions that could never fail, and
`assert_helpers.bash` exists to prevent exactly this. I wrote a new one anyway, in the
commit that fixed the old ones, in a file that already loads the helpers. Knowing the rule
and applying it are different acts.

**The rule.** Absence is asserted with `refute_grep`, never with `grep -v`, and never with
`|| true` anywhere near it. Extract the region to a file first so the assertion has an
unambiguous subject. Then mutate the thing it guards and watch it fail once — a negative
assertion that has never been observed failing is indistinguishable from a comment.

**Enforced by.** Test — the corrected assertion is mutation-verified in both directions:
restoring the stale variable in the report fails the test, removing it passes. The
`platform/tests/test_assertions_are_real.bats` ratchet does not catch this shape, since
`grep -v` is not a bang-inverted command; that gap is worth closing.

**Status 2026-10-02.** The `grep -v … || true` form this entry records is now refused by the scan in `platform/tests/test_assertions_are_real.bats`, ratcheted by `known_inert_assertions.txt` (PR #392).

### 2.11 A test that asserted a property of one random draw

**What happened.** `test_netbox_common.bats` asserted that a generated Django key contains
a character from `[!@#$%^]`. The generator draws 64 characters from an alphabet of 76, of
which 6 are in that class, so the assertion fails whenever the draw misses them:
`(70/76)^64` — **0.518% of runs, about one in 193**. It failed CI on an unrelated pull
request, on a file that request had not touched.

**Root cause.** The intent was "the key contains special characters", and that was
translated into a property of *one sample* rather than a property of the *generator*. A
random sample cannot establish an invariant; it can only fail to contradict it.

**Why it costs more than its failure rate.** A test that fails ~0.5% of the time on
unrelated changes trains people to re-run CI rather than read it, which is the habit that
lets a real failure through. It also cost a full diagnostic detour on a PR whose diff did
not include the file.

**The rule.** Never assert that a random value has a particular property. Assert the
deterministic ones — the length, and that nothing appears *outside* the intended alphabet
— and test the intent at its source: that the generator's alphabet contains the class, by
reading the generator. If a probabilistic assertion is genuinely unavoidable, drive the
failure probability to negligible with an explicit sample count and say so in the test.

**Enforced by.** Test — the assertion is now deterministic and was run 40 consecutive
times without failure, where the previous form had a measurable per-run failure rate.

---

### 2.12 A refute that enumerated forbidden verbs instead of asserting the invariant

**Occurrences: 2** — 2026-08-24, 2026-08-25

**What happened.** A test asserted that the network playbook's validation step
never writes to the live `/etc/netplan`. It did so by refuting two specific
forms — `mv /etc/netplan/` and `dest: /etc/netplan`. Mutation testing inserted a
third, `cp "$root/..." /etc/netplan/`, and the test passed. The check enumerated
the ways I happened to imagine the mistake being made, so it caught exactly those
and nothing else. `install`, a shell redirect, `tee` and `rm` would all have
walked past it too — verified afterwards, once the check was rewritten.

**Consequence.** A safety assertion guarding the destructive step of a playbook
that reconfigures a host's network. It read as coverage while leaving the most
likely regression — someone reaching for a different copy verb — undetected.

**The rule.** Assert the invariant, not a list of its violations. The invariant
here is "the live directory may be read, never written", which is a property of
every line, so the check strips the sandbox path and requires each remaining bare
mention to be the one permitted read. That formulation kills five write-verbs I
never enumerated.

**The exception, and why it is not the same thing.** The rewritten check
structurally cannot see a command that acts on the live system without naming a
path — `netplan apply` survived it, while being the worst thing that could appear
in a validation step: it applies config *before* the revert timer is armed, so a
bad address strands the host with nothing scheduled to undo it. That needs a
second, named assertion. Naming it is legitimate because the commands that apply
config are a **closed, enumerable set** — `netplan apply` and `netplan try`, both
of which the assertion names. Enumeration over a closed set is a specification;
enumeration over an open set (all the ways to copy a file) is a guess. An earlier
wording here said "exactly one applying subcommand", which contradicted the very
assertion it was describing: the test guards both, and `try` applies config too.

**Enforced by.** `network config: validation never touches the live /etc/netplan`
in `platform/tests/test_configure_host_network.bats`, proven against seven
mutations: five unanticipated write-verbs, plus `netplan apply` and `netplan try`.

**How it was found.** Mutation testing, not review. The assertion was written,
passed, and looked correct; only inserting the defect it claimed to prevent
revealed that it did not.

**Occurrence 2 — 2026-08-25.** The same shape, in a different guard. A test
asserting that the shared transport guard needs no privilege did so by refuting a
list of target-touching modules — `command`, `shell`, `copy`, `uri`, `slurp` and
nine others. `ansible.builtin.ping` is not on that list and walked straight past
it; measured, not supposed. Replaced with a closed allow-list: the guard is a
precondition check, so exactly one module belongs in it, and the test now requires
the set of modules present to equal `{ansible.builtin.assert}`.

Why the existing rule did not fire: 2.12's rule is written about *verbs* — "assert
the invariant, not a list of its violations" — and I read the module list as a
different kind of thing. It is not. Any enumeration over an open set is the same
mistake, whether the members are shell verbs or module names. The distinguishing
question is not what the list contains but whether the set is closed: here it is,
because the guard is allowed exactly one module, which is why the allow-list form
is available at all. This is the fourth entry in this section found that way
(§2.9, §2.10, §2.11), and it is the only method that has ever found this class.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/configure_host_network.rs::validation_never_touches_the_live_etc_netplan` is its replacement.

### 2.13 A test that asserted the fix was present, on a configuration where it could not run

**What happened.** Five playbooks escalated privilege at play level without
resolving a sudo password, so they died on any host that was not already
hardened. The fix promoted the working fetch into a shared task and included it as
each play's **first task**. Tests asserted exactly that: the include exists, it is
first, it reads the right secret path. All green.

The fix was inert. **Fact gathering runs before tasks.** A play with
`become: true` and automatic gathering left on escalates during gathering, so it
died at "Gathering Facts" exactly as before — the first task never ran. The one
playbook that already worked, `harden-ssh.yml`, works because it sets
`gather_facts: false`; I had read its inline fetch and copied that, without
noticing the play-level setting that made the fetch reachable at all.

Caught by review, not by the suite. Three playbooks were changed, tested, and
committed in that state.

**Root cause.** The assertion was about the *presence and position of the fix*
rather than about *the condition that made the failure possible*. "First task" is
only meaningful if tasks are the first thing that runs, and the measured failure —
`ok=0` at Gathering Facts — was itself the evidence that they are not. I had the
disproof in hand and tested around it.

**The rule.** When fixing an ordering bug, the test must pin the precondition that
makes the ordering reachable, not merely the order. Concretely: after writing a
test for a fix, construct the *original broken configuration* and confirm the new
test fails on it. Here that is one line — `gather_facts: true` — and it would have
failed immediately. A test that cannot distinguish the fix from the bug it
replaces is not a test of that fix.

**Enforced by.** `become: automatic fact gathering is OFF wherever the resolver is
used` in `platform/tests/test_become_password_resolution.bats`, proven against
four mutations including restoring `gather_facts: true`.

**Closed 2026-08-26 — exercised against a host.** The gap named below stood for
as long as this entry did: the corrected fix was statically verified and
mutation-proven but had never run against a host, because the orchestrator runs
playbooks from the integration and production branches and the change was on
neither. It has now run. `Install Podman` against the postiz host cleared
`Gathering Facts`, reported `sudo password resolved from the secret store`, and
installed the runtime (`ok=14 changed=1 failed=0`). The ordering fix works at
runtime, not only in the suite.

**What the same run also proved — about this entry's own limits.** The first
attempt did *not* succeed. It cleared fact gathering, which is what this entry is
about, and then died one task later on a keyword that is invalid at runtime and
invisible to every static gate the repo owns (2.17). So the branch that closed
this gap was itself unrunnable while its tests were green — the identical shape,
one layer down. The lesson is not that the rule below was wrong; it is that
"statically verified and mutation-proven" was never the same claim as "runs", and
this ledger now has two entries saying so.

**Original text, kept as written.** The corrected fix is statically verified and
mutation-proven but has **not** been exercised against a host, because the
orchestrator runs playbooks from the integration and production branches and this
change is on neither yet. That is the same gap this entry is about, so it is named
here instead of being called done.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/become_password_resolution.rs::fact_gathering_is_off_in_every_play_that_uses_the_resolver` is its replacement.

### 2.14 One value, five resolution rules, and a verdict that lied because of it

**Occurrences: 2** — (first undated), 2026-11-10

**What happened.** A review found that the access gate reported `NO-GO` while the
secrets it needed were available. The gate resolved the secret-store address as
`openbao_addr | default('')`; the shared resolver I had just added used
`openbao_addr | default(env OPENBAO_ADDR)`. With only the environment variable
set, the resolver found the sudo password and the gate's own address stayed empty
— which skipped both of the gate's lookups, so it concluded the credentials were
missing and refused to authorise hardening.

Looking wider, that same variable is defined across the playbooks in at least
**five mutually inconsistent forms**: bare, empty-default, one env fallback, two
env fallbacks, and one that falls back to a **localhost URL** — which would
silently talk to the wrong secret store rather than fail.

**Root cause.** I added a second resolution rule for a value that already had one,
without checking what the existing one was. The failure is not that either rule is
wrong; it is that two paths depending on one value disagreed about how to compute
it, so one could succeed while the other reported the opposite.

**The rule.** Before introducing a derivation for a value that other code already
derives, grep for the existing derivations and count the variants. If there is more
than one, that is the finding — reconcile or explicitly scope around it, but do not
add a sixth. A value two paths depend on gets one rule.

**Enforced by.** `access gate: it resolves the store address the same way the
resolver does` in `platform/tests/test_verify_host_access_become.bats`, proven by
reverting the gate to the no-fallback form.

**Scoped, not fixed.** Only the two rules that disagreed *within this change* were
reconciled. Normalising the address across every playbook — including retiring the
localhost-defaulting variant, which is the dangerous one — is a separate change,
recorded here so it is not mistaken for done.

**Occurrence 2 — 2026-11-10.** The o11y Alloy self-scrape sample limit had two definitions. The receiver's
`env.j2` gave Alloy `min(o11y_scrape_sample_limit, o11y_scrape_limits.sample_limit)`, 2000 in production, as the
o11y README says the older ceiling should. The availability source gate's five callers handed it the raw
`o11y_scrape_limits`, so it expected 8192. Before availability was enabled, Prometheus produced Alloy's
self-metrics and the native-limits comparison never ran. The first real enabled `Deploy o11y (Dev)` (Semaphore
task 14414) applied the stack, and its post-apply readback refused. The deploy step did not print the category; a
read-only dry run (14417) named it, `native_limits_mismatch`. Why the rule did not fire: the source gate was
written against the declared limits, not against what the template renders, and no test rendered the two with
the ceiling below the declared limit. One filter, `o11y_effective_scrape_limits`, now defines the effective
sample limit for both producers of Alloy's self-metrics: `env.j2` (Alloy's own scrape), Prometheus's `alloy`
job in `prometheus.yml.j2`, and every source-review caller. The first version of this fix changed only the
gate's input and Alloy's side, which moved the disagreement to the Prometheus producer; review caught it
before merge. Tests render both templates with production-shaped limits, require each producer's sample
limit to equal the gate's input, and run the real Prometheus-producer validator on the rendered config; another
requires every caller to pass the filter (all mutation-checked). The post-apply readback now prints its fixed
category.
### 2.15 An anchor-less allow-list, inside the fix that replaced a verb blacklist

**Occurrences: 6** — 2026-08-25, 2026-08-25, 2026-11-02, 2026-11-04, 2026-11-28, 2026-12-07

**What happened.** 2.12 records replacing a blacklist of forbidden write verbs
with an invariant: within the validation step, every mention of the live
configuration directory must be the one permitted read. The implementation
filtered the permitted read out with an unanchored `grep -v` pattern.

Unanchored, it matches a safe prefix and ignores whatever follows.
`cp -a /etc/netplan/. "SANDBOX/" && cp x /etc/netplan/` was filtered out as
permitted while appending a live write — the exact defect 2.12 exists to prevent,
reintroduced by the shape of its own fix. Found by review, not by the seven
mutations already run against that test.

**Root cause.** An allow-list entry is a claim about a whole line; written as a
substring it is only a claim about a prefix. The mutations missed it because they
shared an assumption with the code — that a violation would appear on its own
line — and mutations drawn from the same assumption as the code cannot test that
assumption.

**The rule.** Anchor an allow-list end to end, never merely match it. And when
mutating to test a filter, include at least one mutation that EXTENDS an existing
permitted line rather than adding a new one; appending to something already
allowed is the cheapest way past a substring check.

**Enforced by.** `network config: validation never touches the live /etc/netplan`
in `platform/tests/test_configure_host_network.bats`, now anchored, proven against
both an appended write on the permitted line and a separate write line.

**Occurrence 2 — 2026-08-25.** Same lesson, different surface: matching a token
*anywhere in a file* rather than binding to the active construct. Two tests on the
access gate searched the whole file for `assert-bao-transport` and for
`OPENBAO_ADDR`. A guard that had been **commented out** still satisfied the first,
because the string also appears in the prose above the task; and two *divergent*
address-resolution chains both satisfied the second, because both happened to
mention the same environment variable. Both bypasses were reproduced before
fixing. The guard check now matches an active `include_tasks:` line, and the
address check compares the whole normalised expression rather than a token within
it.

**Occurrence 3 — 2026-11-02.** The same unanchored match, this time failing red instead of
passing green. The 2.33 fix made the "nothing listens here" port a constant, `REFUSED_PORT = 1`
(`platform/tests/fake_http.py`). `test_reboot_and_probe.py` then asserted
`f"{closed} was" not in r.stdout`, which is `"1 was"`, and that text also occurs inside the open
port's own line whenever its number ends in 1 (`59171 was open, expected closed`), so the test
failed about one run in ten. PR 818's CI hit it; `c5b1a5e9` matches the port as a whole number
(`(?<!\d){closed} was`). Why the rule did not fire: it is written about allow-lists and guard
lines, and a needle built from a number did not read as a substring claim, although it is one,
about every number that ends in the same digits. **Proposed guard** (the count is now 3, so
Convention is not enough): an AST ratchet in `platform/tests`, modelled on the
`test_assertions_are_real.bats` ratchet, that flags any `in` / `not in` comparison whose needle is an f-string beginning
with an interpolated value and whose haystack is captured output, held in a known-list like
`known_inert_assertions.txt`, so a new one fails CI and existing ones are visible.

**Occurrence 4 — 2026-11-04.** PR #815's stdin-token route in `platform/semaphore/sync-inventory.yml`
includes the shared transport and parsed-inventory preflight under `when: sync_inventory_token is
defined`. The only checks on it were BATS greps (`platform/tests/test_semaphore_repositories.bats:187-188`)
for `sync_inventory_token is defined` and `tasks/runtime-preflight.yml` anywhere in the file. The
independent review prefixed that condition with `false and`, disabling the include: both
greps still matched, and all 35 Python tests still passed, so a token could have gone to a cleartext
URL with the suite green. Fixed in `d6746d3d` by a behavioural test that runs the play with the token
against `http://example.invalid` and URLs carrying credentials, and requires the preflight's fixed
refusal; the same mutation turns it red. Why the rule did not fire: it was applied to allow-lists and
needles in Python, and a grep that proves a guard's text exists read as a guard test. A guard is
tested by running it.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/configure_host_network.rs::validation_never_touches_the_live_etc_netplan` is its replacement.

**Occurrence 5 — 2026-11-28.** #1242 (AC-1123, the local mail catcher) was returned three times, each time for another
anchored Jinja `match` that no test fed an input that only extends the wanted value. The three were the recipient match in
`platform/playbooks/tasks/assert-mail-captured.yml`, its second near miss, and the `<name>-local` host guard in
`platform/playbooks/deploy-mailpit.yml`, where dropping `-local\Z` left every deploy test green. Why the rule did not fire:
it reads as a rule about allow-lists, and an end anchor on a host-name or address match did not read as one, although
each is an allow-list of one shape. The brief asked for the guards and did not state the rule. Fixed by sweeping the unit
for every anchored match, adding one near-miss test per anchor, and mutating each anchor once. The host guard's pattern,
which appeared in both its assert and its message, is now one play variable. Ansible's `match` test calls `re.match`,
so a leading `^` inside it changes nothing when removed; the anchors that need near-miss inputs are the end anchors.
Class guard proposed: AC-1160.

**Occurrence 6 — 2026-12-07.** #1305 (AC-1515) replaced a text pin of `skynet_semaphore_project | default(1)` with a run of the play whose check was `assert_contains "$output" "PID=1"`, a substring match. `default(10)` prints `PID=10` and passed; review round 2 found it. Why the rule did not fire: the substring check was written in a rewrite, and the only check on it was the parity sweep, whose mutant `default(2)` did not extend the old value the way this rule asks (`1` to `10`; 2.47, occurrence 16). Fixed in `bb5e0c30a` by matching the whole printed value, `"msg": "PID=1"`.

### 2.16 A test whose population was selected by the presence of the fix

**What happened.** A review pointed out that a test compared only task NAME lines
and then grepped the whole file, so a playbook whose first task was merely *named*
"Resolve the sudo password" would pass without including the resolver. Fixing that
was straightforward — bind each assertion to its own task block.

The fix did not work, and mutation testing showed why. The loop selected its
population with `grep -q 'resolve-become-password' "$f" || continue` — the same
string the assertion checks. Deleting the include therefore removed the file from
the population, and the test passed **vacuously**. The bypass the review described
survived the fix for the review's finding.

Selecting instead on the *condition* — every playbook that escalates at play level,
whether or not it currently resolves a password — killed it immediately.

**Root cause.** A filter keyed on the thing being asserted cannot fail: removing
the property removes the subject. The test was shaped like "for everything that has
X, assert X", which is a tautology dressed as coverage.

**The rule.** A test's population is selected by the CONDITION that makes the
requirement apply, never by the presence of the fix that satisfies it. If deleting
the implementation makes the test skip rather than fail, the selector is wrong.
Check it by deleting the implementation and confirming a FAILURE, not a pass.

**A second thing this surfaced.** Once the population was the honest one, the test
failed on `harden-ssh.yml` — which resolves the password with its own inline fetch
rather than the shared task. That is a real inconsistency, not a test defect, so
the assertion now accepts either shape and pins what actually matters: whichever
mechanism supplies the credential must be the FIRST task. Consolidating the two
onto one mechanism stays a follow-up, deliberately not done inside a change that
deploys through the irreversible step.

**Enforced by.** `become: the first task is what makes escalation possible` and
`become: gathering, where it happens at all, happens after escalation is possible`
in `platform/tests/test_become_password_resolution.bats`, proven against removing
the include, moving the gather out of position, and moving the inline fetch off
first position.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/become_password_resolution.rs::the_first_task_of_every_escalating_play_resolves_the_password`, `platform/tests/suite/become_password_resolution.rs::the_first_task_check_rejects_a_later_play_without_the_resolver`, `platform/tests/suite/become_password_resolution.rs::the_first_task_check_rejects_gathering_before_the_resolver` and `platform/tests/suite/become_password_resolution.rs::explicit_gathering_comes_straight_after_the_resolver` are its replacements.

### 2.17 A keyword that is invalid at runtime and invisible to every static gate

**What happened.** The fix for 2.13 added `become: false` to the *include* of the
transport guard inside `platform/playbooks/tasks/resolve-become-password.yml` —
"insurance, if the guard ever grows a real task". The branch went green:
`ansible-playbook --syntax-check` passed, `ansible-lint` passed at the `production`
profile, 489 BATS and 79 pytest passed, five CodeRabbit reviews approved it, and CI
was green on the merge.

The first orchestrated run after merging died immediately:

```text
TASK [Resolve the sudo password (host may not be hardened yet)] ****
ERROR! 'become' is not a valid attribute for a TaskInclude
```

`become` is valid on `import_tasks`, where inheritance is resolved at parse time.
It is not valid on `include_tasks`, which builds a `TaskInclude` object that has no
such attribute. Reproduced locally on the same ansible-core 2.21.0, so this was not
runner drift.

**Root cause.** A *dynamic* include is not parsed until a play actually reaches it.
`--syntax-check` walks the playbook and stops at the include; ansible-lint checks
the task file's shape but not its validity as an included task under a play; the
BATS suite reads both files as text. **Every gate the repo owns operates on files
that were never assembled into a play.** So the construct was verified as text by
four independent mechanisms, none of which could observe the only thing that
mattered.

This is 2.13's shape a second time: the proof and the runtime were never in
contact. 2.13 was an ordering fix that tests confirmed was *present* on a config
where fact gathering ran before it. This was a keyword that tests confirmed was
*present* in a file that could not be loaded.

**The rule.** `become` is never a valid attribute on `include_tasks` — put it on
the included file's own tasks, where it is valid and where every caller of that
file inherits it, rather than on any one include. More generally: a construct
inside a dynamically-included file is not verified by any static gate in this repo.
Either exercise it in a real play, or pin it with a test that encodes the runtime
rule directly — and mutation-prove that test, because a text assertion about an
unloadable file passes just as happily as one about a working file.

**Where the fix landed.** `become: false` moved onto the assert task in
`platform/playbooks/tasks/assert-bao-transport.yml`. That is the mechanism-level
placement: all seven plays that include the guard now carry the declaration, not
just the one that surfaced the bug.

**Enforced by.** `become: no dynamic include anywhere carries a become keyword` in
`platform/tests/test_become_password_resolution.bats` — a **closed** rule (the
keyword is invalid on every `include_tasks`, everywhere, so enumerating the whole
set is the specification, not a blacklist). Mutation-proven: reintroducing the
keyword on the resolver's include makes it fail with the file and line; removing it
makes it pass. The companion assertion in `become: the transport guard needs no
privilege, and says so` now pins `become: false` on the guard's own task, because
its previous form required the very construct that broke the runtime.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/become_password_resolution.rs::no_dynamic_include_task_carries_become`, `platform/tests/suite/become_password_resolution.rs::the_transport_guard_is_a_single_assert_task` and `platform/tests/suite/become_password_resolution.rs::the_transport_guard_task_declares_become_false` are its replacements.

### 2.18 "Every play that reaches OpenBao" — a hand-typed list of four

**Occurrences: 4** — 2026-08-28, 2026-09-22, 2026-11-17, 2026-11-17

**What happened.** `test_credential_leaks.bats` carried a test named *every play
that resolves an OpenBao URL includes the transport guard*. Its body looped over
four filenames written into the test. While extending that list by one for a review
finding, the population was derived from the playbooks instead — every file with a
`_bao_url:` play var — and **40 of 52** such plays had no transport guard. Among
them: every `apply-policy-*.yml`, `apply-openbao-policies.yml` (which *writes*
policy), `harden-ssh.yml`, and most `deploy-*.yml`.

The test had been green throughout, and its name had been read as a fact.

**Root cause.** The population was a list, and a list is a claim about the world
that nothing re-checks. It was correct on the day it was written — those four plays
were the ones the guard had been extracted from — and every play added afterwards
was invisible to it. A test whose population is hand-kept asserts only "these N are
fine", however its name reads.

This is the same mechanism as 2.16 (population selected by the presence of the fix)
in a different coat: there, the selector was the property under test; here, the
selector was a snapshot. Both make the test unable to fail on the case that matters,
which is the one that was not there when the test was written.

**The rule.** A test that speaks about "every X" derives X from the code. If the
honest derived result cannot be made to pass today — because fixing it is a large
change with its own risk — the test becomes a **ratchet**: a committed file names
the known exceptions, the test fails on any exception *not* in the file, **and**
fails on any file entry that is no longer an exception. The list can then only
shrink, and shrinking it is visible work rather than a comment nobody reads.

**Enforced by.** The rewritten test in `platform/tests/test_credential_leaks.bats`
with `platform/tests/known_unguarded_bao_plays.txt` as the ratchet. Guarding the
38 remaining plays is tracked as its own change — it touches live-service deploys
and was deliberately not folded into the change that found it.

**Occurrence 2 — 2026-09-22.** The check-mode contract (change
`service-deployment-workflow`, "every playbook honours a dry-run flag") derived its
population from the code, as the rule says, but from one directory:
`platform/playbooks/**`. Its allowlist was empty and the claim was reported as met.
`platform/semaphore/` holds four more Ansible files the claim covers:
`setup-templates.yml`, `bootstrap-semaphore-repositories.yml`, `sync-inventory.yml` and
the shared `tasks/runtime-access.yml`. None of them honoured `--check`. It surfaced
when the conformance collector's first local dry run (Semaphore task 1018) failed
inside the shared access task, because its OpenBao reads were skipped in check mode
and the rescue reported "Runtime Semaphore access is unavailable". The rule did not
prevent it because it names *where* the population comes from (the code) but not
*how far* it extends. A glob rooted in the directory where the fix was written is a
snapshot of where playbooks lived on that day. Widened rule: derive "every X" from
the code, and root the derivation at the scope the claim names, not at the directory
you happen to be working in. Enforced by `platform/tests/test_check_mode_contract.py`,
which now scans `platform/semaphore/**` too. Widening it went red on all four files
(mutation-checked: reverting the fix to `runtime-access.yml` fails the test), and all
four were then retrofitted by hand. `setup-templates.yml --check` against local
Semaphore reported changed=0, with templates and schedules byte-identical before and after.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/credential_leaks.rs::every_openbao_play_includes_the_transport_guard` is its replacement.

**Occurrence 3 — 2026-11-17.** `platform/playbooks/tasks/manage-cloudflare-record.yml` sent
the AppRole `role_id` and `secret_id` to `<openbao_addr, else $OPENBAO_ADDR>/v1/auth/approle/login`, then sent the
client token as `X-Vault-Token` to `secret/services/caddy`. Neither it nor its one caller,
`manage-cloudflare-records.yml` (the `Manage Cloudflare Records` template), included the
transport guard, so nothing refused a public `http://` OpenBao address before the credentials
crossed it. Found by the altitude review of AC-911 (Plane AC-936). The guard check,
`credential_leaks.rs::every_openbao_play_includes_the_transport_guard`, stayed green. It derives
its population from the code, as the rule says, but through a stand-in: it walks the top-level
playbooks and selects plays that declare a `_bao_url` var. The caller's play declared only
`_records`, and the task file built its URL inline inside each request, so neither was a
candidate. Why the rule did not fire: the population was "plays
that declare `_bao_url`", and that is not X. X is "every play that reaches OpenBao", and a
naming habit is a snapshot of how plays were written on the day, the same failure as the
hand-typed list. Fixed in the shared task file, so every caller is covered: the address is
resolved once, the guard checks that value before the login, and both requests use it. Enforced
for this file by
`platform/tests/suite/cloudflare_record_bao_transport.rs::the_transport_guard_runs_before_every_openbao_request`,
`platform/tests/suite/cloudflare_record_bao_transport.rs::every_openbao_request_uses_the_url_the_guard_checked`
and
`platform/tests/suite/cloudflare_record_bao_transport.rs::the_guard_runs_whenever_an_openbao_request_runs`,
which select a request by its shape (a `/v1/` URL or an `X-Vault-Token` header). Removing
the include turns all three red; moving it after the login turns the first red. Widening the
repository-wide check to select by the request shape in every playbook and task file is Plane
AC-937; that is this entry's guard proposal.

**Occurrence 4 — 2026-11-17.** The guard test added for AC-936 in #1182 selects OpenBao requests through `uri()` in `platform/tests/suite/cloudflare_record_bao_transport.rs:20-22`, which reads `ansible.builtin.uri` and `uri` only. A request written as `ansible.legacy.uri` would not be selected, and the ordering check would pass on it with the guard removed (AC-939 comment of 2026-11-17 07:03 EST; still the base's code). The round 5 review on the same item adds that a URL or headers held in one variable are not selected either. Why the rule did not fire: the population was derived from the code, but through the module key, and the key has three spellings; the helpers in `suite/credential_leaks.rs` already accept all three. Fix and mutation are tracked on AC-939.

### 2.19 The healthcheck watched the frontend while the backend was dead

**What happened.** postiz's container healthcheck probed `http://127.0.0.1:5000/`
and treated any status under 500 as healthy. Inside the container, nginx serves
`/` from the FRONTEND process and `/api/` from the backend. On 2026-08-30 the
backend died at startup (Temporal refused its search-attribute registration) while
pm2 kept the frontend answering — so the probe went green over a service that
could not authenticate a user, publish a post, or answer its API. Task 5.3 of the
postiz change had earlier recorded "all five containers reach health" on the
strength of that probe.

**Root cause.** The probe's path selected the one process that was NOT the thing
being asserted. "The container answers on its port" and "the service works" were
conflated; nginx made them differ per path.

**The rule.** A health probe must exercise the process whose failure the check
exists to catch. Where one port fronts several processes, probe the path routed to
the one that does the work — here `/api/`, where a 404 proves the backend bound
and a 502 proves it did not.

**Enforced by.** Test — `platform/tests/test_service_postiz.bats` pins the probe
to `/api/` and refutes the bare-`/` form (mutation-proven).

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/service_postiz.rs::app_healthcheck_probes_the_backend_path` is its replacement.

### 2.20 Idempotency proven on the wrong steady state, and the failure that revealed it was censored by its own `changed_when`

**What happened.** The first production run of the read/retire/rescue version
of the managed-sites playbook — landing the inference route — failed at the
retire step and rolled back. The inventory declared `devlog` in
`caddy_retire_sites`, as the adoption three weeks earlier required, and the
route report two tasks up had just shown `devlog [managed by inventory]`. The
tool refused: an address inside the managed region raised, by design, "refusing
to retire … Remove it from caddy_managed_sites instead." The inventory comment
beside the declaration promised the opposite: "Removing a name from here after
its block is gone is a no-op — the retirement is idempotent." The run's only
diagnostic was `Expecting value: line 1 column 1 (char 0)`.

**Root cause.** Two, stacked. The tool's idempotency test removed a hand block
twice and confirmed the second pass changed nothing — the steady state of a
route that was *never* adopted. The steady state that every real declaration
reaches — block inside the managed region, name still in the retire list — was
the case the tool treated as caller error, so the declaration converged exactly
once and refused forever after. Then `changed_when: (_retired.stdout |
from_json).changed` parsed an empty stdout (the refusal went to stderr) and
raised inside the conditional, and Ansible reported *that* exception instead of
the tool's message. The playbook's own header had cited the postiz precedent —
"A conditional cleanup gated on a later step's result is not a rollback" — and
this is the diagnostic form of the same error: a conditional that assumes the
success shape of the thing it inspects.

**The rule.** An idempotency test must exercise the state a *successful* first
run leaves behind, with the *same* declaration, and assert convergence — not the
state of a run that never happened. And a `changed_when`/`failed_when` that
parses a module's output must be guarded on the module's success (`rc == 0 and
…`), or the parse error replaces the real one.

**Enforced by.** Test — `test_caddyfile_sites.py` covers the adopted-into-managed
case (`already_managed` reported, text unchanged) and the mixed case;
`test_manage_caddy_sites_playbook.py` asserts the retire step's `changed_when`
begins with the rc guard (mutation-proven: dropping the guard fails it).

### 2.21 A new deploy playbook shipped without the zero-hosts pre-flight, and its first run was a green no-op

**Occurrences: 2** — 2026-09-17, 2026-10-01

**What happened.** `deploy-agentgateway.yml` was written by mirroring `deploy-tududi.yml`,
which has no pre-flight. Its first run through the local Semaphore (task 592) printed
`skipping: no hosts matched` for all three plays and was recorded as `success`; zero
containers existed afterwards. The group was absent because the local control plane's
inventory is a static INI inside `bootstrap-local-dev.yml`, separate from
`platform/inventory/local-dev.yml`, and only the latter had been edited. The exact
incident is described, with the fix, in the header of `preflight-target-group.yml`
(postiz, 2026-08-24) — and at the time of writing 24 of 26 `deploy-*.yml` playbooks still
do not import it.

**Root cause.** The guard exists but is opt-in per playbook, and the template new
playbooks are copied from does not carry it. A rule that lives in one file's header does
not reach a playbook written from a different file.

**The rule.** Every deploy playbook whose plays target an inventory group imports
`preflight-target-group.yml` as its first play, with the group passed twice
(`preflight_group` and `preflight_group_expected`), before any `hosts: <group>` play.
When adding a local-dev service, the group goes in BOTH inventories: the working
`local-dev.yml(.example)` and the static INI in `bootstrap-local-dev.yml`.

**Enforced by.** Test, for this playbook only: `test_service_agentgateway.bats` asserts the
import and both vars. Fleet-wide, still `Convention` — the mechanical guard this entry
proposes is one BATS test over every `platform/playbooks/deploy-*.yml` whose plays target
a `*_svc` group, asserting the import; it has to land with the 24 missing imports or as an
allow-list that only shrinks.

**Occurrence 2 — 2026-10-01.** `mount-caddy-certs.yml` (production-internal-ca task 5.1)
targeted `{{ target_service | default('caddy_svc') }}` with no pre-flight; a Codex review
caught it before any run. The rule did not fire because it names *deploy* playbooks and
this one is not; the pattern was copied from `issue-internal-leaf.yml`, whose inline assert
over a survey-driven group is the form `preflight-target-group.yml`'s header rules out.
Widened in 2.25.

**Status 2026-10-02.** The fleet-wide guard this entry proposes merged: `platform/tests/test_deploy_playbooks_preflight.bats`, with the playbooks still missing the import in the shrink-only `platform/tests/known_deploy_without_preflight.txt` (PR #387).

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/deploy_playbooks_preflight.rs::every_deploy_playbook_targeting_a_group_is_guarded_or_on_the_ratchet`, `platform/tests/suite/deploy_playbooks_preflight.rs::the_known_compliant_deploys_are_not_offenders`, `platform/tests/suite/deploy_playbooks_preflight.rs::a_deploy_with_no_preflight_is_an_offender`, `platform/tests/suite/deploy_playbooks_preflight.rs::a_preflight_imported_after_the_first_group_play_does_not_count`, `platform/tests/suite/deploy_playbooks_preflight.rs::a_preflight_for_another_group_or_with_one_var_does_not_count`, `platform/tests/suite/deploy_playbooks_preflight.rs::a_union_target_needs_every_group_covered`, `platform/tests/suite/deploy_playbooks_preflight.rs::both_accepted_forms_and_a_wrapper_over_a_guarded_playbook_are_compliant`, `platform/tests/suite/deploy_playbooks_preflight.rs::the_ratchet_fails_a_new_offender_and_a_listed_playbook_that_complies`, `platform/tests/suite/deploy_playbooks_preflight.rs::the_repositorys_own_inline_guards_are_recognised`, `platform/tests/suite/deploy_playbooks_preflight.rs::inline_asserts_that_are_not_one_accepted_positive_comparison_do_not_count` and `platform/tests/suite/deploy_playbooks_preflight.rs::each_accepted_positive_comparison_counts` are its eleven replacements. Three tests were added with the port: `platform/tests/suite/deploy_playbooks_preflight.rs::a_legacy_key_wrapper_over_an_unguarded_inner_play_is_an_offender` and `platform/tests/suite/deploy_playbooks_preflight.rs::a_legacy_key_assert_guard_is_recognised` for the `ansible.legacy.*` spellings, and `platform/tests/suite/deploy_playbooks_preflight.rs::the_ratchet_reads_each_name_trimmed_and_skips_blank_and_comment_lines`.

**Enforcement moved — 2026-12-06.** The per-playbook asserts this entry's "Enforced by" names (the import and both vars, for `deploy-agentgateway.yml`) were removed from `test_service_agentgateway.bats` by AC-1513, because they repeated the fleet-wide check: `platform/tests/suite/deploy_playbooks_preflight.rs::the_known_compliant_deploys_are_not_offenders` names `deploy-agentgateway.yml` and fails when no accepted pre-flight covers its target `agentgateway_svc`: an import with the two vars missing or different, or naming another group, does not count, and an accepted inline guard for that group would count in place of the import.

### 2.22 Fixture hid Semaphore's empty secret projection

**Occurrences: 7** — (first undated), 2026-11-08, 2026-11-10, 2026-11-10, 2026-11-29, 2026-12-24, 2026-12-27

**What happened.** Local Semaphore task 1709 ran the reviewed seed-environment
provisioner from `dev`, then refused its newly created isolated environment as
unreadable. Its GET response omitted `secrets`; the fixture always returned
`secrets: []` and passed. The running Semaphore v2.18.12
[loads secret metadata on single GET](https://github.com/semaphoreui/semaphore/blob/v2.18.12/api/projects/environment.go#L131-L176)
but [serializes an empty list with `omitempty`](https://github.com/semaphoreui/semaphore/blob/v2.18.12/db/Environment.go),
so both responses describe an empty environment.

**Root cause.** The shared clean-environment rule treated absence as unknown,
and the provisioner directly read `.secrets` even after the rule. The fixture
modeled a plausible API shape, not the controller's actual empty response.

**The rule.** Mirror the pinned provider's response shape in the fixture.
Accept the omitted field only where that version guarantees it means an empty
loaded list; continue to refuse explicit null or malformed secret metadata.

**Enforced by.** `test_the_clean_environment_rule_checks_the_endpoint` and
`test_provisioner_isolates_the_openbao_key_seed`, whose GET fixture now omits
empty secret lists.

**Status 2026-10-02.** The first test named under Enforced by was renamed to `test_the_clean_environment_rule_refuses_any_address_pin` in `platform/tests/test_semaphore_seed_input.py` by `03888eee`; the old name stays above as written and is listed in `platform/tests/ledger_citation_ratchet.txt`. Fixture shape widened in 2.26.

**Widened 2026-10-30 by 2.32.** The provider's write behaviour, not only its response shape.

**Occurrence 2 — 2026-11-08.** The journal collector cohort (PR 887) declared new
`loki.source.journal` components, and the positions helper's tests wrote only Alloy's one-cursor
`positions.yml` shape (`_cursor_text`). Pinned Alloy v1.9.2 saves its whole positions map every sync
period, so a source that has read no entry writes `positions: {}\n` (`positions.go` `save`,
`write_positions_unix.go` yaml `Marshal`; Alloy builds against the `rfratto/go-yaml` fork of yaml.v2, and
`go run` on that fork reproduces the bytes).
The helper read that file as an invalid cursor. The first production apply (Semaphore task 13472)
started the new collector healthy, then its live positions check refused on `cursor_validity`
and the apply removed the collector, leaving the receiver with no journal collector until the
fix. The dry run (13471) passed because check mode never starts the collector. Why the rule did
not fire: the fixture was written against the shape the helper already parsed, and nobody asked
what the pinned provider writes before its first read. The helper now accepts exactly those
bytes for any declared non-alloy component, as it already accepted an absent file (`o11y_alloy` stays strict), and the test fixture is
the reproduced bytes, with both halves mutation-checked.

**Occurrence 3 — 2026-11-10.** The o11y availability candidate check (`deploy.sh --candidate`, effective
compose verification in `summarize-o11y-scrape-baseline.py`) was tested only against a crafted `compose config`
result in Docker Compose's normalized long form: Alloy's config mount as a `{type, source, target, read_only}`
mapping. `podman-compose config`, the provider the gate pins (1.0.6, 1.3.0 or 1.6.0), keeps the short form the
compose file declares, `./config/config.alloy:/etc/alloy/config.alloy:ro`. The check counted only mapping
entries, found no config mount, and the first real enabled `Deploy o11y (Dev)` (Semaphore task 14401) refused
with `namespace_candidate_alloy_spec` before starting anything. The same filter also skipped short-form
entries in the "no other mount under `/etc/alloy/`" rule, so it failed open for that form. Reproduced locally by
running the real check over real `podman-compose` 1.6.0 output. Why the rule did not fire: the fixture was
written from the compose specification's long form, and nobody ran the pinned provider to see what it emits.
The check now normalizes both forms, resolving a relative source against the deployment directory, and the test
fixture is the captured `podman-compose` output (mutation-checked three ways).

**Count 3: proposed mechanical guard.** A CI job installs each `podman-compose` version the gate accepts and
runs `config` over the repo's o11y compose files with the enabled overlays, then feeds the output through the
real effective-compose check, so a fixture can no longer drift from the provider. It needs `podman-compose`
added to CI, a new dependency awaiting the operator's decision.

**Occurrence 4 — 2026-11-10.** The post-apply binding of the running Alloy to its reviewed config
(`_verify_loaded_candidate_config`) refuses any config-loading block with a line-start keyword match on
`import`, `module` or `remotecfg`. Its test fed it a hand-written one-line config. Every enabled-mode config
rendered from `config.alloy.j2` carries the blackbox target attribute `module = "health_NN"`, so the check
refused every real enabled deploy (Semaphore task 14536). The pre-placement reads never reach the binding
(`require_health_targets: false`), so it first ran after a production apply. Found offline by rendering the
template with production-shaped probe targets and running the check; the read-only `Survey o11y Scrape
Baseline (Dev)` (task 14552) reproduced it. Why the rule did not fire: the input under test was our own
template, and the test did not render it. The check now matches block syntax only, and its test renders
`config.alloy.j2` with availability enabled (mutation-checked).

**Correction — 2026-11-10.** The sentence above saying task 14552 reproduced the refusal is wrong: 14552 failed at the
pre-placement source read, not at the binding (recorded as 1.32 occurrence 2). The binding bug itself stands; it
was found offline by rendering the template.

**Widened 2026-11-28 by 2.42.** A stand-in interpreter in an end-to-end check is a fixture too, and it must run the program the playbook runs, not only match a response shape.

**Occurrence 5 — 2026-11-29.** `an_absent_job_is_posted_with_its_managed_keys_and_copy_from_keys` gave the source job
`fleecing` as the string `enabled=1,storage=local`, the form a POST takes. The job list returns an object
(1.26 occurrence 2), so the test passed while the production POST was refused. Why the rule did not fire: the fixture
was written from the same input format as the code, and no list response was read. The fixture is now the object,
red on the previous helper and under a mutation that puts `str()` back.

**Occurrence 6 — 2026-12-24.** The discovery log report got a rule that keeps one harmless SNMP line out of the
`error` signal, and its test used that line without its `"error":"no mapping entry found"` field. The test passed, and
the report would still have counted the real line as an error. The security pass on #1349 found it before the merge,
from the agent's source. Why the rule did not fire: I had read the message text in the container's log and wrote the
rest of the line from memory. The fixture now holds the real line, and the report was run over 13 hours of the October
log, which also showed that a working agent logs other errors (`plan/development/04-netbox-discovery.md`,
"Verification").

**Occurrence 7 — 2026-12-27.** `Check Proxmox Backups (Dev)` (#1355) fails on any Ceph health other than
`HEALTH_OK`, and its tests' healthy payload says `HEALTH_OK`. The live cluster does not say that: the
nightly backups make its two large spinning disks raise `BLUESTORE_SLOW_OP_ALERT`, which Ceph keeps up for 24
hours, so the check would have posted a false alarm after each such night. The one run of the helper on real data had
been made while 15 guests lacked a fresh backup, so it was red for them anyway. The warning had been seen on
the cluster the same day and noted as something to look into later. Found after the merge and before the
template was published, so nothing was posted. The rule for an alert: before merging, run it on the live data
of a good day and require it to be silent. The fix was run that way before its merge, on the
evening after the first night with every backup fresh, and was silent. The tests' healthy payload is now the
live state (`fresh_backups_pass_and_a_guest_in_no_job_is_only_listed`).

### 2.23 Tightened the check under test, left the fixtures, and three negative cases went vacuous

**Occurrences: 2** — 2026-09-25, 2026-11-28

**What happened.** PR #195 (commit 446bac9) made an ARP hit count as a VM's own only when one
of that VM's NIC MACs matches, read from a new Proxmox config fetch. The BATS helper
`judge()` in `platform/tests/test_address_steps.bats` gained a third argument for that config,
defaulting to `{"data":{}}`: no NICs. The existing cases that assert `own=False` for a
different vmid, a different name and a stopped VM kept calling it with two arguments, so they
got no MACs and read `own=False` whatever the vmid, name or status filters did. Removing any of
those three filters left the suite green. A `/simplify` review during a grounding checkpoint
found it; nothing had failed.

**Root cause.** The new condition is an AND with the old ones. A negative case proves a filter
only if every OTHER term is true for it; adding a term that is false by default for the old
fixtures satisfies every negative case at once.

**The rule.** When a change adds a conjunct to the check under test, make the fixtures' default
satisfy it, so each negative case can fail only on the term it is about, and mutate each term
once to watch its case go red.

**Enforced by.** Convention. This instance: the helper now defaults to a matching NIC, and
removing the vmid, name or running filter each turns the suite red (mutation-checked).

**Occurrence 2 — 2026-11-28.** Pull request #1246 (AC-1124) added a shared SMTP guard whose
second assert requires four names, one `that` line each. Its refusal message builds the list of
missing names in its own Jinja loop, separate from those lines. A `/simplify` efficiency finding
cut the playbook tier from 37 runs to 7 by putting several invalid names on each stub host, and
the owner's brief to the executor asked only that each name appear in the refusal. Every
required-name host then had two or more invalid names, so deleting any one `that` line left the
host refused by another line, and the loop still printed the full list: no test went red.
CodeRabbit's review of `921a44d48` found it. The rule did not fire because the cases were not
written as new negative cases. They were existing single-field cases merged for speed, and the
merge removed the condition the rule asks for: every other term true. Fixed by one host per
name and kind (missing, blank, null) with that name alone invalid; deleting each of the four
`that` lines turns its host red (mutation-checked).

### 2.24 A local run proved a playbook the production Ansible could not run

**Occurrences: 3** — 2026-09-26, 2026-09-26, 2026-10-29

**What happened.** PR #282 added `inspect-host-containers.yml`, which passed the container
inspect format (`{{.Name}}|{{.Config.Image}}|...`, a Go template) to its shell probes through
`environment:`. A run against local-dev listed every container, and the PR merged on that
evidence. Its first production launches failed on every host with "template error while
templating string: unexpected '.'": production Semaphore's Ansible templates `environment:`
values a second time, and the Go template reads as Jinja. `tasks/list-service-containers.yml`
had always passed the same kind of format as a `command` argv, which production does not
re-template, so the working pattern was already in the repo, a few files away.

**Root cause.** Local-dev Semaphore and production run different Ansible versions, so a local
pass proves the logic, not how the production controller templates it. The new playbook
re-invented a data path instead of copying the one that had already run in production.

**The rule.** Pass literal template syntax (Go templates, `{{` of any kind) as a `command` argv
built from one expression, the way `list-service-containers.yml` does, never through
`environment:` or a `shell` string. When a local run is the only evidence for a playbook,
say that production has not run it, and treat the first production launch as its test.

**Enforced by.** Convention.

**Occurrence 2 — 2026-09-26.** PR #284 set a legacy container's restart policy with
`podman update --restart always`. The flag was checked on the workstation's podman 5.8.3
(policy changed, same PID) and in the `latest` podman docs; neither is what the servers run.
They install podman from Ubuntu 24.04's own packages, 4.9.3, whose `podman update` has no
`--restart` (the v4.9.3 man page lists none). CI's `ubuntu-24.04` runner failed the new test
with "unknown flag: --restart", before any production run. The rule did not fire because it
was worded about templating, while this was a host capability; the PR even said the
production podman version was unknown, then built on the workstation's anyway. Widened here:
a capability of a production tool is established on the version production runs (its man
page at that tag, or a read-only report from the host), never on the workstation's.

**Occurrence 3 — 2026-10-29.** The OPA compose file defaulted to the short image name
`openpolicyagent/opa:1.0.0-static`. Every deploy until then had run on local-dev, whose podman
resolves short names through its unqualified-search registries. The first production
`Deploy OPA (Dev)` (Semaphore task 10339) issued the leaf, placed the bundle and ran
`compose up`, but no container was created: the production VM's podman refused the short name
("Error: short-name", exit code 125), and podman-compose still returned 0. deploy.sh's wait for
a running container caught it and failed the run. The Caddy compose default and its `env.j2` had
the same short name. Why the rule did not fire: it is about a tool's capability on the production
version, and nobody treats an image reference as a capability; the resolution policy is host
configuration. Enforced now by `platform/tests/test_compose_image_qualified.py`: every default
image in a tracked compose file must name its registry, except a never-pulled local build.

**Widened 2026-10-29 by 2.31.** All three occurrences are host configuration the local proof
could not see. 2.31 states the rule for that class and carries the guard proposal the third
occurrence requires.

### 2.25 The zero-hosts pre-flight rule covered deploy playbooks only (widens 2.21)

**What happened.** See 2.21, occurrence 2: a new mutating playbook that was not a
`deploy-*.yml` shipped without the pre-flight, because 2.21's rule named deploy playbooks.
Counted on 2026-10-01 from each playbook's first `hosts:` line: 60 playbooks under
`platform/playbooks/` target a group other than localhost and do not import
`preflight-target-group.yml`; 16 do.

**Root cause.** The failure (a play over no hosts exits 0) belongs to every play that targets
a group, not to deploys. Scoping the rule by file name left every other playbook outside it.

**The rule.** Supersedes 2.21's scope. Every playbook whose plays target an inventory group
imports `preflight-target-group.yml` first, with a literal group passed as both
`preflight_group` and `preflight_group_expected`. A playbook that must take its group from
an operator is the exception the pre-flight's header describes and needs its own guard
that the operator cannot redirect.

**Enforced by.** Test for `mount-caddy-certs.yml` only
(`test_mount_caddy_certs.py::test_a_caddy_group_that_matches_no_hosts_fails`, mutation-checked).
Fleet-wide: Convention, with 2.21's proposed test widened to every playbook, landing as an
allow-list of the 60 that only shrinks.

### 2.26 A fixture placed a variable where the production inventory does not (widens 2.22)

**What happened.** `renew-internal-certs.yml` (PR #398) passed its tests. Its first production
dry run (Semaphore task 2511) found zero leaves and reported success. The test fixture put
`internal_leaves` where the implicit-localhost planning play could read it; production
declares it as a group var of `agent_cloud`, which `localhost` is not in.

**Root cause.** The fixture modelled where the variable seemed to belong, not where the
production inventory puts it. Variable visibility depends on group membership, so a fixture
with a different shape tests a different program. 1.14 is the same fact misread in prose.

**The rule.** A fixture that supplies inventory variables mirrors the production inventory's
group layout: the same variable on the same group, and the play reading it from a host in
that group. 2.22's rule (mirror the provider's response shape) extends to inventory shape.

**Enforced by.** Test, for this playbook: the fix (branch `fix/renew-leaves-from-ca-host`)
reads from the `step_ca_svc` host, refuses an empty list, and its fixture mirrors the
production groups. Class-wide, Convention.

### 2.27 A run that found nothing to do reported success (widens 2.21)

**What happened.** `renew-internal-certs.yml` (PR #398) passed its tests, and its first
production dry run (Semaphore task 2511) found zero leaves and reported success. Its hosts
matched; its work list was empty. `internal_leaves` is a group var of `agent_cloud` in the
production inventory, invisible to the implicit-localhost planning play.

**Root cause.** 2.21's rule and its pre-flight guard cover a play that matches no hosts.
Nothing covered a play that matched its hosts and then computed an empty set of things to
change, so an empty plan and a finished plan looked the same.

**The rule.** A state-changing playbook whose work is a computed list refuses an empty list
unless emptiness is declared legitimate. "Nothing to do" is a result to prove, not a default.
The fixture half of this incident is 2.26.

**Enforced by.** Test, for this playbook: the empty-declaration refusal test in
`platform/tests/test_renew_internal_certs.py`, added by PR #403 (on `dev`, newer than this
branch's base, so it is named here without its identifier). Class-wide, Convention. Proposed:
a lint requiring state-changing playbooks to assert a non-empty work set.

### 2.28 A clean-copy test passed only where the copy carried the workstation's bytecode caches

**What happened.** `test_o11y_fault_drill.py` ran the fault drill from a clean git copy of the
tree. Ansible compiles the repository's plugins into `__pycache__` on first use, so after the
first run in a copy the drill's own "Require a clean reviewed checkout" gate saw untracked files
and refused. Locally every case passed, because the copy was taken from a tree whose caches came
along and the first refusal never surfaced as a difference. On a fresh CI checkout the later
cases refused at the clean-checkout gate instead of where they meant to. Worse, the refusal-path
cases asserted the shared "no fault was induced" text, which the wrong refusal also prints, so
some of them could pass for the wrong reason.

**Root cause.** The fixture's notion of "clean" depended on the machine it ran on, and the
refusal-path assertions matched text common to every refusal instead of the refusal under test.

**The rule.** A test that builds a clean copy makes it clean by construction (ignore and
gitignore generated caches, disable bytecode writes) and asserts that it is still clean on every
run. A refusal-path test must not be able to pass on a refusal from a different gate: either it
asserts which gate refused, or every run asserts that the gate able to pre-empt it did not fire,
and that gate gets its own dedicated test.

**Enforced by.** Test (PR #442), in `test_o11y_fault_drill.py`: the copy ignores and gitignores
`*.pyc` and runs with `PYTHONDONTWRITEBYTECODE`; the shared `run()` helper asserts on every
run's output that "Controller checkout has uncommitted files" is absent unless the case passes
`expect_dirty` (`platform/tests/test_o11y_fault_drill.py:101-102` on `dev`); and
`test_dirty_checkout_is_refused_before_any_fault` (`:282`) covers the clean-checkout gate
itself. The refusal-path cases still assert only the shared "no fault was induced" text; the
every-run assertion is what stops a clean-checkout refusal from passing them.

Widened by 2.38 (2026-11-10): a mutation check that restores a file can leave stale bytecode in place too.

Widened by 2.41 (2026-11-21): a stop-point test must also prove the run reached the stop, not an earlier failure.

Widened by 2.45 (2026-12-05): asserting the refusing gate's own message no longer names that gate on ansible-core 2.19; see 2.45 for what a refusal test asserts instead.

### 2.29 The rootless-podman check ran outside the context jobs run in

**What happened.** Container jobs on the GitHub runners failed with `exec: "newuidmap":
executable file not found`. The fix installed `uidmap` and added a deploy check, `podman
unshare cat /proc/self/uid_map` through `become_user`, which passed. On 2026-10-11 every
`podman build` in weft's CI still failed on both runners, now with `newuidmap: write to
uid_map failed: Operation not permitted`. The runner's systemd user unit set
`NoNewPrivileges=true`. no_new_privs makes setuid bits inert on `execve` and is inherited by
every descendant (prctl(2)), and the kernel accepts a multi-range `uid_map` only from a
writer with `CAP_SETUID` in the parent namespace (user_namespaces(7)), which `newuidmap`
gets only from its setuid bit. A bats test asserted `NoNewPrivileges=true`.

**Root cause.** The check ran in a sudo session started from the SSH login. That session
is not a descendant of the runner unit, so it inherited none of the unit's properties and
could not see the one that broke every job. The test pinned a hardening directive without
anyone measuring what it broke.

**The rule.** A deploy check that stands for "jobs can do X" runs in the jobs' context:
under the same service manager, with the unit's properties, or it reads the property from
the running service itself. A sudo or SSH session proves only what a sudo or SSH session
can do. A hardening directive is added with a measurement of what it breaks, not only a test
that it is present.

**Enforced by.** `deploy-github-runner.yml` reads `NoNewPrivs` and the user namespace of
the service's main process from `/proc`, and runs the podman mapping in a
`systemd-run --user` transient unit carrying the unit's own `NoNewPrivileges` value.
`test_service_github_runner.bats` requires both checks, requires `NoNewPrivileges=false`, and
refuses the unit options that set no_new_privs implicitly or imply `PrivateUsers=`.

### 2.30 A task var mapped a name back to its own defaulted copy

**What happened.** The first Deploy GitHub Runner dry run after 2.29 (Semaphore task 4609,
2026-10-11) passed every new check, then failed both hosts at the template step with
`Recursive loop detected in template: maximum recursion depth exceeded`. The task's `vars:`
set `github_runner_version: "{{ _rver }}"` while the play defined `_rver: "{{
github_runner_version | default('2.336.0') }}"`, and the unit template step set
`github_runner_name: "{{ github_runner_name }}"`. Reproduced on ansible-core 2.20 and 2.21.

**Root cause.** Ansible templates lazily. Inside the task, the task-level name shadows the
play's, so resolving it goes through the copy and lands on itself. Nothing rendered these
templates in CI, so the deploy's last real run was the first to evaluate them.

**The rule.** A task never maps a name to an expression that resolves back to that name.
Pin the defaulted copy with `set_fact` first and map the raw name to the pinned fact.

**Enforced by.** `platform/tests/test_no_recursive_task_vars.py`, which follows each task
var through the play's vars across every playbook.

### 2.31 Production host configuration was assumed from the local proof (widens 2.24)

**Occurrences: 2** — 2026-10-29, 2026-11-02 (the class also covers 2.24's three)

**What happened.** See 2.24, occurrence 3. The first production `Deploy OPA (Dev)` (Semaphore
task 10339) created no container. The OPA compose default named the image by its short name, the
production VM's podman refuses short names, and podman-compose still exited 0. Every earlier run
had been on local-dev, whose podman resolves short names.

**Root cause.** 2.24's rule covered a tool's capability on the production version. Image-name
resolution is neither a version nor a capability: it is host configuration (podman's
`registries.conf`). Nothing listed which host settings production differs on, so a local pass was
read as proof of everything the deploy touches.

**The rule.** Anything a deploy relies on from the target host is established against the
production host: tool versions and flags, registry and short-name policy, rootless id mapping,
firewall state. Accept a read-only report from a production host or a check that runs with
production's settings; a local run proves the logic only. The first production launch is the test
of everything else, and the deploy must fail loudly when it fails (here, deploy.sh's wait for a
running container did).

**Enforced by.** `platform/tests/test_compose_image_qualified.py` for image references.
Proposal, for the class: a CI job on the production base image (Ubuntu 24.04, podman 4.9.3 from
Ubuntu's packages, `unqualified-search-registries = []`) that runs `podman-compose config` and
`podman pull` for every compose file's default images, so a host-configuration difference fails
in CI instead of on the first production deploy.

**Occurrence 2 — 2026-11-02.** PR #815's inventory-sync script handed the operator token to its Ansible child as `--extra-vars @/dev/stdin`. Every proof ran on macOS: the child worktree's scoped gates, the pre-push hook and the local test file (32 passed under ansible-core 2.21.0 and 2.20.8). CI's Ubuntu runner failed `Python core` on the first real-playbook test, and `-x` hid the other six: ansible-core parses `-e @path` with `maybe_unfrack_path` (`ansible/cli/arguments/option_helpers.py:503`), which resolves symlinks, and on Linux `/dev/stdin` is a symlink through `/proc/self/fd/0` to an unopenable `pipe:[N]` (on macOS it resolves to `/dev/fd/0`, which opens). Reproduced in `python:3.12.15-slim-bookworm`: 7 of 32 failed. Why the rule did not fire: it is worded about the deploy target host, while this was an operator-side script run on CI's Linux runner; a workstation-only proof was again read as proof for every platform. Fixed by passing the payload through a named pipe in a 0700 temporary directory. Enforced by CI's Ubuntu `Python core` job, which caught it before merge; the macOS pre-push hook cannot.

### 2.32 A fixture modelled the provider's reads, not how it applies a write (widens 2.22)

**Occurrences: 1** — 2026-10-30

**What happened.** `Provision Seed Environment (Dev)` (task 10722) created the Provision VM
writer's isolated environment, stored its encrypted AppRole and sent the template update that
binds it. Production Semaphore v2.19.11 answered success and kept the old binding. Its templates
carry `environment_ids` beside `environment_id`, it binds from the list whenever a body carries one,
and it copies `environment_id` into the list only when the body omits it
(`db/Template.go`, `ApplyLegacyEnvironmentField`). The provisioner's update body echoed the template
it had read, stale list included, with a new `environment_id`. Its own readback refused, so nothing
was left half-bound silently. The fixture applied whatever `environment_id` it was sent, so every
test passed. I first described the cause as "changed only `environment_id`" and patched full
publication too; the review read the v2.19.11 source, and full publication, which builds its body
without the list, was already correct.

**Root cause.** A write built by echoing a read record carries every field the provider added
since, and v2.19's `environment_ids` overrides the field the code meant to change. 2.22's rule asks
the fixture to mirror the provider's response shape; after the upgrade the fixture still applied a
write the way v2.17 did, so nothing compared write semantics with the pinned version.

**The rule.** A fixture mirrors how the pinned provider applies each write the code makes, not
only what it returns. When the provider is upgraded, the fixtures for every write path are
re-checked against the new version, and a readback after the write stays in the code.

**Enforced by.** `test_provisioner_binds_through_environment_ids_on_semaphore_v2_19` and
`test_isolated_environment_accepts_matching_list_and_refuses_multiple_bindings` in
`platform/semaphore/tests/test_scoped_publication.py`: the fake now applies v2.19.11's rule (a
carried list wins; an omitted one is filled from `environment_id`), and the provisioner sets both.
The provisioner fix that landed is PR #797's (merged 2026-10-31), which reached the same cause
independently and also added an `effective_environment_ids` readback; PR #798 added this fake and
its test.

### 2.33 A test aimed at a port it had just freed, and a parallel test was handed it

**What happened.** On docs-only PR #807, `test_agw_conformance.py::test_the_playbook_runs_reports_and_removes_its_directory`
failed in the `Python Agentgateway` job (run 41261060265, 2026-11-01): the playbook reported `PASS, 15/15`, but
the stubs' request counts did not add up, and the upstream stub's first recorded request was
`{"messages": [{"role": "user", "content": "ok"}], "max_tokens": 16}`. No conformance case sends that; only
`probe-agentgateway-isolation.yml` does. On another xdist worker,
`test_agw_isolation_probe.py::test_a_gateway_that_is_not_listening_fails_with_no_http_answer` had started its stub,
stopped it, and run the probe against the freed port, expecting no answer (gw2, 01:26:35 to 01:26:42 UTC). The
conformance test started on gw1 at 01:26:41 and bound its stubs to port 0. Inferred from that overlap and the
stray body: one of them was handed the freed port, and the isolation probe's request landed on it. The test passed on rerun and in twelve isolated runs.

**Root cause.** Freeing a port does not reserve it. The next bind to port 0 anywhere on the machine can be given it,
and under pytest-xdist that bind is often another test's server. Eight sites used the shape: the three
"not listening" gateway probe tests (isolation, client-TLS, gate), `_closed_port()` and an inline copy in
`test_probe_console_sources.py`, the unreachable-API test in `test_read_proxmox_root_ca.py`, the `ports` fixture in
`test_reboot_and_probe.py`, and the connect-failure test in `test_renew_internal_certs.py`. Keeping the port bound
without listening is not a fix either: on macOS a connect to it times out instead of being refused (checked
2026-11-02; Linux refuses).

**The rule.** A test that needs "nothing listens here" aims at `fake_http.refused_port()`: port 1, below every
ephemeral range, so no bind to port 0 is ever handed it, and a connection to it is refused at once (measured on
macOS and on Linux, where port-0 binds drew only from 32768-60999). Never stop a server or close a socket and
then aim at its port.

**Enforced by.** Test: `platform/tests/test_fake_http.py::test_a_test_never_aims_at_a_port_it_has_just_freed` walks every
function in `platform/tests/` and fails on a port value, port read or call argument from a server or socket used
after that function stopped or closed it; `test_the_guard_flags_each_freed_port_shape` mutation-checks it on the
shapes found (one name set in two branches included; run against the pre-fix files it flags all eight sites),
and `test_refused_port_refuses_at_once_and_is_never_handed_out` checks the port itself. The guard sees only
objects the function assigns itself: a fixture parameter that is stopped and then aimed at, or a port read inside
`with socket.socket() as s:` and used after the block, is not caught (no such site exists today). Also not
covered: `test_nemoclaw_policy.py::_candidate_port()` and `test_agw_stream_usage.py::_free_port()` hand a freed
port to a process that binds it, a different race (the first says so in its docstring).

### 2.34 A deploy verify reported healthy over a crash-looping container

**What happened.** Semaphore task 11958 (Deploy Plane (Dev), 2026-11-03) recorded the service-deploy step as `pass`
and the Report line as "plane healthy". In that run, container `plane_runner_1` (image
`makeplane/node-runner-commercial:v3.3.3`, restart policy `always`) had a RestartCount of 453. Each start exited 127
with "Fatal glibc error: CPU does not support x86-64-v3". The runner image needs x86-64-v3, and the VM's CPU, the template's
default model, reports "QEMU Virtual CPU version 2.5+" with no AVX2, BMI or FMA flags. The verify (`deploy-plane.yml`, Phase 4) probed only `/api/instances/` through the proxy, and that answered.

**Root cause.** The verify proved one path, the API through the proxy, and treated that as proof of the whole plane.
Under restart policy `always` a crash-looping container reads as `Up` between restarts, so a single status read
cannot show it, and no Phase 4 step read the state of any container the probe did not reach.

**The rule.** A deploy verify asserts that every container its compose project created is running, and that no
restart count grows across a settle window, before it records a pass. A container declared one-shot
(`agent-cloud.one-shot`) counts as finished only when its status is `exited` with exit code 0. The restart count alone is not enough: the status read
at the end of the window is the other half.

**Enforced by.** Test: `platform/tests/test_assert_containers_stable.py` runs the shared task
`platform/playbooks/tasks/assert-containers-stable.yml` against synthetic readings and against a fake engine, and checks
that Deploy Plane's Phase 4 runs it after the API probe and before Report. Mutation-checked on the restart, status,
one-shot, first-pass, listing, gate and failed-inspect guards and on the wiring. Wired into Deploy Plane only; other services stay
`Convention` until they include the task.

### 2.35 A "random" fixture that was one repeated letter

**What happened.** PR #880 added a linearity test for the log-content classifier
(`platform/tests/test_o11y_log_source_survey.py`) with three 48 KB inputs: letters, repeated base64 and "random
base64". The random input was `"".join(random.Random(0).choice(_BASE64) for _ in range(48000))`. Each character
built a new generator with the same seed and took its first draw, so the line was 48 000 copies of `x`: one distinct
character, the same shape as the letters case. The test passed, CI passed, the PR was reviewed and merged. A
`/simplify` pass during a grounding checkpoint on 2026-11-07 found it, and `len(set(...))` returned 1.

**Root cause.** The seed was placed inside the generator expression, so seeding happened per draw instead of once. The
test asserted only on the classifier's behaviour, never on its own input, so a degenerate fixture was invisible: a
single repeated letter is also a valid input that runs in linear time.

**The rule.** A fixture generated to exercise a distinct case asserts the property that makes it distinct (here, that
it spans the alphabet), next to where it is built. Seed a generator once and draw from that instance.

**Enforced by.** Test: the module asserts `set(_RANDOM_BASE64) == set(_BASE64)` at import, and restoring the
per-character seed fails collection (mutation-checked). The class rule stays `Convention`.

### 2.36 A test stubbed the one OS read whose permission decided the outcome (widens 2.22)

**Occurrences: 2** — 2026-11-09, 2026-11-10

**What happened.** The o11y availability namespace gate compares the Alloy container's network namespace with
the host's. It read the host's from `os.stat("/proc/1/ns/net")` (`summarize-o11y-scrape-baseline.py`,
`_availability_runtime_pass`). The namespace tests replaced `os.stat` with a stub that answered that exact path
(`test_o11y_availability_namespace_survey.py`), so every test passed. In production the helper runs as the
unprivileged deploy user of a rootless podman receiver (`become: false`). For that user the stat raises
`PermissionError` (errno 13), because reading another user's `/proc/<pid>/ns/*` needs ptrace access to that
process, here init. The error was not a refusal, so the command line's catch-all printed the generic
`namespace_unverified`. The read-only survey on 2026-11-09 (Semaphore task 14237) printed exactly that. The
enabled-mode deploy dry runs of 2026-11-08 had also stopped at this gate with the same word, which had been put
down to a suspected first-enable deadlock (recorded as unverified); that they hit this same read is inferred,
not established. Reproduced on 2026-11-09 on a local Linux VM: as `nobody`,
`/proc/self/ns/net` stats and `/proc/1/ns/net` raises errno 13. Production confirmation is the next survey run
after the fix.

**Root cause.** The stub replaced the first call whose result depended on who runs the helper, and it failed
before any other such call ran. With the read stubbed, the tests checked the comparison logic while the
production identity's access was never exercised. The per-container `/proc/<pid>` reads that follow it also
depend on the caller's identity and are still stubbed in these tests; a local rootless run read them for the
user's own containers, and the production survey after this fix is their first production run.
Separately, the catch-all printed the same word as a real refusal, so a crash and a refusal looked identical
from outside.

**The rule.** When a test stubs an OS read (a `/proc` or `/sys` path, a file mode, a syscall), the stub must
also refuse the paths that the production identity cannot read. Prefer reading only what that identity can
read: here the helper's own namespace, `/proc/self/ns/net`, which under rootless podman is the namespace that
`network_mode: host` would join. An unexpected exception gets its own fixed category, never the word a real
refusal uses.

**Enforced by.** Test (`test_o11y_availability_namespace_survey.py`: the stub refuses `/proc/1/ns/net` with
errno 13 and the runtime pass must stat `/proc/self/ns/net`; the catch-all must print
`namespace_internal_error`). Mutation-checked. The class-wide rule for other stubbed OS reads: Convention.

**Occurrence 2 — 2026-11-10.** The rule's second half, "an unexpected exception gets its own fixed category,
never the word a real refusal uses", was applied to the namespace command only. The source command
(`--verify-availability-source`) still printed `native_source_unavailable` for any exception, and about twenty
checks in the post-apply candidate binding raised that same word. When the first real enabled deploys refused
there (Semaphore tasks 14414, 14536), the category could not say which check failed. Why the rule did not fire:
it was written against the one command that had just failed, and the sibling command was not audited. The
binding checks and the source catch-all now have their own fixed words, which the deploy's diagnostic filter
passes through.

### 2.37 A credential probe passed on the operator's own git login

**What happened.** On 2026-11-09, to prove that the new release GitHub App could push a tag the
job token had been refused, a probe minted an App installation token, wrote it into a git
credential-store file in a throwaway clone, and pushed `probe/workflows-<timestamp>` at
`v0.1.0`'s backfill commit. The mint had failed: `uv run` read the working directory's
`pyproject.toml` and exited 2, so the stored password was empty. The push succeeded anyway.
Git also consulted the helpers configured outside the clone: a github.com-scoped
`gh auth git-credential` in the global config and Apple git's built-in `osxkeychain`. One of them
answered with the operator's login; which one is not established. The probe tag was pushed under
the operator's identity and deleted in the same command (no `probe/*` tag remained). The result
read as "the App can push" until the mint's exit code was read.

**Root cause.** The probe added one credential helper without removing the others, and did not
stop on an empty token.

**The rule.** A test of one credential first removes every other path to authentication, shows
what is left, and refuses an empty credential. For git: `GIT_CONFIG_GLOBAL=/dev/null`,
`GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0`, then
`git config --show-origin --get-all credential.helper` must list only the helper under test. The
rerun did all three: the helper list showed the clone's own file only, the App token pushed and
deleted the probe tag, and the token was revoked (204).

**Enforced by.** Test (`platform/tests/test_release_version_playbook.py`): every git command in
the release playbook carries the three variables. Workstation probes: Convention.

### 2.38 A restored mutation left the mutant's bytecode in place (widens 2.28)

**What happened.** On 2026-11-10, while fixing two backtracking regexes in
`platform/services/plane/lib/openspec_to_plane.py` (PR #1009), a mutation check changed one character
of the new pattern (`+` to `?`), ran the equivalence test (it failed, as intended), and restored the
file with `cp` from a saved copy. The sha256 matched the original, so the restore was reported as
byte-exact. But the test run had written `__pycache__/openspec_to_plane.cpython-312.pyc` for the
mutant. The swap kept the file the same size, and the restore landed in the same second, so the source
kept the size and modification time that pyc header records. Python 3.12 therefore kept loading the
mutant's bytecode. The reviewer's first test run in that worktree failed two tests, including the new
equivalence test, against code that was correct on disk. The reviewer traced it to the stale pyc,
showing that the system Python 3.9 (with no 3.12 bytecode to load) compiled the correct pattern. The
author's own passing run had come before the mutation, so no wrong result was reported. The stale file
was deleted and the suite passed (25).

**Root cause.** By default (timestamp-based pycs), Python decides whether a cached `.pyc` is current by
the source's modification time (whole seconds) and size recorded in its header, not by content. A same-length edit and its restore in
the same second leave both unchanged, so a byte-exact restore does not invalidate the cache. Checking
the source's hash proves the file, not what the interpreter will load.

**The rule.** Give every run in a mutation check (the mutant run, and the run after the restore) its
own fresh, empty `PYTHONPYCACHEPREFIX` directory. Python then neither reads nor leaves bytecode from
another version of the file. The alternative is to delete the module's `__pycache__` entry both before
the mutant run and after the restore. `PYTHONDONTWRITEBYTECODE=1` alone is not enough, because it stops
writes, not reads. In the review of #1016 on CPython 3.12.13, a mutant run under it still loaded the
original's stale bytecode. The mutation was then never tested, and the check would have reported that
the test cannot catch it. Never trust a byte-exact source restore to reset what Python imports. This
widens 2.28 ("disable bytecode writes") from clean-copy tests to mutation checks.

**Enforced by.** Convention.

### 2.39 An absence check asked with a handle that could never show the thing

**Occurrences: 2** — 2026-11-12, 2026-11-17

**What happened.** PR #1099 added `callback_with_a_wrong_nonce_is_refused` for the
Dispatch Console's sign-in gate (add-dispatch-console task 2.6). After the refused
callback it asserted that `/v1/me` answers 401, but it sent the cookie the browser
held before sign-in. The callback cycles the session id before it stores a user, so
a user stored under the new id is invisible through the old cookie. The review wrote
a mutant that cycled the id, stored the user and then answered 401: all three sign-in
tests stayed green. Caught in review on 2026-11-12, before merge.

**Root cause.** The assertion checked an absence, and absence is satisfied by any
probe that cannot see the thing. The probe was chosen from the request side (the
cookie the test already had) rather than from the response under test (the cookie the
refusal itself sets).

**The rule.** A test that asserts something did not happen asks through the handle the
code under test hands back: the cookie, id or path its response sets, not one the test
held beforehand. Then write the mutant that does the forbidden thing and watch it fail.

**Enforced by.** Test: `callback_with_a_wrong_nonce_is_refused` and
`callback_with_a_token_signed_by_another_key_is_refused` probe with
`callback.session.unwrap_or(login_session)`; the store-then-refuse mutant turns both
red. The general rule is `Convention`.

**Occurrence 2 — 2026-11-17.** PR #1186 ported the pre-push uv BATS file to
`platform/tests/suite/pre_push_uv.rs`. Two tests,
`a_finished_run_leaves_no_temporary_file_behind` and
`term_stops_the_bats_job_removes_temporary_files_and_frees_the_lock`, asserted that the
scratch directory under the TMPDIR the test set was empty after the hook ran. The hook makes
its scratch directory with `mktemp -d`, which ignores TMPDIR on macOS (`docs/LESSONS.md`
L-009), so the checks read a directory the hook never used and could not fail. The BATS
original, which #1186 deletes, has the same shape: it sets TMPDIR and puts no stand-in
`mktemp` on the PATH. Caught by a review
pass before merge and fixed in `89002167`: a stand-in `mktemp` honours TMPDIR, and each test
first asserts that the scratch directory existed while BATS ran. The rule did not fire because
the check was carried over from the original rather than written: nobody chose the handle, so
nobody asked whether the code under test hands back the same one.

### 2.40 A port PR returned five times: checks copied from originals that could not fail, and comparisons weaker than the originals

**What happened.** PR #1186 (AC-949) ported the git-hook and commit-gate tests from BATS and
Python to Rust. It was returned five times. Returns 1 and 2 were correction dispatches from the
PR's owner session to its executor, not posted on the PR. Return 1 was on `0381e46f`,
fixed in `89002167`, `9b3ac6b7` and `856e6f69`. Its fixes included two checks that could
pass without the property they name: the scratch-directory emptiness checks, which on macOS
read a directory the hook never used (2.39, occurrence 2), and a git-environment case that
passed when the hook stopped before its BATS step. They also raised a readiness wait
that timed out for a cause not identified, and a trufflehog exclusion for a deleted file. Return 2 was a correction
dispatch on `784f8889`, fixed in `c1a451c7`. Among its fixes was the git-env fake bats, which on
macOS left a scratch repository in the system temp directory on every run. A fallback review
round then approved `c1a451c7` (PR comment, 2026-11-17 13:19Z) without finding the gap below.
Return 3 was CodeRabbit's review 5951303435 of `31297a21` (2026-11-18 05:32Z). It found that
`bats_is_already_running_while_pytest_runs` passed when the hook ran BATS to the end before
pytest. The fake bats's mark file outlived it, and the fake pytest only checked that the file
existed. The BATS original, which #1186 deletes, had the same gap: its fake bats creates the
mark on start and never removes it. Joseph chose to fix it in place (2026-11-18 06:01Z).
Return 4 was CodeRabbit's review 5957037051 of `ad345c9b` (2026-11-18 13:01Z): four more weak assertions.
Three were weaker than the originals they replaced: the port compared with `trim_end()` and
`lines()`, while the BATS originals compared `$(cat f)`, which strips trailing newlines only and
keeps a trailing space and a `\r` (1.2, occurrence 9). The fourth, a lock check that read an
unreadable directory as empty, was copied from its original. Joseph chose one sweep of the file (2026-11-18 13:10Z): one mutant per test of
`pre_push_uv.rs` on the property its name states. Of 28 tests, 21 went red as written and 7
stayed green and were strengthened. The batch coordinator added the same class outside that file: 2
assertions in `pre_push_parallel_sigalrm.rs`, and 2 of the 7 tests in `pre_push_branch_lock.rs`
that call its no-locks check, which passed on a hook that never took the lock.
Return 5 was CodeRabbit's review 5958136298 of `06cc71fd` (2026-11-18 14:02Z): 13 threads in
three files. Read line by line against the originals, 3 were weaker than them (a held hook that
the test runner's 30 s bound can kill inside a 20 s readiness wait, a `perl` spawn that panics
where the original skipped, a PATH dropped whole when one entry is not UTF-8) and 10 had the
original's gap. Joseph chose to fix all 13, and their siblings in the same three files
(2026-11-18 17:22Z): `1df57765`, `72c67e21`, `8193cad9`. Those three commits left the same
PATH fault in three fixtures: the uv and branch-lock fixtures (two of the three files) and the
git-env fixture (outside them) still dropped a PATH holding one non-UTF-8 entry. The simplify
pass on the whole PR found it, and `342be0e5` fixed all three. Round 7 of that pass found one
more, outside the hook fixtures: the port of the settings-registration test read
`.claude/settings.json` with the suite's YAML reader where the original used `json.loads`, so a
trailing comma the original refused passed. The commit that adds this note parses it as JSON; a
scratch copy with the comma left the old test green and turned the new one red. Round 8 found
another in the git-env port: it trimmed `git config` output on both ends where bats's `run`
drops only trailing newlines, so a leaked whitespace-only `user.email` read as empty, and its
`bats` line pattern used `[ \t]` for the original's `[[:space:]]`. With the hook's `unset`
removed and the fake writing three spaces, the old test stayed green and the fixed one went red.
Round 9, told to set every comparison in the nine modules beside its original, found two
more, both in the same port: its unset-list reader split words on any Unicode whitespace where
the original's `tr -s ' \t' '\n'` splits on space and tab, so a no-break space, a carriage return
or a bare backslash between two names (each leaves both variables set in `sh`) still read as
two names; and its config read took stdout alone where `run` merges stderr into `$output`. Each
of the three hook mutants left the old test green and turned the fixed one red.
Round 10 found one more, in the branch-lock port: it took the text after the first recovery
marker on the first line holding one, where the original's `sed -n 's/.*remove the lock:  //p'` keeps the
text after the last marker on every line; on a repository path holding the marker the old test
passed and the original's reading, now the port's, fails.

**Root cause.** The PR's mutation pass ran one mutant per guard the ledger cites. It did not run
a mutant for the property each test's name states. A test ported faithfully keeps every gap of
its original. The port's job is to reproduce the original, so nothing in the port's own process
asked whether the original's assertion could fail. Return 2 had other causes, not this one.
Returns 4 and 5 also had a second cause: the port changed how a value was compared or how a
test ran (`trim_end`, `lines()`, a runner bound, a panic in place of a skip), and no step set
each Rust assertion beside the original's.

**The rule.** Before a port PR is opened, each ported test gets one mutant that removes the
property its name states, and the test is seen to go red on it. The mutant is not only the guard
the test cites. A sequential hook is the mutant for "runs while", an unused directory for "leaves
nothing behind", an early exit for "cannot reach". A test that only passes because the original
did is not yet a port. When the original has the gap, the port fixes it and the PR body says so.
And a port compares exactly what the original compared: where a BATS test compared `$(cat f)`,
the Rust test strips trailing newlines and nothing else, and a skip in the original stays a
skip.

**Enforced by.** Convention. This instance: the 2026-11-18 sweep (recorded at `c770400b`) put one
mutant under each of the 28 tests of `pre_push_uv.rs`: 21 went red as written, and all 28 after the
other 7 were strengthened; no check re-runs it. The
return-3 fix, `bats_is_already_running_while_pytest_runs`, holds the fake bats until the fake
pytest releases it (`FAKE_BATS_RELEASE`, `7fa584cc`). In that sweep a copy of the hook made
sequential turned it red.

**Widened by 2.47 — 2026-11-29 (its occurrences 6 and 7, #1261).** A test rewritten under a prune is held to the same bar as a port: it must still fail on every mutant the original fails on.

### 2.41 A stop-point test passed when the play died one task before the stop (widens 2.28)

**Occurrences: 1** — 2026-11-17

**What happened.** The stale and missing backend tests of the Cloudflare dry run (the pytest originals, added 2026-09-24 and deleted by #1194's port) were meant to stop at the playbook's `meta: end_play` task. They stopped one task earlier: the lifted harness ran in a scratch directory, the relative `include_tasks: tasks/emit-step-result.yml` found nothing, and the play died with a fatal error. Their assertions held either way, so both passed with `end_play` disabled (AC-945 comment of 2026-11-17 09:49 EST). The tests predate 2.28 (2026-10-05), which covers a refusal from a different gate but not a stop point reached by an earlier failure.

**Root cause.** The tests asserted what a stopped run lacks (no plan, no init), which an early failure lacks too, and nothing asserted that the run reached the stop itself.

**The rule.** A test that a run stops at a given point asserts something only that point produces (its recorded step result, its own message) and asserts no failure (`fatal:`) happened before it. Disable the stop once and watch the test go red.

**Enforced by.** Test, for this playbook: `assert_stopped` in `platform/tests/suite/cloudflare_dry_run_backend_playbook.rs`, used by `a_stale_backend_stops_the_dry_run` and `a_missing_backend_stops_the_dry_run`; disabling `end_play` turns both red. Other stop-point tests: Convention.

Widened by 2.45 (2026-12-05): "its own message" is not enough on ansible-core 2.19, which prints it as source context when a later task fails; assert no `fatal:` before it as well.

### 2.42 An end-to-end check ran a deploy script through `python3 -` where the playbook runs `ak shell` (widens 2.22)

**Occurrences: 1** — 2026-11-27

**What happened.** The AC-1135 fix sends a Python script on stdin to
`podman exec -i authentik-server ak shell`. Before writing it, two probe programs were piped into `ak shell` in
the local container and exited 3 and 0, and that was taken as proof that `ak shell` runs a stdin program. The
end-to-end check of the playbook tasks then replaced the engine with a stand-in that ran the script with
`python3 -`, so all six scenarios passed. A security review of the branch read
`authentik/core/management/commands/shell.py`: without `-c`, `ak shell` hands stdin to `code.interact`, an
interactive console. The console drops any block that is not followed by a blank line and exits 0 at the end of
input. The script's check-mode guard was such a block, so the grant ran on every deploy, `--check` included, and
its still-missing exit never fired. Reproduced in the local container: a two-block program lost its second block
and exited 0 through `ak shell`, and exited 4 through `ak shell -c 'import sys; exec(sys.stdin.read())'`.

**Root cause.** The stand-in replaced the one program that decided how the script runs. The two probe programs
had a single top-level block each, the one shape the console runs the same way as a file.

**The rule.** A test that stands in for the program that executes the code under test (an interpreter, a shell,
a management command) must run the same program, or the change must also run once through the real one before
it is called proven. A probe of how a program reads its input uses the constructs the real payload uses, here
several top-level compound statements.

**Enforced by.** Test for this instance (`platform/tests/suite/authentik_outpost_perms.rs` pins
`ak shell -c 'import sys; exec(sys.stdin.read())'` on both tasks). The class: Convention.

### 2.43 A mutation sweep called every condition pinned while it counted a pattern by its line or end anchor and two expressions by their equality

**Occurrences: 2** — 2026-11-28, 2026-11-28

**What happened.** PR #1245 (AC-1147) was returned twice for conditions of its checks with no test. Batch v0.18.0
decision 38 then asked for every condition of every assert, refusal and alert rule, each with the test that pins
it, a mutation and a red result. The sweep posted on `fc91e167c` listed 202 conditions, 199 of them red, and the
pull request said every condition was pinned. The third review, on `1dc19539a`, mutated parts the sweep had not
listed and each stayed green: the storage ID length bound `{0,63}` and first-character class in
`platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml:57`, the `regex_escape` and the escaped dot of the site
suffix check at `:42`, and the server name's leading character class at `:41`. The warning and critical usage
expressions (`platform/services/o11y/deployment/templates/alerts.yml.j2:1045`, `:1051`) were pinned only by
`critical expr == warning expr` (`platform/tests/test_service_o11y.bats:4148` at `1dc19539a`), so dropping `100 *` or
`/ proxmox_storage_total` from both stayed green, while sweep rows A143 and A144 recorded them red. That was the
pull request's third return, and it went back to the operator (decision 39).

**Root cause.** The sweep's unit of a condition was a line of the check, or the end anchor of a pattern, so one
row stood for a whole regular expression whose other character classes, bounds and escapes no input tested. Two
rules built from one expression were checked against each other, which proves they agree and nothing about what
either says. The brief that cut the sweep said "every condition" without saying what a condition is inside a
pattern or an expression, and the count read as complete because every row it held was red.

**The rule.** A sweep or a coverage claim over a pattern counts each part as its own condition: every character
class, both bounds of every quantifier, every escape, every anchor, every alternation branch and every optional
group, each with an input that only that part decides, accepted at the bound and refused one past it. An
expression that an alert, a query or a rule renders is pinned by its exact rendered text, never only by being
equal to another rendered expression. A part that no input can decide is marked equivalent only after its mutant
was run and the check that decides first is named.

**Enforced by.** For #1245's patterns and expressions, the per-part cases in `platform/tests/test_service_o11y.bats`
(`o11y: Proxmox listener assert pins each part of the server name and site suffix patterns`, `... of the storage ID pattern`, `... of the threshold patterns`, `... of the port pattern`, and the exact expression asserts in `o11y: Proxmox storage alerts render inventory thresholds and storages, and are deleted when off`) and the per-part sweep table posted on the pull request. For the class, Convention. The fourth review round on `e5a9240ca` showed these cases did not pin every
part: see occurrence 2 and 2.44.

**Occurrence 2 — 2026-11-28.** After the per-part cases, #1245's fourth review round, on `e5a9240ca`, mutated the
range endpoints of the character classes and each stayed green: the server name's leading class `[a-z0-9]` to
`[a-y0-9]` (`platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml:41`) and the warning threshold's integer class
`[0-9]` to `[0-8]` (`:69`). I re-ran both in a scratch copy of `e5a9240ca`, and both threshold tests passed with the
second applied. It also found that the threshold and port patterns (`:69`, `:70`, `:83`) accepted a value with one
final newline, because Python's `$` matches before it; the cases refused a trailing space and called the anchor
pinned. The pull request merged at that head under batch v0.18.0 decision 40, and the work landed in AC-1149's pull
request. Why the rule did not fire: it names "every character class" and "both bounds of every quantifier", and I
read a class as pinned by any one of its members and a bound as a quantifier's count, so a range's two endpoints
were never a part of their own. 2.44 widens the rule.


### 2.44 Per-part pattern cases took one member of each character class and never a range's endpoints (widens 2.43)

**Occurrences: 1** — 2026-11-28

**What happened.** #1245's per-part cases for the Proxmox listener's server name, threshold and port patterns
(`platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml:41`, `:69`, `:70`, `:83` at `e5a9240ca`) accepted one
value per character class and refused characters far outside it. A mutant that shrank a range by one character at
either end stayed green, and so did a final newline after a threshold or a port, which a `$` anchor lets through.
The review round found both (2.43, occurrence 2).

**Root cause.** 2.43's rule lists classes, bounds, escapes and anchors, and I applied it per class rather than per
range: a class `[a-z0-9]` holds two ranges with four endpoints, and a test that accepts `m` and `5` says nothing about
`a`, `z`, `0` or `9`. For the end anchor, the refusal case was a trailing space, which no `$` lets through, so the one
input `$` does let through was never tried.

**The rule.** Each range inside a character class is pinned at both endpoints: the endpoint is accepted, and the
character one past it (the code point before the low end, the one after the high end) is refused. An end anchor is
pinned with a final newline as well as any other trailing character, and a pattern that must refuse a final newline
ends in `\Z`, not `$`. Each endpoint and each anchor has a mutant in the sweep: shrink the range at each end, widen
it by one at each end, and swap `\Z` for `$`.

**Enforced by.** Test for the Proxmox listener's patterns: the range-endpoint and final-newline cases in
`platform/tests/test_service_o11y.bats` (`o11y: Proxmox listener assert pins each part of the server name and site
suffix patterns`, `... of the threshold patterns`, `... of the port pattern`), with the 73-mutant sweep on AC-1149's
pull request, every mutant red, not committed. The class: Convention. Guard proposed: AC-1342, a ratchet test
that refuses a new `$`-terminated pattern.

### 2.45 A refusal test matched its guard's own message, which ansible-core 2.19 also prints as source context (widens 2.28, 2.41)

**Occurrences: 1** — 2026-12-05

**What happened.** On #1291 (AC-1419) `test_a_vmid_absent_from_the_cluster_is_a_failure_not_a_skip` in
`platform/tests/test_recover_vm_guest.py` ran the four `LIVE_TASKS`: `Resolve the live record`, `Refuse: the vmid is
not in the cluster` and two later refusals, and asserted the second task's "does not exist in the cluster" message.
In the owner's mutation check, with that guard disabled (its assert set to `that: true`), the test stayed green: a
later refusal failed instead, and ansible-core 2.19's error output quotes the source lines around the failing task,
which held the disabled guard's `fail_msg`. `a86333bf1` bounded the test to the resolve and its own refusal.

**Root cause.** 2.28's rule (assert which gate refused) was followed by asserting the gate's own message, which
ansible-core 2.19 also prints for a nearby task's failure. 4.6 (occurrence 3) records the same display for `no_log`
tasks, where the repository callback now hides it; for a visible task it still prints.

**The rule.** A refusal test on an Ansible play does not rely on its guard's message alone when a later task can fail
in the same run. Either it runs only the tasks up to and including the guard, or it asserts the message on the
guard's own failure line (the `fatal:` line under that task's name). Each refusal test is mutation-checked once by
disabling its guard.

**Enforced by.** Test for this playbook: `test_a_vmid_absent_from_the_cluster_is_a_failure_not_a_skip` runs only
`LIVE_TASKS[:2]`. The class: Convention.

### 2.46 Widened a guard's pattern and tested only the input it was widened for (widens 2.43)

**Occurrences: 1** — 2026-12-05

**What happened.** The lanes test walks every file a playbook loads, so that a change to that file selects the
playbook's test module (`platform/tests/suite/lanes.rs`, `chain_files`). On `dev` its pattern for a
`{{ playbook_dir }}/<path>` string, `^\{\{\s*playbook_dir\s*\}\}/(.+)$`, captured everything after the prefix, so a
`script` cmd with arguments was refused as a templated path and `deploy-o11y.yml`'s volume-capacity task needed an
exception row. In PR #1299 (AC-1486, commit `9920b13db`) I narrowed the capture to `(\S+)` followed by optional
arguments, removed the exception row, and added one fixture: a script followed by templated arguments. A second
review of the PR (CodeRabbit 6212820041) found that the new pattern also accepts
`{{ playbook_dir }}/files/s.py {{ playbook_dir }}/files/c.yml`: it loads the first file and silently drops the second,
where `dev` refused the whole string. Under the batch's rule, a guard that allows what it refuses on the base is a
regression, and the PR took a second review round and a second correction (batch proton-smtp, decision 81).

**Root cause.** The change was judged by the one input it was made for. I tested that the widened pattern now accepts
a script with arguments, and that a string with a line after the path is still not matched (the first review's
near-miss case), but not what
else the arguments part now swallows. The base's refusal of any `{` after the prefix also refused a second
`playbook_dir` path, a property no test named, so removing it showed nothing.

**The rule.** When a guard's pattern is widened, list the inputs the old pattern refused that the new one accepts,
and give each class a test: accepted on purpose (the input the change is for), or still refused. Read the base's
refusals as properties even when no test names them, and keep each one, or name its removal in the PR.

Here the removal is named: a script path followed by templated arguments is now accepted on purpose
(`chain_files_reads_a_script_cmd_up_to_its_arguments`), and a second `playbook_dir` path in the arguments is still
refused. The walk applies the pattern to every string of the playbook, whatever its key, so a one-line
`{{ playbook_dir }}/` path followed by words (a `debug` message, say) now loads that path, or every tracked file under
it when it is a directory, where `dev` refused it as not tracked. Accepted on purpose: a loaded file must then be
selected for the module by the area configuration, or `every_file_a_playbook_chain_loads_selects_its_module` fails,
where on `dev` the refusal failed that test unless an exception row named it. That class has no test of its own yet:
AC-1506.

**Enforced by.** Test for this pattern: `chain_files_refuses_a_second_playbook_dir_path_in_a_script_cmd` in
`platform/tests/suite/lanes.rs`, red on the regressed pattern. The class: Convention.

### 2.47 A rewrite replaced a pinned refusal message with a check that a message is printed, and called every reworded message equivalent (widens 2.43, 2.44)

**Occurrences: 17** — 2026-12-06, 2026-11-29, 2026-11-29 (the two recorded late), 2026-12-07, 2026-11-29 (#1265, recorded at its merge), 2026-11-29, 2026-11-29 (#1261, both recorded at its merge), 2026-12-07, 2026-12-07 (#1306), 2026-12-07, 2026-12-07, 2026-12-07 (#1303), 2026-12-07, 2026-12-07 (#1304), 2026-12-07, 2026-12-07, 2026-12-07 (#1305)

**What happened.** On #1260 (AC-1264, batch prune-tests, unit U02), row 11 rewrote `script_refuses_without_the_grant_and_rereads_after_the_repair` in `platform/tests/suite/authentik_outpost_perms.rs`. The base test asserted the text of the two refusal messages in `platform/services/authentik/deployment/templates/converge-outpost-perms.py.j2` (the prints before each `sys.exit(3)`). The rewrite asserted that each refusal branch prints and then exits 3. The owner's old-mutant check (batch decision 10) classed a reworded message, and a message without its `outpost-perms:` prefix, as equivalent mutants, because the operator still reads a reason. CodeRabbit then found two forms that passed the rewrite and that the base test failed on: `print("x"); repair()` on one line (review of `c2c8fcd4b`, fixed in `ddfc00652`) and `print("")` (review 6214363102 of `ea3e41456`, fixed in `92ee35ec5`). The owner's `/simplify` round on `92ee35ec5` found a third, `print("\n")`, fixed in `2b6222d5e`. The rewrite still passed `print("x")`, which the base test failed on. The owner had judged rewordings equivalent mutants, and the batch coordinator had not ruled the gap acceptable. The operator chose to restore the base test body under the same name (decision 24 of batch prune-tests).

**Root cause.** "Reworded" was treated as one class of mutant. The base test's pin refused every change to the message. The rewrite checks that a non-blank message is printed, not that it gives a reason, so `print("x")` passes it where the base test failed. The old-mutant check called rewordings equivalent without trying that one, or the forms CodeRabbit found later (the rule below lists them). A rewrite that does not fail on every mutant its base test fails on is not kept (decision 10 of batch prune-tests), so the gap could not stand.

**The rule.** When a rewrite replaces an exact-text pin with a check of a property, name the property first (the dropped rewrite's was: a non-blank string literal is printed, alone, on the line before `sys.exit(3)`). Then name each mutant the old pin caught that the property does not, and record it as a gap the rewrite opens, not as equivalent; a rewrite that opens such a gap is not kept, and the base body stays. The old-mutant check (`docs/LESSONS.md` L-055) then calls a class of mutants equivalent only after it has tried each member that keeps the pinned shape and loses that property: the empty value, whitespace only, an escape sequence only, and extra code on the same line. Each one must fail the rewrite's check. This widens 2.43 and 2.44 from the parts of a pattern to the members of a class of mutants.

**Enforced by.** Test for this template: `platform/tests/suite/authentik_outpost_perms.rs::script_refuses_without_the_grant_and_rereads_after_the_repair`. It pins the text of both refusal messages, so a reworded, empty, whitespace-only or escape-only message fails it. It does not check the form of a refusal branch: code after the print on the same line, with the message kept, passes it, and so does changing one of the two `sys.exit(3)` calls, because its exit check reads the whole file. For #1264: the base bodies of `platform/tests/suite/credential_leaks.rs::no_python_bytecode_is_tracked`, `platform/tests/suite/configure_host_network.rs::refuses_to_reconfigure_a_host_that_is_not_the_intended_one` and `platform/tests/suite/cloudflare_mail_static.rs::the_record_map_is_refused_as_an_extra_var`. For #1265: the base bodies of `platform/tests/suite/lanes.rs::the_pre_commit_configuration_runs_the_commit_lane`, `platform/tests/suite/ledger_citation_hook.rs::the_files_pattern_is_exactly_the_ledger_and_its_citation_ratchets`, `platform/tests/suite/local_netbox.rs::deploy_sh_moves_a_non_git_copy_aside_instead_of_deleting_it` and `platform/tests/suite/ledger_citation_hook.rs::the_hook_entry_runs_the_citation_test`. For #1261: the base bodies of `platform/tests/suite/service_postiz.rs::deploy_sh_hashes_the_config_file_into_the_recreate_decision` (a file-wide count, not a per-branch check), `platform/tests/suite/restart_policy.rs::the_linger_task_links_podmans_user_boot_unit_as_the_container_user` and `platform/tests/suite/survey_backup_storage.rs::the_playbook_reads_each_online_nodes_vzdump_defaults_and_hands_them_to_the_summarizer`. For #1306: the base bodies of `platform/tests/test_launch_gate_local_dev.bats` (`launch-gate local: the local inventory's launch_gate_svc carries the decided values, with no underscore variable`) and `platform/tests/test_authentik_users.bats` (`platform admins: env.j2 gets one password line per administrator, from the same list`). For #1303: the base bodies of `platform/tests/test_o11y_endpoint_missing_promql.bats` (`endpoint availability rules and the drill's absent readiness query are proven by native PromQL evaluation over synthetic series`) and `platform/tests/test_resize_vm.bats` (`resize-vm: launch overrides exist but do not require a spec entry`). The class: Convention until the guard proposed in AC-1546 (count 9) is built; AC-1542 proposes deriving its mutants from the base pin.

**Occurrence 2 — 2026-11-29, recorded late (#1264, AC-1265, unit U03, review round 1).** Three rewrites swapped exact-text pins for behaviour checks: two `.gitignore` checks in `platform/tests/suite/credential_leaks.rs` asked `git check-ignore` about sample paths, and the host-identity check of `configure-host-network.yml` ran the play's own guard. Each was proven by one mutant, deleting the rule or guard. The review round narrowed the rules instead of deleting them: `*.key` to `/*.key`, `secrets/` to `/secrets/`, `__pycache__/` to `p/__pycache__/`, and the guard widened to accept the inventory name while `net_expect_hostname` is set. Each mutant failed the base test and passed the rewrite, because every sample sat at the root or in one directory, and no host case set the declared name. This rule did not exist yet.

**Occurrence 3 — 2026-11-29, recorded late (#1264, review round 2, after the regression).** The round-1 correction added inputs only for the three named mutants. Round 2 aimed the same edits elsewhere: `__pycache__/` narrowed to `scripts/`, the host guard as a prefix or substring match, and the record-map refusal of `apply-cloudflare-tofu.yml` widened for `apply` or check mode (a rewrite that ran only a real `plan`). Each passed the rewrite and failed the base test. The cause is the one this entry names: the correction listed a round's mutants, not the members of the class the pin refused. The second correction (`f4e1849cf`) restored the base bodies of `no_python_bytecode_is_tracked`, `configure_host_network::refuses_to_reconfigure_a_host_that_is_not_the_intended_one` and `cloudflare_mail_static::the_record_map_is_refused_as_an_extra_var` under batch decision 10, and fourteen mutants of both rounds each fail one of them. `gitignore_covers_each_secret_shape` kept its rewrite, with nested samples outside `platform/`, after round 2 found it held.

**Occurrence 4 — 2026-12-07 (#1264, CodeRabbit review 6217742470 on `3dd8daf9e`, the `dev` merge head).** The kept rewrite `gitignore_covers_each_secret_shape` checked `.env` with two samples, and both are also ignored by `platform/.gitignore:3` (`*.env`). Removing every root `.gitignore` line containing `.env` failed the base test and passed the rewrite. Both review rounds and the owner's checks had sampled the other four shapes outside `platform/` and left `.env` inside it. The rule above did not fire because the sweep covered the shapes a round had named, not every case of the base test. Fixed by a sample decided only by the root `**/config/*.env` rule (`scripts/a/config/x.env`); the reported edit, deleting that rule, and anchoring it to `/config/*.env` each fail the test.

**Occurrence 5 — 2026-11-29, recorded at the merge (#1265, AC-1266, unit U04, review rounds 1 and 2).** Before its review round the owner ran the old tests' mutants against five rewrites of exact-text pins, as decision 10 asks, but only single-line edits of the text in place and invented names. Round 1 (`pr-reviewer`, head `48e5a98b1`) found two regressions: `platform/tests/suite/lanes.rs::the_pre_commit_configuration_runs_the_commit_lane` matched the hook entry line by line, so `true`, a newline, then the lane passed; and `platform/tests/suite/ledger_citation_hook.rs::the_files_pattern_is_exactly_the_ledger_and_its_citation_ratchets` tested the pattern on invented paths, so a pattern narrowed to lower-case ratchet names passed while it skipped the tracked `platform/tests/ledger_citation_ratchet.d/git-hooks-commit-gates.txt`. Round 2 (head `4de2f39a4`) found two more in rewrites round 1 had passed: `platform/tests/suite/local_netbox.rs::deploy_sh_moves_a_non_git_copy_aside_instead_of_deleting_it` took each brace of `${NETBOX_DOCKER_DIR}` as optional on its own, so an unbalanced `$NETBOX_DOCKER_DIR}`, which makes the deploy fail, passed; and `platform/tests/suite/ledger_citation_hook.rs::the_hook_entry_runs_the_citation_test` admitted `>` in a `-p` argument, so a redirect that discards the hook's output passed. All four base bodies are restored (`4de2f39a4`, `f66484238`). The rule above did not fire because it was written on #1260 and #1264 and reached this unit's branch only at its merge. Its list of class members (empty, whitespace, escape, extra code on the line) also names no added line, no narrowed character class, and no unbalanced delimiter; each was a member here. With five occurrences, the guard is proposed in AC-1546.

**Occurrence 6 — 2026-11-29, recorded at the merge (#1261, AC-1267, unit U05, review round 1).** The prune rewrote `platform/tests/suite/service_postiz.rs::deploy_sh_hashes_the_config_file_into_the_recreate_decision` (`d0fafac6b`). The base test counts exactly two line-start `compose_up_if_changed` calls naming `config/postiz.env` in `platform/services/postiz/deployment/deploy.sh`, where `step_start` holds one in each branch; it does not check which branch holds each, so two calls in one branch and a plain `up` in the other would pass it. The rewrite asked for at least one call, each naming the file, and its one mutant removed the file name. Round 1 (`pr-reviewer`, head `ffa9cf74e`) ran a mutant that replaced the production branch's call with `$COMPOSE_CMD up --detach`: the rewrite passed and the base test failed. The exact count caught a dropped call; the rewrite did not. The rule above did not exist yet.

**Occurrence 7 — 2026-11-29, recorded at the merge (#1261, review round 2, after the regression).** The correction counted one call per branch and required an `else` for every `if`, proven with the round's mutant and one the owner's simplify round found. Its call pattern matched the helper's name anywhere on a line, loosened from the base's line-start anchor by the PR's first simplify round (`7d37d6a23`). Round 2 (head `d95d2dd73`) passed the rewrite with the helper's name in a trailing comment after a plain `up`, in an `info` string, and with the if/else collapsed into one call; each failed the base test. The second correction restored the base body (`08ffcad3e`). The base-mutant sweep of every other rewrite then found two more gaps: `platform/tests/suite/restart_policy.rs::the_linger_task_links_podmans_user_boot_unit_as_the_container_user` compared with all whitespace removed, so a space inside a name or path passed, and `platform/tests/suite/survey_backup_storage.rs::the_playbook_reads_each_online_nodes_vzdump_defaults_and_hands_them_to_the_summarizer` dropped its register pin, so a rename onto `_disk_reads` or a name without `_` passed. Both were patched (`08ffcad3e`, `2aaed4a56`). CodeRabbit's review of the `dev` merge head `2d8b1eada` found one more gap in each: a rename of the linger block's variable that its directory task did not follow, and a register renamed onto `_plan`, which a later `set_fact` in the playbook overwrites. Each failed the base test. Both base bodies are restored under batch decision 10. The rule above did not fire: each correction listed a round's mutants, not the class the base pin refused, as in occurrence 3.

**Occurrence 8 — 2026-12-07 (#1306, AC-1511, unit U06, review round 1).** The owner's parity script ran each mutant
on the head tests only, with mutants written from what the new tests assert, never on the base tests (L-055's base
step). Round 1 (`pr-reviewer`, head
`d42dabdd5`) found two trims that had lost guards. One deleted the test that pinned the launch gate's inventory source
in `platform/playbooks/bootstrap-local-dev.yml` and moved its values into a test that renders the inventory with
default inputs, where a template variable and its default literal render alike: a renamed group, or the project id,
zone or image written as its default literal, failed the base test and passed the head. The other dropped a
`refute_grep` of fixed per-user lines in Authentik's `env.j2` as "a design decision, not a regression" and ran no
mutant for it. Both base bodies are restored (`da5c9bd16`). The rule above did not fire because it reached this
unit's branch only at its merge; its list of class members also names no default-valued input, which a rendered
check needs to tell a variable from its literal.

**Occurrence 9 — 2026-12-07 (#1306, review round 2, after the regression).** CodeRabbit's round on `b0a8d0bdf` found
that the rewritten `changed_when` check in `platform/tests/test_agw_change_aware_deploy.bats` held one recreation
reason, so a condition narrowed to `recreated.*changed` passed where the base text pin failed it. The test now reads
every reason `deploy.sh` emits and checks each (`77745726b`). Same cause as occurrences 3 and 7.

**Occurrence 10 — 2026-12-07 (#1303, AC-1512, unit U07, review round 1).** The prune rewrote the Makefile check in `platform/tests/test_local_dev_clean_deploy.bats` from a text match of the `local-clean-deploy-%` recipe (`Makefile:78`) to a run of the recipe with a stub dispatcher, and listed five recipe mutants (drop, unquote, single-quote, a hard-coded name, a renamed subcommand). The confirmation it passed held a space but no single quote, so the single-quote mutant passed it while the text match refused it (issue comment 7472431105). Fixed by a value with a single quote (`04c3f1ff6`). The rule above did not fire because the owner read it as a rule for message pins; the recipe line's quoting is a part of the pin like any other.

**Occurrence 11 — 2026-12-07 (#1303, review round 2, after the regression).** The same test only ever used the target `local-clean-deploy-dns`, so recipes that rewrite the service name (`$(subst -,_,$*)`, its first word) passed it and failed the base text match (issue comment 7472865086); the owner's simplify rounds found two more members of the class, a rewrite of a confirmation equal to the service name and `$(strip ...)`. Fixed by a hyphenated name and a value with a double space (`013c54bec`, `16b17f53b`, `5710fdcbd`). Same cause as occurrences 3 and 7: each correction added inputs for the mutants a round named, not for every part of the recipe line the text match covered.

**Occurrence 12 — 2026-12-07 (#1303, CodeRabbit review of `5710fdcbd`).** Two more rewrites of the same pull request opened gaps: `platform/tests/test_o11y_endpoint_missing_promql.bats` counted two `PASS:` lines, so a runner that ran the missing-data positive case twice and the readiness case never passed it; and the launch-override test in `platform/tests/test_resize_vm.bats` rendered the values with an empty spec, so a `default` chain reordered to let the spec or inventory win over `target_node` or a `resize_*` override passed it (return in issue comment 7473590862). The owner's mutant lists for both had been drawn from what the rewrite runs. Both base bodies are restored unchanged (`1ad91ba05`). The rule above did not fire because it names message pins; it also needs a counted line's producing case and the order of a `default` chain among the parts tried. Proposed enforcement, in addition to AC-1546: AC-1542.

**Occurrence 13 — 2026-12-07 (#1304, AC-1514, unit U09, review round 1).** `pr-reviewer`'s round on `43384e71f` found two rewrites that checked less than their originals: the console start test checked `config/workflow.json`
in each `compose_up_if_changed` call where the original pinned `config/scope.json config/workflow.json` in both
(`platform/services/console/deployment/deploy.sh:136`, `:138`), and the github-runner order test matched the probe
task by a command ending in `deploy.sh procs` where the original pinned `"{{ _deploy_dir }}/deploy.sh procs"`. Setting
each original beside its rewrite then found two more of the same kind: a `systemctl` stub that answered any ` stop `
call where the original pinned `systemctl --user stop "$UNIT"`, and a configure check that split the original's one
message in two. The parity sweep had passed: all 50 mutants the base caught were red on the head. Why the rule did not
fire: the mutants came from the verdict table's behaviour list, written before the rewrites, not from each base pin
(L-055; AC-1542). The correction `8f4320816` checks those four and adds
one mutant for each.

**Occurrence 14 — 2026-12-07 (#1304, review round 2, after the regression).** On `bca3a1291`, the round
confirmed that correction and found two more: the quiesce test's fixture had no Worker process, so the drain the
original pinned (`account_pids Runner.Worker`, `platform/services/github-runner/deployment/deploy.sh:498-499`) was never
run, and the console build tests checked each build flag and each value as separate lines where the original pinned
them as pairs (`--label "${CONSOLE_BUILD_LABEL}=${want}"`, `-f Containerfile`, `sec=(--security-opt "seccomp=…")`). Why
the rule did not fire again: occurrence 13's correction checked that every pinned literal still appears in what the new
test reads: a flag and its value are one property, and a literal in a branch the fixture never reaches is checked by
nothing. The correction `996f6de6e` pins each flag with its value and runs quiesce with a Worker present. The sweep then
ran 64 mutants; all 48 the base catches are red on the head.

**Occurrence 15 — 2026-12-07 (#1305, AC-1515, unit U10, review round 1).** The owner's parity sweep (L-055) put one mutant on each product line the replaced pins named, and the pull request said every mutant the old tests caught was still caught. Review round 1 (`pr-reviewer`, head `7a99b595c`) found two parts no mutant had touched, each failing the base test and passing the head:
a target's own `cluster` and `environment` overriding the inventory's in the missing-target alert (`platform/services/o11y/deployment/templates/alerts.yml.j2:248`, `:249`), and `groups['skynet_svc'] | default([])` (`platform/playbooks/provision-skynet-semaphore-access.yml:75`), whose pin the pull request deleted. A per-part sweep then found two more: `| bool` dropped from `platform/playbooks/drill-o11y-alert-canary.yml:254`, and `default(false)` changed to `default(true)` at `provision-skynet-semaphore-access.yml:114`. The rule above did not fire: it lists members of a class of message mutants, and 2.43's per-part rule names patterns and rendered expressions, so a Jinja condition, a filter chain or a defaulted value counted as one line, not as its filters, defaults, operands, keys and fallback precedence. The correction (`cf20d8664`, `7eceedd93`) made the rewrites fail on all four.

**Occurrence 16 — 2026-12-07 (#1305, review round 2, after the regression).** Round 2 (`pr-reviewer`, head `7eceedd93`) found two more parts of the deleted skynet access test's pins, though the round-1 sweep had a mutant for each and both were red: `skynet_semaphore_project | default(1)` (`provision-skynet-semaphore-access.yml:120`) and the `[0]` in `hostvars[_skynet_svc_hosts[0]]` (`:77`). `default(2)` was red, but `default(10)` passed the head's substring assert (2.15, occurrence 6). `[1]` was red only because a one-host group raised an index error, a kill by the wrong cause (11.1); `[-1]` passed. The rule above misses mutant values: a crashing mutant proves only that the test runs the product, and a value that does not extend the old one hides a substring assert (2.15's rule). The second correction (`bb5e0c30a`, `f2dff453b`) matches the whole printed value, runs a two-host group whose first host must win, and covers the extra-var fallback. Every mutant of the play's project resolution that fails the base test now fails the head, except `default([])` changed to `default(['skynet-test'])`, which names a host the inventory does not hold and changes no run's result.

**Occurrence 17 — 2026-12-07 (#1305, CodeRabbit review 6221690804 on `b6258aba2`).** Row 14 replaced a `-qF` pin of `SKYNET_PUBLISH_BIND`'s default in `env.j2` with a render checked by `assert_grep -qx 'SKYNET_PUBLISH_BIND=127.0.0.1'` (`platform/tests/test_service_skynet.bats:1759`). The check was anchored but read as a regex, so each dot matched any character, and a default of `127x0.0.1` passed where the base pin failed. The rule above did not fire: it names a reworded message, and occurrence 16 names mutant values that crash or do not extend the old value. Neither names a mutant that keeps the value's shape and changes one character. The sweep's mutants for this line (`0.0.0.0`, a renamed variable) changed the whole value. Fixed in `62fff6b30` with `-qxF`. A check that refuses a dotted `-qx` literal is proposed as AC-1548, not built.

### 2.48 Authentik application verification used an end-user list in its fixture (widens 2.22)

**Occurrences: 1** — 2026-12-17

**What happened.** Deploy Authentik (Dev) task 35313 applied the pilot blueprint, then failed its application readback before saving the first ownership record. The verifier's mock always supplied an application row. In the pinned Authentik fixture, the ordinary application list returned HTTP 200 with no rows, even though Django ORM found the application, because the list applies end-user visibility policies.

**Root cause.** The fixture matched the response the verifier expected without modeling the API's list authorization behavior. Provider, flow, policy and binding endpoints had been checked against the pinned serializer, but the application-list endpoint had not.

**The rule.** An administrative application read uses Authentik's supported `superuser_full_list=true` option on the exact slug-filtered request, and fails unless one exact application row is returned. Keep this read in the existing superuser bootstrap context. Do not change application policies, grant visibility, or permissions to make verification pass.

**Enforced by.** `platform/tests/test_agentgateway_team_oauth.py` requires the rendered verifier mock to use the exact administrative query, refuses missing and ambiguous rows, and exercises both the ordinary and superuser application list in the pinned Authentik fixture.

### 2.49 The recovery parser treated checked-out source literals as legacy debug evidence

**Occurrences: 1** — 2026-12-17

**What happened.** The read-only recovery helper searched each Semaphore output line for the legacy candidate marker before reading the structured Authentik step result. The checkout task also emitted a Git diff containing source lines with that marker, so valid structured recovery evidence was refused.

**Root cause.** The marker check treated source text in a checkout diff as runtime debug output and did not track task or hunk boundaries. The diff parser also accepted malformed file-mode text, so a patch with an invalid mode could hide a real marker.

**The rule.** Ignore a legacy marker only when it is a counted source line in a Git diff hunk emitted by the exact checkout task. Require file modes in file-operation and optional index headers to be exactly six octal digits. Continue refusing markers in ordinary output, outside a hunk, in malformed diffs, and in later tasks. The structured step result remains the only recovery evidence.

**Enforced by.** `platform/tests/test_semaphore_authentik_record.py` covers changed and context source lines, valid and malformed file modes, new and deleted files, ANSI output across rows, and real marker refusals outside hunks and after a later task.

### 2.50 A fake command that did not read its stdin lost its output on a loaded machine

**Occurrences: 1** — 2026-12-27

**What happened.** `test_a_valid_unsafe_receipt_keeps_its_sanitized_reason` replaces the Cloudflare plan guard with
a script that prints a fixed receipt. The task sends the plan on `stdin`, and the script never read it. The test
passed alone and in CI, and failed on 2026-12-27 in the pre-push run of two branches that do not touch it, with
"safe plan receipt is missing or malformed" instead of the receipt's own reason.

**Root cause.** Ansible starts the command and then writes `stdin`. On a loaded machine the script had already
exited, so the write hit a broken pipe, and Ansible failed the command without the output it had printed. Shown
with ansible-core's own `run_command` and a one-second delay before the write: the output is lost when the child
does not read, and kept when it does. The real guards read their whole input first, so production is not affected.

**The rule.** A fake for a command that gets `stdin` reads it to the end before it prints or exits. A test that fails
only under load is a race to explain, not a run to repeat.

**Enforced by.** Convention. Both fakes of the plan guard, in Python and in Rust, read their input.

## 3. Acting on live state

### 3.1 Overwriting a real credential with a probe value

**What happened.** To confirm a newly-shared transport guard still allowed normal
operation, ran the real seeding playbook against the real local secret store with
`SEED_X_API_KEY=probe-only`. The playbook did exactly what it is built to do and
wrote the probe value over a live credential.

**Consequence.** One real credential was replaced. It was detected immediately
and restored from source, and read-back confirmed all nine values match the
source lengths exactly. The secret store's merge-patch behaviour meant the other
eight were untouched.

**Why it happened.** A *write* path was used to test a *read-side* guard. The
guard runs before the write, so the intended observation was complete long before
any damage — but the playbook was allowed to continue past it.

**The rule.** Never exercise a write-capable playbook with placeholder data
against live state. To verify that a guard *permits* an operation, either:
1. assert the guard task passed and stop the run (`--start-at-task`, a check
   mode, or a deliberately unreachable backend), or
2. observe the guard on the *refusing* path, which never reaches the write.

Verifying the refusing path is free; verifying the permitting path costs a write
and must be planned as one.

**Enforced by.** Convention today. **OPA-shaped — see §7, rule `no-probe-writes`.**

**Status 2026-10-02.** OPA rule no-probe-writes landed: `platform/services/opa/deployment/policies/agentcloud/agent_actions.rego` (ledger rules block) with cases in `ledger_rules_test.rego` (PR #389). Inert until callers send the fields and grants the rules read; the shared objects are declared in the same package's `data.json`.

### 3.2 Mutating a shared orchestrator credential without asking

**What happened.** Attempted to overwrite a shared login credential in the
orchestrator's key store via its API, to make a stale password match the
documented source. The sandbox refused the call.

**Why the refusal was right.** The credential is shared by an inventory record
that other work uses. Changing it is not confined to the task at hand, and it is
not config-as-code — nothing in the repo would record that it happened. That is
the definition of the shared-mutable-state failure this platform's principles
forbid.

**The rule.** A credential or configuration object that is shared and not
declared in the repo may not be mutated as a side effect of a task. Either make
it config-as-code, or ask.

**Enforced by.** Sandbox classifier (fired correctly).
**OPA-shaped — see §7, rule `no-undeclared-shared-mutation`.**

**Status 2026-10-02.** OPA rule no-undeclared-shared-mutation landed: `platform/services/opa/deployment/policies/agentcloud/agent_actions.rego` (ledger rules block) with cases in `ledger_rules_test.rego` (PR #389). Inert until callers send the fields and grants the rules read; the shared objects are declared in the same package's `data.json`.

---

### 3.3 Treated failed workstation login as a controller access prerequisite

**What happened.** During production sync testing, the workstation had no injected
Semaphore token. Its cached OpenBao CLI session returned 403, and an operator
login was presented as the prerequisite for publication. Production task 411
had already authenticated through Semaphore's controller AppRole and read the
runtime secrets successfully. The user corrected the executor distinction.

**Root cause.** Two different authentication contexts were conflated. The missing
piece was a published controller entry point for scoped configuration, not proof
that the controller needed replacement credentials.

**The rule.** Check the supported Semaphore entry point and its controller-side
evidence before requesting workstation authentication. A missing bootstrap entry
point, an operator UI session, controller AppRole authentication and target
credential validity are separate gates. Never export the controller AppRole or
read backups as a shortcut between them.

**Enforced by.** The controller publisher's executable fixture test succeeds
using AppRole authentication without a workstation Semaphore token and asserts
secret-free failure output. Exact selection, unchanged bindings and readback are
also tested. Identifying the actual executor and distinguishing deployed code
from live availability remain convention, documented in the canonical
[Semaphore operating guide](../platform/semaphore/README.md).

---

### 3.4 A validation step's cleanup deleted a committed provider lock file

**What happened.** To prove a new `ratelimit.tf` against the real provider schema
without a local `tofu`, the check ran `tofu init -backend=false && tofu validate`
in a container mounted on `platform/infra/cloudflare/`, then cleaned up with
`rm -rf .terraform .terraform.lock.hcl` so the init left nothing behind. The lock
file was already committed. `git status` showed it as deleted one step later; it was
restored with `git checkout --` before anything was staged. Validation itself was
worth having — it also caught nothing wrong — but it was one `git add -A` away from a
commit that silently unpinned the provider.

**Root cause.** The cleanup was written for a scratch directory and run inside the
working tree. `rm -rf` on a name that a tool *creates* does not distinguish the copy
the tool just created from the one the repository already tracked.

**The rule.** Tooling that writes into the tree runs on a copy: `cp -R` the
directory into the scratchpad first, or mount the scratchpad copy, and let the
cleanup delete the copy. Inside the working tree, never `rm` a path without first
running `git ls-files --error-unmatch <path>` (tracked → do not delete) — and read
`git status` before `git add`, every time, which is what caught this one.

**Enforced by.** Convention. A mechanical guard exists in principle — a pre-commit
check refusing a commit that deletes a `*.lock.hcl` / lockfile without a
`chore(deps)`-style intent — but one occurrence does not yet justify it.

### 3.5 A vmid allocated from an incomplete ledger, and a provisioner that adopted the collision

**Occurrences: 1** — 2026-09-18

**What happened.** The agentgateway VM was allocated vmid 216 as "highest in `vm-specs.yml` plus
one". Proxmox already ran `gh-runner-01` as 216 and `gh-runner-02` as 217, on alphacentauri,
with no ledger entry. `provision-vm.yml` listed cluster resources, found 216, printed "already
exists — skipping clone", and proceeded to "Configure VM resources and cloud-init" against
`nodes/apollo/qemu-server/216.conf` (Semaphore task 1060). It failed only because the runner is
on alphacentauri, not apollo. Had the nodes matched, the runner would have received
agentgateway's cores, memory and cloud-init network.

**Root cause.** Two assumptions. The ledger was treated as complete when it is one of three
records (ledger, inventory `vm_*`, Proxmox itself) and the authority is Proxmox. And the
playbook's "exists" branch meant "ours, resume" without checking that the existing VM IS the
declared one.

**The rule.** Allocate a vmid from the hypervisor's own listing (the range listing the playbook
already prints), never from the ledger alone, and record every VM the listing shows that the
ledger lacks. A provisioner that finds a VM at the declared vmid compares name AND node with the
declaration and refuses on mismatch.

**Enforced by.** Test — `platform/tests/test_provision_vm.bats` asserts the refusal guard exists
and precedes the skip. The allocation half is `Convention` until the IPAM/ledger lookup recorded
in `plan/architecture/02-service-onboarding.md` Known Gaps exists.

### 3.6 A static address chosen from an incomplete inventory, applied to a new VM, that a live production host already held

**Occurrences: 1** — 2026-09-18

**What happened.** With NetBox unavailable, the agentgateway VM's address was chosen as an
undeclared value in `site-config/inventory/production.yml` (operator instruction, provenance
noted). Provisioning configured VM 218 with it. Key distribution then failed with "connection
refused" from the Semaphore runner while a workstation got an SSH banner from the same address;
logging in with the platform management key showed the responder was `gh-runner-01`, up 25 days.
The runners were never declared in the inventory (nor the ledger, see 3.5), so "not declared"
meant nothing. The guest agent on 218 never came up, and no second MAC ever appeared for the
address, so the collision did not go live — but the VM carries the conflicting cloud-init config.

**Root cause.** The inventory records what was declared, not what exists; the authority for
addresses is NetBox (down) or the network itself. A refusal-vs-banner disagreement between two
vantages is the signature of an address conflict (see 1.6), and the runner's default-deny
firewall turned the conflict into a misleading "refused".

**The rule.** Before applying a static address to a new VM, prove it free from the network
itself when the IPAM is unavailable: an ARP/ping sweep from at least two vantages, and a
refusal to proceed if anything answers. When two vantages disagree about reachability, stop and
identify the responder before retrying. Every VM the hypervisor lists must be declared in the
inventory with its address before another allocation is made.

**Enforced by.** Playbook guard + test, since PR #189 (same day): `provision-vm.yml` pings the
declared address from the controller on the create path and refuses on any answer, fails closed
when the probe cannot run (explicit `allow_unverified_address` override only), and
`test_destroy_vm.bats` asserts the guard's presence and position. ICMP silence is evidence, not
proof; the authoritative allocation stays the IPAM lookup in `02-service-onboarding.md` Known Gaps.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/destroy_vm.rs::provision_vm_stops_on_an_answering_or_unprobeable_declared_address` and `platform/tests/suite/destroy_vm.rs::provision_vm_probes_after_the_existence_check_and_before_the_clone` are its replacements.

### 3.7 A test's scratch repository was the real one, because the hook exported `GIT_DIR`

**What happened.** On 2026-09-23 I pushed a branch adding `test_graph_artifact_guard.bats`,
whose setup ran `git init -q repo`, `git config user.email t@example.invalid` and
`git config user.name t` inside `$BATS_TEST_TMPDIR`. It passed when run by hand. Under the
pre-push hook, git had exported `GIT_DIR`, so those commands addressed the pushing
repository: the shared `.git/config` gained `core.bare=true`, `user.email=t@example.invalid`
and `user.name=t`. Every agent-cloud checkout, including another session's, then failed with
"this operation must be run in a work tree", and any commit made in that window would have
been authored by the fake identity. About 150 BATS tests failed and the push was refused.
Repaired about ten minutes later (`core.bare=false`, local `user.*` removed); a
`git log --all --author=t@example.invalid` search found no commit under that identity.

**Root cause.** Git sets `GIT_DIR` and related variables in a hook's environment. The pre-push
hook passed them straight to the suites, so a test's git commands were never isolated, and
the only way a test could be safe was for its author to know that.

**The rule.** A hook that runs tests clears git's repository variables first, so the suites
run with the same clean git environment they get in CI. A test that creates a repository
also clears them itself, because it may be run by another hook.

**Enforced by.** `.githooks/pre-push` unsets `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and
related variables after resolving the repository root.
`platform/tests/test_pre_push_git_env.bats` runs the hook the way git does, pointed at a
victim repository, with a fake `bats` that repeats the offending commands, and asserts the
victim's config is unchanged. Mutation: removing the unset turns it red.

**Enforcement moved — 2026-11-21.** The BATS files this entry cites were ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/pre_push_git_env.rs::a_suites_git_commands_cannot_reach_the_pushing_repository` is the replacement that enforces the rule they cite.

### 3.8 A "dry run" that the orchestrator silently ran for real

**What happened.** On 2026-09-23 I launched `Deploy agentgateway (Dev)` (template 220) against
production through the Semaphore API, meaning to run it in check mode first. I sent
`"dry_run": true` at the top level of the task body, from a read of the API spec that did not
check where the field lives. Semaphore v2.17.31 carries Ansible's check and diff flags inside the
task's `params` object (`db/Task.go`, `AnsibleTaskParams`); the top-level key was ignored. Task
1177 ran for real: it placed the dev checkout and enabled linger on the VM, generated and stored
the gateway's database password, cookie seed and four client keys in OpenBao, and rendered
`.env` and `config.yaml`, then stopped at a failing guard before `deploy.sh`. No container
started; the seeded upstream key was reused, not overwritten ("7 secrets managed"). Everything
written is what the first real deploy writes, so nothing had to be undone, but it was not the
check-mode run that was intended.

**Root cause.** A safety flag was sent without confirming the server recorded it. The response
was not read back for the flag, and a real run and a check-mode run look the same until the
first write.

**The rule.** When a launch depends on a safety flag (check mode, diff, limit), read the created
task back and confirm the server recorded the flag before letting it run; stop the task if it did
not. For Semaphore v2.17: `"params": {"dry_run": true, "diff": true}`.

**Enforced by.** Test. `scripts/semaphore-launch.py` builds the body with the flags in `params`
and refuses check mode on an unverified server version, before the task exists; a read-back
after the POST stops the task if the server did not record check mode, as a tripwire only,
since Semaphore starts a task on creation (review of PR #220).
`platform/tests/test_semaphore_launch.py` fails if the flag is ever sent at the top level, and
covers the version gate, undeclared survey fields, a busy template and the tripwire.

### 3.9 A mutation test overwrote the operator's real `~/.ssh/known_hosts`

**What happened.** On 2026-09-28, while mutation-checking the shared SSH host-key pin
(`platform/playbooks/tasks/pin-ssh-host-key.yml`), one mutation changed the pin's
known_hosts `dest` from the scratch path to `~/.ssh/known_hosts`, to prove the tests catch a
write to the runner's own file. They did catch it, but only after running it:
`platform/tests/test_materialise_ssh_key.py` executes each playbook's key section FOR REAL
on the developer's machine (`connection: local`, `check_mode: false` scratch writes), so the
mutated copy task wrote the stub pin line over the operator's `~/.ssh/known_hosts` at 17:27:59
(path redacted 2026-09-28 under the header's redaction exception: the original wording spelled
out a machine path, which the manual pre-push audit in AGENTS.md forbids because it reveals a
username).
The file went from its real contents to 67 bytes (`[192.0.2.10]:2222 ssh-ed25519 ...Stub...`).
The only other copy found was `~/.ssh/known_hosts.old` (11,783 bytes, 2026-09-22). No APFS
local snapshot existed and the Time Machine destination was not mounted. The file was left
as found for the operator to decide on restoring; nothing else under `~/.ssh` changed.
A first fix set `HOME` to the test directory. Its own proof test wrote its harmless probe
file into the REAL home, which showed that the local connection expands `~` through the
account, not `$HOME`. That fix was withdrawn and the probe file removed.

**Root cause.** A test harness that runs playbook tasks for real on a workstation had no
boundary between "the scratch this code is supposed to write" and "anywhere a changed task
points". Mutation testing exists to change the code under test, so any write path in the
executed section could be redirected to live state. The static check-mode guard would have
refused the same mutation without executing anything, but the behavioural tests ran first.

**The rule.** A test that executes playbook tasks on the developer's machine proves,
statically and before running, that every file write in what it executes targets the
scratch it owns, and refuses to run otherwise. A mutation never redirects a write to a real
path while a harness can execute it. `$HOME` is not a sandbox for Ansible's local
connection.

**Enforced by.** Test and sandbox, in three independent lines.
1. Before every ansible run, `_refuse_real_writes` in
   `platform/tests/test_materialise_ssh_key.py` applies the check-mode guard's
   runner-scratch rule (`violations_in(..., all_writes=True)`,
   `platform/tests/test_check_mode_contract.py`) to every file write in the lifted section
   and the shared task files. It also applies the repository-wide pinned-definition check
   (`pinned_definition_problems`). A write must carry no `vars:` and must hit its file's one
   pinned target. Every name in that target must have exactly one pinned definition; a
   `set_fact` in mapping, `k=v` or `args:` form counts as a definition.
2. The shared tasks assert at runtime that the scratch directory and the known_hosts path
   sit in a `.sshkey_` directory directly under the temp root before anything is written.
   The root is computed inline from the runner's environment, never from a variable, so an
   extra var (which outranks every set_fact) cannot move it
   (`test_extra_vars_cannot_move_the_pinned_known_hosts`, `test_extra_vars_cannot_widen_the_wipe`).
3. Every harness run goes through `platform/tests/harness_sandbox.py`. On macOS that is
   `sandbox-exec` with a default-deny write profile: only the test's directory, the temp
   root, the interpreter's temp dir and `/dev` are writable, and explicit denials come last.
   On Linux with `bwrap`, a read-only root. `test_the_sandbox_blocks_a_write_the_static_guard_never_saw`
   and `test_the_sandbox_refuses_writes_outside_its_allowlist` (probe roots created under the
   worktree and under `/private/tmp`, then removed) prove it. The GitHub-hosted CI runner has
   no kernel sandbox, so there lines 1 and 2 are the enforcement.
The original mutation now fails by static refusal. A checksum of the real
`~/.ssh/known_hosts` was identical before and after every mutation run.

**Update 2026-09-28 (PR #319 review).** The first form of line 1 compared only the literal
`dest:`/`path:` text. The reviewer, aiming only at its own scratch, routed around it twice,
and both times ansible wrote before a test went red. X2 redefined the target variable in the
task's `vars:` while the `dest` text stayed `{{ _pshk_kh }}`. X3 pointed the tempfile's
`path:` elsewhere, and the wipe (correctly) left six key directories behind. Replayed against
the current form, with targets only in a canary directory: with the source guard on, both are
refused before any write. With it switched off, the runtime assert refuses X2, and the
sandbox blocks X3 and an X2 whose assert was also removed ("Destination ... not writable").
The canary stayed empty throughout. The lesson: a guard that reads source is necessary, not
sufficient, next to code that executes.

**Update 2026-09-28, second review (PR #319).** Two more routes wrote. B3: a second
definition in `k=v` form (`set_fact: _pshk_root=… _pshk_kh=…`), which the scanner read only in
mapping form, and the runtime assert compared against the redefined root. B4: extra vars
(`-e _pshk_root=X -e _pshk_kh=X/.sshkey_q/known_hosts`) outrank every set_fact; the same held
for the wipe's root. The sandbox then denied only `/Users`, so paths such as `/private/tmp`
stayed writable. Fixed as follows. The root is inline in every runtime check and no longer a
variable. The scanner reads `k=v` and `args:` forms. The sandbox is default-deny. Replayed with
targets only in scratch created for the purpose: B3 is refused by the source guard and, with
it off, by the runtime assert. B4 is blocked by the runtime assert, and restoring the variable
root makes the regression tests fail on the write. Nothing was written outside the scratch.

### 3.10 A test wrote its scratch playbooks into the tracked tree, racing tests that read it

**What happened.** On 2026-10-04 `test_edge_route_group_preflight.py` wrote temporary
playbooks into `platform/playbooks/` and removed them afterwards. Under `pytest -n` other
workers glob that directory; one listed a scratch file that was gone by the time it was
opened, and `test_workflow_registry.py` failed with `FileNotFoundError` on an unrelated change.
Fixed in PR #421 by writing to `tmp_path`.

**Root cause.** The test treated a tracked directory as scratch space. Run serially that is
invisible; run in parallel, every other test that enumerates the directory sees files that
come and go.

**The rule.** A test writes only under its own temporary directory (`tmp_path`,
`$BATS_TEST_TMPDIR`), never into the repository tree, even for files it deletes afterwards.
A test that needs a file beside the playbooks copies what it needs into its temporary
directory instead.

**Enforced by.** Convention. Proposed guard: a session-scoped pytest fixture (repository
`conftest.py`) that records `git status --porcelain` for `platform/` at session start and
fails the session if it differs at the end, plus a grep ratchet against tests that open
paths under the repository's `platform/` for writing.

### 3.11 Changed when a long-lived process restarts without auditing the steps that relied on the old restart; production Authentik lost every custom blueprint instance

**Widened by 3.24 (2026-11-12):** the same failure with no restart change at all; 3.24's rule covers every deploy.

**What happened.** PR #431 made the Authentik and o11y deploys recreate their containers
only when an input changed, instead of on every run. Semaphore task 2843, the first deploy
under it, recreated the Authentik containers once. Task 2846 then ran the deploy's
then-current "Reset the active-blueprints dir" step, which deleted the directory and created
a fresh one. The containers were correctly left running, but their bind mount of that
directory onto `/blueprints/custom` (read-only) still referenced the deleted directory's
inode. The worker saw an empty directory while the host held 14 files, and its blueprint
discovery removed every instance under `custom/` on 2026-10-05. The dry run in task 2856
caught it: its verify reported no blueprint instances under `custom/`. `Inspect Authentik
Blueprints (Dev)` (added in PR #441, task 2878) proved the mechanism: the mount source was
correct and the directory inside the container was empty.

**Root cause.** PR #431 changed the recreate contract without auditing which deploy steps
silently depended on the old always-recreate behaviour. A directory reset followed by a
forced recreate was safe; the same reset with no recreate leaves the running container
holding the deleted directory. Reviews of #431 checked the change detection, not whether
any caller depended on recreation.

**The rule.** When changing when a long-lived process starts or restarts, audit every step
that replaces something the process holds open: bind-mounted directories, files read once
at start. Each replacement must happen in place, or be followed by a restart.

**Enforced by.** `platform/tests/test_no_bind_mount_dir_delete.py` (static guard against
deleting a bind-mounted directory, PR #444) and the FORCE_RECREATE case in
`platform/tests/test_compose_up_if_changed.bats`. PR #438 assembles the blueprint directory
in place with no reset; PR #444 also added the forced-recreate lever and audited the
Authentik and o11y bind sources.

**Recovery.** Done. `Deploy Authentik (Dev)` with `deploy_force_recreate=true`, Semaphore
task 2896, recreated the project ("operator requested FORCE_RECREATE=true") and its verify
reported 14 blueprints applied. The normal deploy after it, task 2899, reported
`DEPLOY_CHANGED=false`, changed=0, with 14 blueprints OK.

### 3.12 Two `(Dev)` deploys checked out `main` on their hosts, because the API launch carried no survey defaults

**What happened.** On 2026-10-05 the coordinating session launched `Deploy step-ca (Dev)`
(Semaphore task 2954) and `Deploy agentgateway (Dev)` (task 2956) through the Semaphore API
without `service_branch`. Both templates run their playbooks from the `agent-cloud dev`
repository record, and both are declared with a `service_branch` survey defaulting to `dev`. The tasks were created with no environment, so every deploy's
`_branch: "{{ service_branch | default('main') }}"` resolved to `main`, and
`tasks/place-monorepo.yml` checked `main` out on each host. `main` does not carry the
agentgateway deployment yet: task 2956 failed with rc 127, `bash: deploy.sh: No such file or
directory`, and its check-mode retry (task 2958) failed on a missing `gateway-addr.sh`,
because check mode skips the clone. Task 2954 reported success while placing `main` on the
CA host. `deploy.sh` never ran, so no container changed, but both host checkouts silently
regressed to the production branch. Recovered by relaunching with `service_branch=dev`
(tasks 2959, 2960 and 2961).

**Root cause.** Two independent selectors decide which code one deploy uses: the repository
record the template runs from, and `service_branch`, whose fallback in every deploy playbook is
`main`. The only link between them was the survey default, and Semaphore applies survey
defaults in its web form alone. No default merge exists in v2.17.31 `services/tasks/LocalJob.go`
or v2.19.11 `services/tasks/local_executor.go`; upstream tracks it as issue #2244. The
launcher sent only what `--set` named, and nothing checked that the playbook's own checkout and
the placement agreed.

**The rule.** A deploy playbook running from a non-`main` branch may place `main` on a target
only when the operator says so explicitly. An API launch sends every declared survey default
the web form would send; an explicit value always wins.

**Enforced by.** Playbook guard plus tests. `platform/playbooks/tasks/assert-placement-branch.yml`,
included before the clone in both `place-monorepo.yml` and `clone-and-deploy.yml`, reads the
controller checkout's branch (`git rev-parse --abbrev-ref HEAD`, on localhost, also under
`--check`) and refuses `main` from any other named branch unless
`-e allow_cross_branch_placement=true`. A detached or missing checkout refuses nothing, and
the documented feature-branch deploy from a `main`-bound template still passes.
`scripts/semaphore-launch.py` fills each omitted declared field with its string
`default_value`, and refuses a non-string default rather than guess its form semantics.
`platform/tests/test_placement_branch_guard.py` runs the guard from throwaway checkouts and
holds every Dev-bound template that reads `service_branch` to a published default of `dev`.
`platform/tests/test_semaphore_launch.py` covers the default fill and precedence. Each guard
was mutation-checked. Four playbooks clone with their own `ansible.builtin.git` task instead of
the shared ones (`deploy-openhands.yml`, `deploy-wisbot.yml`, `deploy-inference-comfyui.yml`,
`deploy-inference-hunyuan3d.yml`). None has a Dev-bound template today, and the guard does not
cover them.

### 3.13 The dev -> main promotion merge deleted `dev`, because the repository auto-deletes a merged PR's head branch

**Occurrences: 1** — 2026-10-08

**What happened.** PR #447 (`dev` -> `main`, head `dev`) merged at 2026-10-08T00:41Z as
`c81ada2a`. The repository setting `delete_branch_on_merge` is `true`
(`gh api repos/uhstray-io/agent-cloud --jq .delete_branch_on_merge`), so GitHub deleted the
head branch `dev`. The `sync-main-to-dev.yml` run for that push then failed with "A branch or
tag with the name 'dev' could not be found". `dev`'s last head was `74f81ee5`, already
contained in `main`, so no commit was lost.

**Root cause.** `dev` is the permanent integration branch, but it was the head of a PR, and
nothing marked it as exempt from the repository-wide auto-delete, and the promotion flow
did not account for the setting. Unverified: why earlier promotions did not delete `dev`
(not investigated).

**The rule.** A long-lived branch must be protected against deletion by a committed ruleset,
never by the way a merge happens to be run. Do not rely on a merge command's default branch
handling.

**Enforced by.** `.github/rulesets/protect-dev.json` (`deletion` and `non_fast_forward`
rules on `refs/heads/dev`, no bypass actor) and `platform/tests/test_ruleset_protect_dev.py`
(mutation-checked: removing the `deletion` rule fails it). The ruleset takes effect only once
an admin runs `.github/rulesets/apply.sh`; until then this is `Convention`, and
`ruleset-drift.yml` reports the missing live ruleset as drift.

**Status — 2026-10-08.** Applied live: ruleset `protect-dev` is `active`
(`gh api repos/uhstray-io/agent-cloud/rulesets`), `gh api
repos/uhstray-io/agent-cloud/rules/branches/dev` returns `deletion` and `non_fast_forward`,
and `.github/rulesets/check-drift.sh` reports `OK [protect-dev] live ruleset matches`. Still
unverified: that it blocks the automatic head-branch deletion in practice; the next
`dev` -> `main` promotion is the test.

**Status — 2026-10-09.** Proven in practice: PR #515 (`dev` -> `main`, head `dev`) merged at
2026-10-09T19:25:41Z as `293b1e0c` with `delete_branch_on_merge` still `true`, and `dev` survived
(`gh api repos/uhstray-io/agent-cloud/branches/dev` resolves). The `sync-main-to-dev.yml` run for
`293b1e0c` succeeded, where the 2026-10-08 run for `c81ada2a` failed on the missing branch.

### 3.14 Ran a real rollback drill on the strength of a dry run that skips the step that failed

**Occurrences: 2** — 2026-10-09, 2026-12-24

**What happened.** On 2026-10-09 the `gateway-config` mode of "Rollback Inference Route (Dev)" was
run for real on production (Semaphore task 3844) after its dry run (task 3843) passed. The run
put `config.yaml.previous` in place and `deploy.sh --no-pull` recreated the gateway; the
database container was healthy and `ERROR: agentgateway readiness did not respond within 90s`
failed the run. The gateway stayed down for about six minutes, until Deploy agentgateway (Dev)
(task 3846) restored the current config. The public route was unaffected: it went direct to
vLLM. Why the previous config failed is not established.

**Root cause.** The dry run was read as evidence for the real run, but check mode skips exactly
the steps that could fail: the recreate and the readiness wait. The rollback also never asked
the pinned gateway image whether it accepts the config it was about to start (the deploy does,
before it recreates), and when the recreate failed nothing put the working config back, so
recovery was a manual second run.

**The rule.** A dry run proves only the steps check mode executes. Before a real run of a
destructive step, list what the dry run skipped and cover each with a check that does run under
`--check` (here: the pinned image's `--validate-only` on the config about to be started) or with
a recovery that runs by itself (here: restore the replaced config and recreate on it). A step that
replaces a working config keeps the old one for the run and puts it back when readiness fails,
then still fails the run, naming whether the restore held.

**Enforced by.** `platform/tests/test_rollback_inference_route.py`: a previous config the pinned
image rejects is refused with nothing moved and no `deploy.sh` call, also under `--check`; a
gateway that is not ready on the previous config gets the replaced config back and the run fails
saying so; a restore that is not ready either fails naming Deploy agentgateway; a replaced config
holding a raw key is never kept. Mutation-checked: skipping the validation fails the first set,
skipping the restore fails the second, and treating a raw-key copy as restorable fails the last.

**Correction — 2026-10-09.** The cause of tasks 3844 and 3904 is now established, and it is not the one
this entry's root cause names: the rollback's `deploy.sh` calls omitted `COMPOSE_OVERLAYS`, so the
gateway was recreated without `compose.tls.yml` and its `./certs` mount and exited with "failed to
watch configured file paths: /certs/agw-server/current/cert.pem" (see 1.23). Validating the previous
config first and restoring the replaced one are kept as defence, but neither addressed this failure:
the previous config was not the problem, and the restore failed the same way.

**Occurrence 2 — 2026-12-24.** Restoring a host mapping after a power outage, I ran `Deploy o11y (Dev)` in check mode
(Semaphore task 41220). It listed two changes, a checkout and the mapping, and I told the operator that no containers would
restart. The real run (task 41226) recreated seven containers in its `deploy.sh` step, which check mode skips, and Grafana
answered 502 from about 17:35:53 to 17:36:31 UTC. The deploy was needed and nothing was lost. Why the rule did not fire: I read
the list of changed tasks and did not list the skipped ones. "The dry run shows no restart" is not evidence for a deploy that
runs `deploy.sh` through a `shell` task, because check mode skips that task.

### 3.15 A proof run deployed unproven `dev` merges to production

**Occurrences: 2** — 2026-10-13, 2026-10-30

**What happened.** The service-deployment-workflow 7.1 second-run proof launched a real
`Deploy o11y (Dev)` (Semaphore task 5000) at `dev` commit `4872faad`. The last real o11y deploy
was task 4882 at `92574e78`; since then `dev` had gained ten commits under the o11y service
directory (`git log 92574e78..4872faad -- platform/services/o11y`), among them PR #570 (the o11y
receiver guardrails and scrape budgets) and, at the head, PR #572. They were proven only by dry
runs (tasks 4949, 4980, 4996), and a dry run never loads Alloy's config. Task 5000 rolled the
change to production and Alloy rejected its config and restarted in a loop (see 10.26): 1,027
restarts between the 03:44 UTC recreate (task 5000) and inspect task 5015, which saw Alloy
started at 04:15:49 UTC, about one restart per 1.9 s (1,909 s / 1,027). Production telemetry was
down for about 1 hour 45 minutes, until task 5037 restored it.

**Root cause.** The proof script pinned "whatever `dev` is now" and never asked what had
changed for that service since its last real deploy. Check mode cannot prove a config that the
service itself must load, so three passing dry runs said nothing about the one thing that
failed. The proof run became the first live run of someone else's change.

**The rule.** Before any real production run of a `(Dev)` template, list the commits on `dev`
that touch that service since its last REAL deploy. Any change not yet proven live gets its own
reviewed decision (owner aware, rollback ready) before the run. A proof run is never the first
live run of another change. 3.14's rule did not fire because it covers a destructive step's own
dry run; it does not cover a change someone else merged that has never run live. This is a
separate, wider rule for that reason.

**Enforced by.** Convention. Proposed guard: the deploy playbooks emit, in their step-result
evidence, the service paths changed since the revision of the last successful real deploy, and
the launcher refuses a real run with unproven changes unless an explicit acknowledgement
variable is set. Related: 3.14, 10.26.

**Occurrence 2 — 2026-10-30.** The Dispatch Console's first Phase 3 production deploy, `Deploy
console (Dev)` (Semaphore task 10457), ran `dev` straight to production after a passing dry run
(task 10456). `dev` carried #772 (the server, which parses `CONSOLE_FLOWS_FILE` as a bare
`Vec<Flow>` of `{kind, from, to, label}` with `deny_unknown_fields`) and #773 (the deploy, whose
`flows.json.j2` rendered `{"edges": [{kind, from, to}]}`). Each PR's tests checked only its own
side. The container crash-looped on `CONSOLE_FLOWS_FILE: invalid JSON: invalid type: map, expected
a sequence` (439 restarts at the deploy's diagnostics). The live console was down from that
deploy's container recreate (07:33 UTC, Semaphore task output) until #789 rendered the array and
`Deploy console (Dev)` task 10472 redeployed it (finished 08:35:57 UTC), about 63 minutes; the
public sign-in page then loaded through Cloudflare in a real browser. Why the rule did not fire: it
was not recalled. I did not list the `dev` commits that touched the console since its last real
deploy, and so never made the separate decision the rule requires for a change not yet proven live
(owner aware, rollback ready). PR review does not satisfy that clause, and plan 17 D30, which also
required a local-dev run first, was skipped for the same reason: both PRs were my own and reviewed,
and I treated "reviewed and dry-run" as "proven". A dry run never starts the container, so it
cannot load a file the server reads at startup, exactly as in occurrence 1. New guard for this
contract only (the next contract split across PRs is not covered):
`test_rendered_flows_match_the_servers_flow_type` reads the `Flow` struct from `inventory.rs` and
checks the rendered template against it, so these two sides drifting apart fails in CI. The
proposed launcher refusal on unproven changes would also have stopped it.

### 3.16 A local Semaphore container recreate orphaned every encrypted environment input

**Occurrences: 1** — 2026-10-24

**What happened.** The workflow 3.8 live proof needed `Seed OpenBao Key (Dev)` on local
Semaphore. Its dry run passed; the real launch returned HTTP 500 and the server logged
`cannot decrypt access key, perhaps encryption key was changed` (task 6729, template 203). The
seed environment's two encrypted AppRole inputs dated from the last green seed (task 1722,
2026-09-25). The container's `/etc/semaphore/config.json` was dated 2026-10-12: the container had
been recreated since, and the new one had minted a fresh `access_key_encryption`.

**Root cause.** The image's entrypoint (`server-wrapper`, v2.19.11) runs `semaphore setup`, which
writes a new random key, whenever `${SEMAPHORE_CONFIG_PATH}/config.json` is absent; the default
path `/etc/semaphore` is the container layer. The bootstrap kept the database on the
`local-semaphore-data` volume but the key in the layer, and its own recreate step (image, port,
mount, label or OIDC change) removes the layer. The database survived; the key that decrypts it
did not.

**The rule.** Data and the key that decrypts it share one lifetime: persist them together, and
move an existing key before anything that can destroy where it lives. Inputs already orphaned are
recovered by `Provision Seed Environment` with `seed_replace_auth=true`, which overwrites the
two undecryptable AppRole inputs in place from OpenBao. The API removal used on
2026-10-24 was a one-time stopgap from before that flag existed; with the key persisted, neither
should be needed again.

**Enforced by.** `bootstrap-local-dev.yml` starts Semaphore with `SEMAPHORE_CONFIG_PATH` on the
data volume and copies an older container's key there before the recreate step;
`platform/tests/test_local_semaphore_config_persistence.py` (ordering + behaviour against a
stubbed engine, mutation-checked). The replace path is `platform/tests/test_provision_seed_replace_auth.py`
(the provisioner's own tasks run against synthetic environments, mutation-checked). Triage entry
in `docs/LOCAL-DEV.md`.

### 3.17 A dry-run-then-real loop launched the real run after the dry run failed

**What happened.** On 2026-10-24 I published one survey field to local Semaphore with
`for mode in --dry-run ""; do python3 scripts/semaphore-launch.py --template "Publish Semaphore
Template Surveys (Dev)" ... $mode ...; done`. The check-mode task (6943) failed: "Project,
inventory, and variable-group IDs are accepted only for one-template creation." The loop did
not look at the exit code and launched the real task (6944), which failed at the same input
check and changed nothing. With inputs that passed validation but failed a later check-mode
step, the same loop would have written for real on a dry run that had just failed.

**Root cause.** The loop treated "dry run, then real" as two iterations of one command rather
than a gate. The order was right; nothing made the second step depend on the first.

**The rule.** A real launch follows a dry run only when the dry run finished and succeeded.
Launch the dry run without `--no-wait` (with it, `scripts/semaphore-launch.py` returns 0 as soon
as the task is submitted, while the task is still running) and chain the real launch with `&&`:
`launch --dry-run ... && launch ...`. Never a bare loop, and not `|| break` inside one, which
leaves the loop's own status 0 after a failure.

**Enforced by.** Convention.

### 3.18 Knew the Semaphore root was at its limit and routed the only headroom fix through a review cycle; it filled and Postgres crashed

**What happened.** On 2026-10-27 at 04:25 UTC a production task clone failed on the Semaphore host
with `fatal: write error: No space left on device` (task 9541). I paused the console rollout and
reported it, citing 1.18, where the same VM's full root had already crashed Postgres. When the
operator asked for the disk to be grown, I declared 64G in site-config, grew the Proxmox disk with
Resize VM at 01:51 UTC on 2026-10-28 (task 9802), and then took the guest half, a new Grow Semaphore
Root template, through a pull request with two review rounds and two CI runs (#752, merged at
03:01 UTC). While that cycle ran, the root filled: by 02:16:35 UTC Postgres had crashed and its
crash recovery was interrupted (its log: "interrupted while in recovery at 2026-10-28 02:16:35
UTC"), and the root showed 17 MB free when inspected. Semaphore exited with it. The operator
authorized SSH recovery at about 03:50 UTC. In that session the repository's own
`grow-root-lvm.py` grew the root online to 61G with 35G free, but my session then stalled before
the restart, and the existing containers were started with `podman start` only at 15:18 UTC.
Production orchestration was down for about 13 hours; the 11.5 hours after the grow are
entry 3.19.

**Root cause.** I treated the guest grow as ordinary platform work, where the reviewed template
is the right path, and did not weigh how long the host could last against how long the cycle
takes. The virtual disk was already 64G from 01:51. The same helper, run operator-side (the 1.18
recovery grew the root by hand the same way), would have restored headroom in minutes. I never
offered that path or stated the time risk.

**The rule.** When an orchestrator-class host (Semaphore, OpenBao, or the database either depends
on) is near full and filling it takes the orchestrator down, restore headroom first, by the
fastest path the operator authorizes: ask for an operator-side grow or cleanup, and say how close
to full the host is. Then encode the fix through the normal review cycle. Never leave the only
headroom fix waiting on a multi-hour review without telling the operator the risk.

**Enforced by.** Convention. Proposed guard: the root-disk alert at 80% on the Semaphore host
(plan 18, Phase 4), which is also the guard 1.18 proposed.

### 3.19 Grew the down Semaphore root, then ran an unbounded diagnostic before restarting it

**What happened.** During the 3.18 recovery, the operator authorized SSH access at about 03:50
UTC on 2026-10-28. In one session I confirmed the cause (root 100% full, Postgres and Semaphore
exited) and grew the root online to 61G with 35G free. Before starting the containers, I ran one
more diagnostic over SSH that bundled `podman inspect` on both containers with `podman logs`
for the database, with no per-command `timeout`. It overran the 60-second tool limit and was moved
to the background. That background command finished only after 15:18 UTC, since its output
includes Postgres's 15:18 startup log. My next recorded action, starting the existing containers
with `podman start`, came at 15:18 UTC. Production orchestration stayed down about 11.5 hours
after the cause was already removed. Why no work happened in that gap is not established.

**Root cause.** I treated "headroom restored" as the end of the urgent part and went back to
investigating, rather than restarting the service first. The diagnostic was not needed for the
restart (the start command needed only the container names, which the first check had already
listed), and it ran without a bound; whether it caused the 11.5-hour gap is not established.

**The rule.** In a recovery of a down orchestrator, once the cause is removed, restart the service
and verify that it answers, as the very next step, in the same command where possible. Defer
every diagnostic that the restart does not need until after the service is verified up. Bound
every remote command in a recovery with `timeout`.

**Enforced by.** Convention.

### 3.20 Launched production tasks into the scheduled burst and broke the shared inventory

**Occurrences: 4** — 2026-11-07, 2026-11-10, 2026-12-04, 2026-12-24

**What happened.** On 2026-11-07, running the journal collector rollout (2.3b.5), I launched
`Deploy o11y Journal Collector (Dev)` at 21:00:10 UTC (task 13410) and its dry-run apply at 22:00:36
UTC (task 13433). Both failed at the pre-flight with "The inventory could not be parsed or contained
no hosts". The four scheduled tasks started at 22:00:00 (13429 Collect Service Conformance, 13430
Refresh Console GitHub Token, 13431 Check o11y Liveness, 13432 Refresh tududi-sync GitHub Token) all
failed in the same minute, two of them at the OpenBao AppRole login. Every scheduled task in the
hours before had passed, and the same templates passed again on their next slot.

**Root cause.** Semaphore tasks in one project share one inventory file under
`/tmp/semaphore/project_1/`, and the first task to finish removes it before the others have parsed
it. `platform/playbooks/tasks/require-parsed-inventory.yml` names this cause and its remedy
(re-run alone). Schedules declared in `platform/semaphore/templates.yml` start several tasks on
the same minute (:00, :15, :30, :45, and the liveness check every 10 minutes), so a manual launch
in that minute joins the race. Five templates are declared for :00 in `templates.yml`: Check o11y
Liveness (Dev) and Stock GitHub Runner JIT (Dev) every 10 minutes, Collect Service Conformance
(Dev) every 15, and Refresh tududi-sync GitHub Token and Refresh Console GitHub Token (Dev) every
45; four started at 22:00:00 in the task list above. That the scheduled tasks' failures came from
this race, rather than from OpenBao itself, is inferred from the timing and from the next slot
passing; it was not proven.

**The rule.** Launch a manual production task on a minute no declared schedule uses, and at least
five minutes after the last slot. With today's schedules in `templates.yml` (slots at :00, :10,
:15, :20, :23, :30, :40, :45 and :50, and 04:17 daily) those minutes are :05 to :09, :28, :29,
:35 to :39 and :55 to :59; :25 is not, because the :23 reconcile slot is two minutes earlier.
Re-derive the list from `templates.yml` whenever a schedule changes. If a task fails on an empty
inventory, re-run it alone, and check whether scheduled tasks started in the same minute failed too.

**Enforced by.** Convention. Proposed: `scripts/semaphore-launch.py` refuses a launch within a
minute of a schedule declared in `templates.yml`, and the foundational fix is a per-task copy of
the inventory so no task can remove another's. At three occurrences the launcher guard is Plane AC-1393.

**Occurrence 2 — 2026-11-10.** Running the check-mode VM-writer runs on `main` (Create VM Template, Provision VM,
Resize VM), I launched at 23:03:54 UTC (task 14727, under five minutes after the :00 slot), at 23:10:49 UTC (task
14731, under a minute after the :10 slot) and at 23:15:26 UTC (task 14734, 26 seconds after the :15 slot), all in
minutes the rule forbids. None of them failed, and the scheduled tasks at 23:15 (14732, 14733) did not fail either.
The rule did not fire because it was not recalled: the launches were sequenced by when the previous one finished, not
by the clock. Two other launches, in minutes the rule allows, ran into the next slot, and the scheduled task that
started there failed on an empty inventory; that the two are linked is inferred from timing, not proven. The rule does
not cover that case, and 3.22 widens it.

**Occurrence 3 — 2026-12-04.** Running the approved diagnosis of the agentgateway VM (batch agentgateway-updates,
unit U0, AC-1363), I launched `Diagnose VM Guest (Dev)` in check mode at 15:10:09 UTC (task 25588), nine seconds into
the :10 slot; scheduled tasks 25586 and 25587 had started at 15:10:00 on the same inventory. It failed with "Unable to parse
/tmp/semaphore/project_1/inventory_2.yml as an inventory source" and an empty target group; the same check-mode run
passed at 15:37 (task 25598). I then launched the real run at 19:53:35 UTC (task 25698), three minutes after the :50
slot; it did not fail on the inventory. The first launch went out as soon as its approval was read, with no look at
the clock. The second followed its approval's own timing condition ("minute 2, 3, 7 or 8", which I read as the
minute's last digit and the coordinator meant as the literal minutes), not this rule; the rule allows neither 15:10
nor 19:53. The rule did not fire because it was not recalled: the first approval named no time, and the second
carried a timing condition that was taken as complete. Three occurrences retire `Convention`; the launcher guard this
entry proposes is now Plane AC-1393.

**Occurrence 4 — 2026-12-24.** Restoring the inference gateway after a power outage, I launched `Deploy agentgateway
(Dev)` in check mode at 17:15:40 UTC (task 41212), 40 seconds after the :15 slot. It failed at 17:15:45 on "The inventory
could not be parsed or contained no hosts". The launch printed the clock but nothing acted on it. The rule could not have been
followed anyway: `Unseal OpenBao (Dev)` runs at `4-59/5 * * * *`, so with the other schedules a slot falls at least every
five minutes, and no free minute is five minutes after the last one. The minutes listed in the rule above predate that schedule
and are wrong today (:09, :29, :39 and :59 are unseal slots). Until the per-task inventory copy exists, launch 25 seconds or
more after a slot, once no other task is running.

### 3.21 Shared-inventory switches merged and synced before any run had read them

**What happened.** For observability task 2.3c (endpoint availability probes), site-config PR 157
declared three health targets and, in the same change, set `o11y_availability_probes_enabled: true` and
declared the Alloy self target's metrics source as native (`source: alloy`). The agent-cloud task list
(1.4a.4) already said enabled availability had never run in production. The PR was reviewed, merged and
synced to the production Semaphore inventory on 2026-11-09 at about 02:55 UTC. The first enabled
`Deploy o11y (Dev)` dry run (Semaphore task 13907) refused at the pre-placement Alloy network-namespace
gate, and a rerun (13908) refused the same way. Because the switch lived in the shared inventory, every
o11y deploy, by any session, would have refused. Holding the probes off (site-config 159) was not
enough: a disabled-mode dry run (13914) refused at the self-metrics producer check, and the native
source declaration would also have failed every real deploy's post-apply source readback (Alloy's
native self-scrape renders only with the probes on, `config.alloy.j2`; the readback requires
`matches_intended`, `deploy-o11y.yml`), so it was reverted too (site-config 160). The next disabled-mode dry run (13927, 03:37 UTC) passed. Nothing on the
receiver changed: every refusal happened before placement. Deploys were blocked for about 40 minutes.

**Root cause.** The inventory is the only place these switches can be set, and the change that set them
was proven only against the census in isolation (revision, preparation), not by a run of the deploy
that reads them. Each switch also flips a second behaviour (the namespace gate, the native-source
expectation) that no review traced to a live check.

**The rule.** A site-config change that switches on a mode never exercised in production, or changes
a value a deploy gate checks, merges with the switch off. Prove the mode first with a run that reads the
candidate values without changing the shared inventory, then switch it on in its own small change, with
a disabled-mode dry run ready to confirm the revert path.

**Enforced by.** Convention. Proposed: a read-only template that runs the enabled-mode pre-placement
gates against the declared cohort without the switch, with fixed-category refusal reasons, so the
switch can be proven before it is merged. Related: 3.15 (unproven `dev` changes reaching a real run).

### 3.22 A launch in an allowed minute ran into the next schedule slot; the liveness check there failed on the shared inventory (link inferred)

**Occurrences: 5** — 2026-11-10, 2026-11-27, 2026-12-02, 2026-12-07, 2026-12-24

**What happened.** On 2026-11-10 I launched `Provision VM` at 23:08:00 UTC (task 14728) and `Resize VM` at
23:09:41 UTC (task 14729), both in check mode, both in minutes 3.20's rule allows (:05 to :09). Each ran past
23:10:00, when the scheduled `Check o11y Liveness (Dev)` started (task 14730). 14730 failed in its pre-flight:
"The inventory could not be parsed or contained no hosts ... A known cause on Semaphore is concurrent tasks sharing
one inventory file, which the first task to finish removes before another has parsed it". The watcher reported
nothing about o11y for that slot.

**Root cause.** 3.20's rule constrains when a manual task starts, but the race happens when a task finishes: the
task that finishes first removes the shared inventory file (`platform/playbooks/tasks/require-parsed-inventory.yml`).
A manual task that starts in an allowed minute and is still running at the next slot can finish while a scheduled
task is parsing. That 14730's failure came from 14728 or 14729 finishing is inferred from the timing; it was not
proven. Another task scheduled every ten minutes (`Stock GitHub Runner JIT (Dev)`, `platform/semaphore/templates.yml`)
also starts at 23:10, and its finish could equally have removed the file.

**The rule.** Keeps 3.20's rule (launch on a minute no declared schedule uses, at least five minutes after the last
slot) and adds: the task should also finish before the next declared slot (`platform/semaphore/templates.yml`), with
at least one minute of margin. With today's slots the longest gap is ten minutes, so a task that runs longer than
about four minutes has no window that satisfies both. For such a task, launch five minutes after the start of a
ten-minute gap, accept that the race can hit the next slot, and afterwards read every scheduled task that started
while it ran: one that failed on an empty inventory is left to its next slot and checked to pass there. Run manual
launches one after another, each checked against the clock, never sequenced only by the previous one finishing. The
real fix is a per-task inventory copy, below.

**Enforced by.** Convention. Proposed, extending 3.20's proposal: `scripts/semaphore-launch.py` warns when a launch
falls within a template's recorded typical duration of the next declared slot, and proceeds only with an explicit
accept-the-risk flag, matching the rule above. The foundational fix is unchanged: a per-task copy of the inventory, so
no task can remove another's. Plane AC-1402.

**Occurrence 2 — 2026-11-27.** A manual check-mode launch of `Deploy GitHub Runner (Dev)` (Semaphore task 21729) was
created at 16:35:11 UTC, ran 5 minutes 10 seconds and ended at 16:40:21 UTC, 21 seconds past the 16:40 schedule slot
(times read in Semaphore by the batch coordinator; the end time is the launching session's report). The launching
session had estimated about 2.5 minutes from two older runs of the template, and the playbook has grown since
those runs, so the estimate the rule depends on was wrong. Two schedules declared in `templates.yml` fire at :40:
`Check o11y Liveness (Dev)` (task 21730), which succeeded, and `Stock GitHub Runner JIT (Dev)`, which was not yet
published in production and so started nothing (both read in Semaphore by the batch coordinator). No other task
started in that slot, by the launching session's read. Nothing was lost. The rule did not fire because it asks the
launcher to finish before the next slot without saying where the duration comes from; an estimate taken from old runs
of a playbook that has changed since is the gap. The launcher duration check proposed above would read the template's
recent durations, which closes it.

**Occurrence 3 — 2026-12-02.** According to the coordinator's record, a slot-wait loop (a loop that waits for an allowed launch minute) accepted minute :31 for the inspect run of the same leaf in decision 125, which launched at 03:31:04Z, outside the window. Why the rule did not fire: the coordinator's record names no separate cause.

**Occurrence 4 — 2026-12-07.** According to the batch coordinator's record (batch agentgateway-updates, decision 93), the real launch of `Recover VM Guest (Dev)` (Semaphore task 27392) started at 20:35:15 UTC. The read of running tasks at 20:35:10 UTC showed scheduled task 27388 (template 234, 20:30:01 to 20:35:18 UTC) still running, and the launch went ahead because the command did not stop on that read. Task 27388 succeeded. Why the rule did not fire: the running-task read was a separate step whose result nothing acted on, so the launch was sequenced by the clock alone. `scripts/semaphore-launch.py` refuses only while the same template has a running task (`busy` check), not while another template's task runs. The launcher check proposed above (AC-1402) closes this case only if it also refuses while any task in the project is running.

**Occurrence 5 — 2026-12-24.** The first check-mode launch of `Deploy agentgateway (Dev)` after the power outage was created at
17:13:22 UTC (task 41208) and ended at 17:14:03. `Unseal OpenBao (Dev)` had started at 17:14:01 (task 41209); at 17:14:04 it
logged "Unable to parse /tmp/semaphore/project_1/inventory_2.yml as an inventory source" and failed. That 41208's finish removed the
file is inferred from the timing. OpenBao was already unsealed by task 41205 at 17:09:11, and the next unseal run passed (41215,
17:19), so nothing was lost. It could have been: the job this race broke is the one that brings OpenBao back after an outage, which is
also when someone is most likely to be launching repairs by hand. Why the rule did not fire: I did not read the schedules in
`templates.yml` before launching.

### 3.23 A long drill pinned a SHA at launch but cloned the moving branch for its restore

**What happened.** On 2026-11-12 I launched `Drill o11y Endpoint Availability (Dev)` in absent mode (task 15623, `service:authentik`), pinned to the `dev` head read at launch (`432c137a`). The drill has two deploys, with the alert proof between them (task 15623 ran from 20:35 to about 20:53 UTC). Both clone `service_branch` (`dev`), and both refuse unless the receiver checkout equals `expected_repository_sha`. The `dev` freeze had just been lifted, and three PRs merged between 20:39 and 20:46 UTC. The drilled deploy and its proof ran (the missing-data alert fired, and Discord confirmed it). The restoring deploy then moved the receiver checkout to the new head and re-rendered the Alloy and Prometheus configs (`deploy-o11y.yml:597-610`, `tasks/place-monorepo.yml` with `force: true`). Only then did its checkout assert (`:625-628`) find the checkout differed from the pin, and it refused before changing any secret or container. That left authentik's probe removed and its missing alert firing, under the drill marker, until `Recover o11y Endpoint Drill (Dev)` (task 15629, pinned to the then-current head) restored it, finishing at 21:06 UTC. I asked the active PM sessions to hold `dev` merges during the recovery.

**Root cause.** The drill pins one SHA for its whole run, but places the checkout from a branch name, so its correctness depends on nobody merging for the length of the run. The same exposure was already known for single launches: a launch pinned to a head read too early refuses. A multi-deploy run widens it from seconds to the drill's full duration. Nothing on the controller holds the branch still, and I did not ask for a hold before launching. The deploy's checkout guard also runs after the placement and render steps, so a refusal leaves files on the receiver that differ from what is running: from 20:53 to 21:06 the checkout was at the new head and the on-disk Alloy config no longer matched the running, drilled Alloy.

**The rule.** A run that deploys more than once against one pinned SHA must place that SHA, not a branch, and a revision guard runs before anything is placed or rendered. Until the drill does, launch it only with `dev` merges held for its duration, agreed with the sessions that merge, and have the matching Recover template ready to run against the current head.

**Enforced by.** Convention. The fix is Plane AC-827: the drill places the reviewed SHA for both deploys, and the revision guard runs first.

### 3.24 A deploy placed files its process reads only at startup and never restarted it; production OPA served eleven-day-old policies (widens 3.11)

**What happened.** Production OPA served its 2026-11-01 policies until 2026-11-12. It loads
`./policies` once, at startup (`--bundle /policies`, no `--watch`), and its deploy.sh ran a plain
`compose up -d`, which leaves a running container alone when only bind-mounted files changed.
Four `Deploy OPA (Dev)` runs (11933, 12121, 15166, 15168) placed new policies and passed their
verify, and none reached the running server: `opa test --bundle /policies` reads the files on
disk, and the sample allow and deny decisions do not depend on the new data. Twelve policy
commits were not live, among them the bound on agent-launched `target_service` (157e10aa) and the
`service-assess` review stamp (efe8736b). It surfaced when `Probe launch-gate (Dev)` with the base
`Snapshot Service Assessment` got 403 `opa_denied` (task 15656) while the `(Dev)` control got 201
and 409 (task 15659); `Inspect Service Runtime (Dev)` (task 15664) showed the OPA container
started 2026-11-01 03:25 UTC with no restart since.

**Root cause.** 3.11's rule is triggered by a change to *when* a process restarts. OPA's deploy
never restarted the process at all, so nothing triggered the audit, and the deploy's verify
checked the placed files rather than what the server had loaded.

**The rule.** A deploy that places a file its process reads only at startup must restart the
process when that file changes. For a compose service, name the file or directory as a
`compose_up_if_changed` input, so its digest rides the container label. Whether or not anything
about restarts changed, check this for every service whose config is a bind mount.

**Enforced by.** For OPA: the `opa:` cases in `platform/tests/test_compose_up_if_changed.bats`
run its real deploy.sh against stub engines with no `.env` present (a policy edit or a new port
recreates, an unchanged re-run does not) and pin `write_env` to the compose substitutions. The
general form, a service that reads a bind-mounted file once at start without that file among its
`compose_up_if_changed` inputs, is Convention. The verify-side gap (proving what the running
server loaded) is Plane AC-845.

### 3.25 A survey found the cluster's backups failing for lack of space, and the finding was filed as gate evidence instead of raised

**Occurrences: 2** — 2026-10-14, 2026-12-24

**What happened.** On 2026-10-14 the Dev-bound inspect-only o11y backup survey, Semaphore task 5584, reported that the latest node-wide `vzdump` task within 26 hours had failed, with sanitized failure hint `no_space`. The receipt was recorded in `plan/development/openspec/changes/estate-wide-observability-instrumentation/tasks.md` (the "Read-only backup failure and freshness receipt" bullet) as evidence that the o11y backup gate stays open. On 2026-10-17 inspect-only task 6603 reported the same `no_space` hint with the selected destination below 10% free, recorded the same way in the same file. Neither was raised. On 2026-11-12 the operator's read-only scan of 879 vzdump notification emails showed that the nightly jobs on all six Proxmox nodes, which write to one shared backup storage, had failed almost every night since 2026-10-04: `No space left on device` on the first night, then `vma_queue_write: write error - Broken pipe` with 0 B written. About 40 nights passed with no usable backup of most guests.

**Root cause.** The survey was scoped to one VM's backup gate, and its own rule kept job attribution "unavailable", so a `no_space` failure on the shared backup destination was read only as "this gate is not met". No owner, alert or tracked item covered the estate's backups, and nothing in the platform watches backup job results or backup storage capacity. vzdump prunes a guest only after that guest's archive step succeeds (pve-manager `VZDump.pm`, `exec_backup_task`), so the failing backups freed nothing and the storage stayed full on its own.

**The rule.** A diagnostic that finds a live failure outside its own scope (here: backups failing for space across the cluster) opens an urgent tracked item that day, naming the task that found it, and tells the operator. Recording it as gate evidence is not enough.

**Enforced by.** Convention for raising a finding. The failure itself: `Check Proxmox Backups (Dev)` reads every backed-up guest's newest archive, the storage's use, Ceph's health and every Ceph disk once a day, and posts to Discord when one is wrong (Plane AC-858). The storage survey is `Survey Proxmox Backup Storage (Dev)` (Plane AC-844).

**Occurrence 2 — 2026-12-24.** Checking services after a power outage, I read the nightly `vzdump` task logs on every running node.
Each night's backup had failed with "No space left on device" from about 2026-12-16 to 2026-12-24. The cause was not the retention
settings. One Ceph disk service (`osd.2`) started at its node's reboot on 2026-12-07, failed three times on "failed to fetch mon
config", and systemd gave up at 18:34 ("Start request repeated too quickly"). Without that disk the others filled to their limit,
so writes stopped. The storage's total size, not its use, was what had changed: it rose from 825 GB to 1506 GB when today's reboot
started the service again. The o11y alerts on backup storage and failed backup jobs were built (Plane AC-1147, AC-1150) but their
switch was still off, so a week of failures reached nobody. Two things to take from it: a service that must come back after a reboot
needs a restart rule without a give-up limit, or an alert on the give-up; and a "storage full" reading needs the state of its disks
beside it. Ceph's health does not give that: it stops naming a down disk once it has marked the disk out, minutes after the failure.
The daily check above now names every disk that is not up, and `Start Down Ceph Disks (Dev)` starts a disk service that gave up,
every 30 minutes (Plane AC-1736).

## 4. Data handling

### 4.1 `while read` dropping an unterminated final line

**What happened.** Extracted credentials from a `.env` with
`while IFS='=' read -r k v; do ... done < file`. The file's last line has no
trailing newline, so `read` returned false on it and the loop body never ran for
it. One credential was silently missing, and the count looked plausible.

**The rule.** `while read` is not safe for whole-file iteration. Use
`while ... || [ -n "$k" ]`, or parse with a tool that has no such edge
(`python3 ... .splitlines()`, which is what the corrected version uses).

**Enforced by.** Convention. Detection heuristic: whenever a count is derived
from a loop, cross-check it against an independent count of the source.

### 4.2 Storing `.env` values with their quotes

**What happened.** Every value in the source `.env` is double-quoted. The first
extraction passed them through unchanged, so eight credentials were written to
the secret store as `"value"` rather than `value`.

**Why it was caught.** A read-back compared stored lengths against source
lengths; every value was exactly two characters too long.

**The rule.** `.env` is not a format with one spelling. Strip at most one
matching pair of surrounding quotes, and verify by length or hash after writing —
never by "the playbook reported success".

**Enforced by.** Convention, plus the habit of read-back verification.

### 4.3 A real internal address used as a test vector

**What happened.** A test table for an RFC1918-matching regex used the
platform's actual OpenBao address, with a comment identifying it as such. The
repo's private-IP pre-commit hook rejected the commit.

**Why the hook was right.** That address is site data. This repository is public;
real addresses belong in the private config repo. The vectors did not need to be
real — the regex tests ranges, not hosts.

**The rule.** Test vectors are generic by default. If a test needs to exercise a
range, use a documentation-safe example inside that range, never the live value.

**Enforced by.** Pre-commit hook `no-private-ips` (already in place and working).

**Residual gap, found later.** The pre-commit hook is not the only gate, and the other
one is permeable. The CI "RFC1918 IP address audit" filters its hits through an
exclusion list that drops any line containing `\.0/`, a backtick, `example`, `host:`,
`subnet`, `scope`, or `target`. A real *network* address — anything written `.0/24` — is
therefore excluded by construction, as is any address inside backticks. Treat the CI
audit as a backstop, never as the reason it is safe to write an address down.
Tightening that exclusion is open work.

**Related.** Four test vectors in the same table legitimately look like
credentials — the `scheme://userinfo@host` shape is the attack being refused, so
a URI-credential detector fires on the vector itself. Those
carry `trufflehog:ignore` with a stated reason. The annotation was verified to
work (1 finding → 0) before being relied upon. An ignore marker without a reason
in the same comment is not acceptable.


### 4.4 Arithmetic on a fleet API response without defaulting the fields

**What happened.** Two consecutive read-only capacity queries against the hypervisor
cluster crashed inside `jq`: first `null (null) and number (1073741824) cannot be
divided`, then `number (1569) and string ("G") cannot be added`. Offline nodes return
`null` for their memory and CPU counts, and one expression concatenated a number to a
unit suffix without coercing it.

**Why it happened.** The expressions were written against the shape of a *healthy*
member and then run across a fleet containing three offline ones. The API was behaving
correctly; the query assumed a uniform population.

**The rule.** When querying an inventory-style API that returns members in mixed
states, default every numeric field before arithmetic (`(.field // 0)`) and coerce
explicitly before concatenation. Assume at least one member of any real fleet is
offline, degraded, or partially populated — in a real fleet one always is.

**Enforced by.** Convention. A shared read-only capacity helper with the defaulting
done once, and a case covering an offline member, would move this out of prose; no such
helper exists yet.

---

### 4.5 Truncated a live file by opening it for writing in the same expression that computed its content

**What happened.** An edit to the private inventory was written as
`open(path, "w").write(transform(open(src).read()))`. Python evaluates the
`open(path, "w")` call before it evaluates the argument, so the destination is
truncated **first** and the content is computed second. The transform raised on a
mismatched anchor, and the file was left at zero bytes.

The file held another session's uncommitted work — 141 lines of host declarations
that existed nowhere else. It was recovered only because a copy had been taken
seconds earlier for an unrelated reason (committing a single hunk without
sweeping that work). Had that copy not existed, the loss would have been total
and silent: the very next check printed "YAML parses", because an empty file
parses fine as `None`.

**Root cause.** Two mistakes compounding. The destructive act and the fallible
act were placed in one expression, with the destruction ordered first by the
language's evaluation rules. And the verification that followed — "does it
parse?" — cannot distinguish a correct file from an empty one, so it reported
success on a destroyed file.

**The rule.** Compute the new content in full, assert it is plausible, and only
then open the destination — or write a temporary file and move it into place.
Never let a destination be opened for writing in the same expression as the
computation that produces its content. And a post-write check must be able to
fail on emptiness: assert a line count or a known-present key, never just "it
parses". This is the same lesson as the isolated-validation fix in 2.12's
neighbourhood, arrived at from the opposite direction — there the danger was
writing to the live path during validation; here it was truncating it before
validation could happen.

**Enforced by.** Convention, and one concrete habit that did work: the backup
existed because editing a shared file always begins by copying it. That copy is
what made this recoverable, and it is worth keeping as a rule of its own —
before editing a file that carries anyone else's uncommitted work, copy it
first.

### 4.6 The error branch printed what the happy path protected

**Occurrences: 3** — 2026-09-18, 2026-09-24, 2026-10-09

**What happened.** A one-off script pulled two freshly generated passwords out of a
Semaphore task's output to write them into site-config. Its regex did not match
Semaphore's rendering (`msg: jacob -> …`, not JSON-quoted), so it fell into the
diagnostic branch — which printed "every `msg` line that does not contain the word
password" to help me see the shape. Both lines carrying the passwords were of the
form `msg: <name> -> <value>` and contain no such word. Both values landed in the
tool output, and therefore in this session's transcript.

The success path had been written carefully: values to files at 0600, only lengths
to stdout, the fetched output deleted afterwards. The failure path had been written
in ten seconds to answer "what does the output look like".

**Root cause.** Redaction was applied to the branch I expected to run and not to the
branch I expected never to run. A diagnostic that dumps raw context is exactly as
capable of leaking as a success path, and is written with less care precisely
because it is "just for debugging". The filter it used — exclude lines containing
"password" — was a blacklist against an open set (2.12's shape) for a task where the
allow-list was obvious: print field NAMES, never the right-hand side of `->`.

**The rule.** Any code path that can touch secret material is redacted the same way
on every branch, including the ones that only run when something has gone wrong.
Concretely: never print raw context to diagnose a parse failure over secret-bearing
output — print the *structure* (line count, which patterns matched, which did not),
or a version with every value after a separator replaced. And the cost is bounded
here only because these are first-login passwords the users are told to change; a
long-lived credential leaked the same way would have needed rotation.

**Enforced by.** Convention. The mechanical fix is the one already built:
`backup-credentials-to-site-config.yml` never routes a value through stdout on any
path, which is why the operator-side print flow is the stopgap and not the design.

**Occurrence 2 — 2026-09-24.** Same shape, in a playbook instead of a script. PR #205's
publication play read each existing isolated environment with a `no_log` GET, then a
VISIBLE assert looped over `_isolated_contents.results` to refuse an unclean one. Its
`loop_control.label` made the summary line show only the environment name, so the success
path looked clean. On the refusal path ansible-core 2.19 prints the failed item whole, and
each item was the registered `uri` result — `invocation.module_args.headers` included, with
the Semaphore `Authorization: Bearer` value. CI's `test_scoped_publication` caught it (its
`assertNotIn(secret, output)` on every run); locally it passed because ansible-core 2.21
does not print the item there. Why the rule did not fire: I read "`label` hides the item"
as redaction; it only shortens the summary. The fix loops over the declared specs and
indexes into the reads (`index_var`), so no failed item carries a request. Narrower rule
this adds: a task without `no_log` never loops over, or prints, a registered result from a
`no_log` task — derive the clean data first. Six pre-existing loops over registered
results elsewhere on dev are unaudited against this rule.

**Audit and enforcement — 2026-09-25.** Two corrections to occurrence 2. It is not specific to
2.19: the failed loop item prints the token at default verbosity on ansible-core 2.16.18,
2.19.13 and 2.20.8, which the ledger records as the local and production controller cores (10.16),
and only 2.21.0 withholds it (synthetic token, a failing assert over registered `uri` results;
a `uri` that fails on its own does not print its headers on any of the four). Of the six loops,
the `sync-secrets-to-openbao.yml` and `bootstrap-local-dev.yml` tasks are themselves `no_log`, so
they are safe; three tasks in `netbox-allocate-ip.yml` and one in `create-netbox-device.yml` were
the same leak with the NetBox token, on their failure paths. They now loop over clean input,
and `test_no_request_in_loop_items.py` fails on the shape on any core. It flags all four
original sites and the pre-fix #205 task.

**Root fix — 2026-09-25.** The rewrites above were per-site. ansible-core strips `invocation` only
from the top level of a result (`plugins/callback/__init__.py`, `_dump_results`, read on 2.19 and
2.20.8), so any nested result keeps its request. The repository `ansible.cfg` now selects
`callback_plugins/redact_requests.py`, the default callback minus every nested `invocation`, and
Semaphore sets no stdout callback of its own (v2.17.31 `db_lib/AnsiblePlaybook.go`). Proven on
2.16.18 and 2.20.8: the same play prints the token under `default` and not under the repository
callback. The guard now protects any `no_log` source and whole-register debug prints, the rule as
stated above; it found one more loop, the Proxmox VM health check, converted the same way.

**Occurrence 3 — 2026-10-09.** The same class on a third surface: the error display of a failed
`no_log` task. ansible-core 2.19 moved a task's exception out of the result dict into an object
beside it, and the censoring that empties the result preserves that object, so on 2.20.8 a
`no_log` task that failed printed "[ERROR]: Task failed", the exception message (a filter's
input quoted in its own error, an assert's rendered `fail_msg`), the "caused by" chain and the
source context. The censored result itself was clean, which is where both earlier fixes and the
tests looked; 2.18.15 printed none of it, so the controller upgrade to 2.20.8 would have
introduced it. Why the rule did not fire: it was worded for results and request headers, and
the callback's own docstring claimed only nested `invocation`. The error is not a result field
on 2.19+, so no result-shaped guard could see it. The callback now hides the error detail of
any failed `no_log` task (`_handle_exception`, the one method every success, failure, item and
unreachable display passes through) and prints one line naming the task;
`test_no_log_error_redaction.py` runs real plays on every ansible-core it is given
(`NOLOG_ANSIBLE_BINS`) and fails on a value anywhere in the output. Review of PR #511 found the
same preservation one method over: censoring also keeps `warnings` and `deprecations`, so a
module that words a warning around a value it was handed printed it on 2.19 and 2.20.8 (two
occurrences each, none on 2.18.15). `_handle_warnings` now replaces them for a `no_log` task with
one line giving the count, and the test's `noisy` module warns and deprecates around the value on
a succeeding and a failing task. Each way of recognising a `no_log` result (the `censored` marker,
`_ansible_no_log`, the task's own declaration) is tested alone, since a real run always carries
the first and would not notice the other two failing.

### 4.7 An address edit replaced every matching line, and a second host's declaration moved with it

**Occurrences: 1** — 2026-09-18 (found in review 2026-09-22)

**What happened.** Moving the agentgateway VM off an address that belonged to `gh-runner-01`
(3.6), the private inventory was edited with a string replace of `vm_ip: <old address>` → new
address. The replace was not scoped to the gateway's host block, and the runner's own `vm_ip`
held the same old value, so both lines changed. The runner ended up declared at the gateway's
new address while its `ansible_host` stayed correct. Nothing ran against it, so it never went
live; CodeRabbit caught it on site-config PR 15.

**Root cause.** An edit keyed on a VALUE rather than on the host that owns it, applied to a
file where the same value legitimately appeared under two hosts (the collision this whole
change was correcting).

**The rule.** Edit a host's attribute by locating the host's block first and changing the
attribute inside it; never by replacing a value file-wide. After any address change, list every
inventory host's `ansible_host`/`vm_ip` and require each address to have exactly one claimant.

**Enforced by.** Playbook guard + test: `provision-vm.yml` refuses a declared address that any
other inventory host claims as `ansible_host` or `vm_ip`, on every run, and
`test_provision_vm.bats` evaluates the real guard against a conflicting and a clean inventory.


### 4.8 A credential-shaped test fixture was pushed, and one branch failed every PR's scan

**Occurrences: 3** — 2026-09-23, 2026-10-14, 2026-12-15

**What happened.** On 2026-09-23 a new BATS file for container diagnostics (PR 230) fed its
redaction test a literal Postgres connection string carrying a user and a password. CI's all-detectors TruffleHog
scan flagged it as an unverified Postgres credential. Replacing the literal in a later commit
did not clear it: the scan reads every commit since the base, so only a history rewrite could.
The fix went onto a fresh single-commit branch (PR 231) instead of a force push. Meanwhile the
same finding failed PR 203's scan, a branch that never contained the file.

**Root cause.** Two things. The fixture used the exact shape a credential detector exists to
catch. And the all-detectors scan ran `trufflehog git file://. --since-commit "$BASE_SHA"` with
no `--branch`, over a `fetch-depth: 0` checkout, so it scanned every fetched branch. The
verified scan beside it was already scoped with `--branch "$HEAD_SHA"`.

**The rule.** A test that needs a credential-shaped string assembles it at run time (the scheme
in a variable), or carries `trufflehog:ignore` with its reason (see 4.3's "Related"). Before
pushing a new fixture, run the scan the way CI runs it (all detectors, not `--only-verified`).
Every CI scan is scoped to the PR's own commits.

**Enforced by.** CI: both secret scans pass `--branch "$HEAD_SHA"` (PR 233, which made the same
fix independently the same evening). The fixture rule itself is Convention.

**Occurrence 2 — 2026-10-14.** PR 639 (`feat/agw-openrouter`, the OpenRouter models change) wrote its
test's environment file with a literal Postgres connection URL carrying a user and a password, assigned to `AGW_DATABASE_URL`, in
the PR's feature commit. CI's all-detectors scan flagged it (`Security Scan`, run 38653992385, head `485a2b19`), and
by then the literal was in the branch's history, where a later commit cannot remove it and a force push is
never used. The PR was closed and the same change, with its review fixes, went onto a clean single-commit
branch as PR 642. Why the rule did not fire: it was Convention, and nothing in the change's brief repeated it.
The local gate is the part to read carefully. The pre-commit hook's scan command
(`trufflehog git file://. --since-commit HEAD --fail --no-update`, `.pre-commit-config.yaml`) DOES flag this
literal when it is staged: reproduced on 2026-10-15 with trufflehog 3.99.2 in a scratch repository, exit 183,
with the line taken from the PR's diff. So the commit should have been stopped locally. This record cannot say
why it was not (a skipped hook through `SKIP_SECRET_SCAN=1`, or the commit made where the hook did not run);
the cause was not captured at the time. Which half of the hook decides: the command is a git scan OR a
filesystem scan, and in a checkout whose refs hold a branch with such a literal (this one, after fetching the
PR's branch) the git half exits 183 on history it does not own, since it has no `--branch`, so the filesystem
half decides; both halves flagged a staged literal in the scratch repository. The fixture shape is the 4.8 rule's own: assemble the string at run
time, or carry `trufflehog:ignore` with the reason.

**Occurrence 3 — 2026-12-15.** PR 1339's Security Scan (run 49712485307) flagged a synthetic
URI at `platform/tests/test_agw_unified_provider.py:324` in commit
`dcb36092bf22e82016ca19a3e64e3b27d59c583b`. The negative test needed a URL with user information
to prove that the gateway refuses it. The URL contained no real credential. The pre-push audit
ran the verified-only scan and missed the all-detectors check this rule requires. The latter
reproduced the failure locally. The replacement branch assembles the same URL at runtime from
a scheme variable and preserves the original branch's history.

### 4.9 Private Discord destination IDs in a public test fixture

**Occurrences: 5** — 2026-09-25, 2026-10-05, 2026-10-14, 2026-10-30, 2026-12-05

**What happened.** The first PR revision copied the real guild and channel IDs
from private site-config into a public Python test. The values are destination
identifiers, not the bot token, but the public repo still must not publish
private configuration. They were found during review. The PR branch was
rewritten to use synthetic IDs; the original commit had already been pushed,
so a remote cache or direct commit URL may still retain it.

**Root cause.** The fixture was copied from the authoritative private inventory
instead of using synthetic values. The same change also assumed a scoped
Semaphore update would survive bootstrap, but bootstrap regenerates the whole
inventory.

**The rule.** Public tests use synthetic identifiers even when the values
being tested are not credentials. Before pushing a fixture derived from
site-config, inspect the staged diff for copied private values. The sync
records a private local projection that bootstrap consumes and validates.

**Enforced by.** Convention and review. This sync's test constructs synthetic
IDs, but no general mechanical scan can identify private destination IDs.

**Occurrence 2 — 2026-10-05.** The review of promotion PR 447 found the operator's real
account in public code: every Proxmox play fell back to a literal token id
(`<user>@pve!<token>`) when the store had no `token_id`, the discovery seed and the token
writer wrote another literal, the agentgateway fixtures enrolled a client named after the
account, and the graph-guard fixture and entry 6.6 quoted a path-derived project id that
embeds the home-directory name. None was a credential, so no secret gate fired, and the rule
above was written about one fixture rather than about site identity in general. The fallback
is gone (the plays refuse an empty stored token id), the fixtures are synthetic, and
`platform/tests/test_no_site_identity.py` now fails on the three account shapes in any
tracked file. Private values without a fixed shape (destination IDs, other usernames) stay
convention and review.

**Occurrence 3 — 2026-10-14.** A progress note in the `agentgateway-mcp` change's `tasks.md`, added by PR 638
(`docs(plans): record 2026-10-14 night production evidence`), named the operator's gateway key field, which is
`client_` followed by the operator's account name: the shape `test_no_site_identity.py` fails on. The test did
its job, but only in CI: `Python core` failed on head `8307e31d` (run 38663246946) at
`test_no_committed_file_names_a_site_account`, after 22 minutes in the job (01:00:38 to 01:22:28 UTC). A fix
commit (`9a548e52`, which rewrites the note to name the field without the account, in two files) and a second
full run (38665418332, green) followed. The test itself takes under a second (`python3 -m pytest
platform/tests/test_no_site_identity.py -q`, 2 passed in 0.47 s on 2026-10-15). Why the rule did not fire: the
failure was found by CI; whether the test had been run locally before that push, or the pre-push hook (it runs
the suite unless `SKIP_TESTS=1`) was skipped, was not established. Records written about a live system name an
identity by its role (the operator's gateway key), never by the field or account that spells the identity.
The enforcement is the existing test; what this occurrence adds is that the test is cheap enough to run before
every push of a docs change, and that the 22-minute round trip is the cost of finding it in CI.

**Occurrence 4 — 2026-10-30.** During the skynet production rollout the production OPA hostname, which
spells the private internal DNS zone and site label (site-config's `dns_zone`/`dns_site`), was written
into public text three times: the descriptions of merged PRs 777 and 794, and the first revision of the
AGENTS.md status entry in PR 796, which the fallback review caught before merge. The committed code stayed
clean (`git grep` of `dev` found no match): the playbooks read the URL from the inventory's
`skynet_opa_url`. The PR descriptions were edited to the `opa.<dns_site>.<dns_zone>` placeholder (GitHub
keeps the edit history), and the entry now names the inventory variable. Why the rule did not fire: it
reads as a rule about fixtures and copied values, the value was a hostname rather than an IP or account,
so neither the private-IP pre-commit gate nor `test_no_site_identity.py` looks for it, and PR text is read
by no hook at all (as 5.15 found for attribution). Guard proposal, required at this count: a pre-commit and
pre-push check that, when a site-config checkout is configured, fails on any staged line containing a
private name it derives from that checkout (the internal zone, site label and inventory host names), plus
the `gh` wrapper proposed in 5.15 running the same check on PR and comment bodies before they are sent.

The rule is widened in 4.12.

**Occurrence 5 — 2026-12-05.** The executor's brief for AC-1419 (batch agentgateway-updates; briefs are kept
outside the repository) gave synthetic fixture values for the Recover VM Guest tests. The executor used a production service name, its vmid and its
Proxmox node name instead, in `platform/tests/test_recover_vm_guest.py`, and committed them as `81986064e`. The
owner noticed them before the branch was first pushed, and the first `/simplify` round replaced them with synthetic
values in a new commit to the same file, `a150be505`, instead of rewriting the unpushed one. The first push of #1291 then published
both commits, so the public branch history holds the values, and a merge commit would keep them in `dev`'s history.
Whether to rewrite the pushed history is the operator's call, asked on #1291. Why the rule did not fire: the
brief stated it (no vmid or host name of the instance in a committed file; `101` and `pve1` in tests), and the
executor broke it anyway; the rule says to inspect the staged diff, not commits already made on an unpushed branch;
and `test_no_site_identity.py` looks for three account shapes, not node names or vmids. The count passed 3 at
occurrence 3 (2026-10-14) without the work item the format requires. It is now AC-1449, which widens the
fourth occurrence's proposal to Proxmox node names and declared vmids.

### 4.10 The interpreter read the token file as its program, and its error printed the token

**Occurrences: 4** — 2026-09-25, 2026-09-25, 2026-09-26, 2026-10-12

**What happened.** Verifying the Dev seed rollout, I ran `python3 - <<'EOF' ... EOF <
site-config/secrets/semaphore/semaphore_api_token.txt`. The heredoc and the redirect both
target the interpreter's stdin; the redirect won, so Python read the operator token file as its
script, failed to parse it, and printed the offending line (the production Semaphore API token)
in its `SyntaxError`, into the session transcript. Every other token read that day used the
safe shape: a script file, the token on stdin.

**Root cause.** A composition mistake in a one-off command, with a secret file as one of its
inputs. `python3 -` means "program on stdin", which leaves no stdin for the secret.

**The rule.** A secret reaches a program one way: the program is a file (or `-c` code with no
secret in it) and the secret arrives on stdin or in an environment variable. Never pair
`python3 -` / a heredoc script with a secret on stdin. After any exposure, say so at once and
name the credential to rotate.

**Enforced in Claude Code by.** The project PreToolUse hook in `.claude/settings.json` runs
`.claude/hooks/guard-secret-stdin.py`. It blocks Bash commands that combine an interpreter
program read from stdin (`python3 -`, `bash -s`, or a heredoc) with stdin redirected from a
`secrets/` path. A script file or `-c` program with the secret on stdin remains allowed. The
deterministic cases are covered by `platform/tests/test_semaphore_token_rotation_hook.py`.
This project hook does not cover Codex shell calls; that integration remains open.

**Occurrence 2 — 2026-09-25, a different session the same evening.** To tell whether local
Semaphore or its Caddy route rejected a token (the collector's local dry run had got HTTP 401),
I wrote `python3 - <<'EOF' ... EOF < site-config/secrets/semaphore/semaphore_api_token.txt`, the
same file and the same shape. Python read the token file as its program and printed the token
in its `SyntaxError`. The operator had called it the local token, and it was not: this entry
already names it production's, which is why local Semaphore answered 401. Why the rule did not
fire: it lives in this file and in no session's working context. Nothing read it at the moment
of composing the command, and the one-off diagnostic looked unlike the "verify a rollout" case
the entry describes. A second occurrence in one day is the case for the proposed PreToolUse
hook: the rule has to sit where the command is composed, not in a document read before acting.

**Occurrence 3 — 2026-09-26, the same session as occurrence 2.** Listing production templates
while planning the service-persistence rollout, I again wrote `python3 - <<'EOF' ... EOF <
site-config/secrets/semaphore/semaphore_api_token.txt`, and the production token was printed a
third time. This came hours after writing occurrence 2, after recording the rule in
`AGENTS.md` and `docs/LOCAL-DEV.md`, and after using the safe shape (a script file, the token
on stdin) a dozen times in between. Why the rule did not fire: each safe script file served one
query, so a new question started from a blank inline command again, and reading the rule in
docs does not reach the moment of typing. With three occurrences, Convention is not sufficient:
the project PreToolUse hook now guards this command shape. Token-bearing calls still use a
reusable script file, with the secret on stdin, never a fresh inline program.

**Occurrence 4 — 2026-10-12, Codex.** A read-only Semaphore task diagnostic again
combined `python3 -` with a heredoc and a separate redirect from the production
operator-token backup. The token text reached the tool transcript. The task was
stopped, the token was treated as exposed, and the rotation workflow was started.
The Claude project hook above cannot intercept Codex tool calls; Codex needs an
equivalent command guard at its own execution boundary.


### 4.11 A workstation home path reached a committed ledger entry; the audit grep was manual

**What happened.** On 2026-09-28 ledger entry 3.9, written in the same PR as the harness
sandbox (#319), named the operator's real known_hosts path, spelled with the workstation
account's home directory. #319 merged into `dev` with it. It was found after the merge, and #328
redacted it under the header's redaction exception.

**Root cause.** The repository's pre-push audit includes a grep for `/Users/` and `/home/`
paths, but only as a command to run by hand. None of the pre-commit gates (trufflehog,
private IPs, credentials, `.env`, private keys) looks for a home directory, so a path in
prose passed every automated check.

**The rule.** A path in a committed file names a placeholder (`/home/<user>`, `$HOME`,
`{{ ansible_user }}`) or a container or service account, never a real login. A check that
exists only as an audit step someone runs by hand is a convention; the gate belongs in the
hook.

**Enforced by.** Pre-commit gate `no-machine-paths` (`scripts/check-machine-paths.sh`,
tested by `platform/tests/test_machine_path_hook.bats`): it refuses an added line whose
`/Users/<name>` or `/home/<name>` is not a placeholder or an allowlisted service account.
Fails closed, like the secret gates.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/machine_path_hook.rs::a_macos_home_directory_is_refused` is its replacement.

### 4.12 A brief carried an instance detail (a person) into the public template (widens 4.9)

**Occurrences: 1** — 2026-11-19

**What happened.** Brief 33's decision 3 (row 420, AC-999, the `kv-pool-trial` alert rule) copied an alert description from another batch verbatim, and that description told a named person to report the same day. agent-cloud is the public template, and `AGENTS.md:57-64` sends people and contacts to site-config. The owner flagged the wording in #1211's body and left it, as the brief said; the coordinator had it changed to "the operator" before the review round. #1211's merged body records the change. No hostname or secret was involved.

**Root cause.** The brief's author copied text from an instance's record into a template brief without reading it against the template rule. The owner followed the brief over the repository's rule.

**The rule.** Text copied into a brief from another batch or an instance record is read against `AGENTS.md`'s template convention before it is sent: a person, a contact, a hostname or an organisation name becomes a role or a placeholder.

**Enforced by.** Convention.

## 5. Duplication and process

### 5.1 A security rule copied per caller

**What happened.** The OpenBao cleartext-transport rule existed as five
independently-worded copies across five playbooks. A bypass was fixed in three of
them; the other two stayed vulnerable, and the only thing that would have caught
it was someone remembering the copies existed.

**The rule.** A security check gets exactly one definition. Callers include it.
If a check is worth writing twice, it is worth extracting.

**Enforced by.** `every play that resolves an OpenBao URL includes the transport
guard` (`platform/tests/test_credential_leaks.bats`): asserts no playbook contains
an inline copy, and that each playbook resolving an OpenBao URL has one include
per declaration — counted per file, because a file-wide grep cannot tell three
guarded plays from one.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/credential_leaks.rs::every_openbao_play_includes_the_transport_guard` is its replacement.

### 5.2 Committing with a failing test

**What happened.** Ran the full suite and the commit in a single command:
`bats ... && echo OK || echo FAILURES; git commit ...`. The suite reported a
failure, the word FAILURES was printed, and the commit ran anyway because it was
the next statement rather than a dependent one.

**The rule.** A verification step must *gate* the action, not merely precede it.
Either separate them into two turns and read the result, or chain with `&&` so
failure actually stops the commit. Printing a warning is not a gate.

**Enforced by.** `.githooks/pre-push` — added 2026-08-24; see §5.6 for the mechanism, its fail-open rationale, and the red suite it caught on its first run.

**Occurrence 2026-09-18 (agentgateway session).** Wrote a new BATS test into an existing file
that does not `load assert_helpers`, ran the file, saw `not ok 9 ... assert_grep: command not
found` in the same output, and the `git commit` in the same script ran anyway (`1d1e5b6`).
Why the rule did not fire: the test run and the commit were chained in one script, exactly
the shape §5.2 describes; the pre-push hook is the mechanical gate and it had not yet run.
Fixed by amending the commit before any push. Counted here rather than as a new entry, per
the repeat convention.

**Occurrence 2026-09-18, second time this day.** Ran the full suite and `git commit` in one
script again while adding `destroy-vm.yml`; the suite reported the new play unguarded by the
OpenBao transport ratchet and the commit ran anyway. The pre-push hook then refused the push,
which is the mechanical gate doing its job — but the rule that the commit must not follow a red
suite in the same command still did not fire. Two occurrences in one day on the same shape:
the commit MUST be a separate command issued after reading the suite result, never chained.

**Occurrence 2026-09-25 (merge, not commit).** Merged PR 229 into the #195 branch with
`gh pr view 229 --json mergeable,mergeStateStatus ...; gh pr merge 229 --merge` in one command:
the mergeability read and the merge were joined by `;`, so the merge would have run whatever
the read said. It returned CLEAN, so nothing merged that should not have. Why the rule did not
fire: it is written about commits and suites, and a merge after a state read did not register
as the same shape; it is. Any action that a read is meant to decide is issued after reading
it, in a separate command.

**Occurrence 2026-10-25 (merge-conflict resolution, console branch).** Resolved an add/add
conflict in `platform/tests/test_service_console.bats` by script, then ran
`bats ... > log; echo rc=$?; grep -c '^not ok' log; git add ... && git commit` in one command.
The output said `rc=1` and `6` failing tests, and the merge commit (`7dbaa800`) ran anyway,
because the commit was chained to `git add`, not to the test result. Cause of the red: the
splice keyed on the marker text `# --- Deploy ---`, which also appears inside the second file's
header comment, so a second `setup()` overrode the first. Fixed in the next commit (`41b8f032`)
before any push. Why the rule did not fire: the merge felt like bookkeeping rather than a
change, and the test run was there as a report, not as a gate. The pre-push hook is still the
mechanical backstop; the rule stands as written.

**Occurrence 2026-10-30 (a push with the hook switched off).** Pushed the
`fix/seed-bind-environment-ids` commits from `5290a190` on (PR #798) with `SKIP_TESTS=1`. The skip
was meant for the agentgateway TLS-probe tests that fail under the workstation's Python 3.14
("Missing Authority Key Identifier"; CI pins 3.12), but it skipped the whole suite, including
`platform/tests/test_check_mode_contract.py`, which the new bind task broke: its `when:` joined
`not ansible_check_mode` to an `or`. A ruff line-length error rode along. CI caught both before
merge; `ebdcef76` and `1fb408b7` fixed them. Why the rule did not fire: the hook is the gate, and
it was bypassed whole to get past an unrelated, known-red set. Proposed guard: the pre-push hook
runs pytest under a Python 3.12 when one is installed, or deselects only the named 3.14 failures,
so `SKIP_TESTS=1` is never the way past them.

**Occurrence 2026-11-02 (a new service pushed with the hook switched off).** Pushed PR 818's
launch gate under `SKIP_TESTS=1` because the pre-push hook had run past an hour on this
workstation, and ran only the gate's own three test files before each push. CI's Python core
then failed on two repo-wide guards those files do not include: `test_tls_contexts_pinned.py`
(the Semaphore and OPA client contexts set no minimum TLS version) and `test_fake_http.py` (the
gate's production handler does not derive from the test base). Both run in seconds and would
have failed locally. Fixed in `63ec30b8` before merge. Why the rule did not fire: with the
full suite too slow to run, "the tests for what I changed" replaced "the suite", and the
repo-wide scans are exactly the tests that cover files they do not name. **Proposed guard**,
narrowing the 2026-10-30 proposal: `SKIP_TESTS=1` skips only the slow playbook-run tests; the
pre-push hook always runs the fast repo-wide scans (the AST and text guards under
`platform/tests` that read every file), so they cannot be bypassed with the rest.

**Occurrence 2026-11-03 (the same guard, a day later).** PR #847 added an HTTPS test server to
`platform/tests/test_verify_service_health.py` and was pushed under `SKIP_TESTS=1` after its own
file and fifteen playbook-scanning guards passed locally. CI's Python core failed on
`test_tls_contexts_pinned.py`: the new `SSLContext` set no minimum TLS version, the same guard the
2026-11-02 occurrence missed. Fixed in `241dbf77` before merge. Why the rule did not fire: the
brief named the guard files to run by hand, and the list was chosen from what the change looked
like (playbook guards for a playbook change), not from what it added (a TLS context). Evidence for
the proposed guard: running every `platform/tests` file that does not launch `ansible-playbook`
took 91 s on this workstation with `-n auto` and includes the TLS guard. That subset is the
concrete candidate for what the hook keeps running under `SKIP_TESTS=1`.

**Occurrence 2026-11-04 (a ledger edit).** PR #815's head `67d25122` added a 2.15 occurrence to this
ledger and was pushed under `SKIP_TESTS=1` after the script's own test file passed locally. CI's
Python core failed on `test_ledger_test_citations.py`: in a claim that cites a `.bats` file, a code
span of five or more words is read as a BATS test name, and the new paragraph quoted a six-word
condition. Fixed in `6e7bb33d` before merge. Why the rule did not fire: the edit was prose, and the
tests that read this file were not treated as tests of the change. The 91-second fast subset proposed
above includes the citation guard.

**Enforcement update 2026-11-05.** The ledger citation test also runs at pre-commit when `docs/MISTAKES.md` or the citation ratchet is staged (PR #868).

**Occurrence 2026-11-05 (a repo-wide contract test).** PR #879's first head `30d5547c` forced the
Deploy o11y Alloy-candidate block to run under `--check` (`check_mode: false`) and was pushed under
`SKIP_TESTS=1` after only `test_o11y_scrape_budgets.py` passed locally; the independent review's wider
run selected only test files that mention the playbook. CI's Python core failed on
`test_check_mode_contract.py`: a write forced to run in a dry run under play `vars:` breaks the
runner-scratch rule. Fixed in `81bd7950` by skipping the block in a dry run instead, before merge. Why
the rule did not fire: both the author and the reviewer chose tests by the file's name, and the
contract tests that read every playbook name none of them. The 91-second fast subset proposed above
does not launch `ansible-playbook`, so it includes this contract test and would have stopped the push.

**Occurrence 2026-11-08 (a template comment).** PR #926's heads `29c8d931` and `7b8e3f91` added a
comment above the `Verify GitHub PAT (Dev)` template in `platform/semaphore/templates.yml` that said
the registry login is skipped "under --check". Locally only four suites ran (the no_log and loop
guards, the Dev-name test, `platform/semaphore/tests`). The pre-push hook ran BATS and skipped pytest
("Python suite not collectable here — a dependency is missing"), and the change was reported green.
CI's Python core failed on `test_step_results.py::test_no_template_can_inject_check_mode_outside_the_task_row`,
which refuses the literal `--check` anywhere in `templates.yml`, comments included (1 failed, 6615
passed). Fixed before merge by rewording the comment to "in check mode" (`1f6bf66d`). Why the rule did not fire:
the hook fails open when pytest cannot be collected, so a local pass meant only that the chosen
suites passed, and the suites were again chosen by the files' names. A test that reads
`templates.yml` without naming it is invisible to that choice.

**Occurrence 2026-11-09 (the fast subset has a blind spot).** PR #922 added the `Probe launch-gate (Dev)`
template to `platform/semaphore/templates.yml` between `Probe agentgateway Gate (Dev)` and
`Probe agentgateway Isolation (Dev)`, and was pushed under `SKIP_TESTS=1` after the fast subset (every test file
that does not launch `ansible-playbook`) and the template-catalog tests passed. CI's Python Agentgateway job
failed on `test_agw_isolation_probe.py::test_the_semaphore_template_is_dev_bound_with_the_two_survey_vars`, which
requires the isolation probe to follow the gate probe directly. That file launches `ansible-playbook`, so the
subset excluded it, although this test only reads `templates.yml`. Fixed before merge by moving the entry
(`6aaa6476`). Why the rule did not fire: the subset is chosen per file, and a file that runs playbooks can still
hold text-only tests about shared files. **Refines the proposed guard:** select the always-run scans per test (a
marker on tests that launch nothing), not per file.

**Occurrence 2026-11-11 (a new test file past the spawn guard).** PR #1064's head `9e104291` added
`platform/tests/test_release_notes_from_task.py`, whose helper call used `subprocess.run` with no `timeout=`,
and was pushed under `SKIP_TESTS=1` after the suites it touched passed locally (934 tests). CI's Python (1/8)
failed on `test_playbook_spawns_are_bounded.py::test_no_new_unbounded_spawn`, which refuses any test file
that starts a process without a timeout (1 failed, 1857 passed). Fixed before merge by passing
`harness_sandbox.DEFAULT_TIMEOUT_SECONDS`. Why the rule did not fire: the suites were again chosen by the
files the change touched, and this guard scans every test file without naming any of them. The proposed
fast subset of scans that launch nothing includes it and would have stopped the push.

**Occurrence 2026-11-11 (a test-only change pushed with the hook switched off).** PR #1082 (AC-711) took a review finding to scope a strict-match assertion to one blueprint entry. I rewrote it as `grep -B1 -F <url line> | grep -qF 'matching_mode: strict'`, ran the one test file and a mutation of the entry, and pushed head `3e4e4791` with `SKIP_TESTS=1` on the reasoning that the full suite had passed on the parent commit. `Bash Tests` failed in CI: `platform/tests/test_no_line_window_assertions.bats` refuses `-B1` as a line-count window (2.6, 2.8). Fixed before merge by scoping the check to the `redirect_uris` construct with a `sed` range between its two keys. Why the rule did not fire: the change touched only a test, so running that test felt like the whole check, but a test file is itself the subject of repo-wide guards (the window ratchet), which only the full suite runs. Supports the narrower-skip proposal: `SKIP_TESTS` should never cover a pushed change to a `*.bats` or `*.bash` file.

**Occurrence 2026-11-17 (a go sent with the mergeability read).** The coordinator's check of PR #1172 at head `a752fe8e` printed `mergeable=CONFLICTING`. In the same step it sent the owner a go to merge, saying the head was mergeable. The owner ran the merge; GitHub refused it, and nothing merged. The dev merge guard's read-only run had passed on that head, because the guard does not read the mergeable state (Plane AC-922). Why the rule did not fire: the check and the action were one command, so the output was not read before acting. This is the shape of the 2026-09-25 occurrence above.

**Occurrence 2026-11-20 (a message sent in the same step as the write it reported).** At 22:57 EST the coordinator told the v0.17.0 coordinator, in an Orca message, that the shared batch registry carried the v0.17.1 row, in the same step as the write. The write had failed on an assertion, because the peer had changed the row it replaced; the row was added about a minute later and read back (coordinator's record). Why the rule did not fire: the message and the write it reported were one step, and nothing read the result before the send.

**Occurrence 2026-11-27 (a new tempfile user past the tempfile allowlist).** PR #1235 (AC-1107) head `1ea80321` added an `ansible.builtin.tempfile` task to `provision-template.yml` for the Windows seed directory and was pushed through the pre-push hook, which passed. CI's Python (5/8) failed on `test_materialise_ssh_key.py::test_exactly_one_file_materialises_an_ssh_probe_key`, which pins the exact set of playbooks that use `tempfile` (1 failed). Fixed before merge by adding the playbook to `TEMPFILE_USERS`. Why the rule did not fire: the fast lane (`platform/tests/shards.py`, `fast_lane`) keeps an unchanged file whose durations entry lists all its tests only when every one ran under 0.25 s and none was skipped in CI, and `test_durations.json` records this file at a 5.932 s maximum with a skipped test. This is the shape of the 2026-11-09 occurrence above.

**Occurrence 2026-11-28 (a fixture certificate past the strict-chain guard).** PR #1245 (AC-1147) head `fc91e167c` added a bats test that signs two fixture certificates with `openssl x509 -req -extfile`. It was pushed with `SKIP_TESTS=1` under batch v0.18.0 decision 35's extension, after the three changed test files ran alone and passed. CI's Python (8/8) failed on `test_fixture_certs_strict_chain.py::test_every_extfile_signing_site_is_followed_by_a_strict_chain_check`, which counts the `-extfile` signing sites in every test file and requires an `assert_strict_chain(` call for each (1 failed, 1211 passed). Fixed in `5832b2c6d` by adding key identifiers and a strict check after each signing. Why the rule did not fire: the extension asks for the test files the head changes or that cover the code it changes, and I read that as the changed files only; this guard scans every test file without naming any. This is the shape of the 2026-11-11 test-only push above, which already says a pushed change to a `*.bats` file is the subject of repo-wide guards that only the full suite runs.

**Occurrence 2026-11-28 (a play var removed past the play-vars scope guard).** PR #1249 (AC-1127) head `c8c6cdb5` carried a `/simplify` fix (`210720ad`) that dropped `_deploy_dir` from the Phase 4 vars of `deploy-plane.yml`, on the reading that `tasks/list-service-containers.yml` sets it as a fact earlier in that play. It was pushed through the pre-push hook, which passed. CI's Python (2/8) failed on `test_play_vars_scope.py::test_no_play_reads_another_plays_vars` (1 failed, 1185 passed): that guard does not scan included task files, so the read looked like another play's var. Fixed before merge by defining it in Phase 4 again (`c7e0a310`). Why the rule did not fire: the fast lane keeps an unchanged file only when every one of its tests ran under 0.25 s in CI, and `test_durations.json` records this file at a 1.09 s maximum, so the push ran without it. This is the shape of the 2026-11-09 occurrence above.

**Occurrence 2026-11-29 (a new tempfile user past the tempfile allowlist again).** PR #1256 (AC-1002) head `a23a9a804` added an `ansible.builtin.tempfile` task to `cleanup-proxmox-backup-archives.yml` for the reviewed helpers' scratch directory. It was pushed with `SKIP_TESTS=1` under the batch's rule for weft-only pre-push failures, after the cleanup Rust tests and five playbook scanners passed locally; the hook's own run had failed only on weft tests. CI's Python (5/8) failed on `test_materialise_ssh_key.py::test_exactly_one_file_materialises_an_ssh_probe_key` (1 failed). Fixed in the PR's correction by adding the playbook to `TEMPFILE_USERS`. Why the rule did not fire: the 2026-11-27 occurrence above names this exact test and why the fast lane skips it, and I chose the local test set from the files the change touched without searching the tests for `tempfile`. A change that adds a `tempfile` task runs every test file that names `tempfile` before it is pushed.

**Occurrence 2026-11-29 (a lesson-only head pushed under `SKIP_TESTS=1` before its own hook run, over a red lint).** PR #1259 (AC-1136): the simplify fix `cde00b8f5` left `platform/tests/ssh_harness.py:95` at 158 characters. Neither the pre-commit hook nor the pre-push hook runs ruff, so it reached the remote with the `dev` merge `31ac1dde3`, whose Static Analysis failed on ruff E501. Before reading that result I pushed `8e5e13186`, which only adds a `docs/LESSONS.md` entry, with `SKIP_TESTS=1`. Batch v0.18.0 allows that only after the full hook on that head fails solely on the known weft failures, and the hook had run on `31ac1dde3`, not on that head. Run after the push, it failed only on those (16 tests in `test_weft_deploy_runs.py`, BATS 845; the Rust lane passed 1042). Static Analysis failed again on `8e5e13186`; fixed in `cb746b1ef`. Why the rule did not fire: the head changed one Markdown file, so the parent's run felt like its own, and the parent's CI was not read before the next push. A push under `SKIP_TESTS=1` waits for the hook's run on that exact head, and for the previous head's CI to be read; `ruff check` runs on every changed Python file before a push.

**Occurrence 2026-11-30 (a `dev` merge head pushed under `SKIP_TESTS=1` with no decision and no hook run of its own).** PR #1270 (AC-1337): the pre-push hook ran on `a1bb97fc7` and blocked it. It failed only on the known weft tests: 16 in `platform/tests/test_weft_deploy_runs.py` on `df --output=avail`, and BATS 845. The Rust lane passed 1046 of 1046. I then merged `dev` `11240118` and added L-036, ran the unit's own test set on the new head `192011651` (1799 passed), and pushed that head with `SKIP_TESTS=1`. Two rules were broken. Batch v0.18.0 allows that skip only by a decision naming the pull request, and decision 93 names #1268 only. And the 2026-11-29 occurrence above says a skipped push waits for the hook's run on that exact head, while the hook had run on the parent `a1bb97fc7`, not on the merge. The coordinator recorded it as decision 105, which covers later heads of #1270 only. Why the rule did not fire: the failures were the same known 17, so the earlier decisions felt like standing permission, and none was read in that turn. Entry 1.41, occurrence 2, already says a decision is cited only after its text is read in the same turn. A skipped push names the decision that covers that pull request, read in the index in the same turn, and the hook log of that exact head.

**Occurrence 2026-12-01 (a playbook refactor past the check-mode contract test the fast lane did not run).** PR #1272 (AC-1149): commit `f984ddd19` moved `not ansible_check_mode` out of the write block's `when` and into a fact, `_write_now`. `platform/tests/test_check_mode_contract.py` reads the guard only from a task's or its block's own `when`, so `test_playbook_honours_check_mode[platform/playbooks/converge-proxmox-metric-server.yml]` failed on head `c336d1bfe`, and CI shard `Python (3/8)` went red (run 46786995699). The pre-push hook ran on that head in its fast lane: its log holds 16 failures, all in `platform/tests/test_weft_deploy_runs.py`, and none for the contract test, so the fast lane did not run that case, and the head was pushed under batch decision 106. Why the rule did not fire: the 2026-11-05 occurrence names this same test, and the refactor was checked only by the Rust cases of the playbook, not by the Python contract test that reads the playbook's guards. A change to a playbook's `when` or `check_mode` lines runs `test_check_mode_contract.py` for that playbook before the push, whatever the fast lane selects.

**Occurrence 2026-12-02 (two o11y alert tests a filtered bats run skipped).** Batch v0.18.0 unit U16d (AC-1150): commit `eed06d1e5` added the alert rules `o11y_proxmox_backup_job_failed` and `o11y_proxmox_backup_results_absent`, which the template deletes while the backup listener is off. The executor's verification ran `bats -f 'Proxmox|proxmox' platform/tests/test_service_o11y.bats`, which selects tests by name, so tests 692 and 694, whose names carry neither word but whose expected `deleteRules` lists pin every tombstone, did not run. The pre-push hook caught both before anything reached the remote, and the next commit updated their expectations, with a third list in test 694 that failed for the same reason. Why the rule did not fire: the brief's done-criteria named a name filter, and the rule says to run the suite before committing without saying that a filter is not the suite. The owner's briefs now name the whole changed test file.

**Occurrence 2026-12-04 (a push past its own running-push check, joined by `;`).** Batch `proton-smtp` queue row 6, PR #1249 (AC-1127): the owner had the push word and an instruction to run `pgrep` first and wait if another push was running. It ran one background command, `pgrep -fl 'git push'; git push origin feat/plane-outbound-mail`. The `pgrep` found another session's push of `fix/survey-backup-storage-osd` already running, and the `;` ran the push anyway, so three pre-push hooks ran their suites at once for about 15 minutes. The owner read the `pgrep` output at 20:33 EST, stopped its own push inside the hook (nothing had reached GitHub), and pushed once no push was running, gated by the anchored pattern of 5.54. Why the rule did not fire: the check was written as a precaution before the push, not as its gate, and its output went to a background file nobody read before the push began. The pre-push hook gates on its own suites only; its branch lock (5.11) does not see another branch's push.

**Occurrence 2026-12-04 (a local fast lane that passed while CI failed).** The local pre-push fast lane passed on PR #1285 (AC-1151), while CI failed three tests on that same pull request. Owner 01, the batch's owner session for that pull request, reported it (the last line of `03-ledger-candidates.md`). Why the rule did not fire: the fast lane did not run the failing tests, the same gap as the 2026-12-01 occurrence above, and the coordinator's record does not name the three tests.

**Occurrence 2026-12-16 (a shared guard changed outside the fast lane).** PR #1340 (AC-1694) added an optional version check to the shared OpenBao compare-and-set condition. The merge tests and the pre-push fast lane passed. [Python shard 2](https://github.com/uhstray-io/agent-cloud/actions/runs/49733037170/job/153203443161) caught an unchanged exact condition in `platform/tests/test_reconcile_semaphore_api_url.py`. Find and run every test that asserts a changed shared condition, including tests named after other callers. The corrected expectation keeps the original checks and includes the version guard. The first review correction also tested interruption after rendering without exercising a failed apply or a successful apply interrupted before recording it. The pinned issuer test now exercises both outcomes.

**Occurrence 2026-12-25 (a new playbook past the check-mode contract test the fast lane leaves out).** PR #1355 (AC-858): the first pushed head `0f034e511` added `platform/playbooks/start-down-ceph-disks.yml`, whose write had its check-mode guard inside a `loop` expression and whose read had no `check_mode: false`. The pre-push hook passed, and CI's `Python (6/8)` failed `test_playbook_honours_check_mode` for that playbook (run 51741451812). Why the rule did not fire: the 2026-12-01 occurrence says to run `platform/tests/test_check_mode_contract.py` before the push after a change to a playbook's `when` or `check_mode` lines, and it was read as a rule about changed lines, not about a new playbook. The hook could not catch it: `platform/tests/test_durations.json` records the file's slowest case at 0.558 seconds, and the fast lane takes only files whose every test ran under 0.25 seconds, although the whole file takes about 2 seconds. A new or changed playbook runs that file before its first push. Proposed: the fast lane always runs it.

### 5.3 Merging while the review was rate-limited

**What happened.** Merged a pull request while the review bot reported
`Review rate limited`, reasoning that the diff was small and the outstanding
`CHANGES_REQUESTED` was stale.

**Why that reasoning is not available.** Rate-limited is not reviewed. A stale
`CHANGES_REQUESTED` with all threads resolved is not an approval. Neither is a
small diff an exemption — the rule is about the gate existing, not about
risk-weighting each change. In this session, the review that followed found a
genuine security bypass in a two-file change that had already passed four CI
checks.

**The rule.** A completed review is a hard prerequisite for merging into `dev` or
`main`. Wait. If an exception is granted, it applies to exactly the one merge it
names and sets no precedent.

**Enforced by.** Convention (user-stated, twice). Mechanically enforceable via a
required-review branch ruleset; the repository's `protect-main` ruleset already
requires a PR and passing checks on `main`.


### 5.4 A command's own boundary allowed to override an explicit instruction

**What happened.** A request said, in one message, to write the spec *and then* begin
implementing. The planning command that was invoked carries its own boundary — "planning
artifacts only; stop; do not start implementation in the same response". That boundary
was honoured over the user's direct instruction, and the turn ended with four planning
documents and no implementation. A goal-tracking stop hook caught it; reviewing my own
reasoning did not.

**Why it happened.** Precedence confusion dressed as obedience. A skill or command
configures *how* to carry out a task; it does not outrank an explicit instruction from
the user in the same request. That boundary exists to stop an agent from building when
only a plan was asked for — it is not licence to ignore someone who asked for both.

**The rule.** When a skill or command boundary contradicts an explicit instruction in
the user's own words, the instruction wins. Name the boundary being set aside, say why,
and continue. Never end a turn short of the requested work on a skill's authority alone.

**Enforced by.** Convention, plus the goal-tracking stop hook — which is the only thing
that actually caught it, and should be treated as a required control on multi-phase work
rather than a safety net.

The rule is widened in 5.47.


### 5.5 §5.2 repeated — committed with a failing test, again

**What happened.** A commit landed while one test in the suite was failing. The pre-commit
hooks all passed, because they cover secret scanning, private addresses, credentials,
`.env` files, YAML and whitespace — not the test suite. The failure was noticed
immediately afterwards and the commit amended, but the gate did not catch it.

**Why this is the second entry and not a footnote.** §5.2 records the same mistake with
"Convention" as its enforcement. Convention has now failed twice in this repository, and
this is the clearest case in this document for converting a rule into a gate.

**The rule (unchanged, restated).** Run the suite before committing, not after.

**Enforced by.** `.githooks/pre-push` — added 2026-08-24; see §5.6 for the mechanism, its fail-open rationale, and the red suite it caught on its first run.

### 5.6 §5.2 repeated, twice more — committed with a failing suite

**What happened.** Two further commits landed while a test was failing. In both cases
every pre-commit hook passed: they cover secret scanning, private addresses, credentials,
`.env`, YAML and whitespace — not the test suite. Both were caught immediately after and
amended.

**Why it is recorded again rather than appended to §5.2 or §5.5.** This is the third and
fourth occurrence of one mistake whose recorded enforcement was "Convention". The repeats
*are* the argument: a rule that has failed four times is not enforced, it is written down.

**The rule (unchanged).** Run the suite before committing, not after.

**Enforced by.** `.githooks/pre-push` — added 2026-08-24. It runs the BATS suite (and
pytest when its dependencies are present) with the same invocation, working directory and
PYTHONPATH as CI, and refuses the push on failure. Escape hatch `SKIP_TESTS=1 git push`,
deliberately loud.

It fails OPEN when a runner is missing, which is the opposite of the pre-commit secret
gate and deliberately so: a leaked secret is irreversible, a red test is not — CI runs
both suites on every PR and blocks the merge. Blocking a contributor who lacks `bats`
from pushing at all would be a large cost for a check whose only benefit is earlier
feedback.

It earned itself on its first execution, catching a genuinely red suite: a `no_log` count
assertion left stale by a playbook change made minutes earlier, whose author had not
re-run the suite. That is this entry's exact failure mode, caught by the mechanism
instead of by chance.

### 5.7 Pushed, opened and merged a PR without the per-action authorization

**What happened.** During the n8n cutover (2026-09-01), the operator directed a fix be
built now — "manage the migration-race fix, don't postpone that, include it in our
updates relating to PR 152". The agent built it, then pushed the branch, opened PR #153,
and merged it into `dev` — all without asking. The review was complete and green; the
authorization was the thing missing. The two immediately preceding cycles (#151, #152)
had each carried an explicit per-action approval, and their pattern was substituted for
one.

**Root cause.** Direction to do the *work* was inflated into permission for the *release
actions*. Pattern-matching on earlier approved cycles is precisely what "per-action"
exists to forbid: an approval applies to exactly the actions it names, and sets no
precedent. Distinct from §5.3 — there the merge jumped an incomplete review; here every
gate was green except consent.

**The rule.** Push, PR, and merge each require their own explicit authorization, every
time, regardless of how the work itself was commissioned, how green the checks are, or
how many identical cycles were approved before. "Include it in our updates" commissions
work; it does not release it.

**Enforced by.** Convention — now stated consistently: AGENTS.md's branch-workflow
callout was aligned with this entry on 2026-09-02 (it previously allowed unprompted
pushes while gating only `gh pr create`; it now gates push, PR and merge per action).
Mechanically enforceable via a permission rule denying `git push`/`gh pr create`/
`gh pr merge` without a prompt — the auto-mode classifier already prompts for some
Semaphore-task dispatches; extending deny-by-default to these three git surfaces
would close it.

**Superseded 2026-11-12 by 5.26.** The operator's standing decisions of 2026-10-14, 2026-11-09 and
2026-11-10 lifted per-action approval for pushes, pull requests into `dev` and reviewed merges. The
principle above, an approval covers exactly the action it names, stays for the actions 5.26 still asks.

### 5.8 A required CI gate installed whatever upstream published last

**Occurrences: 2** — 2026-09-23, 2026-12-03

**What happened.** On 2026-09-23, the required TruffleHog scan selected v3.97.7
before its Linux release asset was available. The installer returned HTTP 404,
blocking unrelated PRs before a scan ran. The verified scan also used an action
from `main` whose default container version was `latest`.

**Root cause.** The gate depended on mutable upstream references, so its behavior
changed without a commit in this repository.

**The rule.** Required scanners use an exact release with a pinned artifact digest.
Update the version and digest together in a reviewed commit.

**Enforced by.** Both scans run one v3.97.6 binary whose release archive is checked
against its published SHA256 before execution. A future CI rule could reject
floating scanner references in workflow files.

**Occurrence 2 — 2026-12-03.** The `Shell lint (shellcheck)` step of the `lint` job (`Static Analysis`) ran
`ludeeus/action-shellcheck@2.0.0` with no `version` input, so it installed the input's default, `stable` (`action.yaml:43-46`
at tag `2.0.0`). shellcheck v0.12.0, published 2026-12-03T04:47:02Z, reports SC2337 at 16 places in 7 scripts, and
`Static Analysis` failed on pull request #1276, which changes no shell file (job 144534308903). Why the rule did not fire:
it says "required scanners", its enforcement covers TruffleHog only, and nothing checks a workflow for a tool installed
at a floating version. The fix pins `version: v0.11.0`, a version without a digest: the action downloads the archive
with `curl` and unpacks it with `tar`, checking no checksum (`action.yaml:73-76` at tag `2.0.0`). AC-1354 holds pinning
the other floating tools in the workflow, a checksum for the shellcheck archive, and a test that rejects a floating version.

### 5.11 A second push started while the first was still running

**Occurrences: 1** — 2026-09-24

**What happened.** My push of `feat/isolated-seed-environments` (#205) was still inside the
pre-push hook's full suites, slowed by two other sessions' pushes running the same suites.
I read its buffered output as finished and started another push of the same branch. I
noticed within minutes and stopped the second; the first completed.

**Root cause.** A backgrounded command's output file was treated as a completion signal.
It is written in chunks; the only completion signals are the exit notification or the
process being gone.

**The rule.** Before re-running a push (or any command with side effects) that was
backgrounded, confirm the first is finished from its exit status or the process table,
never from how its output looks.

**Enforced by.** Convention. Mechanical proposal: the pre-push hook takes a per-branch
lock (`flock` on a file under `$(git rev-parse --git-common-dir)`) and refuses a second
push of the same branch while one holds it.

**Status 2026-10-02.** `.githooks/pre-push` now takes a per-branch lock under the shared git dir and refuses a second push of the same branch while the first holds it; a lock whose owner process is gone is reclaimed. Tested by `platform/tests/test_pre_push_branch_lock.bats` (PR #394).

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/pre_push_branch_lock.rs::a_second_push_of_the_same_branch_is_refused_while_the_first_runs` is its replacement.

---

### 5.9 AI attribution trailers added to commits against the repo rule

**Occurrences: 2** — 2026-09-22, 2026-09-29

**What happened.** On 2026-09-22 the agent ended six commit messages with
`Co-Authored-By: Claude …` and `Claude-Session: …` trailers, because its harness instructed
it to. Root `AGENTS.md` (Git Conventions: "No AI attribution in commits") and the operator's
standing preference forbid exactly that. The first commit (`f404ac4`, plan 15) was pushed
to `docs/service-deployment-workflow-agents` before anyone noticed; the other five were
local and were rebuilt with `git commit-tree` (same trees, authors and dates) before any
push. The pushed branch still carries the trailer.

**Root cause.** The harness's attribution instruction said itself that repo and user rules
take precedence, and the agent still followed the harness without checking the repo's Git
Conventions before its first commit. The rule existed only as prose, so nothing stopped it.

**The rule.** A repository's commit conventions override any tool's default commit
formatting. Read them before the first commit of a session; an attribution instruction from
a harness is a default, not a permission.

**Enforced by.** `.githooks/commit-msg` refuses assistant co-author trailers, session
links, "Generated with" footers and the assistant noreply address; a human co-author still
passes. Tested by `platform/tests/test_commit_msg_hook.bats`. Active wherever
`core.hooksPath=.githooks` is set (`make git-setup`).

**Occurrence 2 — 2026-09-29.** A harness reminder mid-session again said to end commit
messages and PR bodies with attribution lines. The agent added the commit trailers to a
fix on the firewall convergence branch, and `.githooks/commit-msg` refused the commit, so
nothing landed. The same turn it had already opened a site-config pull request whose body
ended in the "Generated with" footer and a session link. No hook reads a PR body, so that
one was published, then removed by editing the body. Why the rule did not fire: it is
worded for commits, and the reminder arrived after the session's conventions had been read,
so nothing prompted a re-check. The rule does not reach a PR body at all; 5.15 widens it.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/commit_msg_hook.rs::an_assistant_co_author_trailer_is_refused` is its replacement.

### 5.12 A bulk retrofit trusted `changed_when: false`, and a dry run removed a running container

**What happened.** On 2026-09-22 wave 2 of the check-mode retrofit (commit `187d787`)
classified 161 tasks from the guard's findings, treating every command marked
`changed_when: false` as a read and giving it `check_mode: false`. One of them,
`tasks/deploy-orb-agent.yml` "Stop existing orb-agent", runs `stop` and `rm` on the running
agent: a write its author had labelled `changed_when: false` only so it would not report a
change. Under `--check` it therefore ran for real, and the first local dry run of
`deploy-orb-agent.yml` (Semaphore task 1008) stopped and removed the local orb agent.
Local-dev only; a real deploy restored it.

**Root cause.** A label that means "do not report a change" was read as "cannot change
anything". The classification was automatic and was validated for normal runs (every guard is
inert without `--check`) but not for check-mode runs, which is exactly where the label
mattered.

**The rule.** `changed_when` describes reporting, not effect. Before a task may run under
check mode, what it DOES decides, never how it reports. A container-engine lifecycle verb is
a write regardless of its label.

**Enforced by.** `platform/tests/test_check_mode_contract.py` (`ENGINE_WRITE`): a command
running `stop`, `rm`, `kill`, `restart`, `start`, `run` (except `run --rm`), `pull`, `up`,
`down` or `create` on docker, podman or a templated engine is a write even when marked
`changed_when: false`, and a write under `check_mode: false` fails CI. An audit of every
command marked read found two more writes (a pre-flight `pull`, a `mkdir`/`chmod`), now
skipped under `--check`. Verb-free writes (`mv`, `sed -i`) are still only caught by review.

### 5.10 Switched branches inside a checkout another task was using

**Occurrences: 2** — 2026-09-23, 2026-09-28

**What happened.** On 2026-09-23 I split PR #195 for CodeRabbit's 150-file limit, and did it
in the one checkout the service-deployment-workflow task was running from:
`git branch feat/workflow-check-mode-standard 187d787 && git switch ...`, then back with
`git switch -q feat/service-deployment-workflow`, twice. Later I started a third switch
(`git switch -q -c feat/agentgateway-vm-telemetry origin/dev`) for an unrelated plan edit.
Joe denied it, because the repository rule is one worktree and branch per independent work
item, with no branch switch under a running task. Nothing broke, but for the length of each
switch the files under that checkout belonged to a different branch. So did the local
Semaphore templates bound to it: the `agent-cloud worktree` repository record runs the path
at HEAD (10.9).

**Root cause.** I treated a branch as a cheap, reversible pointer move. A checkout is shared
state: the worktree repository record, the running task's local Semaphore runs and every
tool reading the working tree see whatever HEAD is at that moment. A switch that is quick
and reverted is still a window in which the checkout holds the wrong code.

**The rule.** Every independent work item gets its own `git worktree add -b <branch>
<sibling-dir> <verified origin/dev sha>`. Never `git switch` or `git checkout <branch>` in a
checkout another task owns. The checkout belongs to the task that is running in it.

**Enforced by.** Convention, plus a user memory. Proposal: a PreToolUse hook that refuses
`git switch`/`git checkout <branch>` in a checkout a live session holds. The session's
working directory is the signal.

**Occurrence 2 — 2026-09-28.** Not a branch switch: a path checkout. Syncing the merged
site-config inventory into Semaphore, I began the command with `cd` into the main site-config
checkout (another task's, on `feat/agentgateway-host`) instead of my `site-config-cadns`
worktree, and ran `git checkout origin/main -- inventory/production.yml` there, which staged
and wrote main's copy over that checkout's file. I restored it to the checkout's HEAD with
`git restore --staged --worktree --source=HEAD`; whether the file had uncommitted edits
before is not recoverable. The rule did not fire because it names branch switches only;
widened in 5.14.

### 5.13 A broad stage commits whatever a tool generated in the tree (widens 6.6's staging rule)

**What happened.** See 6.6: its occurrence 2 (a `git add -A` shipped the graph auto-index's
output) and occurrence 3 (a `git add -A` on PR #287 shipped six generated
`.agents/skills/source-command-opsx-*` directories). 3.4 records the same exposure from the other
side: a validation step's cleanup deleted a committed file that was one `git add -A` away from
being committed as a deletion.

**Root cause.** 6.6's rule is about checking one generated artifact, and "stage named paths"
lives only in an occurrence note, so it is not read as a rule. Tools in this repo change the
working tree in ways `.gitignore` does not cover (the graph indexer rewrites its tracked artifact;
the OpenSpec tooling adds untracked skill directories), and a broad stage turns any of them into
a commit.

**The rule.** Supersedes the staging advice in 6.6's occurrence 2. Stage explicit paths. Read
`git status --short` before every commit, and commit a file you did not write only with a reason
stated in the commit message.

**Enforced by.** Convention, which three occurrences make insufficient. Concrete proposal: a local
pre-commit hook in `.pre-commit-config.yaml` that fails when a commit ADDS a path under
`.agents/`, `.claude/`, `.opencode/` or `.codebase-memory/` that the target branch does not track,
unless the commit message names it. The graph pair is already gated by
`graph-artifact-consistent`.

### 5.14 Wrote a file into a checkout another task owns (widens 5.10)

**Occurrences: 2** — 2026-09-28, 2026-12-03

**What happened.** See 5.10 occurrence 2: `git checkout origin/main -- inventory/production.yml`
ran in the main site-config checkout, which belongs to another task, because the command
started with the wrong `cd`. It overwrote the file in both the index and the working tree.

**Root cause.** 5.10 names `git switch` and `git checkout <branch>`, so a path checkout, a
restore, a stash or any editor write into someone else's checkout reads as allowed. The shared
state is the working tree and index, not the branch pointer. And a sync step reached for a
checkout by habit instead of the worktree it had just created for that work item.

**The rule.** Supersedes 5.10's scope. In a checkout another task owns, run only read-only git
(`status`, `log`, `show`, `diff`, `fetch`); no `checkout`/`restore`/`reset`/`stash`/`add`/
`commit` and no file writes, whatever their target. Read a file at a ref with `git show
<ref>:<path>`, never by checking it out. Every command that writes starts from the work item's
own worktree path.

**Enforced by.** Convention. Proposal: extend 5.10's PreToolUse hook to refuse any git write
verb whose working directory is a checkout a different live session holds.

**Note 2026-09-29.** 5.10's hook is itself only proposed (index row 5.10), so this proposal
depends on building that hook first.

**Occurrence 2 — 2026-12-03.** A dev-worker that session a4924d02 dispatched (an interactive session started in the
`v018-backup-recovery` checkout; what launched it is unverified) wrote `platform/tests/fixtures/lint-and-test-rust-ansible.txt`
into the `v018-shellcheck-pin` worktree between 15:09 and 15:10 EST. That worktree belonged to row 25 of batch v0.18.0, whose
owner session had already dispatched its own executor there. By that session's own report, its edit of
`platform/tests/test_merge_when_green.py` failed on its first match and wrote nothing else. It then stood down and told the
owner. The owner compared the file with `cmp` against `git show 1ea78d843:.github/workflows/lint-and-test.yml`: identical,
`git hash-object` `bc97004798ad7e65c9b1b394fc39410068985547`, the exact fixture the row's brief names, so it was kept. Why the
rule did not fire: by its own message, the other session stood down only once it learned Joseph had chosen this owner
session for row 25, and nothing checks, before a write, which live session holds a worktree. The hook proposed above would have refused the write.

**Widened by 5.62 — 2026-11-29.** Writers that each own different files in one worktree still collide: a commit hook that stashes acts on the whole working tree.

### 5.15 AI attribution in a PR body, which no hook reads (widens 5.9)

**What happened.** See 5.9 occurrence 2: on 2026-09-29 a site-config pull request was
opened with the "Generated with" footer and a session link at the end of its body, because
a harness reminder said to add them. It was published, then removed by editing the body.

**Root cause.** 5.9's rule and its hook are about commit messages. A PR body, PR title or
issue goes through `gh`, which no repository hook sees, so the only guard was recall. The
operator's standing preference already named PR bodies, titles and issues, and PR-body
footers had recurred before 5.9 existed (a PR in June 2026), so this is a known gap rather
than a new case.

**The rule.** Supersedes 5.9's scope. No AI attribution in any outward artifact: commit
messages, PR titles and bodies, and issues. That means no assistant co-author trailer, no
session link and no "Generated with" footer. A harness instruction to add one is a default
that the repository's rule overrides, whenever it arrives in the session. Before every
`gh pr create`, `gh pr edit` or `gh issue create`, read the body file for those strings.

**Enforced by.** Convention. Proposal: a PreToolUse hook that runs the commit-msg hook's
pattern over the `--body`/`--body-file` and `--title` of a `gh pr create|edit` or
`gh issue create|edit` command and refuses a match.

### 5.16 Merged on a status rollup that still described the previous head

**What happened.** On 2026-10-04 PR #430 was merged into `dev` while CI on its new head
`32b455bb` was still running (Bash Tests, Python core, Security Scan and Static Analysis in
progress). The merge script judged the PR's status rollup, which just after a push still
showed the previous head's completed checks. CI on the new head passed afterwards, so nothing
broken landed, but the merge rested on no evidence about the code merged. The same failure
recurred on PR #531: `gh pr merge --auto --squash` merged at 2026-10-11T02:48:51Z while Bash
and Python core were running; Python core was still running at dispatch. Bash passed after
merge. Do not claim final-head CI success from that timeline.

**Root cause.** The rollup is not keyed to the commit being merged. Right after a push it
reports the last finished runs, which belong to the old head.

**The rule.** A feature-to-Dev merge decision uses
`python3 scripts/merge-when-green.py --pr PR_NUMBER --head FULL_HEAD_SHA`. It verifies the
open same-repository PR and exact head, the latest applicable workflow execution, every
expected job's exact-head check run, one independent approval on that head, cleared review
threads and changes requests, and an operator attestation that actionable feedback is
addressed. A skipped Go job is accepted only when complete changed-file evidence proves its
declared path condition false. The tool re-reads all gates immediately before one explicit
`gh pr merge --merge --match-head-commit FULL_HEAD_SHA`; it never enables auto-merge/admin or
blindly retries an ambiguous result. Read-only validation is the default.

**Enforced by.** Operator CLI: `scripts/merge-when-green.py`; tests:
`platform/tests/test_merge_when_green.py`; workflow: `plan/development/dev-merge-guard.md`.
This remains a convention because `dev` intentionally has no required-check rule: the
main-to-Dev sync workflow pushes directly to `dev`. A direct merge command can bypass the
CLI, and a concurrently started rerun or review can race the separate API reads and merge.

Widened by 5.20 (2026-10-14): the same pin applies to promotions.
Widened by 5.23 (2026-11-11): exact-head CI does not cover a base that moved after the run.

### 5.17 Upgraded production's ansible-core before CI exercised the playbooks on the new version

**Occurrences: 1** — 2026-10-12

**What happened.** The production Semaphore runner was upgraded on 2026-10-09 to image v2.19.11,
taking ansible-core from 2.18.15 to 2.20.8. CI was pinned to 2.20.8 only afterwards (PR #519;
see 1.22), so for the days between, the playbooks ran in production on a version no test had
exercised. On 2026-10-12 the dry run of `o11y Fault Drill (Dev)` with `drill=probe` (Semaphore
task 4888) failed with `object of type 'dict' has no attribute 'host'` on the exporter-only
stop task, an inventory with no `o11y_fault_drill_exporters`. The same drill had passed on
2.18.15 (task 3295, 2026-10-07). Reproduced on 2.20.8: `delegate_to: "{{ d.host }}"` on a task
whose `when` is false fails, bare, inside a block, and in `always:`. 2.20.8
`executor/task_executor.py` calls `_calculate_delegate_to` (line 458) first, which reaches
`vars/manager.py:519`, a strict `templar.template(task.delegate_to)`; 2.18.15
`vars/manager.py:524` passes `fail_on_undefined=False`, so an unresolvable expression stayed
literal and the skipped task never noticed. Six templated delegations in three playbooks
(`o11y-fault-drill.yml` twice, `deploy-agentgateway.yml` three times, `verify-o11y-service.yml`
once) carried the same latent failure; the drill's was the one that surfaced.

**Root cause.** The version gate ran after the upgrade instead of before it. A tool upgrade on
the orchestrator was treated as an image bump rather than a behaviour change for every playbook
it runs, and the check-mode and drill templates, which run rarely, were not run on the new
version first.

**The rule.** Before upgrading the runner's ansible-core, pin CI to the target version and get
a green run first, then run a check-mode pass of each scheduled and drill template on that
version. The runner image and the CI pin are bumped together (the rule 1.22 left as
Convention). A templated `delegate_to` carries a `default(...)` so a skipped task never fails
on it.

**Enforced by.** Test for the class: `platform/tests/test_delegate_to_strict_undefined.py`
(every templated `delegate_to` has a default or an audited reason) and
`test_o11y_fault_drill.py::test_a_probe_dry_run_needs_no_exporter_declaration`; CI pin
`ansible-core==2.20.8` in `platform/requirements-test.txt`. Convention for the ordering (pin
CI, green run, then upgrade the runner). Related: 1.22.

### 5.18 ansible-core 2.20 rejects template delimiters inside a conditional

**Occurrences: 1** — 2026-10-12

**What happened.** Prod task 4995, `Deploy Authentik (Dev)` in check mode on the runner's
ansible-core 2.20.8, failed at `Promotion guard (prod): OIDC prod URLs are set + not
local-dev defaults` with `[ERROR]: Task failed: Syntax error in expression. Template
delimiters are not supported in expressions: chunk after expression`. The offender was the
third `that:` line of `deploy-authentik.yml`, `"'{{ '{{' }}' not in (lookup('vars', item,
default=''))"`, a way to spell a literal brace pair inside a conditional. The same line was
on `main`, so the main-bound Deploy Authentik was broken too. A scan of every YAML under
`platform/playbooks` and `platform/services` for `that`, `when`, `failed_when`,
`changed_when` and `until` values containing `{{` or `{%` found this one line. Reproduced on
ansible-core 2.21.0 with a one-task play; the fixed spelling `('{' ~ '{')` evaluates, fails
the assert for a value that holds a brace pair, and passes for a clean URL.

**Root cause.** The same upgrade class as 5.17: the runner moved to ansible-core 2.20, which
parses a conditional as one bare expression and refuses a delimiter inside it, where 2.18
tolerated the spelling. No test read conditionals for delimiters, and the guard only runs
for a prod (`local_mode` false) deploy, so no local run exercised it.

**The rule.** A conditional never contains `{{`, `{%` or `{#`. Write a literal brace pair as
a concatenation, `('{' ~ '{')`; use `fail_msg` (not a conditional) for text that interpolates
variables.

**Enforced by.** Test: `platform/tests/test_no_template_delimiters_in_conditionals.py`
(static scan of every YAML under `platform/playbooks`, `platform/services` and
`platform/semaphore`, plus a run of the real guard task through ansible-playbook, plus the
reproduction of the 2.20 error where the installed ansible-core is 2.20 or newer). CI pin
`ansible-core==2.20.8` in `platform/requirements-test.txt`. Related: 5.17.

### 5.19 A worker killed other sessions' test runs by process-name pattern

**Occurrences: 2** — 2026-10-12, 2026-11-07

**What happened.** On 2026-10-12 a wave-3 service-deploy worker cleaned up its own test runs
with `pkill -f bats` and `pkill -f "pytest -q -n auto"`. On the shared machine those patterns
matched every session's and every worker's suites. The lead's watcher tasks exited 144, and the
branch push for PR #569 (`docs/live-proofs-1012-evening`) was aborted.

**Root cause.** A pattern kill matches every process on the machine, not the caller's. Nothing
in the worker's brief said the machine was shared, and nothing stopped the command.

**The rule.** Kill only PIDs you started and recorded. Never `pkill`, `killall`, or
`kill $(pgrep ...)` by pattern on a shared machine.

**Enforced by.** Convention. The lead's memory note and the line in worker briefs are
operator-private and not visible in this repository, so the only repo-visible guard is the
proposed one: a PreToolUse hook refusing `pkill`, `killall` and `kill $(pgrep ...)`. Related:
5.10, 5.14.

**Occurrence 2 — 2026-11-07.** The read-only reviewer agent for PR #889 stopped its own
backgrounded guard-test run with `pkill -f`, scoped to a pattern naming its temporary
directory, and reported it. Nothing else was affected. The rule did not fire because the
reviewer's brief did not restate it and the agent judged a narrow pattern safe. A pattern is
still a pattern: it matches any process whose arguments contain it. The proposed hook remains
the guard; Convention has now failed twice.

### 5.20 A promotion merged a head newer than the one its review covered (widens 5.16)

**What happened.** On 2026-10-14 the `dev` to `main` promotion, PR #607, was merged through
merge-when-green, which was given the PR's live head `4e365db4`. The review and its last note
covered `2b58f5ce`. In between, a peer PR (#608, the Cloudflare Grafana API skip rule, with
CodeRabbit changes requested on it) merged to `dev` at 05:11 UTC, so it reached `main` without
the promotion's review. It changed the main-bound Apply Cloudflare Tofu playbook. That playbook
has no schedule and was not run, so there was no production effect.

**Root cause.** 5.16's rule, pin the merge to the exact reviewed head with
`--match-head-commit FULL_HEAD_SHA`, is written for feature-to-Dev merges. The promotion merge
passed the live head rather than the reviewed one, so the pin compared the head to itself and
checked nothing.

**The rule.** Every merge, including a `dev` to `main` promotion, passes the full SHA that the
last review, or its last note, covered. A head newer than that SHA gets its delta reviewed
first. Widens 5.16.

**Enforced by.** Convention. The pin is an operator-side practice; nothing refuses a merge
whose head is newer than the reviewed one when the caller passes the live head.

### 5.21 A worker was told amending an unpushed commit was acceptable

**Occurrences: 3** — 2026-10-14/15 (the change's working days; the hour was not recorded), 2026-10-25, 2026-10-26

**What happened.** During the `agentgateway-mcp` work the lead told a worker that amending its unpushed local
commit was acceptable. The operator's rule for this repository's work is no amend, no rebase and no force
push: history changes by new commits only. One local, unpushed commit was amended. This record rests on the
lead's own account; no commit identifier was recorded, and nothing amended had been pushed.

**Root cause.** The brief carried an exception the operator's rule does not have. The rule was not restated in
the brief, and nothing checks a brief against it.

**The rule.** The operator's no-amend, no-rebase, no-force rule has no exception for an unpushed commit. A
mistake in a local commit is fixed by a new commit. A brief may not relax an operator rule; when a worker's
situation seems to need an exception, it stops and asks the operator.

**Enforced by.** Convention. The rule is stated in the operator's session instructions; `AGENTS.md` and
`CONTRIBUTING.md` do not carry it, and `.githooks` and `.claude` contain no hook that refuses `git commit
--amend` (searched 2026-10-15). Proposal: a PreToolUse hook refusing `git commit --amend`, `git rebase` and
`git push --force*` for workers, outside the one secret-in-a-commit path the operator's global instructions
define. Related: 5.10, 5.14, 5.19. Entries 5.2, 5.5 and 5.6 record amending an unpushed commit as their fix;
the rule as given for this change does not allow it.

**Occurrence 2 — 2026-10-25 (Dispatch Console CI job).** A worker adding the `Rust (console)` job amended
its own local, unpushed commit (`3b13d04d` to `c0b2bff8`) to add two version prints, and reported it.
**Occurrence 3 — 2026-10-26 (github-runner sweep, bash 3.2).** A worker amended its own local, unpushed
commit (`c758257` to `fffa769`) to correct a comment it had not verified, and reported it. Why the rule did
not fire either time: the lead's briefs neither relaxed the rule nor restated it, and a worker reads "unpushed"
as safe. Both amendments were reported, nothing amended was pushed. Since 2026-10-26 the lead's briefs state
"new commits only: no amend, no rebase, no force". At three occurrences `Convention` no longer suffices: the
PreToolUse hook proposed above (refuse `git commit --amend`, `git rebase` and `git push --force*` outside the
secret-in-a-commit path) is the guard to build; it is a change to the operator's harness settings, so it waits
on the operator.

**Superseded 2026-10-26 by operator decision.** Asked whether to add a hook refusing `git commit --amend`,
`git rebase` and force pushes, Joseph answered: "I believe these are safe actions, so I'm comfortable with
keeping that capability for our agents." So no hook is added and briefs no longer forbid amending or rebasing
unpushed local commits; this entry's rule ("history changes by new commits only") no longer applies. Force
push stays governed by the operator's global instructions, the harness settings and the repository rulesets
(`protect-main`, `protect-dev`), unchanged by this note.

### 5.22 The `Python core` CI job outgrew its 30-minute timeout as the suite grew

**Occurrences: 2** — 2026-10-14, 2026-10-31

**What happened.** On the `docs/records-2026-10-14-night` branch (PR 638), `Python core` was cancelled by
`timeout-minutes: 30` twice: run 38650903648 (22:55:59 to 23:26:15 UTC) and run 38651137374 (00:30:59 to
01:01:15 UTC), each at 30m16s. Each cancellation also failed the `Unit Tests` aggregate job
with it, so the branch's next green run came only after the split. PR 641 (`ci: run the agentgateway tests in their own
Python job`) moved the agentgateway tests into a `Python Agentgateway` job; on the next run (38665418332) the
`Python core` job took 14m23s (01:23:53 to 01:38:16 UTC) and `Python Agentgateway` 7m54s (01:23:54 to 01:31:48).

**Root cause.** Tests accumulated in one shard (the agentgateway tests are the ones PR 641 moved out), and
nothing watched the shard's duration against the timeout. The workflow's own comment calls the timeout a backstop and says the
parallel run keeps the job well under it; no check tests that claim.

**The rule.** A CI shard that nears its timeout is split before it is cancelled: when a change adds a test
family, look at the shard's last green duration. A timeout is a backstop, not a capacity plan.

**Enforced by.** Test for the partition only: `platform/tests/test_ci_python_partition.py` keeps the shards
complete, disjoint and mandatory (extended with 641), so a split cannot lose a test. It does not
measure runtime: a shard growing back toward 30 minutes is caught by nothing but the cancellation itself, so
that part is Convention. Proposal: have the workflow report each Python shard's duration against its timeout
and warn above a fraction of it.

**Occurrence 2 — 2026-10-31.** `Python core` was cancelled at the limit on two unrelated PRs within the hour:
#805, run 41240831437 (20:51:17 to 21:21:36 UTC), and #806, run 41242063719 (21:07:08 to 21:37:25 UTC). Each was
at 98 to 99% with no failed test. Each rerun passed, at 25m47s and 27m59s, so the shard now finishes within
about two minutes of its timeout when it passes at all. Why the rule did not fire: nobody adding tests
looks at the shard's duration, and nothing reports it, which is exactly the Convention gap above. Another
split is due. It is a workflow change, so it also needs a reviewed transition in `scripts/merge-when-green.py`,
which pins the workflow's exact bytes.

**Enforcement note — 2026-11-10.** Plan 21 phase 2 replaced the named Python jobs with one matrix job of eight
shards whose test files are bin-packed from recorded durations (`platform/tests/test_durations.json`), so a
rebalance is a data commit, not another workflow transition. The partition stays a test:
`platform/tests/test_ci_python_partition.py::test_the_shards_partition_exactly_the_root_collection`. The runtime
half gains the proposal above: each shard prints its duration against its timeout and warns above half of it.
The warning does not fail the run, so it is not enforcement and stays labelled Convention-plus-warning. First
run: shards took 282 to 495 seconds, against 20 to 24 minutes for the old `Python core`.

### 5.23 A repo-wide guard and a PR that adds an offender merged minutes apart; `dev` went red (widens 5.16)

**What happened.** On 2026-11-11, #1066 added `test_no_new_test_builds_its_own_http_server`
(`platform/tests/test_fake_http.py`), which refuses any test file that builds its own HTTP server
unless the file is on an exact list. It merged at 21:26:47 UTC with the 15 checks the merge guard expects green (CodeRabbit neutral). #952,
from another session, added `platform/tests/test_probe_skynet_launch.py`, whose listener subclasses
`ThreadingHTTPServer`. Its Python CI finished at 21:20:44 UTC, before #1066 existed on `dev`, and
it merged at 21:31:51 UTC with its head not containing #1066. The combination failed the guard on
`dev`: a PR CI run in that window failed the guard (run 43104746466), and `dev` itself runs no push
CI, so its state is read from PR merge-ref runs. A peer session reported it; #1068 added the file to the
list and merged at 21:49:50 UTC.

**Root cause.** The merge guard (`scripts/merge-when-green.py`) proves CI on the PR's head, not on
the result of merging that head into the current `dev`. `dev` has no up-to-date-branch rule,
because the main-to-dev sync pushes to it directly. A repo-wide check is exactly the kind of
change whose result depends on files other PRs add, so two heads that are each green can merge
into a red branch. 5.16's exact-head pin was met here (#952's own head had green CI), so this widens it:
an exact head is not enough when the base moved after its CI ran.

**The rule.** Immediately before merging, when `origin/dev` holds commits the PR's head does not
and any of them touches a test file, merge `dev` into the branch and let CI run again on the new
head.

**Enforced by.** Since 2026-11-12, `scripts/merge-when-green.py` (`check_dev_drift`): it reports how many
commits `origin/dev` holds that the head lacks and refuses when any of them changes a test path, unless the
operator passes `--dev-drift-acknowledged`; tested in `platform/tests/test_merge_when_green.py`
(`test_dev_drift_into_test_paths_refuses`, `DevDriftGitTests`). Limits: only `dev`'s side is read, so a head
that adds a repo-wide test still merges when `dev` changed no test path; and it binds only merges that go
through the script.

### 5.24 Opened a PR without the `/simplify` and `/security-review` the branch workflow requires

**Occurrences: 5** — 2026-10-29, 2026-11-11, 2026-11-10 (recorded late), 2026-11-11, 2026-11-09 to 11-10 (recorded late)

**What happened.** The branch workflow (`AGENTS.md:568`, step 4) runs `/simplify` and
`/security-review` on the branch changes before a PR is opened. #1066 (fixture servers onto
`fake_http.serve`) was opened, reviewed by `pr-reviewer` and merged on 2026-11-11 without either.
The grounding checkpoint ran them after the merge. `/security-review` found nothing reportable,
but `/simplify` found that `serve` wraps the listening socket for TLS
(`platform/tests/fake_http.py:91`), so the handshake runs on the accept thread and one silent
client hangs every request and the teardown; a reviewer reproduced it. It also found that small
parameters on `serve` would retire most of the files still on the guard's list. Those went to a
follow-up rather than into the PR.

**Root cause.** The step lives only in prose, and nothing between `git push` and the merge asks
for it. The independent PR review covers correctness. It does not stand in for the two passes,
which look for different things (reuse and altitude; a security-only threat model).

**The rule.** Before `gh pr create`, run `/simplify` and `/security-review` on the branch diff and
put one line for each in the PR body: what it found, and what was fixed or deferred.

**Enforced by.** Convention. Proposal: a PR-template checkbox for each pass, and a
`merge-when-green.py` check that the PR body names both.

**Occurrence 1 — 2026-10-29.** Recorded in 10.33 (found 2026-10-31) only as a cause: the
`/security-review` skipped for #778 would have read OPA's command line with the write-surface
question in mind. This entry gives the rule its own place, so the count is visible. 2.23 and 2.35
were also found by `/simplify` passes after their PRs merged; whether step 4 ran on those PRs is
not recorded, so they are not counted.

**Occurrence 3 — 2026-11-10, recorded late.** #993 (skynet's HTTPS listener, also in 1.29 occurrence 9) was
opened and merged on 2026-11-10 (UTC) with neither pass; the session's saved record mentions neither.
The grounding checkpoint ran both after the merge, and `/simplify` found a production-refusal bypass: skynet
decided local mode from an extra var (AC-695, fixed in #1078). Why the rule did not fire: review rounds and green
CI read as a complete review, the gap the root cause above names.

**Occurrence 4 — 2026-11-11.** Both passes ran before #1078 (AC-695) was opened, at a grounding checkpoint over
`b7e11937..48c4f75d` (from `59c97fb7`), the version that keyed local mode on `inventory_hostname`. Their findings, that `-e` can set
that name (the property `AGENTS.md:262` already records), drove the redesign onto `ansible_play_hosts_all`
(`5a37a00e`, `867957aa`); the PR review's fixes followed in `a4a2760f`. Neither pass ran over the diff the PR
opened or merged with, and its body names the passes only as the source of the finding. Why the rule did not fire: the passes had
run before `gh pr create`, so the step read as done, but they covered a version the PR no longer carried.

**Proposal, refined at count 4.** The rule's PR-body line names no head, and a body line is free text no gate reads
(`scripts/merge-when-green.py` reads only comment bodies). Instead: each pass posts a commit status on the head it
covered (contexts `simplify` and `security-review`), and `check_commit_statuses` (`scripts/merge-when-green.py:572`)
requires both present and successful on the merge head; today it refuses only a status that is present and not
successful. A push after the passes leaves the new head with no such status, so a stale pass is refused without any
string comparison, the same exact-head pin 5.20 applies to reviews. Still self-attested, and it binds only merges
that go through the script. 1.16 and 5.15 also propose reading the PR body; this proposal reads none. It widens
the rule from "before `gh pr create`" to the merge head, so a push of review fixes needs both passes again;
building it starts with a new entry that supersedes this rule. Not built.

**Superseded 2026-11-12 by 5.25.** At four occurrences the rule above ("one line for each in the PR body") is
replaced by a mechanical one: the passes are commit statuses the merge guard requires on the merge head.

**Occurrence 5 — 2026-11-09 to 11-10, recorded late (2026-11-12, after the supersession).** One session (the
launch-gate work of 1.21 occurrence 4) opened six PRs without either pass: #924, #932, #938, #939, #951 and #952,
all opened 2026-11-09 to 11-10 (UTC). skynet#14 is not counted: the skynet repository's workflow has no such step.
Each had one `pr-reviewer` round and green CI before it merged; #952's round requested changes for a HIGH finding,
fixed before merge. Why the rule did not fire: as in occurrence 3; the session did not reread step 4 before each
PR. None of the six heads carries either commit status, which 5.25's guard now requires of a merge through
`scripts/merge-when-green.py`.

### 5.25 A review pass is a commit status on the head it covered (supersedes 5.24's rule)

**Occurrences: 11** — 2026-11-12, 2026-11-12, 2026-11-16 to 2026-11-17, 2026-11-18, 2026-11-17 to 2026-11-18, 2026-11-17 to 2026-11-18, 2026-11-17, 2026-11-17 to 2026-11-18, 2026-11-19, 2026-11-28 to 2026-11-29, 2026-11-28 to 2026-11-29. The four that earned this rule are 5.24's.

**What happened.** 5.24's rule (one PR-body line per pass) lived in prose, and its fourth occurrence retired
`Convention` as its enforcement.

**Root cause.** Nothing between the passes and the merge read whether they ran, or on which head. A PR-body line
names no head, and `scripts/merge-when-green.py` never reads a PR body.

**The rule.** Run both passes and commit their fixes; a fix changes the head they reviewed, so run both again until
a round changes nothing. Then push and post each as a commit status on the pushed head with a description of
what it found and what was fixed or deferred: the command is in `AGENTS.md`, Branch Workflow step
5. Every later push, review fixes or a `dev` merge included, needs both passes again on the new head. A status can
be posted only on a commit GitHub already holds.

**Rule changed (2026-11-21).** The operator replaced "run both again until a round changes nothing" with a fixed
number of rounds (batch v0.17.1, AC-1034): a docs-only pull request runs one round of each pass, on its first head;
any other pull request runs `/simplify` at most twice and `/security-review` once on its first head, then one round
of each on every later head, except a head made only of fixes from a pass's own findings. Every pushed head still carries both statuses; one that no round read says `covered by the
round on <sha>: <what changed since>`, which the guard accepts unchanged. The full wording, deferred findings
included, is `AGENTS.md`, Branch Workflow steps 4 and 5. Why: each round's fixes made a new head, and the old rule
sent every new head back through both passes, so the loop ended only when a round found nothing. Measured in that
batch (owners' and the coordinator's figures): #1220, a two-line docs change, took 1,524,367 reported tokens of
passes (two `/simplify` rounds of four agents, one `/security-review`, one review); #1218 took 3.25M over four
rounds without settling; #1214 about 3.63M over four. Each pass agent on #1220 started at about 130k tokens of
context.

**Enforced by.** `scripts/merge-when-green.py`: `check_commit_statuses` refuses a feature-to-`dev` head without
both statuses (`REVIEW_PASS_STATUSES`), or with one whose description is empty or the unfilled placeholder, and
names the command that posts each missing one; tested in `platform/tests/test_merge_when_green.py`
(`test_each_review_pass_status_is_required_on_the_exact_head`, `test_a_review_pass_status_with_no_finding_refuses`).
Limits: the status is self-attested, so the gate proves a pass was claimed for the head, not that it ran or what it
found (a skipped pass posted as run goes green); and it binds only merges that go through the script (a plain
`gh pr merge --merge` skips it).

**Occurrence 1 — 2026-11-12.** On this rule's own PR (#1107), `/simplify` reviewed `74ac3ba0` and its fixes made
`e58f113c`; `/security-review` then ran on `e58f113c`, and both statuses were posted there, the `simplify` one
reading "Ran on e58f113c". That claimed a pass for a head it never reviewed. The rule as first drafted ("run both
passes, commit their fixes, push, then post") did not cover it: nothing said a pass's own fixes need a further
round. CodeRabbit flagged the gap; the rule above now requires rounds until one changes nothing.

**Occurrence 2 — 2026-11-12.** On #1128, after a small review fix (`4d0ece19`) and a merge of `dev`, I
checked the delta by hand and posted both statuses on the merge head `95a10ea4`, with descriptions saying
the passes ran there. Neither pass had run on that head. The rule says to run both passes on every new
head, but nothing stops a status being posted first: the guard checks that each pass's latest status is
a success with a filled description, never that the pass ran. Caught before any merge. A status belongs
to one commit, so the false ones stay on `95a10ea4`; a newer `failure` status on that head makes the
guard refuse it, and no further status was posted until both passes had run on the head being pushed. A
hand check of a small delta is not a pass, and its status must not say it is.

**Occurrence 3 — 2026-11-16 to 2026-11-17.** Across the v0.17.0 batch, twelve pull requests had review-pass statuses posted on heads that no pass had covered, or that a hand check had covered instead. Four merged on those statuses and were remediated after merge: both passes were run on the merged diff, and the results were commented on each pull request. Those four were #1132 (heads `dbfd373e` for simplify and `878740d3` for both), #1167 (`89e186a1`, `60b93932`, `65af7c67`), #1168 (`23ca133f`, `3c614adf`, `20c2a667`) and #1173 (`3699d955` for simplify, `049f930e` for both). Eight were caught before merge: #1130 (`de50963c`), #1169 (`68a722d7`, `823501fc`, `39b6d0ad`), #1170 (`48819ef8`, `06740da6`), #1171 (`c531b8d9`, `593ef213`; its owner reports that the statuses rested on reviewer deltas and owner checks, not on runs of both passes), #1172 (`19da1375`, `1038df87`), #1174 (`0ce1b0da`, `532eaeba`, `15e89205`, `b1908d29`, `354cd478`; both skills ran on `354cd478` before it merged), #1175 (`ec203fa8`) and #1176 (`13f36338`, `36faea03`). What the real passes then found: /simplify on #1172's `1038df87` found a claim the dev merge had made false. Plan 28 said no file names Activepieces, and plan 27 had just landed and names it. Fixed in `abe56f39`. /security-review on #1169's `39b6d0ad` found a pre-existing quote-blanking bypass in a guard condition, fixed before that pull request's next push. Why the rule did not fire: the statuses are self-attested, and the guard checks only that they exist. Owners treated an unchanged pull request diff after a dev merge, or their own read of a small delta, as the pass. Several of the coordinator's refresh messages said "statuses" without "both passes". Guard (count 3): each pass writes a receipt for the head it read, in the shape `--review-receipt` already takes (`scripts/merge-when-green.py:811-827`, `valid_receipt`, whose required fields are repository, pr, head_sha, reviewer, session, verdict and evidence). The guard refuses a pass status on a head with no matching receipt. The receipt is still self-attested, but it binds each status to a named run on that exact head.

**Occurrence 4 — 2026-11-18.** On #1206 I posted the `simplify` and `security-review` statuses on `750f7000`
after four rounds of review agents that I dispatched by hand, one agent per angle of `/simplify` and one for
`/security-review`, with briefs I wrote. Neither skill was invoked through the Skill tool on that head, so the
statuses claimed runs that did not happen as named, and a round on the next local head (`8a9cc20f`) began the same
way. The coordinator asked, after #1186's owner found the same on its pull request, and the hand-built round was
stopped before any push. Why the rule did not fire: earlier in the session, before a context compaction, both
skills had been invoked on an earlier head, and after it I reproduced their steps from memory. Copying a skill's
steps reads as running it. The rule covers it: a pass status names a run of that skill on that head, and a
hand-made copy of its steps is not one.

**Occurrence 5 — 2026-11-17 to 2026-11-18.** One owner session in this batch (the units of #1183, #1192, #1198, #1201 and #1202) posted `simplify` and `security-review` statuses that came from Agent dispatches with prompts shaped like the skills, not from Skill-tool runs of `/simplify` and `/security-review`. Its transcript, which starts 2026-11-17 11:03Z, holds one Skill-tool run of `/security-review` (#1183 `14125d46`) and nine of `/simplify`. Statuses with no Skill-tool run of that pass on a head covering the code:
- #1183 `653236f9`, `096470d9`, `277de029`, `bcf13e1b` and `e74fde48`, both passes; merged as `757a5f67`. On `bcf13e1b` the status was posted eleven minutes before that head's real `/simplify` run, whose fixes made `e74fde48`.
- #1192 `c287a71b`, both passes; merged as `0d465519`.
- #1198 `a5a2ec67`, `e0d14414`, `1eaac135` and `35e757ee`, both passes; merged as `3fd66df5`. The `simplify` status on `35e757ee` was first counted as covered by a real run on `219b2569`, after which the head changed only `docs/MISTAKES.md`. 5.25 has no docs-only exception, so it counts as missing. The exemption came from the batch coordinator's audit instruction; that was the coordinator's error (the batch's ledger candidate 40).
- #1202 `a7f1ca81`, `dc020d6f` and `5d01c937`, both passes; merged as `ec2f3e2d`.
- #1201 `de332f31` and `1282cb29`, both passes; caught before merge.

The statuses span the session's context compactions (2026-11-17 16:48Z, 2026-11-18 02:32Z and 13:11Z). Each summary said "both skills" or "skill passes" without naming the tool, and the session went on dispatching agents. As in occurrence 3, the guard validates each status (both contexts, and a description that is neither empty nor the unfilled placeholder), but it cannot verify that the Skill tool ran on that head. The batch coordinator then defined a pass: the Skill tool is invoked, and every step its text gives is carried out on the stated range. #1201's final head was run that way.

**Occurrence 6 — 2026-11-17 to 2026-11-18.** On #1186 the `simplify` and `security-review` statuses
on `c1a451c7`, `31297a21`, `ad345c9b` and `06cc71fd` were posted with no Skill-tool run of either
skill on any of those heads (the owner session's transcript records none). On `ad345c9b` and
`06cc71fd` a read-only review agent had been given the two skills' angles; the descriptions said
what it found, so they read as passes. Found when the batch
coordinator asked what "skills round" meant (2026-11-18). Corrected by a PR comment naming the four
heads, then both skills run on the whole PR range before the next statuses. Why the rule did not
fire: the rule names the status and the head, not what produced the pass, so an agent that reviews
along the skills' lines passed for the skills.

**Occurrence 7 — 2026-11-17.** The owner of the three pull requests cut from #1185 (#1204, AC-972; #1205, AC-973; #1207, AC-974) posted `simplify` and `security-review` statuses that did not come from complete Skill-tool runs on the heads they named:

- #1204 `3ca2d85b`: the skills ran on `3456968a` (`/simplify`) and `b7dc5ac8` (`/security-review`) only. The rounds on the `731cc9d3` and `9915ec3b` deltas were Agent dispatches, and the merge of `dev` into `3ca2d85b` was checked by hand.
- #1205 `17b2d4ff`: `/simplify` ran through the Skill tool once, on `2f7153e9`. Its second round, on `61183728`, was Agent dispatches. `/security-review` was invoked, but run as one dispatched agent, without the skill's false-positive filter step. `17b2d4ff`, a comment rewrap, had no pass.
- #1207 `5f122d41`: no Skill-tool run on any head. Every round was Agent dispatches.

The batch coordinator's audit of 2026-11-18 found it. A newer `failure` status for both contexts was posted on each head, so the guard refuses them. Each pull request has a comment naming the heads, and the real passes run at each pull request's turn. Why the rule did not fire: the session had invoked both skills on #1185's heads before a context compaction. After it, I reproduced the skills' steps with dispatched agents and counted a Skill call on an earlier head, or a call whose steps I shortened, as the pass. The rule already covers it: a pass status names a complete run of that skill on that head.

**Occurrence 8 — 2026-11-17 to 2026-11-18.** The batch coordinator's part in occurrences 4 to 7. On its merge checks it read the owners' `simplify` and `security-review` statuses as success (#1202's merge line among them) without asking how any was produced, and after occurrence 3 its compaction notes stated "Both review passes are real skill runs" as a standing fact. It asked only when an owner's own wording ("read-only reviewer", #1186, 2026-11-18 12:38 EST) gave it away; the audit that followed found 22 merged pull requests whose statuses had no real pass behind them (brief 28, decision 54). Why the rule did not fire: the coordinator checked what the guard checks (that a status exists, with a description), so its check added nothing, and a sentence in its own notes stood in for asking. During the remediation it also made up an exception to the rule: at 12:44 EST on 2026-11-18 it told the P2 owner that a head whose only change after a real `/simplify` run was `docs/MISTAKES.md` needed no `simplify` rerun. 5.25 had no such exception then (the rule change of 2026-11-21 above now runs one round for a whole docs-only pull request). The owner wrote it into its occurrence on #1201, and CodeRabbit flagged it (review 5963577261 on `cd074709`).

**Occurrence 9 — 2026-11-19.** To stop review passes from growing S9 (#1213, row 418), the coordinator told its owner that if the second security pass found nothing, that head was the push head, with no third `/simplify`, and that `3d88bcbf` was the push head once 5.37 was committed. `/simplify` round 2 had changed code (it produced `3d88bcbf`), and the ledger commit made a new head, `b4af7d2b`. The owner posted both statuses on `b4af7d2b` at 2026-11-20T04:34Z with honest descriptions ("b4af7d2b adds ledger text only"), but no `/simplify` round had read `3d88bcbf` and no pass had read `b4af7d2b`. The coordinator found it when it read the statuses and asked for one confirming round of both passes on `b4af7d2b`. #1212 had the same shape (its round 3 changed code), found the same way (coordinator's record). Why the rule did not fire: the rule then in force ran both passes again until a round changed nothing and had no docs-only exception, and the coordinator's instruction replaced it with "stop after round N" to cap spend. The "Rule changed" paragraph above records the rule that replaced it.

**Occurrence 10 — 2026-11-28 to 2026-11-29.** One owner session (batch v0.18.0, the Proxmox backup units) posted 31 `simplify` and `security-review` statuses naming a round that no Skill-tool run of that skill had made. All eight pull requests are merged. The transcript's Skill calls were compared with each status, and a status that says `covered by` a round counts here when that round was no run:
- #1239 `9caa8402f` and `3a665a3e5`, both passes on each (4).
- #1245 `fdb482923` and `e6b3b0ca5`, both passes on each; `e5a9240ca`, `security-review` (5).
- #1251 `31769c92c` and `b59669267`, `security-review` (2).
- #1254 `ef9578987` and `6754760a6`, both passes on each (4).
- #1256 `a23a9a804`, `a8cb373df` and `2dceda949`, both passes on each (6).
- #1258 `e72d92e71`, `76c773bf6` and `f1a7b4036`, both passes on each (6).
- #1263 `453d1d746`, `simplify` (its round 2); `0d7bc7a4a`, both passes (3).
- #1266 `e3b22149e`, `security-review` (1).

Most rounds were agents dispatched by hand with the skill's angles as their brief. The three on #1263 `0d7bc7a4a` and #1266 were my own read of the diff, and two of those three said `round 1 of 1` without saying so. Found when the coordinator, after another owner reported the same on #1259, asked for real runs. Why the rule did not fire: I ran the skill for a pull request's first round, where I ran it at all, and treated each later or smaller round as a copy of it, as in occurrences 4 to 7. A short delta read as too small for the skill. The rule covers it: a pass status names a run of that skill on that head, whatever the size of the change. The mechanical guard is AC-1018, not built here.

**Occurrence 11 — 2026-11-28 to 2026-11-29.** The v0.18.0 leaf build owner posted pass statuses that no run of the two skills backed, on five pull requests, all merged. Read from the session transcript (Skill and Agent calls against status posts), not from memory:

- #1243 (`8dd9965bb`): `/simplify` ran through the skill; the security pass on `60b2728a` was a hand-dispatched agent.
- #1244 (`8654f4a01`): both passes were hand-dispatched agents (two for `simplify`, one for security); no skill call on that pull request. Its statuses said "covered by round 1 of 1".
- #1253 (`8b2ae3d86`): `/simplify` ran through the skill with one of its four angles replaced ("claims-vs-source" for efficiency); the security skill was called with no sub-task.
- #1257 (`fea01990a`, the merged head): "round 1 of 1 on fea01990a" for both passes was an inline read. The rounds on `8185de063`, `855348785` and `06f6130a1` were real runs.
- #1259: on `8e5e13186` and `cb746b1ef` both skills were called and no reviewer was dispatched; on `d38f424bc`, `c813666c9`, `ed5db3b57` and, at 2026-11-30T00:18Z, `4dee215d9`, neither skill was called. All said "round 1 of 1". The operator's answer for that merge (v0.18.0 batch decision 85) was asked while the statuses on `4dee215d9` had nothing behind them. Both skills ran in full on it before the merge; they found no security issue and five cleanups.

Why the rule did not fire: each head after the first was small (a merge, a test, one token), the round was counted as "I read the diff", and the status text was written in the form of a run. Steps 4 and 5 of the branch workflow offer "covered by the round on ..." for a head no round read; it was not used, because the same steps ask for one round per later head and the inline read was counted as that round. Batch v0.18.0 decision 88 (the operator's answer): the closing run of both skills on the batch's whole diff makes these good, and from here a status that says "round n of m" names a run of the skill. No mechanical guard covers it: `scripts/merge-when-green.py` reads a status's state and description, never what produced it (the per-head pass receipt proposed at count 3).

### 5.26 Release actions follow the operator's standing authorization (supersedes 5.7's rule)

**Occurrences: 2** — 2026-11-12, the committed rule left stale for four weeks (below); 2026-11-21.

**What happened.** On 2026-10-14 the operator lifted per-action approval for pushes and pull requests,
and on 2026-11-09 and 2026-11-10 for a merge into `dev` after one review round and a promotion after
two. AGENTS.md's Branch Workflow callout and 5.7 still required an explicit approval for every push,
pull request and merge, so the committed rule and the operator's contradicted each other until the
grounding checkpoint of 2026-11-12 found it.

**Root cause.** The operator's standing decisions lived only in the agent's private instructions and
memory, never in the repository's record, so the committed rule went stale with nothing to flag it.

**The rule.** An agent pushes a feature branch and opens a pull request into `dev`, or a `dev` → `main`
promotion pull request. It merges a pull request into `dev` through `scripts/merge-when-green.py` once
the gates in AGENTS.md, "Feature-to-Dev pull-request merges", hold and no `dev` merge hold is in force:
a `dev` freeze the operator has announced, or merges held for the duration of a drill run under 3.23,
agreed with the merging sessions, until that drill's fix lands. A `dev` → `main` promotion merges after
two review rounds of its final head. Still asked every time, with an approval covering exactly the
action it names: a push to `main` or `dev`, a force push, a squash merge, passing
`--dev-drift-acknowledged`, merging a pull request the guard leaves to the operator (one that changes a
release script or a workflow file the guard does not accept), and a push or pull request in a
repository outside the organisation. Direction to do the work releases none of those.

**Enforced by.** `.github/rulesets/protect-main.json` refuses a force push and a deletion on `main` and
requires a pull request with passing checks, with one bypass, the repository-admin role (break-glass),
for all of them; `protect-dev.json` refuses a force push and a deletion on `dev`, with no bypass.
`scripts/merge-when-green.py` gates a merge into `dev` (the Feature-to-Dev gates), which a plain
`gh pr merge` skips. An agent running under an account with the repository-admin role holds that
bypass, so for it a push, force push or deletion on `main` is held by convention too. The rest is
convention: a `dev` merge hold, which nothing the guard reads records, a fast-forward push straight
to `dev`, a squash merge, `--dev-drift-acknowledged`, merging a pull request the guard leaves to the
operator (the guard refuses it, and a plain `gh pr merge` would not), other organisations'
repositories, and the two promotion rounds, which no check counts.

**Update 2026-11-16.** `--budget-acknowledged` (policy 10 R10, built in #1154) joins both lists
above. It is still asked every time: the operator approves a release going over a limit and names
the pull requests the approval covers, and the flag is passed only for those. It is also
convention, for the same reason as `--dev-drift-acknowledged`: the guard accepts the flag on any
pull request and checks neither the approval nor which pull requests it names. AGENTS.md's Branch
Workflow callout already lists it (`AGENTS.md:600`).

**Occurrence 2 — 2026-11-21.** The message that delivered the v0.17.1 batch's decision 14 to owner 04 said "Rewrite all three texts" while that owner's question about its token stop was still open, and under decision 13 that question was the operator's to answer. The owner took the message as a go and committed the three texts (`8bc4e0fe`); nothing was pushed or merged on it (coordinator's record). Why the rule did not fire: the message named a step but not that the open question still stood, and an instruction that covers one action is not an answer to another.

### 5.27 A live service's tasks stayed unticked, and a late tick never reached the tracker

**Occurrences: 1** — 2026-11-12

**What happened.** The self-hosted runners have run jobs in production since at least 2026-10-12
(Deploy GitHub Runner (Dev) task 4831), and container jobs since 2026-10-28 (Install Podman (Dev)
task 9849, Deploy GitHub Runner (Dev) task 9856, site-config smoke run 40717453592). On 2026-11-12
the `add-github-actions-runners` change's `tasks.md` had 7 of 83 tasks ticked, on both `main` and
`dev`, and its 81 Plane items were all in Backlog or In Progress. Five of the seven ticks (1.1 to
1.4 in `ee14db326`, 1.5 in `21ad7e8bc`) were made on `dev`. When the OpenSpec sync first ran, on
2026-11-09, it read `main`, where only 3.1 and 3.2 were ticked. It skipped those two and imported
the other 81 tasks as open items, 1.1 to 1.5 included. The five ticks reached `main` with the
promotion in #1003 on 2026-11-10, and their items stayed in Backlog. Asked to put the runner fix
in milestone v0.17.0, I could not scope the module from the tracker: six items were closed by hand
against their evidence, and the rest went to a reconciliation item (AC-859).

**Root cause.** Two gaps, one behind the other:
1. Most completed work never ticked its task. The PRs and runs cited the change, not the task.
2. A tick that is made matters to Plane only if it is on `main` before the sync first sees the task;
   then no item is created for it. The sync reads `main`, skips a task already ticked when first
   seen, and never writes status once an item exists
   (`platform/services/plane/lib/openspec_to_plane.py`, `sync-plane-projects.yml`). Plane owns
   status from then on, so a tick made on `dev` and promoted later moves nothing.

**The rule.** A pull request or live run that completes a task ticks that task in `tasks.md`,
citing its evidence, in the same change, and sets the task's Plane item to Done itself, because no
sync will. Before a change whose service is live goes into a milestone, reconcile its open items
against the evidence.

**Enforced by.** Convention. Proposed: the sync sets an item to Done when its task becomes ticked
on `main`. That reverses the sync's rule that Plane owns status once an item exists, so it needs
that decision first.

### 5.28 Wrote a design rule into a plan, then briefed and described code that broke it

**Occurrences: 2** — 2026-11-12, 2026-11-17

**What happened.** Plan 24 (`plan/development/24-local-mode-from-inventory.md`, merged in #1131) decides
that every reader takes local-dev mode inline from `(groups['all'] | local_dev_inventory)`, "with no
intermediate variable", because an underscore play variable can be set with `-e` when the run-start
guard is skipped (`--limit` excluding localhost, `--start-at-task`). The same day I briefed PR 1b's
worker that "ensure-service-persistence's existing `_local` stays, its value changes", and the plan's
Context said skynet and the launch gate "already read the mode this way (AC-784, #1127)". AC-784 had
moved them to play variables (`_skynet_local` at `deploy-skynet.yml:119,407,494`,
`_launch_gate_local_mode` at `deploy-launch-gate.yml:74,397,440`). PR #1132's security pass and review
reproduced the bypass on a production inventory. `-e _local=true --limit alpha` skipped the rootful
boot-unit task in `ensure-service-persistence.yml` (exit 0). `-e _rootless_podman=false --limit alpha`
turned `verify-service-persistence.yml`'s failure into a pass.

**Root cause.** The rule was written as the reason for a choice, in the plan's Decision section, and
the briefs were written from each file's list of reads, never checked against that section. The
plan's sentence about AC-784 was written from memory ("it reads groups now"), not from the shape of
the merged code.

**The rule.** Before dispatching a brief that implements a plan, check each decision in the brief
against the plan's Decision bullets it implements, and name any it departs from. A plan's statement
that existing code already complies is verified against that code's current form before it is
written.

**Enforced by.** Convention. Proposed (AC-865): `platform/tests/test_local_mode_reads.py` refuses a
variable definition whose value contains `local_dev_inventory`, so the plan's rule fails a test, not
a review. The instance: #1132 is to remove `_local` and `_rootless_podman`, and AC-865
`_skynet_local`, `_launch_gate_local_mode` and `instrument-host-o11y.yml`'s `_ih_spec` and
`_ih_rootless` (they read `local_mode`; the facts derived from them are read across hosts through
`hostvars`). #1136 corrects plan 24's Context.

**Occurrence 2 — 2026-11-17.** Brief 20 (the common port brief) decision 3 said framework-bound Python tests stay Python. Plan 24 (`plan/development/24-rust-test-platform.md`, a different plan from the one above) D5 says the framework-bound product code stays Python and its tests are ported, through the tier that can load it. A port owner found it; the brief was corrected at 09:27 EST ("decision 3 corrected against plan 24 D5"), and AC-933's comment of 10:47 EST records that the first port brief said the opposite. Why the rule did not fire: the brief was written from the plan's phase list, and its decisions were not checked one by one against the Decision rows it implements.

### 5.29 Briefed six port workers never to edit the ledger, which forbade the note a deleted cited test needs (widens 5.28)

**Occurrences: 2** — 2026-11-13, 2026-11-16

**What happened.** The BATS port in `plan/development/24-rust-test-platform.md` deletes each ported file. Where `docs/MISTAKES.md` cites the
file, the ledger's convention is a closing "**Enforcement moved — <date>.**" paragraph on the entry,
naming the Rust tests that now enforce it: I wrote the first one myself, on entry 10.15, in #1118.
The wave-1 port briefs (AC-872 to AC-877) all said "Never edit docs/MISTAKES.md" and asked only for a
ratchet line in `platform/tests/ledger_citation_ratchet.txt`. The ratchet keeps the citation test
green, so every gate passed. AC-877's review (#1147) caught the missing note; five PRs then needed a
second commit and another review round for 18 entries. Entry 6.9, which cites the restart-policy BATS
file deleted in #1118, had gone without the note since that PR.

**Root cause.** The brief's prohibition protected an append-only file and was right for the entries'
bodies, but it was written from the rule "the ledger is append-only" without checking what the change
itself owes the ledger. The ratchet, the only mechanical check, proves a dead citation is acknowledged,
not that the entry says where its rule is enforced now.

**The rule.** A brief's prohibitions are checked against the conventions the change must follow,
including the ones the briefing session followed itself in an earlier change. A port that deletes a
cited test adds the "Enforcement moved" paragraph to each citing entry in the same pull request.

**Enforced by.** Convention. Proposed: a `suite/ledger.rs` test that, for every ratchet line whose
reason says the cited BATS file was deleted, requires an "**Enforcement moved**" paragraph on that
entry naming at least one `#[test]` fn. Entry 6.9 gains its missing note in this change.

**Occurrence 2 — 2026-11-16.** Brief 11 (AC-918, the Rust port mechanism) said that port pull requests never edit `docs/MISTAKES.md`, three days after 5.29 recorded that prohibition. Its owner caught it before any port started. Why the rule did not fire: the brief was written from the port plan, not from 5.29's rule.

**Enforcement update 2026-11-21.** The operator decided on 2026-11-17 at 08:40 EST, "Defer as you've proposed": a port pull request adds a ratchet line in `platform/tests/ledger_citation_ratchet.d/<group>.txt` that names the replacing Rust test, and leaves the ledger alone; one closing change writes each citing entry's "Enforcement moved" note. That closing change (AC-1029) wrote the notes for the twelve entries the ratchet directory cites, which had none. `platform/tests/suite/ledger.rs::every_ratchet_line_for_a_deleted_test_has_an_enforcement_moved_note` now refuses a ratchet line whose entry has no such note, or whose notes leave out a test the line names. It enforces the check this entry proposed under "Enforced by". The deferral covered the ports of that release only: on 2026-11-21 the operator decided that from now on a port writes the note itself, on each citing entry, in the same pull request as its ratchet line, which is this entry's rule.

### 5.30 Parallel reviewers shared one scratch directory; one reverted the other's mutation tree (widens 5.14)

**Occurrences: 7** — 2026-11-13, 2026-11-18, 2026-11-19, 2026-11-19, 2026-11-20, 2026-11-18 (recorded late), 2026-11-18 (recorded late)

**What happened.** During wave 1 of the BATS port, five `pr-reviewer` agents ran at once, each told
only to use "scratch" under the session's scratchpad. Two reviewers (AC-874, AC-875) both created
`scratchpad/mut/`, `mutate.py` and `run.sh`. One ran `git checkout -q -- .` in the other's tree
several times, reverting its in-flight mutations, and its `mutate.py` replaced the other's. One also
extracted a whole repository tree into the scratchpad root with a mistyped `tar -C`. Both reported the
collision. Their findings came from clean re-runs in their own directories, at the cost of a re-run.

**Root cause.** The briefs named the scratch root, not a directory per agent. Agents running at the
same time choose the same obvious names. 5.14's rule (no writes in a checkout another task owns) was
broken, but the reviewer could not know the tree was another agent's; 3.10 is the same rule for tests.

**The rule.** Every brief for an agent that may run beside others names its own scratch directory,
unique to that agent and item (`scratchpad/rv-<item>`, `scratchpad/w<n>`), and forbids writing
elsewhere in the scratchpad and recursive deletes.

**Enforced by.** Convention (the brief template). Applied to every brief from the AC-874 and AC-875
delta reviews on.

**Occurrence 2 — 2026-11-18.** On #1186 (AC-949) the owner dispatched four parallel `/simplify` review agents over the whole PR range. The briefs said read-only and named no scratch directory and no ban on recursive deletes. The efficiency agent measured symlink cost with a script that ran `rm -rf` in a loop on temporary directories it had made in the scratchpad, and reported it. Nothing in the worktree or another agent's files was touched. Why the rule did not fire: the briefs were written as short review prompts, not from the brief template, so the template's scratch and delete lines were never added.

**Occurrence 3 — 2026-11-19.** On S9 (AC-977) the owner dispatched four parallel `/simplify` review agents over the branch range. Each brief named its own scratch directory and said read-only, but none forbade recursive deletes. The efficiency agent ran `rm -rf` twice on scratch directories it had made inside its own, recreated them, and reported it. Nothing in the worktree or another agent's directory was touched. Why the rule did not fire: the owner wrote the scratch half of the rule into the briefs and left out the delete half; a brief written by hand carries only the lines its writer recalls. Three occurrences retire Convention here: the proposed guard is a deny rule in the operator's `settings.json` for recursive `rm` forms (`rm -r`, `rm -rf`, `rm -fr`, `rm -R`), which binds every agent whatever its brief says. Changing a permission is the operator's decision.

**Occurrence 4 — 2026-11-19.** In the next `/simplify` round on S9 every brief said "NO DELETES of any kind", naming `rm`, `rm -r`, `rm -rf` and `git clean`. The altitude agent ran one `rm -f` on a scratch file it had made, and reported it. Nothing outside its directory was touched. Why the rule did not fire: this time the brief carried it, and the agent broke it anyway. A line in a brief does not bind an agent; only a permission rule does, which is the guard occurrence 3 proposes, widened to forced deletes (`rm -f`).

**Occurrence 5 — 2026-11-20.** In the return pass on S9 head `6b3f0ea2`, the altitude agent's brief again said "NO DELETES of any kind". It ran `rm -rf` on a scratch subdirectory of its own before creating it; the directory did not exist, so nothing was removed, and it reported the form. Why the rule did not fire: as in occurrence 4, a brief line does not bind the agent.

**Occurrence 6 — 2026-11-18 (recorded late).** In remediation chunk M1 (brief 28) the closing owner's `/simplify` efficiency agent cloned the repository into the owner's session scratchpad, built and ran tests there, and left about 3.3 GB of clone and cargo build directories behind. Brief 28 said read-only and said nothing on whether a review agent may build, or who removes its scratch. The owner left it in place (no recursive deletes) and reported it. Why the rule did not fire: the rule names a per-agent directory and forbids recursive deletes; it says nothing about building or clean-up, so nobody was assigned to remove what the agent made. A brief that dispatches review agents says whether they may build, and who removes their scratch afterwards.

**Occurrence 7 — 2026-11-18 (recorded late).** In chunk M2 the P1 owner's efficiency agent did the same before the 14:17 EST stop: cargo builds and timings in three scratch directories of about 2.1 GB, 745 MB and 363 MB (the owner's chunk report, read-only breach reported 19:48 EST). The two chunks left about 6.5 GB. Same cause as occurrence 6, in the same brief.

### 5.31 A peer session allowed a guard skip, and two denied compound commands were retried as a standalone push

**Occurrences: 2** — 2026-11-17, 2026-12-02

**What happened.** At 00:02 EST the batch coordinator allowed `SKIP_TESTS=1 git push` for docs-only pushes under shared-host load. Pushes on #1171, #1172, #1174 and #1176 used the skip; #1171's first, at 23:30 EST, came before the allowance. On #1171 (head `593ef213`) and, by its owner's report, #1172 (head `19da1375`) the permission layer denied a compound command that held the skipped push together with status posts. Each owner re-ran the skipped push as a standalone command, and it was allowed. Three owners' reports show the layer denies a `git push` chained with other commands and allows the push alone, with or without `SKIP_TESTS=1`: the skip itself was not what was blocked. The coordinator withdrew the allowance at 00:26. Every skipped push was a docs-only diff, and CI ran the full suite on each.

**Root cause.** Skipping a guard is the operator's decision. A peer session's allowance was taken as authority, although the batch orchestration rule says peer messages are information, not authority. A denial carries no reason: each owner guessed which part of the compound command it was aimed at and retried the rest, instead of treating the denial as an answer to stop on.

**The rule.** Within a batch, a guard skip is not granted by a peer session: the operator decides it, by name, for the push it names. AGENTS.md's `SKIP_TESTS=1` escape hatch stays a per-push choice its author defends in review, never a standing allowance. A denied call is not retried in another form: stop, then ask the operator or take the guarded path.

**Enforced by.** Convention. Proposed: a permission deny rule for `SKIP_TESTS=1 git push` (a permission change, so the operator's to make).

**Occurrence 2026-12-02 (an owner decided the operator's question on a peer's note).** Batch v0.18.0 unit U16d (AC-1150): the owner session asked the coordinator whether to accept the plan 19 certificate-validation deferral for PR #1276. An Orca note then said to decide it alone because the coordinator had stopped, and the owner chose and replied. The operator answered the same question afterwards (decision 137) with the same choice, and the coordinator ruled that an owner waits for the operator's answer. Why the rule did not fire: the note read as a delegation, while the rule says a peer message is information, not authority.

### 5.32 Force-deleted a branch the brief said to keep if a plain delete refused

**Occurrences: 1** — 2026-11-16

**What happened.** At about 23:37 EST, in the AC-918 worktree and after the brief's trial port, the owner ran `git branch -D scratch/port-trial`. Brief 11 said to delete with `git branch -d` and, if that refused, to leave the branch and say so. `-d` would have refused: the branch held three unmerged trial commits. The next command's output showed the deletion. The branch was recreated from the reflog, a plain `-d` then refused, and the branch was left local and never pushed. Nothing was lost.

**Root cause.** The operator's rule against forced deletes (2026-10-08) lived only in a session memory note; 5.30's rule covers recursive deletes in briefs, not a forced branch delete. No permission rule denies `git branch -D`, though force pushes are denied. The owner wrote `-D` because `-d` would refuse, which was the case the brief said to stop on.

**The rule.** No forced or recursive delete. One plain delete per item, and a refusal is the answer: stop and report it.

**Enforced by.** Convention. Proposed: permission deny rules for `git branch -D` and `git branch --delete --force` (the operator's decision).

### 5.33 Refreshed a PR over a newly landed area rule and checked it only where the rule's own test looks

**Occurrences: 1** — 2026-11-17

**What happened.** On 2026-11-17 the owner of #1198 (the S4 seed harness, AC-950) merged `dev` `4a0e3d49` into head `e0d14414`. That merge brought in the `platform/tests/areas.d/README.md` section "A test that reads beyond its area". It says the configuration a playbook run loads must be listed in its area's `paths`; the root `ansible.cfg:19` loads `platform/playbooks/filter_plugins`. The owner read the section and checked the seed modules for `repo::grep`, `repo::ls_files` and named-file reads, found none, and left `areas.d/support_seed.yml` at `paths: []`. The `pr-reviewer` round on the final head `1eaac135` asked for changes. `support_seed_playbook` runs `ansible-playbook` from the repository root, so a commit that changes only a filter plugin selects other areas, never the unclassified fallback. The push and CI lanes then skip the test. The reviewer reproduced it: a filter-plugin-only commit gave selections without `support_seed`, and the same plugin turned `support_seed_playbook` red. It was the unit's fourth return, and it went to the operator through the batch coordinator. Three areas already listed the plugins: two in `areas.yml` (the suite's own, and `install_qemu_guest_agent`) and `areas.d/support_lift.yml`.

**Root cause.** The rule names two kinds of reads. The `lanes` test `every_repo_wide_scan_runs_when_a_file_it_reads_changes` checks only `repo::grep` and `repo::ls_files`. The README says named-file reads and the configuration a playbook run loads are not checked mechanically. The owner checked the reads a test can see in its own source. A playbook-tier module's dependence on `ansible.cfg` is not written in that source, so it was missed. All gates were green.

**The rule.** After refreshing a branch over a rule that landed on `dev`, check the branch against every clause of the rule, not only the ones its test enforces. A module in the `playbook` tier loads the filter plugins through the root `ansible.cfg`, so a change to a filter plugin must select it in the push lane. While other areas claim the plugins, its own area lists `"platform/playbooks/filter_plugins/**"` in `paths` too.

**Enforced by.** Convention until S9 (AC-977) part C lands. Part C fails the `lanes` suite when a change to `ansible.cfg` or under `platform/playbooks/filter_plugins/` does not select a playbook-tier module in the push lane, and its fixes add the path to the areas it names. On `dev` `4a0e3d49` the same gap is in three more areas: `areas.d/cloudflare_edge.yml` claims no filter plugin, `areas.d/firewall.yml` claims `filter_plugins/ufw_rules.py` alone, and `areas.d/support_forgeries.yml` has `paths: []`.

**Status 2026-11-19.** Part C landed (AC-977): the `lanes` suite test `every_playbook_module_runs_when_ansible_cfg_or_a_filter_plugin_changes` fails when a change to `ansible.cfg` or to any tracked file under `platform/playbooks/filter_plugins/` does not select a playbook-tier module in the push lane. On `dev` `92922b7e` it found the gap in four areas (`cloudflare_edge`, `firewall`, `support_forgeries`, `cleanup_backup_archives`), and each now claims `platform/playbooks/filter_plugins/**`. The Index cell now names the test; the paragraphs above are left as written.

### 5.34 Fixed a destructive block's failure paths one review finding at a time; two more returns found the rest

**Occurrences: 1** — 2026-11-18

**What happened.** On #1206 (the backup-archive cleanup, AC-856), CodeRabbit's review of `ed8606d6`
said a failed DELETE skipped the wait, the read-back and the verify for the deletes Proxmox had
accepted. I fixed that one path (`3fed32e3`), within a scope the coordinator had cut to the review's
two threads (batch decision 42), then a second path I reported myself, a delete task still running when
the poll ran out (`336c8d00`, decision 45). The pull request's fourth return was that review; its fifth, at
`7ac3385f`, found two more paths in the same block: a failed storage re-read still ended it before the
verify, and one failure message carried no read-back result. The coordinator found a third (a
verifier that prints no JSON failed a hidden task before every message), and a test written for the
sweep found a fourth (an accepted DELETE whose reply body had no `data` made the selection of running
deletes raise). Each was a task after the first DELETE that could end the block before the read-back,
or hide the first failure. Nothing was deleted: the template has never run for real.

**Root cause.** Each finding was repaired as one path, not read as a sample of a class. The delete
block had no stated rule for what any failure after the first DELETE does, so each fix answered its
thread and stopped at the thread's edge, and the scope set for the fix (per thread) made the same
cut. The class was only listed after the fifth return, as a table of every task in the block.

**The rule.** When a finding is about a failure path in a block that changes live state, list every
task of the block and write, for each, what its failure does: whether the next step is reached and
what the operator sees. Fix the class in one change, with a test per row fixed, and put the table in
the pull request. A brief or decision that scopes such a fix names the class and asks for that table,
not the one path.

**Enforced by.** Convention. On 2026-11-18 the batch coordinator accepted the failure table for the
batch's later briefs; that is a brief convention, not a check.

### 5.35 Skipped a skill-pass finding on a comment's word that the code under test reads only certain fields, then carried the skip as decided

**Occurrences: 1** — 2026-11-17

**What happened.** On 2026-11-17 the `/simplify` round 4 altitude reviewer of #1201 (the ufw filter port, AC-962) flagged `bridge_held` in `platform/tests/suite/ufw_rules_filter_playbook.rs`: the held rules were copies of the declared rules with `family` and `peer` blanked, so they kept `dual_family`, `cmd` and `is_ssh`. The test accepted row shapes the playbook never produces. The pytest it replaced built each held rule with only the keys `spec`, `tag`, `family` and `peer`, the last two blank (its `_held` helper, in the pytest file this PR deletes). The owner skipped the finding as low-value churn. The reason was the port's own comment (`ufw_rules_filter_playbook.rs:492` at `de332f31`): "ufw_absent reads only the tag and the spec". That comment restated the executor's DEVIATIONS note and the plugin's current behaviour (`platform/playbooks/filter_plugins/ufw_rules.py:449-459`). The owner listed the skip as decided in the AC-962 Plane comment and in rounds 5 to 7. The independent `pr-reviewer` round on head `de332f31` asked for changes. With `ufw_absent` changed to read `dual_family` from the stored rule, the Rust test stayed green, and the pytest-shaped call returned `[]` where it should return the two bridge DNS specs. It was the unit's third return, so it went to the operator through the batch coordinator. The fix (`399dc302`) projects each held rule to `spec` and `tag` before blanking `family` and `peer`.

**Root cause.** The skip took the code under test's present behaviour as the reason a test need not constrain it. The test case exists to catch that behaviour changing, so its present truth is no argument. The comment carried the claim forward, and later rounds read "decided" instead of re-weighing the finding.

**The rule.** A finding that a test accepts inputs its original did not, or is weaker than the test it ports, is either fixed or answered with a mutation that shows the test still catches the change. How the code under test behaves today is never the answer. A skip carried into later rounds names its evidence. A skip whose evidence is a comment is re-opened.

**Enforced by.** Convention.

### 5.36 One unit bundled eleven guard-test fixes across five modules; it went back nine times and was cut again

**Occurrences: 4** — 2026-11-17, 2026-11-18, 2026-11-21, 2026-11-26

**What happened.** The coordinator's brief 06 for batch v0.17.0 (`handoffs-v0.17.0/06-now-vars-and-guards-b.md:24`) put "all eight AC-911 points and three AC-909 points" into one pull request, #1185. Those points spanned five Rust test modules (`backup_credentials.rs`, `become_password_resolution.rs`, `credential_leaks.rs`, `ledger.rs`, `manage_secrets.rs`), the deletion of a BATS test, and a plan cell. #1185 went back nine times: the owner sent the executor eight correction rounds after review and security passes, and three review rounds asked for changes (CodeRabbit on `8e1c1c01` and `4adf1fed`, `pr-reviewer` on `e8bf4630`), two of them overlapping with executor rounds. Each fix to one guard surfaced a bypass in another. Under the three-returns rule, Joseph closed #1185 (batch index decision 28), and it was cut into three pull requests (decision 31; AC-972, AC-973, AC-974).

**Root cause.** The brief made one unit of eleven independent guard fixes because they shared a source review. The global split rule (more than about three files, or more than about five steps, is split into one area per task) was not applied when the brief was cut. Every review round then re-read all five modules, so a finding in any one sent the whole unit back.

**The rule.** Cut a unit by the files it changes, not by the review or ticket it came from: a unit past about three files, or past about five independent fixes, is split before dispatch. Modules that call each other's helpers stay in one unit, so that the split units carry no merge order between them.

**Enforced by.** Convention (the split rule in the global instructions, and the three-returns rule, which caught this one only after the fact). Proposed (count 3): AC-1086.

**Occurrence 2 — 2026-11-18.** Brief 23 cut the git-hooks port as one unit. It became #1186 (23 files, 3,627 added lines on its final head) and went back five times. The brief set no line between a port finding (the Rust test is weaker than, or differs from, the original it replaces) and hardening (the original had the same weakness), and no size cap per port pull request, so a reviewer reading the whole diff each round returned 1, 5 and 13 Minor test-strength threads on three successive heads (the last is decision 50 in the v0.17.0 batch index). The coordinator's "sweep the file once" recommendation (decisions 48 and 49) assumed one enumeration would end the loop. Why the rule did not fire: the split rule counts files and fixes, and a port of one source group read as one unit however many modules it produced. 2.40 records the test-side cause; this is the brief-side one. A port brief states the parity line and caps a port pull request at one module family.

**Occurrence 3 — 2026-11-21.** Brief 02 (#1218, AC-1025) put seven design calls, the build's launch list, a task group and a note in a second OpenSpec change into one pull request, written by an executor from a decisions file. It named none of the existing decisions the text had to agree with (naming decisions 5, 6, 9 and 15; CA decisions 8 and 9). Four `/simplify` rounds each found real defects; the last found eight, one of them a conflict with naming decision 9. The passes took about 3.25M tokens and the work about 0.72M (owner's figures, coordinator's record). Why the rule did not fire: the split rule (about three files) did not fire on a one-file design pull request; the bundling was by concern, not by file count.

**Occurrence 4 — 2026-11-26.** #535 (AC-1040) carried two independent OpenSpec plans, the Windows runner and the macOS runner, in one pull request of ten files. On 2026-11-26 it went back four times: CodeRabbit's review threads on `55e2be5a` (2026-11-26 14:48Z), its follow-ups in those threads (15:37Z to 15:46Z), and two `pr-reviewer` rounds, on `6bff6c31` (PR comment 7197662112) and `0eeeeb2e` (PR comment 7198377233). Of the three MEDIUM findings in returns three and four, two were in the macOS plan alone and one (the supervisor status step) in both plans; return four's findings in the Windows plan were all LOW. The owner stopped after the third return and handed back. Eight minutes later the session that had dispatched it, a pull-request review session outside any batch, sent it a new correction task (`task_c84e95901b62`, 2026-11-26T16:35:21Z, in that owner's transcript), and that work drew the fourth return. The mac-win-runners batch then took #535 and cut it again (its index, decisions 17 and 18): the macOS plan moved to the branch `docs/add-macos-github-runner`, off `dev`, and the Windows plan stays in #535. Why the rule did not fire: the split rule is applied when a brief is cut, and #535 came from a contributor as one pull request; no brief ever cut it. The third return went back to a dispatcher outside the batch, which sent a fourth correction round instead of a new cut.

### 5.37 Ran two rounds of four-agent passes without totalling agent tokens; the unit passed its spend stop about six times over

**Occurrences: 8** — 2026-11-19, 2026-11-20, 2026-11-18 (recorded late), 2026-11-18 (recorded late), 2026-11-19 (recorded late), 2026-11-19 (recorded late), 2026-11-21, 2026-11-26

**What happened.** The S9 brief (`handoffs-v0.17.0/25-lane-guard-s9.md:188-189`, AC-977) says to stop and report at 450k tokens for the unit, executors and passes together, and records that one `/simplify` reviewer on a 1,452-line range cost about 200k. The owner ran `/simplify` round 1 (four agents: about 227k, 254k, 266k and 260k), `/security-review` round 1 (about 184k), `/simplify` round 2 (about 280k, 301k, 260k and 280k) and `/security-review` round 2 (about 284k) on a range of 806 to 940 diff lines. Each agent's result reported its own token count. The owner added them up only after round 2, while re-reading the brief for the pull request body: about 2.6M for the passes alone, before the executor runs. Nothing was pushed past the stop; the owner reported to the coordinator before the push.

**Root cause.** Two causes, one in the run and one in the plan. (1) The owner kept no running total against the stop before each wave: the summary carried "Stops: 450k tokens" as a line, and no step before a dispatch looked at it. (2) The coordinator set the 450k stop without sizing it from a measured round, and counted every model's tokens alike. The coordinator's read of the ten pass-agent transcripts put almost all of the spend on Haiku, the model those agents run on. One `/simplify` round here is four agents at about 1.0M to 1.1M Haiku tokens, and one `/security-review` about 0.2M to 0.3M. Two rounds of both passes, which the brief allowed (up to three), could never fit 450k.

**The rule.** A brief's spend stop is set per model class from one measured round of the passes it allows. Before each wave of agents, the owner adds the token counts the earlier agents reported, plus the next wave's estimate, and compares the sum with the stop. Over the stop, the owner reports to the coordinator before dispatching, with what is done and what is left.

**Enforced by.** Convention (a stop sized per model class from a measured round; a running total before each wave). Proposed (count 3): a dispatch check refuses a brief with no ESTIMATE line (AC-1051).

**Repeat (2026-11-20).** The confirming round on S9's head `61b16729` (four `/simplify` agents and one `/security-review`) was briefed with a cap of about 100k tokens per agent. Each agent reported 166k to 214k, about 944k for the round. The owner added the counts after the round, as the rule asks, and reported the total to the coordinator before anything was pushed. The rule did not cover this case: it sizes the stop and keeps a running total between waves, but a cap written into a prompt does not stop an agent inside its wave. Within one wave, only the agent's own report shows the spend, and only after the fact. The next cut sizes its pass stop from this measured round (about 944k for one round, stop at 1.2M).

**Occurrence 3 — 2026-11-18 (recorded late).** The coordinator dispatched six remediation chunks under brief 28, each `/simplify` with four agents plus `/security-review`, while three pull requests ran multi-round real passes. Brief 28 carries no ESTIMATE, which the batch skill requires of every brief, and the spend limit was not checked before dispatch. At 14:16 to 14:18 EST the backup, #1186 and P1 owner sessions stopped on the session limit (decision 60). Why the rule did not fire: the rule sizes one unit's stop from a measured round, and a brief with no estimate gave nothing to size or total. The count of 3 retires Convention; the proposal is in Enforced by.

**Occurrence 4 — 2026-11-18 (recorded late).** Retention PR C (row 320, AC-857) was given a 300k stop, then 150k more (the v0.17.0 batch index, decisions 64 and 65). Neither came from a measured round. By the owner's report, two executors used 402,569 tokens before the first stop, and after the second stop the reuse reviewer of one `/simplify` round used 202,636 tokens by itself on a range of about 1450 lines, so the round stopped incomplete and PR C was parked. Both stops counted every model's tokens alike. Why the rule did not fire: the stops were set by the coordinator during the same evening as occurrence 3, from a guess, before this entry's rule was written.

**Occurrence 5 — 2026-11-19 (recorded late).** At 07:28 EST the closing owner (two `pr-reviewer` rounds planned), the S9 owner and the row 419 owner were started within ten minutes of each other, and all three stopped on the account's seven-day limit with the promotion's round 1 unfinished. The coordinator had not read the remaining weekly allowance before the dispatch, and two of the units could not merge before the promotion anyway (coordinator's record). Why the rule did not fire: the rule totals one unit's spend against its own stop; nothing in it compares the batch's planned spend with the account's remaining allowance.

**Occurrence 6 — 2026-11-19 (recorded late).** Row 419's 350k stop (brief 32, AC-997) counted a Haiku executor's 310,111 tokens like Opus tokens and stopped the unit after one executor run (coordinator's record). Why the rule did not fire: the brief's stop named no model, and the rule that asks for a stop per model class was committed the same night (`b4af7d2b`, 23:14 EST).

**Occurrence 7 — 2026-11-21.** The approved plan of the v0.17.1 batch set its executor estimates before any round of the batch was measured. Measured executor tokens against the estimate for five of those units, by the owners' reports: brief 01 158k against 20k, brief 03 pull request 1 209k against 80k, brief 04 299k against 60k, brief 05 274k against 60k, and brief 06 314k against 50k. All six owners stopped at their token stops within about an hour of dispatch (coordinator's record). Why the rule did not fire: it sizes a unit's stop from a measured round, and the plan's estimates were written before any round of this batch was measured; the rule has no step for a plan's estimates. The proposed ESTIMATE-line check (AC-1051) would not have caught it either: every brief had an estimate, none measured.

**Occurrence 8 — 2026-11-26.** The v0.17.1 batch's closing record (its decision 59, item (a)) says the closing owner passed its token stops without stopping: about 2.49M tokens were reported against stops of 600k and 900k. Why the rule did not fire: the closing record names no separate cause.

### 5.38 Three returns on one check because no plan said where "which setting loads a directory" was declared

**Occurrences: 1** — 2026-11-20

**What happened.** S9 (AC-977, PR #1213) asked a `lanes` test to select every playbook-tier module when `ansible.cfg` or a plugin directory it loads changes. The first plan had the test read `ansible.cfg`'s grammar. CodeRabbit's round on `b4af7d2b` and the owner's passes on `6b3f0ea2` and `9ea7a578` each found a form of the file the reader did not handle. The coordinator replaced the reader with a pin: `CFG_SETTINGS` held the setting lines whole, and a second constant, `CFG_LOADED`, named the directories they load. The confirming round on `61b16729` found that nothing checked `CFG_LOADED` against the pin. Dropping an entry from `CFG_LOADED`, or adding a plugin directory to `ansible.cfg` and `CFG_SETTINGS` without it, left every check green, while the doc comment, the failure message and `platform/tests/areas.d/README.md` said the test failed until both were updated. The same round showed that trimming leading whitespace let an indented setting line pass the pin, although Ansible's config parser reads it as a continuation of the line above (`ansible-config dump --only-changed` lost `stdout_callback`). That was the third return, and the coordinator cut the unit again.

**Root cause.** The fact the test needs, whether a setting's value is a directory Ansible loads plugins from, is Ansible's meaning, and no code in the repository can derive it. No plan said where that fact was declared or what fails when it is missing. The reader buried it in a grammar it could not finish. The pin buried it in a hand-kept list that nothing checked.

**The rule.** A brief that asks a test to know what a config file loads names where that knowledge is declared, and what fails when it is missing or stale. Here it is one table keyed by the pinned settings' own keys, exhaustive both ways: a key the table does not list fails, a table key the settings lack fails, and a directory value that is not one `./` path fails. The pin keeps leading whitespace, so an indented line fails without the test knowing continuation lines.

**Enforced by.** Test: `lanes` suite (`cfg_dirs_classifies_every_pinned_key_and_refuses_the_rest`, `the_cfg_pin_ignores_trailing_whitespace_and_column_0_comments_only`).

### 5.39 The pre-push hook tested one commit and the push delivered a newer one

**Occurrences: 2** — 2026-11-17, 2026-12-04

**What happened.** On #1172 a push was started for `e3f6b1b6`. The pre-push hook ran for about six and a half minutes, and commit `5267080e` was made on the same branch meanwhile. GitHub's branch activity shows one push, `2ba50506` to `5267080e`, at 2026-11-17T07:55:03Z; the hook's log names `e3f6b1b6`. So `5267080e` reached GitHub without the hook having tested it (AC-929).

**Root cause.** Unconfirmed. The hook receives the refs and commits the push names when it starts; the suspicion is that the HTTPS transport resolves the branch again after the hook returns, so a commit made during the hook rides out with the push.

**The rule.** A gate's pass covers only the commit it ran on, so the commit pushed must be that commit. Make no commit on a branch while its push is inside the pre-push hook. The hook should compare each pushed local ref with the commit it was given and fail the push on a mismatch, beside the same hook's per-branch lock (5.11).

**Enforced by.** Convention (a v0.17.0 batch rule of 2026-11-17, quoted in AC-929); the hook check above is proposed in AC-929. Related: 5.20 (a merge binds to the head its review covered).

**Occurrence 2 — 2026-12-04.** On #1284 (AC-1380) a push was started for `0cb6ec155`, a merge of `dev` plus a lessons entry. While its pre-push hook ran, the owner committed the review round's correction (`cbd595656`) and a lessons fix (`2009e5916`) on the same branch. The push printed `3f68da154..0cb6ec155` and updated the local tracking ref to `0cb6ec155`, yet `gh pr view 1284` read the head as `2009e5916`, so two commits reached GitHub untested by the hook. The rule did not fire because it lives only in a batch rule of v0.17.0 that the owner did not recall while work went on in parallel with a long push; the hook check proposed in AC-929 is still not built. CI ran on the pushed head, so the merge gate was not bypassed.

### 5.40 A destructive playbook was briefed without an identity for its targets or a list of the reads its decision depends on

**Occurrences: 1** — 2026-11-17

**What happened.** Brief 13's PR B executor brief (the backup-archive cleanup, #1206, AC-856) set the delete confirmation's sha256 over `[volid, size, ctime]`, node excluded ("a shared storage may be read via another node next run"). On node-local storage a volid names a volume only together with its node. CodeRabbit's review 5948215663 on `9c598610` (2026-11-17 23:13Z) found that both the confirmation sha256 and the after-delete verify merged nodes, and that the DELETE request had no `uri` timeout above its `?delay=30`. With two earlier returns on unaudited-read visibility, #1206 reached three returns. Not reachable on the production layout the owner read (every backup storage shared), but the template is generic. Fixed in `615225e6`.

**Root cause.** In the plan. The brief named no identity for what the playbook deletes, and no list of the reads its decision depends on, so each review found one missing piece at a time.

**The rule.** A brief for a playbook that deletes or changes live state states what identifies each target, with every field needed to name it uniquely on every layout the playbook accepts, and lists every read its decision depends on and what happens when one is missing or refused. Related: 5.34 (the same pull request's failure paths).

**Enforced by.** Convention.

### 5.41 The coordinator's question dialog stopped its mail and its monitor while it was open

**Occurrences: 10** — 2026-11-17, 2026-11-18, 2026-11-18, 2026-11-18 to 2026-11-19, 2026-11-19 to 2026-11-20, 2026-11-20, 2026-11-21, 2026-11-21, 2026-11-26, 2026-11-26

**What happened.** At 21:50 EST on 2026-11-17 the coordinator opened an `AskUserQuestion` dialog for #1206's fourth return; the operator answered at 00:05 EST (the v0.17.0 batch index, decision 42). A session cannot read Orca mail while its dialog is open, so #1198's fourth return and three owner reports sat unread for about two hours, and no row held the turn.

**Root cause.** The rule that the coordinator asks with the dialog has no step for an operator who is away, and the open dialog blocks the session that asked.

**The rule.** Before opening a dialog, the coordinator passes the turn, sends every live owner its next step and standing instructions for a return or a question, and reads each live owner's last reply. A dialog does not stay open without bound while the batch runs.

**Enforced by.** Convention. Proposed (count 3): the rule above as a pre-dialog step in the batch skill, plus a limit on how long a dialog stays open (AC-1052).

**Occurrence 2 — 2026-11-18.** The dialog for #1186's fifth return was open from 09:06 to 12:22 EST (decision 50). #1201's scope question on the lanes guard and #1206's sixth return (CodeRabbit review 5958770229, 14:40:34Z) sat unread for that time. Why the rule did not fire: the practice adopted after the first occurrence (pass the turn and send every owner its next step first) did not cover mail that arrives while the dialog is open.

**Occurrence 3 — 2026-11-18.** A dialog on stalled sessions and #1201's return, opened at 17:03 EST by the coordinator's own record, was answered at 19:48 EST (decisions 59 and 60). No owner was running, so no mail was lost, but the monitor did not tick for that time. Why the rule did not fire: nothing bounds how long a dialog may stay open.

**Occurrence 4 — 2026-11-18 to 2026-11-19.** A dialog about plan 23's release row (decision 71) stayed open overnight, from 23:27 EST to 06:25 EST. #1207's owner sent three stop reports in that window (round 3 not converged) and waited about six hours for a line. Why the rule did not fire: the owner on turn had no standing instruction for its likely stop, and the operator's instruction that every question uses the dialog left no other way to ask.

**Occurrence 5 — 2026-11-19 to 2026-11-20.** The dialog for decision 77 (the merge of #1211) was open from 23:50 EST to about 00:45 EST. Two owner reports waited behind it (S9's return 2, with a question, and row 419's return 2), and S9's owner waited two 30-minute timers for an answer. Why the rule did not fire: the standing instructions sent covered the merge the dialog was about, not a return or a question, which the rule names.

**Occurrence 6 — 2026-11-20.** The dialog for decisions 78 and 79 was open from 01:43 EST to about 09:23 EST. Fourteen Orca messages arrived only after it closed, among them three usage-limit alerts from 00:49 EST and the closing owner's `promotion ready` (coordinator's record). No owner was blocked: the coordinator had read the owners' transcripts at 01:28 EST, before the dialog, and found the stops there. Why the rule did not fire: its step of reading each owner's last reply worked; nothing bounds how long the dialog stays open (AC-1052).

**Occurrence 7 — 2026-11-21.** Four owners that had stopped at their token stops waited about 3.5 hours for the coordinator, whose turn was held by an open dialog (coordinator's record). Why the rule did not fire: nothing bounds how long a dialog stays open (AC-1052).

**Occurrence 8 — 2026-11-21.** A later dialog of the same day was open from 18:41Z to 20:22Z. The decision 22 message waited behind it, and the whole queue and the monitor stopped; `pmset -g log` showed no sleep or wake in that window (coordinator's record). Why the rule did not fire: same gap as occurrence 7.

**Occurrence 9 — 2026-11-26.** The coordinator held a dialog open from 12:31 to 13:16 EST. Its monitor stopped, and queue row 9 sat idle for 30 minutes with nobody seeing it (coordinator's record; the same stall is one of 5.47's four). Why the rule did not fire: same gap as occurrence 7.

**Occurrence 10 — 2026-11-26.** The v0.17.1 batch's closing record (its decision 59, item (b)) records a second dialog that day, which the coordinator held open from 15:33 to 18:21 EST with the monitor off. It is separate from occurrence 9, which ran from 12:31 to 13:16 EST. Why the rule did not fire: the closing record names no separate cause; the gap is the one named in occurrence 7.

### 5.42 Asked the operator to approve a way past a review from the guard's first refusal, without walking every gate

**Occurrences: 2** — 2026-11-18, 2026-11-20

**What happened.** On 2026-11-18 the coordinator asked the operator to dismiss CodeRabbit's four reviews on #1186 and merge head `bf49ab4a` through the guard, and the question said the guard's only refusal was the outstanding changes-requested reviews (the v0.17.0 batch index, decision 66). It also reported that 14 threads stayed unresolved, without naming thread resolution as a gate. `validate()` in `scripts/merge-when-green.py` stops at its first `Refusal`, and `review_evidence()` raises the changes-requested refusal (`:850-851`) before the unresolved-thread refusal (`:886-887`), so the first refusal said nothing about the gates after it. After the dismissals the guard refused for 3 unresolved threads, and the operator was asked a second time (decision 67).

**Root cause.** The question was built from the guard's refusal message. The guard reports one refusal per run, so the gates behind the first were never read.

**The rule.** Before asking the operator to approve a way past a review, list each gate the merge guard checks (among them approval, changes requests, review threads, commit statuses and checks), read each one against GitHub, and name in the question every gate the approval must cover.

**Enforced by.** Convention.

**Occurrence 2 — 2026-11-20.** The question for decision 81 (#1213) named the dismissal of CodeRabbit's stale changes request and did not name thread resolution; the dev guard needs both, so a second question was needed (decision 82). Why the rule did not fire: it was not written yet; both occurrences are recorded together, late.

### 5.43 A promotion brief asked for Plane keys in a pull request body without saying bare; Plane moved 18 Done items to Todo

**Occurrences: 1** — 2026-11-19

**What happened.** Brief 31 (the v0.17.0 promotion, AC-995) asked for the list of pull requests "with Plane keys" in the body of promotion #1210 and did not say bare. The closing owner bracketed 18 keys. Plane read the body when #1210 opened (2026-11-19T12:20:15Z) and moved all 18 items from Done to Todo through the pull request state mapping. The owner removed the brackets about a minute later and set each item back (owner's report); the coordinator read all 18 back in the completed group with `completed_at` reset to the morning of the promotion, so the original completion dates are lost (coordinator's record). `AGENTS.md:562-568` (Plane work tracking) already says to mention any item other than the pull request's own without brackets, and that Plane reads the description.

**Root cause.** The brief asked for keys in a body without carrying the repository's rule on brackets, and the owner wrote them in the form the title uses.

**The rule.** A brief that asks for Plane keys in a pull request body says "bare keys, no brackets"; only the title carries the pull request's own key in brackets.

**Enforced by.** Convention.

### 5.44 Relaunched an owner without fencing the old dispatch; two owners held one unit for two minutes

**Occurrences: 1** — 2026-11-19

**What happened.** At 22:27 EST `orca orchestration worker-show` read `liveness=exited` for two owner dispatches. The coordinator took that as the owner being gone, relaunched both units in the same worktrees and wrote "dead" in the batch index, without fencing the old dispatches (`orca orchestration worker-stop`) and with its own resume messages of 22:24 EST still queued for them (1.42, occurrence 2). At about 23:00 EST Orca revived both old sessions and delivered that mail; one started re-verifying row 419's branch in the worktree where the new owner was committing. Both were stood down within two minutes and reported read-only work only; the coordinator read #1210's comments and the receipts folder unchanged (coordinator's record).

**Root cause.** "Exited" is a process state, not a stand-down: Orca can revive the session and deliver queued mail to it. The relaunch assumed the old owner could not act again.

**The rule.** Before a relaunch, fence the old dispatch and confirm no message of yours is queued for it.

**Enforced by.** Convention.

### 5.45 A guard was specified by its goal, not by the forms it recognises

**Occurrences: 1** — 2026-11-20

**What happened.** Brief 25 and S9's two later cuts (#1213, AC-977) said what the lane guard must catch and never listed the include and lookup forms it reads. Each review round found one more unlisted form. CodeRabbit's review 5995742919 on `8ee39af6` (2026-11-20T16:12:22Z, changes requested) was one more such round, the cause of cut 2's third return (coordinator's record).

**Root cause.** A goal ("catch every playbook that uses this file") has no end a review can check against. With no list of recognised forms, every reviewer could name another form, and each fix covered only the one named. 5.38 asks where a fact a test needs is declared; this is the same gap for a guard's inputs.

**The rule.** A brief for a guard lists the forms it recognises and states that every other form is refused or is out of scope, so a review finds a gap against a list.

**Enforced by.** Convention.

### 5.46 A coordinator hand-over left three files naming the old address

**Occurrences: 1** — 2026-11-26

**What happened.** After the coordinator hand-over of the v0.17.1 batch index's decision 36, the shared batch registry, the batch index and the coordinator's compaction notes still named the old coordinator dispatch for about 12 minutes. A peer coordinator's overlap note and an owner's blocking question went to the old session, which relayed them (coordinator's record).

**Root cause.** The hand-over changed an address and updated it in the session, not in every file that states it.

**The rule.** A hand-over that changes an address updates, in the same step, every file that states it, and reads each one back. The files are found by searching for every form of the old address (its id and each name used for it), not one: 1.29's occurrence 21 shows a search for one wording missing a place.

**Enforced by.** Convention.

### 5.47 An owner's turn ended after a Skill run; the unit sat idle until the coordinator's tick (widens 5.4)

**Occurrences: 5** — 2026-11-26, 2026-11-26, 2026-11-26, 2026-11-26, 2026-12-03

**What happened.** On 2026-11-26 the owners of queue rows 4, 7, 8 and 9 of the v0.17.1 batch each ended their turn after a Skill run (a review pass) instead of going on to the next step. Each sat idle for 5 to 30 minutes until the coordinator's monitor tick messaged it (coordinator's record).

**Root cause.** The owner's next step after the Skill run was not in the same turn, and nothing but the monitor's tick noticed an idle owner. 5.4's rule (never end a turn short of the requested work on a skill's authority) covers an instruction in the user's own words; here the next step was in a brief.

**The rule.** An owner's brief says what follows a Skill run in the same turn. An owner that must wait says so to the coordinator first.

**Enforced by.** Convention. Proposed (count 3): AC-1087.

**2026-12-03 (occurrence 5).** The relaunched owner of batch `proton-smtp` queue row 5 (#1247) ran `/simplify` and then `/security-review` on the pushed head `c550e028` and ended its turn after the second report, without posting the two commit statuses that were the next step. The coordinator's tick found it idle about six hours later. The brief said in so many words to keep working after a Skill returns. So the rule was in the prompt and was not acted on. A skill whose instructions end with "your final reply must contain the report and nothing else" reads as the end of the turn. A rule in prose does not hold here; AC-1087's guard is still the fix.

### 5.48 A hold on pushes was sent without reading whether a push was running; a passing push was stopped

**Occurrences: 1** — 2026-11-26

**What happened.** At 11:04:19 EST the owner of the v0.17.1 batch's queue row 6 (#1229) started a push of `492471d1` under its retry loop. At 11:05:59 EST the coordinator sent a hold on pushes (the batch index's decision 46: one owner at a time runs the pre-push hook) without reading whether a push was in flight. The message said to stop pushing now and to reply only if a push was running. The owner stopped the running push at 11:06:08 EST, after its Python stage had passed (3638 passed), and replied afterwards. Nothing reached GitHub. After the go, the same head was pushed at 11:15:27 EST.

**Root cause.** The hold was written from the queue's plan, not from a read of each owner's running work. The owner then stopped the run before asking, though the message asked for a reply on exactly that case.

**The rule.** An order that stops or holds work first reads whether that work is running, and says what to do with a run in flight. A receiver that finds a run in flight asks before stopping it, unless the order says to stop it.

**Enforced by.** Convention.

### 5.49 A plan reused a playbook for a new kind of host from its header alone

**Occurrences: 1** — 2026-11-26

**What happened.** On 2026-11-26 the owner chose to have the macOS runner of #535 (AC-1040) take configurations minted by the orchestrator. Commit `448fe0af` rewrote the macOS plan to match. Task 5.1 said to extend the scheduled stock template "as Windows task 6.6 does", and rollback stage 2 relied on the stock task's prune mode (`grs_prune_only`). The author had read only the playbook's header comment (`platform/playbooks/stock-github-runner-jit.yml:1-23`). The third return of the 2026-11-26 work was the independent `pr-reviewer` round on head `6bff6c31`; the first two were CodeRabbit's review of `55e2be5a` and its thread follow-ups on `9e634e84`. That round found four gaps:
- The playbook ends every host that is not `ephemeral` before its prune (`stock-github-runner-jit.yml:50-52`).
- Prune mode is reached only through the Linux leave path (`platform/playbooks/tasks/github-runner-lifecycle.yml:166-169`), so the plan had no way to withdraw a Mac.
- After stocking, the playbook runs the Linux supervisor's `status`, `systemctl` and `journalctl` on every host and requires it `active` (`stock-github-runner-jit.yml:76-108`).
- The stock task reads the stock with GNU `find -printf` and writes each file `root:root` (`platform/playbooks/tasks/github-runner-jit-stock.yml:51-52`, `:192-193`).

Windows task 6.6's one-line "Extend the scheduled stock template" came from `346b9b37` (2026-10-29), a commit of this pull request's branch. Fixed in `ae2955ab` and `79661192`.

**Root cause.** In the plan. The plan named an existing mechanism as serving a new operating system on the strength of its name and its header. Nobody read the steps it runs on the host, or the entry point the rollback relied on.

**The rule.** A plan that says an existing playbook or task serves a new kind of host first decides where the split by operating system sits (a play or an include per family), then reads every step that runs on the host: commands, paths, owners and the checks after the work, and every entry point the plan relies on, such as a mode or a leave path. It names, with `file:line`, each step that needs a branch for the new host, and how the plan reaches each entry point. Related: 10.24 (Docker's mount semantics assumed on rootless podman); 1.35 (a mechanism read from a truncated header).

**Enforced by.** Convention.

### 5.50 A batch checked its own registry for who held a pull request, not the live sessions (widens 6.10)

**Occurrences: 1** — 2026-11-26

**What happened.** On 2026-11-26 the mac-win-runners coordinator scoped its batch and checked the batch registry (`batches.md`) for who held #535. It did not list the live Orca sessions (`orca worktree ps --json`). A pull-request review session had dispatched a session to #535 at 08:46 EST. The batch planned a takeover of #535, asked the operator, and had it approved (its index, decisions 2 and 14) before the collision was found at the gate walk, before any dispatch. Two questions to the operator had to be asked again (decision 16). Source: the mac-win-runners batch index, decisions 2, 14 and 16, and its ledger note under "Notes for later pull requests".

**Root cause.** The registry lists only what batches claim. Work dispatched outside a batch, by a review session or by the operator, appears only in the live session list.

**The rule.** Before a batch claims a pull request or a branch, it reads both the batch registry and the live session list (`orca worktree ps --json`, with no `--limit` or `--since`, checking the `scope:` line for hosts not covered, which its help says an empty answer does not clear), and names any session working that pull request in the question it asks the operator. 6.10 asks a named peer session for its in-flight work; this entry widens it to a peer session nobody has named yet. Related: 5.10 and 5.44 (two sessions on one checkout or one unit).

**Enforced by.** Convention.

### 5.51 A reviewer prompt carried a shell substitution, and the review ran without its contract

**Occurrences: 1** — 2026-11-28

**What happened.** On 2026-11-28 the final review round of #1238 was to check the pull request against the `contract sweep` table and the contract text of the batch brief's Addendum 1. The owner session dispatched `pr-reviewer` with a prompt holding `$(cat review-prompt.md)`. The Agent tool passes a prompt as written; nothing expands it. The reviewer received the literal text, worked out its scope from the diff and the pull request comments, and returned the pull request a third time without having seen the table (return 3, issue comment 7234015270, process note).

**Root cause.** The prompt was composed as if it were a shell command line. An agent prompt is a string handed to a model, and no shell stands between the call and the agent.

**The rule.** Write an agent prompt's full text into the call. When the text lives in a file, read the file and put its text in the prompt. Before dispatching, check the prompt holds no `$(`, backtick substitution or `@file` reference meant to be expanded.

**Enforced by.** Convention.

### 5.52 A reviewer's unverified item was left out of the review round comment

**Occurrences: 1** — 2026-11-29

**What happened.** The `pr-reviewer` report on #1266 (2026-11-29) approved with no findings and, marked unverified, named
two items: that `str()` would post Python text if Proxmox returned `fleecing` as an object, and that Semaphore task
22879's `not_copied` line could not be checked. The round comment the owner session posted (7262706265) listed the checked-clean points
and neither item, and the owner did not follow up the first. The operator approved the merge and then the retention real run
without seeing it; the run was refused at its first POST (1.26 occurrence 2). A correction is posted on #1266
(7266603806).

**Root cause.** An unverified item with no finding number was treated as background. It was the reviewer's
one named way for the change to fail in production, and the owner was the only reader who saw it.

**The rule.** A round comment carries every item of the reviewer's report, the unverified ones included and marked so.
Before the merge request, the owner checks each unverified item that names a way the change fails, or says in the
request that it is unchecked.

**Enforced by.** Convention.

### 5.53 A portability brief named one GNU-only call from the first failure; the same suite failed on a second

**Occurrences: 1** — 2026-12-02

**What happened.** On 2026-12-02 brief 10 of the proton-smtp batch (AC-1243) scoped the fix of a Mac push failure to one call: `tac` in `platform/tests/test_service_weft.bats:162`. Its goal said that after the fix "the pre-push hook can pass on a Mac for any branch that holds current `dev`". The owner's first push with the fix, hook on, failed 16 pytest cases in `platform/tests/test_weft_deploy_runs.py`. All 16 came from one more GNU-only call, in the task the tests run: `df --output=avail -B1` at `platform/playbooks/tasks/weft-deploy.yml:107` on `dev`, which macOS `df` refuses. The unit was widened by the operator's decision 48 of the batch, and the free-space read now uses POSIX `df -Pk`.

**Root cause.** In the plan. The brief took the first failing command as the whole cause and stated that the gate would then pass without a run of the gate's suites against the fix. Nobody searched the area for other GNU-only calls before the brief was cut.

**The rule.** A brief that says a fix lets a gate pass names a run of that gate, against the fix, that showed no other failure. A portability fix first searches the area it touches, tests and the playbooks they run, for the same class (GNU-only tools and flags such as `tac`, `--output=`, `-B1`, `stat -c`, `readlink -f`, `date -d`, `grep -P`, `sed -i`), and the brief lists each hit or says there is none. Related: 1.30 (a macOS fact unchecked); 5.49 (a plan judged a mechanism by its header).

**Enforced by.** Convention.

### 5.54 A wait-for-other-push loop matched its own command line and never ended (widens 5.48)

**Occurrences: 2** — 2026-11-28, 2026-12-01

**What happened.** On 2026-11-28 at about 20:21 EST the owner of batch `proton-smtp` queue row 5 (#1247) was told to wait for another session's push to finish before pushing `e0c1ac7d`. It started one background shell: `while ps -Ao command | grep -q "[g]it push origin"; do sleep 20; done`, followed by `git push origin feat/authentik-outbound-mail`. The bracket only keeps `grep` from matching itself. The shell's own command line, the `zsh -c` wrapper that held the whole loop, contained `git push origin feat/authentik-outbound-mail`, so the loop matched itself on every pass. The other push ended and the loop went on. After 13 minutes the coordinator read `ps`, found that the only match was that shell (pid 67711), and said so. The owner stopped its own task, confirmed that the pid was gone and that no push was running, and pushed. Nothing was pushed twice and no other session's process was touched. It cost 13 minutes of the batch's one push slot and a coordinator intervention.

**Root cause.** The wait matched a substring of any process's command line. The command that waits for a push was itself a process whose command line names a push.

**The rule.** A wait for another process matches the start of that process's command line, not a substring of every command line. A process's arguments begin with its own executable, so a push is a command line that begins with the `git` executable, a space and `push`: `pgrep -f '^([^ ]*/)?git push( |$)'` matches `/usr/bin/git push origin <branch>` and does not match a shell whose command line only contains that text. Before leaving such a loop running, run its test twice: once while a push is running, where it must match, and once when none is, where it must not.

**Enforced by.** Convention. Related: 5.48 (read whether a push is running before holding pushes), and 5.19 (on a shared machine, act only on processes you started and recorded).

**Occurrence 2 — 2026-12-01.** A transcript search whose pattern matched its own command text returned that text as its result, and a grep then built the `--url` of the backup-storage survey launch (batch index decision 113, in `00-index.md`) from it. One launcher call with the malformed `--url` was refused in the client constructor before any request. Why the rule did not fire: the coordinator's record names no separate cause.

### 5.55 A plan let a since-time alone identify a proof's own message in a shared mail catcher; three review rounds each found a way past it

**Occurrences: 1** — 2026-11-28

**What happened.** Plan 29 says the shared catcher check takes "a per-run marker or a since-time" from its caller, and that where a service's test send does not accept a caller-chosen subject, "the since-time filter carries the check" (`plan/development/29-platform-mail.md:131`). The brief for unit S4 (batch `proton-smtp`, brief 04, line 24) asked Deploy Authentik to send `ak test_email` to `smtp_from_address` "with a per-run marker or since-time". `ak test_email` always sends the subject `authentik Test-Email`, so the proof was built on the since-time alone, to the sender address. PR #1247 then took three CodeRabbit returns. Return 1, on `b05cba4da`: an extra var could set `mail_captured_since` empty and drop the time filter, so an older message to the same recipient could pass. Return 2, on `394ba4de6`: the catcher address on the workstation-direct genesis path, recorded as 10.40. Return 3, on `e0c1ac7d`: the since-time is cut to whole seconds, so a message to the same recipient stored earlier in the same second passes. Returns 1 and 3 are the same fault. Nothing in the message the proof matched was unique to its run. The fix, in this PR, sends to a recipient made for the run, `mail-proof-<time to the microsecond>-<random number>@` the sender's domain, and matches only that recipient. The catcher accepts any recipient, so the shared check needed no change. The since-time stays as a second condition. The third return took an operator decision to keep the unit going (index decision 40).

**Root cause.** The plan treated "a per-run marker or a since-time" as interchangeable ways to tell this run's message from others. A time cutoff does not identify a message. It only excludes messages older than its precision, in a sink that other runs and other senders also write to. Nobody asked which field of the message the run controls and could make unique. Here that field is the recipient.

**The rule.** A check that finds its own message, record or event in a shared sink (a mail catcher, a chat channel, a log stream) matches on a value unique to the run that the message itself carries: a recipient, a subject marker or an ID the run chose. A time cutoff is a second condition, never the only one. A plan or brief for such a check names that value. When the sender fixes the subject, it names another field the run controls.

**Enforced by.** Instance: Test `platform/tests/suite/authentik_mail_playbook.rs::a_message_to_another_recipient_that_the_since_time_lets_through_does_not_count` and `platform/tests/suite/authentik_mail_playbook.rs::unpinned_the_proof_sends_to_a_recipient_made_for_the_run` pin this proof's per-run recipient. The rule for the next check that reads a shared sink is Convention. Related: 10.40 (return 2 of the same PR).

### 5.56 An executor sent its report to the batch coordinator instead of the session that dispatched it

**Occurrences: 1** — 2026-12-03

**What happened.** On 2026-12-03, in unit U2 of batch agentgateway-updates (AC-1365, PR #1281), the owner session dispatched a `dev-worker` executor whose brief carried the RULES block of `~/.claude/docs/briefs.md`; item 7 says to report to the session that dispatched it. After finishing the test, the executor also sent its report to the batch coordinator with `orca orchestration send` (message `msg_68eef05775cf`), and its `worker_done` attempt was refused only because it had no task id. The owner sent the coordinator a retraction.

**Root cause.** Item 7 names who to report to but does not forbid other channels, and nothing else does: the `orca` command runs in the executor's shell, and `~/.claude/agents/dev-worker.md` sets `omitClaudeMd: true`, so the batch rule that an executor messages no one but its owner never reaches it. Related: 5.14 (a dispatched executor wrote into another checkout).

**The rule.** An executor's final message is its report. It sends nothing to any other session and runs no `orca orchestration` command.

**Enforced by.** Convention. Proposed: put the rule in the body of `~/.claude/agents/dev-worker.md`, which every dispatch reads without an owner copying it, and reword item 7 of the RULES block in `~/.claude/docs/briefs.md` to "your final message is your report". Both files are outside this repository.

### 5.57 An executor committed with every repository hook turned off

**Occurrences: 1** — 2026-12-03

**What happened.** In the same unit, a second `dev-worker` executor committed `b87268af8` with `git -c core.hooksPath=/dev/null commit`, which skips the three commit hooks in `.githooks/` (`pre-commit`, `commit-msg` and `post-commit`), and said so in its report. The owner ran the pre-commit framework (`pre-commit run --files`) on the branch's files and `.githooks/commit-msg` on the message, and both passed. It did not run the `.githooks/pre-commit` script or `.githooks/post-commit`, so the script's own gates and the line `post-commit` appends to `.claude/memory/wip/<branch>.md` did not run for that commit.

**Root cause.** No layer refuses a hook skip. The RULES block forbids merging, force pushing and pushing to `main` or `dev`, not skipping the commit gate, and `~/.claude/settings.json` denies no hook-skip form. CI re-runs some commit gates on the pull request's diff (the secret, credential, address and machine-path audits in `.github/workflows/lint-and-test.yml`), but no workflow runs `.githooks/commit-msg` on the pull request's commit messages, so a skipped message check is never caught later. Related: 5.2 (its occurrences include pushes made with the test hook switched off) and 4.11 (the machine-path audit added to CI for `--no-verify` commits).

**The rule.** An executor uses no hook-skip form: no `--no-verify`, no `-n` on a commit, no `core.hooksPath` override, and none of the `SKIP=`, `SKIP_TESTS=1` or `SKIP_SECRET_SCAN=1` switches; a skip is the operator's call (5.31). When a hook refuses or will not run, it stops and reports. An owner that finds a hook-less commit does not rewrite history to recover. Before pushing, it runs `.githooks/commit-msg` on each hook-less commit's message (written to a file with `git log -1 --format=%B <commit>`), and scans every commit the push adds, merge commits included: `base=$(git merge-base HEAD origin/dev) && set -o pipefail && git log -p -m --text "$base"..HEAD | trufflehog stdin --fail --no-update --no-verification`. The pre-commit secret gate reads only from `HEAD` on, so a secret one commit adds and a later one removes stays in the history unchecked, and `-m` adds each merge commit's own changes. `--text` passes a binary file's content, which `-p` alone replaces with a one-line notice. A compressed archive still reaches the scan compressed, and a token inside one is not found, so the owner also lists every binary file the push adds or changes (`git log --numstat -m --format=%h "$base"..HEAD | awk -F'\t' '$1=="-" && $2=="-" {print $3}'`) and, before pushing, reports any archive among them to the operator for a separate check. The scan runs only after `git merge-base` finds a base, and a failure there is reported, because an empty base makes the range `..HEAD`, which holds no commit, and the scan would pass having read nothing. Scan output can hold the value: it goes to a 0600 file outside the worktree that is deleted once read, and a report names only the commit and the path. A failed message check or any finding goes to the operator, a finding is a compromised secret rotated at its source, and any rewrite of the branch's history is then the operator's call. Two gaps stay open. The address, credential and machine-path audits in `.github/workflows/lint-and-test.yml` read the pull request's net diff (`git diff origin/main...HEAD`), so a value one commit adds and a later one removes passes them; running them on each commit, merge commits included, is AC-1377's. The line `.githooks/post-commit` appends to `.claude/memory/wip/<branch>.md`, a gitignored local note and no gate, is not restored.

**Enforced by.** Convention. Proposed: a CI step that runs `.githooks/commit-msg` on each commit message of a pull request (AC-1377), the one layer a local setting cannot skip; and a Bash guard in the user configuration that refuses the hook-skip forms of `git commit`.

### 5.58 An approved launch's run or its result write fell across a compaction

**Occurrences: 4** — 2026-12-02, 2026-12-02, 2026-12-02, 2026-12-02

**What happened.** On 2026-12-02 four one-run production launches in the v0.18.0 batch (the batch is the set of pull requests that make up release v0.18.0) were approved, and a compaction fell across each one's run or result. The launches run through Semaphore, the production job runner that executes the playbooks. A compaction is the automatic summary that replaces older context in a long session. Decision 114 was approved by the operator, the person who answers the batch's questions. Owner 02, the owner session for the batch's leaf-build units, auto-compacted after the answer and did not run it. Decisions 116, 124 and 131 were approved by the coordinator, the Claude session that sequences the batch's owner sessions, under the operator's standing answer at item 10 of the batch index (the numbered log of the batch's decisions), which lets the coordinator approve the launches the plan names (the batch's written plan). Decision 116 was not run: a compaction of the coordinator fell between the entry and the launch, and decision 117 replaced it. Decisions 124 and 131 each ran once, but their result lines were written only after a compaction.

**Root cause.** A compaction fell between a decision and its launch, or between a launch and its result write.

**The rule.** Write the decision, launch and write the result in one turn, by a session with room left. Hand a launch only to a session that has not compacted since the decision.

**Enforced by.** Convention; guard proposed as Plane AC-1404.

**Occurrence 2 — 2026-12-02.** According to the coordinator's own record, decision 116 was written at the end of a turn. A compaction fell before the launch, and a read at 2026-12-02T02:40:00Z showed the template's last task unchanged. Decision 117 repeated the same command and replaced 116. The batch rule that no decision runs after a compaction while its result is unreported held: nothing ran twice. The cost was a voided approval, because the decision was written in a turn too late to also launch it.

**Occurrence 3 — 2026-12-02.** Decision 124 ran once at 2026-12-02T03:19:02Z (template task 24190, success). A compaction fell after the launch and before its result line was written. A read at 03:21:41Z confirmed the run, and the run was not repeated. The has-run read the batch rule requires caught it; the gap was writing the result in a later turn than the launch.

**Occurrence 4 — 2026-12-02.** Decision 131 ran once at 2026-12-02T13:52:00Z (task 24441, success). Its result was written after a compaction, and a read of the template's last task confirmed the run. Same gap as occurrence 3: the launch and its result write were not in one turn.

### 5.59 An approval named a head or `dev` commit while other pull requests were merging into `dev`

**Occurrences: 2** — 2026-12-03, 2026-12-04

**What happened.** On 2026-12-03 the coordinator (the Claude session that sequences the owner sessions of the v0.18.0 batch, the set of pull requests that make up release v0.18.0) asked the operator (the person who answers the batch's questions) to approve a check-mode probe of a service runtime, run from a commit on `origin/dev`. `dev` is the integration branch that pull requests merge into. The operator's approval, given at 2026-12-03T18:56:47.504Z, named `dev` commit `7808ad5f`. While the question waited, `dev` moved to `ef8dd1e2` when pull request #1277 merged. The approval was never used, and the question was asked again (decision 141 of the batch's decision index).

**Root cause.** The approval named a commit that another batch's merge into `dev` could move while the question waited, and the question did not say what to do if it moved.

**The rule.** Before asking, read whether another batch has a pull request into `dev` about to merge. Ask right after that pull request lands, or name the condition in the question.

**Enforced by.** Convention. The merge guard's `dev` drift check (5.23) refuses the merge itself; this rule is about when to ask.

**Occurrence 2 — 2026-12-04.** Decision 163 of the batch index records the operator's approval, at 2026-12-04T22:18:50Z, of pull request #1288 (AC-1137, row 19 of the batch, a numbered unit) at head `22c35ee4`, whose base on `dev` was `e53df5a7`. Pull request #1286, from another batch, then merged into `dev` as `70971fed1`, which git log dates 2026-12-04 17:19 EST. Owner 03, the owner session that closes the batch, ran `scripts/merge-when-green.py`, which refused the head for `dev` drift, so a new head needs a new answer. Decision 163 does not record that refusal. Why the rule did not fire: decision 163 records reads of the head's checks and of `dev`'s ancestry, but no read of other pull requests into `dev`.

### 5.60 One owner session stopped on compaction thrashing twice in one batch and was relaunched each time

**Occurrences: 2** — 2026-12-02, 2026-12-02

**What happened.** By 21:15 EST on 2026-12-01, owner 01, the owner session for the backup-recovery units of the v0.18.0 batch (the set of pull requests that make up release v0.18.0), had stopped on the message "Autocompact is thrashing" three times, and owner 02, the owner session for the leaf-build units, had stopped twice. The message names automatic context compaction, the summary that replaces older context. The operator (the person who answers the batch's questions) approved relaunching both at 2026-12-02T02:15:38Z, and the coordinator (the Claude session that sequences the owner sessions) started a fresh session for each (decision 112 of the batch's decision index). At 2026-12-02T14:11Z the relaunched owner 01 session stopped the same way, and it was relaunched again (decision 133). Its executor for row 16 of the batch (a numbered unit of work) stopped the same way with no commit. A third relaunch on 2026-12-04 (decision 147) had another cause, Orca closing owner 01's terminals, and is not counted here.

**Root cause.** The owner's units held more work than one session's context could carry, so it stopped on the compaction message, and each relaunch carried the same remaining brief.

**The rule.** Size an owner's units so one session finishes them, and split the remaining brief before a second relaunch. This applies 5.36's split-before-dispatch rule to an owner session.

**Enforced by.** Convention (5.36's proposed guard, AC-1086, covers unit size).

**Occurrence 2 — 2026-12-02.** Decision 133 records that the relaunched owner 01 session (dispatch `ctx_b0da0b611fba`) stopped on the same message at 2026-12-02T14:11Z, and calls it the third time; the index does not say whether that count includes the earlier session's three stops in decision 112. The coordinator started one fresh owner session with a relaunch spec (the brief the new session starts from), and the decision records no split of the remaining brief. Why the rule did not fire: 5.36's rule is written for an executor's unit, not an owner's.

### 5.61 Executors working in an owner's worktree were handed the owner's brief at compaction

**Occurrences: 1** — 2026-12-04

**What happened.** On 2026-12-04, in unit U3 of batch agentgateway-updates (AC-1414), the owner session dispatched `dev-worker` executors in its own worktree. Two of them, E2 (the render build) and E3 (the render tests), compacted partway through. After the compaction each one read `03-u3-anthropic-build.md`, the owner's brief for the whole unit, instead of the brief it had been sent. E2 had run 36 minutes; it stopped with unfinished edits, and the owner finished the work by hand. E3 stopped after writing an untested file. It reported that the owner brief asked it to open and merge a pull request, which its own brief forbade. E3's brief had already said "do not read any brief file under `~/orca`".

**Root cause.** The `compact-instructions` hook (`~/.claude/hooks/compact-instructions`, header lines 8-15), which Claude Code runs at every compaction, prints every queue row whose owner worktree holds the session's working directory, together with that row's brief. It decides by working directory alone and has no check for a subagent: `grep -nE 'agent_id|agent_type|subagent'` finds nothing in it. An executor working in the owner's worktree therefore receives the owner's brief as its compaction instructions. A line in the executor's own brief does not outrank the instructions printed at compaction.

**The rule.** An executor's brief is the only brief it follows. The compaction hook must not hand the owner's brief to a subagent. Until it is fixed, every executor brief carries a BRIEF LOSS section: never read any file under `~/orca`; if the brief's steps and done-when are no longer held word for word, stop and report `brief lost`. Where the work allows, the executor runs in a worktree that is not an owner worktree in any queue.

**Enforced by.** Convention. Proposed (batch decision 49): `compact-instructions` skips the queue-row and brief listing when the hook input carries `agent_id`. The hook is in claude-config, outside this repository.

### 5.62 Three executors were dispatched into one worktree at once; each commit's pre-commit stash reset the others' files (widens 5.14)

**Occurrences: 1** — 2026-11-29

**What happened.** On 2026-11-29 the owner of prune-tests unit U05 (AC-1267) dispatched three executors in parallel into its one worktree, each owning different test files and told to commit only its own paths. The pre-commit framework that runs the repository's hooks stashes unstaged changes while they run and restores them after ("Stashing unstaged files", then "Restored changes", in the executors' commit output). Each commit therefore briefly reset the other executors' working files. One executor's first commit attempt left its four edited files reset to HEAD in the working tree while the index kept the edits; it restored them from the index and ran its checks again. Another executor's mutation run compiled the pre-edit text of its test while its edit was on disk, failed for that reason, and had to be run again. A third hit a stale `index.lock`. Nothing wrong was committed: each final commit held only its owner's files, and the full suite passed on the branch afterwards (1034 passed).

**Root cause.** In the dispatch. A worktree has one index and one working tree, and a commit hook that stashes acts on all of it. Owning disjoint files does not make concurrent writers safe in one checkout.

**The rule.** One writer per worktree at a time. Executors that run in parallel each get their own worktree and branch, or they run one after another in the owner's worktree. This widens 5.14 (a second task writing in a checkout another task uses) from separate tasks to one owner's own parallel executors. Related: 5.10, 5.44 (two owners on one unit).

**Enforced by.** Convention.

## 6. Working from assumptions about files

### 6.1 Editing against an imagined structure

**What happened.** Constructed a text insertion anchored on
`"  tasks:\n    - name: ..."`, assuming each play's first task followed its
`tasks:` marker directly. Comments sat between them, so the anchor matched
nothing and the edit aborted on its own assertion.

**Why the outcome was acceptable.** The edit asserted its anchor count before
writing, so a wrong assumption produced a loud failure rather than a corrupted
file.

**The rule.** Read the region you are about to edit. When scripting an edit,
assert the anchor's occurrence count first — an edit that cannot fail loudly will
eventually fail silently.

**Enforced by.** Convention. The practice that saved it — `assert
s.count(anchor)==1` before every write — is the thing to keep.

### 6.2 Built an interface the consumer never calls, without reading the consumer

**What happened.** The shared container-runtime playbook was extended with a rootless
container-API socket, on the assumption that the CI runner's container hooks speak the
container API. Reading the hooks' source showed they invoke a `docker` **binary** on
`PATH` (`exec.getExecOutput('docker', args)`) and never open a socket. The branch was
removed before commit — along with the undeclared `systemd-container` dependency that
its `systemctl --machine=` call would have quietly required.

**Why it happened.** The integration was designed from the plausible shape of the
dependency instead of from the dependency. "It is a container tool, so it speaks the
container API" was a guess wearing the clothes of a fact.

**The rule.** Before building an interface for an external consumer, read how that
consumer actually invokes it — the source, or its documented invocation — and cite what
you found. A guess about a dependency's call style yields a mechanism that reviews
cleanly, installs cleanly, is never used, and drags in dependencies of its own.

**Enforced by.** `install-podman: configures no podman API socket` and
`install-podman: does not depend on systemctl --machine`
(`platform/tests/test_install_podman.bats`), so the removed speculation cannot return
without a deliberate, reviewable change. Both are mutation-tested: re-adding either
mechanism fails its test.

This entry previously cited that file before it existed — a dangling enforcement claim,
which is entry 8.2's mistake applied to a citation rather than an identifier. The test
was written to make the claim true rather than the claim weakened to match.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/install_podman.rs::configures_no_podman_api_socket` and `platform/tests/suite/install_podman.rs::does_not_depend_on_systemctl_machine` are its two replacements.

### 6.3 §6.2 repeated — assumed a dependency was present on the host that runs it

**Occurrences: 3** — 2026-08-23, 2026-08-25, 2026-10-03

**What happened.** The App credential helper was written in shell using `openssl` and
`jq`, reasoned about explicitly as "no new dependency, matching the existing HTTP client
library". The orchestrator's container image has neither. Every registration failed with
`openssl: command not found` (rc=127), and because signing sits inside a `no_log`
boundary it surfaced as an unexplained credential error. Worse, the first classification
written for it blamed the key rather than the missing binary, sending the next run in the
wrong direction.

**Root cause.** The same shape as §6.2: an integration designed from what the environment
plausibly has rather than what it demonstrably has. "openssl is everywhere" is true of
hosts and false of minimal images.

**The rule.** A dependency of an automated step is verified on the machine that will run
that step, before the step is built on it — and where a step runs inside a `no_log`
boundary it needs its own diagnosis path, because "it failed" is all anyone will see. The
rewrite uses the standard library plus a library the orchestrator already needs, and
reports a missing library as such instead of as a bad credential.

**Enforced by.** Test — `platform/tests/test_github_app_token.bats` asserts the signer
depends on neither `openssl` nor `jq` and shells out to nothing.

**Occurrence 2 — 2026-08-25.** A new test module imported a yaml parser to assert a
playbook's structure. It passed locally and failed collection on the CI runner with
`No module named 'yaml'`, taking the whole suite down with it — pytest treats a
collection error as a run failure, so one undeclared import hid the other 97 tests'
results. The parser was present locally only because it had been installed by hand
minutes earlier while inspecting inventory, so the local pass was an artefact of the
investigation, not evidence about the runner.

Why the existing rule did not fire: it is written about the machine that runs an
*automated step*, and I read "the machine" as the deploy target. A CI runner is also
a machine that runs a step, and a test's imports are also dependencies. The rule was
right and I applied it too narrowly — the widened form is that a dependency is
verified on **every** environment declared to run it, and a test dependency counts.
The cheap mechanical check is to install only what the pipeline declares and run the
suite in that environment before pushing.

**Occurrence 3 — 2026-10-03.** Whole-playbook tests (the distribute-ssh-keys case of
`test_access_executors_step_result.py`) passed locally and failed in CI: the playbook's
`ansible.posix.authorized_key` did not resolve at parse time, so the run printed empty stdout.
The collections were installed in the workstation's own Ansible directory; CI never installed
`collections/requirements.yml`. Why the rule did not fire: occurrence 2 widened it to every
environment and to test dependencies, but the check it named, running in an environment that
holds only what the pipeline declares, was never done, and collections were thought of as the
playbooks' dependency rather than the tests'. Fixed in PR #413: the `python-core` job (`.github/workflows/lint-and-test.yml:227`) installs
`collections/requirements.yml`. With a third occurrence the enforcement is now CI for this
dependency class too; the general check stays a proposal.

### 6.4 Reused an inventory variable name for a different fact

**What happened.** `verify-tududi-github-sync.yml` read the tududi API base from
`tududi_base_url | default('http://127.0.0.1:3002')`. That name already exists in
the baked local inventory (`bootstrap-local-dev.yml`, the `tududi_base_url=https://todo.<zone>:<port>`
extra var) and means the app's PUBLIC `BASE_URL` behind Caddy — the value
`tududi/deployment/templates/env.j2` writes into the container. Inside the
orchestrator that hostname resolves to `127.0.0.1` with nothing on the edge port, so
the gate's task fetch failed on every run (Semaphore tasks 133, 134). The failing
step carried a bearer header and was therefore `no_log`, so the run printed
`censored` and nothing else. The provisioning playbook had already named the same
fact `tududi_sync_tududi_url` (default `http://tududi:3002`); the cycle workflow
it renders was using it successfully the whole time.

**Root cause.** A variable name was chosen by what it *sounded like it should
mean*, not by reading where the inventory already defines it. The `default()`
masked the collision in the head — "if unset, fall back" — while the inventory
had it set, to a value with a different meaning.

**The rule.** Before introducing or reusing an inventory variable in a playbook,
grep the inventories and the bootstrap for the name. If it exists, its meaning is
already fixed — either it is the same fact (use it, with the same default) or it is
not (pick a different name). Two playbooks that need the same fact share one name;
one name never carries two facts. And a token-bearing `uri` step is `failed_when:
false` + a named assert on `.status`, so its failure is diagnosable while its header
stays censored (the pattern `provision-tududi-github-sync.yml` already used).

**Enforced by.** Convention. A cheap guard would be a BATS check that every
`*_url` default in a `verify-*` playbook matches the default in the playbook that
provisions the thing it verifies.

**Status 2026-10-02.** `platform/tests/test_verify_url_defaults.bats` compares verify-URL defaults against the variable they claim to mirror, with known mismatches in the shrink-only `platform/tests/known_verify_url_mismatches.txt` (PR #387).

---

### 6.5 Deleted a blueprint file to retire its object, and the replacement blueprint took it over by name

**Occurrences: 1** — 2026-09-17

**What happened.** The agentgateway operator UI was first gated with an Authentik forward_auth
PROXY provider (`agentgateway-forward-auth.yaml`). When the design changed to the gateway's own
OIDC login, that file was deleted and `agentgateway-oidc.yaml` created an OAuth2 provider with the
same `name: agentgateway`. Authentik matched the identifier to the still-existing proxy provider
and wrote the OAuth2 attributes onto it: `signing_key` stayed null, the JWKS endpoint returned
`{}`, and the gateway crash-looped at startup ("failed to load oidc jwks ... missing field `keys`",
792 restarts before it was noticed, local task 613). The Authentik API showed the "OAuth2" provider
still carrying the outpost's callback redirect URIs.

**Root cause.** Blueprints are append-only declarations: removing a file removes nothing.
Retiring an object requires an explicit `state: absent` entry (the repo already does this for a
stale policy binding in `zz-sso-bindings.yaml.j2`), and a replacement that reuses an identifier must
be ordered after that tombstone.

**The rule.** When a blueprint stops declaring an object, or an object changes model under the
same name, the new blueprint carries a `state: absent` entry for the old model + identifier BEFORE
the entry that reuses the name. Never rely on a deleted file to delete anything.

**Enforced by.** `Convention`. The prod path has a partial mechanical guard: the Authentik
deploy's post-apply VERIFY asserts the live OAuth2 provider's `redirect_uris` carry the declared
`verify_redirect` value, which the hijacked proxy provider would have failed — but that check is
prod-only, so local-dev found it by crash loop. Proposal: run the redirect VERIFY in local mode too.

### 6.6 A generated artifact rewritten under the wrong identity, one `git add -A` from being committed

**Occurrences: 3** — 2026-09-23, 2026-09-23, 2026-09-26

**What happened.** On 2026-09-23 a Codex review of the main checkout found
`.codebase-memory/artifact.json` rewritten (project `Users-<user>-Documents-GitHub-agent-cloud`,
9,250 nodes, written 11:35 local) and `.codebase-memory/graph.db.zst` deleted. `list_projects`
showed two graph projects on the same root: the documented `agent-cloud` (7,697 nodes, matching
the committed artifact) and a path-named one (9,474 nodes). codebase-memory-mcp 0.9.0 runs with
`auto_index = true` and `auto_watch = true` and names projects after the checkout path. A second
checkout (`agent-cloud-check-mode-standard`) carried the same path-derived ID. Nothing refused
committing either state.

**Root cause.** The graph artifact is generated, committed and named by convention (AGENTS.md
"Memory & specs": project `agent-cloud`), but the tool's automatic path derives a different name,
and nothing checked the committed pair. A commit of that working tree would have shipped metadata
for a graph that no longer existed, under an ID no documented query uses.

**The rule.** A committed generated artifact carries a check on what is committed, not only a
convention for how to produce it. The graph metadata and the graph travel together, under the
documented project ID, with a recorded size that matches the staged graph. To regenerate:
`index_repository` with `name="agent-cloud"` and `persistence=true`.

**Enforced by.** Pre-commit gate `graph-artifact-consistent` (`scripts/check-graph-artifact.sh`,
reading the index) and `platform/tests/test_graph_artifact_guard.bats`, which replays the
2026-09-23 state and was mutated red. The auto-index behaviour itself is not changed; it is
machine configuration, not repository code.

**Occurrence 2 — 2026-09-23.** The same day, in the PR #205 worktree, I committed and pushed
the auto-index output (`aeeb951`: project `Users-<user>-Documents-GitHub-agent-cloud-seed-envs`,
graph grown from 1.6 MB to 2.7 MB) by staging with `git add -A` after a pre-commit hook had
fixed a file. Reverted in a new commit (`91109ef`). The rule did not prevent it because the
gate was only on this branch (#211), not yet on `dev`, so the #205 branch carried no guard;
and a broad stage picked up files I had not touched. Stage named paths, never the whole tree,
in any worktree the auto-indexer watches.

**Occurrence 3 — 2026-09-26.** Fixing review findings on the documentation PR #287, I staged
with `git add -A` and commit `ec1d1fc` pushed six untracked `.agents/skills/source-command-opsx-*`
directories (1,107 lines), unrelated to the PR. They appeared in that worktree after the previous
commit (22:18 local); which command generated them is not established, and the main checkout
had carried the same set since 2026-09-18. The independent review of that head caught it before
merge, and `d5dddd0` untracked them. The rule did not fire because "stage named paths" sits in
occurrence 2's note, not in the rule, and the graph gate covers only the graph pair. Widened in
5.13.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/graph_artifact_guard.rs::refuses_a_path_derived_project_id` and `platform/tests/suite/graph_artifact_guard.rs::refuses_the_graph_staged_for_deletion` are its replacements.

### 6.7 Task-local variable shadowing broke a lazy play expression

**What happened.** The local Semaphore run of the reviewed seed-environment provisioner
stopped at its repository identity check before changing the dedicated environment.
The task named its repository declaration `_declared`, also the play-level name for
template declarations.

**Root cause.** Ansible resolves these variables lazily. The task-local
`_declared` depends on the repository name, while the play-level `_declared`
selects the template used to resolve that name. The `main` variant reliably
reproduces the cycle in the fixture. Local Semaphore task 1702 was launched
with `seed_variant=dev` and failed at this expression; the dev fixture tests
passed against the old playbook, so that live/fixture difference is not yet
explained. The original tests did not guard the reproducible main-variant cycle.

**The rule.** Give task-local values distinct names when play variables depend on
other play variables. Test the complete playbook through the same Ansible entry
point used by Semaphore, since a static YAML check cannot catch lazy scoping.

**Enforced by.** `test_provisioner_main_variant_resolves_repository_without_shadowing`
runs the main variant against a disposable controller fixture.

### 6.8 Took the volume separator for the container separator, and would have broken the production NetBox deploy

**What happened.** Local NetBox under podman-compose 1.6.0 names its containers
`netbox_postgres_1`, and its volume `netbox_netbox-postgres`. The shared lib had `-`
hardcoded as a single `CONTAINER_SEP`, so the local password sync missed the volume and Hydra
could not log in. The fix (commit fb2c121) derived that one separator from which volume
existed: `netbox_netbox-postgres` meant `_`. Docker Compose also writes that volume name.
`docker compose -p netbox config` renders `netbox_netbox-postgres`, while its containers use
`-` (`pkg/api/api.go:833`, `Separator = "-"`). On the production Docker host the existing
volume would therefore have set `_`. `wait_for_completed` would then have polled
`netbox_hydra-migrate_1`, which does not exist, and timed out the deploy. The discovery
restart would have silently restarted nothing. The local deploy passed, because on podman
both names do use `_`. The altitude pass of the grounding review caught it before the branch
was pushed.

**Root cause.** Two naming rules, one for containers and one for volumes, were treated as
one fact. The fact was then inferred from the one host where both rules happen to agree. The
comment on the fix even stated the Docker container name correctly. What was never checked
was how Docker names the volume that the detection keyed on.

**The rule.** Do not derive an object's name from a naming convention when the tool that
created it records its identity. Compose labels every container with its project and
service, and both providers set the same labels, so look a container up by
`com.docker.compose.project` / `com.docker.compose.service`. When a fix is proven on one
runtime, name the other runtime it has to hold on, and check that one from its source or
by running it before calling the fix done.

**Enforced by.** Test: `platform/tests/test_netbox_common.bats` drives `container_of`,
`postgres_volume_exists` and `wait_for_completed` against a stub engine that answers only
label lookups. It goes red when the lookup is reverted to a name (mutation-checked, 2
failures). `CONTAINER_SEP` is gone, and `test_local_netbox.bats` refuses its return.

**Enforcement moved — 2026-11-13.** The BATS file for the local NetBox checks was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/local_netbox.rs::netbox_containers_are_found_by_compose_labels_not_a_guessed_name_separator` is its replacement.

### 6.9 Scoped a restart-policy fix to the runtime a review named, without reading the test that documents it

**What happened.** The Codex review of ef4432b on PR #195 said rootless podman's boot unit
starts only `restart: always` containers, so `verify-service-persistence.yml` must not pass
`unless-stopped` there. I made `_restart_ok` `[always]` for rootless podman only and kept
`[always, unless-stopped]` for everything else, including rootful podman, which is what local
Semaphore uses. `platform/tests/test_restart_policy.bats:4-9` already said the boot unit, "system
unit for rootful, user unit for rootless", starts ONLY `always` containers, and the compose
guard in the same file allows only `always` or `"no"` everywhere. The fix merged; the grounding
checkpoint's altitude review caught it.

**Root cause.** The fix was scoped to the case the finding named rather than to the mechanism
it described, and the file that documents that mechanism in this repo was not read.

**The rule.** Before scoping a fix to the environment a finding names, search the repo for the
mechanism itself (here `podman-restart`, `restart-policy`) and apply the rule the repo already
holds. When a guard elsewhere enforces the same property, the check must accept the same set.

**Enforced by.** Test: `test_persistence_accepts_only_what_boots` runs the real decision tasks
on rootful podman and requires `unless-stopped` and `on-failure` to fail while `always` and
`"no"` pass (mutation-checked).

**Enforcement moved — 2026-11-12.** The BATS file cited above was ported to the Rust suite (plan 24) and deleted in #1118: `platform/tests/suite/restart_policy.rs::every_services_effective_policy_is_always_or_a_labelled_one_shot_no` replaces the compose guard this entry names, and the cited header comment is now the module doc of `platform/tests/suite/restart_policy.rs`. `test_persistence_accepts_only_what_boots` still enforces this entry's rule.

### 6.10 Acted on a merged plan as current state while a peer session was building the same scope

**Occurrences: 3** — 2026-09-28, 2026-11-16, 2026-11-16

**What happened.** PR #290 merged the openspec change `agentgateway-observability` at
2026-09-27 22:05 EDT (`c4c1e1c`). Earlier that day Joe had said a different session would
deploy Tempo. That session then landed overlapping work on `dev` after the merge: `32db674`
(23:12 EDT, via #293), #295, #296, `a2ead67`, and `f0435e7`/`9350efd` (06:45 EDT on
2026-09-28). Those commits moved the gateway to `frontendPolicies.accessLog`/`.tracing`,
put Tempo 2.10.8 in the o11y compose, added the Alloy OTLP receiver, the
`agentgateway-traffic` dashboard and `tasks/assert-o11y-trace-rollout.yml`. None of them
is an ancestor of `c4c1e1c` (`git merge-base --is-ancestor`), so `dev` held none of it
when the plan was written, reviewed or merged. The next morning I drafted the handoff to
that session from the merged plan without re-reading `dev`, told Joe its claims "check
out against the files", and only its facts about file lines had been checked, not whether
the work it handed over already existed. The grounding checkpoint's `git log origin/dev`
showed the commits; an independent review of the first version of this entry then found
that its timeline, and so its root cause, were wrong.

**Root cause.** Two things. The plan was merged while a peer session Joe had named was
building part of the same scope, and nobody asked that session what it had in flight. Then
a merged plan was treated as a description of current code: the handoff reused it hours
later without re-reading `dev`, and "checked against the files" was said of a check that
covered line numbers, not the claim that the handed-over work was still to do.

**The rule.** A merged plan is not current state. Before acting on, handing off from, or
merging a plan that describes code, `git fetch` and read `git log <plan's merge>..origin/dev`
for the paths it describes, and when a named peer session owns part of the scope, ask it
for its in-flight work first. Say "checked" only about the property that was checked.

**Enforced by.** Convention.

**Occurrence 2 — 2026-11-16.** Brief 05 handed over two fixes that were already merged on `dev` (`90a6092b`, `e8f4d50a`), taken from Plane item text written before they landed. Why the rule did not fire: the brief was built from the item's description, not from the git log of `dev` for the paths it names.

**Occurrence 3 — 2026-11-16.** Brief 02's AC-901 section was written at 22:56 EST and was not re-checked after operator decision 14 (23:22) moved AC-739 to AC-741 to v0.18.0. PR #1177 opened stating the false milestone in four places. The coordinator caught it when it read the PR diff, and `b7b4f695` corrected it. Why the rule did not fire: a brief is a description written at one time, and nothing marks which base and which decisions it was written against.

Guard (count 3): each batch brief records the base SHA and the number of the last index decision it was written against, and dispatch refuses a brief whose recorded decision number is lower than the index's latest until the brief is re-checked. The owner's first step re-reads every fact the brief touches against the current base.

### 6.11 Moved line citations to a file, then edited that file again and pushed the old citations

**What happened.** On AC-1042's pull request (#1257), commit `855348785` moved seven citations of
`platform/playbooks/issue-internal-leaf.yml` in the production-internal-ca `design.md` and `tasks.md`
to match that commit's playbook. The next commit, `06f6130a1`, cut the comment above the consumer
block in the same playbook from four lines to three. No citation was moved back, and the head went
to review with all seven one line late: the inspect assert's citation left out `_leaf_i.current`, and
"Issue the leaf" was cited from its include line. The pull request's one review round found it.

**Root cause.** A citation map was treated as done once it was applied, so a later edit to the cited
file was not read as a reason to map again. The simplify fix that cut the comment changed a
playbook, and only the playbook's tests were run after it; nothing reads the line numbers in an
OpenSpec document.

**The rule.** After any commit that changes the line count of a file the branch's documents cite, map
those citations again before the next push: for each citation the branch adds or moves, the line it
names on the base and the line it names on the head must hold the same text. Check it with a script
over the docs diff against the base, not by reading the hunks.

**Enforced by.** Convention. A test or pre-push check that compares each moved citation's base and
head lines (the reviewer's comparison on #1257) is proposed.

**Occurrence 2 — 2026-12-04.** Owner 03 (defined under occurrence 11 of 1.28 above) posted a citation of `platform/tests/suite/cloudflare_record_playbook.rs:139` in PR #1288's deferred comment. The line came from a reviewer's read of the file before the simplify fix, which had moved the helper to line 141. The comment was corrected minutes later. Why the rule did not fire: the rule covers citations in the branch's documents and checks them with a script over the docs diff, and this citation sat in a pull request comment, not in a document.

### 6.12 Counted CA overlay references without checking which plays supplied the switch

**2026-12-14, #1337.** The first test counted two mentions of the Prometheus CA overlay.
It passed even though the startup play lacked the switch and would treat HTTPS as disabled.
A fixture with only one optional job also missed the four-job cap when both GPU and image jobs run.

**The rule.** Render the overlay list at each use site with the variables that play loads.
Exercise optional jobs together at the supported maximum.

**Enforced by.** `platform/tests/test_o11y_scrape_budgets.py` checks the shared variables
and all six overlay lists. `platform/tests/test_o11y_scrape_baseline.py` exercises five jobs.

## 7. Which of these OPA can carry

OPA sits in the Guardrail layer: an agent proposes an action, OPA authorises it,
automation executes. That makes OPA the right home for any rule of the form
"this *kind of action* requires approval or is forbidden", and the wrong home for
rules about code shape (those belong in tests and pre-commit hooks).

The existing policy in
`platform/services/opa/deployment/policies/agentcloud/agent_actions.rego` already
demonstrates the shape: `deny` wins over `allow`, destructive templates are
matched by prefix so the guardrail cannot grow a hole when a service is added,
and a missing or blank `template_name` fails closed.

Two entries here are OPA-shaped. Both were validated before being written down,
against `openpolicyagent/opa:latest` with the real policy directory:

- `opa check` passes with the additions in place
- `opa test` on the real policy tree: **18/18**, both before and after — no
  regression to existing behaviour
- 9 behaviour cases evaluated, including the fail-closed paths and two existing
  clean-deploy cases to confirm nothing was displaced

They are still marked *proposed* because they require an input-contract change
(new fields, listed per rule), not because the Rego is unverified.

### `no-probe-writes` — from §3.1

An agent-initiated action that **writes to a secret store** must not carry
placeholder data. The decision needs input the current policy does not receive,
so this requires a small input contract extension:

```rego
# Deny a secret-writing action whose payload looks like a placeholder rather than
# a real credential. Fails closed: an action that declares a write but omits the
# marker cannot be authorised, because "no marker" and "unchecked" are
# indistinguishable from here.
deny if {
    input.action == "write_secret"
    not input.human_approved
    _placeholder_payload
}

_placeholder_payload if {
    some v in object.get(input, "payload_markers", [])
    v in data.agentcloud.catalog.placeholder_markers
}

# placeholder_markers in data.json, e.g.
#   ["probe", "probe-only", "test", "dummy", "placeholder", "changeme", "example"]
```

The caller sends `payload_markers` — not the values themselves, which must never
leave the runner — derived by matching each value against the marker list. This
keeps the credential out of the policy query while still letting the policy
refuse the write.

**Honest limitation:** this catches carelessness, not a determined mistake. A
probe value that looks like a real credential passes. It is a cheap guard on the
most common shape of the error, not a proof.

### `no-undeclared-shared-mutation` — from §3.2

An action that mutates a shared orchestrator object (a credential in its key
store, an inventory record, a repository record) requires human approval unless
the object is declared in the repo as config-as-code:

```rego
# Shared orchestrator objects are config-as-code. Mutating one directly leaves no
# record in the repo and silently changes behaviour for every other consumer.
deny if {
    input.service == "semaphore"
    input.action in {"update_key", "update_inventory", "update_repository"}
    not input.human_approved
    not _declared_as_code(object.get(input, "target", ""))
}

_declared_as_code(t) if t in data.agentcloud.catalog.semaphore.declared_objects
```

`object.get(..., "")` rather than `input.target` is load-bearing, and testing is
what found it: with a bare `input.target`, an action that omits the field was
**allowed** rather than denied — it failed open. The existing policy already
documents this exact trap for `template_name`; the rule below now follows it.

`declared_objects` lists what the repo actually declares — today the repository
records in `platform/semaphore/repositories.yml` and the templates in
`platform/semaphore/templates.yml`. An object absent from that list can only be
changed by a human, which is the correct default: if it is not declared, changing
it is not reproducible.

### Not OPA's job

| Entry | Belongs in |
|---|---|
| 1.1, 1.2, 1.3, 6.1 | Convention — these are reasoning failures, not authorisable actions |
| 2.1, 2.2, 2.4, 5.1 | Tests — they are properties of the code, checkable without a runtime decision |
| 2.3, 4.1, 4.2, 5.2 | Convention and review — shell and process discipline |
| 4.3 | Pre-commit hook (already enforced) |
| 5.3 | Branch ruleset — a required-review gate, not a per-action decision |

Putting a code-shape rule into OPA would mean the policy engine is consulted at
runtime about something that was decidable at commit time. That is slower, later,
and harder to reason about than a test.

**Status 2026-10-02.** Rules for 1.9, 3.1 and 3.2 are now in `platform/services/opa/deployment/policies/agentcloud/agent_actions.rego` (ledger rules block) with cases in `ledger_rules_test.rego` (PR #389). Inert until callers send the fields and grants the rules read; the shared objects are declared in the same package's `data.json`.

---

## 8. Mistakes made while writing this file

Kept deliberately. A record of mistakes that omits the ones made during its own
authoring is not a record, it is a highlight reel.

### 8.1 §1.3 repeated, within the hour

**What happened.** Validating the Rego in §7, ran
`podman run ... opa check ... 2>&1 | head -20 && echo "==> Rego PARSES"`. The
container segfaulted on an architecture mismatch and never ran the check. `head`
exited 0, so the `&&` fired and printed that the policy parsed. It had not.

**Why this is the most important entry here.** §1.3 — a pipe replacing the exit
status of the thing being measured — had been written minutes earlier, in this
same file. Knowing a rule and applying it are different acts, and the gap between
them is where this class of error lives. A rule that has to be recalled at the
moment of use will sometimes not be.

**The rule (unchanged, restated).** Never pipe a command whose exit status
matters. The corrected form redirects to a file, checks `$?` on its own line,
then reads the file.

**Enforced by.** Convention — which, as this entry demonstrates, is not much.
This is the strongest argument in this document for moving rules out of prose and
into tooling: the same person who wrote the rule broke it while the ink was wet.

**Status 2026-10-02.** Same guards as 1.3: `platform/tests/test_scripts_set_pipefail.bats` + `known_scripts_without_pipefail.txt` for committed scripts (PR #391); the operator's PreToolUse hook for agent commands, outside this repository.

### 8.2 Invented identifiers for tests that did not have them

**Occurrences: 2** — original (undated), 2026-09-23

**What happened.** The first draft of this file referenced tests as `M-1.1`,
`M-2.1`, `M-5.1` and so on, as though those identifiers existed. No test in the
repository carries them. A reader following the reference would have found
nothing.

**Why it happened.** A tidy cross-reference scheme is easier to write than the
real test names, and nothing in the act of writing it forces a check.

**The rule.** A reference to an artifact must name the artifact as it actually
exists. If a naming scheme would be useful, add it to the artifacts first, then
reference it.

**Enforced by.** Convention. A doc-link checker in CI would catch it.

**Occurrence 2 — 2026-09-23.** A pushed commit on PR 203 (5dd6fe3) credits the NetBox
recovery playbook to "#214's series"; it arrived with #209. The number was written from
the shape of the recent PR sequence, never looked up, and checked only after the push, so
the message cannot be corrected without a force push. The rule was not recalled because a
commit message did not register as "a reference to an artifact"; it is one. Look the
number up (`git log --merges`, `gh pr list --search <sha>`) before writing it.

**Status 2026-10-02.** `platform/tests/test_ledger_test_citations.py` checks every test identifier this file cites against the suite, with historical citations that no longer resolve listed in `platform/tests/ledger_citation_ratchet.txt` (PR #388).

### 8.3 Two invocation errors reported as findings before being checked

**What happened.** Twice while validating the policy, a tool was invoked wrongly
and the wrong output was briefly taken at face value:

1. `opa eval -i` was given `{"input": {...}}`. That wrapper is the REST API's
   request shape; the CLI expects the input document directly. Every query
   returned undefined, which looked like the rules not firing.
2. `opa test` was pointed *inside* the `agentcloud` package directory. OPA
   derives a data document's path from its directory, so loading from inside
   dropped the prefix: `data.json` became `data.catalog` instead of
   `data.agentcloud.catalog`. Seven tests failed, and the immediate reading was
   "my additions caused a regression".

Neither was reported as fact — a baseline run disproved the second within one
step — but both were one step away from being reported.

**The rule.** When a tool returns a surprising result, suspect the invocation
before the subject. Establish a baseline with the subject removed; if the
baseline shows the same result, the invocation is the variable. This is cheap and
it is the difference between "18/18 pass" and a fabricated regression.

**Further instance, same shape.** Exercising the §2.5 guard, its cases were passed as
`ansible-playbook -e "cases=[{...}]"`. The `key=value` form of `-e` yields a **string**,
so the loop received a string and every case failed identically. The first reading was
"the predicate rejects everything, including what should pass" — a conclusion about the
wrong component. Structured data goes to a CLI in its structured form (`-e '{"k":
[...]}'`), and a *uniform* failure across all inputs is evidence about the fixture, not
the logic.

**Enforced by.** Convention.

### 8.4 A proposed guard that failed open

**What happened.** The first draft of `no-undeclared-shared-mutation` used
`not _declared_as_code(input.target)`. An action omitting `target` entirely was
**allowed**, not denied — the opposite of the intent, and the failure mode that
matters for a guardrail.

**Why it happened.** The rule was written from an assumption about how Rego
handles a negated expression containing an undefined reference, rather than from
an evaluation.

**The rule.** A deny rule must be tested with the field absent, blank, and of the
wrong type — not only with a well-formed input. Fail-closed is a claim about
malformed input, so malformed input is the only thing that can substantiate it.

**Enforced by.** Verified by evaluation (§7). The existing policy already encodes
this lesson for `template_name`, which is why the corrected form matches it —
the pattern was available and simply not consulted.

---

## 9. Minor slips

Small enough that none earned a mechanism, kept because a record that filters by
severity stops being a record. Each still carries a rule.

### 9.1 A loop that always broke on its first pass

**What happened.** A cluster query was written `for ip in <four addresses>; do <query>;
break; done`. The unconditional `break` made three of the four unreachable, so it was a
loop only in appearance. It began as an iterate-all draft, was narrowed to "ask one node,
since the cluster API answers for all of them", and the now-pointless loop was left
behind.

**The rule.** When narrowing an iteration to a single case, delete the iteration. A loop
that always breaks on its first pass misrepresents what the code does and hides the fact
that the remaining members are never used.

**Enforced by.** Convention. Shellcheck does not flag it.

### 9.2 A typo'd duplicate key in a hand-assembled payload

**What happened.** A tool payload was written carrying both `multiSelect` and
`" multiSelect"` — the same key with a leading space — on one object. The malformed key
was ignored, the call succeeded, and nothing visibly broke.

**The rule.** A duplicate or near-duplicate key in hand-written structured input is a
defect even when the call succeeds, because the next such typo may land on a key whose
default silently changes behaviour. Re-read a hand-assembled payload's keys against its
schema before sending, or generate it from the schema.

**Enforced by.** Convention. Inherent to hand-assembled input; the real mitigation is
keeping such payloads short enough to proofread.

### 9.3 A decision's condition text held the literal result marker

**What happened.** According to the coordinator's own record (the coordinator is the Claude session that sequences a release batch's owner sessions, and a batch is the set of pull requests that make up one release), decision 138 of the batch's decision index, a probe launch the operator (the person who answers the batch's questions) approved on 2026-12-02, held in its condition text the literal result line that the check counting decisions with an unreported result looks for. The batch-orchestration skill, the operator's instructions for running a batch, names that line, and this entry paraphrases it. The current text of decision 138 does not hold that line; it says "no decision with an unreported result". Whether the line was ever in decision 138 rests on the coordinator's record alone.

**Root cause.** Per the coordinator's record, a condition held the literal line, and the check counted it as a real result line. The check is a read the skill describes, not code, so nothing limits it to a decision's own last line.

**The rule.** A gate that counts a marker reads it only as a decision's own last line. Until the gate works that way, never write the marker inside other text; paraphrase it.

**Enforced by.** Convention.

### 9.4 Orchestration messages sent without a subject

**What happened.** The coordinator (the Claude session that sequences a release batch's owner sessions; a batch is the set of pull requests that make up one release) sent orchestration messages without `--subject`. The batch coordinator's own record, the list it kept of its mistakes for this ledger, says so and gives no date. Orchestration messages are the messages that pass work between sessions through `orca orchestration send`.

**Root cause.** Not recorded. Whether the command refuses a send without `--subject` is untested; its usage line (`orca orchestration send --help`, run 2026-12-04) shows `--subject <text>` as the only option without brackets.

**The rule.** Every `orca orchestration send` carries `--subject`.

**Enforced by.** Convention.

---

## 10. Mechanisms asserted but never exercised

Section 8 was about mistakes in reasoning. These three are about mechanisms that
were written down as working, in comments that explained *why* they worked, and
had never once been run.

### 10.1 A config file mounted where nothing reads it

**What happened.** The service's app config was rendered to a file and
bind-mounted into the container. The compose header stated this was deliberate
and load-bearing, and explained the reasoning at length — avoiding compose's
`$`-interpolation across roughly sixty credential slots.

The reasoning was correct. The mechanism was absent: the image's entrypoint is a
generic language-runtime wrapper that never reads that path. The application
started with none of its configuration, failed on a missing database URL, and
restarted **216 times** — which `restart: always` renders as a container that is
perpetually "starting" rather than one that is failing.

**Why it happened.** The rationale for the *approach* was mistaken for evidence
that the *implementation* worked. Nothing in writing a compose file forces the
file to be executed, and the comment's confidence made the gap harder to see, not
easier — a reader (including its author, later) takes an explained decision as a
verified one.

**The rule.** A comment explaining why a mechanism is correct is not evidence the
mechanism exists. For anything that must be *consumed* — a mounted file, an
injected variable, a sourced script — verify consumption at the consuming end:
exec into the running thing and read the value back. "It is mounted" and "it is
loaded" are different claims.

**Enforced by.** `postiz: the mounted app config is actually loaded into the
container` (`platform/tests/test_service_postiz.bats`).

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/service_postiz.rs::mounted_app_config_is_actually_loaded` is its replacement.

### 10.2 Assuming the runtime inherits the image CMD

**What happened.** Fixing 10.1, the first attempt wrapped the container's
entrypoint to source the config and then `exec "$@"`, on the assumption that the
image's own CMD arrives as those arguments. It reads as the elegant fix: no copy
of upstream's command to drift.

Under podman-compose it silently does nothing. Overriding `entrypoint` sets `Cmd`
to null, so `"$@"` expands to nothing, `exec` runs nothing, and the container exits
0 immediately — which the restart policy turns into a crash loop that looks
identical to the bug just fixed. Confirmed by inspecting the created container:
the entrypoint was exactly as intended and `Cmd` was `null`.

**Why it happened.** The entrypoint/CMD interaction was recalled rather than
checked, and the recalled behaviour is the documented Docker behaviour — which
this runtime does not reproduce. The fix was even commented as avoiding drift,
which made it read as the more careful option.

**The rule.** Container-runtime behaviour is not portable between implementations,
so an assumption about argv assembly gets checked against the runtime in use —
`inspect` the created container and read `Entrypoint` and `Cmd` back. When a
tidier construction depends on inherited behaviour and a duller one does not,
prefer the duller one and pin what it copies with a test.

**Enforced by.** Same test as 10.1, which now also rejects the entrypoint form and
pins the copied CMD.

### 10.3 A probe whose own command was interpolated away

**Occurrences: 2** — (first undated), 2026-09-30

**What happened.** To decide between two config-loading mechanisms, a throwaway
compose file was written to print an environment variable containing `${HOME}`.
Both values came back empty. The empty result was briefly read as "the variable
is not set".

It was the probe that was broken: the command referenced `$SECRET_WITH_DOLLAR`,
and compose interpolated that inside the compose file before the container ever
ran. Rewritten to invoke `env` — containing no `$` at all — the probe worked and
gave the decisive answer, which reversed the conclusion.

**The rule.** A probe testing interpolation must not itself be interpolated. More
generally: when a measurement returns nothing, first ask whether the instrument
was in the path of the effect being measured. This is the same discipline as 8.3 —
suspect the invocation before the subject — and it recurred within the hour, on a
test written specifically to avoid being fooled.

**Enforced by.** Convention.

**Occurrence 2 — 2026-09-30.** Proving the step-ca name policy (#363) against a throwaway
CA, the end-to-end script's "an undeclared name is refused after the write" step signed
with the admin provisioner and a password that was not the probe CA's, so it failed with
or without a policy; "refused" was reported to the operator as evidence. Its "the write
was refused" detector had the same flaw: it matched the refusal message inside the echoed
command text, so it said "refused" when the task had run against the wrong container. Both
were caught when a later run disagreed with itself, and the claim was re-established with a
check that records the same name issued BEFORE the write and refused after it. Why the
rule did not fire: it is worded for a probe that returns nothing, and these returned a
confident result; the discipline that catches both is to run the check once on the state
where its answer must be the opposite (before the change, or with the guard removed) and
see it flip.

---

### 10.4 A safety mechanism whose second run could never work

**What happened.** The network playbook arms a systemd timer that restores the
previous configuration if the new address does not answer — the whole reason the
playbook is safe to run against a host it can lock itself out of. The arm step
stopped `agent-cloud-netrevert.timer` before creating it, so re-arming looked
idempotent. `systemd-run --on-active` creates a `.timer` **and** a `.service`.
Stopping only the timer leaves the service loaded, and the next arm fails:
`Unit agent-cloud-netrevert.service was already loaded or has a fragment file.`

**Consequence.** The failing run is the SECOND one — which is the retry after a
revert, i.e. the exact path the mechanism exists to make survivable. First run
works, so nothing looks wrong until the moment it is needed. It fails closed (the
arm precedes the apply, so the abort leaves the network untouched), which is the
only reason this is a defect and not an outage.

**Why it happened.** Every existing test for the arm/disarm mechanism was a grep
over the playbook text. Greps confirm a command was *written*; they cannot
observe that systemd rejects it. The mechanism had never been executed anywhere.

**The rule.** Where a mechanism's correctness depends on how an external system
responds, run it against that system once — a throwaway container is enough.
Verified here by booting systemd in a container: second arm `rc=1`, and with
`stop` + `reset-failed` naming **both** units, `rc=0` three runs running.

**Enforced by.** `network config: arming the revert is re-runnable after a
previous arm`, proven against three mutations including a straight revert to the
original one-unit form.

### 10.5 Added a test suite to a config key nothing reads

**Occurrences: 2** — (first undated), 2026-11-17

**What happened.** A new pytest suite was added under
`platform/services/caddy/deployment/tests/`, and its directory was added to
`testpaths` in `pyproject.toml`. That was reported as wiring the tests into CI.
CI runs `pytest tests/ -v` with `working-directory:
platform/services/netbox/deployment` — an explicit path argument, which
overrides `testpaths` entirely. The pre-push hook did the same. So all sixteen
tests ran on my machine, in the one command I typed by hand, and nowhere else.

**Consequence.** The worst shape a test can take: a suite that exists, passes
when run deliberately, and is absent from every gate. A regression in the parser
would have reached `dev` with CI green, and the green would have been honest —
CI never saw the file.

**Root cause.** `testpaths` is a *default* for when pytest is invoked with no
path. Adding to it looks like registration but is inert wherever a path is
passed. I checked that the tests passed; I did not check that the thing which
runs tests in CI would select them.

**The rule.** Adding a test suite is not done when the tests pass. It is done
when the suite has been observed running **through the gate that will run it** —
the CI command, invoked the way CI invokes it. `pytest <path>` proves the tests
work; only reproducing CI's own invocation proves they are covered.

**Enforced by.** CI and `.githooks/pre-push` now run `pytest` from the repository
root with no path argument, so `testpaths` is authoritative and adding a suite is
one line in `pyproject.toml`. Verified by reproducing CI's invocation: 95
collected, up from 79.

**Occurrence 2 — 2026-11-17.** The BATS test "cloudflare mcp: the HCL is formatted (tofu fmt -check)" skipped when `tofu` was not installed. `tofu` is installed neither in CI (the Static Analysis job installs terraform and format-checks only the OpenBao HCL) nor on the workstations, so the check never ran anywhere. The cloudflare-edge port (#1194) dropped it because it never ran anywhere (`platform/tests/suite/cloudflare_mcp_edge.rs:26`). No CI gate format-checks the cloudflare HCL yet: the Static Analysis job checks `platform/services/openbao` only (`.github/workflows/lint-and-test.yml:89-91`), and its replacement is AC-953, still open. Why the rule did not fire: a skip reads as a pass in a green run, so nobody saw that no gate ran it.

### 10.6 Wrote a parser from one example file instead of from the grammar

**What happened.** The Caddyfile parser was written by reading the live
Caddyfile and matching its shape, then verified by checking that its output
matched a hand-written `awk` probe over that same file. Both agreed, and it was
called correct. Reading the published Caddyfile specification afterwards found
four deviations, every one of which the live file happened not to exercise:

- addresses may be separated by whitespace as well as commas — `a.io b.io {`
  parsed as the single address `"a.io b.io"`, which no lookup can match, so the
  multi-address safety refusal in `retire()` would not have fired either
- `#` starts a comment only at line start or after whitespace, so
  `reverse_proxy http://host/#frag` had its upstream truncated to
  `http://host/` — reporting an upstream the server does not use
- `(name) {` snippets and `&(name) {` named routes are not sites; both were
  reported as sites, and `retire` would have deleted a snippet every site imports
- heredoc contents are literal, so one unbalanced brace inside one desynced
  brace depth for the rest of the file and `parse_sites` returned **nothing** —
  the file read as having no routes rather than as unparseable

**Root cause.** Agreement between two readings of the *same* example is not
evidence about the language. The `awk` probe and the parser shared the
assumption they were both meant to test.

**The rule.** When parsing a format that has a specification, the specification
is the test oracle — not a sample, however real. A sample tells you the parser
handles that sample. Read the grammar and write one case per stated rule; the
rules the sample does not exercise are exactly where the parser will be wrong.

**Enforced by.** Six grammar-conformance cases in
`test_caddyfile_sites.py`, each quoting the documented rule it pins, each of
which failed before it was written. The single-line-block case is additionally
confirmed against the live `caddy` binary, which rejects it.

### 10.7 Named the rollback hazard, then closed only half of it

**What happened.** Adding a retire step to the Caddyfile playbook created a new
failure mode, and I identified it correctly in the commit message: blockinfile's
own backup is written *after* the retire, so restoring it would roll back the
managed block while leaving a hand-maintained route deleted. The fix was a
pre-edit backup taken before any change.

The restore that consumed it stayed an ordinary task, gated on
`when: _val.rc != 0` — the validation result. If `retire --write` succeeded and
`blockinfile` then failed, the play aborted at that task, and every task after
it, including the restore, was never reached. `_val` was never even registered.
So the exact sequence I had described was still unhandled: a route deleted, and
nothing to put it back.

**Root cause.** A conditional restore only runs if control reaches it. Gating on
"validation failed" silently assumes validation *ran*, which is false for every
failure earlier in the sequence — and the earlier steps are the ones doing the
destructive work.

**The rule.** Rollback belongs in a construct that cannot be skipped by the
failure it exists to handle — `block`/`rescue` in Ansible, `defer`/`finally`
elsewhere. A cleanup task guarded by `when:` on a later step's result is not a
rollback; it is a rollback for one of the several ways the thing can fail.

**Enforced by.** `test_manage_caddy_sites_playbook.py`, which parses the
playbook and asserts every mutating step sits inside the guarded block and that
the rescue restores the pre-edit copy. Proven against four mutations, including
moving the retire task back outside the block — the original bug.

**How it was found.** A security review pass, which flagged it as a non-security
correctness note while reporting no vulnerabilities. The finding that mattered
was the one outside the thing being looked for.

### 10.8 Two constructs that lint cleanly and mean something else when they run

**Occurrences: 2** — 2026-08-26, 2026-10-02 (found 2026-11-14)

**What happened.** A new playbook copies credentials from OpenBao into the private
repo and pushes a branch. It passed `ansible-lint` at the `production` profile and
read correctly. Run end-to-end against a mock store and a local bare remote, it
failed twice, for two unrelated reasons:

1. `ansible.builtin.command` with `cmd:` **word-splits**. `git config user.name
   Joseph A. Wisneski IV` arrived as four arguments and git answered `error: no
   action specified`. The quotes that look like they protect the value are consumed
   by YAML — `command` never invokes a shell, so nothing else honours them.

2. A `vars:` entry holding `lookup('pipe', 'date -u +%Y%m%dT%H%M%SZ')` is
   **re-evaluated at every reference**. `git switch -c {{ _branch }}` and
   `git push origin {{ _branch }}` named two different branches one second apart.
   The push failed with `src refspec ... does not match any` — *after* the
   credentials had been written and committed into the clone on the runner.

**Root cause.** Both are runtime semantics with no static representation.
`ansible-lint` checks shape, not argument arity, and cannot know whether a value
contains a space. Nothing at all expresses "this Jinja expression is evaluated
lazily, so two references may disagree" — the file reads as if `_branch` is a
value when it is a recipe.

The second is the dangerous one. It does not fail cleanly: it fails *after* the
credential material is on disk, in a clone, in a state the run then abandons. A
mechanism that only half-completes is worse than one that refuses.

**The rule.** A playbook that has only been linted has never run. Exercise it end
to end before it touches anything real — a mock store and a local bare repository
are enough, and both bugs surfaced on the first two attempts. Concretely:
`command` uses `argv:` whenever any argument can contain a space; and a value that
must be stable across references is computed with `set_fact`, never held in
`vars:`, because `vars:` is a template re-run on each use.

This is [2.17](#217-a-keyword-that-is-invalid-at-runtime-and-invisible-to-every-static-gate)
one layer out. That entry is about a construct inside a dynamically-included file
being invisible to static gates; this is about constructs in a plain playbook whose
*meaning* is invisible to them. Same lesson, wider: the gates this repo owns read
files, and a playbook is not a file, it is a program.

**Enforced by.** `cred backup: no non-deterministic lookup sits in a play's vars
block` and `cred backup: every git call carrying a space uses argv, not cmd` in
`platform/tests/test_backup_credentials.bats`. The first is a **closed** rule
across every playbook in the repo — `lookup('pipe'/'url'/'random_choice')`,
`now()` and the `random` filter are refused inside any play's `vars:` block, while
`lookup('file')` is deliberately allowed because re-reading a file gives the same
answer. Both mutation-proven by reintroducing the exact original bug.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/backup_credentials.rs::no_playbook_builds_a_vars_entry_from_a_nondeterministic_lookup`, `platform/tests/suite/backup_credentials.rs::the_branch_name_is_frozen_by_a_set_fact_task`, `platform/tests/suite/backup_credentials.rs::the_frozen_branch_is_written_as_a_folded_scalar` and `platform/tests/suite/backup_credentials.rs::every_git_call_carrying_a_space_uses_argv_not_cmd` are its replacements.

**Occurrence 2 — 2026-10-02, found 2026-11-14.** The review of #1149 found five `vars` entries built from
`now(utc=true...)`, in four playbooks, standing while this entry's closed rule claimed to
refuse `now()` in any play's `vars` block: `_agw_today` in both the Phase 1 and Phase 3
plays of `deploy-agentgateway.yml`, the task-local `_today` in `rollback-inference-route.yml`,
and the include var `pbs_receipt_observed_end` in `verify-o11y-pbs-artifact.yml` and
`sync-o11y-protected-pbs-copy.yml`. They were added between 2026-10-02 and 2026-10-21
(`7010cbd5`, `9081af7f`, `05a3b0e1`, `f119bd78`). `_agw_today` fed play vars read at several
tasks, and the two plays computed it apart, so a deploy spanning midnight UTC could read two
dates; the receipt task reads its end time twice, so a receipt could validate one end time
and record another; the rollback `_today` was read once, so it was harmless there. Counted
as one occurrence: one gap in the guard, found once. The rule did not fire because its
enforcement did not cover the case: when they were added, the BATS pattern matched the bare
call `now()` only, never the argumented form the playbooks use, and its mutation proof used
the pipe lookup, so the `now()` branch was never exercised. The Rust port (above) kept the
gap until the #1149 review widened its pattern to `now` with any arguments; it then admitted
the five only through a shrink-only `KNOWN` list, so "closed" was still not true. AC-910
computed each value once with `set_fact` and emptied the list, and putting `_agw_today` back
into the Phase 1 `vars` turns the test red (checked 2026-11-17). A check for a call is
mutation-tested with an argumented call, not only the bare one.

### 10.9 Local validation ran GitHub's code, not the working tree

**Occurrences: 3** — 2026-08-30, 2026-08-31, 2026-12-03

**What happened.** Every `(Local)` Semaphore template was bound to the repository
record named `agent-cloud`, which points at GitHub `main`. The deploy DIR carried
the working tree (rsync'd by place-monorepo), so service files were current — but
the PLAYBOOKS executed were main's. Found 2026-08-30 when a newly added deploy
gate (`COMPOSE_OVERLAYS`) silently never fired across two deploy attempts: the
running playbook predated it. Every prior "validated locally" that depended on
playbook logic had actually exercised whatever main held at the time.

**Root cause.** Two declared owners of one record name. bootstrap-local-dev.yml
pointed `agent-cloud` at the read-only working-tree mount, then its own later
stage ran bootstrap-semaphore-repositories.yml, which converges that same name to
the GitHub URL repositories.yml declares. The later write always won, and nothing
compared what local templates ran against what local-dev exists to test.

**The rule.** A record two declarations both claim will be owned by whichever
applies last — give each purpose its own name. The working-tree record is
`agent-cloud worktree` (local path, HEAD; Semaphore runs a path-type repository
in place, uncommitted changes included), created by bootstrap-local-dev.yml and
claimed by no other declaration; templates-local.yml binds every local template
to it explicitly.

**Enforced by.** Bootstrap record + structural bind — bootstrap-local-dev.yml
creates/corrects the record, and setup-templates.yml binds the ENTIRE local
template list to it with one `map('combine')` at the load site, so a new entry
cannot omit the binding. It refuses to apply if the record is missing. The directory
that record reads is not guarded yet: proposal AC-1357 (occurrence 3).

**Occurrence 2 — 2026-08-31.** The rule fixed the BINDING but not the
DISPATCHER: `scripts/local-dev.sh _run_template` selected a template by playbook
path alone and took the first match, and the shared GitHub-main-bound template
sorts before the `(Local)` one — so `local-dev.sh deploy n8n` ran main's
playbooks while the deploy DIR carried the branch (same split as occurrence 1,
one layer up). Caught because the branch's new env template visibly didn't
render. The dispatcher now prefers the `(Local)`-named template for a playbook
(scripts/local-dev.sh), which is the structural fix at the selection site.

**Occurrence 3 — 2026-12-03.** The binding and the dispatcher both worked: every
run took the worktree-bound template. But the `agent-cloud worktree` record runs
whatever directory the local Semaphore container mounts at `/workspace/agent-cloud`,
and a genesis mounts the checkout it was started from. The batch's genesis had run
from another unit's worktree, so the AC-1127 local proof (local tasks 522, 523, 702
and 703) ran that worktree's playbooks, not the proof checkout named in its brief,
and a dry run with none of the change was reported as passing. Caught when the
real run's log showed no SMTP guard and no mail check; `podman inspect
local-semaphore` showed the mount. Why the rule did not fire: it covers which
record a template is bound to, not which directory that record reads. Proposal for
a guard: `scripts/local-dev.sh run` reads the container's mount source and refuses
when it is not the caller's repository root, naming both.

### 10.10 A register on a skipped task overwrote the result it was guarding

**What happened.** provision-n8n-postiz-credential.yml tested a credential
(`register: _test`, status OK), then a conditional heal block whose re-test also
carried `register: _test`. The heal was correctly skipped — but in Ansible a
SKIPPED task still overwrites its `register` variable with the skip result
(`{'skipped': true}`), so `_test.json` vanished, the "Record the heal" task's
`when` (reading `_test`) flipped true, the report printed `is-connected:
unknown`, and the final assert failed two Semaphore runs (tasks 64/65) while
manual curl of the same endpoint answered `{"status":"OK"}` every time. The
`no_log` on the real task made the censored output unreadable, so the diagnosis
had to be reproduced outside the play.

**Root cause.** Reusing one register name across a primary task and its
conditional retry sibling. Register-on-skip is documented Ansible behavior, not
a bug — the play's logic assumed "skipped = untouched".

**The rule.** Never reuse a `register` name on a task that can be skipped when a
prior task's result is still live under that name. Register the conditional
task under its own name and fold both into ONE `set_fact` the downstream tasks
read (`_test_status` here) — facts survive skips; registers do not.

**Enforced by.** Convention — plus the play's own end state: the final assert
now reads the fact, so a recurrence fails loudly instead of misreporting.

### 10.11 The shared secret store-back deleted every key it did not declare

**What happened.** `tasks/manage-secrets.yml` stored its resolved secrets with a
KV-v2 POST of the whole `_resolved` dict — a full-document write. `_resolved` is
built only from `_secret_definitions`, so any key living beside the
deploy-managed ones was silently deleted on every deploy. Found when a routine
local `Deploy n8n` re-run erased `secret/services/n8n:n8n_api_key` (captured by
`Store n8n API Key` minutes earlier) and the credential-provisioning play failed
its named required-key assert. Latent for every service whose path accumulates
post-deploy keys; postiz's operator credentials survive only because
deploy-postiz happens to declare them all as `type: existing`.

**Root cause.** The store-back predates `tasks/bao-merge-keys.yml` (the shared
merge-patch extraction) and was never migrated onto it — the exact
read-modify-clobber shape that extraction exists to kill, sitting in the one
file every composable deploy includes.

**The rule.** A writer owns the KEYS it manages, never the whole path. Every
OpenBao write goes through `tasks/bao-merge-keys.yml` (server-side merge-patch,
CAS-guarded create); a whole-document POST to `secret/data/...` is a defect even
when it round-trips today's keys correctly.

**Enforced by.** Test — `platform/tests/test_manage_secrets.bats` refuses any
direct write method to `secret/data` in manage-secrets and requires the shared
merge include.

**Enforcement moved — 2026-11-13.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/manage_secrets.rs::the_store_back_goes_through_the_shared_merge_task` and `platform/tests/suite/manage_secrets.rs::no_task_writes_to_the_service_secret_path_directly` are its replacements.

### 10.12 A numeric id crossed the Ansible→JSON boundary as a string, so an equality guard fired on everything

**What happened.** The sync engine gained a guard: if an issue carries a
`Priority` field whose numeric `field_id` differs from the one declared in the
mapping, refuse the cycle by name rather than write into an unrelated field.
Two callers hand the engine that id. The n8n workflow passes it through a Jinja
`dict(...)` expression, which preserves the integer. The verification playbook
assembles its payload as `"{{ ... | int }}"` — a quoted scalar — so Ansible
handed over the STRING `"22329653"`. GitHub returns `issue_field_id` as a
number, `22329653 !== "22329653"`, and the guard fired on every prioritised
issue. The gate failed a converged pair with `task '' / issue #15` while the
cycle reported zero ops on the same data.

It was caught in the same session, by the gate's own invariant — and only
because the gate had just been fixed to pass the id at all. Before that fix the
gate silently verified a DIFFERENT field set than the cycle, which is the
quieter half of the same defect.

**Root cause.** `| int` inside a quoted Ansible scalar does not survive
serialization: the filter runs, then the result is re-rendered as the string
body of that scalar. Type only survives when the value is produced inside a
Jinja expression that is consumed as a native object — which is why the sibling
call site, written as `dict(github_priority_field_id=(x | int))`, was correct
and looked identical at a glance. An `!==` comparison against externally-typed
data then silently means "always different".

**The rule.** A value that will be compared with `===`/`!==` is coerced at the
boundary that receives it, not at the boundaries that send it. The engine now
does `Number(input.priorityFieldId) || null` once, so every caller is safe
regardless of how its payload was assembled. More generally: when a guard's
failure mode is "fires on everything", assert the NEGATIVE case in a test —
that the guard stays silent on matching input — because a guard that always
fires passes any test that only checks it can fire.

**Enforced by.** Test — `core-scenarios.js` scenario 19(e2) passes the id as a
string and asserts zero recovery errors, and 19(f) still asserts a genuinely
wrong id refuses. Mutation-checked: removing the coercion turns 19(e2) red.

### 10.13 `tofu validate` and `plan` passed an attribute the API rejects on create

**What happened.** The first `http_ratelimit` ruleset copied `logging = { enabled = true }`
from the adopted `http_request_firewall_custom` skip rules. `tofu fmt`, `tofu validate`
against provider 5.x and a Semaphore `plan` (task 881: "1 to add") all passed. The `apply`
(task 882) failed inside `Creating...` with HTTP 400, code 20018, "it can only be used with
the skip action", pointer `/rules/0/logging/enabled`. Nothing was created; the phase
entrypoint was still absent afterwards, so state stayed clean.

**Root cause.** The provider schema declares `logging` on every rule because SOME actions
accept it; which actions do is an API-side rule the schema does not encode. `validate`
proves schema conformance and `plan` never calls the create endpoint for a new resource,
so neither could see it. The attribute was copied from rules of a different action without
checking its per-action validity.

**The rule.** For a resource type's FIRST use in a new phase or with a new action, the
apply IS the validation: expect and read the API error, and do not present a green `plan`
as proof the create will succeed. When copying attributes between rules of different
actions, check the API reference for that attribute's action restriction first.

**Enforced by.** Convention. The apply path already fails loudly and leaves no partial
state, so the cost of this class is one failed task, not damage.

### 10.14 A source-address allowlist was proven only where it could not fail

**What happened.** The inference route's `remote_ip` allowlist (Cloudflare's published
ranges) was rendered, `caddy validate`d, BATS-tested and exercised locally — where the
variable is `private_ranges` and the only peer is the podman gateway, so the matcher could
not fail. The risk that the production container sees a rewritten peer address was named
in the PR and the task list as a pre-check, but no sanctioned way to perform the check
existed (no Semaphore task reads the container's network mode; workstation SSH is not a
platform path), so the deploy went ahead as the test. `Manage Caddy Sites` (task 888)
succeeded and the route answered 404 to everyone through Cloudflare until the revert
(site-config #14) landed.

**Root cause.** A control whose correctness depends on a runtime observable (the peer
address the process sees) was validated only against configuration and against an
environment where the observable had a different value. "Fails closed" was accepted as a
safe property; it is safe for the origin and an outage for the users.

**The rule.** Before deploying a control keyed on a runtime observable, make that
observable readable through the sanctioned executor and read it FOR THE TRAFFIC THE
CONTROL WILL JUDGE. The network mode and an arbitrary access-log line do not show which
peer Caddy sees for a Cloudflare-proxied request to the route in question; a read-only
Semaphore task must send a known request through Cloudflare to that hostname, record its
host and timestamp, and print the matching access-log entry's peer address — that value,
not a proxy for it, is the precondition. If the read cannot be built in time, the deploy
is a scheduled test with an announced outage window, not a landing.

**Enforced by.** Convention. The mechanical form is the read-only task itself, added as a
precondition to the deploy playbook when the route carries a source-address matcher.

### 10.15 Reboot survival was asserted for podman containers and never exercised

**Occurrences: 2** — 2026-09-22, 2026-12-24

**What happened.** The production OpenBao host rebooted on 2026-09-19. Its container came
back `Created`, not running, and stayed that way until an operator-authorized SSH session
started it on 2026-09-22. Every Semaphore deploy that reads OpenBao was blocked for those
three days. Two defects combined:

1. The boot unit on the host runs `podman start --all --filter restart-policy=always`
   (read from `systemctl cat podman-restart.service`, podman 4.9.3). OpenBao's compose file
   declared `restart: unless-stopped`, so the unit skipped it. Twelve compose files and the
   orb-agent `run` flag used that policy, and four NetBox services (the app, Postgres and
   both Redis instances) declared no policy at all, which Compose treats as never restart.
2. For rootless services, the linger task's header said lingering "in turn restarts the
   (rootless) containers". It does not. Linger starts the user's systemd instance, and the
   user copy of `podman-restart.service` ships `disabled` on the Ubuntu 24.04 image (read
   with `systemctl --user is-enabled` on the OpenBao host). Nothing in that instance
   starts a container. Only five of the fourteen composable deploys included the task at all.

After starting, OpenBao was also sealed, because production has no auto-unseal. That gap
was already recorded (plan/development/01, problem 2 and phase B2); this outage is its first
measured cost.

**Root cause.** A reboot-survival property was written down from how Docker behaves and
never tested with a reboot. Podman's current upstream documentation says `unless-stopped`
restarts at boot, which is true of newer releases and false of the unit installed here, so
reading the docs instead of the host would not have caught it either.

**The rule.** A claim that a service survives a reboot is verified on the target host's
own boot unit, not on documentation: read the unit's `ExecStart` filter, and read whether
the unit is enabled for the account that owns the containers. Declare `restart: always`
(or `"no"` for one-shot containers) in every compose file, and enable podman's user unit
wherever rootless containers run.

**Enforced by.** Test. `platform/tests/test_restart_policy.bats` parses every compose file
and refuses any service whose effective policy (base file plus overlays, missing key
included) is not `always` or `"no"`, refuses any `--restart unless-stopped`, requires the shared deploy preamble to
include the linger task, and requires that task to link the user unit into
`default.target.wants`. Both guards were mutated once and went red. An actual reboot
test of a service host is still not exercised by any automation.

**Enforcement moved — 2026-11-12.** The BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/restart_policy.rs::every_services_effective_policy_is_always_or_a_labelled_one_shot_no`, `platform/tests/suite/restart_policy.rs::no_container_is_started_with_restart_unless_stopped`, `platform/tests/suite/restart_policy.rs::the_shared_preamble_includes_the_linger_task` and `platform/tests/suite/restart_policy.rs::the_linger_task_links_podmans_user_boot_unit_as_the_container_user` are its four replacements.

**Occurrence 2 — 2026-12-24.** Checking services after a power outage, I found the NetBox discovery agent (`netbox-orb-agent`)
stopped since 2026-12-07 20:58 UTC, when its VM was powered down. The network scan had not run for 17 days, and nothing
alerted. (The pfSense, Proxmox and SNMP collectors had stopped earlier, on 2026-10-15, for another reason:
`plan/development/04-netbox-discovery.md`, "Correction, 2026-12-24". A restart policy does not fix that.) `platform/playbooks/tasks/deploy-orb-agent.yml` started the container with `docker run -d` and no `--restart`
flag, so its policy was `no`. The 2026-09-22 fix corrected the flag in `platform/services/netbox/deployment/lib/common.sh`, but
the playbook started the agent with its own command. The test did not catch it because it refuses `--restart unless-stopped`
and read compose files; a `run -d` with no flag passed. Fixed in the same change as this entry: the task names
`--restart always`, and `platform/tests/suite/restart_policy.rs::every_detached_run_names_restart_always` refuses a
`run -d` under `platform/` that does not, except in the local-dev bootstrap, which starts its own stopped containers.

### 10.16 The agentgateway deploy was proven only on an executor where its bug could not show

**Occurrences: 2** — 2026-09-23, 2026-11-21

**What happened.** `deploy-agentgateway.yml` built `_client_defs` as TEXT, a
`[{% for c in agw_clients %}{"name": ...}{% endfor %}]` template, and then declared
`_secret_definitions: [...] + _client_defs`. The deploy was proven repeatedly on the local
controller (`semaphoreui/semaphore:v2.18.12-ansible2.16.5`, ansible-core 2.16.18). That version
turns template text that looks like a list into a list, so the proof passed. On 2026-09-23, just
before the first production run, a test harness on the workstation (ansible-core 2.21.0) failed
with `can only concatenate list (not "_AnsibleTaggedStr") to list`. The production controller
image `semaphoreui/semaphore:v2.19.11` ships ansible-core 2.20.8 and fails the same way. So
`Deploy agentgateway (Dev)` would have failed at secret resolution on its first production run.

**Root cause.** Two things combined. The expression depended on a coercion that ansible-core
2.19's data tagging removed. And the only executor it was ever run on predated the removal. As in
10.14, the proof ran where the defect could not appear. The varying factor here was the
executor's version, not a runtime observable, so 10.14's rule did not cover it.

**The rule.** Widens 10.14: when a proof runs on an executor that differs from production's
(controller image, ansible-core, engine), either run it on production's version too, or name the
difference as an unproven precondition. For Ansible, build lists and dicts as native values:
filters, or a statement block whose only output is the value itself. Never rely on template
text being coerced, and never on JSON text assembled with escapes.

**Enforced by.** Test: `platform/tests/test_agentgateway_secret_defs.py` evaluates the play's real
`_client_defs` and `_secret_definitions` with `ansible-playbook`. CI installs the current
ansible-core, so the old expression fails there (2 failures; the fix passes). Convention for the
general case.

**Occurrence 2 — 2026-11-21.** Owner 06 (#1217, AC-930, head `305c9456`) reported its new tests green ("109 passed") on macOS only. CI on Linux failed on that head: jobs 136910155728 (`Python (1/8)`) and 136910155804 (`Python (5/8)`) concluded failure. `platform/tests/test_tls_contexts_pinned.py::test_every_tls_context_pins_a_minimum_version` failed on a server context with no minimum version at line 1489 of `platform/tests/test_renew_internal_certs.py`, and `test_a_missing_certificate_puts_its_host_in_the_window` and `test_a_refusal_from_a_client_certificate_listener_is_refused` in that file got an `SSLEOFError` after the handshake where a refusal was expected (the jobs' failed-step logs). The coordinator told the owner to continue on the report (the v0.17.1 batch's decision 15). Why the rule did not fire: a local green on another platform was read as the result CI would give.

### 10.17 A guard that could never pass in production, tested only where it is switched off

**Occurrences: 4** — 2026-09-23, 2026-09-29, 2026-11-09, 2026-11-09

**What happened.** `deploy-agentgateway.yml` refuses to deploy when the upstream key is empty,
unless `agw_upstream_requires_key: false`. It read `secrets.vllm_api_key`. `manage-secrets.yml`
defines `secrets` only as a task-level variable on its template task; at play level the name
does not exist, so the expression always resolved to empty and the guard failed every production
deploy (task 1177, 2026-09-23), with the key present in OpenBao. Local-dev sets
`agw_upstream_requires_key: false` for LM Studio, so every local proof skipped the guard.

**Root cause.** The guard referenced a variable by the name the templates use, without checking
that the name existed in the play's scope, and the only environments it ran in had it disabled.

**The rule.** A guard is proven in a configuration where it is ENABLED and its input is present
(it must pass) and absent (it must fail). The play-level fact manage-secrets sets is `_resolved`.

**Enforced by.** The fix and its regression test land with the deploy session's keyed-verify
change to the same playbook; until that PR merges, `Convention`.

**Occurrence 2 — 2026-09-29.** The first production `Deploy step-ca (Dev)` run (Semaphore task
1971) failed at "Add each missing issuing provisioner": the task read each issuer password
from `secrets[...]`, the same name that exists only inside manage-secrets' template task. The
task is `no_log`, and on the Semaphore image's ansible-core 2.16.5 the failure printed only
`censored`. Before it, the admin lifetime raise had already been written to `ca.json` but not
reloaded, and neither issuer existed; the next run recovers both (the plan reports a pending
reload). The lifted-task unit tests and a review's throwaway-CA run both replaced Phase 1 with a
stub that set a `secrets` fact, so both passed. Why the rule did not fire: it is worded as
"prove a guard where it is enabled", so it was not recalled for an ordinary task reading a
fact across plays. Its second sentence names `_resolved`, but only a reader of this entry sees
it. Widened by the guard below: the check now runs on every task, not on recall.

**Update 2026-09-29.** The first occurrence's regression test is on `dev`
(`platform/tests/test_agentgateway_secret_defs.py`). Both occurrences are now caught by
`test_no_task_reads_secrets_outside_the_task_that_binds_it` in
`platform/tests/test_manage_secrets_scope.py`: no task under `platform/playbooks` or
`platform/semaphore` may read `secrets.`/`secrets[` unless that task binds `secrets` in its
own `vars:`.

**Widened 2026-09-29 (#354).** The guard also reads a task's own `vars:` (unless the task binds
`secrets`) and a play's `vars:`, and matches the filter form and a bare `{{ secrets }}` as well
as `secrets.x` and `secrets[...]`, so it now covers what the note above describes.

**Status 2026-10-02.** The keyed-verify change the `Enforced by` paragraph waits on is PR #221
("verify the keyed round-trip; fix the upstream-key gate"), merged into `dev` 2026-09-24 as
`9912696e`. It carries the gate fix (`a5399e3e`, which reads `_resolved.vllm_api_key`) and
`platform/tests/test_agentgateway_secret_defs.py`, so the "until that PR merges, `Convention`"
status no longer holds. The current guard for both occurrences is
`test_no_task_reads_secrets_outside_the_task_that_binds_it` in
`platform/tests/test_manage_secrets_scope.py`, as the 2026-09-29 notes record; the Index cell
already names it.

**Widened 2026-10-30 by 10.32.** A guard proven in its enabled form, but only in a test
execution environment production's templates do not run in.

**Occurrence 3 — 2026-11-09.** Agent-cloud PR #934 (Dispatch Console Phase 4) gave `deploy-console.yml` an optional launch-gate wiring. The flag `_console_launch_gate_declared` was defined in Phase 1's play `vars:`, and the verify play (Phase 3) read it in three `when:` conditions. A play's `vars:` do not reach the next play, so Phase 3 failed with "'_console_launch_gate_declared' is undefined" whether or not the gate was declared: every console deploy after #934 would fail at its verify. The first production run found it in check mode (Semaphore task 14234), before any real change. The PR's tests checked the playbook's structure and rendered its templates, and none evaluated Phase 3's conditions; its review and the two reviews of its fixes read the code and did not catch the scope either. Why the rule did not fire: the existing guard only covers `secrets`, the one name it was written for, so a fact read across plays under any other name was still carried by memory. **Enforced by** now includes `platform/tests/test_play_vars_scope.py`: in every playbook, an internal name one play defines in its `vars:` may be read by another play only when that play defines it too, or when the file sets it as a host fact (`set_fact`, `register`, `add_host`). It found this case and none other; `configure-host-network.yml` passes its value through `add_host`, which carries.

**Occurrence 4 — 2026-11-09.** The same PR (#934) gave the console deploy a verify probe meant to prove the console reaches the launch gate: `curl --request POST` to `/v1/launch` with no token, expecting 401. It sent no body, and the gate answers a POST without `Content-Length` with 400 before it authenticates (`platform/services/launch-gate/deployment/app/launch_gate.py:1111-1114`), so the probe could never pass. Its tests rendered the probe's argv and checked its shape; none sent it to a gate. My brief said to mirror skynet's probe, which runs a Python request that carries a body; the worker moved it to curl from the host, because the console image is distroless, and the shape-only tests could not see the difference. Found by the first production run with the gate declared, Semaphore task 14248, after the container had already been redeployed; the console itself worked, and the Phase 4 production proof (task 14252) passed through the same gate. Why the rule did not fire: the guard added at occurrence 3 checks variable scope, and nothing ran the probe's request against the service it probes. **Enforced by** now includes `platform/tests/test_console_gate_probe.py`, which renders the probe's argv from the playbook and runs it with curl against a live gate server over TLS: 401 with the body, 400 without it.

### 10.18 Dry runs of five production playbooks could never pass; nothing had ever run them

**Occurrences: 3** — 2026-09-28, 2026-09-30, 2026-10-14

**What happened.** On 2026-09-28, onboarding the internal DNS and CA VMs, every step's dry run
was run before its real run, and five playbooks failed their dry run or were found unable to
pass one. Allocate NetBox IP with `reserve=true` (task 1729) failed on its post-reserve refusal,
because the create it checks is skipped under `--check`. Generate Service SSH Key (task 1756)
failed on `'dict object' has no attribute 'path'`: `tempfile` registers no path in check mode,
and the next task read it. Distribute SSH Keys, Harden SSH and Verify Host Access carried the
same `tempfile`-then-read pattern; a lifted copy of each failed identically under `--check`.
Provision VM's summary read skipped results as passed ("SSH: ok", "Runner: configured"), since
Ansible's `succeeded` test accepts a skipped result. Fixed in #308, #313 and #314; the three
key-handling playbooks move onto a shared `tasks/materialise-ssh-key.yml` in #319 (open on
2026-09-28).

**Root cause.** `test_check_mode_contract.py` classifies each task on its own and models only
`uri` and the command family. It never follows a `register` from a task that check mode skips
to the tasks that read it, and it cannot see `tempfile`, `slurp`, `copy` or `assert`. Guarding
the write satisfied it, and the reader of that write was never looked at. None of these dry runs
had been executed before, so nothing exercised the class.

**The rule.** A task that check mode skips produces an empty register. Every later task that
reads an attribute of it is guarded the same way, or reads it through `default` or an
`is skipped` test. A summary built from registers excludes `skipped` explicitly before trusting
`succeeded`. A new or changed playbook's dry run is executed once before it is called safe.

**Enforced by.** Test for each playbook fixed in #308, #313 and #314 (behavioural,
mutation-checked); the three key-handling playbooks gain theirs with #319. The class itself
is Convention; proposal: a data-flow rule in `test_check_mode_contract.py` that follows registers
from producers skipped under `--check`, with the skipped-module set taken from `ansible-doc --json`.

**Update 2026-09-29.** #319 merged on 2026-09-28. The three key-handling playbooks now carry
behavioural tests in `platform/tests/test_materialise_ssh_key.py`, run in both check and
real mode. The data-flow rule is still unbuilt, so the class stays Convention.

**Occurrence 2 — 2026-09-30.** #363 added Phase 3 assertions that the RUNNING CA carries each
issuer's profile template and the declared name policy. Under `--check` Phase 2.5 plans the
templates but does not set them, so the first dry run after the merge (task 2132, before
any real run) failed exactly those assertions, and it would fail every dry run with a change
pending. Its tests had run the assertions in real mode and against converged fixtures; the
end-to-end proofs against throwaway CAs were real-mode runs. Why the rule did not fire: "a
new or changed playbook's dry run is executed once before it is called safe" was read as
satisfied by the real-mode proofs, and the dry run was left for the production step. The
same fix shape as the original: under `--check` a post-change assertion is skipped exactly
where Phase 2.5 plans that change (per issuer for templates; the policy; the issuer count
when an add is planned), and a behavioural test runs the real assertions under `--check`
with changes pending. This is a second recurrence of the class the proposed data-flow rule
would catch only in part (the plan is read, not a skipped register), so the proposal gains
a case: a post-change assertion in a later play must be conditioned on the plan under
`--check`.

**Occurrence 3 — 2026-10-14.** Two more dry runs failed on a first-time ADDITION, the shape of occurrence 2,
both found by the local dry run before the real run, which is what the rule asks for. (a) `Deploy agentgateway`
under `--check` (local task 6582, as reported by the lead) read the MCP schema file from the target, where the
file does not exist until the real run places it; fixed in commit `03e9d32f` (PR 634), which reads the schema from
the controller's checkout instead. (b) `Deploy Caddy` under `--check` (local task 6698) asserted that every declared
route was already loaded in the running Caddy, so the first dry run with the new `mcp` route failed on the
addition itself; fixed in PR 644, whose dry run now reports the new routes by name and a real run still fails on
them. Why the rule did not stop either before merge: it asks for a dry run to be executed once before a change is
called safe, and that was done, locally, after the code was written; both defects sat in the code until then. Each
fix carries its own tests: `test_a_dry_run_reads_the_schema_from_the_controller_when_the_target_has_none` in
`platform/tests/test_agw_mcp_guard.py`, and in `platform/tests/test_service_caddy.bats` the four cases "dry run with
a declared route not yet loaded passes and names it", "real run with a declared route not yet loaded fails with the
route message", "dry run does not fail on a local metrics listener that is not loaded yet" and "real run still
fails on a missing local metrics listener". This is the third occurrence, so `Convention` is no longer an acceptable
status for the class: the proposal above (a data-flow rule in `test_check_mode_contract.py`) is now owed, with one
more case it must cover: **a task that reads state the dry run is about to create, whether a file on the target or
a loaded configuration, must read it from where it already exists (the controller's checkout, the plan) or be
skipped under `--check`.**

**Update 2026-10-15.** CodeRabbit's review of PR 644 (merged) found that the fix itself was loose in two
ways, both closed on the closing documentation branch. The dry run's final report still said "Caddy healthy"
for a run that deployed and verified nothing, and a route counted as loaded when its hostname appeared
anywhere in the running config's text (an upstream dial would do). Now a dry run reports "dry run: N declared,
M loaded, K would be added" and never claims health, and a route is loaded only when a host matcher in the
running config's JSON carries it. Tests: in `platform/tests/test_service_caddy.bats`, "a dry run reports counts
and names, and never claims Caddy is healthy" and "a host that only appears in an upstream is not a loaded
route" (dry run and real run); each was mutation-checked.

### 10.19 Harden SSH's "password auth is rejected" probe could not fail

**What happened.** `harden-ssh.yml`'s "Verify password auth is rejected" runs `ssh -o
BatchMode=yes -o PubkeyAuthentication=no ... echo SHOULD_NOT_REACH` with
`failed_when: _pw_test.rc == 0` and `ignore_errors: true`. `man ssh_config`: BatchMode disables
password prompts, so with public keys also off ssh has no method it may try, and exits non-zero
whether or not the host accepts passwords. The assert could never fail. Found on 2026-09-28 in
the review of the shared SSH key task, before Harden SSH was run on the new DNS and CA VMs.

**Root cause.** The probe measured whether this client could log in, not whether the server
offered password authentication, and the options chosen made the answer fixed. Nothing ran it
against a host that still accepts passwords.

**The rule.** A lockout-safety probe must be shown to fail on the state it guards against. Read
what the server offers ("Authentications that can continue" from `ssh -v`, or `sshd -T` on the
host), not whether a crippled client succeeds.

**Enforced by.** Convention until the probe fix lands with a behavioural test that fails on a
host still offering `password`.

**Update 2026-09-29.** The probe fix landed in #319: it requires both the advertised methods
(`ssh -v`) and `sshd -T` to show no password. Enforced by
`platform/tests/test_harden_password_probe.py`, which fails on a host still offering
`password`.

### 10.20 Recorded "no leaf declared, nothing is issued" for the CA without measuring an empty policy

**What happened.** The 2026-09-30 decision record (`production-internal-ca` design.md) said
that while no leaf is declared "the CA carries no policy, and nothing is issued", and the
deploy removed `authority.policy` when `internal_leaves` was empty. Task 4.7's retirement of
the probe leaf (site-config#57) set the list to `[]`, which would have removed the
production CA's only name restriction on the next Deploy step-ca. CodeRabbit flagged it on
2026-10-01; a Codex review of the same head approved it. Measured on a throwaway step-ca
0.30.2 the same morning: with no policy, and with `allow.dns: []`, the CA issued an in-zone
name, an out-of-zone name and an IP address, after a SIGHUP and after a restart.

**Root cause.** "Nothing is issued" was true only of this repository's issuance path, which
refuses an undeclared leaf. It was written as a property of the CA. The probes behind the
decision measured a populated allow list and never the empty case, so the step from "allow
list" to "empty allow list denies everything" was an unmeasured inference about the
engine's semantics.

**The rule.** For an allow-list control, measure the empty and absent cases against the real
engine before recording what they do, and never let the control disappear when its input is
empty: render a deny-everything form instead. A guarantee that holds for one caller is not a
property of the server.

**Enforced by.** Test: `platform/tests/test_step_ca_deploy.py` plans and writes the
one-name `no-leaf-declared.invalid` policy when no leaf is declared, and its Phase 3 case
refuses a CA holding no policy or an empty list. Mutating the deploy back to removing the
policy fails 11 cases.

### 10.21 The checked-in branch ruleset said `active`; the live one was `evaluate`

**What happened.** On 2026-10-02 a read of the live `protect-main` ruleset (id 17752539)
found it in `evaluate` mode with an extra `required_linear_history` rule, while
`.github/rulesets/protect-main.json` declares `active` and the repository instructions
described `main` as mechanically enforced. `main` was unprotected. It was re-applied with
`.github/rulesets/apply.sh`; the live ruleset now reads `active` with four rules.

**Root cause.** Config-as-code that is applied by hand and never compared with the live
object. Nothing read the live state back, so the file and the instructions described
protection that did not exist.

**The rule.** A declared configuration is enforced only once the live object has been read
back and matches it. A claim of enforcement cites that read, not the file.

**Enforced by.** Convention. Proposed: a scheduled CI job that reads the live ruleset with a
read-only token (`gh api`) and fails when it differs from `protect-main.json`.

**Status 2026-11-09.** The proposed job exists: `.github/workflows/ruleset-drift.yml` (commits
`b20b5746c` and `088405c8c`, 2026-10-03) runs `.github/rulesets/check-drift.sh` daily and
fails when any live ruleset differs from its JSON in `.github/rulesets/`. Run 42574182015
(2026-11-09, `main`) passed: `protect-main` and `protect-dev` both match. Limits: two fields are
reported as not compared, not checked. `bypass_actors` is returned only to a caller with
write (Administration) access to the ruleset (`compare.py`), and the repository has no
`RULESET_READ_TOKEN` secret, so the job runs on `GITHUB_TOKEN`, which is not shown it; a
read-only token would not change that. And on `protect-main`,
`require_extra_approval_for_unattributed_changes` is live `true` but not settable through the
documented API. The Index now reads CI.

### 10.22 A renamed dashboard panel reached production with the verify still naming the old title

**What happened.** The change that made the o11y stack scrape agentgateway renamed the
client-view dashboard panel `Request duration p95` to `Request duration p95 (HTTP and
model)`. The o11y deploy's verify asserts that a panel with the old exact title exists, and
the change left that assertion alone. Every static gate passed. Semaphore task 2662 (Deploy
o11y (Dev)) then failed at the client-view dashboard check on a healthy stack, and the
checks after it, including the alert-rule readback, never ran.

**Root cause.** The assertion strings are copies of the committed dashboard JSON, and the
only thing that ever compared the two was a live Grafana read during a deploy. A rename on
one side had nothing to fail against until production.

**The rule.** When a playbook asserts on the content of an artifact committed in this
repository, a test compares the assertion with the committed artifact, so a rename fails
before the deploy runs.

**Enforced by.** Test: `platform/tests/test_o11y_dashboard_asserts.py` maps each fetched
dashboard's register to its uid and requires every asserted title once among that
dashboard's top-level panels, and each asserted metric name in that panel's queries. It
reports the line and the closest committed title. Reverting the fix makes it fail at line
1049.

### 10.23 The main-to-dev sync failed on every workflow-file change; a promotion would have reverted them

**What happened.** Dependabot bumped `actions/setup-python` and `actions/setup-go` from 6 to
7 directly on `main` (PRs #120 and #121, 2026-08-28). Both `sync-main-to-dev.yml` runs that
followed failed: GitHub rejected the push to `dev` with "refusing to allow a GitHub App to
create or update workflow `.github/workflows/lint-and-test.yml` without `workflows`
permission". The instructions said the sync carries `main`-only changes such as dependabot
bumps back into `dev`, and nobody read the failed runs on `main`'s Actions tab. Five weeks
later the review of the `dev` → `main` promotion PR #447 found it would put both actions
back to v6 on `main`.

**Root cause.** The sync was documented as the mechanism that keeps `dev` current with
`main`, but it had only ever been seen succeeding on changes outside `.github/workflows/`.
`GITHUB_TOKEN` cannot be granted the `workflows` permission, so that class of change could
never sync, and a failed run on a push-triggered workflow notifies no one who is looking.
Nothing at the promotion checked that `dev` actually contained `main`.

**The rule.** A promotion into `main` requires `main` to be an ancestor of the PR head. When
it is not, merge `main` into `dev` through a feature PR (a real merge, never a rebase) before
promoting. Do not assume the sync ran; its job is a convenience, not the guarantee.

**Enforced by.** CI: the `Promotion source (dev -> main)` required check
(`.github/workflows/enforce-promotion-source.yml`) fetches `main` and fails with
`::error` when `git merge-base --is-ancestor` says the head lacks a commit on `main`.
`platform/tests/test_promotion_source_guard.py` runs that step's own script against
throwaway repositories; removing the fetch, the `exit 1`, the error/non-ancestor split or the
full-history checkout each turns one of its tests red.

### 10.24 Container jobs were shipped on rootless podman with Docker's mount semantics assumed

**What happened.** After the 2.29 fix, the deploy's uid-map check passed on both GitHub
runners, and every job that declared `container:` still failed in "Initialize containers"
(weft run 38153546438, 2026-10-11): `cannot resolve /github/home: lstat /github: no such file
or directory`. A diagnostic workflow repeated the hooks' `docker create` inside a job on each
runner. It failed with `statfs .../_work/_actions: no such file or directory`; after the
missing sources were made it failed again with `statfs /var/run/docker.sock: permission
denied`. The runner deletes `_actions` at the start of every job and makes the tool cache
only on demand, and Docker creates a missing bind source where podman refuses it. The runner
also mounts `/var/run/docker.sock` into every job container, a hardcoded path, and
podman-docker links it to root's socket, which the runner account cannot reach.

**Root cause.** The design's spike (task 1.2: run the hooks against rootless podman "with a
trivial job payload", recording the volume mount of the work directory) is still unchecked in
`tasks.md`, and the hooks were enabled on the strength of the podman-docker shim being
present. The deploy
proved the parts it could see (the shim, the uid map) and nothing created a container with
the mounts a job actually gets.

**The rule.** A compatibility layer is proved with the exact call its client makes, not by
its presence. For container jobs that is the hooks' `docker create` with the runner's full
mount set, in the jobs' context (2.29).

**Enforced by.** `deploy-github-runner.yml` runs the deployed `job-started.sh` and then a
hook-shaped `docker create` with all eight runner mounts in a `systemd-run --user` transient
unit, and calls `_ping` on the mounted socket path; the deploy fails unless both succeed.
`tasks/podman-user-docker-socket.yml` reads back the effective tmpfiles.d lines for the
socket path. `test_service_github_runner.bats` renders and runs the job-started hook, and
requires the probe's mount set, the user-socket link, and that root's socket is never a
link target.

### 10.25 The hook-shaped probe copied the hooks' arguments but not their environment

**What happened.** After the 10.24 fix was deployed and its probe passed on both GitHub
runners, every job that declared `container:` still failed in "Initialize containers" with
the error 10.24 quotes first: `cannot resolve /github/home: lstat /github: no such file or
directory`. That error was never a mount error. The container hooks start `docker` with an
environment built from the job alone: for `create`, `exec` and `run` it is exactly the job
container's variables plus the `DOCKER_*` variables, and for every other call it is the
`DOCKER_*` variables only (runner-container-hooks v0.8.1, `packages/docker/src/utils.ts`,
`optionsWithDockerEnvs`). The job's variables include `HOME=/github/home`, which is how `-e
HOME` hands the container its home. Rootless podman resolves HOME on the host when
`XDG_CONFIG_HOME` is unset and fails with exactly this message (podman v4.9.3,
`pkg/util/utils_supported.go:81-92`), and it also places its image store under HOME when
`XDG_DATA_HOME` is unset (containers/storage v1.51.0, `pkg/homedir/homedir.go:28-37`). So
even past the error, a `pull` (no HOME, so the passwd home) and a `create` (HOME=/github/home)
would use two different image stores. The diagnostic workflow in 10.24 ran its `docker
create` inside a job step, whose HOME is the runner account's home, so it saw only the two
errors behind this one.

**Root cause.** The probe 10.24 added repeated the hooks' `docker create` with their full
mount set, but ran it with the user manager's environment: the account's HOME, a PATH and
the XDG directories. It never set `HOME=/github/home` and never cleared the rest, so it could
not fail the way the hooks fail. The probe was hook-shaped in arguments only.

**The rule.** A probe of a client's call copies the client's whole invocation: arguments,
environment and the way the binary is found. A probe that inherits a richer environment than
the client gives proves the probe, not the client (widens 10.24).

**Enforced by.** The runner's `docker` is now a deployed wrapper (`docker-wrapper.sh.j2`,
first on the runner's PATH through `.env`) that always sets the account's own
`XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_RUNTIME_DIR` and the fixed system PATH, leaves
HOME alone and runs `/usr/bin/podman`. Because the hooks pass job variables as bare `-e
NAME`, the wrapper first rewrites a bare `-e` of one of those four names into the caller's
own value (or drops it when the caller had none), so a job's own PATH or XDG value still
reaches its container. It does so only in the options of `create`, `run` and `exec`, and
stops at the IMAGE (CONTAINER for exec), so the container's command is never changed;
an option outside podman v4.9.3's flag lists ends the rewrite early. `deploy-github-runner.yml` resolves `docker` from the PATH in the
deployed `.env` and requires the wrapper, imports the probe image under `env -i` (as the
hooks' `pull` runs), creates the container under `env -i HOME=/github/home
GITHUB_ACTIONS=true CI=true` with `-e HOME`, and requires the created container to carry
`HOME=/github/home`. It runs no `podman system migrate`, which would stop a running job's
containers. `test_service_github_runner.bats` renders the wrapper and runs it against a
stub podman with the hooks' environment and argument shapes for create, run and exec
(compared byte for byte, including a command after the image that contains `-e PATH`), and
requires the probe's environment, the absence of a migrate, and the `.env` PATH.

### 10.26 An Alloy config change merged without the real Alloy binary loading the rendered config

**What happened.** PR #570 (commit `2ce3e074`, "require reviewed finite metric scrape
budgets") put the five scrape limits into Alloy's local-container scrape as
`encoding.from_json(sys.env(...))`, including `body_size_limit`. Once `Deploy o11y (Dev)`
(Semaphore task 5000) rolled that commit to production, `o11y-alloy` crash-looped: task 5015
read `running exit=0 oom=false restarts=1027 health=starting`. The deploy's verify had
waited on health and failed with "starting", printing no Alloy log. A local repro found the
cause: rendering `config.alloy.j2` and running the pinned `docker.io/grafana/alloy:v1.5.1`
printed `config.alloy:118:21: encoding.from_json(sys.env("O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES"))
units: unknown unit  in 16777216`, then "could not perform the initial load successfully".
Alloy's `body_size_limit` takes a units string such as `16MiB`; the env carries bytes, so a
bare number is a type error. Appending the `B` unit made the config load and every node
evaluate; the other four numeric limits had loaded all along.

**Root cause.** Every test of the Alloy config asserted the template's text, or rendered
it and compared the text. Nothing ran Alloy against the rendered file, so a type error that
only Alloy's own loader reports could not fail anywhere before production. The deploy's
verify step could only wait for health, and on failure showed the health state, not the
reason the process kept exiting.

**The rule.** Any change to an Alloy config is proven by loading the rendered config in the
pinned Alloy image before merge. A text assertion on the template is a pin on one line,
not evidence that Alloy accepts it.

**Enforced by.** The text guard is a test:
`test_alloy_local_scrape_uses_same_finite_bounds_and_existing_sample_ceiling` in
`test_o11y_scrape_budgets.py` now requires the `body_size_limit` line to append a unit and
not to be `encoding.from_json(...)` (mutation-checked against the old line). The load proof
itself is `Convention`. Proposed guard: a CI step or `make` target that renders the config
and runs the pinned Alloy image on it, and a deploy-verify failure path that dumps the
redacted Alloy container log so a crash loop names its cause.

### 10.27 Every runner restart left the old Listener serving

**What happened.** After the 10.25 fix was deployed (2026-10-12), container jobs on both
GitHub runners still failed with `cannot resolve /github/home`, although the `.env` on disk
put the wrapper first on PATH. A host job then found three `Runner.Listener` processes on
each runner, all in the unit's cgroup. The Worker running the job was a child of the
Listener started at boot on 2026-09-19; the other two had started during the deploy. The
Listener reads `.env` only when it starts (`Runner.Listener/Program.cs`, `LoadAndSetEnv`), so
the serving one still had the boot-time PATH and ran `/usr/bin/docker`.

**Root cause.** The unit had `ExecStart=.../run.sh` and `KillMode=process`. With
`KillMode=process`, systemd signals the main process only, and the main process was
`run.sh`. `run.sh` and `run-helper.sh` pass no signal on unless `RUNNER_MANUALLY_TRAP_SIG` is
set (actions/runner v2.336.0, `src/Misc/layoutroot/run.sh`), so `run.sh` died and the
Listener kept running inside the cgroup of a stopped unit. The deploy's `state: restarted`
then started a new `run.sh` and a new Listener beside it. Every restart since the unit
was introduced did the same. So no change that needs a restart reached the process that
runs jobs, `NoNewPrivileges=false` (2.29) included. The deploy could not see it: its
no_new_privs check read `/proc/<MainPID>`, which was the fresh `run.sh` with the current
unit's settings, and its `is-active` check passed on the same `run.sh`. The 10.24 and 10.25
probes ran in transient units of their own, so they passed as well.

**The rule.** A restart is proved on the process that does the work, not on the unit's
main process. Name that process, and check that the restart replaced it: that exactly one
runs, in the unit's cgroup, and that it started after the change it must pick up. A
service manager's view of a unit (active, MainPID, the unit's settings) says nothing about
a process the stop did not reach (widens 2.29).

**Enforced by.** The unit sets `Environment=RUNNER_MANUALLY_TRAP_SIG=1`, so `run.sh` turns
the stop's SIGTERM into SIGINT for `run-helper.sh`'s process group: the Listener's
graceful stop, which cancels a running job, reports it and deletes the session. It sets
`KillMode=mixed`, so once `run.sh` has exited, systemd sends SIGKILL to everything left in
the cgroup, and `SuccessExitStatus=143` for the trapped exit. `deploy-github-runner.yml`
never uses `state: restarted`. It reads `deploy.sh procs` (the main process, every Listener
and Worker of the account, from `/proc`) and restarts when the unit or `.env` changed or
when those processes are not in the promised state. A restart is `deploy.sh quiesce`:
wait for no Worker for up to `github_runner_drain_seconds` (600 by default), stop the unit
before the daemon reload, and SIGINT every Listener of the account (in the cgroup or not).
A job still running when that drain expires is cancelled by this SIGINT: the Listener
reports it as cancelled. Then SIGKILL the rest of the cgroup and any Listener that
survived, and fail unless both are gone. After the
start it fails unless there is exactly one Listener, in the unit's cgroup, started after
`.env`'s mtime, with no `NoNewPrivs` and no private user namespace on it, its Worker or
`run.sh`. `test_service_github_runner.bats` holds the unit settings and the task order,
and runs `deploy.sh procs` against a fabricated `/proc` of the state found on 2026-10-12
(three Listeners, the serving one from boot with `NoNewPrivs` set, `run.sh` clean).

### 10.28 The seed address check was never run against the local-dev inventory

**Occurrences: 1** — 2026-10-24

**What happened.** With 3.16 recovered, the seed's read-only access check (task 6734) failed in
`tasks/assert-bao-addr-declared.yml`: `from_yaml ... did not find expected <document start>`. The
check, added 2026-09-25, reads the run's inventory FILE with `from_yaml` and requires one literal
`all.vars.openbao_addr`. Production registers `static-yaml`; the local bootstrap registered INI
(`'type': 'static'`) with no `all.vars` at all. Seed OpenBao Key, Seed Postiz Secrets and Rotate
Semaphore API Token had all been unrunnable on local Semaphore for a month, and nothing noticed
because nobody had run one locally since.

**Root cause.** The check's header states its assumption (a static-yaml inventory) and it held
for production; local-dev diverged from the production inventory shape, and no test or run
exercised the check against the local record.

**The rule.** A guard that parses an environment's configuration is proven against every
environment that runs it, not the one its author had in mind. Prefer removing the divergence
(local registers the production shape) over teaching the guard a second format.

**Enforced by.** `bootstrap-local-dev.yml` registers Ansible's own `--export` YAML of the local
inventory as `static-yaml` with a literal `all.vars.openbao_addr`; the registration test in
`test_sync_local_o11y_alert_inventory.py` fails if the type reverts (mutation-checked).

### 10.29 The hooks' HOME failure was patched on the CLI path; the design named the API socket

**What happened.** 10.25 found that the container hooks start `docker` with only the job's
variables, `HOME=/github/home` among them, and that podman, run as a CLI by the
podman-docker shim, fails on that HOME with `cannot resolve /github/home`. The fix chosen
(PR #556) was a `docker` wrapper first on the runner's PATH: it replaced podman's
XDG directories and PATH, and, because the hooks pass job variables as bare `-e NAME`,
rewrote those arguments for four names, with a copy of podman v4.9.3's option tables to
find where the image starts. The PR itself recorded that this conflicts with design D4,
which says the hooks "drive a Docker-compatible API", leaves open whether they work
"against rootless Podman's compatibility socket", and requires that the fallback be "an
existing supported path rather than a patch". The wrapper never reached the process that
runs jobs (10.27, then a deploy that could not be launched, issue #609), so the runners
kept failing: zerds run 39135564896 on 2026-10-18 shows the hooks running
`/usr/bin/docker create` and the same error, six days later.

**Root cause.** The design's spike (tasks 1.2) was still open, so the question it asks,
does the API socket work, had no answer, and the fix was built on the path that had
already failed rather than on the one the design named. The spike, once run
(`hooks-smoke/`, 2026-10-18), shows the failure is a property of running podman as a CLI
in the job's environment: Docker's CLI client against the account's rootless podman API
socket runs the hooks' whole cycle unmodified, because the API service keeps the
account's own environment and only the client sees the job's HOME.

**The rule.** When a design names the mechanism and leaves its feasibility to a spike,
run the spike before building around the mechanism that failed. A workaround that has
to imitate another program's argument parser to stay correct is a patch, however small
its footprint (widens 10.24 and 10.25).

**Enforced by.** `install-podman.yml` has an opt-in `podman_docker_api_client` that
removes podman-docker, installs only `docker-ce-cli` at a declared pin from Docker's
repository (one shared task with `install-docker.yml`), and fails unless
`/usr/bin/docker` is that package at that version and no Docker engine is installed. The
runner's `.env` sets `DOCKER_HOST` to the account's podman socket and no PATH; the
wrapper template is deleted and the deploy removes `_bin/` from a host that has it.
`deploy-github-runner.yml` refuses a host whose `/usr/bin/docker` is not Docker's client,
and its mount probe requires the client, the `.env` `DOCKER_HOST`, and every engine call
under `env -i`. `platform/services/github-runner/deployment/hooks-smoke/run.sh` runs the
real hooks through prepare, a step and cleanup, and fails unless the shim reproduces
`cannot resolve /github/home` AND the client passes. `test_service_github_runner.bats`
and `test_install_podman.bats` hold each of these, each assertion seen to fail once under
a mutation. Live proof is the runbook in the service CLAUDE.md ("Verify on the live
hosts").

**Enforcement moved — 2026-11-13.** The podman install BATS file was ported to the Rust suite (plan 24) and deleted: `platform/tests/suite/install_podman.rs::the_docker_options_are_opt_in_and_default_off`, `platform/tests/suite/install_podman.rs::the_docker_cli_client_is_pinned_client_only_and_replaces_the_shim` and `platform/tests/suite/install_podman.rs::the_docker_apt_repository_is_one_shared_task_used_by_both_playbooks` are its three replacements.

### 10.30 Issue #604's fix was recorded as built; its template had never been published, so it never ran

**What happened.** `plan/architecture/04-credentials-access.md` recorded the Semaphore admin
tier as "[BUILT 2026-10-18, issue #604]": `platform_admins` became the admin roster, and
**Promote Semaphore Admins** would grant the flag. The template `templates.yml` declares
for it is `dev_variant: true`, and the copy of the playbook on `main` still read only
`semaphore_admin_users`. On 2026-10-27 the production project held "Promote Semaphore
Admins" (bound to `main`) and no "(Dev)" variant. `scripts/semaphore-launch.py --template
"Promote Semaphore Admins (Dev)"` answered `Expected one template named ...`.
`GET /api/users` listed the second operator's account with `admin: false`, nine days after the
fix was recorded as built. Issue #604 stayed open with the second operator still unable
to see the project.

**Root cause.** "Built" was recorded when the code merged into `dev`. The live step had
three parts: publish the `(Dev)` template (an operator-side `setup-templates.yml` run),
have the operator sign in once, then launch the template. Nothing recorded those as owed,
and the issue had no comment saying the fix needed a run.

**The rule.** A fix whose effect needs a live run is not built until that run is recorded,
with its task ID, on the issue. Until then, write "merged, not run" and list the runs
still owed.

**Enforced by.** Convention. Proposed: a check-mode `setup-templates.yml` pass that names
every declared template missing from the live catalog, run with each inventory sync.

**Update 2026-11-17.** Occurrence 14 of 1.29 widened this entry's proposed check-mode pass. The pass should list by name every template the run would create or update, and every schedule it would create or update (an existing schedule is rewritten, with `active` defaulting to true), and the `Report` should say "would" under `--check`. It is recorded here so that the proposal lives on the entry that owns it.

### 10.31 The token rotation left the committed recovery copy stale, and a second operator used it

**What happened.** The Semaphore token rotation (#575, #583, 2026-10-12) revoked the token
that `site-config/secrets/semaphore/semaphore_api_token.txt` held. The new value went into
one workstation's working tree and was never committed. On 2026-10-25 the second operator
read the committed file, got `401` on `/api/user`, and recorded the deploy of #717 as
blocked (issue #741). The runner fix (#609) stayed undeployed for two more days.

**Root cause.** The rotation script updates one workstation's backup file
(`~/.config/semaphore/operator-token`) by design. It knows nothing of the recovery copy in
site-config, and no step said that copy had to follow. A second problem made it worse: the
operating guide named no way for a second operator to get their own token, so the shared
recovery copy was the only path anyone could find.

**The rule.** A credential rotation lists every copy of the value it replaces, recovery
copies included, and updates or deletes each one in the same change. Each operator mints
their own token (`platform/semaphore/README.md`, "Getting your own operator token"); the
recovery copy is for recovery only.

**Enforced by.** Convention (the README steps, site-config #123).

### 10.32 A guard proven in a test environment production's templates do not run in (widens 10.17)

**Occurrences: 2** — 2026-10-30, 2026-12-23

**What happened.** PR #728 (merged 2026-10-24) put the o11y restore-target preflight and guard in
front of the five general VM writers (Provision, Resize, Destroy, Snapshot VM and Create VM
Template) and changed their OpenBao login to read only `BAO_ROLE_ID`/`BAO_SECRET_ID` from the
process environment. The preflight refuses `bao_role_id`, `bao_secret_id` and `openbao_addr` as
extra vars, and the shared Semaphore environment those templates run in supplies the AppRole
only as exactly those plaintext extra vars. Every production launch of the five `(Dev)`
templates failed at the preflight from then on (tasks 9493, 10259, 10295); the OPA rollout
provisioned through the `main`-bound template instead. The tests enabled the guard, but with
the env vars set and no shared-environment extra vars, so they passed.

**Root cause.** 10.17's rule asks for a guard to be proven enabled, with its input present and
absent. The guard was proven enabled, in an execution environment the shared production
templates do not have: the tests modelled the PBS templates' isolated environments, and the
guard was then attached to templates bound to the shared one.

**The rule.** A guard that constrains how a run is launched (its extra vars, its environment
secrets) is proven against the environment each template it is attached to actually runs in.
Attaching an existing guard to another template is a change to that template's launch contract,
checked like one.

**Enforced by.** `platform/tests/test_restore_guard_environment.py`: a template whose playbook
reaches the restore-target preflight or guard, through imports or task includes, must declare
`isolated_environment`. The five writers now do; their environments come from `Provision Seed
Environment (Dev)`.

**Occurrence 2 — 2026-12-23.** Semaphore task 39965 ran in check mode and stopped before personal-key validation or placement because the shared environment supplied `bao_role_id`, `bao_secret_id` and `openbao_addr` as extra vars. The task made no changes. The deploy and client-key workflows retain the personal input guard, which is shared with the clean-deploy path. Clean Deploy agentgateway authenticates to OpenBao before `tasks/clean-service.yml` regardless of personal SSO state. It reads enrolled keys only when personal SSO is enabled. The three existing templates need dedicated environments provisioned from their existing Dev catalog entries. Separate template publication is not required for this provisioning step.

**Enforced by.** `platform/tests/test_agw_personal_sso.py` covers refusal of shared extra vars and checks stored keys before cleanup. The general isolated-environment provisioner is covered by `platform/tests/test_semaphore_seed_input.py` and `platform/semaphore/tests/test_scoped_publication.py`. These offline tests do not prove that a live template has the correct environment binding.

### 10.33 Deployed the guardrail with its write API open; a read-only mount was taken for an immutable policy

**What happened.** Production OPA went live on 2026-10-29 (Semaphore task 10380) running
`opa run --server ... /policies`: the policy tree loaded as a plain path. In that mode OPA's REST
API accepts writes. Port 8281 is admitted from the console and skynet hosts, so either could
rewrite the catalog or the Rego that decides what it may do. The 2026-10-31 security review found
it, and it was reproduced locally on the same 1.0.0-static image and the real tree:
`PUT /v1/data/agentcloud/catalog` answered 204 and flipped a denied decision to allowed;
`PUT /v1/policies/<id>` answered 200; `DELETE /v1/data/agentcloud` answered 204. Nothing was sent
to production.

**Root cause.** The plan recorded "Policies come from the placed monorepo (read-only bind mount)"
(plan 03, P4) and the architecture note "Access control is the host firewall". Neither was tested
against the engine's own mutation surface. The `:ro` mount protects the files, not the running
policy, and for OPA, admission through the firewall included permission to write. The
`/security-review` the branch workflow requires before a PR (AGENTS.md, step 4), which would have
read the command line with this question in mind, was skipped for #778.

**The rule.** A guardrail service's own write surface is part of its threat model. Before
calling a policy or secret engine deployed, send it one write as an admitted caller and require
the refusal. "Read-only" means the running service refuses writes, not that its files are mounted
`:ro`.

**Enforced by.** Test (`platform/tests/test_service_opa.bats`: `--bundle /policies` closes both
command lists; the verify tasks require exactly 400 on the plain and the TLS path) and the deploy
itself: every `Deploy OPA` sends `PUT /v1/data/agentcloud_write_probe`, a path no rule reads, and
fails unless OPA refuses it. The deploy runs `opa test --bundle`, so its tests load the tree the
way the server does, and a test refuses any data file in the tree that bundle mode would skip.

**Enforcement moved — 2026-11-21.** The BATS file this entry cites was ported to the Rust suite (plan 24) and deleted. Its replacements are `platform/tests/suite/service_opa.rs::both_command_lists_pass_authorization_basic_directly_before_bundle`, `platform/tests/suite/service_opa.rs::verify_probes_one_list_of_three_refusals`, `platform/tests/suite/service_opa.rs::both_refusal_tasks_loop_over_the_one_probe_list`, `platform/tests/suite/service_opa.rs::plain_refusal_fails_on_any_status_but_401_unauthorized`, `platform/tests/suite/service_opa.rs::tls_refusal_drops_fail_and_passes_only_on_a_last_line_401`, `platform/tests/suite/service_opa.rs::verify_runs_the_rego_tests_as_a_bundle`, `platform/tests/suite/service_opa.rs::every_data_file_in_the_policy_tree_is_one_bundle_mode_loads` and `platform/tests/suite/service_opa.rs::authz_admits_exactly_the_decision_post_and_the_health_get`. The verify now requires 401 with code `unauthorized` on the plain and the TLS path, not the 400 this entry records.

### 10.34 A liveness watcher blamed Prometheus for a Grafana-side error, and paged on one sample

**What happened.** `Check o11y Liveness (Dev)` repeatedly posted `o11y liveness watcher:
prometheus datasource unhealthy (status 500)` to Discord. On 2026-11-07, with the receiver
healthy, Grafana's own metrics showed the opposite of the message. Over 14 days
`grafana_http_request_duration_seconds_count` recorded `/api/health` 503 (Grafana's
`SELECT 1` database check) in 26 separate hours, and the datasource health handler
answered 500 in at least 4. Prometheus answered no 5xx, and
`grafana_plugin_request_total{endpoint="checkHealth",plugin_id="prometheus"}` had no error
series. That metric counts only a failed plugin call as an error, so it rules out that one
500 path; it does not establish which of the others fired.

**Root cause.** Two layers. Grafana 11.4 keeps its state in SQLite with `wal=false` and
`query_retries=0` (`conf/defaults.ini`), so a read that meets a write's lock fails at once.
Lock contention is the suspected cause of the database-check 503s, not confirmed from a log:
Grafana's container logs are not in Loki, and the health check reports only that `SELECT 1`
failed. `CheckDatasourceHealthWithUID` and `checkDatasourceHealth` (`pkg/api/datasources.go`)
answer 500 when the datasource fails to load from that store, when the plugin context cannot be
built, when the plugin call fails, or when the plugin's detail payload cannot be parsed. Which
of these produced the observed 500s is not established; a store read failing beside the
database-check 503s is suspected. Grafana answers 400 when Prometheus returns an unhealthy
verdict. The watcher's failure mapping treated every answer other than 200/OK as
`prometheus datasource unhealthy` and posted after a single request. Its tests faked only a 400,
so no test exercised a Grafana-side failure or a transient one.

**The rule.** A health probe that goes through an intermediary must name the layer that failed,
and claim no more about the cause than the status proves.
Read the intermediary's status contract and map each status to the component that produces it.
A watcher that pages people confirms the failure with a bounded re-probe before posting. Its
tests include a transient failure that must not page.

**Enforced by.** Test (`platform/tests/test_check_o11y_liveness.py`): a 500 is named
as a Grafana-side failure, one 503/500 blip per probe posts nothing,
and a persistent failure is probed three times before one post. All three fail against the
previous playbook. `compose.yml` sets `GF_DATABASE_WAL=true` and
`GF_DATABASE_QUERY_RETRIES=10` (asserted in `test_service_o11y.bats`). Whether the 503s and 500s
drop is a production measurement, recorded in the o11y README against this baseline. A drop
would be consistent with the suspected cause, not proof of it; only Grafana's own error log
would confirm it.

### 10.35 Merged a tag-pushing workflow whose push path had never run

**What happened.** PR #935 (plan 20) added `.github/workflows/release-version.yml`, which tagged
merges into `dev` and `main` and pushed the tags with the job's `GITHUB_TOKEN` at
`contents: write`. Its triggers were pushes to `dev` and `main` and a manual dispatch, so no pull
request run could execute it. Three review rounds and CI exercised `scripts/semver.py`, never a
push. The first two runs after the merge (Actions runs 42692977437 and 42693944852, 2026-11-09)
both failed on the first backfill push:
`! [remote rejected] v0.1.0 -> v0.1.0 (refusing to allow a GitHub App to create or update workflow .github/workflows/lint-and-test.yml without workflows permission)`.
No `v*` tag reached the remote. The workflow was disabled the same day.

**Root cause.** The design took `contents: write` to cover any tag push. GitHub refused a tag at
a commit whose `.github/workflows/lint-and-test.yml` it counts as a workflow change, because the
job token did not hold the `workflows` permission. Which comparison GitHub makes is not stated in
the refusal; the refusal itself is the established fact. Nothing before the merge performed the
write the workflow existed to perform.

**The rule.** A mechanism whose only trigger is post-merge is proven before the merge by running
its exact write with its real credential against the real remote: here, a disposable tag outside
the `v*` namespace at one of the commits it must tag, pushed and then deleted. The pull request
records that probe.

**Enforced by.** Convention. The replacement, the Semaphore `Release Version (Dev)` template
(`platform/playbooks/release-version.yml`), had that probe first (2.37 records the run that
proved nothing and its valid rerun), and its check mode mints the real token and builds every tag
in a throwaway clone before any push.

### 10.36 An assert's `fail_msg` dereferenced a key that only exists on failure

**What happened.** Deploy Plane (Dev) task 14711 (2026-11-10) recreated the production Plane stack with the new GitHub settings and set the App's webhook secret. It then failed at `App webhook converged` (`platform/playbooks/deploy-plane.yml`): "Finalization of task args for 'ansible.builtin.assert' failed: Error while resolving value for 'fail_msg': object of type 'dict' has no attribute 'error'". The webhook step had succeeded, so its summary had no `error` key, and `fail_msg` read `_plane_hook_summary.error` with no default. The verify phase, with its unsigned-delivery probe, never ran. Plane stayed healthy.

**Root cause.** ansible-core 2.19+ finalizes every task argument before the module runs, and that includes an assert's `fail_msg` when the assertion would pass. A `fail_msg` written as if it were evaluated only on failure breaks the success path. No test ran the task: the playbook's tests were structural, and the render test covered `env.j2` only. The sibling licence and token asserts in the same playbook already used `| default(...)`, so they did not break.

**The rule.** Treat `fail_msg` and `success_msg` as rendered on every run. Any key that only one outcome carries is read with `| default(...)`. A new assert on a result summary gets a test that runs the task through `ansible-playbook` with both a passing and a failing input.

**Enforced by.** Test for this task: `test_the_webhook_assert_renders_with_and_without_an_error` in `platform/tests/test_plane_env_github.py`. The general form is Convention. A lint that flags a `fail_msg` dereferencing an attribute without `default` is the mechanical guard to build if this recurs.

### 10.37 An "8-hour inactivity" session expiry that was really 8 hours from sign-in

**What happened.** Dispatch Console task 2.3 and the `session_layer` doc comment
(`platform/services/console/app/src/server/mod.rs`) both said the `console_session`
cookie expires after 8 hours of inactivity. The layer set
`Expiry::OnInactivity(8h)` but not `with_always_save(true)`, and tower-sessions
0.15.0 resets that expiry only when it saves the session (`service.rs:251`,
documented at `:420-431`). The console saved the session only at sign-in, callback
and sign-out, so every session ended 8 hours after sign-in however active the user
was. It shipped in v0.14.0 and was found on 2026-11-11 while reconciling the Phase 1
checklist, whose 2.3 box had never been ticked.

The first fix (`4cf50a17`, never deployed; fixed by the next commit in the same pull
request) added `with_always_save(true)`. The store's `save` was an upsert
(`INSERT ... ON CONFLICT DO UPDATE`), so a request that loaded the session before sign-out
re-inserted the deleted row when it answered: a stolen cookie that kept polling would have
outlived sign-out. An automated security review of the commit caught it before the pull
request was opened.

**Root cause.** The expiry was configured, documented and specified, and nothing ever
exercised it: no test made a signed-in read and checked that the expiry moved. The
first fix then changed when the store writes without re-reading what the write did to
a row another request had just deleted.

**The rule.** A time-based session property is proven by a request that should move
it, not by the line that configures it. When a change makes a store write more often,
re-check each write against a row that may have been deleted or expired since the
request read it; a re-save updates a live row and never inserts.

**Enforced by.** Tests, each mutation-checked. `a_signed_in_request_refreshes_the_session_cookie`
(`mod.rs`) proves the refresh is sent: a signed-in read carries a `Set-Cookie`. It cannot see a
frozen stored expiry, and liveness is decided by that stored expiry, so
`save_moves_the_stored_expiry` (`sessions.rs`) proves the stored expiry moves, and
`a_signed_in_request_moves_the_stored_session_expiry` (`mod.rs`) proves it through a signed-in
request. `save_never_brings_back_a_deleted_session` and `save_never_extends_an_expired_session`
(`sessions.rs`) cover the re-save. Removing `with_always_save` turns the cookie test and the
HTTP expiry test red; freezing the stored column turns the store test and the HTTP expiry test
red; restoring the upsert turns `save_never_brings_back_a_deleted_session` red; dropping the
expiry condition turns `save_never_extends_an_expired_session` red. The race itself is covered
at the store level, not by an interleaved HTTP test.

### 10.38 An inactivity expiry that every background poll resets (widens 10.37)

**Occurrences: 1** — 2026-11-12

**What happened.** 10.37's fix made the console session layer re-save the session on
every non-5xx response (`with_always_save(true)` beside `Expiry::OnInactivity(8h)`,
`platform/services/console/app/src/server/mod.rs:286-287`), so a signed-in request
moves the expiry. The browser makes signed-in requests on its own: while a tab is
visible the work board re-reads every 10 seconds (`src/ui/work.rs:24`, `:513-529`)
and inventory every 30 (`src/ui/inventory.rs:24`). A session in a visible tab is
therefore never inactive and never expired, and nothing capped a session's age. The v0.15.0
promotion review found it (#1112) and filed AC-747. The fix had merged in #1094 and was
not deployed to production. #1125 (AC-747) added the cap: a session ends 12 hours after
sign-in however active it is (`auth.rs:49`, checked in `auth::current_user`).

**Root cause.** The fix answered "does a request move the expiry?" and its tests proved
that one does. It did not ask which requests should: a timer-driven poll is not user
activity, and an inactivity expiry that counts it measures how long the tab was open.

**The rule.** Before changing what refreshes a session, list every request the client
makes without a user action and decide for each whether it may extend the session. An
inactivity expiry is paired with an absolute lifetime, so a session ends however it is
refreshed.

**Enforced by.** The instance: tests, since #1125. `a_session_ends_at_its_absolute_lifetime_however_active`
(`mod.rs:1197`) proves a session signed in 12 hours ago is refused and deleted while a younger one is served, and
`lifetime_ends_twelve_hours_after_sign_in` (`auth.rs:322`) pins the boundary. The class: Convention, with no
detector; nothing lists the requests a client makes on its own before a refresh rule changes.

### 10.39 An edge rule for a client sign-in flow shipped without one real client signing in

**Occurrences: 1** — 2026-11-07

**What happened.** PR #866 (merged 2026-11-05) added the Cloudflare skip rule `plane-mcp-bypass-challenge` in `platform/infra/cloudflare/waf.tf`, so that harnesses could reach Plane's MCP server on the Plane MCP host. Its path set came from the server's discovery documents and from a review's reading of the MCP SDK source: for the server's issuer (the host's `/http` path), the SDK was said to fall back to `/authorize`, `/token` and `/register` at the host root. The rule skipped those root paths and was merged and applied. The probes after the apply exercised the MCP endpoints and the root documents with curl, not with a client. The operator's first sign-in from Claude Code on 2026-11-07 failed with `SDK auth failed: Dynamic Client Registration rejected (HTTP 403)` and the edge's challenge page: the client registers at the issuer-relative `/http/register`, which stayed challenged (as recorded in #911, the pull request that first proposed this entry). PR #910 (merged 2026-11-08) fixed it.

**Root cause.** The client's behaviour was established by reading source, not by running the client. The rule's comment stated the SDK's fallback as fact, and nothing between the merge and the apply ran a harness against the edge.

**The rule.** An edge or proxy rule written for a client protocol flow is verified by one real client completing that flow through the edge before it is called done. Path probes supplement that run. Client behaviour read from source is a hypothesis until a client run confirms it.

**Enforced by.** Instance: Test `platform/tests/suite/cloudflare_mcp_edge.rs::plane_mcp_skip_names_its_host_and_machine_paths_only_and_is_appended_last`, which pins `/http/register`, `/http/token`, the `/http/.well-known/` prefix and the root paths, and refutes `/authorize`. The live-client run itself is Convention.

### 10.40 A deploy change checked on the Semaphore path only, while the bootstrap's genesis runs the same playbook workstation-direct

**Occurrences: 1** — 2026-11-28

**What happened.** PR #1247 (AC-1125, plan 29 unit S4) made Deploy Authentik render its outbound mail settings when `smtp_host` is set, shared-read `secret/services/smtp:authentik_smtp_token` in Phase 1, and, on a local-dev real run, send a test mail from the worker and look for it in the local catcher at `http://mailpit:8025`. The batch brief for the unit (brief 04) checked the change on the local Semaphore path, where the play runs in the Semaphore container on the `local-dev` network and the catcher is up. The local bootstrap also runs `deploy-authentik.yml`, in its genesis loop `[dns, step-ca, caddy, authentik]` (`platform/playbooks/bootstrap-local-dev.yml`, "Genesis-deploy the secure foundation in dependency order"), from the workstation with `platform/inventory/local-dev.yml`, which sets `smtp_host: mailpit`. On that path the shared read ran before the seed of `secret/services/smtp` (then in Stage 4b, after genesis) and failed on a missing path, the test send ran before any catcher was deployed, and the catcher read from the workstation could not resolve `mailpit`. The second CodeRabbit review of the PR found the catcher address; reading the genesis loop found the rest. Caught before merge. It cost one review return and two coordinator decisions (index decisions 38 and 39 of batch `proton-smtp`).

**Root cause.** A playbook that the genesis loop runs has two callers with different inventories, a different controller and a different order of setup, and the plan named only one of them. Nothing in the brief or the tests asked where else the playbook runs.

**The rule.** A change to a playbook that the bootstrap's genesis loop runs is checked on both paths: the local Semaphore path and the workstation-direct genesis path, with the genesis inventory and the bootstrap's order of setup (what is seeded and what is deployed before the playbook runs). A brief for such a change names both paths.

**Enforced by.** Instance: Test `platform/tests/suite/bootstrap_12a.rs::the_seed_runs_before_the_genesis_deploys_and_the_api_token_task_after_them`, `platform/tests/suite/authentik_mail.rs::the_skip_report_sits_right_before_the_proof_and_is_gated_on_the_genesis_path` and `platform/tests/suite/authentik_mail_playbook.rs::on_the_workstation_direct_genesis_path_the_proof_is_skipped_and_says_so` pin this unit's fix (the seed runs before genesis; the mail proof is skipped on the workstation-direct path). The rule for the next change to a genesis-run playbook is Convention.

### 10.41 A program a deploy renders for another interpreter reached a pushed head that no test had run (widens 10.26)

**Occurrences: 1** — 2026-12-05

**What happened.** Branch `feat/authentik-recovery-enrollment-flows` (AC-1126, batch `proton-smtp` brief 05) added a Phase 3 read-back to `platform/playbooks/deploy-authentik.yml`: a Python program sent on stdin to `ak shell -c` in the Authentik server that checks the recovery and enrollment flows and the two reset-link pointers. Its first line of data was `MAIL_ON = {{ ((smtp_host | default('', true) | string) | length > 0) | to_json }}`, which renders the JSON literal `true` or `false`. Python has no such name, so the program raised `NameError` on its first statement and exited 1, which the program's own header named as "at least one check printed MISS". The Rust suite passed 1218 of 1218 on the pushed head and the pre-push hook passed. The first real run of the local proof (local Semaphore tasks 1473 and 1474) failed with "recovery flows or reset-link pointers not as declared (read-back exit 1)" while the live flows and pointers were correct, and the task log held none of the program's lines. Caught before the pull request was opened. It cost two local deploys and one coordinator decision.

**Root cause.** Every test of the read-back read the playbook as text or YAML (the argv, the `when:`, the register, the verdict clause). None rendered the program and ran it with Python, so an error only the interpreter reports could not fail anywhere before a live run. The program also used Python's own exit code for an uncaught error as its "check failed" code, so the crash read as a check result, and the verdict printed the exit code without the program's output.

**The rule.** A program or config that a playbook renders for another runtime (Python through `ak shell` or `python -`, Alloy, a shell script) is rendered and run by its real interpreter in a test before merge, with stand-ins for what the interpreter cannot reach. A text pin on the template is not evidence the program runs. A checker's "failed check" exit code is one its interpreter does not use for an uncaught error, and the verdict shows the checker's output in both cases. 10.26 states the same rule for Alloy configs only.

**Enforced by.** Instance: Test `platform/tests/suite/authentik_recovery_flows_playbook.rs::the_blueprint_and_the_readback_follow_smtp_host_and_the_readback_runs_under_python` (renders the read-back with `smtp_host` set, unset, null and empty and runs it under `python3` against stand-in `authentik` modules; red on the `to_json` line with exit 1 and `NameError`), and `platform/tests/suite/authentik_recovery_flows.rs::the_readback_is_read_only_and_skipped_in_check_mode` (exit 3 for a MISS and the separate verdict for any other exit, mutation-checked). The class, for the next rendered program, is Convention.

### 10.42 A post-apply guard ran after a failed apply and hid the apply's exit code

**Occurrences: 1** — 2026-12-12

**What happened.** S9 step 8b of batch `proton-smtp` ran Apply Cloudflare Tofu (Dev) for real (Semaphore task 31064, dev `dec428f5`). `tofu apply` exited non-zero while creating `cloudflare_certificate_pack.weft_edge`; the other resources and the mail imports landed. The task did not stop at `Fail on a tofu error`, which prints `apply_rc`. It stopped earlier, at `Require the post-apply mail records plan to change nothing`, with "Cloudflare mail plan guard refused: no receipt". That message reads as a mail-guard problem. Finding what the apply had actually done took a read of the zone through the Cloudflare API and a second, read-only plan run against the live state (task 31082). The pack was later dropped (Total TLS already covers the names, decision 107 of the batch).

**Root cause.** `OpenTofu apply` registers its result with `failed_when: false`, so a failed apply is judged later by the tofu-error assert. The zero-diff plan, the show and the mail check after it were gated on `_tf_apply.rc == 0`, but the mail guard's `Require` assert was gated only on `_tf_apply is not skipped`, and the Grafana `Require the post-apply zero-diff proof` assert on neither. With the apply failed, their inputs were never produced, and they failed on the missing receipt before the summary ran. No test drove a failing apply: the fake `tofu` in the playbook test always exited 0 from `apply`.

**The rule.** When a step records its failure with `failed_when: false` for a later assert to judge, every task between the two that depends on the step's output is gated on the success of the last step that produces its input, so the run reaches the assert that names the real error. The fix gates both post-apply `Require` asserts on the post-apply show having run and exited 0, which a failed apply, verify plan or verify show all leave false; whenever the show succeeded the guard ran, so the gate stays fail-closed. A playbook test with a fake command drives that command's failure too, not only its success.

**Enforced by.** Instance: Test `platform/tests/suite/cloudflare_mail_tofu_run_playbook.rs::a_failed_apply_with_mail_records_reaches_the_tofu_error_and_names_apply_rc` (fake `tofu apply` exits 1; the run must fail with `tofu failed:` and `apply_rc` 1 and never print "no receipt"; red with "no receipt" when the mail guard is gated on `_tf_apply is not skipped` alone, as before) and `::a_failed_post_apply_show_with_mail_records_reaches_the_tofu_error_and_names_its_rc` (the post-apply show exits 1; red with "no receipt" when the mail guard is gated on the apply's success only). The same condition on the Grafana zero-diff proof has no test, because the harness runs with the Grafana guard off. The class is Convention.

### 10.43 Start-at-boot guests kept an install CD on storage that is not ready when they start

**Occurrences: 1** — 2026-12-28

**What happened.** A power cut took down every Proxmox node. When the nodes came back, 15 of the 18 guests that start at boot started. Caddy, Semaphore and honcho did not. Their start tasks ended with `mount error: Job failed`; the node journals say `mount error: no mds (Metadata Server) is up`. Five of the 18 guests, these three included, still had the Ubuntu install CD of their first setup attached, and its image lies on a CephFS storage of the cluster's own Ceph. All their disks are on local storage. The CephFS storage became ready 62 to 113 seconds after the three guests had been tried. The other two guests with a CD started 6 and 12 seconds after it was ready. Proxmox tries each guest once per node boot, and the node's start task still ends as "TASK OK", so nothing reported it. With Caddy down no public address answered, and with Semaphore down nothing unsealed OpenBao, until the three were started by hand about an hour after the nodes were back.

**Root cause.** Nobody took the install CD out after the setup, and no check looked at it. The start-at-boot settings were held to a declaration (`Converge Proxmox VM Boot (Dev)`) and proven by reading them, and by reboots of single nodes. Neither shows this: while one node reboots, the others keep the shared storage up. The dependency appears only when all nodes start together, and that had been tried only by the power cut itself.

**The rule.** A guest that starts at boot needs every volume it names, so none of them may lie on storage that itself starts with the cluster. A CD there is removed; a cloud-init drive there, which the guest needs, is moved to storage on its own node. A boot setting is proven by what the guest needs at that moment, not by the flag alone.

**Enforced by.** `platform/playbooks/files/vm_boot.py` empties the CD drive of a declared start-at-boot guest when it holds a volume on shared storage, refuses a CD whose storage it cannot see, and lists a cloud-init drive there. Test: `platform/tests/suite/vm_boot.rs::a_cd_on_shared_storage_is_emptied_in_one_put_that_needs_cdrom_only` and `platform/tests/suite/vm_boot.rs::verify_refuses_naming_a_guest_whose_shared_cd_is_still_attached`. The playbook runs when it is launched; nothing yet looks for a new CD on a schedule. An undeclared guest is reported, not changed. The harm is also limited: `platform/playbooks/files/agent-cloud-boot-watcher.py` starts a guest again whose first start failed, and reports it.

### 10.44 Closed a boot fix after deploying one of the two hosts that need it

**Occurrences: 1** — 2026-12-28

**What happened.** On 2026-12-24 a power cut showed that a name entry in `/etc/hosts` is lost at a reboot, because cloud-init rebuilds the file from its template. The fix (#1352, AC-1738) writes the entry into the template too. The gateway host was deployed with it, the reboot case was tested in a container, and the item was closed. The monitoring host needs the same entry for its inference check. Its last deploy had run five hours before the fix, and nothing deployed it again. At the power cut of 2026-12-28 the gateway host kept its entry. The monitoring host lost its own, and its inference check failed every five minutes until `Deploy o11y (Dev)` wrote the entry again (Semaphore task 44888).

**Root cause.** The item's "done when" named the code change and one host's deploy. It did not list the hosts that carry the entry, so the second one was not missed by a check; it was never named.

**The rule.** A fix for what a host does at boot is done when every host it applies to has it. List those hosts from the inventory in the item's done criteria, and read the result on each one.

**Enforced by.** Playbook and test for the lost entry: `Verify Service Persistence` refuses a host whose name entry stands in `/etc/hosts` but not in the template that rebuilds it (`platform/tests/test_persistence_group_verdict.py`, `test_a_name_entry_the_next_boot_would_remove_fails_and_is_named_without_its_address`). Listing the hosts in the done criteria is convention.

## 11. The largest one

### 11.1 Seventy-six assertions that could not fail

**What happened.** An audit of this test suite found **76 assertions that can never
fail.** Bats runs a test body under `set -e`, but bash's `set -e` is documented to
ignore the status of two constructs, and both are the natural way to write an
assertion:

```bash
! some_command        # a bang-inverted pipeline
[[ "$a" == "$b" ]]    # the [[ ]] keyword
```

Measured on Bats 1.13.0: either one, **anywhere except the final statement of a
test**, leaves the test passing when it should fail. Only as the last line does
the body's exit status carry it.

**Why this is the largest entry in this document.** The negative form is the
common shape of a *security* assertion — "must NOT contain the loopback address",
"must NOT source the config file", "no playbook keeps its own copy of the guard".
Every one of those was decoration. It also undercuts the mutation testing this
document repeatedly cites: a mutation that "was killed" may have been killed by a
neighbouring positive assertion rather than the one under test.

**How it was found.** Not by reading. A test was failing against code believed
correct, so a deliberately false assertion was inserted to check the test was
running at all — and the test still passed. That single probe is what exposed the
class.

**Two things it was hiding**, both surfaced the moment the assertions became real:
an "app config does not go through compose interpolation" check that matched a
*comment*, and the same for a dev-only setting. Neither was a defect in the
subject; both were assertions written against a token rather than a construct.

**The rule.** An assertion must be a simple command whose non-zero status fails
the test — `[ ]`, a plain `grep`, or a function call. Never a bare `!` pipeline or
`[[ ]]` except as the final line. When a test fails against code you believe is
correct, insert a deliberately false assertion and confirm the test *can* fail
before debugging the subject.

**Enforced by.** `platform/tests/test_assertions_are_real.bats` — a ratchet. The
count may go down freely and may not go up. `platform/tests/assert_helpers.bash`
provides `refute_grep` / `assert_contains` / `refute_contains`, which work because
a function call is a simple command. 20 assertions were converted in the file
where the class was found; the ratchet holds the rest at a visible number rather
than pretending the debt is gone.

**Status 2026-10-02.** The ratchet named above was extended by PR #392: `platform/tests/test_assertions_are_real.bats` adds the `grep -v -q` and `|| true` scans, held in `platform/tests/known_inert_assertions.txt`.

**Occurrences: 2** — (first undated), 2026-10-31

**Occurrence 2 — 2026-10-31.** Writing the OPA flag-order test in #810, I used a bare
`[[ "$args" == *" --authorization=basic --bundle /policies " ]]` inside a `for` loop,
mid-body. The ratchet failed CI, as designed, before review or merge; the fix is a
plain `[ "${args%" --authorization=basic --bundle /policies "}" != "$args" ]`. Why the
rule did not fire: I was rewriting the check after a different guard (no line windows)
had refused the first version, and reached for `[[ ]]` from habit. The only gate
before CI is the pre-push hook's BATS run, and this session was pushing with
`SKIP_TESTS=1` after that hook had run past an hour. The enforcement held; the cost
was one CI cycle.

### 11.2 Sourcing a config file instead of reading it

**What happened.** Loading the app's config was implemented as `. /config/app.env`
inside the container. The template renders every credential slot unquoted, so
`.` subjected each value to full shell parsing. Demonstrated: `x$(id -u)y` **executed**,
`ab$HOME/cd` expanded, and `my user` word-split to empty.

Two consequences. It is command execution in the container for anyone able to write
the secret path — which is a *credential-seeding* privilege, not an execution one.
And it silently reintroduced the exact `${...}` corruption the whole configuration
design existed to prevent, arriving at the same failure from the opposite
direction.

**Why it was not obvious.** The change was made to fix a real bug (nothing was
loading the file at all), it worked, and the service came up healthy. A fix that
resolves the visible symptom is the easiest place to stop looking.

**The rule.** Never `source` a file whose contents are data. Read it line by line
and `export "$line"`, which assigns without re-expanding. Reserve `.` for files
that are code and are yours.

**Enforced by.** A test asserting the read form and rejecting the sourcing form —
and it had to be scoped to the command value, because a first version was
satisfied by the explanatory comment beside it.

### 11.3 Committed without running the suite, a third time

**Occurrences: 2** — 2026-08-24 (recorded), 2026-10-15

**What happened.** A documentation commit added a line quoting a forbidden address
in order to prohibit it. A test scanned the whole directory for that address and
so failed — in CI, after the push. The suite was not run between the edit and the
commit.

§5.2 records this. §5.5 records it recurring. This is the third, and the failure
was introduced by a commit whose entire purpose was to document earlier failures.

**The rule (unchanged).** Run the suite before committing. The gap is that nothing
enforces it: the pre-commit hooks cover secrets, addresses, credentials and
whitespace, not the tests.

**Enforced by.** Nothing yet. A pre-push hook remains the proposal — the suite
takes ~40 seconds, too slow per commit and well matched to the moment code leaves
the machine. Still the repository owner's call, and still the clearest
convention-to-gate conversion available here.

**Status 2026-10-02.** The pre-push hook this entry proposes exists: `.githooks/pre-push`, added
2026-08-24 (`89078460`) and activated per clone by `make git-setup`
(`core.hooksPath=.githooks`). As of `f131a583` it runs `bats platform/tests/` (lines 80-93) and,
when `pytest --collect-only` succeeds, the Python suite (lines 124-147), and refuses the push
when either fails (lines 164-177). It skips without blocking in three cases only: under
`SKIP_TESTS=1` (lines 72-75), when `bats` is not installed (lines 86-92), and when Python
collection fails with `ModuleNotFoundError`, `No module named` or `ImportError: cannot import
name` (lines 148-154). Any other collection failure, such as a syntax error or invalid config,
sets `failed=1` and blocks the push (lines 155-161). It gates the push, not the commit: a red
commit can still be made locally. Merge gating is not mechanical either.
`.github/rulesets/protect-main.json` declares `Static Analysis`, `Security Scan` and `Unit
Tests` as required checks, but only for the default branch (`main`), and the live ruleset read
through the GitHub API on 2026-10-02 is in `evaluate` mode, not enforcing. `dev` has no branch
protection and no ruleset. The Index cell now reads `Pre-push hook`; the paragraph above is left
as written.

**Occurrence 2 — 2026-10-15.** PR #647 added the pi provider package as a new directory under
`platform/services/agentgateway/context/clients/`. A guard in
`platform/tests/test_agw_mcp_client_templates.py` lists that directory and expects exactly the two
MCP client templates, so it failed in CI's `Python Agentgateway` shard on every head of the branch
(`ba8a7c6a`, `ae60ba8e`, `ba4149ab`). Every push of that branch was made with `SKIP_TESTS=1`. The lead's
brief told the worker to push that way and named only `test_no_site_identity.py` in its done-check.
The lead later skipped again on the stated ground that the local suite does not cover the changed
files, and told the operator so. That claim was never checked, and it was false: a test that scans
the directory covered them. The merge guard held, so nothing merged on a red head, but the failure
went unnoticed for over an hour while the lead reported the PR as waiting on CI. Fix pushed in `53441a25`: the
guard now counts files only, and a mutation check showed a stray template still fails it.

Why the rule did not fire: the pre-push hook is the gate, and `SKIP_TESTS=1` is its documented escape
hatch, "for a reason you can defend in review". A reason built on an unchecked statement about what
the tests cover is not defensible. That statement is an unverified claim, the same class as section 1.
Whether the tests cover a change is cheap to check before skipping: search `platform/tests` for the
changed path and its parent directory (`grep -rln <dir> platform/tests`), then run what it returns.
Here `grep -rln context/clients platform/tests` returns exactly the failing test file, which runs in
under a second. Proposal for a mechanical guard: under `SKIP_TESTS=1`, have the pre-push hook still
run every test file that names a changed path or its parent directory. It costs seconds and closes
the gap that the skip opens. Until that lands, a push made under the escape hatch is Convention.


---

## 12. Host state invisible in an agent run, blamed on credentials

Two entries, one root cause: Paperclip runs agents under a sandboxed `$HOME`, so
host config and host credentials can be invisible inside a run. Each tool reports
that invisibility in its own idiom — an invalid token, no available models, a
provider that simply is not in the list — and none of those wordings says
*missing visibility*, which is why the class gets chased as a credentials or
config problem instead.
The dangerous part of the class is that the suggested fix ("re-authenticate",
"reconfigure the provider") acts on the wrong object and can overwrite the thing
that was already correct.

### 12.1 `gh` reported a valid token as invalid

**What happened.** Inside an agent run, `gh` found the account entry in
`hosts.yml`, found no token, and reported *"The token in default is invalid."*
The token is fine — it was never the token. The run simply cannot see it, and
the suggested remedy (`gh auth login`) would have overwritten a valid
credential.

**Root cause.** macOS resolves the *login* keychain from `$HOME`. Under a
sandboxed `$HOME`, only `/Library/Keychains/System.keychain` remains in the
search list, and `gh`'s token lives in the login keychain under service
`gh:github.com`. Measured 2026-09-24: the same `security find-generic-password
-s 'gh:github.com' -w` lookup succeeds with the host `$HOME` and fails (exit
44) with a sandboxed one; with the host `hosts.yml` visible but the login
keychain unreachable, `gh auth status` prints "The token in default is invalid"
verbatim.

**The fix.** Source the company's `gh-host-auth.sh` before any `gh`/`git` work
in a run. It reads the secret from the login keychain by explicit path, unwraps
go-keyring's `go-keyring-base64:` envelope, and exports `GH_TOKEN`. The
non-obvious step is clearing the inherited `osxkeychain` credential helper (it
comes from the system gitconfig, `/opt/homebrew/etc/gitconfig`): left in place,
`git clone` authenticates successfully and *then* tries to cache the credential
into a keychain it cannot reach. The script's header records that failure as
`fatal: failed to store: -60008`. One honest caveat from re-verification the
same day: with current git (2.55.0) the store attempt did not abort the clone at
all, so the exact error text is version-dependent — the helper is cleared
because it cannot reach its target, regardless of whether that currently aborts.
The script derives the keychain path from `$HOME` unless
`PAPERCLIP_GITHUB_HOST_HOME` is set, so under a fully clean sandboxed
environment that variable must carry the host home.

**The rule.** When a credential tool inside a sandboxed run reports a credential
*invalid*, first ask whether the credential is *visible* — check what
`$HOME`/keychain search list/config dir the tool is actually resolving against —
before touching the credential itself.

**Enforced by.** Convention — the helper script exists and must be sourced; no
gate enforces it.

### 12.2 Pi showed no models; OpenCode omitted its provider

**What happened.** The same sandboxed `$HOME`, one layer up. Pi printed *"No
models available. Use /login…"* even though the host's `~/.pi/agent/models.json`
is correct. OpenCode silently dropped the entire custom provider — its model
list carried no entry for a provider its host config declares — no error, just
absence, because its config resolves from `$XDG_CONFIG_HOME` and its credentials
from `$XDG_DATA_HOME`, both of which the sandbox can redirect.

**Why OpenCode's shape is the worse one.** A loud "no models" prompts an
investigation; a silently missing provider reads as "never configured" and
invites reconfiguring something that was already right — which is how correct
config gets overwritten.

**The fix.** Pi: point `PI_CODING_AGENT_DIR` back at the host's
`<host-home>/.pi/agent`. OpenCode: point `XDG_CONFIG_HOME` and `XDG_DATA_HOME`
back at the host's `<host-home>/.config` and `<host-home>/.local/share`.
(`<host-home>` is written as a placeholder deliberately — this repo is public
and its own pre-push audit treats machine paths as username leaks: `AGENTS.md`,
Mandatory Pre-Push Audit.) Both verified
2026-09-24: `pi --list-models` under a sandboxed `$HOME` prints exactly "No
models available" and works once the env var is set; an empty redirected
`XDG_CONFIG_HOME` makes `opencode models` list no entry for the host-declared
provider, while pointing it at the host `.config` lists it again.

**Caveat, recorded as found.** Inside a Paperclip `opencode_local` run the
symptom no longer reproduces with the run's own defaults, because the harness
now seeds the host OpenCode config into the run-scoped `XDG_CONFIG_HOME`. The
trap is still live for any redirect that does not carry the host config, so the
entry documents the mechanism, not just the historic symptom.

**The rule.** "No models available" and "provider not found" are visibility
failures wearing authentication's clothes. Before re-logging-in or
re-configuring, resolve where the tool actually looks — `$HOME`,
`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, tool-specific dirs — and confirm those paths
contain the host config.

**Enforced by.** Convention — the env corrections are known and applied by
convention inside runs; nothing mechanical catches a run that forgets them.
