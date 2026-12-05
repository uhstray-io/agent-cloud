"""Render checks for the host root filesystem read-only alert (AC-1420).

The rule's place in the service-telemetry group, and its pause and routing with alerts on and off,
are pinned with every other rule of that group in test_service_o11y.bats. This file pins what only
this rule has: its query, threshold, wait, severity and no-data state, and its pause in local mode.

Author: Joseph A. Wisneski IV <stray@uhstray.io>.
"""

import functools
import json
from pathlib import Path

import yaml
from jinja2 import Environment, StrictUndefined

TEMPLATE = Path(__file__).resolve().parents[2] / "platform/services/o11y/deployment/templates/alerts.yml.j2"
UID = "o11y_host_root_readonly"


@functools.cache
def _rule(local_mode):
    env = Environment(trim_blocks=True, undefined=StrictUndefined)
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    document = yaml.safe_load(env.from_string(TEMPLATE.read_text()).render(
        local_mode=local_mode, o11y_alerts_enabled=True,
        o11y_expected_metrics_targets_reviewed=False, o11y_expected_metrics_targets=[]))
    group = next(g for g in document["groups"] if g["name"] == "service-telemetry")
    return next(r for r in group["rules"] if r["uid"] == UID)


def test_query_threshold_wait_severity_and_no_data_state():
    rule = _rule(False)
    assert rule["data"][0]["model"]["expr"] == (
        'node_filesystem_readonly{job=~"host-node-.*|receiver-host",mountpoint="/"}')
    assert rule["data"][1]["model"]["conditions"][0]["evaluator"] == {"type": "gt", "params": [0]}
    assert rule["for"] == "5m"
    assert rule["labels"]["severity"] == "critical"
    # Decision 50: no host exporter is enrolled in production, so the query returns no series and must not page.
    assert rule["noDataState"] == "OK"


def test_paused_in_local_mode():
    assert _rule(True)["isPaused"] is True
