"""Thinking "off" must not turn into pi's fallback effort "high"."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from baloo.agent.pi_runtime import PIAgentBase, PIAgentOptions
from baloo.agent.tiers import THINKING_OFF_UNSUPPORTED, effective_thinking_level

_CATALOG = (
    Path(__file__).resolve().parents[2] / "node_modules/@earendil-works/pi-ai/dist/providers/data"
)


@pytest.mark.parametrize(
    "provider,model,level,expected",
    [
        ("anthropic", "claude-sonnet-5-5", "off", "low"),
        ("anthropic", "claude-opus-5-5", "off", "low"),
        ("anthropic", "claude-sonnet-5-5", "medium", "medium"),
        ("anthropic", "claude-sonnet-5", "off", "off"),
        ("anthropic", "claude-haiku-5-5", "off", "off"),
        ("amazon-bedrock", "us.anthropic.claude-fable-5", "off", "low"),
        # Bedrock can disable thinking on Sonnet 5.5.
        ("amazon-bedrock", "us.anthropic.claude-sonnet-5-5", "off", "off"),
        ("openrouter", "claude-sonnet-5-5", "off", "off"),
    ],
)
def test_effective_thinking_level(provider, model, level, expected):
    assert effective_thinking_level(provider, model, level) == expected


@pytest.mark.skipif(not _CATALOG.exists(), reason="pi is not installed (run npm install)")
@pytest.mark.parametrize(
    "provider,catalog", [("anthropic", "anthropic.json"), ("amazon-bedrock", "amazon-bedrock.json")]
)
def test_list_matches_the_pinned_pi_catalog(provider, catalog):
    """A pi upgrade that changes which models lack "off" must update the list."""
    data = json.loads((_CATALOG / catalog).read_text())
    no_off = {
        entry["id"].rsplit("anthropic.", 1)[-1]
        for models in data.values()
        for entry in models.values()
        if "off" in (entry.get("thinkingLevelMap") or {})
        and entry["thinkingLevelMap"]["off"] is None
    }
    assert no_off == set(THINKING_OFF_UNSUPPORTED[provider])


@pytest.mark.asyncio
async def test_rpc_sends_low_instead_of_off_on_sonnet_5_5():
    events = [
        {"type": "response", "command": "set_thinking_level", "success": True},
        {"type": "response", "command": "prompt", "success": True},
        {"type": "agent_start"},
        {"type": "agent_end"},
    ]
    lines = iter([json.dumps(e).encode() + b"\n" for e in events])
    agent = PIAgentBase(
        PIAgentOptions(provider="anthropic", model="claude-sonnet-5-5", thinking_level="off")
    )
    with patch("baloo.agent.pi_runtime.asyncio.create_subprocess_exec") as spawn:
        proc = AsyncMock()
        proc.returncode = None
        proc.stdin = AsyncMock()
        proc.stdin.write = MagicMock()
        proc.stdin.drain = AsyncMock()
        proc.stdout = AsyncMock(spec=asyncio.StreamReader)

        async def readline():
            return next(lines, b"")

        proc.stdout.readline = readline
        proc.stderr = AsyncMock()
        proc.kill = MagicMock()
        proc.wait = AsyncMock()
        spawn.return_value = proc
        await agent.run_query("hi")

    sent = [json.loads(call.args[0]) for call in proc.stdin.write.call_args_list]
    levels = [c["level"] for c in sent if c.get("type") == "set_thinking_level"]
    assert levels == ["low"]
