# todosmith without Docker

The [README](../README.md) runs todosmith in Docker. It also runs as plain commands on your own machine: then agents on that machine start mcplate themselves, and the web app is optional.

## Install

With [uv](https://docs.astral.sh/uv/), as commands on your `PATH`:

```bash
uv tool install git+https://github.com/cart1984/todosmith
todosmith init                    # creates ~/todo; or `todosmith init <folder>` and set TODOSMITH_DATA
```

That gives you two commands: `mcplate` (the MCP server over stdio, for agents to start) and `todosmith` (`init`, `serve`, `mcp`). The [settings](../README.md#appendix-settings) are the same environment variables as in Docker, apart from the ones for `compose.yaml`.

## The web app

```bash
TODOSMITH_TOKEN=<token> todosmith serve
```

It listens on `127.0.0.1:8769`, reachable only from the machine it runs on. `--host <address>` makes it reachable from other devices; reached by a name rather than an IP address, add that address to `TODOSMITH_PUBLIC_URL` ([names](interfaces.md#names)). Instead of a token, `--no-auth` works on a loopback address only, so only for that machine.

## Agents over stdio

The client starts `mcplate`. Claude Code:

```bash
claude mcp add --scope user todo -- mcplate
```

Claude Desktop, Cursor, Gemini CLI (`claude_desktop_config.json`, `~/.cursor/mcp.json`, `~/.gemini/settings.json`):

```json
{ "mcpServers": { "todo": { "command": "mcplate" } } }
```

VS Code (`mcp.json`): `{ "servers": { "todo": { "type": "stdio", "command": "mcplate" } } }`. Codex (`~/.codex/config.toml`): `[mcp_servers.todo]` with `command = "mcplate"`. GUI apps on macOS may not see your shell's `PATH`; if the server doesn't start, use the full path from `which mcplate`. Set `TODOSMITH_DATA` in the client's `env` if the list isn't in `~/todo`.

With `todosmith serve` running, agents can also connect over HTTP, as in the [README](../README.md#connecting-agents).

**Use one way per list:** if a todosmith server (in Docker or elsewhere) runs it, connect agents over HTTP rather than starting a stdio mcplate on the same folder. Two plain processes on one machine share a lock and are fine together, but a container and the host may not see each other's lock (Docker Desktop shares folders through a VM), and two machines never do: each would commit on its own.

## HTTPS

Without Docker, todosmith has no HTTPS add-on: put a proxy of your own in front ([proxies.md](proxies.md#your-own-proxy)). If you use todosmith only on the machine it runs on, you don't need it: `http://localhost:8769` already counts as secure, and installs as an app.
