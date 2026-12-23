"""Noticing renames and moves by comparing what a folder looked like with what it looks like.

Every file has an identity number that survives a rename, so a name that vanished and a name
that appeared can be paired up exactly. Only new names are examined, which keeps an idle
check as cheap as listing the folder.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

MAX_FILES = 20_000
MAX_DEPTH = 4
_SKIP_FOLDERS = frozenset(
    {"node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}
)
_SKIP_NAMES = frozenset({"desktop.ini", "thumbs.db", "ntuser.dat"})
_UNFINISHED = (".tmp", ".crdownload", ".part", ".partial", ".download", ".opdownload")


def is_noise(name: str) -> bool:
    """Files that programs make for themselves, or downloads that are not finished."""
    low = name.lower()
    return name.startswith((".", "~$", "~")) or low in _SKIP_NAMES or low.endswith(_UNFINISHED)


@dataclass(frozen=True)
class Seen:
    id: tuple[int, int]
    size: int
    mtime: int


@dataclass
class Changes:
    renamed: list[tuple[str, str]] = field(default_factory=list)
    carried: list[tuple[str, str]] = field(default_factory=list)  # their whole folder was renamed
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return any((self.renamed, self.carried, self.added, self.removed, self.changed))


def walk(root: Path, max_depth: int = MAX_DEPTH) -> Iterator[tuple[str, os.DirEntry[str]]]:
    """Files under ``root`` as forward-slash paths. Folders that cannot be opened are skipped."""
    queue = [("", root, 0)]
    count = 0
    while queue:
        prefix, folder, depth = queue.pop(0)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:  # removed since, or not ours to read
            continue
        for entry in entries:
            if is_noise(entry.name):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if depth < max_depth and entry.name not in _SKIP_FOLDERS:
                        queue.append((f"{prefix}{entry.name}/", Path(entry.path), depth + 1))
                elif entry.is_file(follow_symlinks=False):
                    yield prefix + entry.name, entry
                    count += 1
                    if count >= MAX_FILES:
                        return
            except OSError:
                continue


class Watcher:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.seen: dict[str, Seen] = {}
        self.poll()

    def _look(self, name: str, entry: os.DirEntry[str]) -> Seen | None:
        try:
            # On Windows a directory listing has size and time but not the identity number,
            # so that is only asked for when the name is new.
            quick = entry.stat(follow_symlinks=False)
            old = self.seen.get(name)
            if (
                old
                and quick.st_ino == 0
                and (quick.st_size, quick.st_mtime_ns) == (old.size, old.mtime)
            ):
                return old
            full = quick if quick.st_ino else os.stat(entry.path, follow_symlinks=False)  # noqa: PTH116
            return Seen((full.st_dev, full.st_ino), quick.st_size, quick.st_mtime_ns)
        except OSError:  # it went away between listing and looking
            return None

    def poll(self) -> Changes:
        """What happened since last time."""
        now: dict[str, Seen] = {}
        for name, entry in walk(self.root):
            seen = self._look(name, entry)
            if seen is not None:
                now[name] = seen
        before, self.seen = self.seen, now
        out = Changes()
        gone = {n: s for n, s in before.items() if n not in now}
        fresh = {n: s for n, s in now.items() if n not in before}
        out.changed = [n for n, s in now.items() if n in before and before[n] != s]

        by_id = {s.id: n for n, s in fresh.items() if s.id[1]}
        pairs = [(old, by_id[s.id]) for old, s in gone.items() if s.id in by_id]
        # Disks without identity numbers: fall back to size and time, if that is unambiguous.
        matched = {o for o, _ in pairs}, {n for _, n in pairs}
        weak = Counter((s.size, s.mtime) for n, s in fresh.items() if n not in matched[1])
        for old, s in gone.items():
            if old not in matched[0] and not s.id[1] and weak[s.size, s.mtime] == 1:
                new = next(n for n, t in fresh.items() if (t.size, t.mtime) == (s.size, s.mtime))
                pairs.append((old, new))

        moved_folders = _renamed_folders(pairs, self.root)
        for old, new in pairs:
            folders = (old.rpartition("/")[0], new.rpartition("/")[0])
            (out.carried if folders in moved_folders else out.renamed).append((old, new))
        old_names, new_names = {o for o, _ in pairs}, {n for _, n in pairs}
        out.added = [n for n in fresh if n not in new_names]
        out.removed = [n for n in gone if n not in old_names]
        return out


def _renamed_folders(pairs: list[tuple[str, str]], root: Path) -> set[tuple[str, str]]:
    """Folder pairs where the folder itself was renamed, not the files in it."""
    votes: dict[tuple[str, str], bool] = {}
    for old, new in pairs:
        (old_folder, _, old_name), (new_folder, _, new_name) = (
            old.rpartition("/"),
            new.rpartition("/"),
        )
        if not old_folder or old_folder == new_folder:
            continue
        key = (old_folder, new_folder)
        votes[key] = (
            votes.get(key, True) and old_name == new_name and not (root / old_folder).exists()
        )
    sizes = Counter((o.rpartition("/")[0], n.rpartition("/")[0]) for o, n in pairs)
    return {k for k, ok in votes.items() if ok and sizes[k] > 1}
