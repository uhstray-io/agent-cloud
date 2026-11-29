#!/usr/bin/env python3
"""Record-id matcher and plan guard for the zone's mail DNS records.

The zone's existing mail records (MX, TXT, CNAME) are adopted into OpenTofu by import blocks. OpenTofu
1.11.0 refuses ``import { for_each = var.x }`` (the keys are "known only after apply", even for an empty
map), so the apply playbook renders a gitignored file of literal import blocks at run time, one per
declared key, and this script supplies that text and checks the saved plan afterwards.

``ids`` reads ``{"zone_id", "declared", "live", "page_size"}`` JSON on stdin, validates every declaration,
matches each declared key to exactly one live record (a live list of page_size or more rows is refused as
an incomplete lookup) and prints ``{"ok", "keys", "refused", "imports_hcl"}``. A refusal
carries the key (empty when the key itself is invalid) and a fixed reason code only.

``plan`` reads ``tofu show -json`` text on stdin and ``--declared-keys`` (a JSON list) on argv, and prints
``{"safe", "checked", "refused"}``: every mail entry must be a no-op and every declared key must have one.
A refusal carries the key, the actions and provider attribute names, never a value.

Exit 0 when ok or safe, 1 when refused, 2 when the input is unreadable; one JSON object is always printed.
"""

import argparse
import json
import re
import sys

KEY_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
HEX32_RE = re.compile(r"[0-9a-f]{32}")
TYPES = {"MX", "TXT", "CNAME"}
ALLOWED_DECL_FIELDS = {"type", "name", "content", "ttl", "priority", "comment", "private_routing"}
REQUIRED_DECL_FIELDS = {"type", "name", "content", "ttl"}
# Top-level attribute names of cloudflare_dns_record in provider cloudflare 5.21.1.
PROVIDER_FIELD_NAMES = {
    "comment", "comment_modified_on", "content", "created_on", "data", "id", "meta", "modified_on", "name",
    "priority", "private_routing", "proxiable", "proxied", "settings", "tags", "tags_modified_on", "ttl",
    "type", "zone_id",
}
UNKNOWN_FIELD_MARKER = "unknown_field"
HEADER = "# Generated at run time by platform/playbooks/apply-cloudflare-tofu.yml; never committed."


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_key(key):
    return isinstance(key, str) and KEY_RE.fullmatch(key) is not None


def _valid_decl(decl):
    if not isinstance(decl, dict):
        return False
    fields = set(decl)
    if not fields.issubset(ALLOWED_DECL_FIELDS) or not REQUIRED_DECL_FIELDS.issubset(fields):
        return False
    if decl["type"] not in TYPES:
        return False
    for name in ("name", "content"):
        if not isinstance(decl[name], str) or not decl[name]:
            return False
    if not _is_int(decl["ttl"]) or not 1 <= decl["ttl"] <= 86400:
        return False
    if decl["type"] == "MX":
        if "priority" not in decl or not _is_int(decl["priority"]) or not 0 <= decl["priority"] <= 65535:
            return False
    elif "priority" in decl:
        return False
    if "comment" in decl and not isinstance(decl["comment"], str):
        return False
    return "private_routing" not in decl or isinstance(decl["private_routing"], bool)


def _matches(record, decl):
    if not isinstance(record, dict):
        return False
    if record.get("type") != decl["type"] or record.get("name") != decl["name"]:
        return False
    if record.get("content") != decl["content"]:
        return False
    if decl["type"] == "MX":
        priority = record.get("priority")
        return _is_int(priority) and priority == decl["priority"]
    return True


def run_ids(text):
    try:
        payload = json.loads(text)
    except ValueError:
        return 2, {"ok": False, "keys": [], "refused": [], "imports_hcl": ""}
    if not isinstance(payload, dict) or not isinstance(payload.get("declared"), dict):
        return 2, {"ok": False, "keys": [], "refused": [], "imports_hcl": ""}
    refused = []
    zone_id = payload.get("zone_id")
    if not isinstance(zone_id, str) or HEX32_RE.fullmatch(zone_id) is None:
        refused.append({"key": "", "reason": "invalid_zone_id"})
    page_size = payload.get("page_size")
    if not _is_int(page_size) or page_size < 1:
        refused.append({"key": "", "reason": "invalid_page_size"})
        page_size = None
    live = payload.get("live")
    if not isinstance(live, dict):
        live = {}
    keys = []
    resolved = {}
    for key, decl in payload["declared"].items():
        if not _valid_key(key):
            refused.append({"key": "", "reason": "invalid_key"})
            continue
        keys.append(key)
        if not _valid_decl(decl):
            refused.append({"key": key, "reason": "invalid_declaration"})
            continue
        records = live.get(key)
        if not isinstance(records, list):
            refused.append({"key": key, "reason": "no_match"})
            continue
        if page_size is not None and len(records) >= page_size:
            refused.append({"key": key, "reason": "incomplete_lookup"})
            continue
        candidates = [r for r in records if _matches(r, decl)]
        if not candidates:
            refused.append({"key": key, "reason": "no_match"})
            continue
        if len(candidates) > 1:
            refused.append({"key": key, "reason": "several_matches"})
            continue
        record_id = candidates[0].get("id")
        if not isinstance(record_id, str) or HEX32_RE.fullmatch(record_id) is None:
            refused.append({"key": key, "reason": "invalid_record_id"})
            continue
        resolved[key] = record_id
    by_id = {}
    for key, record_id in resolved.items():
        by_id.setdefault(record_id, []).append(key)
    for owners in by_id.values():
        if len(owners) > 1:
            for key in sorted(owners):
                refused.append({"key": key, "reason": "duplicate_record"})
    keys.sort()
    if refused:
        return 1, {"ok": False, "keys": keys, "refused": refused, "imports_hcl": ""}
    if not keys:
        return 0, {"ok": True, "keys": [], "refused": [], "imports_hcl": ""}
    blocks = [
        "import {\n"
        f'  to = cloudflare_dns_record.mail["{key}"]\n'
        f'  id = "${{var.zone_id}}/{resolved[key]}"\n'
        "}\n"
        for key in keys
    ]
    return 0, {"ok": True, "keys": keys, "refused": [], "imports_hcl": HEADER + "\n\n" + "\n".join(blocks)}


def _changed_names(change):
    before = change.get("before")
    after = change.get("after")
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    names = set()
    for name in before.keys() | after.keys():
        if name not in before or name not in after or before[name] != after[name]:
            names.add(name)
    unknown = change.get("after_unknown")
    if isinstance(unknown, dict):
        names.update(name for name, value in unknown.items() if value is True)
    return sorted({name if name in PROVIDER_FIELD_NAMES else UNKNOWN_FIELD_MARKER for name in names})


def _is_mail_entry(entry):
    return (
        isinstance(entry, dict)
        and entry.get("mode") == "managed"
        and entry.get("type") == "cloudflare_dns_record"
        and entry.get("name") == "mail"
        and entry.get("module_address") is None
    )


def run_plan(text, declared_keys_arg):
    unreadable = {"safe": False, "checked": 0, "refused": []}
    try:
        declared = json.loads(declared_keys_arg)
    except ValueError:
        return 2, unreadable
    if not isinstance(declared, list) or not all(_valid_key(k) for k in declared):
        return 2, unreadable
    try:
        plan = json.loads(text)
    except ValueError:
        return 2, unreadable
    if not isinstance(plan, dict):
        return 2, unreadable
    changes = plan.get("resource_changes", [])
    if not isinstance(changes, list):
        return 2, unreadable
    refused = []
    seen = set()
    checked = 0
    for entry in changes:
        if not _is_mail_entry(entry):
            continue
        checked += 1
        key = entry.get("index")
        key = key if isinstance(key, str) and _valid_key(key) else ""
        change = entry.get("change") if isinstance(entry.get("change"), dict) else {}
        actions = change.get("actions")
        if actions == ["no-op"]:
            seen.add(key)
            continue
        if not isinstance(actions, list) or not all(isinstance(a, str) for a in actions):
            actions = ["unknown"]
        refused.append({"key": key, "actions": actions, "attributes": _changed_names(change)})
    for key in sorted(set(declared)):
        if key not in seen and not any(r["key"] == key for r in refused):
            refused.append({"key": key, "actions": ["missing"], "attributes": []})
    return (1 if refused else 0), {"safe": not refused, "checked": checked, "refused": refused}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ids")
    plan = sub.add_parser("plan")
    plan.add_argument("--declared-keys", required=True)
    args = parser.parse_args(argv)
    text = sys.stdin.read()
    if args.command == "ids":
        code, out = run_ids(text)
    else:
        code, out = run_plan(text, args.declared_keys)
    print(json.dumps(out, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
