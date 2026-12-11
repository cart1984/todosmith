# Interfaces: the HTTP API and mcplate's MCP tools

For scripts, your own clients and the curious: what todosmith's server offers, how it signs you in, the JSON API, and the tools mcplate gives agents. To use todosmith, the [README](../README.md) is enough.

## The server

`todosmith serve` (what runs in Docker) has everything on one port, 8769 by default: the web app, its JSON API, and mcplate over Streamable HTTP.

| Path | What | Needs |
|---|---|---|
| `/` | The web app | nothing (the page holds no data; it asks you to sign in) |
| `/api/...` | The list as JSON, and every change | the token as `Authorization: Bearer <token>`, or the web app's sign-in |
| `/api/events` | Live updates: the list's new version after every change, whoever made it | the same |
| `/mcp` | mcplate | the token as `Authorization: Bearer <token>` |
| `/healthz` | 200 while the list can be read | nothing |

**Signing in.** There are no accounts, just the one token (`TODOSMITH_TOKEN`, at least 32 characters, e.g. `openssl rand -hex 32`). The web app asks for it once per device and keeps a cookie for 400 days, the longest browsers allow. The cookie holds a value derived from the token, not the token itself; it opens the web app and its API but not `/mcp`. A new token signs every device out. Changes have to be sent as JSON and the cookie is `SameSite=Strict`, so another website can't change your list through your browser.

A token is required unless the server listens on a loopback address only and you pass `--no-auth` ([without Docker](without-docker.md)). Such a server is for the machine it runs on only: it refuses requests that a proxy forwarded (they carry `X-Forwarded-For` or a similar header), and doesn't start with `TODOSMITH_PUBLIC_URL`.

### Names

The server only answers requests addressed to a name it knows: its IP addresses, `localhost`, and the addresses in `TODOSMITH_PUBLIC_URL`. Any other name gets `421` with a hint. This stops a malicious web page from reaching the server through a name of its own ("DNS rebinding"), which matters most with `--no-auth`. If you reach the server by a name, such as `http://nas.local:8769` or through a proxy at `https://todo.example.com`, add that address to `TODOSMITH_PUBLIC_URL` (several are separated by commas). `compose.https.yaml` does this for its HTTPS name. Requests from web pages (with an `Origin` header) must come from the server's own address, one of those names, or a loopback address (`localhost`, `127.0.0.1`).

**Plain HTTP.** The server itself speaks plain HTTP: the token and the list travel unencrypted. HTTPS comes from a proxy in front ([HTTPS](../README.md#https)).

## The JSON API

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

Items have no ids in the file: an id is a short hash of the item's text, so it stays the same when the item is moved, ticked or gets new notes, and a change based on an outdated view of the list fails instead of hitting the wrong item.

## mcplate's MCP tools

mcplate is todosmith's MCP server, at `/mcp` or, [without Docker](without-docker.md), started by the agent over stdio. Its tools make the same changes as the API:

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

Its instructions tell agents how the list is meant to be used: sections are your own grouping (usually by when), the order inside a section is yours, items are short with at most a few lines of notes, and it's your list, changed when you ask. After an item's text changes, an agent lists again for its new id.
