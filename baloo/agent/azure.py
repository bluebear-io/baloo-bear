"""Azure OpenAI / Foundry support for the PI runtime.

PI ships ``azure`` as a built-in provider (Responses API on ``/openai/v1``), so
the OpenAI models in its catalog need nothing from Baloo beyond the
``AZURE_OPENAI_*`` env vars. Foundry also serves models PI's catalog does not
list, such as ``Kimi-K2.7-Code``. PI rejects an unknown model before making a
request, so Baloo registers each deployment named in ``AZURE_FOUNDRY_MODELS``
through a generated ``models.json``.

Each registered model is declared non-reasoning. Foundry rejects
``reasoning.effort`` for Kimi (``400 unsupported_parameter``), and declaring the
model non-reasoning is what stops PI sending it; the model still reasons on its
own. Confirmed against pi 1.5.2 and a live Foundry deployment, tool calls
included. PI requires a ``baseUrl`` when a file defines models, so the endpoint
is resolved here the same way PI resolves it.

Foundry prices are not in PI's catalog, so these models report a cost of $0.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

from baloo.agent.pi_agent_dir import write_models_json

logger = logging.getLogger(__name__)

AZURE_PROVIDER = "azure"

#: Directory under ``~/.baloo`` holding the generated models.json.
AGENT_DIR_NAME = "pi-azure"

#: Same GPT-6 tiers as the ``openai`` provider; IDs are PI's Azure catalog IDs.
AZURE_TIER_MODELS: dict[str, str] = {
    "economy": "gpt-6-luna",
    "standard": "gpt-6-sol",
    "premium": "gpt-6-astra",
}

#: Window and per-response output cap declared for registered deployments.
#: Foundry does not report them, so these are conservative values that every
#: current Foundry chat model meets (Kimi K2.7 Code: 262K window).
CONTEXT_WINDOW = 131_072
MAX_OUTPUT_TOKENS = 32_768


def parse_foundry_models(raw: str) -> list[str]:
    """Split ``AZURE_FOUNDRY_MODELS`` into deployment names, deduplicated in order."""
    names: list[str] = []
    for entry in raw.split(","):
        name = entry.strip().removeprefix(f"{AZURE_PROVIDER}/")
        if name and name not in names:
            names.append(name)
    return names


def resolve_base_url(env: Mapping[str, str] | None = None) -> str | None:
    """Return the Azure endpoint PI will use, or None when none is configured.

    Mirrors PI: ``AZURE_OPENAI_BASE_URL`` wins, else ``AZURE_OPENAI_RESOURCE_NAME``
    builds the classic endpoint. PI normalizes the URL (appending ``/openai/v1``
    for Azure hosts) itself, and the env var still takes precedence at request
    time, so the value only needs to be non-empty and correct.
    """
    source = env if env is not None else os.environ
    base_url = (source.get("AZURE_OPENAI_BASE_URL") or "").strip()
    if base_url:
        return base_url
    resource = (source.get("AZURE_OPENAI_RESOURCE_NAME") or "").strip()
    if resource:
        return f"https://{resource}.openai.azure.com/openai/v1"
    return None


def build_models_config(base_url: str, deployments: list[str]) -> dict:
    """Return the ``models.json`` payload registering Foundry deployments with PI."""
    return {
        "providers": {
            AZURE_PROVIDER: {
                "baseUrl": base_url,
                "models": [
                    {
                        "id": name,
                        "name": f"{name} (Azure Foundry)",
                        "api": "azure-openai-responses",
                        "reasoning": False,
                        "input": ["text"],
                        "contextWindow": CONTEXT_WINDOW,
                        "maxTokens": MAX_OUTPUT_TOKENS,
                        "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                    }
                    for name in deployments
                ],
            }
        }
    }


def configured_foundry_models() -> list[str]:
    """Deployment names from ``AZURE_FOUNDRY_MODELS`` (environment-only)."""
    from baloo.config.settings import get_settings

    return parse_foundry_models(get_settings().azure_foundry_models)


def ensure_agent_dir(
    base_dir: str | os.PathLike[str] | None = None,
    deployments: list[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> Path | None:
    """Write ``models.json`` for extra Foundry deployments and return its directory.

    Returns None when there is nothing to register, so PI runs on its built-in
    catalog alone. Also None when no endpoint is configured: PI then fails each
    request with ``Azure OpenAI base URL is required``, which names the fix.
    """
    if deployments is None:
        deployments = configured_foundry_models()
    if not deployments:
        return None
    base_url = resolve_base_url(env)
    if base_url is None:
        logger.warning(
            "AZURE_FOUNDRY_MODELS is set but neither AZURE_OPENAI_BASE_URL nor "
            "AZURE_OPENAI_RESOURCE_NAME is; not registering %s",
            ", ".join(deployments),
        )
        return None
    return write_models_json(
        AGENT_DIR_NAME, build_models_config(base_url, deployments), base_dir=base_dir
    )
