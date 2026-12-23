"""Reading what a file says about itself. Read-only, bounded, and never fatal.

Every reader fills in a ``Reading``. When a file is damaged, locked or too big, the
reason goes into ``Reading.problem`` and the rest of the app carries on without it.
"""

from __future__ import annotations

import email
import email.policy
import logging
import plistlib
import re
import struct
import subprocess
import sys
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit
from xml.etree import ElementTree

MAX_LINES = 400
MAX_TEXT_BYTES = 256 * 1024
MAX_PART_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 80 * 1024 * 1024
MAX_PDF_PAGES = 3

# Windows marks files that live only in the cloud (OneDrive, iCloud, Dropbox).
# Opening one would download it, so we do not.
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000

logging.getLogger("pypdf").setLevel(logging.CRITICAL)


@dataclass
class Reading:
    """What was found inside one file."""

    lines: list[str] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    dates: dict[str, datetime] = field(default_factory=dict)
    problem: str = ""


def is_cloud_only(path: Path) -> bool:
    attributes = getattr(path.stat(), "st_file_attributes", 0)
    return bool(attributes & _CLOUD_ONLY)


def read(path: Path) -> Reading:
    """Read whatever this kind of file offers."""
    out = Reading()
    try:
        if is_cloud_only(path):
            out.problem = "stored in the cloud only, so it was not opened"
            return out
        site = origin_site(path)
        if site:
            out.fields["site"] = site
        reader = _READERS.get(path.suffix.lower())
        if reader is not None:
            reader(path, out)
    except OSError as error:
        out.problem = f"could not be opened ({error.strerror or type(error).__name__})"
    except Exception as error:  # noqa: BLE001 - damaged files raise anything; it is reported
        out.problem = f"could not be read ({type(error).__name__})"
    out.lines = _tidy(out.lines)
    out.fields = {k: v for k, v in ((k, _clean(v)) for k, v in out.fields.items()) if v}
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\x00", "")).strip()


def _tidy(lines: Iterable[str]) -> list[str]:
    """Trim lines, drop empty ones, and keep wide gaps (they separate columns)."""
    out: list[str] = []
    for raw in lines:
        line = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u200b\ufeff]", "", raw.replace("\xa0", " "))
        line = re.sub(r"\t+| {2,}", "  ", line).strip()
        if line:
            out.append(line[:500])
            if len(out) >= MAX_LINES:
                break
    return out


# Documents ---------------------------------------------------------------------------


def _pdf(path: Path, out: Reading) -> None:
    from pypdf import PdfReader

    if path.stat().st_size > MAX_PDF_BYTES:
        out.problem = "is a very large PDF, so its text was skipped"
        return
    with path.open("rb") as handle:
        reader = PdfReader(handle, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            out.problem = "is password protected"
            return
        info = reader.metadata
        if info:
            _put(out, "title", info.title)
            _put(out, "author", info.author)
        for page in reader.pages[:MAX_PDF_PAGES]:
            out.lines.extend((page.extract_text() or "").splitlines())
    if not out.lines:
        out.problem = "has no text inside (probably a scan of a page)"


def _put(out: Reading, key: str, value: object) -> None:
    if isinstance(value, str) and value.strip():
        out.fields[key] = value


def _part(archive: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_PART_BYTES:
        return None
    return ElementTree.fromstring(archive.read(info))


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _paragraphs(root: ElementTree.Element, paragraph: str = "p") -> list[str]:
    lines = []
    for node in root.iter():
        if _local(node.tag) != paragraph:
            continue
        bits = []
        for child in node.iter():
            name = _local(child.tag)
            if name in ("t", "span", "a") or child is node:
                bits.append(child.text or "")
            elif name in ("tab", "br"):
                bits.append("  ")
            if name in ("span", "a", "tab", "s", "line-break") and child is not node:
                bits.append(child.tail or "")
        lines.append("".join(bits))
    return lines


def _core_properties(archive: zipfile.ZipFile, out: Reading) -> None:
    core = _part(archive, "docProps/core.xml")
    if core is None:
        return
    for node in core.iter():
        name = _local(node.tag)
        if name == "title":
            _put(out, "title", node.text)
        elif name == "creator":
            _put(out, "author", node.text)


def _docx(path: Path, out: Reading) -> None:
    with zipfile.ZipFile(path) as archive:
        _core_properties(archive, out)
        for name in ("word/header1.xml", "word/document.xml"):
            root = _part(archive, name)
            if root is not None:
                out.lines.extend(_paragraphs(root))


def _pptx(path: Path, out: Reading) -> None:
    with zipfile.ZipFile(path) as archive:
        _core_properties(archive, out)
        for number in range(1, 6):
            root = _part(archive, f"ppt/slides/slide{number}.xml")
            if root is not None:
                out.lines.extend(_paragraphs(root))


def _xlsx(path: Path, out: Reading) -> None:
    with zipfile.ZipFile(path) as archive:
        _core_properties(archive, out)
        shared: list[str] = []
        table = _part(archive, "xl/sharedStrings.xml")
        if table is not None:
            for item in table:
                shared.append("".join(n.text or "" for n in item.iter() if _local(n.tag) == "t"))
        sheet = _part(archive, "xl/worksheets/sheet1.xml")
        if sheet is None:
            return
        for row in sheet.iter():
            if _local(row.tag) != "row":
                continue
            cells = []
            for cell in row:
                text = "".join(n.text or "" for n in cell.iter() if _local(n.tag) in ("v", "t"))
                if cell.get("t") == "s" and text.isdigit() and int(text) < len(shared):
                    text = shared[int(text)]
                if text:
                    cells.append(text)
            out.lines.append("  ".join(cells))
            if len(out.lines) >= MAX_LINES:
                return


def _odt(path: Path, out: Reading) -> None:
    with zipfile.ZipFile(path) as archive:
        root = _part(archive, "content.xml")
        if root is not None:
            for node in root.iter():
                if _local(node.tag) in ("p", "h"):
                    out.lines.append("".join(node.itertext()))


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        if error.start >= len(raw) - 4:  # cut in the middle of a character
            return raw[: error.start].decode("utf-8-sig")
        return raw.decode("cp1252", errors="replace")


def _head(path: Path, size: int = MAX_TEXT_BYTES) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


def _text(path: Path, out: Reading) -> None:
    out.lines.extend(_decode(_head(path)).splitlines())


def _rtf(path: Path, out: Reading) -> None:
    text = _decode(_head(path))
    text = re.sub(
        r"\{\\(?:fonttbl|colortbl|stylesheet|info|\*)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", text
    )
    text = re.sub(
        r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m[1]).decode("cp1252", "replace"), text
    )
    text = re.sub(r"\\(?:par|line)\b ?", "\n", text)
    text = re.sub(r"\\tab\b ?", "  ", text)
    out.lines.extend(re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", text).splitlines())


class _PageText(HTMLParser):
    _BLOCKS = frozenset(
        [
            "p",
            "div",
            "br",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "table",
            "section",
            "article",
            "header",
        ]
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.text: list[str] = [""]
        self._inside: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "title"):
            self._inside.append(tag)
        elif tag in self._BLOCKS:
            self.text.append("")
        elif tag in ("td", "th"):
            self.text[-1] += "  "

    def handle_endtag(self, tag: str) -> None:
        if self._inside and self._inside[-1] == tag:
            self._inside.pop()
        elif tag in self._BLOCKS:
            self.text.append("")

    def handle_data(self, data: str) -> None:
        if not self._inside:
            self.text[-1] += data.replace("\n", " ")
        elif self._inside[-1] == "title":
            self.title += data


def _html_lines(markup: str, out: Reading) -> None:
    page = _PageText()
    page.feed(markup)
    page.close()
    _put(out, "title", page.title)
    out.lines.extend(page.text)


def _html(path: Path, out: Reading) -> None:
    _html_lines(_decode(_head(path, 2 * MAX_TEXT_BYTES)), out)


def _eml(path: Path, out: Reading) -> None:
    message = email.message_from_bytes(_head(path, 2 * 1024 * 1024), policy=email.policy.default)
    _put(out, "subject", str(message.get("subject", "")))
    name, address = parseaddr(str(message.get("from", "")))
    _put(out, "sender", name or address)
    sent = message.get("date")
    if sent:
        out.dates["sent"] = parsedate_to_datetime(str(sent)).replace(tzinfo=None)
    body = message.get_body(preferencelist=("plain", "html"))
    if body is not None:
        content = body.get_content()
        if isinstance(content, str):
            if body.get_content_type() == "text/html":
                _html_lines(content, out)
            else:
                out.lines.extend(content.splitlines())


# Photos and video --------------------------------------------------------------------


def _exif(path: Path, out: Reading) -> None:
    """Date taken and camera, from the EXIF block of JPEG, HEIC, WebP, PNG or TIFF."""
    raw = _head(path, 1024 * 1024)
    if raw[:4] in (b"II*\x00", b"MM\x00*"):
        block = raw
    else:
        at = raw.find(b"Exif\x00\x00")
        if at >= 0:
            block = raw[at + 6 :]
        elif raw.startswith(b"\x89PNG") and (at := raw.find(b"eXIf")) >= 0:
            block = raw[at + 4 :]
        else:
            return
    if block[:2] not in (b"II", b"MM") or len(block) < 8:
        return
    order = "<" if block[:2] == b"II" else ">"

    def directory(offset: int) -> dict[int, tuple[int, int, bytes]]:
        entries: dict[int, tuple[int, int, bytes]] = {}
        if offset + 2 > len(block):
            return entries
        (count,) = struct.unpack_from(order + "H", block, offset)
        for i in range(min(count, 200)):
            at = offset + 2 + i * 12
            if at + 12 > len(block):
                break
            tag, kind, size = struct.unpack_from(order + "HHI", block, at)
            entries[tag] = (kind, size, block[at + 8 : at + 12])
        return entries

    def text(entry: tuple[int, int, bytes] | None) -> str:
        if entry is None or entry[0] != 2 or entry[1] > 1000:
            return ""
        _, size, inline = entry
        if size <= 4:
            data = inline[:size]
        else:
            (at,) = struct.unpack(order + "I", inline)
            data = block[at : at + size]
        return data.split(b"\x00")[0].decode("latin-1").strip()

    (start,) = struct.unpack_from(order + "I", block, 4)
    main = directory(start)
    _put(out, "camera", text(main.get(0x0110)))
    taken = ""
    if 0x8769 in main:
        (sub,) = struct.unpack(order + "I", main[0x8769][2])
        taken = text(directory(sub).get(0x9003))
    taken = taken or text(main.get(0x0132))
    if taken:
        try:
            out.dates["taken"] = datetime.strptime(taken[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            out.problem = "has a photo date that makes no sense"


def _atoms(handle: BinaryIO, end: int) -> Iterable[tuple[bytes, int, int]]:
    while handle.tell() + 8 <= end:
        start = handle.tell()
        size, name = struct.unpack(">I4s", handle.read(8))
        body = start + 8
        if size == 1:
            (size,) = struct.unpack(">Q", handle.read(8))
            body += 8
        elif size == 0:
            size = end - start
        if size < 8:
            return
        yield name, body, start + size
        handle.seek(start + size)


def _movie(path: Path, out: Reading) -> None:
    with path.open("rb") as handle:
        for name, body, stop in _atoms(handle, path.stat().st_size):
            if name != b"moov":
                continue
            handle.seek(body)
            for inner, at, _ in _atoms(handle, stop):
                if inner == b"mvhd":
                    handle.seek(at)
                    raw = handle.read(12)
                    seconds = (
                        struct.unpack(">Q", raw[4:12])[0]
                        if raw[0]
                        else struct.unpack(">I", raw[4:8])[0]
                    )
                    if seconds:
                        epoch = datetime(1904, 1, 1, tzinfo=timezone.utc)
                        when = (epoch + timedelta(seconds=seconds)).astimezone()
                        out.dates["taken"] = when.replace(tzinfo=None)
                    return
            return


# Music -------------------------------------------------------------------------------

_ID3 = {
    "TIT2": "title", "TPE1": "artist", "TALB": "album", "TRCK": "track", "TCON": "genre",
    "TYER": "year", "TDRC": "year", "TT2": "title", "TP1": "artist", "TAL": "album", "TRK": "track",
}  # fmt: skip


def _mp3(path: Path, out: Reading) -> None:
    with path.open("rb") as handle:
        head = handle.read(10)
        if head[:3] != b"ID3":
            return
        version = head[3]
        size = _syncsafe(head[6:10])
        raw = handle.read(min(size, 1024 * 1024))
    at = 0
    id_size, header = (3, 6) if version == 2 else (4, 10)
    while at + header <= len(raw) and raw[at]:
        name = raw[at : at + id_size].decode("latin-1")
        if version == 2:
            length = int.from_bytes(raw[at + 3 : at + 6], "big")
        elif version == 4:
            length = _syncsafe(raw[at + 4 : at + 8])
        else:
            length = int.from_bytes(raw[at + 4 : at + 8], "big")
        data = raw[at + header : at + header + length]
        at += header + length
        if name in _ID3 and data:
            encoding = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(
                data[0], "latin-1"
            )
            text = data[1:].decode(encoding, errors="replace").split("\x00")[0]
            _tag(out, _ID3[name], text)


def _syncsafe(raw: bytes) -> int:
    value = 0
    for byte in raw:
        value = (value << 7) | (byte & 0x7F)
    return value


def _tag(out: Reading, key: str, text: str) -> None:
    if key == "track":
        text = text.split("/")[0]
    if key == "year":
        text = text[:4]
    _put(out, key, text)


def _flac(path: Path, out: Reading) -> None:
    names = {"TITLE": "title", "ARTIST": "artist", "ALBUM": "album", "TRACKNUMBER": "track",
             "DATE": "year", "GENRE": "genre"}  # fmt: skip
    with path.open("rb") as handle:
        if handle.read(4) != b"fLaC":
            return
        last = False
        while not last:
            header = handle.read(4)
            if len(header) < 4:
                return
            last, kind = bool(header[0] & 0x80), header[0] & 0x7F
            length = int.from_bytes(header[1:], "big")
            if kind != 4:
                handle.seek(length, 1)
                continue
            raw = handle.read(length)
            at = 4 + int.from_bytes(raw[:4], "little")
            count = int.from_bytes(raw[at : at + 4], "little")
            at += 4
            for _ in range(min(count, 200)):
                size = int.from_bytes(raw[at : at + 4], "little")
                key, _, value = (
                    raw[at + 4 : at + 4 + size].decode("utf-8", "replace").partition("=")
                )
                at += 4 + size
                if key.upper() in names:
                    _tag(out, names[key.upper()], value)
            return


# Where it was downloaded from ----------------------------------------------------------


def origin_site(path: Path) -> str:
    """The website a file came from, as already recorded on the file by the system."""
    for url in _origin_urls(path):
        host = urlsplit(url).hostname or ""
        if "." in host:
            return host.removeprefix("www.")
    return ""


def parse_zone_identifier(text: str) -> list[str]:
    found = dict(re.findall(r"^(ReferrerUrl|HostUrl)=(\S+)", text, re.MULTILINE))
    return [found[k] for k in ("ReferrerUrl", "HostUrl") if k in found]


def _origin_urls(path: Path) -> list[str]:
    if sys.platform == "win32":
        try:
            with open(f"{path}:Zone.Identifier", encoding="utf-8", errors="replace") as handle:  # noqa: PTH123
                return parse_zone_identifier(handle.read(8192))
        except OSError:  # no such stream: the file was not downloaded
            return []
    if sys.platform == "darwin":
        done = subprocess.run(
            ["/usr/bin/xattr", "-px", "com.apple.metadata:kMDItemWhereFroms", str(path)],
            capture_output=True, text=True, check=False, timeout=5,
        )  # fmt: skip
        if done.returncode:
            return []
        urls = plistlib.loads(bytes.fromhex(re.sub(r"\s", "", done.stdout)))
        return [u for u in reversed(urls) if isinstance(u, str)]
    import os

    urls = []
    for name in ("user.xdg.referrer.url", "user.xdg.origin.url"):
        try:
            urls.append(os.getxattr(path, name).decode("utf-8", "replace"))
        except OSError:  # not set, or the disk does not support it
            continue
    return urls


_TEXT_KINDS = (
    ".txt .md .markdown .csv .tsv .log .json .xml .yml .yaml .ini .tex .srt .vtt .ics .vcf"
)
_READERS: dict[str, Callable[[Path, Reading], None]] = {
    ".pdf": _pdf, ".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx, ".odt": _odt, ".rtf": _rtf,
    ".html": _html, ".htm": _html, ".eml": _eml,
    ".jpg": _exif, ".jpeg": _exif, ".heic": _exif, ".heif": _exif, ".webp": _exif, ".png": _exif,
    ".tif": _exif, ".tiff": _exif, ".dng": _exif,
    ".mp4": _movie, ".mov": _movie, ".m4v": _movie, ".mp3": _mp3, ".flac": _flac,
    **dict.fromkeys(_TEXT_KINDS.split(), _text),
}  # fmt: skip
