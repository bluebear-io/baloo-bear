# Coding Standards

Coding standards enforcement checks every changed line of a PR against the coding standards the
repository maps to its files. It is optional and runs alongside the normal review when enabled.

Violations are posted like any other Baloo finding, one comment per rule per file that lists
every place in the file breaking it: inline, at HIGH severity, in the Guidelines
category, so they request changes and go through the same filtering, deduplication, thread
tracking and FP verification.

## How It Works

1. The repository maps file paths to skills in `.bluebear/skill_enforcement.json`.
2. A skill is a markdown coding standard at `.agents/skills/<skill>/SKILL.md`.
3. For each changed file, Baloo collects the skills whose rules match it.
4. Each file is judged against each of its skills in two model calls. The first lists every place
   in the changed code that an instruction of the skill is about, without judging it. The second
   gives each listed place its own verdict. Judging one file per call, and listing places before
   judging them, keeps the judge from skipping places and makes repeated runs agree. Changed
   lines are marked and removed lines are shown where they were, so a rename or a refactor is not
   mistaken for new code. Only violations on, or caused by, changed lines are reported. When a
   verdict depends on a file the pull request did not change, the second call may read the PR
   head with read-only tools, up to `CODING_STANDARDS_MAX_TOOL_CALLS` calls (default 5; `0` turns
   tools off).
5. A violation is suppressed by a comment next to the code that names the rule and gives a
   concrete reason, for example `# Never swallow exceptions is broken here, because ...`.

If the repository has no rules file, or no rule matches a changed file, the feature does nothing.

## Quick Start

1. Add `.bluebear/skill_enforcement.json` to the repository:

   ```json
   {
     "rules": [
       {"tool_category": "write_file", "path": "**/*.py", "skill": "python-standards"},
       {"tool_category": "write_file", "path": "services/api/**", "skill": "api-standards"}
     ]
   }
   ```

2. Add each skill at `.agents/skills/<skill>/SKILL.md`.

3. Enable the feature:

   ```env
   CODING_STANDARDS_ENABLED=true
   ```

## Rules

- `path` is a glob with `*`, `?` and `**`. A relative path matches at any depth, so
  `tests/**` also matches `src/tests/test_a.py`. Character classes (`[...]`), alternation
  (`{a,b}`) and escapes (`\`) are not supported: a rule that uses them is skipped and listed
  under "Coding standards enforcement incomplete", and the other rules still apply.
- Rules with `tool_category` other than `write_file` (or empty), rules with an `agent`, and rules
  with `"skip_coding_standards": true` are ignored.
- When several rules name the same skill for a file, the first one applies.
- A numbered rule of a skill (`1. ...` at column 0, with an indented body) whose title is
  followed by a `<!-- Lint: <tool> <check> -->` line is enforced by a linter. Baloo leaves it out
  of the judge's input; the rule stays in the skill as guidance for whoever writes the code. Every
  other rule is judged, and a skill whose rules are all marked costs no model call.

  ```markdown
  3. [Mandatory] **Core packages never import infra packages.**
     <!-- Lint: golangci-lint revive imports-blocklist -->
     - Violation when: a file under `internal/core/` imports `internal/infra/`.
  ```

## Umbrella Repository

An organization that keeps shared standards in one repository, which groups the others as
subdirectories, sets `CODING_STANDARDS_UMBRELLA_REPO=<owner>/<umbrella>`.

For a PR in another repository named `svc`, Baloo also applies the umbrella's rules, treating
`svc` as checked out at `svc/` inside the umbrella. A rule such as `svc/api/**` then matches
`api/handler.py` in `svc`. Skills named by umbrella rules are read from the umbrella's
`.agents/skills/`. Rules from the PR's own repository come first, so its own skill wins when both
repositories name the same skill for a file.

The umbrella is read at the head of its default branch and must be readable by the same GitHub
App installation.

## When Something Fails

Enforcement problems never block the review. Each one is listed under "Coding standards
enforcement incomplete" in the review summary and in Baloo's progress comment, for example a missing skill file, a file GitHub
returned no patch for, or a failed model call.

A rules file that cannot be read, such as invalid JSON, is also listed. If it is the umbrella's,
the PR repository's own rules still apply; if it is the PR repository's own, no file is judged.
