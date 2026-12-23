"""Which files did you mean?

Given a few files you touched, every property they share is a theory about the rest: "all
PDFs", "everything from that website", "files that mention biology". Theories are weighed by
the size principle: if you meant *all 40 PDFs*, picking two that both came from the same
website would be a coincidence. If you meant *the 6 files from that website*, it would not.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Hashable, Sequence
from dataclasses import dataclass

from takeahint.facts import Facts, tokenize

_COMMON = frozenset(
    [
        "about",
        "above",
        "after",
        "again",
        "also",
        "another",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "could",
        "date",
        "does",
        "down",
        "during",
        "each",
        "from",
        "have",
        "having",
        "here",
        "into",
        "just",
        "like",
        "made",
        "make",
        "many",
        "more",
        "most",
        "much",
        "must",
        "name",
        "only",
        "other",
        "over",
        "page",
        "pages",
        "same",
        "should",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "time",
        "under",
        "until",
        "very",
        "want",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "within",
        "would",
        "year",
        "your",
        "please",
        "thank",
        "thanks",
        "copy",
        "document",
        "file",
        "number",
        "total",
    ]
)
Key = tuple[Hashable, ...]


@dataclass(frozen=True)
class Theory:
    """One idea of which files belong, already pooled with ideas that pick the same files."""

    says: str
    files: frozenset[str]
    weight: float


def shape(stem: str) -> str:
    """A name with its numbers blanked: "IMG_2041" and "IMG_7" are both "IMG_#"."""
    return re.sub(r"\d+", "#", stem)


def _traits(f: Facts, deep: bool) -> dict[Key, tuple[float, str]]:
    ext = f.ext.lower()
    traits: dict[Key, tuple[float, str]] = {
        ("all",): (4.0, "every file here"),
        ("kind", f.kind): (2.5, f"every {f.kind}"),
        ("ext", ext): (2.0, f"every {ext or 'file without an ending'}"),
    }
    pattern = shape(f.stem)
    if "#" in pattern:
        shown = pattern if len(pattern) < 32 else pattern[:30] + "…"
        traits["shape", pattern, ext] = (1.5, f"files named like {shown}{ext}")
    tokens = tokenize(f.stem)
    if len(tokens) > 1 and tokens[0].text.isalpha() and len(tokens[0].text) > 1:
        head = tokens[0].text.lower()
        traits["head", head] = (3.0, f"names that start with “{tokens[0].text}”")
    for token in tokens:
        if token.text.isalpha() and len(token.text) > 2:
            traits["word", token.text.lower()] = (5.5, f"names with “{token.text.lower()}”")
    if not deep:
        return traits
    site = f.field_text("site")
    if site:
        traits["site", site] = (3.0, f"files downloaded from {site}")
    for field in ("artist", "album", "sender", "author", "camera"):
        value = f.field_text(field)
        if value:
            label = {"artist": "songs by", "album": "songs from", "sender": "mail from",
                     "camera": "photos taken with"}.get(field, "files by")  # fmt: skip
            traits[field, value.lower()] = (4.5, f"{label} {value}")
    taken = f.date("taken")
    if taken:
        traits["taken", taken.year, taken.month] = (5.0, f"photos from {taken:%B %Y}")
    lines = f.lines
    if lines:
        traits["top", lines[0].lower()] = (5.5, f"files that begin “{lines[0][:40]}”")
        for line in lines[:60]:
            for token in tokenize(line):
                word = token.text.lower()
                if len(word) > 3 and word.isalpha() and word not in _COMMON:
                    traits.setdefault(("says", word), (9.5, f"files that mention “{word}”"))
    return traits


def theories(
    examples: Sequence[Facts],
    others: Sequence[Facts],
    *,
    deep: bool = False,
    excluded: Collection[str] = (),
    clues: Collection[str] = (),
) -> list[Theory]:
    """Ideas that cover every example, no excluded file, and at least one other file."""
    if not examples:
        return []

    def traits(f: Facts) -> dict[Key, tuple[float, str]]:
        found: dict[Key, tuple[float, str]] = f.memo.setdefault(("traits", deep), None) or _traits(
            f, deep
        )
        f.memo["traits", deep] = found
        return found

    shared = dict(traits(examples[0]))
    for ex in examples[1:]:
        mine = traits(ex)
        shared = {k: v for k, v in shared.items() if k in mine}
    clue_words = {c.lower() for c in clues}
    names = {f.path for f in examples}
    pooled: dict[frozenset[str], list[tuple[float, str]]] = defaultdict(list)
    for key, (cost, says) in shared.items():
        matched = names | {f.path for f in others if key in traits(f)}
        if len(matched) == len(names) or not matched.isdisjoint(excluded):
            continue
        if any(isinstance(part, str) and part.lower() in clue_words for part in key[1:]):
            cost -= 5  # moved to "Biology", and the file says "biology"
        pooled[frozenset(matched)].append((cost, says))
    out = []
    for files, ideas in pooled.items():
        weight = sum(2.0**-cost for cost, _ in ideas) / len(files) ** len(examples)
        out.append(Theory(min(ideas)[1], files, weight))
    total = sum(t.weight for t in out)
    return sorted((Theory(t.says, t.files, t.weight / total) for t in out), key=lambda t: -t.weight)


def belief(found: Sequence[Theory], path: str) -> float:
    """How sure we are that this file belongs, from 0 to 1."""
    return sum(t.weight for t in found if path in t.files)
