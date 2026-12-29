#!/usr/bin/env python3
"""Plan, authorize and verify the Proxmox VM boot-settings convergence.

Four modes, JSON on stdin, JSON on stdout. Nothing here reads or writes Proxmox: the playbook makes
every request and passes the raw results in.

The declaration (an inventory var, passed through), exactly these keys:
  {"vm_boot": [{"vmid": int, "name": text, "onboot": bool, "order": int (optional),
                "up": int (optional)}, ...],
   "node_delay": {node name: seconds (0 to 300), ...}}
Each `vm_boot` entry needs vmid, name and onboot, and may carry order and up; any other key is refused. vmid is an
integer from 100 to 999999999 and unique in the list, the list may be empty. up needs order. node_delay may be empty.
Every problem in the declaration is collected and refused at once; a valid declaration then has every problem with
the live state it is checked against collected and refused at once. Refusals name the vmid, node or field.

  targets    {declaration, vms, nodes}
             -> {"vms": [{"vmid", "node", "type"}] sorted by vmid, the declared guests, "nodes": the node_delay node
             names sorted}. The playbook reads the config of exactly these. Refused whole when a live node name is not
             a node name, a live type is neither qemu nor lxc, a declared vmid is not in `vms` (the token may lack
             VM.Audit on /vms/<vmid>), a declared vmid is a template, a live name differs from the declared name, a
             declared guest's node is not online, or a node_delay node is not in `nodes` or not online.
  plan       {declaration, vms, nodes, ha, vm_configs, node_configs, storages, confirm_apply, check_mode}
             -> `operations`, the writes that converge the boot settings: every node op (sorted node) then every VM op
             (sorted vmid). A node op is PUT nodes/<node>/config with startall-onboot-delay when the live value differs.
             A VM op is PUT nodes/<node>/<type>/<vmid>/config with onboot ("1" or "0") when it differs, and startup
             when the parsed live startup differs from the declared one, or delete=startup when no order is declared
             and the live startup is not empty. A declared QEMU guest with onboot true also gets one `ide<N>`, `sata<N>`
             or `scsi<N>` key set to "none,media=cdrom" for each CD drive (a drive whose options hold exactly
             media=cdrom) that holds a volume on shared storage. A volume is shared when its storage's type is not
             btrfs, dir, lvm, lvmthin or zfspool, or when its `shared` mark is 1. A cloud-init volume on shared storage
             is never emptied; it is listed in `cloudinit_on_shared` instead. A CD volume with no storage part, or on
             a storage absent from `storages`, is refused, naming the vmid and the drive. The CD keys go into the
             same PUT as the guest's other keys. Every VM op carries Proxmox's `digest` field of the config read
             it was planned from, so Proxmox refuses the write when that config changed since. `sha256` is the digest
             of the operations, that field included, bound by confirm_apply
             as in backup_retention.py. `apply` is true only for a real run (not check mode) whose operations are
             non-empty and whose confirm_apply equals their sha256; a real run with any other confirm_apply is
             refused. `report` has one row per operation with the values before and after; a row whose operation
             empties a CD drive carries "cd": {slot: volume} before and {slot: "none"} after. `undeclared` lists the
             live non-template guests no declaration names, which are never an operation. `ha_managed` lists the
             declared guests that an HA resource manages, which get no operation. `startup_extra` lists a declared
             guest whose live startup carries a key other than order and up, or does not parse. `nodes_without_delay`
             and `templates` (the count of live templates, ignored) complete the picture. `needed` lists the privileges
             the operations need: ["VM.Config.Options", "/vms/<vmid>"] per VM op that sets onboot, startup or delete,
             ["VM.Config.CDROM", "/vms/<vmid>"] per VM op that empties a CD drive, and ["Sys.Modify", "/"] once
             when there is any node op or any QEMU op that sets or deletes startup (qemu-server checks Sys.Modify
             on / for that key; pve-container does not).
  authorize  {needed, permission_reads} -> refused unless the token holds every needed privilege, through
             cleanup_backup_archives.py's missing_privileges, which holds a privilege when its key is present.
             An empty `needed` is {"authorized": 0}.
  verify     {declaration, vms, nodes, ha, vm_configs, node_configs, storages} -> the plan's operations recomputed as
             in check mode; refused naming each target ("vm <vmid>" or "node <node>") that does not hold its declaration
             yet. Otherwise {"verified": {"vms": declared guests not managed by HA, "nodes": declared node count}}.
  `storages` in plan and verify is the raw storage list (rows with storage, type and an optional shared mark). A
  missing `storages` key gives the generic refusal.

Proxmox behaviour relied on (owner-verified from the pve-docs apidoc, read 2026-12-07):
- `GET cluster/resources?type=vm` rows carry vmid, name, node, type (qemu or lxc), template (0 or 1) and status.
  The listing omits every guest the token lacks VM.Audit on, so a declared vmid missing from it is refused.
- `GET nodes` rows carry node and status (online and others).
- `GET cluster/ha/resources` rows carry sid, such as vm:101 or ct:101; the vmid is its suffix.
- `GET|PUT nodes/<node>/qemu/<vmid>/config` and `nodes/<node>/lxc/<vmid>/config` carry onboot (a boolean, default 0)
  and startup (text of the form [[order=]N] [,up=N] [,down=N]). A PUT with delete=<key> removes the key.
- `GET|PUT nodes/<node>/config` carries startall-onboot-delay (an integer from 0 to 300, default 0).
- `GET storage` rows carry storage (the id), type and, when set, shared (0 or 1). The list answers every token and
  holds only the storages the token may audit or allocate on, so a volume on any other storage is refused.
  A storage counts as shared when its type is not a local one, marked or not, and also when it is marked shared: a
  node's own directory that carries the mark counts as shared too (`_shared_map`).
- A PUT that sets a CD drive to "none,media=cdrom" on a running guest changes the config at once, and the guest keeps
  running with nothing pending (checked by hand on five guests, read 2026-12-28).
- A config read carries `digest`, and a config PUT with a `digest` other than the live one is refused (qemu-server
  `src/PVE/API2/Qemu.pm` and pve-container `src/PVE/API2/LXC/Config.pm`, read 2026-12-28, master).
- Changing a CD drive needs VM.Config.CDROM on the guest (qemu-server `src/PVE/API2/Qemu.pm`, `$check_drive_perms`,
  read 2026-12-28, master).
- Setting or deleting startup on a QEMU guest also needs Sys.Modify on / (qemu-server `src/PVE/API2/Qemu.pm`,
  `$check_vm_modify_config_perm`, read 2026-12-08; the apidoc shows only the endpoint's own check). pve-container's
  `check_ct_modify_config_perm` asks VM.Config.Options only for onboot and startup.
A refusal exits 1 with {"refusal": "..."}; any other error exits 1 with a generic refusal.
"""

from __future__ import annotations

import json
import re
import sys
import types
from pathlib import Path

# Load the cleanup helper from its file, compiled from its source bytes, as backup_retention.py does: an import
# could run a stale cached `__pycache__` file. Its own loader finds the survey helper beside it.
_cleanup_path = Path(__file__).with_name("cleanup_backup_archives.py")
cleanup = types.ModuleType("cleanup_backup_archives")
cleanup.__file__ = str(_cleanup_path)
exec(compile(_cleanup_path.read_bytes(), str(_cleanup_path), "exec"), cleanup.__dict__)

survey = cleanup.survey
Refusal = cleanup.Refusal

NODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
NAME = re.compile(r"^[^\x00-\x1f\x7f]{1,128}\Z")
DECLARATION_KEYS = {"vm_boot", "node_delay"}
VM_REQUIRED = {"vmid", "name", "onboot"}
VM_OPTIONAL = {"order", "up"}
DELAY_MAX = 300
VMID_MIN = 100
VMID_MAX = 999999999
CD_SLOT = re.compile(r"^(ide|sata|scsi)[0-9]+\Z")
# Proxmox's own pattern (qemu-server `src/PVE/QemuServer/Drive.pm`, `drive_is_cloudinit`, read 2026-12-28, master). An
# ordinary image named cloudinit.iso does not match.
CLOUDINIT = re.compile(r"[:/](?:vm-[0-9]+-)?cloudinit(?:\.(?:raw|qcow2?|qed|vmdk|cloop))?\Z")
# The storage types whose volumes lie on one node unless storage.cfg marks the storage shared. Any other type, an
# unknown one included, counts as shared.
LOCAL_STORAGE_TYPES = {"btrfs", "dir", "lvm", "lvmthin", "zfspool"}
EMPTY_CD = "none,media=cdrom"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _node_name(value):
    return isinstance(value, str) and NODE.match(value) is not None


def _is_template(row):
    # Proxmox sends 0 or 1; the string "0" is not a template.
    return row.get("template") in (1, "1")


def _joined(head, problems):
    return f"{head}: " + "; ".join(problems) + "."


def _declaration(raw):
    if not isinstance(raw, dict) or set(raw) != DECLARATION_KEYS:
        raise Refusal("The VM boot declaration must have exactly the keys vm_boot and node_delay.")
    entries = raw["vm_boot"]
    delays = raw["node_delay"]
    if not isinstance(entries, list):
        raise Refusal("The VM boot declaration's vm_boot must be a list.")
    if not isinstance(delays, dict):
        raise Refusal("The VM boot declaration's node_delay must be a mapping of node name to seconds.")
    problems = []
    seen = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"vm_boot entry {index} is not a mapping")
            continue
        vmid = entry.get("vmid")
        label = f"vmid {vmid}" if _is_int(vmid) else f"vm_boot entry {index}"
        for key in sorted(VM_REQUIRED - set(entry)):
            problems.append(f"{label} lacks the required key {key}")
        for key in sorted(set(entry) - VM_REQUIRED - VM_OPTIONAL):
            problems.append(f"{label} has the unknown key {key}")
        if "vmid" in entry:
            if not _is_int(vmid) or not VMID_MIN <= vmid <= VMID_MAX:
                problems.append(
                    f"vm_boot entry {index} has a vmid that is not an integer from {VMID_MIN} to {VMID_MAX}"
                )
            elif vmid in seen:
                problems.append(f"vmid {vmid} is declared twice")
            else:
                seen.add(vmid)
        if "name" in entry and not (isinstance(entry["name"], str) and NAME.match(entry["name"])):
            problems.append(f"{label} has a name that is not text of 1 to 128 characters without control characters")
        if "onboot" in entry and type(entry["onboot"]) is not bool:
            problems.append(f"{label} has an onboot that is not true or false")
        for key in ("order", "up"):
            if key in entry and (not _is_int(entry[key]) or entry[key] < 0):
                problems.append(f"{label} has a {key} that is not an integer of at least 0")
        if "up" in entry and "order" not in entry:
            problems.append(f"{label} declares up without order")
    for node, seconds in delays.items():
        if not _node_name(node):
            problems.append(f"node_delay key {node!r} is not a node name")
        elif not _is_int(seconds) or not 0 <= seconds <= DELAY_MAX:
            problems.append(f"node_delay for node {node} is not an integer from 0 to {DELAY_MAX}")
    if problems:
        raise Refusal(_joined("The VM boot declaration is not valid", problems))
    return {"vms": {entry["vmid"]: entry for entry in entries}, "node_delay": delays}


def _live(vms, nodes):
    """The live guests by vmid, the node statuses by name, and every problem with their names and types."""
    problems = []
    node_status = {}
    for row in nodes:
        if not _node_name(row["node"]):
            problems.append(f"Proxmox reports the node name {row['node']!r}, which is not a node name")
        node_status[row["node"]] = row.get("status")
    guests = {}
    for row in vms:
        vmid = int(row["vmid"])
        guests[vmid] = row
        if not _node_name(row.get("node")):
            problems.append(f"vmid {vmid} is on the node name {row.get('node')!r}, which is not a node name")
        if row.get("type") not in ("qemu", "lxc"):
            problems.append(f"vmid {vmid} has the type {row.get('type')!r}, which is neither qemu nor lxc")
    return guests, node_status, problems


def _targets(decl, vms, nodes):
    guests, node_status, problems = _live(vms, nodes)
    for vmid in sorted(decl["vms"]):
        entry = decl["vms"][vmid]
        row = guests.get(vmid)
        if row is None:
            problems.append(
                f"vmid {vmid} is declared but is not in the guest listing (the token may lack VM.Audit on /vms/{vmid})"
            )
        elif _is_template(row):
            problems.append(f"vmid {vmid} is a template, and templates are never declared")
        else:
            if row.get("name") != entry["name"]:
                problems.append(f"vmid {vmid} is declared as {entry['name']!r} but is named {row.get('name')!r} live")
            if node_status.get(row.get("node")) != "online":
                problems.append(f"vmid {vmid} is on node {row.get('node')!r}, which is not online")
    for node in sorted(decl["node_delay"]):
        if node_status.get(node) != "online":
            problems.append(f"node_delay names node {node}, which is not in the node listing or not online")
    if problems:
        raise Refusal(_joined("The VM boot targets do not match the live cluster", problems))
    return guests, node_status


def _config_reads(results, key_of, targets):
    """{key: config data} for each (key, label) target with exactly one 200 read, and the problems of the rest."""
    by_key = {}
    for read in results:
        by_key.setdefault(key_of(read), []).append(read)
    found, problems = {}, []
    for key, label in targets:
        reads = by_key.get(key, [])
        if len(reads) != 1:
            problems.append(f"{label} has {len(reads)} config reads, expected exactly one")
        elif reads[0].get("status") != 200:
            problems.append(f"{label}: Proxmox answered {reads[0].get('status')} reading its config")
        else:
            found[key] = (reads[0].get("json") or {}).get("data") or {}
    return found, problems


def _parse_startup(text):
    """The keys of a startup text as {order|up|down: int}; None when a part is neither a key=value nor bare digits,
    or a key repeats. A bare number is the order."""
    found = {}
    if not text:
        return found
    for part in text.split(","):
        part = part.strip()
        if re.fullmatch(r"[0-9]+", part):
            key, value = "order", part
        else:
            match = re.fullmatch(r"(order|up|down)=([0-9]+)", part)
            if match is None:
                return None
            key, value = match.groups()
        if key in found:
            return None
        found[key] = int(value)
    return found


def _desired_startup(entry):
    """The declared startup text, or None when no order is declared."""
    if entry.get("order") is None:
        return None
    text = f"order={entry['order']}"
    if entry.get("up") is not None:
        text += f",up={entry['up']}"
    return text


def _shared_map(rows):
    """Each storage id's shared flag: a storage of a type that is not local is shared, and so is one marked shared.

    The archive cleanup asks for both, the mark and a type in SHARED_TYPES, because its safe side is "not shared".
    Here the safe side is "shared": a CD wrongly emptied can be attached again, one wrongly kept stops a guest at boot.
    """
    return {row["storage"]: row.get("type") not in LOCAL_STORAGE_TYPES or survey._flag(row.get("shared"))
            for row in rows}


def _cd_changes(vmid, cfg, shared):
    """For one guest config: the CD drives to empty as {slot: volume}, the cloud-init drives on shared storage, and the
    problems. A drive counts as a CD only when one of its parts is exactly media=cdrom, so a disk is never touched. A CD
    whose text does not start with the volume is a problem, because the volume it holds is then not known."""
    empty, cloudinit, problems = {}, [], []
    for slot in sorted(key for key in cfg if CD_SLOT.match(key)):
        parts = str(cfg[slot]).split(",")
        if "media=cdrom" not in parts:
            continue
        volume = parts[0].removeprefix("file=")
        if volume in ("none", "cdrom"):
            continue
        storage, colon, _ = volume.partition(":")
        if not colon or storage not in shared:
            problems.append(
                f"vm {vmid} drive {slot} holds {volume}, which is on no storage in the storage list (the token "
                "may lack Datastore.Audit on that storage)"
            )
        elif not shared[storage]:
            continue
        elif CLOUDINIT.search(volume):
            cloudinit.append({"vmid": vmid, "drive": slot, "volume": volume})
        else:
            empty[slot] = volume
    return empty, cloudinit, problems


def _compute(decl, data):
    """The plan's result without the confirm gate, and the names of its targets in operation order."""
    shared = _shared_map(data["storages"])
    guests, node_status = _targets(decl, data["vms"], data["nodes"])
    ha = set()
    for row in data["ha"]:
        match = re.fullmatch(r"[a-z]+:([0-9]+)", str(row["sid"]))
        if match:
            ha.add(int(match.group(1)))
    vm_reads, vm_problems = _config_reads(
        data["vm_configs"],
        lambda read: int(read["item"]["vmid"]),
        # An HA-managed guest gets no operation, so its config read is not required.
        [(vmid, f"vm {vmid} on node {guests[vmid]['node']}") for vmid in sorted(decl["vms"]) if vmid not in ha],
    )
    node_reads, node_problems = _config_reads(
        data["node_configs"], lambda read: read["item"], [(node, f"node {node}") for node in sorted(decl["node_delay"])]
    )
    if vm_problems or node_problems:
        raise Refusal(_joined("Proxmox's config reads do not cover the VM boot targets", vm_problems + node_problems))

    operations, names, needed, report, startup_extra, ha_managed = [], [], [], [], [], []
    cloudinit_on_shared, cd_problems = [], []
    for node in sorted(decl["node_delay"]):
        live = int(node_reads[node].get("startall-onboot-delay", 0))
        want = decl["node_delay"][node]
        if live != want:
            operations.append(
                {"method": "PUT", "path": f"nodes/{node}/config", "body": {"startall-onboot-delay": str(want)}}
            )
            names.append(f"node {node}")
            report.append({"target": f"node {node}", "before": {"delay": live}, "after": {"delay": want}})
    # Only node ops are in `operations` yet. A QEMU guest's startup set or delete adds Sys.Modify below (docstring).
    sys_modify = bool(operations)
    for vmid in sorted(decl["vms"]):
        entry = decl["vms"][vmid]
        if vmid in ha:
            ha_managed.append({"vmid": vmid, "name": entry["name"]})
            continue
        row = guests[vmid]
        cfg = vm_reads[vmid]
        live_onboot = int(cfg.get("onboot", 0))
        want_onboot = 1 if entry["onboot"] else 0
        live_text = cfg.get("startup", "")
        parsed = _parse_startup(live_text)
        if parsed is None or "down" in parsed:
            startup_extra.append({"vmid": vmid, "startup": live_text})
        want_text = _desired_startup(entry)
        body = {}
        if live_onboot != want_onboot:
            body["onboot"] = str(want_onboot)
        if want_text is None and live_text:
            body["delete"] = "startup"
        elif parsed != _parse_startup(want_text or ""):
            body["startup"] = want_text
        # Only a declared start-at-boot QEMU guest has its CD drives emptied; other guests keep theirs.
        cd_empty = {}
        if entry["onboot"] and row["type"] == "qemu":
            cd_empty, guest_cloudinit, guest_problems = _cd_changes(vmid, cfg, shared)
            cloudinit_on_shared += guest_cloudinit
            cd_problems += guest_problems
            body.update(dict.fromkeys(cd_empty, EMPTY_CD))
        if body:
            # Proxmox refuses the write when the config changed after this read. A read without a digest is refused
            # here, so no write goes out unprotected.
            digest = cfg.get("digest")
            if not isinstance(digest, str) or not digest:
                raise Refusal(f"Proxmox's config read of vm {vmid} has no digest, so its write cannot be protected")
            body["digest"] = digest
            operations.append(
                {"method": "PUT", "path": f"nodes/{row['node']}/{row['type']}/{vmid}/config", "body": body}
            )
            if {"onboot", "startup", "delete"} & body.keys():
                needed.append(["VM.Config.Options", f"/vms/{vmid}"])
            if cd_empty:
                needed.append(["VM.Config.CDROM", f"/vms/{vmid}"])
            if row["type"] == "qemu" and ("startup" in body or "delete" in body):
                sys_modify = True
            names.append(f"vm {vmid}")
            before = {"onboot": live_onboot, "startup": live_text or None}
            after = {"onboot": want_onboot, "startup": want_text}
            if cd_empty:
                before["cd"] = cd_empty
                after["cd"] = dict.fromkeys(cd_empty, "none")
            report.append({"target": f"vm {vmid} {entry['name']}", "before": before, "after": after})
    if cd_problems:
        raise Refusal(
            _joined("Proxmox's CD drives of these guests cannot be checked against the storage list", cd_problems)
        )
    if sys_modify:
        needed.insert(0, ["Sys.Modify", "/"])
    result = {
        "operations": operations,
        "report": report,
        "cloudinit_on_shared": cloudinit_on_shared,
        "undeclared": [
            {"vmid": v, "name": r.get("name"), "node": r.get("node"), "status": r.get("status")}
            for v, r in sorted(guests.items())
            if v not in decl["vms"] and not _is_template(r)
        ],
        "ha_managed": ha_managed,
        "startup_extra": startup_extra,
        "nodes_without_delay": sorted(n for n in node_status if n not in decl["node_delay"]),
        "templates": sum(1 for r in guests.values() if _is_template(r)),
        "needed": needed,
    }
    return result, names


def targets(data):
    decl = _declaration(data["declaration"])
    guests, _ = _targets(decl, data["vms"], data["nodes"])
    return {
        "vms": [{"vmid": v, "node": guests[v]["node"], "type": guests[v]["type"]} for v in sorted(decl["vms"])],
        "nodes": sorted(decl["node_delay"]),
    }


def plan(data):
    decl = _declaration(data["declaration"])
    result, _ = _compute(decl, data)
    operations = result["operations"]
    sha = cleanup.digest([[op["method"], op["path"], sorted(op["body"].items())] for op in operations])
    confirm = data.get("confirm_apply") or ""
    check_mode = bool(data.get("check_mode"))
    if operations and not check_mode and confirm != sha:
        raise Refusal(
            f"confirm_apply does not match these operations; their sha256 is {sha}. "
            "Dry-run first and confirm that value."
        )
    result["sha256"] = sha
    # A real run whose confirm differs was refused above, so a real run here is confirmed.
    result["apply"] = bool(operations) and not check_mode
    return result


def authorize(data):
    needed = data["needed"]
    privileges = cleanup.privileges_from(data["permission_reads"])
    missing = cleanup.missing_privileges(needed, privileges)
    if missing:
        raise Refusal(f"The Proxmox token cannot change these boot settings: missing {'; '.join(missing)}.")
    return {"authorized": len(needed)}


def verify(data):
    decl = _declaration(data["declaration"])
    result, names = _compute(decl, data)
    if names:
        raise Refusal(f"These targets do not hold their declaration: {', '.join(names)}.")
    return {"verified": {"vms": len(decl["vms"]) - len(result["ha_managed"]), "nodes": len(decl["node_delay"])}}


def main(argv=None, stdin=sys.stdin, stdout=sys.stdout):
    argv = sys.argv[1:] if argv is None else argv
    modes = {"targets": targets, "plan": plan, "authorize": authorize, "verify": verify}
    try:
        mode = argv[0] if argv else ""
        if mode not in modes:
            raise Refusal("usage: vm_boot.py targets|plan|authorize|verify < input.json")
        result = modes[mode](json.load(stdin))
    except Refusal as exc:
        json.dump({"refusal": str(exc)}, stdout)
        return 1
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        json.dump({"refusal": "Proxmox returned data this VM boot plan does not recognise."}, stdout)
        return 1
    json.dump(result, stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
