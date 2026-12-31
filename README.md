# Baloo: self-hosted AI code review for GitHub pull requests

<p align="center">
  <a href="https://github.com/bluebear-io/baloo-bear/actions/workflows/ci.yml"><img src="https://github.com/bluebear-io/baloo-bear/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://api.scorecard.dev/projects/github.com/bluebear-io/baloo-bear"><img src="https://api.scorecard.dev/projects/github.com/bluebear-io/baloo-bear/badge" alt="OpenSSF Scorecard"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.10%2B-blue.svg" alt="Python 3.10+"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
</p>

---

Baloo is an open source **GitHub App for AI pull request review**. It installs on your repositories, reads PR diffs and relevant project context, and posts actionable review comments that catch bugs, security issues, missing error handling, and repository guideline violations before humans review the code.

Baloo is built for teams that want a **self-hosted AI code review agent** instead of a hosted SaaS reviewer. You run the service, control the GitHub App installation scope, and provide your own model credentials for Anthropic, Amazon Bedrock, Google, OpenAI, or a Databricks AI Gateway.

Website: [Bluebear Security](https://www.bluebear.io)

## Why Baloo?

- **Catches what linters can't** — logic errors, silent failures, security antipatterns, missing error handling
- **Respects your conventions** — reads `AGENTS.md` and `CONTRIBUTING.md` from your repo and enforces them
- **Follows per-PR review briefs** — when a PR includes `## Review guidance for Baloo`, Baloo verifies those falsifiable, context-aware checks and cites them in findings
- **Posts like a teammate** — inline comments on specific lines, severity labels, and an approval when no CRITICAL or HIGH issues remain (if auto-approve is on). Baloo never blocks a merge; humans decide
- **Runs on every push** — new commits on non-draft PRs get reviewed automatically (merge-from-base commits are skipped), with discussion thread tracking across iterations; comment `@baloo review` to ask for another pass
- **Self-hosted** — no Baloo-hosted backend; review context goes only to the model provider you configure, with your own credentials

## Use Cases

- **AI code review for GitHub pull requests** — review opened, reopened, synchronized, and ready-for-review PRs
- **Security review assistance** — flag injection risks, unsafe auth patterns, secret handling mistakes, and missing validation
- **Repository guideline enforcement** — apply project-specific rules from `AGENTS.md` and `CONTRIBUTING.md`
- **Dependency update review** — use Dependabot-aware prompts for dependency PRs
- **Plan fidelity checks** — compare an implementation against plan documents before approval
- **Local review before opening a PR** — run the same review pipeline against a local git diff

## What It Looks Like

When a PR is opened or updated, Baloo posts a review:

> <img src="https://raw.githubusercontent.com/bluebear-io/baloo-bear/main/assets/baloo-icon.png" width="20" height="20" alt="Baloo"> Baloo review completed in 45s.
>
> Found 2 issue(s): 0 critical, 1 high, 1 medium, 0 low.

Inline comments appear on the exact lines:

> **[HIGH] Security** — `src/auth.py:55`
>
> SQL query uses string concatenation instead of parameterized bindings.
> This is vulnerable to SQL injection.
>
> **Recommendation:** Use parameterized queries: `cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))`

## Features

| Feature                   | Description                                                                                                                       |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| **Agentic review**        | Uses [PI](https://github.com/earendil-works/pi) to read files, grep patterns, and explore the repo — not just the diff |
| **Multi-provider**        | Runs every agent through the configured Anthropic, Amazon Bedrock, Google, OpenAI, or Databricks AI Gateway provider                                     |
| **Severity routing**      | CRITICAL/HIGH → inline comments, no approval; MEDIUM → Checks annotations + collapsible PR digest; LOW → filtered                 |
| **Guideline enforcement** | Reads repo-level `AGENTS.md` / `CONTRIBUTING.md` and flags violations                                                             |
| **Per-PR review briefs**  | Reads `## Review guidance for Baloo` in the PR description and verifies falsifiable, diff-specific checks                         |
| **Discussion tracking**   | Follows up on existing threads, skips duplicates, detects addressed feedback                                                      |
| **Fidelity analysis**     | Optionally compares PR against design plan documents                                                                              |
| **Documentation drift**   | Optionally asks authors to update mapped docs when implementation changes make them stale                                         |
| **Coding standards**      | Optionally judges changed lines against the skills `.bluebear/skill_enforcement.json` maps them to                                |
| **FP reduction**          | Second LLM pass (on by default) that verifies findings and drops false positives                                                  |
| **Dashboard**             | Optional PostgreSQL-backed review history UI with cost tracking                                                                   |
| **Dependabot-aware**      | Specialized review logic for dependency update PRs                                                                                |
| **Local dry-run**         | Run [`scripts/local_review.py`](scripts/local_review.py) against a local git diff — no GitHub webhook or posted comments          |

## Baloo Compared

| Need                             | Baloo's fit                                                                                              |
| -------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Hosted AI reviewer alternative   | Self-host Baloo as your own GitHub App and choose the model credentials                                  |
| Static analysis complement       | Baloo reviews intent, behavior, edge cases, and repo-specific conventions that linters may not express   |
| GitHub Copilot review complement | Baloo runs automatically as an app on every PR update and can route findings to reviews or Checks        |
| Security review workflow         | Baloo combines LLM review with severity routing, false-positive verification, and GitHub-native comments |

## Quick Start

### 1. Create a GitHub App

Go to **GitHub Settings → Developer settings → GitHub Apps → New GitHub App**:

- **Webhook URL**: Your public HTTPS endpoint (e.g. `https://baloo.example.com/webhook`)
- **Permissions**: Pull requests (read/write), Contents (read), Checks (read/write), Issues (read)
- **Events**: Pull request, Pull request review comment, Issue comment, Check run, Check suite
  (Issue comment powers the `@baloo review` command; Check run/suite power the Re-run button)
- Download the private key `.pem` file

### 2. Deploy with Docker

```bash
git clone https://github.com/bluebear-io/baloo-bear.git
cd baloo-bear
cp .env.example .env
# Edit .env with your GitHub App ID, private key path, webhook secret, and API keys
```

```bash
docker compose up --build
```

### 3. Install the App

Install the GitHub App on your repositories. Open a PR — Baloo will review it automatically.

📖 **Full setup guide**: [docs/getting-started.md](docs/getting-started.md)

📖 **Get sharper reviews**: [docs/how-to-get-the-most.md](docs/how-to-get-the-most.md) — conventions, per-PR review briefs, and workflows that turn Baloo into a context-aware reviewer

## Architecture

```text
┌──────────────┐     webhook      ┌───────────────────┐
│   GitHub     │ ───────────────→ │   FastAPI         │
│   (PR event) │                  │   webhook_handler │
└──────────────┘                  └────────┬──────────┘
                                           │
                                  ┌────────▼──────────┐
                                  │   PI Agent (RPC)  │
                                  │   read / grep /   │
                                  │   find / ls / ast │
                                  └────────┬──────────┘
                                           │
                                  ┌────────▼──────────┐
                                  │   Processor       │
                                  │   filter → route  │
                                  │   → decide        │
                                  └────────┬──────────┘
                                           │
                              ┌────────────┼────────────┐
                              ▼            ▼            ▼
                        ┌──────────┐ ┌──────────┐ ┌──────────┐
                        │ Review   │ │ Checks   │ │ Dashboard│
                        │ comments │ │ API      │ │ (opt.)   │
                        └──────────┘ └──────────┘ └──────────┘
```

```text
baloo/
├── agent/       # PI runtime, prompts, structured output parsing
├── config/      # Settings (env + DB runtime overlay)
├── db/          # PostgreSQL models + migrations (optional)
├── dashboard/   # Review history UI (optional)
├── documentation/ # Documentation drift analysis (optional)
├── fidelity/    # Plan-vs-implementation analysis (optional)
├── github/      # Webhooks, API client, auth, Checks API
├── outcomes/    # Post-merge labeling of how findings were resolved
├── processor/   # Findings filter, severity routing, decisions, FP verification
├── review/      # Review orchestration: run agents, route findings, post results
└── standards/   # Coding standards enforcement (optional)
```

## Configuration

Settings are configured via environment variables; allowlisted agent knobs can also be overridden at runtime when `DATABASE_ENABLED=true`. Key variables:

| Variable                      | Default                   | Description                                                                              |
| ----------------------------- | ------------------------- | ---------------------------------------------------------------------------------------- |
| `GITHUB_APP_ID`               | —                         | Numeric GitHub App ID                                                                    |
| `GITHUB_PRIVATE_KEY`          | —                         | Path to `.pem` file or inline PEM                                                        |
| `GITHUB_WEBHOOK_SECRET`       | —                         | Webhook signature secret                                                                 |
| `ANTHROPIC_API_KEY`           | —                         | Anthropic API key                                                                        |
| `GEMINI_API_KEY`              | —                         | Google Gemini API key (when using the Google provider)                                   |
| `AGENT_PROVIDER`              | `anthropic`               | LLM provider for all agents: `anthropic`, `google`, `openai`, `amazon-bedrock`, `databricks` |
| `AGENT_MODEL`                 | `sonnet`                  | Model short name: `flash`, `haiku`, `sonnet`, `gemini-pro`, `opus`                       |
| `REVIEW_AUTO_APPROVE`         | `false`                   | Auto-approve PRs with no blocking findings (opt-in)                                      |
| `REVIEW_MIN_SEVERITY`         | `MEDIUM`                  | Minimum severity to post                                                                 |
| `FP_VERIFICATION_ENABLED`     | `true`                    | Enable LLM false-positive verification                                                   |
| `DATABASE_ENABLED`            | `false`                   | Enable PostgreSQL review history                                                         |
| `DASHBOARD_ENABLED`           | `true`                    | Enable review dashboard UI (needs `DATABASE_ENABLED` + credentials)                      |
| `SHADOW_MODE`                 | `false`                   | Review without writing to GitHub; results go to the dashboard (needs `DATABASE_ENABLED`) |
| `REPO_CACHE_ENABLED`          | `true`                    | Check out the PR repo so the agent reads real code, not just the diff                    |
| `REPO_SANDBOX_MODE`           | `bwrap`                   | Sandbox the agent subprocess to the review worktree (falls back to `off` if unavailable) |
| `FIDELITY_ENABLED`            | `true`                    | Compare PRs against plan docs                                                            |
| `DOCUMENTATION_DRIFT_ENABLED` | `false`                   | Enable PR-time documentation drift checks                                                |

Full reference: [docs/configuration.md](docs/configuration.md)

## Documentation

📖 **[Full documentation](docs/README.md)** — Feature guides, configuration reference, and more

Feature guides:

- [How to Get the Most Out of Baloo](docs/how-to-get-the-most.md) — Conventions, per-PR review briefs, high-signal workflows
- [Review Agent](docs/features/review-agent.md) — How the agentic review works
- [Guidelines Enforcement](docs/features/guidelines.md) — Repo convention checking
- [Fidelity Analysis](docs/features/fidelity.md) — Plan-vs-implementation scoring
- [Documentation Drift](docs/features/documentation-drift.md) — PR-time stale docs detection
- [Coding Standards](docs/features/coding-standards.md) — Skill-based standards on changed lines
- [Models](docs/features/models.md) — Supported providers, models, and tiers
- [Severity Routing](docs/features/severity-routing.md) — How findings reach developers
- [Discussion Tracking](docs/features/discussions.md) — Thread follow-ups across iterations
- [FP Verification](docs/features/fp-verification.md) — False-positive reduction
- [Dashboard](docs/features/dashboard.md) — Review history UI

## Development

```bash
uv sync && npm install     # install deps
uv run python main.py      # run locally
uv run pytest              # test
uv run ruff check baloo    # lint
uv run black --check baloo # format check
```

When changing Python dependencies, regenerate the hash-pinned production requirements before committing:

```bash
uv export --frozen --no-dev --no-emit-project --no-header --output-file requirements-prod.txt
```

CI checks this file against `uv export`, and the Docker image installs production dependencies from it.

### Local review (dry run)

You can run the same review pipeline against your working tree before opening a PR. The script builds a synthetic pull request from a git diff (`base...head`), loads `AGENTS.md` / `CONTRIBUTING.md` from the head ref when present, and prints findings to stdout — nothing is posted to GitHub.

Requires the same LLM credentials as production (for example `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` in your environment).

```bash
uv run python scripts/local_review.py
uv run python scripts/local_review.py --base origin/main --head HEAD
uv run python scripts/local_review.py --json
uv run python scripts/local_review.py --fail-on-blocking   # exit 1 if CRITICAL/HIGH findings
# Review another clone while cwd is baloo-bear (e.g. uv --directory this repo):
uv run python scripts/local_review.py --git-workdir /path/to/other-repo --base origin/main --head HEAD
```

See [docs/development.md](docs/development.md) for the full contributor guide.

## FAQ

### Is Baloo self-hosted?

Yes. Baloo runs as your own service and GitHub App. You control deployment, repository installation scope, database persistence, and model credentials.

### Does Baloo send code to a hosted Baloo service?

No. Baloo does not require a Baloo-hosted backend. The running service reads repository content through your GitHub App installation and sends review context to the LLM provider you configure.

### Which models does Baloo support?

Baloo supports Anthropic, Amazon Bedrock, Google, OpenAI, and Databricks AI Gateway providers. The selected provider applies to every agent. See [docs/features/models.md](docs/features/models.md) and [docs/features/databricks.md](docs/features/databricks.md).

### Is Baloo a replacement for CodeQL, Semgrep, Ruff, or other static analysis tools?

No. Baloo is a review agent that complements static analysis. Keep deterministic scanners for known patterns and use Baloo for reasoning-heavy findings, project conventions, and PR-level review context.

### Can I try Baloo without posting comments to GitHub?

Yes. Use [`scripts/local_review.py`](scripts/local_review.py) to run a dry review against a local git diff.

## Support

- **Issues & Bug Reports**: [GitHub Issues](https://github.com/bluebear-io/baloo-bear/issues)
- **Feature Requests**: [GitHub Issues](https://github.com/bluebear-io/baloo-bear/issues)
- **Questions**: Open a [GitHub Discussion](https://github.com/bluebear-io/baloo-bear/discussions) or file an issue

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for workflow and conventions, and [AGENTS.md](AGENTS.md) for AI-agent-specific guidance.

## Security

Please read [SECURITY.md](SECURITY.md) before reporting vulnerabilities.

## License

MIT — see [LICENSE](LICENSE).
