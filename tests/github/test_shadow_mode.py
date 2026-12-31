"""Shadow mode: reviews run, but nothing is ever written to GitHub."""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from baloo.config.settings import get_settings
from baloo.github.api_client import GitHubAPIClient
from baloo.github.checks_api import GitHubChecksClient
from baloo.github.models import ReviewComment, ReviewResult

FINDING = ReviewComment(path="a.py", line=1, body="bug", severity="HIGH", category="Quality")

# (client class, method, args, value returned in shadow mode)
WRITES = [
    (GitHubAPIClient, "post_comment", ("o/r", 1, "hi"), 0),
    (GitHubAPIClient, "edit_comment", ("o/r", 5, "hi"), None),
    (GitHubAPIClient, "add_reaction", ("o/r", 5), None),
    (GitHubAPIClient, "reply_to_review_comment", ("o/r", 1, 5, "hi"), False),
    (GitHubAPIClient, "resolve_review_thread", ("node",), False),
    (GitHubChecksClient, "create_check_run", ("o/r", "sha", "n", "neutral", "s"), ""),
    (GitHubChecksClient, "add_annotations", ("o/r", "9", [FINDING]), None),
]


def _client(cls):
    http = AsyncMock(spec=httpx.AsyncClient)
    response = MagicMock(status_code=200)
    response.json.return_value = {"id": 7}
    http.post.return_value = http.patch.return_value = response
    return cls(installation_id=1, http_client=http, auth=MagicMock()), http


def _write_count(http) -> int:
    return sum(
        getattr(http, verb).call_count for verb in ("post", "patch", "put", "delete", "request")
    )


@pytest.fixture
def shadow(monkeypatch):
    monkeypatch.setattr(get_settings(), "shadow_mode", True)


def test_off_by_default():
    assert type(get_settings()).model_fields["shadow_mode"].default is False


@pytest.mark.asyncio
@pytest.mark.parametrize("cls,method,args,expected", WRITES, ids=lambda v: str(v)[:30])
async def test_write_is_skipped_only_in_shadow_mode(cls, method, args, expected, monkeypatch):
    client, http = _client(cls)
    await getattr(client, method)(*args)
    assert _write_count(http) == 1

    monkeypatch.setattr(get_settings(), "shadow_mode", True)
    client, http = _client(cls)
    assert await getattr(client, method)(*args) == expected
    assert _write_count(http) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("approve", [True, False])
async def test_post_review_is_skipped(shadow, approve):
    client, http = _client(GitHubAPIClient)
    result = await client.post_review(
        "o/r", 1, ReviewResult(summary="s", comments=[FINDING], approve=approve)
    )
    assert (result.attempted, result.posted) == (1, 0)
    assert _write_count(http) == 0


def test_every_writing_method_is_guarded():
    """A new write method must be guarded too. GraphQL reads also use POST."""
    read_only_posts = {"fetch_resolved_thread_ids"}
    unguarded = [
        name
        for cls in (GitHubAPIClient, GitHubChecksClient)
        for name, fn in inspect.getmembers(cls, inspect.isfunction)
        if any(f"_http.{verb}(" in inspect.getsource(fn) for verb in ("post", "patch", "put"))
        and name not in read_only_posts
        and "shadow_mode" not in inspect.getsource(fn)
    ]
    assert unguarded == []


@pytest.mark.asyncio
async def test_thread_reply_is_skipped_before_any_work():
    from baloo.review.orchestrator import _process_thread_reply

    with (
        patch("baloo.review.orchestrator.settings.shadow_mode", True),
        patch("baloo.review.orchestrator.GitHubAPIClient") as client_cls,
    ):
        await _process_thread_reply(
            repo_full_name="o/r",
            pr_number=1,
            installation_id=1,
            comment_data={},
            in_reply_to_id=5,
            head_sha="sha",
        )
    client_cls.assert_not_called()
