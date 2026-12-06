"""Settings, all from environment variables (`TODOSMITH_*`), so every way of running it is configured the same way."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from todosmith.ops import Names

DEFAULT_PORT = 8769
TRUE = ("1", "true", "yes", "on")
FALSE = ("0", "false", "no", "off")


def system_timezone() -> str | None:
    """The system's zone name from the /etc/localtime link (Linux, macOS), or None."""
    target = os.path.realpath("/etc/localtime")
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else None


@dataclass(frozen=True)
class Settings:
    data: Path = field(default_factory=lambda: Path("~/todo").expanduser())
    file: str = "todo.md"
    timezone: str = "UTC"
    names: Names = field(default_factory=Names)
    git_sync: bool = True
    git_remote: str = "origin"
    git_branch: str = "main"
    push_delay: float = 60.0
    note_lines: int = 3
    note_width: int = 120

    @property
    def path(self) -> Path:
        return self.data / self.file

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env

        def get(name: str, default: str = "") -> str:
            return (env.get(f"TODOSMITH_{name}") or default).strip()

        def number(name: str, default: float, minimum: float) -> float:
            raw = get(name, str(default))
            try:
                value = float(raw)
            except ValueError:
                raise ValueError(f"TODOSMITH_{name} must be a number, not {raw!r}.") from None
            if value < minimum:
                raise ValueError(f"TODOSMITH_{name} must be at least {minimum:g}.")
            return value

        sync = get("GIT_SYNC", "true").lower()
        if sync not in TRUE + FALSE:
            raise ValueError(f"TODOSMITH_GIT_SYNC must be true or false, not {sync!r}.")
        zone = get("TIMEZONE") or env.get("TZ", "").lstrip(":") or system_timezone() or "UTC"
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(
                f"Unknown time zone {zone!r}: use a name like America/New_York (TODOSMITH_TIMEZONE or TZ)."
            ) from None
        file = get("FILE", "todo.md")
        if "/" in file or "\\" in file or file in (".", ".."):
            raise ValueError("TODOSMITH_FILE is a file name in TODOSMITH_DATA, not a path.")
        names = Names(done=get("DONE_SECTION", "Done"), archive=get("ARCHIVE_SECTION", "Archive"))
        if names.done.casefold() == names.archive.casefold():
            raise ValueError("TODOSMITH_DONE_SECTION and TODOSMITH_ARCHIVE_SECTION must differ.")
        return cls(
            data=Path(get("DATA", "~/todo")).expanduser(),
            file=file,
            timezone=zone,
            names=names,
            git_sync=sync in TRUE,
            git_remote=get("GIT_REMOTE", "origin"),
            git_branch=get("GIT_BRANCH", "main"),
            push_delay=number("PUSH_DELAY", 60, 0),
            note_lines=int(number("NOTE_LINES", 3, 1)),
            note_width=int(number("NOTE_WIDTH", 120, 20)),
        )

    def note_warnings(self, notes: tuple[str, ...] | list[str]) -> list[str]:
        """Soft limits for notes: they're meant to be short. A warning, never a refusal."""
        warnings = []
        if len(notes) > self.note_lines:
            warnings.append(f"The notes have {len(notes)} lines; this list keeps notes to {self.note_lines} or so.")
        if any(len(n) > self.note_width for n in notes):
            warnings.append(f"A note line is longer than {self.note_width} characters.")
        return warnings
