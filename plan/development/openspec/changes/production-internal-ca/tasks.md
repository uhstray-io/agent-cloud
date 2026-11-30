# Tasks: a production internal CA

Every task is safe to re-run: detect the state it would produce first, and converge or
skip when it already holds. Live work goes through Semaphore templates, never a shell on a
host. Push, pull requests and merges happen only when Joe authorizes each one.

## 0. Branch and decisions
- [ ] 0.1 Feature branch from `dev` (`feat/production-internal-ca`) in its own worktree
      2026-10-02: PARTIAL — no branch of that name exists on origin; the change landed
      through separate scoped branches per increment, each based on `dev` and merged by pull request
      (#349, #352, #354, #359, #363, #367-#373, #376); remaining: amend this task to that
      practice, or record why the single branch was not used
- [x] 0.2 Confirm the open questions with Joe, or record that the design's defaults apply:
      the dgx-spark handoff channel (1), offline root (2), mutual TLS towards vLLM (3), the
      production internal zone name (4). Answered 2026-09-28: signed through a template,
      root online, mutual TLS towards vLLM, a zone under `.internal` declared in site-config (design "Decisions recorded
      2026-09-28")
- [x] 0.3 Validation gate: `openspec validate production-internal-ca` passes and the
      answers are written into `design.md` as dated amendments; this phase proves no spec
      scenario on its own and gates phase 1 (valid with `--strict` 2026-09-29)

## 1. CA host
- [ ] 1.1 site-config: declare the VM in `proxmox/vm-specs.yml` (template sizing unless
      `vm-rightsize` says otherwise; next free vmid checked against the live cluster and
      the ledger, not assumed) and a `step_ca_svc` group in `inventory/production.yml`
      with `service_name: step-ca`, `monorepo_deploy_path:
      platform/services/step-ca/deployment`, `container_engine: podman`,
      `stepca_bind: 127.0.0.1`, `stepca_init_acme: "false"`, a production `stepca_name`,
      and the firewall variables of task 3.1. Sync the Semaphore inventory record
      2026-10-02: PARTIAL — site-config#40 declared the VM in `proxmox/vm-specs.yml` and
      `inventory/production.yml` at the template sizing (two cores, 2 GB, 20G), vmid 221 as
      the first free id in the live cluster's listing (Semaphore task 1732); #49 added the
      first-boot settings (loopback bind, ACME off, production `stepca_name`) and #42 the
      firewall variables. Semaphore's inventory carries them: Deploy step-ca (Dev) 1989 and
      1990 passed the production assertions that refuse a run without them. Remaining: the
      vmid check against the ledger is not recorded
- [x] 1.2 Workflow steps `lookup-inventory` and `validate-address` (the address reserved
      in NetBox before provisioning, or the reason it could not be recorded as the
      agentgateway change did). 2026-09-28: address reserved in NetBox (Semaphore task
      1734, reserve mode) and the NetBox VM records created: Lookup Service Inventory
      1741/1742 and Validate Address Free 1749/1750, for the DNS and CA hosts
- [x] 1.3 Workflow steps `provision-vm`, `cloud-init`, `ssh-keys` (Generate Service SSH
      Key, Distribute SSH Keys), `ssh-key-backup` (Back Up Service SSH Key),
      `access-harden` (Verify Host Access, then Harden SSH). 2026-09-28/29, for the DNS
      and CA hosts as pairs: provision 1753/1755, key generate 1763/1764, backup
      1767/1768, Verify Host Access 1769/1770, distribute 1807/1808, Harden SSH 1811/1812
      (targets read back from Semaphore 2026-09-29)
- [x] 1.4 Validation gate: key-only SSH to the CA host works from the controller and from a
      workstation and password authentication is refused (2026-09-29: Harden SSH 1812 on the CA
      host passed its password-rejection probe; Joe's workstation key-only login confirmed); this is the precondition for
      scenario "Deploy converges and keeps the root"

## 2. Deploy step-ca to production
- [x] 2.1 `deploy-step-ca.yml`: create the issuing provisioners idempotently (read the
      provisioner list first; add only what is missing), one per profile or one with
      per-profile templates as task 4.4 decides; their passwords are new `random` entries
      in `_secret_definitions` (`secret/services/step-ca`), so manage-secrets generates
      them once and reuses them; maximum and default lifetime from a new
      `stepca_leaf_dur` (default `720h`). Keep the `admin` provisioner's local behaviour
      unchanged; make Phase 2.5's lifetime raise report `changed` only when the value
      actually differs. Done 2026-09-29: two JWK provisioners (`issuer-server`,
      `issuer-client`; decision 4.4 of 2026-09-29), planned from the provisioner list and
      added or updated only on a difference; the CLI sequence was checked against a
      throwaway step-ca 0.30.2 container (add of an existing name fails, so the list
      decides). Tests: `platform/tests/test_step_ca_deploy.py`
- [x] 2.2 Production parameters flow through the existing `env.j2` variables (bind,
      name, DNS names, ACME switch); add a parameter only where one is missing. Confirm the
      ACME provisioner is absent after first boot with `stepca_init_acme: "false"`.
      2026-09-29: Phase 1 refuses a production run without `stepca_name`, `stepca_dns_names`,
      `stepca_init_acme: "false"` and a loopback bind; Phase 3 asserts no ACME provisioner and
      the loopback publish (the image's `entrypoint.sh:80` enables ACME only for the literal
      `"true"`). Confirmed after first boot 2026-09-29: runs 1989 and 1990 passed the
      no-ACME assertion on the production CA
- [x] 2.3 `clean-deploy-step-ca.yml`: refuse unless `-e confirm_ca_reset=<inventory
      hostname>` names the target, following `destroy-vm.yml`'s `confirm_destroy`
      assertion; update `templates-local.yml`'s `Clean Deploy step-ca (Local)` and any
      make target that calls the playbook to pass it. Done 2026-09-29 (no make target calls
      it); the refusal is tested with no, a wrong and the right confirmation
- [x] 2.4 `platform/semaphore/templates.yml`: a `Deploy step-ca` template (production
      inventory, `main`) and its generated `(Dev)` variant; no production clean-deploy
      template; run `setup-templates.yml`. Amended 2026-09-29 (Joe): a production
      `Clean Deploy step-ca` template is added too, guarded by a required `confirm_ca_reset`
      survey with no default, so the reset refusal is proven in production. Both are declared
      as dev-bound `(Dev)` templates (`repository: agent-cloud dev`) with no main-bound twin
      until promotion, because main's playbooks lack the guards (review of #349). Published
      2026-09-29 through the scoped Dev publisher: `Deploy step-ca (Dev)` (publisher tasks
      1966 dry run, 1967) and `Clean Deploy step-ca (Dev)` (1968 dry run, 1969), bindings read
      back
- [ ] 2.4a `platform/semaphore/templates.yml`: a signing template for dgx-spark's vLLM
      request (decision 1 of 2026-09-28), with a Dev variant; it refuses a SAN that is not
      in the declared vLLM leaf and returns the certificate and bundle through the channel
      agreed with the dgx-spark session
      2026-11-28: superseded by the design's decisions of 2026-11-21 (lead paragraph); not to be
      built. Issuance on the nodes is planned in tasks group 10.
- [x] 2.5 BATS: the provisioner step is idempotent in shape (reads before it adds), the
      reset refuses without confirmation, production inventory values render the loopback
      bind and ACME off. Done 2026-09-29 as pytest (`test_step_ca_deploy.py`, 17 cases,
      mutation-checked): the lifted tasks run against a stub host
- [x] 2.6 Run `Deploy step-ca (Dev)` twice; record the root fingerprint after each run.
      2026-09-29: dry run 1970 clean. Run 1971 created the root, raised the admin lifetime
      and failed at the issuer add (docs/MISTAKES.md 10.17, occurrence 2; fixed in #352).
      Run 1989 added both issuers, applied the pending reload and passed every production
      assertion; run 1990 changed nothing (no add, no reload). The root fingerprint printed
      by 1989 and 1990 is identical; its value is kept in site-config, not here. The three
      secrets were backed up to site-config (task 1992)
- [x] 2.7 Validation gate: scenarios "Deploy converges and keeps the root" and "Reset
      without confirmation is refused". 2026-09-29: the first by runs 1989/1990 (same
      fingerprint, second run a no-op); the second by `Clean Deploy step-ca (Dev)` dry run
      1993 with a wrong hostname, which refused at its first task and never reached the
      destroy play, so the root is unchanged, plus `test_step_ca_deploy.py`

## 3. Firewall
- [x] 3.1 site-config: `firewall_ssh_cidrs` and `firewall_controller_cidr` for the CA
      host, no `firewall_allow_rules`, and `firewall_detect_ports: false` (the API publishes
      on loopback only). Declared 2026-09-28 (site-config #42)
      2026-10-02: done — site-config#42 (merged 2026-09-29) gives the CA host
      `firewall_detect_ports: false`, `firewall_controller_cidr` and an empty
      `firewall_allow_rules`; `firewall_ssh_cidrs` is inherited from the `agent_cloud` group
      variables, as on every host. Applied by Apply Firewall (Dev) 1814, 1817, 1819, 2069 and
      2071
- [ ] 3.2 Workflow steps `fw-assess` (Snapshot Firewall) and `fw-harden` (Apply Firewall)
      2026-10-02: PARTIAL — `fw-harden` ran on the CA host: Apply Firewall (Dev) 1814, 1817
      and 1819 (2026-09-29), 2069 and 2071 (2026-09-30); remaining: `fw-assess`, because
      Snapshot Firewall has not run on the CA host
- [ ] 3.3 Workflow step `systemd-enablement` (Verify Service Persistence) and a reboot of the
      CA host through the supported path, then `service-validate`
      2026-10-02: PARTIAL — `systemd-enablement` ran on the CA host: Verify Service
      Persistence (Dev) 2073; remaining: the reboot and `service-validate`. The supported
      reboot path (Reboot Host (Dev), Probe Reachability (Dev)) is being built on branch
      `feat/reboot-and-reach-probe` and is not on `dev`
- [ ] 3.4 Validation gate: scenarios "A LAN host cannot reach the CA API" and "Only the
      declared sources reach SSH", checked from a LAN host that is not the controller
      2026-10-02: not started — the firewall these scenarios test is applied (task 3.2), but
      no check from a LAN host other than the controller is recorded

## 4. Cross-host issuance and root distribution
- [ ] 4.1 Evolve `tasks/mint-internal-cert.yml`: new optional `_mint_ca_host` (default:
      the play host), `_mint_name`, `_mint_profile`, `_mint_sans`; key and request
      generated on the consumer with `openssl` (asserted present); request copied to the
      CA host and signed there with `step ca sign` via `delegate_to`; certificate written
      back on the consumer into a new serial-named subdirectory and a `current` symlink
      swapped in one rename; the previous subdirectory kept until the next success. The
      existing wildcard interface keeps working for `deploy-caddy.yml`. 2026-09-30: built as
      `tasks/issue-internal-leaf.yml`, entered through `mint-internal-cert.yml` when `_mint_name`
      is set (the wildcard path unchanged otherwise). `_mint_profile` and `_mint_sans` were not
      added: both come from the leaf's declaration, so a caller cannot ask for more than it
      declares. A leaf with a current certificate is kept unless `_mint_reissue` (renewal is
      group 6). Proven end to end on a throwaway step-ca 0.30.2: client-only key usage, the
      declared SANs, leaf plus intermediate, `openssl verify -purpose sslclient` OK and
      `sslserver` refused, no key file left in the CA container. Open: 4.6
      2026-10-02: PARTIAL — the cross-host path is proven in production: task 4.7 (issue
      2166, inspect 2249) and the edge leaves of task 5.2 (Issue Internal Leaf (Dev) 2431,
      2433, 2435), each key made on its consumer and nothing left in the CA container;
      remaining: the wildcard path through `deploy-caddy.yml` itself (task 4.6 proved it at
      task level only), and a dated design amendment for dropping `_mint_profile` and
      `_mint_sans`
- [x] 4.2 Declared-name guard: the task refuses any SAN not in the consumer's declared leaf
      (site-config list, decision 4) and any name outside `<site>.<zone>` (amendment
      2026-09-29), before
      anything reaches the CA; the existing hostname-character assertion stays. 2026-09-30:
      the leaf is looked up by name in `internal_leaves` and must be declared once, for this
      host, with a server or client profile, an absolute directory, and plain SANs under
      `<dns_site>.<dns_zone>`; the same rule as the CA's name policy
      2026-10-02: done — on `dev`, `tasks/issue-internal-leaf.yml` asserts the declaration
      before its first step that reaches the CA, and the SANs come only from the declaration,
      so a caller cannot add one; the wildcard path keeps its hostname-character assertion
      (`mint-internal-cert.yml`, "Refuse an extra SAN outside hostname characters").
      `test_issue_internal_leaf.py` covers 13 refused declarations, each with nothing sent
      to the CA
- [x] 4.3 Evolve `tasks/distribute-ca-root.yml`: optional `_ca_host`; root and intermediate
      read from the CA container on that host, bundle written 0644 on the consumer into
      the mounted certificate directory. 2026-09-30: one path for every case, the local
      single host included: the root and intermediate are read with `exec cat` on `_ca_host`
      (default the play host, through `delegate_to`, also under `--check`), refused unless two
      certificates come back, and written by `copy` (0644, changed only when the bundle
      differs; it was changed on every run before) to `<dir>/certs/step-ca-bundle.crt` or an
      exact `_ca_bundle_dest`. `platform/tests/test_distribute_ca_root.py`; proven against a
      throwaway step-ca 0.30.2: the bundle's root matches the CA's fingerprint and the
      intermediate chains to it
      2026-10-02: done — on `dev` (#367); one correction to the note above: since b5aa6184
      the bundle is rewritten in place (`cat >`, then `chmod 0644`), not by `copy`, and still
      only when it differs. Its production consumers are the gateway (#376) and Caddy (#377,
      open), recorded under task 5.2
- [ ] 4.4 Profiles: issue one server and one client test leaf in local-dev, inspect their
      extended key usage, and settle decision 5's mechanism (separate provisioners or
      x509 templates) and whether the CA can also enforce a name policy; record the result
      in `design.md`. 2026-09-30: measured on a throwaway step-ca 0.30.2 and recorded
      (design, "Findings 2026-09-30"): a template per issuer, now set and planned by
      `deploy-step-ca.yml` and asserted on the running CA in Phase 3; a CA-side name policy
      at authority level from the exact declared SANs (decided by Joe 2026-09-30), written,
      reload-checked and asserted by `deploy-step-ca.yml`. Open: the
      local-dev server and client test leaves, which need task 4.1's issuance path
      2026-10-02: PARTIAL — in production, Issue Internal Leaf (Dev) issued a server leaf
      (`agw-server`, 2431) and two client leaves (`agw-verifier` 2433, `caddy` 2435), and the
      inspections 2432, 2434 and 2436 found the extended key usage of each profile; remaining:
      the local-dev server and client test leaves this task names
- [ ] 4.5 BATS: no task step reads, copies or templates the consumer's key onto the CA host
      or the controller; the name guard is scoped to the issuance task; the symlink swap
      is a single rename; each assertion mutated once to watch it go red. 2026-09-30: as
      pytest, `platform/tests/test_issue_internal_leaf.py`, against a stub engine that keeps
      what the CA host receives (password line and request, never a key)
      2026-10-02: PARTIAL — on `dev`, the tests prove the CA host receives no key (the stub
      keeps what crossed: password line and request) and that exactly one step is delegated;
      remaining: an assertion that no step fetches the key to the controller, one that the
      name guard lives only in the issuance task, one that the `current` swap is a single
      rename, and a record of each assertion's mutation (#363 states this only for the
      change as a whole)
- [ ] 4.6 Local-dev regression: `Deploy Caddy (Local)` and `make local-bootstrap` still serve
      the wildcard, and every local consumer of the bundle still verifies the IdP. 2026-09-30, task level (decided
      with Joe): from `dev` at a8644078, against the live local step-ca, the reworked
      `mint-internal-cert.yml` wildcard path minted `*.agent-cloud.test`, the apex and
      `*.inference.agent-cloud.test`, which verify against the bundle the reworked
      `distribute-ca-root.yml` wrote; that bundle is byte-identical to the one postiz's local
      deploy holds, and TLS to the local IdP verifies with it. The full run through local
      Semaphore waits for the next local-dev refresh from `dev`, because local Semaphore runs
      the main checkout, which another session holds on an older branch
- [x] 4.7 Production proof with a throwaway leaf declared on the gateway host: issue it
      through a Semaphore run, check where its key exists, then remove the declaration and
      the files. Done 2026-09-30 to 2026-10-01, every step through `Issue Internal Leaf (Dev)` or
      `Deploy step-ca (Dev)`, with a dry run before each real one:
      - **Declared:** site-config#56 declared the `probe` client leaf. Task 2150 installed the
        CA name policy holding exactly its one SAN.
      - **Issued:** task 2166. The task output holds no key and no issuer password.
      - **Inspected:** tasks 2248 (dry run) and 2249 (real). Same serial as task 2166. The
        certificate verifies as a client and not as a server. The key is mode 0600 on the
        gateway host and matches the certificate. The issuance left nothing in the CA
        container, so the key exists only on the consumer.
      - **Files removed:** task 2251. Dry run 2252 then reported nothing left to remove.
      - **Declaration removed:** site-config#57. Its review found that an empty
        `internal_leaves` removed the CA's name policy, and step-ca 0.30.2 then issues any name
        (MISTAKES 10.20). Fixed in #371: with no leaf declared, the CA allows only
        `no-leaf-declared.invalid`.
      - **Policy closed:** task 2268 applied it; the reload was checked, Phase 3 asserted it,
        and the root fingerprint is unchanged. Dry run 2269 plans no further change.
- [ ] 4.8 Validation gate: scenarios "The private key never leaves the consumer", "An
      undeclared name is refused", "Local-dev issuance is unchanged in effect", "A server
      leaf is refused as a client" and "Bundles match across consumers"

## 5. Consumers
- [x] 5.1 Establish which compose file production Caddy runs from (`caddy_compose_dir` in
      inventory versus the monorepo's `compose.yml`) and add a read-only certificate
      directory mount to that file as code; redeploy Caddy through Semaphore
      2026-10-02: done — `Mount Caddy Certs (Dev)` (#373): its dry run 2414 read the running
      container's compose labels and established that production Caddy runs from the
      `compose.yml` of its flat compose project in `caddy_compose_dir`, not the monorepo's
      file; run 2415 added the read-only `/etc/caddy/certs` directory mount to that file and
      recreated Caddy through Semaphore; run 2416 changed nothing
- [ ] 5.2 Declare and issue the gateway server leaf and the three allowlisted client
      leaves of design decision 4 (`caddy` on the Caddy host, `agw-verifier` on the
      gateway host, `bench` on the benchmark VM once that host exists), each key generated
      on its own host through the same CSR flow; distribute the bundle to each
      consumer. The gateway's certificate directory is mounted as a directory in
      production and in the local overlay (replacing the single-file bundle mount), and
      its key is readable by the container's non-root user
      2026-10-02: PARTIAL — site-config#58 declared `agw-server` (server) and the
      `agw-verifier` and `caddy` client leaves; Deploy step-ca (Dev) 2427 set the CA's name
      policy to their six SANs (closed with none declared since 2268, #371). Issue Internal
      Leaf (Dev) issued each with its key made on its own host, and the inspections found the
      profile's key usage, the key 0600 and matching, and nothing left in the CA container:
      `agw-server` 2431/2432, `agw-verifier` 2433/2434, `caddy` 2435/2436. #376 (merged)
      mounts the gateway's whole `./certs` directory in the production TLS overlay and the
      local overlay, and makes the 0600 key readable by the image's non-root user (rootless
      `userns keep-id`; local-dev's `user:`). Remaining: `bench` (its VM does not exist), the
      bundle on the gateway (distributed by the deploy once `agw_listener_tls` is on; not
      run yet) and on Caddy (#377, open)
- [ ] 5.3 Hand the issued files to the companion change and nothing more: its task 6.1
      owns the gateway listeners' TLS, the client allowlist rule and its render guard, and
      its task 6.2 owns Caddy's transport. Here, confirm each consumer's leaf and key sit
      at `current/` in the directory its container mounts, with the key readable by the
      container's user, and record each leaf's reload action in the site-config
      declaration: none for `agw-verifier` and `bench` (their users open the files per
      call), `caddy reload --force` for `caddy` if task 5.1 found a directory mount and the
      container restart otherwise, and the gateway server leaf's action from task 6.3
      2026-10-02: PARTIAL — site-config#58 records each declared leaf's reload action: none
      for `agw-verifier`, `caddy reload --force` for `caddy` (task 5.1 found a directory
      mount), and restart for `agw-server` until task 6.3 measures the file watch; the
      `caddy` leaf directory sits under the directory run 2415 mounted. Remaining: confirm on
      each running container that `current/` is visible and its key readable by the
      container's user (the gateway mounts its directory only once listener TLS is
      deployed), and `bench`
- [ ] 5.4 dgx-spark handoff, per open question 1's answer: the vLLM server leaf and the
      bundle delivered through the agreed channel, with the SAN the gateway's model
      `tls.hostname` will use and the flags dgx-spark owns (`--ssl-certfile`,
      `--ssl-keyfile`, `--enable-ssl-refresh`, and for mutual TLS `--ssl-cert-reqs` with
      `--ssl-ca-certs` set to the internal root); nothing on the nodes is changed from here
      2026-11-28: to be delivered by issuance on the nodes and the reply of tasks 10.5 and 10.6,
      not through a channel.
- [ ] 5.4a The `agw-upstream` client leaf on the gateway host (decision 3 of 2026-09-28),
      issued like `agw-verifier`; rendered into the model's `tls.cert`/`tls.key`.
      unverified: whether agentgateway v1.5.0 reloads model-side TLS files on change;
      record it from the local drill and choose reload or restart in the renewal action
      2026-11-28: to be issued by launch 5 of the launch list recorded 2026-11-28 in design.md;
      task 10.11 is to extend the drill to record what a started and a restarted gateway
      presents, and launch 10 waits on it.
- [ ] 5.5 Validation gate: scenario "A client leaf authenticates"; the gateway-side
      scenarios (no client certificate refused, another client leaf refused, allowlisted
      verifier served, undeclared entry refused at render) are proven by the companion's
      task 6.4

## 6. Renewal and expiry alerting
- [ ] 6.0 Extract the conformance collector's inline Loki push
      (`collect-service-conformance.yml:271-285`) into `platform/playbooks/tasks/push-loki-lines.yml`,
      whose inputs are the Loki URL and the streams, and whose caller decides whether a
      failed push fails the run (the collector keeps its `failed_when: false`); switch the
      collector to it in the same change; BATS asserts the collector includes the task and
      carries no inline push. The renewal run, the personal-key reconcile and the benchmark
      results all push through it
      2026-10-03: CODE LANDED (PR #383) — `tasks/push-loki-lines.yml` exists; the collector
      includes it with `push_loki_must_succeed: false` and carries no inline push, asserted in
      pytest rather than BATS (`platform/tests/test_push_loki_lines.py`,
      `test_collector_includes_the_shared_push_task`, `test_collector_carries_no_inline_loki_push`).
      `renew-internal-certs.yml` pushes through it. Not ticked: the personal-key reconcile and
      the benchmark results are not checked here
- [ ] 6.1 `renew-internal-certs.yml`: for every declared leaf, read the current
      certificate's expiry on the consumer; when any leaf on a consumer host has less than
      a third of its lifetime left, re-issue every declared leaf on that host through task
      4.1, then run that host's reload action once (design decision 8). Prove each renewed
      leaf in use: a server leaf by connecting to the consumer's serving listener and
      failing on a serial mismatch; `agw-verifier` and `bench` by one request through the
      gateway probe path (`inference-gateway-agentgateway` task 6.1a) from the leaf's host
      with the new files, which must complete; `caddy` by `caddy reload --force` in the
      Caddy container succeeding, the serial in `current/` on the Caddy host equalling the
      issued one, and one request through Caddy's inference route completing. Caddy's own
      listening port is never checked for its client leaf. Push through
      `tasks/push-loki-lines.yml` one line per leaf and one for the intermediate, plus the
      run's scheduled-job result line (task 6.4). Emit the step result
      2026-10-02: PARTIAL — `renew-internal-certs.yml` written (branch
      `feat/ca-renew-internal-certs`), not yet run against any environment. Threshold
      `renew_threshold` (default a third; 1 for the 6.3 drill). A declared leaf without a
      proof path is refused before issuance: the gateway's own server leaf (reload `restart` or
      `none`), per-call client leaves (reload `none`; on the gateway host, or off it with
      `agw_verify_base_url`), the `caddy` leaf (reload `caddy reload --force`, on `caddy_svc`
      with `inference_route_address`). The per-call proof is a keyless 401 through the probe
      path, so no API key is read. The bundle a proof verifies against is the one beside the
      leaf's directory. With `agw_listener_tls` off, gateway leaves cannot be proven in use,
      so they are left alone (not re-issued, never counted renewed); a per-call proof URL must
      be https:// and the same URL without a client certificate must be refused; `--tags
      verify` proves the leaves in place and issues nothing (review of #398). Lines follow the o11y alert contract of task 6.4
      (`kind=cert` per leaf and the intermediate, then `kind=run` last, a refused or failed
      run included). The run's result is recorded with `set_stats` under `renewal`, not with
      `emit-step-result.yml`: that task's step ids must exist in the service-onboarding
      registry (`test_workflow_registry.py`), and renewal is not a workflow step (the
      conformance collector does the same). `platform/tests/test_renew_internal_certs.py` runs
      the playbook against a stub CA engine, a TLS gateway and Caddy, and a Loki. The Caddy
      proof's route, path and expected status are inventory values (`renew_caddy_proof_host`,
      `_path`, `_status`; default `inference_route_address`, `/v1/models`, 401), because a
      route whose transport does not present the leaf would pass without proving it: until the
      gateway route switch (gateway task 4.3) the inference route dials vLLM directly and only
      the gateway UI route carries `tls_client_auth`, so production declares the UI host and
      302 (the gateway's OIDC redirect to the IdP). Remaining: those values (or
      `inference_route_address`) in site-config on the Caddy host, without which the run
      refuses the `caddy` leaf, and a real run
      2026-10-02/03 production: playbook merged in PR #398; PR #403 reads the leaf declaration
      from the CA host and refuses an empty one. Renew Internal Certs (Dev) task 2511 (dry run)
      found 0 leaves (the bug #403 fixed); task 2520 (dry run) found 3 leaves (`agw-server`,
      `agw-verifier`, `caddy`; 29 and 30 days left); task 2521 (real run): nothing due, the expiry
      lines and the run's success line pushed to Loki (o11y changed=2). The `caddy` proof uses the
      gateway UI route from site-config #60 (`admin.inference`, `/`, 302) until gateway task 4.3.
      Still open: no leaf has been re-issued and proven in use by a real renewal (6.3 drives one)
- [ ] 6.2 `templates.yml`: `Renew Internal Certs` with a daily `schedule:` declared as
      code; run `setup-templates.yml`
      2026-10-02: PARTIAL — declared as `Renew Internal Certs (Dev)` (Dev-bound like the
      other CA templates), daily at 04:17 (`17 4 * * *`), one optional survey field
      `renew_threshold`. Remaining: run `setup-templates.yml`
      2026-10-02/03 production: template `Renew Internal Certs (Dev)` (id 298) created through the
      scoped publisher, tasks 2509 (dry run) and 2510; its schedule published by tasks 2524 (dry run)
      and 2525, cron `17 4 * * *` as declared in `templates.yml` on `origin/dev`. Left open only
      because publication went through the scoped publisher rather than `setup-templates.yml`, which
      the task text names; the declared template and schedule exist in Semaphore
- [ ] 6.3 Rotation drill in production: temporarily set the renewal threshold so every leaf
      is inside its window, run the template, and confirm the gateway's serving listeners
      present the new server serial (recording whether the gateway's file watch picked up
      the swap with no restart, which fixes its reload action), each client leaf passes its
      proof in 6.1, and no request fails on the public path during the run (a paced
      request loop through the public hostname)
      2026-10-03: NOT RUN. Remaining: a run with `renew_threshold=1` in a window Joe names, the
      served-serial check on both gateway listeners, the file-watch observation and the paced
      public-path loop
- [x] 6.4 o11y `alerts.yml.j2`: leaf under seven days, intermediate under ninety, and the
      shared "Scheduled job silent" rule (design decision 10) over a declared list of
      scheduled jobs and the longest silence each may keep; this change declares
      `renew-internal-certs` at thirty-six hours. Each listed job pushes one result line per
      run under the bounded `job` label through `tasks/push-loki-lines.yml`. Deploy o11y
      through Semaphore
      2026-10-02: rules CODE-COMPLETE, deploy pending. Groups `scheduled-jobs`
      (`o11y_scheduled_job_silent`, one rule over every job in `o11y_scheduled_jobs`, entries
      `job` + `max_silence_hours`, template default `renew-internal-certs` at 36) and
      `internal-ca` (`o11y_internal_ca_leaf_expiring` < 7 d,
      `o11y_internal_ca_intermediate_expiring` < 90 d). The line schema task 6.1 must push
      is the o11y README's "Scheduled jobs and internal CA expiry": run line labels
      `job`/`kind=run`/`status`; expiry line labels `job=renew-internal-certs`/`kind=cert`/
      `role=leaf|intermediate`/`host`/`leaf`, body `not_after` + `remaining_seconds`. Only a
      `status=success` run line resets the silence (a failing renewal stops its expiry
      lines, which read as OK). The rendered queries were run against a throwaway Loki
      3.3.2 (the pinned image) with fixture lines: each fired for exactly the fixture
      series meant to fire. Not yet proven: Grafana 11.4 provisioning and evaluation of
      the Loki instant queries (the o11y deploy readback)
      2026-10-03 production: rules merged in PR #396; Deploy o11y (Dev) tasks 2522 (dry run) and
      2523 at `dev` `0f4b9966`: the rules rendered, the exact-set readback passed and the contact
      point is active. The renewal job's first lines arrived from task 2521 (6.1)
- [ ] 6.5 Alert drill: a canary leaf declared with a lifetime under seven days fires the
      expiry alert; pausing the schedule past the window fires the silent-job alert (or the
      rule's `for` window shortened for the drill and restored); both reach the contact
      point, then the canary is removed
      2026-10-03: NOT RUN. Remaining: the canary leaf under seven days, the paused-schedule (or
      shortened `for`) silent-job fire, both seen at the contact point, then the canary removed
- [ ] 6.6 Validation gate: scenarios "A server leaf inside its window is renewed and
      served", "Caddy's client leaf is renewed and loaded", "A per-call client leaf is
      renewed and proven through the probe path", "A fresh leaf is left alone", "A leaf
      near expiry raises an alert" and "A silent renewal job raises an alert"

## 7. Backup and restore
- [ ] 7.1 `backup-step-ca-to-site-config.yml`: read the CA's certificates, encrypted keys
      and configuration out of the container on the CA host and write them into a
      site-config clone under `secrets/step-ca/` through `tasks/site-config-clone.yml` and
      `tasks/site-config-push.yml`, a new branch per run, file names only in the output;
      the key-bearing steps `no_log`, nothing else
      2026-10-03: CODE LANDED (PR #381) — `backup-step-ca-to-site-config.yml` with
      `platform/tests/test_backup_step_ca.py`. No run recorded
- [ ] 7.2 `templates.yml`: `Back Up step-ca to site-config`; run it, then run `Back Up
      Credentials to site-config` with `credential_service=step-ca` for the passwords
      2026-10-03: the template is declared (PR #381, `Back Up step-ca to site-config (Dev)` in
      `platform/semaphore/templates.yml`). Owed: the backup run and the credential backup run
- [ ] 7.3 Restore drill in local-dev: restore the backed-up material into a fresh volume,
      start the CA, compare the root fingerprint, then return local-dev to its own CA
- [ ] 7.4 Validation gate: scenarios "Restore keeps the root" and "Backup output carries no
      key material"

## 8. Rollback path
- [ ] 8.1 Confirm each consumer's internal-TLS settings are inventory values with the plain
      transport as the default (Caddy blocks, gateway listeners, the gateway's model entry)
- [ ] 8.2 In local-dev, remove the values for Caddy, redeploy, check the public-path
      equivalent, then restore them
- [ ] 8.3 Validation gate: scenario "Caddy returns to a plain upstream"

## 9. Documentation and archive
- [ ] 9.1 `plan/architecture/05-platform-infra.md`: line 483 to `tls_trust_pool file
      <bundle>`; a mutual-TLS row with `tls_client_auth <cert> <key>` and
      `tls_server_name`; a dated exception to the plain-HTTP default policy for the
      inference path, naming this change; line 201's plan pointer corrected
- [ ] 9.2 Stale pointers to `plan/development/INTERNAL-CA-DEPLOYMENT.md` in
      `platform/services/step-ca/deployment/compose.yml`, `deploy-step-ca.yml` and
      `tasks/mint-internal-cert.yml` point at `plan/archive/development/`; the task header
      no longer says cross-host is out of scope. 2026-09-29: the three pointers now name
      the archived plan and the change, and the task header no longer claims production
      uses ACME; its cross-host sentence changes with task 4.1
- [ ] 9.3 `platform/services/step-ca/context/architecture.md`: a production section (own
      host, loopback API, consumer-side keys, declared leaves, renewal, backup, reset
      guard); root `CLAUDE.md`: workflow rows for the new templates and the widened
      `secret/services/step-ca` row. 2026-09-29: the production section records what is
      deployed and names the pending task groups; the root `CLAUDE.md` rows landed with
      #349. Renewal and backup are added to the section when groups 6 and 7 land
- [ ] 9.4 Validation gate: scenario "No deprecated directive remains"; `openspec validate
      production-internal-ca` passes; on archive, retain the outcome (worked / dead end /
      corrected) into bank `agent-cloud-750a33b9`

## 10. Certificates-only consumers on the DGX Spark nodes (2026-11-21, launch list 2026-11-28)

- [x] 10.1 Code: the per-host connection key for certificates-only consumers (decision (c) of
      2026-11-21) in `issue-internal-leaf.yml` and `renew-internal-certs.yml`, one shared task
      that wires the existing `tasks/materialise-ssh-key.yml` and `tasks/remove-ssh-key.yml`,
      with tests that the key is removed in `always:`, is used for those hosts only, and that the
      signing step delegated to the CA host still connects with the CA host's own credentials
      (AC-1042). Built as `tasks/connect-with-host-key.yml`, read from the inventory host var
      `connection_ssh_key` (task 10.4 declares it), with tests in
      `platform/tests/test_connect_with_host_key.py`.
- [x] 10.2 Code: the bundle written by issuance and renewal on a certificates-only host (decision
      (c) of 2026-11-21). Built in `issue-internal-leaf.yml` and `renew-internal-certs.yml` through
      `tasks/distribute-ca-root.yml` for hosts whose inventory names `connection_ssh_key`, with tests
      in `platform/tests/test_connect_with_host_key.py` (AC-1136).
- [x] 10.3 Code, in `renew-internal-certs.yml` and `vars/renew-listener-servers.yml` (decision
      (b) of 2026-11-21, with its open build points settled by decisions (h) to (j) of 2026-11-28,
      AC-1041). This task builds:
      (a) the two node listener rows, admitted while their switch is off, with no `default_port`,
      refused at admission when the bind or the port variable the listener proof reads is
      undeclared: `<prefix>_bind` and `<prefix>_port`, or the host variables a row names in
      `bind_var` and `port_var` (`renew-internal-certs.yml:829`, `:831`);
      (b) while a node's switch is off, a TLS check run on the leaf's own host against the declared
      bind and port of (a), dialled through the own-host mapping of a wildcard bind
      (`renew-internal-certs.yml:829-830`), making one connection and presenting no client leaf:
      any TLS answer, a ServerHello or an alert, fails and
      names the switch; a refused connection, a close before any byte, or a first answer that is
      not TLS passes; no answer within the time limit, or an unreachable connect (host or network
      unreachable), fails and names the address. It runs in place of the listener proof, which on
      the base runs for every admitted listener leaf (`renew-internal-certs.yml:348`, `:835`). It
      is gated like the listener proofs
      (`renew-internal-certs.yml:733`), and the leaf-file checks of the inspect assert for these
      two leaves (a current certificate, a matching key with mode `0600`, a certificate that
      verifies for its profile and not the other: `issue-internal-leaf.yml:302-306`) run with it
      while the switch is off;
      (c) with the switch on and `vllm_tls_require_client` on, the `vllm-server` listener proof
      presenting the head node's `vllm-lifecycle` leaf, run on the head node against its own
      declared bind and port through the own-host mapping (`renew-internal-certs.yml:829-830`);
      (d) the no-certificate prover extended to take address, port and verified name separately;
      the `vllm_tls_require_client` probe that uses it, gated like the listener proofs and run
      with `vllm_tls` on, verifying `vllm-primary.<site>.<zone>`, on the head node against its own
      declared bind and port through the same mapping, which must read SERVED with that switch off
      and REFUSED with it on, and fails on anything else; the admission refusal of
      `vllm_tls_require_client` on with `vllm_tls` off;
      (e) the node client class and the gateway upstream class (decision (b) of 2026-11-21): a leaf
      of either class is renewed with its host while `vllm_tls_require_client` is off, and no proof
      runs for it in that state; its proof runs only with that switch on. Neither class is gated
      on the gateway's listener TLS, which on the base decides whether a leaf outside the Caddy,
      o11y and listener classes is renewed at all: such a leaf is in the renewal list only when
      `_gw_tls`, the gateway host's `agw_listener_tls` (`renew-internal-certs.yml:338`), is true
      (`:344-353`), and the trigger (`:667-669`) and the re-issue (`:689-699`) read only that
      list. The node client proof's handshake is made from the head
      node to its own declared bind and port through the same mapping;
      (f) the gateway upstream class taking reload `restart` from Phase B, with its proof:
      readiness after the restart; a handshake from the gateway host to the host and port of
      `agw_upstream_base_url`, presenting the new files and verifying `vllm-primary.<site>.<zone>`;
      and the container's `.State.StartedAt` later than a swap time recorded on the gateway host.
      That proof shows vLLM accepts the new files; it does not show which leaf the gateway process
      presents to vLLM (decision (b) of 2026-11-21, `design.md:591-595`). Decision (j) of
      2026-11-28 decides that no renewal reads it: task 10.11's drill record and the start-time
      read above stand for it.
      Every handshake in (c), (e) and (f) that presents a client leaf sends a request and reads
      the answer after the handshake, as the no-certificate prover does
      (`renew-internal-certs.yml:612-619`); the listener prover reads nothing after the handshake
      (`renew-internal-certs.yml:401-403`);
      (g) a leaf of the new classes with no current certificate is skipped and reported, not
      issued, by the renewal, and does not count toward its host's renewal trigger, which today is
      any due leaf among the provable ones (`renew-internal-certs.yml:667-669`), a leaf with no
      current certificate being due (`:389`); first issuance stays with `Issue Internal Leaf`.
      Tests for each refusal, for the switch-off check's outcomes, for the probe's three results,
      for a client leaf refused after the handshake, and for the skip, including that a skipped
      leaf does not trigger its host's renewal.
      Built as decision (l) of 2026-11-30 records (AC-1313); the line numbers in this task's text are
      those of commit `8b2ae3d86`, before it. Tests: `platform/tests/test_renew_node_leaves.py`.
- [ ] 10.4 site-config: the two consumer hosts and groups, the connection key var, the two node
      rows' bind and port values, and the four `internal_leaves` entries with every switch off
      (and `vllm_tls_require_client` off). Merged by the operator after tasks 10.1 to 10.3 have
      merged. Before task 10.3, a declared leaf that no class admits stops the daily renewal for
      every host: the classification records an error for it (`renew-internal-certs.yml:163-334`),
      the assert at `:388-392` refuses the run, the rescue at `:407-411` empties the plan, so no
      host joins the renewal play (`:400-405`, `:415`), and the run fails naming the refusal
      (`:1225`, `:1314-1318`).
- [ ] 10.5 Launches 0 to 6 of the launch list recorded 2026-11-28 in design.md, in order; record
      each task id and the inspect output.
- [ ] 10.6 Hand dgx-spark the reply: names, leaf directory `image-server` confirmed, `current`
      relative, the bundle path (decision (d) of 2026-11-21), inspect results. dgx-spark's image
      node test (W3-3) and its task 2.2 wait on it.
- [ ] 10.7 Launch 7 of the launch list for each node after dgx-spark serves TLS there (the head
      node's together with launch 9, task 10.10), then launch 8 once, after launch 9.
- [ ] 10.8 Validation gate, read on launch 8's run: each new leaf with a current certificate
      shows in the renewal's expiry lines in Loki (one `kind="cert"` line per leaf the run read,
      `renew-internal-certs.yml:1233-1242`, pushed at `:1293-1298` outside check mode). By class:
      `vllm-server` and `image-server` pass the listener proof of the rows task 10.3 (a) admits,
      and task 10.3 (d)'s probe reads SERVED; `vllm-lifecycle` and `agw-upstream` are not checked
      while `vllm_tls_require_client` is off and before Phase B, the state of launch 8 (task 10.3
      builds their proofs for `vllm_tls_require_client` on and for Phase B).
- [ ] 10.9 Build decision: which client leaf o11y's `dgx-spark-vllm` scrape presents in Phase B.
      Before it is declared, name its renewal proof class; if no admitted class fits, add the proof
      path to the design and to `renew-internal-certs.yml` first. A declared leaf with no proof
      path stops the renewal for every host: the classification records an error for it
      (`renew-internal-certs.yml:163-334`), the assert at `:388-392` refuses the run, and the rescue
      at `:407-411` empties the plan, so nothing is issued on any host. Then declare it in
      `internal_leaves` (site-config) and run launch 10 (a). Do not assume the existing
      `o11y-inference-probe` leaf fits. This addresses CodeRabbit thread `PRRT_kwDOMLqEhM66cMKu`.
- [ ] 10.10 Launches 9 and 10 of the launch list: 9 in dgx-spark's Phase A window, together with
      the head node's launch 7 and before launch 8; 10 in Phase B after task 10.11. Before launch 7,
      code in `platform/semaphore/templates.yml` and `renew-internal-certs.yml`: a survey input
      `renew_verify_only` on `Renew Internal Certs (Dev)`, a closed list `false`|`true`, default
      `false`, that selects the verify path (`_verify_only`, `renew-internal-certs.yml:452`): every
      leaf proven in use, nothing issued and no Loki line pushed, as `--tags verify` does today,
      where the re-issue task (`renew-internal-certs.yml:835`) and the two Loki pushes (`:1293`,
      `:1302`) are untagged and so skipped. A launch cannot set tags: the launcher sends survey
      values and the dry-run flag only (`scripts/semaphore-launch.py:94-105`), and no template in
      `platform/semaphore/templates.yml` declares arguments. With a test that `true` selects the
      verify path, issues nothing and pushes no Loki line, and `false` does not. Launches 7 and
      10 (d) use it.
- [ ] 10.11 Drill: task 5.4a's local drill, extended. Against a local upstream that requires a
      client certificate and records the serial presented, record that a started gateway presents
      the leaf `current` held at start, that after a swap and a restart it presents the new one,
      whether it reloads model-side files on change without a restart, and that the engine's start
      time changes on a restart. Launch 10 waits on this record. If the first, the second or the
      last of those fails, launch 10 does not run and decision (j) of 2026-11-28 returns to
      design.md.
