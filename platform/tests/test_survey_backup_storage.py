"""The backup-storage survey plans its reads and summarizes them without leaking backend details."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "platform/playbooks/files"))

import survey_backup_storage as survey  # noqa: E402

GIB = 1024 ** 3
DAY = 86400
T0 = 1_790_000_000


def _status(total, used, shared=1):
    return {"type": "nfs", "shared": shared, "total": total, "used": used, "avail": total - used}


def _listing(node):
    return {"item": node, "status": 200, "json": {"data": [
        {"storage": "backups", "content": "backup", "active": 1, **_status(100 * GIB, 100 * GIB)},
        {"storage": "isos", "content": "iso,backup", "active": 1, **_status(100 * GIB, 100 * GIB)},
        {"storage": "local-lvm", "content": "images", "active": 1, **_status(50 * GIB, 1 * GIB, 0)},
    ]}}


NODES = [{"node": "n1", "status": "online"}, {"node": "n2", "status": "online"},
         {"node": "n3", "status": "offline"}]
JOBS = [
    {"id": "main", "type": "vzdump", "storage": "backups", "prune-backups": "keep-last=8",
     "vmid": "200,201,205", "schedule": "03:00", "enabled": 1},
    {"id": "game", "type": "vzdump", "storage": "backups", "prune-backups": {"keep-last": "10"},
     "vmid": "103", "schedule": "02:00"},
]
STORAGE_CONFIG = [
    {"storage": "backups", "type": "nfs", "server": "192.0.2.10", "export": "/tank"},
    {"storage": "isos", "type": "nfs", "server": "192.0.2.10", "export": "/tank"},
]


def _archive(store, vmid, day, size):
    return {"volid": f"{store}:backup/vzdump-qemu-{vmid}-{day}.vma.zst", "vmid": vmid,
            "size": size, "ctime": T0 + day * DAY, "format": "vma.zst", "notes": "private note"}


def _mark(archive):
    """A prune-preview row that would remove this archive."""
    return {"volid": archive["volid"], "mark": "remove", "ctime": archive["ctime"],
            "vmid": archive["vmid"], "type": "qemu"}


def _defaults(*nodes, remove=1):
    """The vzdump defaults reads of the named nodes: each answers 200 with `remove` as its default."""
    return [{"item": node, "status": 200, "json": {"data": {"remove": remove}}} for node in nodes]


def _payload():
    plan = survey.plan({"nodes": NODES, "jobs": JOBS, "storage_listings": [_listing("n1"), _listing("n2")],
                        "storage_config": STORAGE_CONFIG})
    backups = [_archive("backups", 200, d, 10 * GIB) for d in range(3)]
    backups += [_archive("backups", 205, d, 20 * GIB) for d in range(2)]  # guest 205 was destroyed
    backups.append(_archive("backups", 103, 0, 5 * GIB))
    isos = [_archive("isos", 200, d, 5 * GIB) for d in range(4)]
    isos.append({"volid": "isos:iso/ubuntu.iso", "size": 2 * GIB, "ctime": T0})
    reads = {r["storage"]: r for r in plan["reads"]}
    return {
        "plan": plan,
        "vms": [{"vmid": 200, "name": "semaphore", "node": "n1"}, {"vmid": 201, "name": "caddy", "node": "n1"},
                {"vmid": 103, "name": "game", "node": "n1"}],
        "storage_config": STORAGE_CONFIG,
        "jobs": JOBS,
        "vzdump_defaults_reads": _defaults("n1", "n2"),
        "content_reads": [
            {"item": reads["backups"], "status": 200, "json": {"data": backups}},
            {"item": reads["isos"], "status": 200, "json": {"data": isos}},
        ],
        "prune_reads": [
            # keep-last=10 belongs to job game (guest 103) only; it would remove guest 200's second archive.
            {"item": [reads["backups"], "keep-last=10"], "status": 200, "json": {"data": [_mark(backups[1])]}},
            # keep-last=8 is job main (guests 200, 201, 205) and removes guest 200's oldest archive.
            {"item": [reads["backups"], "keep-last=8"], "status": 200, "json": {"data": [_mark(backups[0])]}},
        ],
    }


def _one_store(jobs, vms, archives, storage_config=(), previews=None):
    """Plan and summarize one shared backup storage, `backups`, read through node n1."""
    listing = {"item": "n1", "status": 200, "json": {"data": [
        {"storage": "backups", "content": "backup", "active": 1, **_status(100 * GIB, 10 * GIB)}]}}
    plan = survey.plan({"nodes": NODES, "jobs": jobs, "storage_listings": [listing],
                        "storage_config": list(storage_config)})
    read = plan["reads"][0]
    summary = {"plan": plan, "vms": vms, "storage_config": list(storage_config), "jobs": jobs,
               "vzdump_defaults_reads": _defaults("n1", "n2"),
               "content_reads": [{"item": read, "status": 200, "json": {"data": archives}}],
               "prune_reads": [{"item": [read, retention], "status": 200, "json": {"data": rows}}
                               for retention, rows in (previews or {}).items()]}
    return plan, survey.summarize(summary)


def test_plan_reads_each_shared_backup_storage_once_with_each_job_retention():
    plan = survey.plan({"nodes": NODES, "jobs": JOBS, "storage_listings": [_listing("n1"), _listing("n2")],
                        "storage_config": STORAGE_CONFIG})
    assert [(r["node"], r["storage"], r["retentions"]) for r in plan["reads"]] == [
        ("n1", "backups", ["keep-last=10", "keep-last=8"]),
        ("n1", "isos", []),  # no job, and the storage sets no prune-backups: nothing to preview
    ]


def test_summary_explains_where_the_space_went():
    result = survey.summarize(_payload())
    backups = next(s for s in result["storages"] if s["storage"] == "backups")
    assert backups["used_percent"] == 100.0
    assert backups["backup_archives"] == 6 and backups["backup_gib"] == 75.0
    assert backups["orphan_guest_gib"] == 40.0  # guest 205 no longer exists
    assert backups["unaccounted_gib"] == 25.0   # 100 used - 75 listed
    # keep-last=10 would remove archive 1 of guest 200, but guest 200's job keeps it at keep-last=8
    assert backups["prunable_archives"] == 1 and backups["prunable_gib"] == 10.0
    # keep-last=8 for 200 at its newest size, keep-last=10 for 103; destroyed 205 takes no retention, so both
    # of its archives stay: 2 x 20 GiB
    assert backups["gib_needed_at_job_retention"] == 8 * 10 + 2 * 20 + 10 * 5
    guest = {g["vmid"]: g for g in backups["by_guest"]}
    assert guest[205]["guest_exists"] is False and guest[205]["name"] is None
    assert guest[205]["job_retention"] == [] and guest[205]["retained_at_job_retention"] == 2
    assert guest[205]["gib_needed_at_job_retention"] == 40.0 and guest[205]["prunable"] == 0
    assert guest[103]["retained_at_job_retention"] == 10 and guest[103]["job_retention"] == ["keep-last=10"]
    assert guest[200]["prunable"] == 1 and guest[200]["job_retention"] == ["keep-last=8"]
    assert backups["retention_need_unknown_guests"] == [201]  # job "main" backs it up; no archive to size

    assert result["shared_backends"] == [{"storages": ["backups", "isos"], "reason": "same server and export",
                                          # guest 200's days 0-2 are listed by both IDs: counted once
                                          "combined_unaccounted_gib": 100 - (75 + 5 + 2.0)}]
    jobs = {j["id"]: j for j in result["jobs"]}
    assert jobs["main"]["missing_guests"] == [205] and jobs["game"]["retention"] == "keep-last=10"
    assert jobs["main"]["selects"] == "list" and jobs["main"]["guests"] == 3


def test_summary_never_carries_backend_addresses_volume_ids_or_notes():
    text = json.dumps(survey.summarize(_payload()))
    for secretish in ("192.0.2.10", "/tank", ":backup/", "private note", "vzdump-qemu"):
        assert secretish not in text


def test_a_storage_the_token_may_not_read_is_refused_by_name():
    payload = _payload()
    payload["content_reads"][1]["status"] = 403
    out = io.StringIO()
    assert survey.main(["summarize"], stdin=io.StringIO(json.dumps(payload)), stdout=out) == 1
    assert "storage isos" in json.loads(out.getvalue())["refusal"]
    assert "Datastore.Audit" in json.loads(out.getvalue())["refusal"]


def test_a_prune_preview_the_token_may_not_read_names_the_privilege_proxmox_checks():
    payload = _payload()
    payload["prune_reads"][0]["status"] = 403
    out = io.StringIO()
    assert survey.main(["summarize"], stdin=io.StringIO(json.dumps(payload)), stdout=out) == 1
    assert "Datastore.Allocate" in json.loads(out.getvalue())["refusal"]


@pytest.mark.parametrize("nodes", [
    [{"node": "n3", "status": "offline"}],
    [{"node": "n1/../x", "status": "online"}],
])
def test_the_planner_refuses_no_online_node_or_a_malformed_online_node_name(nodes):
    out = io.StringIO()
    data = {"nodes": nodes, "jobs": JOBS, "storage_listings": [_listing("n1")]}
    assert survey.main(["plan"], stdin=io.StringIO(json.dumps(data)), stdout=out) == 1
    assert "node" in json.loads(out.getvalue())["refusal"]


def test_a_node_whose_storage_listing_is_refused_stops_the_plan():
    listing = {**_listing("n1"), "status": 403, "json": None}
    out = io.StringIO()
    data = {"nodes": NODES, "jobs": JOBS, "storage_listings": [listing, _listing("n2")]}
    assert survey.main(["plan"], stdin=io.StringIO(json.dumps(data)), stdout=out) == 1
    assert "node n1" in json.loads(out.getvalue())["refusal"]


def test_a_malformed_node_name_is_refused_before_any_url_is_built():
    listing = _listing("n1/../x")
    out = io.StringIO()
    data = {"nodes": NODES, "jobs": JOBS, "storage_listings": [listing]}
    assert survey.main(["plan"], stdin=io.StringIO(json.dumps(data)), stdout=out) == 1
    assert "node name" in json.loads(out.getvalue())["refusal"]


def test_a_pool_job_backs_up_every_guest_in_its_pool():
    vms = [{"vmid": 301, "name": "a", "node": "n1", "pool": "prod"},
           {"vmid": 302, "name": "b", "node": "n2", "pool": "prod"},
           {"vmid": 303, "name": "c", "node": "n1", "pool": "dev"}]
    jobs = [{"id": "pool", "type": "vzdump", "storage": "backups", "prune-backups": "keep-last=2",
             "pool": "prod"}]
    archives = [_archive("backups", vmid, 0, GIB) for vmid in (301, 302, 303)]
    _, result = _one_store(jobs, vms, archives)
    assert result["jobs"][0]["selects"] == "pool" and result["jobs"][0]["guests"] == 2
    assert result["jobs"][0]["missing_guests"] == []
    guest = {g["vmid"]: g for g in result["storages"][0]["by_guest"]}
    assert guest[301]["retained_at_job_retention"] == 2 and guest[302]["retained_at_job_retention"] == 2
    # guest 303 is backed up by no job, so nothing prunes it and its one archive stays
    assert guest[303]["retained_at_job_retention"] == 1 and guest[303]["job_retention"] == []


def test_an_all_job_takes_its_node_and_leaves_out_the_excluded_guests():
    vms = [{"vmid": 200, "node": "n1"}, {"vmid": 201, "node": "n1"},
           {"vmid": 202, "node": "n2"}, {"vmid": 203, "node": "n1"}]
    jobs = [{"id": "all", "type": "vzdump", "storage": "backups", "all": 1, "exclude": "201",
             "node": "n1", "prune-backups": "keep-last=3"}]
    archives = [_archive("backups", vmid, 0, GIB) for vmid in (200, 201, 202, 203)]
    _, result = _one_store(jobs, vms, archives)
    assert result["jobs"][0]["selects"] == "all" and result["jobs"][0]["guests"] == 2
    guest = {g["vmid"]: g["retained_at_job_retention"] for g in result["storages"][0]["by_guest"]}
    # 201 is excluded and 202 lives on another node: no job backs either up, so each keeps its one archive
    assert guest == {200: 3, 201: 1, 202: 1, 203: 3}


@pytest.mark.parametrize("separator", [",", ";", " "])
def test_guest_lists_split_on_every_delimiter_proxmox_accepts(separator):
    vms = [{"vmid": v, "node": "n1"} for v in (200, 201, 202)]
    jobs = [{"id": "list", "type": "vzdump", "storage": "backups", "vmid": f"200{separator}201",
             "prune-backups": "keep-last=2"},
            {"id": "all", "type": "vzdump", "storage": "other", "all": 1, "exclude": f"200{separator}201"}]
    archives = [_archive("backups", vmid, 0, GIB) for vmid in (200, 201, 202)]
    _, result = _one_store(jobs, vms, archives)
    rows = {j["id"]: j for j in result["jobs"]}
    assert rows["list"]["selects"] == "list" and rows["list"]["guests"] == 2
    assert rows["all"]["guests"] == 1  # only 202 is left once both excluded guests are read


@pytest.mark.parametrize(("value", "expected"), [
    (1, True), ("1", True), (True, True), (0, False), ("0", False), (False, False), (None, False), ("", False),
])
def test_a_proxmox_flag_reads_as_set_however_the_api_spells_it(value, expected):
    assert survey._flag(value) is expected


def test_flags_spelled_as_strings_or_booleans_are_read_everywhere():
    vms = [{"vmid": 801, "node": "n1"}]
    jobs = [{"id": "off", "type": "vzdump", "storage": "backups", "vmid": "801", "prune-backups": "keep-last=1",
             "enabled": False}]
    archives = [{**_archive("backups", 801, 0, GIB), "protected": "1"}, _archive("backups", 801, 1, GIB)]
    _, result = _one_store(jobs, vms, archives, previews={"keep-last=1": []})
    assert result["jobs"][0]["enabled"] is False
    assert result["storages"][0]["by_guest"][0]["protected"] == 1
    assert result["storages"][0]["shared"] is True


def test_protected_archives_add_to_the_need_and_a_protecting_job_has_no_bound():
    vms = [{"vmid": 701, "node": "n1"}, {"vmid": 702, "node": "n1"}]
    jobs = [{"id": "keep2", "type": "vzdump", "storage": "backups", "vmid": "701", "prune-backups": "keep-last=2"},
            {"id": "prot", "type": "vzdump", "storage": "backups", "vmid": "702", "prune-backups": "keep-last=2",
             "protected": 1}]
    archives = [{**_archive("backups", 701, day, 10 * GIB), "protected": 1} for day in range(5)]
    archives.append(_archive("backups", 701, 5, 10 * GIB))
    archives.append(_archive("backups", 702, 0, GIB))
    _, result = _one_store(jobs, vms, archives, previews={"keep-last=2": []})
    storage = result["storages"][0]
    guest = {g["vmid"]: g for g in storage["by_guest"]}
    assert guest[701]["protected"] == 5
    assert guest[701]["gib_needed_at_job_retention"] == 70.0  # two kept at the newest size, plus 50 GiB protected
    assert guest[702]["retained_at_job_retention"] is None and guest[702]["gib_needed_at_job_retention"] is None
    assert storage["retention_need_unknown_guests"] == [702]
    assert storage["gib_needed_at_job_retention"] == 70.0


def test_a_node_local_storage_takes_only_the_retention_of_jobs_that_run_on_its_node():
    vms = [{"vmid": 100, "node": "n1"}]  # guest 100 moved to n1; old archives stay on n2's local disk
    jobs = [{"id": "j", "type": "vzdump", "storage": "local", "vmid": "100", "node": "n1",
             "prune-backups": "keep-last=1"}]
    listings = [{"item": node, "status": 200, "json": {"data": [
        {"storage": "local", "content": "backup", "active": 1, **_status(10 * GIB, 5 * GIB, 0)}]}}
        for node in ("n1", "n2")]
    plan = survey.plan({"nodes": NODES, "jobs": jobs, "storage_listings": listings, "storage_config": []})
    old = [_archive("local", 100, day, GIB) for day in range(3)]
    reads = {r["node"]: r for r in plan["reads"]}
    # Job j runs on n1 alone, so n2's read never asks for its retention: no preview is requested there.
    assert reads["n1"]["retentions"] == ["keep-last=1"] and reads["n2"]["retentions"] == []
    summary = {"plan": plan, "vms": vms, "storage_config": [], "jobs": jobs,
               "content_reads": [{"item": reads["n1"], "status": 200, "json": {"data": []}},
                                 {"item": reads["n2"], "status": 200, "json": {"data": old}}],
               "prune_reads": [{"item": [reads["n1"], "keep-last=1"], "status": 200, "json": {"data": []}}]}
    stores = {s["read_on_node"]: s for s in survey.summarize(summary)["storages"]}
    assert stores["n2"]["prunable_archives"] == 0 and stores["n2"]["by_guest"][0]["job_retention"] == []
    assert stores["n1"]["retention_need_unknown_guests"] == [100]


def test_pbs_sizes_are_logical_so_unexplained_and_reclaimable_bytes_are_unknown():
    listing = {"item": "n1", "status": 200, "json": {"data": [
        {"storage": "pbs", "type": "pbs", "content": "backup", "active": 1, "shared": 1,
         "total": 100 * GIB, "used": 10 * GIB, "avail": 90 * GIB}]}}
    jobs = [{"id": "j", "type": "vzdump", "storage": "pbs", "vmid": "300", "prune-backups": "keep-last=1"}]
    plan = survey.plan({"nodes": NODES, "jobs": jobs, "storage_listings": [listing], "storage_config": []})
    archives = [_archive("pbs", 300, day, 30 * GIB) for day in range(2)]
    summary = {"plan": plan, "vms": [{"vmid": 300, "node": "n1"}], "storage_config": [], "jobs": jobs,
               "vzdump_defaults_reads": _defaults("n1"),
               "content_reads": [{"item": plan["reads"][0], "status": 200, "json": {"data": archives}}],
               "prune_reads": [{"item": [plan["reads"][0], "keep-last=1"], "status": 200,
                                "json": {"data": [_mark(archives[0])]}}]}
    store = survey.summarize(summary)["storages"][0]
    assert store["sizes_are_logical"] is True and store["backup_gib"] == 60.0
    assert store["unaccounted_gib"] is None and store["prunable_gib"] is None and store["prunable_archives"] == 1
    assert store["by_guest"][0]["prunable_gib"] is None


@pytest.mark.parametrize(("paths", "dirs", "reason", "unexplained"), [
    (("/srv/dump", "/srv/dump/"), "", "same path", 70.0),             # one directory: one 30 GiB file
    (("/srv", "/srv/inner"), "", "one path inside the other", 40.0),  # two directories: two files
    # /srv with backup=inner/dump lists /srv/inner/dump, the inner storage's own dump directory
    (("/srv", "/srv/inner"), "backup=inner/dump", "one path inside the other", None),
    (("/srv/dump", "/srv/dump"), "iso=images/iso", "same path", None),  # any type's override moves files
    (("/srv/a", "/srv/b"), "", "identical total and used bytes (inferred, not proven)", None),
])
def test_combined_unexplained_bytes_count_a_shared_listing_once_and_unknown_overlap_as_unknown(
        paths, dirs, reason, unexplained):
    config = [{"storage": s, "type": "dir", "path": path} for s, path in zip(("a", "b"), paths, strict=True)]
    if dirs:
        config[0]["content-dirs"] = dirs
    listing = {"item": "n1", "status": 200, "json": {"data": [
        {"storage": s, "content": "backup", "active": 1, **_status(200 * GIB, 100 * GIB)} for s in ("a", "b")]}}
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": [listing], "storage_config": config})
    one = [{"volid": f"{s}:backup/vzdump-qemu-1-0.vma.zst", "vmid": 1, "size": 30 * GIB, "ctime": T0}
           for s in ("a", "b")]
    summary = {"plan": plan, "vms": [], "storage_config": config, "jobs": [],
               "content_reads": [{"item": r, "status": 200, "json": {"data": [v]}}
                                 for r, v in zip(plan["reads"], one, strict=True)],
               "prune_reads": []}
    assert survey.summarize(summary)["shared_backends"] == [
        {"storages": ["a", "b"], "reason": reason, "combined_unaccounted_gib": unexplained}]


def test_two_pbs_ids_on_one_datastore_report_no_combined_unexplained_bytes():
    config = [{"storage": s, "type": "pbs", "server": "192.0.2.20", "datastore": "main"} for s in ("p1", "p2")]
    listing = {"item": "n1", "status": 200, "json": {"data": [
        {"storage": s, "type": "pbs", "content": "backup", "active": 1, "shared": 1,
         "total": 100 * GIB, "used": 10 * GIB, "avail": 90 * GIB} for s in ("p1", "p2")]}}
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": [listing], "storage_config": config})
    summary = {"plan": plan, "vms": [], "storage_config": config, "jobs": [],
               "content_reads": [{"item": r, "status": 200, "json": {"data": []}} for r in plan["reads"]],
               "prune_reads": []}
    assert survey.summarize(summary)["shared_backends"] == [
        {"storages": ["p1", "p2"], "reason": "same server and export", "combined_unaccounted_gib": None}]


def test_two_ids_for_one_export_listing_the_same_archives_count_them_once():
    config = [{"storage": a, "type": "nfs", "server": "192.0.2.10", "export": "/tank"} for a in ("a", "b")]
    listing = {"item": "n1", "status": 200, "json": {"data": [
        {"storage": s, "content": "backup", "active": 1, **_status(200 * GIB, 100 * GIB)} for s in ("a", "b")]}}
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": [listing], "storage_config": config})
    same = [{"volid": f"{s}:backup/vzdump-qemu-1-0.vma.zst", "vmid": 1, "size": 60 * GIB, "ctime": T0}
            for s in ("a", "b")]
    summary = {"plan": plan, "vms": [], "storage_config": config, "jobs": [],
               "content_reads": [{"item": r, "status": 200, "json": {"data": [v]}}
                                 for r, v in zip(plan["reads"], same, strict=True)],
               "prune_reads": []}
    assert survey.summarize(summary)["shared_backends"][0]["combined_unaccounted_gib"] == 40.0


def test_a_disabled_job_neither_previews_nor_marks_anything_prunable():
    vms = [{"vmid": 801, "node": "n1"}]
    jobs = [{"id": "off", "type": "vzdump", "storage": "backups", "vmid": "801", "prune-backups": "keep-last=1",
             "enabled": 0}]
    archives = [_archive("backups", 801, day, GIB) for day in range(4)]
    plan, result = _one_store(jobs, vms, archives, previews={"keep-last=1": [_mark(a) for a in archives[:3]]})
    assert plan["reads"][0]["retentions"] == []
    storage = result["storages"][0]
    assert storage["prunable_archives"] == 0 and storage["by_guest"][0]["job_retention"] == []
    assert result["jobs"][0]["enabled"] is False


def test_protected_archives_count_toward_the_need_even_when_no_job_keeps_any():
    vms = [{"vmid": 901, "node": "n1"}]
    archives = [{**_archive("backups", 901, day, 10 * GIB), "protected": 1} for day in range(3)]
    _, result = _one_store([], vms, archives)
    storage = result["storages"][0]
    assert storage["by_guest"][0]["gib_needed_at_job_retention"] == 30.0
    assert storage["gib_needed_at_job_retention"] == 30.0


def test_a_storage_no_job_uses_previews_nothing_even_when_it_sets_a_retention():
    config = [{"storage": "backups", "type": "nfs", "prune-backups": "keep-last=3"}]
    plan, _ = _one_store([], [], [], config)
    assert plan["reads"][0]["retentions"] == []


def test_calendar_retention_is_bounded_by_its_buckets_and_keep_all_is_not():
    vms = [{"vmid": 401, "node": "n1"}, {"vmid": 402, "node": "n1"}]
    jobs = [{"id": "cal", "type": "vzdump", "storage": "backups", "vmid": "401",
             "prune-backups": "keep-daily=7,keep-weekly=4"},
            {"id": "keep", "type": "vzdump", "storage": "backups", "vmid": "402", "prune-backups": "keep-all=1"}]
    archives = [_archive("backups", 401, 0, GIB), _archive("backups", 402, 0, GIB)]
    previews = {"keep-daily=7,keep-weekly=4": [], "keep-all=1": []}
    _, result = _one_store(jobs, vms, archives, previews=previews)
    storage = result["storages"][0]
    guest = {g["vmid"]: g for g in storage["by_guest"]}
    assert guest[401]["retained_at_job_retention"] == 11 and guest[401]["gib_needed_at_job_retention"] == 11.0
    assert guest[402]["retained_at_job_retention"] is None and guest[402]["gib_needed_at_job_retention"] is None
    assert storage["retention_need_unknown_guests"] == [402]
    assert storage["gib_needed_at_job_retention"] == 11.0


@pytest.mark.parametrize(("retention", "bound"), [
    ("keep-last=3", 3),
    ("keep-all=0,keep-last=2", 2),
    ("keep-daily=7,keep-weekly=4", 11),
    ("keep-all=1", None),
    ("keep-all=1,keep-last=2", None),
    ("keep-last=0", None),  # no positive keep-* option: Proxmox keeps everything
])
def test_retained_is_the_sum_of_positive_keep_options_or_none_when_unbounded(retention, bound):
    assert survey._retained(retention) == bound


def test_a_job_that_defers_to_the_storage_default_uses_the_storage_setting():
    vms = [{"vmid": 501, "name": "defer", "node": "n1"}]
    jobs = [{"id": "defer", "type": "vzdump", "storage": "backups", "vmid": "501"}]
    archives = [_archive("backups", 501, day, GIB) for day in range(4)]
    config = [{"storage": "backups", "type": "nfs", "prune-backups": "keep-last=3"}]
    plan, result = _one_store(jobs, vms, archives, config,
                              previews={"storage-default": [_mark(archives[0])]})
    assert plan["reads"][0]["retentions"] == ["storage-default"]
    guest = result["storages"][0]["by_guest"][0]
    assert guest["job_retention"] == ["storage-default"] and guest["retained_at_job_retention"] == 3
    assert guest["prunable"] == 1


def test_a_storage_default_the_storage_does_not_set_is_unknown_and_never_previewed():
    vms = [{"vmid": 501, "name": "defer", "node": "n1"}, {"vmid": 502, "name": "pinned", "node": "n1"}]
    jobs = [{"id": "defer", "type": "vzdump", "storage": "backups", "vmid": "501"},
            {"id": "pinned", "type": "vzdump", "storage": "backups", "vmid": "501,502",
             "prune-backups": "keep-last=2"}]
    archives = [_archive("backups", 501, day, GIB) for day in range(3)]
    # keep-last=2 marks archive 0 of guest 501, but the storage-default job on 501 was never previewed.
    previews = {"keep-last=2": [_mark(archives[0])]}
    plan, result = _one_store(jobs, vms, archives, previews=previews)
    assert plan["reads"][0]["retentions"] == ["keep-last=2"]
    storage = result["storages"][0]
    guest = {g["vmid"]: g for g in storage["by_guest"]}
    assert guest[501]["retained_at_job_retention"] is None and guest[501]["prunable"] == 0
    assert storage["retention_need_unknown_guests"] == [501, 502]  # 502 is backed up but has no archive yet
    assert storage["retentions_previewed"] == ["keep-last=2"]


def test_a_job_that_only_defers_on_a_storage_with_no_setting_previews_nothing_and_is_unknown():
    vms = [{"vmid": 601, "name": "defer", "node": "n1"}]
    jobs = [{"id": "defer", "type": "vzdump", "storage": "backups", "vmid": "601"}]
    archives = [_archive("backups", 601, day, GIB) for day in range(3)]
    plan, result = _one_store(jobs, vms, archives)  # no storage_config: the storage sets no prune-backups
    assert plan["reads"][0]["retentions"] == []
    storage = result["storages"][0]
    guest = storage["by_guest"][0]
    assert guest["job_retention"] == ["storage-default"] and guest["retained_at_job_retention"] is None
    assert guest["prunable"] == 0 and storage["retention_need_unknown_guests"] == [601]
    assert storage["retentions_previewed"] == []


def test_a_node_local_storage_on_two_nodes_is_not_reported_as_one_filesystem():
    def _dir_listing(node, names):
        return {"item": node, "status": 200, "json": {"data": [
            {"storage": name, "content": "backup", "active": 1, "type": "dir", "shared": 0,
             "total": 100 * GIB, "used": 10 * GIB, "avail": 90 * GIB} for name in names]}}

    config = [{"storage": "local", "type": "dir", "path": "/var/lib/vz"},
              {"storage": "scratch", "type": "dir", "path": "/var/lib/vz"}]
    listings = [_dir_listing("n1", ["local"]), _dir_listing("n2", ["local"])]
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": listings, "storage_config": config})
    assert [(r["node"], r["storage"]) for r in plan["reads"]] == [("n1", "local"), ("n2", "local")]
    summary = {"plan": plan, "vms": [], "storage_config": config, "jobs": [],
               "content_reads": [{"item": r, "status": 200, "json": {"data": []}} for r in plan["reads"]],
               "prune_reads": []}
    assert survey.summarize(summary)["shared_backends"] == []

    # The same path on one node is one filesystem, whatever the storage IDs say.
    same_node = [_dir_listing("n1", ["local", "scratch"])]
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": same_node, "storage_config": config})
    summary = {"plan": plan, "vms": [], "storage_config": config, "jobs": [],
               "content_reads": [{"item": r, "status": 200, "json": {"data": []}} for r in plan["reads"]],
               "prune_reads": []}
    assert [b["storages"] for b in survey.summarize(summary)["shared_backends"]] == [["local", "scratch"]]


@pytest.mark.parametrize(("value", "expected"), [
    (None, None),                                # absent: Proxmox takes no mount point
    ("no", None), ("Off", None), ("0", None), (False, None),  # a false boolean, in any case: none
    ("false", None),                                           # the word spelling of a false boolean: none
    ("yes", "/srv/inner"), ("On", "/srv/inner"), ("1", "/srv/inner"), (True, "/srv/inner"),  # true: its own path
    ("true", "/srv/inner"), ("TRUE", "/srv/inner"),           # the word spellings of a true boolean: its own path
    ("/mnt/disk/", "/mnt/disk"), ("off-site", "off-site"),    # any other string: the mount point's path
])
def test_is_mountpoint_reads_as_pve_storage_does(value, expected):
    cfg = {"storage": "inner", "type": "dir", "path": "/srv/inner"}
    if value is not None:
        cfg["is_mountpoint"] = value
    assert survey._mount_point(cfg) == expected


def test_only_a_dir_storage_can_be_its_own_filesystem_inside_another():
    outer = {"storage": "outer", "type": "dir", "path": "/srv"}
    inner = {"storage": "inner", "type": "nfs", "path": "/srv/inner", "is_mountpoint": "yes"}
    assert survey._same_backend(outer, inner) == "one path inside the other"
    assert survey._same_backend(inner, outer) == "one path inside the other"


def test_a_dir_storage_that_may_be_its_own_filesystem_inside_another_is_unknown_not_shared():
    outer = {"storage": "outer", "type": "dir", "path": "/srv"}
    inner = {"storage": "inner", "type": "dir", "path": "/srv/inner", "is_mountpoint": "yes"}
    assert survey._same_backend(outer, inner) is None
    assert survey._same_backend(inner, outer) is None


@pytest.mark.parametrize(("path", "mount"), [
    ("/srv/a/../b", "/srv/a"),   # `..` leaves the mount: the files are in /srv/b, on the outer filesystem
    ("/srv/a/./b", "/srv/a"),    # a `.` segment
    ("/srv/a//b", "/srv/a"),     # an empty segment
])
def test_a_path_a_string_compare_cannot_place_never_proves_an_own_filesystem(path, mount):
    outer = {"storage": "outer", "type": "dir", "path": "/srv"}
    inner = {"storage": "inner", "type": "dir", "path": path, "is_mountpoint": mount}
    assert survey._same_backend(outer, inner) == "one path inside the other"


@pytest.mark.parametrize(("kind", "field"), [("cifs", "subdir"), ("nfs", "export")])
def test_a_non_string_export_or_subdir_refuses_rather_than_being_guessed(kind, field):
    a = {"storage": "a", "type": kind, "server": "s", "share": "x", field: 5}
    with pytest.raises(AttributeError):
        survey._same_backend(a, dict(a, storage="b"))


def test_the_survey_runs_only_at_the_reviewed_commit():
    plays = yaml.safe_load((ROOT / "platform/playbooks/survey-proxmox-backup-storage.yml").read_text())
    gate = plays[1]
    assert gate["ansible.builtin.import_playbook"] == "require-reviewed-checkout.yml"
    assert "platform/playbooks/files/survey_backup_storage.py" in gate["vars"]["_reviewed_checkout_payload_paths"]
    templates = yaml.safe_load((ROOT / "platform/semaphore/templates.yml").read_text())["templates"]
    template = next(t for t in templates if t["name"] == "Survey Proxmox Backup Storage (Dev)")
    assert [(v["name"], v["required"]) for v in template["survey_vars"]] == [("expected_repository_sha", True)]


@pytest.mark.parametrize(("storage_config", "expected"), [
    ([{"storage": "cephA", "type": "cephfs", "content": "backup"}], True),
    ([{"storage": "cephA", "type": "cephfs", "content": "backup", "disable": "0"}], True),
    ([{"storage": "cephExt", "type": "cephfs", "content": "backup", "monhost": "192.0.2.50"}], False),
    ([{"storage": "cephOff", "type": "cephfs", "content": "backup", "disable": 1}], False),
    ([{"storage": "backups", "type": "nfs", "server": "192.0.2.10", "export": "/tank"}], False),
    ([], False),
])
def test_the_plan_reads_the_ceph_listing_only_for_a_cephfs_on_this_clusters_own_ceph(storage_config, expected):
    plan = survey.plan({"nodes": NODES, "jobs": [], "storage_listings": [_listing("n1")],
                        "storage_config": storage_config})
    assert plan["ceph"] is expected


def _cephfs_summary(storage_config, ceph_reads):
    payload = {"plan": {"reads": []}, "vms": [], "jobs": [], "content_reads": [], "prune_reads": [],
               "storage_config": storage_config, "ceph_reads": ceph_reads}
    return survey.summarize(payload)["cephfs"]


def test_a_cephfs_reason_comes_from_the_config_so_a_skipped_listing_is_not_read_and_no_cephfs_says_so():
    own = [{"storage": "cephA", "type": "cephfs", "content": "backup"}]
    skipped = [{"item": "fs", "skipped": True}, {"item": "pool", "skipped": True}]
    assert _cephfs_summary(own, skipped)["reason"] == "the Ceph listing was not read"
    assert _cephfs_summary([], [])["reason"] == "no CephFS storage on this cluster's own Ceph"


def test_a_ceph_listing_that_answers_200_without_a_list_refuses_the_survey():
    payload = {"plan": {"reads": []}, "vms": [], "jobs": [], "content_reads": [], "prune_reads": [],
               "storage_config": [{"storage": "cephA", "type": "cephfs", "content": "backup"}],
               "ceph_reads": [{"item": "fs", "status": 200, "json": {"data": None}},
                              {"item": "pool", "status": 200, "json": {"data": []}}]}
    out = io.StringIO()
    assert survey.main(["summarize"], stdin=io.StringIO(json.dumps(payload)), stdout=out) == 1
    assert "no Ceph fs list" in json.loads(out.getvalue())["refusal"]
