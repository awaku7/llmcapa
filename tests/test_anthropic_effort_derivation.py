"""Deriving Claude reasoning effort values from the official Effort page.

The Effort page (https://platform.claude.com/docs/en/build-with-claude/effort)
enumerates the models that support effort in its Availability section and
names the models that additionally support the `xhigh` and `max` levels in
its effort-levels table. The anthropic updater derives the catalog values
from that page instead of maintaining them by hand.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import _update_anthropic

ALL_LEVELS = ["low", "medium", "high", "xhigh", "max"]

EFFORT_PAGE = """
### Effort levels

| Level | Description | Typical use case |
| ----- | ----- | ----- |
| `max` | Absolute maximum capability. Available on Claude Fable 5, Claude Opus 4.8, Claude Opus 4.6, and Claude Sonnet 4.6. | Deepest reasoning |
| `xhigh` | Extended capability. Available on Claude Fable 5 and Claude Opus 4.8. | Long-running tasks |
| `high` | The default on every model that supports effort. | Complex reasoning |
| `medium` | Balanced approach with moderate token savings. | Agentic tasks |
| `low` | Most efficient. | Simpler tasks |

## Availability

### API support

#### Messages API

| Status | Cloud platforms | Models |
| ----- | ----- | ----- |
| Available | All supported platforms | [Claude Fable 5](https://platform.claude.com/docs/en/models/fable-5/overview), [Claude Opus 4.8](https://platform.claude.com/docs/en/models/opus-4-8/overview), [Claude Opus 4.6](https://platform.claude.com/docs/en/models/opus-4-6/overview), [Claude Sonnet 4.6](https://platform.claude.com/docs/en/models/sonnet-4-6/overview), [Claude Opus 4.5](https://platform.claude.com/docs/en/models/opus-4-5/overview) |
"""


def test_parse_effort_support_derives_values_per_model():
    support = _update_anthropic.parse_effort_support(EFFORT_PAGE)
    assert support == {
        "claude-fable-5": ALL_LEVELS,
        "claude-opus-4-8": ALL_LEVELS,
        "claude-opus-4-6": ["low", "medium", "high", "max"],
        "claude-sonnet-4-6": ["low", "medium", "high", "max"],
        "claude-opus-4-5": ["low", "medium", "high"],
    }


def test_parse_effort_support_handles_current_api_tables_and_prose():
    page = """
| Level | Description | Typical use case |
| ----- | ----- | ----- |
| `max` | Available on most models. | Deepest reasoning |
| `xhigh` | Available on most models. | Long-running tasks |
| `high` | Default. | Complex reasoning |
| `medium` | Balanced. | Agentic tasks |
| `low` | Efficient. | Simpler tasks |

## Availability

#### Claude API

| API | Status | Models |
| ----- | ----- | ----- |
| [Messages API](https://example.com) | Available | [Claude Fable 5.2](https://example.com), Claude Mythos Preview, [Claude Opus 4.8](https://example.com), [Claude Opus 4.7](https://example.com), [Claude Opus 4.6](https://example.com), [Claude Sonnet 4.6](https://example.com) |

#### Amazon Bedrock

| API | Status | Models |

Claude 4.7 and later models support both levels. The only other models that support `max` are Claude Mythos Preview, Claude Opus 4.6, and Claude Sonnet 4.6. They don’t support `xhigh`.
"""

    support = _update_anthropic.parse_effort_support(page)

    assert support["claude-fable-5-2"] == ALL_LEVELS
    assert support["claude-opus-4-8"] == ALL_LEVELS
    assert support["claude-opus-4-7"] == ALL_LEVELS
    assert support["claude-opus-4-6"] == ["low", "medium", "high", "max"]
    assert support["claude-sonnet-4-6"] == ["low", "medium", "high", "max"]
    assert support["claude-mythos-preview"] == ["low", "medium", "high", "max"]


def test_parse_effort_support_fails_closed_without_levels_table():
    with pytest.raises(ValueError):
        _update_anthropic.parse_effort_support("## Availability\n")


def test_parse_effort_support_fails_closed_without_availability_row():
    page = EFFORT_PAGE.replace("All supported platforms", "Some platforms")
    with pytest.raises(ValueError):
        _update_anthropic.parse_effort_support(page)


def test_parse_effort_support_fails_closed_on_unlisted_max_model():
    page = EFFORT_PAGE.replace(
        "Available on Claude Fable 5, Claude Opus 4.8",
        "Available on Claude Fable 5, Claude Opus 9.9, Claude Opus 4.8",
    )
    with pytest.raises(ValueError):
        _update_anthropic.parse_effort_support(page)


def test_apply_effort_support_replaces_stale_values_and_syncs_control():
    support = _update_anthropic.parse_effort_support(EFFORT_PAGE)
    model = {
        "model_id": "claude-fable-5",
        "supports_reasoning_effort": True,
        "reasoning_effort_values": ["adaptive"],
        "thinking_control": {
            "kind": "effort",
            "parameter": "output_config.effort",
            "values": ["adaptive"],
        },
    }
    _update_anthropic.apply_effort_support(model, support)
    assert model["reasoning_effort_values"] == ALL_LEVELS
    assert model["thinking_control"]["values"] == ALL_LEVELS


def test_apply_effort_support_clears_unsupported_claims():
    support = _update_anthropic.parse_effort_support(EFFORT_PAGE)
    model = {
        "model_id": "claude-sonnet-4-5",
        "supports_reasoning_effort": True,
        "reasoning_effort_values": ["low", "medium", "high"],
    }
    _update_anthropic.apply_effort_support(model, support)
    assert model["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in model


def test_anthropic_catalog_effort_values_use_the_documented_vocabulary():
    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "anthropic.json").read_text(
            encoding="utf-8"
        )
    )
    for model in payload["models"]:
        values = model.get("reasoning_effort_values") or []
        assert set(values) <= set(ALL_LEVELS), model["model_id"]
    fable = next(m for m in payload["models"] if m["model_id"] == "claude-fable-5")
    assert fable["reasoning_effort_values"] == ALL_LEVELS
