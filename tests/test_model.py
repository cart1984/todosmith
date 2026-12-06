from __future__ import annotations

from datetime import date

import pytest

from todosmith.model import Document, Item, ListError, NotFound, clean_notes, clean_text, item_key

SAMPLE = """\
# To-do

My list. Order is by when I'll do it.

## Today

- [ ] Report on the groundhog
  Same as yesterday. And the day before.
  Second line of notes.
- [ ] Take piano lessons

## By February 3
- [ ] Learn French poetry
* [X] Odd marker, ticked (done 2026-02-02)

Some text in the middle.

- plain bullet counts as an item
+ [ ]Tight checkbox

### A subheading stays text

## Done

- [x] Step around the puddle (done 2026-02-02)
- [x] Fake date (done 2026-13-45)

## Archive
"""


def roundtrip(text: str) -> None:
    assert Document.parse(text).render() == text


@pytest.mark.parametrize(
    "text",
    [
        SAMPLE,
        "",
        "\n",
        "no sections at all\n- [ ] not an item outside a section\n",
        "## Only a heading",
        "## Heading\n- [ ] item without final newline",
        "## A\r\n\r\n- [ ] crlf item\r\n  crlf note\r\n",
        "## A\n\n\n\n- [ ] many blanks\n\n\n",
        "##   Spaces around   \n- [ ]   spaced text   \n",
        "## A\n- [ ] item\n\tnote with a tab\n  - [ ] nested item stays a note\n",
        "## A\n- [ ] item\n\n  indented after a blank line is text\n",
        "## A\n---\n- - -\n",
        "## A\n<!-- a comment -->\n- [ ] x\n",
    ],
)
def test_roundtrip(text: str) -> None:
    roundtrip(text)


def test_parse_structure() -> None:
    doc = Document.parse(SAMPLE)
    assert doc.preamble == ["# To-do", "", "My list. Order is by when I'll do it.", ""]
    assert [s.title for s in doc.sections] == ["Today", "By February 3", "Done", "Archive"]
    today, feb3, done, archive = doc.sections
    first = today.items[0]
    assert first.text == "Report on the groundhog"
    assert first.notes == ("Same as yesterday. And the day before.", "Second line of notes.")
    assert not first.checked
    assert [i.text for i in feb3.items] == [
        "Learn French poetry",
        "Odd marker, ticked",
        "plain bullet counts as an item",
        "Tight checkbox",
    ]
    odd = feb3.items[1]
    assert odd.checked and odd.done_on == date(2026, 2, 2) and odd.marker == "*"
    assert "### A subheading stays text" in feb3.body
    assert done.items[0].done_on == date(2026, 2, 2)
    assert done.items[1].text == "Fake date (done 2026-13-45)" and done.items[1].done_on is None
    assert archive.items == []


def test_changed_item_is_written_canonically() -> None:
    doc = Document.parse("## A\n* [X] odd   spacing\n   deep note\n")
    s = doc.sections[0]
    old = s.items[0]
    doc.replace_item(s, old, old.changed(text="new text"))
    assert doc.render() == "## A\n* [x] new text\n  deep note\n"


def test_item_lines() -> None:
    item = Item(text="Do it", checked=True, done_on=date(2026, 12, 4), notes=("a", "b"))
    assert item.lines() == ["- [x] Do it (done 2026-12-04)", "  a", "  b"]
    assert item.changed(done_from="Today").lines()[0] == "- [x] Do it (done 2026-12-04, from Today)"


@pytest.mark.parametrize(
    ("line", "text", "done_from"),
    [
        ("- [x] Do it (done 2026-12-04, from Today)", "Do it", "Today"),
        ("- [x] Do it (done 2026-12-04, from By Friday (the 5th))", "Do it", "By Friday (the 5th)"),
        ("- [x] Do it (done 2026-12-04, from Errands, from the list)", "Do it", "Errands, from the list"),
        ("- [x] Do it (done 2026-12-04)", "Do it", None),
        ("- [x] Do it (done 2026-12-04, from )", "Do it (done 2026-12-04, from )", None),
    ],
)
def test_done_from(line: str, text: str, done_from: str | None) -> None:
    item = Document.parse(f"## A\n{line}\n").sections[0].items[0]
    assert (item.text, item.done_from) == (text, done_from)
    if done_from is not None:
        assert item.changed().lines() == [line]  # written back the same way
    assert Item(text="Open").lines() == ["- [ ] Open"]


def test_ids_survive_ticking_and_duplicates_get_suffixes() -> None:
    doc = Document.parse("## A\n- [ ] Same\n- [ ] Other\n## B\n- [x] same (done 2026-01-01)\n")
    ids = [iid for _, _, iid in doc.all_items()]
    key = item_key("Same")
    assert ids == [key, item_key("Other"), f"{key}-2"]  # case and spacing don't matter
    assert doc.find(f"{key}-2")[0].title == "B"
    with pytest.raises(NotFound, match="List the items again"):
        doc.find("deadbeef")


def test_section_lookup() -> None:
    doc = Document.parse("## This  Weekend\n## Twice\n## twice\n")
    assert doc.section("this weekend").title == "This  Weekend"
    with pytest.raises(NotFound, match="Sections: 'This  Weekend'"):
        doc.section("Nope")
    with pytest.raises(ListError, match="Two sections"):
        doc.section("TWICE")


def test_insert_into_empty_sections() -> None:
    doc = Document.parse("## A\n## B\n\n## C\nSome text.\n## D")
    for title in "ABCD":
        doc.insert(doc.section(title), Item(text=f"in {title}"))
    assert doc.render() == (
        "## A\n\n- [ ] in A\n\n## B\n\n- [ ] in B\n\n## C\nSome text.\n\n- [ ] in C\n\n## D\n\n- [ ] in D\n"
    )


def test_insert_positions() -> None:
    doc = Document.parse("## A\n\n- [ ] one\n- [ ] two\n\n## B\n- [ ] other\n")
    a = doc.section("A")
    two = a.items[1]
    doc.insert(a, Item(text="top"), "top")
    doc.insert(a, Item(text="bottom"))
    doc.insert(a, Item(text="middle"), before=two)
    assert [i.text for i in a.items] == ["top", "one", "middle", "two", "bottom"]
    assert doc.render().startswith("## A\n\n- [ ] top\n- [ ] one\n- [ ] middle\n- [ ] two\n- [ ] bottom\n\n## B")
    with pytest.raises(ListError, match="isn't in section"):
        doc.insert(a, Item(text="x"), before=doc.section("B").items[0])
    with pytest.raises(ListError, match="Unknown position"):
        doc.insert(a, Item(text="x"), "middle")


def test_remove_keeps_one_blank_line() -> None:
    doc = Document.parse("## A\n\n- [ ] only\n\n## B\n")
    a = doc.section("A")
    doc.remove(a, a.items[0])
    assert doc.render() == "## A\n\n## B\n"
    doc = Document.parse("## A\n\n- [ ] one\n- [ ] two\n\n## B\n")
    a = doc.section("A")
    doc.remove(a, a.items[0])
    assert doc.render() == "## A\n\n- [ ] two\n\n## B\n"


def test_sections_add_move_rename_delete() -> None:
    doc = Document.parse("# Title\n## A\n- [ ] a\n## B\n- [ ] b")
    doc.add_section("New", before="B")
    assert [s.title for s in doc.sections] == ["A", "New", "B"]
    doc.move_section("A")  # to the end
    assert [s.title for s in doc.sections] == ["New", "B", "A"]
    doc.move_section("A", before="New")
    assert [s.title for s in doc.sections] == ["A", "New", "B"]
    doc.rename_section("new", "Renamed  one")
    assert doc.sections[1].title == "Renamed one"
    with pytest.raises(ListError, match="already a section"):
        doc.rename_section("A", "b")
    doc.rename_section("A", "a")  # only the case changes: fine
    with pytest.raises(ListError, match="still has 1 item"):
        doc.delete_section("B")
    doc.delete_section("Renamed one")
    with pytest.raises(ListError, match="already a section"):
        doc.add_section("B")
    with pytest.raises(ListError, match="needs a name"):
        doc.add_section("   ")
    text = doc.render()
    assert text == "# Title\n\n## a\n- [ ] a\n\n## B\n- [ ] b\n"
    roundtrip(text)


def test_move_first_section_after_preamble_keeps_heading_apart() -> None:
    doc = Document.parse("# Title\n## A\n## B\n")
    doc.move_section("B", before="A")
    assert doc.render() == "# Title\n\n## B\n\n## A\n"


def test_cleaning() -> None:
    assert clean_text("  a   b ") == "a b"
    with pytest.raises(ListError):
        clean_text(" ")
    with pytest.raises(ListError, match="done"):
        clean_text("x (done 2026-01-01)")
    assert clean_notes("\none\n\n  two  \n\n") == ("one", "  two")
    assert clean_notes(["a\nb", "c"]) == ("a", "b", "c")
    assert clean_notes(None) == ()
