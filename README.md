# todosmith

A to-do list that lives in **one Markdown file**, with a web app for your phone and browser and an MCP server, **mcplate**, for your agents.

- **Plain Markdown underneath.** `## Headings` are sections, `- [ ]` lines are items. Open the file in any editor, any time; nothing locks you in.
- **A web app** to work with it: collapsible sections, drag and drop, tick to mark done, archive. It works in a phone's browser as well as on a big screen.
- **mcplate** gives any MCP client (Claude Code, Claude Desktop, Codex, VS Code, Cursor, Gemini CLI, or your own agent) the same list: read it for context, add, edit, move, complete and archive items.
- **Your data stays yours.** The list is a git repository on your own machine; every change is a commit, so you get history and undo for free. Nothing phones home.

Status: early development. Licensed under MIT.

## How it fits together

```mermaid
flowchart LR
  you["You, in any editor"]
  browser["Web app<br/>(browser, phone)"]
  agentsHttp["Agents<br/>(over the network)"]
  agentsStdio["Agents<br/>(on this machine)"]

  subgraph serve["todosmith serve: one port"]
    api["Web app and JSON API<br/>/ and /api/…"]
    mcpHttp["mcplate<br/>/mcp"]
  end
  mcpStdio["mcplate<br/>(stdio)"]

  store["Store<br/>one change at a time,<br/>a commit per change"]
  file[("todo.md<br/>in a git repository")]
  remote[("git remote<br/>(optional)")]

  browser -->|"token once, then a cookie"| api
  agentsHttp -->|"Bearer token"| mcpHttp
  agentsStdio --> mcpStdio
  api --> store
  mcpHttp --> store
  mcpStdio --> store
  store <--> file
  you --> file
  store -.->|"pull, push"| remote
  api -.->|"live updates"| browser
```

Everything goes through the store, which reads the file before each change, writes it back, and commits. Edits by hand are noticed and committed first, so nothing is lost and every page shows them within a second.

## Setup

You need a folder for the list. `todosmith init` creates one, with a starter `todo.md` and a git repository:

```markdown
# To-do

## This week

## Later

## Done

## Archive
```

Rename and add sections as you like, in the web app or in the file. To keep the list somewhere else too, add a remote to the folder's repository (`git remote add origin <url>`), and push once by hand.

There are two ways to run todosmith; you can use both on the same list, but not at the same moment from two machines without a shared remote.

| | **A. In Docker** (intended) | **B. On this machine** |
|---|---|---|
| For | A server or an always-on machine that your phone, browsers and agents reach over the network | Just this computer: agents start mcplate themselves |
| Agents talk to it over | HTTP with a Bearer token | stdio (`mcplate`), or HTTP if you also run `todosmith serve` |
| Web app | Yes | With `todosmith serve` |

### A. In Docker

`compose.yaml` runs the server in a locked-down container (read-only file system, no capabilities, a non-root user, the port on one address only), with the list's folder mounted from the host.

**1. Get the code and write the settings** on the machine that will run it:

```bash
git clone https://github.com/cart1984/todosmith && cd todosmith
echo "TODOSMITH_DATA_DIR=$HOME/todo" > .env          # the list's folder on this machine
echo "TODOSMITH_TOKEN=$(openssl rand -hex 32)" >> .env
echo "TODOSMITH_BIND=<this machine's address on your devices' network>" >> .env
echo "TZ=America/New_York" >> .env                    # your time zone: the day stamped on done items
echo "GIT_NAME=Your Name" >> .env && echo "GIT_EMAIL=you@example.com" >> .env
chmod 600 .env
```

`TODOSMITH_BIND` is required: the port is published on that address only, never on every interface. Use the address your phone and computers reach this machine at (at home or through your VPN), or `127.0.0.1` for this machine only. `GIT_NAME` and `GIT_EMAIL` are who the container's commits are by; it doesn't see your git configuration.

**2. Build, create the list if it's new, and start:**

```bash
docker compose build
docker compose run --rm todosmith init    # only if the folder has no todo.md yet
docker compose up -d
docker compose ps                         # "healthy" once it's up
```

**3. Pushing to a remote** (optional): put a key without a passphrase into an `ssh` folder next to `compose.yaml`, with a `known_hosts` file for the remote; the compose file mounts it read-only. The key must belong to uid 1000 and have mode 600, or ssh refuses it:

```bash
mkdir -p ssh && ssh-keygen -t ed25519 -N "" -f ssh/id_ed25519   # add ssh/id_ed25519.pub to the remote, e.g. as a deploy key with write access
ssh-keyscan <remote host> > ssh/known_hosts
```

Without a remote, leave the folder empty: todosmith commits locally.

**Updating:** `git pull && docker compose up -d --build`. The list stays in its folder.

### B. On this machine

Install it with [uv](https://docs.astral.sh/uv/), as commands on your `PATH`:

```bash
uv tool install git+https://github.com/cart1984/todosmith
todosmith init                    # creates ~/todo; or `todosmith init <folder>` and set TODOSMITH_DATA
```

That gives you two commands: `mcplate` (the MCP server over stdio, for agents to start) and `todosmith` (`init`, `serve`, `mcp`). For the web app, run `todosmith serve`: it listens on `127.0.0.1:8769`, and needs `TODOSMITH_TOKEN` (or `--no-auth`, on loopback only). `--host <address>` makes it reachable from other devices.

### Connecting agents

**Over HTTP** (Docker, or `todosmith serve`): agents connect to `http://<host>:8769/mcp` with the header `Authorization: Bearer <token>`. Claude Code:

```bash
claude mcp add --scope user --transport http todo http://<host>:8769/mcp --header "Authorization: Bearer <token>"
```

Other clients that support remote (Streamable HTTP) servers take the same URL and header; for a client that only speaks stdio, bridge it with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote).

**Over stdio** (on the machine with the list): the client starts `mcplate`. Claude Code:

```bash
claude mcp add --scope user todo -- mcplate
```

Claude Desktop, Cursor, Gemini CLI (`claude_desktop_config.json`, `~/.cursor/mcp.json`, `~/.gemini/settings.json`):

```json
{ "mcpServers": { "todo": { "command": "mcplate" } } }
```

VS Code (`mcp.json`): `{ "servers": { "todo": { "type": "stdio", "command": "mcplate" } } }`. Codex (`~/.codex/config.toml`): `[mcp_servers.todo]` with `command = "mcplate"`. GUI apps on macOS may not see your shell's `PATH`; if the server doesn't start, use the full path from `which mcplate`. Set `TODOSMITH_DATA` in the client's `env` if the list isn't in `~/todo`.

Use one way per list: if a todosmith server (in Docker or elsewhere) runs it, connect agents over HTTP rather than starting a stdio mcplate on the same folder. Two plain processes on one machine share a lock and are fine together, but a container and the host may not see each other's lock (Docker Desktop shares folders through a VM), and two machines never do: each would commit on its own.

### Several lists

One todosmith serves one list, on purpose: a work list and a home list are two folders, two instances, two tokens, never mixed. Give each its own port (`TODOSMITH_PORT`) and, in Docker, its own Compose project (`COMPOSE_PROJECT_NAME`).

## The web app

<p>
  <img src="docs/desktop.png" alt="The web app on a wide screen: a sidebar with the sections, the list with collapsible sections" width="68%">
  <img src="docs/phone.png" alt="The web app on a phone, in dark mode" width="28%">
</p>

Open `http://<host>:8769/` in any browser and sign in with the token once.

- **Sections** fold and unfold with a tap on their name. Each device remembers which ones are open, so your phone can show just this week while your desktop shows more. Done starts folded.
- **Add** with the box at the top (`n` or `/` jumps there); the section next to it is remembered.
- **Tick** an item to mark it done. **Tap** its text to edit it and its notes (Enter saves, Esc cancels). The **⋯** menu, or a long press on a phone, has Move to… (the top or the bottom of any section, its own included), Done, Move to Archive and Delete.
- **Drag** items by their handle (⋮⋮), with a mouse or a finger: within a section, to another section, or onto a folded one (to its top). Sections move by the handle in their header.
- **On a wide screen** a sidebar lists the sections with their counts. Click one to jump there; drop an item on one to move it to its top, even if it's folded; drag the names to reorder sections.
- **Live:** changes from other devices, from agents and from edits by hand show up within a second. The dot next to the title is green while the page is connected.
- **Archive** isn't shown: it only grows, and it's out of the way in the file. Archive single items from their menu, or everything in Done from Done's menu (Move all to Archive). To bring one back, edit the file or ask an agent.
- Light and dark follow your system.

On a phone, "Add to Home screen" puts it on your home screen with its own icon. Over plain HTTP, Chrome opens it as a browser tab; to get a full-screen app without setting up HTTPS, add the address under `chrome://flags/#unsafely-treat-insecure-origin-as-secure` on the phone.

## mcplate: the list for agents

mcplate is todosmith's MCP server. It gives an agent the list as context and lets it make the same changes you make in the web app:

| Tool | What it does |
|---|---|
| `todo_list` | The list in your order, with item ids and notes. Done and Archive are left out unless asked for |
| `todo_search` | Items whose text or notes contain all the given words |
| `todo_add` | Add an item to a section, at the top, the bottom, or before another item |
| `todo_edit` | Change an item's text, notes, or both |
| `todo_move` | Move an item to another section or place (moving into Done ticks it) |
| `todo_done` | Tick an item (today's date, top of Done), or untick it |
| `todo_archive` | Move an item to Archive, or everything in Done |
| `todo_delete` | Remove an item (git keeps it in the history) |
| `section_add`, `section_rename`, `section_move`, `section_delete` | Manage sections; only an empty section can be deleted |

Its instructions tell agents how the list is meant to be used: sections are your own grouping (usually by when), the order inside a section is yours, items are short with at most a few lines of notes, and it's your list, changed when you ask. Items are addressed by id; an id comes from the item's text, so after a text changes, an agent lists again.

Every change an agent makes is a commit like any other (`git log` shows what it did), and open web pages show it within a second.

## The file

The list is one Markdown file, `todo.md`. You can edit it by hand at any time, also while todosmith runs.

```markdown
# To-do

## Today

- [ ] Report on the groundhog
  Notes go on indented lines right below the item.
- [ ] Take piano lessons

## By February 3

- [ ] Learn French poetry

## Done

- [x] Step around the puddle (done 2026-02-02, from Today)

## Archive

- [x] Watch the weather report (done 2026-02-02, from Today)
```

- **Sections:** every `## Heading` starts one. Name them however you like; a due date belongs in the heading ("Today", "By 2027-02-03", "Spring 2027"), as precise or as vague as you want. Text before the first heading is left alone.
- **Items:** lines starting with `- [ ]`, `- [x]` or just `- ` (`*` and `+` work too). The order is yours: todosmith never sorts.
- **Notes:** indented lines right below an item. Keep them short, a few lines; a blank line ends the item.
- **Done and Archive** are the two sections todosmith knows by name, and creates when it first needs them:
  - Ticking an item stamps the day and the section it was in, `(done 2026-12-04, from Today)`, and moves it to the top of **Done**. Ticking it again later replaces the date.
  - Unticking an item in Done or Archive moves it back to the top of the section it came from (or of the first other section, if that one is gone or the stamp has no `from`, as when you tick it by hand). Elsewhere it just loses its tick. Renaming a section updates the stamps that point to it.
  - Dragging an open item into Done ticks it; dragging an item out of Done or Archive into another section unticks it.
  - Archiving moves an item to the top of **Archive**, done or not (archive what you've dropped, too). "Archive all done" empties Done into it.
- **Anything else** (blank lines, paragraphs, `###` subheadings, comments) stays exactly where it is. todosmith rewrites only what it changes; every other line is written back byte for byte.

Items have no ids in the file. Agents and the web app refer to an item by a short hash of its text, so an id stays the same when the item is moved, ticked or gets new notes, and a change based on an outdated view of the list fails instead of hitting the wrong item.

## History and syncing

The list's folder is a git repository (`todosmith init` makes one). todosmith commits every change, with what changed as the message (`add: "Buy milk" to This week`, `done: "Step around the puddle"`, `move: ...`), so `git log` is the list's history and any change can be undone with git.

- **Edits by hand** are fine at any time. Before its next change, todosmith commits them as their own commit, `edit by hand`, and never overwrites them: every change re-reads the file first. Open web pages notice them within a second.
- **One change at a time:** changes are made under a lock, also against a second todosmith process on the same folder, and the file is replaced in one step, so a reader never sees half a file.
- **Pushing:** if the repository has a remote, todosmith pushes once no change came for a minute (`TODOSMITH_PUSH_DELAY`), since dragging items around makes many small commits. Before pushing it pulls (fast-forward only), so changes made elsewhere arrive too. A failed pull or push is a warning; the commits stay and go out with the next push. When todosmith stops, it pushes what's still waiting.
- **No remote, or `TODOSMITH_GIT_SYNC=false`:** local commits only.
- **Without git** (`todosmith init --no-git`) the list still works, without history.

The remote can be anything git can push to without a prompt: a private GitHub repository, a bare repository on a NAS, another folder.

## The HTTP server

`todosmith serve` runs everything on one port (8769 by default): the web app, its JSON API, and mcplate over Streamable HTTP.

| Path | What | Needs |
|---|---|---|
| `/` | The web app | nothing (the page holds no data; it asks you to sign in) |
| `/api/...` | The list as JSON, and every change | the token as `Authorization: Bearer <token>`, or the web app's sign-in |
| `/api/events` | Live updates: the list's new version after every change, whoever made it | the same |
| `/mcp` | mcplate | the token as `Authorization: Bearer <token>` |
| `/healthz` | 200 while the list can be read | nothing |

**Signing in.** There are no accounts, just the one token (`TODOSMITH_TOKEN`, at least 32 characters, e.g. `openssl rand -hex 32`). The web app asks for it once per device and keeps a cookie for 400 days, the longest browsers allow. The cookie holds a value derived from the token, not the token itself; it opens the web app and its API but not `/mcp`. A new token signs every device out. Changes have to be sent as JSON and the cookie is `SameSite=Strict`, so another website can't change your list through your browser.

A token is required unless the server listens on a loopback address only and you pass `--no-auth`.

**Plain HTTP.** The token and the list travel unencrypted. That's fine on your own network and through a VPN (WireGuard, Tailscale); don't expose the port to the internet. If you want HTTPS, put a TLS proxy in front (Caddy, for example).

### The API

`GET /api/list` returns the list and a few settings. Changes are `POST` requests with a JSON body; each answers with what changed (`result`: the message, the new version, the item's id) and the whole list afterwards (`list`).

| `POST` | Body |
|---|---|
| `/api/add` | `text`, and optionally `section`, `notes` (text or a list of lines), `position` (`top` or `bottom`), `before_id` |
| `/api/edit` | `id`, and `text` and/or `notes` |
| `/api/move` | `id`, `section`, and optionally `position` or `before_id` |
| `/api/done` | `id`, and optionally `done: false` to untick |
| `/api/archive` | `id` |
| `/api/archive-done` | nothing: everything in Done goes to Archive |
| `/api/delete` | `id` |
| `/api/section/add` | `title`, and optionally `before` (a section) |
| `/api/section/rename` | `title`, `new_title` |
| `/api/section/move` | `title`, and optionally `before` |
| `/api/section/delete` | `title` (the section must be empty) |

An unknown or outdated id answers 404; anything else that can't be done, 400 with the reason in `error`. `GET /api/status` tells you about git: the branch, whether there's a remote, how many commits wait to be pushed, and the last sync problem, if any.

```bash
curl -H "Authorization: Bearer $TODOSMITH_TOKEN" -H "Content-Type: application/json" \
  -d '{"text": "Buy milk", "section": "This week"}' http://localhost:8769/api/add
```

## Settings

All settings are environment variables:

| Variable | Default | What |
|---|---|---|
| `TODOSMITH_DATA` | `~/todo` (`/data` in Docker) | The list's folder |
| `TODOSMITH_FILE` | `todo.md` | The list's file in that folder |
| `TODOSMITH_TOKEN` | (none) | The token for the web app's sign-in, the API and `/mcp`; at least 32 characters |
| `TODOSMITH_PORT` | `8769` | HTTP port |
| `TODOSMITH_TIMEZONE` | `TZ`, else the system's | IANA time zone for the day stamped on done items |
| `TODOSMITH_DONE_SECTION` | `Done` | The name of the Done section |
| `TODOSMITH_ARCHIVE_SECTION` | `Archive` | The name of the Archive section |
| `TODOSMITH_GIT_SYNC` | `true` | Pull and push if the repository has a remote; `false` for local commits only |
| `TODOSMITH_GIT_REMOTE` | `origin` | The remote to pull from and push to |
| `TODOSMITH_GIT_BRANCH` | `main` | The branch to sync; on another branch todosmith commits but doesn't sync |
| `TODOSMITH_PUSH_DELAY` | `60` | Seconds without a change before pushing |
| `TODOSMITH_NOTE_LINES` | `3` | Notes longer than this get a gentle warning (never refused) |
| `TODOSMITH_NOTE_WIDTH` | `120` | The same for long note lines |
| `TODOSMITH_BIND` | (required in Docker) | The address `compose.yaml` publishes the port on |
| `TODOSMITH_DATA_DIR` | (required in Docker) | The list's folder on the host, for `compose.yaml` |

## Development

```bash
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check
uv run pyright
```

The tests use real git repositories in temporary folders (with your own git configuration kept out) and run mcplate and the HTTP server in-process.

The web app is plain HTML, CSS and JavaScript in `src/todosmith/static/`, without a build step. The browser tests in `tests/browser/` drive it in Chromium with [Playwright](https://playwright.dev/python/), each against its own server and sample list: signing in, adding, ticking, editing, menus, drag and drop with a mouse and a finger, live updates, on a desktop-sized and a phone-sized screen. A plain `pytest` skips them:

```bash
uv run playwright install chromium   # once
uv run pytest -m browser             # add --headed to watch
uv run pytest -m browser -k test_readme_screenshots --readme-shots=docs   # the screenshots in this README
```

`scripts/icons.py` draws the PNG app icons.
