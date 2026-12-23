"""How many files must you do by hand before the tool gets the rest exactly right?

    python bench/run.py            summary per task
    python bench/run.py --show X   what it proposes at each step for tasks matching X

Plays a person who renames files in order and, when asked a question, answers it truthfully.
A task is solved when every remaining file is proposed correctly and nothing else is ticked.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from tasks import Task, tasks

from takeahint.engine import Action, Answers, Suggestion, infer

MAX_HANDS = 4


def correct(task: Task, s: Suggestion | None, done: set[str]) -> bool:
    if s is None:
        return False
    got = {r.old: r.new for r in s.rows if r.state == "ready"}
    return got == {k: v for k, v in task.want.items() if k not in done}


def play(task: Task, show: bool = False) -> tuple[int, int, float]:
    """(files done by hand, questions answered, slowest answer in ms). 0 hands means unsolved."""
    todo = list(task.want.items())
    by_path = {f.path: f for f in task.files}
    slowest = 0.0
    asked = 0
    for hands in range(1, min(MAX_HANDS, len(todo) - 1) + 1):
        actions = [Action(by_path[old], new) for old, new in todo[:hands]]
        done = {old for old, _ in todo[:hands]}
        answers = Answers()
        for _ in range(3):
            for f in task.files:
                f.memo.clear()
            start = time.perf_counter()
            s = infer(actions, task.files, answers)
            slowest = max(slowest, (time.perf_counter() - start) * 1000)
            if show:
                print(f"  after {hands}: {s.rule() if s else None} | {s.scope if s else ''}")
                for r in s.rows if s else ():
                    good = task.want.get(r.old) == r.new
                    print(f"    {'ok ' if good else 'BAD'} {r.state:7} {r.old} -> {r.new} {r.why}")
                print(f"    {s.question if s else ''}")
            if correct(task, s, done):
                return hands, asked, slowest
            if s is None or s.question is None:
                break
            q = s.question
            asked += 1
            if q.kind == "scope":
                answers.belongs[q.file] = q.file in task.want
            elif task.want.get(q.file) in q.options:
                answers.names[q.file] = task.want[q.file]
            else:
                break
    return 0, asked, slowest


def main() -> int:
    wanted = sys.argv[sys.argv.index("--show") + 1] if "--show" in sys.argv else None
    results = []
    for task in tasks():
        if wanted is not None and wanted not in task.name:
            continue
        if wanted is not None:
            print(task.name)
        hands, asked, ms = play(task, show=wanted is not None)
        results.append((task, hands, asked, ms))
        note = f"{hands} by hand" + (f" + {asked} answered" if asked else "") if hands else "NOT SOLVED"
        print(f"{task.name:45} {note:25} {ms:6.0f} ms")
    solved = [r for r in results if r[1]]
    counts = {n: sum(1 for r in solved if r[1] == n) for n in range(1, MAX_HANDS + 1)}
    print(f"\n{len(solved)} of {len(results)} solved. By files done by hand: {counts}")
    print(f"No question needed: {sum(1 for r in solved if not r[2])}. Slowest answer: {max(r[3] for r in results):.0f} ms")
    return 0 if len(solved) == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
