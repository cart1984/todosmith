from __future__ import annotations

from pathlib import Path

import pytest

from todosmith.settings import Settings


def test_defaults() -> None:
    s = Settings.from_env({"TZ": "America/New_York"})
    assert s.data == Path("~/todo").expanduser()
    assert s.path == s.data / "todo.md"
    assert s.timezone == "America/New_York"
    assert (s.names.done, s.names.archive) == ("Done", "Archive")
    assert s.git_sync and s.push_delay == 60 and s.note_lines == 3 and s.note_width == 120


def test_overrides() -> None:
    s = Settings.from_env(
        {
            "TODOSMITH_DATA": "/srv/todo",
            "TODOSMITH_FILE": "list.md",
            "TODOSMITH_TIMEZONE": "Europe/Berlin",
            "TODOSMITH_DONE_SECTION": "Erledigt",
            "TODOSMITH_GIT_SYNC": "off",
            "TODOSMITH_PUSH_DELAY": "5",
            "TODOSMITH_NOTE_LINES": "6",
        }
    )
    assert s.path == Path("/srv/todo/list.md")
    assert s.timezone == "Europe/Berlin" and s.names.done == "Erledigt"
    assert not s.git_sync and s.push_delay == 5 and s.note_lines == 6


@pytest.mark.parametrize(
    ("env", "error"),
    [
        ({"TODOSMITH_TIMEZONE": "Mars/Olympus"}, "Unknown time zone"),
        ({"TODOSMITH_GIT_SYNC": "maybe"}, "true or false"),
        ({"TODOSMITH_PUSH_DELAY": "soon"}, "must be a number"),
        ({"TODOSMITH_PUSH_DELAY": "-1"}, "at least 0"),
        ({"TODOSMITH_FILE": "../x.md"}, "not a path"),
        ({"TODOSMITH_ARCHIVE_SECTION": "done"}, "must differ"),
    ],
)
def test_bad_settings(env: dict[str, str], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        Settings.from_env({"TZ": "UTC", **env})


def test_note_warnings() -> None:
    s = Settings(note_lines=2, note_width=20)
    assert s.note_warnings(["short"]) == []
    assert s.note_warnings(["a", "b", "c"]) == ["The notes have 3 lines; this list keeps notes to 2 or so."]
    assert s.note_warnings(["x" * 21]) == ["A note line is longer than 20 characters."]
