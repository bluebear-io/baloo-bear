"""GitHub Checks API client for posting code quality findings."""

from __future__ import annotations

import logging

import httpx

from baloo.config.settings import get_settings
from baloo.github.auth import GitHubAuth
from baloo.github.models import ReviewComment

logger = logging.getLogger(__name__)

# GitHub limits annotations to 50 per request
MAX_ANNOTATIONS = 50
# Leave headroom below GitHub's output text limit for UTF-8 and API validation.
MAX_OUTPUT_TEXT_BYTES = 60_000


def _enum_value(value: object) -> object:
    """Return enum values for user-facing strings without changing plain strings."""
    return getattr(value, "value", value)


def _limit_output_text(text: str) -> str:
    """Fit Markdown into the Check output while keeping UTF-8 valid."""
    encoded = text.encode("utf-8")
    if len(encoded) <= MAX_OUTPUT_TEXT_BYTES:
        return text

    suffix = (
        "\n\n… Check details truncated. Full findings are available in "
        "Baloo's pull request completion comment."
    )
    available = MAX_OUTPUT_TEXT_BYTES - len(suffix.encode("utf-8"))
    shortened = encoded[:available].decode("utf-8", errors="ignore")
    logger.warning(
        "Truncated Check output text from %d to at most %d bytes",
        len(encoded),
        MAX_OUTPUT_TEXT_BYTES,
    )
    return shortened + suffix


class GitHubChecksClient:
    """Client for interacting with GitHub Checks API."""

    def __init__(
        self,
        installation_id: int,
        http_client: httpx.AsyncClient | None = None,
        auth: GitHubAuth | None = None,
    ):
        """
        Initialize GitHub Checks API client.

        Args:
            installation_id: GitHub App installation ID
            http_client: Optional httpx.AsyncClient for HTTP requests (created if not provided)
            auth: Optional GitHubAuth instance (created if not provided)
        """
        self.installation_id = installation_id
        self.auth = auth or GitHubAuth()
        self.base_url = "https://api.github.com"
        self._http = http_client or httpx.AsyncClient()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> GitHubChecksClient:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    def _get_headers(self) -> dict[str, str]:
        """Get headers for GitHub API requests."""
        token = self.auth.get_installation_token(self.installation_id)
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def create_check_run(
        self,
        repo_full_name: str,
        commit_sha: str,
        name: str,
        conclusion: str,
        summary: str,
        text: str | None = None,
    ) -> str:
        """
        Create a GitHub Check Run.

        Args:
            repo_full_name: Repository full name (owner/repo)
            commit_sha: Commit SHA to attach check to
            name: Check run name (e.g., "Baloo Code Quality")
            conclusion: "success", "failure", "neutral", "cancelled", "skipped", "timed_out", "action_required"
            summary: Summary text for the check
            text: Optional full Markdown details shown on the check run

        Returns:
            Check run ID as string, or "" in shadow mode
        """
        if get_settings().shadow_mode:
            logger.info("Shadow mode: skipped creating check run '%s' on %s", name, repo_full_name)
            return ""

        url = f"{self.base_url}/repos/{repo_full_name}/check-runs"
        output = {"title": name, "summary": summary}
        if text:
            output["text"] = _limit_output_text(text)

        payload = {
            "name": name,
            "head_sha": commit_sha,
            "status": "completed",
            "conclusion": conclusion,
            "output": output,
        }

        logger.debug(f"Creating check run: {name} for {repo_full_name}@{commit_sha[:7]}")

        response = await self._http.post(url, headers=self._get_headers(), json=payload)
        response.raise_for_status()
        data = response.json()

        logger.info(f"Created check run ID {data['id']} for {repo_full_name}")
        return str(data["id"])

    async def add_annotations(
        self, repo_full_name: str, check_run_id: str, findings: list[ReviewComment]
    ) -> None:
        """
        Add annotations to a check run.

        Annotations appear in the "Files changed" tab and provide inline feedback.

        Args:
            repo_full_name: Repository full name (owner/repo)
            check_run_id: Check run ID from create_check_run
            findings: List of findings to add as annotations
        """
        if get_settings().shadow_mode:
            logger.info(
                "Shadow mode: skipped adding %d annotation(s) on %s", len(findings), repo_full_name
            )
            return

        if not findings:
            logger.debug("No findings to annotate")
            return

        # Format findings as annotations with category prefix
        annotations = []
        for finding in findings:
            severity = _enum_value(finding.severity)
            category = _enum_value(finding.category)
            annotation = {
                "path": finding.path,
                "start_line": finding.line,
                "end_line": finding.line,
                "annotation_level": "warning",  # Can be: notice, warning, failure
                "message": f"{category}: {finding.body}",
                "title": f"[{severity}] {category}",
            }
            annotations.append(annotation)

        url = f"{self.base_url}/repos/{repo_full_name}/check-runs/{check_run_id}"
        url = f"{self.base_url}/repos/{repo_full_name}/check-runs/{check_run_id}"
        for offset in range(0, len(annotations), MAX_ANNOTATIONS):
            batch = annotations[offset : offset + MAX_ANNOTATIONS]
            payload = {
                "output": {
                    "title": "Baloo Code Quality",
                    "summary": f"Found {len(findings)} code quality issue(s)",
                    "annotations": batch,
                }
            }

            logger.debug(
                "Adding annotations %d-%d of %d to check run %s",
                offset + 1,
                offset + len(batch),
                len(annotations),
                check_run_id,
            )

            response = await self._http.patch(url, headers=self._get_headers(), json=payload)
            response.raise_for_status()

        logger.info(
            f"Added all {len(annotations)} annotations to check run {check_run_id} "
            f"for {repo_full_name}"
        )
