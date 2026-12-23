# RFC: Take a Hint (locked)

**Hook:** Rename two files. It finishes the rest.
**Mechanism:** a new name is evidence. Search every way the name could have been built from what is known about the file (old name, dates, text inside, tags, origin site), keep the shortest explanations, apply them to the neighbours, and ask about the one file where the explanations disagree.

## Flow
watcher (snapshot diff) -> Event(old path, new path) -> grouping -> synth (k-best programs) + selector (which files) -> Suggestion (preview rows, evidence, question) -> user approves -> apply (journalled) -> undo

## Contracts
- `Facts`: everything known about one file. Read once, cached, never written back.
- `Expr`: `eval(facts) -> Value(text, evidence) | None`, `cost` in bits, `describe()`.
- `Program`: tuple of Expr; concatenation gives the name. `None` from any part means "does not apply to this file".
- `Selector`: predicate over Facts, cost in bits.
- `Suggestion`: rule in English, coloured segments, rows (ticked / possible / skipped+reason), optional question, confidence.
- `Journal`: written before files move; `undo` reverses the last batch.

## Ranking
Minimum description length: typed-in characters cost bits, looked-up values cost bits, shorter total wins. Scope uses the size principle: a rule that matches fewer files explains your examples better. Theories that give the same answer everywhere are merged before anything is asked.

## MVP
1. Learn renames from name, dates, text (PDF, Office, text, mail), photo and music tags, counter.
2. Learn moves into fixed or computed folders.
3. Watch a folder; local page; correct a row to re-teach; one question; apply; undo.
4. CLI one-shot (`like`), `undo`, `history`, `demo`.
5. Benchmark: examples needed per task.

## Non-goals
Cloud, accounts, LLM calls, OCR, deleting files, editing contents, admin rights, a background service that starts itself, reading browser history.
