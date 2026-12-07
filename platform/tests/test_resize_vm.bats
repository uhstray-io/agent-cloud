#!/usr/bin/env bats
# Structural tests for resize-vm.yml — the composable VM-resize playbook.
#
# The safety properties are the point of this playbook, so they are what these
# tests pin: disk growth only, opt-in reboots, idempotent writes, and specs read
# from the declared vm-specs file rather than invented at launch time.
#
# Grep asserts, plus checks that run lifted expressions through ansible-playbook on localhost.
# No Proxmox calls.
# Run: bats platform/tests/test_resize_vm.bats

load assert_helpers

setup() {
  REPO_ROOT=$(git rev-parse --show-toplevel)
  PB="$REPO_ROOT/platform/playbooks/resize-vm.yml"
  TPL="$REPO_ROOT/platform/semaphore/templates.yml"
}

# render_launch <play-vars-json>: lifts the launch expressions (_vmid, _node, _want_*) from the
# resize play's own vars, runs them with _svc empty and the given overrides, and prints the five
# rendered values joined by "|". The expressions are read from the parsed playbook, not pasted.
render_launch() {
  python3 -B - "$PB" "$1" "$BATS_TEST_TMPDIR/launch.yml" "$BATS_TEST_DIRNAME" <<'PY'
import json, sys, yaml
from pathlib import Path
pb, over, out, here = sys.argv[1:5]
sys.path.insert(0, here)
import playbook_yaml
play, = (p for p in playbook_yaml.plays(Path(pb)) if "_want_cores" in (p.get("vars") or {}))
keys = ("_vmid", "_node", "_want_cores", "_want_memory", "_want_disk_gb")
vars_ = {"_svc": {}, **{k: play["vars"][k] for k in keys}, **json.loads(over)}
msg = "LAUNCH " + "|".join("{{ " + k + " }}" for k in keys)
yaml.safe_dump([{"hosts": "localhost", "connection": "local", "gather_facts": False,
                 "vars": vars_, "tasks": [{"ansible.builtin.debug": {"msg": msg}}]}],
               open(out, "w", encoding="utf-8"))
PY
  ansible-playbook -i localhost, "$BATS_TEST_TMPDIR/launch.yml" > "$BATS_TEST_TMPDIR/launch.out" 2>&1 || return 1
  sed -n 's/.*"msg": "LAUNCH \([^"]*\)".*/\1/p' "$BATS_TEST_TMPDIR/launch.out"
}

@test "resize-vm: exists and runs from localhost against the Proxmox API" {
  [ -f "$PB" ]
  grep -qE '^\s+hosts: localhost' "$PB"
  grep -qE 'PVEAPIToken=' "$PB"
}

@test "resize-vm: sources the Proxmox token from OpenBao, never a literal" {
  grep -qE "secret/data/services/proxmox" "$PB"
  grep -qE 'community\.hashi_vault\.hashi_vault' "$PB"
  # No token value committed.
  ! grep -qiE 'api_token:\s*[A-Za-z0-9-]{12}' "$PB"
}

@test "resize-vm: desired state comes from the declared vm-specs file" {
  # The whole design point: converge to what is written down, so the next person
  # can read the intended size instead of guessing from a launch log.
  grep -qE "proxmox/vm-specs\.yml" "$PB"
  grep -qE '_want_cores:.*_svc\.cores' "$PB"
  grep -qE '_want_memory:.*_svc\.memory' "$PB"
  grep -qE '_want_disk_gb:.*_svc\.disk' "$PB"
}

@test "resize-vm: launch overrides exist but do not require a spec entry" {
  command -v ansible-playbook >/dev/null 2>&1 || skip "ansible-playbook not available"
  # With no overrides and no spec entry, every launch value renders empty.
  [ "$(render_launch '{}')" = "||||" ]
  # Each override reaches its value, and a VM drivable by vmid alone needs no vm-specs entry.
  [ "$(render_launch '{"resize_cores":4,"resize_memory":2048,"resize_disk":"40G","target_vmid":123,"target_node":"n1"}')" = "123|n1|4|2048|40" ]
}

@test "resize-vm: REFUSES to shrink a disk" {
  # Proxmox cannot shrink without data loss, so this must be an assert that
  # fails the run — not a warning, and not an attempt.
  grep -qE 'Refuse to shrink the disk' "$PB"
  grep -qE 'ansible\.builtin\.assert' "$PB"
  grep -qE '\(_want_disk_gb \| int\) >= \(_have_disk_gb' "$PB"
}

@test "resize-vm: disk grow passes an INCREMENT so re-runs are no-ops" {
  # Proxmox's resize endpoint takes +NG. Passing the absolute target would add
  # the full size again on every run.
  grep -qE 'size: "\+\{\{ \(_want_disk_gb \| int\) - \(_have_disk_gb \| int\) \}\}G"' "$PB"
  grep -qE '\(_want_disk_gb \| int\) > \(_have_disk_gb \| int\)' "$PB"
}

@test "resize-vm: reboots are opt-in and default to off" {
  grep -qE '_allow_reboot: "\{\{ allow_reboot \| default\(false\)' "$PB"
  # The whole stop/start sequence lives in ONE block gated on the flag, so
  # asserting the block's `when:` carries it is stronger than counting
  # occurrences (the earlier version counted four per-task gates and broke when
  # the tasks were consolidated into the block — a stale test, not a regression).
  run bash -c "awk '/Restart the guest so cores\/memory take effect/{f=1} f&&/block:/{exit} f' '$PB' | grep -c '_allow_reboot | bool'"
  [ "$output" -ge 1 ]
  # And no stop/start task may sit OUTSIDE that block.
  run bash -c "awk '/^    - name: /{inblock=0} /Restart the guest so cores\/memory take effect/{inblock=1} !inblock&&/status\/(shutdown|start)/' '$PB' | grep -c 'status/'"
  [ "$output" = "0" ]
}

@test "resize-vm: a pending change is REPORTED when not rebooting" {
  # Silently leaving cores/memory staged would look like success while the guest
  # still runs on the old size.
  grep -qE 'Report a pending change that needs a reboot' "$PB"
  grep -qE 'not \(_allow_reboot \| bool\)' "$PB"
}

@test "resize-vm: config writes only happen when something actually differs" {
  grep -qE '_cfg_changes' "$PB"
  grep -qE 'when: _cfg_changes \| length > 0' "$PB"
}

@test "resize-vm: waits for the guest to stop before starting it again" {
  # Issuing start against a still-stopping guest is how a resize turns into a
  # wedged VM.
  grep -qE 'Wait for the guest to stop' "$PB"
  grep -qE "until: \(_stop_wait\.json\.data\.status \| default\(''\)\) == 'stopped'" "$PB"
  grep -qE 'Wait for the guest to be running again' "$PB"
}

@test "resize-vm: verifies by re-reading the config, not by assuming" {
  grep -qE 'Re-read the config to confirm' "$PB"
  grep -qE '_cfg_after' "$PB"
}

@test "resize-vm: reports the diff before any write" {
  # A run with allow_reboot unset is meant to be a safe preview, which only
  # works if the diff is printed before the first PUT.
  assert_precedes "$PB" 'Current vs desired' 'Apply cores/memory/agent to the VM config'
}

@test "resize-vm: warns that a grown disk still needs the guest filesystem extended" {
  # Proxmox grows the block device only; forgetting this is why a resize
  # "worked" and the guest still reports the old free space.
  grep -qiE 'resize2fs|growpart|FILESYSTEM extended' "$PB"
}

@test "resize-vm: Semaphore template exists with a service survey var" {
  grep -qE '^  - name: Resize VM$' "$TPL"
  run bash -c "awk '/^  - name: Resize VM\$/,/^  - name: [^R]/' '$TPL' | grep -c 'target_service'"
  [ "$output" -ge 1 ]
}

@test "resize-vm: reboot survey var defaults to false" {
  python3 - "$TPL" <<'PY2'
import sys, yaml
tpl, = (t for t in yaml.safe_load(open(sys.argv[1], encoding="utf-8"))["templates"] if t["name"] == "Resize VM")
var, = (v for v in tpl["survey_vars"] if v["name"] == "allow_reboot")
assert var.get("default_value") == "false", var
PY2
}

@test "resize-vm: requires HTTPS for the Proxmox API" {
  # The PVE token is sent on every request; cleartext would leak it.
  grep -qE 'Require HTTPS for the Proxmox API' "$PB"
  grep -qE "_pve_host is match\('\^https://'\)" "$PB"
}

@test "resize-vm: a failed restart cannot leave the guest powered off" {
  # Without the rescue, a shutdown-wait timeout fails the play between
  # "shutdown issued" and "start issued" — turning a resize into an outage.
  grep -qE '^\s+block:' "$PB"
  grep -qE '^\s+rescue:' "$PB"
  grep -qE 'Recovery: bring a stopped guest back up' "$PB"
  # And it must only start a guest that is genuinely stopped.
  # (a `when:` line, or an item of a `when:` list once check mode joined it)
  grep -qE "(when: |- )\(_rescue_state\.json\.data\.status \| default\(''\)\) == 'stopped'" "$PB"
}

@test "resize-vm: certificate verification is an inventory knob, not hardcoded" {
  # Turning verification on should be a one-line inventory change once the PVE
  # CA reaches the runner, not a code edit.
  grep -qE 'validate_certs: "\{\{ proxmox_validate_certs \| default\(false\) \| bool \}\}"' "$PB"
}

@test "resize-vm: disk size parsing cannot raise on a non-match" {
  # regex_search WITH a capture group calls .group() on None and raises, so a
  # trailing `| default(0)` never runs. This failed on the first real run.
  refute_grep -qE "regex_search\('size=\(\[0-9\]\+\)G'" "$PB"
  grep -qE "regex_replace\('\^\.\*size=" "$PB"
}

@test "resize-vm: an unparseable disk size refuses instead of assuming zero" {
  # If _have_disk_gb silently became 0, the grow delta (want - have) would be the
  # FULL declared size — a 32G disk grown by another 32G — and the shrink guard
  # (want >= have) would pass. Only whole-GB sizes are understood; anything else
  # must refuse.
  grep -qE '_disk_parsed' "$PB"
  grep -qE 'Refuse a requested disk change that cannot be made safely' "$PB"
}

@test "resize-vm: a requested disk change never silently no-ops" {
  # Gating the refusal on a device having been DETECTED meant that with no
  # device, the refusal skipped, the shrink guard skipped, the grow skipped, and
  # the run reported "Config unchanged" while ignoring the requested size.
  grep -qE 'Refuse a requested disk change that cannot be made safely' "$PB"
  # Gated only on a size being requested — not on detection succeeding.
  local refuse
  refuse=$(task_block "$PB" 'Refuse a requested disk change')
  [ "$(grep -c 'when: (_want_disk_gb | string | length) > 0' <<<"$refuse")" = "1" ]
  # And it asserts BOTH failure modes.
  [ "$(grep -cE '^ +- \(_disk_device \| trim \| length\) > 0$|^ +- _disk_parsed' <<<"$refuse")" -ge 2 ]
}

@test "resize-vm: the restart decision compares RUNNING state, not this run's diff" {
  # "did this run change the config" hides itself: a run without allow_reboot
  # writes config and leaves the guest; a LATER run with allow_reboot then sees no
  # delta, skips the restart, and reports converged — while the guest still runs
  # the old allocation. Measured: config memory=8192, guest maxmem=4096, reported
  # as "already matched the declared spec".
  #
  # Scoped to the RESTART TASK, not the whole file: an unscoped grep passes even
  # if _needs_restart is removed from the restart gate and only survives in a
  # report line.
  grep -qE 'Decide whether the guest needs a restart to pick up its config' "$PB"
  run bash -c "awk '/Restart the guest so cores\/memory take effect/{f=1} f&&/^ +block:/{exit} f' '$PB' | grep -c '_needs_restart | bool'"
  [ "$output" = "1" ]
  # ...and that gate must NOT be the this-run-diff condition.
  run bash -c "awk '/Restart the guest so cores\/memory take effect/{f=1} f&&/^ +block:/{exit} f' '$PB' | grep -c '_cfg_changes'"
  [ "$output" = "0" ]
}

@test "resize-vm: maxmem is converted from bytes in the assignment itself" {
  # status/current reports maxmem in BYTES; comparing it to an MB value without
  # conversion makes every run think a restart is due. Match the conversion in
  # the ASSIGNMENT — 1048576 surviving only in a comment would pass otherwise.
  run bash -c "grep -E '_running_memory:' '$PB' | grep -c 'maxmem'"
  [ "$output" = "1" ]
  run bash -c "grep -E '_running_memory:' '$PB' | grep -c '1048576'"
  [ "$output" = "1" ]
}

@test "resize-vm: core comparison multiplies by sockets" {
  # status/current.cpus is TOTAL vCPUs; config `cores` is per-socket. On a
  # 2-socket VM cores=2 runs as cpus=4, so a direct comparison would restart the
  # guest on every run forever. vmid 215 is single-socket, which is why the naive
  # version looked correct — right by coincidence.
  grep -qE '_sockets:.*sockets \| default\(1\)' "$PB"
  run bash -c "grep -c '(_want_cores | int) \* (_sockets | int)' '$PB'"
  [ "$output" = "1" ]
}

@test "resize-vm: unrequested dimensions report their configured value" {
  # _want_* hold EMPTY STRINGS when a dimension is not requested, and Jinja's
  # default() substitutes only for UNDEFINED — so `_want_cores | default(...)`
  # rendered nothing. A memory-only change reported `cores=`.
  #
  # Scoped to the pending-report task, and asserting BOTH fallbacks positively:
  # an earlier version checked cores positively but memory only by the ABSENCE of
  # the broken form, so memory could still render empty and this test would pass.
  refute_grep -qE '_want_cores \| default\(_have_cores\)' "$PB"
  refute_grep -qE '_want_memory \| default\(_have_memory\)' "$PB"
  run bash -c "awk '/Report a pending change that needs a reboot/{f=1} f&&/^    - name: \"Restart/{exit} f' '$PB' | grep -c '_want_cores if (_want_cores | string | length > 0) else _have_cores'"
  [ "$output" = "1" ]
  run bash -c "awk '/Report a pending change that needs a reboot/{f=1} f&&/^    - name: \"Restart/{exit} f' '$PB' | grep -c '_want_memory if (_want_memory | string | length > 0) else _have_memory'"
  [ "$output" = "1" ]
}
