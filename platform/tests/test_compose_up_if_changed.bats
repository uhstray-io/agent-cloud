#!/usr/bin/env bats
# Behavioural tests for compose_up_if_changed (platform/lib/common.sh), the change-aware start
# authentik and o11y deploy through (operator decision 2026-10-04: recreate only on change —
# a second deploy with identical inputs is a true no-op).
#
# Each service's real deploy.sh runs against a stub container engine and a stub compose
# provider. The stubs keep every container's state in files (running, its inputs label, the
# image it runs) and list the containers only for the project's working-directory label. The
# compose stub plays `up -d --force-recreate`: it records the label the generated overlay
# carries for each service and moves every container to the image its tag names now.
# Run: bats platform/tests/test_compose_up_if_changed.bats

load assert_helpers

# svc_setup <service> <container...>: copy the service's deploy dir into a scratch tree.
svc_setup() {
  local svc="$1"; shift
  T="$BATS_TEST_TMPDIR/tree"
  D="$T/platform/services/$svc/deployment"
  S="$BATS_TEST_TMPDIR/state"
  mkdir -p "$T/platform/lib" "$T/bin" "$S/c" "$(dirname "$D")"
  cp "$REPO_ROOT/platform/lib/common.sh" "$T/platform/lib/"
  cp -R "$REPO_ROOT/platform/services/$svc/deployment" "$D"
  rm -f "$D/.env"
  printf 'SECRET=one\nO11Y_ZONE=example.test\nO11Y_AUTHENTIK_EDGE_IP=192.0.2.1\n' > "$D/.env"
  NAMES="$*"
  echo img-1 > "$S/image_now"
  echo 0 > "$S/recreates"

  cat > "$T/bin/engine" <<'STUB'
#!/usr/bin/env bash
S="$STUB_STATE"
echo "$*" >> "$S/engine.log"
if [ "$1" = image ] && [ "$2" = inspect ]; then cat "$S/image_now"; exit 0; fi
if [ "$1" = rm ]; then rm -rf "$S/c/${@: -1}"; exit 0; fi
# plane's deploy.sh asks the API whether the instance is closed; the test sets the answer.
if [ "$1" = exec ] && [ "$2" = plane-api ]; then [ -f "$S/plane_closed" ]; exit $?; fi
if [ "$1" = ps ]; then
  [ "$*" = "ps -a --filter label=com.docker.compose.project.working_dir=$STUB_DIR --format {{.Names}}" ] || exit 0
  for d in "$S"/c/*; do [ -d "$d" ] && basename "$d"; done; exit 0
fi
# A bare `inspect NAME` is an existence check: non-zero when there is no such container.
if [ "$1" = inspect ] && [ $# -eq 2 ]; then [ -d "$S/c/$2" ]; exit $?; fi
if [ "$1" = inspect ]; then
  if [ "$2" = --format ]; then fmt="$3" name="$4"; else fmt="${2#--format=}" name="$3"; fi
  c="$S/c/$name"; [ -d "$c" ] || exit 1
  case "$fmt" in
    *Health*) echo healthy ;;
    *compose.service*) cat "$c/service" ;;
    *State.Running*) cat "$c/running" ;;
    *one-shot*) cat "$c/oneshot" 2>/dev/null || echo "<no value>" ;;
    *State.Status*) cat "$c/status" 2>/dev/null || { [ "$(cat "$c/running")" = true ] && echo running || echo exited; } ;;
    *ExitCode*) cat "$c/exitcode" 2>/dev/null || echo 0 ;;
    *Labels*) cat "$c/label" 2>/dev/null || echo "<no value>" ;;
    *Config.Image*) echo cr.example/img:v1 ;;
    *'.Image}}'*) cat "$c/image_run" ;;
  esac
  exit 0
fi
exit 0
STUB

  cat > "$T/bin/compose" <<'STUB'
#!/usr/bin/env bash
# STUB_NAMES: container=service pairs the provider would create.
S="$STUB_STATE"
echo "$*" >> "$S/compose.log"
files=() prev="" overlay=""
for a in "$@"; do
  if [ "$prev" = -f ]; then
    case "$a" in *inputs-label.yml) overlay="$a" ;; *) files+=("$a") ;; esac
  fi
  prev="$a"
done
if case " $* " in *" config --services "*) true ;; *) false ;; esac; then
  [ -f "$S/no_config" ] && exit 1
  for f in "${files[@]}"; do
    awk '/^services:/ {s=1; next} s && /^[^ #]/ {s=0} s && /^  [a-z0-9-]+:/ {sub(/^  /,""); sub(/:.*/,""); print}' "$f"
  done | awk '!seen[$0]++'
  exit 0
fi
if case " $* " in *" down "*) true ;; *) false ;; esac; then rm -rf "$S"/c/*; echo down >> "$S/down.log"; exit 0; fi
case " $* " in *" up "*) ;; *) exit 0 ;; esac
if ! case " $* " in *" --force-recreate "*) true ;; *) false ;; esac; then
  # A staged `up` (a caller's compose_staged_up hook): it must carry the label overlay, and it
  # creates only the services it names (every labelled one when it names none).
  [ -n "$overlay" ] || { echo "up without the label overlay" >&2; exit 1; }
  [ -z "${STUB_UP_FAIL:-}" ] || { echo "stub: up failed" >&2; exit 1; }
  named="" seen_up=""
  for a in "$@"; do
    if [ -n "$seen_up" ]; then case "$a" in -*) ;; *) named="$named $a" ;; esac; fi
    [ "$a" = up ] && seen_up=1
  done
  label=$(sed -n 's/^ *io\.agent-cloud\.inputs-sha256: "\(.*\)"$/\1/p' "$overlay" | sort -u)
  [ "$(printf '%s\n' "$label" | grep -c .)" -eq 1 ] || { echo "labels differ" >&2; exit 1; }
  svcs=$(sed -n 's/^  \([a-z0-9-]*\):$/\1/p' "$overlay")
  [ -n "$named" ] || named="$svcs"
  echo "up:$named" >> "$S/up.log"
  for pair in $STUB_NAMES; do
    n="${pair%%=*}" svc="${pair#*=}"
    case " $named " in *" $svc "*) ;; *) continue ;; esac
    mkdir -p "$S/c/$n"; echo true > "$S/c/$n/running"; echo "$label" > "$S/c/$n/label"
    echo "$svc" > "$S/c/$n/service"; cp "$S/image_now" "$S/c/$n/image_run"
  done
  exit 0
fi
[ -n "$overlay" ] || { echo "recreate without the label overlay" >&2; exit 1; }
label=$(sed -n 's/^ *io\.agent-cloud\.inputs-sha256: "\(.*\)"$/\1/p' "$overlay" | sort -u)
[ "$(printf '%s\n' "$label" | grep -c .)" -eq 1 ] || { echo "labels differ" >&2; exit 1; }
svcs=$(sed -n 's/^  \([a-z0-9-]*\):$/\1/p' "$overlay")
# A recreate that names services (a staged hook's `up --force-recreate svc...`) creates only
# those, like compose; with none named it recreates every labelled service.
named="" seen_up=""
for a in "$@"; do
  if [ -n "$seen_up" ]; then case "$a" in -*) ;; *) named="$named $a" ;; esac; fi
  [ "$a" = up ] && seen_up=1
done
[ -z "$named" ] || echo "up:$named" >> "$S/up.log"
if case " $* " in *" --remove-orphans "*) true ;; *) false ;; esac; then
  for d in "$S"/c/*; do
    [ -d "$d" ] || continue
    printf '%s\n' "$svcs" | grep -qx "$(cat "$d/service")" || rm -rf "$d"
  done
fi
for pair in $STUB_NAMES; do
  n="${pair%%=*}" svc="${pair#*=}"
  printf '%s\n' "$svcs" | grep -qx "$svc" || continue
  [ -z "$named" ] || case " $named " in *" $svc "*) ;; *) continue ;; esac
  mkdir -p "$S/c/$n"; echo true > "$S/c/$n/running"; echo "$label" > "$S/c/$n/label"
  echo "$svc" > "$S/c/$n/service"; cp "$S/image_now" "$S/c/$n/image_run"
done
printf '%s\n' "$svcs" | grep -c . > "$S/labelled_services"
echo $(( $(cat "$S/recreates") + 1 )) > "$S/recreates"
STUB
  chmod +x "$T/bin/engine" "$T/bin/compose"
}

deploy() {
  run env STUB_STATE="$S" STUB_DIR="$D" STUB_NAMES="$NAMES" CONTAINER_ENGINE="$T/bin/engine" \
    COMPOSE_CMD="$T/bin/compose" LOCAL_MODE="${LOCAL:-}" COMPOSE_OVERLAYS="${OVERLAYS:-}" FORCE_RECREATE="${FORCE:-}" bash "$D/${SCRIPT:-deploy.sh}" --no-pull
}
recreates() { cat "$S/recreates"; }
changed() { printf '%s\n' "${lines[@]}" | grep -x "DEPLOY_CHANGED=$1"; }

setup() { REPO_ROOT=$(git rev-parse --show-toplevel); }

# ── authentik ────────────────────────────────────────────────────────────────
a_setup() {
  svc_setup authentik authentik-postgresql=postgresql authentik-redis=redis authentik-server=server authentik-worker=worker
  mkdir -p "$D/blueprints-active"; printf 'version: 1\n' > "$D/blueprints-active/a.yaml"
}

@test "authentik: first deploy creates and labels every service with a bare digest" {
  a_setup
  deploy
  [ "$status" -eq 0 ]; changed true
  [ "$(recreates)" -eq 1 ]
  [ "$(cat "$S/labelled_services")" -eq 4 ]
  grep -qE '^[0-9a-f]{64}$' "$S/c/authentik-server/label"
  refute_grep -q 'SECRET' "$S/c/authentik-server/label"
}

@test "authentik: same inputs twice is a true no-op (no compose up at all)" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  : > "$S/compose.log"
  deploy
  [ "$status" -eq 0 ]; changed false
  [ "$(recreates)" -eq 1 ]
  refute_grep -q ' up ' "$S/compose.log"
}

@test "authentik: FORCE_RECREATE=true recreates with unchanged inputs; other values do not" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  FORCE=true deploy
  [ "$status" -eq 0 ]; changed true
  [ "$(recreates)" -eq 2 ]
  printf '%s\n' "${lines[@]}" | grep -q 'FORCE_RECREATE=true'
  local v
  for v in false yes 1 True; do
    FORCE=$v deploy
    [ "$status" -eq 0 ]; changed false
    [ "$(recreates)" -eq 2 ]
  done
}

@test "deploy playbooks pass deploy_force_recreate to deploy.sh, default off" {
  local pb
  for pb in deploy-authentik.yml deploy-o11y.yml deploy-opa.yml; do
    python3 - "$REPO_ROOT/platform/playbooks/$pb" <<'PY2'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parents[2] / "platform/tests"))
import playbook_yaml
plays = playbook_yaml.load(Path(sys.argv[1]))
t = [t for p in plays for t in playbook_yaml.tasks(p.get("tasks", []))
     if t.get("name") == "Run deploy.sh (container lifecycle)"][0]
import jinja2
expr = t["environment"]["FORCE_RECREATE"]
render = lambda **kw: jinja2.Environment().from_string(expr).render(**kw)
assert render() == "", "default must not force"
for v in (True, "true", "True", "TRUE"):
    assert render(deploy_force_recreate=v) == "true", v
for v in ("yes", "1", 1, "on", "y", False, "false", ""):
    assert render(deploy_force_recreate=v) == "", v
PY2
  done
}

@test "authentik: a changed .env, env/*.env, blueprint or compose file recreates" {
  a_setup
  local n=1 f
  mkdir -p "$D/env"; echo X=1 > "$D/env/extra.env"
  deploy; [ "$status" -eq 0 ]
  for f in .env env/extra.env blueprints-active/a.yaml compose.yml; do
    echo "# changed" >> "$D/$f"
    deploy; [ "$status" -eq 0 ]; changed true
    n=$((n + 1)); [ "$(recreates)" -eq "$n" ]
    deploy; changed false
  done
}

@test "authentik: a re-pulled tag (new image id) recreates" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  echo img-2 > "$S/image_now"
  deploy; [ "$status" -eq 0 ]; changed true
  [ "$(recreates)" -eq 2 ]
  deploy; changed false
}

@test "authentik: a stopped or missing container recreates" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  echo false > "$S/c/authentik-worker/running"
  deploy; changed true; [ "$(recreates)" -eq 2 ]
  rm -rf "$S/c/authentik-redis"
  deploy
  changed true; [ "$(recreates)" -eq 3 ]
  deploy; changed false
}

@test "a one-shot that exited 0 is finished, not a change; a failed or unlabelled stop recreates" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  echo false > "$S/c/authentik-worker/running"; echo true > "$S/c/authentik-worker/oneshot"
  deploy; [ "$status" -eq 0 ]; changed false; [ "$(recreates)" -eq 1 ]
  echo 1 > "$S/c/authentik-worker/exitcode"
  deploy; changed true; [ "$(recreates)" -eq 2 ]
  # Created but never run (an interrupted up): exit code 0, yet not finished.
  echo false > "$S/c/authentik-worker/running"; echo 0 > "$S/c/authentik-worker/exitcode"; echo created > "$S/c/authentik-worker/status"
  deploy; changed true; [ "$(recreates)" -eq 3 ]
  rm -f "$S/c/authentik-worker/status" "$S/c/authentik-worker/oneshot"
  echo false > "$S/c/authentik-redis/running"
  deploy; changed true; [ "$(recreates)" -eq 4 ]
}

# ── plane: the proxy is held until the instance is closed ────────────────────
p_setup() {
  svc_setup plane plane-db=plane-db plane-api=api plane-migrator=migrator plane-proxy=proxy
  # Plane's own file is fetched at deploy time, never committed; a stand-in with four services.
  printf 'services:\n  plane-db:\n    image: x\n  api:\n    image: x\n  migrator:\n    image: x\n  proxy:\n    image: x\n' > "$D/compose.yml"
}

@test "plane: an instance that is not closed never gets its proxy, and an old one is removed" {
  p_setup
  # A proxy left over from an earlier run must not keep serving the unclaimed instance.
  mkdir -p "$S/c/plane-proxy"; echo true > "$S/c/plane-proxy/running"; echo proxy > "$S/c/plane-proxy/service"
  deploy
  [ "$status" -eq 0 ]
  printf '%s\n' "${lines[@]}" | grep -qx 'PLANE_PROXY_HELD=true'
  [ ! -d "$S/c/plane-proxy" ]
  [ -d "$S/c/plane-api" ]
  refute_grep -qE '(^up:| )proxy( |$)' "$S/up.log"
}

@test "plane: a closed instance gets its proxy; closing it after a held run opens it" {
  p_setup
  deploy; [ "$status" -eq 0 ]
  [ ! -d "$S/c/plane-proxy" ]
  touch "$S/plane_closed"
  deploy
  [ "$status" -eq 0 ]
  [ -d "$S/c/plane-proxy" ]
  refute_grep -qx 'PLANE_PROXY_HELD=true' <(printf '%s\n' "${lines[@]}")
  grep -qE '^up: proxy$' "$S/up.log"
}

@test "authentik: an unreadable input refuses rather than guessing" {
  [ "$(id -u)" -ne 0 ] || skip "root reads a mode-000 file"
  a_setup
  deploy; [ "$status" -eq 0 ]
  chmod 000 "$D/blueprints-active/a.yaml"
  deploy
  chmod 644 "$D/blueprints-active/a.yaml"
  [ "$status" -ne 0 ]
  grep -q 'refusing to guess' <<< "$output"
  [ "$(recreates)" -eq 1 ]
}

@test "authentik: an unlistable input directory refuses rather than guessing" {
  [ "$(id -u)" -ne 0 ] || skip "root lists a mode-000 directory"
  a_setup
  deploy; [ "$status" -eq 0 ]
  mkdir "$D/blueprints-active/sub"; chmod 000 "$D/blueprints-active/sub"
  deploy
  chmod 755 "$D/blueprints-active/sub"
  [ "$status" -ne 0 ]
  grep -q 'Cannot list' <<< "$output"
  [ "$(recreates)" -eq 1 ]
}

# ── o11y ─────────────────────────────────────────────────────────────────────
o_setup() {
  svc_setup o11y o11y-node-exporter=node-exporter o11y-prometheus=prometheus o11y-loki=loki o11y-alloy=alloy o11y-tempo=tempo o11y-pyroscope=pyroscope o11y-grafana=grafana
}

@test "o11y: first deploy creates, second identical deploy is a no-op" {
  o_setup
  deploy; [ "$status" -eq 0 ]; changed true
  [ "$(cat "$S/labelled_services")" -eq 7 ]
  : > "$S/compose.log"
  deploy; [ "$status" -eq 0 ]; changed false
  refute_grep -q ' up ' "$S/compose.log"
}

@test "o11y: a changed .env, config file or the prod overlay recreates; an image change too" {
  o_setup
  local n=1 f
  deploy; [ "$status" -eq 0 ]
  for f in .env config/loki-config.yml compose.prod.yml; do
    echo "# changed" >> "$D/$f"
    deploy; [ "$status" -eq 0 ]; changed true
    n=$((n + 1)); [ "$(recreates)" -eq "$n" ]
    deploy; changed false
  done
  echo img-9 > "$S/image_now"
  deploy; changed true
}

@test "o11y: switching local mode changes the compose files in effect and recreates" {
  o_setup
  deploy; [ "$status" -eq 0 ]
  LOCAL=true deploy; [ "$status" -eq 0 ]; changed true
  LOCAL=true deploy; changed false
}

# ── synthetic project: overlay-only and removed services ─────────────────────
# A minimal deploy dir whose deploy.sh is just compose_up_if_changed, so the overlay topology
# (postiz's compose.search.yml shape) is tested without migrating another service.
syn_setup() {
  svc_setup authentik base-c=base extra-c=extra
  D="$T/platform/services/syn/deployment"; mkdir -p "$D"
  printf 'services:\n  base:\n    image: img\n' > "$D/compose.yml"
  printf 'services:\n  extra:\n    image: img\n' > "$D/compose.extra.yml"
  printf 'K=v\n' > "$D/.env"
  cat > "$D/deploy.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../../../lib/common.sh
compose_up_if_changed
SH
}

@test "overlay-only service is labelled and the second run is a no-op" {
  syn_setup
  OVERLAYS=compose.extra.yml deploy; [ "$status" -eq 0 ]; changed true
  [ "$(cat "$S/labelled_services")" -eq 2 ]
  [ -d "$S/c/extra-c" ]
  OVERLAYS=compose.extra.yml deploy; [ "$status" -eq 0 ]; changed false
  [ "$(recreates)" -eq 1 ]
}

@test "provider without config --services: every compose file is parsed instead" {
  syn_setup
  touch "$S/no_config"
  OVERLAYS=compose.extra.yml deploy; [ "$status" -eq 0 ]; changed true
  [ "$(cat "$S/labelled_services")" -eq 2 ]
  OVERLAYS=compose.extra.yml deploy; changed false
}

@test "a removed service: one recreate removes its orphan, then a no-op" {
  syn_setup
  OVERLAYS=compose.extra.yml deploy; [ "$status" -eq 0 ]
  deploy; [ "$status" -eq 0 ]; changed true
  grep -q -- '--remove-orphans' "$S/compose.log"
  [ ! -d "$S/c/extra-c" ]
  deploy; changed false
  [ "$(recreates)" -eq 2 ]
}

@test "an orphan with current inputs (service gone, files unchanged) recreates once, then a no-op" {
  syn_setup
  deploy; [ "$status" -eq 0 ]
  cp -R "$S/c/base-c" "$S/c/stale-c"; echo gone > "$S/c/stale-c/service"
  deploy; [ "$status" -eq 0 ]; changed true
  [ ! -d "$S/c/stale-c" ]
  deploy; changed false
}

@test "a directory symlink loop refuses rather than hanging or guessing" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  mkdir "$D/blueprints-active/sub"; ln -s .. "$D/blueprints-active/sub/up"
  deploy
  [ "$status" -ne 0 ]
  grep -q 'Symlink loop' <<< "$output"
  rm "$D/blueprints-active/sub/up"; ln -s . "$D/blueprints-active/sub/self"
  deploy
  [ "$status" -ne 0 ]
  [ "$(recreates)" -eq 1 ]
}

# ── staged start hook (compose_staged_up) ────────────────────────────────────
# A deploy that must start in order defines compose_staged_up; the helper then calls it instead
# of the one-shot recreate, with the digest label overlay already in COMPOSE_OVERLAYS.
@test "no hook defined: the one-shot recreate runs exactly as before" {
  a_setup
  deploy; [ "$status" -eq 0 ]
  grep -qE ' up -d --force-recreate --remove-orphans$' "$S/compose.log"
  [ ! -e "$S/up.log" ]
}

hook_setup() {
  svc_setup authentik authentik-postgresql=postgresql authentik-redis=redis authentik-server=server authentik-worker=worker
  cat > "$D/hook-deploy.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
source ../../../lib/common.sh
compose_staged_up() {
  echo "hook: overlays=${COMPOSE_OVERLAYS}" >> "$STUB_STATE/hook.log"
  compose up -d postgresql redis || return 1
  [ -z "${HOOK_FAIL:-}" ] || return 1
  compose up -d server worker || return 1
}
compose_up_if_changed
SH
  SCRIPT=hook-deploy.sh
}

@test "hook: called instead of the one-shot, each stage labelled, then a true no-op" {
  hook_setup
  deploy; [ "$status" -eq 0 ]; changed true
  [ "$(cat "$S/up.log")" = "$(printf 'up: postgresql redis\nup: server worker')" ]
  refute_grep -q -e '--force-recreate' -e '--remove-orphans' "$S/compose.log"
  grep -q 'inputs-label.yml' "$S/hook.log"
  local c
  for c in authentik-postgresql authentik-redis authentik-server authentik-worker; do
    grep -qE '^[0-9a-f]{64}$' "$S/c/$c/label"
  done
  : > "$S/compose.log"; rm -f "$S/up.log" "$S/hook.log"
  deploy; [ "$status" -eq 0 ]; changed false
  refute_grep -q ' up ' "$S/compose.log"
  [ ! -e "$S/hook.log" ]
}

@test "hook: a changed input or FORCE_RECREATE calls it again; an unrelated image id too" {
  hook_setup
  deploy; [ "$status" -eq 0 ]
  echo "# changed" >> "$D/.env"
  deploy; [ "$status" -eq 0 ]; changed true
  [ "$(grep -c '^hook:' "$S/hook.log")" -eq 2 ]
  FORCE=true deploy; changed true
  [ "$(grep -c '^hook:' "$S/hook.log")" -eq 3 ]
  echo img-9 > "$S/image_now"
  deploy; changed true
  [ "$(grep -c '^hook:' "$S/hook.log")" -eq 4 ]
}

@test "hook: a failing hook fails the deploy and prints no DEPLOY_CHANGED" {
  hook_setup
  HOOK_FAIL=1 run env STUB_STATE="$S" STUB_DIR="$D" STUB_NAMES="$NAMES" CONTAINER_ENGINE="$T/bin/engine" \
    COMPOSE_CMD="$T/bin/compose" HOOK_FAIL=1 bash "$D/hook-deploy.sh"
  [ "$status" -ne 0 ]
  refute_grep -q 'DEPLOY_CHANGED' <<< "$output"
  # the labels were written by the stages that ran, so the next run still sees the gap
  deploy; [ "$status" -eq 0 ]; changed true
}

# ── playbooks read the line ──────────────────────────────────────────────────
@test "deploy playbooks derive changed from DEPLOY_CHANGED, not changed_when: true" {
  python3 -c "import ansible" >/dev/null 2>&1 || skip "ansible-core not importable by python3"
  local pb
  for pb in deploy-authentik.yml deploy-o11y.yml deploy-opa.yml deploy-launch-gate.yml; do
    python3 - "$REPO_ROOT/platform/playbooks/$pb" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parents[2] / "platform/tests"))
import playbook_yaml
plays = playbook_yaml.load(Path(sys.argv[1]))
tasks = [t for p in plays for t in playbook_yaml.tasks(p.get("tasks", []))
         if t.get("name") == "Run deploy.sh (container lifecycle)"]
assert len(tasks) == 1, tasks
# Evaluated by Ansible's own conditional evaluator, as the task's changed status is. stdout is
# given too, so an expression that reads the joined text instead of the lines is judged as well.
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template
expr = tasks[0]["changed_when"]
def changed(lines):
    t = Templar(loader=DataLoader(), variables={"_deploy": {"stdout_lines": lines, "stdout": "\n".join(lines)}})
    conds = expr if isinstance(expr, list) else [expr]
    return all(t.evaluate_conditional(trust_as_template(c) if isinstance(c, str) else c) for c in conds)
cases = [(["DEPLOY_CHANGED=true"], True), (["Step 1", "DEPLOY_CHANGED=true", "done"], True),
         (["DEPLOY_CHANGED=false"], False), ([], False), (["XDEPLOY_CHANGED=true"], False),
         (["DEPLOY_CHANGED=true trailing"], False)]
for lines, want in cases:
    got = changed(lines)
    assert got == want, f"{sys.argv[1]}: changed_when {expr!r} gave {got} for {lines!r}, want {want}"
PY
  done
}

# OPA reads ./policies only at startup, and its deploy dir has no rendered .env (docs/MISTAKES.md
# 3.11). Its real deploy.sh must run with no .env present, recreate on a policy or substituted-value
# change, and leave an unchanged OPA alone.
opa_setup() {
  svc_setup opa opa=opa
  rm -f "$D/.env"
  unset OPA_IMAGE OPA_LOG_LEVEL OPA_BIND OPA_PORT OPA_SERVER_LEAF
}

@test "opa: write_env carries every variable the compose files substitute" {
  # A substitution left out of write_env would change OPA's config without recreating it.
  local used listed
  used=$(cat "$REPO_ROOT"/platform/services/opa/deployment/compose*.yml \
    | grep -o '\${OPA_[A-Z_]*' | tr -d '${' | sort -u)
  listed=$(sed -n 's/^  for v in \(.*\); do$/\1/p' "$REPO_ROOT/platform/services/opa/deployment/deploy.sh" \
    | tr ' ' '\n' | sort -u)
  [ -n "$used" ] && [ "$used" = "$listed" ] || { echo "compose: $used"; echo "write_env: $listed"; false; }
}

@test "opa: a deploy with no .env runs, writes only the set substitutions and labels OPA" {
  opa_setup
  OPA_PORT=8281 deploy
  [ "$status" -eq 0 ] || { echo "$output"; false; }
  assert_contains "$output" "DEPLOY_CHANGED=true"
  [ "$(cat "$D/.env")" = "OPA_PORT=8281" ]
  [ -s "$S/c/opa/label" ]
}

@test "opa: same policies and values twice is a no-op; a policy edit or a new port recreates" {
  opa_setup
  OPA_PORT=8281 deploy
  OPA_PORT=8281 deploy
  assert_contains "$output" "DEPLOY_CHANGED=false"
  echo "# edited" >> "$D/policies/agentcloud/data.json"
  OPA_PORT=8281 deploy
  assert_contains "$output" "DEPLOY_CHANGED=true"
  OPA_PORT=8282 deploy
  assert_contains "$output" "DEPLOY_CHANGED=true"
  [ "$(cat "$S/recreates")" -eq 3 ]
}
