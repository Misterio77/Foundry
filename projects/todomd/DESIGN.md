# todomd design

This document records the implemented model and its invariants. User-facing
configuration and syntax belong in [README.md](README.md); future work belongs
in [ROADMAP.md](ROADMAP.md).

## Model

`todomd` is a transactional Markdown editor over vdir VTODO files:

```text
ICS files ──▶ repository state ──▶ view projection ──▶ Markdown
    ▲                                                    │
    └──────────── validate, reconcile, plan, apply ◀─────┘
```

The repository state is semantic and deterministic. A resolved view controls
only grouping and ordering during projection. Parsed Markdown is compared with
the rendered baseline and freshly loaded ICS state before any write.

A **task tree** is a root followed by all descendants. A **view** contains an
ordered sequence of grouping keys and an ordered sequence of sorting keys. A
**group** is the tuple of root values selected by those grouping keys.

## Invariants

1. ICS is the source of truth; Markdown is a private, session-scoped editing
   surface.
2. Identity markers, not position or summary text, identify existing tasks.
3. Explicit task fields override grouping headings. Headings supply only fields
   omitted from roots.
4. Descendants inherit their root's list; parent and child can never cross list
   boundaries.
5. A tree is indivisible for top-level grouping and ordering. Descendant fields
   do not select groups.
6. Ordering alone is presentational. It never enters a change plan.
7. View changes on a clean document do not write ICS or run hooks.
8. Equal repository state, view, and clock snapshot produce byte-identical Markdown.
9. Writes preserve source data outside the planned semantic change.

## Repository state

Each selected list has a stable display name and an ordered set of parsed
VTODOs. A semantic task contains its UID, summary, completion state, parent,
priority bucket, sorted categories, and optional start and due values. A
separate source snapshot maps lists and tasks to source files and hashes.
Parsed task order retains the read-only manual ranking used for projection and
source-side change detection.

The reader discovers collections, validates list identity, parses one primary
VTODO per file, resolves parent relationships, and builds a forest. Empty or
dangling relationships render as roots. Cycles are rejected. Tasks without a
summary, and their descendant subtrees, are unrepresentable and reported rather
than exposed as destructive Markdown omissions.

Repository loading does not apply a view. Its sequence remains useful for the
read-only `manual` sorting key and for detecting source-side order changes.

## Views

### Resolution

Resolution precedence is:

1. explicit `--group-by`, `--no-group`, or `--sort-by` fields;
2. `--view NAME`;
3. configured `default_view`, which defaults to the name `default`.

The built-in `default` exists only when no views are configured. Otherwise the
startup name must resolve to a configured view, even when `--view` is supplied.

The resolved `View`, not merely its name, is stored in live metadata so an open
session remains reproducible after configuration changes.

Validation rejects unknown keys, duplicate keys, unknown view names, and an
empty sorting sequence. Grouping may be empty and cannot exceed Markdown's
six heading levels.

### Projection

Grouping keys are `list`, `completed`, `deferred`, `priority`, `due`,
`due-window`, `start`, and `categories`. They are evaluated on roots from left
to right. The resulting tuple orders groups before `sort_by` is considered.

Natural group order is:

| Key | Order |
|---|---|
| `list` | selected-list order |
| `completed` | incomplete, completed |
| `deferred` | current, deferred |
| `priority` | high, medium, low, none |
| `due`, `start` | ascending, missing last |
| `due-window` | Overdue, Today, Tomorrow, Next 7 days, Later, No due date |
| `categories` | complete sorted set, empty last |

Category sets form one group value; projection never duplicates a task into
several groups. Missing fields receive explicit labels such as `No due date`.

Sorting keys are `list`, `completed`, `completed-at`, `created-at`, `modified-at`,
`deferred`, `manual`, `due`, `due-window`, `smart`, `start`, `priority`,
`summary`, and `description`. The `-at` keys sort UTC `COMPLETED`, `CREATED`, and
`LAST-MODIFIED` timestamps respectively, newest first, missing or invalid last.
Sorting is view-wide. Every sibling set is sorted recursively, every parent
remains before its descendants, and task identity is the final stable tie-breaker.

`deferred` and `due-window` share one local clock snapshot per projection for
both grouping and sorting. A task is `Deferred` if its date-only start is after
today or its timed start is strictly after now. All other tasks, including those
without a start, are `Current` and come first.

`due-window` compares local calendar dates, not elapsed hours. `Overdue` means
before today. `Next 7 days` covers days 2 through 7 inclusive, after `Tomorrow`.
Dates within a window compare equal, leaving ties to subsequent keys.

Dates sort by local calendar date. On one date, specific times sort
chronologically before the all-day value. Missing dates sort last. List sorting
uses selected-list order; priority is high to none. Summaries and descriptions
compare case-insensitively. Missing descriptions sort last. `smart` treats
all-day deadlines as end-of-day and advances the resulting local due time by
just under two days per priority step. Undated tasks sort last by priority.

The default view groups by list and sorts by completion, priority, then summary.

### Nested groups

Heading depth matches grouping-key position. For:

```toml
group_by = ["due", "list", "priority"]
```

```markdown
# 2026-09-22

## Magalu

### High priority

- [ ] Executar CR <!--t1-->
```

The root receives all three omitted fields from its heading path. Moving it to a
different valid heading edits the corresponding field. Trees remain intact even
when descendants carry different due dates, priorities, or categories.

## Markdown

### Grammar

A task line has a checkbox, unordered leading fields, a summary, and an optional
trailing session identity:

```markdown
- [ ] @Postgrad -2026-09-12 +"2026-09-07 09:00" !!! [Research, "Quick Win"] Write paper <!--t1-->
```

Canonical field order is list, due, start, priority, categories, summary, then
identity. Parsing accepts fields in any order.

- `@name` is singular list membership and is legal only on roots.
- `-value` and `+value` are due and start.
- `!`, `!!`, and `!!!` are priority buckets.
- `[a, b]` is the complete category set.
- Two spaces are one hierarchy level.
- Contiguous `> text` lines immediately below a task, one level deeper, form
  its `DESCRIPTION`. A bare `>` represents an empty line. These lines precede
  any children and their contents are never parsed as task syntax.
- `<!--tN-->` at the end is a session identity.

Marker values use doubled-quote escaping. A summary is quoted only when its
start could be parsed as syntax, edge whitespace must survive, or its end looks
like an identity marker. Other HTML comments remain summary text.

The parser rejects malformed tasks, duplicate fields or identities, skipped
indentation levels, duplicate categories, unknown identities, cross-list
parenting, and empty or multiline summaries.

### Heading authority

For each root, authority is:

1. explicit task marker;
2. corresponding grouping heading;
3. the sole selected list, for list membership only; then
4. the field's empty/default value where legal.

Active list, due, start, priority, and category groupings omit that root marker
from canonical Markdown. The parser restores it from the heading path. A
single-list document also omits root list markers because membership is
unambiguous; multi-list documents without list grouping require `@list`.
An explicit conflicting marker wins and causes the task to move to its canonical
group after save.

Completion, deferral, and due-window headings are display-only. The checkbox
controls completion. Only `start` and `due` headings supply dates and hide the
corresponding markers. Descendants never inherit heading fields; they retain
their own markers and inherit only list membership from the parent.

Grouping labels are strict parse tokens:

- lists must name selected lists;
- priority, completion, deferral, and due-window labels must match canonical labels;
- dates must parse as date input or use their canonical missing label; and
- categories must use canonical bracket syntax or `No categories`.

A root must have a complete heading path for the active grouping. Headings
deeper than the configured grouping depth are decorative and ignored. Headings
do not reset task indentation.

### Dates

Date-only and datetime values remain distinct. Datetimes are normalized to an
instant and rendered in local time; source UTC or `TZID` values retain their raw
representation when unchanged. Canonical Markdown omits seconds, but equality
logic preserves hidden source precision.

When one side of a start/due pair is a date and the other a datetime, the date is
promoted to local midnight before writing. Changed pairs must satisfy start ≤
due. Fractional seconds are rejected because RFC 5545 DATE-TIME cannot represent
them.

### Friendly date inlay hints

Canonical Markdown remains absolute. The LSP supplies optional inlay hints after
start/due grouping headings and inline `+`/`-` markers, using the same date
formatter for both, with labels wrapped in parentheses. Quoted markers place
hints inside the closing quote. Hints are presentation only: they are not saved,
copied as Markdown, parsed, or used for reconciliation. Editors control their visibility
and highlighting.

Labels use yesterday/today/tomorrow, nearby weekdays (with `last` for past
weekdays), and weekday/month/day farther away, including the year outside the
current year. Exact daypart times receive names (morning 09:00, noon 12:00,
afternoon 15:00, evening 18:00, night 20:00, midnight 00:00); other times retain
HH:MM. Date-only values never acquire a time. Today at 20:00 reads `tonight`.
Natural-language input remains available and normalizes on save; `night` and
`tonight` both denote 20:00.

Hints follow the current buffer and active grouping, not stale task state.
Only actual date fields are annotated, never date-shaped summaries, lists, or
categories. Malformed fields are skipped without failing the request. Positions
and requested ranges use LSP UTF-16 coordinates. Each request uses one local
clock snapshot; clients supporting inlay-hint refresh are asked to refresh
periodically so an idle buffer can cross midnight without becoming dirty.
Clients without refresh support get current labels on their next request.

### Syntax highlighting

The `tree-sitter/` grammar provides optional field-level highlighting for task
documents without changing their Markdown representation. It distinguishes list,
start, due, priority, category, checkbox, heading, and trailing identity syntax.
Once a summary starts, field-shaped text is ordinary prose. Quoted values use
todomd's doubled-quote escaping, not Markdown or shell escaping.

This is a presentation grammar, not a second validator: the Rust parser remains
authoritative for valid dates, selected lists, grouping semantics, and edits.
Headings have generic heading styling because their meaning depends on the
session's active view. Field colors are theme scopes, not dynamic per-list RGB
values. Helix uses a separate `todomd` language for session task files so regular
Markdown highlighting is unaffected; its LSP language ID remains `markdown`.
The parser is generated during the Nix build, which runs Tree-sitter's corpus
and highlighting tests, rather than committing generated C sources.

## Reconciliation

Manual `session apply` and LSP saves use the same reconciliation and transaction
engine. Three semantic states participate in each operation:

- **baseline:** what the accepted Markdown was rendered from;
- **Markdown:** the parsed editor buffer; and
- **current ICS:** sources reread immediately before planning.

The result is:

| Markdown changed | ICS changed | Result |
|---|---|---|
| no | no | no change |
| no | yes | inbound refresh |
| yes | no | outgoing plan |
| yes | yes | conflict |

Comparison ignores view order and heading layout after headings have supplied
their semantic root fields. It preserves untouched source details such as exact
priority values, seconds, timezone representation, and unrelated properties.

A plan contains creates, updates, and deletes over semantic tasks. New tasks use
draft references so children can target parents created in the same
transaction. Retained children must remain attached to another retained or new
parent.

## Applying changes

Before writing, todomd verifies selected-list identity, membership, and source
hashes. Each operation is rechecked immediately before execution. Writes use
private temporary files and atomic rename; originals and the serialized plan
are retained in a numbered transaction directory.

If an operation fails, already-applied operations receive a hash-guarded
best-effort rollback. Multi-file updates cannot be truly atomic, so transaction
artifacts remain available for manual recovery after interruption.

Patching changes only exposed fields. It preserves unchanged descriptions, alarms,
unrelated `RELATED-TO` forms, extension properties, nested components, and raw
unchanged categories and dates. Parent edits write
`RELATED-TO;RELTYPE=PARENT`. `SEQUENCE` advances for changed existing VTODOs.

## Sessions and LSP

A session stores:

- selected lists, scope, resolved configuration, and active view;
- semantic baseline and identity manifest;
- accepted canonical Markdown;
- recovery state for tasks outside the active rendering scope; and
- numbered transaction artifacts.

The explicit `session create`, `session apply`, and `session close` commands
expose this lifecycle without requiring an editor or LSP. Manual and live modes
use the same creation primitive and accepted-state renderer; their adapters only
differ in whether canonical Markdown replaces `tasks.md` directly or is sent as
an LSP workspace edit. Creation prints the session directory. Apply reconciles
once, atomically advances the accepted artifacts and canonical `tasks.md`, and
always keeps the session reusable. Close refuses byte-dirty Markdown unless
`--force` is given. Apply, close, and an attached language server hold the same
exclusive session lock.

The language server attaches only to recognized private sessions. It validates
while typing and reconciles on save. Successful outgoing changes and inbound ICS
changes return a versioned whole-document workspace edit. Invalid input and
conflicts leave both sources untouched and produce diagnostics.

Selected list directories are watched. Completed tasks from an active-scope
session remain visible after an outgoing completion so they can be reopened.
Closing preserves the session; unapplied contents are copied to
`unaccepted.md`.

`todomd.changeView` requires a clean accepted buffer. It renders the same
baseline with another resolved view, atomically updates session artifacts, and
requests a workspace edit without entering reconciliation. Clients supporting
`window/showMessageRequest` receive a picker; method-not-found falls back to the
next configured view.

The optional `after_apply` hook runs only after a successful outgoing
transaction. In live mode it is queued after the editor accepts the canonical
workspace edit. Each attached session has a background worker that runs queued
hooks serially, without holding the document mutex or keeping the save handler
pending. Typing, later saves, and inbound source reconciliation remain responsive
while a hook runs. Closing a document lets already queued hooks drain while the
server remains running. Hook failure is reported but cannot roll back source
changes that already succeeded or prevent later queued hooks from running.

## Scripting boundary

`todomd show` shares repository loading, scope, and projection with editing but
creates no session and runs no hooks. It emits semantic task objects in projected
order, never heading objects. `session apply` provides a scriptable Markdown
write boundary; there is no direct JSON mutation API.
