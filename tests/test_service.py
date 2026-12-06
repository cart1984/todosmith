from __future__ import annotations

from collections.abc import Callable

import pytest

from helpers import log
from todosmith.model import NotFound, item_key
from todosmith.service import TodoService
from todosmith.store import Store


@pytest.fixture
def service(make_store: Callable[..., Store]) -> TodoService:
    return TodoService(make_store(note_lines=2))


def test_snapshot(service: TodoService) -> None:
    snap = service.snapshot()
    assert snap["version"] == service.store.version
    assert snap["title"] == "To-do"
    assert [(s["title"], s["kind"]) for s in snap["sections"]] == [
        ("Today", None),
        ("Later", None),
        ("Done", "done"),
        ("Archive", "archive"),
    ]
    first = snap["sections"][0]["items"][0]
    assert first == {
        "id": item_key("Report on the groundhog"),
        "text": "Report on the groundhog",
        "notes": [],
        "done": False,
        "done_on": None,
        "done_from": None,
    }


def test_add_edit_done_with_ids_and_warnings(service: TodoService) -> None:
    r = service.add("Buy milk", "Later", notes="one\ntwo\nthree")
    assert r.id is not None and r.id == item_key("Buy milk")
    assert r.warnings == ["The notes have 3 lines; this list keeps notes to 2 or so."]
    assert r.as_dict() == {
        "message": 'add: "Buy milk" to Later',
        "version": r.version,
        "id": r.id,
        "warnings": r.warnings,
    }
    r2 = service.edit(r.id, text="Buy oat milk", notes="")
    assert r2.id is not None and r2.id == item_key("Buy oat milk") and r2.warnings == []
    r3 = service.set_done(r2.id)
    assert r3.message == 'done: "Buy oat milk"'
    done = service.snapshot()["sections"][2]["items"][0]
    assert done["done"] and done["done_on"] == service.today().isoformat() and done["done_from"] == "Later"
    assert log(service.settings.data)[:3] == [
        'done: "Buy oat milk"',
        'edit: "Buy oat milk" (was "Buy milk")',
        'add: "Buy milk" to Later',
    ]
    with pytest.raises(NotFound):
        service.edit(r.id, text="stale")


def test_move_archive_delete_and_sections(service: TodoService) -> None:
    piano = item_key("Take piano lessons")
    service.move(piano, "Later", position="top")
    service.archive(piano)
    service.set_done(item_key("Ice sculpting"))
    assert service.archive_done().message == "archive: 1 item(s) from Done"
    service.delete(piano)
    service.add_section("Next week", before="Later")
    service.rename_section("Next week", "Next month")
    service.move_section("Next month")
    service.delete_section("Next month")
    titles = [[i["text"] for i in s["items"]] for s in service.snapshot()["sections"]]
    assert titles == [["Report on the groundhog"], [], [], ["Ice sculpting"]]
