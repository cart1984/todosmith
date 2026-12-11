"""The HTTP server: the web app, its JSON API with live updates, and mcplate over Streamable HTTP.

Paths:
  /               the web app (static files; they hold no data, so they're served without a sign-in)
  /api/...        the list as JSON, and every change: a Bearer token, or the web app's sign-in cookie
  /api/events     live updates (Server-Sent Events): the list's new version after every change
  /mcp            mcplate: a Bearer token only
  /healthz        open: 200 while the list can be read

Every request, on every path, must be addressed to a name the server knows (see hosts.py): IP addresses, localhost,
and the names in TODOSMITH_PUBLIC_URL, the addresses a proxy in front or your network's DNS reaches it at.

Signing in: the web app asks for the token once per device and gets a long-lived cookie in exchange. The cookie
holds a value derived from the token, not the token itself, and changing the token signs every device out. Changes
need a JSON body, which a form on another site can't send, and the cookie is SameSite=Strict.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import mimetypes
from collections.abc import AsyncIterator, Awaitable, Callable
from importlib.resources import files
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send

from todosmith import __version__
from todosmith.hosts import HostCheck, Hosts, PublicUrl, proxy_header
from todosmith.model import ListError, NotFound
from todosmith.service import Result, TodoService
from todosmith.store import StoreError

log = logging.getLogger("todosmith")
mimetypes.add_type("application/manifest+json", ".webmanifest")

LOOPBACK = ("127.0.0.1", "localhost", "::1")
MIN_TOKEN_LENGTH = 32
COOKIE = "todosmith_session"
COOKIE_DAYS = 400  # the longest browsers keep a cookie
HEARTBEAT_SECONDS = 20.0
MCP_PATH = "/mcp"
PUBLIC_URL_SETTING = "TODOSMITH_PUBLIC_URL"


def check_token(host: str, token: str | None, allow_no_auth: bool, public_urls: tuple[PublicUrl, ...] = ()) -> None:
    if token is None:
        if host in LOOPBACK and allow_no_auth:
            if public_urls:
                raise ValueError(
                    f"--no-auth doesn't go with {PUBLIC_URL_SETTING}: a proxy in front would make the list "
                    "reachable without a token. Set TODOSMITH_TOKEN."
                )
            return
        raise ValueError(
            "HTTP needs a token: set TODOSMITH_TOKEN (e.g. `openssl rand -hex 32`). Only on a loopback address can "
            "you go without one, with --no-auth."
        )
    if len(token) < MIN_TOKEN_LENGTH:
        raise ValueError(f"TODOSMITH_TOKEN is too short; use at least {MIN_TOKEN_LENGTH} characters.")


class Auth:
    def __init__(self, token: str | None) -> None:
        self.token = token.encode() if token else None
        self.session = (
            hmac.new(self.token, b"todosmith web session v1", hashlib.sha256).hexdigest() if self.token else None
        )

    @property
    def required(self) -> bool:
        return self.token is not None

    def bearer_ok(self, headers: list[tuple[bytes, bytes]]) -> bool:
        if self.token is None:
            return True
        for name, value in headers:
            if name == b"authorization" and value[:7].lower() == b"bearer ":
                return hmac.compare_digest(value[7:].strip(), self.token)
        return False

    def token_ok(self, given: str) -> bool:
        return self.token is None or hmac.compare_digest(given.strip().encode(), self.token)

    def request_ok(self, request: Request) -> bool:
        if self.bearer_ok(request.scope.get("headers", [])):
            return True
        cookie = request.cookies.get(COOKIE, "")
        return self.session is not None and hmac.compare_digest(cookie.encode(), self.session.encode())


# ---- the JSON API ----


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def build_app(
    service: TodoService, token: str | None, mcp_server: MCPServer, public_urls: tuple[PublicUrl, ...] = ()
) -> Dispatcher:
    auth = Auth(token)
    hosts = Hosts(public_urls, PUBLIC_URL_SETTING)
    closing = Flag()  # set when the server stops, so open live-update streams end right away
    settings = service.settings

    def config() -> dict[str, Any]:
        return {
            "done": settings.names.done,
            "archive": settings.names.archive,
            "note_lines": settings.note_lines,
            "note_width": settings.note_width,
            "version": __version__,
        }

    def guarded(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        async def wrapper(request: Request) -> Response:
            if not auth.request_ok(request):
                return _error(401, "Sign in first.")
            return await handler(request)

        return wrapper

    async def body(request: Request) -> dict[str, Any]:
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise ListError("Send the change as JSON (Content-Type: application/json).")
        try:
            data = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ListError("The request body isn't valid JSON.") from None
        if not isinstance(data, dict):
            raise ListError("The request body must be a JSON object.")
        return data

    def change(op: Callable[[dict[str, Any]], Result]) -> Callable[[Request], Awaitable[Response]]:
        async def handler(request: Request) -> Response:
            try:
                data = await body(request)
                result = await anyio.to_thread.run_sync(lambda: op(data))
                snapshot = await anyio.to_thread.run_sync(service.snapshot)
            except NotFound as e:
                return _error(404, str(e))
            except (ListError, TypeError, ValueError) as e:
                return _error(400, str(e))
            except StoreError as e:
                return _error(503, str(e))
            return JSONResponse({"result": result.as_dict(), "list": snapshot})

        return guarded(handler)

    def text(data: dict[str, Any], key: str, required: bool = True) -> str | None:
        value = data.get(key)
        if value is None and not required:
            return None
        if not isinstance(value, str):
            raise ListError(f"`{key}` must be text.")
        return value

    def notes(data: dict[str, Any]) -> str | list[str] | None:
        value = data.get("notes")
        if value is None or isinstance(value, str):
            return value
        if isinstance(value, list) and all(isinstance(n, str) for n in value):
            return value
        raise ListError("`notes` must be text or a list of lines.")

    def flag(data: dict[str, Any], key: str, default: bool) -> bool:
        value = data.get(key, default)
        if not isinstance(value, bool):
            raise ListError(f"`{key}` must be true or false.")
        return value

    def position(data: dict[str, Any]) -> str:
        return text(data, "position", required=False) or "bottom"

    async def get_list(_: Request) -> Response:
        snapshot = await anyio.to_thread.run_sync(service.snapshot)
        return JSONResponse({"list": snapshot, "config": config()})

    async def get_status(_: Request) -> Response:
        st = await anyio.to_thread.run_sync(service.store.status)
        return JSONResponse(st.__dict__)

    async def session(request: Request) -> Response:
        try:
            given = text(await body(request), "token") or ""
        except ListError as e:
            return _error(400, str(e))
        if not auth.token_ok(given):
            return _error(401, "That's not the token.")
        response = JSONResponse({"ok": True})
        if auth.session is not None:
            response.set_cookie(
                COOKIE,
                auth.session,
                max_age=COOKIE_DAYS * 86400,
                httponly=True,
                samesite="strict",
                # HTTPS: the request says so (directly, or a trusted proxy's X-Forwarded-Proto), or it came in
                # through one of the public HTTPS addresses.
                secure=request.url.scheme == "https" or hosts.is_https_name(request.headers.get("host", "")),
            )
        return response

    async def signout(_: Request) -> Response:
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, httponly=True, samesite="strict")
        return response

    async def whoami(request: Request) -> Response:
        return JSONResponse({"signed_in": auth.request_ok(request), "auth": auth.required})

    async def events(request: Request) -> Response:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str] = asyncio.Queue()

        def heard(version: str) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, version)

        unsubscribe = service.store.subscribe(heard)

        async def stream() -> AsyncIterator[str]:
            try:
                yield f"event: version\ndata: {service.store.version}\n\n"
                quiet = 0.0
                while not closing.is_set():
                    try:
                        version = await asyncio.wait_for(queue.get(), 1.0)
                    except TimeoutError:
                        quiet += 1.0
                        if quiet >= HEARTBEAT_SECONDS:
                            quiet = 0.0
                            yield ": still here\n\n"
                        continue
                    quiet = 0.0
                    while not queue.empty():  # a burst of changes: only the last version matters
                        version = queue.get_nowait()
                    yield f"event: version\ndata: {version}\n\n"
            finally:
                unsubscribe()

        headers = {"cache-control": "no-store", "x-accel-buffering": "no"}
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)

    async def healthz(_: Request) -> Response:
        try:
            await anyio.to_thread.run_sync(service.store.read)
        except Exception:
            return JSONResponse({"status": "the list can't be read"}, status_code=503)
        return JSONResponse({"status": "ok"})

    routes = [
        Route("/healthz", healthz),
        Route("/api/session", session, methods=["POST"]),
        Route("/api/session", signout, methods=["DELETE"]),
        Route("/api/whoami", whoami),
        Route("/api/list", guarded(get_list)),
        Route("/api/status", guarded(get_status)),
        Route("/api/events", guarded(events)),
        Route(
            "/api/add",
            change(
                lambda d: service.add(
                    text(d, "text") or "",
                    text(d, "section", required=False),
                    notes(d),
                    position(d),
                    text(d, "before_id", required=False),
                )
            ),
            methods=["POST"],
        ),
        Route(
            "/api/edit",
            change(lambda d: service.edit(text(d, "id") or "", text(d, "text", required=False), notes(d))),
            methods=["POST"],
        ),
        Route(
            "/api/move",
            change(
                lambda d: service.move(
                    text(d, "id") or "",
                    text(d, "section") or "",
                    position(d),
                    text(d, "before_id", required=False),
                )
            ),
            methods=["POST"],
        ),
        Route(
            "/api/done",
            change(lambda d: service.set_done(text(d, "id") or "", flag(d, "done", True))),
            methods=["POST"],
        ),
        Route("/api/archive", change(lambda d: service.archive(text(d, "id") or "")), methods=["POST"]),
        Route("/api/archive-done", change(lambda _: service.archive_done()), methods=["POST"]),
        Route("/api/delete", change(lambda d: service.delete(text(d, "id") or "")), methods=["POST"]),
        Route(
            "/api/section/add",
            change(lambda d: service.add_section(text(d, "title") or "", text(d, "before", required=False))),
            methods=["POST"],
        ),
        Route(
            "/api/section/rename",
            change(lambda d: service.rename_section(text(d, "title") or "", text(d, "new_title") or "")),
            methods=["POST"],
        ),
        Route(
            "/api/section/move",
            change(lambda d: service.move_section(text(d, "title") or "", text(d, "before", required=False))),
            methods=["POST"],
        ),
        Route(
            "/api/section/delete",
            change(lambda d: service.delete_section(text(d, "title") or "")),
            methods=["POST"],
        ),
    ]
    static = StaticFiles(directory=str(files("todosmith") / "static"), html=True)
    web = Starlette(routes=routes)
    web.mount("/", static)
    # The SDK's own Host/Origin check covers /mcp only, and only on a loopback address; HostCheck covers the whole
    # server, so it's switched off here.
    mcp_app = mcp_server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return Dispatcher(web, mcp_app, auth, closing, hosts)


class Flag:
    """A flag a signal handler can set. Not a threading.Event: setting one takes a lock, and a second signal (pkill
    hits both `uv run` and the server, and uv forwards its own) runs the handler again on the same thread while the
    first still holds that lock, which deadlocks the server for good."""

    def __init__(self) -> None:
        self.value = False

    def set(self) -> None:
        self.value = True

    def is_set(self) -> bool:
        return self.value


class Dispatcher:
    """Every request through the HostCheck first; then `/mcp` to mcplate (Bearer token only), everything else to the
    web app. Lifespan events go to mcplate, whose session manager needs them."""

    def __init__(self, web: ASGIApp, mcp_app: ASGIApp, auth: Auth, closing: Flag, hosts: Hosts) -> None:
        self.web = web
        self.mcp = mcp_app
        self.auth = auth
        self.closing = closing
        self.checked = HostCheck(self.route, hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.mcp(scope, receive, send)
            return
        await self.checked(scope, receive, send)

    async def route(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.auth.required and (header := proxy_header(scope)):
            message = (
                f"This server runs without a token (--no-auth), for this machine only, and doesn't answer through a "
                f"proxy (the request has {header}). Set TODOSMITH_TOKEN to put a proxy in front."
            )
            await JSONResponse({"error": message}, status_code=403)(scope, receive, send)
            return
        path = scope.get("path", "")
        if path == MCP_PATH or path.startswith(MCP_PATH + "/"):
            if not self.auth.bearer_ok(scope.get("headers", [])):
                await JSONResponse({"error": "unauthorized"}, status_code=401, headers={"www-authenticate": "Bearer"})(
                    scope, receive, send
                )
                return
            await self.mcp(scope, receive, send)
            return
        await self.web(scope, receive, send)


def serve_http(app: Dispatcher, host: str, port: int, trusted_proxies: list[str] | None = None) -> None:
    """`trusted_proxies`: the addresses whose X-Forwarded-For/-Proto headers are believed (default 127.0.0.1), so
    the log shows the real client and a request that came in over HTTPS counts as such."""
    import uvicorn

    class Server(uvicorn.Server):
        def handle_exit(self, sig: int, frame: object) -> None:
            app.closing.set()  # end the live-update streams, so the server stops at once
            super().handle_exit(sig, frame)  # type: ignore[arg-type]

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=5,
        proxy_headers=True,
        forwarded_allow_ips=trusted_proxies or ["127.0.0.1"],
    )
    with contextlib.suppress(KeyboardInterrupt):
        Server(config).run()
