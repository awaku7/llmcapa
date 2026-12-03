from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_google

# The "Supported models & agents" table of Google's official Interactions
# API page (https://ai.google.dev/gemini-api/docs/interactions), trimmed
# to the rows that pin the parser's behavior: models are collected,
# agents are not.
INTERACTIONS_MARKDOWN = """# Interactions API

## Supported models & agents

| Model Name | Type | Model ID |
| :--- | :--- | :--- |
| Gemini 4 Carbon | Model | `gemini-4-carbon` |
| Gemini 4 Neon | Model | `gemini-4-neon` |
| Gemini 4 Hydrogen | Model | `gemini-4-hydrogen` |
| Gemini 3.8 Flash | Model | `gemini-3.8-flash` |
| Gemini 3.6 Flash | Model | `gemini-3.6-flash` |
| Gemini 3.1 Pro Preview | Model | `gemini-3.1-pro-preview` |
| Gemini 3.5 Flash-Lite | Model | `gemini-3.5-flash-lite` |
| Gemini 3.1 Flash-Lite | Model | `gemini-3.1-flash-lite` |
| Gemini 3 Flash Preview | Model | `gemini-3-flash-preview` |
| Gemini 2.5 Flash-lite | Model | `gemini-2.5-flash-lite` |
| Gemini 3 Pro Image | Model | `gemini-3-pro-image` |
| Gemini 3.1 Flash Image | Model | `gemini-3.1-flash-image` |
| Gemini 3.1 Flash TTS Preview | Model | `gemini-3.1-flash-tts-preview` |
| Gemma 4 31B IT | Model | `gemma-4-31b-it` |
| Gemma 4 26B MoE IT | Model | `gemma-4-26b-a4b-it` |
| Lyria 3.5 | Model | `lyria-3.5` |
| Lyria 3 Clip Preview | Model | `lyria-3-clip-preview` |
| Lyria 3 Pro Preview | Model | `lyria-3-pro-preview` |
| Deep Research Preview | Agent | `deep-research-preview-04-2026` |
| Deep Research Preview | Agent | `deep-research-max-preview-04-2026` |
| Antigravity Preview | Agent | `antigravity-preview-09-2026` |

## SDKs

Use the latest Google GenAI SDKs.
"""

OFFICIAL_MODELS = {
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.1-pro-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash-lite",
    "gemini-3-pro-image",
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-tts-preview",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
    "lyria-3.5",
    "lyria-3-clip-preview",
    "lyria-3-pro-preview",
}


def test_parse_interactions_api_models_reads_models_not_agents() -> None:
    assert _update_google.parse_interactions_api_models(INTERACTIONS_MARKDOWN) == (
        OFFICIAL_MODELS
    )


def test_parse_interactions_api_models_fails_closed() -> None:
    with pytest.raises(ValueError, match="Supported models"):
        _update_google.parse_interactions_api_models("# Interactions\n\nNo table.\n")
    with pytest.raises(ValueError, match="no supported models"):
        _update_google.parse_interactions_api_models(
            "## Supported models & agents\n\n| Model Name | Type | Model ID |\n"
        )


def test_fetch_interactions_api_models_uses_the_docs_page() -> None:
    page_html = (
        "<html><body><noscript><pre>"
        + INTERACTIONS_MARKDOWN.replace("<", "&lt;")
        + "</pre></noscript></body></html>"
    )
    seen = []

    def fetcher(url: str) -> str:
        seen.append(url)
        return page_html

    assert _update_google.fetch_interactions_api_models(fetcher) == OFFICIAL_MODELS
    assert seen == [_update_google.INTERACTIONS_API_SOURCE]


def test_apply_google_interactions_api_uses_the_given_set() -> None:
    supported = _update_google.parse_interactions_api_models(INTERACTIONS_MARKDOWN)
    rows = [{"model_id": "gemini-4-carbon"}, {"model_id": "gemini-4-argon"}]
    for row in rows:
        _update_google.apply_google_interactions_api(row, supported)
    assert [row["supports_interactions_api"] for row in rows] == [True, False]
