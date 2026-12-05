"""Render checks for the host root filesystem read-only alert (AC-1420).

Author: Joseph A. Wisneski IV <stray@uhstray.io>.
"""

import json
from pathlib import Path

import yaml
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "platform/services/o11y/deployment/templates/alerts.yml.j2"
UID = "o11y_host_root_readonly"
EXPR = 'node_filesystem_readonly{job=~"host-node-.*|receiver-host",mountpoint="/"}'


def _render(**values):
    env = Environment(trim_blocks=True)
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    template = env.from_string(TEMPLATE.read_text())
    defaults = {
        "local_mode": False,
        "o11y_alerts_enabled": True,
        "o11y_expected_metrics_targets_reviewed": False,
        "o11y_expected_metrics_targets": [],
        "o11y_cluster": "prod-west",
        "o11y_environment": "prod",
    }
    defaults.update(values)
    return yaml.safe_load(template.render(**defaults))


def _service_rules(document):
    group = next(group for group in document["groups"] if group["name"] == "service-telemetry")
    return group["rules"]


def _rule(document):
    return _service_rules(document)[-1]


def test_rule_is_last_in_service_telemetry():
    rules = _service_rules(_render())
    assert rules[-1]["uid"] == UID


def test_expression_and_threshold():
    rule = _rule(_render())
    assert rule["data"][0]["model"]["expr"] == EXPR
    conditions = rule["data"][1]["model"]["conditions"]
    assert conditions[0]["evaluator"] == {"type": "gt", "params": [0]}


def test_for_severity_and_no_data_state():
    rule = _rule(_render())
    assert rule["for"] == "5m"
    assert rule["labels"]["severity"] == "critical"
    assert rule["noDataState"] == "OK"


def test_paused_in_local_mode():
    rule = _rule(_render(local_mode=True, o11y_environment="local", o11y_cluster="agent-cloud-local"))
    assert rule["isPaused"] is True


def test_unpaused_in_prod_with_alerts_enabled():
    rule = _rule(_render(o11y_alerts_enabled=True))
    assert rule["isPaused"] is False
    assert "notification_settings" in rule
