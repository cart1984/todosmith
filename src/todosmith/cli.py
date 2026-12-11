"""Command line entry point: `todosmith <command>`.

Settings come from environment variables (see the README for all of them), so every way of running it is configured
the same way. The most important:
  TODOSMITH_DATA      the list's folder, a git repository (default ~/todo)
  TODOSMITH_TOKEN     Bearer token for the HTTP server and the web app's sign-in
  TODOSMITH_TIMEZONE  IANA time zone for the day stamped on done items (default: $TZ, else this machine's)
  TODOSMITH_PUBLIC_URL  the addresses a proxy in front (or your DNS) reaches the server at, e.g. https://todo.example.com
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from todosmith import __version__
from todosmith.gitops import GitError
from todosmith.service import TodoService
from todosmith.settings import DEFAULT_PORT, Settings
from todosmith.store import Store, StoreError, ensure_list


def cmd_init(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    folder = Path(args.folder).expanduser() if args.folder else settings.data
    done = ensure_list(folder, settings.file, git=not args.no_git)
    print("\n".join(f"- {d}" for d in done) if done else f"Nothing to do: {folder / settings.file} is ready.")
    return 0


def open_service() -> TodoService:
    store = Store(Settings.from_env())
    store.open()
    return TodoService(store)


def cmd_mcp(_: argparse.Namespace) -> int:
    """mcplate over stdio, for an agent on this machine that starts it itself."""
    from todosmith.mcplate import build_server

    service = open_service()
    service.store.start()
    try:
        build_server(service).run("stdio")
    finally:
        service.store.close()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """The web app, its API and mcplate over HTTP."""
    from todosmith.hosts import check_trusted_proxies, parse_public_urls
    from todosmith.mcplate import build_server
    from todosmith.web import PUBLIC_URL_SETTING, build_app, check_token, serve_http

    token = os.environ.get("TODOSMITH_TOKEN") or None
    public_urls = parse_public_urls(args.public_url or os.environ.get(PUBLIC_URL_SETTING, ""), PUBLIC_URL_SETTING)
    trusted = check_trusted_proxies(args.trusted_proxies, "TODOSMITH_TRUSTED_PROXIES")
    check_token(args.host, token, args.no_auth, public_urls)
    service = open_service()
    app = build_app(service, token, build_server(service), public_urls)
    service.store.start()
    try:
        serve_http(app, args.host, args.port, trusted)
    finally:
        service.store.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="todosmith",
        description="A to-do list in one Markdown file, with a web app and an MCP server (mcplate).",
        epilog=__doc__.split("\n", 2)[2] if __doc__ else None,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"todosmith {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    init = sub.add_parser("init", help="create the list's folder, a starter todo.md and a git repository")
    init.add_argument("folder", nargs="?", help="default: $TODOSMITH_DATA or ~/todo")
    init.add_argument("--no-git", action="store_true", help="don't make the folder a git repository")
    init.set_defaults(func=cmd_init)

    serve = sub.add_parser("serve", help="run the web app, its API and mcplate over HTTP")
    serve.add_argument("--host", default="127.0.0.1", help="address to listen on (default: loopback only)")
    serve.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("TODOSMITH_PORT") or DEFAULT_PORT),
        help=f"default: $TODOSMITH_PORT or {DEFAULT_PORT}",
    )
    serve.add_argument("--no-auth", action="store_true", help="allow no token, on a loopback address only")
    serve.add_argument(
        "--public-url",
        action="append",
        metavar="URL",
        help="an address the server is reached at besides its IP and localhost, e.g. through a proxy: "
        "https://todo.example.com (repeat for several; default: $TODOSMITH_PUBLIC_URL, comma-separated)",
    )
    serve.add_argument(
        "--trusted-proxies",
        default=os.environ.get("TODOSMITH_TRUSTED_PROXIES") or "127.0.0.1",
        metavar="ADDRESSES",
        help="proxies whose X-Forwarded-For/-Proto headers are believed: IPs or networks, comma-separated, or * "
        "(default: $TODOSMITH_TRUSTED_PROXIES or 127.0.0.1)",
    )
    serve.set_defaults(func=cmd_serve)

    mcp = sub.add_parser("mcp", help="run mcplate, the MCP server, over stdio (what `mcplate` runs)")
    mcp.set_defaults(func=cmd_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except (StoreError, GitError, ValueError) as e:
        print(f"todosmith: {e}", file=sys.stderr)
        return 2


def mcplate_main() -> int:
    """The `mcplate` command: the MCP server over stdio, so client configs stay short."""
    return main(["mcp", *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
