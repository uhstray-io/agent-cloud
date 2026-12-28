#!/usr/bin/env bash
# Explicit skill operations only. Never called by the read-only session hook.
set -euo pipefail
fail() { printf '%s\n' "$*" >&2; exit 1; }
branch=${1:-}
[[ -n $branch && $(git branch --show-current) == "$branch" ]] || fail 'Expected the bound branch.'
shift
key=branch.$branch
action=${1:-}
item=${2:-}
[[ $item =~ ^[A-Za-z][A-Za-z0-9_]*-[0-9]+$ ]] || fail 'Expected an item key.'

# A short critical section shared by linked worktrees, never held across Plane calls.
common=$(git rev-parse --git-common-dir)
lock=$common/plane-claim.lock
mkdir "$lock" 2>/dev/null || fail 'Claim lock busy. Stop and check for an interrupted operation.'
trap 'rmdir "$lock"' EXIT
[[ $(git branch --show-current) == "$branch" ]] || fail 'Branch changed.'
read_key() {
  local value
  if value=$(git config --local --get-all "$key.$1" && printf .); then
    value=${value%$'\n.'}
    [[ -n $value || $1 == planeItemStart ]] || fail 'Empty claim metadata.'
  else
    [[ $? == 1 ]] || fail 'Cannot read branch configuration.'
  fi
  [[ $value != *$'\n'* ]] || fail 'Ambiguous claim value.'
  printf '%s' "$value"
}
set_key() { git config --local "$key.$1" "$2"; }
clear_key() { git config --local --fixed-value --unset "$key.$1" "$2"; }
current=$(read_key planeItem)
start=$(read_key planeItemStart)
record=$(read_key planeItemLog)
now=$(date +%s)
new_segment() {
  local dir
  dir=$(mktemp -d "$lock/segment.XXXXXXXXXXXX")
  rmdir "$dir"
  set_key planeItemLog "ready:${dir##*/}"
  printf '%s %s\n' "${dir##*/}" "$start"
}

case $action in
  claim)
    [[ $# == 2 && -z $current && -z $start && -z $record ]] || fail 'Existing or incomplete claim.'
    set_key planeItem "$item"
    start=$now
    set_key planeItemStart "$start"
    new_segment
    exit 0 ;;
esac

[[ $# -ge 3 ]] || fail 'Expected a start value.'
expected=$3
matches() { [[ $current == "$item" && $start == "$expected" ]]; }
if [[ $action == adopt ]]; then
  matches || fail 'Item or start changed.'
  [[ $# == 3 && -z $record ]] || fail 'Claim already has a segment.'
  new_segment
  exit 0
fi
token=${4:-}
[[ $token =~ ^segment\.[A-Za-z0-9]+$ && $record == *:"$token" ]] || fail 'Segment changed.'

# Reserve the new start before changing either field. Only the final ready write
# publishes a new segment, so a retry never needs to recreate the previous log.
if [[ $action == resume && $# == 4 && $record == "logged:$token" ]]; then
  matches || fail 'Item or start changed.'
  record="resuming:$now:$item:$expected:$token"
  set_key planeItemLog "$record"
fi
if [[ $record == resuming:* ]]; then
  target=${record#resuming:}
  target=${target%%:*}
  [[ $# == 4 && $target =~ ^[1-9][0-9]*$ && $record == "resuming:$target:$item:$expected:$token" &&
     $current == "$item" && ( $start == "$expected" || $start == "$target" ) ]] || fail 'Resume ownership changed.'
  case $action in
    resume)
      # A failed start write must not charge the wait until retry.
      if [[ $start == "$expected" && $target != "$now" ]]; then
        target=$now
        set_key planeItemLog "resuming:$target:$item:$expected:$token"
      fi
      start=$target
      set_key planeItemStart "$start"
      new_segment
      exit 0 ;;
    close)
      # Restore the original pair before handing off to retryable cleanup.
      if [[ $start != "$expected" ]]; then
        start=$expected
        set_key planeItemStart "$start"
      fi
      record="logged:$token" ;;
    *) fail 'Finish the interrupted resume or close first.' ;;
  esac
fi

# Keep a receipt until the last unset so a retry can verify already-cleared fields.
if [[ $action == close && $# == 4 ]]; then
  receipt="closing:$item:$expected:$token"
  if [[ $record == "logged:$token" ]]; then
    matches || fail 'Item or start changed.'
    set_key planeItemLog "$receipt"
  fi
  [[ $record == "logged:$token" || $record == "$receipt" ]] || fail 'Expected a matching logged segment.'
  [[ -z $current || $current == "$item" ]] || fail 'Item changed.'
  if git config --local --get "$key.planeItemStart" >/dev/null; then
    matches || fail 'Item or start changed.'
    clear_key planeItemStart "$expected"
  else
    [[ $? == 1 ]] || fail 'Cannot verify start.'
  fi
  if [[ -n $current ]]; then clear_key planeItem "$item"; fi
  clear_key planeItemLog "$receipt"
  exit 0
fi

matches || fail 'Item or start changed.'
case $action in
  begin-log)
    [[ $record == "ready:$token" && $# == 6 ]] || fail 'Log already reserved. Reconcile it before continuing.'
    end=$5
    estimate=$6
    if [[ $start =~ ^[1-9][0-9]{0,9}$ && $end =~ ^[1-9][0-9]{0,9}$ ]] &&
        (( start <= end && end <= now )); then
      minutes=$(( (end - start + 59) / 60 ))
      if (( minutes < 1 )); then minutes=1; fi
      basis=elapsed
    elif [[ $estimate =~ ^[1-9][0-9]*$ ]]; then
      minutes=$estimate
      basis=estimate
    else
      minutes=1
      basis=floor
    fi
    set_key planeItemLog "pending:$minutes:$token"
    printf '%s %s %s\n' "$token" "$minutes" "$basis" ;;
  confirm-log|rejected-log)
    [[ $# == 4 && $record =~ ^pending:[1-9][0-9]*:segment\.[A-Za-z0-9]+$ ]] || fail 'No pending log.'
    if [[ $action == confirm-log ]]; then
      set_key planeItemLog "logged:$token"
    else
      set_key planeItemLog "ready:$token"
    fi ;;
  *) fail 'Expected claim, adopt, begin-log, confirm-log, rejected-log, resume or close.' ;;
esac
