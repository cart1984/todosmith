"""The HTTP server in-process: sign-in, the JSON API, live updates, static files and /mcp."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from starlette.testclient import TestClient

from todosmith.mcplate import build_server
from todosmith.model import item_key
from todosmith.service import TodoService
from todosmith.store import Store
from todosmith.web import COOKIE, build_app, check_token

TOKEN = "t" * 40
BEARER = {"authorization": f"Bearer {TOKEN}"}
LOCAL = "http://127.0.0.1:8769"


@pytest.fixture
def service(make_store: Callable[..., Store]) -> TodoService:
    return TodoService(make_store())


@pytest.fixture
def client(service: TodoService) -> Iterator[TestClient]:
    with TestClient(build_app(service, TOKEN, build_server(service)), base_url=LOCAL) as c:
        yield c


def test_check_token() -> None:
    check_token("127.0.0.1", None, allow_no_auth=True)
    check_token("0.0.0.0", TOKEN, allow_no_auth=False)
    with pytest.raises(ValueError, match="needs a token"):
        check_token("0.0.0.0", None, allow_no_auth=True)
    with pytest.raises(ValueError, match="too short"):
        check_token("127.0.0.1", "short", allow_no_auth=False)
    with pytest.raises(ValueError, match="needs a token"):
        check_token("127.0.0.1", None, allow_no_auth=False)


def test_open_paths(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and "app.js" in page.text
    assert client.get("/manifest.webmanifest").headers["content-type"] == "application/manifest+json"
    assert client.get("/api/whoami").json() == {"signed_in": False, "auth": True}


def test_api_needs_a_sign_in(client: TestClient) -> None:
    assert client.get("/api/list").status_code == 401
    assert client.post("/api/add", json={"text": "x"}).status_code == 401
    assert client.get("/api/list", headers={"authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/api/list", headers=BEARER)
    assert r.status_code == 200
    assert r.json()["config"]["done"] == "Done"
    assert [s["title"] for s in r.json()["list"]["sections"]] == ["Today", "Later", "Done", "Archive"]


def test_sign_in_with_the_token_gives_a_cookie(client: TestClient) -> None:
    r = client.post("/api/session", json={"token": "wrong"})
    assert r.status_code == 401 and COOKIE not in r.cookies
    r = client.post("/api/session", json={"token": f" {TOKEN} "})
    assert r.status_code == 200
    header = r.headers["set-cookie"]
    assert "HttpOnly" in header and "SameSite=strict" in header and "Max-Age=34560000" in header
    assert TOKEN not in header  # the cookie holds a value derived from the token, not the token
    assert client.get("/api/whoami").json()["signed_in"] is True
    assert client.get("/api/list").status_code == 200
    # the cookie doesn't open /mcp: agents use the token
    assert client.post("/mcp", json={}).status_code == 401
    client.delete("/api/session")
    assert client.get("/api/list").status_code == 401


def test_changes_need_json(client: TestClient) -> None:
    r = client.post("/api/add", data={"text": "from a form"}, headers=BEARER)  # type: ignore[arg-type]
    assert r.status_code == 400 and "JSON" in r.json()["error"]
    r = client.post("/api/add", content=b"[1]", headers={**BEARER, "content-type": "application/json"})
    assert r.status_code == 400 and "JSON object" in r.json()["error"]


def test_changes(client: TestClient) -> None:
    def post(path: str, **data: object) -> dict:
        r = client.post(path, json=data, headers=BEARER)
        assert r.status_code == 200, r.text
        return r.json()

    out = post("/api/add", text="Buy milk", section="Later", notes=["oat"], position="top")
    iid = item_key("Buy milk")
    assert out["result"] == {"message": 'add: "Buy milk" to Later', "version": out["list"]["version"], "id": iid}
    later = out["list"]["sections"][1]
    assert later["items"][0] == {
        "id": iid,
        "text": "Buy milk",
        "notes": ["oat"],
        "done": False,
        "done_on": None,
        "done_from": None,
    }
    out = post("/api/edit", id=iid, text="Buy oat milk")
    new = out["result"]["id"]
    post("/api/move", id=new, section="Today", before_id=item_key("Report on the groundhog"))
    out = post("/api/done", id=new)
    assert out["list"]["sections"][2]["items"][0]["text"] == "Buy oat milk"
    post("/api/done", id=new, done=False)
    post("/api/archive", id=new)
    post("/api/archive-done")
    post("/api/delete", id=new)
    post("/api/section/add", title="Next week", before="Later")
    post("/api/section/rename", title="Next week", new_title="Next month")
    post("/api/section/move", title="Next month")
    out = post("/api/section/delete", title="Next month")
    assert [s["title"] for s in out["list"]["sections"]] == ["Today", "Later", "Done", "Archive"]


def test_errors(client: TestClient) -> None:
    r = client.post("/api/edit", json={"id": "deadbeef", "text": "x"}, headers=BEARER)
    assert r.status_code == 404 and "List the items again" in r.json()["error"]
    r = client.post("/api/add", json={"text": " "}, headers=BEARER)
    assert r.status_code == 400 and "needs some text" in r.json()["error"]
    r = client.post("/api/add", json={"text": 5}, headers=BEARER)
    assert r.status_code == 400 and "must be text" in r.json()["error"]
    r = client.post("/api/done", json={"id": item_key("Ice sculpting"), "done": "no"}, headers=BEARER)
    assert r.status_code == 400 and "true or false" in r.json()["error"]


def test_status(client: TestClient, service: TodoService) -> None:
    st = client.get("/api/status", headers=BEARER).json()
    assert st["git"] is True and st["branch"] == "main" and st["remote"] is False and st["problem"] is None
    assert st["version"] == service.store.version


def test_events_start_with_the_current_version(service: TodoService) -> None:
    app = build_app(service, TOKEN, build_server(service))
    with TestClient(app, base_url=LOCAL) as c, c.stream("GET", "/api/events", headers=BEARER) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = r.iter_lines()
        assert next(lines) == "event: version"
        assert next(lines) == f"data: {service.store.version}"


def test_mcp_over_http(client: TestClient) -> None:
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    accept = {"accept": "application/json, text/event-stream"}
    assert client.post("/mcp", json=init, headers=accept).status_code == 401
    r = client.post("/mcp", json=init, headers={**accept, **BEARER})
    assert r.status_code == 200 and "mcplate" in r.text


def test_no_auth_on_loopback(service: TodoService) -> None:
    with TestClient(build_app(service, None, build_server(service)), base_url=LOCAL) as c:
        assert c.get("/api/whoami").json() == {"signed_in": True, "auth": False}
        assert c.get("/api/list").status_code == 200


def test_shutdown_flag_takes_no_lock(service: TodoService) -> None:
    """The signal handler sets it, possibly twice in a row on the same thread: it must never block."""
    app = build_app(service, TOKEN, build_server(service))
    assert not app.closing.is_set()
    app.closing.set()
    app.closing.set()
    assert app.closing.is_set()
    assert not hasattr(app.closing, "_cond")  # not a threading.Event, whose set() takes a lock
