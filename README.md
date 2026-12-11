# todosmith

Your to-do list as **one Markdown file**, with a web app for your phone and browser, and an MCP server, **mcplate**, for your agents.

**Your list is a Markdown file, and a web app.** This file, on the left, is what the web app shows on the right:

<table>
<tr>
<td>

```markdown
# To-do

## Today

- [ ] Report on the groundhog
  Bring the camera crew. Again.
- [ ] Take piano lessons until I can play the whole song

## By February 3

- [ ] Learn French poetry
- [ ] Fix the flat tire for the three ladies
- [ ] Catch the boy falling from the tree

## February 2027

- [ ] Get out of Punxsutawney
  The roads are closed. Try again tomorrow.

## Spring 2027

- [ ] Learn ice sculpting

## Done

- [x] Step around the puddle (done 2026-02-02, from Today)
- [x] Watch the weather report (done 2026-02-02)

## Archive

- [x] Buy the old man a hot meal (done 2026-02-02)
```

</td>
<td>
<img src="docs/phone.png" alt="The same list in the web app on a phone, in dark mode" width="290">
</td>
</tr>
</table>

Tick, edit, drag and drop in the web app, on a phone as well as on a big screen, or edit the file in any editor: both are the same list, and every open page shows a change within a second.

<img src="docs/desktop.png" alt="The web app on a wide screen: a sidebar with the sections, the list with collapsible sections">

**Your agents use it too.** Through mcplate, Claude and any other MCP client read the list for context and change it the way you do: ask for "Buy milk" in Today, and it's in the file and on every open page a moment later.

**Every change is a git commit,** so the list has a history, and any change can be undone:

```console
$ git log --format=%s
done: "Learn French poetry"
add: "Buy milk" to Today
edit by hand
move: "Learn ice sculpting" to February 2027
```

With a remote (a private GitHub repository, a NAS), todosmith pushes and pulls by itself. Nothing else leaves your machine.

**Over HTTPS,** your browser installs the web app as an app, with its own window and icon, and the token stays encrypted on networks you don't control.

Status: early development. Licensed under MIT.

## Getting started

todosmith runs in Docker, in a locked-down container (read-only file system, no capabilities, a non-root user, the port on one address only), with the list's folder mounted from the host. ([Without Docker](docs/without-docker.md) works too.)

**1. Get the code and write the settings** on the machine that will run todosmith (the host):

```bash
git clone https://github.com/cart1984/todosmith && cd todosmith
echo "TODOSMITH_DATA_DIR=$HOME/todo" > .env          # the list's folder on the host
echo "TODOSMITH_TOKEN=$(openssl rand -hex 32)" >> .env
echo "TODOSMITH_BIND=<the host's address on your devices' network>" >> .env
echo "TZ=America/New_York" >> .env                    # your time zone: the day stamped on done items
echo "GIT_NAME=Your Name" >> .env && echo "GIT_EMAIL=you@example.com" >> .env
chmod 600 .env
```

`TODOSMITH_BIND` is required: the port is published on that address only, never on every interface. Use the address your phone and computers reach the host at (at home or through your VPN), or `127.0.0.1` to use todosmith on the host only. `GIT_NAME` and `GIT_EMAIL` are who the container's commits are by; it doesn't see your git configuration.

**2. Build, create the list if it's new, and start:**

```bash
docker compose build
docker compose run --rm todosmith init    # only if the folder has no todo.md yet
docker compose up -d
docker compose ps                         # "healthy" once it's up
```

**3. Open `http://<TODOSMITH_BIND>:8769/`** in a browser and sign in with the token (`grep TODOSMITH_TOKEN .env`). There are no accounts: the web app asks for the token once per device and keeps a cookie.

This is plain HTTP: the token and your list travel unencrypted. That's fine if you use todosmith only on the host itself, and on your own network or through a VPN (WireGuard, Tailscale) if you trust everything on it. Elsewhere, and to install the web app as an app, switch on [HTTPS](#https).

**Updating:** `git pull && docker compose up -d --build`. The list stays in its folder.

## HTTPS

todosmith itself speaks plain HTTP; HTTPS comes from [Caddy](https://caddyserver.com), a small web server in a container of its own that sits in front of todosmith, gets and renews certificates by itself, and passes each request on. It takes over todosmith's address and port: `http://<address>:8769` becomes `https://<name>:8769` (plain HTTP there is redirected), and todosmith's own port is no longer published. (If you use todosmith only on the host itself, you need none of this: `http://localhost:8769` already counts as secure, and installs as an app.)

Add to your `.env`:

```bash
COMPOSE_FILE=compose.yaml:compose.https.yaml    # Windows: ; instead of :, and add your compose.override.yaml if you have one
TODOSMITH_HTTPS_NAME=todo.example.com           # the name your devices use, or the host's IP address
TODOSMITH_HTTPS_CERTS=internal                  # where the certificate comes from: internal, files or letsencrypt
```

Then `docker compose build && docker compose up -d`; `docker compose ps` shows both containers healthy. The name must lead to the host on your devices' network: an entry in your router's or your network's DNS, a hosts file, or simply the IP address. If something's wrong, `docker compose logs caddy` says what.

A browser accepts an HTTPS address only with a certificate for that name, signed by someone it trusts. There are three ways to get one:

**`internal`: Caddy's own certificate authority.** No domain needed, and it works for an IP address too; good for a few devices of your own, or to try it out. Each device trusts Caddy's root certificate once. Copy it out:

```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt todosmith-root.crt
```

It lasts about ten years; keep the `caddy-data` volume, or devices must trust a new one.

<details>
<summary>Trusting the root certificate on each system</summary>

These are each system's usual steps; they haven't all been tried with todosmith.

- **macOS:** `sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain todosmith-root.crt`, or open it in Keychain Access and set it to Always Trust.
- **Windows:** `certutil -addstore -f Root todosmith-root.crt` in an administrator's terminal, or open it and install it for the Local Machine into Trusted Root Certification Authorities.
- **Linux:** `sudo cp todosmith-root.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates` (Debian, Ubuntu); Chrome and Firefox on Linux keep their own list: import it in their certificate settings.
- **Android:** in Settings, search for "CA certificate" and install the file from there (the menus differ between phone makers). Browsers trust it; most other apps don't.
- **iPhone, iPad:** open the file to install it as a profile, then turn it on under Settings → General → About → Certificate Trust Settings.
- **Firefox** (Windows, macOS): it trusts what the system trusts once `security.enterprise_roots.enabled` is `true` in `about:config`.
- **Claude Code and other Node.js programs** use their own list: `export NODE_EXTRA_CA_CERTS=/path/to/todosmith-root.crt` before starting them. Python programs: `SSL_CERT_FILE` or, with `requests`, `REQUESTS_CA_BUNDLE`.

</details>

**`files`: your own certificate,** e.g. from your company's IT department: computers they manage trust it already. Put `cert.pem` (the certificate with its chain) and `key.pem` into a `certs` folder next to `compose.yaml`, readable by uid 1000 (`sudo chown -R 1000 certs && chmod 600 certs/key.pem`). Replace them before they expire and restart Caddy (`docker compose restart caddy`).

**`letsencrypt`: Let's Encrypt,** trusted by every device, free, renewed automatically. You need a domain (or a free [DuckDNS](https://www.duckdns.org) name) at a DNS provider with an API: Caddy proves the name is yours by creating a DNS record, so the server never has to be reachable from the internet. Set the provider and an API token that may change the domain's DNS records:

```bash
TODOSMITH_HTTPS_DNS=cloudflare               # or duckdns, …: a module from github.com/caddy-dns
TODOSMITH_HTTPS_DNS_TOKEN=<API token>
TODOSMITH_HTTPS_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory   # try it first (untrusted test certificates), then remove
```

`docker compose build` then builds Caddy with that provider's add-on (once, a minute or so). This works for providers that take a single API token (Cloudflare, DuckDNS, deSEC, DigitalOcean, Hetzner and others); for one that needs more, write your own `tls` line in a copy of `caddy/Caddyfile`, mounted over the original in your `compose.override.yaml`. Certificates are public record ([certificate transparency](https://certificate.transparency.dev)): anyone can see that `todo.example.com` exists, though not reach it, so don't put anything private into the name.

**At work,** on a network you don't control: a certificate from your IT department (`files`) is trusted by your work computers already; otherwise `internal`, with the root certificate trusted on the few computers you use. Before you start, check that another computer can reach the host's port at all (company firewalls often block incoming connections): open `http://<address>:8769` there.

**On the internet:** all of this is meant for your own network, reached from outside through a VPN (WireGuard, Tailscale). If you make todosmith reachable from the internet (a port forward, Cloudflare Tunnel, Tailscale Funnel), HTTPS keeps the token from being read on the way, but anyone can try to guess it: use a long random one, and prefer the VPN.

**One Caddy for several services,** or a proxy you already run (nginx, Traefik, `tailscale serve`): see [docs/proxies.md](docs/proxies.md).

## Connecting agents

Agents connect to `http://<address>:8769/mcp` (with HTTPS: `https://<name>:8769/mcp`) with the header `Authorization: Bearer <token>`. Claude Code:

```bash
claude mcp add --scope user --transport http todo http://<address>:8769/mcp --header "Authorization: Bearer <token>"
```

Other clients that support remote (Streamable HTTP) MCP servers take the same URL and header; for a client that only speaks stdio, bridge it with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote). With Caddy's own certificate authority, Node.js clients like Claude Code need `NODE_EXTRA_CA_CERTS` (see the root certificate steps above).

mcplate gives an agent the list and the same changes you make in the web app. Its instructions tell agents how the list is meant to be used: sections are your own grouping (usually by when), the order inside a section is yours, items are short, and it's your list, changed when you ask. Every change an agent makes is a commit like any other, so `git log` shows what it did. Its tools are listed in [docs/interfaces.md](docs/interfaces.md); on the machine with the list, agents can also start mcplate themselves ([without Docker](docs/without-docker.md)).

## The web app

- **Sections** fold and unfold with a tap on their name. Each device remembers which ones are open, so your phone can show just this week while your desktop shows more. Done starts folded.
- **Add** with the box at the top (`n` or `/` jumps there); the section next to it is remembered.
- **Tick** an item to mark it done. **Tap** its text to edit it and its notes (Enter saves, Esc cancels). The **⋯** menu, or a long press on a phone, has Move to… (the top or the bottom of any section, its own included), Done, Move to Archive and Delete.
- **Drag** items by their handle (⋮⋮), with a mouse or a finger: within a section, to another section, or onto a folded one (to its top). Sections move by the handle in their header.
- **On a wide screen** a sidebar lists the sections with their counts. Click one to jump there; drop an item on one to move it to its top, even if it's folded; drag the names to reorder sections.
- **Live:** changes from other devices, from agents and from edits by hand show up within a second. The dot next to the title is green while the page is connected.
- **Archive** isn't shown: it only grows, and it's out of the way in the file. Archive single items from their menu, or everything in Done from Done's menu (Move all to Archive). To bring one back, edit the file or ask an agent.
- Light and dark follow your system.

**Install it as an app** (its own window and icon, on a phone full screen): over [HTTPS](#https), your browser offers to install it (Chrome and Edge: Install app, or Add to Home screen on a phone). Over plain HTTP, Add to Home screen only adds a shortcut that opens a browser tab; to get the app without HTTPS on one device, add the address under `chrome://flags/#unsafely-treat-insecure-origin-as-secure` (Edge: `edge://flags/#unsafely-treat-insecure-origin-as-secure`) there.

## The list file

The list is one Markdown file, `todo.md`, like the one at the top. `todosmith init` starts it with four sections (This week, Later, Done, Archive); rename and add sections as you like, in the web app or in the file. You can edit it by hand at any time, also while todosmith runs.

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

The list's folder is a git repository (`todosmith init` makes one). todosmith commits every change, with what changed as the message, so `git log` is the list's history and any change can be undone with git.

- **Edits by hand** are fine at any time. Before its next change, todosmith commits them as their own commit, `edit by hand`, and never overwrites them: every change re-reads the file first. Open web pages notice them within a second.
- **One change at a time:** changes are made under a lock, and the file is replaced in one step, so a reader never sees half a file.
- **Pushing:** if the repository has a remote, todosmith pushes once no change came for a minute (`TODOSMITH_PUSH_DELAY`), since dragging items around makes many small commits. Before pushing it pulls (fast-forward only), so changes made elsewhere arrive too. A failed pull or push is a warning; the commits stay and go out with the next push. When todosmith stops, it pushes what's still waiting.
- **No remote, or `TODOSMITH_GIT_SYNC=false`:** local commits only.
- **Without git** (`todosmith init --no-git`) the list still works, without history.

**A remote** can be anything git can push to without a prompt: a private GitHub repository, a bare repository on a NAS, another folder. Add it to the list's repository (`git remote add origin <url>`) and push once by hand. For the container to push, put a key without a passphrase into an `ssh` folder next to `compose.yaml`, with a `known_hosts` file for the remote; the compose file mounts it read-only. The key must belong to uid 1000 and have mode 600, or ssh refuses it:

```bash
mkdir -p ssh && ssh-keygen -t ed25519 -N "" -f ssh/id_ed25519   # add ssh/id_ed25519.pub to the remote, e.g. as a deploy key with write access
ssh-keyscan <remote host> > ssh/known_hosts
```

## Several lists

One todosmith serves one list, on purpose: a work list and a home list are two folders, two instances, two tokens, never mixed. Give each its own port (`TODOSMITH_PORT`) and its own Compose project (`COMPOSE_PROJECT_NAME`).

## Appendix: how it fits together

```mermaid
flowchart LR
  you["You, in any editor"]
  browser["Web app<br/>(browser, phone)"]
  agentsHttp["Agents<br/>(over the network)"]
  agentsStdio["Agents<br/>(on the same machine)"]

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

Everything goes through the store, which reads the file before each change, writes it back, and commits. Edits by hand are noticed and committed first, so nothing is lost and every page shows them within a second. The HTTP server, its API and mcplate's tools are described in [docs/interfaces.md](docs/interfaces.md).

## Appendix: settings

All settings are environment variables; in Docker, they go into `.env`.

| Variable | Default | What |
|---|---|---|
| `TODOSMITH_DATA_DIR` | (required in Docker) | The list's folder on the host, for `compose.yaml` |
| `TODOSMITH_TOKEN` | (none) | The token for the web app's sign-in, the API and `/mcp`; at least 32 characters |
| `TODOSMITH_BIND` | (required in Docker) | The address `compose.yaml` publishes the port on |
| `TODOSMITH_PORT` | `8769` | HTTP port |
| `TODOSMITH_TIMEZONE` | `TZ`, else the system's | IANA time zone for the day stamped on done items |
| `TODOSMITH_DATA` | `~/todo` (`/data` in Docker) | The list's folder, as todosmith sees it |
| `TODOSMITH_FILE` | `todo.md` | The list's file in that folder |
| `TODOSMITH_DONE_SECTION` | `Done` | The name of the Done section |
| `TODOSMITH_ARCHIVE_SECTION` | `Archive` | The name of the Archive section |
| `TODOSMITH_GIT_SYNC` | `true` | Pull and push if the repository has a remote; `false` for local commits only |
| `TODOSMITH_GIT_REMOTE` | `origin` | The remote to pull from and push to |
| `TODOSMITH_GIT_BRANCH` | `main` | The branch to sync; on another branch todosmith commits but doesn't sync |
| `TODOSMITH_PUSH_DELAY` | `60` | Seconds without a change before pushing |
| `TODOSMITH_NOTE_LINES` | `3` | Notes longer than this get a gentle warning (never refused) |
| `TODOSMITH_NOTE_WIDTH` | `120` | The same for long note lines |
| `TODOSMITH_PUBLIC_URL` | (none) | The addresses the server is reached at by name, e.g. through a proxy: `https://todo.example.com`, comma-separated. IP addresses and `localhost` always work ([names](docs/interfaces.md#names)). `--public-url` |
| `TODOSMITH_TRUSTED_PROXIES` | `127.0.0.1` | Proxies whose `X-Forwarded-For` and `X-Forwarded-Proto` headers are believed: IP addresses or networks (`172.16.0.0/12`), comma-separated, or `*`. `--trusted-proxies` |
| `TODOSMITH_HTTPS_NAME` | (required with `compose.https.yaml`) | The name (or IP address) your devices reach todosmith at over HTTPS |
| `TODOSMITH_HTTPS_CERTS` | `internal` | Where the certificate comes from: `internal`, `files` or `letsencrypt` ([HTTPS](#https)) |
| `TODOSMITH_HTTPS_DNS` | (none) | `letsencrypt`: your DNS provider, a module from `github.com/caddy-dns` (e.g. `cloudflare`, `duckdns`) |
| `TODOSMITH_HTTPS_DNS_TOKEN` | (none) | `letsencrypt`: the provider's API token |
| `TODOSMITH_HTTPS_ACME_CA` | Let's Encrypt | `letsencrypt`: the certificate authority's directory URL, e.g. Let's Encrypt's staging to try it |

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

The sample list in the README is the one in `tests/browser/browser_helpers.py` the screenshots are taken of: change both together.

The HTTPS setup's tests (`tests/https/`) run `compose.https.yaml` for real, under their own Compose project and image names, so a todosmith you run is safe: certificates from all three sources, Caddy passing everything on, the settings check, and Chromium's verdict on installing the web app. They need Docker, curl and openssl:

```bash
uv run pytest -m docker
```

`scripts/icons.py` draws the PNG app icons.
