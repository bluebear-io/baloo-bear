from unittest.mock import AsyncMock, patch

import pytest

from baloo.standards.judge import (
    JudgeError,
    JudgeFile,
    build_message,
    candidate_list,
    judge_skill,
    resolve_violations,
)
from baloo.standards.prompts import CANDIDATES_SYSTEM_PROMPT, VERDICTS_SYSTEM_PROMPT

FILE = JudgeFile(
    path="svc/a.py",
    lines=[f"line {n}" for n in range(1, 11)],
    changed_ranges=[(4, 5)],
)


def _raw(**overrides):
    violation = {
        "file_path": "svc/a.py",
        "instruction_quote": "Never   swallow\n exceptions.",
        "start_line": 4,
        "end_line": 4,
        "caused_by_line": 0,
        "explanation": "It swallows the exception.",
        "violates": True,
        "fix_hint": "Re-raise it.",
    }
    violation.update(overrides)
    return violation


def _candidate(**overrides):
    candidate = {"rule": 3, "file_path": "svc/a.py", "start_line": 4, "end_line": 4, "what": "x"}
    candidate.update(overrides)
    return candidate


def _verdict(**overrides):
    return {"id": 1, "rule": 3, **_raw(**overrides)}


def _candidates(*entries):
    return {"candidates": list(entries)}, {"cost_usd": 0.01}


def _verdicts(*entries):
    return {"verdicts": list(entries)}, {"cost_usd": 0.02}


def test_candidates_are_numbered_and_malformed_ones_skipped():
    answer = {
        "candidates": [
            _candidate(),
            "not a candidate",
            _candidate(start_line="4"),
            _candidate(rule=True),
            _candidate(rule="Never swallow exceptions", start_line=5, end_line=5),
        ]
    }
    assert [(c["id"], c["rule"], c["start_line"]) for c in candidate_list(answer)] == [
        (1, 3, 4),
        (2, "Never swallow exceptions", 5),
    ]


@pytest.mark.parametrize("answer", [None, {}, {"verdicts": []}, {"candidates": "none"}])
def test_an_answer_without_a_candidates_list_is_an_error(answer):
    with pytest.raises(JudgeError):
        candidate_list(answer)


def test_message_marks_changed_lines_of_every_file():
    other = JudgeFile(path="svc/b.py", lines=["x"], changed_ranges=[(1, 1)])
    message = build_message("python", "Never swallow exceptions.", [FILE, other])
    assert "   4+| line 4" in message
    assert "   3| line 3" in message
    assert 'FILE PATH: "svc/b.py"' in message
    assert "CHANGED RANGES: [[4, 5]]" in message


def test_message_names_the_path_a_renamed_file_came_from():
    renamed = JudgeFile(
        path="cmd/bluebear/cli/run.go",
        lines=["x"],
        changed_ranges=[(1, 1)],
        status="renamed",
        previous_path="internal/core/cli/run.go",
    )
    message = build_message("go", "rule", [FILE, renamed])
    assert 'FILE STATUS: renamed from "internal/core/cli/run.go"' in message
    assert "FILE STATUS: modified" in message


def test_message_shows_removed_lines_where_they_were():
    file = JudgeFile(
        path="svc/a.py",
        lines=["def new_name():", "    return 1"],
        changed_ranges=[(1, 1)],
        removed={1: ["def old_name():"], 3: ["# trailing"]},
    )
    numbered = build_message("python", "Skill.", [file]).split("\n")
    old, new, body, trailing = (
        numbered.index("    -| [removed] def old_name():"),
        numbered.index("   1+| def new_name():"),
        numbered.index("   2| " + "    return 1"),
        numbered.index("    -| [removed] # trailing"),
    )
    assert old < new < body < trailing


def test_violation_on_changed_lines_is_kept_and_anchored_to_a_changed_line():
    [violation] = resolve_violations([_raw(start_line=2, end_line=6)], "python", [FILE])
    assert (violation.start_line, violation.end_line, violation.anchor_line) == (2, 6, 4)
    assert violation.instruction == "Never swallow exceptions."
    assert violation.skill_name == "python"


def test_violation_only_in_unchanged_lines_is_dropped():
    assert resolve_violations([_raw(start_line=8, end_line=9)], "python", [FILE]) == []


def test_violation_caused_by_a_changed_line_anchors_to_that_line():
    [violation] = resolve_violations(
        [_raw(start_line=8, end_line=9, caused_by_line=5)], "python", [FILE]
    )
    assert violation.anchor_line == 5


def test_non_violations_unknown_files_malformed_and_duplicates_are_dropped():
    raw = [
        _raw(violates=False),
        _raw(violates=False, instruction_quote="", fix_hint="", start_line=None),
        _raw(file_path="other.py"),
        _raw(start_line="4"),
        _raw(explanation=" "),
        _raw(instruction_quote=""),
        _raw(),
        _raw(),
    ]
    assert len(resolve_violations(raw, "python", [FILE])) == 1


async def test_judge_skill_judges_the_listed_candidates_and_sums_both_calls():
    run_query = AsyncMock(
        side_effect=[
            _candidates(_candidate(), _candidate(start_line=8, end_line=8)),
            _verdicts(_verdict(), _verdict(id=2, start_line=8, end_line=8, violates=False)),
        ]
    )
    with patch("baloo.standards.judge._run_query", run_query):
        result = await judge_skill("python", "Never swallow exceptions.", [FILE], model="haiku")
    first, second = run_query.await_args_list
    assert first.args[1] == CANDIDATES_SYSTEM_PROMPT
    assert second.args[1] == VERDICTS_SYSTEM_PROMPT
    assert '"id": 2' in second.args[0] and "CANDIDATES:" in second.args[0]
    assert [(v.start_line, v.instruction) for v in result.violations] == [
        (4, "Never swallow exceptions.")
    ]
    assert result.metadata["cost_usd"] == pytest.approx(0.03)
    assert result.metadata["attempts"] == 2
    assert result.metadata["candidates"] == 2


async def test_a_verdict_is_posted_on_the_file_of_the_candidate_it_answers():
    run_query = AsyncMock(
        side_effect=[_candidates(_candidate()), _verdicts(_verdict(file_path="src/other.py"))]
    )
    with patch("baloo.standards.judge._run_query", run_query):
        result = await judge_skill("python", "Never swallow exceptions.", [FILE], model="haiku")
    assert [(v.file_path, v.start_line) for v in result.violations] == [(FILE.path, 4)]


async def test_a_candidate_left_without_a_verdict_fails_the_call():
    run_query = AsyncMock(
        side_effect=[_candidates(_candidate(), _candidate(start_line=8)), _verdicts(_verdict())]
    )
    with patch("baloo.standards.judge._run_query", run_query):
        with pytest.raises(JudgeError, match="no verdict for candidates 2"):
            await judge_skill("python", "Never swallow exceptions.", [FILE], model="haiku")


async def test_no_candidates_means_no_verdicts_call_and_no_violations():
    run_query = AsyncMock(side_effect=[_candidates()])
    with patch("baloo.standards.judge._run_query", run_query):
        result = await judge_skill("python", "Never swallow exceptions.", [FILE], model="haiku")
    run_query.assert_awaited_once()
    assert result.violations == []


async def test_unparseable_answer_is_retried_once_then_fails_with_the_cost_of_both():
    with patch(
        "baloo.standards.judge._run_query",
        AsyncMock(return_value=(None, {"cost_usd": 0.01})),
    ) as run_query:
        with pytest.raises(JudgeError) as raised:
            await judge_skill("python", "rule", [FILE], model="haiku")
    assert run_query.await_count == 2
    assert raised.value.metadata["cost_usd"] == pytest.approx(0.02)


async def test_a_failed_verdicts_call_is_retried_and_keeps_the_candidates_cost():
    run_query = AsyncMock(
        side_effect=[
            _candidates(_candidate()),
            RuntimeError("PI process closed stdout"),
            _verdicts(_verdict()),
        ]
    )
    with patch("baloo.standards.judge._run_query", run_query):
        result = await judge_skill("python", "Never swallow exceptions.", [FILE], model="haiku")
    assert [v.file_path for v in result.violations] == ["svc/a.py"]
    assert result.metadata["cost_usd"] == pytest.approx(0.03)


async def test_only_the_verdicts_call_may_use_tools(tmp_path):
    captured = []

    class FakeAgent:
        def __init__(self, options):
            captured.append(options)

        async def run_query(self, prompt, review_logger=None):
            if len(captured) == 1:
                return _candidates(_candidate())
            return _verdicts(_verdict())

    with patch("baloo.standards.judge.PIAgentBase", FakeAgent):
        await judge_skill(
            "python",
            "Never swallow exceptions.",
            [FILE],
            model="haiku",
            thinking_level="low",
            repo_root=tmp_path,
            max_tool_calls=3,
        )

    candidates_options, verdicts_options = captured
    assert candidates_options.no_tools is True
    assert verdicts_options.no_tools is not True
    assert verdicts_options.max_tool_calls == 3
    assert {o.thinking_level for o in captured} == {"low"}
    assert all(o.no_context_files for o in captured)


LINT_SKILL = """# Go

## Layout

1. [Mandatory] **Wire in main.**
   - Violation when: a DI library is imported.

2. [Mandatory] **Core never imports infra.**
   <!-- Lint: golangci-lint revive imports-blocklist -->
   ```go
# not a heading
1. not a rule
   ```
   - Violation when: a core file imports `internal/infra/`.

3. [Mandatory] **Never read the environment.**
   <!-- Lint: golangci-lint forbidigo -->
   - Violation when: a line calls `os.Getenv`.

Closing guidance stays.

## Errors

4. [Mandatory] **Never swallow an error.**
   - Violation when: `_ = f()`.
   - Not a violation: a line that quotes `<!-- Lint: x -->` in prose.
"""


async def test_rules_marked_as_lint_enforced_never_reach_the_judge():
    run_query = AsyncMock(side_effect=[_candidates()])
    with patch("baloo.standards.judge._run_query", run_query):
        await judge_skill("go", LINT_SKILL, [FILE], model="haiku")
    message = run_query.await_args.args[0]
    for dropped in (
        "Core never imports infra",
        "not a heading",
        "not a rule",
        "a core file imports",
        "Never read the environment",
        "golangci-lint",
    ):
        assert dropped not in message
    for kept in (
        "1. [Mandatory] **Wire in main.**",
        "Closing guidance stays.",
        "## Errors",
        "4. [Mandatory] **Never swallow an error.**",
        "a line that quotes `<!-- Lint: x -->` in prose.",
    ):
        assert kept in message


FENCE_SKILL = """# Go

1. [Mandatory] **Never read the environment.**
   <!-- Lint: golangci-lint forbidigo -->
   ```text
~~~ is content inside a backtick fence
   ```
   - Use ```inline``` spans freely.

2. [Mandatory] **Wire in main.**
   - Violation when: a DI library is imported.
"""


async def test_only_a_matching_closing_fence_ends_a_code_block():
    run_query = AsyncMock(side_effect=[_candidates()])
    with patch("baloo.standards.judge._run_query", run_query):
        await judge_skill("go", FENCE_SKILL, [FILE], model="haiku")
    message = run_query.await_args.args[0]
    assert "Never read the environment" not in message
    assert "2. [Mandatory] **Wire in main.**" in message


async def test_a_skill_whose_rules_are_all_lint_enforced_is_not_judged():
    skill = """# Go

1. [Mandatory] **Never read the environment.**
   <!-- Lint: golangci-lint forbidigo -->
   - Violation when: a line calls `os.Getenv`.
"""
    run_query = AsyncMock()
    with patch("baloo.standards.judge._run_query", run_query):
        result = await judge_skill("go", skill, [FILE], model="haiku")
    run_query.assert_not_awaited()
    assert result.violations == []
