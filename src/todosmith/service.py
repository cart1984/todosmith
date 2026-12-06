"""The list's operations on top of the store: what the HTTP API, the web app and mcplate all call."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from todosmith import ops
from todosmith.model import Document, Item
from todosmith.store import Store


@dataclass(frozen=True)
class Result:
    message: str  # what changed, in one line (also the commit message)
    version: str  # the list's version afterwards
    id: str | None = None  # the item's id afterwards, when an item was added or changed
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"message": self.message, "version": self.version}
        if self.id is not None:
            out["id"] = self.id
        if self.warnings:
            out["warnings"] = self.warnings
        return out


# What an operation gives back: the item it added or changed (or its id, or None), and the one-line summary.
Outcome = tuple[Item | str | None, str]


class TodoService:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.settings = store.settings
        self.names = store.settings.names

    def today(self) -> date:
        return datetime.now(self.settings.zone).date()

    # ---- reading ----

    def snapshot(self) -> dict[str, Any]:
        """The whole list: sections in file order, with their items."""
        doc, version = self.store.read()
        ids = {id(item): iid for _, item, iid in doc.all_items()}
        sections = [
            {
                "title": s.title,
                "kind": ops.kind(s, self.names),
                "items": [
                    {
                        "id": ids[id(item)],
                        "text": item.text,
                        "notes": list(item.notes),
                        "done": item.checked,
                        "done_on": item.done_on.isoformat() if item.done_on else None,
                        "done_from": item.done_from,
                    }
                    for item in s.items
                ],
            }
            for s in doc.sections
        ]
        title = next((line[2:].strip() for line in doc.preamble if line.startswith("# ")), "") or "To-do"
        return {"version": version, "title": title, "sections": sections}

    # ---- changing items ----

    def add(
        self,
        text: str,
        section: str | None = None,
        notes: str | list[str] | None = None,
        position: str = "bottom",
        before_id: str | None = None,
    ) -> Result:
        return self._apply(lambda doc: ops.add(doc, text, section, notes, position, before_id, self.names))

    def edit(self, item_id: str, text: str | None = None, notes: str | list[str] | None = None) -> Result:
        return self._apply(lambda doc: ops.edit(doc, item_id, text, notes))

    def move(self, item_id: str, section: str, position: str = "bottom", before_id: str | None = None) -> Result:
        return self._apply(
            lambda doc: (item_id, ops.move(doc, item_id, section, position, before_id, self.today(), self.names))
        )

    def set_done(self, item_id: str, done: bool = True) -> Result:
        return self._apply(lambda doc: (item_id, ops.set_done(doc, item_id, done, self.today(), self.names)))

    def archive(self, item_id: str) -> Result:
        return self._apply(lambda doc: (item_id, ops.archive(doc, item_id, self.names)))

    def archive_done(self) -> Result:
        return self._apply(lambda doc: (None, ops.archive_done(doc, self.names)[1]))

    def delete(self, item_id: str) -> Result:
        return self._apply(lambda doc: (None, ops.delete(doc, item_id)))

    # ---- sections ----

    def add_section(self, title: str, before: str | None = None) -> Result:
        return self._apply(lambda doc: (None, ops.add_section(doc, title, before)))

    def rename_section(self, title: str, new_title: str) -> Result:
        return self._apply(lambda doc: (None, ops.rename_section(doc, title, new_title)))

    def move_section(self, title: str, before: str | None = None) -> Result:
        return self._apply(lambda doc: (None, ops.move_section(doc, title, before)))

    def delete_section(self, title: str) -> Result:
        return self._apply(lambda doc: (None, ops.delete_section(doc, title)))

    # ---- plumbing ----

    def _apply(self, op: Callable[[Document], Outcome]) -> Result:
        def fn(doc: Document) -> tuple[tuple[str | None, str, list[str]], str]:
            item, message = op(doc)
            if not isinstance(item, Item):
                return (item, message, []), message
            return (doc.id_of(item), message, self.settings.note_warnings(item.notes)), message

        (iid, message, warnings), version = self.store.change(fn)
        return Result(message, version, iid, warnings)
