"""Moonshot (Kimi) catalog derivation from the official platform.kimi.ai docs.

The updater used to be a fully hand-written catalog. These tests pin the
parsers for the pricing page payload, the model list, and the guides,
plus the invariants of the committed catalog.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import _update_moonshot as updater

PRICING_HTML = """
children:`kimi-k3.1-pro`}),`$2.00 / MTok`,`$10.00 / MTok`,`$0.20 / MTok`,`$2.00 / MTok`,`$4.00 / MTok`]
children:`kimi-k3.1-pro-highspeed`}),`$4.00 / MTok`,`$20.00 / MTok`,`$0.20 / MTok`,`$4.00 / MTok`,`$8.00 / MTok`]
children:`kimi-k3`}),`$3.00 / MTok`,`$15.00 / MTok`,`$0.30 / MTok`,`$3.00 / MTok`,`$6.00 / MTok`]
rows:[[`kimi-k2.7-code`,`$0.95 / MTok`,`$4.00 / MTok`,`$0.19 / MTok`],[`kimi-k2.7-code-highspeed`,`$1.90 / MTok`,`$8.00 / MTok`,`$0.38 / MTok`],[`kimi-k2.6`,`$0.95 / MTok`,`$4.00 / MTok`,`$0.16 / MTok`]]
"""

PRICING_MARKDOWN = """
### K3 Series Models

All K3 series models support a 1,048,576-token context window.

### K2 Series Models

All K2 series models support a 262,144-token context window.
"""

MODELS_MARKDOWN = """
## Multi-modal Model

| Model Name | Description |
| - | - |
| `kimi-k3.1-pro` | The first model of the new K3.1 series and Kimi's most capable flagship to date. |
| `kimi-k3.1-pro-highspeed` | The high-speed variant of Kimi K3.1 Pro — same intelligence, about 2-3x the speed. |
| `kimi-k3` | Kimi's previous-generation flagship. |

## Deprecated Models

| Model Name | Description |
| - | - |
| `kimi-k2.7-code` | No longer available to newly registered users; users registered before November 1 can continue using it. Deprecation expected in late December 2026. |
| `kimi-k2.7-code-highspeed` | No longer available to newly registered users; users registered before November 1 can continue using it. Deprecation expected in late December 2026. |
| `kimi-k2.6` | No longer available to newly registered users; users registered before November 1 can continue using it. Deprecation expected in late December 2026. |
| `kimi-k2.5` | Deprecated |
"""

THINKING_MARKDOWN = """
## Choose the right thinking model

* **`kimi-k3.1-pro`**: the flagship thinking model; reasoning is always on. Configure its reasoning effort with the top-level `reasoning_effort` request field, which supports `"low"` / `"high"` / `"max"` (default `"max"`).
* **`kimi-k3`**: supports a 1M-token context window and follows the same thinking behavior as K3.1 Pro.
"""

VISION_MARKDOWN = """
`kimi-k3.1-pro` and `kimi-k3` support text, image, and video input.
"""


def _build() -> list[dict]:
    return updater.build(
        pricing_html=PRICING_HTML,
        pricing_markdown=PRICING_MARKDOWN,
        models_markdown=MODELS_MARKDOWN,
        thinking_markdown=THINKING_MARKDOWN,
        vision_markdown=VISION_MARKDOWN,
    )


def test_pricing_tables_parse_both_row_shapes():
    prices = updater.parse_pricing_tables(PRICING_HTML)
    assert prices["kimi-k3"] == {
        "series": "k3",
        "input": 3.0,
        "output": 15.0,
        "cached_input": 0.3,
        "cache_write_5m": 3.0,
        "cache_write_1h": 6.0,
    }
    assert prices["kimi-k2.6"]["series"] == "k2"
    assert prices["kimi-k2.6"]["cached_input"] == 0.16
    assert prices["kimi-k2.6"]["cache_write_5m"] is None


def test_pricing_tables_fail_closed():
    with pytest.raises(ValueError):
        updater.parse_pricing_tables("<html>no rows</html>")
    with pytest.raises(ValueError):
        updater.parse_pricing_tables("[`kimi-k9`,`$1.00 / MTok`,`$2.00 / MTok`]")
    conflicting = PRICING_HTML + (
        "[`kimi-k2.6`,`$9.95 / MTok`,`$4.00 / MTok`,`$0.16 / MTok`]"
    )
    with pytest.raises(ValueError):
        updater.parse_pricing_tables(conflicting)


def test_series_contexts_parse():
    assert updater.parse_series_contexts(PRICING_MARKDOWN) == {
        "k3": 1048576,
        "k2": 262144,
    }
    with pytest.raises(ValueError):
        updater.parse_series_contexts("no sentences")


def test_variant_base_resolves_the_full_display_name():
    current, _deprecated = updater.parse_model_list(MODELS_MARKDOWN)
    # "Kimi K3" is a prefix of "Kimi K3.1 Pro" ending at the decimal
    # point; the variant belongs to K3.1 Pro, not to K3.
    assert updater._variant_bases(current) == {
        "kimi-k3.1-pro-highspeed": "kimi-k3.1-pro"
    }


def test_thinking_inheritance_follows_the_named_model():
    # An unrelated model with explicit values listed first must not
    # become the inheritance source: kimi-k3 names K3.1 Pro.
    markdown = (
        "* **`kimi-k9`**: a future model whose `reasoning_effort` field "
        'supports `"low"` only.\n' + THINKING_MARKDOWN
    )
    efforts = updater.parse_thinking_models(markdown)
    assert efforts["kimi-k9"] == ["low"]
    assert efforts["kimi-k3"] == ["low", "high", "max"]


def test_build_derives_the_pricing_table_roster():
    rows = {row["model_id"]: row for row in _build()}
    assert set(rows) == {
        "kimi-k3.1-pro",
        "kimi-k3.1-pro-highspeed",
        "kimi-k3",
        "kimi-k2.7-code",
        "kimi-k2.7-code-highspeed",
        "kimi-k2.6",
    }
    pro = rows["kimi-k3.1-pro"]
    assert pro["display_name"] == "Kimi K3.1 Pro"
    assert pro["context_window"] == 1048576
    assert pro["pricing"] == {
        "input_per_1m": 2.0,
        "output_per_1m": 10.0,
        "currency": "USD",
    }
    assert pro["extra"]["cached_input_per_1m"] == 0.2
    assert pro["extra"]["cache_write_5m_per_1m"] == 2.0
    assert pro["extra"]["cache_write_1h_per_1m"] == 4.0
    assert pro["reasoning_effort_values"] == ["low", "high", "max"]
    assert pro["input_modalities"] == ["text", "image", "video"]

    # The high-speed variant inherits effort and vision from K3.1 Pro.
    highspeed = rows["kimi-k3.1-pro-highspeed"]
    assert highspeed["reasoning_effort_values"] == ["low", "high", "max"]
    assert highspeed["supports_vision"] is True

    # K2 rows keep their prices, gain the official deprecation note, and
    # no longer claim documented effort values or vision support.
    code = rows["kimi-k2.7-code"]
    assert code["context_window"] == 262144
    assert code["pricing"]["input_per_1m"] == 0.95
    assert "late December 2026" in code["extra"]["deprecation_note"]
    assert code["deprecated"] is False
    assert code["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in code
    assert code["input_modalities"] == ["text"]


def test_pricing_table_is_authoritative_for_model_roster():
    pricing = PRICING_HTML + (
        "[`kimi-k3.2-flash`,`$1.00 / MTok`,`$4.00 / MTok`,`$0.10 / MTok`]"
    )
    rows = {
        row["model_id"]: row
        for row in updater.build(
            pricing_html=pricing,
            pricing_markdown=PRICING_MARKDOWN,
            models_markdown=MODELS_MARKDOWN,
            thinking_markdown=THINKING_MARKDOWN,
            vision_markdown=VISION_MARKDOWN,
        )
    }
    assert "kimi-k3.2-flash" in rows
    assert rows["kimi-k3.2-flash"]["pricing"]["input_per_1m"] == 1.0


def test_priced_model_missing_from_model_list_is_kept():
    models = MODELS_MARKDOWN.replace("`kimi-k2.6`", "`kimi-k2.6-x`")
    rows = {
        row["model_id"]: row
        for row in updater.build(
            pricing_html=PRICING_HTML,
            pricing_markdown=PRICING_MARKDOWN,
            models_markdown=models,
            thinking_markdown=THINKING_MARKDOWN,
            vision_markdown=VISION_MARKDOWN,
        )
    }
    assert "kimi-k2.6" in rows
    assert rows["kimi-k2.6"]["pricing"]["input_per_1m"] == 0.95


def test_catalog_matches_the_derivation_shape():
    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "moonshot.json").read_text(
            encoding="utf-8"
        )
    )
    rows = {row["model_id"]: row for row in payload["models"]}
    assert set(rows) == {
        "kimi-k3.1-pro",
        "kimi-k3.1-pro-highspeed",
        "kimi-k3",
        "kimi-k3.2-flash",
        "kimi-k2.7-code",
        "kimi-k2.7-code-highspeed",
        "kimi-k2.6",
    }
    assert rows["kimi-k3"]["pricing"]["input_per_1m"] == 3.0
    assert rows["kimi-k3.2-flash"]["pricing"]["input_per_1m"] == 0.3
    assert rows["kimi-k3.1-pro"]["reasoning_effort_values"] == [
        "low",
        "high",
        "max",
    ]
    assert "deprecation_note" in rows["kimi-k2.6"]["extra"]


def test_catalog_contexts_agree_with_metadata_overrides():
    sys.path.insert(0, str(ROOT / "scripts"))
    import _metadata_loader

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "moonshot.json").read_text(
            encoding="utf-8"
        )
    )
    for row in payload["models"]:
        override = _metadata_loader.context_window_override("moonshot", row["model_id"])
        if override:
            assert row["context_window"] == override["context_window"]
