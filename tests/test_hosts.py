"""Which names the server answers to: the rules (hosts.py), the server's answers in-process, and a real `todosmith
serve` for what only uvicorn does (forwarded headers) and for the command line."""

from __future__ import annotations

import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from todosmith.hosts import Hosts, PublicUrl, check_trusted_proxies, hostname, parse_public_urls
from todosmith.mcplate import build_server
from todosmith.service import TodoService
from todosmith.store import Store
from todosmith.web import COOKIE, build_app

TOKEN = "t" * 40
BEARER = {"authorization": f"Bearer {TOKEN}"}
SETTING = "TODOSMITH_PUBLIC_URL"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
}
ACCEPT = {"accept": "application/json, text/event-stream"}


# ---- the rules ----


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("todo.example.com", "todo.example.com"),
        ("Todo.Example.COM:8769", "todo.example.com"),
        ("todo.example.com.:443", "todo.example.com"),
        ("10.0.0.5:8769", "10.0.0.5"),
        ("[::1]:8769", "::1"),
        ("[fe80::1]", "fe80::1"),
        ("", None),
        ("todo.example.com:http", None),
        ("user@todo.example.com", None),
        ("todo.example.com/path", None),
        ("todo.example.com?x", None),
        (":8769", None),
    ],
)
def test_hostname(header: str, name: str | None) -> None:
    assert hostname(header) == name


def test_parse_public_urls() -> None:
    urls = parse_public_urls("https://Todo.Example.com, http://nas.local:8769/  https://todo.example.com", SETTING)
    assert urls == (PublicUrl("https", "todo.example.com", None), PublicUrl("http", "nas.local", 8769))
    assert [str(u) for u in urls] == ["https://todo.example.com", "http://nas.local:8769"]
    assert parse_public_urls(["https://a.example", "https://b.example,https://c.example"], SETTING) == (
        PublicUrl("https", "a.example", None),
        PublicUrl("https", "b.example", None),
        PublicUrl("https", "c.example", None),
    )
    assert str(parse_public_urls("https://[fd00::5]:8769", SETTING)[0]) == "https://[fd00::5]:8769"
    assert parse_public_urls("", SETTING) == ()
    assert parse_public_urls(" , ", SETTING) == ()


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("todo.example.com", "isn't a URL"),
        ("ftp://todo.example.com", "isn't a URL"),
        ("https://", "isn't a URL"),
        ("https://todo.example.com:port", "isn't a URL"),
        ("https://me@todo.example.com", "isn't a URL"),
        ("https://todo.example.com/?x=1", "isn't a URL"),
        ("https://todo.example.com/#x", "isn't a URL"),
        ("https://example.com/todo", "has a path"),
    ],
)
def test_bad_public_urls(value: str, problem: str) -> None:
    with pytest.raises(ValueError, match=f"{SETTING}: .*{problem}"):
        parse_public_urls(value, SETTING)


def test_names() -> None:
    hosts = Hosts(parse_public_urls("https://todo.example.com, http://nas.local:8769", SETTING), SETTING)
    for name in ("todo.example.com", "nas.local", "localhost", "127.0.0.1", "10.0.0.5", "::1", "fe80::1"):
        assert hosts.host_ok(name), name
    for name in (None, "", "evil.example", "example.com", "sub.todo.example.com", "localhost.evil.example"):
        assert not hosts.host_ok(name), name
    assert hosts.is_https_name("todo.example.com:8769") and hosts.is_https_name("TODO.example.com")
    assert not hosts.is_https_name("nas.local:8769") and not hosts.is_https_name("10.0.0.5")


def test_origins() -> None:
    hosts = Hosts(parse_public_urls("https://todo.example.com", SETTING), SETTING)
    # the web app itself: same name as the request, whatever it is
    assert hosts.origin_ok("http://10.0.0.5:8769", "10.0.0.5")
    assert hosts.origin_ok("https://todo.example.com:8769", "todo.example.com")
    # a known name, also when a proxy sends another Host (nginx sends its upstream's by default)
    assert hosts.origin_ok("https://todo.example.com", "127.0.0.1")
    # pages on this machine (an MCP inspector, say)
    assert hosts.origin_ok("http://localhost:6274", "10.0.0.5")
    # anything else
    assert not hosts.origin_ok("https://evil.example", "todo.example.com")
    assert not hosts.origin_ok("http://10.0.0.6:8769", "10.0.0.5")  # another machine, even by its address
    assert not hosts.origin_ok("null", "10.0.0.5")
    assert not hosts.origin_ok("file://", "10.0.0.5")
    assert not hosts.origin_ok("chrome-extension://abc", "10.0.0.5")
    assert not hosts.origin_ok("https://[bad", "10.0.0.5")


def test_trusted_proxies() -> None:
    assert check_trusted_proxies("127.0.0.1", "S") == ["127.0.0.1"]
    assert check_trusted_proxies("172.16.0.0/12, ::1 10.0.0.1", "S") == ["172.16.0.0/12", "::1", "10.0.0.1"]
    assert check_trusted_proxies("*", "S") == ["*"]
    with pytest.raises(ValueError, match="'caddy' isn't an IP address"):
        check_trusted_proxies("caddy", "S")
    with pytest.raises(ValueError, match="S is empty"):
        check_trusted_proxies(" , ", "S")


# ---- the server's answers, in-process ----


@pytest.fixture
def service(make_store: Callable[..., Store]) -> TodoService:
    return TodoService(make_store())


@pytest.fixture
def app_for(service: TodoService) -> Callable[..., TestClient]:
    def make(base_url: str, public: str = "", token: str | None = TOKEN) -> TestClient:
        app = build_app(service, token, build_server(service), parse_public_urls(public, SETTING))
        return TestClient(app, base_url=base_url)

    return make


def test_unknown_names_are_refused_everywhere(app_for: Callable[..., TestClient]) -> None:
    with app_for("http://evil.example:8769") as c:
        for path in ("/", "/healthz", "/api/whoami", "/manifest.webmanifest"):
            r = c.get(path)
            assert r.status_code == 421, path
            error = r.json()["error"]
            assert "TODOSMITH_PUBLIC_URL" in error and "https://evil.example" in error
            assert "pass on the Host the browser sent" in error
        assert c.get("/api/list", headers=BEARER).status_code == 421
        assert c.post("/mcp", json=INIT, headers={**ACCEPT, **BEARER}).status_code == 421


def test_known_names(app_for: Callable[..., TestClient]) -> None:
    for base in ("http://127.0.0.1:8769", "http://localhost:8769", "http://[::1]:8769", "http://192.168.1.5:8769"):
        with app_for(base) as c:
            assert c.get("/api/list", headers=BEARER).status_code == 200, base
            assert c.post("/mcp", json=INIT, headers={**ACCEPT, **BEARER}).status_code == 200, base
    with app_for("https://todo.example.com:8769", public="https://todo.example.com:8769") as c:
        assert c.get("/healthz").status_code == 200
        r = c.post("/mcp", json=INIT, headers={**ACCEPT, **BEARER})
        assert r.status_code == 200 and "mcplate" in r.text  # the SDK's own check (loopback names only) is off
    with app_for("http://nas.local:8769") as c:
        assert c.get("/healthz").status_code == 421  # a name in your network's DNS must be listed too


def test_no_auth_server_is_safe_from_rebinding(app_for: Callable[..., TestClient]) -> None:
    """A page on evil.example that points its name at 127.0.0.1 reaches the server with Host: evil.example."""
    with app_for("http://evil.example:8769", token=None) as c:
        assert c.get("/api/list").status_code == 421
        assert c.post("/api/add", json={"text": "pwned"}).status_code == 421
    with app_for("http://127.0.0.1:8769", token=None) as c:
        assert c.get("/api/list").status_code == 200


@pytest.mark.parametrize(
    "header", ["x-forwarded-for", "X-Forwarded-Proto", "forwarded", "x-forwarded-host", "x-real-ip"]
)
def test_no_auth_server_refuses_proxied_requests(app_for: Callable[..., TestClient], header: str) -> None:
    """Behind a proxy that sends its requests to 127.0.0.1, the name check can't tell; the proxy's headers can."""
    with app_for("http://127.0.0.1:8769", token=None) as c:
        for path in ("/api/list", "/healthz", "/"):
            r = c.get(path, headers={header: "203.0.113.5"})
            assert r.status_code == 403 and "--no-auth" in r.json()["error"], path
        assert c.post("/mcp", json=INIT, headers={**ACCEPT, header: "203.0.113.5"}).status_code == 403
        assert c.get("/api/list").status_code == 200  # from this machine, without a proxy
    with app_for("http://127.0.0.1:8769") as c:  # with a token, proxies are fine
        assert c.get("/api/list", headers={**BEARER, header: "203.0.113.5"}).status_code == 200


def test_origins_of_pages(app_for: Callable[..., TestClient]) -> None:
    with app_for("http://192.168.1.5:8769") as c:
        same = {"origin": "http://192.168.1.5:8769"}
        assert c.post("/api/session", json={"token": TOKEN}, headers=same).status_code == 200
        r = c.post("/api/add", json={"text": "x"}, headers={**BEARER, "origin": "https://evil.example"})
        assert r.status_code == 403 and "evil.example" in r.json()["error"]
        assert c.get("/api/list", headers={**BEARER, "origin": "null"}).status_code == 403
        assert c.get("/api/list", headers=BEARER).status_code == 200  # no Origin: not a web page, or same-origin GET


def test_cookie_is_secure_over_https(app_for: Callable[..., TestClient]) -> None:
    def cookie(c: TestClient) -> str:
        r = c.post("/api/session", json={"token": TOKEN})
        assert r.status_code == 200 and COOKIE in r.headers["set-cookie"]
        return r.headers["set-cookie"]

    with app_for("http://127.0.0.1:8769") as c:
        assert "Secure" not in cookie(c)
    with app_for("https://127.0.0.1:8769") as c:  # the request itself is HTTPS
        assert "Secure" in cookie(c)
    # behind a proxy: plain HTTP from the proxy, but the name is a public HTTPS address
    with app_for("http://todo.example.com:8769", public="https://todo.example.com") as c:
        assert "Secure" in cookie(c)
    with app_for("http://nas.local:8769", public="http://nas.local:8769") as c:
        assert "Secure" not in cookie(c)


# ---- a real server: forwarded headers and the command line ----


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _todosmith() -> str:
    return str(Path(sys.executable).with_name("todosmith"))


@pytest.fixture
def serve(tmp_path: Path) -> Iterator[Callable[..., int]]:
    """Start `todosmith serve` with extra arguments and environment; returns its port."""
    procs: list[subprocess.Popen[bytes]] = []
    data = tmp_path / "todo"

    def start(*args: str, **env: str) -> int:
        full = {**os.environ, "TODOSMITH_DATA": str(data), "TODOSMITH_TOKEN": TOKEN, "TZ": "UTC", **env}
        if not data.exists():
            subprocess.run([_todosmith(), "init"], env=full, check=True, capture_output=True)
        port = _free_port()
        cmd = [_todosmith(), "serve", "--port", str(port), *args]
        proc = subprocess.Popen(cmd, env=full, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(proc)
        for _ in range(80):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                return port
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the server didn't start")

    yield start
    for proc in procs:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)


def _request(
    port: int, method: str, path: str, headers: dict[str, str], body: object = None
) -> http.client.HTTPResponse:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    payload = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=payload, headers={"content-type": "application/json", **headers})
    response = conn.getresponse()
    response.read()
    return response


def test_forwarded_proto_counts_only_from_trusted_proxies(serve: Callable[..., int]) -> None:
    def secure(port: int) -> bool:
        r = _request(port, "POST", "/api/session", {"x-forwarded-proto": "https"}, {"token": TOKEN})
        assert r.status == 200
        return "Secure" in (r.getheader("set-cookie") or "")

    assert secure(serve())  # the default trusts 127.0.0.1, where this request comes from
    assert not secure(serve("--trusted-proxies", "10.9.9.9"))
    assert secure(serve(TODOSMITH_TRUSTED_PROXIES="127.0.0.0/8"))


def test_public_url_from_the_command_line_and_the_environment(serve: Callable[..., int]) -> None:
    named = {"host": "todo.example.com:8769"}
    port = serve()
    assert _request(port, "GET", "/healthz", named).status == 421
    port = serve("--public-url", "https://todo.example.com", "--public-url", "http://nas.local")
    assert _request(port, "GET", "/healthz", named).status == 200
    assert _request(port, "GET", "/healthz", {"host": "nas.local"}).status == 200
    port = serve(TODOSMITH_PUBLIC_URL="https://other.example, https://todo.example.com")
    assert _request(port, "GET", "/healthz", named).status == 200
    # the command line replaces the environment, it doesn't add to it
    port = serve("--public-url", "https://other.example", TODOSMITH_PUBLIC_URL="https://todo.example.com")
    assert _request(port, "GET", "/healthz", named).status == 421


@pytest.mark.parametrize(
    ("args", "env", "message"),
    [
        (["--public-url", "todo.example.com"], {}, "TODOSMITH_PUBLIC_URL: 'todo.example.com' isn't a URL"),
        ([], {"TODOSMITH_PUBLIC_URL": "https://example.com/todo"}, "has a path"),
        (["--trusted-proxies", "caddy"], {}, "TODOSMITH_TRUSTED_PROXIES: 'caddy' isn't an IP address"),
        (
            ["--no-auth", "--public-url", "https://todo.example.com"],
            {"TODOSMITH_TOKEN": ""},
            "--no-auth doesn't go with TODOSMITH_PUBLIC_URL",
        ),
    ],
)
def test_bad_settings_stop_the_server(tmp_path: Path, args: list[str], env: dict[str, str], message: str) -> None:
    full = {**os.environ, "TODOSMITH_DATA": str(tmp_path / "todo"), "TODOSMITH_TOKEN": TOKEN, **env}
    subprocess.run([_todosmith(), "init"], env=full, check=True, capture_output=True)
    r = subprocess.run([_todosmith(), "serve", "--port", "0", *args], env=full, capture_output=True, text=True)
    assert r.returncode == 2
    assert message in r.stderr
