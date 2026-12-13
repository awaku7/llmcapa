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


def test_life_sciences_rates_follow_headings_even_if_reordered():
    markdown = """Life sciences models

Access is limited to approved users.

| Model | Input | Output | Cached input |
| --- | --- | --- | --- |
| gpt-rosalind-research | $5.00 | $25.00 | $0.50 |
| gpt-rosalind-discovery | $5.00 | $25.00 | $0.50 |

Multimodal models
"""
    entries = updater.parse_life_sciences_models(markdown)
    assert len(entries) == 2
    for entry in entries:
        assert entry["input_per_1m"] == 5.0
        assert entry["output_per_1m"] == 25.0
        assert entry["cached_input_per_1m"] == 0.5
        assert entry["required_approval"] is True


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
