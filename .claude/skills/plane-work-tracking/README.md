# Plane work tracking

## 1. What this is

Plane is a project tracker. This guide describes the `plane-work-tracking` package's workflow for agents and operators working in a repository connected to a Plane project: which fields an item carries, how labels, modules and milestones are handled, how items move through states, and how time is logged. Integrations and naming conventions vary by project, so check that project's approved labels and private configuration before applying project-specific values. The `plane-work-tracking` skill holds the step-by-step runbook (`SKILL.md`, beside this file). This README is the reference for the conventions and their rationale.

## 2. Setup

1. Install the `plane-work-tracking` package using the Hub manager.
2. In your agent, invoke `plane-work-tracking` and ask it to set up Plane work tracking. It shows each change for your approval, then does two things:
   - It writes a block into the selected agent’s personal instructions, between BEGIN and END markers, so every session knows the convention. The block also repeats the PR-title rule from section 9, so agents that open pull requests without loading the skill still follow it.
   - The session hook stays silent until the marker `~/.claude/plane-tracking.on` exists or the environment variable `HUHHB_PLANE` is set to `1`, `true`, `on` or `yes`.
3. Check that the Plane connection works. Run `codex mcp list` or `claude mcp list` and confirm that `plane` shows as connected.

The full setup steps are in the Setup section of [SKILL.md](SKILL.md).

## 3. Core rules

- **Work one item at a time.** Claim one work item, finish it or close it out, and only then claim the next one.
- **Update the item before you move on.** Close-out is part of the work. The time log, the outcome comment and the state come before any other item.
- **Create new work items in Plane.** If the project imports GitHub issues, the configured integration determines which issues reach Plane (section 9).
- **Pull requests are still created on GitHub.** Plane follows them once they are open.
- **No bulk backfill.** Existing items are conformed to this convention when a session touches them. Nobody sweeps the backlog in one pass.
- **Priority is never `none` on an item a session touches.** See section 6.

## 4. Every work item carries

| Field | What to set | Where it is described |
|---|---|---|
| Assignee | The person doing the work. When Claude Code claims an item, it assigns the Plane user it is signed in as. | Section 3 |
| Priority | One of the four levels in the rubric. Never `none`. | Section 6 |
| Type label | Exactly one type label from the project's approved set. | Section 5 |
| Area label | One or more area labels from the project's approved set. | Section 5 |
| Module | The module the work belongs to, using the project's convention. | Section 7 |
| Milestone | The release tag for the work. | Section 8 |
| Relations | Dependencies and links to other items. | Section 12 |
| Parent | Set only on a sub-item created for work found mid-item. | Section 11 |
| Time log | Elapsed minutes logged when the session leaves the item. | Section 10 |

## 5. Labels

Labels come in two layers.

**Type labels** say what kind of change an item is. Every item gets exactly one. The names below are generic examples; use the project's approved type-label names.

| Label | Use it for |
|---|---|
| `bug` | Something is broken or does not behave as designed. |
| `enhancement` | A new feature or an improvement to existing behaviour. |
| `documentation` | Documentation changes only. |
| `refactor` | Restructuring code without changing its behaviour. |
| `chore` | Maintenance that is neither a feature nor a fix. |
| `test` | Adding or fixing tests only. |
| `ci` | Changes to continuous integration. |
| `security` | A security fix or hardening change. |
| `dependencies` | Updating a dependency. |

Use the project's approved type-label set. The names above are generic examples; check the project's current labels and private configuration for the exact available names and any creation process. If a needed label is missing, follow that project's documented policy or ask its maintainer before creating one.

**Area labels** say which product or area an item belongs to. An item can carry more than one. Use the connected project's approved area labels; do not assume they match another repository's labels or an external tracker.

| Placeholder | Meaning | Where it comes from |
|---|---|---|
| `<project-key>` | A stand-in for the key used by a connected Plane project in project-specific examples. | The selected project's settings or approved private configuration. |
| `<area-label>` | A stand-in for an area label available to that project. | The project's approved labels and private configuration. |

Propose a new area label to the project owner and get confirmation before creating it. Follow the project's naming and integration rules, since labels may be used by other workflows.

## 6. Priority rubric

| Priority | Meaning |
|---|---|
| `urgent` | Production is down, or there is a security or data-loss problem. |
| `high` | The item blocks another open item (it has `blocking` relations), or it sits on the milestone's critical path. |
| `medium` | The default for planned work in the current milestone. |
| `low` | Nice to have, or planned for a later milestone. |

`none` is never left on an item that a session touches.

## 7. Modules and worktrees

**Modules.** Module meaning and creation depend on the project. Where a project's sync creates modules from OpenSpec changes, use the synced module rather than creating a duplicate by hand. Otherwise, follow the project's module convention and get the required confirmation before creating one.

**Binding a worktree to a module.** Each worktree works on one module. The binding lives in git config on the worktree's branch, so it travels with the worktree and is never committed:

```sh
git config branch.<branch>.planeProject <project-id>
git config branch.<branch>.planeModule <module-id>
```

On a host where it is installed and enabled, the session hook reads these keys at session start and tells the session which module the branch is bound to. If the branch has no module, the hook says so, and the session asks which module to use before it claims any tracked work. The session then records the answer with the two commands above.

**Working through a module.** Open items in the bound module are picked in this order, adapted to the project's planning convention:

1. Items with no open `blocked_by` relation come first.
2. Among those, use the project's task order; for OpenSpec tasks, compare task numbers numerically.
3. If every open item is blocked, the session stops and asks. It never starts a blocked item.

A branch holds one claim at a time. Use the skill's `scripts/claim.sh` helper for all claim changes. It reserves the branch under a short Git-directory lock before the session changes the assignee or state. All writers must follow that protocol. If a reservation exists, verify the earlier session has stopped and reconcile its work before continuing. A shared Plane account does not identify a session.

Before you write a filter for Plane, check the query syntax with the `get_pql_reference` tool of the Plane MCP server.

## 8. Milestones are releases

- A milestone's title is the exact release tag the work ships in.
- Its `target_date` is the planned cut date for that release.
- Prereleases tagged with a `-dev.N` suffix are not milestones.
- Use the project's current release tags and version rule. When no existing milestone fits the work, propose the next version and get the repository owner's confirmation before creating it.

## 9. Lifecycle and GitHub mapping

**Pickup.** Claiming an item moves it to In Progress.

**After a pull request opens, Plane may own the state.** Where configured, the GitHub integration moves the item as the pull request moves. Do not fight an active mapping by setting the state back by hand. For example, a project may use this pull request mapping.

| GitHub pull request state | Plane state |
|---|---|
| Draft Open | Backlog |
| Open | Todo |
| Review Requested | In Progress |
| Ready to Merge | In Progress |
| Merged | Done |
| Closed | Cancelled |

The same project may use this issue mapping.

| GitHub issue state | Plane state |
|---|---|
| Open | Todo |
| Closed | Done |

**Issue sync is label-gated in both directions** ([Plane GitHub integration documentation](https://docs.plane.so/integrations/github)):

- **Plane to GitHub:** The package never adds the `github` label to Plane items, so it does not create GitHub issues from Plane.
- **GitHub to Plane:** The package default uses the `plane` label for an individual issue import. Verify that label and mapping in the project's approved integration documentation and private configuration first; use the project's documented label if it differs. Handle one qualifying issue at a time and conform its Plane item like any other. Never label or import a backlog in bulk.

Mappings are project-specific. Treat the tables above as examples, not as a record of any project's configuration. Check the project's approved integration documentation and private configuration; if the mapping is not documented, ask a project administrator.

**Pull request titles.** Where the project uses Plane's documented reference format, a pull request title carries exactly one work item ID in square brackets at the end of the summary. For example, `feat(scope): update the guide [EXAMPLE-123]`. A bracketed ID links the item and may trigger the configured state mapping. A bare ID, such as `EXAMPLE-456` with no brackets, only creates a link. Other related items appear as bare IDs in the body. Check the project's approved pull request convention and Plane's [reference formats](https://docs.plane.so/integrations/github#reference-formats).

**Close-out states.** Leave state changes to a confirmed active PR mapping. Otherwise follow the project's manual state process, even when a pull request names the item.

## 10. Time tracking

The skill records wall-clock seconds locally and logs whole minutes in Plane. Each work interval has a unique segment ID. The helper records a pending attempt before the session sends the log with that ID. The session verifies the entry in Plane before marking it logged. A later failure in commenting or cleanup does not authorize another log. If the outcome is uncertain, preserve the claim and reconcile it. If tracking is disabled, ask the project administrator to enable it.

For an interrupted session, use the later available time from its last branch commit and the newest uncommitted or untracked change. Skip idle time. If either endpoint is missing, invalid or in the future, or the end precedes the start, use the item's time estimate in minutes or hours, or one minute without a time estimate. Record the basis. Confirm the earlier segment before restarting the clock or finishing close-out. See the runbook's logging and interrupted claims section for exact commands.

## 11. New work found mid-item

When work turns up in the middle of an item, create a sub-item for it:

1. Choose its milestone. It is normally the parent's milestone. If the parent's release has already shipped, propose the next open release milestone and get the owner's confirmation before creating anything, even when that milestone already exists.
2. Create the work item in Plane, with its parent set to the item you are working on.
3. Give it the parent's module and the milestone from step 1.
4. Conform it like any other item: priority, type and area labels, relations.

Where the project syncs OpenSpec tasks, edit the change's `tasks.md` only when the plan's scope changes. Follow the project's documented sync source and avoid adding a duplicate task for work already represented as a sub-item.

## 12. Relations

Use relations to record dependencies and links between items.

| Relation | Use it when |
|---|---|
| `blocked_by` | This item cannot start until the other item is done. |
| `blocking` | The other item cannot start until this item is done. |
| Relates to | The items are connected, with no ordering between them. |
| Implements | This item carries out the work described by the other item. |
| Duplicate | The same work already exists under another item. |

Dependencies use `blocked_by` and `blocking`. The `high` priority in section 6 is set from `blocking` relations. Plane's documentation does not make the direction of `blocked_by` entirely clear. Check it on the first relation you create. If Plane shows the relation the other way round, correct this section.

## 13. Close-out checklist

Before you move to any other item, and before any branch or worktree cleanup, work through this list.

- [ ] Verify one log for the segment, including its ID and time basis.
- [ ] Comment on the item with the outcome and the pull request link.
- [ ] Verify which state changes automation owns. Follow the project's manual process for the rest.
- [ ] Bring the relations up to date.
- [ ] Read the item back and check every field in section 4.
- [ ] Use the helper to close only the matching branch, item, start and segment after read-back.

Run this checklist before any branch or worktree cleanup. `git branch -d` deletes the branch's `branch.<b>.*` config, start time included, so close-out must come first.

A missing reminder does not prove that cleanup finished. The hook stops reporting an open claim once the item is cleared, even if the final receipt remains. Before claiming, set `branch` to the verified, nonempty output of `git branch --show-current`. Before deletion, set `branch` to the name of the branch being deleted. In either case, run `git config --local --get "branch.$branch.planeItemLog"`. If a receipt remains, finish close-out on the original branch before deleting it.

If only `closing:<item>:<start>:<segment>` remains, verify the original owner, log and completed read-back. Retry the identical `track close "$item" "$start" "$segment"` from [the runbook](SKILL.md) with the original values. Never create another log or clear the receipt by hand. If the common Git directory still contains `plane-claim.lock`, stop until the owner confirms no operation is active and reconciles the claim before removing a stale lock.

## 14. Opting out

1. Delete the marker file `~/.claude/plane-tracking.on`, if you enabled tracking with it. The hook stays silent when both opt-ins are off.
2. Unset `HUHHB_PLANE` if you set it.
3. Remove the block between the BEGIN and END markers from the personal instructions file updated during setup.
4. Keep outstanding claims intact. Once the helper has closed the last claim, you may remove the branch’s project and module bindings. The hook ignores them while it is off.

The package hook source is `hooks/plane-binding.sh`.
