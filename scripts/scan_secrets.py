"""Fail if anything private looks like it is about to be published.

Checks every tracked file and, with --history, every line ever added.
Extra words to refuse (names, addresses) can be put in the TAKEAHINT_PRIVATE variable,
separated by commas, so that they never have to be written down in the repository.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    "AWS key": r"\bAKIA[0-9A-Z]{16}\b",
    "API key": r"\bsk-[A-Za-z0-9_\-]{20,}",
    "Google key": r"\bAIza[0-9A-Za-z_\-]{35}",
    "assigned secret": r"(?i)\b(?:password|secret|api_?key|token)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]",
    "email address": r"\b[\w.+-]+@(?!example\.|users\.noreply|anthropic\.com)[\w-]+\.(?:com|net|org|edu|io)\b",
    "home folder": r"(?:/Users/|C:\\+Users\\+)(?!you\b|me\b|name\b|sam\b|runner|<)[A-Za-z][\w.-]+",
}


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, check=True)
    return done.stdout.decode("utf-8", "replace")


def main() -> int:
    checks = {name: re.compile(p) for name, p in PATTERNS.items()}
    for word in filter(None, os.environ.get("TAKEAHINT_PRIVATE", "").split(",")):
        checks["private word"] = re.compile(re.escape(word.strip()), re.IGNORECASE)
    texts: list[tuple[str, str]] = []
    for name in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0"):
        if name and Path(name).is_file():
            texts.append((name, Path(name).read_bytes().decode("utf-8", "replace")))
    if "--history" in sys.argv:
        added = [
            x[1:] for x in git("log", "-p", "--all", "--no-color").splitlines() if x[:1] == "+"
        ]
        texts.append(("(history)", "\n".join(added)))
    hits = [
        f"{name}: {label}: {m.group()[:12]}..."
        for name, text in texts
        for label, pattern in checks.items()
        for m in pattern.finditer(text)
    ]
    print("\n".join(hits) if hits else f"clean: {len(texts)} files checked")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main())
