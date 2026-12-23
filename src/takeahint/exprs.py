"""The vocabulary: every place a piece of a new name could have come from.

An expression takes a file and gives a piece of text plus the evidence for it, or None when
the file has nothing to offer. Its ``cost`` is in bits: how surprising it would be for a
person to have meant this. Cheaper explanations win.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from typing import Any

from takeahint.dates import FORMATS, DateFormat, FoundDate, find_dates
from takeahint.facts import DATE_NAMES, FIELD_NAMES, Facts, tokenize

TEXT_FIELDS = tuple(FIELD_NAMES)
CONTEXT_LINES = 150


@dataclass(frozen=True)
class Value:
    """A piece of text and where it was found."""

    text: str
    where: str = ""
    context: str = ""
    start: int = 0
    end: int = 0

    def with_text(self, text: str) -> Value:
        return Value(text, self.where, self.context, self.start, self.end)


# Making text safe to use as a file name ------------------------------------------------

_ILLEGAL = re.compile(r'[<>:"/\\|?*]')
_ILLEGAL_STYLES = {" - ": " - ", "-": "-", "_": "_", " ": " ", "": ""}


def make_safe(text: str, style: str = "auto") -> str:
    """Remove what no file name may contain. "AC/DC" becomes "AC-DC"."""
    if style == "auto":
        text = re.sub(r"\s*:\s+", " - ", text)
        text = re.sub(r"[/\\|:]", "-", text)
        return _ILLEGAL.sub("", text)
    text = re.sub(r'\s*[<>:"/\\|?*]\s*' if style != "" else _ILLEGAL, style, text)
    return re.sub(r" {2,}", " ", text).strip()


# Rewriting a value: case, separators, padding ------------------------------------------

_CASES: dict[str, Callable[[str], str]] = {
    "": lambda s: s,
    "lower": str.lower,
    "upper": str.upper,
    "title": lambda s: re.sub(
        r"[^\W_]+(?:'[^\W_]+)?", lambda m: m[0][0].upper() + m[0][1:].lower(), s
    ),
    "sentence": lambda s: s[:1].upper() + s[1:].lower(),
}
_CASE_WORDS = {"lower": "in lower case", "upper": "in CAPITALS", "title": "With Capitals",
               "sentence": "with a capital first letter"}  # fmt: skip
_SEP_WORDS = {" ": "with spaces", "_": "with underscores", "-": "with dashes", "": "with no spaces"}
_MONEY = re.compile(
    r"(?P<sym>[$€£¥₹]\s?)?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d\d)?|\d+\.\d\d|\d+)(?![\d.,]*\d)"
)


@dataclass(frozen=True)
class Style:
    case: str = ""
    sep: str | None = None
    illegal: str = "auto"
    pad: int = 0
    money: str = ""

    @property
    def cost(self) -> float:
        return (
            (3.0 if self.case else 0)
            + (2.5 if self.sep is not None else 0)
            + (0.5 if self.illegal != "auto" else 0)
            + (2.0 if self.pad else 0)
            + (1.0 if self.money else 0)
        )

    def apply(self, text: str) -> str | None:
        if self.pad:
            return str(int(text)).zfill(self.pad) if text.isdecimal() else None
        if self.money:
            m = _MONEY.fullmatch(text.strip())
            if m is None:
                return None
            number = m["num"].replace(",", "")
            if self.money == "tidy":
                return (m["sym"] or "").strip() + number
            return number.split(".")[0] if self.money == "whole" else number
        text = _CASES[self.case](text)
        text = make_safe(text, self.illegal)
        if self.sep is not None:
            text = _separators(text).sub(self.sep, text)
        return text

    def describe(self) -> str:
        words = [_CASE_WORDS.get(self.case, "")]
        if self.sep is not None:
            words.append(_SEP_WORDS[self.sep])
        if self.pad:
            words.append("without leading zeros" if self.pad == 1 else f"as {self.pad} digits")
        if self.money:
            words.append(
                {"whole": "in whole units", "tidy": "without commas"}.get(
                    self.money, "without the symbol"
                )
            )
        return " ".join(w for w in words if w)


def _separators(text: str) -> re.Pattern[str]:
    """What divides words here. Dots only count when there are no spaces: "The.Long.Hall"."""
    return _SPACED if any(c.isspace() for c in text) else _DOTTED


_SPACED = re.compile(r"[\s_\-]+")
_DOTTED = re.compile(r"[._\-]+")
PLAIN = Style()


def styles_for(text: str) -> Iterator[Style]:
    """Every rewrite that could be told apart on this text."""
    if text.isdecimal():
        yield PLAIN
        if len(text) <= 6:
            for width in range(1, 6):
                yield Style(pad=width)
        return
    if _MONEY.fullmatch(text.strip()):
        yield PLAIN
        yield Style(money="number")
        yield Style(money="tidy")
        yield Style(money="whole")
        return
    seps = [None, " ", "_", "-", ""] if _separators(text).search(text) else [None]
    illegal = ["auto", *_ILLEGAL_STYLES] if _ILLEGAL.search(text) else ["auto"]
    cases = list(_CASES) if any(c.isalpha() for c in text) else [""]
    for case in cases:
        for sep in seps:
            for bad in illegal:
                yield Style(case, sep, bad)


# Sources: places to look ---------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """Somewhere to look in a file."""

    def find(self, f: Facts) -> Value | None:
        raise NotImplementedError

    def look(self, f: Facts) -> Value | None:
        """``find`` with a per-file memory."""
        if self in f.memo:
            found: Value | None = f.memo[self]
            return found
        value = self.find(f)
        if value is not None and not value.text.strip():
            value = None
        f.memo[self] = value
        return value

    @property
    def cost(self) -> float:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


def _memo(f: Facts, key: Hashable, make: Any) -> Any:
    if key not in f.memo:
        f.memo[key] = make()
    return f.memo[key]


def _ordinal(k: int, noun: str) -> str:
    names = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"]
    if k >= 0:
        return f"the {names[k] if k < len(names) else f'{k + 1}th'} {noun}"
    if k == -1:
        return f"the last {noun}"
    return f"the {names[-k - 1] if -k <= len(names) else f'{-k}th'}-to-last {noun}"


_FIELD_COST = {"name": 0.0, "title": 1.5, "folder": 3.0, "author": 3.0, "site": 3.0, "camera": 3.0}


@dataclass(frozen=True)
class Whole(Source):
    field: str

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        return Value(text, self.field, text, 0, len(text))

    @property
    def cost(self) -> float:
        return 3.5 + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        return FIELD_NAMES[self.field]


@dataclass(frozen=True)
class Tokens(Source):
    """A run of words or numbers, counted from either end."""

    field: str
    first: int
    last: int

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        tokens = _memo(f, ("tokens", self.field), lambda: tokenize(text))
        n = len(tokens)
        a = self.first if self.first >= 0 else n + self.first
        b = self.last if self.last >= 0 else n + self.last
        if not 0 <= a <= b < n:
            return None
        start, end = tokens[a].start, tokens[b].end
        return Value(text[start:end], self.field, text, start, end)

    @property
    def cost(self) -> float:
        depth = min(abs(self.first), 6) + min(abs(self.last), 6)
        crossing = 1.0 if (self.first < 0) != (self.last < 0) else 0.0
        return 5.5 + 0.35 * depth + crossing + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        field = FIELD_NAMES[self.field]
        if self.first == self.last:
            return f"{_ordinal(self.first, 'part')} of {field}"
        if self.first == 0 and self.last > 0:
            return f"the first {self.last + 1} parts of {field}"
        if self.last == -1 and self.first < 0:
            return f"the last {-self.first} parts of {field}"
        if self.last == -1:
            return f"{field} from {_ordinal(self.first, 'part')} on"
        if self.first == 0:
            return f"{field} without the last {-self.last - 1 or ''} part{'s' if self.last < -2 else ''}"
        return f"{_ordinal(self.first, 'part')} to {_ordinal(self.last, 'part')} of {field}"


@dataclass(frozen=True)
class Number(Source):
    field: str
    index: int

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        numbers = _memo(
            f, ("numbers", self.field), lambda: [t for t in tokenize(text) if t.text.isdecimal()]
        )
        if not -len(numbers) <= self.index < len(numbers):
            return None
        t = numbers[self.index]
        return Value(t.text, self.field, text, t.start, t.end)

    @property
    def cost(self) -> float:
        return 5.0 + 0.7 * min(abs(self.index), 5) + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        noun = "the number" if self.index in (0, -1) else _ordinal(self.index, "number")
        return f"{noun} in {FIELD_NAMES[self.field]}"


DELIMITERS = (" - ", " – ", "_", "-", " ", ",", ".", "(", ")", "[", "]", " by ", "~", "+", "@", "#")


@dataclass(frozen=True)
class Segment(Source):
    """What sits between separators: "Artist - Song" is two segments."""

    field: str
    delimiter: str
    index: int

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        if self.delimiter not in text:
            return None
        parts = text.split(self.delimiter)
        if not -len(parts) <= self.index < len(parts):
            return None
        k = self.index % len(parts)
        start = sum(len(p) + len(self.delimiter) for p in parts[:k])
        return _stripped(text, start, start + len(parts[k]), self.field)

    @property
    def cost(self) -> float:
        return 6.0 + 0.7 * min(abs(self.index), 6) + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        d = "a space" if self.delimiter == " " else f"“{self.delimiter.strip()}”"
        return f"{_ordinal(self.index, 'piece')} of {FIELD_NAMES[self.field]}, split at {d}"


@dataclass(frozen=True)
class Side(Source):
    """Everything before or after a separator."""

    field: str
    delimiter: str
    after: bool
    last: bool

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        at = text.rfind(self.delimiter) if self.last else text.find(self.delimiter)
        if at < 0:
            return None
        if self.after:
            return _stripped(text, at + len(self.delimiter), len(text), self.field)
        return _stripped(text, 0, at, self.field)

    @property
    def cost(self) -> float:
        return 6.5 + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        d = "space" if self.delimiter == " " else f"“{self.delimiter.strip()}”"
        side = "after" if self.after else "before"
        return f"{FIELD_NAMES[self.field]} {side} the {'last' if self.last else 'first'} {d}"


OPENERS = (" - ", " – ", "_", "(", "[", ". ", ", ")
CLOSERS = (" - ", " – ", "_", " (", ")", " [", "]", ".", ",", "~")


@dataclass(frozen=True)
class Between(Source):
    """What sits between two different separators: the song in "Artist - Song (Live)"."""

    field: str
    opener: str
    closer: str

    def find(self, f: Facts) -> Value | None:
        text = f.field_text(self.field)
        start = text.find(self.opener)
        if start < 0:
            return None
        start += len(self.opener)
        end = text.find(self.closer, start)
        return _stripped(text, start, len(text) if end < 0 else end, self.field)

    @property
    def cost(self) -> float:
        return 6.5 + _FIELD_COST.get(self.field, 1.0)

    def describe(self) -> str:
        a, b = self.opener.strip() or " ", self.closer.strip() or " "
        return f"what is between “{a}” and “{b}” in {FIELD_NAMES[self.field]}"


def _stripped(text: str, start: int, end: int, where: str) -> Value:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return Value(text[start:end], where, text, start, end)


# Inside the file -----------------------------------------------------------------------

_SMALL_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "no",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
        "your",
        "you",
    ]
)
_BREAKS = ("  ", ",", " (", " - ", " – ", "|", ";", " on ", " for ")
Extent = tuple[str, Any]


def _extent(line: str, start: int, extent: Extent) -> Value | None:
    """The part of a line from ``start``: the rest, some words, or up to a break."""
    while start < len(line) and line[start] in " :#=.-–\t":
        start += 1
    kind, arg = extent
    end = len(line)
    if kind == "words":
        words = list(re.finditer(r"\S+", line[start:]))
        if len(words) < arg:
            return None
        end = start + words[arg - 1].end()
        while end > start and line[end - 1] in ",.;:":
            end -= 1
    elif kind == "until":
        at = line.find(arg, start)
        if at < 0:
            return None
        end = at
    return _stripped(line, start, end, "inside")


def _extent_words(extent: Extent) -> str:
    kind, arg = extent
    if kind == "words":
        return "the word" if arg == 1 else f"the {arg} words"
    return "the text"


def _extent_cost(extent: Extent) -> float:
    kind, arg = extent
    return {"rest": 0.0, "until": 1.0}.get(kind, 0.3 * int(arg) if kind == "words" else 0.0)


@lru_cache(maxsize=4096)
def _anchor(words: str) -> re.Pattern[str]:
    body = r"\s+".join(re.escape(w) for w in words.split(" "))
    return re.compile(rf"(?<![^\W_]){body}(?![^\W_])", re.IGNORECASE)


def _anchor_cost(anchor: str) -> float:
    words = anchor.split(" ")
    if all(w in _SMALL_WORDS or len(w) < 3 for w in words):
        return 4.0
    return 0.6 * abs(len(words) - 2)


@dataclass(frozen=True)
class AfterText(Source):
    """The value next to a label: "Invoice number: 1042"."""

    anchor: str
    extent: Extent

    def find(self, f: Facts) -> Value | None:
        pattern = _anchor(self.anchor)
        for line in f.lines:
            m = pattern.search(line)
            if m and (value := _extent(line, m.end(), self.extent)) and value.text:
                return value
        return None

    @property
    def cost(self) -> float:
        return 7.0 + _anchor_cost(self.anchor) + _extent_cost(self.extent)

    def describe(self) -> str:
        return f"{_extent_words(self.extent)} after “{self.anchor}” inside the file"


@dataclass(frozen=True)
class BelowText(Source):
    """The value on the line under a label."""

    anchor: str
    extent: Extent

    def find(self, f: Facts) -> Value | None:
        lines = f.lines
        for above, line in pairwise(lines):
            if _label(above) == self.anchor:
                return _extent(line, 0, self.extent)
        return None

    @property
    def cost(self) -> float:
        return 8.0 + _extent_cost(self.extent)

    def describe(self) -> str:
        return f"{_extent_words(self.extent)} under “{self.anchor}” inside the file"


@dataclass(frozen=True)
class LineText(Source):
    """A line by its position, or the start of it."""

    index: int
    extent: Extent

    def find(self, f: Facts) -> Value | None:
        lines = f.lines
        if self.index >= len(lines):
            return None
        return _extent(lines[self.index], 0, self.extent)

    @property
    def cost(self) -> float:
        return 7.0 + 0.8 * min(self.index, 8) + _extent_cost(self.extent)

    def describe(self) -> str:
        line = _ordinal(self.index, "line") + " inside the file"
        kind, arg = self.extent
        if kind == "rest":
            return line
        if kind == "words":
            return f"the first {'word' if arg == 1 else f'{arg} words'} of {line}"
        return f"the start of {line}"


@dataclass(frozen=True)
class LineWord(Source):
    """One word of a line, counted from its end: the surname at the top of a resume."""

    line: int
    index: int

    def find(self, f: Facts) -> Value | None:
        if self.line >= len(f.lines):
            return None
        line = f.lines[self.line]
        words = list(re.finditer(r"\S+", line))
        if -self.index > len(words):
            return None
        m = words[self.index]
        value = _stripped(line, m.start(), m.end(), "inside")
        return _stripped(line, m.start(), m.start() + len(value.text.rstrip(",.;:")), "inside")

    @property
    def cost(self) -> float:
        return 7.5 + 0.8 * min(self.line, 8) + 0.5 * (-self.index - 1)

    def describe(self) -> str:
        return f"{_ordinal(self.index, 'word')} of {_ordinal(self.line, 'line')} inside the file"


@dataclass(frozen=True)
class BeforeText(Source):
    """The start of a line, up to a known word: "Acme Corp Invoice"."""

    anchor: str

    def find(self, f: Facts) -> Value | None:
        pattern = _anchor(self.anchor)
        for line in f.lines[:60]:
            m = pattern.search(line)
            if m and line[: m.start()].strip():
                value = _stripped(line, 0, m.start(), "inside")
                return _stripped(line, 0, len(value.text.rstrip(" :-–|,")), "inside")
        return None

    @property
    def cost(self) -> float:
        return 8.0 + _anchor_cost(self.anchor)

    def describe(self) -> str:
        return f"the text before “{self.anchor}” inside the file"


@dataclass(frozen=True)
class Money(Source):
    which: str

    def find(self, f: Facts) -> Value | None:
        found = _memo(f, "money", lambda: _all_money(f))
        if not found:
            return None
        if self.which == "largest":
            best: Value = max(found, key=lambda v: float(re.sub(r"[^\d.]", "", v.text)))
            return best
        value: Value = found[0 if self.which == "first" else -1]
        return value

    @property
    def cost(self) -> float:
        return 8.0 if self.which == "largest" else 8.5

    def describe(self) -> str:
        return f"the {self.which} amount of money inside the file"


def _all_money(f: Facts) -> list[Value]:
    found = []
    for line in f.lines:
        for m in _MONEY.finditer(line):
            if m["sym"] or "." in m["num"]:
                found.append(Value(m.group(), "inside", line, m.start(), m.end()))
    return found


def _label(line: str) -> str:
    return re.sub(r"[\s:#]+$", "", re.sub(r"\s+", " ", line)).lower()


# Dates ---------------------------------------------------------------------------------

DateHit = tuple[FoundDate, Value]


@dataclass(frozen=True)
class DateSource:
    """Somewhere a date can be found. ``place`` picks the kind, ``key`` the exact one."""

    place: str  # "file", "field", "text", "after"
    key: str = ""
    index: int = 0
    day_first: bool = False

    def look(self, f: Facts) -> DateHit | None:
        hit: DateHit | None = _memo(f, self, lambda: self._find(f))
        return hit

    def _find(self, f: Facts) -> DateHit | None:
        if self.place == "file":
            when = f.date(self.key)
            if when is None:
                return None
            shown = f"{when:%Y-%m-%d %H:%M}"
            found = FoundDate(0, 0, when, True, True)
            return found, Value(shown, self.key, shown, 0, len(shown))
        if self.place == "field":
            text = f.field_text(self.key)
            dates = find_dates(text, self.day_first)
            if not -len(dates) <= self.index < len(dates):
                return None
            d = dates[self.index]
            return d, Value(text[d.start : d.end], self.key, text, d.start, d.end)
        if self.place == "text":
            hits = _text_dates(f, self.day_first)
            if not -len(hits) <= self.index < len(hits):
                return None
            return hits[self.index]
        return self._after(f)

    def _after(self, f: Facts) -> DateHit | None:
        pattern = _anchor(self.key)
        lines = f.lines
        for i, line in enumerate(lines):
            m = pattern.search(line)
            if m is None:
                continue
            for d in find_dates(line, self.day_first):
                if d.start >= m.end():
                    return d, Value(line[d.start : d.end], "inside", line, d.start, d.end)
            if i + 1 < len(lines) and _label(line).endswith(self.key):
                for d in find_dates(lines[i + 1], self.day_first)[:1]:
                    below = lines[i + 1]
                    return d, Value(below[d.start : d.end], "inside", below, d.start, d.end)
        return None

    @property
    def cost(self) -> float:
        base = {
            "file": {"taken": 3.5, "sent": 3.5}.get(self.key, 6.5),
            "field": 4.0 + _FIELD_COST.get(self.key, 1.0),
            "text": 6.5,
            "after": 6.0 + _anchor_cost(self.key),
        }[self.place]
        return base + min(abs(self.index), 4) + (1.5 if self.day_first else 0)

    def describe(self) -> str:
        if self.place == "file":
            return DATE_NAMES[self.key]
        if self.place == "field":
            which = "the date" if self.index == 0 else _ordinal(self.index, "date")
            return f"{which} in {FIELD_NAMES[self.key]}"
        if self.place == "text":
            return f"{_ordinal(self.index, 'date')} inside the file"
        return f"the date after “{self.key}” inside the file"


def _text_dates(f: Facts, day_first: bool) -> list[DateHit]:
    def gather() -> list[DateHit]:
        return [
            (d, Value(line[d.start : d.end], "inside", line, d.start, d.end))
            for line in f.lines
            for d in find_dates(line, day_first)
        ]

    hits: list[DateHit] = _memo(f, ("dates", day_first), gather)
    return hits


# Expressions: a source plus how to write it ----------------------------------------------


@dataclass(frozen=True)
class Expr:
    @property
    def cost(self) -> float:
        raise NotImplementedError

    def eval(self, f: Facts) -> Value | None:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError


@dataclass(frozen=True)
class Const(Expr):
    """Characters the person simply typed."""

    text: str

    @property
    def cost(self) -> float:
        return const_cost(self.text)

    def eval(self, f: Facts) -> Value | None:
        return Value(self.text, "typed")

    def describe(self) -> str:
        return f"“{self.text}”"


@lru_cache(maxsize=10_000)
def const_cost(text: str) -> float:
    bits = 1.5
    for c in text:
        bits += 1.8 if c in " -_./()" else 5.5 if c.isdigit() else 4.0
    return bits


@dataclass(frozen=True)
class Pick(Expr):
    source: Source
    style: Style = PLAIN

    @property
    def cost(self) -> float:
        return self.source.cost + self.style.cost

    def eval(self, f: Facts) -> Value | None:
        found = self.source.look(f)
        if found is None:
            return None
        text = self.style.apply(found.text)
        return found.with_text(text) if text else None

    def describe(self) -> str:
        style = self.style.describe()
        return self.source.describe() + (f", {style}" if style else "")


@dataclass(frozen=True)
class DatePick(Expr):
    source: DateSource
    format: DateFormat
    lower: bool = False

    @property
    def cost(self) -> float:
        return self.source.cost + self.format.cost + (3 if self.lower else 0)

    def eval(self, f: Facts) -> Value | None:
        hit = self.source.look(f)
        if hit is None:
            return None
        text = self.format.write_found(hit[0])
        if text is None:
            return None
        return hit[1].with_text(text.lower() if self.lower else text)

    def describe(self) -> str:
        sample = {"YYYY": "year", "MMMM": "month name", "MMM": "short month name", "MM": "month",
                  "DD": "day", "D": "day", "M": "month", "YY": "short year", "Q": "quarter",
                  "DDDD": "weekday", "DDD": "short weekday"}.get(self.format.pattern)  # fmt: skip
        if sample:
            return f"the {sample} of {self.source.describe()}"
        return f"{self.source.describe()}, written like {self.format.write(_SAMPLE)}"


_SAMPLE = find_dates("2026-03-07 14-05-09")[0].when
ORDERS = {"name": "by name", "modified": "oldest first", "taken": "by date taken"}


@dataclass(frozen=True)
class Rank(Expr):
    """A running number: 1, 2, 3."""

    order: str
    start: int
    width: int

    @property
    def cost(self) -> float:
        base = {"name": 6.0, "taken": 7.0, "modified": 7.5}[self.order]
        return base + (0 if self.start == 1 else 1.5 if self.start == 0 else 6) + (self.width > 1)

    def eval(self, f: Facts) -> Value | None:
        rank = f.ranks.get(self.order)
        if rank is None:
            return None
        text = str(rank + self.start).zfill(self.width)
        return Value(text, "count", f"file number {rank + 1}, {ORDERS[self.order]}")

    def describe(self) -> str:
        return f"a running number, {ORDERS[self.order]}"


@dataclass(frozen=True)
class OldFolder(Expr):
    @property
    def cost(self) -> float:
        return 2.0

    def eval(self, f: Facts) -> Value | None:
        return Value(f.folder, "folder", f.folder, 0, len(f.folder)) if f.folder else None

    def describe(self) -> str:
        return "the folder it was in"


# Proposing expressions from one worked example -------------------------------------------


def propose(f: Facts, target: str) -> Iterator[Expr]:
    """Every expression whose value on ``f`` appears somewhere in ``target``."""
    seen: set[Source] = set()
    for source in _sources(f, target):
        if source in seen:
            continue
        seen.add(source)
        found = source.look(f)
        if found is None:
            continue
        for style in styles_for(found.text):
            text = style.apply(found.text)
            if text and text in target:
                yield Pick(source, style)
    yield from _date_picks(f, target)
    for token in tokenize(target):
        if token.text.isdecimal() and len(token.text) <= 5:
            for order, rank in f.ranks.items():
                start = int(token.text) - rank
                if start >= 0:
                    yield Rank(order, start, len(token.text))


def _sources(f: Facts, target: str) -> Iterator[Source]:
    for name in TEXT_FIELDS:
        text = f.field_text(name)
        if not text:
            continue
        yield Whole(name)
        tokens = tokenize(text)[:14]
        n = len(tokenize(text))
        for i in range(len(tokens)):
            for j in range(i, len(tokens)):
                yield Tokens(name, i, j)
                yield Tokens(name, i, j - n)
                yield Tokens(name, i - n, j - n)
        numbers = sum(t.text.isdecimal() for t in tokens)
        for k in range(min(numbers, 6)):
            yield Number(name, k)
            yield Number(name, k - numbers)
        for d in DELIMITERS:
            pieces = text.count(d) + 1
            if pieces == 1:
                continue
            for k in range(min(pieces, 8)):
                yield Segment(name, d, k)
                yield Segment(name, d, k - pieces)
            for after in (True, False):
                yield Side(name, d, after, last=False)
                yield Side(name, d, after, last=True)
        for opener in OPENERS:
            at = text.find(opener)
            if at < 0:
                continue
            for closer in CLOSERS:
                if closer in text[at + len(opener) :]:
                    yield Between(name, opener, closer)
    yield from _text_sources(f, target)


def _text_sources(f: Facts, target: str) -> Iterator[Source]:
    lines = f.lines
    if not lines:
        return
    for which in ("largest", "first", "last"):
        yield Money(which)
    squashed = _squash(target)
    for i, line in enumerate(lines[:15]):
        whole = _squash(line)
        if len(whole) > 2 and whole in squashed:
            yield from _around(lines, i, 0)
        for k in range(1, min(len(line.split()), 3) + 1):
            yield LineWord(i, -k)
    plain = [t.text.lower() for t in tokenize(target)]
    yield from _matching_runs(lines, plain)
    camel = [t.lower() for t in _CAMEL.findall(target)]
    if camel != plain:
        yield from _matching_runs(lines, camel)


_CAMEL = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[^\W\d_A-Za-z]+|\d+")


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def _matching_runs(lines: list[str], wanted: list[str]) -> Iterator[Source]:
    """Places inside the file where a run of the new name's words appears."""
    wanted_set = set(wanted)
    for i, line in enumerate(lines[:CONTEXT_LINES]):
        tokens = tokenize(line)
        words = [t.text.lower() for t in tokens]
        if wanted_set.isdisjoint(words):
            continue
        for a in range(len(tokens)):
            for j in range(len(wanted)):
                if words[a] != wanted[j]:
                    continue
                if a and j and words[a - 1] == wanted[j - 1]:
                    continue  # inside a longer run already handled
                if len(words[a]) < 2 and not words[a].isdigit():
                    run = 1
                    while (
                        a + run < len(words)
                        and j + run < len(wanted)
                        and words[a + run] == wanted[j + run]
                    ):
                        run += 1
                    if run == 1:
                        continue
                yield from _around(lines, i, tokens[a].start)


def _around(lines: list[str], i: int, start: int) -> Iterator[Source]:
    """Ways to point at the text beginning at ``start`` on line ``i``."""
    line = lines[i]
    while start > 0 and line[start - 1] in "$€£¥₹":
        start -= 1
    rest = line[start:]
    extents: list[Extent] = [("rest", None)]
    extents += [("words", n) for n in range(1, min(len(rest.split()), 6) + 1)]
    extents += [("until", b) for b in _BREAKS if b in rest]
    before = _label(line[:start])
    words = [w for w in before.split(" ") if w]
    anchors: list[str] = []
    for n in range(1, min(len(words), 4) + 1):
        anchor = " ".join(words[-n:]).strip("():;,.-–|")
        if anchor and not any(c.isdigit() for c in anchor):
            anchors.append(anchor)
    for extent in extents:
        for anchor in anchors:
            yield AfterText(anchor, extent)
        if not before:
            if i < 15:
                yield LineText(i, extent)
            if i and len(lines[i - 1].split()) <= 5:
                label = _label(lines[i - 1])
                if label and not any(c.isdigit() for c in label):
                    yield BelowText(label, extent)
    if not before:
        for word in rest.split()[1:6]:
            word = word.strip(",.:;()").lower()
            if len(word) > 2 and word.isalpha():
                yield BeforeText(word)


def _date_picks(f: Facts, target: str) -> Iterator[Expr]:
    for source in _date_sources(f):
        hit = source.look(f)
        if hit is None:
            continue
        for fmt in FORMATS:
            text = fmt.write_found(hit[0])
            if not text:
                continue
            if text in target:
                yield DatePick(source, fmt)
            elif text.lower() in target:
                yield DatePick(source, fmt, lower=True)


def _date_sources(f: Facts) -> Iterator[DateSource]:
    for name in DATE_NAMES:
        yield DateSource("file", name)
    for day_first in (False, True):
        for name in ("name", "title", "subject", "folder"):
            count = len(find_dates(f.field_text(name), day_first))
            for k in range(min(count, 3)):
                yield DateSource("field", name, k, day_first)
                yield DateSource("field", name, k - count, day_first)
        hits = _text_dates(f, day_first)
        for k in range(min(len(hits), 4)):
            yield DateSource("text", "", k, day_first)
        if hits:
            yield DateSource("text", "", -1, day_first)
        lines = f.lines
        for i, line in enumerate(lines[:CONTEXT_LINES]):
            for d in find_dates(line, day_first)[:3]:
                words = _label(line[: d.start]).split(" ")
                if not words[-1] and i:
                    words = _label(lines[i - 1]).split(" ")
                for n in range(1, min(len(words), 3) + 1):
                    anchor = " ".join(words[-n:]).strip("():;,.-–|")
                    if anchor and not any(c.isdigit() for c in anchor):
                        yield DateSource("after", anchor, 0, day_first)
