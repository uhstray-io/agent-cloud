## 0. Owner decisions, branch and working ground

- [ ] 0.1 Get the owner's answers to design Open Questions 1 to 5 (purchase, CPU bin,
      placement, FileVault, slot sizing). Nothing below that spends money or touches
      the organisation's GitHub settings starts before 0.1.
- [ ] 0.2 Create or reuse one feature branch from `dev`, safely re-runnable:
      `git checkout dev && git pull && { git show-ref --verify --quiet
      refs/heads/feat/macos-github-runner && git checkout feat/macos-github-runner ||
      git checkout -b feat/macos-github-runner; }`, and confirm `make git-setup` has been
      run in the clone.
- [ ] 0.3 Read `add-github-actions-runners` and `add-windows-github-runner`. This change
      reuses their group, labels, credential helper and egress declaration and must not
      fork them.
- [ ] 0.4 Validation gate: the branch exists, the hooks path is `.githooks`, and
      `openspec validate add-macos-github-runner --store agent-cloud` passes.

## 1. Bootstrap the host and spike the unknowns

- [ ] 1.1 Write `platform/services/macos-runner/bootstrap/bootstrap.sh` (D7): idempotent,
      takes the management public key as its argument, enables Remote Login, installs the
      key, sets power settings, prints the hardware address. Place the Mac mini (wired,
      UPS), complete the three Setup Assistant screens, run the script, and record the
      exact screens in `platform/services/macos-runner/CLAUDE.md` as the one step that
      cannot be encoded without MDM.
- [ ] 1.2 Headless operation: install Tart and a vanilla VM through the first draft of the
      task 2.3 playbook, merged to `dev` and launched through its `(Dev)` template
      (`platform/semaphore/repositories.yml:45-47`), so the spike is re-runnable. Run the
      VM from a launchd service with no logged-in session, reboot the host (with FileVault
      per 0.1, using an authenticated restart if FileVault is on), and record whether the
      VM comes back without a human. Record the exact keychain handling that worked. This
      answer may reopen Open Question 4.
- [ ] 1.3 Softnet: from a VM on `--net-softnet`, attempt the secret store, the
      orchestrator, a hypervisor, another VM and the host (each must fail), then GitHub,
      the Rust distribution server, Homebrew and Apple's notarisation endpoint (each must
      succeed). Record what the reachable gateway forwards to.
- [ ] 1.4 Image: build a VM from Apple's IPSW with a vendored Cirrus Labs Packer template
      and the Tart plugin, then install an operator-downloaded Xcode 26 archive. Record the
      build time and image size. If IPSW automation fails, record why and fall back to the
      Cirrus Labs vanilla base (D5).
- [ ] 1.5 Just-in-time runner: mint one configuration on the orchestrator with the
      command the stock task mints with (`platform/lib/github_app_token.py jit-config`, the
      App key from the secret store on standard input, never an argument), from a spike
      play merged to `dev` and launched once through its `(Dev)` template, because
      production Semaphore runs only the `main` and `dev` records
      (`platform/semaphore/repositories.yml`). The stock task itself cannot serve the Mac
      until task 5.1. Start the runner in the spike VM with the configuration, dispatch a
      trivial job, and confirm the runner disappears from the group after the job; if it
      never ran a job, delete its record.
- [ ] 1.6 Confirm the third-VM limit: start a third macOS VM while two run, and record the
      error.
- [ ] 1.7 Validation gate: every unverified item in the design (headless reboot, Softnet
      reachability, IPSW build, JIT lifecycle, the two-VM limit) is resolved in `design.md`
      with recorded output, and spec scenario **"A runner accepts only one job"** is shown
      achievable (1.5).

## 2. Bring the host under automation

- [ ] 2.1 Declare the host in the private inventory as `macos_runner_svc`: address
      (allocated like every host: free in the inventory, silent to ICMP, outside the DHCP
      range), `ansible_connection: ssh`, the hardware facts (model, cores, memory, disk),
      the Tart licence tier and core count (D9), slots, per-slot VM size, the pinned
      macOS, Xcode (version and archive SHA-256), runner, Tart, Softnet and Packer
      versions, the labels (`uhstray-lan`; the runner adds `self-hosted`, `macOS`,
      `ARM64`), and membership of the parent group that carries the plane-wide vars and
      `firewall_deny_egress`.
- [ ] 2.2 Generate the per-service key (`generate-service-ssh-key.yml`), distribute it,
      prove key-only access with `verify-host-access.yml` (macOS branch), then
      `harden-ssh.yml` (macOS branch).
- [ ] 2.3 Add `platform/playbooks/configure-macos-runner-host.yml`: supervisor account,
      power settings (restart after power loss, no sleep), automatic software update
      policy (download only, install by playbook), Tart, Softnet and its helper, Packer
      with the Tart plugin, Python with the `cryptography` version the helper needs, all
      pinned and digest-checked.
- [ ] 2.4 Add a `pf` branch to `apply-firewall.yml` (or a macOS sibling sharing its rule
      planner and guards): inbound SSH from `firewall_ssh_cidrs` only, the shared
      `firewall_deny_egress` list for the host's traffic, anti-lockout ordering as on Linux.
- [ ] 2.5 Tests for the `pf` branch: one block per declared denial, none when empty, the
      broad-denial guard fires.
- [ ] 2.6 Run 2.3 and 2.4 from Semaphore, then re-run both unchanged.
- [ ] 2.7 Add `platform/playbooks/bootstrap-macos-host.yml` as the single entry point that
      chains 2.2 to 2.4 for a new or replacement host, and its Semaphore template.
- [ ] 2.8 Prove the bootstrap path is repeatable: Erase All Content and Settings on the
      host, then Setup Assistant, `bootstrap.sh` and `bootstrap-macos-host.yml` again, and
      confirm the host converges to the same state with no other step.
- [ ] 2.9 Validation gate: spec scenario **"Bootstrap access is withdrawn only after key
      access is proven"** (from `add-github-actions-runners`) holds for the macOS host,
      both 2.6 re-runs report no change, the 2.8 erase-and-rebuild converged with no extra
      step, and the host's reachable ports from the network
      are SSH from the declared ranges only.

## 3. Build the golden image as code

- [ ] 3.1 Check in the Packer template under
      `platform/services/macos-runner/deployment/image/` (vendored from Cirrus Labs'
      templates at a pinned commit, with their licence notice), parameterised by the
      declaration: macOS IPSW, Xcode archive path and digest, runner version and checksum.
- [ ] 3.2 The template sets a random account password generated per build (never the
      upstream default), installs the supervisor's public key, the Command Line Tools,
      Xcode, Homebrew, CMake, rustup without a toolchain, and the pinned runner verified
      against its published checksum; enables passwordless sudo for the job account (D8);
      disables automatic updates.
- [ ] 3.3 Add `platform/playbooks/build-macos-runner-image.yml`: verifies the Xcode
      archive's digest on the host first, runs `packer build` on the host, names the image
      by its inputs, and leaves the current image untouched on failure. With two slots
      declared, it first holds the second slot (D5): it removes any acknowledgement left by
      an earlier run, sets the hold, waits at most `macos_runner_max_job_minutes` plus 10
      minutes for the supervisor's acknowledgement that the slot holds no VM and no clone
      is in flight, refuses the build without one, and releases the hold and the
      acknowledgement in an `always` block. Add its Semaphore template.
- [ ] 3.4 Run the build against a test fixture declaration with a wrong Xcode digest
      (never by editing the real declaration), confirm it aborts before installing Xcode
      and the current image is unchanged. Keep the fixture as a regression test.
- [ ] 3.5 Validation gate: spec scenarios **"The image is rebuilt from code"** and **"An
      Xcode archive with the wrong digest aborts the build"** verified.

## 4. Deploy the supervisor

- [ ] 4.1 Write the supervisor under `platform/services/macos-runner/deployment/` (D3):
      per slot, clone the declared image to a unique name, boot headless on Softnet with
      the declared size, take the oldest stocked configuration (D4; discard any older than
      `github_runner_jit_max_age_minutes`, and wait for the next stock run when none is
      left), pass it to the runner in the VM over SSH standard input, wait for the runner to exit, stop and
      delete the VM, repeat. Delete the VM on every exit path, including a supervisor
      restart (on start, delete any VM it owns that is not in a live slot). Recycle a warm
      VM that has taken no job within `macos_runner_max_idle_minutes` (default 1200, D2):
      stop and delete it, and clone a fresh one; the stock template's prune deletes its
      offline runner record. Read the build hold (D5) before every clone: a held slot
      clones nothing, deletes its idle VM at once, and deletes a VM that holds a job once
      the job ends or reaches its deadline; a clone in flight when the hold appears is
      finished and deleted. Only then write the hold's acknowledgement, and start no clone
      in the slot while the hold is present.
- [ ] 4.2 Refuse a declaration with more than two slots, naming the licence limit.
- [ ] 4.3 Log each slot's VM name, runner name, job outcome and lifetime where the verify
      playbook can read them, and keep each slot's running runner name in a per-slot file
      in the supervisor's state directory for the stock task's macOS read (5.1). No
      credential in any log.
- [ ] 4.4 Run tasks 5.1 to 5.3 first: a slot starts a VM only from a stocked
      configuration, and on a fresh installation the host has none until 5.1's stock
      template runs; until this task starts the supervisor, that run fails on the host by
      design (5.1's status check). Add `platform/playbooks/deploy-macos-runner.yml`: render
      the supervisor's configuration and launchd service, start it, verify that exactly
      the declared number of slots (one or two; more is refused by 4.2) register.
- [ ] 4.5 Tests: the slot-limit refusal; the JIT configuration never appears in an
      argument position on the host or in the guest (the runner's command line inside the
      VM, read while a job runs), and is gone from the guest runner's environment once it
      has started, including in every wrapper process; a VM is deleted when the runner
      exits non-zero, when the supervisor is killed mid-job and restarted, and when a
      cancelled job leaves a wedged child process (the slot's deadline destroys the VM, D2);
      a failed slot recovers once its VM deletion succeeds; a listener update exit (code 3
      or 4) is relaunched with the same configuration and its job completes; an idle VM
      older than the idle bound (set low for the test) is deleted and replaced; a slot with
      an empty stock clones nothing and starts once a configuration arrives; a stocked
      configuration older than the maximum age is discarded, not started; a held slot (D5)
      deletes its idle VM, clones nothing while held, and clones a fresh VM once the hold
      is released; a hold set while a clone is in flight is acknowledged only after that
      clone's VM is deleted.
- [ ] 4.6 Validation gate: spec scenarios **"An over-limit declaration is refused"** and
      **"A cancelled job's machine is destroyed"** verified (4.5 plus a live cancellation).

## 5. Stock the host from the orchestrator

- [ ] 5.1 Stock the macOS host from the scheduled stock template
      (`stock-github-runner-jit.yml`, `add-ephemeral-github-runners` D3) with a play of its
      own, `hosts: macos_runner_svc`, beside the Linux play, so no play selects hosts of two
      operating systems. It selects the host on its `github_runner_lifecycle: ephemeral`
      declaration and includes the shared stock task, which mints with the plane's existing
      App key (no new App, D4) for the host's runner group and macOS labels. The task's
      host steps are Linux-only, so give the read and the write a macOS branch: the read
      uses GNU `find -printf` and one `current` file
      (`platform/playbooks/tasks/github-runner-jit-stock.yml:44-60`), so read the stock
      with commands the Mac has and the running names from 4.3's per-slot files; the write
      sets `root:root` (`:186-194`), so write as D4 says, creating the directory if absent.
      The Linux play's supervisor check requires `active` and `quarantine=no`
      (`stock-github-runner-jit.yml:76-108`); the macOS play instead requires the
      supervisor's launchd service running, and fails the run when a slot has been failed
      for more than an hour, the point at which D2 makes it an operator's to clear.
- [ ] 5.2 Tests for the macOS branch: the stock reaches the declared count and no more;
      each file's mode and owner; the prune deletes an offline, idle macOS record and
      keeps a stocked or running one; nothing the template writes to the host is the App
      key.
- [ ] 5.3 Converge the runner group with `manage-github-runner-group.yml` (unchanged
      access list) and record the group id the stock template mints with.
- [ ] 5.4 Give `deploy-macos-runner.yml` a leave path for a host no longer declared
      `ephemeral`. It runs only when the host is not declared `ephemeral` and the
      supervisor's launchd service is still installed, as the Linux guard does
      (`platform/playbooks/tasks/github-runner-lifecycle.yml:48`, and `:111` for its
      stop), so a second run on a Mac that has already left sets no hold and waits for
      nothing. The order differs from the Linux path, which stops its supervisor first,
      then drains the runner (`:107-111`, then `:125-138`). On macOS only a running
      supervisor writes a hold's acknowledgement, so this path sets the holds and waits
      for every acknowledgement before it stops the supervisor. First it creates the
      state directory if it is absent, removes any acknowledgement left by an earlier
      run, as D5 does, then sets the hold on every slot. If the supervisor's service is
      installed but not running, because an earlier leave run stopped and disabled it and
      then failed at the prune or the removal, the path re-enables and starts it once the
      holds are set. The supervisor then deletes any VM it owns that is not in a live
      slot, clones nothing under the hold and writes the acknowledgements (task 4.1), so
      the wait ends without waiting out the bound. The path then waits for each slot's
      acknowledgement, bounded as the build is (`macos_runner_max_job_minutes` plus 10
      minutes), so a running job finishes and every slot's VM is deleted. Without every
      acknowledgement in time, it stops before the stop. Then it stops and disables the
      supervisor; includes the stock task with `grs_prune_only: true` to delete the
      host's runner records, now all offline, as the Linux path does (`:166-169`); and
      removes, in this order, the stock and the supervisor's state directory, then the
      launchd service, then the supervisor's script and configuration. Removing the state
      directory also removes every hold and acknowledgement in it, as the Linux path
      removes its `_grl_state` directory (`:171-180`, `:179`). The order differs from the
      Linux loop, which removes its unit first (`:176`): here the service is the guard,
      so it goes only after the state, and a run that fails before it re-enters with a
      supervisor it can start, while one that fails after it leaves only an inert script
      and configuration, which the next deploy overwrites. An `always` block releases
      every hold and acknowledgement this path sets whenever the path stops before it
      removes the state directory, whether because an acknowledgement is missing in time
      or because a later step fails, and whether or not the supervisor is still running,
      and it stops and disables again a supervisor this path started, so a failed run
      leaves the host as it found it. After the stop the release is harmless, since a
      later run sets the holds again. So a failed leave path leaves no slot held for the
      redeploy in 5.5; a cancelled or killed task runs no `always` block, as for the
      build in 3.3. Under `--check` the path sets no hold, starts nothing and waits for
      nothing, as the Linux path skips in check mode (`:55`, `:158`); it reports whether
      the guard holds and the steps it would take. The playbook defines the OpenBao and
      App variables the stock task reads, as
      `platform/playbooks/deploy-github-runner.yml:56-73` does. The stock template cannot
      do this: it ends every host that is not `ephemeral` before its prune
      (`platform/playbooks/stock-github-runner-jit.yml:50-52`).
- [ ] 5.5 Validation gate, and the one proof of the 5.4 leave path, before the host
      serves any repository's work: spec scenario **"Withdrawing the macOS host stops only
      macOS"** (remove the host's ephemeral declaration and run the leave path, confirm no
      macOS runner starts while a Linux job still runs, then restore the declaration and
      redeploy, and confirm that no hold or acknowledgement is left and the declared slots
      register) verified. The same withdrawal also proves the leave path's other exits,
      in this order: a first run made to fail after the holds are set leaves no hold, no
      acknowledgement and the supervisor running as it found it; a second run made to
      fail at the prune, after it has stopped and disabled the supervisor, leaves a
      half-left host, and a rerun completes; and one more run on the host that has left
      sets no hold and changes nothing.

## 6. Prove it with real work

- [ ] 6.1 Extend the smoke workflow with a macOS job naming
      `[self-hosted, macos, arm64, uhstray-lan]` that: prints the runner and VM names;
      asserts the platform interior and the host are unreachable; searches the VM for the
      App key; writes a file, starts a background process, creates a keychain and deletes
      an application. Run it twice with one slot declared (the other disabled by
      declaration, D2), so that both runs use the same slot; the second run asserts all
      four are gone or restored, and that its VM name differs from the first run's, and
      the verify step confirms the first run's VM no longer exists on the host. Before
      relying on the check, run the same pair in the 4.5 test harness with the slot's VM
      deletion stubbed out, so the second job reuses the first job's VM, and confirm the
      check fails.
- [ ] 6.2 On a `zerds` branch, set `runs-on` to the `MACOS_RUNNER` pattern (D10) with the
      self-hosted default, and run `ci.yml` (lint and test, release feature set) and
      `warm-cache.yml` `macos`.
- [ ] 6.3 Run a `release.yml` dry run (platforms `macos`), signing and notarisation
      included if the secrets are configured. Record each step's time against hosted, and
      the VM's peak memory and disk.
- [ ] 6.4 Build a second image with a changed input, smoke it in one slot, promote it by
      declaration, and confirm the other slot picks it up on its next VM. Run that build
      with both slots serving and confirm the hold (D5): the second slot's VM is deleted
      and the hold acknowledged before Packer starts, the slot clones nothing during the build, and it clones a fresh
      VM after it. Then start a build while the held slot runs a job that outlasts the
      wait (the wait set low for the test) and confirm the build is refused before Packer
      starts and the hold is released.
- [ ] 6.5 Set `MACOS_RUNNER` to `["macos-15"]` on the branch and confirm the same jobs pass
      hosted with no other edit.
- [ ] 6.6 Validation gate: spec scenarios **"A macOS job cannot see the previous job's
      machine"** (6.1), **"Administration inside the VM does not reach the host"** (6.1),
      **"The platform interior is unreachable from a macOS job"**, **"Build egress from a
      macOS job still works"** (6.2, 6.3), **"A third job queues"** (three jobs dispatched
      at once), **"An image build holds a slot for its own machine"** (6.4) and
      **"Switching to hosted runners is one change"** (6.5) verified with
      recorded run output.

## 7. Verification, operations and documentation

- [ ] 7.1 Add `verify-macos-runner.yml`: exactly the declared number of slots registered,
      each idle or busy, the stock level, the App key absent from the host, image
      age and inputs, runner version against the 30-day window and any upstream release older than 14 days
      that the image does not carry yet, Tart licence core total
      against the free tier (warn at 80, D9), FileVault and power settings as declared.
- [ ] 7.2 Add the image rebuild as a scheduled Semaphore template (with no more than 21
      days between runs, and within 14 days of each runner release, D5), the Xcode and
      macOS release check in `verify-macos-runner.yml`, and the "bump macOS or Xcode"
      operation with its acceptance criteria (D5), and a host
      update playbook that drains the slots before installing macOS updates.
- [ ] 7.3 Record queue time and slot utilisation over the first month; revisit slot size
      and the second-host question with the numbers.
- [ ] 7.4 Write `platform/services/macos-runner/CLAUDE.md` and `context/`: the first-boot
      exception, the slot model, the isolation table (D8, including what does not hold),
      the credential flow, the image rollout, the fallback, and gotchas from phases 1 to 6.
- [ ] 7.5 Update root `AGENTS.md` (new playbooks),
      `README.md`, and the plane's label contract in
      `platform/services/github-runner/CLAUDE.md` so the three operating systems are
      documented in one place.
- [ ] 7.6 Ask the user before opening the `zerds` pull request (user-gated, like every
      PR); on approval, open the one that makes the self-hosted macOS runner the default
      via `vars.MACOS_RUNNER`.
- [ ] 7.7 Validation gate: spec scenarios **"Verification confirms a healthy plane"**,
      **"Verification detects a runner that is registered but not online"** (stop the
      supervisor) and **"A job cannot read the application key"** hold for the macOS
      member, the last verified with the recorded output of 6.1 and 7.1.

## 8. Review and promotion

- [ ] 8.1 Run the full local gate: ruff, shellcheck, ansible-lint, yamllint, pytest, BATS.
- [ ] 8.2 Run the mandatory pre-push audit as its own step, then trufflehog.
- [ ] 8.3 Run `/simplify` and `/security-review` over the branch diff.
- [ ] 8.4 Commit; ask before pushing (user-gated), then push.
- [ ] 8.5 Ask before opening the PR into `dev` (user-gated). On approval, open it, wait for
      CodeRabbit and every check, and address findings.
- [ ] 8.6 Ask before merging it (a separate approval: opening a PR does not authorize its
      merge). On approval, and only with every required check passing on the final PR head
      (after the last fix), merge with a merge commit through `scripts/merge-when-green.py`.
- [ ] 8.7 Ask before the `dev` to `main` promotion (user-gated). On approval, open it, wait
      for CodeRabbit and every required check to complete and pass, and address findings.
- [ ] 8.8 Ask before merging the promotion (a separate approval). On approval, and only with
      every required check passing on the final PR head, merge with a merge commit.
- [ ] 8.9 Archive and retain one Hindsight memory into `agent-cloud-750a33b9`: the outcome
      labelled worked / dead end / corrected, the headless-reboot answer, the measured
      release time, and any constraint found the hard way.
- [ ] 8.10 Validation gate: the change is on `main`, the declared slots are serving work per
      verification, and spec scenario **"The running version does not drift"** holds in
      the sense the image cadence gives it: every running VM reports the runner version
      declared for its image.
