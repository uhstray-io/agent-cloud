#!/usr/bin/env python3
"""Fail closed when the managed-firewall adoption import is mixed with changes."""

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
    if not managed_imports:
        return True
    return (
        len(imports) == 1
        and all(change["change"]["actions"] == ["no-op"] for change in changes)
    )


def main():
    return 0 if safe_saved_plan(sys.stdin.read()) else 1


if __name__ == "__main__":
    sys.exit(main())
