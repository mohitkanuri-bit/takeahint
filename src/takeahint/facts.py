"""Everything known about one file, gathered once and never written back."""

from __future__ import annotations

import re
from collections.abc import Hashable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from takeahint.readers import Reading, read

KINDS: dict[str, str] = {
    ext: kind
    for kind, exts in {
        "picture": "jpg jpeg png gif webp heic heif tif tiff bmp svg dng raw cr2 nef arw",
        "video": "mp4 mov m4v mkv avi webm wmv",
        "sound": "mp3 wav flac m4a aac ogg aiff wma mid",
        "document": "pdf doc docx odt rtf txt md pages tex",
        "spreadsheet": "xls xlsx csv tsv ods numbers",
        "presentation": "ppt pptx odp key",
        "3D or CAD file": "stl step stp 3mf obj f3d sldprt sldasm dxf dwg gcode scad",
        "archive": "zip rar 7z tar gz",
        "installer": "exe msi dmg pkg deb appimage",
        "code file": "py js ts html css java c cpp h cs go rs ipynb sh ps1 json",
    }.items()
    for ext in exts.split()
}

FIELD_NAMES: dict[str, str] = {
    "name": "the old name",
    "folder": "the folder it was in",
    "title": "the title stored in the file",
    "author": "the author stored in the file",
    "artist": "the artist tag",
    "album": "the album tag",
    "track": "the track number tag",
    "genre": "the genre tag",
    "year": "the year tag",
    "subject": "the email subject",
    "sender": "the email sender",
    "camera": "the camera name",
    "site": "the website it came from",
}

DATE_NAMES: dict[str, str] = {
    "taken": "the date it was taken",
    "sent": "the date it was sent",
    "modified": "the date it was last changed",
}


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


_TOKEN = re.compile(r"[^\W\d_]+|\d+")


def tokenize(text: str) -> list[Token]:
    """Runs of letters and runs of digits: "IMG_2041b" is IMG, 2041, b."""
    return [Token(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def split_name(filename: str) -> tuple[str, str]:
    """Name and extension. "notes.v2.pdf" is ("notes.v2", ".pdf"); ".env" has no extension."""
    stem, dot, ext = filename.rpartition(".")
    if not dot or not stem or not ext or len(ext) > 10 or " " in ext:
        return filename, ""
    if stem.lower().endswith(".tar"):
        return stem[:-4], stem[-4:] + "." + ext
    return stem, "." + ext


@dataclass(eq=False)
class Facts:
    """One file, described by its path *before* any change, relative to the watched folder."""

    path: str
    modified: datetime
    size: int = 0
    source: Path | None = None
    ranks: dict[str, int] = field(default_factory=dict)
    memo: dict[Hashable, Any] = field(default_factory=dict)
    _reading: Reading | None = None

    def __post_init__(self) -> None:
        folder, _, filename = self.path.rpartition("/")
        self.folder = folder
        self.stem, self.ext = split_name(filename)
        self.filename = filename
        self.kind = KINDS.get(self.ext.lower().lstrip("."), "file")

    @classmethod
    def of(cls, root: Path, relative: str) -> Facts:
        source = root / relative
        stat = source.stat()
        return cls(relative, datetime.fromtimestamp(stat.st_mtime), stat.st_size, source)

    @property
    def reading(self) -> Reading:
        if self._reading is None:
            self._reading = read(self.source) if self.source is not None else Reading()
        return self._reading

    @property
    def is_read(self) -> bool:
        return self._reading is not None

    @property
    def lines(self) -> list[str]:
        return self.reading.lines

    def field_text(self, name: str) -> str:
        if name == "name":
            return self.stem
        if name == "folder":
            return self.folder.rpartition("/")[2]
        return self.reading.fields.get(name, "")

    def date(self, name: str) -> datetime | None:
        return self.modified if name == "modified" else self.reading.dates.get(name)
