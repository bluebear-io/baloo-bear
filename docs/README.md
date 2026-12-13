# Baloo Documentation

Baloo is a self-hosted AI code review GitHub App for pull requests. These docs cover installation, model configuration, review behavior, security posture, and operator workflows.

## Getting Started

- **[Getting Started](getting-started.md)** — Set up Baloo end-to-end with Docker, ngrok, and a GitHub App
- **[How to Get the Most Out of Baloo](how-to-get-the-most.md)** — Conventions, per-PR review briefs, and workflows that produce high-signal reviews
- **[Development](development.md)** — Contributor setup: local dev, tests, linting, git hooks

## Features

- **[Review Agent](features/review-agent.md)** — How the PI-based agentic review works
- **[Guidelines Enforcement](features/guidelines.md)** — How Baloo reads and enforces repo conventions
- **[Fidelity Analysis](features/fidelity.md)** — Comparing PRs against design plan documents
- **[Documentation Drift](features/documentation-drift.md)** — PR-time checks for stale mapped docs
- **[Coding Standards](features/coding-standards.md)** — Judge changed lines against the skills `.bluebear/skill_enforcement.json` maps them to (optional)
- **[Model Configuration](features/models.md)** — Supported providers, models, tiers, and provider switching
- **[Amazon Bedrock Setup](features/bedrock.md)** — Step-by-step guide to run Baloo on Bedrock
- **[Databricks Setup](features/databricks.md)** — Step-by-step guide to run Baloo on a Databricks AI Gateway
- **[OpenRouter Setup](features/openrouter.md)** — Run Baloo on open-weight models (GLM, Kimi) through OpenRouter, ZDR endpoints only
- **[Azure OpenAI Setup](features/azure.md)** — Run Baloo on OpenAI models deployed in Azure AI Foundry
- **[Severity Routing](features/severity-routing.md)** — How findings are routed to reviews, Checks API, or filtered
- **[Discussion Tracking](features/discussions.md)** — Thread follow-ups, duplicate detection, and conversation context
- **[Thread Agent](features/thread-agent.md)** — Replies when developers answer Baloo's inline comments (optional)
- **[FP Verification](features/fp-verification.md)** — LLM-powered false-positive reduction (on by default)
- **[Dashboard](features/dashboard.md)** — Review history UI with cost tracking (optional)

## Reference

- **[Configuration](configuration.md)** — Full environment variable reference
- **[LLM Index](llms.txt)** — Curated Markdown map for AI assistants and answer engines
