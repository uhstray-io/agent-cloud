#!/usr/bin/env python3
"""Decide whether the nightly Proxmox backups worked and still have room (check-proxmox-backups.yml).

JSON on stdin: {plan, nodes, jobs, vms, storage_listings, content_reads, ceph_status, ceph_disks, now}. `plan`
is survey_backup_storage.py's plan, `now` a Unix time, the rest are the play's raw reads.
JSON on stdout: {failures: [text], not_backed_up: [text]}. Every text holds names, vmids, storage IDs, ages,
percentages and Ceph check codes only. A guest in no enabled job is listed, not failed: leaving it out may be
a decision. An archive or Ceph read that failed is a failure of its own, so it hides no other. Data the check
does not recognise exits 1 with {"refusal": text}.
"""

from __future__ import annotations

import json
import sys

from survey_backup_storage import Refusal, _enabled, _flag, _health, _job_guests, _ok, _osd_leaves

# ponytail: one limit for every job, because every job is daily; a weekly job needs its own limit.
MAX_AGE_HOURS = 24
MAX_USED_PERCENT = 80
# By default Ceph raises it after one slow write and keeps it for 24 hours, so the nightly backups hold it up for
# good on spinning disks. The price: a failing disk that only gets slow, and never goes down, is not reported here.
IGNORED_CEPH_CODE = "BLUESTORE_SLOW_OP_ALERT"


def _label(vmid, existing):
    guest = existing.get(vmid)
    return f"{guest.get('name') or 'guest'} ({vmid})" if guest else f"guest {vmid}, which Proxmox does not list,"


def check(data):
    existing = {int(v["vmid"]): v for v in data["vms"]}
    jobs = [j for j in data["jobs"] if j.get("type", "vzdump") == "vzdump" and _enabled(j)]
    failures = [] if jobs else ["no backup job is enabled"]

    active = {}  # storage ID -> the online nodes it is active on
    for listing in data["storage_listings"]:
        for row in listing["json"]["data"]:
            if _flag(row.get("active")):
                active.setdefault(row["storage"], set()).add(listing["item"])
    online = {listing["item"] for listing in data["storage_listings"]}
    offline = sorted(n["node"] for n in data["nodes"] if n.get("status") != "online")

    wanted = {}  # storage ID -> the guests its jobs back up
    for job in jobs:
        if not job.get("storage"):
            failures.append(f"backup job {job.get('id')} names no storage")
            continue
        selects, guests = _job_guests(job, existing)
        wanted.setdefault(job["storage"], set()).update(guests)
        # Proxmox may leave out the guests of a node that is not online, and such a job takes its guests from that
        # listing (cleanup_backup_archives.py judges a job the same way).
        if offline and selects in ("pool", "all") and job.get("node") not in online:
            failures.append(f"backup job {job.get('id')} selects its guests by {selects} and {', '.join(offline)} is "
                            "not online, so a guest there may be missing from this check")

    newest = {}  # (storage ID, vmid) -> the newest archive's time
    unread = set()
    for read in data["content_reads"]:
        storage = read["item"]["storage"]
        if storage not in wanted:  # only a disabled job names it
            continue
        try:
            volumes = _ok(read, "backups", storage, "Datastore.Audit")
        except Refusal as exc:
            failures.append(str(exc).rstrip("."))
            unread.add(storage)
            continue
        for volume in volumes:
            if volume.get("content") == "backup" and volume.get("vmid") is not None:
                key = (storage, int(volume["vmid"]))
                newest[key] = max(newest.get(key, 0), int(volume["ctime"]))

    for storage, guests in sorted(wanted.items()):
        nodes = {existing[v]["node"] for v in guests if v in existing} & online
        missing = sorted(nodes - active.get(storage, set()))
        if missing or storage not in active:
            failures.append(f"storage {storage} is not active on {', '.join(missing) or 'any online node'}")
        if storage in unread:
            continue
        for vmid in sorted(guests):
            age = (data["now"] - newest.get((storage, vmid), 0)) / 3600
            if (storage, vmid) not in newest:
                failures.append(f"{_label(vmid, existing)} has no backup on {storage}")
            elif age > MAX_AGE_HOURS:
                failures.append(f"{_label(vmid, existing)} was last backed up {age / 24:.1f} days ago")

    for read in data["plan"]["reads"]:
        total, used = read["status"].get("total"), read["status"].get("used")
        if read["storage"] not in wanted:
            continue
        if not total or used is None:
            failures.append(f"storage {read['storage']} reports no size")
        elif 100 * used / total >= MAX_USED_PERCENT:
            failures.append(f"storage {read['storage']} is {100 * used / total:.0f}% full")

    if data["plan"]["ceph"]:
        status = data["ceph_status"]
        health = _health(((status.get("json") or {}).get("data") or {}).get("health"))
        if status.get("status") != 200 or not health["status"]:
            failures.append(f"the Ceph health could not be read (status {status.get('status')})")
        elif health["status"] != "HEALTH_OK":
            codes = [c["code"] for c in health["checks"] or [] if c["code"] != IGNORED_CEPH_CODE]
            if codes or not health["checks"]:
                failures.append(f"Ceph reports {health['status']}: {', '.join(codes) or 'no check named'}")
        # Ceph's health leaves out a disk it has marked `out`, which it does minutes after the disk goes down
        # (OSDMap::check_health), so the disks are read as well.
        tree = data["ceph_disks"]
        disks = _osd_leaves(((tree.get("json") or {}).get("data") or {}).get("root"), None, [])
        if tree.get("status") != 200 or not disks:
            failures.append(f"the Ceph disks could not be read (status {tree.get('status')})")
        failures += [f"Ceph disk {disk.get('name')} on {host} is {disk.get('status') or 'in an unknown state'}"
                     for disk, host in disks if disk.get("status") != "up"]

    backed_up = set().union(*wanted.values())
    return {"failures": failures,
            "not_backed_up": [_label(v, existing) for v, guest in sorted(existing.items())
                              if v not in backed_up and not _flag(guest.get("template"))]}


def main():
    try:
        result = check(json.load(sys.stdin))
    except Refusal as exc:
        result = {"refusal": str(exc)}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        # The message can quote a value, so only the class is printed.
        result = {"refusal": f"Proxmox returned data this check does not recognise ({type(exc).__name__})."}
    json.dump(result, sys.stdout)
    return 1 if "refusal" in result else 0


if __name__ == "__main__":
    sys.exit(main())
