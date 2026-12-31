"""Shadow mode: reviews run, but nothing is ever written to GitHub.

Assertions are made at the HTTP boundary: which requests would have reached GitHub.
"""

from __future__ import annotations

import inspect
import json
from contextlib import suppress
from types import SimpleNamespace
from typing import Any, get_type_hints
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from baloo.config.settings import get_settings
from baloo.github.api_client import GitHubAPIClient
from baloo.github.checks_api import GitHubChecksClient
from baloo.github.models import ReviewComment, ReviewResult

Client = GitHubAPIClient | GitHubChecksClient

FINDING = ReviewComment(path="a.py", line=1, body="bug", severity="HIGH", category="Quality")

# Every method that writes to GitHub, with the value it returns in shadow mode.
SHADOW_RETURNS: dict[str, Any] = {
    "post_comment": 0,
    "edit_comment": None,
    "add_reaction": None,
    "reply_to_review_comment": False,
    "resolve_review_thread": False,
    "create_check_run": "",
    "add_annotations": None,
}
WRITERS = {*SHADOW_RETURNS, "post_review"}

SAMPLE_ARGS: dict[Any, Any] = {
    int: 1,
    str: "o/r",
    list[ReviewComment]: [FINDING],
    ReviewResult: ReviewResult(summary="s", comments=[FINDING]),
}

PUBLIC_METHODS = [
    pytest.param(cls, name, id=name)
    for cls in (GitHubAPIClient, GitHubChecksClient)
    for name, fn in inspect.getmembers(cls, inspect.iscoroutinefunction)
    if not name.startswith("_") and name != "aclose"
]

THREAD_COMMENTS = [
    {
        "id": 100,
        "body": "**[HIGH] Silent Failures** - except pass swallows errors",
        "user": {"login": "baloo-bear[bot]"},
        "path": "a.py",
        "line": 1,
        "created_at": "2026-05-09T10:00:00Z",
        "updated_at": "2026-05-09T10:00:00Z",
    },
    {
        "id": 200,
        "body": "This is intentional",
        "user": {"login": "alice"},
        "in_reply_to_id": 100,
        "path": "a.py",
        "line": 1,
        "created_at": "2026-05-09T11:00:00Z",
        "updated_at": "2026-05-09T11:00:00Z",
    },
]


def _is_write(request: httpx.Request) -> bool:
    if request.url.path == "/graphql":  # GraphQL reads are POSTs too
        return json.loads(request.content)["query"].lstrip().startswith("mutation")
    return request.method != "GET"


def _client(cls: type[Client]) -> tuple[Client, list[httpx.Request]]:
    """A real client on a fake network, plus the list its write requests land in."""
    writes: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if _is_write(request):
            writes.append(request)
        if request.url.path.endswith("/pulls/1/comments"):
            return httpx.Response(200, json=THREAD_COMMENTS)
        return httpx.Response(200, json={"id": 7})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    auth = MagicMock()
    auth.get_installation_token.return_value = "tok"
    return cls(installation_id=1, http_client=http, auth=auth), writes


async def _call(client: Client, name: str) -> Any:
    """Call a client method with a sample value for each required parameter."""
    method = getattr(client, name)
    hints = get_type_hints(method)
    required = [
        param.name
        for param in inspect.signature(method).parameters.values()
        if param.default is inspect.Parameter.empty
    ]
    return await method(**{param: SAMPLE_ARGS[hints[param]] for param in required})


def test_off_by_default() -> None:
    assert type(get_settings()).model_fields["shadow_mode"].default is False


@pytest.mark.asyncio
@pytest.mark.parametrize("cls,name", PUBLIC_METHODS)
async def test_no_client_method_writes_in_shadow_mode(
    cls: type[Client], name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Covers every public method, so a new one that writes has to honor shadow mode."""
    client, writes = _client(cls)
    with suppress(Exception):  # reads may not understand the canned response
        await _call(client, name)
    assert bool(writes) is (name in WRITERS)

    monkeypatch.setattr(get_settings(), "shadow_mode", True)
    client, writes = _client(cls)
    with suppress(Exception):
        await _call(client, name)
    assert writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cls,name", [p for p in PUBLIC_METHODS if p.values[1] in SHADOW_RETURNS])
async def test_shadow_return_values(
    cls: type[Client], name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "shadow_mode", True)
    client, _ = _client(cls)
    assert await _call(client, name) == SHADOW_RETURNS[name]


@pytest.mark.asyncio
async def test_shadow_review_reports_nothing_posted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "shadow_mode", True)
    client, _ = _client(GitHubAPIClient)
    result = await _call(client, "post_review")
    assert (result.attempted, result.posted) == (1, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("shadow_mode,expected", [(False, 1), (True, 0)])
async def test_thread_reply_writes_nothing_in_shadow_mode(shadow_mode: bool, expected: int) -> None:
    """Neither the GitHub reply nor the feedback signal for a concession is written."""
    from baloo.review.orchestrator import _process_thread_reply

    client, writes = _client(GitHubAPIClient)
    concession = SimpleNamespace(
        classification="disagreed_valid",
        reply="Got it.",
        feedback_signal={"pattern": "except pass in retry loops is intentional"},
    )
    with (
        patch("baloo.review.orchestrator.settings.shadow_mode", shadow_mode),
        patch("baloo.review.orchestrator.GitHubAPIClient", return_value=client),
        patch("baloo.agent.thread_agent.ThreadAgent.classify", AsyncMock(return_value=concession)),
        patch("baloo.db.feedback_service.FeedbackService.write_signal", AsyncMock()) as signal,
    ):
        await _process_thread_reply(
            repo_full_name="o/r",
            pr_number=1,
            installation_id=1,
            comment_data=THREAD_COMMENTS[1],
            in_reply_to_id=100,
            head_sha="sha",
        )

    assert len(writes) == expected
    assert signal.await_count == expected
