# 23 — Release train: iterative releases in dependency order

**Date:** 2026-11-10
**Status:** ACTIVE (Part A built 2026-11-12: #1081, #1093, #1083 and the docs; Release 1 shipped as v0.15.0; Release 2 in progress, widened past the release limit on 2026-11-13 (operator decision); Part B and Releases 3–9 not started)
**Author:** Joseph A. Wisneski IV
**Context:** [`plan/architecture/10-release-policy.md`](../architecture/10-release-policy.md)
caps a release, one `dev` → `main` promotion, at 100 pull requests and 150 changed files.
This plan builds the gates that enforce those caps. It then cuts the remaining planned work
into releases that fit them, in dependency order. Inputs: the 24 active OpenSpec changes,
read from `origin/dev` at `4c819b53` on 2026-11-10, the open pull request queue, and
the size of the last three releases. Three read-only scouts gathered the OpenSpec facts. The
claims this plan depends on were re-checked at their cited lines.

---

## Problem

- **The work is not cut to release size.** 24 OpenSpec changes are active, with 1,108
  checkbox tasks: 514 done, 594 open (direct `tasks.md` counts on `origin/dev` at
  `9fe3952e`, 2026-11-11; the scouts read 1,124 / 521 / 603 at `4c819b53` the day before).
  The `openspec` CLI on this machine resolves the store to another, stale checkout and still
  lists an archived change, so the counts here come from the files.
- **The next release is already over the limit.** On 2026-11-11 `dev` was 40 pull requests and
  **661 files** ahead of `main`, 517 of the files from #1043 (retiring platforms). The operator
  decided that the next promotion, v0.15.0, ships it whole as the carry-over release (policy 10,
  R12), and the limits apply from the release after it. Release 1 below is that release.
- **Most remaining work costs operator time, not files.** Across the changes, most open tasks
  are live runs, operator decisions or work in other repositories (dgx-spark, skynet, site-config).
  Those tasks change at most a `tasks.md` tick. The file budget goes to a few code-heavy
  changes, listed under "Code weight" below.
- **Some runs can only happen after a promotion.** Several tasks run `main`-bound templates
  "after `dev` → `main` promotion". Examples: `inference-personal-keys` 6.4,
  `recover-netbox-discovery` 5.4, `deploy-postiz-social-publishing` 6.6. Infrequent
  promotions held them back. Frequent releases unblock them.
- **A deadline falls inside the release train.** The gateway's legacy shared key grace
  period ends on **2026-12-11** (site-config #183, merged 2026-11-11 and synced to the
  production Semaphore inventory; it was 2026-11-13). The date is applied when the gateway
  config is rendered, so the first `Deploy agentgateway` on or after it drops the shared key
  and fails until dgx-spark rotates the vLLM key. Rotation is being automated in
  uhstray-io/dgx-spark#43, which waits on dgx-spark ADR-0018
  (`openspec/changes/inference-gateway-agentgateway/tasks.md:701`).

## Design Principles

- **A release is the planning unit** (policy R7). Each release has a declared scope with a
  file budget of at most 112, ordered so that nothing waits on a later release.
- **Plan about 60 files, not 112.** Recent work produces fixes during live runs, and
  documentation and ledger pull requests arrive without being planned. A planned scope of 40–70
  files leaves room for them, so the release is cut when its scope lands (R6), not when it fills.
- **Hot files are cheap.** `AGENTS.md`, `platform/semaphore/templates.yml`,
  `docs/MISTAKES.md` and the graph artifact count once per release, however many pull requests
  touch them. Changes that share those files can share a release.
- **Separate the code from its runs.** A change's code lands in one release. Its live runs
  and gates follow without taking file budget, and its archive lands in a later release.
  An archive is not free: it moves the change directory (5–6 files today) and updates its
  spec, about 6–7 files per change.
- **Decisions come before code.** A change whose design questions are open (`DECISION`) does
  not enter a release until they are answered.

## Architecture

The enforcement path (built in phases 1–4) and the loop each release follows:

```mermaid
flowchart LR
    subgraph Loop["Per release (days, not weeks)"]
        P["Plan: pick scope from the roadmap head,<br/>gates cleared, ≤ 112 files"] --> B["Build: PRs into dev<br/>guard prints the budget"]
        B --> R["Run: live and Dev runs, 0 files"]
        R --> C{"R6 trigger:<br/>scope landed or 80%"}
        C -->|no| B
        C -->|yes| X["Cut: promotion PR,<br/>R9 checklist, 2 review rounds"]
        X --> A["After: main-bound runs,<br/>archive + Hindsight retain,<br/>update roadmap"]
        A --> P
    end
```

```mermaid
flowchart TD
    S["scripts/semver.py release-budget<br/>(one count, phase 1)"] --> G["merge-when-green.py<br/>intake refusal into dev (phase 2)"]
    S --> W["enforce-promotion-source.yml<br/>Release size step (phase 3)"]
    G --> D["docs + AGENTS.md (phase 4)"]
    W --> D
    D --> PL["Plane cycle per release (phase 5)"]
    D --> CO["Lower per-promotion cost (phase 6)"]
```

### Enforcement design decisions

| Question | Decision | Why |
|---|---|---|
| Where the counts live | A new `release-budget` subcommand in `scripts/semver.py`, printing JSON: `prs`, `files`, both limits, remaining, `warn` (≥ 80%), `full` | Plan 20 keeps every release rule in one script. The guard already imports `semver` (`scripts/merge-when-green.py`, `check_title`) |
| The limits' source | Constants in `scripts/semver.py`, 100 and 150 | One value, one place. Policy R2/R3 cite the script |
| How intake counts the PR being merged | PRs: `prs + 1`. Files: the union of `git diff --name-only origin/main...origin/dev` (the fetched `dev` tip, see the next row) and the PR's changed files, which the guard already reads (`changed_files()`); a rename counts once, under its new path (R3) | A union is conservative: a PR that restores a file to `main`'s content is still counted |
| Where intake reads git | The guard calls only the GitHub API today (`gh api`, `gh pr merge`). The count needs git history with tags, so the guard fetches `main`, `dev` and the `v*` tags into the checkout it is run from and counts at the fetched `origin/dev`. It refuses unless that commit equals GitHub's live `dev` ref (`repos/{REPO}/git/ref/heads/dev`); the pull request's `base.sha` is not the reference (`check_release_budget`) | `base.sha` does not track `dev`'s tip: on 2026-11-12, each of the 8 open pull requests that `gh pr list -L 8` returned had a stale `base.sha`, so comparing against it would refuse almost every pull request. Checking against the live ref is what makes the local count the release GitHub will merge into. The compare API was not chosen: its file-list cap is unverified |
| The transition (R12) | The start tag, `v0.15.0`, is a constant beside the limits. Until that tag exists, `release-budget` reports `transition: true`, and neither gate refuses | One place encodes R12, so phases 2 and 3 can land in Release 1 without refusing the carry-over release itself |
| What intake does when over | Refuses the merge, naming the exceeded count, its limit and "promote the release first"; the `BUDGET:` line printed just before names both counts and both limits | Policy R4/R5 |
| Backstop | A `Release size` step in the existing `Promotion source (dev -> main)` job | That job is already a required check on `protect-main`, so no ruleset change is needed |
| Merges outside the guard | Operator merges (those that change `RELEASE_SCRIPTS` or other workflow files) run the guard read-only first, as the budget readout | The guard refuses those merges by design (plan 20, "Merging this change"). The readout keeps the budget honest anyway |

## Implementation Phases

### Part A — enforcement (lands in Release 1)

| # | Phase | Files (est.) | Merge path | Acceptance |
|---|---|---|---|---|
| 1 | `release-budget` in `scripts/semver.py`, tests in `platform/tests/test_semver.py` | 2 | **Operator merge** (`scripts/semver.py` is in `RELEASE_SCRIPTS`) | On throwaway repositories, the tests cover: counts that match `notes` and `git diff`, the 80% warn flag, `full` at 101 PRs and at 121 files, and exclusion of promotion and sync merges. Pinned to fixed refs: `release-budget --main-ref v0.13.0 --dev-ref v0.14.0` prints 278 pull requests and 876 files, and it reports `transition: true` while `v0.15.0` does not exist |
| 2 | Intake refusal in `scripts/merge-when-green.py` for base `dev`, its tests, `plan/development/dev-merge-guard.md` | 3 | Guard (no `RELEASE_SCRIPTS` path) | Guard tests prove the refusal at the limit, the union count, the +1, a rename counted once, the refusal when the local dev is not GitHub's dev, no refusal during the transition, and the readout in a read-only run. A real read-only run prints the budget |
| 3 | `Release size` step in `.github/workflows/enforce-promotion-source.yml`, tests in `platform/tests/test_promotion_source_guard.py` | 2 | **Operator merge** (workflow path) | The step fails a promotion over either limit after the transition, and passes the v0.15.0 carry-over promotion as `transition` |
| 4 | `AGENTS.md` "Branch Workflow" points to policy 10, and the policy's enforcement table is marked built | 2 | Guard | Docs name the gates and the interim commands are retired |

### Part B — iteration mechanics (lands with Release 3)

| # | Phase | Acceptance |
|---|---|---|
| 5 | **Plane cycle per release.** In the agent-cloud Plane project, each release is one cycle. Its work items are the OpenSpec tasks in scope. The modules already exist, one per OpenSpec change (`Sync Plane Projects`). Convention first. Automate only if keeping it by hand proves too slow | Each release in the roadmap below has a cycle, and the cycle's work items match the declared scope |
| 6 | **Lower the cost of each promotion.** (a) A read-only promotion-readiness check lists `main`-bound templates that declare `isolated_environment` but have no `main` copy (v0.14.0 found two missing at promotion time). (b) Reuse the release-notes renderer already in flight, not a second one. (c) Try CodeRabbit on the first promotion of ≤ 150 files; whether its limits allow this is **unverified**. (d) Check whether CodeQL default setup (`configured`, verified 2026-11-10) analyses pull requests into `dev`, so alerts appear when a PR merges, not at promotion; **unverified** | Release 3's promotion uses the readiness check. The reviews of Release 2's promotion, the first under the limits, and Release 3's record whether CodeRabbit reviewed them |

### Part C — release roadmap, in dependency order

Versions are not fixed here. Plan 20 assigns each one at cut time (a minor if the release
carries a `feat`, else a patch). Release N cannot start its code until every earlier release
whose output it needs has merged. Each release's runs continue after its promotion, alongside
the next release's build.

**Decided 2026-11-11 (no repository files):** the shared-key grace period moved to 2026-12-11
(site-config #183) while dgx-spark#43 automates the vLLM key rotation. The agent-cloud half
of that automation (a Semaphore workflow that runs the stages in order) needs a release slot
before 2026-12-11; plan it into Release 3 or 4 once ADR-0018 is decided.

| Release | Scope (OpenSpec change: tasks) | Planned files | Gates that must clear first | Unblocks |
|---|---|---|---|---|
| **1 — v0.15.0, the carry-over release (R12)** | **Shipped 2026-11-12 as v0.15.0 (#1112); six of the pull requests named below missed the cut and moved to Release 2.** What is on `dev` now (40 PRs, 661 files, #1043's platform retirement included). The open PRs into `dev` that are ready, each small: on 2026-11-11 #1063, #1010, #994, #990, #952, #951, #911, #761 and #535 (weft #743, a draft, waits). This plan and policy 10. Part A, phases 1–4 (about 9 new), so the gates exist before the first limited release. Tick-only bookkeeping where the scouts found evidence, one `tasks.md` each: `add-dispatch-console` 1.x–5.x with operator receipts; `deploy-plane-work-management` 0.3/0.5/0.7/0.8/0.11/0.13/0.14; `production-internal-ca` 6.0, plus the stale text in its 5.2 and 3.3; `add-github-actions-runners` 12. Runs, 0 files: `skynet-launch-containment` 4.4 local gate; `agentgateway-openrouter` 3.1 credit cap | Exempt (R12); ~680 | Operator merges for phases 1 and 3. The R9 checklist in full: two review rounds on a promotion this size need the fallback reviewer, as v0.14.0 did | All later releases (the gates exist, and the counts restart at v0.15.0's tag) |
| **2 — Rust test platform foundation and wave 1 (Plane milestone v0.16.0)** | The foundation of the Rust test platform ([plan 24](24-rust-test-platform.md); Plane module `rust-test-platform`): AC-731 (#1109), AC-732 (#1110), AC-733 (#1119), AC-734 (#1118), AC-743 (#1114), AC-744 (#1115) and AC-755. Carried from Release 1, not merged by its cut: #1063, #1010, #994, #990, #911 and #535; also #1108 (AC-612). The open items moved from the v0.15.0 milestone, AC-726 first. Widened 2026-11-13 by operator decision: Rust wave 1, AC-872 to AC-879, AC-881 and AC-885 (#1140, #1141, #1143–#1150); AC-716 (#1142), AC-727 (#1137), AC-847 (#1133), AC-890 (#1091); the merge guard's `--budget-acknowledged`, AC-893; and the carried #1010 (AC-891), #994 (AC-892) and #990 (AC-894). #911, #535 and AC-726 (#1132) are not in this release. | Over policy 10's limit by operator decision (2026-11-13): 113 files at the decision, about 108 more from the named pull requests (their file lists, 2026-11-13). `--budget-acknowledged` admits only the named pull requests; the promotion merges through R10's break-glass, recorded in its notes. | Operator merges for #1115 and #1119, which change `.github/workflows/` (plan 24, "Implementation Phases"). The budget is enforced from this release on (policy 10, R12). AC-893 merges before the first pull request over 120 files. `--dev-drift-acknowledged` is not approved: each drifted head is refreshed and re-reviewed. | The suite ports AC-735 to AC-737 |
| **The release after v0.16.0 — port mechanism, first port group, guards and plans (Plane milestone v0.16.1)** | Promoted inside policy 10's limits, with R7 followed (operator decision, 2026-11-17: promote soon; it supersedes the 2026-11-16 over-limit decision). Shipped between Releases 2 and 3; the later rows keep their numbers. Rust test platform ([plan 24](24-rust-test-platform.md)): the port mechanism AC-918 (#1175), the first port group AC-940 (#1181), support helpers AC-946 (#1184), AC-943 (#1183) and AC-952 (#1187), and guards AC-907 (#1169) and AC-915 (#1180). Local-dev mode from the inventory, AC-726 (#1132), and its test flake, AC-902 (#1173). Plans: AC-782 (#1168), AC-925 (#1179), AC-769 (#1171), AC-793 (#1172), AC-762 (#1176) and AC-901 (#1177: plan 24's goal and this row). Fixes: AC-910 (#1170), AC-844 (#1130), AC-936 (#1182). Ledger and policy: AC-913 (#1164), AC-855 (#1167), AC-898 (#1174), AC-920 (#1178), and AC-959 (#1189: the per-release file limit raised to 150, operator decision 2026-11-17). Developer setup: AC-954 (#1188, cargo-nextest in the Brewfile, operator decision 2026-11-17). Tagged v0.16.1: no `feat` in the release, so a patch (operator accepted the tag, 2026-11-17). | 24 pull requests: 23 on `dev` at the cut close (`690148cf`, 105 files, `semver.py release-budget`) plus this one. | No `--budget-acknowledged` and no break-glass. Every other pull request (port groups after #1181, further support helpers) waits until the promotion merges. | The test ports AC-735 to AC-737, by group in the following releases |
| **v0.17.0 — Rust test ports, guards, backup recovery and a KV-pool alert (Plane milestone v0.17.0)** | Written after the promotion, as a record of what shipped (operator decision, 2026-11-19): R7's "before work starts" was not met for this release, whose scope lived only in its batch index. Promoted inside policy 10's limits. Shipped between Releases 2 and 3; the later rows keep their numbers. Rust test platform ([plan 24](24-rust-test-platform.md)): port groups AC-955 (#1191), AC-945 (#1194), AC-941 (#1192), AC-967 (#1202), AC-962 (#1201) and AC-949 (#1186); support helpers AC-951 (#1195), AC-958 (#1190), AC-961 (#1196) and AC-950 (#1198); lane selection AC-969 (#1203); guard false greens AC-972 (#1204), AC-973 (#1205) and AC-974 (#1207). Proxmox backup recovery: AC-856 (#1193, #1206) and AC-975 (#1208). Observability: AC-999 (#1211). Fixes: AC-968 (#1199). Developer setup: AC-965 (#1200). Promoted by #1210 (AC-995), merged 2026-11-20. Tagged v0.17.0: three `feat` pull requests, so a minor. | 20 pull requests, 113 files (`semver.py release-budget --main-ref v0.16.1 --dev-ref v0.17.0`). | No `--budget-acknowledged` and no break-glass. | The test ports AC-735 to AC-737, by group in the following releases |
| **v0.17.1 — ledger records, review-pass rounds and two fixes (Plane milestone v0.17.1)** | Written after the promotion, as a record of what shipped; promoted inside policy 10's limits. Shipped between Releases 2 and 3; the later rows keep their numbers. Rust test platform guards AC-997 (#1212), AC-977 (#1213), AC-1029 (#1219) and AC-1095 (#1233); ledger records AC-1026 (#1214), AC-1027 (#1227), AC-1028 (#1229) and AC-1061 (#1230); docs AC-1024 (#1220, the v0.17.0 row), AC-1034 (#1226, review-pass rounds) and AC-1025 (#1218, dgx-spark certificate leaves plan); fixes AC-924 (#1221, console rotation refused unless the deployed commit is pinned) and AC-930 (#1217, step-ca probe error). Promoted by #1231 (AC-1030), merged 2026-11-26. Tagged v0.17.1: no `feat` pull request, so a patch. | 13 pull requests, 21 files (`semver.py release-budget --main-ref v0.17.0 --dev-ref v0.17.1`). | No `--budget-acknowledged` and no break-glass. | The v0.18.0 batch |
| **3 — Trust foundation and archives** | Archives, about 20 files (an archive moves the change directory and updates its spec): `pbs-thick-lvm-allocation-preflight` (2/2 done); `skynet-launch-containment` and `agentgateway-openrouter` once Release 1's runs pass. `production-internal-ca`: the remaining code (5) and its runs: 6.1 real renewal, 6.3 rotation drill, 6.5 alert drill, 7.1–7.3 backup and restore drill. `internal-dns-naming` sections 1–2 and 4 (~12). `pbs-vm-and-restore-gate` code (2–6) and runs 2.3–4.3. Part B, phases 5–6 | ~50 | DECISIONS: `internal-dns-naming` 1.1–1.4 naming values (operator); the PBS package-source choice (`pbs-vm-and-restore-gate/tasks.md:79`); authorising the 512 GiB disk (`:17`, task 3.2); a window for the rotation drill (`production-internal-ca` 6.3) | Gateway TLS (6.3), split-horizon DNS (7.x), personal keys 5.3, bench leaf, observability 6.3. The PBS restore receipt unblocks `estate-wide` 4.x, telemetry retention 4.1 and Plane 1.7 |
| **4 — Gateway observability** | `agentgateway-observability` sections 1–5 code (14–17; several are already on `dev` and only need ticks, e.g. 1.2, 1.3, 1.5). `agentgateway-mcp` 6.6 rate-limit flip (1, `ratelimit.tf`). `inference-gateway-agentgateway` 6.3 model TLS (≈4) | ~25 | Release 3's `production-internal-ca` 4.1/5.4/5.4a; dgx-spark vLLM HTTPS (PR 38) for 6.3; `agentgateway-mcp` 0.4 decisions G1–G6 | Personal keys (team marker), `observability-estate` 5.7/7.4 access-log source, `o11y-dashboard-accuracy` 3.4/3.5 |
| **5 — Personal inference keys** | `inference-personal-keys` sections 2–6 code (22–28). `agentgateway-observability` 2.3 lands here if Release 4 did not take it, because both edit key rendering in `config.yaml.j2` | ~30 | DECISION 0.2 (design Q1–Q5); verification runs 1.2–1.5; Release 4 merged | `agentgateway-mcp` close-out. Personal-keys 6.4 runs in production after this release's promotion |
| **6 — Delivery pipeline** | `service-deployment-workflow` remaining code (3–6). `add-dispatch-console` 7.8, 10.4, 10.4a (3–6). `add-github-actions-runners` code: mint task, clean-deploy and deregister playbooks, verify playbook, templates, docs (14–18) | ~30 | GitHub App re-grant for private repositories (`service-deployment-workflow` 2.5, blocked since 2026-10-14). OPA review stamp for `service-assess` (`add-dispatch-console` 10.4a). The skynet-repository tasks (SDW 3.4–3.6, 7.6). Choice of private repository (runners 7.1) | `add-ephemeral-github-runners` rollout; the console's dev → main gate 10.5 |
| **7 — Observability estate waves** | `estate-wide-observability-instrumentation` code (10–15). `observability-estate` code (3–8). `internal-dns-naming` section 6, production DNS. `recover-netbox-discovery` sections 1–2 (about half its ~15) | ~40 | Release 3's PBS restore receipt and the seven-day baselines (`estate-wide` 1.3; `o11y-signal-labeling-profiling-alerting` 5.3). The o11y root-disk growth decision (`estate-wide` 4.2). `recover-netbox-discovery` status conflict resolved (PROPOSED vs APPLY IN PROGRESS) | Telemetry retention (4.1), `o11y-signal-labeling-profiling-alerting` 5.5, gateway 7.x split-horizon |
| **8 — Plane and runners finish** | `deploy-plane-work-management` sections 3, 4 and 6 (Discord app), about 25. `add-ephemeral-github-runners` 8.2 and rollout runs. `recover-netbox-discovery` sections 3–5 | ~40 | Plane GitHub App creation (3.3); Discord bot settings (6.x); weft companion (5.4) | Archive of Plane, both runner changes and NetBox recovery |
| **9 — Inference benchmarking** | `inference-benchmarking` code (15–20), then its runs | ~25 | DECISION 0.2 and 5.1; bench VM and its client leaf (`production-internal-ca` 5.2); dgx-spark allow rule (0.3, 1.5) | Gateway 4.2 rate-limit figures (from bench 4.3), then the gateway change's close-out |

**Rides any release, when unblocked:**

| Work | Size | Note |
|---|---|---|
| weft #743 | 60 files | Reworked 2026-11-13 into a stack of five pull requests, the `add-weft-service` OpenSpec change first. Goes up as drafts for Joe's review; targets Release 4 (about 25 planned files, so room under R7's 90), or Release 3 if it has the room when the stack is approved |
| `shared-automation-helpers` | 60–80 files | **Not approved** (`tasks.md:3`: "Proposal awaiting operator approval — do not start"). If approved, one helper section per release, each ≤ 20 files. Sections 2 and 3 migrate 46 and 12 call sites, so each spans two releases |
| Rust test platform ports: AC-735 (BATS), AC-736 (static and subprocess Python tests), AC-737 (playbook tests), then AC-738 to AC-741 | Plan 24's phase table | After Release 2, which carries wave 1 (AC-872 to AC-879, AC-881). The release after v0.16.0 carries the port mechanism and the first group (see its release row); AC-735 to AC-737 continue by group in the following releases, and AC-739 to AC-741 after them, from Plane milestone v0.18.0; AC-738, the D6 decision, is done; a port over R7's plan budget is split by task group before it is scheduled. |
| `deploy-postiz-social-publishing` | 0 files | Only runs and decisions left, last touched 2026-09-05. Either schedule its production rollout runs after a promotion, or park the change by operator decision |
| `o11y-dashboard-accuracy`, `inference-telemetry-production`, `o11y-signal-labeling-profiling-alerting` | 0–2 files each | Runs only, waiting on Releases 3, 4 and 7. Each archives in the release after its last gate passes |
| Old pull requests into `main`: #467, #185, #184, #183, #182, #156 | 1–6 files each | `Promotion source` refuses them by design. Retarget each to `dev`, or close it; operator's call |

### Code weight (where the file budget goes)

| Change | Remaining code, est. distinct files | Source |
|---|---|---|
| `shared-automation-helpers` | 60–80 | scout; 46 login sites at `tasks.md:23` |
| `inference-personal-keys` | 22–28 | scout |
| `deploy-plane-work-management` | ~25 | scout |
| `inference-benchmarking` | 15–20 | scout |
| `agentgateway-observability` | 14–17 | scout |
| `add-github-actions-runners` | 14–18 | scout |
| `recover-netbox-discovery` | ~15 | scout; its tasks name no files |
| `internal-dns-naming` | ~12 | scout |
| `estate-wide-observability-instrumentation` | 10–15 | scout |
| all other changes | 0–9 each | scout |

All of these are estimates from the scouts' reading of `tasks.md` and `design.md`. Release
scope is re-sized from the real diff when each release is planned.

## Validation Criteria

| Check | Passes when |
|---|---|
| Gate exists | The guard refuses a merge into `dev` that would make 101 PRs, or 151 files when the merge adds a new path (a merge adding none passes the file limit, R5), unless `--budget-acknowledged` is passed (R10: only for the pull requests an operator approval names; the guard does not verify the approval), and the promotion check fails an over-limit promotion |
| Releases fit | Every promotion after Release 1 (v0.15.0, the carry-over release) is ≤ 100 PRs and ≤ 150 files, or goes over a limit only through R10's operator-approved break-glass, with the reason given in its release notes |
| Order holds | No release's code waits on a later release. A gate that slips moves its work down the table and pulls the next ready release forward. The order is not violated |
| Cadence | Promotions land days apart, not weeks |
| Runs follow | Each change's live gates run within the next release window after its code merges, and each finished change is archived with a Hindsight outcome retained |

## Security Considerations

- **No new credentials.** Phases 1–3 read git and the APIs the guard and CI already use.
  The backstop needs `contents: read`.
- **Operator merges stay operator merges.** Phases 1 and 3 touch release scripts and a workflow
  file. Plan 20's guard refusal for those paths stands, so a person merges them.
- **Smaller production changes.** Each `main`-bound promotion changes at most 150 files,
  which shortens rollback analysis when something regresses.
- **The 2026-12-11 deadline is a credential event.** Whatever is decided, the vLLM key copies
  in OpenBao (`direct_*`, `inference-gateway-agentgateway/tasks.md:653`) are part of it.

## Cross-references

- [10 — Release Policy](../architecture/10-release-policy.md): the rules this plan enforces
- [20 — Semantic versioning](20-semantic-versioning.md): numbering, tagging, release runs
- [dev merge guard](dev-merge-guard.md): intake gate location
- [16 — Plane work management](16-plane-work-management.md): cycles and modules for release planning
- OpenSpec store: `plan/development/openspec/changes/`, the source of every scope line above
- Root `AGENTS.md` → "Branch Workflow"

## Revision History

| Date | Change |
|---|---|
| 2026-11-10 | Initial plan: enforcement phases, iteration loop, eight-release roadmap from the 24 active OpenSpec changes and the open PR queue. |
| 2026-11-11 | The shared-key grace period moved to 2026-12-11 (site-config #183), recorded under Problem and in the release table. Review fixes: renumbered 22 → 23 (#998 took 22); Release 1 re-baselined as v0.15.0, the carry-over release (policy 10, R12, operator decision), after #1043 put `dev` at 661 files; intake reads git at the pinned base SHA, the transition is encoded once, and Phase 1's acceptance is pinned to fixed refs; disk citation corrected; task totals recounted on current `dev`. |
| 2026-11-12 | Part A built: phase 1 #1081, phase 2 #1093, phase 3 #1083, phase 4 this documentation. Intake reads git at the fetched `origin/dev`, verified against GitHub's live `dev` ref, not the pull request's `base.sha`: `base.sha` does not track `dev` (each of the 8 open pull requests that `gh pr list -L 8` returned was stale on 2026-11-12). Phase 2's acceptance follows. |
| 2026-11-12 | Release 1 shipped as v0.15.0 (#1112); the pull requests that missed the cut move to Release 2. Operator decision: Release 2 is the Rust test platform foundation, planned to R7's 90 files; old Releases 2–8 are now 3–9, and Part B moves with the trust foundation to Release 3. |
| 2026-11-13 | Release 2 widened by operator decision: Rust wave 1, small fixes and docs, and three carried pull requests join v0.16.0, over policy 10's limit; the merge guard gains --budget-acknowledged (AC-893) and the promotion merges through R10's break-glass. Release 3 is unchanged. |
| 2026-11-14 | Validation criteria: "Releases fit" admits R10's operator-approved break-glass with its reason, in place of "with no break-glass"; "Gate exists" names the guard's `--budget-acknowledged`. |
| 2026-11-17 | The per-release file limit is 150 (policy 10, operator decision 2026-11-17); R7's plan budget 112. |
| 2026-11-17 | Release row added for the release after v0.16.0: promoted inside the limits with R7 followed (operator decision, 2026-11-17), which supersedes the 2026-11-16 over-limit decision; the remaining Rust ports continue by group across releases. Releases 3 onward keep their numbers. |
| 2026-11-21 | Release row added for v0.17.0 after its promotion, as a record of what shipped (operator decision, 2026-11-19). |
| 2026-12-04 | Release row added for v0.17.1 after its promotion, as a record of what shipped. |
