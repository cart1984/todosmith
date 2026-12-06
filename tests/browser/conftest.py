"""Browser tests of the web app, with Playwright: each test gets its own server, on a free port, with a fresh sample
list, and a signed-in desktop or phone page.

They're marked `browser` and skipped by a plain `pytest`; run them with `pytest -m browser` (Chromium has to be
installed once: `uv run playwright install chromium`). `--readme-shots=DIR` (with the `=`) saves the README's
screenshots there.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest
from browser_helpers import SAMPLE, TOKEN, Server
from playwright.sync_api import Browser, Page, expect


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    browser = [item for item in items if here in Path(item.path).parents]
    for item in browser:
        item.add_marker(pytest.mark.browser)
    # Last, when run together with the other tests: Playwright's sync API keeps an event loop running for the rest of
    # the session, and the async tests after it couldn't start their own.
    items[:] = [item for item in items if item not in browser] + browser


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    data = tmp_path / "todo"
    data.mkdir()
    (data / "todo.md").write_text(SAMPLE)
    env = {**os.environ, "TODOSMITH_DATA": str(data), "TODOSMITH_TOKEN": TOKEN, "TZ": "America/New_York"}
    todosmith = str(Path(sys.executable).with_name("todosmith"))
    subprocess.run([todosmith, "init"], env=env, check=True, capture_output=True)
    port = _free_port()
    proc = subprocess.Popen(
        [todosmith, "serve", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    url = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(url + "healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("the server didn't start")
        yield Server(url, data / "todo.md")
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)


def _open(browser: Browser, server: Server, sign_in: bool, **context: object) -> Iterator[Page]:
    ctx = browser.new_context(base_url=server.url, **context)  # type: ignore[arg-type]
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if sign_in:
        assert ctx.request.post(server.url + "api/session", data={"token": TOKEN}).ok
    page.goto(server.url)
    if sign_in:
        expect(page.locator("#app")).to_be_visible()
        expect(page.locator("#live")).to_have_class("live on", timeout=5000)
    yield page
    ctx.close()
    assert not errors, errors


@pytest.fixture
def desktop(browser: Browser, server: Server) -> Iterator[Page]:
    yield from _open(browser, server, True, viewport={"width": 1280, "height": 900})


@pytest.fixture
def signed_out(browser: Browser, server: Server) -> Iterator[Page]:
    yield from _open(browser, server, False, viewport={"width": 1280, "height": 900})


@pytest.fixture
def phone(browser: Browser, server: Server) -> Iterator[Page]:
    yield from _open(
        browser,
        server,
        True,
        viewport={"width": 412, "height": 915},
        device_scale_factor=2.6,
        is_mobile=True,
        has_touch=True,
        color_scheme="dark",
    )


@pytest.fixture
def readme_shots(request: pytest.FixtureRequest) -> Path | None:
    return request.config.getoption("--readme-shots")
