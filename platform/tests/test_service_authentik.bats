#!/usr/bin/env bats
# Structural tests for the Authentik IdP service (platform/services/authentik).
# Verifies the composable shape: env-parameterized compose, four-service stack,
# `ak healthcheck`, container-only deploy.sh (no secret generation), env.j2
# serves plain HTTP behind Caddy + shares the DB password, an overlay-safe
# local profile, and a valid seed blueprint (config-as-code).
#
# Run: bats platform/tests/test_service_authentik.bats

load assert_helpers

setup() {
  REPO_ROOT=$(git rev-parse --show-toplevel)
  DEPLOY_DIR="$REPO_ROOT/platform/services/authentik/deployment"
}

@test "authentik: compose env-parameterizes image + bind/port" {
  local f="$DEPLOY_DIR/compose.yml"
  [ -f "$f" ]
  grep -qE '\$\{AUTHENTIK_IMAGE' "$f"
  grep -qE '\$\{AUTHENTIK_BIND' "$f"
  grep -qE '\$\{AUTHENTIK_PORT' "$f"
}

@test "authentik: prod default image is a pinned upstream tag (no :latest drift)" {
  local f="$DEPLOY_DIR/compose.yml"
  grep -qE '\$\{AUTHENTIK_IMAGE:-ghcr\.io/goauthentik/server:[0-9]{4}\.[0-9]+\.[0-9]+\}' "$f"
}

@test "authentik: four-service stack (server + worker + postgres + redis)" {
  local f="$DEPLOY_DIR/compose.yml"
  grep -qE '^\s+server:' "$f"
  grep -qE '^\s+worker:' "$f"
  grep -qE '^\s+postgresql:' "$f"
  grep -qE '^\s+redis:' "$f"
}

@test "authentik: healthcheck uses ak healthcheck" {
  local f="$DEPLOY_DIR/compose.yml"
  grep -q 'healthcheck:' "$f"
  # CMD-SHELL form (not the ["CMD","ak","healthcheck"] exec list): podman-compose
  # mis-quotes the exec form into `/bin/sh -c ak' 'healthcheck`, so the container
  # never reports healthy. See compose.yml for the rationale.
  grep -q '"CMD-SHELL", "ak healthcheck"' "$f"
}

@test "authentik: deploy.sh is executable, bash, sources common.sh, uses compose, no secrets" {
  local f="$DEPLOY_DIR/deploy.sh"
  [ -f "$f" ] && [ -x "$f" ]
  head -1 "$f" | grep -qE '^#!/usr/bin/env bash'
  grep -q 'common.sh' "$f"
  grep -qE '\bcompose (pull|up)' "$f"
  ! grep -qE '\b(gen_secret|put_secret|get_secret|bao_)' "$f"
}

@test "authentik: env template serves HTTP behind Caddy, shares the DB password, secrets from OpenBao" {
  local f="$DEPLOY_DIR/templates/env.j2"
  [ -f "$f" ]
  grep -qE 'AUTHENTIK_LISTEN__HTTP=0\.0\.0\.0:9000' "$f"
  grep -qF 'AUTHENTIK_SECRET_KEY={{ secrets.secret_key }}' "$f"
  # postgres container password and authentik's DB password are the SAME secret.
  grep -qF 'AUTHENTIK_POSTGRES_PASSWORD={{ secrets.db_password }}' "$f"
  grep -qF 'AUTHENTIK_POSTGRESQL__PASSWORD={{ secrets.db_password }}' "$f"
}

@test "authentik: local overlay adds caps/SELinux/local-dev but does NOT republish ports" {
  local f="$DEPLOY_DIR/compose.local.yml"
  [ -f "$f" ]
  grep -q 'mem_limit:' "$f"
  grep -q 'label=disable' "$f"
  grep -q 'local-dev' "$f"
  # Ports are env-param in the base; an overlay ports list would APPEND.
  ! grep -qE '^[[:space:]]*ports:' "$f"
}

@test "authentik: seed blueprint is a valid config-as-code blueprint" {
  local f="$DEPLOY_DIR/blueprints/agent-cloud.yaml"
  [ -f "$f" ]
  grep -qE '^version: 1' "$f"
  grep -qE '^entries:' "$f"
  grep -q 'authentik_core.group' "$f"
}

@test "authentik: platform RBAC groups are config-as-code (admins is_superuser)" {
  local f="$DEPLOY_DIR/blueprints/platform-groups.yaml"
  [ -f "$f" ]
  for g in platform-admins platform-developers platform-user; do grep -q "name: $g" "$f"; done
  # admins carries is_superuser: true (read from the parsed group entry).
  python3 - "$f" <<'PY2'
import sys, yaml
doc = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
grp, = (e for e in doc["entries"] if e.get("identifiers", {}).get("name") == "platform-admins")
assert grp["attrs"]["is_superuser"] is True, grp
PY2
}

@test "authentik: netbox + openbao are forward_auth proxy providers (no client secret)" {
  for svc in netbox openbao; do
    local f="$DEPLOY_DIR/blueprints/${svc}-forward-auth.yaml"
    [ -f "$f" ]
    grep -q 'authentik_providers_proxy.proxyprovider' "$f"
    grep -q 'mode: forward_single' "$f"
    refute_grep -qi 'client_secret' "$f"
  done
}

@test "authentik: zz-sso-bindings is templated and owns the outpost + access gate" {
  # zz-sso-bindings is now RENDERED from the enabled apps (deploy-authentik
  # assembles blueprints-active/ from app-catalog.yml) so prod shows only prod
  # apps — see PROD-SSO-ROLLOUT-PLAN.md. The template, not a static blueprint,
  # owns the outpost + the access gate.
  local f="$DEPLOY_DIR/templates/zz-sso-bindings.yaml.j2"
  [ -f "$f" ]
  # zz- so it applies last (resolves !Find against already-created providers).
  grep -q 'authentik_outposts.outpost' "$f"
  # outpost + per-app bindings are rendered from the enabled set, not hardcoded.
  grep -q 'name, {{ slug }}' "$f"
  # gate's allowed set has admins+developers (quoted), NOT the no-access tier;
  # superuser break-glass.
  # Scoped to the member policy entry: the admin-tier policy below it also names
  # "platform-admins".
  local member
  member=$(awk '/id: policy-platform-member$/{f=1} f&&/^  - model:/{exit} f' "$f")
  assert_contains "$member" '"platform-admins"'
  assert_contains "$member" '"platform-developers"'
  # The refusal reads the whole template: no policy in it may admit the no-access tier.
  refute_grep -qE "[\"']platform-user[\"']" "$f"
  grep -q 'is_superuser' "$f"
  grep -q 'authentik_policies.policybinding' "$f"
}

@test "authentik: app-catalog types apps + openbao-oidc is admins-only" {
  # The catalog drives selection + binding tier. openbao-oidc's OpenBao role maps
  # every OIDC user to the platform-admin policy (path "*"), so it MUST be admin
  # tier (gate denies developers); the template maps admin tier -> the admin policy.
  local c="$DEPLOY_DIR/app-catalog.yml"
  [ -f "$c" ]
  python3 - "$c" <<'PY2'
import sys, yaml
cat = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))["authentik_app_catalog"]
assert cat["semaphore"]["type"] == "oidc", cat["semaphore"]
assert cat["netbox"]["type"] == "forward_auth", cat["netbox"]
assert cat["openbao-oidc"]["tier"] == "admin", cat["openbao-oidc"]
PY2
  grep -q 'policy-platform-admin' "$DEPLOY_DIR/templates/zz-sso-bindings.yaml.j2"
}
