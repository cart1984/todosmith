"""The list as Markdown: read it, change it, write it back.

The file format:

- Every `## Heading` starts a section. Text before the first one (a `# Title`, a note to yourself) is kept as it is.
- In a section, a line starting with `- [ ] `, `- [x] ` or just `- ` (also `*` or `+`) is an item; indented lines
  right below it are its notes. A ticked item carries the day it was done, and the section it was ticked in, at the
  end: `(done 2026-12-04, from This week)`. The `from` part is optional.
- Everything else (blank lines, paragraphs, `###` subheadings, comments) is kept where it is, untouched.

Reading and writing back loses nothing: an item or heading that wasn't changed is written exactly as it was read,
so edits by hand survive byte for byte. Only what the service changes is written in its own, canonical form.

Items have no ids in the file. Their id is a short hash of their text, so it survives moving, ticking and editing
the notes, and an edit made with an outdated id fails instead of changing the wrong item.
"""

from __future__ import annotations

import hashlib
import re
import textwrap
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date

SECTION_RE = re.compile(r"^##[ \t]+(.*?)[ \t]*$")
ITEM_RE = re.compile(r"^([-*+]) (?:\[([ xX])\] ?)?(.*)$")
DONE_RE = re.compile(r"^(.*?)[ \t]*\(done (\d{4}-\d{2}-\d{2})(?:, from (.+?))?\)[ \t]*$")
NOTE_INDENT = "  "


class ListError(ValueError):
    """A change that can't be made: an unknown item or section, a name already taken, ..."""


class NotFound(ListError):
    """The item or section isn't there (any more): it was changed or removed meanwhile, or the id is wrong."""


def item_key(text: str) -> str:
    """The hash part of an item's id: the same text gives the same key, wherever the item is."""
    normalized = " ".join(text.split()).casefold()
    return hashlib.sha1(normalized.encode()).hexdigest()[:8]


@dataclass(frozen=True)
class Item:
    text: str
    checked: bool = False
    done_on: date | None = None
    done_from: str | None = None  # the section it was ticked in, so unticking can put it back there
    notes: tuple[str, ...] = ()  # without their indentation
    marker: str = "-"
    raw: tuple[str, ...] | None = None  # the lines as read; None once changed

    def lines(self) -> list[str]:
        if self.raw is not None:
            return list(self.raw)
        first = f"{self.marker} [{'x' if self.checked else ' '}] {self.text}"
        if self.done_on is not None:
            first += f" (done {self.done_on.isoformat()}" + (f", from {self.done_from})" if self.done_from else ")")
        return [first, *(NOTE_INDENT + n for n in self.notes)]

    def changed(self, **changes: object) -> Item:
        return replace(self, raw=None, **changes)  # type: ignore[arg-type]


@dataclass
class Section:
    title: str
    body: list[Item | str] = field(default_factory=list)  # items and the other lines, in file order
    heading: str | None = None  # the heading line as read; None once renamed

    def heading_line(self) -> str:
        return self.heading if self.heading is not None else f"## {self.title}"

    @property
    def items(self) -> list[Item]:
        return [b for b in self.body if isinstance(b, Item)]

    def index_of(self, item: Item) -> int:
        for i, b in enumerate(self.body):
            if b is item:
                return i
        raise NotFound("The item isn't in this section.")


@dataclass
class Document:
    preamble: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    newline: str = "\n"
    final_newline: bool = True

    # ---- reading and writing ----

    @classmethod
    def parse(cls, text: str) -> Document:
        newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        final_newline = text.endswith("\n") or text == ""
        lines = text.split("\n") if text else []
        if text.endswith("\n"):
            lines.pop()
        doc = cls(newline=newline, final_newline=final_newline)
        current: Section | None = None
        item_lines: list[str] | None = None

        def flush() -> None:
            nonlocal item_lines
            if item_lines is not None and current is not None:
                current.body.append(_parse_item(item_lines))
            item_lines = None

        for line in lines:
            if item_lines is not None and line[:1] in (" ", "\t") and line.strip():
                item_lines.append(line)
                continue
            flush()
            if m := SECTION_RE.match(line):
                current = Section(title=m.group(1), heading=line)
                doc.sections.append(current)
            elif current is None:
                doc.preamble.append(line)
            elif ITEM_RE.match(line):
                item_lines = [line]
            else:
                current.body.append(line)
        flush()
        return doc

    def render(self) -> str:
        lines = list(self.preamble)
        for s in self.sections:
            lines.append(s.heading_line())
            for b in s.body:
                lines.extend(b.lines() if isinstance(b, Item) else [b])
        text = "\n".join(lines)
        if self.final_newline and lines:
            text += "\n"
        return text.replace("\n", self.newline) if self.newline != "\n" else text

    # ---- finding things ----

    def all_items(self) -> Iterator[tuple[Section, Item, str]]:
        """Every item with its section and its id. Ids of items with the same text get a suffix: `-2`, `-3`, ..."""
        seen: dict[str, int] = {}
        for s in self.sections:
            for item in s.items:
                key = item_key(item.text)
                seen[key] = seen.get(key, 0) + 1
                yield s, item, key if seen[key] == 1 else f"{key}-{seen[key]}"

    def find(self, item_id: str) -> tuple[Section, Item]:
        for s, item, iid in self.all_items():
            if iid == item_id:
                return s, item
        raise NotFound(
            f"No item with id {item_id!r}: it was changed or removed meanwhile, or the id is wrong. List the items "
            "again for current ids."
        )

    def id_of(self, target: Item) -> str:
        for _, item, iid in self.all_items():
            if item is target:
                return iid
        raise NotFound("The item isn't in the list.")

    def section(self, title: str) -> Section:
        wanted = " ".join(title.split()).casefold()
        found = [s for s in self.sections if " ".join(s.title.split()).casefold() == wanted]
        if not found:
            names = ", ".join(repr(s.title) for s in self.sections) or "none"
            raise NotFound(f"No section {title!r}. Sections: {names}.")
        if len(found) > 1:
            raise ListError(f"Two sections are named {title!r}; rename one in the file first.")
        return found[0]

    def has_section(self, title: str) -> bool:
        wanted = " ".join(title.split()).casefold()
        return any(" ".join(s.title.split()).casefold() == wanted for s in self.sections)

    # ---- changing items ----

    def insert(self, section: Section, item: Item, position: str = "bottom", before: Item | None = None) -> None:
        """Put an item into a section: before another item there, or at its `top` or `bottom`."""
        items = section.items
        if before is not None:
            if before is item:
                raise ListError("An item can't be placed before itself.")
            if not any(b is before for b in items):
                raise ListError(f"The item to place it before isn't in section {section.title!r}.")
            at = section.index_of(before)
        elif position not in ("top", "bottom"):
            raise ListError(f"Unknown position {position!r}: use top or bottom.")
        elif not items:
            at = _first_slot(section)
        elif position == "top":
            at = section.index_of(items[0])
        else:
            at = section.index_of(items[-1]) + 1
        section.body.insert(at, item)
        self._tidy_end()

    def remove(self, section: Section, item: Item) -> None:
        i = section.index_of(item)
        del section.body[i]
        # Removing the only item between two blank lines would leave two blank lines behind: keep one.
        body = section.body
        if 0 < i < len(body) and body[i - 1] == "" and body[i] == "":
            del body[i]
        if not section.items and all(b == "" for b in body):
            section.body = [""] if body else []
        self._tidy_end()

    def replace_item(self, section: Section, old: Item, new: Item) -> None:
        section.body[section.index_of(old)] = new

    # ---- changing sections ----

    def add_section(self, title: str, before: str | None = None) -> Section:
        title = clean_title(title)
        if self.has_section(title):
            raise ListError(f"There is already a section {title!r}.")
        new = Section(title=title, body=[""])
        at = self.sections.index(self.section(before)) if before else len(self.sections)
        self._place_section(new, at)
        self._tidy_end()
        return new

    def move_section(self, title: str, before: str | None = None) -> None:
        moving = self.section(title)
        if before is not None and self.section(before) is moving:
            return
        self.sections.remove(moving)
        at = self.sections.index(self.section(before)) if before else len(self.sections)
        self._place_section(moving, at)
        self._tidy_end()

    def _place_section(self, section: Section, at: int) -> None:
        # A section placed before another one needs a blank line at its end, and so does the one now before it.
        if at < len(self.sections) and (not section.body or section.body[-1] != ""):
            section.body.append("")
        if at > 0:
            prev = self.sections[at - 1]
            if not prev.body or prev.body[-1] != "":
                prev.body.append("")
        elif self.preamble and self.preamble[-1] != "":
            self.preamble.append("")
        self.sections.insert(at, section)

    def rename_section(self, title: str, new_title: str) -> None:
        section = self.section(title)
        new_title = clean_title(new_title)
        if self.has_section(new_title) and self.section(new_title) is not section:
            raise ListError(f"There is already a section {new_title!r}.")
        old = " ".join(section.title.split()).casefold()
        section.title = new_title
        section.heading = None
        # Done items that came from this section still find their way back to it.
        for s in self.sections:
            for item in s.items:
                if item.done_from is not None and " ".join(item.done_from.split()).casefold() == old:
                    self.replace_item(s, item, item.changed(done_from=new_title))

    def delete_section(self, title: str) -> None:
        section = self.section(title)
        if section.items:
            raise ListError(f"Section {section.title!r} still has {len(section.items)} item(s); move them first.")
        if any(isinstance(b, str) and b.strip() for b in section.body):
            raise ListError(f"Section {section.title!r} still has text in it; remove it in the file first.")
        self.sections.remove(section)
        self._tidy_end()

    def _tidy_end(self) -> None:
        """After a change, the file ends with its last line and one newline, without blank lines after it."""
        if self.sections:
            body = self.sections[-1].body
            while body and body[-1] == "":
                body.pop()
        self.final_newline = True


def _first_slot(section: Section) -> int:
    """Where the first item goes in a section without items: after its text, with blank lines around it."""
    body = section.body
    last_text = max((i for i, b in enumerate(body) if isinstance(b, str) and b.strip()), default=-1)
    if last_text == -1:  # only blank lines (or nothing): make it "blank, item, blank"
        section.body = ["", ""]
        return 1
    at = last_text + 1
    if at >= len(body) or body[at] != "":
        body.insert(at, "")
    at += 1
    if at >= len(body) or body[at] != "":
        body.insert(at, "")
    return at


def _parse_item(lines: list[str]) -> Item:
    m = ITEM_RE.match(lines[0])
    assert m is not None
    marker, box, text = m.group(1), m.group(2), m.group(3)
    done_on = done_from = None
    if d := DONE_RE.match(text):
        try:
            done_on = date.fromisoformat(d.group(2))
            text = d.group(1)
            done_from = d.group(3).strip() if d.group(3) and d.group(3).strip() else None
        except ValueError:
            pass  # not a real date: keep it as part of the text
    notes = tuple(textwrap.dedent("\n".join(lines[1:])).split("\n")) if len(lines) > 1 else ()
    return Item(
        text=text.strip(),
        checked=box is not None and box in "xX",
        done_on=done_on,
        done_from=done_from,
        notes=notes,
        marker=marker,
        raw=tuple(lines),
    )


def clean_title(title: str) -> str:
    title = " ".join(title.split())
    if not title:
        raise ListError("A section needs a name.")
    return title


def clean_text(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        raise ListError("An item needs some text.")
    if DONE_RE.match(text):
        raise ListError("Leave out the `(done …)` stamp: it's added when the item is ticked.")
    return text


def clean_notes(notes: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Notes as lines, without blank ones: in Markdown a blank line would end the item."""
    if notes is None:
        return ()
    lines = notes.split("\n") if isinstance(notes, str) else [line for n in notes for line in n.split("\n")]
    return tuple(line.rstrip() for line in lines if line.strip())
