import importlib.util
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import harness_sandbox
import pytest
import yaml
from ansible_python import needs_ansible
from jinja2 import Environment, StrictUndefined, Undefined

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "platform/services/o11y/deployment"
POLICY = yaml.safe_load(
    (ROOT / "platform/playbooks/vars/o11y-metric-labels.yml").read_text(encoding="utf-8")
)["_o11y_forbidden_metric_label_names_regex"]
LIMITS = {
    "body_size_limit_bytes": 16 * 1024 * 1024,
    "sample_limit": 10000,
    "label_limit": 64,
    "label_name_length_limit": 128,
    "label_value_length_limit": 2048,
}
# Deterministic synthetic host from the canonical RFC1918 test network; this is
# not derived from any site inventory or deployment topology.
PRIVATE_TEST_IP = str(ipaddress.ip_network("192.168.0.0/16")[20])
FILTER_PATH = ROOT / "platform/playbooks/filter_plugins/o11y_scrape_budget.py"
FILTER_SPEC = importlib.util.spec_from_file_location("o11y_scrape_budget", FILTER_PATH)
assert FILTER_SPEC and FILTER_SPEC.loader
BUDGET = importlib.util.module_from_spec(FILTER_SPEC)
FILTER_SPEC.loader.exec_module(BUDGET)
LIMIT_FIELDS = {
    "body_size_limit": f"{LIMITS['body_size_limit_bytes']}B",
    "sample_limit": LIMITS["sample_limit"],
    "label_limit": LIMITS["label_limit"],
    "label_name_length_limit": LIMITS["label_name_length_limit"],
    "label_value_length_limit": LIMITS["label_value_length_limit"],
}


def _mandatory(value):
    if isinstance(value, Undefined):
        raise ValueError("production scrape budgets must be declared in inventory")
    return value


def _environment():
    env = Environment(undefined=StrictUndefined)
    env.filters["to_json"] = json.dumps
    env.filters["bool"] = bool
    env.filters["mandatory"] = _mandatory
    env.filters["o11y_effective_scrape_limits"] = BUDGET.o11y_effective_scrape_limits
    return env


def _production_validator_accepts(**values):
    tasks = yaml.safe_load(
        (ROOT / "platform/playbooks/tasks/assert-o11y-scrape-limits.yml").read_text(encoding="utf-8")
    )
    env = Environment(undefined=StrictUndefined)
    env.filters["bool"] = bool
    env.tests["integer"] = lambda value: isinstance(value, int) and not isinstance(value, bool)
    env.tests["boolean"] = lambda value: isinstance(value, bool)
    env.tests["mapping"] = lambda value: isinstance(value, dict)
    context = {
        "local_mode": False,
        "o11y_scrape_limits_reviewed": True,
        "o11y_scrape_limits": LIMITS.copy(),
        **values,
    }
    for task in tasks:
        assertion = task.get("ansible.builtin.assert")
        if assertion is None:
            continue
        conditions = assertion["that"]
        if isinstance(conditions, str):
            conditions = [conditions]
        if not all(env.compile_expression(condition)(**context) for condition in conditions):
            return False
    return True


def _render_yaml(name, **values):
    source = (DEPLOY / "templates" / name).read_text(encoding="utf-8")
    return yaml.safe_load(_environment().from_string(source).render(**values))


def _render_alloy(**values):
    return _environment().from_string(
        (DEPLOY / "templates/config.alloy.j2").read_text(encoding="utf-8")
    ).render(**values)


def _render_journal(components):
    """journal.alloy.j2 rendered as the deploy renders it: Ansible sets trim_blocks (the loop needs it)."""
    env = Environment(undefined=StrictUndefined, trim_blocks=True)
    env.filters["to_json"] = json.dumps
    env.filters["bool"] = bool
    return env.from_string(
        (DEPLOY / "templates/journal.alloy.j2").read_text(encoding="utf-8")
    ).render(
        o11y_journal_components=components,
        o11y_otlp_bind="otlp.internal.test",
        o11y_otlp_port=4317,
        o11y_otlp_tls_enabled=False,
    )


def _assert_bounded(job, sample_limit=None):
    assert job["body_size_limit"] == LIMIT_FIELDS["body_size_limit"]
    assert job["sample_limit"] == (LIMIT_FIELDS["sample_limit"] if sample_limit is None else sample_limit)
    for key in ("label_limit", "label_name_length_limit", "label_value_length_limit"):
        assert job[key] == LIMIT_FIELDS[key]


def _alloy_prometheus_relabel_rules(rendered):
    component = rendered.split('prometheus.relabel "bounded_labels" {', 1)[1].split(
        'prometheus.remote_write "local"', 1
    )[0]
    rules = []
    for body in re.findall(r"\brule\s*\{([^{}]*)\}", component):
        fields = {}
        for name, value in re.findall(r"^\s*(\w+)\s*=\s*(.+?)\s*$", body, re.MULTILINE):
            fields[name] = json.loads(value)
        rules.append(fields)
    return rules


def _apply_alloy_prometheus_relabel_rules(labels, rules):
    labels = labels.copy()
    for rule in rules:
        action = rule.get("action", "replace")
        supported_fields = {
            "labeldrop": {"action", "regex"},
            "replace": {
                "action", "source_labels", "regex", "replacement", "target_label", "separator"
            },
        }.get(action)
        if supported_fields is None:
            raise AssertionError(f"unexpected relabel action in bounded_labels: {action}")
        unsupported_fields = set(rule) - supported_fields
        if unsupported_fields:
            raise AssertionError(
                f"unsupported relabel rule fields for {action}: {sorted(unsupported_fields)}"
            )

        if action == "labeldrop":
            pattern = re.compile(rule["regex"])
            labels = {name: value for name, value in labels.items() if not pattern.fullmatch(name)}
        elif action == "replace":
            source = rule.get("separator", ";").join(
                labels.get(name, "") for name in rule.get("source_labels", [])
            )
            match = re.fullmatch(rule.get("regex", "(.*)"), source)
            if match:
                replacement = re.sub(
                    r"\$(\d+)",
                    lambda group, match=match: match.group(int(group.group(1))) or "",
                    rule.get("replacement", "$1"),
                )
                labels[rule["target_label"]] = replacement
    return labels


def test_alloy_relabel_evaluator_rejects_unsupported_fields():
    rule = {
        "action": "replace",
        "source_labels": [],
        "regex": "(.*)",
        "replacement": "inventory-cluster",
        "target_label": "cluster",
        "unexpected": "ignored",
    }
    with pytest.raises(AssertionError, match="unsupported relabel rule fields for replace"):
        _apply_alloy_prometheus_relabel_rules({}, [rule])


def test_alloy_relabel_evaluator_rejects_unsupported_actions():
    rule = {
        "action": "hashmod",
        "source_labels": ["cluster"],
        "modulus": 2,
        "target_label": "cluster_hash",
    }
    with pytest.raises(AssertionError, match="unexpected relabel action in bounded_labels: hashmod"):
        _apply_alloy_prometheus_relabel_rules({"cluster": "inventory-cluster"}, [rule])


def test_alloy_compose_environment_forwards_bounded_scrape_budgets_without_secrets():
    compose = yaml.safe_load((DEPLOY / "compose.yml").read_text(encoding="utf-8"))
    alloy = compose["services"]["alloy"]
    expected = {
        "O11Y_SCRAPE_SAMPLE_LIMIT": "${O11Y_SCRAPE_SAMPLE_LIMIT:-2000}",
        "O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES": "${O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES:-16777216}",
        "O11Y_SCRAPE_LABEL_LIMIT": "${O11Y_SCRAPE_LABEL_LIMIT:-64}",
        "O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT": "${O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT:-128}",
        "O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT": "${O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT:-2048}",
    }

    assert alloy["environment"] == expected
    assert "env_file" not in alloy


def test_alloy_socket_discovery_and_container_metrics_render_only_in_local_mode():
    template = _environment().from_string(
        (DEPLOY / "templates/config.alloy.j2").read_text(encoding="utf-8")
    )
    values = {
        "o11y_cluster": "test-cluster",
        "_o11y_forbidden_metric_label_names_regex": POLICY,
    }
    local = template.render(**values, local_mode=True)
    production = template.render(**values, local_mode=False)

    for component in (
        'discovery.docker "containers"',
        'loki.source.docker "default"',
        'discovery.relabel "metrics"',
        'prometheus.scrape "local_containers"',
        'prometheus.relabel "bounded_labels"',
        'prometheus.remote_write "local"',
    ):
        assert component in local
        assert component not in production

    assert f"regex  = {json.dumps(POLICY)}" in local
    assert f"regex  = {json.dumps(POLICY)}" not in production

    for component in (
        'loki.write "default"',
        'otelcol.receiver.otlp "traces"',
        'otelcol.receiver.otlp "conformance"',
        'otelcol.exporter.otlp "tempo"',
    ):
        assert component in local
        assert component in production
    assert "unix:///var/run/docker.sock" not in production


def test_availability_source_renders_bounded_native_components_and_preserves_self_monitor():
    prepared = {
        "enabled": True,
        "limits": {"max_targets": 1, "max_total_timeout_seconds": 10, "max_series": 6},
        "targets": [{
            "module_name": "health_01", "target_id": "service:alpha",
            "service_identity": "alpha", "environment": "production", "cluster": "prod-cluster",
            "endpoint": f"https://{PRIVATE_TEST_IP}/healthz", "expected_status_codes": [200],
            "tls_server_name": "health.example.invalid", "trust": "system",
            "interval_seconds": 60, "scrape_timeout_seconds": 20,
            "probe_timeout_seconds": 10, "body_size_limit_bytes": 4096,
            "samples_per_scrape": 64,
            "blackbox_config": json.dumps({"modules": {"health_01": {
                "prober": "http", "timeout": "10s", "http": {
                    "method": "GET", "valid_status_codes": [200],
                    "follow_redirects": False, "proxy_from_environment": False,
                    "body_size_limit": "4096B",
                    "tls_config": {"insecure_skip_verify": False, "server_name": "health.example.invalid"},
                },
            }}}, sort_keys=True, separators=(",", ":")),
        }],
    }
    rendered = _render_alloy(
        local_mode=False, _o11y_availability=prepared,
        o11y_cluster="prod-cluster", o11y_environment="production",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )
    assert 'prometheus.exporter.blackbox "health_01"' in rendered
    assert 'job_name = "o11y-availability"' in rendered
    assert 'instance = "service:alpha"' in rendered
    assert 'labels = {\n      service = "alpha",' in rendered
    assert '"service": "alpha"' not in rendered
    assert 'probe_http_status_code|scrape_samples_scraped|scrape_body_size_bytes' in rendered
    assert "proxy_from_environment" in rendered and "insecure_skip_verify" in rendered
    assert 'prometheus.scrape "alloy_self"' in rendered
    assert '"__address__" = "127.0.0.1:12345"' in rendered
    assert '"instance" = "alloy:12345"' in rendered
    assert '\\"body_size_limit\\":\\"4096B\\"' in rendered  # blackbox health-response cap
    availability_scrape = rendered.split('prometheus.scrape "health_01" {', 1)[1].split("\n}", 1)[0]
    self_scrape = rendered.split('prometheus.scrape "alloy_self" {', 1)[1].split("\n}", 1)[0]
    assert 'body_size_limit = sys.env("O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES") + "B"' in availability_scrape
    assert 'body_size_limit = "4096B"' not in availability_scrape
    assert 'body_size_limit = sys.env("O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES") + "B"' in self_scrape
    for field, env_name in (
        ("label_limit", "O11Y_SCRAPE_LABEL_LIMIT"),
        ("label_name_length_limit", "O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT"),
        ("label_value_length_limit", "O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT"),
    ):
        expression = f'{field} = encoding.from_json(sys.env("{env_name}"))'
        assert expression in availability_scrape
        assert expression in self_scrape
    assert 'sample_limit = 64' in availability_scrape
    assert 'sample_limit = encoding.from_json(sys.env("O11Y_SCRAPE_SAMPLE_LIMIT"))' not in availability_scrape
    assert 'sample_limit = encoding.from_json(sys.env("O11Y_SCRAPE_SAMPLE_LIMIT"))' in self_scrape
    assert "extra_metrics = true" in availability_scrape
    assert "extra_metrics = true" in self_scrape
    assert 'prometheus.remote_write "local"' in rendered
    assert 'target_label  = "environment"' in rendered


def test_availability_off_leaves_alloy_probe_and_self_scrape_absent():
    rendered = _render_alloy(
        local_mode=False, o11y_cluster="prod-cluster", o11y_environment="production",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )
    assert "prometheus.exporter.blackbox" not in rendered
    assert 'prometheus.scrape "alloy_self"' not in rendered
    assert 'prometheus.remote_write "local"' not in rendered


def test_availability_source_budget_consumer_keeps_prometheus_body_unavailable_and_native_positive():
    prometheus = {
        "status": "observed", "source": "prometheus", "intended_source": "prometheus",
        "matches_intended": True,
        "evidence": {
            "status": "observed", "source": "prometheus",
            "alloy_self": {"up": 1, "scrape_samples_scraped": 415},
            "scrape_body_size_bytes": {
                "status": "unavailable", "reason": "legacy_extra_scrape_metrics_not_enabled",
            },
        },
    }
    assert BUDGET.o11y_availability_source_coverage(prometheus) == {
        "status": "observed", "source": "prometheus", "matches_intended": True,
        "sample_count": 1, "probe_failed_count": 0, "scrape_failed_count": 0,
        "body_counter": "not_exposed_by_legacy_prometheus",
    }
    prom_native_absence = json.loads(json.dumps(prometheus))
    prom_native_absence["evidence"]["native_components"] = {
        "status": "observed", "reason": "native_components_absent", "component_count": 3,
    }
    assert BUDGET.o11y_availability_source_coverage(prom_native_absence) == {
        "status": "observed", "source": "prometheus", "matches_intended": True,
        "sample_count": 1, "probe_failed_count": 0, "scrape_failed_count": 0,
        "body_counter": "not_exposed_by_legacy_prometheus", "native_components": "absent",
    }
    prom_native_absence["evidence"]["native_components"]["reason"] = "component_status_unavailable"
    assert BUDGET.o11y_availability_source_coverage(prom_native_absence)["status"] == "unavailable"
    malformed_prometheus = json.loads(json.dumps(prometheus))
    malformed_prometheus["evidence"]["scrape_body_size_bytes"] = {"status": "observed", "value": 0}
    assert BUDGET.o11y_availability_source_coverage(malformed_prometheus)["status"] == "unavailable"
    bool_self_up = json.loads(json.dumps(prometheus))
    bool_self_up["evidence"]["alloy_self"]["up"] = True
    float_self_up = json.loads(json.dumps(prometheus))
    float_self_up["evidence"]["alloy_self"]["up"] = 1.0
    for malformed in (bool_self_up, float_self_up):
        assert BUDGET.o11y_availability_source_gate_diagnostic({
            "rc": 0, "stdout": json.dumps(malformed), "stderr": "",
        }) == "producer_evidence_invalid"

    native_intended_but_prom_current = json.loads(json.dumps(prometheus))
    native_intended_but_prom_current.update(intended_source="alloy", matches_intended=False)
    projected = BUDGET.o11y_availability_source_coverage(native_intended_but_prom_current)
    assert projected["status"] == "observed" and projected["source"] == "prometheus"
    assert projected["matches_intended"] is False
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 0, "stdout": json.dumps(native_intended_but_prom_current), "stderr": "",
    }) == "producer_mismatch"
    inconsistent_source_match = json.loads(json.dumps(native_intended_but_prom_current))
    inconsistent_source_match["matches_intended"] = True
    assert BUDGET.o11y_availability_source_coverage(inconsistent_source_match)["status"] == "unavailable"
    missing_native = {
        "status": "unavailable", "reason": "native_source_unavailable", "source": "unknown",
        "intended_source": "unknown", "matches_intended": False,
    }
    assert BUDGET.o11y_availability_source_coverage(missing_native) == {
        "status": "unavailable", "reason": "native_source_unavailable", "source": "unknown",
    }

    limits = {
        "body_size_limit": 16_777_216, "sample_limit": 1000, "label_limit": 64,
        "label_name_length_limit": 128, "label_value_length_limit": 2048,
    }
    native = {
        "status": "observed", "source": "alloy", "intended_source": "alloy",
        "matches_intended": True,
        "evidence": {
            "status": "observed", "source": "alloy",
            "detail": {
                "status": "observed", "reason": "fixed_native_components_loaded", "target_count": 1,
                "targets": [{
                    "target_id": "service:api",
                    "status": "observed",
                    "probe_health": "down",
                    "limits": limits,
                }],
                "alloy_self": {"status": "observed", "limits": limits},
            },
            "samples": {
                "status": "observed", "reason": "fresh_native_samples", "freshness_seconds": 300,
                "alloy_self": {"status": "observed", "scrape_up": 1,
                                "scrape_samples_scraped": 415, "scrape_body_size_bytes": 73_675},
                "targets": [{
                    "target_id": "service:api", "status": "observed", "scrape_up": 1,
                    "probe_success": 0, "probe_http_status_code": 503, "probe_duration_seconds": "0.25",
                    "scrape_samples_scraped": 17, "scrape_body_size_bytes": 2034,
                }],
            },
        },
    }
    assert BUDGET.o11y_availability_source_coverage(native) == {
        "status": "observed", "source": "alloy", "matches_intended": True,
        "sample_count": 1, "probe_failed_count": 1, "scrape_failed_count": 0,
        "body_counter": "observed_positive",
    }

    malformed_native = []
    unknown_loaded_limit = json.loads(json.dumps(native))
    unknown_loaded_limit["evidence"]["detail"]["alloy_self"]["limits"]["unknown"] = "SENTINEL"
    malformed_native.append(unknown_loaded_limit)
    oversized_loaded_limit = json.loads(json.dumps(native))
    oversized_loaded_limit["evidence"]["detail"]["targets"][0]["limits"]["sample_limit"] = 100_001
    malformed_native.append(oversized_loaded_limit)
    bool_probe_success = json.loads(json.dumps(native))
    bool_probe_success["evidence"]["samples"]["targets"][0]["probe_success"] = True
    malformed_native.append(bool_probe_success)
    bool_http_status = json.loads(json.dumps(native))
    bool_http_status["evidence"]["samples"]["targets"][0]["probe_http_status_code"] = True
    malformed_native.append(bool_http_status)
    nonfinite_duration = json.loads(json.dumps(native))
    nonfinite_duration["evidence"]["samples"]["targets"][0]["probe_duration_seconds"] = "Infinity"
    malformed_native.append(nonfinite_duration)
    for malformed in malformed_native:
        assert BUDGET.o11y_availability_source_gate_diagnostic({
            "rc": 0, "stdout": json.dumps(malformed), "stderr": "",
        }) == "producer_evidence_invalid"


def test_availability_source_gate_diagnostic_accepts_only_bounded_valid_helper_results():
    observed = {
        "status": "observed", "source": "prometheus", "intended_source": "prometheus",
        "matches_intended": True,
        "evidence": {
            "status": "observed", "source": "prometheus",
            "alloy_self": {"up": 1, "scrape_samples_scraped": 415},
            "scrape_body_size_bytes": {
                "status": "unavailable", "reason": "legacy_extra_scrape_metrics_not_enabled",
            },
        },
    }
    result = {"rc": 0, "stdout": json.dumps(observed), "stderr": ""}
    assert BUDGET.o11y_availability_source_gate_diagnostic(result) == "producer_observed"

    known_failure = {
        "status": "unavailable", "reason": "native_source_stale", "source": "unknown",
        "intended_source": "unknown", "matches_intended": False,
    }
    assert BUDGET.o11y_availability_source_gate_diagnostic(
        {**result, "stdout": json.dumps(known_failure)}
    ) == "producer_evidence_invalid"

    refusal_result = {**result, "rc": 2, "stdout": json.dumps(known_failure)}
    assert BUDGET.o11y_availability_source_gate_diagnostic(refusal_result) == "native_source_stale"
    assert BUDGET.o11y_availability_source_gate_diagnostic(
        {**refusal_result, "stderr": "PRIVATE-STDERR-SENTINEL"}
    ) == "native_source_stale"
    loaded_refusal = {
        "status": "unavailable", "reason": "buildinfo_unavailable", "source": "unknown",
        "intended_source": "unknown", "matches_intended": False,
    }
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 2, "stdout": json.dumps(loaded_refusal), "stderr": "PRIVATE-STDERR-SENTINEL",
    }) == "buildinfo_unavailable"
    assert BUDGET.o11y_availability_source_gate_diagnostic(
        {**refusal_result, "stdout": json.dumps(observed)}
    ) == "producer_exit_code_mismatch"
    assert BUDGET.o11y_availability_source_gate_diagnostic(
        {**result, "stdout": json.dumps(known_failure)}
    ) == "producer_evidence_invalid"

    sentinel = "SECRET-SENTINEL-MUST-NOT-ESCAPE"
    invalid_results = [
        ({**result, "rc": 1}, "producer_process_unexpected"),
        ({**result, "rc": 3}, "producer_process_unexpected"),
        ({**result, "rc": True}, "producer_process_unexpected"),
        ({**result, "rc": "0"}, "producer_process_unexpected"),
        (
            {**refusal_result, "stdout": json.dumps({**known_failure, "reason": "unknown_refusal"})},
            "producer_evidence_invalid",
        ),
        ({**result, "stderr": sentinel}, "producer_stderr_present"),
        ({**result, "stdout": sentinel}, "producer_json_invalid"),
        ({**result, "stdout": "{" + (" " * 65536)}, "producer_stdout_oversized"),
        ({**result, "stdout": '{"status":"unavailable","status":"observed"}'}, "producer_json_invalid"),
        (
            {**result, "stdout": json.dumps({**known_failure, "reason": sentinel})},
            "producer_evidence_invalid",
        ),
        (
            {**refusal_result, "stdout": json.dumps({**known_failure, "extra": sentinel})},
            "producer_evidence_invalid",
        ),
        (
            {**refusal_result, "stdout": json.dumps({**known_failure, "source": True})},
            "producer_evidence_invalid",
        ),
        ({**refusal_result, "stdout": '{"status":"unavailable","status":"unavailable"}'}, "producer_json_invalid"),
        ({**refusal_result, "stdout": '{"status":"unavailable","reason":NaN}'}, "producer_json_invalid"),
        (
            {**result, "stdout": json.dumps({**observed, "untrusted": sentinel})},
            "producer_evidence_invalid",
        ),
        ({"stdout": json.dumps(observed), "stderr": ""}, "producer_process_unexpected"),
    ]
    for invalid, expected in invalid_results:
        category = BUDGET.o11y_availability_source_gate_diagnostic(invalid)
        assert category == expected
        assert sentinel not in category


@pytest.mark.parametrize(("stderr", "expected"), [
    ("Shared connection to o11y closed.\r\n", "producer_observed"),
    ("Shared connection to 192.0.2.10 closed.\r\n", "producer_observed"),
    ("Shared connection to host.example closed.\n", "producer_observed"),
    ("Shared connection to [2001:db8::1] closed.\r\n", "producer_observed"),
    ("Shared connection to o11y closed.\r\nShared connection to o11y closed.\r\n", "producer_stderr_present"),
    ("Shared connection to o11y closed.\r\nwarning\n", "producer_stderr_present"),
    ("  Shared connection to o11y closed.\r\n", "producer_stderr_present"),
    ("Shared connection to o11y closed. extra\r\n", "producer_stderr_present"),
    ("Shared connection to  closed.\r\n", "producer_stderr_present"),
    ("Shared connection to " + "a" * 300 + " closed.\r\n", "producer_stderr_present"),
    (None, "producer_stderr_present"),
    (b"bytes", "producer_stderr_present"),
    (b"Shared connection to o11y closed.\r\n", "producer_stderr_present"),
])
def test_availability_source_gate_diagnostic_ignores_only_the_ssh_mux_close_line(stderr, expected):
    observed = {
        "status": "observed", "source": "prometheus", "intended_source": "prometheus",
        "matches_intended": True,
        "evidence": {
            "status": "observed", "source": "prometheus",
            "alloy_self": {"up": 1, "scrape_samples_scraped": 415},
            "scrape_body_size_bytes": {
                "status": "unavailable", "reason": "legacy_extra_scrape_metrics_not_enabled",
            },
        },
    }
    result = {"rc": 0, "stdout": json.dumps(observed), "stderr": stderr}

    category = BUDGET.o11y_availability_source_gate_diagnostic(result)
    assert category == expected
    if isinstance(stderr, str):
        assert stderr not in category


@pytest.mark.parametrize("stderr", ["", "PRIVATE-TIMEOUT-STDERR-SENTINEL"])
def test_native_readback_timeout_remains_a_bounded_unavailable_refusal(stderr):
    envelope = {
        "status": "unavailable", "reason": "native_readback_timeout", "source": "unknown",
        "intended_source": "unknown", "matches_intended": False,
    }
    result = {"rc": 2, "stdout": json.dumps(envelope), "stderr": stderr}

    diagnostic = BUDGET.o11y_availability_source_gate_diagnostic(result)
    assert diagnostic == "native_readback_timeout"
    assert BUDGET.o11y_availability_source_coverage(json.loads(result["stdout"]))["status"] == "unavailable"
    assert "PRIVATE-TIMEOUT-STDERR-SENTINEL" not in diagnostic


def test_source_diagnostic_distinguishes_fixed_failure_categories_without_echoing_private_content():
    sentinel = "PRIVATE-SENTINEL"
    cases = [
        ({"stdout": "{}", "stderr": ""}, "producer_process_unexpected"),
        ({"rc": 0, "stdout": "{}", "stderr": sentinel}, "producer_stderr_present"),
        ({"rc": 0, "stdout": " " * 65537, "stderr": ""}, "producer_stdout_oversized"),
        ({"rc": 0, "stdout": '{"status":', "stderr": ""}, "producer_json_invalid"),
        ({"rc": 0, "stdout": '{"status":"observed","status":"observed"}', "stderr": ""}, "producer_json_invalid"),
        ({"rc": 0, "stdout": '{"n":NaN}', "stderr": ""}, "producer_json_invalid"),
        ({"rc": 2, "stdout": json.dumps({"status": "observed"}), "stderr": ""}, "producer_evidence_invalid"),
        (
            {"rc": 0, "stdout": json.dumps({"status": "observed", "reason": sentinel}), "stderr": ""},
            "producer_evidence_invalid",
        ),
    ]
    for fields, expected in cases:
        diagnostic = BUDGET.o11y_availability_source_gate_diagnostic(fields)
        assert diagnostic == expected
        assert sentinel not in diagnostic


def test_availability_source_gate_diagnostic_accepts_native_self_only_readback():
    limits = {
        "body_size_limit": 2048, "sample_limit": 1000, "label_limit": 16,
        "label_name_length_limit": 64, "label_value_length_limit": 256,
    }
    self_only = {
        "status": "observed", "source": "alloy", "intended_source": "alloy",
        "matches_intended": True,
        "evidence": {
            "status": "observed", "source": "alloy",
            "detail": {
                "status": "observed", "reason": "fixed_native_components_loaded",
                "target_count": 0, "targets": [],
                "alloy_self": {"status": "observed", "limits": limits},
            },
            "samples": {
                "status": "observed", "reason": "fresh_native_samples", "freshness_seconds": 300,
                "alloy_self": {
                    "status": "observed", "scrape_up": 1,
                    "scrape_samples_scraped": 415, "scrape_body_size_bytes": 1234,
                },
                "targets": [],
            },
        },
    }
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 0, "stdout": json.dumps(self_only), "stderr": "",
    }) == "producer_observed"

    float_scrape_up = json.loads(json.dumps(self_only))
    float_scrape_up["evidence"]["samples"]["alloy_self"]["scrape_up"] = 1.0
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 0, "stdout": json.dumps(float_scrape_up), "stderr": "",
    }) == "producer_evidence_invalid"
    exponent_scrape_up = json.dumps(self_only).replace('"scrape_up": 1', '"scrape_up": 1e0', 1)
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 0, "stdout": exponent_scrape_up, "stderr": "",
    }) == "producer_evidence_invalid"

    malformed = []
    for freshness in (float("nan"), float("inf"), {"untrusted": "SENTINEL"}):
        candidate = json.loads(json.dumps(self_only))
        candidate["evidence"]["samples"]["freshness_seconds"] = freshness
        malformed.append(candidate)
    unknown_limit = json.loads(json.dumps(self_only))
    unknown_limit["evidence"]["detail"]["alloy_self"]["limits"]["unknown"] = "SENTINEL"
    malformed.append(unknown_limit)
    bool_limit = json.loads(json.dumps(self_only))
    bool_limit["evidence"]["detail"]["alloy_self"]["limits"]["sample_limit"] = True
    malformed.append(bool_limit)
    for index, candidate in enumerate(malformed):
        assert BUDGET.o11y_availability_source_gate_diagnostic({
            "rc": 0, "stdout": json.dumps(candidate), "stderr": "",
        }) == ("producer_json_invalid" if index < 2 else "producer_evidence_invalid")

    overflow = json.dumps(self_only).replace('"freshness_seconds": 300', '"freshness_seconds": 1e10000')
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": 0, "stdout": overflow, "stderr": "",
    }) == "producer_evidence_invalid"


def test_availability_source_gate_diagnostic_consumes_real_helper_refusal_contract():
    helper = ROOT / "platform/playbooks/files/summarize-o11y-scrape-baseline.py"
    environment = os.environ.copy()
    # Invalid input is rejected before the helper can contact a receiver or container engine.
    environment["O11Y_AVAILABILITY_SOURCE_JSON"] = "{}"
    done = subprocess.run(
        [sys.executable, str(helper), "--verify-availability-source"],
        cwd=ROOT, env=environment, capture_output=True, text=True, timeout=30, check=False,
    )
    assert done.returncode == 2
    assert done.stderr == ""
    refusal = json.loads(done.stdout)
    assert refusal == {
        "status": "unavailable", "reason": "native_declaration_invalid", "source": "unknown",
        "intended_source": "unknown", "matches_intended": False,
    }
    assert BUDGET.o11y_availability_source_gate_diagnostic({
        "rc": done.returncode, "stdout": done.stdout, "stderr": done.stderr,
    }) == "native_declaration_invalid"


def test_availability_source_diagnostic_precedes_unchanged_protected_gate():
    tasks = yaml.safe_load(
        (ROOT / "platform/playbooks/tasks/prepare-o11y-availability.yml").read_text(encoding="utf-8")
    )
    diagnostic_set = next(
        task for task in tasks if task.get("name") == "Validate the fixed current source diagnostic category"
    )
    visible = next(
        task for task in tasks if task.get("name") == "Report only the fixed current source diagnostic category"
    )
    gate = next(
        task for task in tasks if task.get("name") == "Require one fresh and unambiguous current self-metrics producer"
    )
    assert tasks.index(diagnostic_set) < tasks.index(visible) < tasks.index(gate)
    assert diagnostic_set["no_log"] is True
    assert "_o11y_current_source_raw | o11y_availability_source_gate_diagnostic" in diagnostic_set[
        "ansible.builtin.set_fact"
    ]["_o11y_current_source_diagnostic"]
    assert visible["ansible.builtin.debug"]["msg"] == (
        "Current self-metrics producer diagnostic: {{ _o11y_current_source_diagnostic }}"
    )
    assert visible["when"][-1] == "_o11y_current_source_diagnostic != 'producer_observed'"
    assert gate["no_log"] is True
    assert gate["ansible.builtin.assert"]["that"] == [
        "_o11y_current_source_raw.rc == 0",
        "(_o11y_current_source_raw.stdout | from_json).status == 'observed'",
        "(_o11y_current_source_raw.stdout | from_json).source in ['prometheus', 'alloy']",
        "(_o11y_current_source_raw.stdout | from_json).matches_intended is boolean",
    ]


@needs_ansible
def test_availability_source_diagnostic_ansible_verbose_fixture_is_closed(tmp_path):
    sentinel = "SOURCE-DIAGNOSTIC-SECRET-SENTINEL"
    playbook = tmp_path / "diagnostic.yml"
    playbook.write_text(
        """---
- hosts: localhost
  gather_facts: false
  tasks:
    - name: Produce an untrusted failing helper result
      ansible.builtin.shell: >-
        printf '%s' SOURCE-DIAGNOSTIC-SECRET-SENTINEL;
        printf '%s' SOURCE-DIAGNOSTIC-SECRET-SENTINEL >&2;
        exit 1
      register: _o11y_current_source_raw
      changed_when: false
      failed_when: false
      no_log: true
    - name: Reduce the protected result
      ansible.builtin.set_fact:
        _o11y_current_source_diagnostic: "{{ _o11y_current_source_raw | o11y_availability_source_gate_diagnostic }}"
      no_log: true
    - name: Emit fixed category
      ansible.builtin.debug:
        msg: "Current self-metrics producer diagnostic: {{ _o11y_current_source_diagnostic }}"
    - name: Preserve strict refusal
      ansible.builtin.assert:
        that: _o11y_current_source_raw.rc == 0
        fail_msg: strict source gate refused
      no_log: true
""",
        encoding="utf-8",
    )
    collections = tmp_path / "collections"
    collections.mkdir()
    environment = os.environ.copy()
    environment["ANSIBLE_FILTER_PLUGINS"] = str(ROOT / "platform/playbooks/filter_plugins")
    environment["ANSIBLE_COLLECTIONS_PATH"] = str(collections)
    local_tmp = tmp_path / "ansible-local"
    local_tmp.mkdir()
    environment["ANSIBLE_LOCAL_TEMP"] = str(local_tmp)
    done = subprocess.run(
        [shutil.which("ansible-playbook"), "-vv", "-i", "localhost,", "-c", "local", str(playbook)],
        cwd=ROOT, env=environment, capture_output=True, text=True, timeout=60, check=False,
    )
    output = done.stdout + done.stderr
    assert done.returncode != 0
    assert "Current self-metrics producer diagnostic: producer_process_unexpected" in output, output
    assert "strict source gate refused" not in output
    assert sentinel not in output


def test_prometheus_alloy_job_is_omitted_only_for_availability_mode():
    base = {
        "local_mode": False, "o11y_environment": "production",
        "o11y_scrape_limits_reviewed": True, "o11y_scrape_limits": LIMITS.copy(),
        "_o11y_forbidden_metric_label_names_regex": POLICY,
    }
    normal = _render_yaml("prometheus.yml.j2", **base)
    enabled = _render_yaml(
        "prometheus.yml.j2", **base,
        o11y_availability_probes_enabled=True,
    )
    normal_jobs = {job["job_name"] for job in normal["scrape_configs"]}
    enabled_jobs = {job["job_name"] for job in enabled["scrape_configs"]}
    assert "alloy" in normal_jobs
    assert "alloy" not in enabled_jobs


def test_availability_compose_overlays_bind_only_loopback_and_deduplicate_ca_mount():
    deploy = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    phase = next(play for play in deploy if play.get("name") == "Phase 2: Start o11y")
    lifecycle_block = next(task for task in phase["tasks"] if "block" in task)
    deploy_task = next(
        task for task in lifecycle_block["block"]
        if task.get("name") == "Run deploy.sh (container lifecycle)"
    )
    overlays = deploy_task["environment"]["COMPOSE_OVERLAYS"]
    env = Environment(undefined=StrictUndefined)
    env.filters["bool"] = bool
    targets = [{"trust": "internal-ca"}]
    base = {
        "local_mode": False, "o11y_otlp_tls_enabled": False,
        "o11y_inference_probe_enabled": False,
        "_o11y_availability": {"enabled": True, "targets": targets},
    }
    rendered = env.from_string(overlays).render(**base)
    assert rendered == "capacity/compose.textfile.yml compose.availability.yml compose.availability-ca.yml"
    combined_tls = env.from_string(overlays).render(**{**base, "o11y_otlp_tls_enabled": True})
    assert combined_tls == "capacity/compose.textfile.yml compose.otlp-tls.yml compose.availability.yml"

    availability_overlay = yaml.safe_load(
        (DEPLOY / "compose.availability.yml").read_text(encoding="utf-8")
    )
    availability = availability_overlay["services"]["alloy"]
    assert availability["command"][1] == "--server.http.listen-addr=127.0.0.1:12345"
    assert availability_overlay["x-podman"] == {"in_pod": False}
    assert "ports" not in availability
    ca_overlay = yaml.safe_load((DEPLOY / "compose.availability-ca.yml").read_text(encoding="utf-8"))
    ca = ca_overlay["services"]["alloy"]["volumes"]
    assert ca == [{
        "type": "bind", "source": "./certs/step-ca-bundle.crt",
        "target": "/certs/step-ca-bundle.crt", "read_only": True,
        "bind": {"create_host_path": False},
    }]


def test_deploy_availability_gates_current_and_postapply_source_before_reporting():
    plays = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    phase = next(play for play in plays if play.get("name") == "Phase 1: Place repo + manage o11y secrets")
    tasks = phase["tasks"]
    prepare = next(
        index for index, task in enumerate(tasks)
        if task.get("name") == "Prepare the bounded private availability source projection"
    )
    placement = next(
        index for index, task in enumerate(tasks)
        if task.get("name") == "Place the monorepo + ensure podman/compose"
    )
    assert prepare < placement
    validator_path = ROOT / "platform/playbooks/tasks/prepare-o11y-availability.yml"
    validator = yaml.safe_load(validator_path.read_text(encoding="utf-8"))
    namespace = next(
        task for task in validator
        if task.get("name") == "Prove current Alloy namespace isolation before placement when probes are enabled"
    )
    assert namespace["ansible.builtin.script"]["cmd"].endswith("--verify-availability-namespace")
    assert namespace["no_log"] is True and namespace["when"] == "_o11y_availability.enabled | bool"
    namespace_result = next(
        task for task in validator
        if task.get("name") == "Require actual current Alloy network namespace isolation before placement"
    )
    assert namespace_result["ansible.builtin.assert"]["that"][0] == "_o11y_namespace_preplacement.rc == 0"
    assert not any(
        "Refuse availability deployment until runtime isolation" in task.get("name", "")
        for task in tasks
    )
    command = next(
        task for task in validator
        if task.get("name") == "Validate and privately prepare the reviewed availability projection"
    )
    assert command["no_log"] is True and command["failed_when"] is False
    assert command["delegate_to"] == "localhost"
    projection = next(
        task for task in validator
        if task.get("name") == "Store the protected availability projection for the renderer"
    )
    assert projection["no_log"] is True
    reviewed_source = next(
        task for task in validator
        if task.get("name") == "Prove the current Alloy self-metrics producer before a reviewed source transition"
    )
    assert reviewed_source["no_log"] is True
    assert "ansible.builtin.script" in reviewed_source
    assert "O11Y_AVAILABILITY_SOURCE_JSON" in reviewed_source["environment"]
    assert reviewed_source["environment"]["O11Y_DEPLOYMENT_DIR"] == "{{ _deploy_dir }}"
    assert reviewed_source["environment"]["COMPOSE_CMD"] == "podman-compose"
    assert "equalto', 'alloy:12345'" in reviewed_source["when"]
    phase_two = next(play for play in plays if play.get("name") == "Phase 2: Start o11y")
    lifecycle_block = next(task for task in phase_two["tasks"] if "block" in task)
    lifecycle = next(
        task for task in lifecycle_block["block"]
        if task.get("name") == "Run deploy.sh (container lifecycle)"
    )
    assert "namespace_snapshot_sha256" in lifecycle["environment"][
        "O11Y_EXPECTED_NAMESPACE_SNAPSHOT_SHA256"
    ]
    assert "runtime_context_sha256" in lifecycle["environment"][
        "O11Y_EXPECTED_RUNTIME_CONTEXT_SHA256"
    ]
    source_file = next(
        task for task in lifecycle_block["block"]
        if task.get("name") == "Write the protected source-review declaration"
    )
    assert source_file["no_log"] is True and source_file["ansible.builtin.copy"]["mode"] == "0600"
    postapply = next(
        task for task in next(play for play in plays if play.get("name") == "Phase 3: Verify o11y")["tasks"]
        if task.get("name") == "Read back the current Alloy self-metrics producer after lifecycle apply"
    )
    assert postapply["no_log"] is True
    assert "require_health_targets" in postapply["ansible.builtin.command"]["stdin"]
    classified = next(
        task for task in next(play for play in plays if play.get("name") == "Phase 3: Verify o11y")["tasks"]
        if task.get("name") == "Classify the private post-apply producer response"
    )
    assert "rescue" in classified
    assert all(step.get("no_log") is True for step in classified["block"] + classified["rescue"])
    report = next(
        task for task in next(play for play in plays if play.get("name") == "Phase 3: Verify o11y")["tasks"]
        if task.get("name") == "Report fixed post-apply producer status"
    )
    assert "no_log" not in report
    assert "_o11y_source_postapply_raw" not in str(report)
    deploy_script = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    namespace_checks = [
        offset for offset in range(len(deploy_script))
        if deploy_script.startswith("--verify-availability-namespace --candidate", offset)
    ]
    apply = deploy_script.index("compose_up_if_changed config")
    staged_hook = deploy_script.index("compose_staged_up() {")
    final_apply = deploy_script.index("compose up -d --force-recreate --remove-orphans", staged_hook)
    assert len(namespace_checks) == 3
    assert namespace_checks[0] < staged_hook < namespace_checks[1] < final_apply
    assert final_apply < apply < namespace_checks[2]
    source_check = deploy_script.index("--verify-availability-source")
    boundary = deploy_script.index("O11Y_AVAILABILITY_PREAPPLY_EPOCH=")
    assert namespace_checks[0] < source_check < boundary < apply
    assert 'O11Y_DEPLOYMENT_DIR="$SCRIPT_DIR"' in deploy_script[
        source_check - 180 : source_check + 120
    ]


def test_default_off_source_transition_initializes_staged_helper_before_branch():
    script = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    start = script.index("step_start() {")
    end = script.index("\nstep_wait_healthy()", start)
    body = script[start:end]
    declaration = body.index(
        'local availability_helper="${SCRIPT_DIR}/../../../playbooks/files/summarize-o11y-scrape-baseline.py"'
    )
    enable_branch = body.index('if [ "${O11Y_AVAILABILITY_ENABLED:-false}" = "true" ]; then')
    source_branch = body.index('if [ -n "${O11Y_AVAILABILITY_SOURCE_FILE:-}" ]; then')
    staged_hook = body.index("compose_staged_up() {")
    assert declaration < enable_branch < source_branch < staged_hook
    assert 'python3 "$availability_helper" --verify-availability-source' in body
    assert "availability_source_helper" not in body


def test_step_start_dispatch_preserves_source_review_and_availability_checkpoints(tmp_path):
    script = (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    main_call = '\nmain "$@"\n'
    assert script.endswith(main_call)
    # Execute the production function bodies verbatim, with only the script path
    # fixed so the helper and deployment directory still resolve in this checkout.
    function_source = script[:-len(main_call)].replace(
        'SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
        f'SCRIPT_DIR="{DEPLOY}"',
        1,
    )
    functions_path = tmp_path / "deploy-functions.sh"
    functions_path.write_text(function_source, encoding="utf-8")
    events_path = tmp_path / "events.jsonl"
    source_path = tmp_path / "source-receipt.json"
    source_path.write_text('{"synthetic":"source review input"}\n', encoding="utf-8")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    python_stub = bindir / "python3"
    python_real = shutil.which("python3")
    assert python_real is not None
    python_stub.write_text(
        """#!/usr/bin/env bash
set -eu
if [[ "$1" == *summarize-o11y-scrape-baseline.py ]]; then
  shift
  if [[ "$1" == "--verify-availability-source" ]]; then
    printf '{"event":"source"}\\n' >> "$DIAG_EVENTS"
    if [[ "$DIAG_SCENARIO" == "source-invalid" ]]; then
      echo '{"status":"unavailable","source":"unknown"}'
      exit 2
    fi
    hash=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    printf '{"status":"observed","source":"alloy","container_identity_sha256":"%s"}\\n' "$hash"
    exit 0
  fi
  if [[ "$1" == "--verify-availability-namespace" ]]; then
    printf '{"event":"namespace","final_start":"%s"}\\n' "${O11Y_AVAILABILITY_FINAL_START:-}" >> "$DIAG_EVENTS"
    if [[ "$DIAG_SCENARIO" == "enabled-final-failure" &&
          "${O11Y_AVAILABILITY_FINAL_START:-}" == "true" ]]; then
      exit 2
    fi
    exit 0
  fi
fi
exec "__PYTHON_REAL__" "$@"
""".replace("__PYTHON_REAL__", python_real),
        encoding="utf-8",
    )
    python_stub.chmod(0o700)
    wrapper = tmp_path / "run-step-start.sh"
    wrapper.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
source "$DIAG_DEPLOY_FUNCTIONS"
error() { printf 'ERROR: %s\\n' "$*" >&2; exit 97; }
info() { :; }
compose_up_if_changed() {
  printf '%s\\n' '{"event":"compose_up_if_changed"}' >> "$DIAG_EVENTS"
  if declare -F compose_staged_up >/dev/null; then compose_staged_up; fi
}
compose() { printf '%s\\n' '{"event":"compose"}' >> "$DIAG_EVENTS"; }
step_start
""",
        encoding="utf-8",
    )
    wrapper.chmod(0o700)

    for scenario, availability in (
        ("disabled-valid-source", "false"),
        ("source-invalid", "false"),
        ("enabled-valid-source", "true"),
        ("enabled-final-failure", "true"),
    ):
        events_path.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update({
            "PATH": f"{bindir}:{env.get('PATH', '')}",
            "DIAG_SCENARIO": scenario,
            "DIAG_EVENTS": str(events_path),
            "DIAG_DEPLOY_FUNCTIONS": str(functions_path),
            "O11Y_AVAILABILITY_ENABLED": availability,
            "O11Y_AVAILABILITY_SOURCE_FILE": str(source_path),
            "LOCAL_MODE": "true",
            "CONTAINER_ENGINE": "podman",
        })
        env.pop("COMPOSE_OVERLAYS", None)
        result = subprocess.run(
            ["bash", str(wrapper)], cwd=DEPLOY, env=env,
            text=True, capture_output=True, timeout=10, check=False,
        )
        events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
        namespaces = [event for event in events if event["event"] == "namespace"]
        sources = [event for event in events if event["event"] == "source"]
        compose_calls = [event for event in events if event["event"] == "compose"]
        if scenario == "disabled-valid-source":
            assert result.returncode == 0
            assert len(sources) == 1 and not namespaces and len(compose_calls) == 1
            assert "O11Y_AVAILABILITY_PREAPPLY_SOURCE=alloy" in result.stdout
            assert "O11Y_AVAILABILITY_PREAPPLY_CONTAINER_SHA256=" + "a" * 64 in result.stdout
            assert re.search(r"O11Y_AVAILABILITY_PREAPPLY_EPOCH=[1-9][0-9]{8,}", result.stdout)
        elif scenario == "source-invalid":
            assert result.returncode == 97
            assert len(sources) == 1 and not namespaces and not compose_calls
        elif scenario == "enabled-valid-source":
            assert result.returncode == 0
            assert len(sources) == 1 and len(namespaces) == 3 and len(compose_calls) == 1
            assert [event["final_start"] for event in namespaces] == ["", "true", ""]
        else:
            assert result.returncode == 97
            assert len(sources) == 1 and len(namespaces) == 2 and not compose_calls
            assert [event["final_start"] for event in namespaces] == ["", "true"]
    playbook = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    phase_names = [play.get("name") for play in playbook]
    assert phase_names.index("Phase 3: Verify o11y") > phase_names.index("Phase 2: Start o11y")
    verify_phase = next(play for play in playbook if play.get("name") == "Phase 3: Verify o11y")
    task_names = [task.get("name") for task in verify_phase["tasks"]]
    assert "Read back the current Alloy self-metrics producer after lifecycle apply" in task_names
    postapply_contract = {
        "Read back the current Alloy self-metrics producer after lifecycle apply",
        "Classify the private post-apply producer response",
        "Report fixed post-apply producer status",
        "Require fresh post-apply producer evidence for the reviewed source",
    }
    for task_name in postapply_contract:
        task = next(task for task in verify_phase["tasks"] if task.get("name") == task_name)
        assert task["when"] == ["not ansible_check_mode", "_o11y_source_review_required | bool"]
    lifecycle_phase = next(play for play in playbook if play.get("name") == "Phase 2: Start o11y")

    def nested_task_names(tasks):
        for task in tasks:
            yield task.get("name")
            for key in ("block", "rescue", "always"):
                nested = task.get(key)
                if isinstance(nested, list):
                    yield from nested_task_names(nested)

    assert "Run deploy.sh (container lifecycle)" in nested_task_names(lifecycle_phase["tasks"])


def test_candidate_hash_is_from_same_private_controller_renderer_not_installed_bytes():
    playbook = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    phase = next(play for play in playbook if play.get("name") == "Phase 1: Place repo + manage o11y secrets")
    tasks = phase["tasks"]
    candidate = next(
        task for task in tasks
        if task.get("name") == "Derive the reviewed Alloy candidate digest from the committed renderer"
    )
    render = next(task for task in candidate["block"] if "ansible.builtin.template" in task)
    stat = next(task for task in candidate["block"] if "ansible.builtin.stat" in task)
    renderer = next(
        task for task in tasks
        if task.get("name") == "Render Alloy config with the inventory cluster label"
    )
    assert render["delegate_to"] == stat["delegate_to"] == "localhost"
    assert render["ansible.builtin.template"]["src"] == renderer["ansible.builtin.template"]["src"]
    assert stat["ansible.builtin.stat"]["path"] == "{{ _o11y_candidate_tmp.path }}/config.alloy"
    assert candidate["always"][0]["delegate_to"] == "localhost"
    assert candidate["always"][0]["ansible.builtin.file"]["state"] == "absent"
    assert "check_mode" not in candidate
    assert "not ansible_check_mode" in candidate["when"]
    assert not any(
        task.get("ansible.builtin.stat", {}).get("path") == "{{ _deploy_dir }}/config/config.alloy"
        for task in tasks
    )


@pytest.mark.parametrize(
    ("inventory", "expected"),
    [
        ({}, {"cluster": "agent-cloud-local", "environment": "local"}),
        (
            {"o11y_cluster": "inventory-east", "o11y_environment": "dev"},
            {"cluster": "inventory-east", "environment": "dev"},
        ),
    ],
)
def test_local_alloy_inventory_labels_replace_app_values_and_keep_bounded_identity(inventory, expected):
    rendered = _environment().from_string(
        (DEPLOY / "templates/config.alloy.j2").read_text(encoding="utf-8")
    ).render(
        local_mode=True,
        _o11y_forbidden_metric_label_names_regex=POLICY,
        **inventory,
    )
    rules = _alloy_prometheus_relabel_rules(rendered)

    assert rules[0] == {"action": "labeldrop", "regex": POLICY}
    assert rules[1:] == [
        {
            "source_labels": [],
            "regex": "(.*)",
            "replacement": expected["cluster"],
            "target_label": "cluster",
            "action": "replace",
        },
        {
            "source_labels": [],
            "regex": "(.*)",
            "replacement": expected["environment"],
            "target_label": "environment",
            "action": "replace",
        },
    ]

    discovery = rendered.split('discovery.relabel "metrics" {', 1)[1].split(
        'prometheus.scrape "local_containers"', 1
    )[0]
    assert 'action        = "keep"' in discovery
    assert 'regex         = "true"' in discovery
    assert 'action        = "drop"' in discovery
    assert 'target_label  = "service"' in discovery
    assert 'target_label  = "component"' in discovery
    assert 'target_label  = "target_id"' in discovery
    scrape = rendered.split('prometheus.scrape "local_containers" {', 1)[1].split(
        'prometheus.relabel "bounded_labels"', 1
    )[0]
    assert 'scrape_interval = "15s"' in scrape
    assert 'sample_limit    = encoding.from_json(sys.env("O11Y_SCRAPE_SAMPLE_LIMIT"))' in scrape
    assert 'label_limit     = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_LIMIT"))' in scrape
    assert 'label_name_length_limit = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT"))' in scrape
    assert 'label_value_length_limit = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT"))' in scrape

    identities = {
        "__name__": "http_requests_total",
        "service": "checkout/api",
        "component": "api",
        "target_id": "service:checkout",
        "instance": "checkout-api:8080",
        "status": "200",
    }
    for cluster in (None, expected["cluster"], "app-selected-wrong-cluster"):
        for environment in (None, expected["environment"], "app-selected-prod"):
            sample = identities.copy()
            if cluster is not None:
                sample["cluster"] = cluster
            if environment is not None:
                sample["environment"] = environment
            sample["path"] = "/private/request/path"

            without_inventory_rules = _apply_alloy_prometheus_relabel_rules(sample, rules[:1])
            if cluster != expected["cluster"]:
                assert without_inventory_rules.get("cluster") != expected["cluster"]
            if environment != expected["environment"]:
                assert without_inventory_rules.get("environment") != expected["environment"]

            relabeled = _apply_alloy_prometheus_relabel_rules(sample, rules)

            assert relabeled["cluster"] == expected["cluster"]
            assert relabeled["environment"] == expected["environment"]
            assert {key: relabeled[key] for key in identities} == identities
            assert "path" not in relabeled


def test_all_prometheus_scrape_jobs_render_finite_limits_and_keep_identity_policy():
    base = _render_yaml(
        "prometheus.yml.j2",
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000,
        o11y_cluster="test-cluster",
        o11y_environment="prod",
        local_mode=False,
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"]
    assert {job["job_name"] for job in base} == {
        "prometheus", "receiver-host", "grafana", "loki", "alloy", "tempo", "pyroscope"
    }
    for job in base:
        _assert_bounded(job, 2000 if job["job_name"] in CEILED_JOBS else None)
        assert job["metric_relabel_configs"][0] == {"action": "labeldrop", "regex": POLICY}
        labels = job["static_configs"][0]["labels"]
        assert labels["cluster"] == "test-cluster"
        assert labels["environment"] == "prod"
        assert "service" in labels

    host = _render_yaml(
        "scrape-host-node.yml.j2",
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000,
        _ih_job="test-host-node",
        _ih_endpoints=[{"address": "192.0.2.10:9100", "service": "test", "host": "node-1"}],
        o11y_cluster="test-cluster",
        o11y_environment="prod",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"][0]
    _assert_bounded(host, 2000)
    assert host["static_configs"][0]["labels"]["host"] == "node-1"

    dgx = _render_yaml(
        "scrape-dgx-spark.yml.j2",
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        dgx_spark_nodes=[{"name": "spark-1", "address": "192.0.2.11"}],
        dgx_spark_node_exporter_port=9100,
        dgx_spark_gpu_exporter_enabled=True,
        dgx_spark_gpu_exporter_port=9400,
        dgx_spark_head_address="192.0.2.11",
        dgx_spark_head_name="spark-1",
        dgx_spark_api_port=8000,
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"]
    assert [job["job_name"] for job in dgx] == ["dgx-spark-node", "dgx-spark-gpu", "dgx-spark-vllm"]
    for job in dgx:
        _assert_bounded(job)
        assert job["metric_relabel_configs"][0]["regex"] == POLICY
        assert job["static_configs"][0]["labels"]["node"] == "spark-1"

    gateway = _render_yaml(
        "scrape-agentgateway.yml.j2",
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        agentgateway_metrics_address="gateway.example.test",
        agentgateway_metrics_port=19002,
        o11y_cluster="test-cluster",
        o11y_environment="prod",
        local_mode=False,
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"][0]
    _assert_bounded(gateway)
    assert gateway["static_configs"][0]["targets"] == ["gateway.example.test:19002"]
    assert gateway["static_configs"][0]["labels"]["component"] == "gateway"


def test_production_render_refuses_missing_scrape_budget_inventory():
    with pytest.raises(ValueError, match="production scrape budgets must be declared"):
        _render_yaml(
            "prometheus.yml.j2",
            o11y_cluster="test-cluster",
            o11y_environment="prod",
            local_mode=False,
            _o11y_forbidden_metric_label_names_regex=POLICY,
        )
    with pytest.raises(ValueError, match="production scrape budgets must be declared"):
        _render_yaml(
            "prometheus.yml.j2",
            o11y_scrape_limits=LIMITS,
            o11y_scrape_limits_reviewed=False,
            o11y_cluster="test-cluster",
            o11y_environment="prod",
            local_mode=False,
            _o11y_forbidden_metric_label_names_regex=POLICY,
        )


def test_dgx_image_scrape_is_optional_bounded_and_verifies_internal_tls():
    common = {
        "o11y_scrape_limits": LIMITS,
        "o11y_scrape_limits_reviewed": True,
        "dgx_spark_nodes": [{"name": "spark-1", "address": "192.0.2.11"}],
        "dgx_spark_node_exporter_port": 9100,
        "dgx_spark_head_address": "192.0.2.11",
        "dgx_spark_head_name": "spark-1",
        "dgx_spark_api_port": 8000,
        "_o11y_forbidden_metric_label_names_regex": POLICY,
    }
    without_image = _render_yaml("scrape-dgx-spark.yml.j2", **common)["scrape_configs"]
    assert [job["job_name"] for job in without_image] == ["dgx-spark-node", "dgx-spark-vllm"]

    host = {
        "image_bind": "192.0.2.12",
        "image_port": 8091,
        "image_server_tls": False,
    }
    context = {
        **common,
        "groups": {"image_primary_svc": ["image-node"]},
        "hostvars": {"image-node": host},
    }
    image = _render_yaml("scrape-dgx-spark.yml.j2", **context)["scrape_configs"][-1]
    assert image["job_name"] == "dgx-spark-image"
    assert image["metrics_path"] == "/metrics"
    assert image["scheme"] == "http"
    assert image["static_configs"][0]["targets"] == ["192.0.2.12:8091"]
    assert image["static_configs"][0]["labels"] == {
        "service": "image-server",
        "component": "image-server",
        "cluster": "dgx-spark",
        "environment": "prod",
        "node": "image-node",
    }
    _assert_bounded(image)
    assert image["metric_relabel_configs"][0]["regex"] == POLICY

    tls_context = {
        **context,
        "hostvars": {
            "image-node": {
                **host,
                "image_server_tls": True,
                "dns_site": "site",
                "dns_zone": "example.test",
            }
        },
    }
    tls_image = _render_yaml("scrape-dgx-spark.yml.j2", **tls_context)["scrape_configs"][-1]
    assert tls_image["scheme"] == "https"
    assert tls_image["tls_config"] == {
        "ca_file": "/etc/prometheus/step-ca-bundle.crt",
        "server_name": "image-primary.site.example.test",
    }
    assert "cert_file" not in tls_image["tls_config"]
    assert "key_file" not in tls_image["tls_config"]


def test_deploy_o11y_gates_the_image_scrape_and_mounts_only_public_ca():
    deploy_source = (ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8")
    deploy = yaml.safe_load(deploy_source)
    phase_one = next(play for play in deploy if play.get("name") == "Phase 1: Place repo + manage o11y secrets")
    tasks = {task["name"]: task for task in phase_one["tasks"] if "name" in task}
    target_guard = tasks["Require one complete image server scrape target when declared"]
    assert target_guard["when"] == [
        "dgx_spark_scrape_enabled | default(false) | bool",
        "_o11y_image_primary_hosts | length > 0",
    ]
    assert "_o11y_image_tls_scrape_enabled | bool" in str(
        tasks["Place the public CA bundle for internal-CA scrapes and availability when OTLP mTLS is off"]["when"]
    )
    assert deploy_source.count("compose.prometheus-ca.yml") == 2

    overlay = yaml.safe_load((DEPLOY / "compose.prometheus-ca.yml").read_text(encoding="utf-8"))
    [volume] = overlay["services"]["prometheus"]["volumes"]
    assert volume["source"] == "./certs/step-ca-bundle.crt"
    assert volume["target"] == "/etc/prometheus/step-ca-bundle.crt"
    assert volume["read_only"] is True

def test_production_validator_accepts_documented_upper_bounds():
    maximums = {
        "body_size_limit_bytes": 167772160,
        "sample_limit": 100000,
        "label_limit": 640,
        "label_name_length_limit": 1280,
        "label_value_length_limit": 20480,
    }
    assert _production_validator_accepts(
        o11y_scrape_limits=maximums,
        o11y_scrape_sample_limit=20000,
    )


@pytest.mark.parametrize("field", LIMITS)
@pytest.mark.parametrize("invalid", ["10000", True, 0, -1])
def test_production_validator_refuses_noninteger_boolean_and_nonpositive_limits(field, invalid):
    limits = LIMITS.copy()
    limits[field] = invalid
    assert not _production_validator_accepts(o11y_scrape_limits=limits)


@pytest.mark.parametrize(
    ("field", "maximum"),
    [
        ("body_size_limit_bytes", 167772160),
        ("sample_limit", 100000),
        ("label_limit", 640),
        ("label_name_length_limit", 1280),
        ("label_value_length_limit", 20480),
    ],
)
def test_production_validator_refuses_excessive_limits(field, maximum):
    limits = LIMITS.copy()
    limits[field] = maximum + 1
    assert not _production_validator_accepts(o11y_scrape_limits=limits)


@pytest.mark.parametrize("field", LIMITS)
def test_production_validator_refuses_missing_limit_fields(field):
    limits = LIMITS.copy()
    del limits[field]
    assert not _production_validator_accepts(o11y_scrape_limits=limits)


def test_production_validator_refuses_missing_mapping_and_unreviewed_limits():
    assert not _production_validator_accepts(o11y_scrape_limits=None)
    assert not _production_validator_accepts(o11y_scrape_limits_reviewed=False)


@pytest.mark.parametrize("invalid", ["2000", True, 0, -1, 20001])
def test_production_validator_refuses_invalid_legacy_sample_ceiling(invalid):
    assert not _production_validator_accepts(o11y_scrape_sample_limit=invalid)


def test_local_prometheus_render_uses_finite_defaults():
    config = _render_yaml(
        "prometheus.yml.j2",
        local_mode=True,
        o11y_cluster="test-cluster",
        o11y_environment="local",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )
    for job in config["scrape_configs"]:
        _assert_bounded(job, 2000 if job["job_name"] in CEILED_JOBS else None)

    env = _environment().from_string((DEPLOY / "templates/env.j2").read_text(encoding="utf-8"))
    rendered_env = env.render(
        local_mode=True,
        secrets={"grafana_admin_password": "test", "grafana_oidc_client_secret": "test"},
    )
    env_values = dict(line.split("=", 1) for line in rendered_env.splitlines() if "=" in line)
    assert env_values["O11Y_SCRAPE_SAMPLE_LIMIT"] == "2000"
    assert env_values["O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES"] == "16777216"
    assert env_values["O11Y_SCRAPE_LABEL_LIMIT"] == "64"
    assert env_values["O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT"] == "128"
    assert env_values["O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT"] == "2048"

    host = _render_yaml(
        "scrape-host-node.yml.j2",
        local_mode=True,
        _ih_job="test-host-node",
        _ih_endpoints=[{"address": "127.0.0.1:9100", "service": "test", "host": "local"}],
        o11y_cluster="test-cluster",
        o11y_environment="local",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"][0]
    _assert_bounded(host, 2000)

    dgx = _render_yaml(
        "scrape-dgx-spark.yml.j2",
        local_mode=True,
        dgx_spark_nodes=[{"name": "spark-1", "address": "127.0.0.1"}],
        dgx_spark_node_exporter_port=9100,
        dgx_spark_gpu_exporter_enabled=True,
        dgx_spark_gpu_exporter_port=9400,
        dgx_spark_head_address="127.0.0.1",
        dgx_spark_head_name="spark-1",
        dgx_spark_api_port=8000,
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"]
    assert len(dgx) == 3
    for job in dgx:
        _assert_bounded(job)

    gateway = _render_yaml(
        "scrape-agentgateway.yml.j2",
        local_mode=True,
        agentgateway_metrics_address="gateway.local",
        agentgateway_metrics_port=19002,
        o11y_cluster="test-cluster",
        o11y_environment="local",
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"][0]
    _assert_bounded(gateway)


def test_playbooks_run_the_shared_budget_gate_before_owned_actions():
    deploy = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    deploy_phase = next(play for play in deploy if play.get("name") == "Phase 1: Place repo + manage o11y secrets")
    deploy_tasks = deploy_phase["tasks"]
    dns_origin_index = next(
        index for index, task in enumerate(deploy_tasks)
        if task.get("name", "").startswith("Require the production DNS zone and Caddy origin")
    )
    budget_index = next(
        index for index, task in enumerate(deploy_tasks)
        if task.get("name", "").startswith("Validate production scrape budgets")
    )
    placement_index = next(
        index for index, task in enumerate(deploy_tasks)
        if task.get("name") == "Place the monorepo + ensure podman/compose"
    )
    render_indexes = [
        index for index, task in enumerate(deploy_tasks)
        if task.get("name", "").startswith("Render ")
    ]
    assert dns_origin_index < budget_index < placement_index
    assert render_indexes and all(budget_index < index for index in render_indexes)

    instrument = yaml.safe_load((ROOT / "platform/playbooks/instrument-host-o11y.yml").read_text(encoding="utf-8"))
    validator_play = next(
        play for play in instrument if "Validate production scrape budgets" in play.get("name", "")
    )
    exporter_play = next(play for play in instrument if play.get("name", "").startswith("Run the host exporter"))
    assert validator_play["hosts"] == "o11y_svc"
    assert validator_play["tasks"][0]["ansible.builtin.include_tasks"] == "tasks/assert-o11y-scrape-limits.yml"
    assert instrument.index(validator_play) < instrument.index(exporter_play)


def test_alloy_local_scrape_uses_same_finite_bounds_and_existing_sample_ceiling():
    alloy = (DEPLOY / "templates/config.alloy.j2").read_text(encoding="utf-8")
    block = alloy.split('prometheus.scrape "local_containers" {', 1)[1].split("\n}", 1)[0]
    # Alloy's body_size_limit is a units string; a bare number fails the config load
    # (docs/MISTAKES.md 10.26). The bytes env gets the "B" unit appended.
    body_line = next(line for line in block.splitlines() if line.strip().startswith("body_size_limit"))
    assert body_line.strip() == 'body_size_limit = sys.env("O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES") + "B"'
    assert "encoding.from_json" not in body_line
    assert 'sample_limit    = encoding.from_json(sys.env("O11Y_SCRAPE_SAMPLE_LIMIT"))' in block
    assert 'label_limit     = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_LIMIT"))' in block
    assert 'label_name_length_limit = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_NAME_LENGTH_LIMIT"))' in block
    assert 'label_value_length_limit = encoding.from_json(sys.env("O11Y_SCRAPE_LABEL_VALUE_LENGTH_LIMIT"))' in block
    assert 'action = "labeldrop"' in alloy
    env = _environment().from_string((DEPLOY / "templates/env.j2").read_text(encoding="utf-8"))
    rendered = env.render(
        local_mode=False,
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000,
        secrets={"grafana_admin_password": "test", "grafana_oidc_client_secret": "test"},
    )
    values = dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)
    assert values["O11Y_SCRAPE_SAMPLE_LIMIT"] == "2000"
    assert values["O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES"] == str(LIMITS["body_size_limit_bytes"])
    assert values["O11Y_SCRAPE_LABEL_LIMIT"] == str(LIMITS["label_limit"])


def test_receiver_target_identity_is_scoped_and_survives_journal_otlp_loki():
    jobs = _render_yaml(
        "prometheus.yml.j2",
        o11y_scrape_limits=LIMITS,
        o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000,
        o11y_cluster="test-cluster",
        o11y_environment="prod",
        local_mode=False,
        _o11y_forbidden_metric_label_names_regex=POLICY,
    )["scrape_configs"]
    expected_services = {
        "prometheus": "o11y/prometheus",
        "receiver-host": "o11y/receiver-host",
        "grafana": "o11y/grafana",
        "loki": "o11y/loki",
        "alloy": "o11y/alloy",
        "tempo": "o11y/tempo",
        "pyroscope": "o11y/pyroscope",
    }
    assert {job["job_name"] for job in jobs} == set(expected_services)
    for job in jobs:
        labels = job["static_configs"][0]["labels"]
        assert labels["target_id"] == "service:o11y"
        assert labels["service"] == expected_services[job["job_name"]]

    alloy = (DEPLOY / "templates/config.alloy.j2").read_text(encoding="utf-8")
    project_rules = re.findall(
        r'source_labels = \["__meta_docker_container_label_com_docker_compose_project"\]'
        r'\s+regex\s*=\s*"([^"]+)"\s+replacement\s*=\s*"service:o11y"'
        r'\s+target_label\s*=\s*"target_id"',
        alloy,
    )
    assert project_rules == ["^o11y$", "^o11y$"]  # logs and discovered metrics only
    for project in ("o11y", "agentgateway", ""):
        assert bool(re.fullmatch(project_rules[0], project)) is (project == "o11y")

    journal = (DEPLOY / "templates/journal.alloy.j2").read_text(encoding="utf-8")
    # The alloy source is rendered from the declared receiver cohort, so its identity is asserted
    # on the RENDERED block (not on loop source), and every declared source keeps the same
    # receiver identity: service from the cohort, signal container, target_id service:o11y.
    cohort = yaml.safe_load(
        (ROOT / "platform/playbooks/vars/o11y-journal-components.yml").read_text(encoding="utf-8")
    )["o11y_journal_components"]
    rendered_journal = _render_journal(cohort)
    alloy_block = rendered_journal.split('loki.source.journal "o11y_alloy" {', 1)[1].split("\n}", 1)[0]
    assert 'matches    = "CONTAINER_NAME=o11y-alloy"' in alloy_block
    assert 'labels     = { service = "o11y/alloy", signal = "container", target_id = "service:o11y" }' in alloy_block
    sources = re.findall(r'loki\.source\.journal "[^"]+" \{.*?\n\}', rendered_journal, re.S)
    assert len(sources) == len(cohort)
    for source, row in zip(sources, cohort, strict=True):
        labels = (
            f'labels     = {{ service = "{row["service"]}", signal = "container", '
            'target_id = "service:o11y" }'
        )
        assert f'matches    = "CONTAINER_NAME={row["container"]}"' in source
        assert labels in source
    assert 'logs = [otelcol.processor.attributes.journal_labels.input]' in journal
    assert 'key    = "loki.attribute.labels"' in journal
    assert 'action = "upsert"' in journal
    assert 'value  = "service,signal,target_id"' in journal
    assert journal.index('otelcol.receiver.loki "journal"') < journal.index(
        'otelcol.processor.attributes "journal_labels"'
    ) < journal.index('otelcol.exporter.otlp "journal"')
    gateway_logs = alloy.split('otelcol.processor.attributes "gateway_logs" {', 1)[1].split("\n}", 1)[0]
    assert 'key    = "loki.attribute.labels"' in gateway_logs
    assert 'action = "insert"' in gateway_logs
    assert 'value  = "service,signal"' in gateway_logs
    assert 'key    = "target_id"' not in gateway_logs
    assert 'value  = "service:o11y"' not in gateway_logs


@pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")
@pytest.mark.parametrize("check", [True, False], ids=["dry-run", "real-run"])
def test_candidate_digest_block_skips_a_dry_run_runs_for_real_and_leaves_no_temp_dir(tmp_path, check):
    """A dry run must get past the candidate digest without writing; a real run must still produce it."""
    playbook = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    phase = next(play for play in playbook if play.get("name") == "Phase 1: Place repo + manage o11y secrets")
    candidate = next(
        task for task in phase["tasks"]
        if task.get("name") == "Derive the reviewed Alloy candidate digest from the committed renderer"
    )
    # Same relative layout as the repo, so the block's "{{ playbook_dir }}/../services" source resolves.
    (tmp_path / "playbooks").mkdir()
    (tmp_path / "services").symlink_to(ROOT / "platform/services")
    probe = {"name": "candidate probe", "hosts": "localhost", "gather_facts": False,
             "vars": {"_o11y_source_review_required": True},
             "tasks": [candidate, {"name": "Report the digest", "ansible.builtin.debug": {
                 "msg": "digest={{ _o11y_candidate_config_sha256 | default('skipped') }}"}}]}
    (tmp_path / "playbooks/probe.yml").write_text(yaml.safe_dump([probe]), encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    proc = harness_sandbox.run_playbook(tmp_path / "playbooks/probe.yml", tmp_path, "-c", "local",
                                        *(["--check"] if check else []), env={"TMPDIR": str(scratch)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    if check:
        assert "digest=skipped" in proc.stdout, proc.stdout
    else:
        assert re.search(r"digest=[0-9a-f]{64}", proc.stdout), proc.stdout
    assert not any(scratch.iterdir()), sorted(path.name for path in scratch.iterdir())


# ---- one definition of the limits Alloy runs with ------------------------------------------
# Production declared o11y_scrape_limits.sample_limit 8192 with the stricter
# o11y_scrape_sample_limit 2000. env.j2 gave Alloy 2000 while the availability source gate was
# handed the raw 8192, so the first real enabled deploy (Semaphore task 14414) failed its
# post-apply readback with native_limits_mismatch.
# Prometheus jobs held to the stricter o11y_scrape_sample_limit ceiling (the effective limit).
CEILED_JOBS = {"receiver-host", "alloy"}
PRODUCTION_SHAPED_LIMITS = {
    "body_size_limit_bytes": 1048576,
    "sample_limit": 8192,
    "label_limit": 128,
    "label_name_length_limit": 128,
    "label_value_length_limit": 256,
}
SOURCE_REVIEW_CALLERS = [
    "platform/playbooks/deploy-o11y.yml",
    "platform/playbooks/tasks/prepare-o11y-availability.yml",
    "platform/playbooks/survey-o11y-expected-metrics-targets.yml",
    "platform/playbooks/survey-o11y-scrape-baseline.yml",
]


def test_effective_limits_apply_the_stricter_sample_ceiling():
    effective = BUDGET.o11y_effective_scrape_limits(PRODUCTION_SHAPED_LIMITS, 2000, False, True)
    assert effective == {**PRODUCTION_SHAPED_LIMITS, "sample_limit": 2000}
    assert BUDGET.o11y_effective_scrape_limits(PRODUCTION_SHAPED_LIMITS, 20000, False, True)["sample_limit"] == 8192


def test_effective_limits_withhold_unreviewed_production_limits_and_default_local_ones():
    assert BUDGET.o11y_effective_scrape_limits(PRODUCTION_SHAPED_LIMITS, 2000, False, False) == {}
    assert BUDGET.o11y_effective_scrape_limits(None, 2000, True, False) == {**LIMITS, "sample_limit": 2000}
    assert BUDGET.o11y_effective_scrape_limits("not-a-mapping", 2000, False, True) == {}


def test_the_rendered_alloy_sample_limit_is_the_value_the_source_gate_expects():
    env = _environment().from_string((DEPLOY / "templates/env.j2").read_text(encoding="utf-8"))
    rendered = env.render(
        local_mode=False,
        o11y_zone="example.test",
        o11y_scrape_limits=PRODUCTION_SHAPED_LIMITS,
        o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000,
        secrets={"grafana_admin_password": "test", "grafana_oidc_client_secret": "test"},
    )
    env_values = dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)
    gate_limits = BUDGET.o11y_effective_scrape_limits(PRODUCTION_SHAPED_LIMITS, 2000, False, True)
    assert env_values["O11Y_SCRAPE_SAMPLE_LIMIT"] == str(gate_limits["sample_limit"]) == "2000"
    assert env_values["O11Y_SCRAPE_BODY_SIZE_LIMIT_BYTES"] == str(gate_limits["body_size_limit_bytes"])
    assert env_values["O11Y_SCRAPE_LABEL_LIMIT"] == str(gate_limits["label_limit"])


@pytest.mark.parametrize("caller", SOURCE_REVIEW_CALLERS)
def test_every_source_review_payload_passes_the_effective_limits(caller):
    text = (ROOT / caller).read_text(encoding="utf-8")
    payloads = re.findall(r"'shared_limits':\s*([^\n]+)", text)
    assert payloads, f"{caller} has no shared_limits payload"
    for payload in payloads:
        assert "o11y_effective_scrape_limits(" in payload, f"{caller} passes raw limits: {payload}"


def test_both_producers_of_alloy_self_metrics_run_the_limits_the_source_gate_expects():
    common = dict(
        local_mode=False, o11y_cluster="prod-west", o11y_environment="prod",
        o11y_scrape_limits=PRODUCTION_SHAPED_LIMITS, o11y_scrape_limits_reviewed=True,
        o11y_scrape_sample_limit=2000, _o11y_forbidden_metric_label_names_regex=POLICY,
    )
    gate_limits = BUDGET.o11y_effective_scrape_limits(PRODUCTION_SHAPED_LIMITS, 2000, False, True)
    prometheus = _render_yaml("prometheus.yml.j2", o11y_availability_probes_enabled=False, **common)
    alloy_job = next(job for job in prometheus["scrape_configs"] if job["job_name"] == "alloy")
    assert alloy_job["sample_limit"] == gate_limits["sample_limit"] == 2000
    host_job = next(job for job in prometheus["scrape_configs"] if job["job_name"] == "receiver-host")
    assert host_job["sample_limit"] == gate_limits["sample_limit"]


@pytest.mark.parametrize(("limit", "ceiling", "expected"), [
    ("8192", 2000, 2000), (8192, "2000", 2000), (" 1500 ", 2000, 1500), ("many", 2000, "many"),
    (True, 2000, True), (8192, None, 8192),
])
def test_effective_limits_coerce_numeric_strings_like_the_templates_did(limit, ceiling, expected):
    limits = {**PRODUCTION_SHAPED_LIMITS, "sample_limit": limit}
    assert BUDGET.o11y_effective_scrape_limits(limits, ceiling, False, True)["sample_limit"] == expected


def test_post_apply_source_diagnostic_prints_only_the_fixed_category():
    plays = yaml.safe_load((ROOT / "platform/playbooks/deploy-o11y.yml").read_text(encoding="utf-8"))
    tasks = [task for play in plays for task in play.get("tasks", []) if isinstance(task, dict)]
    by_name = {task.get("name"): task for task in tasks}
    validate = by_name["Validate the fixed post-apply source diagnostic category"]
    report = by_name["Report only the fixed post-apply source diagnostic category"]
    assert validate["no_log"] is True
    fact = validate["ansible.builtin.set_fact"]["_o11y_source_postapply_diagnostic"]
    assert "o11y_availability_source_gate_diagnostic" in fact
    assert "no_log" not in report
    assert "_o11y_source_postapply_raw" not in json.dumps(report)
    assert "_o11y_source_postapply_diagnostic" in report["ansible.builtin.debug"]["msg"]


def test_proxmox_listener_overlay_follows_the_tls_overlay_in_every_site_under_its_own_switch():
    # Every list that names the running compose files names the Proxmox overlay under the same
    # switch as the existing TLS overlay, so the verifier's identity matches the running alloy.
    term = (
        "(['compose.otlp-tls.yml'] if (o11y_otlp_tls_enabled | default(false) | bool) else [])"
        " + (['compose.otlp-http-tls.yml'] if (o11y_otlp_http_tls_enabled | default(false) | bool) else [])"
    )
    sites = []

    def collect(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "COMPOSE_OVERLAYS" and isinstance(value, str) and "compose.otlp-tls.yml" in value:
                    sites.append((path, value))
                collect(value, path)
        elif isinstance(node, list):
            for item in node:
                collect(item, path)

    playbooks = ROOT / "platform/playbooks"
    for source in sorted([*playbooks.glob("*.yml"), *(playbooks / "tasks").glob("*.yml")]):
        collect(yaml.safe_load(source.read_text(encoding="utf-8")), source.relative_to(ROOT).as_posix())
    assert len(sites) == 6, [path for path, _ in sites]

    env = _environment()
    base = {
        "local_mode": False, "o11y_otlp_tls_enabled": False, "o11y_inference_probe_enabled": False,
        "o11y_expected_metrics_targets_reviewed": False,
        "_o11y_availability": {"enabled": False, "targets": []},
        "_expected_source_availability": {"enabled": False, "targets": []},
    }
    image_vars = "vars/o11y-image-scrape.yml"
    for source in {path for path, _ in sites if "/tasks/" not in path}:
        plays = yaml.safe_load((ROOT / source).read_text(encoding="utf-8"))
        for play in plays:
            if play.get("hosts") == "o11y_svc":
                assert image_vars in play.get("vars_files", []), (source, play["name"])

    expressions = yaml.safe_load((playbooks / image_vars).read_text(encoding="utf-8"))
    for path, overlays in sites:
        assert term in overlays, path
        for enabled, tls, expected in [(True, True, True), (True, False, False), (False, True, False)]:
            context = dict(base, dgx_spark_scrape_enabled=enabled, groups={"image_primary_svc": ["spark"]},
                           hostvars={"spark": {"image_server_tls": tls}})
            for name, expression in expressions.items():
                context[name] = env.compile_expression(expression.strip()[2:-2])(**context)
            files = env.from_string(overlays).render(**context).split()
            assert ("compose.prometheus-ca.yml" in files) is expected, path
        on = env.from_string(overlays).render(**base, o11y_otlp_http_tls_enabled=True).split()
        off = env.from_string(overlays).render(**base, o11y_otlp_http_tls_enabled=False).split()
        assert "compose.otlp-http-tls.yml" in on, path
        assert "compose.otlp-http-tls.yml" not in off, path

    allowlist = (ROOT / "platform/playbooks/files/summarize-o11y-scrape-baseline.py").read_text(encoding="utf-8")
    start = allowlist.index("allowed_overlays = {")
    assert '"compose.otlp-http-tls.yml"' in allowlist[start:allowlist.index("}", start)]


_SUMMARIZE_SPEC = importlib.util.spec_from_file_location(
    "summarize_o11y_scrape_baseline", ROOT / "platform/playbooks/files/summarize-o11y-scrape-baseline.py",
)
assert _SUMMARIZE_SPEC and _SUMMARIZE_SPEC.loader
SUMMARIZE = importlib.util.module_from_spec(_SUMMARIZE_SPEC)
_SUMMARIZE_SPEC.loader.exec_module(SUMMARIZE)


def _effective_outcome(monkeypatch, tmp_path, ports, overlays):
    """Run the verifier's effective-compose check over a stubbed `compose config` and return
    the project name on success, or the refusal category."""
    deployment = tmp_path / f"call-{len(list(tmp_path.iterdir()))}"
    (deployment / "config").mkdir(parents=True)
    for name in overlays:
        (deployment / name).write_text("", encoding="utf-8")
    config = {
        "name": "o11y",
        "services": {"alloy": {
            "image": "docker.io/grafana/alloy:v1.5.1",
            "command": ["run", "--server.http.listen-addr=0.0.0.0:12345", "/etc/alloy/config.alloy"],
            "volumes": [{"type": "bind", "source": str(deployment / "config" / "config.alloy"),
                         "target": "/etc/alloy/config.alloy", "read_only": True}],
            "ports": ports,
        }},
    }
    monkeypatch.setenv("O11Y_AVAILABILITY_ENABLED", "false")
    monkeypatch.delenv("LOCAL_MODE", raising=False)
    monkeypatch.setattr(SUMMARIZE, "_availability_command",
                        lambda argv, **kwargs: yaml.safe_dump(config).encode("utf-8"))
    try:
        return SUMMARIZE._verify_availability_effective_compose(str(deployment), ["podman-compose"], overlays)
    except SUMMARIZE.Refusal as refusal:
        return refusal.category


PUBLISHED_RECEIVERS = ["127.0.0.1:4317:4317", "127.0.0.1:4318:4318"]
PROXMOX_OVERLAY = ["compose.otlp-http-tls.yml"]


def test_verifier_admits_the_proxmox_port_only_with_its_overlay(monkeypatch, tmp_path):
    assert _effective_outcome(monkeypatch, tmp_path, PUBLISHED_RECEIVERS, []) == "o11y"
    assert _effective_outcome(monkeypatch, tmp_path, PUBLISHED_RECEIVERS, ["compose.prometheus-ca.yml"]) == "o11y"
    assert _effective_outcome(
        monkeypatch, tmp_path, PUBLISHED_RECEIVERS + ["127.0.0.1:4319:4319"], PROXMOX_OVERLAY,
    ) == "o11y"
    # The lowest unprivileged port is admitted: the near miss for the privileged 1023 refusal below.
    assert _effective_outcome(
        monkeypatch, tmp_path, PUBLISHED_RECEIVERS + ["127.0.0.1:1024:1024"], PROXMOX_OVERLAY,
    ) == "o11y"
    assert _effective_outcome(
        monkeypatch, tmp_path, PUBLISHED_RECEIVERS + ["127.0.0.1:4319:4319"], [],
    ) == "namespace_candidate_ports"


@pytest.mark.parametrize("extra", [
    ["127.0.0.1:4319:4319", "127.0.0.1:4320:4320"],   # two extra ports
    ["127.0.0.1:12345:12345"],                         # the status listener, even under the overlay
    ["127.0.0.1:4319:4320"],                           # published port differs from the target
    ["127.0.0.1:1023:1023"],                           # privileged port
    ["127.0.0.1:4319:4319/udp"],                       # not tcp
    ["8.8.8.8:4319:4319"],                             # public bind, host-address rule unchanged
])
def test_verifier_refuses_every_extra_alloy_port_outside_the_proxmox_admission(monkeypatch, tmp_path, extra):
    assert _effective_outcome(
        monkeypatch, tmp_path, PUBLISHED_RECEIVERS + extra, PROXMOX_OVERLAY,
    ) == "namespace_candidate_ports"
