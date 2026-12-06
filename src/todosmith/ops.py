"""What you can do with the list: the same operations for the web app, the HTTP API and mcplate.

Each operation changes a parsed `Document` in place and returns a one-line summary, used as the commit message.

Two sections are special, found by name: **Done** (ticked items go to its top) and **Archive** (archived items go to
its top). Either is created when it's first needed: Done before Archive, Archive at the end.

- Ticking an item stamps today's date and the section it came from, `(done 2026-12-04, from This week)`, and moves
  it to the top of Done; a ticked item already in Done or Archive stays where it is. Ticking it again later
  overwrites the date.
- Unticking an item in Done or Archive moves it back to the top of the section it came from, or of the first other
  section if that one is gone (or the stamp doesn't say); elsewhere it stays in place.
- Moving an open item into Done ticks it the same way; moving an item out of Done or Archive into another section
  unticks it.
- Archiving moves an item, done or not, to the top of Archive.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from todosmith.model import Document, Item, ListError, Section, clean_notes, clean_text, clean_title

Kind = Literal["done", "archive"] | None


@dataclass(frozen=True)
class Names:
    """The names of the two special sections."""

    done: str = "Done"
    archive: str = "Archive"


def kind(section: Section, names: Names) -> Kind:
    title = " ".join(section.title.split()).casefold()
    if title == names.done.casefold():
        return "done"
    if title == names.archive.casefold():
        return "archive"
    return None


def _quote(text: str, limit: int = 60) -> str:
    return f'"{text if len(text) <= limit else text[: limit - 1] + "…"}"'


def done_section(doc: Document, names: Names) -> Section:
    if doc.has_section(names.done):
        return doc.section(names.done)
    return doc.add_section(names.done, before=names.archive if doc.has_section(names.archive) else None)


def archive_section(doc: Document, names: Names) -> Section:
    if doc.has_section(names.archive):
        return doc.section(names.archive)
    return doc.add_section(names.archive)


def first_open_section(doc: Document, names: Names) -> Section:
    for s in doc.sections:
        if kind(s, names) is None:
            return s
    return doc.add_section("To do", before=doc.sections[0].title if doc.sections else None)


def return_section(doc: Document, item: Item, names: Names) -> Section:
    """Where an unticked item goes back to: the section it was ticked in, if that's still an ordinary section."""
    if item.done_from and doc.has_section(item.done_from):
        try:
            section = doc.section(item.done_from)
        except ListError:  # two sections with that name
            section = None
        if section is not None and kind(section, names) is None:
            return section
    return first_open_section(doc, names)


def _place(doc: Document, item: Item, section: Section, position: str, before_id: str | None) -> None:
    before = doc.find(before_id)[1] if before_id else None
    doc.insert(section, item, position, before)


# ---- items ----


def add(
    doc: Document,
    text: str,
    section: str | None = None,
    notes: str | list[str] | None = None,
    position: str = "bottom",
    before_id: str | None = None,
    names: Names = Names(),
) -> tuple[Item, str]:
    target = doc.section(section) if section else first_open_section(doc, names)
    item = Item(text=clean_text(text), notes=clean_notes(notes))
    _place(doc, item, target, position, before_id)
    return item, f"add: {_quote(item.text)} to {target.title}"


def edit(
    doc: Document, item_id: str, text: str | None = None, notes: str | list[str] | None = None
) -> tuple[Item, str]:
    if text is None and notes is None:
        raise ListError("Nothing to change: give a new text, new notes, or both.")
    section, item = doc.find(item_id)
    changes: dict[str, object] = {}
    if text is not None:
        changes["text"] = clean_text(text)
    if notes is not None:
        changes["notes"] = clean_notes(notes)
    new = item.changed(**changes)
    if new.lines() == item.lines():
        return item, f"edit: {_quote(item.text)} (no change)"
    doc.replace_item(section, item, new)
    return new, f"edit: {_quote(new.text)}" + (f" (was {_quote(item.text)})" if new.text != item.text else "")


def move(
    doc: Document,
    item_id: str,
    section: str,
    position: str = "bottom",
    before_id: str | None = None,
    today: date | None = None,
    names: Names = Names(),
) -> str:
    source, item = doc.find(item_id)
    target = doc.section(section)
    before = doc.find(before_id)[1] if before_id else None
    if before is item:
        return f"move: {_quote(item.text)} (no change)"
    moved = item
    if kind(target, names) == "done" and not item.checked:
        came_from = source.title if kind(source, names) is None else item.done_from
        moved = item.changed(checked=True, done_on=today or date.today(), done_from=came_from)
    elif kind(target, names) == "done" and kind(source, names) is None:  # ticked in place, now moved: remember where
        moved = item.changed(done_from=source.title)
    elif kind(source, names) is not None and kind(target, names) is None and item.checked:
        moved = item.changed(checked=False, done_on=None, done_from=None)
    doc.remove(source, item)
    doc.insert(target, moved, position, before)
    return f"move: {_quote(item.text)} to {target.title}"


def set_done(doc: Document, item_id: str, done: bool = True, today: date | None = None, names: Names = Names()) -> str:
    section, item = doc.find(item_id)
    if done:
        if kind(section, names) is not None:
            doc.replace_item(section, item, item.changed(checked=True, done_on=today or date.today()))
        else:
            ticked = item.changed(checked=True, done_on=today or date.today(), done_from=section.title)
            target = done_section(doc, names)
            doc.remove(section, item)
            doc.insert(target, ticked, "top")
        return f"done: {_quote(item.text)}"
    if not item.checked and item.done_on is None:
        return f"reopen: {_quote(item.text)} (no change)"
    reopened = item.changed(checked=False, done_on=None, done_from=None)
    if kind(section, names) is None:
        doc.replace_item(section, item, reopened)
        return f"reopen: {_quote(item.text)}"
    target = return_section(doc, item, names)
    doc.remove(section, item)
    doc.insert(target, reopened, "top")
    return f"reopen: {_quote(item.text)} to {target.title}"


def archive(doc: Document, item_id: str, names: Names = Names()) -> str:
    section, item = doc.find(item_id)
    if kind(section, names) == "archive":
        return f"archive: {_quote(item.text)} (already archived)"
    target = archive_section(doc, names)
    doc.remove(section, item)
    doc.insert(target, item, "top")
    return f"archive: {_quote(item.text)}"


def archive_done(doc: Document, names: Names = Names()) -> tuple[int, str]:
    """Move everything in Done to the top of Archive, keeping its order."""
    if not doc.has_section(names.done) or not doc.section(names.done).items:
        return 0, "archive: nothing in Done"
    done = doc.section(names.done)
    items = done.items
    target = archive_section(doc, names)
    first = target.items[0] if target.items else None
    for item in items:
        doc.remove(done, item)
        doc.insert(target, item, "bottom" if first is None else "top", first)
    return len(items), f"archive: {len(items)} item(s) from {done.title}"


def delete(doc: Document, item_id: str) -> str:
    section, item = doc.find(item_id)
    doc.remove(section, item)
    return f"delete: {_quote(item.text)} from {section.title}"


# ---- sections ----


def add_section(doc: Document, title: str, before: str | None = None) -> str:
    s = doc.add_section(title, before)
    return f"section: add {s.title}"


def rename_section(doc: Document, title: str, new_title: str) -> str:
    old = doc.section(title).title
    doc.rename_section(title, new_title)
    return f"section: rename {old} to {clean_title(new_title)}"


def move_section(doc: Document, title: str, before: str | None = None) -> str:
    doc.move_section(title, before)
    s = doc.section(title)
    return f"section: move {s.title}" + (f" before {doc.section(before).title}" if before else " to the end")


def delete_section(doc: Document, title: str) -> str:
    name = doc.section(title).title
    doc.delete_section(title)
    return f"section: delete {name}"
