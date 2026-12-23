"""From "you just did this" to "shall I do the rest?".

``infer`` is a pure function: what you did, what is in the folder, and what you answered go
in; a suggestion comes out. Nothing here touches the disk except to read files.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from takeahint.exprs import Const, Expr, OldFolder, Pick, Value, Whole, const_cost
from takeahint.facts import Facts, split_name, tokenize
from takeahint.moves import problem_with
from takeahint.selector import Theory, belief, theories
from takeahint.synth import Example, Program, synthesize

MAX_GROUP = 8  # recent actions considered together
ASK_BELOW = 0.85  # ask when the leading theory is less sure than this
READY_BITS = 24.0  # how much shorter than "just typed it" one example must be to act on


@dataclass(frozen=True)
class Action:
    """A file you renamed or moved: what it was, and its path now."""

    facts: Facts
    new: str


@dataclass(frozen=True)
class Piece:
    """Part of a new name, and the reason for it."""

    text: str
    part: int  # which piece of the rule; -1 for separators the tool adds
    value: Value | None = None


@dataclass(frozen=True)
class Row:
    old: str
    new: str
    pieces: tuple[Piece, ...] = ()
    state: str = "ready"  # "ready", "maybe" (not ticked), "blocked"
    why: str = ""
    pinned: bool = False


@dataclass(frozen=True)
class Question:
    kind: str  # "name": which of these is right? "scope": does this one belong?
    file: str
    options: tuple[str, ...]


@dataclass(frozen=True)
class RulePart:
    says: str
    typed: bool


@dataclass(frozen=True)
class Suggestion:
    examples: tuple[Row, ...]
    parts: tuple[RulePart, ...]
    scope: str
    rows: tuple[Row, ...]
    skipped: tuple[Row, ...]
    question: Question | None
    sure: float
    level: str  # "ready" or "hunch"
    renames: bool
    moves: bool

    @property
    def ready(self) -> list[Row]:
        return [r for r in self.rows if r.state == "ready"]

    def rule(self) -> str:
        return " + ".join(p.says for p in self.parts)


@dataclass
class Answers:
    """Corrections: exact names given for files, and files said to belong or not."""

    names: dict[str, str] = field(default_factory=dict)
    belongs: dict[str, bool] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.names or self.belongs)


@dataclass
class _Theory:
    """How to build the folder and the name, for one group of actions."""

    names: list[Program]
    folders: list[Program]
    ext: str | None  # a new extension, or None to keep it
    renames: bool
    moves: bool

    @property
    def cost(self) -> float:
        return self.names[0].cost + self.folders[0].cost + (4 if self.ext is not None else 0)


KEEP_NAME = Program((Pick(Whole("name")),), 0.0)
KEEP_FOLDER = Program((OldFolder(),), 0.0)
ROOT_FOLDER = Program((), 0.0)


def _parts(path: str) -> tuple[str, str, str]:
    folder, _, filename = path.rpartition("/")
    return folder, *split_name(filename)


def _explain(actions: Sequence[Action], others: Sequence[Facts] = ()) -> _Theory | None:
    """Theories covering all of these actions together, or None if they have nothing in common."""
    names, folders = [], []
    renames = moves = False
    endings = set()
    for a in actions:
        folder, stem, ext = _parts(a.new)
        renames |= stem != a.facts.stem
        moves |= folder != a.facts.folder
        names.append(Example(a.facts, stem))
        folders.append(Example(a.facts, folder))
        if ext != a.facts.ext:
            endings.add((a.facts.ext, ext))
        elif len(endings):
            return None
    if len(endings) > 1 or not (renames or moves or endings):
        return None
    ending = endings.pop()[1] if endings else None
    name_programs = synthesize(names, others) if renames else [KEEP_NAME]
    folder_programs = synthesize(folders, others, folder=True) if moves else [KEEP_FOLDER]
    if renames and not moves:
        # Giving every file the same name is never what anyone wants.
        name_programs = [p for p in name_programs if p.varies]
    elif renames:
        name_programs = [p for p in name_programs if p.varies] or name_programs
    if not name_programs or not folder_programs:
        return None
    return _Theory(name_programs, folder_programs, ending, renames, moves)


def _typed_cost(a: Action) -> float:
    """What it would cost to say that this was a one-off, typed by hand."""
    folder, stem, _ = _parts(a.new)
    cost = const_cost(stem) if stem != a.facts.stem else 0.0
    return cost + (const_cost(folder) if folder != a.facts.folder else 0.0)


def group(actions: Sequence[Action]) -> list[Action]:
    """The latest action, plus earlier ones that are cheaper to explain together with it."""
    chosen = [actions[-1]]
    alone = _explain(chosen)
    cost = min(alone.cost if alone else math.inf, _typed_cost(actions[-1]))
    for earlier in reversed(actions[-MAX_GROUP:-1]):
        single = _explain([earlier])
        separate = min(single.cost if single else math.inf, _typed_cost(earlier))
        together = _explain([earlier, *chosen])
        if together is not None and together.cost < cost + separate - 1:
            chosen.insert(0, earlier)
            cost = together.cost
    return chosen


def _natural(text: str) -> list[tuple[int, int, str]]:
    return [
        (0, int(x), "") if x.isdecimal() else (1, 0, x.casefold())
        for x in re.split(r"(\d+)", text)
        if x
    ]


def _number(files: Sequence[Facts]) -> None:
    """Give each file its place in line, for rules that count."""
    for f in files:
        f.ranks.clear()
    for i, f in enumerate(sorted(files, key=lambda f: _natural(f.stem))):
        f.ranks["name"] = i
    for i, f in enumerate(sorted(files, key=lambda f: (f.modified, _natural(f.stem)))):
        f.ranks["modified"] = i
    if files and files[0].kind == "picture":
        dated = [(f.date("taken"), f) for f in files]
        if all(when is not None for when, _ in dated):
            for i, (_, f) in enumerate(sorted(dated, key=lambda p: (p[0], _natural(p[1].stem)))):
                f.ranks["taken"] = i


def infer(
    actions: Sequence[Action], files: Sequence[Facts], answers: Answers | None = None
) -> Suggestion | None:
    """The best suggestion for the most recent thing the person was doing, if there is one."""
    if not actions:
        return None
    answers = answers or Answers()
    touched = {a.facts.path for a in actions}
    last = actions[-1]
    nearby = [f for f in files if f.folder == last.facts.folder and f.path not in touched]
    before = [a.facts for a in actions if a.facts.folder == last.facts.folder]
    _number(_count_set([last], [*nearby, *(f for f in before if f is not last.facts)]))
    chosen = group(actions)

    homes = {a.facts.folder for a in chosen}
    peers = [f for f in files if f.folder in homes and f.path not in touched]
    peers = [f for f in peers if not _is_destination(f, chosen)]
    if not peers:
        return None
    by_path = {f.path: f for f in peers}
    corrections = [Action(by_path[p], n) for p, n in answers.names.items() if p in by_path]
    rejected = {p for p, yes in answers.belongs.items() if not yes and p in by_path}
    accepted = [by_path[p] for p, yes in answers.belongs.items() if yes and p in by_path]

    theory, used = _with_corrections(chosen, corrections, peers)
    if theory is None:
        return None
    scope = _scope([*chosen, *used], accepted, peers, rejected, theory)
    if not scope:
        return None
    likely = [f for f in peers if belief(scope, f.path) >= 0.5]
    names = _reweigh(theory.names, likely)
    folders = _reweigh(theory.folders, likely)
    return _suggest(chosen, corrections, peers, scope, theory, names, folders, rejected)


def _is_destination(f: Facts, chosen: Sequence[Action]) -> bool:
    """Files already sitting where the others are being moved to are not candidates."""
    return any(f.folder == _parts(a.new)[0] != a.facts.folder for a in chosen)


def _with_corrections(
    chosen: Sequence[Action], corrections: Sequence[Action], peers: Sequence[Facts]
) -> tuple[_Theory | None, list[Action]]:
    """Learn from corrections too, unless one of them fits no common rule."""
    counted = _count_set(chosen, peers)
    _number(counted)
    theory = _explain(chosen, peers)
    used: list[Action] = []
    for fix in corrections:
        trial = _explain([*chosen, *used, fix], peers)
        limit = (theory.cost if theory else math.inf) + 0.6 * _typed_cost(fix)
        if trial is not None and trial.cost < limit:
            theory = trial
            used.append(fix)
    return theory, used


def _count_set(chosen: Sequence[Action], peers: Sequence[Facts]) -> list[Facts]:
    mine = [a.facts for a in chosen]
    found = theories(mine, peers)
    if not found:
        return mine
    return mine + [f for f in peers if f.path in found[0].files]


def _scope(
    examples: Sequence[Action],
    accepted: Sequence[Facts],
    peers: Sequence[Facts],
    rejected: set[str],
    theory: _Theory,
) -> list[Theory]:
    clues: set[str] = set()
    if theory.moves:
        for a in examples:
            clues |= {t.text.lower() for t in tokenize(_parts(a.new)[0]) if len(t.text) > 2}
    fixed_folder = theory.moves and not theory.folders[0].varies
    return theories(
        [*(a.facts for a in examples), *accepted],
        peers,
        deep=fixed_folder,
        excluded=rejected,
        clues=clues,
    )


def _reweigh(programs: Sequence[Program], files: Sequence[Facts]) -> list[tuple[Program, float]]:
    """Turn costs into probabilities, trusting theories less if they fail on the other files."""
    scored = []
    for p in programs[:24]:
        texts = [p.text(f) for f in files]
        cost = p.cost
        if texts:
            misses = sum(t is None for t in texts) / len(texts)
            made = [t for t in texts if t is not None]
            clashes = 1 - len(set(made)) / len(made) if made and p.varies else 0.0
            cost += 8 * misses + 6 * clashes
        scored.append((p, cost))
    low = min(c for _, c in scored)
    total = sum(2.0 ** (low - c) for _, c in scored)
    ranked = [(p, 2.0 ** (low - c) / total) for p, c in scored]
    return sorted(ranked, key=lambda x: -x[1])


def _pieces(folder: Program, name: Program, ext: str, f: Facts) -> tuple[Piece, ...] | None:
    folder_values, name_values = folder.run(f), name.run(f)
    if name_values is None:
        return None
    if folder_values is None:
        if folder is not KEEP_FOLDER:
            return None
        folder_values = []
    pieces = [Piece(v.text, i, v) for i, v in enumerate(folder_values)]
    if "".join(v.text for v in folder_values):
        pieces.append(Piece("/", -1))
    offset = len(folder.parts)
    pieces += [Piece(v.text, offset + i, v) for i, v in enumerate(name_values)]
    pieces.append(Piece(ext, -1))
    return tuple(pieces)


def _missing(folder: Program, name: Program, f: Facts) -> str:
    """Why a rule does not apply to a file, in words."""
    if f.is_read and f.reading.problem:
        return f"it {f.reading.problem}"
    for part in (*folder.parts, *name.parts):
        if not isinstance(part, OldFolder) and part.eval(f) is None:
            return f"it has no equivalent of {part.describe()}"
    return "the rule does not fit"


def _suggest(
    chosen: Sequence[Action],
    corrections: Sequence[Action],
    peers: Sequence[Facts],
    scope: list[Theory],
    theory: _Theory,
    names: list[tuple[Program, float]],
    folders: list[tuple[Program, float]],
    rejected: set[str],
) -> Suggestion | None:
    name, folder = names[0][0], folders[0][0]
    fixed = {c.facts.path: c.new for c in corrections}
    taken = Counter(f.path.casefold() for f in peers)
    for a in chosen:
        taken[a.new.casefold()] += 1

    rows: list[Row] = []
    skipped: list[Row] = []
    for f in peers:
        sure = belief(scope, f.path)
        if f.path in fixed:
            new = fixed[f.path]
            pieces = _pieces(folder, name, _parts(new)[2], f)
            if pieces is None or "".join(p.text for p in pieces) != new:
                pieces = (Piece(new, -1),)
            rows.append(Row(f.path, new, pieces, "ready", "you said so", pinned=True))
            continue
        if f.path in rejected:
            continue
        ext = f.ext if theory.ext is None else theory.ext
        if theory.ext is not None and f.ext.lower() != chosen[0].facts.ext.lower():
            continue
        pieces = _pieces(folder, name, ext, f)
        if pieces is None:
            if sure >= 0.5:
                skipped.append(Row(f.path, "", (), "blocked", _missing(folder, name, f)))
            continue
        new = "".join(p.text for p in pieces)
        if new == f.path:
            continue
        rows.append(Row(f.path, new, pieces, "ready" if sure >= 0.5 else "maybe"))

    if not rows:
        return None
    rows = _check(rows, taken)
    question = _question(rows, peers, scope, names, folders, set(fixed), theory)
    typed = sum(_typed_cost(a) for a in chosen)
    spent = name.cost * theory.renames + folder.cost * theory.moves
    level = "ready" if len(chosen) > 1 or typed - spent >= READY_BITS else "hunch"
    if not theory.renames and len(chosen) == 1 and not folder.varies:
        level = "hunch"  # one file put in a folder says little about the others
    if not any(r.state == "ready" for r in rows):
        level = "hunch"
    shown_folder = folder if theory.moves else Program((), 0)
    parts = [RulePart(_say(p), isinstance(p, Const)) for p in shown_folder.parts]
    if not theory.moves:
        parts = [RulePart("", True) for _ in folder.parts]
    parts += [RulePart(_say(p), isinstance(p, Const)) for p in name.parts]
    examples = []
    for a in chosen:
        pieces = _pieces(folder, name, _parts(a.new)[2], a.facts) or (Piece(a.new, -1),)
        examples.append(Row(a.facts.path, a.new, pieces, "done"))
    return Suggestion(
        examples=tuple(examples),
        parts=tuple(parts),
        scope=scope[0].says,
        rows=tuple(sorted(rows, key=lambda r: (r.state != "ready", r.state != "maybe"))),
        skipped=tuple(skipped),
        question=question,
        sure=names[0][1] * folders[0][1],
        level=level,
        renames=theory.renames or theory.ext is not None,
        moves=theory.moves,
    )


def _say(part: Expr) -> str:
    return part.describe()


def _check(rows: list[Row], taken: Mapping[str, int]) -> list[Row]:
    """Block anything that would be refused by the disk or land on another file."""
    wanted = Counter(r.new.casefold() for r in rows if r.state == "ready")
    leaving = {r.old.casefold() for r in rows if r.state == "ready"}
    out = []
    for r in rows:
        low = r.new.casefold()
        why = problem_with(r.new)
        if not why and r.state == "ready" and wanted[low] > 1:
            why = "another file would get the same name"
        if not why and taken[low] and low not in leaving and low != r.old.casefold():
            why = "a file with that name is already there"
        out.append(Row(r.old, r.new, r.pieces, "blocked", why, r.pinned) if why else r)
    return out


def _question(
    rows: Sequence[Row],
    peers: Sequence[Facts],
    scope: Sequence[Theory],
    names: Sequence[tuple[Program, float]],
    folders: Sequence[tuple[Program, float]],
    fixed: set[str],
    theory: _Theory,
) -> Question | None:
    """The one question that would settle the most doubt, if there is real doubt."""
    by_path = {f.path: f for f in peers}
    best: tuple[float, str, list[str]] | None = None
    for row in rows:
        if row.state == "maybe" or row.old in fixed:
            continue
        f = by_path[row.old]
        votes: dict[str, float] = defaultdict(float)
        ext = f.ext if theory.ext is None else theory.ext
        for folder, fw in folders[:8]:
            for name, nw in names:
                pieces = _pieces(folder, name, ext, f)
                if pieces is not None and not problem_with(new := "".join(p.text for p in pieces)):
                    votes[new] += fw * nw
        total = sum(votes.values())
        if not total:
            continue
        ranked = sorted(votes, key=lambda n: -votes[n])
        lead = votes[ranked[0]] / total
        if len(ranked) > 1 and lead < ASK_BELOW and (best is None or lead < best[0] - 1e-9):
            options = [n for n in ranked[:3] if votes[n] / total > 0.04]
            if len(options) > 1:
                best = (lead, row.old, options)
    if best is not None:
        return Question("name", best[1], tuple(best[2]))
    unsure = [(abs(belief(scope, r.old) - 0.5), r.old) for r in rows if r.state != "blocked"]
    near = min(unsure, default=(1.0, ""))
    if near[0] < 0.3:
        return Question("scope", near[1], ("yes", "no"))
    return None
