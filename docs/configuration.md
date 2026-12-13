# Configuration Reference

All Baloo settings are environment variables by default. Set them in `.env`, pass them via `docker-compose.yml`, or export them directly. When the database is enabled, a small allowlist of agent settings can also be overridden at runtime (see [Runtime Overrides](#runtime-overrides-db)).

## GitHub App

| Variable | Required | Default | Description |
|---|---|---|---|
| `GITHUB_APP_ID` | ✅ | — | Numeric GitHub App ID (not the Client ID) |
| `GITHUB_PRIVATE_KEY` | ✅ | — | Path to `.pem` file (e.g., `.secrets/app.pem`) or inline PEM contents |
| `GITHUB_WEBHOOK_SECRET` | ✅ | — | Webhook signature verification secret. The server refuses to start without it unless `WEBHOOK_PRE_VERIFIED=true` |
| `WEBHOOK_PRE_VERIFIED` | — | `false` | Skip webhook signature verification (set `true` when behind trusted proxy) |

## LLM API Keys

| Variable | Required | Default | Description |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | ✅* | — | Anthropic API key (for Claude models) |
| `GEMINI_API_KEY` | — | — | Google Gemini API key (when using the Google provider) |
| `OPENAI_API_KEY` | — | — | OpenAI API key (when using pi's `openai` provider) |
| `OPENROUTER_API_KEY` | — | — | OpenRouter API key (when `AGENT_PROVIDER=openrouter`) |
| `AZURE_OPENAI_API_KEY` | — | — | Azure OpenAI / Foundry API key (when `AGENT_PROVIDER=azure`) |

\* Required for the default Anthropic provider. Not required when `AGENT_PROVIDER=amazon-bedrock` (use AWS credentials instead) `AGENT_PROVIDER=databricks` (use `DATABRICKS_TOKEN`), `AGENT_PROVIDER=openrouter` (use `OPENROUTER_API_KEY`), or `AGENT_PROVIDER=azure` (use `AZURE_OPENAI_API_KEY`).

## Amazon Bedrock

For a step-by-step setup guide (auth methods, sandbox caveats, verification, troubleshooting) see [Amazon Bedrock Setup](features/bedrock.md).

pi's provider token is `amazon-bedrock`. Baloo passes AWS credential env vars through to the sandboxed pi subprocess.

| Variable | Required | Default | Description |
|---|---|---|---|
| `AWS_ACCESS_KEY_ID` | —* | — | IAM access key |
| `AWS_SECRET_ACCESS_KEY` | —* | — | IAM secret key |
| `AWS_SESSION_TOKEN` | — | — | Session token for temporary credentials |
| `AWS_REGION` / `AWS_DEFAULT_REGION` | — | SDK default (`us-east-1`) | Bedrock region |
| `AWS_BEARER_TOKEN_BEDROCK` | —* | — | Bearer-token auth alternative to IAM keys |
| `AWS_PROFILE` | —* | — | Named profile (`~/.aws` files are mounted into the sandbox automatically) |
| `AWS_WEB_IDENTITY_TOKEN_FILE` | —* | — | IRSA / web-identity token path (bound into the sandbox when set) |
| `AWS_ROLE_ARN` | — | — | Role ARN for IRSA / assume-role |
| `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` | — | — | Bedrock proxy endpoint |
| `AWS_BEDROCK_FORCE_CACHE` | — | — | Force prompt caching for application inference profile ARNs |
| `AWS_BEDROCK_SKIP_AUTH` | — | — | Skip auth for unauthenticated Bedrock proxies |
| `AWS_BEDROCK_FORCE_HTTP1` | — | — | Force HTTP/1.1 for Bedrock proxies |

\* Pick one auth path: static keys, bearer token, profile, IRSA, ECS task role, or EC2 instance role. ECS/EC2 instance metadata works over the shared network without extra env vars beyond what the AWS SDK already sets.

Example:

```bash
AGENT_PROVIDER=amazon-bedrock
AGENT_MODEL=sonnet
# or a specific Bedrock ID / ARN:
# AGENT_MODEL=us.anthropic.claude-sonnet-5
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

`AGENT_PROVIDER` applies to all agents. Short names (`haiku` / `sonnet` / `opus`) resolve to Bedrock tier IDs automatically. Use **Test connection** on the dashboard Settings page after switching to confirm credentials and model ID.

## Databricks

For a step-by-step setup guide (token scopes, model availability, sandbox caveats, troubleshooting) see [Databricks Setup](features/databricks.md).

pi has no native Databricks provider, so Baloo generates a `models.json` registering one against the workspace's AI Gateway and points the pi subprocess at it.

| Variable | Required | Default | Description |
|---|---|---|---|
| `DATABRICKS_HOST` | Yes | — | Workspace URL, e.g. `https://dbc-xxxxxxxx-xxxx.cloud.databricks.com`. A trailing `/ai-gateway/anthropic` is accepted and stripped. Environment-only (shown as `env only` on the dashboard); missing it with `AGENT_PROVIDER=databricks` fails at startup |
| `DATABRICKS_TOKEN` | Yes | — | Workspace PAT (`dapi...`). Read by pi at request time; never written to the generated config |

Example:

```bash
AGENT_PROVIDER=databricks
AGENT_MODEL=sonnet
# or a specific Unity Catalog model service:
# AGENT_MODEL=system.ai.claude-sonnet-4-6
DATABRICKS_HOST=https://dbc-xxxxxxxx-xxxx.cloud.databricks.com
DATABRICKS_TOKEN=dapi...
```

Short names resolve to Unity Catalog model services (`system.ai.claude-*`). **Cost reporting is `$0` for this provider** — see [Databricks Setup](features/databricks.md#cost-reporting).

## Azure OpenAI (Foundry)

For a step-by-step setup guide (deployments, endpoint formats, troubleshooting) see [Azure OpenAI Setup](features/azure.md).

pi's provider token is `azure`. Authentication is by API key. Baloo passes these variables through to the sandboxed pi subprocess; they are environment-only.

| Variable | Required | Default | Description |
|---|---|---|---|
| `AZURE_OPENAI_API_KEY` | ✅ | — | Resource API key |
| `AZURE_OPENAI_BASE_URL` | ✅* | — | Resource endpoint, e.g. `https://<resource>.cognitiveservices.azure.com/` (pi appends `/openai/v1`) |
| `AZURE_OPENAI_RESOURCE_NAME` | ✅* | — | Alternative to the URL: builds `https://<resource>.openai.azure.com/openai/v1` |
| `AZURE_OPENAI_DEPLOYMENT_NAME_MAP` | — | — | `model-id=deployment-name` pairs, comma-separated, for deployments not named after the model ID |
| `AZURE_OPENAI_API_VERSION` | — | `v1` | Leave unset. Dated versions such as `2024-10-21` are rejected by the `v1` API pi calls |
| `AZURE_FOUNDRY_MODELS` | — | — | Comma-separated Foundry deployment names outside pi's Azure catalog (e.g. `Kimi-K2.7-Code`). Baloo registers them with pi; their costs report `$0` |

\* Set one of `AZURE_OPENAI_BASE_URL` or `AZURE_OPENAI_RESOURCE_NAME`.

Short names resolve to `gpt-6-luna` / `gpt-6-sol` / `gpt-6-astra`. Dashboard costs are estimates at OpenAI list prices from pi's catalog; models registered through `AZURE_FOUNDRY_MODELS` report `$0`.

## OpenRouter

For a step-by-step setup guide (ZDR enforcement, provider pinning, cost reporting) see [OpenRouter Setup](features/openrouter.md).

pi has a built-in OpenRouter provider. Baloo adds a generated `models.json` that restricts every request to Zero Data Retention endpoints (`zdr: true`, `data_collection: deny`). That restriction is not configurable.

| Variable | Default | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | — | OpenRouter API key. Passed through to the agent sandbox; never written to the generated config |
| `OPENROUTER_PROVIDER_ORDER` | — | Comma-separated OpenRouter provider slugs to try in order, e.g. `novita,deepinfra`. Empty lets OpenRouter choose among ZDR endpoints |
| `OPENROUTER_ALLOW_FALLBACKS` | `true` | Let OpenRouter fall back to other ZDR providers when the ordered ones are unavailable. Set `false` to keep each review on one provider and its prompt cache |

Example:

```bash
AGENT_PROVIDER=openrouter
AGENT_MODEL=sonnet
# or any OpenRouter model ID:
# AGENT_MODEL=moonshotai/kimi-k2.6
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_PROVIDER_ORDER=novita,deepinfra
OPENROUTER_ALLOW_FALLBACKS=false
```

Short names resolve to `z-ai/glm-5.3-flash` / `z-ai/glm-5.3` / `moonshotai/kimi-k2.7-code`. Dashboard cost figures are estimates at pi's catalog prices; see [Cost reporting](features/openrouter.md#cost-reporting).

## Application

| Variable | Default | Description |
|---|---|---|
| `APP_ENVIRONMENT` | `development` | `development` or `production`. Production disables API docs |
| `APP_HOST` | `0.0.0.0` | Bind host |
| `APP_PORT` | `8000` | Bind port |
| `LOG_LEVEL` | `INFO` | Logging level: DEBUG, INFO, WARNING, ERROR |
| `MAX_CONCURRENT_REVIEWS` | `3` | Max PRs reviewed simultaneously |
| `REVIEW_STALE_TIMEOUT_MINUTES` | `30` | Minutes after which an in-progress review is considered abandoned and can be superseded by a new one (used with `DATABASE_ENABLED=true`) |
| `WEBHOOK_DELIVERY_DEDUPE_TTL_SECONDS` | `900` | Seconds to suppress duplicate GitHub webhook delivery IDs in this process |

## Agent

| Variable | Default | Description |
|---|---|---|
| `AGENT_PROVIDER` | `anthropic` | LLM provider for **all** agents: `anthropic`, `google`, `openai`, `azure`, `amazon-bedrock`, `databricks`, `openrouter` |
| `AGENT_MODEL` | `sonnet` | Primary model: tier short name (`sonnet`, `haiku`, …) or `provider/model` / bare model ID. See [Models](features/models.md) |
| `PI_BINARY_PATH` | `pi` | Path to PI binary |
| `PI_THINKING_LEVEL` | `medium` | PI thinking level: `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. The top two are clamped to what the selected model supports |

## Review Behavior

| Variable | Default | Description |
|---|---|---|
| `REVIEW_AUTO_APPROVE` | `false` | Auto-approve PRs with no CRITICAL/HIGH findings (opt-in) |
| `REVIEW_MIN_SEVERITY` | `MEDIUM` | Minimum severity to post: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `REVIEW_USE_CHECKS_API` | `true` | Post a `Baloo Code Quality` check run on every review (MEDIUM findings become its annotations; the completion comment contains their full text either way). The check's **Re-run** button triggers a fresh review |

## FP Verification

| Variable | Default | Description |
|---|---|---|
| `FP_VERIFICATION_ENABLED` | `true` | Enable LLM false-positive verification pass |
| `FP_VERIFICATION_MODEL` | `haiku` | Model for verification |
| `FP_VERIFICATION_MAX_CONCURRENT` | `5` | Max parallel verification calls |
| `FP_AUDIT_LOG_PATH` | `/var/log/baloo/fp-audit.jsonl` | Audit log path. Empty to disable |

## Fidelity Analysis

| Variable | Default | Description |
|---|---|---|
| `FIDELITY_ENABLED` | `true` | Compare PRs against design plan documents |
| `FIDELITY_PLAN_PATH_PATTERN` | `docs/plans/{ticket_id}.md` | Path pattern with `{ticket_id}` placeholder |
| `FIDELITY_APPROVAL_THRESHOLD` | `90` | Min fidelity score (0–100) for auto-approval boost |
| `TICKET_ID_PREFIX` | `PROJ` | Ticket ID prefix for extraction (e.g., `PROJ` → `PROJ-123`) |

## Linear Integration

| Variable | Default | Description |
|---|---|---|
| `LINEAR_API_KEY` | `` | Linear API key. When set, Baloo fetches the linked ticket and uses it as context in reviews and fidelity analysis. |
| `LINEAR_API_URL` | `https://api.linear.app/graphql` | Linear GraphQL endpoint (override for self-hosted Linear). |

## Database & Dashboard

| Variable | Default | Description |
|---|---|---|
| `DATABASE_ENABLED` | `false` | Enable PostgreSQL persistence |
| `DATABASE_URL` | — | PostgreSQL connection URL. Auto-set in docker-compose |
| `POSTGRES_USER` | `baloo` | Local Docker Compose PostgreSQL user |
| `POSTGRES_PASSWORD` | — | Local Docker Compose PostgreSQL password. Set explicitly before running Compose |
| `POSTGRES_DB` | `baloo` | Local Docker Compose PostgreSQL database name |
| `INSTALLATION_ID` | — | GitHub installation ID for this broker. If set, broker only processes webhooks for this installation and scopes all DB queries to this tenant. Unset = serve all installations |
| `DASHBOARD_ENABLED` | `true` | Enable review history dashboard (still requires `DATABASE_ENABLED=true` and credentials to be useful) |
| `DASHBOARD_USERNAME` | — | Dashboard basic auth username |
| `DASHBOARD_PASSWORD` | — | Dashboard basic auth password |
| `LOG_RETENTION_DAYS` | `30` | Days to retain execution logs (0 to disable cleanup) |

## Runtime Overrides (DB)

When `DATABASE_ENABLED=true`, Baloo can override a small allowlist of settings at runtime without restarting the process. Overrides are stored in the `runtime_settings` table (scoped by `INSTALLATION_ID` when set) and layered over env defaults:

**Precedence:** DB overlay → environment variable → field default

**Mutable keys**

| Group | Keys | Control |
|---|---|---|
| Model selection | `AGENT_PROVIDER`, `AGENT_MODEL`, `PI_THINKING_LEVEL`, `FP_VERIFICATION_MODEL`, `THREAD_AGENT_MODEL`, `DOCUMENTATION_DRIFT_MODEL`, `CODING_STANDARDS_MODEL`, `CODING_STANDARDS_THINKING_LEVEL`, `OPENROUTER_PROVIDER_ORDER`, `OPENROUTER_ALLOW_FALLBACKS` | select / text / toggle |
| Feature toggles | `REVIEW_AUTO_APPROVE`, `REVIEW_USE_CHECKS_API`, `FP_VERIFICATION_ENABLED`, `THREAD_AGENT_ENABLED`, `DOCUMENTATION_DRIFT_ENABLED`, `CODING_STANDARDS_ENABLED`, `FIDELITY_ENABLED`, `AST_TOOLS_ENABLED`, `FEEDBACK_SIGNALS_ENABLED` | toggle |
| Tuning | `REVIEW_MIN_SEVERITY`, `THREAD_AGENT_MAX_REPLIES`, `FIDELITY_APPROVAL_THRESHOLD`, `LOG_RETENTION_DAYS`, `MAX_CONCURRENT_REVIEWS`, `FEEDBACK_SIGNALS_TTL_DAYS`, `TICKET_ID_PREFIX`, `FIDELITY_PLAN_PATH_PATTERN` | select / number / text |

Secrets, database connection settings, GitHub credentials, and host/port are never overridable via the DB. Edit overrides on the dashboard Settings page (`/dashboard/settings`), or they converge across replicas within ~30 seconds via cache TTL refresh.

`DATABRICKS_HOST` is deliberately **not** overridable. It is the URL the gateway bearer token is sent to, so if it were settable from a web form, dashboard access alone would be enough to repoint the gateway at an attacker-controlled host and have Baloo ship `DATABRICKS_TOKEN` there. Set it in the environment and restart. The token itself is not a setting at all — it stays an environment variable passed through to the agent sandbox.

`LOG_RETENTION_DAYS` and `MAX_CONCURRENT_REVIEWS` are read once at startup, so a change to either takes effect on the next restart rather than within the cache TTL. The Settings page marks them **restart required** so a saved value is not mistaken for a live one. Every other mutable key takes effect on the next review.

Settings are grouped into three tiers on the dashboard: **required** (Baloo will not run without them), **common** (what operators actually tune), and **advanced** (everything else, hidden behind a *Show advanced* toggle). Searching always looks through all three.

The Settings page validates each field against its type and bounds before writing, and a batch save is all-or-nothing: if any field in the batch is invalid, nothing is written.

After changing `AGENT_PROVIDER` or `AGENT_MODEL` (or clicking **Test connection**), Baloo runs a short PI smoke call with the effective provider/model to confirm credentials and endpoint wiring. A failure is shown on the Settings page; the override is still saved so you can fix auth and retry.

If the database is disabled, behavior is unchanged: env vars only.

## Thread Agent

| Variable | Default | Description |
|---|---|---|
| `THREAD_AGENT_ENABLED` | `false` | Enable conversational thread replies to PR comments |
| `THREAD_AGENT_MODEL` | `haiku` | Model for thread replies (short name or `provider/model`) |
| `THREAD_AGENT_MAX_REPLIES` | `3` | Max Baloo messages per thread before escalation |
| `THREAD_AGENT_MAX_CONCURRENT` | `3` | Max parallel thread agent calls |

## Feedback Signals

| Variable | Default | Description |
|---|---|---|
| `FEEDBACK_SIGNALS_ENABLED` | `true` | Write and read feedback signals (requires `DATABASE_ENABLED`) |
| `FEEDBACK_SIGNALS_TTL_DAYS` | `180` | Days after creation before a feedback signal expires |

## AST Tools

| Variable | Default | Description |
|---|---|---|
| `AST_TOOLS_ENABLED` | `true` | Enable AST analysis tools (outline, grep, symbols) for the review agent |

## Repo Provisioning

| Variable | Default | Description |
|---|---|---|
| `REPO_CACHE_ENABLED` | `true` | Check out the PR repo at its head SHA so the agent's file tools read real code. Off = diff-only review. |
| `REPO_CACHE_ROOT` | `/tmp/baloo-repo-cache` | Ephemeral root for cached bare clones + per-review worktrees (lost on redeploy). |
| `REPO_CACHE_MAX_DISK_GB` | `10` | Total cache disk cap (GB). Least-recently-used caches are evicted above this. |
| `REPO_SANDBOX_MODE` | `bwrap` | Filesystem sandbox for the agent subprocess (`bwrap` binds only the review worktree read-only; `off` disables). Requires bubblewrap + unprivileged user namespaces; falls back to `off` automatically when unavailable. |

## Documentation Drift

| Variable | Default | Description |
|---|---|---|
| `DOCUMENTATION_DRIFT_ENABLED` | `false` | Enable PR-time documentation drift analysis. |
| `DOCUMENTATION_DRIFT_CATALOG_PATH` | `.baloo/documentation-catalog.json` | Repo-relative path to the docs catalog used to map changed code areas to docs. |
| `DOCUMENTATION_DRIFT_MODEL` | `sonnet` | Model used for the documentation drift side agent. |

## Coding Standards

| Variable | Default | Description |
|---|---|---|
| `CODING_STANDARDS_ENABLED` | `false` | Judge changed lines against the skills mapped to them by `.bluebear/skill_enforcement.json`. See [Coding Standards](features/coding-standards.md). |
| `CODING_STANDARDS_MODEL` | `haiku` | Model used for the coding standards judge. |
| `CODING_STANDARDS_THINKING_LEVEL` | `high` | Thinking level of both judge calls (candidates, then verdicts): `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`. |
| `CODING_STANDARDS_UMBRELLA_REPO` | _(empty)_ | `owner/repo` whose rules and skills also apply to PRs in other repositories. Must be readable by the same GitHub App installation. |
| `CODING_STANDARDS_MAX_CONCURRENCY` | `8` | Maximum files judged at once per review. |
| `CODING_STANDARDS_MAX_CHARS_PER_CALL` | `400000` | Maximum characters of one numbered file; a larger file is reported as not judged. Each file is judged in its own calls. |
| `CODING_STANDARDS_MAX_TOOL_CALLS` | `5` | Read-only tool calls (read, grep, find, ls on the PR head) one judge call may make when a verdict needs a file the PR did not change; `0` disables tools. |

## Multi-Broker Deployment

Baloo supports running multiple broker instances against a shared database for high availability and horizontal scale.

### Shared Model (recommended for HA)

All brokers handle any installation. A load balancer distributes incoming webhooks. If two brokers race on a GitHub retry, the duplicate-review unique index discards the second silently.

```
GitHub → Load Balancer → Broker A  (INSTALLATION_ID unset)
                       → Broker B  (INSTALLATION_ID unset)
                       → Broker C  (INSTALLATION_ID unset)
         (all share one database)
```

**Minimal nginx upstream config:**
```nginx
upstream baloo {
    server broker-a:8000;
    server broker-b:8000;
    server broker-c:8000;
}
```

### Dedicated Mode

Each broker is scoped to one installation via `INSTALLATION_ID`. Webhooks for other installations are silently acknowledged and dropped.

```
GitHub → Load Balancer → Broker A  (INSTALLATION_ID=111)
                       → Broker B  (INSTALLATION_ID=222)
```

Each broker only sees its own installation's data in the database.

### Health Checks

Each broker exposes `GET /health`:

```json
{ "status": "ok" }
```

Use this endpoint for load balancer health probes.

### Webhook Security

Every webhook passes the signature check. Duplicate deliveries, app lifecycle events (`ping`, `installation`, …), and events or actions Baloo never acts on are then acknowledged and dropped without further checks, since nothing is read or acted on. Every webhook Baloo does act on is validated before processing:
1. HMAC-SHA256 signature verification (confirms payload is from GitHub)
2. `installation_id` present in payload
3. Installation filter — if `INSTALLATION_ID` is set, drop webhooks for other installations
4. Installation token fetch — confirms installation is active and Baloo has valid auth
5. Repository access check — confirms the repo in the payload belongs to this installation (prevents cross-tenant payloads)
