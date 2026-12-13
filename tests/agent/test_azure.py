"""Azure OpenAI / Foundry: extra deployments are registered with pi via models.json."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from baloo.agent import azure
from baloo.agent.azure import (
    AZURE_PROVIDER,
    build_models_config,
    ensure_agent_dir,
    parse_foundry_models,
    resolve_base_url,
)
from baloo.agent.pi_runtime import PIAgentBase, PIAgentOptions

_PI = Path(__file__).resolve().parents[2] / "node_modules" / ".bin" / "pi"
ENDPOINT = "https://res.cognitiveservices.azure.com/"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Kimi-K2.7-Code", ["Kimi-K2.7-Code"]),
        (" Kimi-K2.7-Code , azure/DeepSeek-V4 ,", ["Kimi-K2.7-Code", "DeepSeek-V4"]),
        ("Kimi-K2.7-Code,Kimi-K2.7-Code", ["Kimi-K2.7-Code"]),
        ("", []),
        (" , ", []),
    ],
)
def test_parse_foundry_models(raw, expected):
    assert parse_foundry_models(raw) == expected


def test_base_url_prefers_explicit_url_then_resource_name():
    both = {"AZURE_OPENAI_BASE_URL": ENDPOINT, "AZURE_OPENAI_RESOURCE_NAME": "other"}
    assert resolve_base_url(both) == ENDPOINT
    assert resolve_base_url({"AZURE_OPENAI_RESOURCE_NAME": "res"}) == (
        "https://res.openai.azure.com/openai/v1"
    )
    assert resolve_base_url({}) is None


def test_registered_models_are_non_reasoning():
    # Foundry rejects reasoning.effort for Kimi; reasoning=False stops pi sending it.
    model = build_models_config(ENDPOINT, ["Kimi-K2.7-Code"])["providers"][AZURE_PROVIDER][
        "models"
    ][0]
    assert model["id"] == "Kimi-K2.7-Code"
    assert model["api"] == "azure-openai-responses"
    assert model["reasoning"] is False


def test_ensure_agent_dir_writes_models_json(tmp_path):
    env = {"AZURE_OPENAI_BASE_URL": ENDPOINT}
    agent_dir = ensure_agent_dir(tmp_path, deployments=["Kimi-K2.7-Code"], env=env)
    assert agent_dir == tmp_path / ".baloo" / "pi-azure"
    payload = json.loads((agent_dir / "models.json").read_text())
    assert payload == build_models_config(ENDPOINT, ["Kimi-K2.7-Code"])


def test_no_file_without_extra_deployments(tmp_path):
    env = {"AZURE_OPENAI_BASE_URL": ENDPOINT}
    assert ensure_agent_dir(tmp_path, deployments=[], env=env) is None
    assert not (tmp_path / ".baloo").exists()


def test_no_file_without_an_endpoint(tmp_path):
    assert ensure_agent_dir(tmp_path, deployments=["Kimi-K2.7-Code"], env={}) is None


def test_provider_env_points_pi_at_the_generated_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(azure, "configured_foundry_models", lambda: ["Kimi-K2.7-Code"])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    agent = PIAgentBase(PIAgentOptions(provider=AZURE_PROVIDER, model="Kimi-K2.7-Code"))
    scrubbed = {"PATH": "/usr/bin", "AZURE_OPENAI_BASE_URL": ENDPOINT}
    env = agent._with_provider_env(scrubbed)
    assert env["PI_CODING_AGENT_DIR"] == str(tmp_path / ".baloo" / "pi-azure")
    assert env["AZURE_OPENAI_BASE_URL"] == ENDPOINT


def test_provider_env_unchanged_without_extra_deployments(monkeypatch):
    monkeypatch.setattr(azure, "configured_foundry_models", lambda: [])
    agent = PIAgentBase(PIAgentOptions(provider=AZURE_PROVIDER, model="gpt-6-sol"))
    base = {"PATH": "/usr/bin"}
    assert agent._with_provider_env(base) is base


@pytest.mark.skipif(not _PI.exists(), reason="pi is not installed (run npm install)")
def test_pinned_pi_accepts_the_generated_file(tmp_path):
    """pi drops a models.json it cannot load (e.g. one with no baseUrl) with only
    a warning, and the model is then unknown, so load it with the real pi."""
    agent_dir = ensure_agent_dir(
        tmp_path, deployments=["Kimi-K2.7-Code"], env={"AZURE_OPENAI_BASE_URL": ENDPOINT}
    )
    env = {
        **os.environ,
        "PI_OFFLINE": "1",
        "PI_CODING_AGENT_DIR": str(agent_dir),
        "AZURE_OPENAI_API_KEY": "placeholder",
    }
    result = subprocess.run(
        [str(_PI), "--list-models"], env=env, capture_output=True, text=True, timeout=120
    )
    output = result.stdout + result.stderr
    assert "errors loading models.json" not in output
    listed = {tuple(line.split()[:2]) for line in result.stdout.splitlines()}
    assert (AZURE_PROVIDER, "Kimi-K2.7-Code") in listed
    # The built-in catalog stays available alongside the registered deployment.
    assert (AZURE_PROVIDER, "gpt-6-sol") in listed
