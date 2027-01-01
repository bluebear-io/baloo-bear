"""FastAPI webhook handler for GitHub events."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from baloo.config.runtime_settings import resolve_setting
from baloo.config.settings import settings
from baloo.db.engine import close_db, init_db
from baloo.github.api_client import GitHubAPIClient
from baloo.github.auth import verify_repo_belongs_to_installation, verify_webhook_signature
from baloo.github.models import PullRequestWebhookPayload
from baloo.outcomes.labeler import label_pr_outcomes
from baloo.review.orchestrator import (
    _process_thread_reply,
    active_reviews,
    cancel_existing_review,
    process_pr_review,
)

logger = logging.getLogger(__name__)

# ponytail: process-local best-effort dedup — cleared on restart and not shared across
# workers, so a multi-worker deploy gets no cross-process dedup. Move to a shared store
# (e.g. Redis) if that ever matters.
_recent_delivery_ids: dict[str, float] = {}


def _mark_delivery_seen(delivery_id: str | None, ttl_seconds: int) -> bool:
    """Return True when this GitHub delivery ID was already seen within ttl_seconds."""
    if not delivery_id:
        return False
    now = time.monotonic()
    expired = [k for k, seen_at in _recent_delivery_ids.items() if now - seen_at > ttl_seconds]
    for k in expired:
        _recent_delivery_ids.pop(k, None)
    if delivery_id in _recent_delivery_ids:
        return True
    _recent_delivery_ids[delivery_id] = now
    return False


_REVIEW_COMMAND = "/baloo review"
# Only people with write access to the repo may spend review budget via a comment command.
# GitHub stamps every comment with the author's association, so this needs no extra API call.
_REVIEW_COMMAND_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def _is_review_command(body: str) -> bool:
    """True when a comment's first line is the `/baloo review` command (case-insensitive)."""
    if not body:
        return False
    lines = body.strip().splitlines()
    if not lines:
        return False
    tokens = lines[0].strip().lower().split()
    return tokens[:2] == _REVIEW_COMMAND.split()


async def _run_review_command(
    repo_full_name: str,
    pr_number: int,
    installation_id: int,
    comment_id: int | None,
    delivery_id: str | None,
) -> None:
    """Acknowledge a `/baloo review` command with a reaction, then run a full review.

    Passes head_sha="" so the review skips DB-level dedup and always re-runs — an explicit
    command means "review the current head now", even if it was reviewed before.
    """
    if comment_id is not None:
        try:
            async with GitHubAPIClient(installation_id) as gh_client:
                await gh_client.add_reaction(repo_full_name, comment_id, "eyes")
        except Exception:
            logger.warning(
                "Failed to react to /baloo review command on %s#%s",
                repo_full_name,
                pr_number,
                exc_info=True,
            )

    await process_pr_review(
        repo_full_name,
        pr_number,
        installation_id,
        trigger_reason=f"issue_comment:{_REVIEW_COMMAND}",
        notify_progress=True,
        synchronize_base_sha=None,
        head_sha="",
        delivery_id=delivery_id,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: initialize and tear down database."""
    if not settings.webhook_pre_verified and not settings.github_webhook_secret:
        raise RuntimeError(
            "GITHUB_WEBHOOK_SECRET is not set. Set it to the GitHub App's webhook secret, "
            "or set WEBHOOK_PRE_VERIFIED=true only behind a proxy that verifies signatures."
        )
    if settings.database_enabled and settings.database_url:
        logger.info("Database enabled, initializing...")
        await init_db(settings.database_url)
        from baloo.config.runtime_settings import refresh_cache

        await refresh_cache()
    elif settings.database_enabled:
        logger.warning(
            "DATABASE_ENABLED=true but DATABASE_URL is not set — "
            "database features will be unavailable. "
            "Set DATABASE_URL to a valid PostgreSQL connection string."
        )
    yield
    from baloo.github.auth import close_verify_client

    await close_verify_client()
    if settings.database_enabled:
        await close_db()


# Disable docs in production for security
app = FastAPI(
    title="Baloo Code Review Agent",
    docs_url=None if settings.app_environment == "production" else "/docs",
    redoc_url=None if settings.app_environment == "production" else "/redoc",
    openapi_url=None if settings.app_environment == "production" else "/openapi.json",
    lifespan=lifespan,
)

# Mount dashboard if enabled (requires database + credentials)
if (
    settings.dashboard_enabled
    and settings.database_enabled
    and settings.database_url
    and settings.dashboard_username
    and settings.dashboard_password
):
    from baloo.dashboard.router import router as dashboard_router

    app.include_router(dashboard_router)
    _static_dir = Path(__file__).resolve().parent.parent / "dashboard" / "static"
    app.mount("/dashboard-static", StaticFiles(directory=str(_static_dir)), name="dashboard-static")


@app.get("/")
async def root() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy", "service": "baloo"}


@app.get("/health")
async def health() -> dict[str, str]:
    """Health check endpoint for load balancer probes."""
    return {"status": "ok"}


async def _validate_webhook_security(
    installation_id: int | None,
    repo_full_name: str | None,
) -> dict | None:
    """
    Validate installation identity and repo ownership for an incoming webhook.

    Returns a skip-response dict if the webhook should be silently skipped,
    None if all checks pass. Raises HTTPException on security violations.
    """
    import httpx

    from baloo.config.settings import get_settings
    from baloo.github.auth import GitHubAuth

    if installation_id is None:
        raise HTTPException(status_code=400, detail="Missing installation_id")

    current_settings = get_settings()

    # If this broker is scoped to a specific installation, drop anything else silently
    if (
        current_settings.installation_id
        and str(installation_id) != current_settings.installation_id
    ):
        logger.debug(
            "Webhook skipped — installation %s not configured for this broker",
            installation_id,
        )
        return {"status": "skipped", "reason": "installation not configured for this broker"}

    # Confirm this installation has active auth
    try:
        GitHubAuth().get_installation_token(installation_id)
    except httpx.HTTPStatusError as exc:
        logger.warning("Token fetch failed for installation %s: %s", installation_id, exc)
        raise HTTPException(status_code=403, detail="Invalid installation")

    # Confirm the repository belongs to this installation
    try:
        repo_verified = not repo_full_name or await verify_repo_belongs_to_installation(
            installation_id, repo_full_name
        )
    except httpx.RequestError as exc:
        # Reaching GitHub failed, which is not a security verdict. Answer 503 so the
        # delivery is retried, rather than letting the transport error escape as an
        # unhandled 500 with a full traceback per event.
        logger.warning(
            "Repo verification unreachable for %s (installation %s): %s",
            repo_full_name,
            installation_id,
            exc,
        )
        raise HTTPException(status_code=503, detail="Upstream verification unavailable") from exc

    if not repo_verified:
        logger.warning(
            "Repo %s not accessible for installation %s — possible cross-tenant payload",
            repo_full_name,
            installation_id,
        )
        raise HTTPException(
            status_code=403,
            detail="Repository not accessible for this installation",
        )

    return None


#: Events Baloo acts on, and the actions it acts on for each. Used to discard a
#: delivery before ``_validate_webhook_security``, which costs a GitHub API round
#: trip every time it runs. Subscribing to check_run/check_suite put every CI job
#: in every repo on this endpoint, so paying that round trip only to ignore the
#: event burned the installation's rate limit and began timing out under load.
#: The per-event branches below keep their own action checks as the authoritative
#: dispatch; this table only decides what is not worth verifying.
_ACTIONABLE_EVENT_ACTIONS: dict[str, frozenset[str]] = {
    "pull_request": frozenset({"opened", "synchronize", "reopened", "ready_for_review", "closed"}),
    "check_run": frozenset({"rerequested"}),
    "check_suite": frozenset({"rerequested"}),
    "pull_request_review_comment": frozenset({"created"}),
    "issue_comment": frozenset({"created"}),
}


#: Events GitHub delivers that Baloo deliberately never acts on. Kept separate from
#: an unrecognised event type so webhook delivery logs still tell the two apart.
_DECLINED_EVENT_REASONS: dict[str, str] = {
    "pull_request_review": "comment events disabled",
}


def _early_ignore_response(event: str | None, payload: dict) -> dict[str, str | int] | None:
    """Return the ignore response for a delivery Baloo will not act on, else None.

    Runs before the security check on purpose. Throwing an event away needs no
    tenant verification — the signature check above already proved the payload
    came from GitHub, and nothing here reads repository content or acts on it.
    """
    declined = _DECLINED_EVENT_REASONS.get(event or "")
    if declined is not None:
        logger.debug("Ignoring %s event — reviews trigger only on new code", event)
        return {"status": "ignored", "event": event or "", "reason": declined}

    actionable = _ACTIONABLE_EVENT_ACTIONS.get(event or "")
    if actionable is None:
        logger.info("Ignoring event type: %s - unsupported event", event)
        return {"status": "ignored", "event": event or "", "reason": "event type not processed"}

    action = payload.get("action")
    if action in actionable:
        return None

    if event == "pull_request":
        logger.info(
            "Ignoring PR action: %s (action: %s) - only process: "
            "opened, synchronize, reopened, ready_for_review",
            payload.get("repository", {}).get("full_name", ""),
            action,
        )
        return {"status": "ignored", "action": action or "", "reason": "action not processed"}

    return {"status": "ignored", "event": event or "", "reason": f"action={action}"}


@app.post("/webhook")
async def handle_webhook(
    request: Request, background_tasks: BackgroundTasks
) -> dict[str, str | int]:
    """Handle GitHub webhook events."""
    # Verify webhook signature
    signature = request.headers.get("X-Hub-Signature-256")
    body = await request.body()

    if not verify_webhook_signature(body, signature):
        logger.warning("Invalid webhook signature")
        raise HTTPException(status_code=403, detail="Invalid signature")

    # Parse event type and payload
    event = request.headers.get("X-GitHub-Event")
    delivery_id = request.headers.get("X-GitHub-Delivery")

    if _mark_delivery_seen(delivery_id, settings.webhook_delivery_dedupe_ttl_seconds):
        logger.info("Ignoring duplicate webhook delivery %s", delivery_id)
        return {"status": "skipped", "reason": "duplicate delivery"}

    # Lifecycle events have no repository payload — return early before security validation
    if event in ("ping", "installation", "installation_repositories", "meta"):
        logger.info("Ignoring GitHub App lifecycle event: %s", event)
        return {"status": "ignored", "event": event or "", "reason": "app lifecycle event"}

    payload = await request.json()

    # Discard what Baloo never acts on before paying for security validation
    _ignored = _early_ignore_response(event, payload)
    if _ignored is not None:
        return _ignored

    # Security validation: confirm installation identity and repo ownership
    _installation_id = payload.get("installation", {}).get("id")
    _repo_full_name = payload.get("repository", {}).get("full_name")
    _skip = await _validate_webhook_security(_installation_id, _repo_full_name)
    if _skip is not None:
        return _skip

    logger.info(
        "Received %s event delivery=%s repo=%s installation=%s",
        event,
        delivery_id or "",
        _repo_full_name or "",
        _installation_id or "",
    )

    # Handle pull_request events
    if event == "pull_request":
        try:
            webhook_payload = PullRequestWebhookPayload(**payload)
            action = webhook_payload.action
            pr_number = webhook_payload.number
            repo_name = webhook_payload.repository.full_name

            # Only process opened, synchronize (new commits), reopened, and ready_for_review
            if action in ["opened", "synchronize", "reopened", "ready_for_review"]:
                # Skip draft PRs
                if webhook_payload.pull_request.draft:
                    logger.info(f"Skipping draft PR: {repo_name}#{pr_number} (action: {action})")
                    return {"status": "skipped", "reason": "draft PR"}

                # For synchronize events, check if this is just a merge/sync commit
                head_sha = webhook_payload.pull_request.head.get("sha")
                base_branch = webhook_payload.pull_request.base.get("ref", "main")
                before_sha = payload.get("before")

                if action == "synchronize" and head_sha:
                    async with GitHubAPIClient(webhook_payload.installation.id) as _gc:
                        is_merge, merge_reason = await _gc.is_merge_or_sync_commit(
                            repo_name, head_sha, base_branch
                        )
                    if is_merge:
                        logger.info(f"Skipping review for {repo_name}#{pr_number}: {merge_reason}")
                        return {"status": "skipped", "reason": merge_reason}

                # Cancel redundant review if one exists
                cancel_existing_review(repo_name, pr_number)

                # Check current queue status (after cancel so the old task isn't counted)
                active_count = sum(1 for t in active_reviews.values() if not t.done())
                logger.info(
                    f"Queuing review: {repo_name}#{pr_number} (action: {action}) "
                    f"- {active_count} review(s) active (running or queued)"
                )

                # Process PR review in background
                task = asyncio.create_task(
                    process_pr_review(
                        webhook_payload.repository.full_name,
                        pr_number,
                        webhook_payload.installation.id,
                        f"pull_request:{action}",
                        True,
                        before_sha if action == "synchronize" else None,
                        head_sha or "",
                        delivery_id,
                    )
                )
                active_reviews[(repo_name, pr_number)] = task

                # Add to FastAPI background tasks so it isn't garbage collected early
                background_tasks.add_task(lambda: None)

                return {"status": "queued", "active_count": active_count}
            elif action == "closed":
                if webhook_payload.pull_request.merged:
                    logger.info(f"PR merged: {repo_name}#{pr_number} — triggering outcome labeling")
                    task = asyncio.create_task(
                        label_pr_outcomes(repo_name, pr_number, webhook_payload.installation.id)
                    )
                    task.add_done_callback(
                        lambda t: (
                            logger.error("label_pr_outcomes failed", exc_info=t.exception())
                            if not t.cancelled() and t.exception()
                            else None
                        )
                    )
                    background_tasks.add_task(lambda: None)
                    return {"status": "labeling_outcomes", "pr": pr_number}
                else:
                    logger.info(f"PR closed without merge: {repo_name}#{pr_number} — skipping")
                    return {"status": "ignored", "action": "closed", "reason": "not merged"}
            else:
                logger.info(
                    f"Ignoring PR action: {repo_name}#{pr_number} (action: {action}) "
                    f"- only process: opened, synchronize, reopened, ready_for_review"
                )
                return {"status": "ignored", "action": action, "reason": "action not processed"}

        except Exception as e:
            logger.error(f"Error processing webhook: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))

    elif event in ("check_run", "check_suite"):
        # GitHub's native "Re-run" button on Baloo's check run (or "Re-run all checks")
        # delivers `rerequested` to the app that owns the check. Treat it as a request
        # for a fresh review of the current head.
        try:
            action = payload.get("action")
            if action != "rerequested":
                return {"status": "ignored", "event": event, "reason": f"action={action}"}

            check = payload.get(event) or {}
            pulls = check.get("pull_requests") or []
            repo_name = payload["repository"]["full_name"]
            if not pulls:
                logger.info(
                    "Ignoring %s rerequest on %s: no associated pull request", event, repo_name
                )
                return {"status": "ignored", "event": event, "reason": "no pull request"}
            pr_number = pulls[0]["number"]
            head_sha = check.get("head_sha") or ""

            cancel_existing_review(repo_name, pr_number)
            active_count = sum(1 for t in active_reviews.values() if not t.done())
            logger.info(
                f"Queuing review: {repo_name}#{pr_number} ({event} rerequested by "
                f"{payload.get('sender', {}).get('login', '?')}) - {active_count} review(s) active"
            )
            task = asyncio.create_task(
                process_pr_review(
                    repo_name,
                    pr_number,
                    payload["installation"]["id"],
                    f"{event}:rerequested",
                    True,
                    None,
                    head_sha,
                    delivery_id,
                )
            )
            active_reviews[(repo_name, pr_number)] = task
            background_tasks.add_task(lambda: None)
            return {"status": "queued", "active_count": active_count}
        except Exception as e:
            logger.error(f"Error processing {event} webhook: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))

    elif event == "pull_request_review_comment":
        action = payload.get("action")

        # Only handle new comments (not edits or deletions)
        if action != "created":
            return {"status": "ignored", "event": event, "reason": f"action={action}"}

        # This path is dispatched straight from the webhook, not through
        # process_pr_review, so nothing else refreshes the override cache here.
        # Without this, disabling the thread agent from the dashboard never
        # takes effect on a replica that has not run a review.
        from baloo.config.runtime_settings import ensure_fresh_cache

        await ensure_fresh_cache()

        if not resolve_setting("thread_agent_enabled"):
            return {"status": "ignored", "event": event, "reason": "thread agent disabled"}

        comment_data = payload.get("comment", {})
        in_reply_to_id = comment_data.get("in_reply_to_id")
        comment_author = (comment_data.get("user") or {}).get("login", "")
        comment_body = comment_data.get("body", "")

        # Must be a reply to an existing comment
        if not in_reply_to_id:
            return {"status": "ignored", "event": event, "reason": "not a reply"}

        # Ignore Baloo's own comments
        from baloo.github.discussions import is_baloo_actor

        if is_baloo_actor(comment_author, comment_body):
            return {"status": "ignored", "event": event, "reason": "self-reply"}

        pr_data = payload.get("pull_request", {})
        repo_data = payload.get("repository", {})
        installation_id = payload.get("installation", {}).get("id")

        repo_full_name = repo_data.get("full_name", "")
        pr_number = pr_data.get("number", 0)

        logger.info(
            "Thread reply on %s#%s by @%s (reply_to=%s)",
            repo_full_name,
            pr_number,
            comment_author,
            in_reply_to_id,
        )

        # Process thread reply in background
        background_tasks.add_task(
            _process_thread_reply,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            installation_id=installation_id,
            comment_data=comment_data,
            in_reply_to_id=in_reply_to_id,
            head_sha=pr_data.get("head", {}).get("sha", ""),
        )

        return {"status": "queued", "event": event, "action": "thread_reply"}

    elif event == "issue_comment":
        action = payload.get("action")

        # Only new comments carry commands (not edits or deletions)
        if action != "created":
            return {"status": "ignored", "event": event, "reason": f"action={action}"}

        issue = payload.get("issue", {})
        # issue_comment fires for both issues and PRs; only PRs carry a pull_request object
        if "pull_request" not in issue:
            return {"status": "ignored", "event": event, "reason": "not a pull request"}

        comment_data = payload.get("comment", {})
        if not _is_review_command(comment_data.get("body", "")):
            return {"status": "ignored", "event": event, "reason": "not a review command"}

        association = comment_data.get("author_association", "")
        if association not in _REVIEW_COMMAND_ASSOCIATIONS:
            logger.info(
                "Ignoring /baloo review on %s#%s from @%s — association %s not authorized",
                _repo_full_name or "",
                issue.get("number", 0),
                (comment_data.get("user") or {}).get("login", ""),
                association,
            )
            return {"status": "ignored", "event": event, "reason": "commenter not authorized"}

        repo_full_name = _repo_full_name or ""
        pr_number = issue.get("number", 0)
        comment_id = comment_data.get("id")

        # Cancel any redundant in-flight review, then force a fresh full review of the current
        # head — deliberately bypassing the merge/sync-commit skip that synchronize applies.
        cancel_existing_review(repo_full_name, pr_number)
        task = asyncio.create_task(
            _run_review_command(
                repo_full_name,
                pr_number,
                _installation_id,
                comment_id,
                delivery_id,
            )
        )
        active_reviews[(repo_full_name, pr_number)] = task
        background_tasks.add_task(lambda: None)

        logger.info(
            "Queued /baloo review command for %s#%s (comment=%s)",
            repo_full_name,
            pr_number,
            comment_id,
        )
        return {"status": "queued", "event": event, "action": "review_command"}

    # Not reachable: _early_ignore_response drops every event the branches above do
    # not dispatch. Kept so a new key in _ACTIONABLE_EVENT_ACTIONS without a matching
    # branch is logged loudly instead of falling off the end and returning null.
    logger.warning("Event %s passed the filter with no dispatch branch", event)
    return {"status": "ignored", "event": event or "", "reason": "event type not processed"}
