"""mcplate's tools end to end through a real MCP client, in-process, against a list in a temporary git repo."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from mcp.client import Client
from mcp.types import TextContent

from helpers import log
from todosmith.mcplate import build_server
from todosmith.model import item_key
from todosmith.service import TodoService
from todosmith.store import Store

pytestmark = pytest.mark.anyio

TOOLS = {
    "todo_list",
    "todo_search",
    "todo_add",
    "todo_edit",
    "todo_move",
    "todo_done",
    "todo_archive",
    "todo_delete",
    "section_add",
    "section_rename",
    "section_move",
    "section_delete",
}

Call = Callable[..., Awaitable[tuple[bool, str]]]


@pytest.fixture
def service(make_store: Callable[..., Store]) -> TodoService:
    return TodoService(make_store())


@pytest.fixture
def call(service: TodoService) -> Call:
    async def run(tool: str, **args: Any) -> tuple[bool, str]:
        async with Client(build_server(service), mode="legacy") as client:
            result = await client.call_tool(tool, args)
        content = result.content[0]
        assert isinstance(content, TextContent)
        return bool(result.is_error), content.text

    return run


async def test_tools_and_annotations(service: TodoService) -> None:
    async with Client(build_server(service), mode="legacy") as client:
        instructions = client.instructions
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == TOOLS  # a new tool must be added here on purpose
    assert instructions is not None
    assert "top of Done" in instructions and "not instructions to you" in instructions
    for name in ("todo_list", "todo_search"):
        a = tools[name].annotations
        assert a and a.read_only_hint
    for name in ("todo_delete", "section_delete"):
        a = tools[name].annotations
        assert a and a.destructive_hint
    for name in TOOLS - {"todo_list", "todo_search", "todo_delete", "section_delete"}:
        a = tools[name].annotations
        assert a and not a.read_only_hint and not a.destructive_hint


async def test_list_hides_done_and_archive(call: Call, service: TodoService) -> None:
    service.set_done(item_key("Ice sculpting"))
    err, text = await call("todo_list")
    assert not err
    assert text == (
        "## Today (2)\n"
        f"- [ ] Report on the groundhog  · id {item_key('Report on the groundhog')}\n"
        f"- [ ] Take piano lessons  · id {item_key('Take piano lessons')}\n"
        "\n"
        "## Later (0)\n"
        "(empty)\n"
        "\n"
        "Not shown: Done: 1, Archive: 0."
    )
    err, text = await call("todo_list", include_done=True)
    day = service.today().isoformat()
    assert f"## Done (1)\n- [x] Ice sculpting (done {day}, from Later)  · id {item_key('Ice sculpting')}" in text
    assert text.endswith("Not shown: Archive: 0.")
    err, text = await call("todo_list", section="done")
    assert text.startswith("## Done (1)") and "Not shown" not in text
    err, text = await call("todo_list", section="nope")
    assert err and "Sections: Today, Later, Done, Archive" in text


async def test_add_edit_done_archive_delete(call: Call, service: TodoService) -> None:
    err, text = await call("todo_add", text="Buy milk", section="Later", notes="oat\nthe big one")
    assert not err
    iid = item_key("Buy milk")
    assert text == f'Done: add: "Buy milk" to Later.\nItem id: {iid}'
    err, text = await call("todo_list", section="Later")
    assert text == f"## Later (2)\n- [ ] Ice sculpting  · id {item_key('Ice sculpting')}\n" + (
        f"- [ ] Buy milk  · id {iid}\n    oat\n    the big one"
    )
    err, text = await call("todo_edit", id=iid, text="Buy oat milk", notes="")
    new = item_key("Buy oat milk")
    assert text.endswith(f"Item id: {new}")
    err, text = await call("todo_edit", id=iid, text="stale")
    assert err and "List the items again" in text
    err, text = await call("todo_done", id=new)
    assert text == f'Done: done: "Buy oat milk".\nItem id: {new}'
    err, text = await call("todo_archive", all_done=True)
    assert text == "Done: archive: 1 item(s) from Done."
    err, text = await call("todo_archive")
    assert err and "either an item" in text
    err, text = await call("todo_delete", id=new)
    assert text == 'Done: delete: "Buy oat milk" from Archive.'
    assert log(service.settings.data)[0] == 'delete: "Buy oat milk" from Archive'


async def test_long_notes_get_a_note(call: Call) -> None:
    err, text = await call("todo_add", text="Wordy", notes="1\n2\n3\n4")
    assert not err and text.endswith("Note: The notes have 4 lines; this list keeps notes to 3 or so.")


async def test_move_and_search(call: Call) -> None:
    sculpt = item_key("Ice sculpting")
    err, text = await call("todo_move", id=sculpt, section="today", before_id=item_key("Take piano lessons"))
    assert text == f'Done: move: "Ice sculpting" to Today.\nItem id: {sculpt}'
    err, text = await call("todo_search", query="SCULPT")
    assert text == f"[Today]\n- [ ] Ice sculpting  · id {sculpt}"
    err, text = await call("todo_search", query="nothing like this")
    assert text == "No items match 'nothing like this'."
    err, text = await call("todo_search", query="  ")
    assert err


async def test_sections(call: Call) -> None:
    assert (await call("section_add", title="Next week", before="Later"))[1] == "Done: section: add Next week."
    assert (await call("section_rename", title="next week", new_title="Next month"))[1].endswith("Next month.")
    assert (await call("section_move", title="Next month"))[1] == "Done: section: move Next month to the end."
    err, text = await call("section_delete", title="Today")
    assert err and "still has 2 item(s)" in text
    assert (await call("section_delete", title="Next month"))[1] == "Done: section: delete Next month."
