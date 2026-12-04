---
name: gchat
description: Read, search, and send Google Chat messages by driving chat.google.com with agent-browser. Use when asked to check Google Chat, find a message or discussion in a space/DM, summarise a conversation, or post a message to a Google Chat space.
---

# Google Chat

`gchat` drives the signed-in `chat.google.com` web app through `agent-browser`.
It is a scraper over the real UI, not the official Chat API — which means it
sees everything your account sees, including DMs and spaces a bot could never
join, but it is only as stable as Google's DOM.

The script is `scripts/gchat` in this skill directory. It is not on `PATH`;
invoke it by its path relative to the skill. Pi tells you where the skill lives,
so prefer that absolute path when the working directory is elsewhere:

```bash
"<this skill's directory>/scripts/gchat" status
```

## Commands

```bash
./scripts/gchat status                          # session, profile, running, signed in
./scripts/gchat list                            # conversations from the sidebar
./scripts/gchat list --json                     # {name, kind, space_id, href, unread}

./scripts/gchat search "query"                  # search all of Chat
./scripts/gchat search "query" -n 5 --json      # {space, when, snippet}

./scripts/gchat read "Space name"               # whole conversation
./scripts/gchat read "Space name" -n 20         # last 20 messages
./scripts/gchat read AAQAOGiBb5s --json         # by space id / URL
./scripts/gchat read "Space name" --json        # {id, author, time, body}

./scripts/gchat send "Space name" "message"         # DRY RUN by default
./scripts/gchat send "Space name" "message" --yes   # actually sends
```

Run them from this skill directory, or prefix with the resolved `$SKILL_DIR`
shown above.

`search`, `read`, and `list` accept `--json` for structured output; plain output
is for reading in the terminal. `send` is **dry-run unless you pass `--yes`** —
keep it that way and show the user the target before sending anything.

`read` and `send` take a conversation by substring of its name, a space id, or a
full URL. Ambiguous substrings are rejected with the candidate list rather than
guessing.

## How it is wired

Everything goes through a persistent Chrome profile at
`~/.agent-browser/profiles/gchat`, which holds both the Google session cookies
and the device trust that Google requires. Two launch flags are mandatory:

- `--args --disable-blink-features=AutomationControlled` — without it
  `navigator.webdriver` is `true` and Google answers the login with
  *"This browser or app may not be secure"* and refuses the flow.
- `--user-agent "<desktop Chrome UA>"` — headless Chrome advertises
  `HeadlessChrome/<ver>`, which Google also rejects.

Do **not** switch this to `agent-browser --restore`. The restore mechanism
serialises cookies to JSON and drops the rotating `__Secure-*-PSIDTS` cookies
from `.google.com`, so Google treats the restored session as stale and shows the
account chooser. Worse, visiting that chooser *invalidates* the session, which
wipes the saved auth. That dead end cost a re-login to discover; don't repeat it.

## When the session expires

```bash
./scripts/gchat login
```

That opens a headed window. The user signs in by hand — never handle their
password. After landing on `chat.google.com`, close the window; the profile keeps
the session and headless runs work again.

## DOM notes

The class names are hashed and rotate between deploys. The extractors anchor on
stable attributes instead:

- Conversations: `[role=listitem]` with `id="space/<id>/<suffix>"` or
  `data-group-id`; the visible name is a `<bdi>` leaf.
- Messages: `[data-message-render-source]` holds only the author and timestamp;
  the body is a sibling inside an ancestor that owns the whole message. Walk up
  until the subtree grows past the header, then strip the header.
- Search results: `.GwNj8` cards in the results pane. Search is driven by URL
  (`/app/search?q=...&cmembership=1`) rather than typing into the box — the
  visible search input is a *disabled twin* of the real one, and the
  accessibility tree reports the disabled copy, so the a11y snapshot lies about
  it.
- Composer: `[contenteditable='true']`, sent with `Enter`.

Body text needs cleanup: quotes render as inline `Início/Fim da citação direta`
markers, and read receipts (`Mensagem visualizada por…`) plus reaction widgets
(`Adicionar reação`, `Visto por N de M`) trail the body. The extractor collapses
quotes to `[citando]` and truncates at the receipts.

## Limits

- `list` reads the sidebar, so it shows what the UI has loaded, not every space.
- `search` returns one page (~20 results); there is no pagination yet.
- Snippets are truncated by the UI with `Mostrar mais`; `read` the conversation
  for the full message.
- Headless is fine, but every command costs a few seconds of browser startup.
  Batch related reads into one call where possible.
- The profile is a live credential. Treat `~/.agent-browser/profiles/gchat` like
  a password; it is 85 MB of session state.