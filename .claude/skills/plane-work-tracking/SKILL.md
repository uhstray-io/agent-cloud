---
name: plane-work-tracking
description: Use when starting, picking up, finishing, or switching Plane work items in a repo that has a Plane project; when new work is discovered mid-task and must be tracked; when a session needs to know which Plane module its worktree works on; or when setting up Plane work tracking for Codex or Claude Code. Not for driving an open PR to merge — use pr-shepherd for that.
---

# Plane work tracking

Plane is where work is tracked. GitHub issue and pull request behavior depends on each project's
integration settings and conventions. A session works
**one Plane work item at a time** and leaves each item complete and current before it touches the
next. Nothing is backfilled in bulk: an item is brought up to standard when a session works it.

Conventions for humans (why each rule exists) are in `README.md` beside this file. Read it only
when a teammate asks why a convention exists.

## Setup (once per machine)

Run when asked to "set up Plane work tracking". Show every change before writing it.

- [ ] Check the active host for a connected Plane server using `codex mcp list` or `claude mcp list`. If not, stop: the Plane MCP server must be added first.
- [ ] `member me` (Plane MCP) returns your user. Never hard-code a member id; resolve it per session.
- [ ] Resolve the active personal instructions file (Codex `$CODEX_HOME/AGENTS.md`, default `~/.codex/AGENTS.md`, respecting an active `AGENTS.override.md`; Claude Code `~/.claude/CLAUDE.md` or its configured equivalent). Back it up if present, then add the block below between its own markers. Replace an
      existing copy of the block; never touch the rest of the file. Show the diff, write on approval.
- [ ] Set `HUHHB_PLANE=1` or use the existing marker `~/.claude/plane-tracking.on` to enable
      an installed SessionStart hook. Neither opt-in installs a hook. With `--agents claude`,
      only Claude receives the hook. Codex has no hook from that installation.
- [ ] On a host without a reminder, verify `branch=$(git branch --show-current)` is nonempty.
      Read each binding and claim field with `git config --local --get "branch.$branch.$field"`
      for `planeProject`, `planeModule`, `planeItem`, `planeItemStart` and `planeItemLog`.
      Check the log field even if the item is absent. Reconcile any receipt before claiming.

```markdown
# >>> PLANE WORK TRACKING (BEGIN — delete this whole block to revert) >>>
In a repo with a Plane project, track work with the plane-work-tracking skill: load it before
claiming, creating or finishing a Plane work item. One item at a time; close an item out before
touching the next. Create new work as Plane work items, not GitHub issues. Every PR title carries
exactly one bracketed Plane identifier, e.g. `feat(scope): update the guide [EXAMPLE-123]`; mention
other items without brackets, e.g. `EXAMPLE-456`. A brief to any agent that may open a PR includes
that identifier.
# <<< PLANE WORK TRACKING (END) <<<
```

## The worktree binding

A worktree works one Plane **module**. The binding lives in git config on the branch (never committed):

| Key | Value |
|---|---|
| `branch.<b>.planeProject` | project UUID (`project list`, match `identifier`) |
| `branch.<b>.planeModule` | module UUID |
| `branch.<b>.planeItem` | claimed item identifier, e.g. `EXAMPLE-123` |
| `branch.<b>.planeItemStart` | epoch seconds of the claim (`date +%s`) |

The helper also maintains `branch.<b>.planeItemLog`, a phase and unique segment ID. Run it
explicitly with Bash from the bound worktree. In the examples, `track` means
`bash "$skill_dir/scripts/claim.sh" "$branch"`, where `skill_dir` is the directory containing
this skill and `branch` is the expected branch saved at selection. Quote each argument.
Check for `git config --fixed-value` support before claiming. All sessions must use this helper for claim
changes. It takes a short lock in the common Git directory and never calls Plane. On failure,
stop before any further writes. If the lock persists, have the owner verify no operation is
active and reconcile the claim before removing a stale lock.

Unbound branch: propose a module and confirm with the user before recording it.
In a repo synced from OpenSpec, the module is the OpenSpec change (module name = change
directory name). Elsewhere,
one module per feature or plan phase — create it only after the user confirms the name.

## The per-item loop

Copy this checklist for every item.

- [ ] **Pick.** Open items of the bound module (`module list_workitems`). First those with no
      unresolved `blocked_by` relation (`workitem_relation list`), then OpenSpec task-number order
      (`1.2` before `1.10`). Read `get_pql_reference` before writing a PQL filter. If every open
      item is blocked, stop and ask the user — never start a blocked item.
- [ ] **Claim.** Run `track claim "$item"` **before** changing Plane. Save the returned segment
      ID and start seconds. Only the winner may use `workitem manage_assignee` to add `member me`
      and `workitem update` to set **In Progress**. If either fails, retain the reservation and
      read back the item before continuing. Never overwrite a busy or partial claim.
- [ ] **Conform this item** (this item only — never sweep the module):
  - priority from the rubric below — never leave `none`;
  - exactly one **type** label and one or more **area** labels (`workitem manage_label`);
  - module membership (`module manage_workitems`) and milestone membership (`milestone manage_workitems`);
  - dependencies: `blocked_by`/`blocking` via `relation_type`; related work via the custom
    definitions *Relates to* / *Implements* / *Duplicate* (`list_definitions` for ids).
- [ ] **Work.** New work found mid-item becomes a **sub-item**: `workitem create` with `parent` = the
      current item, same module and milestone, conformed like any item. If the parent's release has
      already shipped, propose the next open milestone and get the owner's confirmation **before**
      `workitem create`, even when that milestone already exists. This holds **even when the
      new work is outside the current item's scope**: `parent` records where the work was found, not
      that the parent owns it, and the parent's close-out does not wait for it. Never a GitHub issue, and
      never a new line in OpenSpec `tasks.md` — the sync reads only the default branch and would
      create a duplicate later. Edit `tasks.md` only when the plan's scope itself changes.
- [ ] **PR.** Title `type(scope): summary [EXAMPLE-123]` — the brackets link the PR and may move the
      item's state under the project's configured PR mapping. Other items: bare `EXAMPLE-456` (link only).
- [ ] **Close out** before claiming anything else, and before any branch or worktree cleanup
      (`git branch -d` deletes the binding and the start time):
  1. Log the segment once as described below, using `date +%s` for the end of active work.
  2. Post the outcome with `workitem_comment`. Check existing links and the project's integration
     before adding a missing PR link with `workitem_link`.
  3. Leave state changes to a confirmed active PR mapping. Otherwise follow the project's manual
     state process, including for PRs with a bracketed item ID. Ask the maintainer if uncertain.
  4. Update relations the work changed (unblocked items, newly found dependencies).
  5. Read back: `workitem retrieve` (assignee, priority, labels, parent), `module list_workitems`
     and `milestone list_workitems` contain it, `workitem_relation list`, `work_log list`.
     Fix anything missing and read back again.
  6. Run `track close "$item" "$start" "$segment"` only after read-back. It checks ownership
     under the lock and clears the start before the item. Never unset claim fields by hand.

### Logging and interrupted claims

Keep the original branch, item, start and segment for every step. Read the branch-local
`planeItemLog` before retrying. If ownership changed, stop. Check existing outcome comments
and links before redoing close-out.

- **Ready** (`ready:<segment>`). List the item's work logs first. With no matching entry or
  earlier uncertain attempt, run `track begin-log "$item" "$start" "$segment" "$end" "$estimate"`.
  Pass epoch seconds and the item's time estimate in whole minutes (convert hours, never points),
  using an empty string for each unavailable value. Only a successful reservation permits **one**
  `work_log create`. Use the returned minutes as `duration`. Include the returned segment ID and
  time basis in the one-line `description`.
- **Pending** (`pending:<minutes>:<segment>`). The reservation persists even after a timeout. Read back
  `work_log list` across all pages. With exactly one matching entry for the item, member,
  segment and duration, run `track confirm-log "$item" "$start" "$segment"`. On an ambiguous
  result or missing evidence, keep the claim and stop for reconciliation. An empty list alone
  never permits a retry. Only after a definitive rejection with no write and a verified empty
  match may you run `track rejected-log "$item" "$start" "$segment"` and start again.
- **Logged** (`logged:<segment>`). Skip creation even if a later step failed. Finish close-out
  or run `track resume "$item" "$start" "$segment"` to start fresh work. Save its new segment
  and start. Never log the previous interval a second time.
- **Resuming** (`resuming:<new-start>:<item>:<start>:<segment>`). Confirm the original owner
  and logged interval. Retry `track resume "$item" "$start" "$segment"` with the **original**
  values. A retry uses the retry time if the original start remains and preserves a new start
  already written. To finish instead, complete outcome and
  read-back and run `track close` with the same original arguments. Never log again or edit
  the start by hand. If the new `ready` record was written but the output was lost, read the
  new segment and start from the verified branch before continuing. Stop on any mismatch.
- **Closing** (`closing:<item>:<start>:<segment>`). If cleanup was interrupted, verify the
  original owner and completed read-back. Repeat only the identical `track close` command
  using the recorded values, even if the start or item has already been cleared. Never
  recreate a log or start a new claim to repair cleanup. Stop if the remaining fields differ.

**Resuming another session.** First confirm the previous owner has stopped and reconcile
the branch and existing logs. Never infer ownership from the signed-in user. For an older or
interrupted claim with no segment, use `track adopt "$item" "$start"` only after confirming
no log was sent. Pass the exact stored start, or an empty string if absent. If prior logging
is possible, stop for reconciliation. Do not reset the start before logging the earlier segment.

Use the later available time from `git log -1 --format=%ct` and the newest modification of
uncommitted or untracked files listed by `git status --porcelain`. Never count idle time up to
now. A missing, malformed or future start or end, or an end before the start, uses the time
estimate or a one-minute floor. Name the actual basis (commit, file, estimate or floor) in
the log. Never ask the user to reconstruct the duration.

## GitHub issues

Plane is the only tracker for new work: **never add the `github` label** to a Plane item, so no
GitHub issue is created from Plane. The other direction is label-gated too. The package default is
the **`plane`** label, but confirm the project's GitHub-to-Plane mapping in its approved integration
documentation and private configuration before acting. When you meet one open GitHub issue that has
no Plane item (filed by a teammate or a bot, or named in a PR):

1. Check the project's configured import label and label-creation policy. If they confirm the
   package default and the label is missing, follow that policy to create it; otherwise ask the
   project maintainer which configured label to use.
2. Add the configured label to that issue only, following the project's approved process.
3. Find the new item (`workitem search` with the issue title). If it has not appeared after a
   minute, tell the user: the repo's issue sync may not be configured.
4. Conform it like any item. Never bulk-label the backlog.

## Rubrics

| Priority | When |
|---|---|
| `urgent` | production down, security issue, data loss |
| `high` | blocks another open item, or on the milestone's critical path |
| `medium` | planned work in the current milestone (default) |
| `low` | nice to have, or belongs to a later milestone |

**Type labels**: choose one from the project's approved set. Examples include `bug`, `enhancement`
and `documentation`. **Area labels**: use the project's approved area-label names, as
recorded in its labels and private configuration. Follow the local creation process for a missing
label; propose a brand-new area label to the user first. Do not rename labels used as integration keys.

**Milestone = release.** Title is the exact tag the work ships in; `-dev.N` prereleases are not
milestones. No milestone fits → propose the next version from the project's latest release tag and
**ask before creating it**. Use the project's documented version rule to work out the tag before
naming the milestone. If the final release tag changes, move the item to the milestone named after
that tag (remove, then add, then read back); never rename a milestone that other items share.

## Gotchas

- `module`/`milestone manage_workitems` return `null` on success and there is no module or
  milestone field on `workitem update` — membership is only provable with `list_workitems`.
- An item holds one milestone, and adding it to a second one does not move it. A move is: `milestone manage_workitems` `remove_ids` on the old milestone, then `add_ids` on the new one, then `list_workitems` on both.
- Before moving many items, list them first, subtract what has already shipped, and move only the remainder. Read each move back.
- For a Plane write another session or a subagent made, run your own independent read before you rely on it or repeat it. A worker's read-back, or its account of how a tool behaves, is a claim, not verification.
- If Plane Releases are unavailable in the project's workspace, follow its documented practice for using milestones as releases.
- If time tracking is disabled, keep the claim and ask a project administrator to enable it.
  Follow the pending-log rule before retrying. Never skip the log.
- The OpenSpec sync owns which items and modules exist (keyed by `external_id`); Plane owns state,
  assignees, labels and edits. Never delete or rename a synced item or renumber a task.
- Git stores `planeItem` keys lowercased; `git config --get` matches them case-insensitively.
- A relation's direction is not documented: after `workitem_relation create`, `list` it and
  confirm it reads the way you meant; fix by deleting with the same `is_dependency` kind.

## Red flags — stop

| Thought | Reality |
|---|---|
| "I'll log the time at the end of the day" | The start is in git config only until the branch is cleaned up. Log at close-out. |
| "The PR is open, I'll set the item to In Review/Done" | Check for an active state mapping first. Follow the manual process if none applies. |
| "Quick follow-up, I'll open a GitHub issue" | New work is a Plane sub-item with `parent` set. |
| "I'll tag it `github` so the team sees it on GitHub" | Plane is the only tracker for new work. No `github` label. |
| "It's not part of this item, so no parent" | Found while working this item → sub-item of it. Scope doesn't change that. |
| "While I'm here, let me fix every item in the module" | One item at a time. Conform only the item you claimed. |
| "No milestone fits, I'll create v0.16.0" | Propose and ask. Release scope is the owner's call. |
| "The worker said it moved the items, so they're moved" | Read them back yourself. A worker's report is a claim. |
| "The update call succeeded, so it's set" | `manage_workitems` returns nothing. Read back. |
