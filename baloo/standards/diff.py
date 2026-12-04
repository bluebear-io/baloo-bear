"""Changed line ranges of a file, from the unified diff patch GitHub returns for a PR file."""

from __future__ import annotations

import re

_HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class PatchParseError(ValueError):
    pass


def changed_ranges(patch: str) -> list[tuple[int, int]]:
    """1-based inclusive new-file ranges of added lines.

    These are the new-side ranges of `git diff -U0` hunks, which the handler judges; pure
    deletions add no range.
    """
    ranges: list[tuple[int, int]] = []
    run_start: int | None = None
    last_added = 0
    for kind, new_line, _ in _walk(patch):
        if kind == "+":
            if run_start is None:
                run_start = new_line
            last_added = new_line
        elif kind in (" ", "@") and run_start is not None:
            ranges.append((run_start, last_added))
            run_start = None
    if run_start is not None:
        ranges.append((run_start, last_added))
    return ranges


def removed_lines(patch: str) -> dict[int, list[str]]:
    """Removed lines keyed by the new-file line they preceded; past the last line for a tail."""
    removed: dict[int, list[str]] = {}
    for kind, new_line, text in _walk(patch):
        if kind == "-":
            removed.setdefault(new_line, []).append(text)
    return removed


def _walk(patch: str):
    """Yield (kind, new_line, text): "+" added at new_line, " " context at new_line, "-" removed
    just before new_line, and "@" at each hunk header."""
    new_line: int | None = None
    for raw in patch.split("\n"):
        header = _HUNK_HEADER.match(raw)
        if header:
            new_line = int(header.group(1))
            yield "@", new_line, ""
            continue
        if new_line is None:
            raise PatchParseError("patch content before the first hunk header")
        if raw.startswith("\\"):
            # "\ No newline at end of file" is a marker, not a line.
            continue
        if raw.startswith("-"):
            yield "-", new_line, raw[1:]
            continue
        kind = "+" if raw.startswith("+") else " "
        yield kind, new_line, raw[1:]
        new_line += 1
