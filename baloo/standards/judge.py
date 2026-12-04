"""LLM judge: one call per skill, covering every changed file that skill applies to."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from baloo.agent.config import get_agent_options
from baloo.agent.pi_runtime import PIAgentBase
from baloo.agent.tiers import RETRY_TURN_BUDGET
from baloo.standards.prompts import CODING_STANDARDS_SYSTEM_PROMPT, judge_tools_prompt

logger = logging.getLogger(__name__)

MIN_LINE_NUMBER_WIDTH = 4
_INT_FIELDS = ("start_line", "end_line", "caused_by_line")
_TEXT_FIELDS = ("file_path", "instruction_quote", "explanation", "fix_hint")
# A malformed answer or a failed model call is usually transient; one retry recovers most.
_ATTEMPTS = 2
_SUMMED_USAGE = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "thinking_tokens",
    "cost_usd",
    "duration_seconds",
)


class JudgeError(RuntimeError):
    def __init__(self, message: str, metadata: dict[str, Any] | None = None):
        super().__init__(message)
        # A failed call still cost money; callers add it to the review's total.
        self.metadata = metadata or {}


@dataclass(frozen=True)
class JudgeFile:
    path: str
    lines: list[str]
    changed_ranges: list[tuple[int, int]]
    # Lines the pull request removed, keyed by the line they preceded (len(lines) + 1 for a tail).
    removed: dict[int, list[str]] = field(default_factory=dict)
    # GitHub's file status: added, modified, renamed, copied or changed.
    status: str = "modified"
    previous_path: str | None = None


@dataclass(frozen=True)
class Violation:
    file_path: str
    skill_name: str
    start_line: int
    end_line: int
    # A changed line inside the violation, so the finding anchors to a line in the PR diff.
    anchor_line: int
    instruction: str
    explanation: str
    fix_hint: str


@dataclass(frozen=True)
class JudgeCallResult:
    violations: list[Violation]
    metadata: dict[str, Any]


def file_lines(content: str) -> list[str]:
    if not content:
        return []
    lines = content.split("\n")
    if content.endswith("\n"):
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def number_file(file: JudgeFile) -> str:
    """Render the file as fixed-width "NNNN| code" rows, with "NNNN+| " on changed lines and
    unnumbered "-| [removed] code" rows for removed lines where they were."""
    width = max(MIN_LINE_NUMBER_WIDTH, len(str(len(file.lines))))
    changed = {line for start, end in file.changed_ranges for line in range(start, end + 1)}
    rows = []
    for number in range(1, len(file.lines) + 2):
        rows.extend(f"{'':>{width}}-| [removed] {line}" for line in file.removed.get(number, []))
        if number <= len(file.lines):
            mark = "+" if number in changed else ""
            rows.append(f"{number:>{width}}{mark}| {file.lines[number - 1]}")
    return "\n".join(rows)


def _boundary(kind: str, content: str) -> str:
    # Derived from the content so the content cannot contain it.
    return f"{kind}_{hashlib.sha256(content.encode('utf-8')).hexdigest()[:24]}"


def _status(file: JudgeFile) -> str:
    if file.previous_path and file.previous_path != file.path:
        return f"{file.status} from {json.dumps(file.previous_path)}"
    return file.status


def build_message(skill_name: str, skill_content: str, files: list[JudgeFile]) -> str:
    skill_boundary = _boundary("SKILL", skill_content)
    parts = [
        f"SKILL NAME: {json.dumps(skill_name)}",
        f"===== BEGIN {skill_boundary} =====",
        skill_content,
        f"===== END {skill_boundary} =====",
    ]
    for file in files:
        numbered = number_file(file)
        file_boundary = _boundary("FILE", numbered)
        parts.extend(
            [
                "",
                f"FILE PATH: {json.dumps(file.path)}",
                f"FILE STATUS: {_status(file)}",
                f"CHANGED RANGES: {json.dumps([list(r) for r in file.changed_ranges])}",
                f"===== BEGIN {file_boundary} =====",
                numbered,
                f"===== END {file_boundary} =====",
            ]
        )
    return "\n".join(parts)


async def judge_skill(
    skill_name: str,
    skill_content: str,
    files: list[JudgeFile],
    *,
    model: str,
    repo_root: Path | None = None,
    max_tool_calls: int = 0,
    review_logger: object | None = None,
) -> JudgeCallResult:
    """Judge files against one skill. With a repo_root and max_tool_calls above 0 the judge may
    read files of that checkout that are not in ``files``, up to max_tool_calls times."""
    if not skill_content.strip():
        raise JudgeError(f"skill {skill_name!r} is blank")
    tools = max_tool_calls if repo_root is not None else 0
    message = build_message(skill_name, skill_content, files)
    spent: dict[str, Any] = {}
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            answer, metadata = await _run_query(message, model, repo_root, tools, review_logger)
            spent = _sum_usage(spent, metadata)
            raw = checklist_violations(answer)
        except Exception as error:
            if isinstance(error, JudgeError):
                spent = _sum_usage(spent, error.metadata)
            if attempt == _ATTEMPTS:
                raise JudgeError(f"{type(error).__name__}: {error}", spent) from error
            logger.warning(
                "Coding standards judge for skill %s failed on attempt %d, retrying: %s",
                skill_name,
                attempt,
                error,
            )
            continue
        break
    violations = resolve_violations(raw, skill_name, files)
    logger.info(
        "Coding standards judge for skill %s: files=%d violations=%d raw=%d attempts=%d "
        "tool_calls=%d tool_cap_reached=%s cost=$%.4f",
        skill_name,
        len(files),
        len(violations),
        len(raw),
        attempt,
        metadata.get("tool_calls") or 0,
        bool(metadata.get("tool_cap_reached")),
        spent.get("cost_usd") or 0.0,
    )
    return JudgeCallResult(
        violations=violations, metadata={**metadata, **spent, "attempts": attempt}
    )


def _sum_usage(total: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    summed = dict(total)
    for key in _SUMMED_USAGE:
        if key not in total and key not in metadata:
            continue
        summed[key] = (summed.get(key) or 0) + (metadata.get(key) or 0)
    return summed


async def _run_query(
    prompt: str,
    model: str,
    repo_root: Path | None,
    max_tool_calls: int,
    review_logger: object | None,
) -> tuple[Any, dict[str, Any]]:
    options = get_agent_options(model=model, thinking_level="off")
    options.system_prompt = CODING_STANDARDS_SYSTEM_PROMPT
    options.no_context_files = True
    if max_tool_calls > 0:
        options.system_prompt += judge_tools_prompt(max_tool_calls)
        options.cwd = str(repo_root)
        options.max_tool_calls = max_tool_calls
        # The steer at the cap only arrives after the turn that crossed it, so the turn
        # budget also bounds the calls: one per turn, then the answer and a retry.
        options.max_turns = max_tool_calls + RETRY_TURN_BUDGET + 1
    else:
        options.no_tools = True
        options.max_turns = RETRY_TURN_BUDGET
    options.name = "CodingStandardsJudge"
    return await PIAgentBase(options).run_query(prompt, review_logger=review_logger)


def checklist_violations(answer: Any) -> list[Any]:
    """Flatten the judge's checklist into one raw violation per occurrence.

    The findings are the checklist itself: asking the model to copy flagged checklist lines into
    a separate list lost some of them, so nothing is copied.
    """
    if not isinstance(answer, dict) or not isinstance(answer.get("checklist"), list):
        raise JudgeError("judge answer has no checklist")
    violations: list[Any] = []
    malformed = 0
    for entry in answer["checklist"]:
        instruction = entry.get("instruction_quote") if isinstance(entry, dict) else None
        occurrences = entry.get("occurrences") if isinstance(entry, dict) else None
        if not isinstance(instruction, str) or not instruction.strip():
            malformed += 1
            continue
        if not isinstance(occurrences, list):
            malformed += 1
            continue
        for occurrence in occurrences:
            if isinstance(occurrence, dict):
                violations.append({**occurrence, "instruction_quote": instruction})
            else:
                violations.append(occurrence)
    if malformed:
        logger.warning("Coding standards judge returned %d malformed checklist entries", malformed)
    return violations


def _is_well_formed(violation: Any) -> bool:
    if not isinstance(violation, dict):
        return False
    for name in _INT_FIELDS:
        value = violation.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            return False
    if not isinstance(violation.get("violates"), bool):
        return False
    return all(
        isinstance(violation.get(name), str) and violation[name].strip() for name in _TEXT_FIELDS
    )


def _anchor_line(
    start: int, end: int, caused_by_line: int, changed_ranges: list[tuple[int, int]]
) -> int | None:
    """The first changed line inside [start, end], else the causing changed line; None when
    the violation touches no changed line."""
    for range_start, range_end in changed_ranges:
        if range_start <= end and start <= range_end:
            return max(start, range_start)
    for range_start, range_end in changed_ranges:
        if range_start <= caused_by_line <= range_end:
            return caused_by_line
    return None


def resolve_violations(
    raw_violations: list[Any], skill_name: str, files: list[JudgeFile]
) -> list[Violation]:
    by_path = {file.path: file for file in files}
    violations: list[Violation] = []
    seen: set[tuple[str, str, int, int]] = set()
    dropped = {"malformed": 0, "not_violating": 0, "unknown_file": 0, "unchanged_lines": 0}
    for raw in raw_violations:
        if not _is_well_formed(raw):
            dropped["malformed"] += 1
            continue
        if not raw["violates"]:
            dropped["not_violating"] += 1
            continue
        file = by_path.get(raw["file_path"])
        if file is None:
            dropped["unknown_file"] += 1
            continue
        line_count = max(len(file.lines), 1)
        start, end = sorted(
            (min(max(raw["start_line"], 1), line_count), min(max(raw["end_line"], 1), line_count))
        )
        anchor = _anchor_line(start, end, raw["caused_by_line"], file.changed_ranges)
        if anchor is None:
            dropped["unchanged_lines"] += 1
            continue
        instruction = " ".join(raw["instruction_quote"].split())
        key = (file.path, instruction, start, end)
        if key in seen:
            continue
        seen.add(key)
        violations.append(
            Violation(
                file_path=file.path,
                skill_name=skill_name,
                start_line=start,
                end_line=end,
                anchor_line=anchor,
                instruction=instruction,
                explanation=raw["explanation"].strip(),
                fix_hint=raw["fix_hint"].strip(),
            )
        )
    if any(dropped.values()):
        logger.warning("Coding standards judge dropped violations for %s: %s", skill_name, dropped)
    return violations
