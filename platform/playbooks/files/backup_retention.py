#!/usr/bin/env python3
"""Plan, authorize, preview and verify the Proxmox backup-job retention convergence.

Four modes, JSON on stdin, JSON on stdout. Nothing here reads or writes Proxmox: the playbook makes
every request and passes the raw results in.

The declaration (an inventory var, passed through):
  {"default_keep_last": N, "jobs": [job id, ...],
   "own_jobs": [{"id": job id, "vmid": guest, "keep_last": N, "from": job id}, ...]}
Each declared job keeps exactly `keep-last=<default_keep_last>`. Each own job is one guest split out of
the job named by `from` into a job of its own, keeping `keep-last=<keep_last>`. Every other job is left
alone and listed in `unchanged`.

  plan       {declaration, jobs, guests, version, confirm_apply, check_mode}
             -> `operations` (every POST cluster/backup first, then the PUT cluster/backup/<id>s, one PUT per
             job carrying only the keys that change; form values all strings), their `sha256`, a `report`
             per touched job (keep and vmids before and after), `needed` privileges, `previews` for the
             prune dry-runs, `not_copied` (from-job keys an own job does not inherit), `unchanged`, the
             `version` echoed, and `apply`: true only for a real run (not check mode) whose operations are
             non-empty and whose confirm_apply equals their sha256; a real run with any other
             confirm_apply is refused. No operations means converged: `apply` is false.
             An own job that already exists, while its guest is still in the from-job's list, plans only
             the removal: a run interrupted between the POST and the PUT converges on the next run.
  authorize  {needed, permission_reads} -> refused unless the token holds every needed privilege
             (Sys.Modify on / for any backup-job write; Datastore.Allocate on /storage/<storage> for each
             storage of a job created or updated).
  preview    {previews, prune_reads} -> per preview, how many archives of the job's guests Proxmox's prune
             dry-run would remove and keep at the job's new keep-last.
  verify     {declaration, jobs} -> refused unless the re-read jobs match the declaration: every declared
             job keeps exactly keep-last=N, every own job exists as a vzdump job of only its guest keeping
             its keep-last, that guest is in no other enabled vzdump job, and its from-job no longer lists it.

Proxmox behaviour relied on (pve-manager master 60a22e26, PVE/API2/Backup.pm, read 2026-11-18): a POST
without `id` gets a random UUID, so the id is always sent; a PUT `vmid` replaces the whole list and deletes
`all`, `exclude` and `pool`, so a from-job must hold an explicit vmid list; both need Sys.Modify on /, and
naming a storage needs Datastore.Allocate on /storage/<storage>; `tmpdir`, `dumpdir` and `script` are
root-only, so a from-job carrying one is refused rather than half-copied.
A refusal exits 1 with {"refusal": "..."}; refusals name job ids, guests and fields, never a value read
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
# From-job keys an own job inherits; the rest are named in `not_copied`.
COPIED = ("schedule", "storage", "mode", "node", "compress", "enabled", "notes-template", "mailnotification",
          "mailto", "notification-mode", "repeat-missed")
NEVER_COPIED = {"id", "type", "vmid", "prune-backups", "comment", "next-run"}
ROOT_ONLY = ("tmpdir", "dumpdir", "script")


def _count(value, field, minimum):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise Refusal(f"The retention declaration's {field} must be an integer of at least {minimum}.")
    return value


def _job_id(value, field):
    if not isinstance(value, str) or not JOB_ID.match(value):
        raise Refusal(f"The retention declaration's {field} is not a backup job id.")
    return value


def _declaration(raw):
    if not isinstance(raw, dict) or set(raw) != {"default_keep_last", "jobs", "own_jobs"}:
        raise Refusal("The retention declaration must have exactly the keys default_keep_last, jobs and own_jobs.")
    keep = _count(raw["default_keep_last"], "default_keep_last", 1)
    if not isinstance(raw["jobs"], list):
        raise Refusal("The retention declaration's jobs must be a list of job ids.")
    jobs = [_job_id(j, "jobs entry") for j in raw["jobs"]]
    if len(set(jobs)) != len(jobs):
        raise Refusal("The retention declaration's jobs lists a job id twice.")
    if not isinstance(raw["own_jobs"], list):
        raise Refusal("The retention declaration's own_jobs must be a list.")
    own = []
    for entry in raw["own_jobs"]:
        if not isinstance(entry, dict) or set(entry) != {"id", "vmid", "keep_last", "from"}:
            raise Refusal("Each own_jobs entry must have exactly the keys id, vmid, keep_last and from.")
        own.append({"id": _job_id(entry["id"], "own_jobs id"), "vmid": _count(entry["vmid"], "own_jobs vmid", 100),
                    "keep_last": _count(entry["keep_last"], "own_jobs keep_last", 1),
                    "from": _job_id(entry["from"], "own_jobs from")})
    ids = [o["id"] for o in own]
    if len(set(ids)) != len(ids):
        raise Refusal("The retention declaration's own_jobs lists a job id twice.")
    both = sorted(set(ids) & set(jobs))
    if both:
        raise Refusal(f"Job {', '.join(both)} is declared both in jobs and in own_jobs.")
    vmids = [o["vmid"] for o in own]
    if len(set(vmids)) != len(vmids):
        raise Refusal("The retention declaration's own_jobs gives a guest two own jobs.")
    return keep, jobs, own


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
    value = job.get("prune-backups")
    if value in (None, "", {}):
        return None
    return survey._canonical(value, f"Backup job {job['id']}")


def _vzdump(job):
    return job.get("type", "vzdump") == "vzdump"


def _explicit(job):
    """Whether a job selects its guests by an explicit vmid list only."""
    return not job.get("pool") and not survey._flag(job.get("all")) and not job.get("exclude")


def _holders(by_id, vmid, guests):
    """The enabled vzdump jobs that back up `vmid`. A pool job's members are not read here, so one is refused:
    unknown membership is never taken as not a member."""
    existing = {g: {} for g in guests}
    out = []
    for job_id, job in sorted(by_id.items()):
        if not _vzdump(job) or not survey._enabled(job):
            continue
        if job.get("pool"):
            raise Refusal(f"Enabled pool job {job_id} may back up guest {vmid}; its members are not read here.")
        # Guest nodes are not read here, so a node-bound all job counts every guest (never fewer).
        _, held = survey._job_guests({k: v for k, v in job.items() if k != "node"}, existing)
        if vmid in held:
            out.append(job_id)
    return out


def _form(value, key):
    if key == "enabled":
        return "1" if survey._enabled({"enabled": value}) else "0"
    return str(value)


def plan(data):
    keep, declared, own = _declaration(data["declaration"])
    by_id = _jobs(data["jobs"])
    guests = {int(g) for g in data["guests"] if survey._is_vmid(g)}
    desired = f"keep-last={keep}"
    state = {}  # job id -> {"keep", "vmids"} as the operations leave it
    posts, puts, previews = [], {}, []
    not_copied = {}

    def now(job_id):
        if job_id not in state:
            job = by_id[job_id]
            state[job_id] = {"keep": _keep(job), "vmids": sorted(survey._vmids(job.get("vmid")))}
        return state[job_id]

    def put(job_id, key, value):
        puts.setdefault(job_id, {})[key] = value

    for job_id in declared:
        job = by_id.get(job_id)
        if job is None:
            raise Refusal(f"Declared backup job {job_id} does not exist.")
        if not _vzdump(job):
            raise Refusal(f"Declared backup job {job_id} is not a vzdump job.")
        if now(job_id)["keep"] != desired:
            put(job_id, "prune-backups", desired)
            state[job_id]["keep"] = desired

    for entry in own:
        job_id, vmid, source = entry["id"], entry["vmid"], entry["from"]
        own_keep = f"keep-last={entry['keep_last']}"
        job = by_id.get(job_id)
        if job is None:
            src = by_id.get(source)
            if src is None:
                raise Refusal(f"Own job {job_id} splits from backup job {source}, which does not exist.")
            if not _vzdump(src):
                raise Refusal(f"Own job {job_id} splits from {source}, which is not a vzdump job.")
            if not _explicit(src):
                raise Refusal(f"Own job {job_id} splits from {source}, which selects guests by all, pool or "
                              "exclude, not an explicit vmid list.")
            root = [k for k in ROOT_ONLY if src.get(k) not in (None, "")]
            if root:
                raise Refusal(f"Backup job {source} sets {', '.join(root)}, which only root may set; "
                              f"own job {job_id} cannot copy it.")
            if vmid not in guests:
                raise Refusal(f"Own job {job_id} names guest {vmid}, which is not a guest of this cluster.")
            if vmid not in now(source)["vmids"]:
                raise Refusal(f"Own job {job_id} splits guest {vmid} from {source}, which does not list it.")
            others = [h for h in _holders(by_id, vmid, guests) if h != source]
            if others:
                raise Refusal(f"Guest {vmid} is also backed up by enabled job {', '.join(others)}; "
                              f"own job {job_id} would back it up twice.")
            body = {"id": job_id, "vmid": str(vmid), "prune-backups": own_keep,
                    "comment": f"Own job for guest {vmid}, keep-last {entry['keep_last']}, split from {source}"}
            body.update({k: _form(src[k], k) for k in COPIED if k in src})
            skipped = sorted(k for k in src if k not in COPIED and k not in NEVER_COPIED)
            if skipped:
                not_copied[job_id] = skipped
            posts.append(body)
            state[job_id] = {"keep": own_keep, "vmids": [vmid], "before": None, "storage": src.get("storage")}
            previews.append({"job": job_id, "storage": src.get("storage"), "keep_last": entry["keep_last"],
                             "vmids": [vmid]})
        else:
            if not _vzdump(job) or not _explicit(job) or sorted(survey._vmids(job.get("vmid"))) != [vmid]:
                raise Refusal(f"Own job {job_id} exists but is not a vzdump job of guest {vmid} alone.")
            if now(job_id)["keep"] != own_keep:
                put(job_id, "prune-backups", own_keep)
                state[job_id]["keep"] = own_keep
        if source in by_id and vmid in now(source)["vmids"]:
            if not _explicit(by_id[source]):
                raise Refusal(f"Backup job {source} selects guests by all, pool or exclude; guest {vmid} "
                              "cannot be removed from it.")
            remaining = [v for v in state[source]["vmids"] if v != vmid]
            if not remaining:
                raise Refusal(f"Removing guest {vmid} would leave backup job {source} with no guest.")
            state[source]["vmids"] = remaining
            put(source, "vmid", ",".join(str(v) for v in remaining))

    operations = [{"method": "POST", "path": "cluster/backup", "body": b} for b in posts]
    operations += [{"method": "PUT", "path": f"cluster/backup/{j}", "body": b} for j, b in puts.items()]
    for job_id in puts:
        job = by_id[job_id]
        if "prune-backups" in puts[job_id]:
            previews.append({"job": job_id, "storage": job.get("storage"),
                             "keep_last": int(state[job_id]["keep"].split("=")[1]), "vmids": state[job_id]["vmids"]})
    report = []
    for body in posts:
        s = state[body["id"]]
        report.append({"id": body["id"], "before_keep": None, "after_keep": s["keep"], "before_vmids": [],
                       "after_vmids": s["vmids"]})
    for job_id in puts:
        job = by_id[job_id]
        report.append({"id": job_id, "before_keep": _keep(job),
                       "after_keep": state[job_id]["keep"],
                       "before_vmids": sorted(survey._vmids(job.get("vmid"))), "after_vmids": state[job_id]["vmids"]})
    storages = {b["storage"] for b in posts if b.get("storage")}
    storages |= {by_id[j]["storage"] for j in puts if by_id[j].get("storage")}
    needed = []
    if operations:
        needed = [["Sys.Modify", "/"]] + [["Datastore.Allocate", f"/storage/{s}"] for s in sorted(storages)]
    sha = cleanup.digest([[op["method"], op["path"], sorted(op["body"].items())] for op in operations])
    confirm = data.get("confirm_apply") or ""
    check_mode = bool(data.get("check_mode"))
    if operations and not check_mode and confirm != sha:
        raise Refusal(f"confirm_apply does not match these operations; their sha256 is {sha}. "
                      "Dry-run first and confirm that value.")
    touched = {b["id"] for b in posts} | set(puts)
    unchanged = sorted(j for j, job in by_id.items()
                       if _vzdump(job) and survey._enabled(job) and j not in touched and j not in declared
                       and j not in {o["id"] for o in own})
    return {"operations": operations, "sha256": sha, "report": report, "needed": needed, "previews": previews,
            "not_copied": not_copied, "unchanged": unchanged, "version": data.get("version"),
            "apply": bool(operations) and not check_mode and confirm == sha}


def authorize(data):
    privileges = cleanup.privileges_from(data["permission_reads"])
    missing = cleanup.missing_privileges([(priv, path) for priv, path in data["needed"]], privileges)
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
    keep, declared, own = _declaration(data["declaration"])
    by_id = _jobs(data["jobs"])
    for job_id in declared:
        job = by_id.get(job_id)
        if job is None or _keep(job) != f"keep-last={keep}":
            raise Refusal(f"Declared backup job {job_id} does not keep exactly keep-last={keep}.")
    every = set()
    for job in by_id.values():
        every |= survey._vmids(job.get("vmid"))
    for entry in own:
        job_id, vmid = entry["id"], entry["vmid"]
        job = by_id.get(job_id)
        if job is None or not _vzdump(job) or not _explicit(job) or sorted(survey._vmids(job.get("vmid"))) != [vmid]:
            raise Refusal(f"Own job {job_id} is not a vzdump job of guest {vmid} alone.")
        if _keep(job) != f"keep-last={entry['keep_last']}":
            raise Refusal(f"Own job {job_id} does not keep exactly keep-last={entry['keep_last']}.")
        source = by_id.get(entry["from"])
        if source is not None and vmid in survey._vmids(source.get("vmid")):
            raise Refusal(f"Backup job {entry['from']} still lists guest {vmid}.")
        holders = _holders(by_id, vmid, every | {vmid})
        if holders != [job_id]:
            raise Refusal(f"Guest {vmid} is backed up by enabled jobs {', '.join(holders) or 'none'}, "
                          f"not by own job {job_id} alone.")
    return {"verified": {"jobs": len(declared), "own_jobs": len(own)}}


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
