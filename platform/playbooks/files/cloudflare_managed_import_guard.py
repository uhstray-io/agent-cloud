#!/usr/bin/env python3
"""Check a saved plan before it is applied.

Exit 1: the plan is unreadable, or a managed-firewall import or update is not isolated.
Exit 3: the plan deletes one of the app host's rule lists while it holds any other rule. A zone has
one list per phase, so a rule made elsewhere for another name would be deleted with it.
"""

import json
import sys

MANAGED_FIREWALL = "cloudflare_ruleset.managed_firewall"
# The phases of the app host's lists and the one rule app-host.tf puts in each.
APP_HOST_PHASES = {
    "http_config_settings": "app-host-settings",
    "http_request_cache_settings": "app-host-no-cache",
}


def safe_saved_plan(text):
    try:
        plan = json.loads(text)
    except (TypeError, ValueError):
        return False
    if not isinstance(plan, dict):
        return False
    changes = plan.get("resource_changes")
    if not isinstance(changes, list):
        return False
    for change in changes:
        if not isinstance(change, dict) or not isinstance(change.get("address"), str):
            return False
        resource_change = change.get("change")
        if not isinstance(resource_change, dict) or not isinstance(resource_change.get("actions"), list):
            return False

    imports = [
        change for change in changes
        if change["change"].get("importing") is not None
    ]
    managed_imports = [
        change for change in imports
        if change["address"] == MANAGED_FIREWALL
    ]
    if managed_imports:
        return (
            len(imports) == 1
            and all(change["change"]["actions"] == ["no-op"] for change in changes)
        )

    managed_updates = [
        change for change in changes
        if change["address"] == MANAGED_FIREWALL
        and change["change"]["actions"] != ["no-op"]
    ]
    if not managed_updates:
        return True
    return (
        not imports
        and len(managed_updates) == 1
        and managed_updates[0]["change"]["actions"] == ["update"]
        and all(
            change is managed_updates[0] or change["change"]["actions"] == ["no-op"]
            for change in changes
        )
    )


def deletes_foreign_rules(text):
    """Only for a plan safe_saved_plan accepted. `before` is the live list, refreshed by the plan."""
    for change in json.loads(text)["resource_changes"]:
        before = change["change"].get("before") or {}
        own = APP_HOST_PHASES.get(before.get("phase"))
        if own is None or "delete" not in change["change"]["actions"]:
            continue
        rules = before.get("rules") or []
        if any(rule.get("ref") != own for rule in rules):
            return True
    return False


def main():
    text = sys.stdin.read()
    if not safe_saved_plan(text):
        return 1
    return 3 if deletes_foreign_rules(text) else 0


if __name__ == "__main__":
    sys.exit(main())
