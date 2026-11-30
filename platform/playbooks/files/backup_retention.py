#!/usr/bin/env python3
"""Plan, authorize, preview and verify the Proxmox backup-job convergence.

Four modes, JSON on stdin, JSON on stdout. Nothing here reads or writes Proxmox: the playbook makes
every request and passes the raw results in.

The declaration (an inventory var, passed through), exactly these keys, `copy_from` optional:
  {"storage": storage id, "keep_last": N, "copy_from": job id,
   "jobs": [{"id": job id, "schedule": text, "vmids": [vmid, ...], "keep_last": N (optional),
             "node": node (optional)}, ...],
   "not_backed_up": [vmid, ...], "disable": [job id, ...]}
Every declared job is held to its managed keys (MANAGED): schedule, storage, its exact vmid list,
`prune-backups=keep-last=<its keep_last, else keep_last>`, `remove=1`, `notification-mode=notification-system`,
`enabled=1`, and `node` when declared (a live node is deleted, PUT `delete=node`, when none is declared). Any
other key of an existing job is left alone. A declared job that does not exist is created (POST) with its managed
keys plus the COPIED keys of the existing job `copy_from`. `not_backed_up` names guests that exist and are
deliberately in no declared job; each `disable` job is set to enabled=0. Every other job is left alone and
listed in `unchanged`.

  plan       {declaration, jobs, guests [{vmid, node}], nodes [online node name], version, confirm_apply,
             check_mode}
             -> `operations` in four groups: every POST cluster/backup, then the PUTs of jobs that gain a guest, then
             the other PUTs, then the `disable` PUTs (the last group can be dropped alone). A guest moving between
             existing jobs is held by its new job before its old job drops it, unless its old job also gains a guest and
             is declared first; an interrupted run is then red at the verify until rerun. One PUT per job carrying only
             the keys that change; form values all strings. Also their `sha256`, a `report` per touched job (keep and
             vmids before and after), `nodes` (per declared job, the nodes its guests live on now, so the operator can
             stagger the schedules), `placement` (the node of every guest a live enabled job lists or a declared job
             names, null when the token cannot see it), `dropped_gone` (guests no enabled job will list after the plan
             that the token cannot see), `needed` privileges, `previews` for the prune dry-runs, `not_copied` (copy_from
             keys a new job does not inherit), `unchanged`, the `version` echoed, and `apply`: true only for a real run
             (not check mode) whose operations are non-empty and whose confirm_apply equals their sha256; a real run
             with any other confirm_apply is refused. No operations means converged.
  authorize  {needed, permission_reads} -> refused unless the token holds every needed privilege
             (Sys.Modify on / for any backup-job write; Datastore.Allocate on /storage/<storage> for each storage,
             old and new, of a job created, updated or disabled; VM.Audit on /vms/<vmid> for each `dropped_gone`
             guest, so "invisible" is never taken for "gone").
  preview    {previews, prune_reads} -> per preview, how many archives of the job's guests Proxmox's prune
             dry-run would remove and keep at the job's new keep-last, on the declared storage.
  verify     {declaration, jobs} -> refused unless the re-read jobs match the declaration: every declared job
             exists as a vzdump job holding exactly its managed values, every declared guest is held by exactly
             its declared job among the enabled vzdump jobs, every `disable` job is disabled, and no
             `not_backed_up` guest is in a declared job.

Guests and drops. `cluster/resources` lists only the guests the token holds VM.Audit on, so a vmid missing from
`guests` is gone or invisible. A declared vmid must be a visible guest. A guest an enabled vzdump job lists
today that no enabled job would list after the plan is refused when it is visible and not in `not_backed_up`
(a forgotten line must not stop a backup); when it is not visible it is allowed only with VM.Audit on
/vms/<vmid> (needed, and named in `dropped_gone`). A declared guest that an undeclared enabled vzdump job also
holds is refused (it would be backed up twice), as is any enabled pool job (its members are not read here).

Proxmox behaviour relied on, pve-manager e5ac6d6f3d47fa3d780a8ac7c1ef271e136078c3 and pve-guest-common 17c2695a:
- pve-manager Jobs.pm:322: a job with `node` set is scheduled only on that node; without it, on every node.
- pve-manager API2/VZDump.pm:101-117: each node backs up only its own guests from the job's list; vmids unknown to the
  cluster are added to every node's list and fail there.
- pve-manager VZDump.pm:1603-1611: with `node` set, a listed guest living on another node is skipped silently, so a
  declared pinned job whose guest lives elsewhere is refused.
- pve-manager API2/Backup.pm:523-526, :559-560, :607-612: PUT cluster/backup/<id> takes `delete`, a list of keys to
  remove. :618-631: a PUT `vmid` deletes `all`, `exclude` and `pool`, so a declared existing job must select by
  an explicit vmid list. :69-91: a create or update needs Datastore.Allocate on the new storage and on the
  current one (VZDump.pm:74-79: `storage`, else `local`). :43-45: `tmpdir`, `dumpdir` and `script` are
  root-only, so a copy_from carrying one is refused rather than half-copied. Every write needs Sys.Modify on /
  and a POST without `id` gets a random UUID (read 2026-11-18 at pve-manager master 60a22e26), so the id is
  always sent.
- pve-guest-common Common.pm:256-269: `notification-mode` is one of auto, legacy-sendmail, notification-system,
  none, default auto. :352-357: `remove` is a boolean, default 1; vzdump prunes only with it on, and a job
  without its own takes its node's value, so it is set on every declared job.
A refusal exits 1 with {"refusal": "..."}; refusals name job ids, guests, nodes and fields, never a value read
from the token or a URL.
"""

from __future__ import annotations

import json
import re
import sys
import types
from pathlib import Path

# Load the cleanup helper from its file, compiled from its source bytes, for the reason its own loader gives
# (an import could run a stale cached `__pycache__` file). `__file__` is set first: its loader finds the
# survey helper beside it.
_cleanup_path = Path(__file__).with_name("cleanup_backup_archives.py")
cleanup = types.ModuleType("cleanup_backup_archives")
cleanup.__file__ = str(_cleanup_path)
exec(compile(_cleanup_path.read_bytes(), str(_cleanup_path), "exec"), cleanup.__dict__)

survey = cleanup.survey
Refusal = cleanup.Refusal

JOB_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SCHEDULE = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")
DECLARATION_KEYS = {"storage", "keep_last", "copy_from", "jobs", "not_backed_up", "disable"}
JOB_KEYS = {"id", "schedule", "vmids"}
JOB_OPTIONAL = {"keep_last", "node"}
# The keys this convergence sets on every declared job; any other key of an existing job is left alone.
MANAGED = ("schedule", "storage", "vmid", "prune-backups", "remove", "notification-mode", "enabled", "node")
# copy_from keys a new job inherits; any other key it holds outside MANAGED is named in `not_copied`.
# mailto and mailnotification are not copied: notification-system ignores them (pve-guest-common
# PVE/VZDump/Common.pm:256-269 at 17c2695a), and copying them would only carry an address into the bodies.
COPIED = ("mode", "compress", "notes-template", "repeat-missed", "fleecing")
NEVER_COPIED = {"id", "type", "comment", "next-run"}
ROOT_ONLY = ("tmpdir", "dumpdir", "script")
NOTIFICATION_MODE = "notification-system"


def _count(value, field, minimum):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise Refusal(f"The retention declaration's {field} must be an integer of at least {minimum}.")
    return value


def _job_id(value, field):
    if not isinstance(value, str) or not JOB_ID.match(value):
        raise Refusal(f"The retention declaration's {field} is not a backup job id.")
    return value


def _name(value, field):
    if not isinstance(value, str) or not survey.NAME.match(value):
        raise Refusal(f"The retention declaration's {field} is not a Proxmox name.")
    return value


def _vmid_list(value, field, empty_ok):
    if not isinstance(value, list) or (not value and not empty_ok):
        raise Refusal(f"The retention declaration's {field} must be a {'' if empty_ok else 'non-empty '}list of vmids.")
    vmids = [_count(v, f"{field} entry", 100) for v in value]
    if len(set(vmids)) != len(vmids):
        raise Refusal(f"The retention declaration's {field} lists a guest twice.")
    return vmids


def _declaration(raw):
    if not isinstance(raw, dict) or not DECLARATION_KEYS - {"copy_from"} <= set(raw) <= DECLARATION_KEYS:
        raise Refusal("The retention declaration must have exactly the keys storage, keep_last, copy_from "
                      "(optional), jobs, not_backed_up and disable.")
    storage = _name(raw["storage"], "storage")
    keep = _count(raw["keep_last"], "keep_last", 1)
    copy_from = raw.get("copy_from")
    if copy_from is not None:
        _job_id(copy_from, "copy_from")
    if not isinstance(raw["jobs"], list):
        raise Refusal("The retention declaration's jobs must be a list.")
    jobs = []
    for entry in raw["jobs"]:
        if not isinstance(entry, dict) or not JOB_KEYS <= set(entry) <= JOB_KEYS | JOB_OPTIONAL:
            raise Refusal("Each jobs entry must have exactly the keys id, schedule, vmids, and optionally "
                          "keep_last and node.")
        job_id = _job_id(entry["id"], "jobs id")
        if not isinstance(entry["schedule"], str) or not SCHEDULE.match(entry["schedule"]):
            raise Refusal(f"Job {job_id}'s schedule must be one line of text.")
        jobs.append({"id": job_id, "schedule": entry["schedule"],
                     "vmids": sorted(_vmid_list(entry["vmids"], f"job {job_id} vmids", False)),
                     "keep_last": _count(entry.get("keep_last", keep), f"job {job_id} keep_last", 1),
                     "node": None if entry.get("node") is None else _name(entry["node"], f"job {job_id} node")})
    ids = [j["id"] for j in jobs]
    if len(set(ids)) != len(ids):
        raise Refusal("The retention declaration's jobs lists a job id twice.")
    not_backed_up = _vmid_list(raw["not_backed_up"], "not_backed_up", True)
    if not isinstance(raw["disable"], list):
        raise Refusal("The retention declaration's disable must be a list of job ids.")
    disable = [_job_id(j, "disable entry") for j in raw["disable"]]
    if len(set(disable)) != len(disable):
        raise Refusal("The retention declaration's disable lists a job id twice.")
    both = sorted(set(ids) & set(disable))
    if both:
        raise Refusal(f"Job {', '.join(both)} is declared both in jobs and in disable.")
    owner = {}
    for j in jobs:
        for vmid in j["vmids"]:
            if vmid in owner:
                raise Refusal(f"Guest {vmid} is declared in jobs {owner[vmid]} and {j['id']}.")
            owner[vmid] = j["id"]
    for vmid in not_backed_up:
        if vmid in owner:
            raise Refusal(f"Guest {vmid} is declared in job {owner[vmid]} and in not_backed_up.")
    return {"storage": storage, "copy_from": copy_from, "jobs": jobs, "not_backed_up": not_backed_up,
            "disable": disable, "owner": owner}


def _jobs(raw):
    if not isinstance(raw, list):
        raise Refusal("The Proxmox token may not list the backup jobs (needs Sys.Audit on /).")
    by_id = {}
    for job in raw:
        if not isinstance(job, dict) or not isinstance(job.get("id"), str):
            raise Refusal("Proxmox returned a backup job without an id.")
        by_id[job["id"]] = job
    return by_id


def _keep(job):
    """A job's prune-backups as canonical text (object or string form), or None when it sets none."""
    value = survey._retention(job)
    return None if value == survey.DEFAULT_RETENTION else value


def _form(value):
    """A copied value as the text a POST takes: the job list returns a property string (fleecing) as an object."""
    if isinstance(value, dict):
        return ",".join(f"{k}={value[k]}" for k in sorted(value))
    return str(value)


def _vzdump(job):
    return job.get("type", "vzdump") == "vzdump"


def _active(job):
    """Whether a job is an enabled vzdump job, the only kind that backs anything up on its schedule."""
    return _vzdump(job) and survey._enabled(job)


def _explicit(job):
    """Whether a job selects its guests by an explicit vmid list only."""
    return not job.get("pool") and not survey._flag(job.get("all")) and not job.get("exclude")


def _live_vmids(job):
    return sorted(survey._vmids(job.get("vmid")))


def _holders(by_id, vmid, guests, among):
    """The enabled vzdump jobs in `among` that back up `vmid`. A pool job's members are not read here, so one is
    refused: unknown membership is never taken as not a member."""
    existing = {g: {} for g in guests}
    out = []
    for job_id, job in sorted(by_id.items()):
        if job_id not in among or not _active(job):
            continue
        if job.get("pool"):
            raise Refusal(f"Enabled pool job {job_id} may back up guest {vmid}; its members are not read here.")
        # Guest nodes are not read here, so a node-bound all job counts every guest (never fewer).
        _, held = survey._job_guests({k: v for k, v in job.items() if k != "node"}, existing)
        if vmid in held:
            out.append(job_id)
    return out


def _desired(decl, entry):
    """A declared job's managed keys as form values; `node` only when declared."""
    body = {"schedule": entry["schedule"], "storage": decl["storage"],
            "vmid": ",".join(str(v) for v in entry["vmids"]), "prune-backups": f"keep-last={entry['keep_last']}",
            "remove": "1", "notification-mode": NOTIFICATION_MODE, "enabled": "1"}
    if entry["node"] is not None:
        body["node"] = entry["node"]
    return body


def _differs(job, key, value):
    """Whether an existing job's `key` differs from the managed form `value`."""
    if key == "vmid":
        return survey._vmids(job.get("vmid")) != survey._vmids(value)
    if key == "prune-backups":
        return _keep(job) != value
    if key == "remove":
        return survey._remove(job.get("remove")) is not True
    if key == "enabled":
        return not survey._enabled(job)
    return job.get(key) != value


def _changes(decl, entry, job):
    """The PUT body that takes an existing job to its declaration; empty when the job already holds it."""
    body = {k: v for k, v in _desired(decl, entry).items() if _differs(job, k, v)}
    if entry["node"] is None and job.get("node"):
        body["delete"] = "node"
    return body


def _storage_of(job):
    """The storage a job writes to as Proxmox's write check reads it (VZDump.pm get_storage_param)."""
    return job.get("storage") or "local"


def plan(data):
    decl = _declaration(data["declaration"])
    by_id = _jobs(data["jobs"])
    guests = {int(g["vmid"]): g.get("node") for g in data["guests"] if survey._is_vmid(g.get("vmid", ""))}
    online = set(data["nodes"])
    declared_ids = {j["id"] for j in decl["jobs"]}
    disable = decl["disable"]
    others = {j for j in by_id if j not in declared_ids and j not in disable}

    for vmid in decl["not_backed_up"]:
        if vmid not in guests:
            raise Refusal(f"not_backed_up names guest {vmid}, which is not a guest this token can see.")

    posts, adds, removes, disables, previews, report = [], [], [], [], [], []
    not_copied, nodes, storages = {}, {}, set()
    for entry in decl["jobs"]:
        job_id = entry["id"]
        for vmid in entry["vmids"]:
            if vmid not in guests:
                raise Refusal(f"Job {job_id} names guest {vmid}, which is not a guest this token can see: gone, "
                              f"or the token lacks VM.Audit on /vms/{vmid}.")
        if entry["node"] is not None:
            if entry["node"] not in online:
                raise Refusal(f"Job {job_id} is pinned to node {entry['node']}, which is not an online node.")
            for vmid in entry["vmids"]:
                if guests[vmid] != entry["node"]:
                    raise Refusal(f"Job {job_id} is pinned to node {entry['node']}, but guest {vmid} lives on node "
                                  f"{guests[vmid]}; vzdump would skip it silently.")
        nodes[job_id] = sorted({str(guests[v]) for v in entry["vmids"]})
        for vmid in entry["vmids"]:
            twice = _holders(by_id, vmid, guests, others)
            if twice:
                raise Refusal(f"Guest {vmid} is also backed up by enabled job {', '.join(twice)}; "
                              f"job {job_id} would back it up twice.")
        want = _desired(decl, entry)
        job = by_id.get(job_id)
        if job is None:
            posts.append((job_id, want))
            report.append({"id": job_id, "before_keep": None, "after_keep": want["prune-backups"],
                           "before_vmids": [], "after_vmids": entry["vmids"]})
            previews.append({"job": job_id, "storage": decl["storage"], "keep_last": entry["keep_last"],
                             "vmids": entry["vmids"]})
            storages.add(decl["storage"])
            continue
        if not _vzdump(job):
            raise Refusal(f"Declared backup job {job_id} is not a vzdump job.")
        if not _explicit(job):
            raise Refusal(f"Declared backup job {job_id} selects guests by all, pool or exclude; a vmid list "
                          "would replace that selection and drop the guests it held.")
        body = _changes(decl, entry, job)
        if not body:
            continue
        storages |= {decl["storage"], _storage_of(job)}
        before = _live_vmids(job)
        # A job that gains any guest writes before every job that only loses guests, so a guest moving
        # between two existing jobs is never in neither if the run stops between them.
        (adds if set(entry["vmids"]) - set(before) else removes).append((job_id, body))
        report.append({"id": job_id, "before_keep": _keep(job), "after_keep": want["prune-backups"],
                       "before_vmids": before, "after_vmids": entry["vmids"]})
        if "prune-backups" in body:
            previews.append({"job": job_id, "storage": decl["storage"], "keep_last": entry["keep_last"],
                             "vmids": entry["vmids"]})

    for job_id in disable:
        job = by_id.get(job_id)
        if job is None:
            raise Refusal(f"Backup job {job_id} to disable does not exist.")
        if not _vzdump(job):
            raise Refusal(f"Backup job {job_id} to disable is not a vzdump job.")
        if survey._enabled(job):
            if job.get("pool"):
                raise Refusal(f"Backup job {job_id} to disable selects pool {job['pool']}; its members are not "
                              "read here, so the guests it would stop backing up are unknown.")
            disables.append((job_id, {"enabled": "0"}))
            storages.add(_storage_of(job))

    if posts:
        source_id = decl["copy_from"]
        src = by_id.get(source_id) if source_id is not None else None
        if src is None:
            raise Refusal(f"Job {posts[0][0]} is to be created, but copy_from names no existing backup job.")
        if not _vzdump(src):
            raise Refusal(f"copy_from job {source_id} is not a vzdump job.")
        root = [k for k in ROOT_ONLY if src.get(k) not in (None, "")]
        if root:
            raise Refusal(f"Backup job {source_id} sets {', '.join(root)}, which only root may set; "
                          "a new job cannot copy it.")
        copied = {k: _form(src[k]) for k in COPIED if k in src}
        skipped = sorted(k for k in src if k not in COPIED and k not in NEVER_COPIED and k not in MANAGED)
        for job_id, want in posts:
            want.update(copied)
            want["id"] = job_id
            if skipped:
                not_copied[job_id] = skipped

    # The guests each enabled vzdump job backs up, chosen as vzdump chooses them (vmid list, all or exclude,
    # and a node drops guests living elsewhere), before and after the plan. Pool jobs are left out of both:
    # a declared or disabled one is refused above, and an undeclared one is left as it is.
    existing = {v: {"node": n} for v, n in guests.items()}

    def held(jobs):
        return set().union(*(survey._job_guests(j, existing)[1] for j in jobs if _active(j) and not j.get("pool")))

    before = held(by_id.values())
    after = set(decl["owner"]) | held(by_id[j] for j in others)
    # Every stranded guest is named at once, so one dry run shows the whole gap in the declaration.
    leaving = sorted(before - after)
    stranded = [v for v in leaving if v in guests and v not in decl["not_backed_up"]]
    if stranded:
        raise Refusal(f"Guest{'s' if len(stranded) > 1 else ''} {', '.join(map(str, stranded))} would end in no "
                      "enabled backup job; declare each in a job or in not_backed_up.")
    dropped_gone = [v for v in leaving if v not in guests]
    # The node of every guest a live enabled job lists or the declaration names (None: not visible to the token),
    # so the operator can group guests by node for staggered schedules.
    placement = {str(v): guests.get(v) for v in sorted(before | set(decl["owner"]))}

    operations = [{"method": "POST", "path": "cluster/backup", "body": b} for _, b in posts]
    operations += [{"method": "PUT", "path": f"cluster/backup/{j}", "body": b} for j, b in adds + removes + disables]
    needed = []
    if operations:
        needed = [["Sys.Modify", "/"]] + [["Datastore.Allocate", f"/storage/{s}"] for s in sorted(storages)]
    needed += [["VM.Audit", f"/vms/{v}"] for v in dropped_gone]
    sha = cleanup.digest([[op["method"], op["path"], sorted(op["body"].items())] for op in operations])
    confirm = data.get("confirm_apply") or ""
    check_mode = bool(data.get("check_mode"))
    if operations and not check_mode and confirm != sha:
        raise Refusal(f"confirm_apply does not match these operations; their sha256 is {sha}. "
                      "Dry-run first and confirm that value.")
    unchanged = sorted(j for j in others if _active(by_id[j]))
    return {"operations": operations, "sha256": sha, "report": report, "nodes": nodes, "placement": placement,
            "dropped_gone": dropped_gone, "needed": needed, "previews": previews, "not_copied": not_copied,
            "unchanged": unchanged, "version": data.get("version"),
            "apply": bool(operations) and not check_mode and confirm == sha}


def authorize(data):
    privileges = cleanup.privileges_from(data["permission_reads"])
    missing = cleanup.missing_privileges(data["needed"], privileges)
    if missing:
        raise Refusal(f"The Proxmox token cannot change these backup jobs: missing {'; '.join(missing)}.")
    return {"authorized": len(data["needed"])}


def preview(data):
    reads = {}
    for read in data["prune_reads"]:
        reads[read["item"]] = read
    out = []
    for p in data["previews"]:
        read = reads.get(p["job"])
        if read is None:
            raise Refusal(f"No prune preview was read for backup job {p['job']}.")
        rows = survey._ok(read, "prune preview", p["storage"], "Datastore.Allocate")
        mine = [r for r in rows if survey._is_vmid(r.get("vmid", "")) and int(r["vmid"]) in set(p["vmids"])]
        remove = sum(1 for r in mine if r.get("mark") == "remove")
        out.append({"job": p["job"], "keep_last": p["keep_last"], "remove": remove, "keep": len(mine) - remove})
    return {"previews": out}


def verify(data):
    decl = _declaration(data["declaration"])
    by_id = _jobs(data["jobs"])
    every = set()
    for job in by_id.values():
        every |= survey._vmids(job.get("vmid"))
    for entry in decl["jobs"]:
        job_id = entry["id"]
        job = by_id.get(job_id)
        if job is None or not _vzdump(job) or not _explicit(job):
            raise Refusal(f"Declared backup job {job_id} is not a vzdump job of an explicit vmid list.")
        wrong = ["node" if k == "delete" else k for k in _changes(decl, entry, job)]
        if wrong:
            raise Refusal(f"Declared backup job {job_id} does not hold its declared {', '.join(wrong)}.")
        for vmid in entry["vmids"]:
            holders = _holders(by_id, vmid, every | {vmid}, set(by_id))
            if holders != [job_id]:
                raise Refusal(f"Guest {vmid} is backed up by enabled jobs {', '.join(holders) or 'none'}, "
                              f"not by job {job_id} alone.")
    for job_id in decl["disable"]:
        job = by_id.get(job_id)
        if job is None or survey._enabled(job):
            raise Refusal(f"Backup job {job_id} to disable does not exist or is still enabled.")
    # No not_backed_up guest is in a declared job: _declaration refuses that declaration above.
    return {"verified": {"jobs": len(decl["jobs"]), "disabled": len(decl["disable"])}}


def main(argv=None, stdin=sys.stdin, stdout=sys.stdout):
    argv = sys.argv[1:] if argv is None else argv
    modes = {"plan": plan, "authorize": authorize, "preview": preview, "verify": verify}
    try:
        mode = argv[0] if argv else ""
        if mode not in modes:
            raise Refusal("usage: backup_retention.py plan|authorize|preview|verify < input.json")
        result = modes[mode](json.load(stdin))
    except Refusal as exc:
        json.dump({"refusal": str(exc)}, stdout)
        return 1
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        json.dump({"refusal": "Proxmox returned data this retention plan does not recognise."}, stdout)
        return 1
    json.dump(result, stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
