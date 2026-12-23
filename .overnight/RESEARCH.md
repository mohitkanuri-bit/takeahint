# Research

> **Take a Hint was dropped by the user on 2026-12-22 at night Pacific time, no reason given.** Do not bring it back, and do not pick another file-renaming or file-sorting idea. The table and Gate 1 result below are from the first round and are no longer valid. Phase 1 must be redone with fresh candidates.

## Friction patterns observed (anonymised: patterns only)
- Many near-identical document names: same title in different case, trailing spaces, "v2" twice, a doc and its export side by side.
- "Final / OLD / delete me / print" typed into names by hand as a substitute for structure.
- Machine-made names never cleaned up: `Recording YYYY-MM-DD HHMMSS`, `Screen Recording ...`.
- Several kinds of file in one flat folder: school work, audio bounces, CAD/PDF exports, forms.
- The user already automates sorting (mail) by writing out long instructions in prose. The cost is in *explaining the rule*, not in doing it.

Takeaway: people have naming habits. They stop applying them after file three, because the tools want a regex or a prompt.

## Avoided as duplicates of existing work
Paper planes, haircut analysis, CAD/MCP tooling, sci-fi scene, personal-assistant agents.

## Landscape (searched 2026-12-22)
| Group | Examples | You must... |
|---|---|---|
| Pattern renamers | PowerRename, Bulk Rename Utility, regex-rename, renamer, Mass-Renamer | write the rule |
| Rule engines | Hazel, File Juggler, organize, many watch-folder scripts | write the rule |
| LLM organisers | ai-file-sorter, Local-File-Organizer, DocFlow, RenameClick, Zush | trust a model's taste, or prompt it |
| Demonstration agents | Understudy (macOS, screen video + LLM) | record a demo; probabilistic replay |
| Academic | FlashFill (2011), **StriSynth (2015)**: scripts for file manipulation from examples | use a research REPL; looks at names, not inside files |

**Honest novelty claim:** programming-by-example is not new, and StriSynth did it for file names. We found no maintained tool that (1) learns from renames you make in your normal file manager, (2) looks for the source of your new name *inside* the files, and (3) asks one question about the exact file its theories disagree on. This is from a handful of searches, not an exhaustive survey.

## Candidates, scored 0-5
Weights: pain 25, novelty 25, buildable 20, demo 15, local/free 15.

| Idea | Pain | Novel | Build | Demo | Local | Total /5 |
|---|---|---|---|---|---|---|
| **A. Take a Hint**: do it twice by hand, it does the rest | 4 | 4 | 4 | 5 | 5 | **4.30** |
| B. Backstory: any file -> the search, page and site it came from | 3 | 4 | 4 | 4 | 4 | 3.75 |
| C. What Changed: which app altered which PC setting | 3 | 2 | 3 | 3 | 5 | 3.05 |
| D. Fine Print: diff of terms and prices of services you use | 2 | 3 | 3 | 3 | 3 | 2.75 |
| E. Open Loops: finds work you started and abandoned | 3 | 3 | 2 | 3 | 5 | 3.10 |
| F. Seen It: you hit this error before, here is what fixed it | 3 | 3 | 3 | 3 | 4 | 3.15 |
| G. Time Leaks: where the evening went | 3 | 1 | 4 | 3 | 5 | 2.95 |

## Panel notes (adversarial)
1. **Problem researcher:** renaming and filing is weekly at least. Kill risk: "I just leave the mess". Answer: value must show after ONE rename, inside the flow people already have.
2. **Competitive skeptic:** killed C (Regshot, Autoruns), D (Open Terms Archive), G (ActivityWatch). A survives only if it reads inside files; name-only is StriSynth.
3. **Visionary:** the wow is seeing your own filename light up, piece by piece, with the line of the PDF each piece came from.
4. **Architect:** no services, polling watcher, one pure-Python dependency (pypdf).
5. **Engine:** exact search plus shortest-explanation ranking. No model needed.
6. **OS:** no hooks, no admin. File IDs from `os.stat` work on NTFS. Must not trigger OneDrive downloads.
7. **DX:** a local page plus a plain CLI. Correcting one preview row must re-teach everything.
8. **AI reliability:** when theories disagree, show it and ask. Never guess quietly.
9. **Security:** local only, token-guarded, never overwrites, everything undoable, never reads browser history (killed B's core: too invasive for the payoff). The download site Windows already stores on the file is kept as one clue.
10. **QA:** every scenario is generated from fixtures; a benchmark counts how many examples each task needs.

**Gate 1: A wins, 4+ in every category.** B is the runner-up; its harmless half (origin site) is folded into A.
