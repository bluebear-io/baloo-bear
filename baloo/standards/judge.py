"""LLM judge of changed files against one skill: a candidates call, then a verdicts call."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from baloo.agent.config import get_agent_options
from baloo.agent.pi_runtime import PIAgentBase
from baloo.agent.tiers import RETRY_TURN_BUDGET
from baloo.standards.prompts import (
    CANDIDATES_SYSTEM_PROMPT,
    VERDICTS_SYSTEM_PROMPT,
    judge_tools_prompt,
)

logger = logging.getLogger(__name__)

MIN_LINE_NUMBER_WIDTH = 4
_INT_FIELDS = ("start_line", "end_line", "caused_by_line")
_TEXT_FIELDS = ("file_path", "instruction_quote", "explanation", "fix_hint")
# A malformed answer or a failed model call is usually transient; one retry recovers most.
_ATTEMPTS = 2
# A numbered rule starts at column 0; its indented body runs to the next column-0 line outside a
# code fence (a rule, a heading or plain text).
_RULE_START = re.compile(r"^\d+\. ")
# CommonMark fences: a backtick opener's info string has no backtick, and only a run of the same
# character, at least as long and alone on its line, closes the block.
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
# A linter enforces a rule whose title is followed by this comment, so the judge never sees the rule.
_LINT_MARKER = "<!-- Lint:"
_SUMMED_USAGE = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "thinking_tokens",
    "cost_usd",
    "duration_seconds",
    "tool_calls",
    "attempts",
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


def drop_lint_rules(skill_content: str) -> tuple[str, int]:
    """Return the skill without its lint-enforced rules, and how many rules were dropped."""
    kept: list[str] = []
    block: list[str] = []
    dropped = 0
    fence = ""
    for line in skill_content.splitlines(keepends=True):
        starts_column_0 = line.strip() != "" and not line[0].isspace()
        if block and not fence and starts_column_0:
            dropped += _flush(block, kept)
            block = []
        if block or (not fence and _RULE_START.match(line)):
            block.append(line)
        else:
            kept.append(line)
        fence = _fence_after(line, fence)
    dropped += _flush(block, kept)
    return "".join(kept), dropped


def _fence_after(line: str, fence: str) -> str:
    match = _FENCE.match(line.rstrip("\n"))
    if not match:
        return fence
    run, rest = match.groups()
    if not fence:
        return "" if run[0] == "`" and "`" in rest else run
    closes = run[0] == fence[0] and len(run) >= len(fence) and not rest.strip()
    return "" if closes else fence


def _flush(block: list[str], kept: list[str]) -> int:
    if len(block) > 1 and block[1].strip().startswith(_LINT_MARKER):
        return 1
    kept.extend(block)
    return 0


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
    thinking_level: str = "high",
    repo_root: Path | None = None,
    max_tool_calls: int = 0,
    review_logger: object | None = None,
) -> JudgeCallResult:
    """Judge files against one skill in two calls: the first lists every place an instruction is
    about, the second gives each place its own verdict. With a repo_root and max_tool_calls above
    0 the verdicts call may read files of that checkout that are not in ``files``."""
    if not skill_content.strip():
        raise JudgeError(f"skill {skill_name!r} is blank")
    judged_content, dropped = drop_lint_rules(skill_content)
    if dropped:
        logger.info("Skill %s: %d lint-enforced rules left out of judging", skill_name, dropped)
        if not any(_RULE_START.match(line) for line in judged_content.splitlines()):
            return JudgeCallResult(violations=[], metadata={"candidates": 0})
    message = build_message(skill_name, judged_content, files)
    spent: dict[str, Any] = {}
    query = _Query(model=model, thinking_level=thinking_level, review_logger=review_logger)
    candidates, spent = await _stage(
        "candidates",
        skill_name,
        spent,
        query,
        message,
        CANDIDATES_SYSTEM_PROMPT,
        None,
        0,
        candidate_list,
    )
    if not candidates:
        logger.info(
            "Coding standards judge for skill %s: files=%d candidates=0 cost=$%.4f",
            skill_name,
            len(files),
            spent.get("cost_usd") or 0.0,
        )
        return JudgeCallResult(violations=[], metadata={**spent, "candidates": 0})
    tools = max_tool_calls if repo_root is not None else 0
    raw, spent = await _stage(
        "verdicts",
        skill_name,
        spent,
        query,
        message + "\n\n" + candidates_block(candidates),
        VERDICTS_SYSTEM_PROMPT,
        repo_root,
        tools,
        verdict_list,
        # The extension rejects a submit_verdicts call that leaves a candidate out.
        {"BALOO_JUDGE_CANDIDATE_COUNT": str(len(candidates))},
    )
    # Each verdict answers one candidate, so it keeps that candidate's file; the verdict may only
    # correct the lines within it.
    file_of = {c["id"]: c["file_path"] for c in candidates}
    # submit_verdicts rejects such a list, so reaching this means the extension did not check it.
    unjudged = sorted(set(file_of) - {v.get("id") for v in raw if isinstance(v, dict)})
    if unjudged:
        raise JudgeError(
            f"no verdict for candidates {', '.join(map(str, unjudged))} of {len(candidates)}", spent
        )
    raw = [
        (
            {**v, "file_path": file_of[v["id"]]}
            if isinstance(v, dict) and v.get("id") in file_of
            else v
        )
        for v in raw
    ]
    violations = resolve_violations(raw, skill_name, files)
    logger.info(
        "Coding standards judge for skill %s: files=%d candidates=%d verdicts=%d violations=%d "
        "attempts=%d tool_calls=%d cost=$%.4f",
        skill_name,
        len(files),
        len(candidates),
        len(raw),
        len(violations),
        spent.get("attempts") or 0,
        spent.get("tool_calls") or 0,
        spent.get("cost_usd") or 0.0,
    )
    return JudgeCallResult(violations=violations, metadata={**spent, "candidates": len(candidates)})


_JUDGE_TOOLS_EXTENSION = (
    Path(__file__).resolve().parent.parent.parent / "extensions" / "baloo-judge-tools.ts"
)


@dataclass(frozen=True)
class _Query:
    model: str
    thinking_level: str
    review_logger: object | None


async def _stage(
    stage: str,
    skill_name: str,
    spent: dict[str, Any],
    query: _Query,
    message: str,
    system_prompt: str,
    repo_root: Path | None,
    max_tool_calls: int,
    parse: Callable[[Any], list[Any]],
    extra_env: dict[str, str] | None = None,
) -> tuple[list[Any], dict[str, Any]]:
    submit_tool = f"submit_{stage}"
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            answer, metadata = await _run_query(
                message,
                system_prompt,
                query,
                repo_root,
                max_tool_calls,
                submit_tool,
                extra_env or {},
            )
            spent = _sum_usage(spent, {**metadata, "attempts": 1})
            return parse(answer), spent
        except Exception as error:
            if isinstance(error, JudgeError):
                spent = _sum_usage(spent, {**error.metadata, "attempts": 1})
            if attempt == _ATTEMPTS:
                raise JudgeError(f"{stage}: {type(error).__name__}: {error}", spent) from error
            logger.warning(
                "Coding standards judge %s call for skill %s failed on attempt %d, retrying: %s",
                stage,
                skill_name,
                attempt,
                error,
            )
    raise AssertionError("unreachable")


def _sum_usage(total: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    summed = dict(total)
    for key in _SUMMED_USAGE:
        if key not in total and key not in metadata:
            continue
        summed[key] = (summed.get(key) or 0) + (metadata.get(key) or 0)
    return summed


async def _run_query(
    prompt: str,
    system_prompt: str,
    query: _Query,
    repo_root: Path | None,
    max_tool_calls: int,
    submit_tool: str,
    extra_env: dict[str, str],
) -> tuple[Any, dict[str, Any]]:
    options = get_agent_options(model=query.model, thinking_level=query.thinking_level)
    options.system_prompt = system_prompt
    options.no_context_files = True
    options.extensions = (str(_JUDGE_TOOLS_EXTENSION),)
    options.extension_tools = (submit_tool,)
    options.submit_tool = submit_tool
    options.extra_env = extra_env
    if max_tool_calls > 0:
        options.system_prompt += judge_tools_prompt(max_tool_calls)
        options.cwd = str(repo_root)
        options.max_tool_calls = max_tool_calls
        # The steer at the cap only arrives after the turn that crossed it, so the turn
        # budget also bounds the calls: one per turn, then the answer and a retry.
        options.max_turns = max_tool_calls + RETRY_TURN_BUDGET + 1
    else:
        options.no_tools = True
        # A rejected submit call is answered by the tool, and the model calls it again.
        options.max_turns = RETRY_TURN_BUDGET + 1
    options.name = "CodingStandardsJudge"
    return await PIAgentBase(options).run_query(prompt, review_logger=query.review_logger)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_rule(value: Any) -> bool:
    return _is_int(value) or (isinstance(value, str) and bool(value.strip()))


def candidate_list(answer: Any) -> list[dict[str, Any]]:
    """The well-formed candidates of the first call, numbered from 1."""
    if not isinstance(answer, dict) or not isinstance(answer.get("candidates"), list):
        raise JudgeError("candidates answer has no candidates list")
    candidates: list[dict[str, Any]] = []
    malformed = 0
    for entry in answer["candidates"]:
        if (
            not isinstance(entry, dict)
            or not _is_rule(entry.get("rule"))
            or not isinstance(entry.get("file_path"), str)
            or not _is_int(entry.get("start_line"))
            or not _is_int(entry.get("end_line"))
        ):
            malformed += 1
            continue
        candidates.append(
            {
                "id": len(candidates) + 1,
                "rule": entry["rule"],
                "file_path": entry["file_path"],
                "start_line": entry["start_line"],
                "end_line": entry["end_line"],
                "what": str(entry.get("what") or ""),
            }
        )
    if malformed:
        logger.warning("Coding standards judge returned %d malformed candidates", malformed)
    return candidates


def candidates_block(candidates: list[dict[str, Any]]) -> str:
    content = json.dumps(candidates, ensure_ascii=False)
    boundary = _boundary("CANDIDATES", content)
    return "\n".join(
        [f"CANDIDATES:\n===== BEGIN {boundary} =====", content, f"===== END {boundary} ====="]
    )


def verdict_list(answer: Any) -> list[Any]:
    if not isinstance(answer, dict) or not isinstance(answer.get("verdicts"), list):
        raise JudgeError("verdicts answer has no verdicts list")
    return answer["verdicts"]


def _is_well_formed(violation: Any) -> bool:
    if not isinstance(violation, dict) or not isinstance(violation.get("violates"), bool):
        return False
    if not violation["violates"]:
        return True
    if not all(_is_int(violation.get(name)) for name in _INT_FIELDS):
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
