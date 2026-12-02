"""Tests for the MiniMax docs scraper and catalog updater.

The parsers run on small fixtures shaped like the live Mintlify pages;
build_models is exercised with in-memory scrape results, so nothing here
touches the network.
"""

from __future__ import annotations

import _scrape_minimax
import _update_minimax

ANTHROPIC_MD = """
# Anthropic SDK

## Supported Models

| Model Name | Context Window | Description |
| :- | :- | :- |
| MiniMax-M3.1-Flash | 1,000,000 | **Frontier multimodal coding model with 1M context window and tunable thinking depth** |
| MiniMax-M3 | 1,000,000 | **Frontier multimodal coding model with 1M context window** |

## Compatibility

| Parameter | Support Status | Description |
| :- | :- | :- |
| `output_config.effort` | Fully Supported | Tunes thinking depth for `MiniMax-M3.1-Flash`. Accepts `low`, `medium`, `high`, `xhigh`, and `max`; defaults to `max` when omitted. |

### Thinking Control

| Model | `thinking` omitted | `{"type": "adaptive"}` | `{"type": "disabled"}` |
| :- | :- | :- | :- |
| `MiniMax-M3.1-Flash` | Thinking on | Thinking on | **Returns `400`** |
| `MiniMax-M3` | Thinking off | Thinking on | Thinking stays off |

### Messages Field Support

| Field Type | Support Status | Description |
| :- | :- | :- |
| `type="text"` | Fully supported | Text messages |
| `type="image"` | M3.1-Flash / M3 only | Image input via URL or base64 |
| `type="video"` | M3.1-Flash / M3 only | Video input via URL |
| `type="tool_use"` | Fully supported | Tool calls |
"""

CHAT_MD = """
        max_completion_tokens:

          type: integer

          description: >-

            Specifies the upper limit for generated content length, in tokens.

            For MiniMax-M3.1-Flash and MiniMax-M3 the recommended value is

            131072 (128K) and the maximum is 524288 (512K). If generation stops
"""

ROSTER_MD = """
### Language

| [MiniMax-M3](https://platform.minimax.io/docs/api-reference/text-anthropic-api.md) | Frontier model |

### Audio

| **Models** | **Description** |
| :- | :- |
| [speech-2.8-hd](https://platform.minimax.io/docs/api-reference/speech-t2a-http.md) | Ultra-realistic quality |
| [speech-2.6-hd](https://platform.minimax.io/docs/api-reference/speech-t2a-http.md) | Ultimate Similarity |

> [accordion] Legacy Models
>
> | [speech-02-hd](https://platform.minimax.io/docs/api-reference/speech-t2a-http.md) | Stronger replication |

### Image

| **Models** | **Description** |
| :- | :- |
| [image-01-live](https://platform.minimax.io/docs/api-reference/image-generation-i2i.md) | • Image-to-Image |

### Music

| **Models** | **Description** |
| :- | :- |
| [music-cover](https://platform.minimax.io/docs/api-reference/music-generation) | • Generate cover versions from reference audio |
| [music-2.0](https://platform.minimax.io/docs/api-reference/music-generation) | • Text to Music |
"""

PRICING_MD = """
## LLM

| **Model** | **Input** $ / M tokens | **Output** $ / M tokens |
| :- | :-: | :-: |
| **MiniMax-M3** ≤ 512k input tokens Permanent 50% off | ~~$0.60~~ $0.30 | ~~$2.40~~ $1.20 |

## Video

| **Model / API** | **Input Price** per M tokens | **Output Price** per M tokens |
| :- | -: | -: |
| MiniMax-H3-Context-IR | $0.90 | $3.60 |
"""


def test_parse_minimax_text_specs() -> None:
    specs = _scrape_minimax.parse_minimax_text_specs(ANTHROPIC_MD, CHAT_MD)
    assert specs["MiniMax-M3"] == {
        "context_window": 1000000,
        "input_modalities": ["text", "image", "video"],
        "supports_function_calling": True,
        "supports_reasoning": True,
        "max_output_tokens": 524288,
    }
    flash = specs["MiniMax-M3.1-Flash"]
    assert flash["context_window"] == 1000000
    assert flash["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert flash["max_output_tokens"] == 524288


def test_parse_minimax_roster() -> None:
    roster = _scrape_minimax.parse_minimax_roster(ROSTER_MD)
    assert roster == {
        "speech-2.8-hd": {"category": "audio", "input_modalities": ["text"]},
        "speech-2.6-hd": {"category": "audio", "input_modalities": ["text"]},
        "speech-02-hd": {"category": "audio", "input_modalities": ["text"]},
        "image-01-live": {
            "category": "image",
            "input_modalities": ["text", "image"],
        },
        "music-cover": {
            "category": "music",
            "input_modalities": ["text", "audio"],
        },
        "music-2.0": {"category": "music", "input_modalities": ["text"]},
    }


def test_collect_text_prices_scoped_to_llm_section() -> None:
    result: dict = {}
    for cells in _scrape_minimax._table_rows(
        _scrape_minimax._section(PRICING_MD, "LLM")
    ):
        _scrape_minimax._collect_text(cells, result)
    assert result == {"MiniMax-M3": {"input": 0.3, "output": 1.2}}


def test_build_models_derives_and_preserves() -> None:
    m3 = _update_minimax._base_record("MiniMax-M3")
    m3["extra"] = {"keep": 1}
    legacy = _update_minimax._base_record("Hailuo-2.3")
    legacy["output_modalities"] = ["video"]
    legacy["supports_chat_completion"] = False
    legacy["extra"] = {"source": "legacy"}
    speech = _update_minimax._base_record("speech-2.8-hd")
    speech["output_modalities"] = ["audio"]
    speech["supports_chat_completion"] = False
    speech["extra"] = {"price_per_1m_chars": 90.0}

    specs = _scrape_minimax.parse_minimax_text_specs(ANTHROPIC_MD, CHAT_MD)
    prices = {
        "MiniMax-M3": {"input": 0.3, "output": 1.2},
        "speech-2.8-hd": {"specialty_price": 100.0},
    }
    roster = {"speech-2.8-hd": "audio", "speech-2.6-hd": "audio"}
    rows = {
        row["model_id"]: row
        for row in _update_minimax.build_models(
            specs=specs,
            prices=prices,
            roster=roster,
            existing=[m3, legacy, speech],
        )
    }

    # Documented model: derived fields applied, curated extra preserved.
    assert rows["MiniMax-M3"]["context_window"] == 1000000
    assert rows["MiniMax-M3"]["max_output_tokens"] == 524288
    assert rows["MiniMax-M3"]["supports_anthropic_api"] is True
    assert rows["MiniMax-M3"]["pricing"] == {
        "input_per_1m": 0.3,
        "output_per_1m": 1.2,
        "currency": "USD",
    }
    assert rows["MiniMax-M3"]["extra"] == {"keep": 1}

    # New documented model added with its effort values.
    flash = rows["MiniMax-M3.1-Flash"]
    assert flash["supports_reasoning_effort"] is True
    assert flash["reasoning_effort_values"][0] == "low"

    # Undocumented model carried over unchanged.
    assert rows["Hailuo-2.3"]["extra"] == {"source": "legacy"}
    assert rows["Hailuo-2.3"]["pricing"] is None

    # Specialty price refreshed; roster-only model gets a first record.
    assert rows["speech-2.8-hd"]["extra"]["price_per_1m_chars"] == 100.0
    assert rows["speech-2.6-hd"]["output_modalities"] == ["audio"]
    assert rows["speech-2.6-hd"]["supports_chat_completion"] is False


def test_build_models_applies_roster_input_modalities() -> None:
    roster = _scrape_minimax.parse_minimax_roster(ROSTER_MD)

    # New roster records carry the derived input modalities, so
    # supports('image_input') / supports('audio_input') match the docs.
    rows = {
        row["model_id"]: row
        for row in _update_minimax.build_models(roster=roster, existing=[])
    }
    assert rows["image-01-live"]["input_modalities"] == ["text", "image"]
    assert rows["music-cover"]["input_modalities"] == ["text", "audio"]
    assert rows["speech-2.6-hd"]["input_modalities"] == ["text"]

    # The vision flag is synchronized with the input modalities, so
    # supports('vision') agrees with supports('image_input').
    assert rows["image-01-live"]["supports_vision"] is True
    assert rows["music-cover"]["supports_vision"] is False
    assert rows["speech-2.6-hd"]["supports_vision"] is False

    # An already catalogued record with text-only input is corrected
    # the same way on the next rebuild.
    existing = _update_minimax._base_record("image-01-live")
    existing["output_modalities"] = ["image"]
    existing["supports_chat_completion"] = False
    rebuilt = _update_minimax.build_models(roster=roster, existing=[existing])
    assert rebuilt[0]["input_modalities"] == ["text", "image"]
    assert rebuilt[0]["supports_vision"] is True


def test_build_models_prices_specialty_record_created_without_price() -> None:
    # First build: the roster lists the model but pricing does not, so
    # its record is created with no price key in extra.
    first = _update_minimax.build_models(roster={"speech-2.6-hd": "audio"}, existing=[])
    assert "price_per_1m_chars" not in first[0]["extra"]

    # Second build: a later fetch lists the price, and it must land on
    # the existing record even though the price key was never stored.
    second = _update_minimax.build_models(
        prices={"speech-2.6-hd": {"specialty_price": 100.0}},
        roster={"speech-2.6-hd": "audio"},
        existing=first,
    )
    assert second[0]["extra"]["price_per_1m_chars"] == 100.0
