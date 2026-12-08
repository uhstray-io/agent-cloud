#!/usr/bin/env bats
# Structural tests for the o11y stack (platform/services/o11y/deployment).
# Verifies the composable shape: env-parameterized compose, pinned
# images, healthchecks, container-only deploy.sh (no secret gen), committed
# config-as-code (Prometheus/Loki/Alloy/Grafana provisioning) + a valid
# dashboard, and an overlay-safe local profile.
#
# Run: bats platform/tests/test_service_o11y.bats

load assert_helpers

setup() {
  REPO_ROOT=$(git rev-parse --show-toplevel)
  DEPLOY_DIR="$REPO_ROOT/platform/services/o11y/deployment"
  mkdir -p "$BATS_TEST_TMPDIR/ansible"
}

run_o11y_guard() {
  run env -i \
    PATH="$PATH" HOME="$HOME" \
    TMPDIR="$BATS_TEST_TMPDIR" \
    ANSIBLE_LOCAL_TEMP="$BATS_TEST_TMPDIR/ansible" \
    ANSIBLE_REMOTE_TEMP="$BATS_TEST_TMPDIR/ansible/remote" \
    ANSIBLE_HOME="$BATS_TEST_TMPDIR/ansible/home" \
    ansible-playbook "$@"
}

# The Proxmox listener assert as a play whose every input defaults to a passing value; one -e overrides it.
write_listener_part_guard() {
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host under the case's server name
      ansible.builtin.set_fact:
        o11y_otlp_http_tls_server_name: "{{ leaf_name | default('o11y-otlp-http.site.example.test') }}"
        internal_leaves:
          - name: o11y-otlp-http-server
            host: "{{ inventory_hostname }}"
            dir: "{{ _deploy_dir ~ '/certs/o11y-otlp-http-server' }}"
            profile: server
            sans: ["{{ leaf_name | default('o11y-otlp-http.site.example.test') }}"]
            reload: none
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
}

listener_part_run() {
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e "$1"
}

# A refusal by one visible assert: its task ran, the named condition is the one that failed, and the next task never ran.
# The condition is matched up to its pattern only, so a mutated pattern still matches the same condition.
assert_listener_refused_by() {
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [$1]"
  assert_contains "$output" "\"assertion\": \"$2"
  refute_contains "$output" "TASK [$3]"
}

# Acceptance by one assert: the next task ran and the condition did not fail.
assert_listener_passed() {
  assert_contains "$output" "TASK [$1]"
  refute_contains "$output" "\"assertion\": \"$2"
}

@test "o11y: webhook provisioning requires an exact reviewed revision before OpenBao access" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
YAML
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "localhost",
    [
        ("platform/playbooks/seed-o11y-alert-webhook.yml", "Require exactly one declared o11y receiver"),
        ("platform/playbooks/seed-o11y-alert-webhook.yml", "Read the controller revision"),
        ("platform/playbooks/seed-o11y-alert-webhook.yml", "Require the exact candidate revision"),
    ],
)
PY
  # Keep the original missing-SHA refusal, then prove a valid-shaped but mismatched SHA.
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/guard.yml"
  [ "$status" -ne 0 ]
  assert_contains "$output" "Semaphore checked out a different revision; no webhook was provisioned."
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/guard.yml" \
    -e expected_repository_sha=0000000000000000000000000000000000000000
  [ "$status" -ne 0 ]
  assert_contains "$output" "Semaphore checked out a different revision; no webhook was provisioned."
  assert_precedes "$REPO_ROOT/platform/playbooks/seed-o11y-alert-webhook.yml" \
    'Require the exact candidate revision' 'Authenticate to OpenBao'
}

@test "o11y: webhook credentials stay on the controller and out of task output" {
  python3 - "$REPO_ROOT/platform/playbooks/seed-o11y-alert-webhook.yml" "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import sys
import yaml

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))[1:]  # [0] imports the extra-var guard
revision = plays[0]['tasks']
assert all('when' not in task for task in revision if 'revision' in task['name'] or 'checkout changes' in task['name'] or 'clean candidate' in task['name'])
tasks = plays[1]['tasks']
assert next(task for task in tasks if task['name'] == 'Require the private Discord destination and OpenBao access') == tasks[0]
assert next(task for task in tasks if task['name'] == 'Authenticate to OpenBao') != tasks[0]
uri_tasks = [task for task in tasks if 'ansible.builtin.uri' in task]
assert uri_tasks
assert all(task.get('delegate_to') == 'localhost' and task.get('no_log') is True for task in uri_tasks)
assert all(task['ansible.builtin.uri']['headers']['User-Agent'].startswith('DiscordBot (')
           for task in uri_tasks if task['ansible.builtin.uri']['url'].startswith('https://discord.com/'))
for task in tasks:
    if task.get('ansible.builtin.set_fact') and any(
        key in task['ansible.builtin.set_fact'] for key in ('_matching', '_webhook', '_webhook_url')
    ):
        assert task.get('no_log') is True
merge, = (task for task in tasks if task.get('ansible.builtin.include_tasks') == 'tasks/bao-merge-keys.yml')
assert merge.get('no_log') is True
assert merge['vars']['_bm_on_missing'] == 'fail'
templates = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))['templates']
seed, = (item for item in templates if item['name'] == 'Seed o11y Alert Webhook')
sha, = (item for item in seed['survey_vars'] if item['name'] == 'expected_repository_sha')
assert sha['required'] is True
PY
}

@test "o11y: compose env-parameterizes all four images + grafana bind/port" {
  local f="$DEPLOY_DIR/compose.yml"
  [ -f "$f" ]
  grep -qE '\$\{O11Y_GRAFANA_IMAGE' "$f"
  grep -qE '\$\{O11Y_PROM_IMAGE' "$f"
  grep -qE '\$\{O11Y_LOKI_IMAGE' "$f"
  grep -qE '\$\{O11Y_ALLOY_IMAGE' "$f"
  grep -qE '\$\{O11Y_GRAFANA_PORT' "$f"
}

@test "o11y: prod default images are pinned upstream tags (no :latest drift)" {
  local f="$DEPLOY_DIR/compose.yml"
  grep -qE '\$\{O11Y_GRAFANA_IMAGE:-docker\.io/grafana/grafana:[0-9.]+\}' "$f"
  grep -qE '\$\{O11Y_PROM_IMAGE:-docker\.io/prom/prometheus:v[0-9.]+\}' "$f"
  grep -qE '\$\{O11Y_LOKI_IMAGE:-docker\.io/grafana/loki:[0-9.]+\}' "$f"
  grep -qE '\$\{O11Y_ALLOY_IMAGE:-docker\.io/grafana/alloy:v[0-9.]+\}' "$f"
}

@test "o11y: four-service stack with healthchecks on the queryable services" {
  local f="$DEPLOY_DIR/compose.yml"
  grep -qE '^\s+grafana:' "$f"
  grep -qE '^\s+prometheus:' "$f"
  grep -qE '^\s+loki:' "$f"
  grep -qE '^\s+alloy:' "$f"
  grep -q '/api/health' "$f"   # grafana
  grep -q '/-/ready' "$f"      # prometheus
  # Loki's own healthcheck: a bare /ready also matches Prometheus's /-/ready above.
  python3 -c 'import sys, yaml; test = yaml.safe_load(open(sys.argv[1]))["services"]["loki"]["healthcheck"]["test"]; assert ":3100/ready" in " ".join(test), test' "$f"
}

@test "o11y: deploy.sh is executable, bash, sources common.sh, uses compose, no secrets" {
  local f="$DEPLOY_DIR/deploy.sh"
  [ -f "$f" ] && [ -x "$f" ]
  head -1 "$f" | grep -qE '^#!/usr/bin/env bash'
  grep -q 'common.sh' "$f"
  grep -qE '\bcompose (pull|up)' "$f"
  ! grep -qE '\b(gen_secret|put_secret|get_secret|bao_)' "$f"
}

@test "o11y: env template default images match compose + grafana pw from OpenBao" {
  local f="$DEPLOY_DIR/templates/env.j2"
  [ -f "$f" ]
  grep -qF 'GF_SECURITY_ADMIN_PASSWORD={{ secrets.grafana_admin_password }}' "$f"
  grep -qE "o11y_grafana_image \| default\('docker\.io/grafana/grafana:[0-9.]+'\)" "$f"
}

@test "o11y: Grafana OIDC uses local bridge only in local mode" {
  python3 - "$DEPLOY_DIR/templates/env.j2" "$DEPLOY_DIR/../../../playbooks/filter_plugins/o11y_scrape_budget.py" <<'PY'
import importlib.util
import sys
from jinja2 import Environment, StrictUndefined

spec = importlib.util.spec_from_file_location('o11y_scrape_budget', sys.argv[2])
budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(budget)
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['mandatory'] = lambda value: value
env.filters['o11y_effective_scrape_limits'] = budget.o11y_effective_scrape_limits
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
secrets = {'grafana_admin_password': 'test-only', 'grafana_oidc_client_secret': 'test-only'}
limits = {'body_size_limit_bytes': 16777216, 'sample_limit': 10000, 'label_limit': 64,
          'label_name_length_limit': 128, 'label_value_length_limit': 2048}

def values(**kwargs):
    rendered = template.render(secrets=secrets, **kwargs)
    return dict(line.split('=', 1) for line in rendered.splitlines() if '=' in line and not line.startswith('#'))

local = values(local_mode=True)
assert local['GF_SERVER_ROOT_URL'] == 'https://grafana.agent-cloud.test:8443/'
assert local['GF_AUTH_GENERIC_OAUTH_AUTH_URL'] == 'https://auth.agent-cloud.test:8443/application/o/authorize/'
assert local['GF_AUTH_GENERIC_OAUTH_TOKEN_URL'] == 'http://authentik-server:9000/application/o/token/'
assert local['GF_AUTH_GENERIC_OAUTH_API_URL'] == 'http://authentik-server:9000/application/o/userinfo/'
assert 'O11Y_AUTHENTIK_EDGE_IP' not in local

prod = values(local_mode=False, o11y_zone='uhstray.io', _auth_edge_ip='192.0.2.10',
              o11y_scrape_limits=limits, o11y_scrape_limits_reviewed=True)
assert prod['GF_SERVER_ROOT_URL'] == 'https://o11y.uhstray.io/'
assert prod['GF_AUTH_GENERIC_OAUTH_AUTH_URL'] == 'https://auth.uhstray.io/application/o/authorize/'
assert prod['GF_AUTH_GENERIC_OAUTH_TOKEN_URL'] == 'https://auth.uhstray.io/application/o/token/'
assert prod['GF_AUTH_GENERIC_OAUTH_API_URL'] == 'https://auth.uhstray.io/application/o/userinfo/'
assert prod['O11Y_ZONE'] == 'uhstray.io'
assert prod['O11Y_AUTHENTIK_EDGE_IP'] == '192.0.2.10'
assert 'GF_AUTH_GENERIC_OAUTH_TLS_SKIP_VERIFY_INSECURE' not in prod
PY
}

@test "o11y: production Grafana resolves Authentik through declared Caddy IP" {
  python3 - "$DEPLOY_DIR/compose.prod.yml" "$DEPLOY_DIR/deploy.sh" <<'PY'
import sys
import yaml

overlay = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
assert overlay['services']['grafana']['extra_hosts'] == [
    'auth.${O11Y_ZONE:?}:${O11Y_AUTHENTIK_EDGE_IP:?}'
]
deploy = open(sys.argv[2], encoding='utf-8').read()
assert 'if [ "${LOCAL_MODE:-}" != "true" ]; then' in deploy
assert 'COMPOSE_OVERLAYS="compose.prod.yml ${COMPOSE_OVERLAYS:-}"' in deploy
PY
}

@test "o11y: production refuses a missing DNS zone before placement" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
YAML
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "localhost",
    [("platform/playbooks/deploy-o11y.yml", "Require the production DNS zone and Caddy origin before rendering Grafana OIDC")],
    source_vars=[("platform/playbooks/deploy-o11y.yml", "Phase 1: Place repo + manage o11y secrets", ("_auth_edge_hosts", "_auth_edge_ip"))],
    public_vars={"local_mode": False},
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/guard.yml" -e local_mode=false
  [ "$status" -ne 0 ]
  assert_contains "$output" "Production o11y needs its declared DNS zone and one Caddy origin IP"
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Require the production DNS zone and Caddy origin before rendering Grafana OIDC' \
    'Place the monorepo'
}

@test "o11y: production refuses a missing Caddy origin before placement" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    caddy_svc: {}
YAML
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "localhost",
    [("platform/playbooks/deploy-o11y.yml", "Require the production DNS zone and Caddy origin before rendering Grafana OIDC")],
    source_vars=[("platform/playbooks/deploy-o11y.yml", "Phase 1: Place repo + manage o11y secrets", ("_auth_edge_hosts", "_auth_edge_ip"))],
    public_vars={"local_mode": False, "o11y_zone": "example.invalid"},
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/guard.yml" \
    -e local_mode=false -e o11y_zone=example.invalid
  [ "$status" -ne 0 ]
  assert_contains "$output" "Production o11y needs its declared DNS zone and one Caddy origin IP"
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Require the production DNS zone and Caddy origin before rendering Grafana OIDC' \
    'Place the monorepo'
}

@test "o11y: local clean excludes production overlay and reports a failed Compose teardown" {
  python3 - "$REPO_ROOT/platform/playbooks/tasks/clean-service.yml" <<'PY'
import pathlib
import subprocess
import sys
import tempfile
import yaml

tasks = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    deploy = root / 'deployment'
    deploy.mkdir()
    for name in ('compose.yml', 'compose.local.yml', 'compose.prod.yml'):
        (deploy / name).write_text('services: {}\n', encoding='utf-8')
    engine = root / 'mock-engine'
    engine.write_text('#!/bin/sh\ncase "$1" in compose) printf "%s\\n" "$@" > "$MOCK_ARGS"; exit 23;; ps) exit 0;; esac\n', encoding='utf-8')
    engine.chmod(0o755)
    for mode in ('local', 'prod'):
        task = next(t for t in tasks if t['name'].startswith(f'Stop and remove containers + volumes ({mode})'))
        shell = task['ansible.builtin.shell']
        shell = shell.replace('{{ _clean_dir }}', str(root))
        shell = shell.replace('{{ _clean_path }}', 'deployment')
        shell = shell.replace('{{ _clean_local_engine }}', str(engine))
        shell = shell.replace('{{ _clean_engine }}', str(engine))
        shell = shell.replace('{{ _clean_service | regex_escape }}', 'o11y')
        shell = shell.replace('{{ _clean_service }}', 'o11y')
        shell = shell.replace("{{ '{{' }}.Names{{ '}}' }}", '.Names')
        args_path = root / f'{mode}-args'
        result = subprocess.run(['/bin/bash', '-c', shell], cwd=deploy,
                                env={'MOCK_ARGS': str(args_path), 'PATH': '/usr/bin:/bin'},
                                capture_output=True, text=True)
        assert result.returncode == 23, (mode, result.returncode, result.stderr)
        args = args_path.read_text(encoding='utf-8')
        assert ('compose.local.yml' in args) == (mode == 'local')
        assert ('compose.prod.yml' in args) == (mode == 'prod')
PY
}

@test "o11y: deploy template and its Dev twin pin both controller and receiver revisions" {
  local playbook="$REPO_ROOT/platform/playbooks/deploy-o11y.yml"
  local templates="$REPO_ROOT/platform/semaphore/templates.yml"
  python3 - "$templates" <<'PY'
import sys
import yaml

items = yaml.safe_load(open(sys.argv[1]))['templates']
# Main-bound base; setup-templates.yml generates "Deploy o11y (Dev)" from it with the
# service_branch default rewritten to dev (test_scoped_publication.py covers that rewrite).
template, = (item for item in items if item['name'] == 'Deploy o11y')
survey = {item['name']: item for item in template['survey_vars']}
assert template.get('repository', 'agent-cloud') == 'agent-cloud'
assert template['dev_variant'] is True
assert template['playbook'] == 'platform/playbooks/deploy-o11y.yml'
assert survey['service_branch']['default_value'] == 'main'
assert survey['expected_repository_sha']['required'] is True
assert not any(item['name'] == 'Deploy o11y (Dev)' for item in items)
PY
  assert_precedes "$playbook" 'Read the placed revision when a candidate SHA is required' 'Configure o11y alert provisioning from OpenBao'
  assert_grep -qF 'ansible.builtin.include_tasks: tasks/o11y-alert-provision.yml' "$playbook"
  assert_grep -qF 'that: _placed_revision.stdout == expected_repository_sha' "$playbook"
  assert_grep -qF 'argv: [git, status, --porcelain, --untracked-files=all]' "$playbook"
  python3 - "$playbook" <<'PY'
import sys
import yaml

plays = yaml.safe_load(open(sys.argv[1]))
tasks = {task['name']: task for play in plays for task in play.get('tasks', [])}
for name in (
    'Read the placed revision when a candidate SHA is required',
    'Refuse a receiver checkout that differs from the reviewed candidate',
):
    assert 'not (local_mode | default(false) | bool)' in tasks[name]['when']
PY
}

@test "o11y: an incorrect candidate SHA refuses before receiver placement" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
YAML
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "localhost",
    [
        ("platform/playbooks/deploy-o11y.yml", "Read the controller checkout revision when a candidate SHA is required"),
        ("platform/playbooks/deploy-o11y.yml", "Require the exact reviewed candidate revision"),
    ],
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/guard.yml" \
    -e expected_repository_sha=0000000000000000000000000000000000000000
  [ "$status" -ne 0 ]
  assert_contains "$output" "Semaphore checked out a different revision; no o11y files were placed."
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Require the exact reviewed candidate revision' 'Place the monorepo'
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Require the exact reviewed candidate revision' 'Configure o11y alert provisioning from OpenBao'
}

@test "o11y: an empty receiver inventory refuses before placement" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "localhost",
    [
        ("platform/playbooks/preflight-target-group.yml", "Require a group name to check, and refuse a conflicting override"),
        ("platform/playbooks/preflight-target-group.yml", "Require the inventory to have parsed"),
        ("platform/playbooks/preflight-target-group.yml", "Require the group to exist and contain at least one host"),
    ],
    public_vars={"preflight_group": "o11y_svc", "preflight_group_expected": "o11y_svc"},
)
PY
  run_o11y_guard -i localhost, "$BATS_TEST_TMPDIR/guard.yml" \
    -e preflight_group=o11y_svc -e preflight_group_expected=o11y_svc
  [ "$status" -ne 0 ]
  assert_contains "$output" "Inventory group 'o11y_svc' is absent or empty"
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Pre-flight' 'name: "Phase 1: Place repo'
}

@test "o11y: fault drill accepts Grafana alert states and verifies the failing instance list" {
  python3 - "$REPO_ROOT/platform/playbooks/drill-o11y-unreachable.yml" "$REPO_ROOT/platform/semaphore/templates.yml" "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-probe.yml" "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-delivery-preflight.yml" <<'PY'
import json, re, sys, yaml
from jinja2 import Environment, StrictUndefined

plays = yaml.safe_load(open(sys.argv[1]))[1:]  # [0] imports the extra-var guard
assert plays[0]['ansible.builtin.import_playbook'] == 'preflight-target-group.yml'
assert plays[0]['vars']['preflight_group'] == plays[0]['vars']['preflight_group_expected'] == 'o11y_svc'
revision = next(play for play in plays if play.get('name') == 'Verify the proposed revision before the fault drill')
assert any(task['name'] == 'Require a clean candidate checkout' for task in revision['tasks'])
templates = yaml.safe_load(open(sys.argv[2]))['templates']
template, = (item for item in templates if item['name'] == 'Drill o11y Unreachable')
assert template['dev_variant'] is True
survey = {item['name']: item for item in template['survey_vars']}
assert survey['expected_repository_sha']['required'] is True
assert survey['drill_expect_alert']['default_value'] == 'false'
drill = next(play for play in plays if play.get('name') == 'Prove a declared unreachable metrics endpoint fails visibly')
assert drill['tasks'][0]['ansible.builtin.include_tasks'] == 'tasks/assert-bao-transport.yml'
assert drill['tasks'][1]['ansible.builtin.include_tasks'] == 'tasks/o11y-alert-delivery-preflight.yml'
assert drill['tasks'][2]['ansible.builtin.include_tasks'] == 'tasks/o11y-alert-probe.yml'
probe_tasks = yaml.safe_load(open(sys.argv[3]))
preflight_tasks = yaml.safe_load(open(sys.argv[4]))
tasks = probe_tasks[-1]['block']
assert any(task['name'] == "Name this run's disposable probe" for task in probe_tasks)
assert "{{ _probe }}" in drill['vars']['expected_service']
assert all(task.get('delegate_to') == 'localhost' and task.get('no_log') is True
           for task in preflight_tasks if 'ansible.builtin.uri' in task)
assert all(task['ansible.builtin.uri']['headers']['User-Agent'].startswith('DiscordBot (')
           for task in preflight_tasks + tasks if 'ansible.builtin.uri' in task
           and task['ansible.builtin.uri']['url'].startswith('https://discord.com/'))
marker = next(task for task in preflight_tasks if task['name'] == 'Mark the last Discord message before the probe')
assert marker['ignore_errors'] is True
assert any(task['name'] == 'Require Discord message-history access before the probe' for task in preflight_tasks)
wait = next(t for t in tasks if t['name'] == "Wait for Grafana's service-down rule to fire for the probe")
rescue = next(t for t in tasks if t['name'] == 'Require the onboarding verifier to refuse the named endpoint')['rescue'][0]
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['from_json'] = json.loads
env.filters['to_json'] = json.dumps
env.tests['match'] = lambda value, pattern: re.match(pattern, value) is not None
env.tests['search'] = lambda value, pattern: re.search(pattern, value) is not None
matches = env.compile_expression(wait['until'])
for state, expected in [('Alerting', True), ('Alerting (Error)', False), ('firing', True), ('Normal', False)]:
    response = {'data': {'alerts': [{'labels': {'service': 'pilot'}, 'state': state}]}}
    assert bool(matches(_firing_alerts={'rc': 0, 'stdout': json.dumps(response)}, expected_service='pilot')) is expected
response = {'data': {'alerts': [
    {'state': 'Normal'},
    {'labels': {'team': 'other'}, 'state': 'Alerting'},
    {'labels': {'service': 'pilot'}, 'state': 'Alerting'},
]}}
assert matches(_firing_alerts={'rc': 0, 'stdout': json.dumps(response)}, expected_service='pilot')
response['data']['alerts'].pop()
assert not matches(_firing_alerts={'rc': 0, 'stdout': json.dumps(response)}, expected_service='pilot')
checks = rescue['ansible.builtin.assert']['that']
instance_check = env.compile_expression(checks[-1])
for msg, expected in [("pilot at probe:65535: failing instances=['probe:65535']; scrapes found=1.", True),
                      ("pilot at probe:65535: failing instances=[]; scrapes found=0.", False),
                      ("pilot at probe:65535: failing instances=['other']; scrapes found=1.", False),
                      ("pilot at probe:65535: failing instances=['other', 'probe:65535']; scrapes found=2.", True)]:
    assert bool(instance_check(ansible_failed_result={'msg': msg}, expected_instance='probe:65535')) is expected
receipt = next(t for t in tasks if t['name'] == 'Wait for the matching Discord webhook message')
assert receipt['delegate_to'] == 'localhost' and receipt['no_log'] is True and receipt['ignore_errors'] is True
probe = next(t for t in tasks if t['name'] == 'Start the opted-in probe with no metrics listener')
lifetime = int(re.search(r'sleep (\d+)', probe['ansible.builtin.command']['argv'][-1]).group(1))
scrape = next(t for t in tasks if t['name'] == 'Wait for the declared failed scrape')
# retries may be a template with a default (the fire wait's _alert_probe_fire_retries); a local fault
# drill passes no override, so render it with no variables to get the budget it actually waits.
assert lifetime > sum(int(env.from_string(str(t['retries'])).render()) * t['delay'] for t in (scrape, wait, receipt)) + 60
received = env.compile_expression(receipt['until'])
marker = 'o11y-delivery-status=firing service=o11y-fault-probe-new'
for webhook_id, body, expected in [('123', marker, True),
                                   ('456', marker, False),
                                   ('123', 'o11y-delivery-status=resolved service=o11y-fault-probe-new', False),
                                   ('123', 'o11y-delivery-status=firing service=o11y-fault-probe-old', False)]:
    messages = [{'webhook_id': webhook_id, 'content': body}]
    assert bool(received(_discord_messages={'json': messages},
                         _webhook_id='123', _delivery_marker=marker)) is expected
assert next(t for t in tasks if t['name'] == 'Require a readable firing receipt from the owned webhook')['ansible.builtin.assert']['fail_msg']

grouped_wait = env.compile_expression(receipt['until'])
grouped_alerts = {'data': {'alerts': [
    {'labels': {'alertname': 'Service metrics endpoint down', 'grafana_folder': 'agent-cloud',
                'service': 'pilot', 'cluster': 'c',
                'environment': 'prod', 'instance': '127.0.0.1:65534'}, 'state': 'Alerting'},
    {'labels': {'alertname': 'Service metrics endpoint down', 'grafana_folder': 'agent-cloud',
                'service': 'pilot', 'cluster': 'c',
                'environment': 'prod', 'instance': '127.0.0.1:65535'}, 'state': 'firing'},
]}}
grouped_firing = json.loads(json.dumps(grouped_alerts))
for alert in grouped_firing['data']['alerts']:
    alert['labels']['alertname'] = 'Unrelated rule'
grouped_until = env.compile_expression(wait['until'])
grouped_facts = {'_firing_alerts': {'rc': 0, 'stdout': json.dumps(grouped_alerts)},
                 '_service_down_rule': {'stdout': json.dumps({'title': 'Service metrics endpoint down'})},
                 'o11y_grouped_probe': True, 'expected_service': 'pilot', '_drill_cluster': 'c',
                 '_drill_environment': 'prod', '_probe_expected_instances': ['127.0.0.1:65534', '127.0.0.1:65535']}
assert grouped_until(**grouped_facts)
grouped_facts['_firing_alerts']['stdout'] = json.dumps(grouped_firing)
assert not grouped_until(**grouped_facts)

grouped_marker = 'o11y-delivery-status=firing service=o11y-fault-probe-new'
grouped_content = (grouped_marker + '\n' + grouped_marker + '\n**Firing**\nLabels:\n'
    ' - instance = 127.0.0.1:65534\n - instance = 127.0.0.1:65535\n'
    'Annotations:\n - dashboard_url = https://grafana.test/d/service-overview?var-service=o11y-fault-probe-new')
grouped_facts = {'_discord_messages': {'json': [{'webhook_id': '123', 'content': grouped_content}]},
                 '_webhook_id': '123', '_delivery_marker': grouped_marker, 'o11y_grouped_probe': True,
                 'expected_service': 'o11y-fault-probe-new',
                 '_probe_expected_instances': ['127.0.0.1:65534', '127.0.0.1:65535']}
assert grouped_wait(**grouped_facts)
for bad in (grouped_content.replace(grouped_marker, grouped_marker + '-other', 1),
            grouped_content.replace('127.0.0.1:65534', '127.0.0.1:655340'),
            grouped_content.replace('127.0.0.1:65535', '127.0.0.1:655350'),
            grouped_content.replace('var-service=o11y-fault-probe-new', 'var-service=o11y-fault-probe-new-other')):
    grouped_facts['_discord_messages']['json'][0]['content'] = bad
    assert not grouped_wait(**grouped_facts), bad
grouped_facts['_discord_messages']['json'] = [
    {'webhook_id': '123', 'content': grouped_marker},
    {'webhook_id': '123', 'content': grouped_content.replace(grouped_marker + '\n', '', 2)},
]
assert not grouped_wait(**grouped_facts)
PY
}

@test "o11y: visible Discord receipt assertion emits counts only" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local valid_playbook="$BATS_TEST_TMPDIR/discord-valid.yml"
  local invalid_playbook="$BATS_TEST_TMPDIR/discord-invalid.yml"
  python3 - "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-probe.yml" "$valid_playbook" "$invalid_playbook" <<'PY'
import pathlib
import sys
import yaml

probe = yaml.safe_load(pathlib.Path(sys.argv[1]).read_text())
pending = list(probe)
tasks = []
while pending:
    task = pending.pop(0)
    if not isinstance(task, dict):
        continue
    tasks.append(task)
    for key in ("block", "rescue", "always", "tasks"):
        pending[0:0] = task.get(key, [])
summary = next(task for task in tasks if task.get("name") == "Count the matching Discord receipt without retaining its content")
assertion = next(task for task in tasks if task.get("name") == "Require a readable firing receipt from the owned webhook")
marker = "o11y-delivery-status=firing service=o11y-fault-probe-new"
content = "\n".join([
    marker, marker, "**Firing**", "Labels:", " - instance = 127.0.0.1:65534",
    " - instance = 127.0.0.1:65535", "Annotations:",
    " - dashboard_url = https://grafana.test/d/service-overview?var-service=o11y-fault-probe-new",
])
def write_play(path, body, failed):
    play = [{
    "hosts": "localhost",
    "gather_facts": False,
    "vars": {"drill_expect_alert": True, "o11y_grouped_probe": True,
             "_delivery_marker": marker, "expected_service": "o11y-fault-probe-new",
             "_probe_expected_instances": ["127.0.0.1:65534", "127.0.0.1:65535"]},
    "tasks": [
        {
            "name": "seed synthetic protected Discord response",
            "ansible.builtin.set_fact": {
                "_discord_messages": {
                    "failed": failed,
                    "json": [{"webhook_id": "synthetic-webhook", "content": body}],
                    "request": {"headers": {"Authorization": "Bot SYNTHETIC_TOKEN_SECRET"}},
                },
                "_webhook_id": "synthetic-webhook",
            },
            "no_log": True,
        },
        summary,
        assertion,
    ],
    }]
    pathlib.Path(path).write_text(yaml.safe_dump(play), encoding="utf-8")
write_play(sys.argv[2], content, False)
write_play(sys.argv[3], marker, False)
PY
  run_o11y_guard -i localhost, "$valid_playbook"
  [ "$status" -eq 0 ]
  run_o11y_guard -i localhost, "$invalid_playbook"
  [ "$status" -ne 0 ]
  assert_contains "$output" "Discord firing receipt was incomplete after the wait: webhook messages=1, readable messages=1, owned messages=1"
  refute_contains "$output" "o11y-delivery-status=firing service=o11y-fault-probe-new"
  refute_contains "$output" "SYNTHETIC_TOKEN_SECRET"
}

@test "o11y: delivery canary restores paused rules through the shared task" {
  python3 - "$REPO_ROOT/platform/playbooks/drill-o11y-alert-canary.yml" \
    "$REPO_ROOT/platform/playbooks/restore-o11y-alert-baseline.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-restore-alert-baseline.yml" \
    "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import posixpath
import sys
import yaml

# Each playbook's [0] imports the extra-var guard.
canary, recovery, restore, catalog = [d[1:] if isinstance(d, list) and d and isinstance(d[0], dict) and d[0].get('ansible.builtin.import_playbook') == 'refuse-internal-extra-vars.yml' else d for d in (yaml.safe_load(open(path)) for path in sys.argv[1:])]
assert canary[0]['ansible.builtin.import_playbook'] == 'preflight-target-group.yml'
assert canary[1]['name'] == 'Verify the reviewed Dev checkout before the canary'
assert canary[2]['name'] == 'Prove alert delivery and restore the paused baseline'
tasks = canary[2]['tasks']
assert next(i for i, task in enumerate(tasks) if task['name'] == 'Refuse an already active service-down rule') < next(
    i for i, task in enumerate(tasks) if 'block' in task)
delivery = next(i for i, task in enumerate(tasks) if task['name'] == 'Verify Discord delivery prerequisites before activation')
flight = next(task for task in tasks if 'block' in task)
assert delivery < tasks.index(flight)
assert flight['block'][1]['name'] == 'Render a production-only unreachable scrape target'
assert '127.0.0.1:65535' in flight['block'][1]['ansible.builtin.copy']['content']
assert 'service: "{{ _probe }}"' in flight['block'][1]['ansible.builtin.copy']['content']
provision = next(task for task in flight['block'] if task.get('ansible.builtin.include_tasks') == 'tasks/o11y-alert-provision.yml')
assert provision['vars']['o11y_alerts_enabled'] is True
assert flight['block'][-1]['ansible.builtin.include_tasks'] == 'tasks/o11y-alert-probe.yml'
assert flight['always'][0]['ansible.builtin.include_tasks'] == 'tasks/o11y-restore-alert-baseline.yml'
assert recovery[-1]['tasks'][-1]['ansible.builtin.include_tasks'] == 'tasks/o11y-restore-alert-baseline.yml'
assert 'not (o11y_alerts_enabled | default(false) | bool)' in recovery[-1]['tasks'][0]['ansible.builtin.assert']['that']
assert not any('manage-secrets.yml' in str(task) for task in restore)
directory = next(i for i, task in enumerate(restore) if task['name'] == 'Recreate the generated Grafana alert provisioning directory')
rules = next(i for i, task in enumerate(restore) if task['name'] == 'Render paused Grafana alert rules without OpenBao')
assert directory < rules
assert restore[directory]['ansible.builtin.file']['state'] == 'directory'
assert all(directory < i and posixpath.dirname(task['ansible.builtin.template']['dest']) == restore[directory]['ansible.builtin.file']['path']
           for i, task in enumerate(restore) if 'ansible.builtin.template' in task)
assert any(task['name'] == 'Remove the canary webhook from the existing runtime environment' for task in restore)
assert next(task for task in restore if task['name'] == 'Remove only the generated production canary scrape declaration')['ansible.builtin.file']['state'] == 'absent'
assert next(task for task in restore if task['name'] == 'Restart o11y with the paused baseline')['environment']['LOCAL_MODE'] != 'true'
assert any(task.get('vars', {}).get('o11y_alerts_enabled') is False for task in restore)
assert any(task['name'] == 'Require the service-down rule to be paused again' for task in restore)
assert any(task['name'] == 'Require the canary contact point to be absent again' for task in restore)
assert restore[-1]['name'] == 'Clear the production canary marker only after baseline verification'
templates = {item['name']: item for item in catalog['templates']}
for name in ('Drill o11y Alert Canary (Dev)', 'Restore o11y Alert Baseline (Dev)'):
    assert templates[name]['repository'] == 'agent-cloud dev'
    assert templates[name]['survey_vars'][0]['name'] == 'expected_repository_sha'
PY
  for name in observability.yml contact.yml; do
    grep -qxF "config/grafana/provisioning/alerting/$name" "$DEPLOY_DIR/.gitignore"
    grep -qF -- "--exclude platform/services/o11y/deployment/config/grafana/provisioning/alerting/$name" \
      "$REPO_ROOT/platform/playbooks/tasks/place-monorepo.yml"
  done
}

@test "o11y: production canary uses one static failed scrape and restores it before restart" {
  python3 - "$REPO_ROOT/platform/playbooks/drill-o11y-alert-canary.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-probe.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-restore-alert-baseline.yml" \
    "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-provision.yml" <<'PY'
import sys
import yaml
from jinja2 import Environment, StrictUndefined

# Each playbook's [0] imports the extra-var guard.
canary, probe, restore, deploy, provision = [d[1:] if isinstance(d, list) and d and isinstance(d[0], dict) and d[0].get('ansible.builtin.import_playbook') == 'refuse-internal-extra-vars.yml' else d for d in (yaml.safe_load(open(path, encoding='utf-8')) for path in sys.argv[1:])]
tasks = canary[2]['tasks']
slot = next(i for i, task in enumerate(tasks) if task['name'] == 'Require a clean production canary slot')
flight = next(i for i, task in enumerate(tasks) if 'block' in task)
assert slot < flight
assert next(task for task in tasks if task['name'] == 'Place the reviewed checkout for local canary rendering')['when'] == 'local_mode | default(false) | bool'
assert next(task for task in tasks if task['name'] == 'Read tracked changes in the deployed production checkout')['ansible.builtin.command']['argv'] == ['git', 'status', '--porcelain', '--untracked-files=no']
that = next(task for task in tasks if task['name'] == 'Refuse a receiver not already deployed from the reviewed revision')['ansible.builtin.assert']['that']
when_env = Environment(undefined=StrictUndefined)
# Ansible's bool filter (ansible-core 2.20 `to_bool`): true only for yes, on, true or 1 in any case, so an
# extra var such as -e local_mode=false, which arrives as the string 'false', is false.
when_env.filters['bool'] = lambda value: str(value).lower() in ('yes', 'on', 'true', '1')
checks = [when_env.compile_expression(item) for item in that]
def receiver_passes(revision, changes):
    return all(check(_deployed_revision={'stdout': revision}, expected_repository_sha='abc', _deployed_changes={'stdout': changes}) for check in checks)
assert receiver_passes('abc', '')
assert not receiver_passes('def', '')
assert not receiver_passes('abc', ' M platform/x.yml')
assert next(i for i, task in enumerate(tasks) if task['name'] == 'Require a cleared production canary marker') < flight
route = next(task for task in tasks if task['name'] == 'Require the production route values already deployed')
assert route['ansible.builtin.command']['argv'][1] == '-Fxq'
assert route['loop'] == ['O11Y_ZONE={{ o11y_zone }}', 'O11Y_AUTHENTIK_EDGE_IP={{ _auth_edge_ip }}']
block = tasks[flight]['block']
assert block[0]['ansible.builtin.copy']['dest'].endswith('/config/.o11y-alert-canary-active')
static = next(task for task in block if task['name'] == 'Render a production-only unreachable scrape target')
rendered = Environment(undefined=StrictUndefined).from_string(static['ansible.builtin.copy']['content']).render(
    _probe='o11y-fault-probe-abcdef123456')
job, = yaml.safe_load(rendered)['scrape_configs']
target, = job['static_configs']
assert target['targets'] == ['127.0.0.1:65535']
assert target['labels']['service'] == 'o11y-fault-probe-abcdef123456'
static_when = when_env.compile_expression(static['when'])
assert static_when() and static_when(local_mode=False) and static_when(local_mode='false')
assert not static_when(local_mode=True) and not static_when(local_mode='true')
canary_provision = next(task for task in block if task.get('ansible.builtin.include_tasks') == 'tasks/o11y-alert-provision.yml')
assert canary_provision['vars']['o11y_canary_preserve_env'] is True
append = next(task for task in provision if task['name'] == 'Add only the canary webhook to the existing runtime environment')
assert append['no_log'] is True and append['ansible.builtin.lineinfile']['mode'] == '0600'
assert next(task for task in provision if task.get('ansible.builtin.include_tasks') == 'manage-secrets.yml')['when'] == 'not (o11y_canary_preserve_env | default(false) | bool)'
assert next(task for task in probe[-1]['block'] if task['name'] == 'Start the opted-in probe with no metrics listener')['when'][-1] == 'local_mode | default(false) | bool'
names = [task['name'] for task in restore]
assert names.index('Remove only the generated production canary scrape declaration') < names.index('Restart o11y with the paused baseline')
assert names.index('Require the canary contact point to be absent again') < names.index('Clear the production canary marker only after baseline verification')
assert tasks[flight]['always'][0]['ansible.builtin.include_tasks'] == 'tasks/o11y-restore-alert-baseline.yml'
normal = next(play for play in deploy if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')['tasks']
names = [task['name'] for task in normal]
assert names.index('Refuse a normal deploy while the production canary needs restoration') < names.index('Place the monorepo + ensure podman/compose')
assert len(next(task for task in normal if task['name'] == 'Refuse a normal deploy while the production canary needs restoration')['ansible.builtin.assert']['that']) == 2
PY
}

@test "o11y: shared local placement preserves rendered configs and alerts and copies committed rules" {
  command -v rsync >/dev/null 2>&1 || skip "rsync not available"
  python3 - "$REPO_ROOT/platform/playbooks/tasks/place-monorepo.yml" "$DEPLOY_DIR/.gitignore" <<'PY'
from pathlib import Path
import subprocess
import sys
import tempfile
import yaml

placement = yaml.safe_load(Path(sys.argv[1]).read_text())
script = next(task['ansible.builtin.shell'] for task in placement
              if task['name'] == 'Copy working tree into place (local mode)')
assert '--delete-excluded' not in script
rel = Path('platform/services/o11y/deployment/config/grafana/provisioning/alerting')
generated = Path('platform/services/o11y/deployment/config')
with tempfile.TemporaryDirectory(prefix='o11y-placement-') as tmp:
    source, target = Path(tmp) / 'source', Path(tmp) / 'target'
    (source / rel).mkdir(parents=True)
    (source / 'platform/services/o11y/deployment/.gitignore').write_text(Path(sys.argv[2]).read_text())
    (source / rel / 'inference.yml').write_text('committed\n')
    (source / generated).mkdir(parents=True, exist_ok=True)
    (source / generated / 'loki-config.yml').write_text('committed config\n')
    (target / generated).mkdir(parents=True)
    for name in ('config.alloy', 'prometheus.yml'):
        (target / generated / name).write_text('rendered config\n')
    (target / rel).mkdir(parents=True)
    for name in ('observability.yml', 'contact.yml'):
        (target / rel / name).write_text('rendered\n')
    rendered = script.replace('{{ _monorepo_dir }}', str(target)).replace(
        '{{ playbook_dir | dirname | dirname }}', str(source))
    subprocess.run(['bash', '-c', rendered], check=True, capture_output=True, text=True)
    assert all((target / rel / name).read_text() == 'rendered\n'
               for name in ('observability.yml', 'contact.yml'))
    assert all((target / generated / name).read_text() == 'rendered config\n'
               for name in ('config.alloy', 'prometheus.yml'))
    assert (target / generated / 'loki-config.yml').read_text() == 'committed config\n'
    assert (target / rel / 'inference.yml').read_text() == 'committed\n'
PY
}

@test "o11y: retention defaults reach Prometheus and Loki" {
  grep -q "O11Y_PROM_RETENTION={{ o11y_prom_retention | default('15d') }}" "$DEPLOY_DIR/templates/env.j2"
  grep -q "O11Y_LOKI_RETENTION={{ o11y_loki_retention | default('7d') }}" "$DEPLOY_DIR/templates/env.j2"
  grep -q 'storage.tsdb.retention.time=${O11Y_PROM_RETENTION:-15d}' "$DEPLOY_DIR/compose.yml"
  grep -q -- '-config.expand-env=true' "$DEPLOY_DIR/compose.yml"
  grep -q 'retention_period: ${O11Y_LOKI_RETENTION:-7d}' "$DEPLOY_DIR/config/loki-config.yml"
}

@test "o11y: Loki and Tempo aggregate ingestion defaults are explicit" {
  python3 - "$DEPLOY_DIR/config/loki-config.yml" "$DEPLOY_DIR/config/tempo-config.yml" <<'PY'
import sys
import yaml

loki = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
limits = loki['limits_config']
assert {key: limits[key] for key in (
    'ingestion_rate_strategy', 'ingestion_rate_mb', 'ingestion_burst_size_mb',
    'max_global_streams_per_user', 'per_stream_rate_limit',
    'per_stream_rate_limit_burst', 'max_line_size', 'max_label_names_per_series',
)} == {
    'ingestion_rate_strategy': 'global', 'ingestion_rate_mb': 4,
    'ingestion_burst_size_mb': 6, 'max_global_streams_per_user': 5000,
    'per_stream_rate_limit': '3MB', 'per_stream_rate_limit_burst': '15MB',
    'max_line_size': '256KB', 'max_label_names_per_series': 15,
}
assert limits['retention_period'] == '${O11Y_LOKI_RETENTION:-7d}'
assert limits['reject_old_samples_max_age'] == '${O11Y_LOKI_RETENTION:-7d}'

tempo = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))
defaults = tempo['overrides']['defaults']
assert defaults['ingestion'] == {
    'rate_strategy': 'local', 'rate_limit_bytes': 15000000,
    'burst_size_bytes': 20000000, 'max_traces_per_user': 10000,
}
assert defaults['global'] == {'max_bytes_per_trace': 5000000}
assert tempo['compactor']['compaction']['block_retention'] == '${O11Y_TEMPO_RETENTION:-168h}'
assert tempo['metrics_generator']['storage'] == {
    'path': '/var/tempo/generator/wal',
    'remote_write': [{'url': 'http://prometheus:9090/api/v1/write'}],
}
assert tempo['metrics_generator']['processor']['service_graphs'] == {
    'max_items': 1000, 'workers': 2,
}
assert tempo['metrics_generator']['processor']['span_metrics'] == {
    'intrinsic_dimensions': {
        'service': True, 'span_name': False, 'span_kind': True,
        'status_code': True, 'status_message': False,
    },
    'histogram_buckets': [0.05, 0.1, 0.25, 0.5, 1, 2, 5],
}
assert defaults['metrics_generator'] == {
    'processors': '${O11Y_TEMPO_METRIC_PROCESSORS:-[]}', 'max_active_series': 2000,
}
PY
}

@test "o11y: committed config-as-code present (prometheus/loki/alloy/grafana)" {
  # Prometheus self-scrape is the committed config-as-code. Per-target scrapes
  # (Caddy :2019, cAdvisor, ...) are deferred to Phase 2 in the Prometheus template
  # because Caddy's admin API is loopback-only and not yet cross-container
  # routable — so do NOT assert caddy:2019 here (O11Y-DEPLOYMENT.md Phase 2).
  grep -q 'job_name: prometheus' "$DEPLOY_DIR/templates/prometheus.yml.j2"
  grep -q 'schema: v13' "$DEPLOY_DIR/config/loki-config.yml"
  grep -q 'loki.write' "$DEPLOY_DIR/templates/config.alloy.j2"
  grep -qE 'url: http://prometheus:9090' "$DEPLOY_DIR/config/grafana/provisioning/datasources/datasources.yml"
  grep -qE 'url: http://loki:3100' "$DEPLOY_DIR/config/grafana/provisioning/datasources/datasources.yml"
}

@test "o11y: OTLP mTLS is opt-in on the existing receiver and journal endpoint" {
  python3 - "$DEPLOY_DIR/templates/config.alloy.j2" "$DEPLOY_DIR/templates/journal.alloy.j2" "$DEPLOY_DIR/compose.otlp-tls.yml" "$DEPLOY_DIR/compose.journal.otlp-tls.yml" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$REPO_ROOT/platform/playbooks/clean-deploy-o11y.yml" "$REPO_ROOT/.gitignore" <<'PY'
import json
import re
import sys
import yaml
from jinja2 import Environment, StrictUndefined

receiver, journal, receiver_overlay, journal_overlay, deploy, clean, gitignore = [open(path, encoding='utf-8').read() for path in sys.argv[1:]]
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
receiver_block = re.search(r'otelcol\.receiver\.otlp "traces" \{.*?\n\}', receiver, re.S).group()
off = env.from_string(receiver_block).render(o11y_otlp_tls_enabled=False)
on = env.from_string(receiver_block).render(o11y_otlp_tls_enabled=True)
assert 'tls {' not in off
assert 'endpoint = "0.0.0.0:4317"' in off and 'endpoint = "0.0.0.0:4317"' in on
assert 'cert_file = "/certs/otlp-server/current/cert.pem"' in on
assert 'client_ca_file = "/certs/step-ca-bundle.crt"' in on
assert 'reload_interval = "1m"' in on

journal_block = re.search(r'otelcol\.exporter\.otlp "journal" \{.*?\n\}', journal, re.S).group()
off = env.from_string(journal_block).render(o11y_otlp_tls_enabled=False, o11y_otlp_bind='otlp.internal.test')
on = env.from_string(journal_block).render(o11y_otlp_tls_enabled=True, o11y_otlp_bind='otlp.internal.test', o11y_otlp_tls_server_name='o11y.internal.test')
assert 'insecure = true' in off and 'insecure = true' not in on
assert 'server_name = "o11y.internal.test"' in on
assert 'cert_file = "/certs/journal-client/current/cert.pem"' in on
assert 'reload_interval = "1m"' in on

for overlay, service, expected in ((receiver_overlay, 'alloy', ('./certs/o11y-otlp-server', '/certs/otlp-server')),
                                   (journal_overlay, 'journal-collector', ('./certs/o11y-journal', '/certs/journal-client'))):
    mount, = yaml.safe_load(overlay)['services'][service]['volumes'][:1]
    assert (mount['source'], mount['target']) == expected
    assert mount['read_only'] is True and mount['bind']['create_host_path'] is False
    assert all(item['read_only'] is True for item in yaml.safe_load(overlay)['services'][service]['volumes'])
deploy_plays = yaml.safe_load(deploy)
deploy_tasks = next(
    play['tasks'] for play in deploy_plays
    if any(task.get('name') == 'Place the monorepo + ensure podman/compose'
           for task in play.get('tasks', []))
)
tls_validation = next(
    task for task in deploy_tasks
    if task.get('name') == 'Validate the fixed receiver and journal TLS contract before placement or rendering'
)
placement = next(task for task in deploy_tasks
                 if task.get('name') == 'Place the monorepo + ensure podman/compose')
mount_assertion = next(
    task for task in next(play['tasks'] for play in deploy_plays if play.get('name') == 'Phase 3: Verify o11y')
    if task.get('name') == 'Require exact read-only runtime receiver TLS mounts'
)
assert 'o11y_otlp_tls_enabled | default(false)' in str(tls_validation['when'])
assert deploy_tasks.index(tls_validation) < deploy_tasks.index(placement)
mount_that = '\n'.join(map(str, mount_assertion['ansible.builtin.assert']['that']))
assert mount_assertion['when'] == 'not ansible_check_mode'
assert "'Source', 'equalto', _deploy_dir ~ '/certs/o11y-otlp-server'" in mount_that
assert "'Destination', 'equalto', '/certs/otlp-server'" in mount_that
assert "'Source', 'equalto', _deploy_dir ~ '/certs/step-ca-bundle.crt'" in mount_that
assert "'Destination', 'equalto', '/certs/step-ca-bundle.crt'" in mount_that
assert "'RW', 'equalto', false" in mount_that
play = next(p for p in yaml.safe_load(deploy) if p.get('name') == 'Phase 2: Start o11y')
source_review = next(t for t in play['tasks'] if t.get('name') == 'Run deploy.sh with a protected source-review input')
deploy_task = next(t for t in source_review['block'] if t.get('name') == 'Run deploy.sh (container lifecycle)')
overlays = deploy_task['environment']['COMPOSE_OVERLAYS']
assert env.from_string(overlays).render(local_mode=True, o11y_otlp_tls_enabled=False, o11y_inference_probe_enabled=False) == ''
assert env.from_string(overlays).render(local_mode=False, o11y_otlp_tls_enabled=False, o11y_inference_probe_enabled=False) == 'capacity/compose.textfile.yml'
assert env.from_string(overlays).render(local_mode=True, o11y_otlp_tls_enabled=True, o11y_inference_probe_enabled=False) == 'compose.otlp-tls.yml'
clean_plays = yaml.safe_load(clean)
clean_tasks = next(play['tasks'] for play in clean_plays if play.get('name') == 'Clean o11y deployment')
clean_tls_guard = next(task for task in clean_tasks
                       if task.get('name') == 'Refuse TLS-enabled clean deploy before any teardown')
clean_destroy = next(task for task in clean_tasks if task.get('name') == 'Destroy existing deployment')
assert 'o11y_otlp_tls_enabled' in str(clean_tls_guard['ansible.builtin.assert']['that'])
assert clean_tasks.index(clean_tls_guard) < clean_tasks.index(clean_destroy)
assert 'platform/services/o11y/deployment/certs/' in gitignore.splitlines()
PY
}

@test "o11y: enabled TLS deploy and Clean Deploy refuse before placement or teardown" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe-local:
          ansible_connection: local
YAML
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/deploy-guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "o11y_svc",
    [("platform/playbooks/tasks/assert-o11y-otlp-tls.yml", "Require one internal CA for o11y OTLP TLS",
      "platform/playbooks/deploy-o11y.yml",
      "Validate the fixed receiver and journal TLS contract before placement or rendering")],
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/deploy-guard.yml" \
    -e local_mode=true -e o11y_otlp_tls_enabled=true
  [ "$status" -ne 0 ]
  assert_contains "$output" "o11y OTLP TLS requires exactly one step_ca_svc host"

  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/clean-guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "o11y_svc",
    [
        ("platform/playbooks/tasks/assert-reset-confirmed.yml", "Refuse a reset the launch did not name"),
        ("platform/playbooks/clean-deploy-o11y.yml", "Refuse TLS-enabled clean deploy before any teardown"),
    ],
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/clean-guard.yml" \
    -e local_mode=true -e o11y_otlp_tls_enabled=true \
    -e confirm_reset=o11y-probe-local
  [ "$status" -ne 0 ]
  assert_contains "$output" "Clean Deploy o11y would remove the issued OTLP certificate tree"
  assert_precedes "$REPO_ROOT/platform/playbooks/clean-deploy-o11y.yml" \
    'Refuse TLS-enabled clean deploy before any teardown' 'Destroy existing deployment'
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    'Validate the fixed receiver and journal TLS contract before placement or rendering' \
    'Place the monorepo'
  assert_precedes "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-tls.yml" \
    'Require one internal CA for o11y OTLP TLS' \
    'Distribute the authoritative internal CA bundle to the fixed o11y certificate directory'
}

@test "o11y: runtime readback requires the exact deduplicated TLS mount set" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import sys
import yaml
from jinja2 import Environment

plays = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
verify = next(play for play in plays if play.get("name") == "Phase 3: Verify o11y")
task = next(task for task in verify["tasks"]
            if task.get("name") == "Require exact read-only runtime receiver TLS mounts")
environment = Environment()
environment.filters["bool"] = bool
checks = [environment.compile_expression(item)
          for item in task["ansible.builtin.assert"]["that"]]
root = "/srv/o11y"
server = {"Source": root + "/certs/o11y-otlp-server", "Destination": "/certs/otlp-server", "RW": False}
bundle = {"Source": root + "/certs/step-ca-bundle.crt", "Destination": "/certs/step-ca-bundle.crt", "RW": False}

def accepts(mtls, internal_ca, mounts):
    context = {
        "_o11y_otlp_runtime_mounts": mounts,
        "_o11y_availability_internal_ca": internal_ca,
        "o11y_otlp_tls_enabled": mtls,
        "_deploy_dir": root,
    }
    return all(check(**context) for check in checks)

cases = [
    (False, False, []),
    (False, True, [bundle]),
    (True, False, [server, bundle]),
    (True, True, [server, bundle]),
]
for mtls, internal_ca, mounts in cases:
    assert accepts(mtls, internal_ca, mounts), (mtls, internal_ca)
    for missing in mounts:
        assert not accepts(mtls, internal_ca, [mount for mount in mounts if mount is not missing])
assert not accepts(False, True, [bundle, bundle])
assert not accepts(True, False, [{**server, "Source": root + "/wrong/cert-tree"}, bundle])
assert not accepts(True, False, [{**server, "RW": True}, bundle])
PY
}

@test "o11y: DGX scrape jobs render from inventory with GPU optional" {
  python3 - "$DEPLOY_DIR/templates/scrape-dgx-spark.yml.j2" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
env.filters['mandatory'] = lambda value: value
plays = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))
phase_one = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
assert 'vars/o11y-metric-labels.yml' in phase_one['vars_files']
policy = yaml.safe_load(open(sys.argv[2].rsplit('/', 1)[0] + '/vars/o11y-metric-labels.yml', encoding='utf-8'))['_o11y_forbidden_metric_label_names_regex']
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
values = {
    'dgx_spark_nodes': [
        {'name': 'spark-1', 'address': '192.0.2.1'},
        {'name': 'spark-2', 'address': '192.0.2.2'},
    ],
    'dgx_spark_node_exporter_port': 9100,
    'dgx_spark_gpu_exporter_port': 9400,
    'dgx_spark_head_address': '192.0.2.1',
    'dgx_spark_head_name': 'spark-1',
    'dgx_spark_api_port': 8000,
    'o11y_scrape_limits': {'body_size_limit_bytes': 16777216, 'sample_limit': 10000, 'label_limit': 64,
                           'label_name_length_limit': 128, 'label_value_length_limit': 2048},
    'o11y_scrape_limits_reviewed': True,
    '_o11y_forbidden_metric_label_names_regex': policy,
}

for gpu in (False, True):
    config = yaml.safe_load(template.render(**values, dgx_spark_gpu_exporter_enabled=gpu))
    assert list(config) == ['scrape_configs']
    jobs = config['scrape_configs']
    assert [job['job_name'] for job in jobs] == (
        ['dgx-spark-node', 'dgx-spark-gpu', 'dgx-spark-vllm']
        if gpu else ['dgx-spark-node', 'dgx-spark-vllm']
    )
    assert jobs[0]['static_configs'][1]['targets'] == ['192.0.2.2:9100']
    assert jobs[-1]['static_configs'][0]['labels']['node'] == 'spark-1'
    assert all(job['metric_relabel_configs'][0]['regex'] == policy for job in jobs)
PY
}

@test "o11y: DGX source probe is bounded and scraping remains opt-in" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$REPO_ROOT/platform/playbooks/probe-o11y-dgx-exporter.yml" "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import re
import sys

import yaml
from jinja2 import Environment, StrictUndefined

deploy = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
tasks = next(play['tasks'] for play in deploy if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
by_name = {task['name']: task for task in tasks}
gate = 'dgx_spark_scrape_enabled | default(false) | bool'
settings = by_name['Require complete DGX scrape settings when scraping is enabled']
assert settings['when'] == gate
assert 'dgx_spark_nodes | default([]) | length > 0' in settings['ansible.builtin.assert']['that']
assert by_name['Render DGX scrape targets only after source proof enables scraping']['when'] == gate
assert by_name['Remove DGX scrape targets while scraping is disabled']['when'] == f'not ({gate})'

probe = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))[1:]  # [0] imports the extra-var guard
assert probe[0]['vars'] == {'preflight_group': 'o11y_svc', 'preflight_group_expected': 'o11y_svc'}
preflight = probe[1]['tasks']
assert any(task['name'] == 'Refuse a different controller revision' for task in preflight)
assert any(task['name'] == 'Refuse an altered controller checkout' for task in preflight)
node_play = probe[2]
assert node_play['hosts'] == 'o11y_svc'
env = Environment(undefined=StrictUndefined)
env.tests['search'] = lambda value, pattern: re.search(pattern, value) is not None
env.filters['bool'] = lambda value: value is True or str(value).lower() in ('true', 'yes', '1')
selector = env.compile_expression(node_play['vars']['_probe_nodes'].removeprefix('{{').removesuffix('}}').strip())
nodes = [{'name': 'spark-1', 'address': '192.0.2.1'}, {'name': 'spark-2', 'address': '192.0.2.2'}]
assert selector(dgx_spark_nodes=nodes, probe_node_name='spark-2') == [nodes[1]]
assert selector(dgx_spark_nodes=nodes, probe_node_name='unknown') == []
steps = {task['name']: task for task in node_play['tasks']}
route = steps['Read the receiver route and chosen source']
route_check = env.compile_expression(steps['Require a route with an explicit source address']['ansible.builtin.assert']['that'])
request = steps['Send one direct bounded metrics request from the receiver']
assert route['ansible.builtin.command']['argv'][-1] == '{{ _probe_node.address }}'
assert route_check(_probe_route={'stdout': '192.0.2.2 dev eth0 src 192.0.2.10'}) is True
assert route_check(_probe_route={'stdout': '192.0.2.2 dev eth0'}) is False
assert request['ansible.builtin.uri']['url'].startswith('http://{{ _probe_node.address }}:')
assert request['ansible.builtin.uri']['use_proxy'] is False
assert request['ansible.builtin.uri']['follow_redirects'] == 'none'
assert request['ansible.builtin.uri']['timeout'] == 5
assert request['when'] == 'not ansible_check_mode'
assert request['failed_when'] is False
status_guard = env.compile_expression(steps['Refuse a probe result without an HTTP status']['ansible.builtin.assert']['that'])
outcome = env.compile_expression(steps['Require the observed outcome to match the declared probe phase']['ansible.builtin.assert']['that'])
assert status_guard(_probe_http={'status': -1}) is True
assert status_guard(_probe_http={'msg': 'module failed'}) is False
for status, expected, valid in [(200, 'true', True), (-1, 'false', True), (200, 'false', False), (-1, 'true', False)]:
    assert bool(outcome(_probe_http={'status': status}, probe_expect_reachable=expected)) is valid
template = next(item for item in yaml.safe_load(open(sys.argv[3], encoding='utf-8'))['templates'] if item['name'] == 'Probe o11y DGX Exporter (Dev)')
assert template['repository'] == 'agent-cloud dev'
assert [item['name'] for item in template['survey_vars']] == ['expected_repository_sha', 'probe_node_name', 'probe_expect_reachable']
PY
}

@test "o11y: endpoint probe accepts only declared metrics targets in check mode" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        receiver:
          ansible_connection: local
          monorepo_deploy_path: platform/services/o11y/deployment
          o11y_zone: example.invalid
          agentgateway_metrics_address: "192.0.2.9"
          agentgateway_metrics_port: 19002
          dgx_spark_nodes:
            - {name: spark-1, address: "192.0.2.1"}
          dgx_spark_head_name: spark-1
          dgx_spark_head_address: "192.0.2.1"
          dgx_spark_api_port: 8000
          o11y_scrape_limits:
            body_size_limit_bytes: 16777216
            sample_limit: 10000
            label_limit: 64
            label_name_length_limit: 128
            label_value_length_limit: 2048
          o11y_scrape_limits_reviewed: true
    agentgateway_svc:
      hosts:
        gateway:
          agw_stats_bind: "192.0.2.2"
          agw_stats_port: 19002
    caddy_svc:
      hosts:
        caddy:
          ansible_host: "192.0.2.3"
YAML
  local probe="$REPO_ROOT/platform/playbooks/probe-o11y-metrics-endpoint.yml"
  python3 - "$REPO_ROOT/platform/playbooks/probe-o11y-metrics-endpoint.yml" "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import sys
import yaml
probe = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))[1:]  # [0] imports the extra-var guard
steps = {task['name']: task for task in probe[2]['tasks']}
request = steps['Send one direct bounded metrics request from the receiver']
assert request['when'] == 'not ansible_check_mode'
assert request['ansible.builtin.uri']['url'] == 'http://{{ _probe_address }}:{{ _probe_port }}/metrics'
assert request['ansible.builtin.uri']['use_proxy'] is False
assert request['ansible.builtin.uri']['follow_redirects'] == 'none'
assert request['ansible.builtin.uri']['return_content'] is False
assert request['ansible.builtin.uri']['timeout'] == 5
assert request['timeout'] == 15
template = next(item for item in yaml.safe_load(open(sys.argv[2], encoding='utf-8'))['templates'] if item['name'] == 'Probe o11y Metrics Endpoint (Dev)')
assert template['repository'] == 'agent-cloud dev'
assert [item['name'] for item in template['survey_vars']] == ['expected_repository_sha', 'probe_target']
assert template['survey_vars'][1]['type'] == 'enum'
PY
  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/probe-guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "receiver",
    [
        ("platform/playbooks/probe-o11y-metrics-endpoint.yml", "Require one fixed target kind and its inventory declaration"),
        ("platform/playbooks/probe-o11y-metrics-endpoint.yml", "Resolve the fixed inventory endpoint"),
        ("platform/playbooks/probe-o11y-metrics-endpoint.yml", "Refuse an unusable metrics address or port"),
    ],
)
PY
  for target in dgx-vllm agentgateway; do
    run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/probe-guard.yml" \
      -e probe_target="$target"
    [ "$status" -eq 0 ]
    assert_contains "$output" "Refuse an unusable metrics address or port"
  done
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/probe-guard.yml" \
    -e probe_target=arbitrary
  [ "$status" -ne 0 ]
  assert_contains "$output" "Select dgx-vllm or agentgateway"
  python3 - "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/missing-gateway.yml" "$BATS_TEST_TMPDIR/mismatched-head.yml" <<'PY'
import copy
import sys
import yaml
source = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
missing = copy.deepcopy(source)
del missing['all']['children']['agentgateway_svc']['hosts']['gateway']['agw_stats_bind']
with open(sys.argv[2], 'w', encoding='utf-8') as stream:
    yaml.safe_dump(missing, stream)
mismatched = copy.deepcopy(source)
mismatched['all']['children']['o11y_svc']['hosts']['receiver']['dgx_spark_head_address'] = '192.0.2.8'
with open(sys.argv[3], 'w', encoding='utf-8') as stream:
    yaml.safe_dump(mismatched, stream)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/missing-gateway.yml" "$BATS_TEST_TMPDIR/probe-guard.yml" \
    -e probe_target=agentgateway
  [ "$status" -ne 0 ]
  assert_contains "$output" "Select dgx-vllm or agentgateway"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/mismatched-head.yml" "$BATS_TEST_TMPDIR/probe-guard.yml" \
    -e probe_target=dgx-vllm
  [ "$status" -ne 0 ]
  assert_contains "$output" "Select dgx-vllm or agentgateway"

  python3 - "$REPO_ROOT" "$BATS_TEST_TMPDIR/deploy-target-guard.yml" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]) / "platform/tests"))
from o11y_preflight_fixture import build_play

root = Path(sys.argv[1])
build_play(
    Path(sys.argv[2]), root, "receiver",
    [("platform/playbooks/deploy-o11y.yml", "Require the receiver target to match the gateway's published stats listener")],
)
PY
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/deploy-target-guard.yml" \
    -e local_mode=false
  [ "$status" -ne 0 ]
  assert_contains "$output" "receiver's gateway scrape target differs"
  assert_precedes "$probe" 'Require one fixed target kind and its inventory declaration' \
    'Read the receiver route and chosen source'
  assert_precedes "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    "Require the receiver target to match the gateway's published stats listener" \
    'Place the monorepo'
}

@test "o11y: agentgateway scrape renders from a declared remote endpoint" {
  python3 - "$DEPLOY_DIR/templates/scrape-agentgateway.yml.j2" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
env.filters['mandatory'] = lambda value: value
plays = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))
phase_one = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
assert 'vars/o11y-metric-labels.yml' in phase_one['vars_files']
policy = yaml.safe_load(open(sys.argv[2].rsplit('/', 1)[0] + '/vars/o11y-metric-labels.yml', encoding='utf-8'))['_o11y_forbidden_metric_label_names_regex']
config = yaml.safe_load(env.from_string(open(sys.argv[1], encoding='utf-8').read()).render(
    agentgateway_metrics_address='gateway.example.test',
    agentgateway_metrics_port=19002,
    o11y_cluster='test-cluster',
    o11y_environment='prod',
    local_mode=False,
    o11y_scrape_limits={'body_size_limit_bytes': 16777216, 'sample_limit': 10000, 'label_limit': 64,
                        'label_name_length_limit': 128, 'label_value_length_limit': 2048},
    o11y_scrape_limits_reviewed=True,
    _o11y_forbidden_metric_label_names_regex=policy,
))
job = config['scrape_configs'][0]
assert job['job_name'] == 'agentgateway'
assert job['metrics_path'] == '/metrics'
assert job['static_configs'] == [{
    'targets': ['gateway.example.test:19002'],
    'labels': {'target_id': 'service:agentgateway', 'service': 'agentgateway', 'component': 'gateway', 'cluster': 'test-cluster', 'environment': 'prod'},
}]
assert job['metric_relabel_configs'][0]['regex'] == policy
PY
}

@test "o11y: alert rules and contact point render for both rollout states" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" "$DEPLOY_DIR/templates/alert-contact.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(
    open(sys.argv[1], encoding='utf-8').read()
)
contact_template = env.from_string(open(sys.argv[2], encoding='utf-8').read())
targets = [{'uid': 'o11y_missing_caddy', 'job': 'caddy', 'service': 'caddy-reverse-proxy/caddy',
            'instance': 'caddy:2021', 'cluster': 'test-cluster', 'environment': 'prod'}]
for enabled in (False, True):
    for declared in ([], targets):
        rules = yaml.safe_load(template.render(o11y_expected_metrics_targets=declared,
                                              o11y_expected_metrics_targets_reviewed=True,
                                              o11y_cluster='test-cluster', o11y_environment='prod',
                                              local_mode=False,
                                              o11y_alerts_enabled=enabled,
                                              o11y_receiver_loss_alerts_reviewed=enabled,
                                              o11y_backend_drop_alerts_reviewed=enabled))['groups'][0]['rules']
        rendered_targets = declared if enabled else []
        assert [rule['uid'] for rule in rules] == [
            'o11y_service_down', 'o11y_receiver_root_disk_low',
        ] + [target['uid'] for target in rendered_targets] + [
            'o11y_alloy_receiver_refused', 'o11y_tempo_exporter_enqueue_failed',
            'o11y_tempo_exporter_send_failed',
            'o11y_loki_discarded_samples', 'o11y_tempo_discarded_spans',
            'o11y_host_root_readonly',
        ]
        assert all(rule['isPaused'] is not enabled for rule in rules)
        assert all(('notification_settings' in rule) is enabled for rule in rules)
        assert rules[0]['annotations']['dashboard_url'] == '/d/service-overview?var-service={{ $labels.service }}'
        assert rules[0]['labels']['owner'] == 'platform-operations'
        assert rules[0]['labels']['environment'] == 'prod'
        disk_rule = rules[1]
        assert disk_rule['for'] == '15m'
        assert disk_rule['labels']['severity'] == 'warning'
        assert disk_rule['labels']['service'] == 'o11y/receiver-host'
        assert disk_rule['labels']['owner'] == 'platform-operations'
        assert disk_rule['data'][0]['model']['expr'] == (
            '100 * node_filesystem_avail_bytes{job="receiver-host",service="o11y/receiver-host",mountpoint="/"} '
            '/ node_filesystem_size_bytes{job="receiver-host",service="o11y/receiver-host",mountpoint="/"}'
        )
        assert disk_rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [10]}
        assert disk_rule['noDataState'] == 'Alerting'
        if rendered_targets:
            assert rules[2]['annotations']['dashboard_url'] == '/d/service-overview?var-service=caddy-reverse-proxy/caddy'
            assert rules[2]['title'] == 'Missing telemetry for caddy-reverse-proxy/caddy at caddy:2021'
            assert rules[2]['annotations']['summary'] == (
                'Expected metrics have disappeared for caddy-reverse-proxy/caddy at caddy:2021.'
            )
            assert rules[2]['labels']['service'] == 'caddy-reverse-proxy/caddy'
            assert rules[2]['labels']['owner'] == 'platform-operations'
            assert rules[2]['for'] == '2m'
            assert rules[2]['data'][0]['relativeTimeRange'] == {'from': 600, 'to': 0}
            assert rules[2]['data'][0]['model']['expr'] == (
                'absent_over_time(up{job="caddy",instance="caddy:2021",service="caddy-reverse-proxy/caddy",'
                'cluster="test-cluster",environment="prod"}[5m])'
            )
        if enabled:
            for rule in rules:
                settings = rule['notification_settings']
                expected_group_by = ['service', 'environment', 'cluster', 'alertname']
                assert settings['group_by'] == expected_group_by
                assert settings['group_wait'] == '30s'
                assert settings['group_interval'] == '5m'
                assert settings['repeat_interval'] == '4h'
        assert 'up{service!=""}' == rules[0]['data'][0]['model']['expr']
        assert rules[0]['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [0.5]}
        if rendered_targets:
            assert 'absent_over_time(up{job="caddy",instance="caddy:2021",service="caddy-reverse-proxy/caddy",cluster="test-cluster",environment="prod"}[5m])' == rules[2]['data'][0]['model']['expr']
    contact = yaml.safe_load(contact_template.render(o11y_alerts_enabled=enabled))
    if enabled:
        receiver = contact['contactPoints'][0]['receivers'][0]
        assert receiver['type'] == 'discord'
        assert receiver['settings']['url'] == '$O11Y_ALERT_DISCORD_WEBHOOK_URL'
        assert 'o11y-delivery-status=firing service=' in receiver['settings']['message']
        assert receiver['settings']['message'].index('o11y-delivery-status=firing service=') < receiver['settings']['message'].index('default.message')
    else:
        assert contact['deleteContactPoints'][0]['uid'] == 'o11y_ops_discord'
local_rules = yaml.safe_load(template.render(local_mode=True))['groups'][0]['rules']
assert local_rules[1]['uid'] == 'o11y_receiver_root_disk_low'
assert local_rules[1]['isPaused'] is True
assert local_rules[2]['uid'] == 'o11y_missing_caddy'
assert local_rules[3]['uid'] == 'o11y_alloy_receiver_refused'
assert local_rules[3]['isPaused'] is True
assert local_rules[5]['uid'] == 'o11y_tempo_exporter_send_failed'
assert local_rules[5]['isPaused'] is True
canary = 'o11y-fault-probe-' + 'a' * 12
canary_rules = yaml.safe_load(template.render(local_mode=True, o11y_alerts_enabled=True,
                                              o11y_alert_canary_service=canary))['groups'][0]['rules']
assert canary_rules[0]['data'][0]['model']['expr'] == f'up{{service="{canary}"}}'
assert canary_rules[0]['isPaused'] is False
assert all(rule['isPaused'] is True and 'notification_settings' not in rule for rule in canary_rules[1:])
related_targets = [
    targets[0],
    {**targets[0], 'uid': 'o11y_missing_caddy_secondary', 'instance': 'caddy-backup:2021'},
]
related_render = template.render(
    o11y_expected_metrics_targets=related_targets,
    o11y_expected_metrics_targets_reviewed=True,
    o11y_cluster='test-cluster', o11y_environment='prod',
    o11y_expected_metrics_targets_mode='legacy',
    local_mode=False, o11y_alerts_enabled=True,
)
related_rules = yaml.safe_load(related_render)['groups'][0]['rules']
target_rules = [rule for rule in related_rules if rule['uid'].startswith('o11y_missing_caddy')]
assert len(target_rules) == 2
assert len({rule['title'] for rule in target_rules}) == 2
assert all(' at ' in rule['title'] for rule in target_rules)
assert len({rule['labels']['instance'] for rule in target_rules}) == 2
assert all(rule['labels']['service'] == 'caddy-reverse-proxy/caddy' for rule in target_rules)
assert all(rule['labels']['environment'] == 'prod' for rule in target_rules)
assert all(rule['labels']['cluster'] == 'test-cluster' for rule in target_rules)
assert all(
    rule['notification_settings']['group_by'] == ['service', 'environment', 'cluster', 'alertname']
    for rule in target_rules
)
assert all(rule['labels']['instance'] in rule['annotations']['summary'] for rule in target_rules)
PY
}

@test "o11y: alerting-health meta rules page on sustained failure and stay paused while local or canaried" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
canary = 'o11y-fault-probe-' + 'b' * 12


def render(**values):
    return yaml.safe_load(template.render(o11y_expected_metrics_targets=[], **values))


def alerting_health(doc):
    groups = [group for group in doc['groups'] if group['name'] == 'alerting-health']
    assert len(groups) == 1, [group['name'] for group in doc['groups']]
    assert groups[0]['orgId'] == 1 and groups[0]['folder'] == 'agent-cloud' and groups[0]['interval'] == '60s'
    return groups[0]


def meta(doc):
    rules = alerting_health(doc)['rules']
    assert [rule['uid'] for rule in rules] == ['o11y_alert_evaluations_failing', 'o11y_grafana_db_check_failing']
    return rules[0]


def db(doc):
    return alerting_health(doc)['rules'][1]


# The meta rule sits after service-telemetry, so the uid list pinned on groups[0] is unchanged.
prod_doc = render(local_mode=False, o11y_alerts_enabled=True, o11y_cluster='test-cluster',
                  o11y_environment='prod')
assert [group['name'] for group in prod_doc['groups']][:2] == ['service-telemetry', 'alerting-health']
assert 'o11y_alert_evaluations_failing' not in [rule['uid'] for rule in prod_doc['groups'][0]['rules']]

rule = meta(prod_doc)
assert rule['title'] == 'Alert rule evaluations failing'
assert rule['condition'] == 'B' and rule['for'] == '15m'
assert rule['noDataState'] == 'OK' and rule['execErrState'] == 'Alerting'
assert rule['data'][0]['datasourceUid'] == 'prometheus'
assert rule['data'][0]['relativeTimeRange'] == {'from': 300, 'to': 0}
assert rule['data'][0]['model']['instant'] is True
assert rule['data'][0]['model']['expr'] == (
    'sum(increase(grafana_alerting_rule_evaluation_failures_total{job="grafana"}[5m]))')
assert rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [5]}
assert rule['labels'] == {
    'severity': 'warning', 'service': 'o11y/grafana', 'owner': 'platform-operations',
    'environment': 'prod', 'cluster': 'test-cluster',
}
assert rule['isPaused'] is False
assert rule['notification_settings'] == {
    'receiver': 'agent-cloud-ops', 'group_by': ['service', 'environment', 'cluster', 'alertname'],
    'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h',
}

# The database-check rule: a one-hour count of Grafana's own /api/health 5xx, routed like
# the sibling and gated the same way.
check = db(prod_doc)
assert check['uid'] == 'o11y_grafana_db_check_failing'
assert check['title'] == 'Grafana database check failing'
assert check['condition'] == 'B' and check['for'] == '15m'
assert check['noDataState'] == 'OK' and check['execErrState'] == 'KeepLast'
assert check['data'][0]['datasourceUid'] == 'prometheus'
assert check['data'][0]['relativeTimeRange'] == {'from': 3600, 'to': 0}
assert check['data'][0]['model']['instant'] is True
assert check['data'][0]['model']['expr'] == (
    'sum(increase(grafana_http_request_duration_seconds_count{job="grafana",handler="/api/health",status_code=~"5.."}[1h]))')
assert check['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [4]}
assert check['labels'] == rule['labels']
assert check['isPaused'] is False
assert check['notification_settings'] == rule['notification_settings']

# Paused and unrouted while local, with alerts off, or while a canary runs: the same
# gating as the paging rules, so the deploy readback holds in every rollout state.
for values in (dict(local_mode=True, o11y_alerts_enabled=True), dict(local_mode=False),
               dict(local_mode=False, o11y_alerts_enabled=True, o11y_alert_canary_service=canary)):
    paused = meta(render(**values))
    assert paused['isPaused'] is True and 'notification_settings' not in paused, values
    paused_check = db(render(**values))
    assert paused_check['isPaused'] is True and 'notification_settings' not in paused_check, values
PY
}

@test "o11y: endpoint health alerts preserve scrape failure and missing-series distinctions" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())

targets = [
    {'target_id': 'service:alpha', 'service_identity': 'alpha', 'environment': 'prod',
     'cluster': 'test-cluster', 'freshness_seconds': 600},
    {'target_id': 'service:beta', 'service_identity': 'beta', 'environment': 'prod',
     'cluster': 'test-cluster', 'freshness_seconds': 900},
]
base = {
    'local_mode': False,
    'o11y_environment': 'prod',
    'o11y_cluster': 'test-cluster',
    'o11y_alerts_enabled': True,
    '_o11y_availability': {'enabled': True, 'targets': targets},
}

def rules(**values):
    document = yaml.safe_load(template.render(**(base | values)))
    return document['groups'][0]['rules'], document

rendered, active_doc = rules()
by_uid = {rule['uid']: rule for rule in rendered}
failed = by_uid['o11y_endpoint_probe_failed']
missing = by_uid['o11y_endpoint_probe_missing']
identity = 'job="o11y-availability",instance="service:alpha",service="alpha",target_id="service:alpha",environment="prod",cluster="test-cluster"'
labels = 'on(job,instance,service,target_id,environment,cluster)'
assert failed['title'] == 'Endpoint health check failed'
assert failed['labels']['service'] == '{{ $$labels.service }}'
assert failed['labels']['target_id'] == '{{ $$labels.target_id }}'
assert failed['labels']['environment'] == '{{ $$labels.environment }}'
assert failed['labels']['cluster'] == '{{ $$labels.cluster }}'
assert all('{{ $labels.' in value.replace('$$', '$') for value in (
    failed['labels']['service'], failed['labels']['target_id'],
    failed['labels']['environment'], failed['labels']['cluster'],
))
assert failed['data'][0]['model']['expr'] == (
    f'(1 - probe_success{{{identity}}}) and {labels} (up{{{identity}}} == 1) or '
    '(1 - probe_success{job="o11y-availability",instance="service:beta",service="beta",'
    'target_id="service:beta",environment="prod",cluster="test-cluster"}) and '
    'on(job,instance,service,target_id,environment,cluster) '
    '(up{job="o11y-availability",instance="service:beta",service="beta",target_id="service:beta",'
    'environment="prod",cluster="test-cluster"} == 1)'
)
assert missing['data'][0]['model']['expr'] == (
    'absent_over_time(probe_success{' + identity + '}[600s]) unless ' + labels +
    ' (up{' + identity + '} == 0) or '
    'absent_over_time(probe_success{job="o11y-availability",instance="service:beta",service="beta",'
    'target_id="service:beta",environment="prod",cluster="test-cluster"}[900s]) unless '
    'on(job,instance,service,target_id,environment,cluster) '
    '(up{job="o11y-availability",instance="service:beta",service="beta",target_id="service:beta",'
    'environment="prod",cluster="test-cluster"} == 0)'
)
assert missing['data'][0]['relativeTimeRange'] == {'from': 900, 'to': 0}
assert all(rule['for'] == '2m' for rule in (failed, missing))
assert all(rule['notification_settings']['receiver'] == 'agent-cloud-ops' for rule in (failed, missing))
assert all(rule['labels']['severity'] == 'critical' for rule in (failed, missing))
assert by_uid['o11y_service_down']['title'] == 'Service telemetry scrape failed'

disabled, disabled_doc = rules(o11y_alerts_enabled=False)
unavailable, unavailable_doc = rules(_o11y_availability={'enabled': False, 'targets': targets})
canary, canary_doc = rules(o11y_alert_canary_service='o11y-fault-probe-' + 'a' * 12)
for document in (disabled_doc, unavailable_doc, canary_doc):
    assert [item['uid'] for item in document['deleteRules']].count('o11y_endpoint_probe_failed') == 1
    assert [item['uid'] for item in document['deleteRules']].count('o11y_endpoint_probe_missing') == 1
    assert not any(rule['uid'] in {'o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing'}
                   for group in document['groups'] for rule in group['rules'])
assert not any(rule['uid'] in {'o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing'}
               for rule in disabled)
assert not any(rule['uid'] in {'o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing'}
               for rule in unavailable)
PY
}

@test "o11y: agentgateway trace silence rule requires traffic, zero spans, and every activation guard" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())

def rule(**values):
    document = yaml.safe_load(template.render(**values))
    matches = [item for group in document['groups'] for item in group['rules']
               if item['uid'] == 'agentgateway_trace_silent']
    assert len(matches) == 1
    return matches[0]

expression = (
    'sum(increase(agentgateway_requests_total{job="agentgateway"}[30m])) >= 100 and on() '
    'sum(rate(tempo_distributor_spans_received_total{job="tempo"}[30m])) == 0'
)
base = {
    'local_mode': False,
    'o11y_environment': 'prod',
    'o11y_alerts_enabled': True,
    'o11y_tempo_gateway_exclusive_sender_reviewed': True,
    'groups': {'agentgateway_svc': ['gateway-prod']},
    'hostvars': {'gateway-prod': {'agw_otlp_traces': True}},
}
active = rule(**base)
assert active['data'][0]['model']['expr'] == expression
assert active['data'][0]['relativeTimeRange'] == {'from': 1800, 'to': 0}
assert active['noDataState'] == 'OK'
assert active['isPaused'] is False
assert active['notification_settings']['receiver'] == 'agent-cloud-ops'
assert active['notification_settings']['group_by'] == ['service', 'environment', 'cluster', 'alertname']

for denied in (
    {'o11y_alerts_enabled': False},
    {'local_mode': True},
    {'o11y_environment': 'dev'},
    {'o11y_alert_canary_service': 'o11y-fault-probe-aaaaaaaaaaaa'},
    {'groups': {'agentgateway_svc': []}, 'hostvars': {}},
    {'groups': {'agentgateway_svc': ['gateway-prod', 'gateway-staging']},
     'hostvars': {'gateway-prod': {'agw_otlp_traces': True},
                  'gateway-staging': {'agw_otlp_traces': True}}},
    {'hostvars': {'gateway-prod': {'agw_otlp_traces': False}}},
    {'hostvars': {'gateway-prod': {}}},
    {'o11y_tempo_gateway_exclusive_sender_reviewed': False},
    {'o11y_tempo_gateway_exclusive_sender_reviewed': None},
):
    rendered = rule(**(base | denied))
    assert rendered['isPaused'] is True, denied
    assert 'notification_settings' not in rendered, denied

defaults = rule()
assert defaults['isPaused'] is True
assert 'notification_settings' not in defaults
PY
}

@test "o11y: Alloy refusal and Tempo exporter alerts require reviewed production enablement" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())

def rules(**values):
    values.setdefault('o11y_expected_metrics_targets', [])
    return {rule['uid']: rule for rule in yaml.safe_load(template.render(**values))['groups'][0]['rules']}

refused_expr = (
    '(sum(increase(otelcol_receiver_refused_log_records_total{job="alloy"}[5m])) or vector(0)) + '
    '(sum(increase(otelcol_receiver_refused_spans_total{job="alloy"}[5m])) or vector(0))'
)
queue_expr = 'sum(increase(otelcol_exporter_enqueue_failed_spans_total{job="alloy"}[5m])) or vector(0)'
send_failed_expr = 'sum(rate(otelcol_exporter_send_failed_spans_total{job="alloy"}[5m])) or vector(0)'
expected = {
    'o11y_alloy_receiver_refused': refused_expr,
    'o11y_tempo_exporter_enqueue_failed': queue_expr,
    'o11y_tempo_exporter_send_failed': send_failed_expr,
}
for enabled in (False, True):
    values = dict(local_mode=False, o11y_alerts_enabled=enabled,
                  o11y_receiver_loss_alerts_reviewed=enabled, o11y_environment='prod')
    current = rules(**values)
    for uid, expression in expected.items():
        rule = current[uid]
        assert rule['data'][0]['model']['expr'] == expression
        assert rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
        assert rule['for'] == ('10m' if uid == 'o11y_tempo_exporter_send_failed' else '2m')
        assert rule['labels']['service'] == 'o11y/alloy'
        assert rule['labels']['owner'] == 'platform-operations'
        assert rule['isPaused'] is (not enabled)
        assert ('notification_settings' in rule) is enabled
        if uid == 'o11y_tempo_exporter_send_failed':
            assert rule['annotations']['summary'] == (
                'Alloy observed sustained final Tempo exporter-operation errors after retry handling; backend receipt or loss is unverified.'
            )
        if enabled:
            assert rule['notification_settings'] == {
                'receiver': 'agent-cloud-ops',
                'group_by': ['service', 'environment', 'cluster', 'alertname'],
                'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h'}

for values in (
    dict(local_mode=False, o11y_alerts_enabled=True, o11y_environment='prod'),
    dict(local_mode=False, o11y_alerts_enabled=False, o11y_receiver_loss_alerts_reviewed=True,
         o11y_environment='prod'),
    dict(local_mode=True, o11y_alerts_enabled=True, o11y_receiver_loss_alerts_reviewed=True),
    dict(local_mode=False, o11y_alerts_enabled=True, o11y_receiver_loss_alerts_reviewed=True,
         o11y_environment='staging'),
    dict(local_mode=False, o11y_alerts_enabled=True, o11y_receiver_loss_alerts_reviewed=True,
         o11y_environment='prod', o11y_alert_canary_service='o11y-fault-probe-' + 'd' * 12),
):
    for uid in expected:
        rule = rules(**values)[uid]
        assert rule['isPaused'] is True, values
        assert 'notification_settings' not in rule, values
PY
}

@test "o11y: backend discard alerts are guarded and dashboard preserves existing panels" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" "$DEPLOY_DIR/config/grafana/dashboards/o11y-self-monitoring.json" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())

def rules(**values):
    values.setdefault('o11y_expected_metrics_targets', [])
    return {rule['uid']: rule for rule in yaml.safe_load(template.render(**values))['groups'][0]['rules']}

expected = {
    'o11y_loki_discarded_samples': 'sum(increase(loki_discarded_samples_total{job="loki"}[5m])) or vector(0)',
    'o11y_tempo_discarded_spans': 'sum(increase(tempo_discarded_spans_total{job="tempo"}[5m])) or vector(0)',
}
disabled_cases = (
    {},
    {'local_mode': False, 'o11y_alerts_enabled': True, 'o11y_environment': 'prod'},
    {'local_mode': False, 'o11y_alerts_enabled': False, 'o11y_backend_drop_alerts_reviewed': True,
     'o11y_environment': 'prod'},
    {'local_mode': True, 'o11y_alerts_enabled': True, 'o11y_backend_drop_alerts_reviewed': True},
    {'local_mode': False, 'o11y_alerts_enabled': True, 'o11y_backend_drop_alerts_reviewed': True,
     'o11y_environment': 'staging'},
    {'local_mode': False, 'o11y_alerts_enabled': True, 'o11y_backend_drop_alerts_reviewed': True,
     'o11y_environment': 'prod', 'o11y_alert_canary_service': 'o11y-fault-probe-' + 'e' * 12},
)
for values in disabled_cases:
    for uid in expected:
        rule = rules(**values)[uid]
        assert rule['isPaused'] is True, (uid, values)
        assert 'notification_settings' not in rule, (uid, values)

active = rules(local_mode=False, o11y_alerts_enabled=True, o11y_backend_drop_alerts_reviewed=True,
               o11y_environment='prod')
for uid, expression in expected.items():
    rule = active[uid]
    assert rule['data'][0]['model']['expr'] == expression
    assert rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
    assert rule['for'] == '2m'
    assert rule['isPaused'] is False
    assert rule['labels']['severity'] == 'warning'
    assert rule['labels']['service'] in {'o11y/loki', 'o11y/tempo'}
    assert rule['labels']['owner'] == 'platform-operations'
    assert rule['notification_settings'] == {
        'receiver': 'agent-cloud-ops',
        'group_by': ['service', 'environment', 'cluster', 'alertname'],
        'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h'}

dashboard = json.load(open(sys.argv[2], encoding='utf-8'))
panel_list = dashboard['panels']
panel_ids = [panel['id'] for panel in panel_list]
assert len(panel_ids) == len(set(panel_ids))
assert sorted(panel_ids) == list(range(1, 19))
panels = {panel['id']: panel for panel in panel_list}
assert panels[16]['gridPos'] == {'h': 8, 'w': 12, 'x': 12, 'y': 53}
assert panels[17]['gridPos'] == {'h': 8, 'w': 12, 'x': 0, 'y': 61}
assert panels[18]['gridPos'] == {'h': 8, 'w': 12, 'x': 12, 'y': 61}
assert panels[17]['type'] == panels[18]['type'] == 'timeseries'
assert panels[17]['targets'][0]['expr'] == (
    'sum by (reason) (rate(loki_discarded_samples_total{job="loki"}[5m]))')
assert panels[18]['targets'][0]['expr'] == (
    'sum by (reason) (rate(tempo_discarded_spans_total{job="tempo"}[5m]))')
PY
}

@test "o11y: backup readiness survey is reviewed, credential-safe, read-only, and sanitized" {
  python3 - "$REPO_ROOT/platform/playbooks/survey-o11y-backup-readiness.yml" "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import sys

import yaml

playbook = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
survey = next(play for play in playbook if play.get('name') == 'Survey Proxmox backup readiness')
tasks = survey['tasks']
api_reads = [task for task in tasks if 'ansible.builtin.uri' in task]
assert len(api_reads) == 3
assert all(task['ansible.builtin.uri']['method'] == 'GET' for task in api_reads)
assert all(task.get('no_log') is True for task in api_reads)
assert all(task.get('check_mode') is False for task in api_reads)
uri_defaults = survey['module_defaults']['ansible.builtin.uri']
assert uri_defaults['follow_redirects'] == 'none'
assert 'headers' not in uri_defaults
credential_tasks = [
    task for task in tasks
    if task['name'] in ('Read Proxmox API credentials from OpenBao', 'Derive Proxmox API connection values')
]
assert len(credential_tasks) == 2
assert all(task.get('no_log') is True for task in credential_tasks)
derive_index = tasks.index(credential_tasks[1])
assert all(tasks.index(task) > derive_index for task in api_reads)
expected_headers = {'Authorization': 'PVEAPIToken={{ _pve_token_id }}={{ _pve_secret }}'}
assert all(task['ansible.builtin.uri']['headers'] == expected_headers for task in api_reads)
summarize = next(task for task in tasks if task['name'] == 'Summarize backup listing without exposing storage or artifact details')
assert summarize.get('no_log') is True
summary_template = summarize['ansible.builtin.set_fact']['_backup_summary']
from jinja2 import Environment, StrictUndefined
jinja = Environment(undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
def summarize_results(results, storages=None):
    rendered = jinja.from_string(summary_template).render(
        _backup_content_reads={'results': results},
        _backup_storages=[] if storages is None else storages,
    )
    return yaml.safe_load(rendered)
assert summarize_results([{'status': 403}])['listing_complete'] is False
assert summarize_results([{'status': 200, 'json': {'data': {'unexpected': 'mapping'}}}])['listing_complete'] is False
sanitized = summarize_results(
    [{'status': 200, 'json': {'data': [{'volid': 'hidden-candidate'}]}}],
    [
        {'storage': 'hidden-pbs', 'type': 'pbs', 'path': '/private/pbs'},
        {'storage': 'hidden-dir', 'type': 'dir', 'path': '/private/dir'},
        {'storage': 'hidden-nfs', 'type': 'nfs', 'server': 'private.example'},
    ],
)
assert sanitized == {
    'listing_complete': True,
    'backend_types_complete': True,
    'pbs_storage_count': 1,
    'non_pbs_storage_count': 2,
    'candidate_artifact_count': 1,
}
assert not any(value in str(sanitized) for value in ('hidden-', '/private', 'private.example'))
assert summarize_results([], [{'storage': 'hidden-untyped'}])['backend_types_complete'] is False
assert summarize_results([], [{'storage': 'hidden-empty-type', 'type': ''}])['backend_types_complete'] is False
assert summarize_results([], [{'storage': 'hidden-blank-type', 'type': '   '}])['backend_types_complete'] is False
assert any(task.get('ansible.builtin.include_tasks') == 'tasks/assert-bao-transport.yml' for task in tasks)
assert any(task.get('ansible.builtin.assert', {}).get('that') == "_pve_host is match('^https://')" for task in tasks)
summary = next(task for task in tasks if task['name'] == 'Report sanitized backup and restore prerequisites')
fields = summary['ansible.builtin.debug']['msg']
assert set(fields) == {
    'survey', 'target_vm_verified', 'backup_capable_storage_count',
    'backup_capable_pbs_storage_count', 'backup_capable_non_pbs_storage_count',
    'candidate_backup_artifact_count', 'artifact_immutability_verified',
    'isolated_restore_target_verified', 'restore_test_verified', 'next_gate',
}
assert fields['artifact_immutability_verified'] is False
assert fields['isolated_restore_target_verified'] is False
assert fields['restore_test_verified'] is False
readiness_guard = next(task for task in tasks if task.get('name') == 'Require complete read-only backup listing')
assert readiness_guard['ansible.builtin.assert']['that'] == [
    '_backup_summary.listing_complete | bool',
    '_backup_summary.backend_types_complete | bool',
]
assert tasks.index(readiness_guard) < tasks.index(summary)
templates = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))['templates']
item, = (item for item in templates if item['name'] == 'Survey o11y Backup Readiness (Dev)')
assert item['playbook'] == 'platform/playbooks/survey-o11y-backup-readiness.yml'
assert item['repository'] == 'agent-cloud dev'
sha, = (field for field in item['survey_vars'] if field['name'] == 'expected_repository_sha')
assert sha['required'] is True
assert len(item['survey_vars']) == 1
PY
}

@test "o11y: snapshot workflow attaches Proxmox credentials after connection freeze" {
  python3 - "$REPO_ROOT/platform/playbooks/snapshot-vm.yml" <<'PY'
import sys

import yaml

playbook = next(
    play for play in yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
    if play.get('name') == 'Proxmox pre-upgrade snapshot (create, wait, validate)'
)
defaults = playbook['module_defaults']['ansible.builtin.uri']
assert defaults['validate_certs'] is False
assert defaults['follow_redirects'] == 'none'
assert 'headers' not in defaults
tasks = playbook['tasks']
freeze_index = next(
    index for index, task in enumerate(tasks)
    if task['name'] == 'Resolve + freeze the Proxmox connection'
)
requests = [task for task in tasks if 'ansible.builtin.uri' in task]
assert len(requests) == 4
expected = {'Authorization': 'PVEAPIToken={{ _pve_tid }}={{ _pve_sec }}'}
assert all(task['ansible.builtin.uri']['headers'] == expected for task in requests)
assert all(tasks.index(task) > freeze_index for task in requests)
assert all(task.get('no_log') is True for task in requests)
PY
}

@test "o11y: real alert-enabled deploy verifies live rule and contact state" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import base64
import json
import re
import sys

import yaml
from jinja2 import Environment, StrictUndefined

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
alert_template = open(sys.argv[2], encoding='utf-8').read()
verify = next(play for play in plays if play.get('name') == 'Phase 3: Verify o11y')
block = next(task for task in verify['tasks'] if task['name'] == 'Verify Grafana alert provisioning after every real deploy')
assert block['when'] == 'not ansible_check_mode'
assert not block.get('no_log', False)
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
should_verify = [env.compile_expression(block['when'])]
assert should_verify[0](ansible_check_mode=False)
assert not should_verify[0](ansible_check_mode=True)
tasks = block['block']
by_name = {task['name']: task for task in tasks}
scope = by_name['Scope live rules to the provisioned folders and groups']
set_check = by_name['Require the live rule set to equal the provisioned rules']
field_check = by_name["Require each live rule's pause, error states, labels, annotations and duration to equal the provisioned rule's"]
settings_check = by_name["Require each live rule's notification settings to equal the provisioned rule's"]
query_check = by_name['Require live endpoint-health and scheduled-job PromQL to equal the provisioned expressions']
live_rules = by_name['Read live o11y alert rules']
slurp = by_name['Read the provisioned alert rules file']
folders = by_name['Read live Grafana folders']
assert tasks.index(slurp) < tasks.index(scope) and tasks.index(folders) < tasks.index(scope)
assert tasks.index(scope) < tasks.index(set_check) < tasks.index(query_check) < tasks.index(field_check) < tasks.index(settings_check)
assert slurp['register'] == '_provisioned_rules_file' and not block.get('no_log', False)
assert live_rules['no_log'] is True and folders['no_log'] is True
assert 'no_log' not in field_check and 'no_log' not in settings_check
assert {'execErrState', 'noDataState', 'isPaused', 'for'} <= set(
    re.findall(r"attribute='(\w+)'", json.dumps(field_check['ansible.builtin.assert']['that']))), 'readback must compare error and no-data states'
assert slurp['ansible.builtin.slurp']['src'].endswith('/config/grafana/provisioning/alerting/observability.yml')
assert '/api/folders' in folders['ansible.builtin.command']['argv'][-1]
assert 'match' not in json.dumps(scope), 'scope comes from the provisioned file, never a uid pattern'
env.filters['from_json'] = json.loads
env.filters['b64decode'] = lambda value: base64.b64decode(value).decode()
env.filters['from_yaml'] = yaml.safe_load
env.filters['flatten'] = lambda value: [item for sub in value for item in sub]
env.tests['in'] = lambda value, seq: value in seq
compile_value = lambda value: env.compile_expression(value.strip().removeprefix('{{').removesuffix('}}').strip())
set_checks = [env.compile_expression(expr) for expr in set_check['ansible.builtin.assert']['that']]
direct_exprs = [env.compile_expression(expr) for expr in field_check['ansible.builtin.assert']['that']]
field_exprs = [env.compile_expression(expr) for expr in settings_check['ansible.builtin.assert']['that']]
query_exprs = [env.compile_expression(expr) for expr in query_check['ansible.builtin.assert']['that']]
fields = settings_check['loop']
assert {'receiver', 'group_by', 'group_wait', 'group_interval', 'repeat_interval', 'mute_time_intervals'} == set(fields)

def live_of(doc, folder_uid='f1'):
    return [
        dict(
            rule,
            labels={key: value.replace('$$', '$') if isinstance(value, str) else value
                    for key, value in rule.get('labels', {}).items()},
            folderUID=folder_uid,
            ruleGroup=group['name'],
        )
        for group in doc['groups'] for rule in group['rules']
    ]

def verify_rules(rules, provisioned, live_folders=({'uid': 'f1', 'title': 'agent-cloud'},)):
    names = {'_active_rules': {'stdout': json.dumps(rules)},
             '_live_folders': {'stdout': json.dumps(list(live_folders))},
             '_provisioned_rules_file': {'content': base64.b64encode(yaml.safe_dump(provisioned).encode()).decode()}}
    names['_o11y_provisioned'] = compile_value(scope['vars']['_o11y_provisioned'])(**names)
    names['_o11y_folder_uids'] = compile_value(scope['vars']['_o11y_folder_uids'])(**names)
    for key, expr in scope['ansible.builtin.set_fact'].items():
        names[key] = compile_value(expr)(**names)
    if not all(bool(check(**names)) for check in set_checks):
        return False
    for key, expr in query_check['vars'].items():
        names[key] = expr if isinstance(expr, list) else compile_value(expr)(**names)
    if not all(bool(check(**names)) for check in query_exprs):
        return False
    if not all(bool(check(**names)) for check in direct_exprs):
        return False
    for key, expr in settings_check['vars'].items():
        names[key] = compile_value(expr)(**names)
    return all(bool(check(item=item, **names)) for item in fields for check in field_exprs)

# Exercise the actual rendered rule sets, including the inference groups (uids
# inference_*): the live set in the file's folder+group scope must mirror the file --
# every uid, each paused and routed field by field as rendered -- and no withdrawn uid
# may survive anywhere.
render_alerts = env.from_string(alert_template)
local_doc = yaml.safe_load(render_alerts.render(local_mode=True, o11y_alerts_enabled=True))
prod_doc = yaml.safe_load(render_alerts.render(local_mode=False, o11y_alerts_enabled=True))
inf_doc = yaml.safe_load(render_alerts.render(local_mode=False, o11y_alerts_enabled=True,
                                              dgx_spark_scrape_enabled=True, o11y_inference_probe_enabled=True))
local_live, prod_live, inf_live = live_of(local_doc), live_of(prod_doc), live_of(inf_doc)
inference = [rule for rule in inf_live if rule['uid'].startswith('inference_')]
assert len(inference) == 11, [rule['uid'] for rule in inference]
assert next(rule for rule in local_live if rule['uid'] == 'o11y_receiver_root_disk_low')['isPaused'] is True
assert verify_rules(local_live, local_doc)
assert verify_rules(prod_live, prod_doc)
assert verify_rules(inf_live, inf_doc)
availability_doc = yaml.safe_load(render_alerts.render(
    local_mode=False, o11y_alerts_enabled=True,
    _o11y_availability={'enabled': True, 'targets': [
        {'target_id': 'service:alpha', 'service_identity': 'alpha', 'environment': 'prod',
         'cluster': 'test-cluster', 'freshness_seconds': 600},
    ]},
    o11y_scheduled_jobs=[{'job': 'agent-cloud-conformance', 'max_silence_hours': 2}],
))
availability_live = live_of(availability_doc)
assert verify_rules(availability_live, availability_doc)
for uid in ('o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing', 'o11y_scheduled_job_silent'):
    drifted = [dict(rule) for rule in availability_live]
    rule = next(item for item in drifted if item['uid'] == uid)
    rule['data'] = [dict(item) for item in rule['data']]
    rule['data'][0]['model'] = dict(rule['data'][0]['model'], expr='vector(0)')
    assert not verify_rules(drifted, availability_doc), uid
assert any(rule.get('labels', {}).get('service') == '{{ $$labels.job }}'
           for group in prod_doc['groups'] for rule in group['rules'])
assert any(rule.get('labels', {}).get('service') == '{{ $labels.job }}'
           for rule in prod_live)
# Out of scope: another folder, or an unprovisioned group in this folder.
assert verify_rules(inf_live + [dict(inf_live[0], uid='unrelated', folderUID='f2')], inf_doc,
                    ({'uid': 'f1', 'title': 'agent-cloud'}, {'uid': 'f2', 'title': 'other'}))
assert verify_rules(inf_live + [dict(inf_live[0], uid='unrelated', ruleGroup='someone-else')], inf_doc)
for rule in inference:  # each inference rule missing live fails the readback
    assert not verify_rules([r for r in inf_live if r is not rule], inf_doc), rule['uid']
routed = next(rule for rule in inference if rule.get('notification_settings'))
swap = lambda change: [change(r) if r is routed else r for r in inf_live]
ns = lambda **kw: (lambda r: dict(r, notification_settings=r['notification_settings'] | kw))
assert not verify_rules(swap(lambda r: dict(r, isPaused=True)), inf_doc)
assert not verify_rules(swap(lambda r: {k: v for k, v in r.items() if k != 'notification_settings'}), inf_doc)
assert not verify_rules(swap(ns(group_by=['instance'])), inf_doc)
assert not verify_rules(swap(ns(receiver='other')), inf_doc)
assert not verify_rules(swap(ns(mute_time_intervals=['maintenance'])), inf_doc)
assert not verify_rules(swap(lambda r: dict(r, labels=r['labels'] | {'owner': 'unexpected'})), inf_doc)
assert not verify_rules(swap(lambda r: dict(r, annotations=r['annotations'] | {'dashboard_url': '/unexpected'})), inf_doc)
assert not verify_rules(swap(lambda r: dict(r, **{'for': '45s'})), inf_doc)
# The readback compares the error and no-data states too: a rendered KeepLast rule
# read back as Alerting (or the reverse) is drift, as is a rendered OK no-data state.
assert routed['execErrState'] == 'KeepLast' and routed['noDataState'] == 'OK', routed['uid']
assert not verify_rules(swap(lambda r: dict(r, execErrState='Alerting')), inf_doc)
assert not verify_rules(swap(lambda r: dict(r, noDataState='Alerting')), inf_doc)
# Routing values come from the file, not a parallel list: rendered 45s vs live 30s fails,
# and a file that says 45s passes when live says 45s.
wait45 = {**inf_doc, 'groups': [dict(g, rules=[dict(r, notification_settings=r['notification_settings'] | {'group_wait': '45s'})
          if r.get('notification_settings') else r for r in g['rules']]) for g in inf_doc['groups']]}
assert not verify_rules(inf_live, wait45)
assert verify_rules(live_of(wait45), wait45)
assert not verify_rules(prod_live[:-1], prod_doc)  # a rendered rule is missing
assert not verify_rules(prod_live + [dict(prod_live[0], uid='o11y_stray')], prod_doc)
assert not verify_rules(prod_live + [dict(prod_live[0], uid='zz_stray')], prod_doc)  # any name, in scope
assert not verify_rules(prod_live, prod_doc, ({'uid': 'f9', 'title': 'agent-cloud'},))  # folder uid mismatch
withdrawn = prod_doc['deleteRules'][0]['uid']
assert not verify_rules(prod_live + [{'uid': withdrawn, 'isPaused': True, 'folderUID': 'x', 'ruleGroup': 'x'}], prod_doc)
assert not verify_rules([{k: v for k, v in r.items() if k != 'isPaused'} for r in prod_live], prod_doc)
pause_down = lambda rules: [dict(r, isPaused=True) if r['uid'] == 'o11y_service_down' else r for r in rules]
paused_doc = {**local_doc, 'groups': [dict(g, rules=pause_down(g['rules'])) for g in local_doc['groups']]}
assert not verify_rules(pause_down(local_live), local_doc)
assert verify_rules(live_of(paused_doc), paused_doc)  # verification follows the rendered pause state
assert not verify_rules([], {'groups': []})
contact = next(task for task in tasks if task['name'] == 'Read live Grafana contact points without displaying webhook settings')
count = next(task for task in tasks if task['name'] == 'Count only the intended contact point without its settings')
assert contact['no_log'] is True and count['no_log'] is True
count_contacts = compile_value(count['ansible.builtin.set_fact']['_o11y_contact_count'])
contact_check = env.compile_expression(by_name['Require the o11y Discord contact point to match the alert gate']['ansible.builtin.assert']['that'])
for contacts, expected in [
    ([{'uid': 'o11y_ops_discord'}], True),
    ([{'uid': 'other'}], False),
    ([{'uid': 'o11y_ops_discord'}, {'uid': 'o11y_ops_discord'}], False),
]:
    selected = count_contacts(_active_contacts={'stdout': json.dumps(contacts)})
    assert bool(contact_check(_o11y_contact_count=selected, o11y_alerts_enabled=True)) is expected
PY
}

@test "o11y: real deploy verifies every provisioned dashboard is live" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$DEPLOY_DIR/config/grafana/dashboards" <<'PY'
import base64
import glob
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
verify = next(play for play in plays if play.get('name') == 'Phase 3: Verify o11y')
block = next(task for task in verify['tasks'] if task['name'] == 'Verify every provisioned dashboard is live')
assert block['when'] == 'not ansible_check_mode'
tasks = block['block']
find = tasks[0]['ansible.builtin.find']
assert find['paths'].endswith('/config/grafana/dashboards') and find['patterns'] == '*.json'
check = tasks[-1]
env = Environment(undefined=StrictUndefined)
env.filters['from_json'] = json.loads
env.filters['b64decode'] = lambda value: base64.b64decode(value).decode()
env.filters['difference'] = lambda a, b: [x for x in a if x not in b]
env.filters['unique'] = lambda a: list(dict.fromkeys(a))
expected = env.compile_expression(check['vars']['_dashboard_expected_uids'].strip().removeprefix('{{').removesuffix('}}').strip())
checks = [env.compile_expression(expr) for expr in check['ansible.builtin.assert']['that']]
files = sorted(glob.glob(sys.argv[2] + '/*.json'))
uids = [json.load(open(f))['uid'] for f in files]
assert {'inference-fleet-health', 'inference-latency-capacity', 'inference-placement-comparison'} <= set(uids)
assert {'service-conformance', 'service-overview'} <= set(uids)
docs = {'results': [{'content': base64.b64encode(open(f, 'rb').read()).decode()} for f in files]}
def ok(live):
    names = {'_dashboard_docs': docs, '_dashboard_files': {'files': [{'path': f} for f in files]},
             '_live_dashboards': {'stdout': json.dumps([{'uid': u} for u in live])}}
    names['_dashboard_expected_uids'] = expected(**names)
    return all(bool(c(**names)) for c in checks)
assert ok(uids)
assert ok(uids + ['other'])
for uid in uids:
    assert not ok([u for u in uids if u != uid]), uid
# Two files sharing one uid pass a subset check against a single live dashboard.
docs['results'].append(dict(docs['results'][0]))
files.append(files[0] + '.copy')
assert not ok(uids)
PY
}

@test "o11y: starter dashboard is valid JSON with the expected uid" {
  local f="$DEPLOY_DIR/config/grafana/dashboards/agent-cloud-overview.json"
  [ -f "$f" ]
  python3 -c "import json,sys; d=json.load(open(sys.argv[1])); assert d['uid']=='agent-cloud-overview'" "$f"
}

@test "o11y: self-monitoring scrapes feed the provisioned dashboard" {
  python3 - "$DEPLOY_DIR" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$REPO_ROOT/platform/playbooks/survey-o11y-scrape-baseline.yml" <<'PY'
import json
import pathlib
import re
import sys
import yaml
from jinja2 import Environment, StrictUndefined

deploy = pathlib.Path(sys.argv[1])
import importlib.util
budget_spec = importlib.util.spec_from_file_location(
    'o11y_scrape_budget', pathlib.Path(sys.argv[2]).parent / 'filter_plugins/o11y_scrape_budget.py')
budget = importlib.util.module_from_spec(budget_spec)
budget_spec.loader.exec_module(budget)
env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
env.filters['mandatory'] = lambda value: value
env.filters['o11y_effective_scrape_limits'] = budget.o11y_effective_scrape_limits
plays = yaml.safe_load(pathlib.Path(sys.argv[2]).read_text())
phase_one = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
assert 'vars/o11y-metric-labels.yml' in phase_one['vars_files']
policy = yaml.safe_load(open(sys.argv[2].rsplit('/', 1)[0] + '/vars/o11y-metric-labels.yml', encoding='utf-8'))['_o11y_forbidden_metric_label_names_regex']
survey_plays = yaml.safe_load(pathlib.Path(sys.argv[3]).read_text())
survey_receiver = next(play for play in survey_plays if play.get('name') == 'Read and reduce the production scrape baseline')
assert 'vars/o11y-metric-labels.yml' in survey_receiver['vars_files']
candidate_context = {
    'local_mode': False,
    '_o11y_availability': {'enabled': True, 'targets': []},
    '_o11y_forbidden_metric_label_names_regex': policy,
    'o11y_cluster': 'prod-west',
    'o11y_environment': 'prod',
}
candidate = env.from_string((deploy / 'templates/config.alloy.j2').read_text()).render(**candidate_context)
assert f'regex  = {json.dumps(policy)}' in candidate
prometheus_template = (deploy / 'templates/prometheus.yml.j2').read_text()
rendered_prometheus = env.from_string(prometheus_template).render(
    o11y_cluster='test-cluster', o11y_environment='prod', local_mode=False,
    o11y_scrape_limits={'body_size_limit_bytes': 16777216, 'sample_limit': 10000, 'label_limit': 64,
                        'label_name_length_limit': 128, 'label_value_length_limit': 2048},
    o11y_scrape_limits_reviewed=True,
    _o11y_forbidden_metric_label_names_regex=policy,
)
prometheus_config = yaml.safe_load(rendered_prometheus)
assert prometheus_config['global']['external_labels']['cluster'] == 'test-cluster'
scrapes = prometheus_config['scrape_configs']
jobs = {job['job_name']: job['static_configs'][0]['targets'] for job in scrapes}
assert {key: jobs[key] for key in ('prometheus', 'grafana', 'loki', 'alloy', 'tempo', 'pyroscope', 'receiver-host')} == {
    'prometheus': ['localhost:9090'],
    'grafana': ['grafana:3000'],
    'loki': ['loki:3100'],
    'alloy': ['alloy:12345'],
    'tempo': ['tempo:3200'],
    'pyroscope': ['pyroscope:4040'],
    'receiver-host': ['node-exporter:9100'],
}
for job in scrapes:
    labels = job['static_configs'][0]['labels']
    assert labels['cluster'] == 'test-cluster'
    assert labels['environment'] == 'prod'
    assert job['metric_relabel_configs'][0]['regex'] == policy
compose = yaml.safe_load((deploy / 'compose.yml').read_text())
local_overlay = yaml.safe_load((deploy / 'compose.local.yml').read_text())
assert compose['services']['grafana']['environment']['GF_METRICS_ENABLED'] == 'true'
assert compose['services']['grafana']['environment']['GF_DATABASE_WAL'] == 'true'
assert int(compose['services']['grafana']['environment']['GF_DATABASE_QUERY_RETRIES']) >= 2
pyroscope = compose['services']['pyroscope']
assert pyroscope['image'].endswith('grafana/pyroscope:2.2.0}')
assert './config/pyroscope-config.yml:/etc/pyroscope/config.yml:ro' in pyroscope['volumes']
assert 'pyroscope-data:/data' in pyroscope['volumes']
assert not pyroscope.get('ports')
assert {'prometheus-data', 'loki-data', 'grafana-data', 'tempo-data', 'pyroscope-data'} <= set(compose['volumes'])
pyroscope_config = yaml.safe_load((deploy / 'config/pyroscope-config.yml').read_text())
assert pyroscope_config['architecture_storage'] == 'v2'
assert pyroscope_config['storage']['backend'] == 'filesystem'
assert pyroscope_config['storage']['filesystem']['dir'] == '/data/storage'
assert pyroscope_config['limits']['retention_period'] == '168h'
assert pyroscope_config['metastore']['index']['cleanup_interval'] == '15m'
assert pyroscope_config['self_profiling']['disable_push'] is True
datasources = yaml.safe_load((deploy / 'config/grafana/provisioning/datasources/datasources.yml').read_text())['datasources']
assert any(source['uid'] == 'pyroscope' and source['url'] == 'http://pyroscope:4040' for source in datasources)
dashboard = json.loads((deploy / 'config/grafana/dashboards/o11y-self-monitoring.json').read_text())
assert dashboard['uid'] == 'o11y-self-monitoring'
assert len(dashboard['panels']) >= 16
component = next(panel for panel in dashboard['panels'] if panel['title'] == 'O11y components up (expected 7)')
assert 'tempo' in component['targets'][0]['expr']
assert 'receiver-host' in component['targets'][0]['expr']
assert 'max": 7' in json.dumps(component['fieldConfig'])
assert all(panel['datasource']['uid'] == 'prometheus' for panel in dashboard['panels'])
panels = {panel['id']: panel for panel in dashboard['panels']}
assert all(panels[panel_id]['options']['colorMode'] == 'none' for panel_id in (2, 3))
expressions = '\n'.join(target['expr'] for panel in dashboard['panels'] for target in panel['targets'])
for metric in ('up{', 'prometheus_tsdb_head_series', 'scrape_samples_scraped',
               'loki_distributor_bytes_received_total', 'loki_distributor_lines_received_total',
               'alloy_component_controller_running_components',
               'tempo_distributor_spans_received_total', 'tempo_distributor_bytes_received_total',
               'process_start_time_seconds', 'pyroscope_write_sent_profiles_total'):
    assert metric in expressions, metric
for metric in ('node_cpu_seconds_total', 'node_memory_MemAvailable_bytes',
               'node_memory_MemTotal_bytes', 'node_filesystem_avail_bytes', 'node_load1'):
    assert metric in expressions, metric
assert expressions.count('or vector(0)') == 4
plays = yaml.safe_load(pathlib.Path(sys.argv[2]).read_text())
verify = next(play for play in plays if play.get('name') == 'Phase 3: Verify o11y')
names = {task['name'] for task in verify['tasks']}
assert 'Verify Grafana can query its provisioned data sources' in names
assert 'Require the committed self-monitoring dashboard to be active' in names
for task_name in ('Read the provisioned Pyroscope datasource', 'Verify Grafana can proxy the private Pyroscope datasource'):
    task = next(task for task in verify['tasks'] if task['name'] == task_name)
    assert task['no_log'] is True
readback = next(task for task in verify['tasks'] if task['name'] == 'Require the committed self-monitoring dashboard to be active')
assert any('O11y components up (expected 7)' in condition for condition in readback['ansible.builtin.assert']['that'])
assert any('Profile samples written / sec' in condition for condition in readback['ansible.builtin.assert']['that'])
assert 'Pyroscope ready (/ready) through the private compose network' in names
assert 'Read the receiver-host exporter runtime boundary' in names
assert 'Require the receiver-host exporter to remain private and read-only' in names
assert 'Verify receiver-host metrics and host-versus-guest root filesystem' in names
runtime_check = next(task for task in verify['tasks'] if task['name'] == 'Require the receiver-host exporter to remain private and read-only')
runtime_conditions = runtime_check['ansible.builtin.assert']['that']
assert "(_receiver_host_runtime.stdout | from_json).pid_mode in [none, '', 'private']" in runtime_conditions
assert any('networks.keys()' in condition and 'o11y' in condition for condition in runtime_conditions)
assert any("'/'" in condition and "'/host'" in condition and 'RW' in condition for condition in runtime_conditions)
metrics_check = next(task for task in verify['tasks'] if task['name'] == 'Verify receiver-host metrics and host-versus-guest root filesystem')
assert metrics_check['delegate_to'] == 'localhost'
assert metrics_check['failed_when'] == '_receiver_host_metrics_check.rc != 0'
assert 'to_json' in metrics_check['ansible.builtin.command']['stdin']
local_runtime_guard = ['not ansible_check_mode', 'not (local_mode | default(false) | bool)']
for task_name in (
    'Read the receiver-host exporter runtime boundary',
    'Require the receiver-host exporter to remain private and read-only',
    'Read receiver-host metrics from the private Prometheus API',
    'Read guest-visible root filesystem size and free bytes',
    'Verify receiver-host metrics and host-versus-guest root filesystem',
):
    task = next(task for task in verify['tasks'] if task['name'] == task_name)
    assert task['when'] == local_runtime_guard
node_exporter = compose['services']['node-exporter']
assert 'pid' not in node_exporter
assert not node_exporter.get('ports')
assert node_exporter['networks'] == ['o11y']
assert '/:/host:ro,rslave' in node_exporter['volumes']
assert 'label=disable' in local_overlay['services']['node-exporter']['security_opt']
assert {arg for arg in node_exporter['command'] if arg.startswith('--collector.')} == {
    '--collector.disable-defaults', '--collector.cpu', '--collector.meminfo',
    '--collector.filesystem', '--collector.filesystem.mount-points-include=^/$',
    '--collector.loadavg',
}
assert not any('/host' in volume for volume in compose['services']['alloy'].get('volumes', []))
ready = next(task for task in verify['tasks'] if task['name'] == 'Pyroscope ready (/ready) through the private compose network')
assert ready['when'] == 'not ansible_check_mode'
config = next(task for task in verify['tasks'] if task['name'] == 'Read the effective Pyroscope storage and retention configuration')
assert '/api/v1/status/config' in ' '.join(config['ansible.builtin.command']['argv'])
assert 'Require private persistent Pyroscope v2 storage and bounded retention' in names
assert any('tempo_distributor_spans_received_total' in condition for condition in readback['ansible.builtin.assert']['that'])
assert any('tempo_distributor_bytes_received_total' in condition for condition in readback['ansible.builtin.assert']['that'])
tempo_config = next(task for task in verify['tasks'] if task['name'] == 'Read the live Tempo datasource correlation settings')
assert '/api/datasources/uid/tempo' in tempo_config['ansible.builtin.command']['argv'][-1]
correlation = next(task for task in verify['tasks'] if task['name'] == 'Require live Tempo trace-to-metric and trace-to-log mappings')
assert any('tracesToMetrics.datasourceUid' in condition for condition in correlation['ansible.builtin.assert']['that'])
assert any('tracesToLogsV2.datasourceUid' in condition for condition in correlation['ansible.builtin.assert']['that'])
loki = yaml.safe_load((deploy / 'config/grafana/provisioning/datasources/datasources.yml').read_text())
loki = next(source for source in loki['datasources'] if source['uid'] == 'loki')
trace_link = next(field for field in loki['jsonData']['derivedFields'] if field['name'] == 'TraceID')
assert trace_link['datasourceUid'] == 'tempo'
assert re.search(trace_link['matcherRegex'], '{"traceid":"' + 'a' * 32 + '"}').group(1) == 'a' * 32
assert not re.search(trace_link['matcherRegex'], '{"traceid":"short"}')
assert trace_link['url'] == '$${__value.raw}'
assert any(task['name'] == 'Require the live Loki log-to-trace link' for task in verify['tasks'])
health = next(task for task in verify['tasks'] if task['name'] == 'Verify Grafana can query its provisioned data sources')
assert 'curl -sS --config -' in health['ansible.builtin.command']['argv'][5]
PY
}

@test "o11y: agentgateway operations and client dashboards use declared sources and metrics" {
  python3 - "$DEPLOY_DIR" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import pathlib
import sys
import yaml

deploy = pathlib.Path(sys.argv[1])
dashboard = json.loads((deploy / 'config/grafana/dashboards/agentgateway-traffic.json').read_text())
assert dashboard['uid'] == 'agentgateway-traffic'
assert dashboard['title'] == 'Agentgateway operations'
assert len(dashboard['panels']) == 14
assert {panel['datasource']['uid'] for panel in dashboard['panels']} == {'prometheus', 'loki', 'tempo'}
operation_identity = next(variable for variable in dashboard['templating']['list'] if variable['name'] == 'identity')
assert 'label_values(agentgateway_requests_total' in operation_identity['query']['query']
queries = '\n'.join(target.get('expr', '') for panel in dashboard['panels'] for target in panel['targets'])
for metric in ('up{job="agentgateway"}', 'agentgateway_config_synchronized',
               'agentgateway_requests_total', 'agentgateway_request_duration_seconds_bucket',
               'agentgateway_gen_ai_client_token_usage_sum',
               'agentgateway_gen_ai_server_time_to_first_token_bucket',
               'identity, gen_ai_request_model, gen_ai_token_type',
               'status="429"', 'agentgateway_build_info'):
    assert metric in queries, metric
error_ratio = next(panel for panel in dashboard['panels'] if panel['title'] == 'Server error ratio')
error_ratio_expr = error_ratio['targets'][0]['expr']
assert 'status=~"5.."' in error_ratio_expr
assert 'or vector(0)' in error_ratio_expr.split(' / ', 1)[0]
denominator = error_ratio_expr.split(' / ', 1)[1]
assert 'agentgateway_requests_total{job="agentgateway", identity=~"$identity"}' in denominator
assert 'or vector(0)' not in denominator
assert sum(target.get('expr', '').count('or vector(0)')
           for panel in dashboard['panels'] for target in panel['targets']) == 1
rejections = next(panel for panel in dashboard['panels'] if panel['title'] == 'Rejected access records (reason pending sample)')
assert rejections['type'] == 'logs'
assert rejections['datasource']['uid'] == 'loki'
assert '4xx access records' in rejections['description']
assert 'Grouping by rejection reason awaits a captured access record' in rejections['description']
assert rejections['targets'][0]['expr'].startswith('{service="agentgateway", signal="access-log"} |~ `')
assert 'http[.]status' in rejections['targets'][0]['expr']
assert '4[0-9]{2}' in rejections['targets'][0]['expr']
assert 'agentgateway_requests_total' not in rejections['targets'][0]['expr']
access = next(panel for panel in dashboard['panels'] if panel['title'] == 'Recent access records')
assert access['datasource']['uid'] == 'loki'
assert access['targets'][0]['expr'] == '{service="agentgateway", signal="access-log"}'
traces = next(panel for panel in dashboard['panels'] if panel['title'] == 'Recent agentgateway traces')
assert traces['datasource']['uid'] == 'tempo'
assert traces['type'] == 'table'
assert 'agentgateway' in traces['targets'][0]['query']
assert traces['targets'][0]['query'] == '{ resource.service.name = "agentgateway" }'
rate_limited = next(panel for panel in dashboard['panels'] if panel['title'] == 'Rate-limited requests (429)')
assert 'agentgateway_requests_total' in rate_limited['targets'][0]['expr']
assert 'status="429"' in rate_limited['targets'][0]['expr']
assert 'sum(increase(' in rate_limited['targets'][0]['expr']
assert 'identity=~"$identity"' in rate_limited['targets'][0]['expr']

client = json.loads((deploy / 'config/grafana/dashboards/agentgateway-client-view.json').read_text())
assert client['uid'] == 'agentgateway-client-view'
assert client['title'] == 'Agentgateway client view'
assert len(client['panels']) == 6
assert all(panel['datasource']['uid'] == 'prometheus' for panel in client['panels'])
identity = next(variable for variable in client['templating']['list'] if variable['name'] == 'identity')
assert 'label_values(agentgateway_requests_total' in identity['query']['query']
client_queries = '\n'.join(target['expr'] for panel in client['panels'] for target in panel['targets'])
assert 'histogram_quantile(0.50' in client_queries
assert 'histogram_quantile(0.95' in client_queries
assert 'agentgateway_request_duration_seconds_bucket' in client_queries
assert 'status=~"4.."' in client_queries and 'status=~"5.."' in client_queries
assert 'sum by (identity)' in client_queries and 'identity=~"$identity"' in client_queries
plays = yaml.safe_load(pathlib.Path(sys.argv[2]).read_text())
verify = next(play for play in plays if play.get('name') == 'Phase 3: Verify o11y')
names = {task['name'] for task in verify['tasks']}
assert 'Read the provisioned agentgateway traffic dashboard' in names
assert 'Require the committed agentgateway traffic dashboard to be active' in names
assert 'Read the provisioned agentgateway client-view dashboard' in names
assert 'Require the committed agentgateway client-view dashboard to be active' in names
PY
}

@test "o11y: private Alloy OTLP input has a bounded persistent Tempo consumer" {
  python3 - "$DEPLOY_DIR" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import pathlib
import re
import sys
import yaml
from jinja2 import Environment, StrictUndefined

deploy = pathlib.Path(sys.argv[1])
compose = yaml.safe_load((deploy / 'compose.yml').read_text())
local_compose = yaml.safe_load((deploy / 'compose.local.yml').read_text())
prod_compose = yaml.safe_load((deploy / 'compose.prod.yml').read_text())
assert compose['services']['alloy']['mem_limit'] == '512m'
assert 'mem_limit' not in local_compose['services']['alloy']
assert 'mem_limit' not in prod_compose.get('services', {}).get('alloy', {})
assert compose['services']['tempo']['image'].endswith('grafana/tempo:2.10.8}')
assert 'tempo-data:/var/tempo' in compose['services']['tempo']['volumes']
assert not compose['services']['tempo'].get('ports')
assert list(compose['services']['tempo']['environment']) == ['O11Y_TEMPO_RETENTION', 'O11Y_TEMPO_METRIC_PROCESSORS']
alloy_ports = compose['services']['alloy']['ports']
assert len(alloy_ports) == 2
assert '${O11Y_OTLP_BIND:-127.0.0.1}' in alloy_ports[0] and alloy_ports[0].endswith('}:4317')
assert '${O11Y_OTLP_BIND:-127.0.0.1}' in alloy_ports[1] and alloy_ports[1].endswith(':4318:4318')
tempo = yaml.safe_load((deploy / 'config/tempo-config.yml').read_text())
assert tempo['storage']['trace']['backend'] == 'local'
assert tempo['compactor']['compaction']['block_retention'] == '${O11Y_TEMPO_RETENTION:-168h}'
alloy_template = (deploy / 'templates/config.alloy.j2').read_text()
env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
alloy = env.from_string(alloy_template).render(
    o11y_cluster='test-cluster',
    _o11y_forbidden_metric_label_names_regex=r'(?i)(request|user|client|session|trace|email|api[_-]?key)',
)
flat = re.sub(r'[ \t]+', ' ', alloy)
assert 'pyroscope.scrape' not in alloy
assert 'pyroscope.write' not in alloy
profiled_alloy = env.from_string(alloy_template).render(
    o11y_cluster='test-cluster',
    _o11y_forbidden_metric_label_names_regex=r'(?i)(request|user|client|session|trace|email|api[_-]?key)',
    o11y_alloy_profile_pilot_enabled=True,
    o11y_gateway_span_logs_enabled=True,
)
assert 'pyroscope.scrape "alloy_self_profile"' in profiled_alloy
assert 'pyroscope.write.private.receiver' in profiled_alloy
assert profiled_alloy.count('pyroscope.scrape "') == 1
expected_profile_producer = '''pyroscope.scrape "alloy_self_profile" {
  job_name = "o11y/alloy"
  targets = [
    { "__address__" = "alloy:12345", "service_name" = "o11y/alloy", "target_id" = "service:o11y" },
  ]
  scrape_interval = "60s"
  scrape_timeout = "10s"
  delta_profiling_duration = "5s"
  follow_redirects = false
  proxy_from_environment = false
  forward_to = [pyroscope.write.private.receiver]

  profiling_config {
    profile.process_cpu {
      enabled = true
    }
    profile.memory {
      enabled = false
    }
    profile.block {
      enabled = false
    }
    profile.goroutine {
      enabled = false
    }
    profile.mutex {
      enabled = false
    }
    profile.fgprof {
      enabled = false
    }
    profile.godeltaprof_memory {
      enabled = false
    }
    profile.godeltaprof_mutex {
      enabled = false
    }
    profile.godeltaprof_block {
      enabled = false
    }
  }
}'''
assert expected_profile_producer in profiled_alloy
assert 'profile.custom' not in profiled_alloy
profiled_gateway_limiter = profiled_alloy.split('otelcol.processor.memory_limiter "gateway" {', 1)[1].split('\n}\n', 1)[0]
assert 'otelcol.connector.spanlogs.gateway.input' in profiled_gateway_limiter
assert 'otelcol.receiver.otlp "traces"' in alloy
assert 'grpc {\n    endpoint = "0.0.0.0:4317"' in alloy
assert 'logs = [otelcol.processor.memory_limiter.gateway.input]' in flat
assert 'traces = [otelcol.processor.memory_limiter.gateway.input]' in alloy
gateway_limiter = alloy.split('otelcol.processor.memory_limiter "gateway" {', 1)[1].split('\n}\n', 1)[0]
assert 'check_interval = "1s"' in gateway_limiter
assert 'limit = "384MiB"' in gateway_limiter and 'spike_limit = "64MiB"' in gateway_limiter
assert 'otelcol.processor.attributes.gateway_logs.input' in gateway_limiter
assert 'otelcol.processor.attributes.gateway_logs.input' in alloy
assert 'otelcol.exporter.loki "gateway"' in alloy
assert 'loki.attribute.labels' in alloy
assert 'value = "service,signal"' in flat
assert 'cluster = "test-cluster"' in alloy
assert 'otelcol.processor.batch.traces.input' in alloy
assert 'otelcol.exporter.otlp.tempo.input' in alloy
assert 'endpoint = "tempo:4317"' in alloy
trace_batch = alloy.split('otelcol.processor.batch "traces" {', 1)[1].split('\n}\n', 1)[0]
assert 'timeout = "1s"' in trace_batch
assert 'send_batch_size = 256' in trace_batch and 'send_batch_max_size = 512' in trace_batch
tempo_exporter = alloy.split('otelcol.exporter.otlp "tempo" {', 1)[1].split('\n}\n', 1)[0]
assert 'timeout = "10s"' in tempo_exporter
assert 'num_consumers = 2' in tempo_exporter and 'queue_size = 128' in tempo_exporter
assert 'max_elapsed_time = "5m"' in tempo_exporter and 'max_interval = "30s"' in tempo_exporter
assert 'otelcol.receiver.otlp "conformance"' in alloy
assert 'http {\n    endpoint = "0.0.0.0:4318"' in alloy
assert 'logs = [otelcol.processor.memory_limiter.conformance.input]' in alloy
conformance_limiter = alloy.split('otelcol.processor.memory_limiter "conformance" {', 1)[1].split('\n}\n', 1)[0]
assert 'limit = "384MiB"' in conformance_limiter and 'spike_limit = "64MiB"' in conformance_limiter
assert 'otelcol.processor.attributes.conformance_logs.input' in conformance_limiter
assert 'otelcol.processor.attributes.conformance_logs.input' in alloy
assert 'otelcol.exporter.loki "conformance"' in alloy
assert 'action = "upsert"' in alloy
assert 'value = "job,service,step,status,kind"' in flat
datasources = yaml.safe_load((deploy / 'config/grafana/provisioning/datasources/datasources.yml').read_text())['datasources']
assert {d['uid'] for d in datasources} == {'prometheus', 'loki', 'tempo', 'pyroscope'}
assert any(d['uid'] == 'tempo' and d['url'] == 'http://tempo:3200' for d in datasources)
assert any(d['uid'] == 'pyroscope' and d['url'] == 'http://pyroscope:4040' for d in datasources)
plays = yaml.safe_load(pathlib.Path(sys.argv[2]).read_text())
phase_one = next(p for p in plays if p.get('name') == 'Phase 1: Place repo + manage o11y secrets')
cluster_guard = next(t for t in phase_one['tasks'] if t['name'] == 'Require the observability cluster label')
assert any('o11y_cluster is defined' in item for item in cluster_guard['ansible.builtin.assert']['that'])
assert any("local_mode | default(false) | bool" in item for item in cluster_guard['ansible.builtin.assert']['that'])
http_guard = next(t for t in phase_one['tasks'] if t['name'] == 'Require a private bind for the fixed conformance OTLP/HTTP listener')
assert any('o11y_otlp_bind' in item for item in http_guard['ansible.builtin.assert']['that'])
assert any('172\\\\.' in item for item in http_guard['ansible.builtin.assert']['that'])
for name, src, dest in (
    ('Render Alloy config with the inventory cluster label', 'templates/config.alloy.j2', 'config/config.alloy'),
    ('Render Prometheus config with the inventory cluster label', 'templates/prometheus.yml.j2', 'config/prometheus.yml'),
):
    task = next(t for t in phase_one['tasks'] if t['name'] == name)
    assert task['ansible.builtin.template']['src'].endswith(src)
    assert task['ansible.builtin.template']['dest'].endswith(dest)
verify = next(p for p in plays if p.get('name') == 'Phase 3: Verify o11y')
assert any(t['name'] == 'Tempo ready (/ready) through the private compose network' for t in verify['tasks'])
health = next(t for t in verify['tasks'] if t['name'] == 'Verify Grafana can query its provisioned data sources')
assert health['loop'] == ['prometheus', 'loki']
proxy = next(t for t in verify['tasks'] if t['name'] == 'Verify Grafana can proxy the Tempo datasource')
assert '/api/datasources/proxy/uid/tempo/ready' in proxy['ansible.builtin.command']['argv'][-1]
assert 'curl -fsS' in proxy['ansible.builtin.command']['argv'][-1]
PY
}

@test "o11y: service receipt can require a real Tempo trace without assuming remote logs" {
  python3 - "$REPO_ROOT/platform/playbooks/verify-o11y-service.yml" "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import sys
import yaml
plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
inputs = next(p for p in plays if p.get('name') == 'Require a declared o11y receiver and a service identity')['tasks'][-1]['ansible.builtin.assert']['that']
assert any('expect_logs' in item for item in inputs)
assert any('expect_traces' in item for item in inputs)
assert any('emit_agentgateway_canary' in item for item in inputs)
canary = next(p for p in plays if p.get('name') == 'Emit an optional gateway trace canary')
mark = canary['tasks'][0]
traffic = next(t for t in canary['tasks'] if t['name'].startswith('Send anonymous'))
assert mark['delegate_to'] == "{{ groups.get('o11y_svc', []) | first | default(inventory_hostname) }}"
assert traffic['ansible.builtin.uri']['status_code'] == 401
assert traffic['ansible.builtin.uri']['use_netrc'] is False
assert traffic['ansible.builtin.uri']['use_proxy'] is False
assert '_canary_bind' in next(t for t in canary['tasks'] if t['name'].startswith('The gateway base URL'))['ansible.builtin.set_fact']['_gateway_base']
assert "['0.0.0.0', '::', '']" in canary['vars']['_canary_bind']
assert traffic['loop'] == '{{ range(100) | list }}'
assert 'headers' not in traffic['ansible.builtin.uri']
tasks = next(p for p in plays if p.get('name') == 'Verify the named service is collected')['tasks']
logs = next(t for t in tasks if t['name'] == 'Query recent Loki logs for the service')
traces = next(t for t in tasks if t['name'] == 'Search recent Tempo traces for the service')
require = next(t for t in tasks if t['name'] == 'Require a recent trace returned by Tempo')
assert "expect_logs | default('true') | bool" in logs['when']
assert "o11y_verification_mode | default('legacy') == 'legacy'" in logs['when']
assert "expect_traces | default('false') | bool" in traces['when']
assert "o11y_verification_mode | default('legacy') == 'legacy'" in traces['when']
assert 'service.name=' in traces['ansible.builtin.command']['argv'][-1]
assert 'tempo:3200/api/search' in traces['ansible.builtin.command']['argv'][-1]
assert '_canary_started.stdout' in traces['ansible.builtin.command']['argv'][-1]
assert ' - 60' in traces['ansible.builtin.command']['argv'][-1]
assert ' + 60' in traces['ansible.builtin.command']['argv'][-1]
assert traces['retries'] == 12
assert traces['ignore_errors'] is True
assert "expect_traces | default('false') | bool" in require['when']
templates = yaml.safe_load(open(sys.argv[2], encoding='utf-8'))['templates']
service = next(t for t in templates if t['name'] == 'Verify o11y Service')
assert {v['name'] for v in service['survey_vars']} >= {'expect_logs', 'expect_traces', 'emit_agentgateway_canary'}
PY
}

@test "o11y: local overlay adds caps/SELinux/local-dev + the alloy socket, no ports republish" {
  local f="$DEPLOY_DIR/compose.local.yml"
  [ -f "$f" ]
  grep -q 'mem_limit:' "$f"
  grep -q 'label=disable' "$f"
  grep -q 'local-dev' "$f"
  grep -q 'podman.sock' "$f"
  ! grep -qE '^[[:space:]]*ports:' "$f"
}

@test "o11y: active alert drill preserves rules and has separate recovery" {
  python3 - "$REPO_ROOT/platform/playbooks/drill-o11y-active-alert-delivery.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-alert-probe.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-recover-active-alert-drill.yml" \
    "$REPO_ROOT/platform/playbooks/tasks/o11y-assert-provisioned-rule-pause-baseline.yml" \
    "$REPO_ROOT/platform/playbooks/recover-o11y-active-alert-drill.yml" \
    "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    "$REPO_ROOT/platform/semaphore/templates.yml" <<'PY'
import sys
import yaml

# Each playbook's [0] imports the extra-var guard.
drill, probe, recover, pause_baseline, recovery, deploy, catalog = [d[1:] if isinstance(d, list) and d and isinstance(d[0], dict) and d[0].get('ansible.builtin.import_playbook') == 'refuse-internal-extra-vars.yml' else d for d in (yaml.safe_load(open(p, encoding='utf-8')) for p in sys.argv[1:])]
assert drill[0]['ansible.builtin.import_playbook'] == 'preflight-target-group.yml'
tasks = drill[2]['tasks']
names = [task['name'] for task in tasks]
assert names.index('Require exactly one active service-down rule') < names.index('Verify Discord receipt credentials and history access')
assert names.index('Require the provisioned alert pause baseline before the drill') < names.index('Atomically claim the active-drill interruption marker')
assert names.index('Verify Discord receipt credentials and history access') < names.index('Atomically claim the active-drill interruption marker')
flight = next(task for task in tasks if 'block' in task)
assert names.index('Require the provisioned alert pause baseline before the drill') < tasks.index(flight)
assert names.index('Atomically claim the active-drill interruption marker') < tasks.index(flight)
target = flight['block'][0]
assert target['ansible.builtin.copy']['dest'].endswith('/config/scrape.d/o11y-prod-alert-drill.yml')
assert 'o11y-production-active-alert-drill' in target['ansible.builtin.copy']['content']
assert '127.0.0.1:65534' in target['ansible.builtin.copy']['content']
assert '127.0.0.1:65535' in target['ansible.builtin.copy']['content']
assert 'service: "{{ _probe }}"' in target['ansible.builtin.copy']['content']
assert 'cluster: "{{ _drill_cluster }}"' in target['ansible.builtin.copy']['content']
assert 'environment: "{{ _drill_environment }}"' in target['ansible.builtin.copy']['content']
assert flight['block'][-1]['ansible.builtin.include_tasks'] == 'tasks/o11y-alert-probe.yml'
assert flight['block'][-1]['vars']['drill_expect_alert'] is True
assert flight['block'][-1]['vars']['o11y_probe_expected_instances'] == ['127.0.0.1:65534', '127.0.0.1:65535']
assert flight['block'][-1]['vars']['o11y_grouped_probe'] is True
assert flight['always'][0]['ansible.builtin.include_tasks'] == 'tasks/o11y-recover-active-alert-drill.yml'
recover_names = [task['name'] for task in recover]
for before in ('Require the drill scrape job to be absent', 'Require the provisioned alert pause baseline after recovery', 'Require the production Discord contact point to remain present once'):
    assert recover_names.index(before) < recover_names.index('Clear the active-drill marker after recovery checks pass')
assert recover_names.index('Read all production o11y alert rules after drill recovery') < recover_names.index('Require the provisioned alert pause baseline after recovery')
assert 'Require all provisioned o11y rules to remain active' not in names
assert 'Require every o11y alert rule to remain active' not in recover_names
assert pause_baseline[0]['ansible.builtin.slurp']['src'].endswith('/config/grafana/provisioning/alerting/observability.yml')
assert all(task.get('no_log') is True for task in pause_baseline)
assert any('unique' in check for check in pause_baseline[-1]['ansible.builtin.assert']['that'])
assert any("selectattr('isPaused', 'defined')" in check for check in pause_baseline[-1]['ansible.builtin.assert']['that'])
assert any("selectattr('isPaused', 'boolean')" in check for check in pause_baseline[-1]['ansible.builtin.assert']['that'])
assert any('sort(attribute=\'uid\')' in check and 'isPaused' in check for check in pause_baseline[-1]['ansible.builtin.assert']['that'])
assert recovery[-1]['tasks'][-2]['ansible.builtin.include_tasks'] == 'tasks/o11y-recover-active-alert-drill.yml'
normal = next(p for p in deploy if p.get('name') == 'Phase 1: Place repo + manage o11y secrets')['tasks']
normal_names = [task['name'] for task in normal]
assert normal_names.index('Require the active alert drill to be recovered before deploy') < normal_names.index('Place the monorepo + ensure podman/compose')
templates = {item['name']: item for item in catalog['templates']}
for name in ('Drill o11y Active Alert Delivery (Dev)', 'Recover o11y Active Alert Drill (Dev)'):
    assert templates[name]['repository'] == 'agent-cloud dev'
    assert [var['name'] for var in templates[name]['survey_vars']] == ['expected_repository_sha', 'expected_receiver_sha']
assert "_deployed_revision.stdout == expected_receiver_sha" in str(drill)
assert "SEMAPHORE_TASK_ID" not in str(drill)
assert "_deployed_revision.stdout == expected_receiver_sha" in str(recovery)
PY
}

@test "o11y: shared trace gate refuses missing receipts and accepts complete inventory" {
  python3 - "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-trace-rollout.yml" \
    "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" \
    "$REPO_ROOT/platform/playbooks/deploy-agentgateway.yml" <<'PY'
import sys
import yaml

gate, receiver, gateway = [yaml.safe_load(open(path, encoding='utf-8')) for path in sys.argv[1:]]
assert gate[0]['ansible.builtin.assert']['that'] == "groups.get('o11y_svc', []) | length == 1"
checks = gate[1]['ansible.builtin.assert']['that']
required = ('o11y_trace_rollout_enabled', 'o11y_alerts_enabled',
    'o11y_metrics_receipt_id', 'o11y_alert_delivery_receipt_id',
    'o11y_retention_receipt_id', 'o11y_cardinality_receipt_id',
    'o11y_prom_retention', 'o11y_prom_retention_size', 'o11y_loki_retention',
    'o11y_tempo_retention', 'o11y_scrape_sample_limit', 'agentgateway_metrics_address')
for name in required:
    assert any(name in check for check in checks), name
assert 'Trace rollout is blocked' in gate[1]['ansible.builtin.assert']['fail_msg']
o11y_tasks = next(play for play in receiver if 'manage o11y secrets' in play.get('name', ''))['tasks']
gateway_tasks = next(play for play in gateway if 'manage agentgateway secrets' in play.get('name', ''))['tasks']
receiver_gate = next(task for task in o11y_tasks if task.get('ansible.builtin.include_tasks') == 'tasks/assert-o11y-trace-rollout.yml')
assert 'agw_otlp_traces' in receiver_gate['when']
assert 'agw_otlp_host' not in receiver_gate['when']
assert 'o11y_trace_rollout_enabled' in receiver_gate['when']
assert any(task.get('ansible.builtin.include_tasks') == 'tasks/assert-o11y-trace-rollout.yml' for task in gateway_tasks)

from jinja2 import Environment
condition = Environment()
condition.filters['bool'] = bool
gate_when = receiver_gate['when']
if isinstance(gate_when, list):
    gate_when = ' and '.join('(' + item + ')' for item in gate_when)

def gate_runs(traces):
    values = {
        'local_mode': False,
        'o11y_trace_rollout_enabled': False,
        'o11y_trace_derived_metrics_enabled': False,
        'groups': {'agentgateway_svc': ['gateway']},
        'hostvars': {'gateway': {'agw_otlp_host': 'receiver.test:4317', 'agw_otlp_traces': traces}},
    }
    result = condition.from_string('{{ (' + gate_when + ') }}').render(**values)
    return result.lower() == 'true'

assert not gate_runs(False)  # An OTLP address for logs does not activate the trace rollout gate.
assert gate_runs(True)

private_bind = next(task for task in o11y_tasks if task.get('name') == 'Require a private declared OTLP bind when agentgateway tracing is enabled')
assert any('agw_otlp_host' in item for item in private_bind['when'])
PY
}

@test "o11y: production budget receipt is read-only and emits bounded fields" {
  python3 - "$REPO_ROOT/platform/playbooks/verify-o11y-production-budgets.yml" \
    "$REPO_ROOT/platform/semaphore/templates.yml" \
    "$REPO_ROOT/platform/playbooks/files/compare-o11y-budgets.py" \
    "$REPO_ROOT/platform/playbooks/files/diagnose-o11y-budget-readback.py" <<'PY'
import json
import subprocess
import sys
import yaml

# The playbook's [0] imports the extra-var guard.
playbook, catalog = [d[1:] if isinstance(d, list) and d and isinstance(d[0], dict) and d[0].get('ansible.builtin.import_playbook') == 'refuse-internal-extra-vars.yml' else d for d in (yaml.safe_load(open(p, encoding='utf-8')) for p in sys.argv[1:3])]
comparator, diagnostic = sys.argv[3:5]
assert playbook[0]['ansible.builtin.import_playbook'] == 'preflight-target-group.yml'
assert "SEMAPHORE_TASK_ID" not in str(playbook)
assert playbook[1]['tasks'][-2]['ansible.builtin.command']['argv'] == ['git', 'status', '--porcelain', '--untracked-files=all']
assert playbook[1]['tasks'][-1]['ansible.builtin.assert']['that'] == '_controller_changes.stdout | length == 0'
tasks = playbook[2]['tasks']
declaration_task = next(task for task in tasks
                       if task.get('name') == 'Require explicit production budget declarations')
assert declaration_task['ansible.builtin.assert']['that']
names = {task['name'] for task in tasks}
assert {'Read Prometheus runtime retention flags', 'Read Loki runtime configuration',
        'Read Tempo runtime configuration', 'Read the live Alloy sample limit',
        'Read current Prometheus head series count',
        'Read current guest root filesystem capacity',
        'Read current guest memory headroom',
        'Compare equivalent live and declared retention units'} <= names
diagnostic_index = next(i for i, task in enumerate(tasks)
                        if task.get('name') == 'Calculate sanitized sample-limit and series diagnostics')
report_index = next(i for i, task in enumerate(tasks)
                    if task.get('name') == 'Report sanitized sample-limit and series diagnostics')
assert diagnostic_index < report_index < next(
    i for i, task in enumerate(tasks) if task.get('name') == 'Require matching live budgets and measurable cardinality')
diagnostic_task = tasks[diagnostic_index]
assert diagnostic_task['ansible.builtin.command']['argv'] == [
    'python3', '{{ playbook_dir }}/files/diagnose-o11y-budget-readback.py']
assert diagnostic_task['delegate_to'] == 'localhost'
assert diagnostic_task['changed_when'] is False and diagnostic_task['check_mode'] is False
report_task = tasks[report_index]
assert 'no_log' not in report_task and report_task['ansible.builtin.debug']['msg'] == \
    '{{ _budget_readback_diagnostics.stdout | from_json }}'
gate = next(task for task in tasks if task.get('name') == 'Require matching live budgets and measurable cardinality')
assert gate['ansible.builtin.assert']['that'] == [
    '_retention_comparison.rc == 0',
    '(_budget_readback_diagnostics.stdout | from_json).sample_limit_matches',
    '(_budget_readback_diagnostics.stdout | from_json).head_series_count_matches',
    '(_budget_readback_diagnostics.stdout | from_json).positive_head_series',
]
assert set(json.loads(subprocess.run(
    [sys.executable, diagnostic], input=json.dumps({'sample_limit': '2000',
        'expected_sample_limit': 2000, 'head_series': json.dumps({'data': {'result': [
            {'metric': {'instance': 'https://private.example/?token=secret'}, 'value': [1, '109']}]}})}),
    text=True, capture_output=True, check=True).stdout)) == {
        'sample_limit_matches', 'sample_limit_expected', 'sample_limit_observed',
        'head_series_count_matches', 'head_series_count_observed',
        'positive_head_series', 'head_series_observed'}
def diagnose(sample, expected, response):
    return json.loads(subprocess.run([sys.executable, diagnostic], input=json.dumps({
        'sample_limit': sample, 'expected_sample_limit': expected,
        'head_series': response}), text=True, capture_output=True, check=True).stdout)
one = json.dumps({'data': {'result': [{'value': [1, '109']}]}})
good = diagnose('2000\n', 2000, one)
assert good['sample_limit_matches'] and good['head_series_count_matches']
assert good['positive_head_series'] and good['head_series_observed'] == 109
mismatch = diagnose('1500', 2000, one)
assert not mismatch['sample_limit_matches'] and mismatch['sample_limit_observed'] == 1500
assert not diagnose('not-a-number', 2000, one)['sample_limit_matches']
assert not diagnose('+2000', 2000, one)['sample_limit_matches']
assert not diagnose('2000', 2000, '{malformed')['head_series_count_matches']
assert not diagnose('2000', 2000, json.dumps({'data': {'result': []}}))['positive_head_series']
assert not diagnose('2000', 2000, json.dumps({'data': 'unexpected'}))['head_series_count_matches']
assert not diagnose('2000', 2000, json.dumps({'data': {'result': 'unexpected'}}))['head_series_count_matches']
multiple = json.dumps({'data': {'result': [{'value': [1, '1']}, {'value': [1, '2']}]}})
assert diagnose('2000', 2000, multiple)['head_series_count_observed'] == 2
assert not diagnose('2000', 2000, multiple)['positive_head_series']
zero = json.dumps({'data': {'result': [{'value': [1, '0']}]}})
assert not diagnose('2000', 2000, zero)['positive_head_series']
private_response = json.dumps({'data': {'result': [{'metric': {
    'instance': 'https://private.example/?token=secret'}, 'value': [1, '9']}]}})
sanitized = subprocess.run([sys.executable, diagnostic], input=json.dumps({
    'sample_limit': '2000', 'expected_sample_limit': 2000,
    'head_series': private_response}), text=True, capture_output=True, check=True).stdout
assert 'private.example' not in sanitized and 'token=secret' not in sanitized and 'https://' not in sanitized
assert all('no_log' not in task for task in tasks if task['name'].startswith('Read ') and 'configuration' in task['name'])
summary = tasks[-1]['ansible.builtin.debug']['msg']
assert set(summary) == {'status', 'receipt_instruction', 'prometheus_retention',
    'prometheus_retention_size', 'loki_retention', 'tempo_retention',
    'scrape_sample_limit', 'active_prometheus_series',
    'guest_root_filesystem_total_bytes', 'guest_root_filesystem_available_bytes',
    'guest_memory_headroom_percent', 'o11y_volume_capacity', 'o11y_container_memory_mib',
    'daily_ingestion', 'inference_peak_7d'}
assert 'http://' not in str(summary)
assert not any(any(key in task for key in ('ansible.builtin.file', 'ansible.builtin.copy',
    'ansible.builtin.template', 'ansible.builtin.uri')) for task in tasks)
template = next(t for t in catalog['templates'] if t['name'] == 'Verify o11y Production Budgets (Dev)')
assert template['repository'] == 'agent-cloud dev'
assert [var['name'] for var in template['survey_vars']] == ['expected_repository_sha', 'expected_receiver_sha']
payload = {'declared': {'prom_time': '15d', 'prom_size': '1GB', 'loki_time': '7d', 'tempo_time': '168h'},
           'live': {'prom_time': '360h0m0s', 'prom_size': '1073741824B',
                    'loki_time': '168h0m0s', 'tempo_time': '7d'}}
result = subprocess.run([sys.executable, comparator], input=json.dumps(payload), text=True, capture_output=True)
assert result.returncode == 0, result.stderr
payload['declared']['prom_size'] = '0B'
payload['live']['prom_size'] = '0'
result = subprocess.run([sys.executable, comparator], input=json.dumps(payload), text=True, capture_output=True)
assert result.returncode == 0, result.stderr
payload['live']['tempo_time'] = '6d'
result = subprocess.run([sys.executable, comparator], input=json.dumps(payload), text=True, capture_output=True)
assert result.returncode != 0 and 'tempo_time' in result.stderr

PY
}

@test "o11y: changed production retention refuses missing capacity or backup restore receipts before writes" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import pathlib
import re
import sys
import yaml
from jinja2 import Environment

plays = yaml.safe_load(pathlib.Path(sys.argv[1]).read_text())
phase = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
tasks = phase['tasks']
gate = next(task for task in tasks if task.get('name') == 'Require capacity and backup/restore receipt references and nonzero Prometheus cap for retention expansion')
gate_index = tasks.index(gate)
write_index = next(index for index, task in enumerate(tasks)
                   if task.get('ansible.builtin.include_tasks') == 'tasks/place-monorepo.yml'
                   or 'ansible.builtin.template' in task)
assert gate_index < write_index
assert '_o11y_retention_expansion' in gate['when']
assert 'local_mode' in gate['when']
message = gate['ansible.builtin.assert']['fail_msg'].lower()
assert 'o11y_capacity_receipt_id' in message
assert 'o11y_backup_restore_receipt_id' in message
assert 'only a reference' in message
assert 'does not inspect its evidence' in message
assert 'seven-day backend growth' in message
assert 'backup' in message
assert 'separately reviewed successful capacity receipt' in message
env = Environment()
env.tests['match'] = lambda value, pattern: re.match(pattern, str(value)) is not None
env.filters['bool'] = lambda value: value is True or str(value).lower() in ('true', 'yes', '1')
def evaluate(expression, **context):
    return env.compile_expression(expression)(**context)

changed = {'local_mode': False, 'o11y_prom_retention': '90d',
           'o11y_loki_retention': '45d', 'o11y_tempo_retention': '1080h'}
baseline = {'local_mode': False, 'o11y_prom_retention': '15d',
            'o11y_loki_retention': '7d', 'o11y_tempo_retention': '168h'}
expansion_expression = phase['vars']['_o11y_retention_expansion'].removeprefix('{{').removesuffix('}}').strip()
assert '_o11y_retention_expansion' in gate['when']
assert evaluate(expansion_expression, **changed)
assert evaluate(expansion_expression, **{**baseline, 'o11y_prom_retention': '91d'})
assert evaluate(expansion_expression, **{**baseline, 'o11y_tempo_retention': '1090h'})
assert not evaluate(expansion_expression, **baseline)
assert evaluate(gate['when'], _o11y_retention_expansion=True, local_mode=False)
assert not evaluate(gate['when'], _o11y_retention_expansion=False, local_mode=False)
assert not evaluate(gate['when'], _o11y_retention_expansion=True, local_mode=True)
requirements = gate['ansible.builtin.assert']['that']
assert len(requirements) == 3
assert not evaluate(requirements[0], o11y_prom_retention_size='0B')
assert not evaluate(requirements[1], o11y_capacity_receipt_id='')
assert not evaluate(requirements[2])
assert not evaluate(requirements[2], o11y_backup_restore_receipt_id='malformed')
assert not evaluate(requirements[2], o11y_backup_restore_receipt_id='0')
assert evaluate(requirements[0], o11y_prom_retention_size='100GB')
assert evaluate(requirements[1], o11y_capacity_receipt_id='1776')
assert evaluate(requirements[2], o11y_backup_restore_receipt_id='1777')
PY
}

@test "o11y: service identity and forbidden dimensions are bounded across signals" {
  python3 - "$DEPLOY_DIR" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import pathlib
import re
import sys
import yaml
from jinja2 import Environment, StrictUndefined

deploy = pathlib.Path(sys.argv[1])
plays = yaml.safe_load(pathlib.Path(sys.argv[2]).read_text())
phase_one = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
assert 'vars/o11y-metric-labels.yml' in phase_one['vars_files']
policy = yaml.safe_load(open(sys.argv[2].rsplit('/', 1)[0] + '/vars/o11y-metric-labels.yml', encoding='utf-8'))['_o11y_forbidden_metric_label_names_regex']
forbidden = re.compile(policy)
for label in ('request_id', 'user_id', 'client_id', 'session_id', 'trace_id', 'email', 'api_key',
              'prompt', 'raw_path', 'remote_addr', 'timestamp', 'token_value',
              'http_request_id', 'x_user_id', 'user_email', 'request_path', 'http_url',
              'client_ip_address', 'gen_ai_prompt', 'url_path'):
    assert forbidden.fullmatch(label), label
for label in ('service', 'target_id', 'cluster', 'environment', 'component', 'identity', 'status', 'model_name',
              'gen_ai_request_model', 'gen_ai_token_type', 'gpu', 'device', 'node'):
    assert not forbidden.fullmatch(label), label
repo = deploy.parents[3]
caddy = yaml.safe_load((repo / 'platform/services/caddy/deployment/compose.yml').read_text())
local_inventory = yaml.safe_load((repo / 'platform/inventory/local-dev.yml.example').read_text())
caddy_target = local_inventory['all']['children']['o11y_svc']['hosts']['o11y-local']['o11y_expected_metrics_targets'][0]
assert caddy_target['service'] == f"{caddy['name']}/caddy"
for verifier in ('verify-o11y-service.yml', 'verify-o11y-metrics-target.yml'):
    assert "(/[a-z][a-z0-9_-]*)?" in (repo / 'platform/playbooks' / verifier).read_text()
overview = json.loads((deploy / 'config/grafana/dashboards/service-overview.json').read_text())
service = next(variable for variable in overview['templating']['list'] if variable['name'] == 'service')
assert service['datasource']['uid'] == 'prometheus'
assert service['query'] == 'label_values(up{job!="o11y-availability"}, service)'
assert service['label'] == 'Metrics service'
log_service = next(variable for variable in overview['templating']['list'] if variable['name'] == 'log_service')
assert log_service['datasource']['uid'] == 'loki'
assert log_service['query'] == 'label_values({service=~".+"}, service)'
assert log_service['label'] == 'Logs service'
assert any(panel['type'] == 'text' and panel['datasource']['type'] == 'prometheus' and 'targets' not in panel
           for panel in overview['panels'])
metric_queries = [target['expr'] for panel in overview['panels'] if panel['datasource']['type'] == 'prometheus' and panel['type'] != 'text'
                  for target in panel['targets']]
loki_queries = [target['expr'] for panel in overview['panels'] if panel['datasource']['type'] == 'loki'
                for target in panel['targets']]
assert all('{service=~"$service"}' in query or 'service=~"$service"' in query for query in metric_queries)
assert all('$log_service' in query for query in loki_queries)
assert all('container=' not in query for query in metric_queries)
log_rate = next(panel for panel in overview['panels'] if panel['title'] == 'Log volume by source')
assert len(log_rate['targets']) == 6
assert 'container=~".+"' in log_rate['targets'][0]['expr']
assert 'signal!~"^(container|access-log|span)$"' in log_rate['targets'][0]['expr']
assert 'signal="container"' in log_rate['targets'][1]['expr']
assert 'signal="access-log"' in log_rate['targets'][2]['expr']
assert 'signal="span"' in log_rate['targets'][3]['expr']
assert 'job="agent-cloud-conformance"' in log_rate['targets'][4]['expr']
assert 'service=~"$log_service"' in log_rate['targets'][5]['expr']
assert 'container!~".+"' in log_rate['targets'][5]['expr']
assert 'signal!~"^(container|access-log|span)$"' in log_rate['targets'][5]['expr']
assert 'job!="agent-cloud-conformance"' in log_rate['targets'][5]['expr']
assert 'Unclassified' in log_rate['targets'][5]['legendFormat']

alloy_template = (deploy / 'templates/config.alloy.j2').read_text()
env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
alloy = env.from_string(alloy_template).render(
    o11y_cluster='test-cluster', local_mode=True,
    _o11y_forbidden_metric_label_names_regex=policy,
)
flat = re.sub(r'[ \t]+', ' ', alloy)
assert 'target_label = "service"' in flat
assert '__meta_docker_container_label_com_docker_compose_service' in alloy
assert '__meta_docker_container_label_com_docker_compose_project' in alloy
assert 'separator = "/"' in flat
assert 'value = "service,signal"' in flat
assert 'prometheus.relabel "bounded_labels"' in alloy

profile_gate = next(task for task in phase_one['tasks']
                    if task.get('name') == 'Require prior config, privacy, and resource receipts before profile collection')
receipt_checks = profile_gate['ansible.builtin.assert']['that']
assert len(receipt_checks) == 3
env.tests['match'] = lambda value, pattern: re.fullmatch(pattern, str(value)) is not None
for check in receipt_checks:
    assert not env.compile_expression(check)(o11y_profile_pilot_config_receipt_id='0',
        o11y_profile_pilot_privacy_receipt_id='0', o11y_profile_pilot_resource_receipt_id='0')
    assert env.compile_expression(check)(o11y_profile_pilot_config_receipt_id='17',
        o11y_profile_pilot_privacy_receipt_id='19', o11y_profile_pilot_resource_receipt_id='23')
assert f'regex = {json.dumps(policy)}' in flat
assert 'loki.attribute.labels' in alloy

for name in ('scrape-agentgateway.yml.j2', 'scrape-dgx-spark.yml.j2'):
    template = (deploy / 'templates' / name).read_text()
    assert 'metric_relabel_configs:' in template
    assert 'action: labeldrop' in template
    assert '_o11y_forbidden_metric_label_names_regex | to_json' in template

alerts = (deploy / 'templates/alerts.yml.j2').read_text()
assert f"'service': '{caddy_target['service']}'" in alerts
alert_env = Environment(undefined=StrictUndefined, trim_blocks=True)
alert_env.filters['bool'] = bool
alert_env.filters['to_json'] = json.dumps
alert_template = alert_env.from_string(alerts)
def missing_rule(target, **values):
    doc = yaml.safe_load(alert_template.render(
        o11y_expected_metrics_targets=[{'uid': 'o11y_missing_x', 'service': 'o11y/caddy #1', 'instance': 'caddy:2021', **target}],
        o11y_expected_metrics_targets_reviewed=True, local_mode=False,
        o11y_alerts_enabled=True, o11y_receiver_loss_alerts_reviewed=True,
        o11y_backend_drop_alerts_reviewed=True, **values))
    rules = [r for g in doc['groups'] for r in g['rules'] if r['uid'] == 'o11y_missing_x']
    assert len(rules) == 1
    return rules[0]
# A target's own job, cluster and environment win. A target that names none of them takes job caddy,
# the inventory's cluster and environment when declared, and the template's own otherwise.
inventory = {'o11y_cluster': 'c1', 'o11y_environment': 'e1'}
for job, cluster, environment, target, values in (
        ('edge', 't1', 'te', {'job': 'edge', 'cluster': 't1', 'environment': 'te'}, inventory),
        ('caddy', 'c1', 'e1', {}, inventory),
        ('caddy', 'agent-cloud-local', 'prod', {}, {})):
    rule = missing_rule(target, **values)
    assert rule['labels'] == {'severity': 'critical', 'job': job, 'instance': 'caddy:2021',
        'service': 'o11y/caddy #1', 'owner': 'platform-operations', 'environment': environment, 'cluster': cluster}
    assert rule['data'][0]['model']['expr'] == (
        f'absent_over_time(up{{job="{job}",instance="caddy:2021",service="o11y/caddy #1",'
        f'cluster="{cluster}",environment="{environment}"}}[5m])')
PY
}

@test "o11y: receiver-host readback compares exact root size with bounded free-space tolerance" {
  python3 - "$REPO_ROOT/platform/playbooks/files/verify-o11y-receiver-host-metrics.py" \
    "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import json
import subprocess
import sys

script = sys.argv[1]
playbook = open(sys.argv[2], encoding='utf-8').read()
assert 'target_id%3D%22service%3Ao11y%22' in playbook
labels = {'job': 'receiver-host', 'service': 'o11y/receiver-host', 'target_id': 'service:o11y',
          'cluster': 'test', 'environment': 'prod'}
metrics = []
for name, value, extra in (
    ('node_cpu_seconds_total', '12', {'mode': 'idle'}),
    ('node_memory_MemAvailable_bytes', '700', {}),
    ('node_memory_MemTotal_bytes', '1000', {}),
    ('node_load1', '0', {}),
    ('node_filesystem_size_bytes', '10000000000', {'mountpoint': '/'}),
    ('node_filesystem_avail_bytes', '5000000000', {'mountpoint': '/'}),
):
    metrics.append({'metric': {'__name__': name, **labels, **extra}, 'value': [1, value]})

def run(series, guest_df='Size Avail\n10000000000 5000000000'):
    payload = {
        'prometheus': json.dumps({'status': 'success', 'data': {'resultType': 'vector', 'result': series}}),
        'guest_df': guest_df,
    }
    return subprocess.run([sys.executable, script], input=json.dumps(payload), text=True, capture_output=True)

valid = run(metrics)
assert valid.returncode == 0, valid.stdout
# An overlapping legacy series without target_id is stale and must not affect cardinality.
legacy = [{**item, 'metric': {key: value for key, value in item['metric'].items()
                              if key != 'target_id'}} for item in metrics]
assert run(metrics + legacy).returncode == 0
# Missing and wrong target identities are excluded, leaving the required metrics absent.
missing_target = [{**item, 'metric': {key: value for key, value in item['metric'].items()
                                     if key != 'target_id'}} for item in metrics]
assert json.loads(run(missing_target).stdout)['reason'] == 'required_metric_missing'
wrong_target = [{**item, 'metric': {**item['metric'], 'target_id': 'service:other'}}
                for item in metrics]
assert json.loads(run(wrong_target).stdout)['reason'] == 'required_metric_missing'
# Selected-target cardinality and forbidden-label checks remain fail-closed.
duplicate_selected = metrics + [dict(metrics[1])]
assert json.loads(run(duplicate_selected).stdout)['reason'] == 'required_metric_ambiguous'
forbidden_selected = [dict(item) for item in metrics]
forbidden_selected[1] = {**metrics[1], 'metric': {**metrics[1]['metric'], 'device': 'private'}}
assert json.loads(run(forbidden_selected).stdout)['reason'] == 'forbidden_label_present'
# A 90 MiB scrape/write race is tolerated on a 10 GB filesystem.
within_tolerance = [dict(item) for item in metrics]
within_tolerance[-1] = {**metrics[-1], 'value': [1, '4900000000']}
assert run(within_tolerance).returncode == 0
mismatch = [dict(item) for item in metrics]
mismatch[-1] = {**metrics[-1], 'value': [1, '1000000000']}
result = run(mismatch)
assert result.returncode != 0 and json.loads(result.stdout)['reason'] == 'host_guest_root_filesystem_mismatch'
malformed = run(metrics, 'not df data')
assert malformed.returncode != 0 and json.loads(malformed.stdout)['reason'] == 'invalid_readback'
payload = {'prometheus': '{"status":"success","data":null}', 'guest_df': 'Size Avail\n1 1'}
result = subprocess.run([sys.executable, script], input=json.dumps(payload), text=True, capture_output=True)
assert result.returncode != 0 and json.loads(result.stdout)['reason'] == 'prometheus_query_failed'
PY
}

@test "o11y: budget receipt reports per-container memory as names and MiB, fail-closed" {
  python3 - "$REPO_ROOT/platform/playbooks/verify-o11y-production-budgets.yml" \
    "$REPO_ROOT/platform/playbooks/files/summarize-o11y-container-memory.py" <<'PY'
import json
import subprocess
import sys
import yaml

playbook = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
script = sys.argv[2]
tasks = next(play for play in playbook
             if play.get('name') == 'Read production retention and cardinality settings')['tasks']
index = {task['name']: i for i, task in enumerate(tasks)}
listing = tasks[index["List the o11y compose project's containers"]]
assert listing['ansible.builtin.include_tasks'] == 'tasks/list-service-containers.yml'
assert listing['vars'] == {'_lsc_fields': ['Names', 'State'], '_lsc_all': True}
stats = tasks[index['Read one-shot per-container memory usage']]
argv = stats['ansible.builtin.command']['argv']
for token in ("'stats'", "'--no-stream'", "'--no-reset'", "'{{.Name}} {{.ContainerStats.MemUsage}}'"):
    assert token in argv, token
assert stats['check_mode'] is False and stats['changed_when'] is False and stats['failed_when'] is False
assert stats['become'] == '{{ podman_rootful | default(false) | bool }}'
reduce_task = tasks[index['Reduce per-container memory to names and MiB']]
assert reduce_task['ansible.builtin.command']['argv'] == [
    'python3', '{{ playbook_dir }}/files/summarize-o11y-container-memory.py']
assert reduce_task['delegate_to'] == 'localhost' and reduce_task['check_mode'] is False
gate = tasks[index['Require a memory reading for every running o11y container']]
assert gate['ansible.builtin.assert']['that'] == '_container_memory.rc == 0'
assert (index["List the o11y compose project's containers"]
        < index['Read one-shot per-container memory usage']
        < index['Reduce per-container memory to names and MiB']
        < index['Require a memory reading for every running o11y container']
        < len(tasks) - 1)
assert all('no_log' not in tasks[i] for i in index.values())
assert tasks[-1]['ansible.builtin.debug']['msg']['o11y_container_memory_mib'] == \
    '{{ (_container_memory.stdout | from_json).containers }}'

def run(payload):
    result = subprocess.run([sys.executable, script], input=json.dumps(payload),
                            text=True, capture_output=True)
    return result.returncode, json.loads(result.stdout)

listed = ['o11y-grafana running', 'o11y-loki running']
code, good = run({'listing_rc': 0, 'containers': listed, 'stats_rc': 0,
                  'stats': 'o11y-loki 104857600\no11y-grafana 1572864\n'})
assert code == 0 and good == {'status': 'observed', 'containers': [
    {'name': 'o11y-grafana', 'memory_mib': 1.5}, {'name': 'o11y-loki', 'memory_mib': 100.0}]}
def reason(payload):
    code, result = run(payload)
    assert code == 1 and result['status'] == 'unavailable'
    return result['reason']
base = {'listing_rc': 0, 'containers': listed, 'stats_rc': 0,
        'stats': 'o11y-grafana 1\no11y-loki 2\n'}
assert reason({**base, 'listing_rc': 125}) == 'container_listing_unreadable'
assert reason({**base, 'containers': []}) == 'container_listing_invalid'
assert reason({**base, 'containers': listed + ['o11y-loki running']}) == 'container_listing_invalid'
assert reason({**base, 'containers': ['o11y-grafana running', 'o11y-loki exited']}) == 'container_not_running'
assert reason({**base, 'stats_rc': 125}) == 'stats_unreadable'
assert reason({**base, 'stats_rc': None}) == 'stats_unreadable'
assert reason({**base, 'stats': 'o11y-grafana 1\n'}) == 'container_reading_missing'
assert reason({**base, 'stats': 'o11y-grafana 1\no11y-loki 0\n'}) == 'container_reading_zero'
assert reason({**base, 'stats': 'o11y-grafana 1.2MB\no11y-loki 2\n'}) == 'stats_output_unrecognized'
assert reason({**base, 'stats': 'o11y-grafana 1\no11y-loki 2\nother 3\n'}) == 'stats_output_unrecognized'
assert reason({**base, 'stats': 'o11y-grafana 1\no11y-grafana 1\no11y-loki 2\n'}) == 'stats_output_unrecognized'
assert reason({**base, 'stats': '\x1b[2J\x1b[Ho11y-grafana 1\no11y-loki 2\n'}) == 'stats_output_unrecognized'
code, leaked = run({**base, 'stats': 'o11y-grafana 1\no11y-loki 2 extra-field-marker\n'})
assert code == 1 and 'marker' not in json.dumps(leaked)
PY
}

@test "o11y: named-volume capacity receipt fails closed and expansion gate preserves recovery" {
  python3 - "$REPO_ROOT/platform/playbooks/files/inspect-o11y-volume-capacity.py" "$REPO_ROOT/platform/playbooks/verify-o11y-production-budgets.yml" "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" "$REPO_ROOT/platform/playbooks/clean-deploy-o11y.yml" <<'PY'
import importlib.util
import contextlib
import io
import json
import pathlib
import subprocess
import sys
from types import SimpleNamespace
import yaml
from jinja2 import Environment

script, verifier_path, deploy_path, clean_deploy_path = map(pathlib.Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location('volume_capacity', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.sys.argv = [str(script), 'podman']
missing_mount = set()
no_containers = False
partial_containers = False
orphaned_volume = None
orphaned_project_volume = False
podman_volume_path = '/tmp'
du_calls = []
def fake_run(_engine, *args):
    if args[:2] == ('ps', '-a'):
        rows = [] if no_containers else [{'Names': [service]} for service, _dest in module.VOLUMES.values()]
        if partial_containers:
            rows = rows[:-1]
        return SimpleNamespace(returncode=0, stdout=json.dumps(rows))
    if args[:2] == ('inspect', '--format'):
        container = args[-1]
        logical, destination = next((name, dest) for name, (service, dest) in module.VOLUMES.items() if service == container)
        mounts = [] if logical in missing_mount else [{'Type': 'volume', 'Name': f'project_{logical}', 'Source': '/tmp', 'Destination': destination}]
        return SimpleNamespace(returncode=0, stdout=json.dumps(mounts))
    if args[:2] == ('volume', 'inspect'):
        return SimpleNamespace(returncode=0, stdout=json.dumps([{'Mountpoint': '/tmp'}]))
    if args[:3] == ('volume', 'ls', '--format'):
        volumes = []
        if orphaned_volume:
            volumes.append({'Name': orphaned_volume, 'Labels': None})
        if orphaned_project_volume:
            volumes.append({'Name': 'custom-volume', 'Labels': {
                'com.docker.compose.project': 'o11y',
                'com.docker.compose.volume': 'pyroscope-data',
            }})
        return SimpleNamespace(returncode=0, stdout=json.dumps(volumes))
    if args == ('info', '--format', 'json'):
        return SimpleNamespace(returncode=0, stdout=json.dumps({'store': {
            'volumePath': podman_volume_path, 'graphRoot': '/different/graph/root'}}))
    if args[:2] == ('unshare', 'du'):
        du_calls.append((_engine, args))
        return SimpleNamespace(returncode=0, stdout='24 /tmp\n')
    raise AssertionError(args)
module.run = fake_run
module.fs_capacity = lambda _path: (1000, 500, 1)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 0
receipt = json.loads(captured.getvalue())
assert receipt['status'] == 'observed' and len(receipt['volumes']) == 5
assert receipt['guest_root_filesystem_available_bytes'] == 500
assert [volume['backing_filesystem_group'] for volume in receipt['volumes']] == [1] * 5
assert [volume['stored_bytes'] for volume in receipt['volumes']] == [24] * 5
assert len(du_calls) == 5 and all(
    call[0] == 'podman' and call[1][1:] == ('du', '-s', '-B1', '--', '/tmp')
    for call in du_calls
)
assert '/tmp' not in captured.getvalue()
missing_mount.add('pyroscope-data')
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
failure = json.loads(captured.getvalue())
assert failure['reason'] == 'container_volume_mount_missing' and failure['volume'] == 'pyroscope-data'
partial_containers = True
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
failure = json.loads(captured.getvalue())
assert failure['reason'] == 'backend_container_set_partial' and failure['missing_container'] == 'o11y-pyroscope'
partial_containers = False
no_containers = True
module.sys.argv = [str(script), 'podman', '30']
original_allocated_bytes = module.allocated_bytes
module.allocated_bytes = lambda *_args: (_ for _ in ()).throw(AssertionError('threshold mode must skip byte walks'))
orphaned_volume = 'other_pyroscope-data'
module.fs_capacity = lambda path: (1000, 200, 1) if path == '/' else (1000, 500, 2)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 0
first_deploy = json.loads(captured.getvalue())
assert first_deploy['status'] == 'first_deploy'
assert first_deploy['guest_root_filesystem_available_bytes'] == 200
assert first_deploy['volume_store_filesystem_available_bytes'] == 500
assert first_deploy['volume_store_filesystem_free_percent'] == 50
orphaned_volume = 'o11y_pyroscope-data'
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'orphaned_o11y_volume'
orphaned_volume = None
orphaned_project_volume = True
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'orphaned_o11y_volume'
orphaned_project_volume = False
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 0
assert json.loads(captured.getvalue())['status'] == 'first_deploy'
module.fs_capacity = lambda path: (1000, 800, 1) if path == '/' else (1000, 200, 2)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'first_deploy_volume_filesystem_free_below_threshold'
podman_volume_path = 'relative/path'
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'podman_volume_path_unresolved'
podman_volume_path = '/tmp'
no_containers = False
missing_mount.clear()
module.fs_capacity = lambda _path: (1000, 500, 1)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 0
threshold_receipt = json.loads(captured.getvalue())
assert threshold_receipt['status'] == 'observed'
assert all('stored_bytes' not in volume for volume in threshold_receipt['volumes'])
module.allocated_bytes = original_allocated_bytes
module.sys.argv = [str(script), 'podman']
readbacks = iter([
    (2000, 400, 987654321),
    (1000, 500, 123456789),
    (2000, 300, 987654321),
    (1000, 400, 123456789),
    (1000, 450, 135792468),
    (2000, 350, 987654321),
])
module.fs_capacity = lambda _path: next(readbacks)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 0
grouped_receipt = json.loads(captured.getvalue())
assert [volume['backing_filesystem_group'] for volume in grouped_receipt['volumes']] == [1, 2, 1, 3, 2]
assert [volume['backing_filesystem_available_bytes'] for volume in grouped_receipt['volumes']] == [400, 300, 400, 450, 300]
assert [volume['backing_filesystem_free_percent'] for volume in grouped_receipt['volumes']] == [40, 15, 40, 45, 15]
assert all(str(fsid) not in captured.getvalue() for fsid in (123456789, 987654321, 246813579, 135792468))
readbacks = iter([(2000, 400, 987654321), (1000, 500, 123456789), (1999, 300, 987654321)])
module.fs_capacity = lambda _path: next(readbacks)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
failure = json.loads(captured.getvalue())
assert failure['reason'] == 'backing_filesystem_readback_inconsistent'
assert all(str(fsid) not in captured.getvalue() for fsid in (123456789, 987654321))
no_containers = True
module.sys.argv = [str(script), 'podman', '30']
module.allocated_bytes = original_allocated_bytes
module.fs_capacity = lambda _path: (1000, 200, 1)
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'first_deploy_volume_filesystem_free_below_threshold'
module.sys.argv = [str(script), 'docker']
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    assert module.main() == 1
assert json.loads(captured.getvalue())['reason'] == 'unsupported_container_engine'

verifier = yaml.safe_load(verifier_path.read_text())
verify_play = next(play for play in verifier if play.get('hosts') == 'o11y_svc')
verify_tasks = verify_play['tasks']
volume_task = next(task for task in verify_tasks if task.get('name', '').startswith('Read exact named o11y volume'))
assert volume_task['ansible.builtin.script']['cmd'].endswith('inspect-o11y-volume-capacity.py {{ _engine }}')
engine_guard = next(task for task in verify_tasks if task.get('name', '').startswith('Require the supported container engine'))
assert engine_guard['ansible.builtin.assert']['that'] == "_engine == 'podman'"
deploy = yaml.safe_load(deploy_path.read_text())
phase_one = next(play for play in deploy if play.get('name') == 'Phase 1: Place repo + manage o11y secrets')
names_in_phase = [task['name'] for task in phase_one['tasks']]
receipt_gate = phase_one['tasks'][names_in_phase.index('Require capacity and backup/restore receipt references and nonzero Prometheus cap for retention expansion')]
expansion_expression = Environment().compile_expression(
    phase_one['vars']['_o11y_retention_expansion'].removeprefix('{{').removesuffix('}}').strip()
)
assert expansion_expression(o11y_prom_retention='15d', o11y_loki_retention='7d', o11y_tempo_retention='168h') is False
assert expansion_expression(o11y_prom_retention='90d', o11y_loki_retention='45d', o11y_tempo_retention='1080h') is True
preflight = names_in_phase.index('Read o11y volume backing capacity before retention expansion')
assert preflight < names_in_phase.index('Configure o11y alert provisioning from OpenBao')
phase_two = next(play for play in deploy if play.get('name') == 'Phase 2: Start o11y')
source_review = phase_two['tasks'][0]
assert source_review['name'] == 'Run deploy.sh with a protected source-review input'
assert any(task['name'] == 'Run deploy.sh (container lifecycle)' for task in source_review['block'])
assert '30' in phase_one['tasks'][preflight]['ansible.builtin.script']['cmd']
assert phase_one['tasks'][preflight]['failed_when'] is False
gate_when = phase_one['tasks'][preflight]['when']
assert gate_when == receipt_gate['when']
assert '_o11y_retention_expansion' in gate_when and 'local_mode' in gate_when
assert phase_one['tasks'][preflight + 1]['ansible.builtin.assert']['that'] == '_o11y_volume_preflight.rc == 0'
assert "['observed', 'first_deploy']" in phase_one['tasks'][preflight + 2]['ansible.builtin.assert']['that']
assert phase_one['tasks'][preflight + 1]['when'] == gate_when
assert phase_one['tasks'][preflight + 2]['when'] == gate_when
clean = yaml.safe_load(clean_deploy_path.read_text())[1:]  # [0] imports the extra-var guard
clean_tasks = clean[0]['tasks']
# The confirm and reviewed-checkout refusals come first (test_executor_internal_overrides.py
# runs them); the retention refusal is the last task before the destroy.
retention = next(i for i, t in enumerate(clean_tasks) if t['name'] == 'Refuse expanded retention before destructive o11y cleanup')
clean_tasks = clean_tasks[retention:]
assert clean_tasks[0]['name'] == 'Refuse expanded retention before destructive o11y cleanup'
assert clean_tasks[0]['when'] == '_o11y_gated'
clean_conditions = [Environment().compile_expression(condition) for condition in clean_tasks[0]['ansible.builtin.assert']['that']]
baseline = {'o11y_prom_retention': '15d', 'o11y_loki_retention': '7d', 'o11y_tempo_retention': '168h'}
expanded = {'o11y_prom_retention': '90d', 'o11y_loki_retention': '45d', 'o11y_tempo_retention': '1080h'}
assert all(condition(**baseline) for condition in clean_conditions)
assert not all(condition(**expanded) for condition in clean_conditions)
assert clean_tasks[1]['name'] == 'Destroy existing deployment'
PY
}

@test "o11y: inference dashboards use only recorded vLLM and node-exporter metric names" {
  python3 - "$DEPLOY_DIR/config/grafana/dashboards" "$REPO_ROOT/platform/tests/fixtures" <<'PY'
import json
import pathlib
import re
import sys

dashboards = pathlib.Path(sys.argv[1])
fixtures = pathlib.Path(sys.argv[2])


def names(path):
    return {line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith('#')}


vllm_names = names(fixtures / 'vllm-metric-names-506e66caa3ef.txt')
node_names = names(fixtures / 'node-exporter-metric-names-v1.12.1.txt')
assert len(vllm_names) == 110 and all(name.startswith('vllm:') for name in vllm_names)
assert 'node_memory_MemAvailable_bytes' in node_names

expected = {'inference-latency-capacity', 'inference-fleet-health', 'inference-placement-comparison'}
files = {path.stem: path for path in dashboards.glob('inference-*.json')}
assert set(files) == expected, sorted(files)
used_vllm = set()
for uid, path in files.items():
    dashboard = json.loads(path.read_text())
    assert dashboard['uid'] == uid
    variables = {variable['name']: variable for variable in dashboard['templating']['list']}
    assert 'model_alias' in variables, uid
    assert variables['model_alias']['query']['query'].startswith('label_values(vllm:num_requests_running{job="dgx-spark-vllm"')
    assert variables['model_alias']['query']['query'].endswith(', model_name)')
    assert any(link['url'] == 'https://github.com/uhstray-io/dgx-spark/tree/main/results' for link in dashboard['links'])
    ids = [panel['id'] for panel in dashboard['panels']]
    assert len(ids) == len(set(ids)), uid
    exprs = [variables['model_alias']['query']['query']]
    for panel in dashboard['panels']:
        if panel['type'] == 'text':
            continue
        assert panel['datasource']['uid'] in {'prometheus', 'loki'}, (uid, panel['title'])
        assert panel['targets'], (uid, panel['title'])
        for target in panel['targets']:
            if panel['datasource']['uid'] == 'loki':
                assert target['expr'].startswith('{cluster="dgx-spark", service="vllm"}'), target['expr']
                continue
            exprs.append(target['expr'])
            if panel['title'] == 'Inference probe serving':
                # The one panel not scraped from the DGX pair: the synthetic probe on the o11y
                # host, which o11y-fault-drill.yml reads back by this title during its fault.
                assert uid == 'inference-fleet-health'
                assert target['expr'] == 'max by (model_name) (inference_probe_success{job="receiver-host"})'
                continue
            assert 'job="dgx-spark-' in target['expr'], (uid, panel['title'])
            if 'vllm:' in target['expr']:
                assert 'model_name=~"$model_alias"' in target['expr'], (uid, panel['title'])
    for expr in exprs:
        for name in re.findall(r'vllm:[A-Za-z0-9_:]+', expr):
            assert name in vllm_names, (uid, name)
            used_vllm.add(name)
        for name in re.findall(r'\bnode_[A-Za-z0-9_]+', expr):
            assert name in node_names, (uid, name)
for family in ('vllm:time_to_first_token_seconds_bucket', 'vllm:e2e_request_latency_seconds_bucket',
               'vllm:num_requests_running', 'vllm:num_requests_waiting', 'vllm:kv_cache_usage_perc',
               'vllm:num_preemptions_total', 'vllm:request_time_per_output_token_seconds_bucket'):
    assert family in used_vllm, family
placement = json.loads(files['inference-placement-comparison'].read_text())
assert any('offset $compare_offset' in target['expr'] for panel in placement['panels'] for target in panel.get('targets', []))
PY
}

@test "o11y: inference alert groups render only with the DGX scrape and hold for at least 5m" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" "$REPO_ROOT/platform/tests/fixtures" <<'PY'
import json
import pathlib
import re
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
fixtures = pathlib.Path(sys.argv[2])
known = set()
for name in ('vllm-metric-names-506e66caa3ef.txt', 'node-exporter-metric-names-v1.12.1.txt'):
    known |= {line.strip() for line in (fixtures / name).read_text().splitlines() if line.strip() and not line.startswith('#')}


def seconds(value):
    return int(value[:-1]) * {'s': 1, 'm': 60, 'h': 3600}[value[-1]]


def own(groups):
    # The Loki-backed platform groups, the always-provisioned trace rule and the
    # alerting-health meta rule render regardless of the DGX scrape; tested separately.
    return [group for group in groups if group['name'] not in ('scheduled-jobs', 'internal-ca', 'agentgateway-traces', 'alerting-health')]


for scrape in (False, True):
    groups = own(yaml.safe_load(template.render(local_mode=False, o11y_alerts_enabled=True,
                                                o11y_expected_metrics_targets=[],
                                                dgx_spark_scrape_enabled=scrape))['groups'])
    names = [group['name'] for group in groups]
    if not scrape:
        assert names == ['service-telemetry'], names
assert names == ['service-telemetry', 'inference-failing', 'telemetry-missing', 'memory-thermal', 'benchmark-gate', 'kv-pool-trial', 'inference-recovery'], names

placeholder = 'inference_benchmark_gate_placeholder'
for enabled in (False, True):
    for canary in (None, 'o11y-fault-probe-' + 'b' * 12):
        values = dict(local_mode=False, o11y_alerts_enabled=enabled, o11y_expected_metrics_targets=[],
                      dgx_spark_scrape_enabled=True)
        if canary:
            values['o11y_alert_canary_service'] = canary
        groups = own(yaml.safe_load(template.render(**values))['groups'])
        rules = {group['name']: group['rules'] for group in groups[1:]}
        assert [rule['uid'] for rule in rules['inference-failing']] == ['inference_queue_stalled', 'inference_queue_depth_high']
        assert [rule['uid'] for rule in rules['telemetry-missing']] == ['inference_target_down', 'inference_vllm_metrics_absent']
        assert [rule['uid'] for rule in rules['memory-thermal']] == ['inference_node_memavailable_low', 'inference_node_memfree_low']
        assert [rule['uid'] for rule in rules['benchmark-gate']] == [placeholder]
        assert [rule['uid'] for rule in rules['kv-pool-trial']] == ['inference_kv_pool_trial_stop_line']
        assert [rule['uid'] for rule in rules['inference-recovery']] == ['inference_vllm_not_recovered']
        active = enabled and canary is None
        for rule in (rule for group in rules.values() for rule in group):
            assert rule['uid'].startswith('inference_') and not rule['uid'].startswith('o11y_')
            if rule['uid'] == 'inference_vllm_not_recovered':
                assert rule['for'] == '0s', rule['for']
            else:
                assert seconds(rule['for']) >= 300, (rule['uid'], rule['for'])
            assert rule['labels']['cluster'] == 'dgx-spark' and rule['labels']['environment'] == 'prod'
            assert rule['labels']['owner'] == 'platform-operations'
            assert rule['annotations']['runbook_url'] == 'https://github.com/uhstray-io/dgx-spark/blob/main/docs/VLLM-BRINGUP.md'
            assert rule['annotations']['dashboard_url'].startswith('/d/inference-')
            expr = rule['data'][0]['model']['expr']
            for name in re.findall(r'(?:vllm:|\bnode_)[A-Za-z0-9_:]+', expr):
                assert name in known, (rule['uid'], name)
            if rule['uid'] == placeholder:
                assert expr == 'vector(0)'
                assert rule['isPaused'] is True and 'notification_settings' not in rule
                continue
            assert rule['isPaused'] is (not active), rule['uid']
            assert ('notification_settings' in rule) is active, rule['uid']
            if active:
                assert rule['notification_settings']['receiver'] == 'agent-cloud-ops'
                assert rule['notification_settings']['group_by'] == ['service', 'environment', 'cluster', 'alertname']

memory = {rule['uid']: rule for rule in rules['memory-thermal']}
assert memory['inference_node_memavailable_low']['data'][0]['model']['expr'] == 'node_memory_MemAvailable_bytes{job="dgx-spark-node",cluster="dgx-spark"}'
assert memory['inference_node_memavailable_low']['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [536870912]}
assert memory['inference_node_memfree_low']['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [1073741824]}
kv_group = next(group for group in groups if group['name'] == 'kv-pool-trial')
assert kv_group['interval'] == '5m', kv_group['interval']
kv_rule = kv_group['rules'][0]
kv_inner = ('(sum(increase(vllm:num_preemptions_total{job="dgx-spark-vllm"}[1d])) > 0) or '
            '(max(max_over_time(vllm:kv_cache_usage_perc{job="dgx-spark-vllm"}[1d])) >= 0.90) or '
            '((sum(increase(vllm:prefix_cache_hits_total{job="dgx-spark-vllm"}[1d])) / '
            'sum(increase(vllm:prefix_cache_queries_total{job="dgx-spark-vllm"}[1d])) < 0.75) and '
            '(sum(increase(vllm:prompt_tokens_total{job="dgx-spark-vllm"}[1d])) >= 1e6))')
assert kv_rule['data'][0]['model']['expr'] == 'count(' + kv_inner + ')', kv_rule['data'][0]['model']['expr']
assert kv_rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
assert kv_rule['for'] == '15m', kv_rule['for']
assert kv_rule['labels']['severity'] == 'warning' and kv_rule['labels']['service'] == 'vllm', kv_rule['labels']
assert kv_rule['noDataState'] == 'OK', kv_rule['noDataState']
assert kv_rule['title'] == 'vLLM KV pool trial stop line reached', kv_rule['title']
stalled = rules['inference-failing'][0]['data'][0]['model']['expr']
assert 'vllm:num_requests_waiting{job="dgx-spark-vllm",cluster="dgx-spark"}' in stalled
assert 'rate(vllm:generation_tokens_total{job="dgx-spark-vllm",cluster="dgx-spark"}[5m])) == 0' in stalled
depth = rules['inference-failing'][1]
assert depth['data'][0]['model']['expr'] == 'sum by (model_name, node) (vllm:num_requests_waiting{job="dgx-spark-vllm",cluster="dgx-spark"})'
assert depth['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [6]}
assert depth['for'] == '10m' and depth['labels']['severity'] == 'warning'
assert depth['annotations']['dashboard_url'] == '/d/inference-latency-capacity'
deeper = own(yaml.safe_load(template.render(local_mode=False, o11y_alerts_enabled=True, o11y_expected_metrics_targets=[],
                                            dgx_spark_scrape_enabled=True,
                                            o11y_inference_queue_waiting_warn=12))['groups'])[1]['rules']
assert deeper[1]['uid'] == 'inference_queue_depth_high'
assert deeper[1]['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [12]}
assert deeper[0]['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
# The alert text follows the threshold in use: the override appears, the default does not.
assert '12' in deeper[1]['annotations']['summary'] and '12' in deeper[1]['annotations']['description']
assert 'over the configured threshold of 12 ' in deeper[1]['annotations']['description']
assert '6' not in deeper[1]['annotations']['summary'] + deeper[1]['annotations']['description']
assert 'More than 6 requests' in depth['annotations']['summary'] and 'threshold of 6 ' in depth['annotations']['description']
assert 'Every serving slot' not in depth['annotations']['description']
tuned = own(yaml.safe_load(template.render(local_mode=False, o11y_alerts_enabled=True, o11y_expected_metrics_targets=[],
                                           dgx_spark_scrape_enabled=True,
                                           o11y_dgx_spark_memfree_floor_bytes=2147483648))['groups'])[3]['rules']
assert tuned[1]['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [2147483648]}
local = own(yaml.safe_load(template.render(local_mode=True))['groups'])
assert [group['name'] for group in local] == ['service-telemetry']
PY
}

@test "o11y: turning the DGX scrape off withdraws every inference alert rule" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

# Grafana 11.4 provisioning keeps a rule whose group leaves the file, so the
# disabled render must delete each inference rule the enabled render creates.
env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
base = dict(local_mode=False, o11y_alerts_enabled=True, o11y_expected_metrics_targets=[])

enabled = yaml.safe_load(template.render(**base, dgx_spark_scrape_enabled=True, o11y_inference_probe_enabled=True))
created = [rule['uid'] for group in enabled['groups'] for rule in group['rules']
           if rule['uid'].startswith('inference_')]
assert created, 'enabled render carries no inference rules'
assert sorted(entry['uid'] for entry in enabled['deleteRules']) == sorted([
    'o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing',
    'o11y_backup_storage_use_warning', 'o11y_backup_storage_use_critical', 'o11y_proxmox_storage_metrics_absent',
    'o11y_proxmox_backup_job_failed', 'o11y_proxmox_backup_results_absent',
]), enabled.get('deleteRules')

for values in (dict(base, dgx_spark_scrape_enabled=False), dict(base), dict(local_mode=True)):
    disabled = yaml.safe_load(template.render(**values))
    assert [group['name'] for group in disabled['groups']
            if group['name'] not in ('scheduled-jobs', 'internal-ca')] == ['service-telemetry', 'alerting-health', 'agentgateway-traces'], values
    assert all(not rule['uid'].startswith('inference_')
               for group in disabled['groups'] for rule in group['rules']), values
    assert sorted(entry['uid'] for entry in disabled['deleteRules']) == sorted(
        created + ['o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing',
                   'o11y_backup_storage_use_warning', 'o11y_backup_storage_use_critical',
                   'o11y_proxmox_storage_metrics_absent', 'o11y_proxmox_backup_job_failed',
                   'o11y_proxmox_backup_results_absent']), disabled['deleteRules']
    assert all(entry['orgId'] == 1 for entry in disabled['deleteRules'])
PY
}

@test "o11y: gateway span-to-Loki lines render only when inventory enables them" {
  python3 - "$DEPLOY_DIR" <<'PY'
import json
import pathlib
import re
import sys

from jinja2 import Environment, StrictUndefined

deploy = pathlib.Path(sys.argv[1])
env = Environment(undefined=StrictUndefined)
env.filters['to_json'] = json.dumps
env.filters['bool'] = bool
template = env.from_string((deploy / 'templates/config.alloy.j2').read_text())
base = dict(o11y_cluster='test-cluster', _o11y_forbidden_metric_label_names_regex='(?i)(request)')

for values in (base, dict(base, o11y_gateway_span_logs_enabled=False)):
    off = template.render(**values)
    assert 'spanlogs' not in off and 'gateway_span_logs' not in off
    assert 'traces = [otelcol.processor.batch.traces.input]\n' in off

on = template.render(**base, o11y_gateway_span_logs_enabled=True)
assert 'traces = [otelcol.processor.batch.traces.input, otelcol.connector.spanlogs.gateway.input]' in on
block = on.split('otelcol.connector.spanlogs "gateway" {', 1)[1].split('\n}\n', 1)[0]
assert 'spans = true' in block
# Span attributes would copy request detail into an unindexed-but-retained log line.
assert 'span_attributes' not in block and 'process_attributes' not in block
assert 'logs = [otelcol.processor.attributes.gateway_span_logs.input]' in block
spans = on.split('otelcol.processor.attributes "gateway_span_logs" {', 1)[1].split('\n}\n', 1)[0]
flat = re.sub(r'[ \t]+', ' ', spans)
assert 'value = "span"' in flat and 'value = "service,signal"' in flat
assert 'logs = [otelcol.exporter.loki.gateway.input]' in spans
assert 'endpoint = "tempo:4317"' in on

client = json.loads((deploy / 'config/grafana/dashboards/agentgateway-client-view.json').read_text())
queries = [t['expr'] for p in client['panels'] for t in p['targets']]
assert any('agentgateway_gen_ai_server_request_duration_bucket{job="agentgateway", identity=~"$identity"}' in q for q in queries)
latency = json.loads((deploy / 'config/grafana/dashboards/inference-latency-capacity.json').read_text())
assert any(link['url'] == '/d/agentgateway-client-view' for link in latency['links'])
PY
}

@test "o11y: scheduled-job silent and internal-CA expiry rules render for every rollout state" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

# Change production-internal-ca task 6.4 (design decision 10). The line schema these
# selectors match is the o11y README's "Scheduled jobs and internal CA expiry".
env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
LOKI_GROUPS = ('scheduled-jobs', 'internal-ca')


def render(**values):
    text = template.render(**values)
    assert text.count('\ndeleteRules:') <= 1, 'two deleteRules keys: YAML keeps only the last'
    return yaml.safe_load(text)


def loki_rules(doc):
    return {rule['uid']: rule for group in doc['groups'] if group['name'] in LOKI_GROUPS
            for rule in group['rules']}


default = render(local_mode=False, o11y_alerts_enabled=True, o11y_expected_metrics_targets=[])
assert [group['name'] for group in default['groups']] == ['service-telemetry', 'alerting-health', 'agentgateway-traces', 'scheduled-jobs', 'internal-ca']
assert all(group['interval'] == '5m' for group in default['groups'] if group['name'] in LOKI_GROUPS)
rules = loki_rules(default)
assert list(rules) == ['o11y_scheduled_job_silent', 'o11y_internal_ca_leaf_expiring',
                       'o11y_internal_ca_intermediate_expiring']
# The Proxmox backup storage and backup job rules are off here, so their five tombstones are the only deleteRules left.
assert sorted(entry['uid'] for entry in render(local_mode=False, o11y_alerts_enabled=True,
                                               o11y_expected_metrics_targets=[], dgx_spark_scrape_enabled=True,
                                               o11y_inference_probe_enabled=True,
                                               _o11y_availability={'enabled': True, 'targets': [
                                                   {'target_id': 'service:alpha', 'service_identity': 'alpha',
                                                    'environment': 'prod', 'cluster': 'test-cluster', 'freshness_seconds': 600}
                                               ]})['deleteRules']) == sorted([
    'o11y_backup_storage_use_warning', 'o11y_backup_storage_use_critical', 'o11y_proxmox_storage_metrics_absent',
    'o11y_proxmox_backup_job_failed', 'o11y_proxmox_backup_results_absent',
])

silent = rules['o11y_scheduled_job_silent']
assert silent['title'] == 'Scheduled job silent'
assert silent['data'][0]['model']['expr'] == (
    'absent_over_time({job="renew-internal-certs", kind="run", status="success"}[36h])')
assert silent['data'][0]['relativeTimeRange'] == {'from': 36 * 3600, 'to': 0}
assert silent['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0.5]}
assert silent['labels']['service'] == '{{ $$labels.job }}'

leaf = rules['o11y_internal_ca_leaf_expiring']
intermediate = rules['o11y_internal_ca_intermediate_expiring']
for rule, role, seconds_left, severity in ((leaf, 'leaf', 7 * 86400, 'critical'),
                                           (intermediate, 'intermediate', 90 * 86400, 'warning')):
    assert rule['data'][0]['model']['expr'] == (
        f'last_over_time({{job="renew-internal-certs", kind="cert", role="{role}"}} '
        '| json remaining_seconds="remaining_seconds" | unwrap remaining_seconds | __error__="" [2d])')
    assert rule['data'][0]['relativeTimeRange'] == {'from': 2 * 86400, 'to': 0}
    assert rule['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'lt', 'params': [seconds_left]}
    assert rule['labels']['severity'] == severity and rule['labels']['service'] == 'step-ca'

for rule in rules.values():
    query = rule['data'][0]
    assert query['datasourceUid'] == 'loki' and query['model']['queryType'] == 'instant'
    assert rule['condition'] == 'B' and rule['data'][1]['datasourceUid'] == '__expr__'
    assert rule['noDataState'] == 'OK' and rule['execErrState'] == 'KeepLast'
    assert rule['for'] == '5m' and rule['labels']['owner'] == 'platform-operations'

# Active and routed exactly when alerts are enabled and no canary is running, in local
# and production alike, so the deploy readback (every o11y_ rule active) holds.
canary = 'o11y-fault-probe-' + 'c' * 12
for local in (False, True):
    for enabled in (False, True):
        for probe in (None, canary):
            values = dict(local_mode=local, o11y_alerts_enabled=enabled)
            if probe:
                values['o11y_alert_canary_service'] = probe
            active = enabled and probe is None
            for uid, rule in loki_rules(render(**values)).items():
                assert uid.startswith('o11y_')
                assert rule['isPaused'] is (not active), (uid, values)
                assert ('notification_settings' in rule) is active, (uid, values)
                if active:
                    assert rule['notification_settings'] == {
                        'receiver': 'agent-cloud-ops',
                        'group_by': ['service', 'environment', 'cluster', 'alertname'],
                        'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h'}

# A declared list is ONE rule over every job, each with its own silence; the query
# range covers the longest.
jobs = [{'job': 'renew-internal-certs', 'max_silence_hours': 36},
        {'job': 'inference-personal-keys', 'max_silence_hours': 2}]
listed = loki_rules(render(local_mode=False, o11y_scheduled_jobs=jobs))
assert [uid for uid in listed if uid == 'o11y_scheduled_job_silent'] == ['o11y_scheduled_job_silent']
assert listed['o11y_scheduled_job_silent']['data'][0]['model']['expr'] == (
    'absent_over_time({job="renew-internal-certs", kind="run", status="success"}[36h]) or '
    'absent_over_time({job="inference-personal-keys", kind="run", status="success"}[2h])')
assert listed['o11y_scheduled_job_silent']['data'][0]['relativeTimeRange'] == {'from': 36 * 3600, 'to': 0}

# An empty declaration withdraws the rule through the file's single deleteRules key,
# alongside the inference rules when the scrape is off.
inference = ['inference_queue_stalled', 'inference_queue_depth_high', 'inference_target_down', 'inference_vllm_metrics_absent',
             'inference_node_memavailable_low', 'inference_node_memfree_low',
             'inference_benchmark_gate_placeholder', 'inference_kv_pool_trial_stop_line', 'inference_vllm_not_recovered']
probe = ['inference_probe_failing', 'inference_probe_stale']
availability = ['o11y_endpoint_probe_failed', 'o11y_endpoint_probe_missing']
storage = ['o11y_backup_storage_use_warning', 'o11y_backup_storage_use_critical', 'o11y_proxmox_storage_metrics_absent',
           'o11y_proxmox_backup_job_failed', 'o11y_proxmox_backup_results_absent']
for scrape, deleted in ((True, probe + availability + ['o11y_scheduled_job_silent'] + storage),
                        (False, inference + probe + availability + ['o11y_scheduled_job_silent'] + storage)):
    empty = render(local_mode=False, o11y_scheduled_jobs=[], o11y_expected_metrics_targets=[],
                   dgx_spark_scrape_enabled=scrape)
    assert 'scheduled-jobs' not in [group['name'] for group in empty['groups']]
    assert 'o11y_scheduled_job_silent' not in loki_rules(empty)
    assert empty['deleteRules'] == [{'orgId': 1, 'uid': uid} for uid in deleted], empty['deleteRules']
PY
}

@test "o11y: the README documents the Loki line schema the CA and silent-job rules select" {
  python3 - "$DEPLOY_DIR/README.md" "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import re
import sys

readme = open(sys.argv[1], encoding='utf-8').read()
template = open(sys.argv[2], encoding='utf-8').read()
section = readme.split('## Scheduled jobs and internal CA expiry', 1)[1].split('\n## ', 1)[0]
# Every label a rule selects on, and the one body field it unwraps, is in the schema.
for name in ('job', 'kind', 'status', 'role', 'host', 'leaf', 'remaining_seconds', 'not_after',
             'o11y_scheduled_jobs', 'max_silence_hours'):
    assert f'`{name}`' in section, name
assert '`platform/playbooks/tasks/push-loki-lines.yml`' in section
selected = set(re.findall(r'\{job="[^"]+", ((?:[a-z_]+="[^"]+"(?:, )?)+)\}', template.replace('\\"', '"')))
labels = {pair.split('=')[0] for group in selected for pair in group.split(', ')}
assert labels == {'kind', 'status', 'role'}, labels
for label in labels:
    assert f'`{label}`' in section, label
PY
}

@test "o11y: rule labels survive Grafana provisioning's environment interpolation" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import re
import sys

import yaml
from jinja2 import Environment, StrictUndefined

# Grafana v11.4.0 runs rule LABELS through interpolation (rules_types.go: Labels.Value())
# but stores annotations and query models raw. values.go interpolateValue splits on "$$",
# runs os.ExpandEnv on each part and joins the parts with "$"; an unset variable expands
# to "". Mirror that so a label template is checked as Grafana will store it.
def grafana_interpolate(value, environ={}):
    expand = lambda part: re.sub(r'\$(\{([^}]*)\}|[A-Za-z0-9_]+)',
                                 lambda m: environ.get(m.group(2) or m.group(1), ''), part)
    return '$'.join(expand(part) for part in value.split('$$'))


env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
assert grafana_interpolate('{{ $labels.job }}') == '{{ .job }}'
assert grafana_interpolate('{{ $$labels.job }}') == '{{ $labels.job }}'
for values in (dict(local_mode=False, o11y_alerts_enabled=True, dgx_spark_scrape_enabled=True),
               dict(local_mode=True, o11y_alerts_enabled=True),
               dict(local_mode=False, o11y_scheduled_jobs=[{'job': 'a', 'max_silence_hours': 1}]),
               dict(local_mode=False, o11y_alerts_enabled=True,
                    o11y_expected_metrics_targets_reviewed=True,
                    o11y_expected_metrics_targets=[{'uid': 'o11y_missing_api', 'job': 'api',
                      'instance': 'api:9100', 'service': 'api/service', 'environment': 'prod',
                      'cluster': 'prod-west'}],
                    _o11y_expected_target_mode='grouped',
                    _o11y_expected_target_groups=[{'uid': 'o11y_missing_g' + 'a' * 26,
                      'service': 'api/service', 'environment': 'prod', 'cluster': 'prod-west',
                      'expr': 'absent_over_time(up{job="api",instance="api:9100",service="api/service",'
                              'cluster="prod-west",environment="prod"}[5m])'}])):
    doc = yaml.safe_load(template.render(**values))
    for rule in (rule for group in doc['groups'] for rule in group['rules']):
        for key, value in rule['labels'].items():
            stored = grafana_interpolate(str(value))
            assert stored == str(value).replace('$$', '$'), (rule['uid'], key, value, stored)
silent = next(rule for group in yaml.safe_load(template.render(local_mode=False))['groups']
              for rule in group['rules'] if rule['uid'] == 'o11y_scheduled_job_silent')
assert grafana_interpolate(silent['labels']['service']) == '{{ $labels.job }}'
grouped = next(rule for group in yaml.safe_load(template.render(
    local_mode=False, o11y_alerts_enabled=True, o11y_expected_metrics_targets_reviewed=True,
    o11y_expected_metrics_targets=[{'uid': 'o11y_missing_api', 'job': 'api', 'instance': 'api:9100',
      'service': 'api/service', 'environment': 'prod', 'cluster': 'prod-west'}],
    _o11y_expected_target_mode='grouped',
    _o11y_expected_target_groups=[{'uid': 'o11y_missing_g' + 'a' * 26, 'service': 'api/service',
      'environment': 'prod', 'cluster': 'prod-west',
      'expr': 'absent_over_time(up{job="api",instance="api:9100",service="api/service",'
              'cluster="prod-west",environment="prod"}[5m])'}],
))['groups'] for rule in group['rules'] if rule['uid'].startswith('o11y_missing_g'))
assert grafana_interpolate(grouped['labels']['job']) == '{{ $labels.job }}'
assert grafana_interpolate(grouped['labels']['instance']) == '{{ $labels.instance }}'
PY
}

@test "o11y: synthetic probe alert rules follow the probe flag and read what the probe writes" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" "$DEPLOY_DIR/probe/inference-probe.sh" "$REPO_ROOT/platform/tests/fixtures" <<'PY'
import json
import pathlib
import re
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
written = set(re.findall(r'^#\s+(inference_probe_[a-z_]+)\{model_name\}', open(sys.argv[2], encoding='utf-8').read(), re.M))
assert written == {'inference_probe_success', 'inference_probe_latency_seconds',
                   'inference_probe_last_run_timestamp_seconds'}, written
vllm = {line.strip() for line in (pathlib.Path(sys.argv[3]) / 'vllm-metric-names-506e66caa3ef.txt').read_text().splitlines()
        if line.strip() and not line.startswith('#')}
probe = ['inference_probe_failing', 'inference_probe_stale']


def rules(**values):
    doc = yaml.safe_load(template.render(local_mode=False, o11y_expected_metrics_targets=[], **values))
    return doc, {rule['uid']: (group['name'], rule) for group in doc['groups'] for rule in group['rules']}


for scrape in (False, True):
    for enabled in (False, True):
        doc, found = rules(o11y_alerts_enabled=enabled, dgx_spark_scrape_enabled=scrape, o11y_inference_probe_enabled=True)
        assert [uid for uid in found if uid in probe] == probe, found.keys()
        assert not any(entry['uid'] in probe for entry in doc.get('deleteRules', []))
        for uid in probe:
            group, rule = found[uid]
            assert group == 'inference-failing', (uid, group)
            assert int(rule['for'][:-1]) >= 5 and rule['for'].endswith('m'), rule['for']
            expr = rule['data'][0]['model']['expr']
            assert '{job="receiver-host"}' in expr and 'by (model_name)' in expr, expr
            assert set(re.findall(r'inference_probe_[a-z_]+', expr)) <= written, expr
            assert rule['isPaused'] is (not enabled)
            assert ('notification_settings' in rule) is enabled
            if enabled:
                assert rule['notification_settings']['receiver'] == 'agent-cloud-ops'
        failing, stale = found['inference_probe_failing'][1], found['inference_probe_stale'][1]
        assert failing['data'][3]['refId'] == 'D' and failing['data'][3]['model']['expression'] == 'C'
        assert failing['data'][3]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0.5]}
        assert stale['data'][0]['model']['expr'].startswith('time() - ')
        assert stale['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [900]}
        # A stopped timer leaves the last success value standing; only no-data alerting sees it.
        assert stale['noDataState'] == 'Alerting' and failing['noDataState'] == 'OK'

    doc, found = rules(o11y_alerts_enabled=True, dgx_spark_scrape_enabled=scrape)
    assert not any(uid in probe for uid in found)
    assert [entry['uid'] for entry in doc['deleteRules'] if entry['uid'] in probe] == probe

# Every vllm: name any rendered rule selects is in the recorded metric list.
_, found = rules(o11y_alerts_enabled=True, dgx_spark_scrape_enabled=True, o11y_inference_probe_enabled=True)
missing = found['inference_vllm_metrics_absent'][1]
assert missing['data'][0]['model']['expr'] == 'absent(vllm:num_requests_running{job="dgx-spark-vllm",cluster="dgx-spark"})'
assert found['inference_target_down'][1]['data'][0]['model']['expr'] == '(up{cluster="dgx-spark",job!="dgx-spark-vllm"} < bool 0.5) or 2 * (up{cluster="dgx-spark",job="dgx-spark-vllm"} < bool 0.5)'
for uid, (_, rule) in found.items():
    for name in re.findall(r'vllm:[A-Za-z0-9_:]+', rule['data'][0]['model']['expr']):
        assert name in vllm, (uid, name)
PY
}

@test "o11y: DGX vLLM recovery alert and planned-hold suppression" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())

LIFECYCLE = '{service="vllm",node="spark-1"} | json | _SYSTEMD_UNIT="vllm-lifecycle.service" | line_format "{{.MESSAGE}}" | json'
MAINT = 'sum(count_over_time(' + LIFECYCLE + ' | state="INHIBITED" and reason="maintenance_owned" [2m]))'
BUSY = 'sum(count_over_time(' + LIFECYCLE + ' | state="UNKNOWN" and reason="busy" [2m]))'
# A hold is any maintenance_owned line, or at least 4 busy lines, in 2 minutes (decision 24).
HOLD = '(' + MAINT + ' or vector(0)) + ((' + BUSY + ' > 3) or vector(0))'
HOLD_NOW = '((' + MAINT + ' > 0) or (' + BUSY + ' > 3))'
OPERATOR = '(sum(count_over_time(' + LIFECYCLE + ' | state="OPERATOR_REQUIRED" [2m])) > 0)'
PEER = ('(((sum(count_over_time(' + LIFECYCLE + ' | state="WAITING_PEER" [2m])) > 0) and (sum(count_over_time('
        + LIFECYCLE + ' | state="WAITING_PEER" [2m] offset 8m)) > 0)) unless (sum(count_over_time('
        + LIFECYCLE + ' | state!="" | state!="WAITING_PEER" [10m])) > 0))')
STUCK = ('(((sum(count_over_time(' + LIFECYCLE + ' | state!="" [2m] offset 43m)) > 0) unless (sum(count_over_time('
         + LIFECYCLE + ' | state=~"SERVING|DEGRADED" [45m])) > 0)) unless (sum(count_over_time('
         + LIFECYCLE + ' | state="INHIBITED" and reason="maintenance_owned" [45m])) > 0))')
NOT_BACK = '((' + OPERATOR + ' or ' + PEER + ') or ' + STUCK + ') unless ' + HOLD_NOW


def render(**values):
    base = dict(local_mode=False, o11y_expected_metrics_targets=[], dgx_spark_scrape_enabled=True,
                o11y_inference_probe_enabled=True, o11y_alerts_enabled=True, dgx_spark_head_name='spark-1')
    base.update(values)
    doc = yaml.safe_load(template.render(**base))
    return doc, {rule['uid']: rule for group in doc['groups'] for rule in group['rules']}


doc, found = render()
new = found['inference_vllm_not_recovered']
assert new['condition'] == 'B', new['condition']
assert new['for'] == '0s', new['for']
assert new['noDataState'] == 'OK', new['noDataState']
assert new['data'][0]['datasourceUid'] == 'loki', new['data'][0]
assert new['data'][0]['model']['queryType'] == 'instant', new['data'][0]['model']
assert new['data'][0]['relativeTimeRange'] == {'from': 2700, 'to': 0}, new['data'][0]['relativeTimeRange']
expr = new['data'][0]['model']['expr']
for part in ['node="spark-1"', '_SYSTEMD_UNIT="vllm-lifecycle.service"', 'line_format "{{.MESSAGE}}"',
             'state="OPERATOR_REQUIRED" [2m]', 'state="WAITING_PEER" [2m])', 'state="WAITING_PEER" [2m] offset 8m',
             'state!="" | state!="WAITING_PEER" [10m]', 'state!="" [2m] offset 43m',
             'state=~"SERVING|DEGRADED" [45m]',
             'state="INHIBITED" and reason="maintenance_owned" [45m]',
             'state="INHIBITED" and reason="maintenance_owned" [2m])) > 0)',
             'state="UNKNOWN" and reason="busy" [2m])) > 3)']:
    assert part in expr, (part, expr)
# The 45-minute grace counts maintenance_owned only, never busy (decision 24).
assert 'reason="busy" [45m]' not in expr, expr
assert expr.count(' unless ') == 4, expr
# One set intersection (the waiting-peer branch); the other three ' and ' sit inside the hold label filters.
assert expr.count(') > 0) and (sum') == 1, expr
assert expr.count(' and ') == 4, expr
assert expr == NOT_BACK, expr
assert new['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
assert new['annotations']['dashboard_url'] == '/d/inference-fleet-health'

# Each window and the node follow the inventory knobs; the default windows must not survive.
_, over = render(o11y_dgx_spark_lifecycle_node='spark-9', o11y_dgx_spark_recovery_minutes=30,
                 o11y_dgx_spark_waiting_peer_minutes=15)
moved = over['inference_vllm_not_recovered']
moved_expr = moved['data'][0]['model']['expr']
for part in ['node="spark-9"', 'offset 28m', 'offset 13m', '[15m]']:
    assert part in moved_expr, (part, moved_expr)
assert moved_expr.count('[30m]') == 2, moved_expr
for part in ['[45m]', 'offset 43m', 'offset 8m', '[10m]', 'node="spark-1"']:
    assert part not in moved_expr, (part, moved_expr)

# Without the knob the node is the DGX head node; the template names no instance host.
_, head = render(dgx_spark_head_name='spark-7')
assert 'node="spark-7"' in head['inference_vllm_not_recovered']['data'][0]['model']['expr']
assert 'node="spark-7"' in head['inference_vllm_metrics_absent']['data'][1]['model']['expr']
assert 'spark-1' not in open(sys.argv[1], encoding='utf-8').read()
assert moved['data'][0]['relativeTimeRange'] == {'from': 1800, 'to': 0}, moved['data'][0]['relativeTimeRange']
assert '30 minutes' in moved['annotations']['summary'] and '15 minutes' in moved['annotations']['summary']

# The three held rules run the hold query, then combine it with their own math under condition D.
held = {
    'inference_probe_failing': '($A < 0.5) && ($H == 0)',
    'inference_vllm_metrics_absent': '($A > 0.5) && ($H == 0)',
    'inference_target_down': '($A > 0.5) && !(($A > 1.5) && ($H > 0))',
}
for uid, math in held.items():
    rule = found[uid]
    assert rule['condition'] == 'D', (uid, rule['condition'])
    assert [row['refId'] for row in rule['data']] == ['A', 'H', 'C', 'D'], uid
    hold = rule['data'][1]
    assert hold['datasourceUid'] == 'loki' and hold['relativeTimeRange'] == {'from': 120, 'to': 0}, uid
    assert hold['model']['queryType'] == 'instant', (uid, hold['model'])
    assert hold['model']['expr'] == HOLD and hold['model']['expr'].endswith('or vector(0))'), (uid, hold['model']['expr'])
    for part in ['state="INHIBITED" and reason="maintenance_owned" [2m])) or vector(0))',
                 'state="UNKNOWN" and reason="busy" [2m])) > 3) or vector(0))']:
        assert part in hold['model']['expr'], (uid, part)
    maths = rule['data'][2]['model']
    assert maths['type'] == 'math' and maths['expression'] == math, (uid, maths)
    threshold = rule['data'][3]['model']
    assert threshold['type'] == 'threshold' and threshold['expression'] == 'C', (uid, threshold)
    assert threshold['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0.5]}, uid

# Unheld rules keep the single-query shape.
for uid in ['inference_queue_stalled', 'inference_queue_depth_high', 'inference_node_memavailable_low',
            'inference_node_memfree_low', 'inference_kv_pool_trial_stop_line', 'inference_probe_stale']:
    assert found[uid]['condition'] == 'B' and len(found[uid]['data']) == 2, uid

# Pause and withdrawal follow the switches that govern the whole file.
_, off = render(o11y_alerts_enabled=False)
assert off['inference_vllm_not_recovered']['isPaused'] is True
assert 'notification_settings' not in off['inference_vllm_not_recovered']
doc_off, found_off = render(dgx_spark_scrape_enabled=False)
assert 'inference_vllm_not_recovered' not in found_off
assert 'inference_vllm_not_recovered' in [entry['uid'] for entry in doc_off['deleteRules']]
PY
}

@test "o11y: the deploy refuses DGX recovery windows of 2 minutes or less, or not whole minutes" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import re
import sys

import yaml
from jinja2 import Environment

NAME = 'Require whole-minute DGX vLLM recovery windows longer than the 2-minute query window'
tasks = [task for play in yaml.safe_load(open(sys.argv[1], encoding='utf-8')) for task in play.get('tasks', [])]
task = next(task for task in tasks if task.get('name') == NAME)
assert task['when'] == 'dgx_spark_scrape_enabled | default(false) | bool', task['when']
env = Environment()
env.tests['match'] = lambda value, pattern: re.match(pattern, value) is not None
checks = [env.compile_expression(line) for line in task['ansible.builtin.assert']['that']]


def passes(**values):
    return all(check(**values) for check in checks)


assert passes()
assert passes(o11y_dgx_spark_recovery_minutes=30, o11y_dgx_spark_waiting_peer_minutes='3')
for bad in [2, 0, -5, '30m', 'x', 2.5, 30.5]:
    assert not passes(o11y_dgx_spark_recovery_minutes=bad), bad
    assert not passes(o11y_dgx_spark_waiting_peer_minutes=bad), bad
PY
}

@test "o11y: every rendered alert key is one Grafana's rule provisioning reads" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys

import yaml
from jinja2 import Environment, StrictUndefined

# Grafana v11.4.0 pkg/services/provisioning/alerting/rules_types.go: AlertRuleGroupV1
# (lines 27-33), AlertRuleV1 (64-80), QueryV1 (162-168), NotificationSettingsV1 (199-206).
# The YAML decoder drops an unknown key silently: the error-state key is execErrState
# (line 73); executionErrorState is ignored and the rule falls back to the default.
GROUP = {'orgId', 'name', 'folder', 'interval', 'rules'}
RULE = {'uid', 'title', 'condition', 'data', 'dasboardUid', 'dashboardUid', 'panelId', 'noDataState',
        'execErrState', 'for', 'annotations', 'labels', 'isPaused', 'notification_settings', 'record'}
QUERY = {'refId', 'queryType', 'relativeTimeRange', 'datasourceUid', 'model'}
NOTIFY = {'receiver', 'group_by', 'group_wait', 'group_interval', 'repeat_interval', 'mute_time_intervals'}

env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
template = env.from_string(open(sys.argv[1], encoding='utf-8').read())
seen = 0
for values in (dict(local_mode=True), dict(local_mode=True, o11y_alerts_enabled=True),
               dict(local_mode=False, o11y_alerts_enabled=True, dgx_spark_scrape_enabled=True,
                    o11y_inference_probe_enabled=True,
                    o11y_expected_metrics_targets=[{'uid': 'o11y_missing_x', 'service': 'x/y', 'instance': 'x:1'}])):
    for group in yaml.safe_load(template.render(**values))['groups']:
        assert set(group) <= GROUP, (group['name'], set(group) - GROUP)
        for rule in group['rules']:
            seen += 1
            assert set(rule) <= RULE, (rule['uid'], set(rule) - RULE)
            assert rule['execErrState'] == ('Alerting' if rule['uid'] == 'o11y_alert_evaluations_failing' else 'KeepLast') and 'executionErrorState' not in rule, rule['uid']
            assert rule['noDataState'] in ('OK', 'Alerting', 'NoData'), rule['uid']
            for query in rule['data']:
                assert set(query) <= QUERY, (rule['uid'], set(query) - QUERY)
            assert set(rule.get('notification_settings', {})) <= NOTIFY, rule['uid']
assert seen > 10, seen
PY
}

# ---- deploy.sh candidate-gate category line ------------------------------------------------
# Runs the real deploy.sh from a copy of its tree. The copy has a stub common.sh and a fake
# namespace helper that refuses at one call site: pre (before the first start), start (the
# final pre-start check) or post (after apply). The refusal prints valid category JSON plus a
# SENTINEL_DETAIL field, and exits with the given status. The category line must be the only
# helper-derived text the deploy prints.
o11y_gate_run() {
  local site="$1" reason="$2" rc="$3"
  local tree="$BATS_TEST_TMPDIR/gate"
  local dep="$tree/platform/services/o11y/deployment"
  mkdir -p "$dep" "$tree/platform/lib" "$tree/platform/playbooks/files"
  cp "$DEPLOY_DIR/deploy.sh" "$dep/deploy.sh"
  : > "$dep/.env"
  : > "$tree/source.json"
  cat > "$tree/platform/lib/common.sh" <<'SH'
info() { printf '%s\n' "$*"; }
error() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
detect_runtime() { CONTAINER_ENGINE=podman; }
compose() { :; }
compose_up_if_changed() { if declare -F compose_staged_up >/dev/null; then compose_staged_up; fi; }
wait_for_healthy() { :; }
SH
  cat > "$tree/platform/playbooks/files/summarize-o11y-scrape-baseline.py" <<'PY'
import json
import os
import sys

if sys.argv[1:2] == ["--verify-availability-source"]:
    print(json.dumps({"status": "observed", "source": "alloy", "container_identity_sha256": "a" * 64}))
    sys.exit(0)
if os.environ.get("O11Y_AVAILABILITY_FINAL_START") == "true":
    site = "start"
elif "O11Y_EXPECTED_NAMESPACE_SNAPSHOT_SHA256" in os.environ:
    site = "post"
else:
    site = "pre"
if site == os.environ.get("FAKE_FAIL"):
    print(json.dumps({"status": "unverified", "reason": os.environ["FAKE_REASON"],
                      "detail": "SENTINEL_DETAIL_456"}))
    sys.exit(int(os.environ["FAKE_RC"]))
print(json.dumps({"status": "isolated", "reason": "distinct_kernel_namespaces"}))
sys.exit(0)
PY
  run env -i PATH="$PATH" HOME="$HOME" \
    FAKE_FAIL="$site" FAKE_REASON="$reason" FAKE_RC="$rc" \
    O11Y_AVAILABILITY_ENABLED=true O11Y_AVAILABILITY_SOURCE_FILE="$tree/source.json" \
    bash "$dep/deploy.sh" --no-pull
}

@test "o11y deploy gate: a pre-start candidate refusal prints its fixed category line" {
  o11y_gate_run pre namespace_candidate_pod 2
  [ "$status" -eq 1 ]
  assert_contains "$output" "Availability gate category: namespace_candidate_pod"
  # The category line comes before the error it explains.
  local category_line error_line
  category_line=$(printf '%s\n' "$output" | grep -n "Availability gate category:" | head -1 | cut -d: -f1)
  error_line=$(printf '%s\n' "$output" | grep -n "Availability refused because" | head -1 | cut -d: -f1)
  [ -n "$category_line" ]
  [ -n "$error_line" ]
  [ "$category_line" -lt "$error_line" ]
}

@test "o11y deploy gate: a helper that exits 1 is namespace_helper_failed even when its JSON names a category" {
  o11y_gate_run pre namespace_candidate_pod 1
  [ "$status" -eq 1 ]
  assert_contains "$output" "Availability gate category: namespace_helper_failed"
  refute_contains "$output" "namespace_candidate_pod"
}

@test "o11y deploy gate: an unusable reason prints namespace_unverified and no raw helper text" {
  o11y_gate_run pre SENTINEL_ID_123 2
  [ "$status" -eq 1 ]
  assert_contains "$output" "Availability gate category: namespace_unverified"
  refute_contains "$output" "SENTINEL_ID_123"
  refute_contains "$output" "SENTINEL_DETAIL_456"
}

@test "o11y deploy gate: the final pre-start check prints its category before the lifecycle apply" {
  o11y_gate_run start namespace_candidate_alloy_spec 2
  [ "$status" -eq 1 ]
  assert_contains "$output" "Availability gate category: namespace_candidate_alloy_spec"
  refute_contains "$output" "lifecycle complete"
}

@test "o11y deploy gate: the post-apply check prints its category and keeps the running stack" {
  o11y_gate_run post namespace_candidate_project 2
  [ "$status" -eq 1 ]
  assert_contains "$output" "Availability gate category: namespace_candidate_project"
  assert_contains "$output" "running stack is preserved"
}

@test "o11y deploy gate: a clean enabled run prints no category line" {
  o11y_gate_run none none 0
  [ "$status" -eq 0 ]
  refute_contains "$output" "Availability gate category"
  assert_contains "$output" "o11y container lifecycle complete"
}

@test "o11y: Proxmox metric listener renders only when enabled, keeping only the storage gauges" {
  python3 - "$DEPLOY_DIR/templates/config.alloy.j2" <<'PY'
import json
import re
import sys
from jinja2 import Environment, StrictUndefined

template = open(sys.argv[1], encoding='utf-8').read()
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
prod = {'local_mode': False, 'o11y_cluster': 'prod-west', 'o11y_environment': 'prod',
        '_o11y_forbidden_metric_label_names_regex': 'x'}
off = env.from_string(template).render(**prod, o11y_backup_storages=['ds1.alpha', 'ds2'])
assert 'otelcol.receiver.otlp "proxmox"' not in off and 'proxmox_storage' not in off
assert 'memory_limiter "proxmox"' not in off
assert 'prometheus.remote_write "local"' not in off

on = env.from_string(template).render(**prod, o11y_otlp_http_tls_enabled=True, o11y_backup_storages=['ds1.alpha', 'ds2'])
block = re.search(r'otelcol\.receiver\.otlp "proxmox" \{.*?\n\}', on, re.S).group()
assert 'endpoint = "0.0.0.0:4319"' in block
assert 'cert_file = "/certs/otlp-http-server/current/cert.pem"' in block
assert 'key_file = "/certs/otlp-http-server/current/key.pem"' in block
assert 'reload_interval = "1m"' in block
assert 'max_request_body_size = "10MiB"' in block
assert 'client_ca_file' not in block
assert 'metrics = [otelcol.processor.memory_limiter.proxmox.input]' in block
assert 'logs = [otelcol.processor.memory_limiter.proxmox.input]' in block
assert 'traces' not in block
limiter = re.search(r'otelcol\.processor\.memory_limiter "proxmox" \{.*?\n\}', on, re.S).group()
conformance_limiter = re.search(r'otelcol\.processor\.memory_limiter "conformance" \{.*?\n\}', on, re.S).group()
assert 'check_interval = "1s"' in limiter and 'limit = "384MiB"' in limiter and 'spike_limit = "64MiB"' in limiter
assert 'metrics = [otelcol.exporter.prometheus.proxmox.input]' in limiter
assert 'logs = [otelcol.processor.attributes.proxmox_logs.input]' in limiter
assert 'traces' not in limiter
for key in ('check_interval = ', 'limit = ', 'spike_limit = '):
    mine = [line.strip() for line in limiter.splitlines() if line.strip().startswith(key)]
    shared = [line.strip() for line in conformance_limiter.splitlines() if line.strip().startswith(key)]
    assert mine and mine == shared, key
exporter = re.search(r'otelcol\.exporter\.prometheus "proxmox" \{.*?\n\}', on, re.S).group()
assert 'add_metric_suffixes = false' in exporter
assert 'include_target_info = false' in exporter
assert 'include_scope_info = false' in exporter
assert 'forward_to = [prometheus.relabel.proxmox_storage.receiver]' in exporter
relabel = re.search(r'prometheus\.relabel "proxmox_storage" \{.*?\n\}', on, re.S).group()
assert 'forward_to = [prometheus.relabel.bounded_labels.receiver]' in relabel
assert 'source_labels = ["__name__"]' in relabel
assert 'regex         = "proxmox_storage_(total|used|avail)"' in relabel
assert 'action        = "keep"' in relabel
assert re.search(r'source_labels = \["__name__"\]\n\s*regex\s*= "proxmox_storage_\(total\|used\|avail\)"\n\s*action\s*= "keep"', relabel), relabel
name_rule = re.search(r'source_labels = \["__name__"\]\n\s*regex\s*= "([^"]*)"\n\s*action\s*= "keep"', relabel)
assert name_rule and name_rule.group(1) == 'proxmox_storage_(total|used|avail)', relabel
# Alloy anchors a relabel regex at both ends, as fullmatch does.
for name in ('proxmox_storage_total', 'proxmox_storage_used', 'proxmox_storage_avail'):
    assert re.fullmatch(name_rule.group(1), name), name
for name in ('proxmox_storage_totalx', 'proxmox_storage_free', 'proxmox_cpu_total', 'proxmox_storage_'):
    assert not re.fullmatch(name_rule.group(1), name), name
storage_rule = re.search(r'source_labels = \["storage"\]\n\s*regex\s*= `([^`]*)`\n\s*action\s*= "keep"', relabel)
assert storage_rule and storage_rule.group(1) == r'ds1\.alpha|ds2', relabel
assert re.fullmatch(storage_rule.group(1), 'ds1.alpha') and re.fullmatch(storage_rule.group(1), 'ds2')
assert not re.fullmatch(storage_rule.group(1), 'ds1xalpha') and not re.fullmatch(storage_rule.group(1), 'ds3')
assert 'prometheus.remote_write "local"' in on
assert on.count('0.0.0.0:4318') == 1 and on.count('0.0.0.0:4319') == 1
conformance = re.search(r'otelcol\.receiver\.otlp "conformance" \{.*?\n\}', on, re.S).group()
assert 'endpoint = "0.0.0.0:4318"' in conformance and 'tls {' not in conformance

moved = env.from_string(template).render(**prod, o11y_otlp_http_tls_enabled=True, o11y_otlp_http_tls_port=4320,
                                         o11y_backup_storages=['ds1.alpha', 'ds2'])
assert 'endpoint = "0.0.0.0:4320"' in moved and '0.0.0.0:4319' not in moved
PY
}

@test "o11y: Proxmox listener overlay publishes the port and mounts only the listener leaf" {
  python3 - "$DEPLOY_DIR/compose.otlp-http-tls.yml" "$DEPLOY_DIR/templates/env.j2" "$REPO_ROOT/platform/playbooks/filter_plugins/o11y_scrape_budget.py" <<'PY'
import importlib.util
import json
import sys
import yaml
from jinja2 import Environment, StrictUndefined

alloy = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))['services']['alloy']
assert alloy['ports'] == ['${O11Y_OTLP_BIND:-127.0.0.1}:${O11Y_OTLP_HTTP_TLS_PORT:-4319}:${O11Y_OTLP_HTTP_TLS_PORT:-4319}']
assert alloy['volumes'] == [{'type': 'bind', 'source': './certs/o11y-otlp-http-server',
                             'target': '/certs/otlp-http-server', 'read_only': True,
                             'bind': {'create_host_path': False}}]
assert all(item['target'] != '/certs/step-ca-bundle.crt' for item in alloy['volumes'])

spec = importlib.util.spec_from_file_location('o11y_scrape_budget', sys.argv[3])
budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(budget)
env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
env.filters['from_json'] = json.loads
env.filters['mandatory'] = lambda value: value
env.filters['o11y_effective_scrape_limits'] = budget.o11y_effective_scrape_limits
context = {'local_mode': False, 'secrets': {'grafana_admin_password': 'x', 'grafana_oidc_client_secret': 'x',
                                           'alert_discord_webhook_url': 'x'},
           'o11y_scrape_limits_reviewed': True,
           'o11y_scrape_limits': {'body_size_limit_bytes': 16777216, 'sample_limit': 10000, 'label_limit': 64,
                                  'label_name_length_limit': 128, 'label_value_length_limit': 2048}}
template = open(sys.argv[2], encoding='utf-8').read()
off = env.from_string(template).render(**context)
on = env.from_string(template).render(**context, o11y_otlp_http_tls_enabled=True)
assert 'O11Y_OTLP_HTTP_TLS_PORT' not in off
assert 'O11Y_OTLP_HTTP_TLS_PORT=4319' in on
assert 'O11Y_OTLP_BIND=127.0.0.1' in on
moved = env.from_string(template).render(**context, o11y_otlp_http_tls_enabled=True, o11y_otlp_http_tls_port=4320)
assert 'O11Y_OTLP_HTTP_TLS_PORT=4320' in moved
PY
}

@test "o11y: Proxmox storage alerts render inventory thresholds and storages, and are deleted when off" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import re
import sys
import yaml
from jinja2 import Environment, StrictUndefined

template = open(sys.argv[1], encoding='utf-8').read()
env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
base = {'local_mode': False, 'o11y_alerts_enabled': True, 'o11y_cluster': 'prod-west', 'o11y_environment': 'prod'}
RULES = ('o11y_backup_storage_use_warning', 'o11y_backup_storage_use_critical', 'o11y_proxmox_storage_metrics_absent')

off = yaml.safe_load(env.from_string(template).render(**base, o11y_backup_storages=['ds1.alpha', 'ds2']))
assert not any(group['name'] == 'proxmox-backup-storage' for group in off['groups'])
assert all({'orgId': 1, 'uid': uid} in off['deleteRules'] for uid in RULES)

ctx = dict(base, o11y_otlp_http_tls_enabled=True, o11y_backup_storages=['ds1.alpha', 'ds2'],
           o11y_backup_storage_warn_percent=70, o11y_backup_storage_critical_percent=85)
doc = yaml.safe_load(env.from_string(template).render(**ctx))
assert not any({'orgId': 1, 'uid': uid} in doc.get('deleteRules', []) for uid in RULES)
group = next(group for group in doc['groups'] if group['name'] == 'proxmox-backup-storage')
assert group['folder'] == 'agent-cloud' and group['interval'] == '1m'
rules = {rule['uid']: rule for rule in group['rules']}
assert set(rules) == set(RULES)
warning, critical, absent = (rules[uid] for uid in RULES)
assert warning['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [70]}
assert critical['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [85]}
assert absent['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0.5]}
assert warning['title'] == 'Proxmox backup storage above 70% used'
assert warning['for'] == '15m' and warning['labels']['severity'] == 'warning'
assert critical['for'] == '5m' and critical['labels']['severity'] == 'critical'
assert absent['for'] == '5m'
absent_expr = absent['data'][0]['model']['expr']
assert absent_expr == ('absent_over_time(proxmox_storage_total{storage="ds1.alpha"}[30m]) or '
                       'absent_over_time(proxmox_storage_total{storage="ds2"}[30m])'), absent_expr
assert absent['annotations']['summary'] == 'A declared Proxmox storage has reported no metrics for 30 minutes.'
for rule in group['rules']:
    assert rule['noDataState'] == 'OK'
    assert rule['isPaused'] is False
    assert rule['labels']['service'] == 'proxmox/backup-storage'
    assert rule['labels']['owner'] == 'platform-operations'
    assert 'notification_settings' in rule
expr = warning['data'][0]['model']['expr']
regex = re.search(r'storage=~`([^`]*)`', expr).group(1)
assert re.fullmatch(regex, 'ds1.alpha') and re.fullmatch(regex, 'ds2')
assert not re.fullmatch(regex, 'ds1xalpha') and not re.fullmatch(regex, 'ds3')
assert critical['data'][0]['model']['expr'] == expr
usage_expr = ('max by (storage) (100 * proxmox_storage_used{storage=~`ds1\\.alpha|ds2`} / '
              'proxmox_storage_total{storage=~`ds1\\.alpha|ds2`})')
assert warning['data'][0]['model']['expr'] == usage_expr, warning['data'][0]['model']['expr']
assert critical['data'][0]['model']['expr'] == usage_expr, critical['data'][0]['model']['expr']

defaults = yaml.safe_load(env.from_string(template).render(**dict(base, o11y_otlp_http_tls_enabled=True,
                                                                 o11y_backup_storages=['ds1'])))
values = {rule['uid']: rule['data'][1]['model']['conditions'][0]['evaluator']['params'] for rule in
          next(group for group in defaults['groups'] if group['name'] == 'proxmox-backup-storage')['rules']}
assert values['o11y_backup_storage_use_warning'] == [80] and values['o11y_backup_storage_use_critical'] == [90]

assert critical['title'] == 'Proxmox backup storage above 85% used'
assert absent['title'] == 'Proxmox storage metrics absent'
assert warning['annotations']['summary'] == 'Proxmox backup storage is above 70% used.'
assert critical['annotations']['summary'] == 'Proxmox backup storage is above 85% used.'
assert absent['labels']['severity'] == 'warning'
for rule, window in ((warning, 300), (critical, 300), (absent, 1800)):
    assert rule['condition'] == 'B' and rule['execErrState'] == 'KeepLast'
    assert rule['labels']['environment'] == 'prod' and rule['labels']['cluster'] == 'prod-west'
    query, threshold = rule['data']
    assert {key: query[key] for key in ('refId', 'relativeTimeRange', 'datasourceUid')} == \
        {'refId': 'A', 'relativeTimeRange': {'from': window, 'to': 0}, 'datasourceUid': 'prometheus'}
    assert dict(query['model'], expr=None) == {'editorMode': 'code', 'expr': None, 'instant': True, 'range': False,
                                              'intervalMs': 1000, 'maxDataPoints': 43200, 'refId': 'A'}
    assert threshold['refId'] == 'B' and threshold['datasourceUid'] == '__expr__'
    assert dict(threshold['model'], conditions=None) == {'expression': 'A', 'type': 'threshold', 'conditions': None,
                                                         'intervalMs': 1000, 'maxDataPoints': 43200, 'refId': 'B'}
    assert dict(threshold['model']['conditions'][0], evaluator=None) == {
        'evaluator': None, 'operator': {'type': 'and'}, 'query': {'params': ['B']},
        'reducer': {'type': 'last', 'params': []}, 'type': 'query'}
    assert rule['notification_settings'] == {'receiver': 'agent-cloud-ops',
                                             'group_by': ['service', 'environment', 'cluster', 'alertname'],
                                             'group_wait': '30s', 'group_interval': '5m', 'repeat_interval': '4h'}

# Each loop below checks every rule, so the count guard keeps an emptied group from passing them vacuously.
def storage_rules(base=ctx, **extra):
    rendered = yaml.safe_load(env.from_string(template).render(**dict(base, **extra)))
    rules = next(group for group in rendered['groups'] if group['name'] == 'proxmox-backup-storage')['rules']
    assert len(rules) == 3, rules
    return rules
for rule in storage_rules(o11y_alert_canary_service='canary'):
    assert rule['isPaused'] is True and 'notification_settings' in rule
for rule in storage_rules(o11y_alerts_enabled=False):
    assert rule['isPaused'] is True and 'notification_settings' not in rule
unlabelled = {key: value for key, value in ctx.items() if key not in ('o11y_environment', 'o11y_cluster')}
for rule in storage_rules(unlabelled, local_mode=True):
    assert rule['isPaused'] is True and 'notification_settings' not in rule
    assert rule['labels']['environment'] == 'local' and rule['labels']['cluster'] == 'agent-cloud-local'
for rule in storage_rules(o11y_environment='staging', o11y_cluster='east'):
    assert rule['labels']['environment'] == 'staging' and rule['labels']['cluster'] == 'east'
for rule in storage_rules(unlabelled):
    assert rule['labels']['environment'] == 'prod' and rule['labels']['cluster'] == 'agent-cloud-local'

region = template[template.index('{% set _backup_storage_on'):template.index('{% set _deleted_uids')]
literals = re.sub(r'default\((80|90)\)', '', region)
assert not re.search(r'(?<![\d.])(80|90)(?![\d.])', literals)
PY
}

@test "o11y: Proxmox listener assert refuses unsafe storage lists, ports, and missing leaves before any change" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: "{{ test_leaves | default([{'name': 'o11y-otlp-http-server', 'host': inventory_hostname, 'dir': _deploy_dir ~ '/certs/o11y-otlp-http-server', 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]) }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": []}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": "ds1"}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": ["bad name!"]}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"test_leaves": []}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs exactly one o11y-otlp-http-server leaf declared on the step-ca host"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_otlp_http_tls_port": 4318}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "must be a port from 1024 to 65535 other than 4317 (gRPC) and 4318"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_otlp_http_tls_port": 4317}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "must be a port from 1024 to 65535 other than 4317 (gRPC) and 4318"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_otlp_http_tls_port": 1023}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "must be a port from 1024 to 65535 other than 4317 (gRPC) and 4318"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_otlp_http_tls_port": 65536}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "must be a port from 1024 to 65535 other than 4317 (gRPC) and 4318"
  # The int filter turns "4319.5" into 4319, so only the end anchor of the port pattern refuses it.
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_otlp_http_tls_port": "4319.5"}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "must be a port from 1024 to 65535 other than 4317 (gRPC) and 4318"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": 5}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"test_leaves": [{"name": "o11y-otlp-http-server"}, {"name": "o11y-otlp-http-server"}]}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs exactly one o11y-otlp-http-server leaf declared on the step-ca host"
  cat > "$BATS_TEST_TMPDIR/no-ca-inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/no-ca-inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml"
  [ "$status" -ne 0 ]
  assert_contains "$output" "The o11y OTLP/HTTP TLS listener requires exactly one step_ca_svc host."
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": ["ds1.alpha"]}'
  assert_contains "$output" "Read the root and intermediate from the CA"
  refute_contains "$output" "needs o11y_backup_storages"
}

@test "o11y: Proxmox listener assert refuses an undeclared storage list and a leaf declaration that does not match this host" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
  pre_tasks:
    - name: Declare the storage list unless the case omits it
      ansible.builtin.set_fact:
        o11y_backup_storages: ["ds1.alpha", "ds2"]
      when: not (omit_storages | default(false) | bool)
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        o11y_otlp_http_tls_server_name: "{{ leaf_name | default('o11y-otlp-http.site.example.test') }}"
        internal_leaves:
          - name: o11y-otlp-http-server
            host: "{{ leaf_host | default(inventory_hostname) }}"
            dir: "{{ leaf_dir | default(_deploy_dir ~ '/certs/o11y-otlp-http-server') }}"
            profile: "{{ leaf_profile | default('server') }}"
            sans: "{{ leaf_sans | default([leaf_name | default('o11y-otlp-http.site.example.test')]) }}"
            reload: "{{ leaf_reload | default('none') }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"omit_storages": true}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  # The declaration assert is hidden, so each refusal is shown by the run stopping before the storage-list task.
  local case
  for case in '{"leaf_host": "other-host"}' '{"leaf_profile": "client"}' '{"leaf_reload": "podman"}' \
              "{\"leaf_dir\": \"$deploy_dir/certs/other\"}" '{"leaf_sans": ["other.site.example.test"]}' \
              '{"leaf_name": "o11y.otlp_http.site.example.test"}' '{"leaf_name": "o11y-otlp-http.other.example.test"}' \
              '{"leaf_name": "o11y-otlp-http.site.example.test.evil"}'; do
    echo "case: $case" >&2
    run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e "$case"
    [ "$status" -ne 0 ]
    assert_contains "$output" "TASK [Require the declared listener leaf before any trust-file write]"
    assert_contains "$output" "censored"
    refute_contains "$output" "TASK [Require the Proxmox storage list before any file or container change]"
  done
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml"
  assert_contains "$output" "Read the root and intermediate from the CA"
}

@test "o11y: Proxmox listener assert refuses backup storage thresholds that are not a warning below a critical of at most 100" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: "{{ test_leaves | default([{'name': 'o11y-otlp-http-server', 'host': inventory_hostname, 'dir': _deploy_dir ~ '/certs/o11y-otlp-http-server', 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]) }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_warn_percent": 90, "o11y_backup_storage_critical_percent": 80}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_critical_percent": 101}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
  # A boolean warning converts to 1.0, so only the plain-number pattern refuses it.
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_warn_percent": true}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
  # Exponent strings convert to 10.0 and 90.0 and start with digits, so only the end anchor of each pattern refuses them.
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_warn_percent": "1e1"}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_critical_percent": "9e1"}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storage_warn_percent": 0}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storage_warn_percent (default 80) and o11y_backup_storage_critical_percent (default 90) as plain numbers"
  refute_contains "$output" "Read the root and intermediate from the CA"
}

@test "o11y: Proxmox listener assert refuses a storage ID padded with whitespace, including a trailing newline" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: "{{ test_leaves | default([{'name': 'o11y-otlp-http-server', 'host': inventory_hostname, 'dir': _deploy_dir ~ '/certs/o11y-otlp-http-server', 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]) }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_backup_storages": ["pve\n"]}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "needs o11y_backup_storages as a non-empty list of Proxmox storage IDs"
  refute_contains "$output" "Read the root and intermediate from the CA"
}

@test "o11y: Proxmox notification logs get a fixed service label and reach Loki only when the listener is enabled" {
  python3 - "$DEPLOY_DIR/templates/config.alloy.j2" <<'PY'
import json
import re
import sys
from jinja2 import Environment, StrictUndefined

template = open(sys.argv[1], encoding='utf-8').read()
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
prod = {'local_mode': False, 'o11y_cluster': 'prod-west', 'o11y_environment': 'prod',
        '_o11y_forbidden_metric_label_names_regex': 'x', 'o11y_backup_storages': ['ds1']}
off = env.from_string(template).render(**prod)
assert 'proxmox_logs' not in off and 'otelcol.exporter.loki "proxmox"' not in off

on = env.from_string(template).render(**prod, o11y_otlp_http_tls_enabled=True)
block = re.search(r'otelcol\.processor\.attributes "proxmox_logs" \{.*?\n\}', on, re.S).group()
actions = re.findall(r'action \{\s*key\s*= "([^"]*)"\s*action\s*= "([^"]*)"\s*value\s*= "([^"]*)"\s*\}', block)
assert ('service', 'upsert', 'proxmox/backup-jobs') in actions, actions
labels = [value for key, action, value in actions if key == 'loki.attribute.labels']
assert labels == ['service,proxmox_severity,proxmox_hostname,proxmox_job_id'], labels
assert 'logs = [otelcol.exporter.loki.proxmox.input]' in block
exporter = re.search(r'otelcol\.exporter\.loki "proxmox" \{.*?\n\}', on, re.S).group()
assert 'forward_to = [loki.write.default.receiver]' in exporter
PY
}

@test "o11y: Proxmox backup job alerts render with the listener, and the absence rule only for declared jobs" {
  python3 - "$DEPLOY_DIR/templates/alerts.yml.j2" <<'PY'
import json
import sys
import yaml
from jinja2 import Environment, StrictUndefined

template = open(sys.argv[1], encoding='utf-8').read()
env = Environment(undefined=StrictUndefined, trim_blocks=True)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
base = {'local_mode': False, 'o11y_alerts_enabled': True, 'o11y_cluster': 'prod-west', 'o11y_environment': 'prod',
        'o11y_backup_storages': ['ds1']}
FAILED, ABSENT = 'o11y_proxmox_backup_job_failed', 'o11y_proxmox_backup_results_absent'

def render(**extra):
    return yaml.safe_load(env.from_string(template).render(**base, **extra))

def deleted(doc):
    return [entry['uid'] for entry in doc.get('deleteRules', [])]

jobs = [{'id': 'backup-a1', 'max_silence_hours': 26}, {'id': 'nightly.b', 'max_silence_hours': 170}]
doc = render(o11y_otlp_http_tls_enabled=True, o11y_proxmox_backup_jobs=jobs)
group = next(group for group in doc['groups'] if group['name'] == 'proxmox-backup-jobs')
assert group['folder'] == 'agent-cloud' and group['interval'] == '5m'
names = [group['name'] for group in doc['groups']]
assert names.index('proxmox-backup-jobs') == names.index('proxmox-backup-storage') + 1
rules = {rule['uid']: rule for rule in group['rules']}
assert set(rules) == {FAILED, ABSENT}
assert FAILED not in deleted(doc) and ABSENT not in deleted(doc)
failed = rules[FAILED]
assert failed['data'][0]['model']['expr'] == 'sum by (proxmox_job_id, proxmox_hostname) (count_over_time({service="proxmox/backup-jobs", proxmox_severity="error"}[24h]))'
assert failed['data'][0]['relativeTimeRange']['from'] == 86400 and failed['for'] == '0s'
assert failed['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0]}
assert failed['labels']['severity'] == 'critical' and failed['labels']['service'] == 'proxmox/backup-jobs'
absent = rules[ABSENT]
assert absent['data'][0]['model']['expr'] == (
    'absent_over_time({service="proxmox/backup-jobs", proxmox_job_id="backup-a1"}[26h])'
    ' or absent_over_time({service="proxmox/backup-jobs", proxmox_job_id="nightly.b"}[170h])')
assert absent['data'][0]['relativeTimeRange']['from'] == 170 * 3600 and absent['for'] == '5m'
assert absent['data'][1]['model']['conditions'][0]['evaluator'] == {'type': 'gt', 'params': [0.5]}
assert absent['labels']['severity'] == 'warning'

empty = render(o11y_otlp_http_tls_enabled=True)
group = next(group for group in empty['groups'] if group['name'] == 'proxmox-backup-jobs')
assert [rule['uid'] for rule in group['rules']] == [FAILED]
assert ABSENT in deleted(empty) and FAILED not in deleted(empty)

off = render(o11y_proxmox_backup_jobs=jobs)
assert not any(group['name'] == 'proxmox-backup-jobs' for group in off['groups'])
assert FAILED in deleted(off) and ABSENT in deleted(off)
PY
}

@test "o11y: Proxmox listener assert refuses an unsafe backup job id or silence before any change" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: "{{ test_leaves | default([{'name': 'o11y-otlp-http-server', 'host': inventory_hostname, 'dir': _deploy_dir ~ '/certs/o11y-otlp-http-server', 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]) }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  local jobs
  for jobs in \
    '[{"id": "job\"1", "max_silence_hours": 26}]' \
    '[{"id": "job1\n", "max_silence_hours": 26}]' \
    '[{"id": "job1", "max_silence_hours": 0}]'; do
    run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e "{\"o11y_proxmox_backup_jobs\": $jobs}"
    [ "$status" -ne 0 ]
    assert_contains "$output" "o11y_proxmox_backup_jobs must be a list of mappings"
    refute_contains "$output" "Read the root and intermediate from the CA"
  done
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_proxmox_backup_jobs": [{"id": "job1", "max_silence_hours": 26}]}'
  refute_contains "$output" "o11y_proxmox_backup_jobs must be a list of mappings"
}

@test "o11y: Proxmox listener assert refuses a backup silence window longer than the Loki retention" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy"
  mkdir -p "$deploy_dir"
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: "{{ test_leaves | default([{'name': 'o11y-otlp-http-server', 'host': inventory_hostname, 'dir': _deploy_dir ~ '/certs/o11y-otlp-http-server', 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]) }}"
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
YAML
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_proxmox_backup_jobs": [{"id": "job1", "max_silence_hours": 170}]}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "Backup job job1 has max_silence_hours 170, more than the Loki retention 7d (168 hours)"
  refute_contains "$output" "Read the root and intermediate from the CA"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_proxmox_backup_jobs": [{"id": "job1", "max_silence_hours": 170}], "o11y_loki_retention": "30days"}'
  [ "$status" -ne 0 ]
  assert_contains "$output" "o11y_loki_retention must be a positive whole number followed by h, d, w or y"
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" -e '{"o11y_proxmox_backup_jobs": [{"id": "job1", "max_silence_hours": 170}], "o11y_loki_retention": "2w"}'
  refute_contains "$output" "more than the Loki retention"
}

@test "o11y: Proxmox listener assert pins each part of the server name and site suffix patterns" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  write_listener_part_guard
  local name_task="Require the declared listener leaf before any trust-file write"
  local storage_task="Require the Proxmox storage list before any file or container change"
  local case
  # One-character and two-character labels, digits at each end, and an inner hyphen, in the first label and in later ones.
  for case in o11y-otlp-http.site.example.test a.site.example.test ab.site.example.test 0z-9.a.0-z.ab.a1b.x9.site.example.test; do
    echo "case: $case" >&2
    listener_part_run "{\"leaf_name\": \"$case\"}"
    assert_contains "$output" "TASK [$storage_task]"
  done
  # Each name differs from an accepted one in one place that only one part of the two patterns refuses.
  # The declaration assert is hidden, so each refusal is shown by the run stopping before the storage-list task.
  for case in -o11y.site.example.test O11y.site.example.test _o11y.site.example.test \
              o1Y1y.site.example.test o1_1y.site.example.test \
              o11y-.site.example.test o11Y.site.example.test o11y_.site.example.test \
              o11y.-x.site.example.test o11y.Xy.site.example.test o11y._x.site.example.test \
              o11y.xYz.site.example.test o11y.x_z.site.example.test \
              o11y.x-.site.example.test o11y.xY.site.example.test o11y.x_.site.example.test \
              x_y.site.example.test a.b_c.site.example.test \
              o11y-otlp-http.badsite.example.test o11y-otlp-http.sitexexample.test; do
    echo "case: $case" >&2
    listener_part_run "{\"leaf_name\": \"$case\"}"
    [ "$status" -ne 0 ]
    assert_contains "$output" "TASK [$name_task]"
    assert_contains "$output" "censored"
    refute_contains "$output" "TASK [$storage_task]"
  done
  # The endpoints of each class of the label pattern, in a first label and in a later label: the lead, middle and
  # trailing character of each label take a, z, 0 and 9, each accepted. The fillers x, y and m are not endpoints.
  for case in aym.site.example.test zym.site.example.test 0ym.site.example.test 9ym.site.example.test \
              xam.site.example.test xzm.site.example.test x0m.site.example.test x9m.site.example.test \
              xya.site.example.test xyz.site.example.test xy0.site.example.test xy9.site.example.test \
              o11y.aym.site.example.test o11y.zym.site.example.test o11y.0ym.site.example.test o11y.9ym.site.example.test \
              o11y.xam.site.example.test o11y.xzm.site.example.test o11y.x0m.site.example.test o11y.x9m.site.example.test \
              o11y.xya.site.example.test o11y.xyz.site.example.test o11y.xy0.site.example.test o11y.xy9.site.example.test; do
    echo "case: $case" >&2
    listener_part_run "{\"leaf_name\": \"$case\"}"
    assert_contains "$output" "TASK [$storage_task]"
  done
  # The character one past each endpoint refused in the same positions: the backtick before a, the brace after z,
  # the slash before 0 and the colon after 9.
  for case in '`ym.site.example.test' '{ym.site.example.test' '/ym.site.example.test' ':ym.site.example.test' \
              'x`m.site.example.test' 'x{m.site.example.test' 'x/m.site.example.test' 'x:m.site.example.test' \
              'xy`.site.example.test' 'xy{.site.example.test' 'xy/.site.example.test' 'xy:.site.example.test' \
              'o11y.`ym.site.example.test' 'o11y.{ym.site.example.test' 'o11y./ym.site.example.test' 'o11y.:ym.site.example.test' \
              'o11y.x`m.site.example.test' 'o11y.x{m.site.example.test' 'o11y.x/m.site.example.test' 'o11y.x:m.site.example.test' \
              'o11y.xy`.site.example.test' 'o11y.xy{.site.example.test' 'o11y.xy/.site.example.test' 'o11y.xy:.site.example.test'; do
    echo "case: $case" >&2
    listener_part_run "{\"leaf_name\": \"$case\"}"
    [ "$status" -ne 0 ]
    assert_contains "$output" "TASK [$name_task]"
    assert_contains "$output" "censored"
    refute_contains "$output" "TASK [$storage_task]"
  done
}

@test "o11y: Proxmox listener assert pins each part of the storage ID pattern" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  write_listener_part_guard
  local storage_task="Require the Proxmox storage list before any file or container change"
  local threshold_task="Require backup storage thresholds with warning below critical"
  local id_pattern="o11y_backup_storages | map('string') | select('match', "
  local id64 id65
  id64=$(printf 'd%.0s' $(seq 64))
  id65=$(printf 'd%.0s' $(seq 65))
  # Both endpoints of each range of the first class alone, both endpoints of each range and each punctuation
  # member of the second, and the 64-character maximum.
  listener_part_run "{\"o11y_backup_storages\": [\"a\", \"z\", \"A\", \"Z\", \"0\", \"9\", \"xaz.AZ_09-\", \"ds1.Alpha_x-9\", \"$id64\"]}"
  assert_listener_passed "$threshold_task" "$id_pattern"
  local case
  # A leading dot, underscore or hyphen; the character one past each range endpoint, first and later; each
  # other character the second class refuses; and one character too many.
  for case in '-ds1' '.ds1' '_ds1' '@ds1' '[ds1' '`ds1' '{ds1' '/ds1' ':ds1' \
              'ds@1' 'ds[1' 'ds{1' 'ds:1' 'ds|1' 'ds`1' 'ds\"1' 'ds\\1' 'ds*1' 'ds 1' 'ds/1' 'dsé1' 'ds1!' "$id65"; do
    echo "case: $case" >&2
    listener_part_run "{\"o11y_backup_storages\": [\"ds2\", \"$case\"]}"
    assert_listener_refused_by "$storage_task" "$id_pattern" "$threshold_task"
  done
}

@test "o11y: Proxmox listener assert pins each part of the threshold patterns" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  write_listener_part_guard
  local threshold_task="Require backup storage thresholds with warning below critical"
  local port_task="Require a listener port the host can publish and that does not reuse the gRPC or conformance ports"
  local warn_pattern="(o11y_backup_storage_warn_percent | default(80)) | string is match("
  local critical_pattern="(o11y_backup_storage_critical_percent | default(90)) | string is match("
  local case
  # Each pattern accepts one digit, three digits, and a fraction of one or two digits, present and absent.
  for case in '{"o11y_backup_storage_warn_percent": "80", "o11y_backup_storage_critical_percent": "90.5"}' \
              '{"o11y_backup_storage_warn_percent": "5.25", "o11y_backup_storage_critical_percent": "100"}' \
              '{"o11y_backup_storage_warn_percent": "8.5", "o11y_backup_storage_critical_percent": "9"}' \
              '{"o11y_backup_storage_warn_percent": "8", "o11y_backup_storage_critical_percent": "95.25"}'; do
    echo "case: $case" >&2
    listener_part_run "$case"
    assert_listener_passed "$port_task" "$warn_pattern"
    refute_contains "$output" "\"assertion\": \"$critical_pattern"
  done
  # The endpoints 0 and 9 of each digit class, at the integer part and the fraction of each pattern, each accepted.
  for case in '{"o11y_backup_storage_warn_percent": "9"}' \
              '{"o11y_backup_storage_warn_percent": "0.1"}' \
              '{"o11y_backup_storage_warn_percent": "8.0"}' \
              '{"o11y_backup_storage_warn_percent": "8.9"}'; do
    echo "case: $case" >&2
    listener_part_run "$case"
    assert_listener_passed "$port_task" "$warn_pattern"
  done
  for case in '{"o11y_backup_storage_warn_percent": "0.1", "o11y_backup_storage_critical_percent": "0.5"}' \
              '{"o11y_backup_storage_warn_percent": "0.1", "o11y_backup_storage_critical_percent": "9"}' \
              '{"o11y_backup_storage_warn_percent": "0.1", "o11y_backup_storage_critical_percent": "90.0"}' \
              '{"o11y_backup_storage_warn_percent": "0.1", "o11y_backup_storage_critical_percent": "90.9"}'; do
    echo "case: $case" >&2
    listener_part_run "$case"
    assert_listener_passed "$port_task" "$critical_pattern"
  done
  # The one-past characters, the slash before 0 and the colon after 9, at the integer part and the fraction.
  for case in '8/' '8:' '8.5/' '8.5:'; do
    echo "case: warning $case" >&2
    listener_part_run "{\"o11y_backup_storage_warn_percent\": \"$case\"}"
    assert_listener_refused_by "$threshold_task" "$warn_pattern" "$port_task"
  done
  for case in '9/' '9:' '9.5/' '9.5:'; do
    echo "case: critical $case" >&2
    listener_part_run "{\"o11y_backup_storage_warn_percent\": \"0.1\", \"o11y_backup_storage_critical_percent\": \"$case\"}"
    assert_listener_refused_by "$threshold_task" "$critical_pattern" "$port_task"
  done
  # Every value here converts to a number the range checks accept, so only the pattern refuses it.
  for case in '8_0' '+80' ' 80' '٨٠' '.5' '80.' '80.5_5' '80.٥' '80.5 ' '1_5' '80\n'; do
    echo "case: warning $case" >&2
    listener_part_run "{\"o11y_backup_storage_warn_percent\": \"$case\"}"
    assert_listener_refused_by "$threshold_task" "$warn_pattern" "$port_task"
  done
  for case in '9_5' '+95' ' 95' '٩٥' '.5' '95.' '95.5_5' '95.٥' '95.5 ' '95\n'; do
    echo "case: critical $case" >&2
    listener_part_run "{\"o11y_backup_storage_warn_percent\": \"0.1\", \"o11y_backup_storage_critical_percent\": \"$case\"}"
    assert_listener_refused_by "$threshold_task" "$critical_pattern" "$port_task"
  done
}

@test "o11y: Proxmox listener assert pins each part of the port pattern" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  write_listener_part_guard
  local port_task="Require a listener port the host can publish and that does not reuse the gRPC or conformance ports"
  local next_task="Distribute the authoritative internal CA bundle beside the Proxmox listener leaf"
  local port_pattern="(o11y_otlp_http_tls_port | default(4319) | string) is match("
  local case
  for case in 1024 4319 65535; do
    echo "case: $case" >&2
    listener_part_run "{\"o11y_otlp_http_tls_port\": \"$case\"}"
    assert_listener_passed "$next_task" "$port_pattern"
  done
  # Each value converts to 4319, so only the pattern refuses it.
  for case in '+4319' ' 4319' '4_319' '٤٣١٩' '4319\n' '4319/' '4319:'; do
    echo "case: $case" >&2
    listener_part_run "{\"o11y_otlp_http_tls_port\": \"$case\"}"
    assert_listener_refused_by "$port_task" "$port_pattern" "$next_task"
  done
}

@test "o11y: Proxmox listener assert proves the staged leaf link, files, chain, name, and key before rendering" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  command -v openssl >/dev/null 2>&1 || skip "openssl not available"
  local deploy_dir="$BATS_TEST_TMPDIR/deploy" pki="$BATS_TEST_TMPDIR/pki"
  local leaf="$deploy_dir/certs/o11y-otlp-http-server"
  mkdir -p "$leaf/AB12" "$pki"
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj /CN=test-ca \
    -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign,cRLSign \
    -keyout "$pki/ca.key" -out "$pki/ca.pem" 2>/dev/null
  local name
  for name in o11y-otlp-http.site.example.test other.site.example.test; do
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$name" \
      -keyout "$pki/$name.key" -out "$pki/$name.csr" 2>/dev/null
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' "$name" > "$pki/$name.ext"
    openssl x509 -req -in "$pki/$name.csr" -CA "$pki/ca.pem" -CAkey "$pki/ca.key" -CAcreateserial -days 1 \
      -extfile "$pki/$name.ext" -out "$pki/$name.pem" 2>/dev/null
    PYTHONPATH="$REPO_ROOT/platform/tests" python3 -c 'import sys; from strict_chain import assert_strict_chain; assert_strict_chain(sys.argv[1], sys.argv[2])' "$pki/ca.pem" "$pki/$name.pem"
  done
  # The listener's own name and key, certified for client authentication only.
  printf 'subjectAltName=DNS:o11y-otlp-http.site.example.test\nextendedKeyUsage=clientAuth\nkeyUsage=critical,digitalSignature\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' > "$pki/client.ext"
  openssl x509 -req -in "$pki/o11y-otlp-http.site.example.test.csr" -CA "$pki/ca.pem" -CAkey "$pki/ca.key" -CAcreateserial -days 1 \
    -extfile "$pki/client.ext" -out "$pki/client.pem" 2>/dev/null
  PYTHONPATH="$REPO_ROOT/platform/tests" python3 -c 'import sys; from strict_chain import assert_strict_chain; assert_strict_chain(sys.argv[1], sys.argv[2])' "$pki/ca.pem" "$pki/client.pem"
  stage() {
    rm -rf "$leaf" "$deploy_dir/certs/step-ca-bundle.crt"
    mkdir -p "$leaf/AB12"
    cp "$pki/o11y-otlp-http.site.example.test.pem" "$leaf/AB12/cert.pem"
    cp "$pki/o11y-otlp-http.site.example.test.key" "$leaf/AB12/key.pem"
    chmod 600 "$leaf/AB12/key.pem"
    ln -s AB12 "$leaf/current"
    cp "$pki/ca.pem" "$deploy_dir/certs/step-ca-bundle.crt"
  }
  cat > "$BATS_TEST_TMPDIR/inventory.yml" <<'YAML'
all:
  children:
    o11y_svc:
      hosts:
        o11y-probe:
          ansible_connection: local
    step_ca_svc:
      hosts:
        o11y-probe: {}
YAML
  cat > "$BATS_TEST_TMPDIR/listener-guard.yml" <<YAML
- hosts: o11y_svc
  gather_facts: false
  vars:
    _deploy_dir: "$deploy_dir"
    dns_site: site
    dns_zone: example.test
    o11y_otlp_http_tls_enabled: true
    o11y_otlp_http_tls_server_name: o11y-otlp-http.site.example.test
    o11y_backup_storages: ["ds1.alpha", "ds2"]
  pre_tasks:
    - name: Declare the listener leaf for this host
      ansible.builtin.set_fact:
        internal_leaves: [{'name': 'o11y-otlp-http-server', 'host': "{{ inventory_hostname }}", 'dir': "{{ _deploy_dir ~ '/certs/o11y-otlp-http-server' }}", 'profile': 'server', 'sans': ['o11y-otlp-http.site.example.test'], 'reload': 'none'}]
      tags: [always]
  tasks:
    - name: Run the listener assert
      ansible.builtin.include_tasks:
        file: "$REPO_ROOT/platform/playbooks/tasks/assert-o11y-otlp-http-tls.yml"
        apply:
          tags: [always]
      tags: [always]
YAML
  local me
  me=$(id -un)
  # Every staged case runs the guard the same way: verify tag only, as this user unless one is named.
  verify_staged() {
    run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" --tags verify -e "ansible_user=${1:-$me}"
  }
  # The verify tag skips the CA bundle distribution, so a correctly staged leaf passes every check.
  stage
  verify_staged
  [ "$status" -eq 0 ]
  refute_contains "$output" "Read the root and intermediate from the CA"
  # Check mode also skips the distribution.
  run_o11y_guard -i "$BATS_TEST_TMPDIR/inventory.yml" "$BATS_TEST_TMPDIR/listener-guard.yml" --check -e "ansible_user=$me"
  [ "$status" -eq 0 ]
  refute_contains "$output" "Read the root and intermediate from the CA"
  # A current that is a directory, not the issuance link, is an unissued leaf.
  stage; rm "$leaf/current"; mkdir "$leaf/current"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "The o11y-otlp-http-server leaf has not been issued on this host."
  # A link whose target is not an upper-case hex serial, and a serial that resolves outside the leaf directory.
  stage; mv "$leaf/AB12" "$leaf/ab12"; rm "$leaf/current"; ln -s ab12 "$leaf/current"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
  refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  # Each serial below resolves inside the leaf directory, so only the serial pattern refuses it: a letter past F,
  # each separator character, a character before the serial, and a link that names the serial with a trailing "/.".
  local serial
  for serial in ABG2 AB-12 AB_12 AB.12 -AB12; do
    echo "case: $serial" >&2
    stage; mv "$leaf/AB12" "$leaf/$serial"; rm "$leaf/current"; ln -s -- "$serial" "$leaf/current"
    verify_staged
    [ "$status" -ne 0 ]
    assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
    refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  done
  # The character one past each range endpoint of the serial class, inside a serial that resolves in place.
  for serial in AB@12 AB:12; do
    echo "case: $serial" >&2
    stage; mv "$leaf/AB12" "$leaf/$serial"; rm "$leaf/current"; ln -s -- "$serial" "$leaf/current"
    verify_staged
    [ "$status" -ne 0 ]
    assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
    refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  done
  # A link that names the serial with a trailing "/", the character just before 0.
  stage; rm "$leaf/current"; ln -s AB12/ "$leaf/current"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
  refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  # A serial made only of the class's range endpoints is accepted.
  stage; mv "$leaf/AB12" "$leaf/09AF"; rm "$leaf/current"; ln -s 09AF "$leaf/current"
  verify_staged
  [ "$status" -eq 0 ]
  stage; rm "$leaf/current"; ln -s AB12/. "$leaf/current"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
  refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  stage; mv "$leaf/AB12" "$BATS_TEST_TMPDIR/outside"; ln -s "$BATS_TEST_TMPDIR/outside" "$leaf/AB12"
  verify_staged
  rm -rf "$BATS_TEST_TMPDIR/outside"
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Require the staged current link to resolve to a contained issued-serial directory]"
  refute_contains "$output" "TASK [Read staged listener certificate metadata]"
  # Each unsafe file state is refused by the metadata assert, before openssl runs.
  local unsafe="The o11y OTLP/HTTP listener certificate pair, private-key mode or owner, or CA bundle is missing or unsafe."
  stage; rm "$deploy_dir/certs/step-ca-bundle.crt"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage; rm "$leaf/AB12/cert.pem"; mkdir "$leaf/AB12/cert.pem"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage; rm "$leaf/AB12/key.pem"; mkdir "$leaf/AB12/key.pem"; chmod 600 "$leaf/AB12/key.pem"
  verify_staged
  chmod 700 "$leaf/AB12/key.pem"
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage; chmod 644 "$leaf/AB12/key.pem"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage
  verify_staged "not-$me"
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage; rm "$deploy_dir/certs/step-ca-bundle.crt"; mkdir "$deploy_dir/certs/step-ca-bundle.crt"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  stage; chmod 000 "$deploy_dir/certs/step-ca-bundle.crt"
  verify_staged
  chmod 644 "$deploy_dir/certs/step-ca-bundle.crt"
  [ "$status" -ne 0 ]
  assert_contains "$output" "$unsafe"
  # A leaf for another name fails the openssl name check; a key from another leaf fails the key comparison.
  stage; cp "$pki/other.site.example.test.pem" "$leaf/AB12/cert.pem"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Verify listener certificate name, chain, purpose, and validity]"
  refute_contains "$output" "TASK [Compare the staged listener certificate public key with its private key]"
  stage; cp "$pki/client.pem" "$leaf/AB12/cert.pem"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Verify listener certificate name, chain, purpose, and validity]"
  refute_contains "$output" "TASK [Compare the staged listener certificate public key with its private key]"
  stage; cp "$pki/other.site.example.test.key" "$leaf/AB12/key.pem"; chmod 600 "$leaf/AB12/key.pem"
  verify_staged
  [ "$status" -ne 0 ]
  assert_contains "$output" "TASK [Compare the staged listener certificate public key with its private key]"
}

@test "o11y: Proxmox listener wiring asserts first, counts and checks its mount, reads its port, and proves the live listener" {
  python3 - "$REPO_ROOT/platform/playbooks/deploy-o11y.yml" <<'PY'
import sys
import yaml

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
deploy_tasks = next(play['tasks'] for play in plays
                    if any(task.get('name') == 'Place the monorepo + ensure podman/compose' for task in play.get('tasks', [])))
names = [task.get('name') for task in deploy_tasks]
include = next(task for task in deploy_tasks
               if task.get('name') == 'Validate the Proxmox metric listener TLS contract before placement or rendering')
assert include['ansible.builtin.include_tasks'] == 'tasks/assert-o11y-otlp-http-tls.yml'
assert include['when'] == 'o11y_otlp_http_tls_enabled | default(false) | bool'
assert names.index(include['name']) < names.index('Place the monorepo + ensure podman/compose')

verify = next(play['tasks'] for play in plays if play.get('name') == 'Phase 3: Verify o11y')
vnames = [task.get('name') for task in verify]
select = next(task for task in verify if task.get('name') == 'Parse only the two fixed receiver TLS mounts')
select_text = str(select['ansible.builtin.set_fact']['_o11y_otlp_runtime_mounts'])
assert "'/certs/otlp-http-server'" in select_text
mount = next(task for task in verify if task.get('name') == 'Require exact read-only runtime receiver TLS mounts')
that = '\n'.join(map(str, mount['ansible.builtin.assert']['that']))
assert "(1 if (o11y_otlp_http_tls_enabled | default(false) | bool) else 0)" in that
assert "'Source', 'equalto', _deploy_dir ~ '/certs/o11y-otlp-http-server'" in that
assert "'Destination', 'equalto', '/certs/otlp-http-server'" in that

port = next(task for task in verify if task.get('name') == 'Read the live Alloy published port bindings')
assert 'NetworkSettings.Ports' in str(port['ansible.builtin.command']['argv'])
assert 'no_log' not in port
check = next(task for task in verify if task.get('name') == 'Require the live Alloy to publish the Proxmox metric listener port on the declared bind')
assert 'o11y_otlp_http_tls_enabled | default(false) | bool' in str(check['when'])

probe = next(task for task in verify if task.get('name') == 'Prove the Proxmox metric listener answers over its declared TLS name')
argv = probe['ansible.builtin.command']['argv']
for flag in ('-sS', '-w', '%{http_code}', '--cacert', '--resolve', '-X', 'POST', '-H', 'Content-Type: application/json', '--data', '{}'):
    assert flag in argv, flag
# A hung connect must not hold each of the six tries open without bound.
assert argv[argv.index('--max-time') + 1] == '10'
assert any(str(item).endswith('/v1/metrics') for item in argv)
assert probe['until'] == "_o11y_http_probe.rc == 0 and (_o11y_http_probe.stdout | trim) in ['200', '400']"
assert 'no_log' not in probe and probe['check_mode'] is False and probe['retries'] == 6
assert vnames.index(probe['name']) > vnames.index('Require exact read-only runtime receiver TLS mounts')
assert vnames.index(probe['name']) < vnames.index('Grafana health (/api/health -> 200)')
decision = next(task for task in verify if task.get('name') == 'Require the Proxmox metric listener to answer over the verified TLS name')
assert "_o11y_http_probe.rc == 0" in str(decision['ansible.builtin.assert']['that'])

# Evaluate the runtime expressions themselves on sample readbacks.
import json
from jinja2 import Environment, StrictUndefined
# Strict, so a name an expression reads but a case does not supply fails instead of making `not holds` pass.
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = lambda value: value if isinstance(value, bool) else str(value).lower() in ('true', 'yes', '1')
env.filters['from_json'] = json.loads
def holds(expressions, **values):
    return all(env.compile_expression(str(item))(**values) for item in expressions)

on_when = ['not ansible_check_mode', 'o11y_otlp_http_tls_enabled | default(false) | bool']
assert port['when'] == on_when and check['when'] == on_when and probe['when'] == on_when and decision['when'] == on_when
assert probe['failed_when'] is False and probe['delay'] == 5

name_task = next(task for task in verify if task.get('name') == 'Name the Proxmox metric listener bind, port, and probe address for the runtime checks')
assert name_task['when'] == 'o11y_otlp_http_tls_enabled | default(false) | bool'
facts = name_task['ansible.builtin.set_fact']
assert env.from_string(facts['_o11y_http_bind']).render() == '127.0.0.1'
assert env.from_string(facts['_o11y_http_bind']).render(o11y_otlp_bind=' 192.0.2.5 ') == '192.0.2.5'
assert env.from_string(facts['_o11y_http_port']).render() == '4319'
assert env.from_string(facts['_o11y_http_port']).render(o11y_otlp_http_tls_port=4320) == '4320'

published = check['ansible.builtin.assert']['that']
def ports(host_ip, host_port, key='4319/tcp'):
    return json.dumps({key: [{'HostIp': host_ip, 'HostPort': host_port}]})
base = {'_o11y_http_port': '4319', '_o11y_http_bind': '127.0.0.1'}
assert holds(published, _o11y_alloy_ports_readback={'stdout': ports('127.0.0.1', '4319')}, **base)
assert not holds(published, _o11y_alloy_ports_readback={'stdout': ports('0.0.0.0', '4319')}, **base)
assert not holds(published, _o11y_alloy_ports_readback={'stdout': ports('127.0.0.1', '4320')}, **base)
assert not holds(published, _o11y_alloy_ports_readback={'stdout': ports('127.0.0.1', '4319', '4320/tcp')}, **base)
assert not holds(published, _o11y_alloy_ports_readback={'stdout': 'null'}, **base)
assert holds(published, _o11y_alloy_ports_readback={'stdout': ports('192.0.2.5', '4320', '4320/tcp')},
             _o11y_http_port='4320', _o11y_http_bind='192.0.2.5')

resolve = argv[argv.index('--resolve') + 1]
for bind, address in (('0.0.0.0', '127.0.0.1'), ('::', '127.0.0.1'), ('192.0.2.5', '192.0.2.5')):
    rendered = env.from_string(resolve).render(o11y_otlp_http_tls_server_name='n.site.test', _o11y_http_port='4319', _o11y_http_bind=bind)
    assert rendered == 'n.site.test:4319:' + address, rendered
url = env.from_string(argv[-1]).render(o11y_otlp_http_tls_server_name='n.site.test', _o11y_http_port='4319')
assert url == 'https://n.site.test:4319/v1/metrics', url

answered = decision['ansible.builtin.assert']['that']
assert holds(answered, _o11y_http_probe={'rc': 0, 'stdout': '400\n'})
assert holds(answered, _o11y_http_probe={'rc': 0, 'stdout': '200'})
assert not holds(answered, _o11y_http_probe={'rc': 0, 'stdout': '401'})
assert not holds(answered, _o11y_http_probe={'rc': 7, 'stdout': '400'})

listener_mount = [item for item in mount['ansible.builtin.assert']['that'] if 'o11y-otlp-http-server' in str(item)]
assert len(listener_mount) == 1
good = {'Source': '/srv/o11y/certs/o11y-otlp-http-server', 'Destination': '/certs/otlp-http-server', 'RW': False}
assert holds(listener_mount, o11y_otlp_http_tls_enabled=True, _deploy_dir='/srv/o11y', _o11y_otlp_runtime_mounts=[good])
assert holds(listener_mount, o11y_otlp_http_tls_enabled=False, _deploy_dir='/srv/o11y', _o11y_otlp_runtime_mounts=[])
assert not holds(listener_mount, o11y_otlp_http_tls_enabled=True, _deploy_dir='/srv/o11y', _o11y_otlp_runtime_mounts=[dict(good, RW=True)])
assert not holds(listener_mount, o11y_otlp_http_tls_enabled=True, _deploy_dir='/srv/o11y', _o11y_otlp_runtime_mounts=[dict(good, Source='/srv/o11y/certs/other')])
assert not holds(listener_mount, o11y_otlp_http_tls_enabled=True, _deploy_dir='/srv/o11y', _o11y_otlp_runtime_mounts=[dict(good, Destination='/certs/other')])
count = mount['ansible.builtin.assert']['that'][0]
assert holds([count], o11y_otlp_http_tls_enabled=True, _o11y_availability_internal_ca=False, _o11y_otlp_runtime_mounts=[good])
assert not holds([count], o11y_otlp_http_tls_enabled=False, _o11y_availability_internal_ca=False, _o11y_otlp_runtime_mounts=[good])
selected = env.from_string(select['ansible.builtin.set_fact']['_o11y_otlp_runtime_mounts']).render(
    _o11y_otlp_runtime_mount_readback={'stdout': json.dumps([good, dict(good, Destination='/certs/other')])})
assert selected.count('/certs/otlp-http-server') == 1 and '/certs/other' not in selected
PY
}

@test "o11y: Proxmox receiver keeps only declared storages, with an escaped raw regex and the sender-control comment" {
  python3 - "$DEPLOY_DIR/templates/config.alloy.j2" <<'PY'
import json
import re
import sys
from jinja2 import Environment, StrictUndefined

template = open(sys.argv[1], encoding='utf-8').read()
env = Environment(undefined=StrictUndefined)
env.filters['bool'] = bool
env.filters['to_json'] = json.dumps
prod = {'local_mode': False, 'o11y_cluster': 'prod-west', 'o11y_environment': 'prod',
        '_o11y_forbidden_metric_label_names_regex': 'x'}
on = env.from_string(template).render(**prod, o11y_otlp_http_tls_enabled=True,
                                      o11y_backup_storages=['ds1.alpha', 'ds2'])
off = env.from_string(template).render(**prod, o11y_backup_storages=['ds1.alpha', 'ds2'])
assert 'source_labels = ["storage"]' not in off

relabel = re.search(r'prometheus\.relabel "proxmox_storage" \{.*?\n\}', on, re.S).group()
storage_rule = re.search(r'source_labels = \["storage"\]\n\s*regex\s*= `([^`]*)`\n\s*action\s*= "keep"', relabel)
assert storage_rule, relabel
regex = storage_rule.group(1)
assert regex == r'ds1\.alpha|ds2', regex
assert '\\' in regex and '`' not in regex
assert re.fullmatch(regex, 'ds1.alpha') and re.fullmatch(regex, 'ds2')
assert not re.fullmatch(regex, 'ds1xalpha') and not re.fullmatch(regex, 'ds2-extra') and not re.fullmatch(regex, '')

header = on[:on.index('otelcol.receiver.otlp "proxmox"')]
for phrase in ('Sender authentication is not possible', 'Forged series for',
               'storages that are not declared are dropped', 'firewall\'s admit-list (Apply Firewall)'):
    assert phrase in header, phrase
PY
}
