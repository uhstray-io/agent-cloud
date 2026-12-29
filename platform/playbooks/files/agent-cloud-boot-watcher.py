#!/usr/bin/env python3
"""Start the virtual machines whose start failed after their Proxmox node booted, and report the power return.

Proxmox tries each start-at-boot machine once, in one `startall` task per boot of a node. A machine whose shared
storage was not there yet stays down. agent-cloud-boot-watcher.timer runs this program every five minutes as root on
one node. It reads the whole cluster with `pvesh`, starts what that first try left down, and posts a message to
Discord once the picture is the same in two runs, and again only when that picture changes: an edited message would
not alert anyone.

Only machines of type `qemu` are looked at: this cluster has no containers (read on 2026-12-28).

--look   print what a run would start and report; start nothing, post nothing, write nothing.
--prove  ask Proxmox to start a machine that already runs on another node, see the task there, post a test message.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HOUR = 3600
START_WINDOW = HOUR
REPORT_WINDOW = 2 * HOUR
# A node that is up for longer is not read at all. It only saves calls and never decides about a start.
READ_UPTIME = 7 * 24 * HOUR
MAX_TRIES = 5
TASK_LIMIT = 500
# Seconds. TimeoutStartSec in the unit file must be longer than all of them together.
READ_BUDGET = 480
# A node that hangs is given up after one of these. So ten of them together must stay well below READ_BUDGET.
READ_TIMEOUT = 30
START_BUDGET = 240
START_TIMEOUT = 150


class ReadError(Exception):
    """A pvesh read that gave no JSON."""


def pvesh(*args, timeout):
    return subprocess.run(
        ["pvesh", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False
    )


def read(path, **options):
    """Return the parsed answer. The exit code is not looked at: a read is good when its output is JSON."""
    flags = [part for key, value in options.items() for part in (f"--{key}", str(value))]
    try:
        done = pvesh("get", path, *flags, "--output-format", "json", timeout=READ_TIMEOUT)
        return json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        raise ReadError(f"reading {path} took longer than {READ_TIMEOUT} seconds") from None
    except ValueError:
        reason = (done.stderr.strip().splitlines() or ["no output"])[-1]
        raise ReadError(f"reading {path} gave no JSON: {reason}") from None


def read_tasks(node, kind, **options):
    return read(f"/nodes/{node}/tasks", typefilter=kind, **options, source="all", limit=TASK_LIMIT)


def starts_at_boot(node, vmid):
    return bool(int(read(f"/nodes/{node}/qemu/{vmid}/config").get("onboot") or 0))


def start(node, vmid):
    """Ask Proxmox for the start and wait for its task. Return whether the call came back, not whether it worked."""
    print(f"starting vm {vmid} on {node}")
    try:
        pvesh("create", f"/nodes/{node}/qemu/{vmid}/status/start", timeout=START_TIMEOUT)
    except subprocess.TimeoutExpired:
        print(f"the start of vm {vmid} on {node} took longer than {START_TIMEOUT} seconds", file=sys.stderr)
        return False
    return True


def is_quorate(status):
    return any(row["type"] == "cluster" and int(row.get("quorate") or 0) for row in status)


def online_nodes(resources):
    """Return the uptime of each online node."""
    return {
        row["node"]: int(row.get("uptime") or 0)
        for row in resources
        if row["type"] == "node" and row.get("status") == "online"
    }


def machines(resources):
    """Return the machines this program may care about: no templates, and none that the HA manager starts itself."""
    return [
        row
        for row in resources
        if row["type"] == "qemu" and not int(row.get("template") or 0) and not row.get("hastate")
    ]


def find_anchor(tasks):
    """Return the first start run since the boot. A person can start a later one, which says nothing about the boot."""
    return min((t for t in tasks if t["type"] == "startall"), key=lambda t: t["starttime"], default=None)


def last_end(tasks_by_node):
    """Return when the last of the nodes' first start runs ended."""
    anchors = [find_anchor(tasks) for tasks in tasks_by_node.values()]
    return max((a["endtime"] for a in anchors if a and a.get("endtime")), default=0)


def is_reported(now, ended, last):
    """The nodes of one power return leave the message together, or each one that leaves would send a new message."""
    return now - last < REPORT_WINDOW and last - ended < REPORT_WINDOW


def is_good(task):
    return bool(task.get("endtime")) and str(task.get("status")).startswith(("OK", "WARNINGS"))


def decide(now, status, resources, tasks_by_node, onboot_vmids):
    """Sort nodes and machines by what has to happen to them. It reads and changes nothing.

    `start` holds what may be started now. The other lists are the facts for the text: `booted` nodes with their
    first start run, nodes that are still `starting`, and the machines that are `recovered`, still `down` or
    `given_up` (with the number of failed tries).
    """
    result = {"start": [], "starting": [], "booted": [], "recovered": [], "down": [], "given_up": []}
    uptimes, last = online_nodes(resources), last_end(tasks_by_node)
    for node, tasks in sorted(tasks_by_node.items()):
        anchor = find_anchor(tasks)
        if anchor is None:
            if uptimes.get(node, REPORT_WINDOW) < REPORT_WINDOW:
                result["starting"].append(node)
            continue
        ended = anchor.get("endtime")
        if not ended:
            result["starting"].append(node)
            result["booted"].append((node, anchor["starttime"]))
            continue
        if not is_reported(now, ended, last):
            continue
        result["booted"].append((node, anchor["starttime"]))
        for vm in sorted((m for m in machines(resources) if m["node"] == node), key=lambda m: int(m["vmid"])):
            sort_machine(result, now, vm, anchor, tasks, int(vm["vmid"]) in onboot_vmids)
    if not is_quorate(status):
        result["start"] = []
    return result


def sort_machine(result, now, vm, anchor, tasks, onboot):
    """Put one machine of a node whose start run has ended into the lists of decide()."""
    node, vmid = vm["node"], int(vm["vmid"])
    starts = [
        t
        for t in tasks
        if t["type"] == "qmstart" and str(t.get("id")) == str(vmid) and t["starttime"] >= anchor["starttime"]
    ]
    good = [t["starttime"] for t in starts if is_good(t)]
    failed = [t["starttime"] for t in starts if t.get("endtime") and not is_good(t)]
    anchor_ok = anchor.get("status") == "OK"

    if vm["status"] == "running":
        # A start that this program made ends OK too, so "no start task at all" would be true in one run only and the
        # message would never settle. What stays true is that the node's own run did not try this machine.
        # A machine that was only moved here has no start task and is not in onboot_vmids.
        untried = not any(t["starttime"] <= anchor["endtime"] for t in starts)
        failed_first = bool(failed) and (not good or min(failed) < min(good))
        if failed_first or (untried and not anchor_ok and (starts or onboot)):
            result["recovered"].append((node, vmid))
        return
    # After a good start, a person or the machine itself stopped it. With no try in a good run, Proxmox left it out.
    if vm["status"] != "stopped" or good or (not starts and anchor_ok):
        return
    if now - anchor["endtime"] >= START_WINDOW:
        # onboot is not read any more after the window, so only a failed try shows that the machine should run.
        if failed:
            result["given_up"].append((node, vmid, len(failed)))
        return
    if not onboot:
        return
    if len(failed) >= MAX_TRIES:
        result["given_up"].append((node, vmid, len(failed)))
        return
    result["down"].append((node, vmid))
    if all(t.get("endtime") for t in starts):
        result["start"].append((node, vmid))


def compose(now, status, resources, tasks_by_node, onboot_vmids, kept_off, unreachable):
    """Return the message, or an empty string when there is nothing to report.

    Two runs compare this text, so nothing may be in it that changes while the situation stays the same.
    """
    facts = decide(now, status, resources, tasks_by_node, onboot_vmids)
    quorate = is_quorate(status)
    uptimes = online_nodes(resources)
    just_up = [n for n in unreachable if uptimes.get(n, REPORT_WINDOW) < REPORT_WINDOW]
    if quorate and not (facts["booted"] or facts["starting"] or just_up):
        return ""

    names = {int(row["vmid"]): row.get("name", "") for row in machines(resources)}

    def vms(entries):
        return ", ".join(f"vm {vmid} {names.get(vmid, '')}".rstrip() + f" on {node}" for node, vmid in entries)

    lines = []
    offline = sorted(row["name"] for row in status if row["type"] == "node" and not int(row.get("online") or 0))
    if not quorate:
        lines.append(
            f"The cluster has no quorum, so nothing is started. Offline nodes: {', '.join(offline) or 'none'}."
        )
    if facts["booted"]:
        booted = (f"{n} ({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(at))})" for n, at in facts["booted"])
        lines.append(f"Nodes that booted: {', '.join(booted)}.")
    if facts["recovered"]:
        lines.append(f"Needed a second start and run now: {vms(facts['recovered'])}.")
    if facts["down"]:
        lines.append(f"Still down, will be tried again: {vms(facts['down'])}.")
    if facts["given_up"]:
        given_up = (f"{vms([(node, vmid)])} (failed tries: {tries})" for node, vmid, tries in facts["given_up"])
        lines.append(f"Given up, start by hand: {', '.join(given_up)}.")
    if facts["starting"]:
        lines.append(f"Nodes still starting their machines: {', '.join(facts['starting'])}.")
    if unreachable:
        lines.append(f"Nodes not reachable for the watcher: {', '.join(sorted(unreachable))}.")
    missing = [node for node in offline if node not in kept_off]
    if quorate and missing:
        lines.append(f"Nodes that are offline: {', '.join(missing)}.")
    return "\n".join(lines)


def collect(now, resources):
    """Read the tasks of the nodes that booted lately, and which of their stopped machines start at boot."""
    tasks_by_node, onboot_vmids, unreachable = {}, set(), set()
    stop = time.monotonic() + READ_BUDGET

    def give_up(node, error):
        print(f"{node}: {error}", file=sys.stderr)
        unreachable.add(node)

    def check_time():
        """Nodes that hang must not use up the time of the starts on the others."""
        if time.monotonic() > stop:
            raise ReadError("the time for reads is used up")

    def tasks_since(node, kind, since):
        """A full page may miss a good start, and a machine that a person stopped after it would be started again."""
        check_time()
        rows = read_tasks(node, kind, since=int(since))
        if len(rows) >= TASK_LIMIT:
            raise ReadError(f"{TASK_LIMIT} or more {kind} tasks, so the list may not be complete")
        return rows

    for node, uptime in sorted(online_nodes(resources).items()):
        if uptime >= READ_UPTIME:
            continue
        try:
            # No margin before the boot: after two power cuts in a row it would find the start run of the boot before,
            # and nothing would be reported. The boot's own start run begins about a minute after the boot.
            tasks_by_node[node] = tasks_since(node, "startall", now - uptime)
        except ReadError as error:
            give_up(node, error)
    last = last_end(tasks_by_node)
    for node, tasks in list(tasks_by_node.items()):
        anchor = find_anchor(tasks)
        if not anchor:
            continue
        ended = anchor.get("endtime")
        try:
            if not ended or is_reported(now, ended, last):
                tasks_by_node[node] = tasks + tasks_since(node, "qmstart", anchor["starttime"])
            if ended and now - ended < START_WINDOW:
                for vm in [vm for vm in machines(resources) if vm["node"] == node and vm["status"] == "stopped"]:
                    check_time()
                    if starts_at_boot(node, vm["vmid"]):
                        onboot_vmids.add(int(vm["vmid"]))
        except ReadError as error:
            # Half an answer is worse than none: without the start tasks a machine that a person stopped looks untried.
            del tasks_by_node[node]
            give_up(node, error)
    return tasks_by_node, onboot_vmids, unreachable


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The URL is a credential, so it is sent to no other place than the configured one."""

    def redirect_request(self, *_args, **_kwargs):
        return None


def post(webhook, text):
    """Post the text and return whether Discord took it. The URL is a credential and no error text may show it."""
    body = json.dumps({"content": text[:1900], "allowed_mentions": {"parse": []}}).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "agent-cloud-boot-watcher/1"}
    try:
        request = urllib.request.Request(webhook, data=body, headers=headers, method="POST")
        with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as answer:
            return 200 <= answer.status < 300
    except urllib.error.HTTPError as error:
        print(f"the message was refused with HTTP {error.code}", file=sys.stderr)
    except Exception as error:
        print(f"the message could not be sent: {type(error).__name__}", file=sys.stderr)
    return False


def load(path):
    """Return the JSON object in a file, or an empty one when the file is missing or broken."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError) as error:
        print(f"{path} cannot be used: {type(error).__name__}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def save(path, state):
    with open(f"{path}.tmp", "w", encoding="utf-8") as file:
        json.dump(state, file)
    os.replace(f"{path}.tmp", path)


def report(path, webhook, text):
    """Post a text that two runs in a row agree on, once, and keep it until Discord took it."""
    state = load(path)
    due, posted = state.get("due", ""), state.get("posted", "")
    if text and text == state.get("seen") and text != posted:
        due = text
    if due and post(webhook, due):
        due, posted = "", due
    elif not due and not text:
        posted = ""
    save(path, {"seen": text, "due": due, "posted": posted})


def run(config, state_path, look):
    now = time.time()
    status = read("/cluster/status")
    resources = read("/cluster/resources")
    tasks_by_node, onboot_vmids, unreachable = collect(now, resources)
    wanted = decide(now, status, resources, tasks_by_node, onboot_vmids)["start"]
    if look:
        for node, vmid in wanted:
            print(f"would start vm {vmid} on {node}")
    else:
        # Counted from here: nodes that do not answer would otherwise use up the time of those that do.
        begun = time.monotonic()
        for node, vmid in wanted:
            if time.monotonic() - begun > START_BUDGET:
                print("the time for starts is used up; the rest waits for the next run")
                break
            if node not in unreachable and not start(node, vmid):
                unreachable.add(node)
        if wanted:
            try:
                resources = read("/cluster/resources")
            except ReadError as error:
                print(f"no machine counts as started: {error}", file=sys.stderr)
    text = compose(now, status, resources, tasks_by_node, onboot_vmids, config.get("nodes_kept_off") or [], unreachable)
    print(text or "nothing to report")
    if not look:
        report(state_path, config.get("webhook", ""), text)


def start_tasks(node, vmid):
    return {row["upid"] for row in read_tasks(node, "qmstart") if str(row.get("id")) == str(vmid)}


def running_onboot_vm(resources, local):
    """Return the first running start-at-boot machine on an online node other than this one."""
    online = online_nodes(resources)
    for vm in machines(resources):
        node, vmid = vm["node"], int(vm["vmid"])
        if node == local or node not in online or vm["status"] != "running":
            continue
        try:
            if starts_at_boot(node, vmid):
                return node, vmid
        except ReadError as error:
            print(f"{node}: {error}", file=sys.stderr)
            del online[node]
    sys.exit("proof failed: no start-at-boot machine runs on another node that is online and answers")


def prove(config):
    """Show that a start from this node reaches another one, and that Discord takes a message. Exit 1 when not."""
    status = read("/cluster/status")
    if not is_quorate(status):
        sys.exit("proof failed: the cluster has no quorum")
    local = next((row["name"] for row in status if row["type"] == "node" and int(row.get("local") or 0)), None)
    if local is None:
        sys.exit("proof failed: the cluster status does not name the local node")
    node, vmid = running_onboot_vm(read("/cluster/resources"), local)
    # The clocks of two nodes can differ, so the task lists before and after are compared, not a time.
    before = start_tasks(node, vmid)
    if read(f"/nodes/{node}/qemu/{vmid}/status/current").get("status") != "running":
        sys.exit(f"proof failed: vm {vmid} on {node} was stopped a moment ago, so it is not started")
    start(node, vmid)
    if not start_tasks(node, vmid) - before:
        sys.exit(f"proof failed: {node} has no new start task for vm {vmid}")
    if not any(m["status"] == "running" and int(m["vmid"]) == vmid for m in machines(read("/cluster/resources"))):
        sys.exit(f"proof failed: vm {vmid} on {node} does not run any more")
    text = f"Test of the boot watcher: {local} asked {node} to start vm {vmid}, which already runs, and {node} did."
    if not post(config.get("webhook", ""), text):
        sys.exit("proof failed: Discord did not take the test message")
    print(text)


def main():
    parser = argparse.ArgumentParser(description="Start machines again whose first start failed after a power cut.")
    parser.add_argument("--config", default="/etc/agent-cloud-boot-watcher.json")
    parser.add_argument("--state", default="/var/lib/agent-cloud-boot-watcher/state.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--look", action="store_true", help="only print what a run would do")
    mode.add_argument("--prove", action="store_true", help="start a running machine on another node and post a test")
    args = parser.parse_args()
    config = load(args.config) if not args.look or os.path.exists(args.config) else {}
    try:
        if args.prove:
            prove(config)
        else:
            run(config, args.state, args.look)
    except ReadError as error:
        sys.exit(f"the cluster cannot be read: {error}")


if __name__ == "__main__":
    main()
