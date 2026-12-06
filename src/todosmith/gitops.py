"""The few git operations todosmith needs, via the git CLI."""

from __future__ import annotations

import subprocess
from pathlib import Path

FALLBACK_NAME = "todosmith"
FALLBACK_EMAIL = "todosmith@localhost"


class GitError(RuntimeError):
    pass


def first_line(e: Exception) -> str:
    return (str(e).strip().splitlines() or ["unknown error"])[0]


class Git:
    def __init__(self, root: Path, remote: str = "origin", branch: str = "main") -> None:
        self.root = root
        self.remote = remote
        self.branch_name = branch

    def run(self, *args: str, timeout: float = 30) -> str:
        identity = [] if args[:1] != ("commit",) or self.has_identity() else self._fallback_identity()
        try:
            out = subprocess.run(
                ["git", *identity, *args],
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=True,
            )
        except subprocess.CalledProcessError as e:
            raise GitError((e.stderr or e.stdout or str(e)).strip()) from e
        except subprocess.TimeoutExpired as e:
            raise GitError(f"git {args[0]} timed out after {timeout:.0f}s") from e
        except FileNotFoundError as e:
            raise GitError("git isn't installed") from e
        return out.stdout.strip()

    @staticmethod
    def _fallback_identity() -> list[str]:
        """Commits need an identity; use todosmith's if the repository and the user have none."""
        return ["-c", f"user.name={FALLBACK_NAME}", "-c", f"user.email={FALLBACK_EMAIL}"]

    def has_identity(self) -> bool:
        try:
            subprocess.run(["git", "config", "user.email"], cwd=self.root, capture_output=True, check=True)
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
        return True

    def is_repo(self) -> bool:
        try:
            return self.run("rev-parse", "--is-inside-work-tree") == "true"
        except GitError:
            return False

    def current_branch(self) -> str | None:
        try:
            return self.run("symbolic-ref", "--short", "HEAD")
        except GitError:
            return None

    def has_remote(self) -> bool:
        try:
            return bool(self.run("remote", "get-url", self.remote))
        except GitError:
            return False

    def is_dirty(self, path: str) -> bool:
        """Whether the file differs from the last commit, or isn't committed at all."""
        return bool(self.run("status", "--porcelain", "--", path))

    def commit(self, path: str, message: str) -> None:
        self.run("add", "--", path)
        if self.run("diff", "--cached", "--name-only", "--", path):
            self.run("commit", "--quiet", "-m", message, "--", path)

    def head(self) -> str | None:
        try:
            return self.run("rev-parse", "HEAD")
        except GitError:
            return None

    def pull(self) -> None:
        self.run("pull", "--ff-only", "--quiet", self.remote, self.branch_name, timeout=60)

    def push(self) -> None:
        self.run("push", "--quiet", self.remote, f"HEAD:{self.branch_name}", timeout=60)

    def ahead(self) -> int:
        """Commits not on the remote branch yet (all of them if the remote doesn't have the branch)."""
        try:
            return int(self.run("rev-list", "--count", f"{self.remote}/{self.branch_name}..HEAD"))
        except GitError:
            try:
                return int(self.run("rev-list", "--count", "HEAD"))
            except GitError:
                return 0
