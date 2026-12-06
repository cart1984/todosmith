from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import LIST, git
from todosmith.settings import Settings
from todosmith.store import Store, ensure_list


def pytest_addoption(parser: pytest.Parser) -> None:
    # for the browser tests (an option has to be declared here, in the top conftest)
    parser.addoption("--readme-shots", type=Path, default=None, help="save the README's screenshots in this folder")


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never see the user's git config: no identity (todosmith's fallback is used), no hooks, no signing."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def make_store(tmp_path: Path) -> Callable[..., Store]:
    def make(text: str = LIST, remote: bool = False, **settings: object) -> Store:
        data = tmp_path / "todo"
        data.mkdir()
        (data / "todo.md").write_text(text)
        ensure_list(data)
        if remote:
            bare = tmp_path / "remote.git"
            git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(bare))
            git(data, "remote", "add", "origin", str(bare))
            git(data, "push", "--quiet", "origin", "main")
        store = Store(Settings(data=data, timezone="America/New_York", push_delay=0, **settings))  # type: ignore[arg-type]
        store.open()
        return store

    return make
