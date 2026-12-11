"""Inline the shared widget runtime into every widget template (plan 6.2: single-file widgets).

Widget templates keep `/* @inline <file> */ ... /* @end <file> */` markers; this replaces what's between
them with the current `_shared/widgets/runtime/<file>`. The inlined template is what's committed, hashed
into `widget_sha`, served by the widget origin and sent to Teams, so the file that was reviewed is the file
that runs. Run after editing the runtime or tokens:

    python -m claims_core.widget_build          # rewrite templates
    python -m claims_core.widget_build --check  # exit 1 if any template is out of date (tests and lint)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from . import cards

RUNTIME_FILES = ("card-tokens.css", "card-runtime.js")
MARKER = re.compile(r"(/\* @inline (?P<name>[\w.-]+) \*/\n)(?P<body>.*?)(/\* @end (?P=name) \*/)", re.S)


def runtime_dir() -> Path:
    return cards.root() / "_shared" / "widgets" / "runtime"


def templates() -> list[Path]:
    root = cards.root()
    return sorted(p for p in root.glob("**/widget.html") if "runtime" not in p.parts)


def inline(html: str, sources: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group("name")
        if name not in sources:
            raise KeyError(f"unknown inline source {name}")
        body = sources[name] if sources[name].endswith("\n") else sources[name] + "\n"
        return match.group(1) + body + match.group(4)
    return MARKER.sub(replace, html)


def build(check: bool = False) -> list[Path]:
    """Inline the runtime into every template. Returns the templates that were (or would be) changed."""
    sources = {name: (runtime_dir() / name).read_text() for name in RUNTIME_FILES}
    changed = []
    for path in templates():
        html = path.read_text()
        if not MARKER.search(html):
            continue
        out = inline(html, sources)
        if out != html:
            changed.append(path)
            if not check:
                path.write_text(out)
    return changed


def main(argv: list[str]) -> int:
    check = "--check" in argv
    changed = build(check=check)
    for path in changed:
        print(f"{'out of date' if check else 'inlined'}: {path.relative_to(cards.root())}")
    return 1 if check and changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
