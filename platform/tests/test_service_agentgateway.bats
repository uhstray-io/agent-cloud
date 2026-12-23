#!/usr/bin/env bats
# Structural tests for the agentgateway service (platform/services/agentgateway).
# Verifies the composable shape: env-parameterized compose (gateway + its own
# budget Postgres) with a pinned image and NO published admin port, container-only
# deploy.sh that probes readiness from the sibling db container (the gateway image
# has no shell), a config template
# that carries no literal credential and no `retry`/`requestTimeout` block, and
# a composable deploy playbook (manage-secrets, `existing` upstream key, no
# secret generation of its own). No hardcoded IPs/credentials.
#
# Structural only (grep/file asserts) — no live deploy.
# Run: bats platform/tests/test_service_agentgateway.bats

load assert_helpers

setup() {
  REPO_ROOT=$(git rev-parse --show-toplevel)
  DEPLOY_DIR="$REPO_ROOT/platform/services/agentgateway/deployment"
  PLAYBOOK="$REPO_ROOT/platform/playbooks/deploy-agentgateway.yml"
  CONFIG="$DEPLOY_DIR/templates/config.yaml.j2"
}

@test "agentgateway: compose env-parameterizes image + every published bind/port" {
  local f="$DEPLOY_DIR/compose.yml"
  [ -f "$f" ]
  assert_grep -E '\$\{AGW_IMAGE' "$f"
  assert_grep -E '\$\{AGW_BIND:-127\.0\.0\.1\}:\$\{AGW_PORT' "$f"
  assert_grep -E '\$\{AGW_READY_BIND:-127\.0\.0\.1\}:\$\{AGW_READY_PORT' "$f"
  assert_grep -E '\$\{AGW_STATS_BIND:-127\.0\.0\.1\}:\$\{AGW_STATS_PORT' "$f"
}

@test "agentgateway: image is fully-qualified and pinned (no :latest drift)" {
  local f="$DEPLOY_DIR/compose.yml"
  assert_grep -E 'cr\.agentgateway\.dev/agentgateway:v[0-9]+\.[0-9]+\.[0-9]+' "$f"
  refute_grep -E 'agentgateway:latest' "$f"
}

@test "agentgateway: operator UI rides its own listener and the GATEWAY runs the OIDC login" {
  assert_grep -qE '^\s*ui:$' "$CONFIG"
  assert_grep -qE '^\s*gateways: ui$' "$CONFIG"
  # Named gateways (llm.port is deprecated); LLM routes on BOTH so the UI playground
  # calls /v1 on its own origin through Caddy (no CORS, no extra browser port).
  assert_grep -qE '^\s*default:$' "$CONFIG"
  # Conditional on agw_ui_enabled; the rendered `[default, ui]` is asserted by the
  # "UI on by default" render test below.
  assert_grep -qF "gateways: {{ '[default, ui]' if _ui else '[default]' }}" "$CONFIG"
  refute_grep -qE '^\s*port: 4000$' <(sed -n '/^llm:/,$p' "$CONFIG")
  # Auth is the gateway's own ui.policies (the UI ignores an external gate — banner
  # "UI is exposed without authentication", 2026-09-17): OIDC + admin-group rule.
  assert_grep -qE '^\s*oidc:$' "$CONFIG"
  assert_grep -qF 'clientSecret: $AGW_OIDC_CLIENT_SECRET' "$CONFIG"
  assert_grep -qF 'in jwt.groups' "$CONFIG"
  refute_grep -qE 'clientSecret:\s*\{\{' "$CONFIG"
  # 64-hex cookie key derived from a stored seed; client secret shared-read from the IdP.
  assert_grep -qF "OIDC_COOKIE_SECRET={{ secrets.agw_oidc_cookie_seed | hash('sha256') }}" "$DEPLOY_DIR/templates/env.j2"
  assert_grep -q 'agentgateway_oidc_client_secret' "$PLAYBOOK"
  assert_grep -q '_shared_reads:' "$PLAYBOOK"
  assert_grep -q 'tasks/distribute-ca-root.yml' "$PLAYBOOK"
  assert_grep -q 'SSL_CERT_FILE' "$DEPLOY_DIR/compose.local.yml"
  assert_grep -qE '\$\{AGW_UI_BIND:-127\.0\.0\.1\}:\$\{AGW_UI_PORT' "$DEPLOY_DIR/compose.yml"
  # Locally the UI publish is removed: the overlay !overrides the port list without it.
  assert_grep -qE 'ports: !override' "$DEPLOY_DIR/compose.local.yml"
  refute_grep -q 'AGW_UI_PORT' "$DEPLOY_DIR/compose.local.yml"
  # Admin-tier OIDC app in the Authentik catalog; the Caddy route is a PLAIN proxy.
  local cat="$REPO_ROOT/platform/services/authentik/deployment/app-catalog.yml"
  # Scoped to the catalog entry itself (its parsed mapping), not a line window after its key.
  command -v python3 >/dev/null || skip "python3 not installed"
  python3 -c 'import yaml' 2>/dev/null || skip "PyYAML not installed"
  run python3 -c 'import sys, yaml; a = yaml.safe_load(open(sys.argv[1]))["authentik_app_catalog"]["agentgateway"]; print(a["type"], a["tier"])' "$cat"
  [ "$status" -eq 0 ]
  [ "$output" = "oidc admin" ]
  local bp="$REPO_ROOT/platform/services/authentik/deployment/blueprints/agentgateway-oidc.yaml"
  [ -f "$bp" ]
  assert_grep -q 'client_secret: !Env AGENTGATEWAY_OIDC_CLIENT_SECRET' "$bp"
  refute_grep -qiE 'client_secret:\s*[A-Za-z0-9]{8,}' "$bp"
  assert_grep -qE 'host: "admin.inference.agent-cloud.test", upstream: "agentgateway:4001" \}' "$REPO_ROOT/platform/inventory/local-dev.yml.example"
  refute_grep -qE 'admin.inference.*forward_auth' "$REPO_ROOT/platform/inventory/local-dev.yml.example"
}

@test "agentgateway: local overlay trusts the COMBINED bundle (step-ca + public roots), built only in local_mode" {
  # SSL_CERT_FILE replaces the trust store; the local upstream is the public edge, so the file it
  # names must also carry the public roots. The deploy builds it only for local_mode, and the
  # step-ca-only bundle stays for the other consumers.
  assert_grep -qF 'SSL_CERT_FILE: /certs/ca-bundle-combined.crt' "$DEPLOY_DIR/compose.local.yml"
  refute_grep -qF 'SSL_CERT_FILE: /certs/step-ca-bundle.crt' "$DEPLOY_DIR/compose.local.yml"
  assert_grep -qF "_ca_root_combined_dest: \"{{ (_deploy_dir ~ '/certs/ca-bundle-combined.crt') if (local_mode | default(false) | bool) else '' }}\"" "$PLAYBOOK"
  assert_grep -qF 'Refuse a combined bundle when the play host holds no public roots' "$REPO_ROOT/platform/playbooks/tasks/distribute-ca-root.yml"
}

@test "agentgateway: admin port 15000 is never published" {
  # The admin listener stays on the container loopback (spec: "Admin interface
  # is not exposed"). Any `ports:` line carrying 15000 is a regression.
  refute_grep -E '^\s*-\s*".*15000' "$DEPLOY_DIR/compose.yml"
  refute_grep -E '^\s*-\s*".*15000' "$DEPLOY_DIR/compose.local.yml"
  # Pinned to the container loopback explicitly, not left to the upstream default.
  assert_grep -qE '^  adminAddr: 127\.0\.0\.1:15000$' "$CONFIG"
}

@test "agentgateway: the MCP loopback port is published by no compose file and no env value" {
  # The loopback gateway (agentgateway-mcp task 3.7) is unpublished: only the gateway's own call reaches
  # it. Every published container port, across the base file and both overlays, is one of the four that
  # existed before MCP. Parsed as YAML so a re-indented or re-quoted mapping cannot hide one.
  python3 - "$DEPLOY_DIR" <<'PY'
import pathlib
import sys
import yaml

class Loader(yaml.SafeLoader):
    pass

# podman-compose's `!override` tag wraps a plain sequence or mapping.
Loader.add_multi_constructor("!", lambda loader, suffix, node: loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode) else loader.construct_mapping(node))
root = pathlib.Path(sys.argv[1])
published = set()
for name in ("compose.yml", "compose.local.yml", "compose.tls.yml"):
    doc = yaml.load((root / name).read_text(), Loader=Loader)
    for service in (doc.get("services") or {}).values():
        for entry in service.get("ports") or []:
            published.add(str(entry).rsplit(":", 1)[-1])
assert published == {"4000", "4001", "19001", "19002"}, published
# No compose substitution value could publish it either: the port is not named in a compose file, and
# the env file template carries no bind or port value for it.
for name in ("compose.yml", "compose.local.yml", "compose.tls.yml", "templates/env.j2"):
    text = (root / name).read_text()
    assert "4002" not in text and "AGW_LOOPBACK" not in text, name
PY
}

@test "agentgateway: the MCP-enabled render is validated by the pinned image before any container is recreated" {
  # G5 / task 3.3: the one validation include follows the render, is unconditional (so a flag-true render
  # is always checked), and sits in Phase 1, before Phase 2 starts the containers.
  python3 - "$PLAYBOOK" <<'PY'
import sys
import yaml
plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
names = [p.get('name', '') for p in plays]
phase1 = next(i for i, n in enumerate(names) if n.startswith('Phase 1'))
phase2 = next(i for i, n in enumerate(names) if n.startswith('Phase 2'))
assert phase1 < phase2
tasks = plays[phase1]['tasks']
order = [t.get('name') for t in tasks]
validate = next(t for t in tasks if t.get('ansible.builtin.include_tasks') == 'tasks/agw-validate-config.yml')
assert 'when' not in validate
assert order.index('Manage secrets and render env + config') < order.index(validate['name'])
assert order.index('Require the rendered mcp block to carry its own strict key policy') < order.index(validate['name'])
assert not any(t.get('ansible.builtin.shell', '').find('deploy.sh') >= 0 and '--pull-only' not in t['ansible.builtin.shell'] for t in tasks)
PY
}

@test "agentgateway: config is a read-only bind mount; the only volume is the budget db" {
  local f="$DEPLOY_DIR/compose.yml"
  assert_grep -E './config.yaml:/config.yaml:ro' "$f"
  [ "$(grep -cE '^  [a-z-]+:$' <(sed -n '/^volumes:/,$p' "$f"))" -eq 1 ]
}

@test "agentgateway: compose has no hardcoded credentials or RFC1918 IPs" {
  local f="$DEPLOY_DIR/compose.yml"
  refute_grep -iE '(password|secret|token|api_key)\s*[:=]\s*["'\''0-9A-Za-z]{8}' "$f"
  refute_grep -E '192\.168\.|10\.[0-9]+\.|172\.(1[6-9]|2[0-9]|3[01])\.' "$f"
}

@test "agentgateway: deploy.sh is executable bash, sources common.sh, container-only, no secrets" {
  local f="$DEPLOY_DIR/deploy.sh"
  [ -f "$f" ] && [ -x "$f" ]
  head -1 "$f" | grep -qE '^#!/usr/bin/env bash'
  assert_grep -q 'common.sh' "$f"
  assert_grep -qE '\bcompose (pull|up)' "$f"
  assert_grep -q 'detect_runtime' "$f"
  # Lifecycle only — no secret generation / OpenBao interaction (Deploy Rule #2).
  refute_grep -iE 'openssl rand|secret_id|vault|\bbao |gen_secret|put_secret|get_secret' "$f"
}

@test "agentgateway: deploy.sh probes readiness from the sibling db container (image has no shell)" {
  # Not the host loopback: inside the local control plane that is the wrong vantage.
  assert_grep -q 'exec agentgateway-db wget' "$DEPLOY_DIR/deploy.sh"
  # By address, never by name: a VM named `agentgateway` resolved the name to the db
  # container itself (task 1215), so these once-pinned URLs were the bug.
  assert_grep -qF 'http://${addr}:19001/healthz/ready' "$DEPLOY_DIR/deploy.sh"
  assert_grep -qF 'gateway-addr.sh' "$DEPLOY_DIR/deploy.sh"
  refute_grep -qF 'http://agentgateway:' "$DEPLOY_DIR/deploy.sh"
  refute_grep -q '127.0.0.1' "$DEPLOY_DIR/deploy.sh"
  # The GATEWAY service block (up to the db block) carries no healthcheck; the db does.
  refute_grep -q 'healthcheck:' <(sed -n '/^  agentgateway:$/,/^  agentgateway-db:$/p' "$DEPLOY_DIR/compose.yml")
}

@test "agentgateway: rendered files are gitignored" {
  local f="$DEPLOY_DIR/.gitignore"
  assert_grep -qE '^\.env$' "$f"
  assert_grep -qE '^config\.yaml$' "$f"
}

@test "agentgateway: config template carries no literal credential — env ref + sha256 hashes only" {
  [ -f "$CONFIG" ]
  # Upstream key is the gateway's env reference, never the secret value.
  assert_grep -qF 'apiKey: $VLLM_API_KEY' "$CONFIG"
  refute_grep -qE 'apiKey:\s*\{\{ secrets' "$CONFIG"
  # Client keys are enrolled as hashes of the OpenBao value.
  assert_grep -qF "keyHash: sha256:{{ secrets['client_' ~ c] | hash('sha256') }}" "$CONFIG"
  # A plaintext `key:` exists only inside the local-dev-only flag branch, default off.
  # ...and only together with local_mode, so a prod inventory cannot enable it.
  assert_grep -qF "{% if (agw_plaintext_keys | default(false) | bool) and (local_mode | default(false) | bool) and c not in _internal_ids %}" "$CONFIG"
  [ "$(grep -cE '^\s*-\s*key:\s' "$CONFIG")" -eq 1 ]
  # The deploy refuses the flag outside local_mode instead of silently ignoring it.
  assert_grep -qF "not (agw_plaintext_keys | default(false) | bool) or (local_mode | default(false) | bool)" "$REPO_ROOT/platform/playbooks/deploy-agentgateway.yml"
  # strict: an unknown key is 401 at the gateway.
  assert_grep -qE '^\s*mode: strict' "$CONFIG"
  refute_grep -E '192\.168\.|10\.[0-9]+\.' "$CONFIG"
}

@test "agentgateway: the key loop is written once, in the shared macro every client apiKey policy calls" {
  # llm and mcp authenticate with the same key list; a second loop is where they would drift.
  python3 - "$CONFIG" <<'PY'
import re
import sys
text = open(sys.argv[1], encoding='utf-8').read()
macro = re.search(r"\{% macro apikey_policy\(.*?\{% endmacro %\}", text, re.S)
assert macro, "no apikey_policy macro"
inside, outside = macro.group(0), text.replace(macro.group(0), "")
assert text.count("{% macro apikey_policy(") == 1
# Only the shared macro may iterate over clients or emit their keys.
assert len(re.findall(r"\{%[-+]?\s*for\s+(?:c\s+in\b|\w+\s+in\s+identities\b)", text)) == 1, "duplicate client loop"
for needle in ("{% for c in identities %}", "secrets['client_' ~ c]", "keyHash: sha256:{{", "- key: {{"):
    assert needle in inside, needle
# Both private routes share one strict policy in the template. Allow its hash only here.
private = """
- name: {{ name }}
  gateways: [private]
  matches:
{% for path in paths %}
  - method: POST
    path: {exact: {{ path }}}
{% endfor %}
  policies:
    apiKey:
      mode: strict
      location:
        header:
          name: authorization
          prefix: 'Bearer '
      keys:
      - keyHash: sha256:{{ secrets.agw_unified_hop_key | hash('sha256') }}
        metadata:
          name: private-hop
    backendAuth:
"""
assert text.count("secrets.agw_unified_hop_key") == 1, "expected one private-hop key reference"
assert outside.count(private) == 1, "expected one strict private-hop policy"
outside = outside.replace(private, "", 1)
for needle in ("{% for c in", "secrets['client_'", "keyHash: sha256:{{", "- key: {{"):
    assert needle not in outside, needle
# Also reject literal and differently formatted hashes. The template header documents keyHash.
active = re.sub(r"\{#.*?#\}", "", outside, flags=re.S)
assert not re.search(r"""\bkeyHash['"]?\s*:""", active), "unexpected keyHash outside apikey_policy"
# The llm policy calls it with the legacy block and the limits.
llm = text.split("\nllm:\n", 1)[1]
assert re.search(r"\{\{ apikey_policy\(agw_identities \| default\(agw_clients \| default\(\[\]\)\), true, true\) \| trim\('\\n'\) \}\}", llm), "llm call shape"
PY
}

@test "agentgateway: observability — identity label on metrics and logs, never prompt content" {
  assert_grep -qE '^\s*metrics:$' "$CONFIG"
  assert_grep -qE '^\s*accessLog:$' "$CONFIG"
  refute_grep -qE '^\s*logging:$' "$CONFIG"
  [ "$(grep -c 'identity: apiKey.name' "$CONFIG")" -eq 3 ]
  # Source-template assertion only: config.yaml.j2 sets stdout, OTLP, and trace
  # path expressions. It does not render config or inspect emitted telemetry.
  [ "$(grep -c 'http.path: request.path' "$CONFIG")" -eq 3 ]
  # Key form only: a comment may NAME the fields it forbids.
  refute_grep -qE ':\s*llm\.(prompt|completion)\b' "$CONFIG"
}

@test "agentgateway: config template has no retry block and no request timeouts (design §3)" {
  refute_grep -qE '^\s*retry:' "$CONFIG"
  # Key form only — the header comment is allowed to NAME the knobs it leaves unset.
  refute_grep -qE '^\s*(requestTimeout|backendRequestTimeout):' "$CONFIG"
}

@test "agentgateway: limits — one global request bucket + a per-key token budget (needs the db)" {
  # v1.5.0 rejects `key` and `conditional` under llm.policies (verified 2026-09-17);
  # budgets are the per-identity control and require config.database.
  refute_grep -qE '^\s*key: apiKey' "$CONFIG"
  refute_grep -qE '^\s*conditional:' "$CONFIG"
  assert_grep -qE '^\s*-\s*type: requests' "$CONFIG"
  assert_grep -qE '^\s*unit: Tokens' "$CONFIG"
  assert_grep -qE '^\s*onBudgetExceeded: Block' "$CONFIG"
  assert_grep -qF 'url: $AGW_DATABASE_URL' "$CONFIG"
  refute_grep -qE 'postgresql://' "$CONFIG"
}

@test "agentgateway: own Postgres is internal-only, pinned, healthchecked, and gates the gateway start" {
  local f="$DEPLOY_DIR/compose.yml"
  assert_grep -qE 'docker\.io/library/postgres:16' "$f"
  assert_grep -q 'container_name: agentgateway-db' "$f"
  assert_grep -q 'pg_isready' "$f"
  assert_grep -q 'condition: service_healthy' "$f"
  assert_grep -q 'agentgateway-pg-data:/var/lib/postgresql/data' "$f"
  # No published port for the db: every `ports:` entry belongs to the gateway.
  [ "$(grep -c '^\s*ports:' "$f")" -eq 1 ]
  assert_grep -q 'wait_for_healthy agentgateway-db' "$DEPLOY_DIR/deploy.sh"
}

@test "agentgateway: upstream is the custom completions provider with an inventory baseUrl" {
  assert_grep -qE '^\s*custom:' "$CONFIG"
  assert_grep -qE '^\s*-\s*type: completions' "$CONFIG"
  # Responses is a declared upstream format, so /v1/responses passes through
  # natively instead of being translated to chat completions (task 2681).
  assert_grep -qE '^\s*-\s*type: responses' "$CONFIG"
  assert_grep -qF 'baseUrl: {{ agw_upstream_base_url }}' "$CONFIG"
}

@test "agentgateway: env template takes the upstream key from OpenBao, nothing literal" {
  local f="$DEPLOY_DIR/templates/env.j2"
  assert_grep -qF "VLLM_API_KEY={{ secrets.vllm_api_key | default('') }}" "$f"
  assert_grep -qF 'POSTGRES_PASSWORD={{ secrets.agw_db_password }}' "$f"
  refute_grep -iE '(password|secret|token|api_key)\s*[:=]\s*[A-Za-z0-9]{8,}' "$f"
  refute_grep -E '192\.168\.|10\.[0-9]+\.' "$f"
}

@test "agentgateway: deploy playbook is composable — manage-secrets, existing upstream key, renders both files" {
  [ -f "$PLAYBOOK" ]
  assert_grep -q 'tasks/manage-secrets.yml' "$PLAYBOOK"
  assert_grep -q 'include_tasks: tasks/assert-bao-transport.yml' "$PLAYBOOK"
  assert_grep -q 'tasks/place-monorepo.yml' "$PLAYBOOK"  # the preamble enables linger
  # The upstream key is never generated by the deploy. The declaration lives where
  # check-secrets can evaluate it too, and the deploy loads it from there.
  local decl="$REPO_ROOT/platform/playbooks/vars/secret-declarations/agentgateway.yml"
  assert_grep -q 'vars/secret-declarations/agentgateway.yml' "$PLAYBOOK"
  assert_grep -qE "'name': 'vllm_api_key', 'type': 'existing'" "$decl"
  assert_grep -qE "'name': 'agw_db_password', 'type': 'random'" "$decl"
  # An empty upstream key is refused unless the inventory says the upstream takes none.
  assert_grep -q 'Refuse to deploy without the upstream key when the upstream requires one' "$PLAYBOOK"
  assert_grep -qF "or not (agw_upstream_requires_key | default(true) | bool)" "$PLAYBOOK"
  assert_grep -qE "'name': 'agw_oidc_cookie_seed', 'type': 'random'" "$decl"
  assert_grep -qE 'src: env.j2, dest: .env, mode: "0600"' "$PLAYBOOK"
  assert_grep -qE 'src: config.yaml.j2, dest: config.yaml' "$PLAYBOOK"
  # Nothing beyond ansible-core: no collection-only filter.
  refute_grep -qE 'community\.general\.[a-z_]+' "$PLAYBOOK"
}

@test "agentgateway: playbook verifies through the one probe path, asserts the 401, puts no key on an argv" {
  # Every gateway probe outside Caddy is tasks/agw-probe.yml (task 6.1a). The client key reaches
  # exactly seventeen tasks (the keyed /v1 listing, completion and schema-constrained completion, the
  # opt-in OpenRouter completion, the OpenRouter and Anthropic refusal probes, the image listing, the opt-in image
  # request and the image refusal probe, the decision info, key, refusal and opt-in decision probes, and the four keyed
  # MCP probes), all includes of that file, and inside it
  # only a no_log `uri` header: no command or shell task ever sees it (a shell probe put it on wget's
  # argv, PR 221 Codex review).
  PROBE="$REPO_ROOT/platform/playbooks/tasks/agw-probe.yml"
  python3 - "$PLAYBOOK" "$PROBE" <<'PY'
import sys, yaml
def walk(tasks):
    for t in tasks or []:
        yield t
        for k in ("block", "rescue", "always"):
            yield from walk(t.get(k))
plays = yaml.safe_load(open(sys.argv[1]))
keyed = []
for play in plays:
    for t in walk(play.get("tasks")):
        body = {k: v for k, v in t.items() if k not in ("name", "when")}
        if "_resolved['client_" in str(body):
            keyed.append(t)
assert [t.get("name") for t in keyed] == [
    "An enrolled identity lists the served models",
    "An enrolled identity completes one chat request through the upstream",
    "An enrolled identity completes one schema-constrained request through the upstream",
    "An enrolled identity completes one OpenRouter request (opt-in)",
    "A service identity is refused an OpenRouter model",
    "A service identity is refused an Anthropic model",
    "An image identity lists the image models it may use",
    "Image probes: one real image request (agw_verify_image)",
    "An identity outside the image union is refused an image model (403 model_not_allowed)",
    "An admitted identity reaches the decision server's info endpoint",
    "The decision server accepts the gateway's decision key (a body it refuses before any decision)",
    "An identity outside the decision route is refused (401, never reaches the decision server)",
    "Decision probes: one real decision (agw_verify_decision)",
    "MCP: an enrolled identity initialises a session",
    "MCP: an enrolled identity lists the tools",
    "MCP: an enrolled identity makes one model call through the chat tool",
    "MCP: with MCP disabled a keyed initialize is not an MCP reply",
], [t.get("name") for t in keyed]
for t in keyed:
    assert t.get("ansible.builtin.include_tasks") == "tasks/agw-probe.yml", t.get("name")
    assert "_resolved['client_" in t["vars"]["_agwp_key"], t.get("name")
# Only the gateway's own refusal body counts; a 429 relayed from the upstream fails. One check in
# each task that reads a keyed /v1 answer (listing, completion, OpenRouter, Anthropic and image refusal
# probes, the image listing and the opt-in image request) and in each that reads an MCP answer (initialize, tool listing, model call), and nowhere else.
found = {}
for play in plays:
    for t in walk(play.get("tasks")):
        own = {k: v for k, v in t.items() if k not in ("block", "rescue", "always")}
        n = str(own).count("| trim) == 'rate limit exceeded'")
        if n:
            found[t.get("name")] = n
assert found == {
    "Keyed probes: note a policy refusal": 1,
    "Keyed probes: note a policy refusal of the completion": 1,
    "Keyed probes: keep the refusal's status, error code and bucket flag": 1,
    "Keyed probes: keep the Anthropic refusal's status, error code and bucket flag": 1,
    "Image probes: keep the image listing's status, listed ids and bucket flag": 1,
    "Image probes: keep the real request's status, image count and bucket flag": 1,
    "Image probes: keep the refusal's status, error code and bucket flag": 1,
    "MCP: keep the initialize response": 1,
    "MCP: keep the tool listing": 1,
    "MCP: keep the model call's response": 1,
}, found
probe = yaml.safe_load(open(sys.argv[2]))
assert not any(k in t for t in probe for k in ("ansible.builtin.command", "ansible.builtin.shell"))
call = next(t for t in probe if "ansible.builtin.uri" in t)
assert call.get("no_log") is True and "_agwp_key" in call["ansible.builtin.uri"]["headers"]
assert "_agwp_key" not in str({k: v for k, v in call["ansible.builtin.uri"].items() if k != "headers"})
# The raw result carries the request, so only a no_log copy of response fields leaves the file.
keep = next(t for t in probe if "ansible.builtin.set_fact" in t)
assert keep.get("no_log") is True and set(keep["ansible.builtin.set_fact"]["_agwp_out"]) == {"status", "content", "json", "msg", "rpc"}
PY
  python3 - "$PLAYBOOK" <<'PY'
import os
import sys
import yaml
plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
def walk(tasks):
    for task in tasks or []:
        yield task
        for key in ('block', 'rescue', 'always'):
            yield from walk(task.get(key))
tasks = [task for play in plays for task in walk(play.get('tasks'))]
# The pinned-image validation lives in the task file the deploy and the rollback share.
shared = os.path.join(os.path.dirname(sys.argv[1]), 'tasks', 'agw-validate-config.yml')
tasks += list(walk(yaml.safe_load(open(shared, encoding='utf-8'))))
for name in ('agw-personal-inputs.yml', 'agw-personal-keys.yml'):
    shared = os.path.join(os.path.dirname(sys.argv[1]), 'tasks', name)
    tasks += list(walk(yaml.safe_load(open(shared, encoding='utf-8'))))
validation = next(task for task in tasks if task.get('name', '').startswith('Validate the rendered config'))
no_log_tasks = {task.get('name') for task in tasks if task.get('no_log') is True}
sso_preflight = next(task for task in tasks if task.get('name') ==
                     'Validate enrolled personal SSO keys before gateway placement')
assert sso_preflight.get('ansible.builtin.include_tasks') == 'tasks/agw-personal-keys.yml'
sso_block = next(task for task in walk(yaml.safe_load(open(
    os.path.join(os.path.dirname(sys.argv[1]), 'tasks', 'agw-personal-keys.yml'), encoding='utf-8')))
    if task.get('name') == sso_preflight.get('name'))
assert sso_block.get('no_log') is True
assert [task.get('name') for task in sso_block.get('block', [])] == [
    'Authenticate to OpenBao for personal SSO key preflight',
    'Read stored gateway keys for personal SSO key preflight',
    'Require enrolled personal keys before gateway placement',
]
assert all('no_log' not in task for task in walk(sso_block['block']))
assert no_log_tasks == {
    'Require the rendered Compose image to match the reviewed pin',
    validation.get('name'),
    'Classify the validator result without exposing its output',
    'Normalize validator diagnostics to a protected allowlisted category',
    sso_block.get('name'),
}
PY
  refute_grep -qE "secrets\['client_" "$PLAYBOOK"
  refute_grep -qF 'read -r k' "$PLAYBOOK"
  # The identity is checked against, and asks for, only the models it may use; a 429 from the
  # gateway's own policy is reported as unproven, not failed as a routing fault.
  assert_grep -qF '.allowed_models' "$PLAYBOOK"
  assert_grep -qF 'model: "{{ _verify_models[0] }}"' "$PLAYBOOK"
  assert_grep -qF '(_keyed_models.status | default(-1) | int) == 429' "$PLAYBOOK"
  assert_grep -qF 'round-trip was NOT proven on this run' "$PLAYBOOK"
  # An unproven round-trip fails the deploy unless the operator accepts it, and that refusal
  # runs before the completion assert it would otherwise skip.
  assert_grep -qF "that: not (_verify_refused | bool) or (agw_verify_allow_unproven | default(false) | bool)" "$PLAYBOOK"
  assert_precedes "$PLAYBOOK" 'Refuse to report success when the round-trip was not proven' 'Require a completion the upstream produced'
  # Local-dev's verify runs in the Semaphore container, on the gateway's network.
  assert_grep -qF 'agw_verify_base_url=http://agentgateway:4000' "$REPO_ROOT/platform/playbooks/bootstrap-local-dev.yml"
  # Readiness stays on its own plain listener, probed from the sibling db container.
  assert_grep -q 'exec agentgateway-db wget' "$PLAYBOOK"
  assert_grep -qF 'http://{{ _gw_addr.stdout }}:19001/healthz/ready' "$PLAYBOOK"
  refute_grep -qF 'http://agentgateway:' "$PLAYBOOK"
  # The keyless refusal is the shared probe with no key, expecting 401.
  assert_grep -qF '(_agwp_out.status | int) == 401' "$PLAYBOOK"
  assert_grep -qE 'mode: "0644"' "$PLAYBOOK"
}

@test "agentgateway: clean-deploy composes clean-service then the deploy playbook" {
  local f="$REPO_ROOT/platform/playbooks/clean-deploy-agentgateway.yml"
  [ -f "$f" ]
  assert_grep -q 'tasks/clean-service.yml' "$f"
  assert_grep -q 'import_playbook: deploy-agentgateway.yml' "$f"
}

@test "agentgateway: Semaphore templates exist as code for deploy and clean deploy" {
  local f="$REPO_ROOT/platform/semaphore/templates.yml"
  assert_grep -q 'playbook: platform/playbooks/deploy-agentgateway.yml' "$f"
  assert_grep -q 'playbook: platform/playbooks/clean-deploy-agentgateway.yml' "$f"
  # And the worktree-bound local catalog, so `make local-deploy-agentgateway` runs the working tree.
  local l="$REPO_ROOT/platform/semaphore/templates-local.yml"
  assert_grep -q 'playbook: platform/playbooks/deploy-agentgateway.yml' "$l"
  assert_grep -q 'playbook: platform/playbooks/clean-deploy-agentgateway.yml' "$l"
}

@test "agentgateway: virtual-key management is code — rotate/revoke playbook, inventory-gated, no values printed" {
  local f="$REPO_ROOT/platform/playbooks/manage-agentgateway-client-key.yml"
  [ -f "$f" ]
  assert_grep -q 'import_playbook: preflight-target-group.yml' "$f"
  assert_grep -q 'include_tasks: tasks/assert-bao-transport.yml' "$f"
  # Store writes go through the shared merge task; revoke is a merge-patch null.
  assert_grep -q 'include_tasks: tasks/bao-merge-keys.yml' "$f"
  # Inventory is the source of who exists: rotate needs the name declared, revoke needs it gone.
  assert_grep -q '_client in _declared' "$f"
  assert_grep -q '_client not in _declared' "$f"
  # Always ends by re-rendering + reloading through the deploy playbook.
  assert_grep -q 'import_playbook: deploy-agentgateway.yml' "$f"
  # Handout is the existing site-config channel, never stdout: the report task names
  # the channel and carries no key value (scoped to that task, not the whole file).
  local report
  report=$(sed -n '/name: "Report (no values)"/,/^- name:/p' "$f")
  assert_contains "$report" 'backup-credentials-to-site-config.yml'
  refute_contains "$report" '_new_value'
  refute_contains "$report" "secrets["
  # Revoke goes through the shared merge task (no hand-rolled merge-patch here).
  assert_grep -q '_bm_remove:' "$f"
  refute_grep -q 'application/merge-patch+json' "$f"
  assert_grep -q 'playbook: platform/playbooks/manage-agentgateway-client-key.yml' "$REPO_ROOT/platform/semaphore/templates.yml"
  assert_grep -q 'playbook: platform/playbooks/manage-agentgateway-client-key.yml' "$REPO_ROOT/platform/semaphore/templates-local.yml"
}

# ── agw_ui_enabled: /v1 can ship before the Authentik client exists ─────────
# v1.5.0 fetches the OIDC discovery document when it loads config
# (`--validate-only` on a UI-on render fails "failed to decode oidc discovery
# response", 2026-09-22), so a UI-on gateway cannot even start before its
# Authentik provider exists. The flag renders the gateway without any of it.
_render_ui() {  # $1 = true|false|unset ; $5 optional trace sample ; renders into $BATS_TEST_TMPDIR/<name>
  command -v ansible-playbook >/dev/null || skip "ansible-playbook not installed"
  local flag="" logs="" traces="" sampling="" play="$BATS_TEST_TMPDIR/render.yml"
  [ "$1" != unset ] && flag="agw_ui_enabled: $1"
  [ "${3:-unset}" != unset ] && logs="agw_otlp_logs: $3"
  [ "${4:-unset}" != unset ] && traces="agw_otlp_traces: $4"
  [ "${5:-unset}" != unset ] && sampling="agw_trace_sampling: $5"
  cat >"$play" <<YML
- hosts: localhost
  gather_facts: false
  vars:
    $flag
    $logs
    $traces
    $sampling
    agw_otlp_host: "${2:-}"
    agw_clients: [workstation]
    agw_models: [{name: m}]
    agw_upstream_base_url: "http://upstream.invalid:8000/v1"
    secrets: {client_workstation: k, vllm_api_key: v, agw_db_password: p, agw_oidc_cookie_seed: s, agentgateway_oidc_client_secret: c}
  tasks:
    - ansible.builtin.template: {src: "$DEPLOY_DIR/templates/config.yaml.j2", dest: "$BATS_TEST_TMPDIR/config.yaml", mode: "0644"}
    - ansible.builtin.template: {src: "$DEPLOY_DIR/templates/env.j2", dest: "$BATS_TEST_TMPDIR/env", mode: "0600"}
YML
  ansible-playbook -i localhost, -c local "$play" >/dev/null
}

@test "agentgateway: OTLP log and trace switches render independently" {
  # Omitted switches default off even when the receiver address is declared.
  _render_ui false receiver.test:4317
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
assert 'tracing' not in config['config']
assert 'logging' not in config['config']
assert 'tracing' not in config['frontendPolicies']
assert 'otlp' not in config['frontendPolicies']['accessLog']
PY

  # Access logs only: OTLP fields include the discriminator, while stdout retains
  # its existing bounded identity and query-free path fields.
  _render_ui false receiver.test:4317 true false
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
assert 'tracing' not in config['frontendPolicies']
assert 'logging' not in config['config']
accessLog = config['frontendPolicies']['accessLog']
access = accessLog['otlp']
assert access['host'] == 'receiver.test:4317'
stdout_add = accessLog['add']
otlp_add = access['fields']['add']
assert stdout_add['identity'] == 'apiKey.name'
assert 'signal' not in stdout_add
assert otlp_add['signal'] == '"access-log"'
assert otlp_add['service'] == '"agentgateway"'
assert otlp_add['identity'] == 'apiKey.name'
assert stdout_add['http.path'] == otlp_add['http.path'] == 'request.path'
assert 'request.uri' not in otlp_add
assert 'request.pathAndQuery' not in otlp_add.values()
PY

  # Traces only: tracing remains gated and does not imply access-log export.
  _render_ui false receiver.test:4317 false true
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
assert 'otlp' not in config['frontendPolicies']['accessLog']
tracing = config['frontendPolicies']['tracing']
assert tracing['host'] == 'receiver.test:4317'
assert tracing['randomSampling'] == 0.1
assert tracing['clientSampling'] is False
assert tracing['resources']['service.name'] == '"agentgateway"'
assert tracing['attributes']['http.path'] == 'request.path'
assert 'signal' not in tracing['attributes']
PY

  # An explicit random rate changes only random sampling; client traceparents
  # remain unable to opt requests into tracing.
  _render_ui false receiver.test:4317 false true 0.05
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
tracing = config['frontendPolicies']['tracing']
assert tracing['randomSampling'] == 0.05
assert tracing['clientSampling'] is False
PY

  # Both signals can be enabled together.
  _render_ui false receiver.test:4317 true true
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
assert 'tracing' in config['frontendPolicies']
assert 'otlp' in config['frontendPolicies']['accessLog']
PY

  _render_ui false
  refute_grep -qE '^  tracing:' "$BATS_TEST_TMPDIR/config.yaml"
  python3 - "$BATS_TEST_TMPDIR/config.yaml" <<'PY'
import sys
import yaml
config = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
stdout_add = config['frontendPolicies']['accessLog']['add']
assert stdout_add['identity'] == 'apiKey.name'
assert stdout_add['http.path'] == 'request.path'
assert 'signal' not in stdout_add
assert 'otlp' not in config['frontendPolicies']['accessLog']
PY
}

@test "agentgateway: shared trace rollout gate runs before OpenBao and deploy" {
  python3 - "$PLAYBOOK" <<'PY'
import sys
import yaml
plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
phase = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage agentgateway secrets')
tasks = phase['tasks']
names = [task['name'] for task in tasks]
gate = names.index('Require the recorded trace rollout gate before gateway tracing')
assert tasks[gate]['ansible.builtin.include_tasks'] == 'tasks/assert-o11y-trace-rollout.yml'
assert tasks[gate]['when'] == 'agw_otlp_traces | default(false) | bool'
receiver = tasks[names.index('Require a declared o11y receiver for agentgateway OTLP')]
assert receiver['when'] == "agw_otlp_host | default('') | length > 0"
sampling = tasks[names.index('Require valid sampling when agentgateway traces are enabled')]
assert sampling['when'] == 'agw_otlp_traces | default(false) | bool'
address_guard = tasks[names.index('Refuse an OTLP receiver address without an enabled signal')]
switch_guard = tasks[names.index('Refuse an OTLP signal without its receiver address')]
assert address_guard['when'] == "agw_otlp_host | default('') | length > 0"
assert 'agw_otlp_logs' in address_guard['ansible.builtin.assert']['fail_msg']
assert 'agw_otlp_traces' in address_guard['ansible.builtin.assert']['fail_msg']
assert 'agw_otlp_host' in switch_guard['ansible.builtin.assert']['that'][0]
assert 'agw_otlp_logs' in switch_guard['ansible.builtin.assert']['fail_msg']
assert 'agw_otlp_traces' in switch_guard['ansible.builtin.assert']['fail_msg']
assert names.index(address_guard['name']) < names.index('Manage secrets and render env + config')
assert names.index(switch_guard['name']) < names.index('Manage secrets and render env + config')
assert gate < names.index('Refuse a cleartext OpenBao endpoint')
assert gate < names.index('Manage secrets and render env + config')
tempo = tasks[names.index("Require the declared receiver's Tempo to answer before gateway tracing")]
assert tempo['when'] == 'agw_otlp_traces | default(false) | bool'
assert names.index("Require the gateway host to reach Alloy's declared OTLP listener") < names.index('Manage secrets and render env + config')
reachability = tasks[names.index("Require the gateway host to reach Alloy's declared OTLP listener")]
assert reachability['when'] == "agw_otlp_host | default('') | length > 0"
verify = next(play for play in plays if play.get('name') == 'Phase 3: Verify agentgateway')['tasks']
verify_names = [task['name'] for task in verify]
metric = next(task for task in verify if task['name'] == 'Require the receiver to collect the restarted gateway')
assert metric['delegate_to'] == "{{ groups.get('o11y_svc', []) | first | default(inventory_hostname) }}"
assert 'agentgateway_config_synchronized' in metric['ansible.builtin.command']['argv'][-1]
assert 'timestamp(agentgateway_config_synchronized{job="agentgateway"}) and agentgateway_config_synchronized{job="agentgateway"} == 1' in metric['ansible.builtin.command']['argv'][-1]
assert verify_names.index('Readiness listener answers (via the compose network)') < verify_names.index(metric['name'])
mark = next(task for task in verify if task['name'] == 'Mark gateway readiness time on the receiver')
assert verify_names.index(mark['name']) < verify_names.index(metric['name'])
assert metric['retries'] > 1 and metric['delay'] > 0
assert 'not ansible_check_mode' in metric['when']
assert any('agentgateway_metrics_address is defined' in condition for condition in metric['when'])
assert all('agw_otlp_host' not in condition for condition in metric['when'])
assert any('agentgateway_metrics_address is defined' in condition for condition in mark['when'])
assert all('agw_otlp_host' not in condition for condition in mark['when'])
assert '_gateway_ready_epoch.stdout' in metric['until']
assert '_gateway_metric_gate.rc == 0' in metric['until']
dry = next(task for task in verify if task['name'] == 'Dry run: is agentgateway running?')
assert '--format' in dry['ansible.builtin.command']['argv']
assert '.State.Running' in dry['ansible.builtin.command']['argv'][-2]
for name in verify_names:
    if name.startswith('Dry run, agentgateway'):
        task = next(task for task in verify if task['name'] == name)
        assert "_dry_container.stdout | trim != 'true'" in task['when'][-1]
PY
}

@test "agentgateway: a declared OTLP receiver requires at least one signal switch" {
  python3 - "$PLAYBOOK" <<'PY'
import sys
import yaml
from jinja2 import Environment

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
phase = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage agentgateway secrets')
tasks = phase['tasks']
task = next(task for task in tasks if task['name'] == 'Refuse an OTLP receiver address without an enabled signal')
expression = Environment()
expression.filters['bool'] = bool

def evaluate(source, variables):
    if isinstance(source, bool):
        return source
    return expression.from_string('{{ (' + source + ') }}').render(**variables).lower() == 'true'

host_only = {'agw_otlp_host': 'receiver.test:4317'}
assert evaluate(task['when'], host_only)
assert not all(evaluate(check, host_only) for check in task['ansible.builtin.assert']['that'])
logs_only = host_only | {'agw_otlp_logs': True}
assert evaluate(task['when'], logs_only)
assert all(evaluate(check, logs_only) for check in task['ansible.builtin.assert']['that'])
assert 'agw_otlp_logs' in task['ansible.builtin.assert']['fail_msg']
assert 'agw_otlp_traces' in task['ansible.builtin.assert']['fail_msg']
PY
}

@test "agentgateway: either OTLP signal switch requires a receiver address" {
  python3 - "$PLAYBOOK" <<'PY'
import sys
import yaml
from jinja2 import Environment

plays = yaml.safe_load(open(sys.argv[1], encoding='utf-8'))
phase = next(play for play in plays if play.get('name') == 'Phase 1: Place repo + manage agentgateway secrets')
tasks = phase['tasks']
task = next(task for task in tasks if task['name'] == 'Refuse an OTLP signal without its receiver address')
expression = Environment()
expression.filters['bool'] = bool

def evaluate(source, variables):
    if isinstance(source, bool):
        return source
    return expression.from_string('{{ (' + source + ') }}').render(**variables).lower() == 'true'

when = task['when'] if isinstance(task['when'], list) else [task['when']]
for switch in ('agw_otlp_logs', 'agw_otlp_traces'):
    missing_receiver = {switch: True}
    assert all(evaluate(condition, missing_receiver) for condition in when)
    assert not all(evaluate(check, missing_receiver) for check in task['ansible.builtin.assert']['that'])
    declared_receiver = missing_receiver | {'agw_otlp_host': 'receiver.test:4317'}
    assert all(evaluate(check, declared_receiver) for check in task['ansible.builtin.assert']['that'])
assert 'agw_otlp_logs' in task['ansible.builtin.assert']['fail_msg']
assert 'agw_otlp_traces' in task['ansible.builtin.assert']['fail_msg']
PY
}

@test "agentgateway: UI on by default — listener, OIDC policy, playground route, OIDC env" {
  _render_ui unset
  assert_grep -qE '^    port: 4001$' "$BATS_TEST_TMPDIR/config.yaml"
  assert_grep -qE '^    oidc:$' "$BATS_TEST_TMPDIR/config.yaml"
  assert_grep -qF 'gateways: [default, ui]' "$BATS_TEST_TMPDIR/config.yaml"
  assert_grep -q '^AGW_OIDC_CLIENT_SECRET=' "$BATS_TEST_TMPDIR/env"
  assert_grep -q '^OIDC_COOKIE_SECRET=' "$BATS_TEST_TMPDIR/env"
}

@test "agentgateway: agw_ui_enabled=false renders no UI listener, no OIDC, /v1 on default only" {
  _render_ui false
  refute_grep -q 'port: 4001' "$BATS_TEST_TMPDIR/config.yaml"
  refute_grep -qE '^ui:|oidc:|jwt\.groups' "$BATS_TEST_TMPDIR/config.yaml"
  assert_grep -qF 'gateways: [default]' "$BATS_TEST_TMPDIR/config.yaml"
  # The API itself is untouched: still strict apiKey in front of the upstream.
  assert_grep -qF 'mode: strict' "$BATS_TEST_TMPDIR/config.yaml"
  assert_grep -qF 'baseUrl: http://upstream.invalid:8000/v1' "$BATS_TEST_TMPDIR/config.yaml"
  refute_grep -q 'OIDC' "$BATS_TEST_TMPDIR/env"
}

@test "agentgateway: the config store is read-only whether or not the UI is on" {
  for ui in true false; do
    _render_ui "$ui"
    assert_grep -qxF "UI_READ_ONLY=true" "$BATS_TEST_TMPDIR/env"
  done
}

@test "agentgateway: agw_ui_enabled=false drops the Authentik shared read from the deploy" {
  local blk
  blk=$(sed -n '/_shared_reads: >-/,/_env_templates:/p' "$PLAYBOOK")
  assert_grep -qF "if (agw_ui_enabled | default(true) | bool) else []" <<<"$blk"
  assert_grep -qF "'read_keys': ['agentgateway_oidc_client_secret']" <<<"$blk"
}

@test "agentgateway: gateway-addr.sh prints the gateway's address on the db's network" {
  # Task 1215: the VM is named `agentgateway`, podman 4.x seeds container /etc/hosts
  # from the host's, and the db container resolved the service name to itself.
  cat > "$BATS_TEST_TMPDIR/engine" <<'STUB'
#!/usr/bin/env bash
case "$2" in
  agentgateway-db) [ "${NO_NET:-0}" = 1 ] || echo "agentgateway_agentgateway " ;;
  agentgateway) case "$4" in *'"agentgateway_agentgateway"'*) echo "192.0.2.7" ;; esac ;;
esac
STUB
  chmod +x "$BATS_TEST_TMPDIR/engine"
  run env CONTAINER_ENGINE="$BATS_TEST_TMPDIR/engine" "$DEPLOY_DIR/gateway-addr.sh"
  [ "$status" -eq 0 ]
  [ "$output" = "192.0.2.7" ]
  run env CONTAINER_ENGINE="$BATS_TEST_TMPDIR/engine" NO_NET=1 "$DEPLOY_DIR/gateway-addr.sh"
  [ "$status" -ne 0 ]
  assert_contains "$output" "agentgateway-db is on no network"
}
