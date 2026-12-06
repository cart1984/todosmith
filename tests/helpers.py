"""What the tests share: a sample list, and git in a test repository."""

from __future__ import annotations

import subprocess
from pathlib import Path


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def log(cwd: Path) -> list[str]:
    return git(cwd, "log", "--format=%s").splitlines()


LIST = """\
# To-do

## Today

- [ ] Report on the groundhog
- [ ] Take piano lessons

## Later

- [ ] Ice sculpting

## Done

## Archive
"""
