"""What the browser tests share: the sample list, the token, the running server, and helpers to find things on the
page and drag them with a mouse or a finger."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Locator, Page

TOKEN = "test-token-0123456789-0123456789-abcdef"

SAMPLE = """\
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
"""


@dataclass
class Server:
    url: str
    file: Path

    def log(self) -> list[str]:
        out = subprocess.run(["git", "-C", str(self.file.parent), "log", "--format=%s"], capture_output=True, text=True)
        return out.stdout.splitlines()


def section(page: Page, title: str) -> Locator:
    return page.locator(f'#sections .section[data-title="{title}"]')


def item(page: Page, text: str) -> Locator:
    return page.locator(f'#sections .item:has(.item-text:text-is("{text}"))')


def texts(page: Page, title: str) -> list[str]:
    return section(page, title).locator(".item .item-text").all_inner_texts()


def mouse_drag(page: Page, src: Locator, dst: Locator, offset_y: float = 0.25) -> None:
    """Drag with the mouse from the middle of `src` to a point `offset_y` down `dst`."""
    a, b = src.bounding_box(), dst.bounding_box()
    assert a and b
    page.mouse.move(a["x"] + a["width"] / 2, a["y"] + a["height"] / 2)
    page.mouse.down()
    page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] * offset_y, steps=12)
    page.wait_for_timeout(100)
    page.mouse.up()


def touch_drag(page: Page, src: Locator, dst: Locator, offset_y: float = 0.2) -> None:
    """Drag with a finger, as real touch events (not mouse events made to look like them)."""
    a, b = src.bounding_box(), dst.bounding_box()
    assert a and b
    x0, y0 = a["x"] + a["width"] / 2, a["y"] + a["height"] / 2
    x1, y1 = b["x"] + b["width"] / 2, b["y"] + b["height"] * offset_y
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y0}]})
    for i in range(1, 13):
        point = {"x": x0 + (x1 - x0) * i / 12, "y": y0 + (y1 - y0) * i / 12}
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [point]})
        time.sleep(0.02)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def long_press(page: Page, target: Locator) -> None:
    box = target.bounding_box()
    assert box
    cdp = page.context.new_cdp_session(page)
    cdp.send(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": box["x"] + 30, "y": box["y"] + box["height"] / 2}]},
    )
    time.sleep(0.7)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def eventually(check: Callable[[], bool], timeout: float = 5.0) -> None:
    """Wait for something outside the page (the file, the git history) to catch up with what the page shows."""
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)
