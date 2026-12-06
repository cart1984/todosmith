from __future__ import annotations

from datetime import date

import pytest

from todosmith import ops
from todosmith.model import Document, ListError, NotFound, item_key

TODAY = date(2026, 12, 4)

LIST = """\
## Today

- [ ] Report on the groundhog
- [ ] Take piano lessons

## Later

- [ ] Ice sculpting

## Done

- [x] Step around the puddle (done 2026-02-02)

## Archive

- [x] Old weather report (done 2026-02-02)
"""


def doc() -> Document:
    return Document.parse(LIST)


def texts(d: Document, section: str) -> list[str]:
    return [i.text for i in d.section(section).items]


def test_add() -> None:
    d = doc()
    item, msg = ops.add(d, "  New   thing ", "later", notes="a note\n\n")
    assert item.text == "New thing" and item.notes == ("a note",)
    assert msg == 'add: "New thing" to Later'
    assert texts(d, "Later") == ["Ice sculpting", "New thing"]
    ops.add(d, "First", "Later", position="top")
    ops.add(d, "Before sculpting", "Later", before_id=item_key("Ice sculpting"))
    assert texts(d, "Later") == ["First", "Before sculpting", "Ice sculpting", "New thing"]
    ops.add(d, "No section given")  # goes to the first ordinary section
    assert texts(d, "Today")[-1] == "No section given"
    with pytest.raises(NotFound):
        ops.add(d, "x", "Nowhere")


def test_edit() -> None:
    d = doc()
    iid = item_key("Take piano lessons")
    item, msg = ops.edit(d, iid, text="Take piano lessons every day")
    assert item.text == "Take piano lessons every day"
    assert msg == 'edit: "Take piano lessons every day" (was "Take piano lessons")'
    new_id = item_key("Take piano lessons every day")
    ops.edit(d, new_id, notes=["Ask for the morning slot"])
    assert "- [ ] Take piano lessons every day\n  Ask for the morning slot\n" in d.render()
    assert ops.edit(d, new_id, notes="Ask for the morning slot")[1].endswith("(no change)")
    ops.edit(d, new_id, notes="")
    assert "- [ ] Take piano lessons every day\n\n## Later" in d.render()
    with pytest.raises(NotFound):
        ops.edit(d, iid, text="stale id")  # the text changed, so the old id is gone
    with pytest.raises(ListError, match="Nothing to change"):
        ops.edit(d, new_id)


def test_tick_moves_to_top_of_done_and_untick_moves_back() -> None:
    d = doc()
    iid = item_key("Take piano lessons")
    assert ops.set_done(d, iid, today=TODAY) == 'done: "Take piano lessons"'
    assert texts(d, "Done") == ["Take piano lessons", "Step around the puddle"]
    assert "- [x] Take piano lessons (done 2026-12-04, from Today)\n- [x] Step around the puddle" in d.render()
    # ticking again later overwrites the date
    ops.set_done(d, iid, today=date(2026, 12, 9))
    assert d.find(iid)[1].done_on == date(2026, 12, 9)
    assert texts(d, "Done")[0] == "Take piano lessons"
    assert d.find(iid)[1].done_from == "Today"
    # unticking moves it back to the top of the section it came from
    assert ops.set_done(d, iid, done=False) == 'reopen: "Take piano lessons" to Today'
    assert texts(d, "Today") == ["Take piano lessons", "Report on the groundhog"]
    assert d.find(iid)[1].lines() == ["- [ ] Take piano lessons"]
    assert ops.set_done(d, iid, done=False).endswith("(no change)")


def test_untick_goes_back_to_where_it_came_from() -> None:
    d = doc()
    iid = item_key("Ice sculpting")
    ops.set_done(d, iid, today=TODAY)
    assert "- [x] Ice sculpting (done 2026-12-04, from Later)" in d.render()
    ops.archive_done(d)  # archiving keeps the stamp
    assert ops.set_done(d, iid, done=False) == 'reopen: "Ice sculpting" to Later'
    assert texts(d, "Later") == ["Ice sculpting"]


def test_untick_without_a_known_section_goes_to_the_first_one() -> None:
    # no `from` (ticked by hand in the file), a section that's gone, or one that's Done itself
    d = Document.parse(
        "## A\n- [ ] a\n## B\n## Done\n- [x] x (done 2026-01-01)\n- [x] y (done 2026-01-01, from Gone)\n"
        "- [x] z (done 2026-01-01, from Done)\n"
    )
    for text in ("x", "y", "z"):
        assert ops.set_done(d, item_key(text), done=False) == f'reopen: "{text}" to A'
    assert texts(d, "A") == ["z", "y", "x", "a"]


def test_renaming_a_section_updates_the_stamps() -> None:
    d = doc()
    iid = item_key("Ice sculpting")
    ops.set_done(d, iid, today=TODAY)
    ops.rename_section(d, "later", "Someday")
    assert d.find(iid)[1].done_from == "Someday"
    assert "- [x] Step around the puddle (done 2026-02-02)" in d.render()  # others untouched
    assert ops.set_done(d, iid, done=False) == 'reopen: "Ice sculpting" to Someday'


def test_untick_in_an_ordinary_section_stays_in_place() -> None:
    d = Document.parse("## A\n- [x] ticked by hand (done 2026-01-01)\n- [ ] b\n")
    ops.set_done(d, item_key("ticked by hand"), done=False)
    assert d.render() == "## A\n- [ ] ticked by hand\n- [ ] b\n"


def test_tick_creates_done_before_archive() -> None:
    d = Document.parse("## A\n\n- [ ] a\n\n## Archive\n\n- [x] old\n")
    ops.set_done(d, item_key("a"), today=TODAY)
    assert [s.title for s in d.sections] == ["A", "Done", "Archive"]
    assert d.render() == "## A\n\n## Done\n\n- [x] a (done 2026-12-04, from A)\n\n## Archive\n\n- [x] old\n"


def test_tick_in_archive_stays_there() -> None:
    d = doc()
    iid = item_key("Old weather report")
    ops.set_done(d, iid, today=TODAY)
    assert texts(d, "Archive") == ["Old weather report"]
    assert d.find(iid)[1].done_on == TODAY


def test_move() -> None:
    d = doc()
    report, piano, sculpt = (item_key(t) for t in ("Report on the groundhog", "Take piano lessons", "Ice sculpting"))
    assert ops.move(d, sculpt, "TODAY", before_id=report) == 'move: "Ice sculpting" to Today'
    assert texts(d, "Today") == ["Ice sculpting", "Report on the groundhog", "Take piano lessons"]
    assert texts(d, "Later") == []
    ops.move(d, sculpt, "Today")  # to the bottom of its own section
    assert texts(d, "Today") == ["Report on the groundhog", "Take piano lessons", "Ice sculpting"]
    assert ops.move(d, piano, "Today", before_id=piano).endswith("(no change)")
    # into Done ticks it, out of Done unticks it
    ops.move(d, sculpt, "Done", position="top", today=TODAY)
    assert d.find(sculpt)[1].lines() == ["- [x] Ice sculpting (done 2026-12-04, from Today)"]
    ops.move(d, sculpt, "Later")
    assert d.find(sculpt)[1].lines() == ["- [ ] Ice sculpting"]
    # an item ticked in place by hand, then moved into Done, gets its section remembered too
    d2 = Document.parse("## A\n- [x] by hand (done 2026-01-01)\n## Done\n")
    ops.move(d2, item_key("by hand"), "Done")
    assert d2.find(item_key("by hand"))[1].lines() == ["- [x] by hand (done 2026-01-01, from A)"]
    # into Archive keeps it as it is
    ops.move(d, piano, "Archive")
    assert d.find(piano)[1].lines() == ["- [ ] Take piano lessons"]


def test_archive_and_archive_done() -> None:
    d = doc()
    ops.archive(d, item_key("Ice sculpting"))  # an open item can be archived too (dropped)
    assert texts(d, "Archive") == ["Ice sculpting", "Old weather report"]
    assert ops.archive(d, item_key("Ice sculpting")).endswith("(already archived)")
    ops.set_done(d, item_key("Take piano lessons"), today=TODAY)
    count, msg = ops.archive_done(d)
    assert count == 2 and msg == "archive: 2 item(s) from Done"
    assert texts(d, "Archive") == [
        "Take piano lessons",
        "Step around the puddle",
        "Ice sculpting",
        "Old weather report",
    ]
    assert texts(d, "Done") == []
    assert ops.archive_done(d) == (0, "archive: nothing in Done")


def test_archive_creates_the_section_at_the_end() -> None:
    d = Document.parse("## A\n- [ ] a\n- [ ] b\n")
    ops.archive(d, item_key("a"))
    ops.archive(d, item_key("b"))
    assert d.render() == "## A\n\n## Archive\n\n- [ ] b\n- [ ] a\n"


def test_delete() -> None:
    d = doc()
    assert ops.delete(d, item_key("Ice sculpting")) == 'delete: "Ice sculpting" from Later'
    assert "sculpting" not in d.render()


def test_sections() -> None:
    d = doc()
    assert ops.add_section(d, "Next week", before="Later") == "section: add Next week"
    assert ops.move_section(d, "next week", before="Today") == "section: move Next week before Today"
    assert ops.rename_section(d, "Next week", "Next  month") == "section: rename Next week to Next month"
    assert ops.move_section(d, "Next month") == "section: move Next month to the end"
    assert ops.delete_section(d, "next month") == "section: delete Next month"
    assert d.render() == LIST


def test_reopen_without_ordinary_sections_creates_one() -> None:
    d = Document.parse("## Done\n- [x] a (done 2026-01-01)\n")
    assert ops.set_done(d, item_key("a"), done=False) == 'reopen: "a" to To do'
    assert d.render() == "## To do\n\n- [ ] a\n\n## Done\n"
