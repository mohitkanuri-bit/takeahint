"""The search: given worked examples, find the shortest explanations of the new names.

Each example is a file and the name a person gave it. We walk all the names at once, left to
right. At every point the next piece is either typed text shared by all examples, or an
expression that gives the right text on every one of them. The cheapest paths win.

Cost is measured in bits, so a difference of 3 means "eight times more likely", and theories
that give the same answer on every file in the folder pool their weight before we compare.
"""

from __future__ import annotations

import heapq
import math
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from takeahint.exprs import Const, Expr, OldFolder, Value, const_cost, propose
from takeahint.facts import Facts

KEEP = 20  # best partial theories remembered at each point
PER_STEP = 5  # distinct ways to take the same step


@dataclass(frozen=True)
class Program:
    """A theory: pieces that, joined together, make the name."""

    parts: tuple[Expr, ...]
    cost: float

    def run(self, f: Facts) -> list[Value] | None:
        values = []
        for part in self.parts:
            value = part.eval(f)
            if value is None:
                return None
            values.append(value)
        return values

    def text(self, f: Facts) -> str | None:
        values = self.run(f)
        return None if values is None else "".join(v.text for v in values)

    @property
    def varies(self) -> bool:
        """False when every file would get the same text."""
        return any(not isinstance(p, Const) for p in self.parts)

    def describe(self) -> str:
        return " + ".join(p.describe() for p in self.parts)


@dataclass(frozen=True)
class Example:
    facts: Facts
    target: str


@dataclass(frozen=True)
class _Step:
    values: tuple[str, ...]
    expr: Expr
    cost: float


_MARKS = re.compile(r" - |[_()\[\]{},;|~]")
FOREIGN = 6.0  # bits lost if every other file brings in separators the examples never had


def _foreign(texts: Sequence[str], seen: Sequence[str | None]) -> float:
    """How often this piece drags along separators that no example contained.

    "Night Drive" is a clean piece. If the same expression gives "Lamps - Paper" elsewhere,
    it is cutting in the wrong place, however well it fits the example.
    """
    known = {m for t in texts for m in _MARKS.findall(t)}
    made = [t for t in seen if t is not None]
    if not made:
        return 0.0
    return sum(not known.issuperset(_MARKS.findall(t)) for t in made) / len(made)


def _pool(costs: Sequence[float]) -> float:
    """Combined cost of theories that say the same thing."""
    low = min(costs)
    return low - math.log2(sum(2.0 ** (low - c) for c in costs))


def _steps(examples: Sequence[Example], others: Sequence[Facts], folder: bool) -> list[_Step]:
    proposed: dict[Expr, None] = {}
    for ex in examples:
        for expr in propose(ex.facts, ex.target):
            proposed.setdefault(expr)
        if folder and ex.facts.folder and ex.facts.folder in ex.target:
            proposed.setdefault(OldFolder())

    by_values: dict[tuple[str, ...], list[Expr]] = defaultdict(list)
    for expr in proposed:
        values = []
        for ex in examples:
            value = expr.eval(ex.facts)
            if value is None or value.text not in ex.target:
                break
            values.append(value.text)
        else:
            by_values[tuple(values)].append(expr)

    steps = []
    for texts, exprs in by_values.items():
        exprs.sort(key=lambda e: e.cost)
        groups: dict[tuple[str | None, ...], list[Expr]] = defaultdict(list)
        for expr in exprs[:60]:
            seen = tuple(v.text if (v := expr.eval(f)) else None for f in others)
            groups[seen].append(expr)
        pooled = [
            _Step(texts, g[0], _pool([e.cost for e in g]) + FOREIGN * _foreign(texts, seen))
            for seen, g in groups.items()
        ]
        pooled.sort(key=lambda s: s.cost)
        steps.extend(pooled[:PER_STEP])
    return steps


def synthesize(
    examples: Sequence[Example], others: Sequence[Facts] = (), folder: bool = False
) -> list[Program]:
    """The best theories, cheapest first. Empty only if there are no examples."""
    if not examples:
        return []
    targets = [ex.target for ex in examples]
    if folder and len(set(targets)) == 1 and targets[0] == "":
        return [Program((), 0.0)]
    steps = _steps(examples, others, folder)
    first = targets[0]
    goal = tuple(len(t) for t in targets)
    origin = (0,) * len(targets)

    by_start: dict[str, list[_Step]] = defaultdict(list)
    for step in steps:
        by_start[step.values[0][0]].append(step)

    def usable(at: tuple[int, ...]) -> list[tuple[_Step, tuple[int, ...]]]:
        if at[0] >= len(first):
            return []
        return [
            (s, tuple(p + len(v) for p, v in zip(at, s.values, strict=True)))
            for s in by_start.get(first[at[0]], ())
            if all(t.startswith(v, p) for t, v, p in zip(targets, s.values, at, strict=True))
        ]

    # Best partial theories per point, kept apart by whether the last piece was typed.
    Partial = tuple[float, int, tuple[Expr, ...]]
    best: dict[tuple[int, ...], dict[bool, list[Partial]]] = {
        origin: {False: [(0.0, 0, ())], True: []}
    }
    queue = [(0, origin)]
    done: set[tuple[int, ...]] = set()
    moves: dict[tuple[int, ...], list[tuple[_Step, tuple[int, ...]]]] = {}
    tie = 0

    def push(at: tuple[int, ...], typed: bool, items: list[Partial]) -> None:
        if at not in best:
            best[at] = {False: [], True: []}
            heapq.heappush(queue, (sum(at), at))
        slot = best[at][typed]
        slot.extend(items)
        slot.sort(key=lambda p: (p[0], p[1]))
        del slot[KEEP:]

    while queue:
        _, at = heapq.heappop(queue)
        if at in done:
            continue
        done.add(at)
        here = best[at]
        arrived = here[False] + here[True]
        for step, to in moves.setdefault(at, usable(at)):
            grown = []
            for cost, _, parts in arrived:
                tie += 1
                grown.append((cost + step.cost, tie, (*parts, step.expr)))
            push(to, False, grown)
        if not here[False] or at == goal:
            continue
        length = 0
        shortest = min(g - p for g, p in zip(goal, at, strict=True))
        while (
            length < shortest
            and len({t[p + length] for t, p in zip(targets, at, strict=True)}) == 1
        ):
            length += 1
            to = tuple(p + length for p in at)
            if to != goal and not moves.setdefault(to, usable(to)):
                continue
            text = first[at[0] : at[0] + length]
            price = const_cost(text)
            typed = []
            for cost, _, parts in here[False]:
                tie += 1
                typed.append((cost + price, tie, (*parts, Const(text))))
            push(to, True, typed)

    finished = best.get(goal, {False: [], True: []})
    programs = [Program(parts, cost) for cost, _, parts in finished[False] + finished[True]]
    programs.sort(key=lambda p: p.cost)
    return programs[: KEEP * 2]
