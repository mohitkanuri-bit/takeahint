"""Renaming files for real: checked first, written down first, and reversible."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$")
_ILLEGAL = re.compile(r'[<>:"|?*\\\x00-\x1f]')


def home() -> Path:
    """Where undo history lives."""
    custom = os.environ.get("TAKEAHINT_HOME")
    if custom:
        return Path(custom)
    if sys.platform == "win32":
        return (
            Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "takeahint"
        )
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "takeahint"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "takeahint"


def problem_with(relative: str) -> str:
    """Why this cannot be a file's path on any common system, or "" if it is fine."""
    if not relative or relative.startswith("/"):
        return "the new name is empty"
    for part in relative.split("/"):
        if part in ("", ".", ".."):
            return "the new name is not a valid path"
        if m := _ILLEGAL.search(part):
            return f"a name cannot contain {m.group()!r}"
        if part[-1] in " .":
            return "a name cannot end with a space or a dot"
        if _RESERVED.match(part):
            return f"“{part}” is a reserved name on Windows"
        if len(part.encode("utf-8")) > 250:
            return "the new name is too long"
    return ""


def file_id(path: Path) -> int:
    """A number that stays with a file when it is renamed (0 when the disk has none)."""
    return path.stat(follow_symlinks=False).st_ino


@dataclass
class Move:
    source: str
    target: str
    id: int = 0
    via: str = ""
    done: bool = False
    error: str = ""


@dataclass
class Batch:
    """One "do the rest", as stored on disk."""

    root: str
    moves: list[Move]
    when: float = 0.0
    rule: str = ""
    folders: list[str] = field(default_factory=list)
    undone: bool = False
    name: str = ""

    def save(self) -> None:
        folder = home() / "history"
        folder.mkdir(parents=True, exist_ok=True)
        if not self.name:
            self.when = time.time()
            stamp = time.strftime("%Y%m%d-%H%M%S")
            n = 0
            while (folder / f"{stamp}-{n:03}.json").exists():
                n += 1
            self.name = f"{stamp}-{n:03}"
        partial = folder / f"{self.name}.tmp"
        partial.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")
        partial.replace(folder / f"{self.name}.json")

    @property
    def done(self) -> list[Move]:
        return [m for m in self.moves if m.done]


def history() -> list[Batch]:
    """Newest first. Files that cannot be understood are left alone and skipped."""
    folder = home() / "history"
    batches = []
    for path in sorted(folder.glob("*.json"), reverse=True) if folder.is_dir() else []:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["moves"] = [Move(**m) for m in raw["moves"]]
            batches.append(Batch(**raw))
        except (OSError, ValueError, TypeError, KeyError) as error:
            print(f"takeahint: ignoring damaged history file {path.name}: {error}", file=sys.stderr)
    return batches


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def _rename(source: Path, target: Path) -> None:
    """Rename without ever replacing something else."""
    if os.path.lexists(target) and not _same_file(source, target):
        raise FileExistsError(17, "something with that name is already there")
    source.rename(target)


def _explain(error: OSError) -> str:
    if getattr(error, "winerror", None) == 32:
        return "it is open in another program"
    return error.strerror or type(error).__name__


def apply(root: Path, pairs: Sequence[tuple[str, str]], rule: str = "") -> Batch:
    """Carry out renames. One failure never stops or damages the others."""
    batch = Batch(str(root), [Move(s, t) for s, t in pairs], rule=rule)
    base = root.resolve()
    taken: set[str] = set()
    for move in batch.moves:
        move.error = problem_with(move.target)
        if move.error:
            continue
        if not (base / move.target).parent.resolve().is_relative_to(base):
            move.error = "that is outside the folder being watched"
        elif move.target.casefold() in taken:
            move.error = "two files would get the same name"
        else:
            try:
                move.id = file_id(root / move.source)
                taken.add(move.target.casefold())
            except OSError as error:
                move.error = _explain(error)
    wanted = [m for m in batch.moves if not m.error]
    # A file whose new name is still held by another file in the batch steps aside first.
    sources = {m.source.casefold(): m for m in wanted}
    for n, move in enumerate(wanted):
        blocker = sources.get(move.target.casefold())
        if blocker is not None and blocker is not move:
            folder = blocker.source.rpartition("/")[0]
            blocker.via = f"{folder + '/' if folder else ''}.takeahint-{os.getpid()}-{n}.tmp"
    for move in wanted:
        folder = move.target.rpartition("/")[0]
        while folder and not (root / folder).exists() and folder not in batch.folders:
            batch.folders.append(folder)
            folder = folder.rpartition("/")[0]
    batch.save()  # written before anything moves, so a crash can still be undone

    for move in wanted:
        if move.via:
            try:
                _rename(root / move.source, root / move.via)
            except OSError as error:
                move.error, move.via = _explain(error), ""
    for move in wanted:
        if move.error:
            continue
        target = root / move.target
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _rename(root / (move.via or move.source), target)
            move.done = True
        except OSError as error:
            move.error = _explain(error)
            if move.via:
                _rename(root / move.via, root / move.source)
        move.via = "" if move.done else move.via
    batch.save()
    return batch


def undo(batch: Batch) -> list[str]:
    """Put a batch back. Returns what could not be restored, in words."""
    root = Path(batch.root)
    problems = []
    waiting: list[tuple[Move, Path]] = []
    for n, move in enumerate(batch.moves):
        now = next((p for p in (move.target, move.via) if p and _is(root / p, move.id)), None)
        if now is None:
            if move.done:
                problems.append(f"{move.target} is no longer there")
            continue
        aside = (root / move.source).parent / f".takeahint-undo-{os.getpid()}-{n}.tmp"
        try:
            aside.parent.mkdir(parents=True, exist_ok=True)
            _rename(root / now, aside)
            waiting.append((move, aside))
        except OSError as error:
            problems.append(f"{now}: {_explain(error)}")
    for move, aside in waiting:
        try:
            _rename(aside, root / move.source)
            move.done = False
        except OSError as error:
            problems.append(f"{move.source}: {_explain(error)}")
            _rename(aside, root / move.target)
    for folder in sorted(batch.folders, key=len, reverse=True):
        try:
            (root / folder).rmdir()
        except OSError:  # not empty or already gone: someone else is using it
            continue
    batch.undone = True
    batch.save()
    return problems


def _is(path: Path, identity: int) -> bool:
    try:
        return file_id(path) == identity
    except OSError:
        return False
