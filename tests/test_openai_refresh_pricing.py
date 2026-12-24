"""Guard against OpenAI official-pricing table column reordering and omissions."""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _update_openai as updater


def test_detail_reads_shutdown_status_and_snapshot_aliases(monkeypatch):
    pages = {
        "/api/docs/models/gpt-4o.md": """# GPT-4o
Status: Deprecated
Model ID: `gpt-4o`
Default snapshot: `gpt-4o-2024-08-06`
Input modalities: text, image
Output modalities: text
128,000 context window
16,384 max output tokens
## Snapshots
- `gpt-4o-2024-11-20` — Deprecated
- `gpt-4o-2024-08-06` — Deprecated
- `gpt-4o-2024-05-13` — Shut down
""",
        "/api/docs/models/computer-use-preview.md": """# Computer Use Preview
Status: Shut down
Model ID: `computer-use-preview`
## Snapshots
- `computer-use-preview-2025-03-11` — Shut down
""",
    }
    monkeypatch.setattr(
        updater,
        "fetch",
        lambda url: pages[url.removeprefix(updater.BASE)],
    )

    gpt4o = updater.detail("/api/docs/models/gpt-4o.md")
    computer_use = updater.detail("/api/docs/models/computer-use-preview.md")

    assert gpt4o["deprecated"] is True
    assert gpt4o["aliases"] == [
        "gpt-4o-2024-11-20",
        "gpt-4o-2024-08-06",
        "gpt-4o-2024-05-13",
    ]
    assert computer_use["deprecated"] is True


def test_prices_are_read_by_header_not_by_column_position():
    text = """| Model | Input | Cached input | Output |
| --- | --- | --- | --- |
| gpt-4o | $2.50 | $1.25 | $10.00 |
| gpt-mini | $0.25 | $0.10 | $2.00 |

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-sol | $4.00 | $20.00 | $1.00 |
"""
    assert updater.prices(text) == {
        "gpt-4o": (2.5, 10.0),
        "gpt-mini": (0.25, 2.0),
        "gpt-sol": (4.0, 20.0),
    }
    assert updater.parse_pricing_table(text)["gpt-sol"]["cached_input_per_1m"] == 1


SPECIALIZED_MARKDOWN = """Specialized models

Standard

### Grouped Pricing Table data

| Category | Model | Input | Output | Cached input | 30m write | 12h write |
| --- | --- | --- | --- | --- | --- | --- |
| Cyber - Trusted Access: [Daybreak](https://openai.com/daybreak/) | gpt-6-cyber (short context) | $20.00 | $100.00 | $2.00 | $25.00 | $50.00 |
| Cyber - Trusted Access: [Daybreak](https://openai.com/daybreak/) | gpt-6-cyber (long context) | $40.00 | $150.00 | $4.00 | $50.00 | $100.00 |
| Life Sciences - Trusted Access: [Rosalind](https://help.openai.com/en/articles/20001193-gpt-rosalind-for-life-sciences-research) | gpt-rosalind-research (short context) | $5.00 | $25.00 | $0.50 | - | - |
| Life Sciences - Trusted Access: [Rosalind](https://help.openai.com/en/articles/20001193-gpt-rosalind-for-life-sciences-research) | gpt-rosalind-research (long context) | - | - | - | - | - |
| Healthcare model configurations | gpt-6-luna-healthcare (short context) | $0.10 | $0.50 | $0.01 | $0.125 | $0.25 |
| Healthcare model configurations | gpt-6-luna-healthcare (long context) | $0.20 | $0.75 | $0.02 | $0.25 | $0.50 |

Fast

### Grouped Pricing Table data

| Category | Model | Input | Output | Cached input |
| --- | --- | --- | --- | --- |
| Healthcare model configurations | gpt-6-luna-healthcare (short context) | $0.20 | $1.00 | $0.02 |

<a id="built-in-tools"></a>
"""


def test_specialized_models_come_from_the_standard_grouped_table():
    entries = {
        model["model_id"]: model
        for model in updater.parse_specialized_models(SPECIALIZED_MARKDOWN)
    }
    assert set(entries) == {
        "gpt-6-cyber",
        "gpt-rosalind-research",
        "gpt-6-luna-healthcare",
    }
    cyber = entries["gpt-6-cyber"]
    assert cyber["input_per_1m"] == 20.0
    assert cyber["output_per_1m"] == 100.0
    assert cyber["cached_input_per_1m"] == 2.0
    assert cyber["long_input_per_1m"] == 40.0
    assert cyber["long_output_per_1m"] == 150.0
    assert cyber["long_cached_input_per_1m"] == 4.0
    assert cyber["required_approval"] is True
    assert cyber["access_program_url"] == "https://openai.com/daybreak/"
    research = entries["gpt-rosalind-research"]
    assert research["input_per_1m"] == 5.0
    assert research["output_per_1m"] == 25.0
    assert research["cached_input_per_1m"] == 0.5
    assert "long_input_per_1m" not in research
    assert research["required_approval"] is True
    healthcare = entries["gpt-6-luna-healthcare"]
    # Standard rates, not the Fast tab's premium rates.
    assert healthcare["input_per_1m"] == 0.1
    assert healthcare["output_per_1m"] == 0.5
    assert healthcare["required_approval"] is False


def test_specialized_entry_keeps_long_context_rates():
    entries = {
        model["model_id"]: model
        for model in updater.parse_specialized_models(SPECIALIZED_MARKDOWN)
    }
    healthcare = updater.specialized_catalog_entry(entries["gpt-6-luna-healthcare"])
    assert healthcare["pricing"] == {
        "input_per_1m": 0.1,
        "output_per_1m": 0.5,
        "currency": "USD",
        "long_input_per_1m": 0.2,
        "long_output_per_1m": 0.75,
        "prompt_length_threshold_tokens": 272000,
    }
    assert healthcare["extra"]["long_cached_input_per_1m"] == 0.02
    # Rows whose long rates are "-" keep short-only pricing.
    research = updater.specialized_catalog_entry(entries["gpt-rosalind-research"])
    assert "long_input_per_1m" not in research["pricing"]
    assert "long_cached_input_per_1m" not in research["extra"]


def test_specialized_entry_inherits_unknown_capabilities_from_longest_base_prefix():
    base = {
        "provider": "openai",
        "model_id": "gpt-6.3-astra",
        "context_window": 1_050_000,
        "max_output_tokens": 128_000,
        "input_modalities": ["text", "image", "audio"],
        "output_modalities": ["text"],
        "supports_vision": True,
        "supports_function_calling": True,
        "supports_responses_api": True,
        "supports_reasoning": True,
        "supports_chat_completion": True,
        "supports_tool_search": True,
        "pricing": {"input_per_1m": 10.0, "output_per_1m": 50.0},
        "extra": {"source": "https://example.test/gpt-6.3-astra"},
    }
    more_general_base = {
        "provider": "openai",
        "model_id": "gpt-6.3",
        "input_modalities": ["text"],
        "output_modalities": ["text"],
    }
    model = {
        "model_id": "gpt-6.3-astra-healthcare",
        "input_per_1m": 8.0,
        "output_per_1m": 40.0,
        "long_input_per_1m": 16.0,
        "long_output_per_1m": 60.0,
        "category": "Healthcare model configurations",
        "required_approval": False,
        "access_program_url": None,
        "cached_input_per_1m": 0.4,
    }
    previous = {
        "provider": "openai",
        "model_id": model["model_id"],
        "context_window": 0,
        "max_output_tokens": 0,
        # This was the updater's old placeholder, not verified model metadata.
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "supports_vision": None,
        "supports_function_calling": None,
        "supports_responses_api": None,
        # An explicitly known value on the derived record must win.
        "supports_chat_completion": False,
        "extra": {"spec_status": "pricing_only"},
    }

    result = updater.specialized_catalog_entry(
        model,
        previous,
        base_models={
            "gpt-6.3": more_general_base,
            "gpt-6.3-astra": base,
        },
    )

    assert result["model_id"] == model["model_id"]
    assert result["input_modalities"] == ["text", "image", "audio"]
    assert result["output_modalities"] == ["text"]
    assert result["context_window"] == 1_050_000
    assert result["max_output_tokens"] == 128_000
    assert result["supports_vision"] is True
    assert result["supports_function_calling"] is True
    assert result["supports_responses_api"] is True
    assert result["supports_chat_completion"] is False
    assert result["pricing"]["input_per_1m"] == 8.0
    assert result["pricing"]["output_per_1m"] == 40.0
    assert (
        result["extra"]["capability_inheritance"]["base_model"]
        == "gpt-6.3-astra"
    )
    assert "input_modalities" in result["extra"]["capability_inheritance"]["fields"]
    assert "pricing" not in result["extra"]["capability_inheritance"]["fields"]


def test_openai_refresh_uses_updated_base_for_pricing_only_derived_models(
    tmp_path, monkeypatch
):
    catalog = tmp_path / "openai.json"
    catalog.write_text('{"models": []}\n', encoding="utf-8")
    index = "- [GPT-6.3 Astra](/api/docs/models/gpt-6.3-astra.md)\n"
    pricing = """Specialized models
Standard
| Category | Model | Input | Output |
| --- | --- | --- | --- |
| Healthcare model configurations | gpt-6.3-astra-healthcare | $8.00 | $40.00 |
<a id="built-in-tools"></a>
"""
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    monkeypatch.setattr(updater, "DATA", catalog)
    monkeypatch.setattr(
        updater,
        "fetch",
        lambda url: index if url == updater.MODELS_URL else pricing,
    )
    monkeypatch.setattr(
        updater,
        "detail",
        lambda _path: {
            "provider": "openai",
            "model_id": "gpt-6.3-astra",
            "context_window": 1_050_000,
            "max_output_tokens": 128_000,
            "input_modalities": ["text", "image", "audio"],
            "output_modalities": ["text"],
            "supports_vision": True,
            "supports_function_calling": True,
            "supports_responses_api": True,
            "extra": {"source": "https://example.test/gpt-6.3-astra"},
        },
    )

    updater.main()

    models = {
        model["model_id"]: model
        for model in json.loads(catalog.read_text(encoding="utf-8"))["models"]
    }
    derived = models["gpt-6.3-astra-healthcare"]
    assert derived["input_modalities"] == ["text", "image", "audio"]
    assert derived["supports_vision"] is True
    assert derived["context_window"] == 1_050_000
    assert derived["pricing"]["input_per_1m"] == 8.0
    assert derived["pricing"]["output_per_1m"] == 40.0
    assert (
        derived["extra"]["capability_inheritance"]["base_model"]
        == "gpt-6.3-astra"
    )


def test_specialized_pricing_fills_models_with_pages(tmp_path, monkeypatch):
    catalog = tmp_path / "openai.json"
    catalog.write_text('{"models": []}\n', encoding="utf-8")
    monkeypatch.setattr(updater, "DATA", catalog)
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    index = "- [GPT-6 Cyber](/api/docs/models/gpt-6-cyber.md)\n"
    monkeypatch.setattr(
        updater,
        "fetch",
        lambda url: index if url == updater.MODELS_URL else SPECIALIZED_MARKDOWN,
    )
    monkeypatch.setattr(
        updater,
        "detail",
        lambda path: {"model_id": "gpt-6-cyber", "extra": {}},
    )
    updater.main()
    models = json.loads(catalog.read_text(encoding="utf-8"))["models"]
    cyber = next(m for m in models if m["model_id"] == "gpt-6-cyber")
    assert cyber["pricing"] == {
        "input_per_1m": 20.0,
        "output_per_1m": 100.0,
        "currency": "USD",
        "long_input_per_1m": 40.0,
        "long_output_per_1m": 150.0,
        "prompt_length_threshold_tokens": 272000,
    }
    assert cyber["extra"]["cached_input_per_1m"] == 2.0
    assert cyber["extra"]["long_cached_input_per_1m"] == 4.0
    # The page-backed record is not duplicated as a pricing-only record.
    assert [m["model_id"] for m in models].count("gpt-6-cyber") == 1


def test_missing_price_table_does_not_erase_known_rate(tmp_path, monkeypatch):
    path = tmp_path / "openai.json"
    path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-4o",
                        "pricing": {
                            "input_per_1m": 2.5,
                            "output_per_1m": 10.0,
                            "currency": "USD",
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(updater, "DATA", path)
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    monkeypatch.setattr(
        updater,
        "fetch",
        lambda url: (
            "- [GPT-4o](/api/docs/models/gpt-4o.md)\n"
            if url == updater.MODELS_URL
            else "# Price table temporarily unavailable"
        ),
    )
    monkeypatch.setattr(
        updater,
        "detail",
        lambda _path: {"provider": "openai", "model_id": "gpt-4o", "extra": {}},
    )
    updater.main()
    updated = json.loads(path.read_text(encoding="utf-8"))
    assert updated["models"][0]["pricing"]["input_per_1m"] == 2.5
    assert updated["models"][0]["pricing"]["output_per_1m"] == 10.0


def test_openai_refresh_writes_cached_input_rates_to_existing_and_new_models(
    tmp_path, monkeypatch
):
    catalog = tmp_path / "openai.json"
    catalog.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "openai",
                        "model_id": "gpt-4o",
                        "extra": {"cached_input_per_1m": 1.4},
                        "pricing": {
                            "input_per_1m": 2.5,
                            "output_per_1m": 10.0,
                            "currency": "USD",
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    index = (
        "- [GPT-4o](/api/docs/models/gpt-4o.md)\n"
        "- [GPT-mini](/api/docs/models/gpt-mini.md)\n"
    )
    pricing = (
        "| Model | Input | Output | Cached input |\n"
        "| --- | --- | --- | --- |\n"
        "| gpt-4o | $2.50 | $10.00 | $1.25 |\n"
        "| gpt-mini | $0.25 | $2.00 | $0.10 |\n"
    )
    monkeypatch.setattr(updater, "ROOT", tmp_path)
    monkeypatch.setattr(updater, "DATA", catalog)
    monkeypatch.setattr(
        updater,
        "fetch",
        lambda url: index if url == updater.MODELS_URL else pricing,
    )
    monkeypatch.setattr(
        updater,
        "detail",
        lambda path: {
            "provider": "openai",
            "model_id": path.rsplit("/", 1)[-1].removesuffix(".md"),
            "extra": {},
        },
    )
    updater.main()
    models = {
        model["model_id"]: model
        for model in json.loads(catalog.read_text(encoding="utf-8"))["models"]
    }
    assert models["gpt-4o"]["extra"]["cached_input_per_1m"] == 1.25
    assert models["gpt-mini"]["extra"]["cached_input_per_1m"] == 0.10
    assert models["gpt-mini"]["pricing"]["output_per_1m"] == 2.0


def test_detail_records_file_input_from_file_uploads_feature(monkeypatch):
    page = """# GPT-5.2
Model ID: `gpt-5.2`
Input modalities: text, image
Output modalities: text
400,000 context window
128,000 max output tokens
## Supported features
- streaming
- file_uploads
- web_search
"""
    monkeypatch.setattr(updater, "fetch", lambda url: page)

    record = updater.detail("/api/docs/models/gpt-5.2.md")

    assert record["input_modalities"] == ["text", "image", "file"]


def test_standard_section_wins_over_fast_and_ultrafast_tiers():
    text = """### Standard pricing data

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-5.2 | $1.75 | $14.00 | $0.175 |

### Fast pricing data

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-5.2 | $3.50 | $28.00 | $0.35 |

### Ultrafast pricing data

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-5.2 | $7.00 | $56.00 | $0.70 |

### Batch pricing data
"""
    section = updater.standard_pricing_section(text)
    assert updater.parse_pricing_table(section)["gpt-5.2"] == {
        "input_per_1m": 1.75,
        "output_per_1m": 14.0,
        "cached_input_per_1m": 0.175,
    }


def test_wide_table_uses_short_context_columns_and_captures_long_rates():
    text = """| Model | Short context input | Short context output | Short context cached input | Long context input | Long context output | Long context cached input |
| --- | --- | --- | --- | --- | --- | --- |
| gpt-6.2-sol | $2.00 | $10.00 | $0.10 | $4.00 | $15.00 | $0.20 |
| gpt-5.4 (<272K context length) | $2.50 | $15.00 | $0.25 | $5.00 | $22.50 | $0.50 |
"""
    parsed = updater.parse_pricing_table(text)
    assert parsed["gpt-6.2-sol"] == {
        "input_per_1m": 2.0,
        "output_per_1m": 10.0,
        "cached_input_per_1m": 0.1,
        "long_input_per_1m": 4.0,
        "long_output_per_1m": 15.0,
        "long_cached_input_per_1m": 0.2,
    }
    # The "(<272K context length)" annotation is not part of the model id.
    assert parsed["gpt-5.4"]["input_per_1m"] == 2.5
    assert parsed["gpt-5.4"]["long_output_per_1m"] == 22.5
