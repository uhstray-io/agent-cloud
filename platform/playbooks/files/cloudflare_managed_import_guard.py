#!/usr/bin/env python3
"""Require managed-firewall imports and updates to be isolated in saved plans."""

import json
import sys

MANAGED_FIREWALL = "cloudflare_ruleset.managed_firewall"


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


def main():
    return 0 if safe_saved_plan(sys.stdin.read()) else 1


if __name__ == "__main__":
    sys.exit(main())
