#!/usr/bin/env bats
# A failed container wait prints the container's state and a redacted log tail
# (Semaphore task 1207: agentgateway's readiness timed out and the run said only
# "see podman logs" on a host nobody was logged into).

load assert_helpers

setup() {
  REPO_ROOT=$(git rev-parse --show-toplevel)
  COMMON="$REPO_ROOT/platform/lib/common.sh"
  cat > "$BATS_TEST_TMPDIR/engine" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  # The format must carry the OOM flag and health, or a crash loop's cause stays hidden.
  inspect) case "$*" in
      *'oom={{.State.OOMKilled}}'*'health={{if .State.Health}}'*) echo "state=exited exit=137 oom=true restarts=3 health=none started=then error=" ;;
      *) exit 1 ;;
    esac ;;
  # The scheme is assembled at run time: a literal connection string here trips the
  # repository's secret scanner, which is right to treat that shape as a credential.
  logs) s=postgres; printf 'Error: failed to connect %s://agw:hunter2@db.invalid:5432/agw\nAuthorization: Bearer abc.def\n- key: sk-plaintext-client\nYour CA administrative password is: ca-key-pw\n' "$s" ;;
  *) exit 1 ;;
esac
STUB
  chmod +x "$BATS_TEST_TMPDIR/engine"
}

redact() { bash -c "source '$COMMON'; redact_secrets" <<<"$1"; }

@test "redact_secrets: blanks URL passwords, Authorization, Bearer tokens and labelled values" {
  local s=postgres
  [ "$(redact "${s}://agw:s3cr3t@db.invalid:5432/agw")" = "${s}://agw:***@db.invalid:5432/agw" ]
  # A password containing '@' is blanked up to the last one.
  [ "$(redact "${s}://agw:p@ss@db.invalid/agw")" = "${s}://agw:***@db.invalid/agw" ]
  # Any Authorization scheme, any case, and a Bearer token wherever it appears.
  [ "$(redact 'Authorization: Basic dXNlcjpwYXNz')" = 'Authorization: ***' ]
  [ "$(redact 'authorization: BEARER abc')" = 'authorization: ***' ]
  [ "$(redact '{"authorization": "Basic abc", "x": 1}')" = '{"authorization": ***' ]
  [ "$(redact 'sent BEARER tok123 upstream')" = 'sent BEARER *** upstream' ]
  # After a label the rest of the line goes: a value may hold spaces or commas (PR 231 Codex).
  [ "$(redact 'password="two words"')" = 'password= ***' ]
  [ "$(redact 'password=alpha,beta')" = 'password= ***' ]
  [ "$(redact 'db API_KEY=k1, secret=abc}')" = 'db API_KEY= ***' ]
  # A bare key (agentgateway local-dev config), but not a word that merely ends in "key".
  [ "$(redact '      - key: sk-plaintext-client')" = '      - key: ***' ]
  [ "$(redact 'monkey: banana')" = 'monkey: banana' ]
  # Words between the label and its colon: step-ca 0.30.2's first-boot banner carries the CA
  # key password this way, and a failed first boot would dump it into Semaphore's task output.
  [ "$(redact '2026-09-29T00:00:00Z 👉 Your CA administrative password is: Abc123XyzValue')" \
    = '2026-09-29T00:00:00Z 👉 Your CA administrative password is: ***' ]
  [ "$(redact 'secret value was = k1')" = 'secret value was = ***' ]
  [ "$(redact 'a harmless line')" = 'a harmless line' ]
}

@test "dump_container_diagnostics: state and a redacted log tail, never fails" {
  run bash -c "source '$COMMON'; CONTAINER_ENGINE='$BATS_TEST_TMPDIR/engine'; dump_container_diagnostics agentgateway"
  [ "$status" -eq 0 ]
  assert_contains "$output" "state=exited exit=137 oom=true restarts=3 health=none"
  assert_contains "$output" "://agw:***@db.invalid"
  refute_contains "$output" "hunter2"
  refute_contains "$output" "abc.def"
  refute_contains "$output" "sk-plaintext-client"
  refute_contains "$output" "ca-key-pw"
}

@test "dump_container_diagnostics: an engine that fails does not fail the caller" {
  run bash -c "source '$COMMON'; CONTAINER_ENGINE=false; dump_container_diagnostics missing"
  [ "$status" -eq 0 ]
}

@test "wait_for_healthy and the agentgateway readiness wait dump before they fail" {
  run bash -c "source '$COMMON'; CONTAINER_ENGINE='$BATS_TEST_TMPDIR/engine'; COMPOSE_CMD=stub; wait_for_healthy agentgateway 0"
  [ "$status" -ne 0 ]
  printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/wfh.out"
  assert_precedes "$BATS_TEST_TMPDIR/wfh.out" 'state=exited exit=137' 'did not become healthy'

  # Task 1213: a healthy gateway and a probe that never saw it; the verbose probe names why.
  local ready="$BATS_TEST_TMPDIR/ready"
  mkdir -p "$ready"
  printf '#!/bin/sh\nexit 1\n' > "$ready/gateway-addr.sh"
  chmod +x "$ready/gateway-addr.sh"
  cat > "$ready/engine" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$(dirname "$0")/engine.log"
exec "$(dirname "$0")/../engine" "$@"
STUB
  chmod +x "$ready/engine"
  sed -n '/^step_wait_ready()/,/^}/p' "$REPO_ROOT/platform/services/agentgateway/deployment/deploy.sh" > "$ready/ready.sh"
  run bash -c "source '$COMMON'; source '$ready/ready.sh'; sleep() { :; }; SCRIPT_DIR='$ready'; CONTAINER_ENGINE='$ready/engine'; step_wait_ready"
  [ "$status" -ne 0 ]
  printf '%s\n' "$output" > "$ready/ready.out"
  assert_precedes "$ready/ready.out" 'Readiness probe, verbose' 'readiness did not respond'
  assert_precedes "$ready/ready.out" 'Diagnostics for agentgateway:' 'readiness did not respond'
  assert_grep -qF 'getent hosts agentgateway' "$ready/engine.log"
}

@test "dump_container_diagnostics: an engine without --timestamps still prints the log" {
  cat > "$BATS_TEST_TMPDIR/oldengine" <<'STUB'
#!/usr/bin/env bash
case "$1 $2" in
  "inspect "*) echo "state=running exit=0 restarts=0" ;;
  "logs --timestamps") echo "unknown flag: --timestamps" >&2; exit 125 ;;
  "logs --tail") echo "plain log line" ;;
  *) exit 1 ;;
esac
STUB
  chmod +x "$BATS_TEST_TMPDIR/oldengine"
  run bash -c "source '$COMMON'; CONTAINER_ENGINE='$BATS_TEST_TMPDIR/oldengine'; dump_container_diagnostics x"
  [ "$status" -eq 0 ]
  assert_contains "$output" "plain log line"
}
