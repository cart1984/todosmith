from __future__ import annotations

from pathlib import Path

import pytest

from todosmith import __version__
from todosmith.cli import main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0
    assert capsys.readouterr().out.strip() == f"todosmith {__version__}"


def test_init(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "todo"
    assert main(["init", str(folder)]) == 0
    assert f"- created {folder / 'todo.md'}" in capsys.readouterr().out
    assert main(["init", str(folder)]) == 0
    assert "Nothing to do" in capsys.readouterr().out


def test_init_without_git(tmp_path: Path) -> None:
    assert main(["init", "--no-git", str(tmp_path / "t")]) == 0
    assert (tmp_path / "t" / "todo.md").is_file() and not (tmp_path / "t" / ".git").exists()


def test_bad_setting_is_a_clean_error(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TODOSMITH_GIT_SYNC", "maybe")
    assert main(["init"]) == 2
    assert "todosmith: TODOSMITH_GIT_SYNC must be true or false" in capsys.readouterr().err
