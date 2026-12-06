from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import LIST, git, log
from todosmith import ops
from todosmith.model import Document, item_key
from todosmith.settings import Settings
from todosmith.store import Store, StoreError, ensure_list


def add(store: Store, text: str, section: str = "Later") -> str:
    def fn(doc: Document) -> tuple[None, str]:
        return None, ops.add(doc, text, section)[1]

    return store.change(fn)[1]


def test_init_creates_folder_file_and_repo(tmp_path: Path) -> None:
    data = tmp_path / "new" / "todo"
    done = ensure_list(data)
    assert done == [
        f"created {data}",
        f"created {data / 'todo.md'}",
        f"made {data} a git repository",
        "committed todo.md",
    ]
    assert "## This week" in (data / "todo.md").read_text()
    assert log(data) == ["start the list"]
    assert ensure_list(data) == []  # nothing left to do


def test_open_needs_folder_and_file(tmp_path: Path) -> None:
    with pytest.raises(StoreError, match="No folder"):
        Store(Settings(data=tmp_path / "missing")).open()
    with pytest.raises(StoreError, match=r"No todo\.md"):
        Store(Settings(data=tmp_path)).open()


def test_every_change_is_a_commit(make_store: Callable[..., Store]) -> None:
    store = make_store()
    v0 = store.version
    v1 = add(store, "New thing")
    assert v1 != v0
    assert log(store.settings.data)[0] == 'add: "New thing" to Later'
    assert "- [ ] Ice sculpting\n- [ ] New thing\n" in store.path.read_text()


def test_a_change_that_changes_nothing_makes_no_commit(make_store: Callable[..., Store]) -> None:
    store = make_store()
    commits = log(store.settings.data)
    store.change(lambda doc: (None, ops.edit(doc, item_key("Ice sculpting"), text="Ice sculpting")[1]))
    assert log(store.settings.data) == commits


def test_edits_by_hand_are_committed_first_and_kept(make_store: Callable[..., Store]) -> None:
    store = make_store()
    store.path.write_text(LIST.replace("## Later\n", "## Later\n\nA paragraph I added.\n"))
    add(store, "New thing")
    assert log(store.settings.data)[:2] == ['add: "New thing" to Later', "edit by hand"]
    text = store.path.read_text()
    assert "A paragraph I added.\n\n- [ ] Ice sculpting\n- [ ] New thing" in text


def test_listeners_hear_changes_and_edits_by_hand(make_store: Callable[..., Store]) -> None:
    store = make_store()
    heard: list[str] = []
    unsubscribe = store.subscribe(heard.append)
    v1 = add(store, "One")
    assert heard == [v1]
    store.check_file()  # nothing changed since our own write
    assert heard == [v1]
    store.path.write_text(store.path.read_text() + "- [ ] by hand\n")
    store.check_file()
    assert len(heard) == 2 and heard[1] == store.version != v1
    unsubscribe()
    add(store, "Two")
    assert len(heard) == 2


def test_file_keeps_its_mode_and_crlf(make_store: Callable[..., Store]) -> None:
    store = make_store(LIST.replace("\n", "\r\n"))
    store.path.chmod(0o600)
    add(store, "New")
    assert store.path.stat().st_mode & 0o777 == 0o600
    assert store.path.read_bytes().count(b"\r\n") == store.path.read_bytes().count(b"\n")


def test_without_git_it_still_saves(tmp_path: Path) -> None:
    (tmp_path / "todo.md").write_text(LIST)
    store = Store(Settings(data=tmp_path))
    store.open()
    assert not store.has_git
    add(store, "No history")
    assert "No history" in (tmp_path / "todo.md").read_text()
    assert not (tmp_path / ".git").exists()
    assert store.status().git is False


def test_push_after_changes_and_on_close(make_store: Callable[..., Store], tmp_path: Path) -> None:
    store = make_store(remote=True)
    add(store, "Pushed later")
    remote = tmp_path / "remote.git"
    assert git(remote, "log", "-1", "--format=%s", "main") == "start the list"
    assert store.status().unpushed == 1
    store.close()  # pushes what's waiting
    assert git(remote, "log", "-1", "--format=%s", "main") == 'add: "Pushed later" to Later'
    assert store.status().unpushed == 0


def test_sync_pulls_changes_made_elsewhere(make_store: Callable[..., Store], tmp_path: Path) -> None:
    store = make_store(remote=True)
    other = tmp_path / "other"
    git(tmp_path, "clone", "--quiet", str(tmp_path / "remote.git"), str(other))
    (other / "todo.md").write_text(LIST + "\n- [ ] from elsewhere\n")
    git(other, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "--quiet", "-am", "elsewhere")
    git(other, "push", "--quiet")
    heard: list[str] = []
    store.subscribe(heard.append)
    store._push_due = 0  # as if a change were waiting
    store._sync()
    assert "from elsewhere" in store.path.read_text()
    assert heard == [store.version]
    assert store.problem is None


def test_failed_push_is_a_warning_and_the_commit_stays(make_store: Callable[..., Store], tmp_path: Path) -> None:
    store = make_store(remote=True)
    git(store.settings.data, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    add(store, "Kept")
    store._sync()
    assert store.problem is not None and store.problem.startswith("Could not pull")
    assert log(store.settings.data)[0] == 'add: "Kept" to Later'


def test_sync_off_never_pushes(make_store: Callable[..., Store], tmp_path: Path) -> None:
    store = make_store(remote=True, git_sync=False)
    add(store, "Local only")
    store.close()
    assert git(tmp_path / "remote.git", "log", "-1", "--format=%s", "main") == "start the list"


def test_wrong_branch_doesnt_sync(make_store: Callable[..., Store]) -> None:
    store = make_store(remote=True)
    git(store.settings.data, "switch", "--quiet", "-c", "other")
    add(store, "On another branch")
    store._sync()
    assert store.problem is not None and "not 'main'" in store.problem


def test_a_second_process_waits_for_the_lock(make_store: Callable[..., Store]) -> None:
    store = make_store()
    lock = Path(git(store.settings.data, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "todosmith.lock"
    holder = subprocess.Popen(
        [
            "python3",
            "-c",
            f"import fcntl, os, time; fd = os.open({str(lock)!r}, os.O_RDWR | os.O_CREAT); "
            "fcntl.flock(fd, fcntl.LOCK_EX); print('locked', flush=True); time.sleep(0.5)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None and holder.stdout.readline().strip() == "locked"
    add(store, "After the other process")  # waits about half a second, then goes through
    holder.wait()
    assert "After the other process" in store.path.read_text()
