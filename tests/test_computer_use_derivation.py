"""Computer Use model lists must derive from the official pages.

The Anthropic lists come from the Computer Use tool page (Availability
table, Earlier tool versions table, retirement note); the Google lists
come from the guide's Model versions list and the deprecations page.
Nothing is hand-copied in the shared metadata module anymore.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import _computer_use_metadata as metadata

ANTHROPIC_PAGE = """
## Availability

| Status | Cloud platforms | Models |
| --- | --- | --- |
| Available | Claude API, [Claude Models on Google Cloud (Google managed)](https://example.com) | [Claude Fable 5.2](https://platform.claude.com/docs/en/models/fable-5-2/overview), [Claude Opus 4.8](https://platform.claude.com/docs/en/models/opus-4-8/overview) |

## Earlier tool versions

| Tool version | Beta header | Use with | Parameters |
| --- | --- | --- | --- |
| `computer_20251124` | `computer-use-2025-11-24` | Claude Fable 5, Claude Opus 4.7, and Claude Opus 4.5 | [API reference](https://example.com) |
| `computer_20250124` | `computer-use-2025-01-24` | Claude Sonnet 4.5, Claude Haiku 4.5, Claude Opus 4.1, Claude Sonnet 4, and Claude Opus 4 | [API reference](https://example.com) |

Claude Opus 4.1, Claude Sonnet 4, and Claude Opus 4 are retired on [Anthropic-operated platforms](https://example.com).
"""

GOOGLE_GUIDE = """
## Model versions  {% id="model-versions" %}

You can use Computer Use with the following models:

* [**Gemini 4 Carbon**](/docs/models/gemini-4-carbon) (`gemini-4-carbon`): Our most capable model.
* [**Gemini 3.8 Flash**](/docs/models/gemini-3.8-flash) (`gemini-3.8-flash`): Previous generation.

## What's next  {% id="whats-next" %}
"""

GOOGLE_DEPRECATIONS = """
{% table %}
* Model
* Release date
* Shutdown date
* Recommended replacement
---
* `gemini-2.5-computer-use-preview-10-2025`
* October 7, 2025
* July 28, 2026
* `gemini-3.8-flash`
---
* `gemini-2.5-pro`
* June 17, 2025
* December 1, 2026
* `gemini-3.8-flash`
{% /table %}
"""


def test_parse_anthropic_lists_from_page_structure():
    derived = metadata.parse_anthropic_computer_use_models(ANTHROPIC_PAGE)
    assert derived["toolset"] == frozenset({"claude-fable-5-2", "claude-opus-4-8"})
    assert derived["20251124"] == frozenset(
        {"claude-fable-5", "claude-opus-4-7", "claude-opus-4-5"}
    )
    assert derived["20250124"] == frozenset(
        {
            "claude-sonnet-4-5",
            "claude-haiku-4-5",
            "claude-opus-4-1",
            "claude-sonnet-4",
            "claude-opus-4",
        }
    )
    # Retired models drop out of the current subset.
    assert derived["20250124_current"] == frozenset(
        {"claude-sonnet-4-5", "claude-haiku-4-5"}
    )


def test_parse_anthropic_fails_closed():
    with pytest.raises(ValueError):
        metadata.parse_anthropic_computer_use_models("no tables here")
    with pytest.raises(ValueError):
        metadata.parse_anthropic_computer_use_models(
            ANTHROPIC_PAGE.replace("are retired on", "were retired on")
        )


def test_anthropic_lookup_requires_registration():
    metadata.register_computer_use_models(anthropic=None)
    # Registration state is module-global; a fresh import state is
    # simulated by clearing it through the private hook below.
    metadata._REGISTERED_ANTHROPIC_MODELS = None
    with pytest.raises(RuntimeError):
        metadata.anthropic_computer_use_capability("claude-opus-4-8", "anthropic")


def test_parse_google_models_and_shutdowns():
    assert metadata.parse_google_computer_use_models(GOOGLE_GUIDE) == frozenset(
        {"gemini-4-carbon", "gemini-3.8-flash"}
    )
    assert metadata.parse_google_computer_use_shutdowns(GOOGLE_DEPRECATIONS) == {
        "gemini-2.5-computer-use-preview-10-2025": "2026-07-28"
    }
    with pytest.raises(ValueError):
        metadata.parse_google_computer_use_models("## Model versions\n\nnone")
    with pytest.raises(ValueError):
        metadata.parse_google_computer_use_shutdowns("no rows")


def test_google_catalog_follows_the_current_guide():
    catalog = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "google.json").read_text(encoding="utf-8")
    )
    by_id = {row["model_id"]: row for row in catalog["models"]}
    # Newly listed by the guide.
    for model_id in ("gemini-4-carbon", "gemini-4-argon", "gemini-4-neon"):
        assert by_id[model_id]["computer_use"]["supported"] is True
    # No longer listed by the guide.
    for model_id in ("gemini-3.7-flash", "gemini-3.5-flash"):
        assert "computer_use" not in by_id[model_id]


def test_google_reconcile_clears_stale_guide_blocks_for_any_generation():
    import _update_google

    guide_url = (
        "https://ai.google.dev/gemini-api/docs/generate-content/computer-use"
    )
    previous_models = metadata._REGISTERED_GOOGLE_MODELS
    previous_shutdowns = metadata._REGISTERED_GOOGLE_SHUTDOWNS
    metadata.register_computer_use_models(
        google=frozenset({"gemini-3.8-flash"}), google_shutdowns={}
    )
    try:
        stale = {
            "model_id": "gemini-4-carbon",
            "computer_use": {"supported": True, "source_url": guide_url},
        }
        custom = {
            "model_id": "gemini-4-custom",
            "computer_use": {
                "supported": True,
                "source_url": "https://example.com/custom",
            },
        }
        listed = {"model_id": "gemini-3.8-flash"}
        _update_google.reconcile_computer_use([stale, custom, listed])
    finally:
        metadata._REGISTERED_GOOGLE_MODELS = previous_models
        metadata._REGISTERED_GOOGLE_SHUTDOWNS = previous_shutdowns
    # Dropped from the guide: the guide-sourced block is removed even
    # though the model is not a gemini-3 id.
    assert "computer_use" not in stale
    # A block sourced from anywhere else is a custom record and stays.
    assert custom["computer_use"]["supported"] is True
    # Still listed: the capability is (re)applied.
    assert listed["computer_use"]["supported"] is True
