"""Remove retired nodes from a Proxmox cluster, behind a dry run (AC-1828).

The program runs on one staying node as root and is sent to it over stdin, so nothing is installed there:

    python3 - plan|apply '{"remove": ["n4"], "keep": ["n1", "n2", "n3"], "guests": [101], "confirm": ""}'

`plan` only reads. It prints the plan and its sha256. `apply` runs the same checks and builds the plan again, and it
writes only when "confirm" equals the sha256 of that plan.

The program prints one JSON document. A refusal is {"refused": [<every reason>]} and exit code 1. A run that stopped
after it began to write is {"stopped": <reason>, "done": [...], "not_done": [...]} and exit code 1.

The program never prints a guest config line other than the name, the memory and the disks, because a config can hold a
cloud-init password or a key. For the cluster files it prints the file and the line number, never the text of the line.
"""

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

NODE_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\Z")
# The first character cannot be a dash, so ping never reads an address as an option.
ADDRESS = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:-]*\Z")
CONFIG_FILE = re.compile(r"([1-9][0-9]*)\.conf\Z")
DISK_LINE = re.compile(r"(?:ide|sata|scsi|virtio|efidisk|tpmstate|unused)[0-9]+:")
CD_SLOT = re.compile(r"((?:ide|sata|scsi)[0-9]+):\s*(.*)\Z")
# The same line as in vm_boot.py, where its source is named. A test compares the two.
CLOUDINIT = re.compile(r"[:/](?:vm-[0-9]+-)?cloudinit(?:\.(?:raw|qcow2?|qed|vmdk|cloop))?\Z")
GUEST_KINDS = ("qemu-server", "lxc")
COPIES = "/root/agent-cloud-removed-nodes"
# The one list of keys that may log in as root on every node of the cluster.
KEYS = "/etc/pve/priv/authorized_keys"
POLL_SECONDS = 3


class RefusedError(Exception):
    """The program must not go on. The argument is the list of reasons."""


def run(argv, timeout=30):
    """Run a command with no input, and return its exit code, stdout and stderr."""
    done = subprocess.run(
        argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout, check=False
    )
    return done.returncode, done.stdout, done.stderr


def pvesh(path):
    """Read one path of the Proxmox API as root. The answer must be a list of rows."""
    try:
        code, out, _ = run(["pvesh", "get", path, "--output-format", "json"])
        rows = json.loads(out) if code == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        rows = None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise RefusedError([f"The Proxmox API path {path} could not be read."])
    return rows


class Cluster:
    """What the cluster says about itself at one moment."""

    def __init__(self):
        status = pvesh("/cluster/status")
        self.quorate = any(row.get("type") == "cluster" and str(row.get("quorate")) == "1" for row in status)
        self.status = {row.get("name"): row for row in status if row.get("type") == "node"}
        self.listed = {row.get("node") or row.get("name"): row for row in pvesh("/cluster/config/nodes")}

    def online(self, name):
        return str(self.status.get(name, {}).get("online")) == "1"

    def offline(self, name):
        """An absent row is not proof that a node is off, so it does not count as offline."""
        return str(self.status.get(name, {}).get("online")) == "0"


def names(items):
    return ", ".join(sorted(str(item) for item in items)) or "none"


def cluster_reasons(cluster, remove, keep):
    """Checks a to c: the cluster is healthy, the two lists are complete, and every retired node is without power."""
    reasons = []
    if not cluster.quorate:
        reasons.append("The cluster is not quorate.")
    local = [name for name, row in cluster.status.items() if str(row.get("local")) == "1"]
    if len(local) != 1 or local[0] not in keep:
        reasons.append(f"This node ({names(local)}) is not one of the nodes that stay.")
    staying = set(cluster.listed) - set(remove)
    if staying - set(keep):
        reasons.append(f"The cluster has nodes that no list declares: {names(staying - set(keep))}.")
    if set(keep) - staying:
        reasons.append(f"Nodes that stay are not in the node list of the cluster: {names(set(keep) - staying)}.")
    reasons += [f"The node {name} stays but is not online." for name in keep if not cluster.online(name)]
    for name in remove:
        if name not in cluster.listed:
            if cluster.online(name):
                reasons.append(f"The node {name} is not in the node list, but the cluster reports it online.")
            continue
        if not cluster.offline(name):
            reasons.append(f"The cluster does not report the node {name} as offline.")
        address = cluster.listed[name].get("ring0_addr")
        if not isinstance(address, str) or not ADDRESS.match(address):
            reasons.append(f"The node {name} has no usable ring0_addr, so its power state cannot be checked.")
            continue
        try:
            code = run(["ping", "-c", "1", "-W", "2", address])[0]
        except (OSError, subprocess.SubprocessError):
            code = None
        # Exit code 1 is the only one that means "no answer". Any other one means that ping itself failed.
        if code == 0:
            reasons.append(f"The node {name} answers a ping, so it has power.")
        elif code != 1:
            reasons.append(f"The ping to the node {name} failed to run, so its power state is not known.")
    return reasons


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read().splitlines()


def live_lines(path):
    """The lines of a guest config before the first section. The sections hold snapshots and pending changes."""
    lines = []
    for line in read_lines(path):
        if line.startswith("["):
            break
        lines.append(line)
    return lines


def value(lines, key):
    return next((line.split(":", 1)[1].strip() for line in lines if line.startswith(key + ":")), None)


class Files:
    """The cluster file system, under a prefix that only tests set."""

    def __init__(self, root):
        self.root = root

    def at(self, path):
        return self.root + path

    def folder(self, node):
        return self.at(f"/etc/pve/nodes/{node}")

    def nodes(self):
        base = self.at("/etc/pve/nodes")
        return sorted(os.listdir(base)) if os.path.isdir(base) else []

    def guest_folders(self, node):
        """The folders of one node that hold guest configs, as (kind, path)."""
        folders = [(kind, f"{self.folder(node)}/{kind}") for kind in GUEST_KINDS]
        return [(kind, path) for kind, path in folders if os.path.isdir(path)]

    def configs(self, node):
        """Each guest config of one node as (vmid, kind, path)."""
        found = []
        for kind, folder in self.guest_folders(node):
            for entry in os.listdir(folder):
                match = CONFIG_FILE.match(entry)
                if match:
                    found.append((int(match[1]), kind, f"{folder}/{entry}"))
        return sorted(found)

    def matching(self, patterns):
        """The files that match, as (path on the node, path to open)."""
        for pattern in patterns:
            for path in sorted(glob.glob(glob.escape(self.root) + pattern)):
                if os.path.isfile(path):
                    yield path.removeprefix(self.root), path

    def mentions(self, patterns, regex):
        """Each place where a line matches, as (file and line number, the text that matched)."""
        for shown, path in self.matching(patterns):
            for number, line in enumerate(read_lines(path), 1):
                for word in sorted(set(regex.findall(line))):
                    yield f"{shown} line {number}", word


NODE_FILES = [
    "/etc/pve/*.cfg",
    "/etc/pve/ceph.conf",
    "/etc/pve/vzdump.cron",
    "/etc/pve/ha/*.cfg",
    "/etc/pve/sdn/*.cfg",
    "/etc/pve/mapping/*.cfg",
    "/etc/pve/firewall/*.fw",
]
GUEST_FILES = ["/etc/pve/jobs.cfg", "/etc/pve/vzdump.cron", "/etc/pve/replication.cfg", "/etc/pve/ha/*.cfg"]


def file_reasons(files, remove, keep, guests):
    """Checks d to g: no guest is lost, nothing still names what goes away, and no staying VM waits for a CD."""
    reasons = []
    for node in remove:
        folder = files.folder(node)
        if os.path.lexists(folder) and (os.path.islink(folder) or not os.path.isdir(folder)):
            reasons.append(f"/etc/pve/nodes/{node} is not a real folder.")
            continue
        reasons += [
            f"The guest {vmid} on the node {node} is not declared to be removed."
            for vmid, _, _ in files.configs(node)
            if vmid not in guests
        ]
    for node in files.nodes():
        if node not in remove:
            reasons += [
                f"The guest {vmid} is declared to be removed, but it is on the node {node}."
                for vmid, _, _ in files.configs(node)
                if vmid in guests
            ]
    # A dash belongs to a node name, so n1 is not found in n1-ssd. A dot does not, so n1 is found in n1.example.
    node_words = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, remove)) + r")(?![\w-])")
    reasons += [f"{where} still names the node {word}." for where, word in files.mentions(NODE_FILES, node_words)]
    if guests:
        reasons += [
            f"{where} still names the guest {word}." for where, word in files.mentions(GUEST_FILES, guest_words(guests))
        ]
    for node in keep:
        for vmid, kind, path in files.configs(node):
            lines = live_lines(path)
            if kind != "qemu-server" or value(lines, "onboot") != "1":
                continue
            for slot, text in (match.groups() for match in map(CD_SLOT.match, lines) if match):
                volume, *options = [part.strip() for part in text.split(",")]
                volume = volume.removeprefix("file=")
                if "media=cdrom" in options and volume not in ("none", "cdrom") and not CLOUDINIT.search(volume):
                    reasons.append(f"The VM {vmid} starts at boot and holds a CD in {slot}.")
    return reasons


def guest_words(guests):
    return re.compile(r"(?<![0-9])(?:" + "|".join(map(str, guests)) + r")(?![0-9])")


def key_lines(files):
    """Each line of KEYS as (node, line). The node is None when the line is not the root key of a node.

    A node makes its key with ssh-keygen and no comment of its own (pve-cluster, `src/PVE/Cluster/Setup.pm`), so the
    line ends with root@<host name>.
    """
    path = files.at(KEYS)
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="surrogateescape", newline="\n") as handle:
        lines = list(handle)
    found = []
    for line in lines:
        user, _, host = (line.split() or [""])[-1].partition("@")
        found.append((host.split(".")[0] if user == "root" else None, line))
    return found


def write_new(path, content):
    """Write a new file for root only and wait until it is on the disk."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def remove_keys(files, remove):
    """Rewrite KEYS without the root keys of the removed nodes, through a rename, as Proxmox writes this file."""
    path = files.at(KEYS)
    partial = f"{path}.tmp.{os.getpid()}"
    kept = "".join(line for node, line in key_lines(files) if node not in remove)
    write_new(partial, kept.encode("utf-8", "surrogateescape"))
    os.replace(partial, path)


def notices(files, plan, guests):
    """What the reader should know but what does not stop the removal."""
    found = [
        f"No line of {KEYS} ends with root@{row['name']}. A key of this node under another name stays valid."
        for row in plan["nodes"]
        if row["in_node_list"] and not row["root_keys"]
    ]
    if guests:
        found += [
            f"{where} still names the guest {word}."
            for where, word in files.mentions(["/etc/pve/user.cfg"], guest_words(guests))
        ]
    return found


def make_plan(files, remove, keep, guests):
    """Run every check, then describe what would be removed. All reasons are refused at once."""
    cluster = Cluster()
    reasons = cluster_reasons(cluster, remove, keep) + file_reasons(files, remove, keep, guests)
    if reasons:
        raise RefusedError(reasons)
    owners = [node for node, _ in key_lines(files)]
    plan_guests = []
    for node in remove:
        for vmid, kind, path in files.configs(node):
            lines = live_lines(path)
            plan_guests.append(
                {
                    "vmid": vmid,
                    "node": node,
                    "name": value(lines, "hostname" if kind == "lxc" else "name"),
                    "memory": value(lines, "memory"),
                    "disks": [line for line in lines if DISK_LINE.match(line)],
                }
            )
    plan = {
        "nodes": [
            {
                "name": node,
                "nodeid": str(cluster.listed[node].get("nodeid")) if node in cluster.listed else None,
                "in_node_list": node in cluster.listed,
                "folder_exists": os.path.isdir(files.folder(node)),
                "root_keys": owners.count(node),
            }
            for node in remove
        ],
        "guests": plan_guests,
    }
    plan["nothing_to_do"] = not any(
        row["in_node_list"] or row["folder_exists"] or row["root_keys"] for row in plan["nodes"]
    )
    plan["sha256"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    now, after = len(cluster.listed), len(keep)
    plan["votes"] = (
        f"With one vote per node, the cluster needs {now // 2 + 1} of {now} votes now "
        f"and {after // 2 + 1} of {after} after the removal."
    )
    plan["notices"] = notices(files, plan, guests)
    return plan


def keep_copy(files, source, relative):
    """Copy one file below the folder of copies and read the copy back. A different existing copy is never replaced."""
    target = files.at(f"{COPIES}/{relative}")
    folder = files.at(COPIES)
    for part in ["", *os.path.dirname(relative).split("/")]:
        folder = os.path.join(folder, part) if part else folder
        os.makedirs(folder, mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
    with open(source, "rb") as handle:
        content = handle.read()
    if not os.path.lexists(target):
        # The copy gets its name only when it is complete, so a run that dies here leaves no half copy behind.
        partial = f"{target}.partial"
        if os.path.lexists(partial):
            os.unlink(partial)
        write_new(partial, content)
        os.link(partial, target)
        os.unlink(partial)
    with open(target, "rb") as handle:
        if handle.read() != content:
            raise RefusedError([f"The copy {COPIES}/{relative} exists with other content."])
    os.chmod(target, 0o600)
    return f"{COPIES}/{relative}"


def copy_guests(files, node, planned):
    """Copy the configs in a node's folder and return the copy of each. A guest outside the plan stops the run."""
    guests = files.configs(node)
    late = [vmid for vmid, _, _ in guests if (node, vmid) not in planned]
    if late:
        raise RefusedError([f"The guest {vmid} on the node {node} is not in the confirmed plan." for vmid in late])
    return {path: keep_copy(files, path, f"{node}/{kind}/{vmid}.conf") for vmid, kind, path in guests}


def copy_shared(files, path):
    """Copy a file that the removal changes. The name of the copy holds the start of its sha256, so each state stays."""
    source = files.at(path)
    with open(source, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    return keep_copy(files, source, f"{os.path.basename(path)}.{digest[:12]}")


def wait_until_gone(node, keep, wait):
    """Read the cluster until the node is gone and all staying nodes are online. A failed read counts as "not yet"."""
    deadline = time.monotonic() + wait
    while True:
        try:
            cluster = Cluster()
            gone = node not in cluster.listed and node not in cluster.status
            if gone and cluster.quorate and all(cluster.online(name) for name in keep):
                return
        except RefusedError:
            pass
        left = deadline - time.monotonic()
        if left <= 0:
            raise RefusedError(
                [f"{wait} seconds after the removal of {node}, the cluster is not quorate without it and complete."]
            )
        time.sleep(min(POLL_SECONDS, left))


def delete_node(node):
    """Run pvecm delnode. Its exit code decides nothing: the state of the cluster does."""
    try:
        code, out, err = run(["pvecm", "delnode", node], timeout=60)
    except subprocess.TimeoutExpired:
        code, out, err = None, "", "pvecm did not finish within 60 seconds."
    return {"node": node, "exit": code, "output": (out + err).strip()}


def apply(files, plan, remove, keep, wait):
    """Copy, remove the nodes one at a time, then their root keys, then their folders. Stop at the first surprise."""
    listed = [row["name"] for row in plan["nodes"] if row["in_node_list"]]
    folders = [row["name"] for row in plan["nodes"] if row["folder_exists"]]
    keys = any(row["root_keys"] for row in plan["nodes"])
    planned = {(row["node"], row["vmid"]) for row in plan["guests"]}
    todo = [
        "copy the files that change or go away",
        *(f"remove the node {node} from the cluster" for node in listed),
        *([f"remove the root keys of the removed nodes from {KEYS}"] if keys else []),
        *(f"remove the folder /etc/pve/nodes/{node}" for node in folders),
    ]
    done = []
    result = {"copies": [], "pvecm": []}
    try:
        for node in folders:
            result["copies"] += copy_guests(files, node, planned).values()
        shared = ["/etc/pve/corosync.conf", *([KEYS] if keys else [])]
        result["copies"] += [copy_shared(files, path) for path in shared]
        done.append(todo.pop(0))
        for node in listed:
            reasons = cluster_reasons(Cluster(), remove, keep)
            if reasons:
                raise RefusedError(reasons)
            result["pvecm"].append(delete_node(node))
            wait_until_gone(node, keep, wait)
            done.append(todo.pop(0))
        if keys:
            remove_keys(files, remove)
            done.append(todo.pop(0))
        for node in folders:
            # Copied again: a config that is new or changed since the first copy stops the run here. Only the copied
            # configs are deleted, each by name, and a guest folder is never deleted with what is in it. So a config
            # that appears after this makes an rmdir fail and is not lost.
            folder = files.folder(node)
            for path in copy_guests(files, node, planned):
                os.unlink(path)
            for _, guests in files.guest_folders(node):
                os.rmdir(guests)
            for entry in list(os.scandir(folder)):
                if entry.name in GUEST_KINDS:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path)
                else:
                    os.unlink(entry.path)
            os.rmdir(folder)
            if os.path.lexists(folder):
                raise RefusedError([f"/etc/pve/nodes/{node} is still there after its removal."])
            done.append(todo.pop(0))
    except Exception as error:
        # Whatever went wrong, the reader must learn what is done and what is not.
        reasons = error.args[0] if isinstance(error, RefusedError) else [f"{type(error).__name__}: {error}"]
        return {"stopped": " ".join(reasons), "done": done, "not_done": todo, **result}
    return {"applied": True, "done": done, "not_done": [], **result}


def read_config(text):
    """The declaration. This program deletes folders by these names, so it checks them itself."""
    try:
        config = json.loads(text)
    except ValueError:
        raise RefusedError(["The configuration is not JSON."]) from None
    if not isinstance(config, dict) or set(config) != {"remove", "keep", "guests", "confirm"}:
        raise RefusedError(["The configuration must hold exactly remove, keep, guests and confirm."])
    reasons = []
    for key in ("remove", "keep"):
        found = config[key]
        plain = isinstance(found, list) and all(isinstance(name, str) and NODE_NAME.match(name) for name in found)
        if not plain or not found:
            reasons.append(f"{key} must be a list of plain node names that is not empty.")
        elif len(set(found)) != len(found):
            reasons.append(f"{key} names a node twice.")
    if not reasons and set(config["remove"]) & set(config["keep"]):
        reasons.append(f"Nodes are in both lists: {names(set(config['remove']) & set(config['keep']))}.")
    if not isinstance(config["guests"], list) or not all(type(vmid) is int and vmid > 0 for vmid in config["guests"]):
        reasons.append("guests must be a list of whole numbers.")
    if not isinstance(config["confirm"], str):
        reasons.append("confirm must be a text.")
    if reasons:
        raise RefusedError(reasons)
    return config


def main():
    parser = argparse.ArgumentParser(description="Remove retired nodes from a Proxmox cluster.")
    parser.add_argument("mode", choices=["plan", "apply"])
    parser.add_argument("config", help="the declaration as JSON")
    parser.add_argument("--root", default="", help="a prefix for /etc/pve and /root, for tests")
    parser.add_argument("--wait", type=int, default=60, help="seconds to wait for each removal; tests shorten it")
    options = parser.parse_args()
    try:
        config = read_config(options.config)
        files = Files(options.root)
        answer = make_plan(files, config["remove"], config["keep"], config["guests"])
        if options.mode == "apply" and not answer["nothing_to_do"]:
            if config["confirm"] != answer["sha256"]:
                raise RefusedError([f"confirm does not equal the sha256 of the current plan, {answer['sha256']}."])
            answer = apply(files, answer, config["remove"], config["keep"], options.wait)
    except RefusedError as refused:
        answer = {"refused": refused.args[0]}
    except OSError as error:
        answer = {"refused": [f"A file could not be read: {error}."]}
    print(json.dumps(answer, indent=2))
    return 1 if "refused" in answer or "stopped" in answer else 0


if __name__ == "__main__":
    sys.exit(main())
