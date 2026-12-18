# todomd

Edit vdir-backed VTODO lists as Markdown. `todomd` renders selected lists into a
private document, opens an editor, and applies each valid save to the source
`.ics` files through an LSP-backed live session.

The `.ics` files remain the source of truth. `todomd` does not speak CalDAV; an
optional hook can start a syncer after writes.

```console
$ todomd                  # edit every list
$ todomd edit Postgrad    # edit selected lists
$ todomd show             # print active tasks as JSON
$ todomd show --completed # include completed and cancelled tasks
```

Tasks can be created, renamed, nested, scheduled, prioritized, categorized,
completed, reopened, moved between lists, and deleted. Unexposed iCalendar data
such as alarms is preserved.

## Install

```console
$ nix run github:Misterio77/Foundry#todomd -- edit Postgrad
$ nix run .#todomd -- edit Postgrad
```

The Nix package includes Bash, Fish, and Zsh completions. Press Tab after
`edit`, `show`, or `session create` to complete list names. Completions read
the configured calendar roots, honor `--config`, and skip lists already selected.

## Configure

`todomd` reads `$XDG_CONFIG_HOME/todomd/config.toml`, falling back to
`~/.config/todomd/config.toml`. `--config <PATH>` overrides it.

```toml
calendar_roots = ["~/Calendars/personal"]
default_view = "default"

[views.default]
group_by = ["list"]
sort_by = ["completed", "priority", "summary"]

[views.agenda]
group_by = ["due"]
sort_by = ["completed", "completed-at", "priority", "list", "summary"]

[views.focus]
group_by = ["deferred", "due-window"]
sort_by = ["completed", "completed-at", "smart", "list", "summary"]

[views.flat]
group_by = []
sort_by = ["due", "priority", "list", "summary"]

[hooks]
after_apply = ["systemctl", "--user", "start", "vdirsyncer-calendar_personal.service"]
```

Each `calendar_roots` entry contains vdir collection directories with `.ics`
files and a `displayname` file. Paths support `~`.

With no views configured, `todomd` provides a built-in `default` view. Once you
configure any views, only those names are available. Set `default_view` to one
of them or define `[views.default]` to use it at startup.

A view combines up to six `group_by` keys (one per Markdown heading level) and
one or more `sort_by` keys, in order:

| Purpose | Keys |
|---|---|
| Grouping | `list`, `completed`, `deferred`, `priority`, `due`, `due-window`, `start`, `categories` |
| Sorting | `list`, `completed`, `completed-at`, `created-at`, `modified-at`, `deferred`, `manual`, `due`, `due-window`, `smart`, `start`, `priority`, `summary`, `description` |

The built-in default groups by list and sorts unfinished tasks first, then by
priority and summary. Lists follow selected-list order. Missing dates and
manual ranks sort last; a specific time sorts before the all-day value on the
same date. `--sort-by description,summary` sorts descriptions case-insensitively,
puts tasks without a description last, and breaks ties by summary. Task identity
is the final deterministic tie-breaker. `manual` reads `X-APPLE-SORT-ORDER`, but
Markdown reordering does not write it. `smart` moves each due date forward in
sort order by just under two days per step up in priority. Undated tasks come
last, highest priority first; add `summary` to break ties by title.

`deferred` puts **Current** tasks before **Deferred** tasks. Only tasks with a
future start are deferred. A task becomes current at local midnight on its start
date or at its exact start time. Tasks without a start are always current.
Use `sort_by = ["deferred", "smart"]` to put deferred tasks last within each group.

`due-window` groups or sorts by local calendar day: **Overdue**, **Today**,
**Tomorrow**, **Next 7 days** (2–7 days from today), **Later**, **No due date**.
A task due this morning stays under **Today** until midnight. The example `focus`
view uses `smart` to rank tasks within each window.

`todomd show --completed --no-group --sort-by completed-at,summary` shows the
most recently completed tasks first across lists. Use `completed,completed-at`
to keep unfinished tasks first. `created-at` and `modified-at` likewise sort
newest first, using iCalendar `CREATED` and `LAST-MODIFIED`. All three timestamp
keys put tasks with missing or invalid timestamps last.

`after_apply` runs after a successful source transaction and, in live mode, after
the editor accepts the canonical document update. Live hooks run in a per-session
background queue: edits, saves, and inbound source updates continue while a hook
runs, but hooks do not overlap. Failure is reported through LSP without rolling
back the already-applied transaction or stopping later queued hooks.

## Commands

| Command or option | Effect |
|---|---|
| `todomd` | Edit every discovered list. |
| `todomd edit [LISTS]...` | Edit selected lists, or every list. |
| `todomd show [LISTS]...` | Print tasks as JSON. |
| `todomd session create [LISTS]...` | Create a reusable manual session. |
| `todomd session apply <SESSION>` | Apply and canonicalize a manual session. |
| `todomd session close [--force] <SESSION>` | Remove a session. |
| `todomd lsp` | Run the language server. |
| `--config <PATH>` | Use another configuration file. |
| `--completed` | Include completed and cancelled trees. |
| `--view <NAME>` | Select a named view. |
| `--group-by <KEYS>` | Override grouping with comma-separated keys. |
| `--no-group` | Render without group headings. |
| `--sort-by <KEYS>` | Override sorting with comma-separated keys. |
| `--no-hooks` | Skip `after_apply` for this edit session. |

Explicit grouping and sorting overrides take precedence over `--view`, then the
configured default. Naming lists selects and orders them; use `todomd edit show`
to edit a list literally named `show`.

## Edit Markdown

The default view looks like this:

```markdown
# Postgrad

- [ ] -2026-09-12 +"2026-09-07 09:00" !!! [Research] Paper <!--t1-->
  > Include the reviewer's example in section 3.
  - [ ] -2026-09-11 ! ["Quick Win"] Read related work <!--t3-->

# Personal

- [ ] Buy milk <!--t2-->
```

To edit a description, put `> text` lines directly below the task, indented
one level (two spaces) further than its checkbox. A bare `>` marks a blank
paragraph line. Quoted text is literal, even if it looks like a checkbox or
identity. Delete the whole block to clear the description.

Task fields are:

| Syntax | Meaning |
|---|---|
| `[ ]` / `[x]` | Active or completed |
| `@Postgrad` | List, on roots when not supplied by grouping |
| `-2026-09-12` | Due date or time |
| `+"2026-09-07 09:00"` | Start date or time |
| `!`, `!!`, `!!!` | Low, medium, or high priority |
| `[Research, "Quick Win"]` | Complete category set |
| `<!--t1-->` | Session-local task identity |

Leading fields may appear in any order; canonical rendering restores list,
due, start, priority, categories, then summary. Quote marker values containing
spaces by doubling embedded quotes. Quote a summary when it begins with syntax
(`!`, `+`, `-`, `@`, `[`, or `"`), has edge whitespace, or ends with an
identity-shaped comment.

Common edits:

| Edit | Result |
|---|---|
| Change summary or field markers | Update task fields. |
| Change `[ ]` to `[x]`, or back | Complete or reopen; use `--completed` to load old completed tasks. |
| Add an identity-free task | Create a VTODO, already completed if marked `[x]`. |
| Delete a task line | Delete that VTODO. |
| Indent by two spaces | Make it a child of the preceding task. |
| Reindent or unindent | Reparent or detach it. |
| Move a root beneath another grouping heading | Change the field supplied by that heading. |
| Add an explicit root marker | Override a conflicting heading. |
| Reorder lines within one group | No semantic change. |

Removing an identity marker means delete the old task and create a new one.
Only trailing comments exactly shaped like `<!--tN-->` are identities; other
HTML comments belong to the summary.

### Group headings are editable

Grouping headings supply omitted fields to roots. For example:

```toml
group_by = ["due", "list", "priority"]
```

```markdown
# 2026-09-22

## Magalu

### High priority

- [ ] Executar CR <!--t1-->
```

The root inherits due date `2026-09-22`, list `Magalu`, and high priority.
Moving it beneath another valid heading changes that field. A conflicting
explicit marker such as `@Personal`, `-2026-09-23`, or `!` wins and causes the
task to regroup after save.

Only roots inherit headings because groups describe whole trees. Descendants
retain their own markers and always inherit their parent's list. Completion is
always controlled by `[ ]` / `[x]`. Unknown list names, malformed dates or
category sets, and invalid fixed labels are rejected.

`deferred` and `due-window` headings are display-only. In the example `focus`
view, edit `+` and `-` markers to change dates. In `agenda`, the exact `due`
heading supplies the due date, so moving a root to a different date reschedules it.

With no grouping, roots render every field explicitly except an unambiguous
list: when the session contains exactly one list, roots omit `@list` and new
roots inherit that list automatically. Multi-list sessions still require either
an explicit `@list` or a list grouping heading. When grouped by due, start,
priority, or categories, roots omit that corresponding marker. Missing values
use headings such as `No due date` and `No categories`.

A vdir `color` file containing `#RRGGBB` is exposed through LSP for list-group
headings. Helix 25.07 and newer can show the color inline.

### Trees and dates

A root and all descendants stay together for grouping and top-level ordering.
Sibling sets are sorted recursively; parents always precede descendants.
Category grouping uses the complete set as one value rather than duplicating a
task into several groups.

Indentation writes `RELATED-TO;RELTYPE=PARENT`. Descendants cannot carry
`@list`; moving a root moves its whole tree. Dangling source relationships
render as roots, while cycles abort loading.

A bare `HH:MM` means today in local time, even if that time has passed.
`-14:30` and `-"today 14:30"` set the same due time. Use `+` for a start time,
for example `+"tomorrow 09:15"`.

Dates also accept `YYYY-MM-DD`, local datetimes, ISO/RFC 3339 timestamps, and English
expressions such as `friday`, `tomorrow morning`, `tomorrow night`, `yesterday`,
`1 week ago`, and `in 2 days`. Dayparts are midnight (00:00), morning (09:00),
noon (12:00), afternoon (15:00), evening (18:00), and night/tonight (20:00).
`friday` means the upcoming Friday (including today); `next friday` means Friday
of next week, and `last friday` the preceding Friday. Hour/minute offsets such
as `in 2 hours` and `30 minutes ago` retain their time.
Datetimes render as `"YYYY-MM-DD HH:MM"` in local time. Relative expressions
resolve when the document is read. A date paired with a datetime is promoted to
local midnight; due must not precede start.

Canonical Markdown hides seconds without rewriting unchanged source precision
or timezone representation. Fractional seconds are unsupported by RFC 5545
DATE-TIME and are rejected.

## Editor-independent sessions

The explicit session lifecycle works without an editor integration or LSP:

```console
$ session=$(todomd session create Postgrad Personal)
$ hx "$session/tasks.md"
$ todomd session apply "$session"
$ todomd session close "$session"
```

`create` accepts the same list, scope, view, and `--no-hooks` options as `edit`.
It persists the resolved configuration and prints only the session directory to
stdout; warnings go to stderr.

`apply` parses `tasks.md`, rereads ICS, and uses the same reconciliation,
conflict detection, transaction, rollback, and hook machinery as live editing.
It then rewrites `tasks.md` canonically, advances the session baseline, and
keeps the session available for another edit/apply cycle. An ICS-only change is
accepted as an inbound refresh. Errors and conflicts preserve the session.

`close` removes a session only when `tasks.md` matches `accepted.md`, preventing
accidental loss of unapplied edits. `--force` discards them intentionally.
Apply, close, and live LSP access are protected by an exclusive session lock.

## Live editing

`todomd edit` requires the editor to attach `todomd lsp` as a Markdown language
server. It fails rather than silently discarding edits if attachment does not
happen within ten seconds.

Helix configuration:

```toml
[language-server.todomd]
command = "todomd"
args = ["lsp"]

[[language]]
name = "markdown"
language-servers = ["marksman", "todomd"]
```

The optional grammar in `tree-sitter/` adds field-level syntax highlighting.
The Foundry Helix configuration installs its compiled parser and queries, and
selects the `todomd` language for `session-*/tasks.md` files (or `.todomd` files).
Use `:set-language todomd` to select it manually. It retains the `markdown` LSP
language ID; task files are still Markdown, and ordinary `.md` files keep their
usual highlighting.

The theme can independently style `label.todomd.list`,
`string.special.todomd.start`, `constant.numeric.todomd.due`,
`attribute.todomd.priority.{low,medium,high}`, `type.todomd.categories`, and
`comment.todomd.identity`. These are fixed field colors, not per-list colors.
Headings retain heading styling; friendly date hints remain separate inlay hints.

Each valid save applies its semantic transaction and replaces the buffer with
canonical Markdown. Invalid buffers receive line diagnostics. Source-side ICS
changes refresh a clean buffer; simultaneous Markdown and ICS changes produce a
conflict instead of overwriting either side. Tasks completed during an active
session remain visible so they can be reopened.

`todomd.changeView` switches the open session's view without touching ICS or
running hooks. Supporting clients show a picker; clients such as Helix that do
not implement `window/showMessageRequest` cycle to the next view. The buffer
must match its last accepted canonical text.

Optional LSP inlay hints annotate due/start headings and inline `+`/`-` markers
with friendly labels such as `(tonight)`, `(tomorrow morning)`, or `(last friday)`.
The actual Markdown stays absolute; hints do not change deadlines or saved
text. Supporting clients receive periodic refresh requests so labels can roll
over at midnight. In Helix, enable them with:

```toml
[editor.lsp]
display-inlay-hints = true
```

Helix shows an LSP spinner by default. To display progress text too:

```toml
[editor.lsp]
display-progress-messages = true
```

## Scripting

`todomd show` is read-only: it creates no session, opens no editor, and runs no
hooks. Tasks follow the active view's group and tree order, but JSON contains no
heading objects.

```console
$ todomd show Personal
[
  {
    "list": "Personal",
    "uid": "f29e1dbd-b8b4-4327-89c2-608898269a01",
    "summary": "Buy milk",
    "description": null,
    "completed": false,
    "priority": "medium",
    "categories": ["Errands"],
    "start": "2026-09-07 09:00",
    "due": "2026-09-12",
    "parent_uid": null,
    "file": "/home/gabriel/Calendars/personal/Personal/groceries.ics"
  }
]
```

Use `file` to locate a VTODO; vdir filenames are not derived from UIDs.
`session apply` is the scriptable write boundary, but it consumes session
Markdown rather than JSON patches. For unsupported fields, edit the `.ics`,
increment `SEQUENCE`, and run the syncer.

## Safety and recovery

- Active-root trees are shown unless `--completed` is given. Completed subtasks
  stay visible, but traversal stops below them.
- Source identity, membership, and SHA-256 hashes are checked before and during
  writes. Concurrent source changes become inbound refreshes or conflicts.
- Writes use temporary files and atomic rename. Originals are backed up, and a
  partial failure triggers a hash-guarded best-effort rollback.
- Patches preserve unexposed properties, nested components, and unchanged raw
  representations. Priority is written only when its displayed level changes.
- A multi-file update cannot be truly atomic; retained sessions, plans, and
  backups support manual recovery after a crash.

Sessions live under `$XDG_RUNTIME_DIR/todomd/`, or a private temporary directory:

| Artifact | Contents |
|---|---|
| `.todomd-session`, `.lock` | Session marker and exclusive lifecycle lock. |
| `tasks.md` | Edited Markdown. |
| `baseline.json` | Rendered task state. |
| `manifest.json` | Session identity to VTODO UID mapping. |
| `accepted.md` | Last accepted canonical document. |
| `live.json` | Resolved config, lists, scope, and active view. |
| `unaccepted.md` | Unapplied contents retained on close. |
| `transactions/0001/` | Plan, staged files, and backups. |

## Limitations

- Active tasks only unless `--completed` is given.
- Tasks without summaries are reported but not rendered.
- Editable fields are summary, hierarchy, list, completion, priority,
  categories, start, and due.
- One primary VTODO per `.ics` file.
- Empty lists do not appear in `show`.
- Live editing requires versioned LSP workspace edits.
- No CalDAV, vdir lock, direct JSON writes, or automatic crash recovery.

See [DESIGN.md](DESIGN.md) for invariants and internals, and
[ROADMAP.md](ROADMAP.md) for planned work.
