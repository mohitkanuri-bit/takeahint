"""Finding dates in text and writing them the way a person did."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

MONTHS = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]  # fmt: skip
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

_MON = "|".join(f"{m[:3]}(?:{m[3:]})?" if len(m) > 3 else m for m in MONTHS) + "|Sept"
_TIME = (
    r"(?:(?:[ T_\-.,]{1,3}|\s+at\s+)?(?P<H>[01]\d|2[0-3])(?P<ts>[-_.:h]?)"
    r"(?P<m>[0-5]\d)(?:(?P=ts)(?P<s>[0-5]\d))?(?:\d{3})?(?!\d))?"
)
_ISO = re.compile(
    r"(?<!\d)(?P<y>(?:19|20)\d\d)(?P<sep>[-_./ ]?)(?P<mo>0[1-9]|1[0-2])(?P=sep)"
    r"(?P<d>0[1-9]|[12]\d|3[01])(?:" + _TIME + r")(?!\d)"
)
_NUMERIC = re.compile(
    r"(?<![\d./-])(?P<a>\d{1,2})(?P<sep>[-/.])(?P<b>\d{1,2})(?P=sep)(?P<y>(?:19|20)\d\d|\d\d)(?![\d/])"
)
_MONTH_FIRST = re.compile(
    rf"(?<![A-Za-z])(?P<mon>{_MON})(?![A-Za-z])\.?[ \-_]*(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b,?[ \-_]+(?P<y>(?:19|20)\d\d)(?!\d)",
    re.IGNORECASE,
)
_DAY_FIRST = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[ \-_]*(?:of )?(?P<mon>{_MON})(?![A-Za-z])\.?,?[ \-_]*"
    r"(?P<y>(?:19|20)\d\d)(?!\d)",
    re.IGNORECASE,
)
_MONTH_ONLY = re.compile(
    rf"(?<![A-Za-z])(?P<mon>{_MON})(?![A-Za-z])\.?,?[ \-_]*(?P<y>(?:19|20)\d\d)(?!\d)",
    re.IGNORECASE,
)
_YEAR_MONTH = re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)[-_](?P<mo>0[1-9]|1[0-2])(?![\d]|[-_]\d)")


@dataclass(frozen=True)
class FoundDate:
    start: int
    end: int
    when: datetime
    has_day: bool = True
    has_time: bool = False


def _month(name: str) -> int:
    key = name[:3].lower()
    return next(i for i, m in enumerate(MONTHS, 1) if m[:3].lower() == key)


def _make(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> datetime | None:
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


@lru_cache(maxsize=20_000)
def find_dates(text: str, day_first: bool = False) -> tuple[FoundDate, ...]:
    """Every date in ``text``, left to right, never overlapping.

    ``day_first`` decides what 03/04/2026 means. Dates that can only be read one way
    (25/12/2026) are read that way regardless.
    """
    found: list[FoundDate] = []

    def add(m: re.Match[str], when: datetime | None, day: bool = True, time: bool = False) -> None:
        if when is None or any(m.start() < f.end and f.start < m.end() for f in found):
            return
        found.append(FoundDate(m.start(), m.end(), when, day, time))

    for m in _ISO.finditer(text):
        hour = m["H"]
        if hour is not None:
            when = _make(
                int(m["y"]), int(m["mo"]), int(m["d"]), int(hour), int(m["m"]), int(m["s"] or 0)
            )
        else:
            when = _make(int(m["y"]), int(m["mo"]), int(m["d"]))
        add(m, when, time=hour is not None)
    for m in _MONTH_FIRST.finditer(text):
        add(m, _make(int(m["y"]), _month(m["mon"]), int(m["d"])))
    for m in _DAY_FIRST.finditer(text):
        add(m, _make(int(m["y"]), _month(m["mon"]), int(m["d"])))
    for m in _NUMERIC.finditer(text):
        a, b, year = int(m["a"]), int(m["b"]), int(m["y"])
        if year < 100:
            year += 2000 if year < 70 else 1900
        first, second = (b, a) if day_first else (a, b)
        add(m, _make(year, first, second) or _make(year, second, first))
    for m in _MONTH_ONLY.finditer(text):
        add(m, _make(int(m["y"]), _month(m["mon"]), 1), day=False)
    for m in _YEAR_MONTH.finditer(text):
        add(m, _make(int(m["y"]), int(m["mo"]), 1), day=False)
    return tuple(sorted(found, key=lambda f: f.start))


_PARTS: dict[str, Callable[[datetime], str]] = {
    "YYYY": lambda d: f"{d.year:04d}",
    "YY": lambda d: f"{d.year % 100:02d}",
    "MMMM": lambda d: MONTHS[d.month - 1],
    "MMM": lambda d: MONTHS[d.month - 1][:3],
    "MM": lambda d: f"{d.month:02d}",
    "M": lambda d: str(d.month),
    "DDDD": lambda d: WEEKDAYS[d.weekday()],
    "DDD": lambda d: WEEKDAYS[d.weekday()][:3],
    "DD": lambda d: f"{d.day:02d}",
    "D": lambda d: str(d.day),
    "Q": lambda d: f"Q{(d.month - 1) // 3 + 1}",
    "HH": lambda d: f"{d.hour:02d}",
    "hh": lambda d: str((d.hour - 1) % 12 + 1),
    "mm": lambda d: f"{d.minute:02d}",
    "ss": lambda d: f"{d.second:02d}",
    "ap": lambda d: "am" if d.hour < 12 else "pm",
    "AP": lambda d: "AM" if d.hour < 12 else "PM",
}
_PART_RE = re.compile("|".join(sorted(_PARTS, key=len, reverse=True)))

# (pattern, cost in bits). Common ways of writing a date are cheaper to assume.
_CATALOG: list[tuple[str, float]] = [
    ("YYYY-MM-DD", 1), ("YYYY_MM_DD", 2), ("YYYY.MM.DD", 2), ("YYYYMMDD", 2), ("YYYY MM DD", 3),
    ("YY-MM-DD", 3), ("YYMMDD", 3), ("MM-DD-YYYY", 2), ("DD-MM-YYYY", 2), ("MM.DD.YYYY", 3),
    ("DD.MM.YYYY", 2), ("MM_DD_YYYY", 3), ("DD_MM_YYYY", 3), ("MM-DD-YY", 3), ("DD-MM-YY", 3),
    ("MMDDYYYY", 3), ("DDMMYYYY", 3), ("MM-DD", 3), ("M-D-YYYY", 3), ("D-M-YYYY", 3),
    ("M-D-YY", 3), ("M-D", 4), ("M.D.YY", 4), ("M.D", 4),
    ("MMM D YYYY", 2), ("MMMM D YYYY", 2), ("MMM D, YYYY", 2), ("MMMM D, YYYY", 2),
    ("D MMM YYYY", 2), ("D MMMM YYYY", 2), ("DD MMM YYYY", 2), ("MMM DD YYYY", 3),
    ("MMM D", 3), ("MMMM D", 3), ("D MMM", 3), ("D MMMM", 3), ("MMM DD", 4), ("DD MMM", 4),
    ("YYYY-MM", 1), ("YYYY_MM", 2), ("YYYY.MM", 2), ("YYYYMM", 3), ("YYYY MM", 3), ("MM-YYYY", 3),
    ("MMM YYYY", 2), ("MMMM YYYY", 2), ("YYYY MMM", 3), ("YYYY MMMM", 3), ("YYYY-MMM", 3),
    ("MMM-YYYY", 3), ("MMM_YYYY", 3), ("MMMM_YYYY", 3), ("MMMYYYY", 4),
    ("YYYY Q", 3), ("Q YYYY", 3), ("YYYY-Q", 3),
    ("YYYY/MM", 2), ("YYYY/YYYY-MM", 2), ("YYYY/MMMM", 2), ("YYYY/MMM", 3), ("YYYY/MM MMMM", 3),
    ("YYYY", 1.5), ("YY", 5), ("MM", 3), ("M", 5), ("DD", 3.5), ("D", 5), ("MMM", 2),
    ("MMMM", 2), ("DDDD", 3), ("DDD", 3), ("Q", 3),
    ("HHmm", 3), ("HH-mm", 3), ("HH.mm", 3), ("HHmmss", 3), ("HH-mm-ss", 3), ("HH.mm.ss", 3),
    ("hh.mmap", 4), ("hh-mmap", 4), ("hhap", 4), ("hh.mm AP", 4), ("hhAP", 4), ("HH", 5),
]  # fmt: skip


@dataclass(frozen=True)
class DateFormat:
    pattern: str
    cost: float

    @property
    def needs_day(self) -> bool:
        return "D" in self.pattern

    @property
    def needs_time(self) -> bool:
        return any(p in self.pattern for p in ("HH", "hh", "mm"))

    def write(self, when: datetime) -> str:
        return _PART_RE.sub(lambda m: _PARTS[m.group()](when), self.pattern)

    def write_found(self, found: FoundDate) -> str | None:
        if (self.needs_day and not found.has_day) or (self.needs_time and not found.has_time):
            return None
        return self.write(found.when)


FORMATS: tuple[DateFormat, ...] = tuple(DateFormat(p, c) for p, c in _CATALOG)
