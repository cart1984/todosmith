"""The list on disk: read it, change it safely, commit every change, push later, and notice edits by hand.

- **One change at a time.** Every change re-reads the file under a lock (a thread lock and a file lock in `.git/`),
  applies the operation and writes the file atomically (a temporary file renamed over it). An edit by hand that
  arrived in between is read first, never overwritten.
- **Every change is a commit** of the list file only, if the folder is a git repository. Edits by hand since the last
  commit are committed first, as their own commit ("edit by hand"), so the history shows who changed what.
- **Pushing waits** until no change came for `push_delay` seconds (drag and drop makes many small changes), then
  pulls (fast-forward only) and pushes, if `git_sync` is on and there's a remote. A failed pull or push is kept as a
  warning; the commits stay and go out with the next push.
- **Edits by hand are noticed** by checking the file every second; listeners (the web app's live updates) hear about
  every new version, whoever made it.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import logging
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from todosmith.gitops import Git, GitError, first_line
from todosmith.model import Document
from todosmith.settings import Settings

log = logging.getLogger("todosmith")

POLL_SECONDS = 1.0
LOCK_TIMEOUT = 30.0


class StoreError(RuntimeError):
    pass


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


@dataclass(frozen=True)
class Status:
    file: str
    version: str
    git: bool
    branch: str | None
    remote: bool
    unpushed: int
    problem: str | None


class Store:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.path = settings.path
        self.git = Git(settings.data, settings.git_remote, settings.git_branch)
        self._lock = threading.RLock()
        self._listeners: list[Callable[[str], None]] = []
        self._version = ""
        self._seen: tuple[int, int] | None = None
        self._push_due: float | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.problem: str | None = None
        self.has_git = False
        self._lock_path = settings.data / ".todosmith.lock"

    # ---- starting and stopping ----

    def open(self) -> None:
        """Check the folder and the file, commit edits by hand, and bring the list up to date with the remote."""
        if not self.settings.data.is_dir():
            raise StoreError(f"No folder {self.settings.data}: run `todosmith init {self.settings.data}` first.")
        if not self.path.is_file():
            raise StoreError(f"No {self.settings.file} in {self.settings.data}: run `todosmith init` first.")
        self.has_git = self.git.is_repo()
        if self.has_git:
            self._lock_path = Path(self.git.run("rev-parse", "--path-format=absolute", "--git-common-dir")) / (
                "todosmith.lock"
            )
        if not self.has_git:
            log.warning("%s isn't a git repository: changes are saved, but there's no history.", self.settings.data)
        with self._locked():
            self._commit_hand_edits()
            if self._syncing():
                self._pull()
                if self.git.ahead():
                    self._push_due = time.monotonic()
            self._remember(self.path.read_bytes())

    def start(self) -> None:
        """Watch the file for edits by hand and push in the background."""
        for target, name in ((self._watch, "todosmith-watch"), (self._sync_loop, "todosmith-sync")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def close(self) -> None:
        """Stop the background work and push what's still waiting."""
        self._stop.set()
        for t in self._threads:
            t.join(timeout=5)
        self._threads.clear()
        if self._push_due is not None:
            self._sync()

    # ---- reading and changing ----

    def read(self) -> tuple[Document, str]:
        with self._lock:
            data = self.path.read_bytes()
            self._remember(data)
            return Document.parse(data.decode("utf-8")), self._version

    def change[T](self, fn: Callable[[Document], tuple[T, str]]) -> tuple[T, str]:
        """Apply `fn` to the current list; it returns its result and a one-line summary, the commit message."""
        with self._locked():
            self._commit_hand_edits()
            before = self.path.read_bytes()
            doc = Document.parse(before.decode("utf-8"))
            result, message = fn(doc)
            after = doc.render().encode("utf-8")
            if after != before:
                self._write(after)
                if self.has_git:
                    try:
                        self.git.commit(self.settings.file, message)
                    except GitError as e:
                        self.problem = f"Saved, but the commit failed ({first_line(e)})."
                        log.warning(self.problem)
                    else:
                        if self._syncing():
                            self._push_due = time.monotonic() + self.settings.push_delay
            changed = self._remember(after)
        if changed:
            self._notify()
        return result, self._version

    def _write(self, data: bytes) -> None:
        mode = self.path.stat().st_mode & 0o777
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    # ---- versions and listeners ----

    @property
    def version(self) -> str:
        return self._version

    def subscribe(self, listener: Callable[[str], None]) -> Callable[[], None]:
        """Call `listener(version)` after every change, whoever made it. Returns a function that unsubscribes."""
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock, contextlib.suppress(ValueError):
                self._listeners.remove(listener)

        return unsubscribe

    def _remember(self, data: bytes) -> bool:
        """Note the file's current content; True if it's a new version."""
        with contextlib.suppress(OSError):
            st = self.path.stat()
            self._seen = (st.st_mtime_ns, st.st_size)
        version = version_of(data)
        changed = version != self._version
        self._version = version
        return changed

    def _notify(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(self._version)
            except Exception:
                log.exception("A listener failed")

    def _watch(self) -> None:
        while not self._stop.wait(POLL_SECONDS):
            self.check_file()

    def check_file(self) -> None:
        """Notice an edit by hand: a new version if the file changed since it was last read or written."""
        try:
            st = self.path.stat()
        except OSError:
            return
        if (st.st_mtime_ns, st.st_size) == self._seen:
            return
        with self._lock:
            try:
                changed = self._remember(self.path.read_bytes())
            except OSError:
                return
        if changed:
            self._notify()

    # ---- git ----

    def _syncing(self) -> bool:
        return self.has_git and self.settings.git_sync and self.git.has_remote()

    def _commit_hand_edits(self) -> None:
        if not self.has_git:
            return
        try:
            if self.git.is_dirty(self.settings.file):
                self.git.commit(self.settings.file, "edit by hand" if self.git.head() else "start the list")
                if self._syncing():
                    self._push_due = time.monotonic() + self.settings.push_delay
        except GitError as e:
            self.problem = f"Could not commit the edits by hand ({first_line(e)})."
            log.warning(self.problem)

    def _pull(self) -> None:
        branch = self.git.current_branch()
        if branch != self.settings.git_branch:
            self.problem = f"The list's folder is on branch {branch!r}, not {self.settings.git_branch!r}: not syncing."
            return
        try:
            self.git.pull()
        except GitError as e:
            self.problem = f"Could not pull ({first_line(e)})."
            log.warning(self.problem)

    def _sync_loop(self) -> None:
        while not self._stop.wait(0.5):
            due = self._push_due
            if due is not None and time.monotonic() >= due:
                self._sync()

    def _sync(self) -> None:
        """Pull, then push. Runs once no change came for `push_delay` seconds."""
        with self._locked():
            self._push_due = None
            if not self._syncing():
                return
            self.problem = None
            self._commit_hand_edits()
            self._pull()
            if self.problem is None:
                try:
                    self.git.push()
                except GitError as e:
                    self.problem = f"Could not push ({first_line(e)}); the commits stay and go out with the next push."
                    log.warning(self.problem)
            changed = self._remember(self.path.read_bytes())
        if changed:  # the pull brought changes made elsewhere
            self._notify()

    def status(self) -> Status:
        with self._lock:
            unpushed = self.git.ahead() if self._syncing() else 0
            return Status(
                file=str(self.path),
                version=self._version,
                git=self.has_git,
                branch=self.git.current_branch() if self.has_git else None,
                remote=self._syncing(),
                unpushed=unpushed,
                problem=self.problem,
            )

    # ---- locking ----

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """The thread lock, plus a file lock against other todosmith processes on the same folder."""
        with self._lock:
            fd = os.open(self._lock_path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                deadline = time.monotonic() + LOCK_TIMEOUT
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() > deadline:
                            raise StoreError("The list stayed busy: another todosmith holds its lock.") from None
                        time.sleep(0.02)
                yield
            finally:
                os.close(fd)


def ensure_list(folder: Path, file: str = "todo.md", git: bool = True) -> list[str]:
    """`todosmith init`: create the folder, a starter list and a git repository, whatever isn't there yet."""
    done = []
    if not folder.exists():
        folder.mkdir(parents=True)
        done.append(f"created {folder}")
    path = folder / file
    if not path.exists():
        path.write_text(STARTER, encoding="utf-8")
        done.append(f"created {path}")
    if git and not Git(folder).is_repo():
        Git(folder).run("init", "--quiet", "--initial-branch=main")
        done.append(f"made {folder} a git repository")
    if git:
        g = Git(folder)
        if g.is_dirty(file):
            g.commit(file, "start the list" if not g.head() else "edit by hand")
            done.append(f"committed {file}")
    return done


STARTER = """\
# To-do

## This week

## Later

## Done

## Archive
"""
