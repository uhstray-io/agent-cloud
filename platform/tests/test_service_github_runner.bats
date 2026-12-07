#!/usr/bin/env bats
# Structural tests for the github-runner service — install/lifecycle + isolation config.
#
# The properties held here are the ones whose failure is invisible until a live job runs
# on a hardened host: a token in argv, isolation that a workflow can opt out of, a
# cleanup hook that fails the job it was meant to tidy up after, or a version pin that
# a self-update quietly undoes.
#
# Run: bats platform/tests/test_service_github_runner.bats

load assert_helpers

setup() {
  D="$BATS_TEST_DIRNAME/../services/github-runner/deployment"
  SH="$D/deploy.sh"
  [ -f "$SH" ]
}

@test "gh-runner: deploy.sh is executable, bash, and sources the shared lib" {
  [ -x "$SH" ]
  head -1 "$SH" | grep -q 'bash'
  grep -qF 'lib/common.sh' "$SH"
}

@test "gh-runner: deploy.sh is lifecycle-only — no secret generation or OpenBao" {
  # Same division every other service keeps: Ansible owns the credential lifecycle,
  # the script owns the process.
  #
  # Checked against EXECUTABLE lines only. The header comment names OpenBao precisely
  # to explain that division, and a check that forbids describing the boundary
  # discourages the comment that makes the boundary legible.
  local code
  code=$(grep -vE '^\s*#' "$SH")
  ! printf '%s' "$code" | grep -qiE 'openbao|bao_client|hashi_vault|gen_secret|put_secret'
}

@test "gh-runner: the registration token never reaches argv" {
  # argv is world-readable through /proc for the life of the process, so --token would
  # expose a live registration credential to every local user. The runner reads
  # ACTIONS_RUNNER_INPUT_<ARG> from the environment and deletes the variable after
  # reading it (Runner.Listener/CommandSettings.cs) — that is the argv-free route, and
  # there is no --token-file option.
  grep -qF 'ACTIONS_RUNNER_INPUT_TOKEN="$token" ./config.sh' "$SH"
  # CODE only: the script's comments name --token to explain why it is NOT used, and
  # forbidding the explanation suppresses it (docs/MISTAKES.md §2.8).
  grep -vE '^[[:space:]]*#' "$SH" > "$BATS_TEST_TMPDIR/code.sh"
  refute_grep -qE '\-\-token[= ]' "$BATS_TEST_TMPDIR/code.sh"
  # And it arrives on stdin, not as a script argument.
  grep -qF 'token=$(cat)' "$SH"
}

@test "gh-runner: the archive digest is verified before anything is executed" {
  grep -qF 'verify_digest' "$SH"
  # A mismatch must delete the artefact and abort, not warn and continue.
  grep -qF 'digest mismatch' "$SH"
  local fn
  fn=$(sed -n '/^verify_digest() {$/,/^}$/p' "$SH")
  assert_contains "$fn" 'rm -f "$file"'
  assert_contains "$fn" 'error "digest mismatch'
  # An absent digest is a refusal, not a skip — "no digest" and "unverified" are the
  # same state from here.
  grep -qF 'refusing to run an unverified artefact' "$SH"
}

@test "gh-runner: the digest is fetched per pinned version, never hardcoded" {
  # A constant in the repo goes stale the first time the pin moves, and a
  # stale-but-present digest reads as verified when it is not.
  refute_grep -qE '^[A-Z_]*SHA256=[0-9a-f]{64}' "$SH"
  grep -qF 'RUNNER_SHA256' "$D/templates/runner.env.j2"
  grep -qF '{{ _runner_sha256 }}' "$D/templates/runner.env.j2"
}

@test "gh-runner: re-running configure leaves an existing registration intact" {
  _setup_sandbox
  _existing_host 2.338.0 0.8.1
  local before
  before=$(cat "$RH/.runner")
  cat > "$RH/config.sh" <<EOF
#!/usr/bin/env bash
echo "called \$*" >> "$BATS_TEST_TMPDIR/config.calls"
EOF
  chmod +x "$RH/config.sh"
  _run_sub configure tok
  [ "$status" -eq 0 ]
  # The install inside configure must not have replaced the stub, or the next checks prove nothing.
  grep -qF 'config.calls' "$RH/config.sh"
  [ ! -e "$BATS_TEST_TMPDIR/config.calls" ]
  [ "$(cat "$RH/.runner")" = "$before" ]
  assert_contains "$output" "already configured — leaving registration intact"
}

@test "gh-runner: the version pin cannot be undone by a self-update" {
  grep -qF -- '--disableupdate' "$SH"
  # And a rebuilt host reclaims its own name instead of leaving a second offline entry.
  grep -qF -- '--replace' "$SH"
}

@test "gh-runner: a runner can be withdrawn without destroying its host" {
  _setup_sandbox
  _existing_host 2.338.0 0.8.1
  cat > "$RH/config.sh" <<EOF
#!/usr/bin/env bash
echo "argv=\$*" >> "$BATS_TEST_TMPDIR/config.calls"
echo "tokenenv=\${ACTIONS_RUNNER_INPUT_TOKEN:-}" >> "$BATS_TEST_TMPDIR/config.calls"
EOF
  chmod +x "$RH/config.sh"
  _run_sub remove tok-remove
  [ "$status" -eq 0 ]
  grep -qF 'config.calls' "$RH/config.sh"
  assert_grep -qxF 'argv=remove' "$BATS_TEST_TMPDIR/config.calls"
  assert_grep -qxF 'tokenenv=tok-remove' "$BATS_TEST_TMPDIR/config.calls"
  # The token reaches the runner through its environment, never through argv.
  refute_grep -qE '^argv=.*tok-remove' "$BATS_TEST_TMPDIR/config.calls"
  refute_grep -qF -- '--token' "$BATS_TEST_TMPDIR/config.calls"
  [ -d "$RH" ]
  assert_contains "$output" "de-registered"
  assert_contains "$output" "host left intact"
  # Without a registration there is nothing to remove, and the runner is not called.
  rm "$RH/.runner"
  : > "$BATS_TEST_TMPDIR/config.calls"
  _run_sub remove tok-remove
  [ "$status" -eq 0 ]
  [ ! -s "$BATS_TEST_TMPDIR/config.calls" ]
  assert_contains "$output" "nothing to remove"
}

@test "gh-runner: isolation is host-configured, not workflow-requested" {
  # A workflow-level container declaration is opt-in, and an opt-in isolation boundary
  # fails open on the first job that omits it.
  grep -qF 'ACTIONS_RUNNER_CONTAINER_HOOKS=' "$D/templates/runner-dotenv.j2"
  grep -qF 'ACTIONS_RUNNER_HOOK_JOB_COMPLETED=' "$D/templates/runner-dotenv.j2"
}

@test "gh-runner: the cleanup hook can never fail the job it cleans up after" {
  # A non-zero exit from a job-completed hook marks the job failed, which turns a
  # cleanup hiccup into a red build and teaches people to disable the hook.
  local H="$D/templates/job-cleanup.sh.j2"
  grep -qF 'exit 0' "$H"
  refute_grep -qE '^set -e' "$H"
  # Every destructive step tolerates failure and says so.
  grep -qF '|| log "WARNING' "$H"
}

@test "gh-runner: cleanup clears repository content but keeps the runner's own caches" {
  # Deleting _tool/_temp/_actions every job makes each build slower for no isolation
  # gain — they hold no repository content. docker is a logging stub: the hook prunes
  # containers and volumes through whatever docker is first on PATH.
  local H="$D/templates/job-cleanup.sh.j2"
  local home="$BATS_TEST_TMPDIR/runner-home" W="$BATS_TEST_TMPDIR/runner-home/_work" rendered="$BATS_TEST_TMPDIR/job-cleanup.sh"
  sed "s|{{ github_runner_home }}|$home|g" "$H" > "$rendered"
  refute_grep -qF '{{' "$rendered"
  refute_grep -qF '{%' "$rendered"
  mkdir -p "$W/repo" "$W/_tool" "$W/_temp" "$W/_actions" "$BATS_TEST_TMPDIR/docker-stubs"
  echo "job" > "$W/repo/file"
  echo "tool" > "$W/_tool/x"
  echo "temp" > "$W/_temp/x"
  echo "action" > "$W/_actions/x"
  echo "loose" > "$W/loose"
  cat > "$BATS_TEST_TMPDIR/docker-stubs/docker" <<EOF
#!/usr/bin/env bash
echo "docker \$*" >> "$BATS_TEST_TMPDIR/docker.log"
EOF
  chmod +x "$BATS_TEST_TMPDIR/docker-stubs/docker"
  # The stub must be the docker the hook finds, or the hook prunes the real engine.
  [ "$(PATH="$BATS_TEST_TMPDIR/docker-stubs:$PATH" command -v docker)" = "$BATS_TEST_TMPDIR/docker-stubs/docker" ]
  run env PATH="$BATS_TEST_TMPDIR/docker-stubs:$PATH" bash "$rendered"
  [ "$status" -eq 0 ]
  # Repository content goes; the runner's own caches stay.
  [ ! -e "$W/repo" ]
  [ ! -e "$W/loose" ]
  [ -f "$W/_tool/x" ]
  [ -f "$W/_temp/x" ]
  [ -f "$W/_actions/x" ]
  assert_grep -qF 'container prune -f' "$BATS_TEST_TMPDIR/docker.log"
}

@test "gh-runner: the unit restarts the runner and is not severed mid-build" {
  local U="$D/templates/actions-runner.service.j2"
  assert_grep -qF 'Restart=always' "$U"
  # An in-flight job must not be severed mid-build.
  assert_grep -qF 'TimeoutStopSec=5min' "$U"
}

@test "gh-runner: the unit leaves no_new_privs off, so rootless podman can map ids" {
  # Jobs run rootless podman, which maps the account's subordinate range through the
  # setuid newuidmap/newgidmap. no_new_privs makes setuid bits inert on execve and is
  # inherited by every job, so with NoNewPrivileges=true every container job failed with
  # "newuidmap: write to uid_map failed: Operation not permitted" (2026-10-11).
  local U="$D/templates/actions-runner.service.j2"
  grep -vE '^[[:space:]]*#' "$U" > "$BATS_TEST_TMPDIR/unit"
  assert_grep -qxF 'NoNewPrivileges=false' "$BATS_TEST_TMPDIR/unit"
  refute_grep -qiE '^NoNewPrivileges=(true|yes|on|1)' "$BATS_TEST_TMPDIR/unit"
  # A user manager lacks CAP_SYS_ADMIN, so systemd sets no_new_privs for every
  # seccomp-backed option (exec-invoke.c context_has_seccomp, v255). In a user unit the
  # namespace and capability options imply PrivateUsers=, which maps only the account's
  # own uid. DynamicUser= forces no_new_privs outright. Each breaks rootless podman just
  # as NoNewPrivileges=true did. Code lines only: the unit's comment names them to say
  # why they are absent.
  refute_grep -qE '^(SystemCallFilter|SystemCallArchitectures|SystemCallLog|RestrictNamespaces|RestrictAddressFamilies|RestrictRealtime|RestrictSUIDSGID|LockPersonality|MemoryDenyWriteExecute|PrivateDevices|ProtectClock|ProtectHostname|ProtectKernelTunables|ProtectKernelModules|ProtectKernelLogs|PrivateUsers|PrivateTmp|PrivateNetwork|PrivateIPC|PrivateMounts|ProtectHome|ReadWritePaths|ReadOnlyPaths|InaccessiblePaths|ExecPaths|NoExecPaths|TemporaryFileSystem|CapabilityBoundingSet|AmbientCapabilities|DynamicUser)=' "$BATS_TEST_TMPDIR/unit"
}

@test "gh-runner: no templates carry real addresses or a literal token" {
  refute_grep -rqE '(192\.168\.[0-9]+\.[0-9]+|10\.[0-9]+\.[0-9]+\.[0-9]+|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]+\.[0-9]+)' "$D"
  ! grep -rqiE '(gh[pousr]_[A-Za-z0-9]{16}|A[A-Z0-9]{20,})' "$D/templates"
}

@test "gh-runner: the deploy proves rootless podman maps a uid range for the runner account" {
  # Container jobs run through the hooks as the runner account. Without newuidmap or a
  # subuid range every one of them fails, and the deploy used to report success anyway.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  assert_grep -qF 'podman unshare cat /proc/self/uid_map' "$PB"
  assert_grep -qF 'podman unshare cat /proc/self/gid_map' "$PB"
  assert_grep -qF 'podman system migrate' "$PB"
  assert_grep -qF "(_uidmap.stdout_lines.index('gid_map') - _uidmap.stdout_lines.index('uid_map') - 1) < 2" "$PB"
}

@test "gh-runner: the rootless check runs where jobs run, not in a sudo session" {
  # The 2026-10-11 deploy passed its podman check through become_user, a sudo session
  # outside the runner unit, while every job (a descendant of a NoNewPrivileges=true unit)
  # failed. The check must run under the user manager with the unit's own setting, and
  # the live service's effective no_new_privs bit must be read from the kernel.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  assert_grep -qF 'systemd-run --user --wait --pipe --collect --quiet' "$PB"
  assert_grep -qF -- '--property=NoNewPrivileges="$nnp"' "$PB"
  assert_grep -qF 'systemctl --user show --property=NoNewPrivileges --value actions-runner.service' "$PB"
  # The effective bit is read from the kernel for the processes that run jobs (the
  # Listener and any Worker) as well as the unit's main process, and the deploy fails
  # unless none carries it (MISTAKES 10.27: MainPID alone is run.sh).
  assert_grep -qF '"$PROC_ROOT/$pid/status"' "$SH"
  assert_grep -qF 'for pid in $(account_pids Runner.Listener); do describe_proc listener "$pid"; done' "$SH"
  assert_grep -qF 'for pid in $(account_pids Runner.Worker); do describe_proc worker "$pid"; done' "$SH"
  assert_grep -qxF '      - no_new_privs=0' "$PB"
  assert_grep -qxF '      - private_userns=0' "$PB"
  # A changed unit must reach the running process, which keeps the properties it was
  # started with, so the deploy restarts the service when the unit file changed.
  assert_grep -qF "{{ (_runner_unit.changed | default(false))" "$PB"
}

@test "gh-runner: the deploy requires a subordinate uid and gid range for the account" {
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  assert_grep -qF 'loop: [/etc/subuid, /etc/subgid]' "$PB"
  assert_grep -qF '_subid_counts[0] >= 65536' "$PB"
  assert_grep -qF '_subid_counts[1] >= 65536' "$PB"
}

@test "gh-runner: the deploy strips unused setuid helpers and keeps the ones it needs" {
  # no_new_privs is off, so every setuid program is reachable from a job. The ones a
  # runner host never uses lose the bit through dpkg-statoverride, which survives package
  # upgrades; sudo (Ansible's escalation) and newuidmap/newgidmap (rootless podman) stay.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local block
  block=$(sed -n '/^    - name: "Remove the setuid and setgid bits a runner host does not use"$/,/^    - name: "Read back the mode/p' "$PB")
  [ -n "$block" ]
  assert_contains "$block" 'dpkg-statoverride --update --add'
  local f
  for f in /usr/bin/chfn /usr/bin/chsh /usr/bin/gpasswd /usr/bin/newgrp /usr/bin/passwd \
           /usr/bin/su /usr/bin/chage /usr/bin/expiry /usr/bin/crontab \
           /usr/lib/openssh/ssh-keysign /usr/lib/polkit-1/polkit-agent-helper-1; do
    assert_contains "$block" "path: $f,"
  done
  local keep
  for keep in /usr/bin/sudo /usr/bin/newuidmap /usr/bin/newgidmap; do
    refute_contains "$block" "path: $keep,"
  done
  # And the result is read back from the inode, not trusted from the override database.
  assert_grep -qF '_setuid_still | length == 0' "$PB"
}

@test "gh-runner: a dry run does not judge the registration it skipped" {
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local block
  block="$(awk '/- name: "Fail if the runner did not register"/,/^$/' "$PB")"
  assert_contains "$block" "when: not ansible_check_mode"
}

@test "gh-runner: a changed .env restarts the runner, which reads it only at start" {
  # Runner.Listener/Program.cs loads .env once, when the process starts. A new hook
  # variable written to a running runner's .env does nothing until the next restart.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  assert_grep -qF 'register: _runner_files' "$PB"
  assert_grep -qF "or ('runner-dotenv.j2' in (_runner_files.results | default([])" "$PB"
  assert_grep -qF '_runner_restart: >-' "$PB"
}

@test "gh-runner: the job-started hook is wired and renders a script that makes every bind source" {
  # Podman, unlike Docker, refuses a bind mount whose source is missing. The runner
  # deletes _actions at the start of every job and makes the tool cache only on demand,
  # so a container job that used no action failed in "Initialize containers".
  local H="$D/templates/job-started.sh.j2"
  assert_grep -qF 'ACTIONS_RUNNER_HOOK_JOB_STARTED={{ github_runner_home }}/job-started.sh' "$D/templates/runner-dotenv.j2"
  assert_grep -qF '{ src: "job-started.sh.j2", dest: "{{ _home }}/job-started.sh", mode: "0750" }' \
    "$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  # Rendered and run, not grepped: the directories must exist afterwards.
  local home="$BATS_TEST_TMPDIR/home"
  mkdir -p "$home"
  sed "s#{{ github_runner_home }}#$home#g" "$H" > "$BATS_TEST_TMPDIR/job-started.sh"
  refute_grep -qF '{{' "$BATS_TEST_TMPDIR/job-started.sh"
  run env -u RUNNER_TEMP -u RUNNER_TOOL_CACHE bash "$BATS_TEST_TMPDIR/job-started.sh"
  [ "$status" -eq 0 ]
  local d
  for d in _actions _tool _temp/_github_home _temp/_github_workflow; do
    [ -d "$home/_work/$d" ] || { echo "missing $d"; false; }
  done
  # In a job the runner exports its own temp and tool-cache paths; those win.
  run env RUNNER_TEMP="$BATS_TEST_TMPDIR/rt" RUNNER_TOOL_CACHE="$BATS_TEST_TMPDIR/tc" \
    bash "$BATS_TEST_TMPDIR/job-started.sh"
  [ "$status" -eq 0 ]
  [ -d "$BATS_TEST_TMPDIR/rt/_github_home" ]
  [ -d "$BATS_TEST_TMPDIR/rt/_github_workflow" ]
  [ -d "$BATS_TEST_TMPDIR/tc" ]
}

@test "gh-runner: the job-started hook never fails a job" {
  # Most jobs declare no container. A failing job-started hook would fail every one of
  # them for a directory only a container job needs.
  local H="$D/templates/job-started.sh.j2"
  refute_grep -qE '^set -e' "$H"
  assert_grep -qxF 'exit 0' "$H"
  local home="$BATS_TEST_TMPDIR/ro"
  mkdir -p "$home"
  : > "$home/_work"   # a file where the work directory should be: every mkdir fails
  sed "s#{{ github_runner_home }}#$home#g" "$H" > "$BATS_TEST_TMPDIR/job-started.sh"
  run env -u RUNNER_TEMP -u RUNNER_TOOL_CACHE bash "$BATS_TEST_TMPDIR/job-started.sh"
  [ "$status" -eq 0 ]
  assert_contains "$output" 'WARNING: could not create'
}

@test "gh-runner: the Docker socket path leads to the runner account's rootless socket, never root's" {
  # The runner mounts /var/run/docker.sock into every job container (hardcoded upstream).
  # podman-docker links it to root's socket, which the account cannot reach. It is
  # pointed at the account's own socket by a tmpfiles.d file that replaces the package's.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local T="$BATS_TEST_DIRNAME/../playbooks/tasks/podman-user-docker-socket.yml"
  assert_grep -qF 'ansible.builtin.include_tasks: tasks/podman-user-docker-socket.yml' "$PB"
  assert_grep -qF 'pds_user: "{{ _account }}"' "$PB"
  assert_grep -qF 'pds_uid: "{{ _runner_uid }}"' "$PB"
  assert_grep -qF 'dest: /etc/tmpfiles.d/podman-docker.conf' "$T"
  assert_grep -qF 'L+ /run/docker.sock - - - - /run/user/{{ pds_uid }}/podman/podman.sock' "$T"
  assert_grep -qF 'name: podman.socket' "$T"
  assert_grep -qF 'scope: user' "$T"
  # Root's socket is never a target, and nothing widens access to it.
  grep -vE '^[[:space:]]*#' "$T" > "$BATS_TEST_TMPDIR/code"
  refute_grep -qE 'L\+?[[:space:]].*/run/podman/podman\.sock' "$BATS_TEST_TMPDIR/code"
  refute_grep -qE 'chmod|setfacl|chgrp|SocketGroup|SocketMode' "$BATS_TEST_TMPDIR/code"
  refute_grep -qE 'SocketGroup|SocketMode|/run/podman' "$D/templates/runner-dotenv.j2"
  # And the effective tmpfiles.d config is read back, so a package file under another
  # name cannot keep the old link.
  assert_grep -qF 'systemd-tmpfiles --cat-config' "$T"
  assert_grep -qF '_pds_lines | length == 1' "$T"
}

@test "gh-runner: the deploy proves a hook-shaped docker create where jobs run" {
  # The uid-map check passed while every container job failed on its mounts, so the deploy
  # repeats the hooks' create with the runner's full mount set, inside the user manager.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local block
  block=$(sed -n '/^    - name: "Confirm a job container can be created with the runner.s mounts/,/^    - name: "Report"$/p' "$PB")
  [ -n "$block" ]
  assert_contains "$block" 'systemd-run --user --wait --pipe --collect --quiet'
  assert_contains "$block" '--property=NoNewPrivileges="$nnp"'
  assert_contains "$block" '"$H/job-started.sh"'
  local m
  for m in '-v=/var/run/docker.sock:/var/run/docker.sock' '-v="$W":/__w' \
           '-v="$H/externals":/__e:ro' '-v="$W/_temp":/__w/_temp' \
           '-v="$W/_actions":/__w/_actions' '-v="$W/_tool":/__w/_tool' \
           '-v="$W/_temp/_github_home":/github/home' \
           '-v="$W/_temp/_github_workflow":/github/workflow'; do
    assert_contains "$block" "$m"
  done
  assert_contains "$block" "'create=ok' not in _mountprobe.stdout_lines"
  assert_contains "$block" "'ping=OK' not in _mountprobe.stdout_lines"
}

@test "gh-runner: the hooks' docker reaches the account's podman API through DOCKER_HOST, and .env sets no PATH" {
  # Design D4: Docker's CLI client against the account's rootless podman API socket. The
  # hooks pass DOCKER_* through to every `docker` they start (runner-container-hooks
  # v0.8.1, utils.ts optionsWithDockerEnvs), so DOCKER_HOST in .env reaches each call,
  # while the job's HOME=/github/home never reaches podman (docs/MISTAKES.md 10.29).
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local E="$D/templates/runner-dotenv.j2"
  assert_grep -qxF 'DOCKER_HOST=unix:///run/user/{{ github_runner_uid }}/podman/podman.sock' "$E"
  # The #556 wrapper and its PATH line are gone: the runner's PATH is the user manager's,
  # where /usr/bin/docker is Docker's client.
  grep -vE '^[[:space:]]*#' "$E" > "$BATS_TEST_TMPDIR/dotenv-code"
  refute_grep -qE '^PATH=' "$BATS_TEST_TMPDIR/dotenv-code"
  refute_grep -qF '_bin' "$BATS_TEST_TMPDIR/dotenv-code"
  [ ! -e "$D/templates/docker-wrapper.sh.j2" ]
  # Rendered, the line names the uid the deploy looked up.
  sed -e 's#{{ github_runner_home }}#/opt/r#g' -e 's#{{ github_runner_uid }}#1001#g' "$E" \
    > "$BATS_TEST_TMPDIR/dotenv"
  refute_grep -qF '{{' "$BATS_TEST_TMPDIR/dotenv"
  assert_grep -qxF 'DOCKER_HOST=unix:///run/user/1001/podman/podman.sock' "$BATS_TEST_TMPDIR/dotenv"
  # The template task hands the template the looked-up uid, so the lookup comes first.
  local t
  t=$(task_block "$PB" "Template the runner's declaration, job env and job hooks")
  [ -n "$t" ]
  assert_contains "$t" 'github_runner_uid: "{{ _runner_uid }}"'
  assert_contains "$t" '{ src: "runner-dotenv.j2", dest: "{{ _home }}/.env", mode: "0640" }'
  assert_precedes "$PB" '_runner_uid: "\{\{ getent_passwd' "name: \"Template the runner's declaration, job env and job hooks\""
  # The runner applies .env only when it starts; a .env change already restarts it.
  assert_grep -qF "or ('runner-dotenv.j2' in (_runner_files.results | default([])" "$PB"
}

@test "gh-runner: the deploy requires Docker's CLI client and removes the old wrapper" {
  # The runtime install (install-podman.yml, podman_docker_api_client) owns the package;
  # the deploy refuses a host where /usr/bin/docker is still the podman-docker shim, which
  # fails every container job, before it registers or restarts anything.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local r a
  r=$(task_block "$PB" 'Read which package provides the docker the hooks will run')
  [ -n "$r" ]
  assert_contains "$r" 'dpkg-query -S /usr/bin/docker'
  assert_contains "$r" 'check_mode: false'
  assert_contains "$r" 'changed_when: false'
  a=$(task_block "$PB" "Require Docker's CLI client, not the podman-docker shim")
  [ -n "$a" ]
  assert_contains "$a" "that: \"'owner=docker-ce-cli' in _docker_owner.stdout_lines\""
  refute_contains "$a" 'when:'
  assert_precedes "$PB" "name: \"Require Docker's CLI client, not the podman-docker shim\"" 'name: "Install and register the runner"'
  # A host deployed by #556 carries _bin/docker; the deploy removes it.
  local w
  w=$(task_block "$PB" 'Remove the docker wrapper an earlier deploy installed')
  [ -n "$w" ]
  assert_contains "$w" 'path: "{{ _home }}/_bin"'
  assert_contains "$w" 'state: absent'
  grep -vE '^[[:space:]]*#' "$PB" > "$BATS_TEST_TMPDIR/pb-code"
  refute_grep -qF 'docker-wrapper.sh.j2' "$BATS_TEST_TMPDIR/pb-code"
}

@test "gh-runner: the deploy probe runs docker the way the hooks do, environment included" {
  # The 10.24 probe ran `docker create` with the user manager's environment and passed
  # while every container job failed with `cannot resolve /github/home` (MISTAKES 10.25).
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local block
  block=$(sed -n '/^    - name: "Confirm a job container can be created with the runner.s mounts/,/^    - name: "Report"$/p' "$PB")
  [ -n "$block" ]
  # `docker` is found the way the hooks find it, it is Docker's client, and DOCKER_HOST
  # is the deployed .env's, which must be the account's own podman API socket.
  assert_contains "$block" 'dk=$(command -v docker)'
  assert_contains "$block" 'echo "client=$(dpkg-query -S "$dk" | cut -d: -f1)"'
  assert_contains "$block" "dh=\$(sed -n 's/^DOCKER_HOST=//p' \"\$H/.env\")"
  assert_contains "$block" '[ "$dh" = "unix:///run/user/$(id -u)/podman/podman.sock" ]'
  # `pull`-shaped calls: DOCKER_HOST alone. And no `system migrate`: it stops running
  # containers, so it could stop a job that started after the uid-map check.
  printf '%s\n' "$block" | grep -vE '^[[:space:]]*#' > "$BATS_TEST_TMPDIR/probe-code"
  refute_grep -qF 'system migrate' "$BATS_TEST_TMPDIR/probe-code"
  assert_contains "$block" 'env -i DOCKER_HOST="$dh" "$dk" import "$src/rootfs.tar" "$img"'
  assert_contains "$block" 'env -i DOCKER_HOST="$dh" "$dk" image inspect "$img"'
  # The `create`: the job's variables plus DOCKER_HOST, with -e HOME, on the same image.
  assert_contains "$block" 'env -i HOME=/github/home GITHUB_ACTIONS=true CI=true DOCKER_HOST="$dh" "$dk" create --name "$probe"'
  assert_contains "$block" '-e HOME -e GITHUB_ACTIONS=true -e CI=true'
  assert_contains "$block" "grep -qF '\"HOME=/github/home\"' <<<\"\$cfg\""
  # Every engine call in the probe body runs under `env -i`, never in the unit's own
  # environment.
  printf '%s\n' "$block" > "$BATS_TEST_TMPDIR/block"
  refute_grep -qE '^[[:space:]]*(docker|podman|"\$dk")[[:space:]]' "$BATS_TEST_TMPDIR/block"
  grep -F '"$dk" ' "$BATS_TEST_TMPDIR/probe-code" | grep -vF 'dpkg-query' > "$BATS_TEST_TMPDIR/dk-calls"
  [ -s "$BATS_TEST_TMPDIR/dk-calls" ]
  run awk '!/env -i /' "$BATS_TEST_TMPDIR/dk-calls"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  local r
  for r in "'docker=/usr/bin/docker' not in _mountprobe.stdout_lines" \
           "'client=docker-ce-cli' not in _mountprobe.stdout_lines" \
           "('docker_host=unix:///run/user/' ~ _runner_uid ~ '/podman/podman.sock') not in _mountprobe.stdout_lines" \
           "'import=ok' not in _mountprobe.stdout_lines" \
           "'create=ok' not in _mountprobe.stdout_lines" \
           "'home=job' not in _mountprobe.stdout_lines" \
           "'ping=OK' not in _mountprobe.stdout_lines"; do
    assert_contains "$block" "$r"
  done
}

@test "gh-runner: the hooks smoke harness reproduces the shim failure and requires the client's full cycle" {
  # hooks-smoke/ is the D4 spike as code: the real hooks, podman 4.9.3, both `docker`s.
  # Its pass means nothing unless it also sees the shim fail the way the runners did.
  local S="$D/hooks-smoke"
  [ -x "$S/run.sh" ]
  [ -x "$S/hooks-cycle.sh" ]
  assert_grep -qF "want 'RESULT shim prepare_job=failed'" "$S/hooks-cycle.sh"
  assert_grep -qF "grep -qF 'cannot resolve /github/home' /tmp/prepare-shim.log" "$S/hooks-cycle.sh"
  assert_grep -qF 'for r in prepare_job=ok run_script_step=ok step_home=job workspace_mount=ok cleanup_job=ok containers_left=0; do' "$S/hooks-cycle.sh"
  assert_grep -qF 'cycle client "$SYS_PATH" "DOCKER_HOST=unix://$SOCK"' "$S/hooks-cycle.sh"
  # The hooks are verified against the release's published digest, never a constant.
  assert_grep -qF 'refusing to run unverified hooks' "$S/run.sh"
  assert_grep -qF 'if [ "$got" != "$want" ]; then' "$S/run.sh"
  # Same client pin as install-podman.yml, so the harness tests what the hosts get.
  local pin
  pin=$(sed -n "s/.*podman_docker_api_client_version | default('\([^']*\)').*/\1/p" \
    "$BATS_TEST_DIRNAME/../playbooks/install-podman.yml")
  [ -n "$pin" ]
  assert_grep -qF "DOCKER_CLI_VERSION=\"\${DOCKER_CLI_VERSION:-$pin}\"" "$S/run.sh"
}

# ── restarts reach the Listener (docs/MISTAKES.md 10.27) ─────────────────────────
# Until 2026-10-12 the unit had KillMode=process and started run.sh, which passes no
# signal on: every restart signalled run.sh alone, the Listener that held the session
# kept running and taking jobs, and a new one was stacked beside it. Both hosts carried
# three Listeners, and the one serving jobs dated from boot, so no unit or .env change
# since then had reached it.

@test "gh-runner: a stop reaches the Listener through run.sh, and leaves nothing in the cgroup" {
  local U="$D/templates/actions-runner.service.j2"
  grep -vE '^[[:space:]]*#' "$U" > "$BATS_TEST_TMPDIR/unit"
  # run.sh turns TERM into SIGINT for run-helper.sh's process group, the Listener's own
  # graceful stop, only when this is set (actions/runner run.sh, runWithManualTrap).
  assert_grep -qxF 'Environment=RUNNER_MANUALLY_TRAP_SIG=1' "$BATS_TEST_TMPDIR/unit"
  assert_grep -qxF 'ExecStart={{ github_runner_home }}/run.sh' "$BATS_TEST_TMPDIR/unit"
  # SIGTERM to run.sh only, then SIGKILL to whatever is left in the cgroup.
  assert_grep -qxF 'KillMode=mixed' "$BATS_TEST_TMPDIR/unit"
  assert_grep -qxF 'KillSignal=SIGTERM' "$BATS_TEST_TMPDIR/unit"
  refute_grep -qE '^KillMode=(process|none)' "$BATS_TEST_TMPDIR/unit"
  refute_grep -qE '^SendSIGKILL=(no|false|off|0)' "$BATS_TEST_TMPDIR/unit"
  # run.sh exits 143 after a trapped TERM.
  assert_grep -qxF 'SuccessExitStatus=143' "$BATS_TEST_TMPDIR/unit"
}

@test "gh-runner: the deploy never restarts the unit in place; it quiesces it, then starts it" {
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  # Structural, not textual. A line grep missed `state: "restarted"` and could not tell the
  # runner's unit from another one. Every task in every play (blocks, rescue, always and
  # handlers included) that restarts a unit, by a service module or by systemctl in a shell,
  # must name exactly systemd-binfmt.service: the one restart this playbook makes, which
  # registers the arm64 emulator ("Register the arm64 binfmt handler now"). The runner's own
  # unit is never restarted in place, because a restart stops the Listener holding a job; it
  # goes through the quiesce, then the start. The walk must reach that start task, or it has
  # checked nothing.
  python3 - "$PB" <<'PYTHON'
import re
import sys

import yaml

ALLOWED_RESTART_UNITS = {"systemd-binfmt.service"}
RUNNER_UNIT = "actions-runner.service"
SERVICE_MODULES = {"systemd_service", "systemd", "service"}
SHELL_MODULES = {"command", "shell"}


def short(key):
    for prefix in ("ansible.builtin.", "ansible.legacy."):
        if key.startswith(prefix):
            return key[len(prefix):]
    return key


def walk(tasks):
    for task in tasks or []:
        if not isinstance(task, dict):
            continue
        yield task
        for section in ("block", "rescue", "always"):
            yield from walk(task.get(section))


with open(sys.argv[1]) as source:
    plays = yaml.safe_load(source)

tasks = []
for play in plays:
    for section in ("pre_tasks", "tasks", "post_tasks", "handlers"):
        tasks.extend(walk(play.get(section)))

failures = []
reached_runner_unit = False
for task in tasks:
    for key, args in task.items():
        module = short(key)
        if module in SERVICE_MODULES and isinstance(args, dict):
            if args.get("name") == RUNNER_UNIT:
                reached_runner_unit = True
            if args.get("state") == "restarted" and args.get("name") not in ALLOWED_RESTART_UNITS:
                failures.append(f"{task.get('name')!r} restarts {args.get('name')!r} in place")
        if module in SHELL_MODULES:
            cmd = args if isinstance(args, str) else (args or {}).get("cmd", "")
            if re.search(r"systemctl\b.*\brestart\b", str(cmd)):
                failures.append(f"{task.get('name')!r} restarts a unit from a shell command")

if not reached_runner_unit:
    failures.append(f"the walk never reached the {RUNNER_UNIT} task, so nothing was checked")
if failures:
    print("\n".join(failures), file=sys.stderr)
    sys.exit(1)
PYTHON
  local q s
  q=$(grep -nF '    - name: "Drain, stop and empty the runner'"'"'s unit"' "$PB" | cut -d: -f1)
  s=$(grep -nF '    - name: "Reload the account'"'"'s systemd and start the runner"' "$PB" | cut -d: -f1)
  [ -n "$q" ]
  [ -n "$s" ]
  # The quiesce runs BEFORE the daemon reload: on a host still on the KillMode=process
  # unit, a reload first would make the stop SIGKILL the Listener that holds the job.
  [ "$q" -lt "$s" ]
  local block
  block=$(sed -n '/^    - name: "Drain, stop and empty the runner.s unit"$/,/^    - name: "Reload the account/p' "$PB")
  assert_contains "$block" 'ansible.builtin.command: "{{ _deploy_dir }}/deploy.sh quiesce"'
  # Persistent only: on the ephemeral lifecycle the supervisor starts each runner.
  assert_contains "$block" "when: _lifecycle == 'persistent' and _runner_restart | bool and not ansible_check_mode"
  assert_contains "$block" "RUNNER_DRAIN_SECONDS: \"{{ github_runner_drain_seconds | default(600) }}\""
  # A restart is also due when the processes are not in the promised state, so a run
  # after a failed one converges, not only one that changed a file.
  assert_grep -qF "or (_runner_converged | difference(_procs_before.stdout_lines) | length > 0)" "$PB"
  # A dry run reads the host's checkout as it is, which may predate `procs`: it reports a
  # restart instead of failing. A real run fails on any probe error.
  assert_grep -qF 'failed_when: _procs_before.rc != 0 and not ansible_check_mode' "$PB"
  assert_grep -qF 'failed_when: _procs.rc != 0 and not ansible_check_mode' "$PB"
}

@test "gh-runner: quiesce drains, stops, signals Listeners gracefully, then kills the rest" {
  # kill is a bash builtin, so a PATH stub cannot see it: an exported kill function stands in for it
  # inside deploy.sh and prints each signal. If the export stopped reaching deploy.sh, no SIG line would
  # print and the order checks below would fail.
  _fake_runner
  mkdir -p "$F/cgroup$UCG"
  echo 999990 > "$F/cgroup$UCG/cgroup.procs"
  _fake_proc 999999 Runner.Listener "$(id -u)" -5000 "$UCG" 0 4026531837
  cat > "$F/bin/systemctl" <<STUB
#!/usr/bin/env bash
case "\$*" in
  *--property=ControlGroup*) echo "$UCG" ;;
  "--user stop actions-runner.service") echo STOP ;;
esac
STUB
  chmod +x "$F/bin/systemctl"
  # The exported function must be what a child bash calls for kill, or deploy.sh would signal real pids.
  run bash -c 'kill() { :; }; export -f kill; exec env bash -c "type -t kill"'
  [ "$output" = "function" ]
  run bash -c 'kill() { echo "SIG $*"; }; export -f kill; exec env PATH="$1:$PATH" RUNNER_ENV_FILE="$2" RUNNER_PROC_ROOT="$3" RUNNER_CGROUP_ROOT="$4" RUNNER_DRAIN_SECONDS=0 RUNNER_STOP_GRACE_SECONDS=0 RUNNER_KILL_WAIT_SECONDS=0 "$5" quiesce' _ "$F/bin" "$F/runner.env" "$P" "$F/cgroup" "$SH"
  [ "$status" -ne 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_contains "$output" "still in the cgroup of actions-runner.service after SIGKILL: 999990"
  # Order: drain, stop, SIGINT to the Listener, SIGKILL to the cgroup's leftover and the Listener.
  local out="$BATS_TEST_TMPDIR/out"
  assert_precedes "$out" '^drained=yes$' '^STOP$'
  assert_precedes "$out" '^STOP$' '^signalled=1$'
  assert_precedes "$out" '^signalled=1$' '^SIG -INT 999999$'
  assert_precedes "$out" '^SIG -INT 999999$' '^SIG -KILL '
  assert_grep -qE '^SIG -KILL (.* )?999990( |$)' "$out"
  assert_grep -qE '^SIG -KILL (.* )?999999( |$)' "$out"
  # A Worker of the account still running is a job in progress: the drain reports it, then the stop
  # follows. An empty cgroup keeps this second run from waiting out the cgroup deadline.
  _fake_proc 999997 Runner.Worker "$(id -u)" -5000 "$UCG" 0 4026531837
  : > "$F/cgroup$UCG/cgroup.procs"
  run bash -c 'kill() { echo "SIG $*"; }; export -f kill; exec env PATH="$1:$PATH" RUNNER_ENV_FILE="$2" RUNNER_PROC_ROOT="$3" RUNNER_CGROUP_ROOT="$4" RUNNER_DRAIN_SECONDS=0 RUNNER_STOP_GRACE_SECONDS=0 RUNNER_KILL_WAIT_SECONDS=0 "$5" quiesce' _ "$F/bin" "$F/runner.env" "$P" "$F/cgroup" "$SH"
  printf '%s\n' "$output" > "$out"
  assert_precedes "$out" '^drained=no$' '^STOP$'
}

# A fabricated /proc and a stub systemctl for `deploy.sh procs` and `quiesce`.
_fake_runner() {
  F="$BATS_TEST_TMPDIR/fake"
  P="$F/proc"
  RH="$F/home"
  mkdir -p "$P/self/ns" "$RH" "$F/bin" "$F/cgroup"
  printf 'RUNNER_HOME=%s\nRUNNER_VERSION=2.336.0\nRUNNER_NAME=t\nRUNNER_LABELS=t\nRUNNER_GROUP=t\nRUNNER_ORG_URL=https://example.invalid\nHOOKS_VERSION=0.8.1\n' \
    "$RH" > "$F/runner.env"
  : > "$RH/.env"
  printf 'if [[ -z "$RUNNER_MANUALLY_TRAP_SIG" ]]; then run; else runWithManualTrap; fi\n' > "$RH/run.sh"
  ENV_MTIME=$(stat -c %Y "$RH/.env" 2>/dev/null || stat -f %m "$RH/.env")
  HZ=$(getconf CLK_TCK)
  BTIME=$((ENV_MTIME - 10000))
  printf 'cpu 0 0 0 0\nbtime %s\n' "$BTIME" > "$P/stat"
  ln -s 'user:[4026531837]' "$P/self/ns/user"
  UCG=/user.slice/user-1001.slice/user@1001.service/app.slice/actions-runner.service
  MAIN=0
  STOP_RC=0
}

# _fake_proc PID COMM UID SECONDS_AFTER_ENV CGROUP NNP USERNS
_fake_proc() {
  local d="$P/$1" ticks
  ticks=$(( (10000 + $4) * HZ ))
  mkdir -p "$d/ns"
  printf '%s\n' "$2" > "$d/comm"
  printf 'Name:\t%s\nUid:\t%s\t%s\t%s\t%s\nNoNewPrivs:\t%s\n' "$2" "$3" "$3" "$3" "$3" "$6" > "$d/status"
  printf '%s (%s) S 1 1 1 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 %s 0 0\n' "$1" "$2" "$ticks" > "$d/stat"
  printf '0::%s\n' "$5" > "$d/cgroup"
  ln -s "user:[$7]" "$d/ns/user"
}

_run_deploy() {
  cat > "$F/bin/systemctl" <<STUB
#!/usr/bin/env bash
case "\$*" in
  *--property=ControlGroup*) echo "${STUB_CG-$UCG}" ;;
  *--property=MainPID*) echo "$MAIN" ;;
  *" stop "*) exit $STOP_RC ;;
esac
STUB
  chmod +x "$F/bin/systemctl"
  run env PATH="$F/bin:$PATH" RUNNER_ENV_FILE="$F/runner.env" RUNNER_PROC_ROOT="$P" \
    RUNNER_CGROUP_ROOT="$F/cgroup" RUNNER_DRAIN_SECONDS=0 RUNNER_STOP_GRACE_SECONDS=0 \
    RUNNER_KILL_WAIT_SECONDS=1 \
    "$SH" "$@"
}

@test "gh-runner: procs sees the stacked Listeners that a MainPID check could not" {
  # The state found on both hosts on 2026-10-12: run.sh fresh from the last restart, the
  # Listener that holds the session dating from boot with its Worker, and two Listeners
  # from later restarts. The main process alone reads clean.
  _fake_runner
  local me
  me=$(id -u)
  MAIN=300
  _fake_proc 300 bash "$me" 60 "$UCG" 0 4026531837
  _fake_proc 1020 Runner.Listener "$me" -5000 "$UCG" 1 4026531837
  _fake_proc 1500 Runner.Worker "$me" 50 "$UCG" 1 4026531837
  _fake_proc 2001 Runner.Listener "$me" 30 "$UCG" 0 4026531837
  _fake_proc 2002 Runner.Listener "$me" 70 "$UCG" 0 4026531837
  _run_deploy procs
  [ "$status" -eq 0 ]
  assert_contains "$output" "main pid=300 start=$((ENV_MTIME + 60)) cgroup=$UCG NoNewPrivs=0 userns=host"
  assert_contains "$output" "listener pid=1020 start=$((ENV_MTIME - 5000)) cgroup=$UCG NoNewPrivs=1 userns=host"
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'listeners=3' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'workers=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'outside_cgroup=0' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'started_before_env=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'no_new_privs=2' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'private_userns=0' "$BATS_TEST_TMPDIR/out"
}

@test "gh-runner: procs reports a converged runner with every line the deploy requires" {
  _fake_runner
  local me line
  me=$(id -u)
  MAIN=300
  _fake_proc 300 bash "$me" 60 "$UCG" 0 4026531837
  _fake_proc 301 Runner.Listener "$me" 61 "$UCG" 0 4026531837
  _fake_proc 302 Runner.Worker "$me" 90 "$UCG" 0 4026531837
  # Another account's process of the same name is not this runner's.
  _fake_proc 400 Runner.Listener "$((me + 1))" -5000 /system.slice/other.service 1 4026531837
  _run_deploy procs
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  # Every line of the playbook's _runner_converged list, read from the playbook.
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  sed -n '/^    _runner_converged:$/,/^$/p' "$PB" | sed -n 's/^      - //p' > "$BATS_TEST_TMPDIR/want"
  [ "$(wc -l < "$BATS_TEST_TMPDIR/want")" -eq 6 ]
  while IFS= read -r line; do
    assert_grep -qxF "$line" "$BATS_TEST_TMPDIR/out"
  done < "$BATS_TEST_TMPDIR/want"
}

@test "gh-runner: procs flags a Listener outside the unit's cgroup, in a private namespace, or old" {
  _fake_runner
  local me
  me=$(id -u)
  _fake_proc 301 Runner.Listener "$me" 61 /user.slice/user-1001.slice/session-3.scope 0 4026532999
  _fake_proc 302 Runner.Listener "$me" -1 "$UCG" 0 4026531837
  _run_deploy procs
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'listeners=2' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'outside_cgroup=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'private_userns=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'started_before_env=1' "$BATS_TEST_TMPDIR/out"
  # And a run.sh that does not honour the trap variable is reported.
  : > "$RH/run.sh"
  _run_deploy procs
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'run_sh_traps=no' "$BATS_TEST_TMPDIR/out"
}

@test "gh-runner: quiesce on a first deploy finds nothing to stop, and a failed stop fails it" {
  _fake_runner
  STUB_CG='' STOP_RC=5 _run_deploy quiesce
  [ "$status" -eq 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'drained=yes' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'signalled=0' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'remaining=0' "$BATS_TEST_TMPDIR/out"
  STOP_RC=1 _run_deploy quiesce
  [ "$status" -ne 0 ]
}

@test "gh-runner: quiesce with no cgroup found still signals the account's Listeners, and fails closed" {
  # A cgroup layout the search does not know must not let a leftover Listener through
  # (CodeRabbit on #563). The fabricated Listener is no real process, so it survives
  # SIGINT and SIGKILL, and quiesce must fail rather than report success.
  _fake_runner
  _fake_proc 999999 Runner.Listener "$(id -u)" -5000 "$UCG" 0 4026531837
  STUB_CG='' _run_deploy quiesce
  [ "$status" -ne 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'signalled=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'remaining=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qF 'Listeners of this account still running after SIGKILL: 999999' "$BATS_TEST_TMPDIR/out"
}

@test "gh-runner: quiesce also stops a Listener of the account outside the unit's cgroup" {
  # procs counts it (outside_cgroup), so quiesce must stop it too, or every later deploy
  # fails its verify with no way to converge (CodeRabbit on #563).
  _fake_runner
  mkdir -p "$F/cgroup$UCG"
  : > "$F/cgroup$UCG/cgroup.procs"
  _fake_proc 999998 Runner.Listener "$(id -u)" -5000 /user.slice/user-1001.slice/session-3.scope 0 4026531837
  _run_deploy quiesce
  [ "$status" -ne 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'signalled=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qxF 'remaining=1' "$BATS_TEST_TMPDIR/out"
  assert_grep -qF 'Listeners of this account still running after SIGKILL: 999998' "$BATS_TEST_TMPDIR/out"
}

@test "gh-runner: the deploy verifies the Listener after the start, not only the unit" {
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  local CHECK="$BATS_TEST_TMPDIR/check-order.py"
  cat > "$CHECK" <<'PY'
import sys
import yaml

with open(sys.argv[1]) as fh:
    plays = yaml.safe_load(fh) or []

flat = []

def walk(tasks):
    for t in tasks or []:
        if not isinstance(t, dict):
            continue
        if any(k in t for k in ("block", "rescue", "always")):
            walk(t.get("block"))
            walk(t.get("rescue"))
            walk(t.get("always"))
        else:
            flat.append(t)

for play in plays:
    if not isinstance(play, dict):
        continue
    for key in ("pre_tasks", "tasks", "post_tasks"):
        walk(play.get(key))

def mod(t, short):
    return t.get("ansible.builtin." + short, t.get(short))

def is_start(t):
    a = mod(t, "systemd_service")
    return isinstance(a, dict) and a.get("name") == "actions-runner.service" and "started" in str(a.get("state"))

def is_probe(t):
    c = mod(t, "command")
    return isinstance(c, str) and c == "{{ _deploy_dir }}/deploy.sh procs" and t.get("register") == "_procs"

def is_verify(t):
    a = mod(t, "assert")
    if not isinstance(a, dict):
        return False
    that = a.get("that")
    that = that if isinstance(that, list) else [that]
    return ("_runner_converged | difference(_procs.stdout_lines) | length == 0" in that
            and "not ansible_check_mode" in str(t.get("when")))

def one(name, pred):
    hits = [i for i, t in enumerate(flat) if pred(t)]
    if len(hits) != 1:
        sys.exit("%s: %d matching tasks, want exactly 1" % (name, len(hits)))
    return hits[0]

s = one("start", is_start)
p = one("probe", is_probe)
v = one("verify", is_verify)
if not (s < p < v):
    sys.exit("order wrong: start=%d probe=%d verify=%d" % (s, p, v))
print("order ok: start=%d probe=%d verify=%d" % (s, p, v))
PY
  run python3 -B "$CHECK" "$PB"
  [ "$status" -eq 0 ]
  assert_contains "$output" "order ok"
}

# ── install / upgrade, exercised ──────────────────────────────────────────────
# These run the real deploy.sh install against a sandboxed RUNNER_HOME. curl serves
# locally built releases whose bin/Runner.Listener is a script that reports its
# version, and systemctl records what it was asked to do. A grep for an upgrade
# function would pass for a function that never runs (docs/MISTAKES.md 2.13); these
# assert what the install leaves on disk and what it logs.

# Build a fake runner release $1 into the served directory. Its top level matches the
# real tarball's (2.336.0 and 2.338.0 ship bin/, externals/, config.sh, env.sh, run.sh,
# safe_sleep.sh and the run-helper templates). Extra entries can be added with $2.
_fake_runner_release() {
  local ver="$1" extra="${2:-}" src="$BATS_TEST_TMPDIR/src-$1"
  rm -rf "$src"
  mkdir -p "$src/bin" "$src/externals/node24"
  if [ -n "${REPORTS_ONCE_PLACED:-}" ]; then
    # Reports the declared version while staged, another once swapped into place.
    printf '#!/bin/sh\ncase "$0" in */_install.*) echo "%s" ;; *) echo "%s" ;; esac\n' "$ver" "$REPORTS_ONCE_PLACED" > "$src/bin/Runner.Listener"
  else
    printf '#!/bin/sh\n[ "$1" = "--version" ] && echo "%s"\n' "${REPORTS:-$ver}" > "$src/bin/Runner.Listener"
  fi
  chmod +x "$src/bin/Runner.Listener"
  echo "$ver" > "$src/bin/release.txt"
  for f in config.sh env.sh run.sh safe_sleep.sh run-helper.sh.template run-helper.cmd.template; do
    printf '#!/bin/sh\n# %s %s\n' "$f" "$ver" > "$src/$f"
    chmod +x "$src/$f"
  done
  [ -z "$extra" ] || echo "shipped by the release" > "$src/$extra"
  tar czf "$SERVE/actions-runner-linux-x64-${ver}.tar.gz" -C "$src" .
}

# Build a fake hooks release $1: a zip holding one index.js, like the real one.
_fake_hooks_release() {
  local ver="$1" src="$BATS_TEST_TMPDIR/hooks-$1"
  rm -rf "$src"
  mkdir -p "$src"
  echo "// hooks $ver" > "$src/index.js"
  (cd "$src" && zip -q "$SERVE/actions-runner-hooks-docker-${ver}.zip" index.js)
}

# sha256 of file $1, as deploy.sh computes it.
_sha() { sha256sum "$1" | cut -d' ' -f1; }

# Write runner.env for the declared versions, with the served artefacts' real digests.
_declare() {
  local rver="$1" hver="$2"
  cat > "$ENVF" <<EOF
RUNNER_HOME=$RH
RUNNER_NAME=gh-runner-test
RUNNER_ORG_URL=https://github.com/example-org
RUNNER_GROUP=test-group
RUNNER_LABELS=self-hosted,test
RUNNER_VERSION=$rver
HOOKS_VERSION=$hver
RUNNER_SHA256=$(_sha "$SERVE/actions-runner-linux-x64-${rver}.tar.gz")
HOOKS_SHA256=$(_sha "$SERVE/actions-runner-hooks-docker-${hver}.zip")
EOF
}

# Run deploy.sh install in the sandbox; extra NAME=value arguments go into its env.
_install() {
  run env -u XDG_RUNTIME_DIR PATH="$STUBS:$PATH" RUNNER_ENV_FILE="$ENVF" RUNNER_STOP_WAIT=1 "$@" "$SH" install
}

# _run_sub <subcommand> <token>: run deploy.sh <subcommand> in the sandbox with the token on stdin,
# the way the playbook hands it over (configure and remove read it with `token=$(cat)`).
_run_sub() {
  run bash -c 'printf %s "$1" | env -u XDG_RUNTIME_DIR PATH="$2:$PATH" RUNNER_ENV_FILE="$3" RUNNER_STOP_WAIT=1 "$4" "$5"' \
    _ "$2" "$STUBS" "$ENVF" "$SH" "$1"
}

# A configured runner at version $1 with hooks $2: what an existing host looks like.
_existing_host() {
  _fake_runner_release "$1"
  _fake_hooks_release "$2"
  _declare "$1" "$2"
  _install
  [ "$status" -eq 0 ]
  for f in .runner .credentials .credentials_rsaparams .env .path; do
    echo "registration $f" > "$RH/$f"
  done
  mkdir -p "$RH/config" "$RH/_work/repo"
  echo "declared" > "$RH/config/runner.env.keep"
  echo "job" > "$RH/_work/repo/file"
  : > "$CALLS"
}

# Sandbox paths, plus curl / systemctl / pgrep stubs that record or serve locally.
_setup_sandbox() {
  RH="$BATS_TEST_TMPDIR/home"
  SERVE="$BATS_TEST_TMPDIR/serve"
  STUBS="$BATS_TEST_TMPDIR/stubs"
  ENVF="$BATS_TEST_TMPDIR/runner.env"
  CALLS="$BATS_TEST_TMPDIR/calls"
  mkdir -p "$RH" "$SERVE" "$STUBS"
  : > "$CALLS"
  # curl -fsSL --retry 3 --retry-delay 2 -o DEST URL: serve URL's basename locally.
  cat > "$STUBS/curl" <<EOF
#!/usr/bin/env bash
dest=""; url=""
while [ \$# -gt 0 ]; do
  case "\$1" in -o) dest="\$2"; shift 2 ;; --retry|--retry-delay) shift 2 ;; -*) shift ;; *) url="\$1"; shift ;; esac
done
echo "curl \$url" >> "$CALLS"
cp "$SERVE/\$(basename "\$url")" "\$dest"
EOF
  cat > "$STUBS/systemctl" <<EOF
#!/usr/bin/env bash
echo "systemctl \$* XDG_RUNTIME_DIR=\${XDG_RUNTIME_DIR:-}" >> "$CALLS"
EOF
  # No runner process is alive in the sandbox unless a test says so.
  cat > "$STUBS/pgrep" <<EOF
#!/usr/bin/env bash
[ -f "$BATS_TEST_TMPDIR/alive" ] && cat "$BATS_TEST_TMPDIR/alive"
exit 0
EOF
  chmod +x "$STUBS"/*
  # macOS has shasum, not sha256sum; CI (Ubuntu) has both.
  if ! command -v sha256sum >/dev/null 2>&1; then
    printf '#!/bin/sh\nexec shasum -a 256 "$@"\n' > "$STUBS/sha256sum"
    chmod +x "$STUBS/sha256sum"
    PATH="$STUBS:$PATH"
  fi
}

@test "gh-runner: a fresh install reports the version it actually installed" {
  _setup_sandbox
  _fake_runner_release 2.338.0
  _fake_hooks_release 0.8.1
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -eq 0 ]
  assert_contains "$output" "installed runner 2.338.0"
  assert_contains "$output" "installed container hooks 0.8.1"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.338.0" ]
  [ "$(cat "$RH/_hooks/.hooks-version")" = "0.8.1" ]
  # Nothing was serving, so nothing was stopped or started.
  refute_grep -q 'systemctl' "$CALLS"
}

@test "gh-runner: the same declared version is a no-op" {
  _setup_sandbox
  _existing_host 2.338.0 0.8.1
  _install
  [ "$status" -eq 0 ]
  assert_contains "$output" "runner 2.338.0 already installed"
  assert_contains "$output" "container hooks 0.8.1 already installed"
  refute_contains "$output" "installed runner"
  refute_contains "$output" "upgraded"
  # No download, no service stop: the steady state does nothing at all.
  [ ! -s "$CALLS" ]
}

@test "gh-runner: a raised pin upgrades the runner and keeps every registration file" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  local before
  before=$(cd "$RH" && cat .runner .credentials .credentials_rsaparams .env .path config/runner.env.keep _work/repo/file)
  _fake_runner_release 2.338.0
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -eq 0 ]
  assert_contains "$output" "upgraded runner 2.336.0 -> 2.338.0"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.338.0" ]
  [ "$(cat "$RH/bin/release.txt")" = "2.338.0" ]
  # The registration, the rendered config and the job workspace are byte-identical.
  [ "$(cd "$RH" && cat .runner .credentials .credentials_rsaparams .env .path config/runner.env.keep _work/repo/file)" = "$before" ]
  # Stopped before the swap and started after it, on the account's own user bus.
  assert_grep -q '^systemctl --user stop actions-runner.service XDG_RUNTIME_DIR=/run/user/' "$CALLS"
  assert_grep -q '^systemctl --user start actions-runner.service' "$CALLS"
  [ "$(grep -n 'systemctl --user stop' "$CALLS" | cut -d: -f1)" -lt "$(grep -n 'systemctl --user start' "$CALLS" | cut -d: -f1)" ]
  # No staging or rollback copies, and no stale tarball, are left behind.
  [ ! -e "$RH/_previous" ]
  [ ! -e "$RH/_install.2.338.0" ]
  [ ! -e "$RH/actions-runner-linux-x64-2.336.0.tar.gz" ]
}

@test "gh-runner: a lower declared version is refused unless the downgrade is explicit" {
  _setup_sandbox
  _existing_host 2.338.0 0.8.1
  _fake_runner_release 2.336.0
  _declare 2.336.0 0.8.1
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "refusing to downgrade runner from 2.338.0 to 2.336.0"
  refute_contains "$output" "installed runner"
  # Refused before anything was fetched or stopped; the install is untouched.
  [ ! -s "$CALLS" ]
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.338.0" ]

  _install RUNNER_ALLOW_DOWNGRADE=1
  [ "$status" -eq 0 ]
  assert_contains "$output" "downgrading runner 2.338.0 -> 2.336.0"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
  [ "$(cat "$RH/.credentials")" = "registration .credentials" ]
}

@test "gh-runner: the container hooks upgrade, no-op and refuse a downgrade the same way" {
  _setup_sandbox
  _existing_host 2.338.0 0.8.0
  _fake_hooks_release 0.8.1
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -eq 0 ]
  assert_contains "$output" "upgraded container hooks 0.8.0 -> 0.8.1"
  assert_grep -qF '// hooks 0.8.1' "$RH/_hooks/index.js"
  [ ! -e "$RH/actions-runner-hooks-docker-0.8.0.zip" ]
  _declare 2.338.0 0.8.0
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "refusing to downgrade container hooks from 0.8.1 to 0.8.0"
  assert_grep -qF '// hooks 0.8.1' "$RH/_hooks/index.js"
}

@test "gh-runner: a bad digest on upgrade leaves the running install alone" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  _fake_runner_release 2.338.0
  _declare 2.338.0 0.8.1
  sed -i.bak 's/^RUNNER_SHA256=.*/RUNNER_SHA256=0000000000000000000000000000000000000000000000000000000000000000/' "$ENVF"
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "digest mismatch"
  refute_grep -q 'systemctl' "$CALLS"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
}

@test "gh-runner: a release reporting another version is never logged as installed" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  REPORTS=2.337.0 _fake_runner_release 2.338.0
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "contains runner '2.337.0', not the declared 2.338.0"
  refute_contains "$output" "installed runner"
  refute_contains "$output" "upgraded runner"
  refute_grep -q 'systemctl' "$CALLS"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
}

@test "gh-runner: a swap that does not take restores the old install and restarts it" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  REPORTS_ONCE_PLACED=9.9.9 _fake_runner_release 2.338.0
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "previous install restored"
  refute_contains "$output" "upgraded runner"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
  [ "$(cat "$RH/bin/release.txt")" = "2.336.0" ]
  [ "$(cat "$RH/.credentials")" = "registration .credentials" ]
  # Stopped for the swap, and started again on the restored install.
  [ "$(grep -n 'systemctl --user stop' "$CALLS" | cut -d: -f1)" -lt "$(grep -n 'systemctl --user start' "$CALLS" | cut -d: -f1)" ]
}

@test "gh-runner: a release that ships a host-owned file is refused" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  _fake_runner_release 2.338.0 .credentials
  _declare 2.338.0 0.8.1
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "ships .credentials, which this host owns"
  [ "$(cat "$RH/.credentials")" = "registration .credentials" ]
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
}

@test "gh-runner: an upgrade refuses to swap binaries under a runner that will not stop" {
  _setup_sandbox
  _existing_host 2.336.0 0.8.1
  _fake_runner_release 2.338.0
  _declare 2.338.0 0.8.1
  echo 2147483646 > "$BATS_TEST_TMPDIR/alive"
  _install
  [ "$status" -ne 0 ]
  assert_contains "$output" "refusing to swap binaries under them"
  refute_grep -q 'systemctl --user start' "$CALLS"
  [ "$("$RH/bin/Runner.Listener" --version)" = "2.336.0" ]
}

@test "gh-runner: the playbook pins 2.338.2 and gates on the installed version" {
  local PB="$BATS_TEST_DIRNAME/../playbooks/deploy-github-runner.yml"
  assert_grep -qF "github_runner_version | default('2.338.2')" "$PB"
  # The install runs with the user bus it needs to stop and start the service.
  task_block "$PB" "Install and register the runner" > "$BATS_TEST_TMPDIR/task"
  assert_grep -qF 'XDG_RUNTIME_DIR: "/run/user/{{ _runner_uid }}"' "$BATS_TEST_TMPDIR/task"
  assert_grep -qF 'RUNNER_ALLOW_DOWNGRADE:' "$BATS_TEST_TMPDIR/task"
  assert_precedes "$PB" "Resolve the runner account's uid" "Install and register the runner"
  # The report states the version the binary reports, not the pin.
  assert_grep -qF '{{ _home }}/bin/Runner.Listener --version' "$PB"
  assert_grep -qF "(_installed_version.stdout | default('') | trim) != _rver" "$PB"
  assert_grep -qF 'runner v{{ _installed_version.stdout | trim }}' "$PB"
}
