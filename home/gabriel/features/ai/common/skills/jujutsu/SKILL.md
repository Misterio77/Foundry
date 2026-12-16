---
name: jujutsu
description: "Run `jj root` alone first. If it succeeds, read this skill before any other VCS command or edit. Never run raw Git (even status or remote) in a jj repo. Required for history, stack review, workspaces, bookmarks, pushes and recovery."
---

# Jujutsu

Use only `jj`, never raw Git, even in colocated repos. Stay non-interactive: supply `-m`, no editors, `-i`, `jj resolve` or `jj diffedit`. Check unfamiliar syntax with `jj help <command> [subcommand]` or `jj help -k revsets`.

## Before editing or changing history

```bash
jj root
jj status
jj log -r 'ancestors(@, 3) | children(@)'
jj show
```

`@` is a commit, not a staging area. Most commands snapshot pending edits. Check ownership first:

- Empty, undescribed and unclaimed, or clearly yours to continue: use the ordinary workflow.
- Another writer, unrelated edits, a reserved description **even if empty**, or uncertain ownership: use `jjw` below. **Never `jj new` in their checkout**: it redirects their next edit.
- Conflicts: stop unless resolving them or starting from a known clean base.

Before rewrites, inspect affected diffs and graph, state what moves where, and target explicit change IDs (stable across rewrites). After mutations check `jj status`, `jj log` and relevant `jj show`/`jj diff`. Check bookmarks and `jj log -r 'conflicts()'` after rewrites; success doesn't guarantee a clean result.

## Ordinary edits: describe first, finish with `jj new`

Run `jj describe -m '<description>'` before editing. Keep one logical change in `@`. Test and review `jj show`. If checks fail, report the failure and leave the described change active.

**Do not report success with the edit still in `@`.** After checks and review pass, run:

```bash
jj new && jj status && jj show @-
```

Verify empty undescribed `@` and completed work in `@-`. If explicitly requested, `jj commit -m '<description>'` replaces describe + new.

## Shared checkout: isolate, then deliver

**Finish in the original checkout with the other writer still on their change.** If unsafe, leave an inspectable sibling; report why, the task ID and `jjw <name>`.

1. Record original path, owner's change ID and single clean parent. Coordinate if the base is unclear or you depend on their work. Never squash, restore, abandon or redescribe their change.
2. Run `jjw -C` to create a retained sibling. Before editing, give the user the actual inspection command: `jjw <name>` from the original checkout, substituting the printed path's basename.
3. Preflight the sibling, confirm the parent, `jj describe` and record the task change ID. Use absolute edit paths and `cd` there in each shell call. Test and review, then **run `jj new` in the sibling only**. Verify empty `@` and completed `jj show @-` before returning.
4. **Return to the original. Integrate clearly unrelated changes without asking**, even if `@` changed hands. Recheck status, graph, bookmarks, workspaces and full diffs of your task, current `@` and intervening changes. **Stop if any touched the same file**, even on different lines. Stop on dependencies, conflicts, unclear lineage, prohibited rewrites or impact on other workspaces or bookmarks. Require a mutable single-parent leaf at `@` and only your empty child above the task.

   ```bash
   jj show @- && jj show @
   ```

   Copy full hexadecimal **Commit IDs**, never Change IDs: `@-` is `<base-hash>`, `@` is `<owner-hash>`.
5. **Before removal, align the task with the reviewed base** (no-op if already aligned). In the sibling:

   ```bash
   jj rebase -s <task-id> -o <base-hash> && jj status && jj show @-
   ```

   If rebased, check conflicts, rerun tests and repeat step 4. Never rebase onto the active owner.
6. Verify the sibling's name, path, empty child and no needed files. Remove it before rebasing to avoid a stale workspace. Respect the session lock; `jjw -R` integrates without the guard. From the original:

   ```bash
   test -n "$(jj log -G -r '<owner-hash> & @ & visible_heads() & children(parents(<task-id>))' -T commit_id)" || exit 1
   flock -n "<workspace-path>" jj workspace remove <name> || {
     echo 'STOP: leave the workspace for inspection; do not rebase or retry' >&2
     exit 1
   }
   ```

   Never retry without `flock`. On failure, report the sibling and stop.
7. Insert before the latest reviewed owner, even if empty:

   ```bash
   jj rebase -r <task-id> -B '<owner-hash> & @ & visible_heads()'
   ```

   If rejected, stop and re-inspect; never retry with bare `@`. The task survives removal. Verify owner's ID, description and latest diff at `@`, task at `@-`, no conflicts or leftover workspace. Leave their `@` active.

## Stack cleanup and splits

Inspect nearby mutable changes with `jj show` before recommending cleanup. Match assertions to the actual diff:

- **Test asserts behavior introduced by the feature → recommend squashing the test into the feature.** Reverting the feature alone would break the test.
- Test covers unchanged behavior → keep it separate, even in the same file.

Group dependent fixes and docs likewise; keep independently revertible work separate.

Before squashing, check `jj workspace list` for descendants of the destination and coordinate with active writers; afterward, run `jj workspace update-stale` in any workspace the squash left stale.

Give source → destination short IDs (`change_id.short()`), current descriptions, rationale, proposed message and confirm nothing moved. Only after approval of that exact plan, repeat preflight, review full diffs and mutability, then use:

```bash
jj squash --from '<source1> | <source2>' --into <destination> -m '<combined description>'
jj describe -r <change-id> -m '<new description>'  # description only
```

For splits, `jj-hunk-tool hunks -r <revision>` then `jj-hunk-tool split <hunk-id>... -r <revision> -m '<first description>'`. Ranges like `<id>:1-3,7-9` work. It also supports `patch`, `restore`, `squash` and `absorb`. For simple fixups check what's left in `@` after `jj absorb`.

For overlapping edits that need an intermediate state, isolate the combined work first. Snapshot with `jj status`, edit to A only, review and `jj commit -m '<A>'`. Find the combined **commit hash** in `jj evolog -r @-` and verify with `jj show <hash>`. Use `jj restore --from <hash> path/to/file`, review B and commit it separately.

## Bookmarks and push

Bookmarks follow rewrites, not new children. Verify targets before moving or using them. Only an explicit **push** authorizes pushing, not “ship” or a PR request. Never move or push `main` or the default branch unless explicitly named. Push one bookmark, never bare or `--all`:

```bash
jj status
jj bookmark list --all
jj log -r '<bookmark> | present(<bookmark>@origin)' --no-graph
jj show <bookmark>
jj git push -b <bookmark>
```

## Recovery

- Edit conflict markers directly, then check status and conflicts.
- Unexpected mutation: stop. Inspect `jj op log` and `jj --at-op=<id> log`. Prefer `jj op revert <id>` to invert one operation. `jj op restore <id>` discards later operations; avoid implicit `jj undo`.
- Stale workspace: run `jj workspace update-stale` there and inspect for divergence.
