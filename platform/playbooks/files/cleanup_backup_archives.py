#!/usr/bin/env python3
"""Decide, authorize and verify the Proxmox backup-archive cleanup.

Three modes, JSON on stdin, JSON on stdout:

  list       {nodes, vms, jobs, storage_config, plan, content_reads, pairs, exclusive_storages, kept_off,
              confirm_delete, check_mode}
             -> the archives the cleanup deletes, their sha256, what it keeps, and `delete`.
             Refused whole while a node is not online unless `kept_off` (inventory proxmox_nodes_kept_off,
             site-config) names it. While any node is not online, kept off or not, the guest listing may
             miss that node's guests, so `gone` is off: each archive it would list is counted
             (gone_while_node_off) and only `declared` archives are listed. Two sources, backup volumes only:
               gone      an archive whose vmid is not a guest of this cluster, on a storage named in
                         `exclusive_storages` (site-config): the operator's statement that no other
                         cluster writes to it. On any other storage it is counted (gone_not_exclusive)
                         and kept unless declared as a pair;
               declared  an archive matching a declared (vmid, storage) pair, refused when an enabled
                         vzdump job on that storage still backs up that guest. While a node is not online,
                         a pair whose guest the listing does not show is also refused when an enabled pool
                         or `all` job covers its storage and is not pinned to an online node. A pair with
                         `keep_last: N` keeps that guest's N newest unprotected archives on the storage
                         (counted, kept_last) and lists only the older ones. It is refused when one of
                         them has no creation time, or when they are read through several nodes.
             A listed archive read through a node that is not online is refused.
             A protected archive, an archive with no vmid, and every other archive are never listed,
             only counted. Refused when the backup jobs could not be read (403: needs Sys.Audit on /).
             `pools` names each enabled pool job's pool that could cover a listed declared archive.
             `delete` is true only for a real run (not check mode) whose list is non-empty and whose
             confirm_delete equals the list's sha256; a real run with any other confirm_delete is refused.
  authorize  {volumes, pools, permission_reads} -> refused unless the token holds Datastore.AllocateSpace
             on /storage/<storage> and VM.Backup on /vms/<vmid> for every listed archive (the
             privileges Proxmox checks to delete a backup volume that has an owner vmid), and VM.Audit
             on /vms/<vmid> (without it the guest listing hides a live guest, so it would look gone and
             no enabled job would be seen backing it up), and Pool.Audit on /pool/<pool> for each of
             `pools` (without it the guest listing drops a guest's pool, so a pool job's guests look empty).
  verify     {volumes, before, after} -> refused if a listed archive is still present, or an archive
             not listed disappeared between the two content reads. Archives are matched by node and
             volid: each storage read goes through the same node before and after the deletes, and a
             node-local storage holds a separate volid space on each node.

The sha256 covers each archive's volid, size and ctime, and the node that holds it unless Proxmox reports
its storage as shared and its type is one Proxmox shares by itself (SHARED_TYPES), since on a node-local
storage the same volid can name a different archive on another node. A shared storage's node is left out,
so the same storage read via another node on the next run gives the same value. A storage reported shared
whose type Proxmox does not share by itself (a `dir` one) keeps its node: its `shared` flag is only the
operator's word in storage.cfg.
`storage_sha256` covers each listed storage's plan reads (storage, node, type, shared) and its storage.cfg
entry without `digest`; the playbook compares it between the confirmed list and the one rebuilt before
deleting. The report task does not print it. It guards the seconds between the two reads of one run: the
operator's confirm_delete binds the archives (volid, size, ctime, node), not the storage configuration.
A refusal exits 1 with {"refusal": "..."} so the play can print why without the input.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import types
from pathlib import Path

# Load the survey helper from its file (`python3 -I` does not put this directory on sys.path), compiled from
# its source bytes: an import would run a cached `__pycache__` file whose recorded mtime and size match, and
# the reviewed-checkout gate verifies the tracked source, not an ignored cache.
_survey_path = Path(__file__).with_name("survey_backup_storage.py")
survey = types.ModuleType("survey_backup_storage")
survey.__file__ = str(_survey_path)
exec(compile(_survey_path.read_bytes(), str(_survey_path), "exec"), survey.__dict__)

Refusal = survey.Refusal

# The storage types Proxmox marks shared by itself (pve-storage src/PVE/Storage/Plugin.pm @SHARED_STORAGE;
# parse_config sets `shared` for these). For any other type `shared` is only what storage.cfg says.
SHARED_TYPES = frozenset({"iscsi", "nfs", "cifs", "rbd", "cephfs", "iscsidirect", "zfs", "drbd", "pbs", "nvmeof"})

# GET /storage joins these from unsorted hash keys (pve-storage src/PVE/Storage/Plugin.pm encode_value:
# `nodes` is join(',', keys(%$value)), `content` comes from content_hash_to_string over keys %$hash), so two
# reads of one configuration can list them in another order.
SET_VALUED = frozenset({"content", "nodes"})

# A Proxmox node name as reboot-proxmox-node.yml's _node_name_pattern checks proxmox_nodes_kept_off.
NODE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


def _config_rows(entry):
    """A storage.cfg entry as sorted [key, value] rows without `digest`, its set-valued lists sorted."""
    return sorted([k, ",".join(sorted(v.split(","))) if k in SET_VALUED and isinstance(v, str) else v]
                  for k, v in entry.items() if k != "digest")


def _is_backup(volume):
    return volume.get("content") == "backup" or ":backup/" in str(volume.get("volid"))


def _backups(content_reads):
    """(node, storage, volume) for every backup volume in raw content reads."""
    out = []
    for read in content_reads:
        node, storage = read["item"]["node"], read["item"]["storage"]
        out.extend((node, storage, v) for v in survey._ok(read, "content", storage, "Datastore.Audit") if _is_backup(v))
    return out


def _pairs(raw, storages):
    """The declared (vmid, storage) pairs, validated: {(int, str): how many of the newest archives to keep, or 0}."""
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise Refusal("proxmox_backup_cleanup_pairs must be a list of {vmid, storage}.")
    pairs = {}
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) - {"keep_last"} != {"vmid", "storage"}:
            raise Refusal("Each proxmox_backup_cleanup_pairs entry must have exactly the keys vmid and storage, "
                          "and optionally keep_last.")
        vmid = entry["vmid"]
        if isinstance(vmid, str) and survey._is_vmid(vmid):
            vmid = int(vmid)
        if isinstance(vmid, bool) or not isinstance(vmid, int) or vmid <= 0:
            raise Refusal(f"proxmox_backup_cleanup_pairs has a vmid that is not a positive integer: {vmid!r}.")
        keep = entry.get("keep_last", 0)
        if "keep_last" in entry and (isinstance(keep, bool) or not isinstance(keep, int) or keep <= 0):
            raise Refusal(f"proxmox_backup_cleanup_pairs has a keep_last that is not a positive integer: {keep!r}.")
        pair = (vmid, _storage_id(entry["storage"], storages, "proxmox_backup_cleanup_pairs", "storage"))
        if pairs.setdefault(pair, keep) != keep:
            raise Refusal(f"proxmox_backup_cleanup_pairs declares guest {vmid} on {pair[1]} twice "
                          "with a different keep_last.")
    return pairs


def _kept_last(pairs, backups):
    """The volids of each keep_last pair's newest unprotected archives, which are never listed."""
    dated = {}
    for node, storage, v in backups:
        pair = (_vmid(v), storage)
        # A pair without keep_last (0) is left out here: [-0:] below would keep everything.
        if pairs.get(pair) and not survey._flag(v.get("protected")):
            ctime = int(v.get("ctime") or 0)
            if ctime <= 0:
                raise Refusal(f"An archive of guest {pair[0]} on {storage} has no creation time, so keep_last "
                              "cannot tell which are the newest.")
            dated.setdefault(pair, set()).add((ctime, v["volid"], node))
    for (vmid, storage), rows in dated.items():
        # The same name on two nodes is one file on a common mount, or two files: the count needs to know which.
        if len({node for _, _, node in rows}) > 1:
            raise Refusal(f"The archives of guest {vmid} on {storage} are read through several nodes, so keep_last "
                          "cannot count them.")
    return {volid for pair, rows in dated.items() for _, volid, _ in sorted(rows)[-pairs[pair]:]}


def _storage_id(storage, storages, variable, kind):
    """One declared storage ID, refused when malformed or not among the backup storages this run read."""
    if not isinstance(storage, str) or not survey.NAME.match(storage):
        raise Refusal(f"{variable} has a malformed storage ID.")
    if storage not in storages:
        raise Refusal(f"Declared {kind} {storage} is not an active backup storage this run read.")
    return storage


def _exclusive(raw, storages):
    """The declared exclusive storage IDs, validated; a set of str. A gone guest's archive is listed only on these."""
    if raw is None:
        return set()
    if not isinstance(raw, list):
        raise Refusal("proxmox_backup_exclusive_storages must be a list of storage IDs.")
    return {_storage_id(s, storages, "proxmox_backup_exclusive_storages", "exclusive storage") for s in raw}


def _kept_off(raw):
    """The nodes kept off on purpose (proxmox_nodes_kept_off), validated; a set of str."""
    if raw is None:
        return set()
    if not isinstance(raw, list):
        raise Refusal("proxmox_nodes_kept_off must be a list of node names.")
    for index, node in enumerate(raw, 1):
        if not isinstance(node, str) or not NODE_NAME.fullmatch(node):
            raise Refusal(f"proxmox_nodes_kept_off entry {index} must be a node name: letters, digits, '.' or '-', "
                          "starting with a letter or digit.")
    return set(raw)


def _sha(volumes, shared):
    # `shared`: the storage IDs Proxmox reports as shared; any other storage's archives carry their node.
    rows = sorted([v["volid"], "" if v["storage"] in shared else v["node"], int(v["size"]), int(v["ctime"])]
                  for v in volumes)
    return digest(rows)


def digest(rows):
    """The sha256 of rows as compact JSON: the value a confirm gate binds to. Shared with backup_retention.py."""
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def _covers(job, storage):
    # A job with no storage writes to vzdump's default (pve-manager VZDump.pm get_storage_param:
    # `storage || 'local'`, or vzdump.conf's), so it counts as covering every storage.
    return job.get("storage") in (None, "", storage)


def _vmid(volume):
    value = volume.get("vmid")
    if isinstance(value, bool):
        return None
    if isinstance(value, int) or (isinstance(value, str) and survey._is_vmid(value)):
        return int(value)
    return None


def list_archives(data):
    if not isinstance(data.get("jobs"), list):
        raise Refusal("The Proxmox token may not list the backup jobs (needs Sys.Audit on /), so a declared "
                      "pair cannot be checked against them.")
    existing = {int(v["vmid"]): v for v in data["vms"] if survey._is_vmid(v.get("vmid", ""))}
    storages = {r["storage"] for r in data["plan"]["reads"]}
    pairs = _pairs(data.get("pairs"), storages)
    exclusive = _exclusive(data.get("exclusive_storages"), storages)
    kept_off = _kept_off(data.get("kept_off"))
    node_status = {n.get("node"): n.get("status") for n in data["nodes"]}
    not_online = [n for n in data["nodes"] if n.get("status") != "online"]
    # While a node is not online the guest listing may miss its guests, so a guest it does not show may live.
    node_off = bool(not_online)
    offline = [f"{n.get('node')} is {n.get('status')}" for n in not_online if n.get("node") not in kept_off]
    if offline:
        raise Refusal(f"Node {', '.join(offline)}: not listed in proxmox_nodes_kept_off, so no archive is listed "
                      "(guest existence is not trusted and its local storages are not read).")
    for job in data["jobs"]:
        if job.get("type", "vzdump") != "vzdump" or not survey._enabled(job):
            continue
        selects, guests = survey._job_guests(job, existing)
        # A pool or `all` job takes its guests from the listing; pinned to an online node it backs up only
        # guests the listing shows on that node, otherwise it may back up a guest the listing does not show.
        unseen = node_off and selects in ("pool", "all") and node_status.get(job.get("node") or None) != "online"
        for vmid, storage in sorted(pairs):
            if not _covers(job, storage):
                continue
            if vmid in guests:
                raise Refusal(f"Enabled backup job {job.get('id')} still backs up guest {vmid} "
                              f"to storage {storage}; disable it or drop the declared pair.")
            if unseen and vmid not in existing:
                raise Refusal(f"Enabled backup job {job.get('id')} may still back up guest {vmid} to storage "
                              f"{storage}: a node is not online, so the guest listing does not show every guest, "
                              "and the job takes its guests from that listing without being pinned to an online "
                              "node; disable it or drop the declared pair.")

    config = {c.get("storage"): c for c in data.get("storage_config") or []}
    listed, kept = [], {}
    bucket_names = ["protected", "no_vmid", "gone_not_exclusive", "kept"]
    if node_off:
        bucket_names.append("gone_while_node_off")
    if any(pairs.values()):
        bucket_names.append("kept_last")
    backups = _backups(data["content_reads"])
    kept_last = _kept_last(pairs, backups)
    for node, storage, v in backups:
        tally = kept.setdefault(storage, {b: [0, 0] for b in bucket_names})
        vmid = _vmid(v)
        size = int(v.get("size") or 0)
        source = None
        if vmid is not None:
            if (vmid, storage) in pairs:
                source = "declared"
            # A gone guest's archive only on a declared exclusive storage (the operator's word that no
            # other cluster writes there); on any other the vmid may be another cluster's guest.
            elif vmid not in existing and storage in exclusive:
                source = "gone"
        if vmid is None:
            bucket = "no_vmid"
        elif source and survey._flag(v.get("protected")):
            bucket = "protected"
        elif v["volid"] in kept_last:
            bucket = "kept_last"
        # While a node is not online the guest may live there unseen, so the archive is counted, never listed.
        elif source == "gone" and node_off:
            bucket = "gone_while_node_off"
        elif source:
            listed.append({"volid": v["volid"], "storage": storage, "node": node, "vmid": vmid,
                           "guest": existing.get(vmid, {}).get("name"), "source": source,
                           "size_gib": survey._gib(size), "date": survey._day(v.get("ctime")),
                           "size": size, "ctime": int(v.get("ctime") or 0)})
            continue
        elif vmid not in existing:
            bucket = "gone_not_exclusive"
        else:
            bucket = "kept"
        tally[bucket][0] += 1
        tally[bucket][1] += size
    listed.sort(key=lambda e: (e["storage"], e["vmid"], e["ctime"], e["volid"]))
    # The play reads storages through online nodes only; a listed archive read through any other is refused.
    off_reads = sorted({f"{e['volid']} on {e['node']}" for e in listed if node_status.get(e["node"]) != "online"})
    if off_reads:
        raise Refusal(f"Archives read through a node that is not online: {', '.join(off_reads)}; "
                      "no archive is listed from a node that is not online.")
    # Only a storage Proxmox reports as shared and whose type Proxmox shares by itself leaves its node out of
    # the sha. One whose sharing is unknown keeps it, the stricter binding, and so does one reported shared
    # whose type is not in SHARED_TYPES (a `dir` one): its `shared` flag is only the operator's word.
    shared = {r["storage"] for r in data["plan"]["reads"]
              if survey._flag((r.get("status") or {}).get("shared"))
              and (r.get("status") or {}).get("type") in SHARED_TYPES}
    sha = _sha(listed, shared)
    listed_storages = {e["storage"] for e in listed}
    storage_rows = []
    for read in data["plan"]["reads"]:
        if read["storage"] not in listed_storages:
            continue
        status = read.get("status") or {}
        storage_rows.append([read["storage"], read["node"], status.get("type"), survey._flag(status.get("shared")),
                             _config_rows(config.get(read["storage"], {}))])
    storage_sha = digest(sorted(storage_rows))
    confirm = data.get("confirm_delete") or ""
    check_mode = bool(data.get("check_mode"))
    if listed and not check_mode and confirm != sha:
        raise Refusal(f"confirm_delete does not match this list; its sha256 is {sha}. "
                      "Dry-run first and confirm that value.")
    volumes = [{k: e[k] for k in ("volid", "storage", "node", "vmid", "guest", "source", "size_gib", "date")}
               for e in listed]
    # A pool job's guests are the listed guests whose `pool` field names the pool, and Proxmox drops that
    # field from a guest when the token lacks Pool.Audit on the pool (pve-manager PVE/API2/Cluster.pm
    # resources). Each enabled pool job that could write a listed declared archive's storage is named here,
    # so authorize can require Pool.Audit on it.
    declared = {e["storage"] for e in listed if e["source"] == "declared"}
    pools = sorted({job["pool"] for job in data["jobs"]
                    if job.get("type", "vzdump") == "vzdump" and survey._enabled(job) and job.get("pool")
                    and any(_covers(job, s) for s in declared)})
    acl_paths = sorted({f"/storage/{e['storage']}" for e in listed} | {f"/vms/{e['vmid']}" for e in listed}
                       | {f"/pool/{p}" for p in pools})
    return {"pools": pools, "volumes": volumes, "count": len(volumes),
            "total_gib": survey._gib(sum(e["size"] for e in listed)), "sha256": sha,
            "storage_sha256": storage_sha,
            "not_listed": {s: {k: {"count": c, "gib": survey._gib(b)} for k, (c, b) in t.items()}
                           for s, t in sorted(kept.items())},
            "acl_paths": acl_paths,
            "delete": bool(listed) and not check_mode and confirm == sha}


def privileges_from(permission_reads):
    """Each read path's privileges from raw `access/permissions` reads; refused unless every read answered 200."""
    privileges = {}
    for read in permission_reads:
        path = read.get("item")
        if read.get("status") != 200:
            raise Refusal(f"Proxmox answered {read.get('status')} reading the token's permissions on {path}.")
        privileges[path] = ((read.get("json") or {}).get("data") or {}).get(path) or {}
    return privileges


def missing_privileges(needed, privileges):
    """The "<priv> on <path>" texts of `needed` (priv, path) pairs the token does not hold, in order, once each."""
    missing = []
    for priv, path in needed:
        if path not in privileges:
            raise Refusal(f"The token's permissions on {path} were not read.")
        # A privilege is held when its key is present: the value is only its propagate flag
        # (pve-access-control RPCEnvironment.pm `check`: `defined($perm->{$priv})`).
        if privileges[path].get(priv) is None:
            text = f"{priv} on {path}"
            if text not in missing:
                missing.append(text)
    return missing


def authorize(data):
    privileges = privileges_from(data["permission_reads"])
    needed = [("Pool.Audit", f"/pool/{pool}") for pool in data.get("pools") or []]
    for v in data["volumes"]:
        # cluster/resources leaves out every guest the token lacks VM.Audit on (pve-manager
        # PVE/API2/Cluster.pm resources). Both sources trust that listing: a gone guest is one it did not
        # list, and an all or pool job's guests are taken from it for the enabled-job refusal of a
        # declared pair. Without VM.Audit, either may be a live guest the token cannot see.
        needed += [("Datastore.AllocateSpace", f"/storage/{v['storage']}"), ("VM.Backup", f"/vms/{v['vmid']}"),
                   ("VM.Audit", f"/vms/{v['vmid']}")]
    missing = missing_privileges(needed, privileges)
    if missing:
        raise Refusal(f"The Proxmox token cannot delete these archives: missing {'; '.join(missing)}.")
    return {"authorized": len(data["volumes"])}


def verify(data):
    listed = {(v["node"], v["volid"]) for v in data["volumes"]}
    before = {(node, v["volid"]) for node, _, v in _backups(data["before"])}
    after = {(node, v["volid"]) for node, _, v in _backups(data["after"])}
    present = sorted(listed & after)
    if present:
        raise Refusal(f"Listed archives are still present: {', '.join(f'{v} on {n}' for n, v in present)}.")
    vanished = sorted((before - listed) - after)
    if vanished:
        raise Refusal(f"Archives that were not listed disappeared: {', '.join(f'{v} on {n}' for n, v in vanished)}.")
    return {"deleted": len(listed), "new_archives": len(after - before)}


def main(argv=None, stdin=sys.stdin, stdout=sys.stdout):
    argv = sys.argv[1:] if argv is None else argv
    modes = {"list": list_archives, "authorize": authorize, "verify": verify}
    try:
        mode = argv[0] if argv else ""
        if mode not in modes:
            raise Refusal("usage: cleanup_backup_archives.py list|authorize|verify < input.json")
        result = modes[mode](json.load(stdin))
    except Refusal as exc:
        json.dump({"refusal": str(exc)}, stdout)
        return 1
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        json.dump({"refusal": "Proxmox returned data this cleanup does not recognise."}, stdout)
        return 1
    json.dump(result, stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
