"""Inception updater tests: roster-derived records for page-only models."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import _update_inception

# The roster table as published on https://docs.inceptionlabs.ai/get-started/models
# (Markdown form), captured 2026-12-20.
MODELS_PAGE = r"""# Models

## Models

| Model | Input Price (1M Tokens) | Cached Input Price (1M Tokens) | Output Price (1M Tokens) | Supported Endpoints | Context Window | Max Output Tokens | Features | Supported Formats |
| - | - | - | :- | - | - | - | - | - |
| **Mercury 3** | ~~\$0.20~~ → **\$0.10** | ~~\$0.02~~ → **\$0.01** | ~~\$0.70~~ → **\$0.35** | `v1/chat/completions` | Chat: 1M | 131,072 | `Tool Calling` `Structured Outputs` | `Text` |
| **Mercury Voice** | ~~\$0.40~~ → **\$0.20** | ~~\$0.04~~ → **\$0.02** | ~~\$1.50~~ → **\$0.75** | `v1/chat/completions` | Chat: 128K | 50,000 | `Tool Calling` `Structured Outputs` | `Text` |
| **Mercury Decide** | ~~\$0.04~~ → **\$0.02** | \$0 | \$0 | `v1/decisions` | — | — | `Classification` `Scoring` `Extraction` | `Text / JSON / Image` |
| **Mercury 2.5** | \$0.20 | \$0.02 | \$0.75 | `v1/chat/completions` | Chat: 260K | 65,536 | `Tool Calling` `Structured Outputs` | `Text` |
| **Mercury 2** | \$0.25 | \$0.025 | \$0.75 | `v1/chat/completions` | Chat: 128K | 50,000 | `Tool Calling` `Structured Outputs` | `Text` |
| **Mercury Edit 2** | \$0.25 | \$0.025 | \$0.75 | `v1/fim/completions` `v1/edit/completions` | FIM: 32K NextEdit: 32K | 8,192 | | `Text` |
"""

API_IDS = {"mercury-2", "mercury-2.5", "mercury-3", "mercury-decide"}


def _roster() -> list[dict[str, object]]:
    return _update_inception.parse_models_page(MODELS_PAGE)


def test_parse_models_page_reads_the_official_roster() -> None:
    rows = _roster()
    assert [r["model_id"] for r in rows] == [
        "mercury-3",
        "mercury-voice",
        "mercury-decide",
        "mercury-2.5",
        "mercury-2",
        "mercury-edit-2",
    ]
    by_id = {r["model_id"]: r for r in rows}

    edit = by_id["mercury-edit-2"]
    assert edit["pricing"] == {"input": 0.25, "cached_input": 0.025, "output": 0.75}
    assert edit["list_pricing"] is None
    assert edit["endpoints"] == ["v1/fim/completions", "v1/edit/completions"]
    assert edit["context_segments"] == [("FIM", 32000), ("NextEdit", 32000)]
    assert edit["max_output_tokens"] == 8192
    assert edit["features"] == []
    assert edit["formats"] == ["Text"]

    mercury_3 = by_id["mercury-3"]
    assert mercury_3["pricing"] == {
        "input": 0.10,
        "cached_input": 0.01,
        "output": 0.35,
    }
    assert mercury_3["list_pricing"] == {
        "input": 0.20,
        "cached_input": 0.02,
        "output": 0.70,
    }
    assert mercury_3["context_segments"] == [("Chat", 1000000)]

    decide = by_id["mercury-decide"]
    assert decide["context_segments"] == []
    assert decide["max_output_tokens"] == 0


def test_parse_models_page_fails_closed() -> None:
    with pytest.raises(ValueError):
        _update_inception.parse_models_page("# Models\n\nNo table here.\n")
    broken = MODELS_PAGE.replace(
        r"\$0.25 | \$0.025 | \$0.75 | `v1/fim", "free | `v1/fim"
    )
    with pytest.raises(ValueError):
        _update_inception.parse_models_page(broken)


def test_page_entries_cover_exactly_the_models_the_api_omits() -> None:
    entries = _update_inception.build_page_entries(_roster(), API_IDS, "2026-12-19")
    assert [e["model_id"] for e in entries] == ["mercury-voice", "mercury-edit-2"]


def test_generated_edit_2_record_matches_the_catalog() -> None:
    entries = _update_inception.build_page_entries(_roster(), API_IDS, "2026-12-19")
    generated = next(e for e in entries if e["model_id"] == "mercury-edit-2")
    catalog = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "inception.json").read_text(
            encoding="utf-8"
        )
    )
    current = next(m for m in catalog["models"] if m["model_id"] == "mercury-edit-2")
    assert generated == current


def test_voice_entry_uses_roster_values() -> None:
    entries = _update_inception.build_page_entries(_roster(), API_IDS, "2026-12-20")
    voice = next(e for e in entries if e["model_id"] == "mercury-voice")
    assert voice["display_name"] == "Inception: Mercury Voice"
    assert voice["context_window"] == 128000
    assert voice["max_output_tokens"] == 50000
    assert voice["pricing"] == {
        "input_per_1m": 0.20,
        "cached_input_per_1m": 0.02,
        "output_per_1m": 0.75,
        "currency": "USD",
    }
    assert voice["extra"]["list_pricing"] == {
        "input_per_1m": 0.40,
        "cached_input_per_1m": 0.04,
        "output_per_1m": 1.50,
        "currency": "USD",
    }
    assert voice["extra"]["pricing_status"] == "promotional"
    assert voice["supports_chat_completion"] is True
    assert voice["supports_streaming"] is True
    assert voice["supports_function_calling"] is True
    assert voice["supports_json_schema"] is True
    assert voice["supports_fim"] is False
    assert "context_windows" not in voice["extra"]


def test_a_new_roster_model_is_generated_automatically() -> None:
    page = MODELS_PAGE + (
        "| **Mercury Edit 3** | \\$0.30 | \\$0.03 | \\$0.90 | "
        "`v1/fim/completions` `v1/edit/completions` | FIM: 64K NextEdit: 64K | "
        "8,192 | | `Text` |\n"
    )
    roster = _update_inception.parse_models_page(page)
    entries = _update_inception.build_page_entries(roster, API_IDS, "2026-12-20")
    edit_3 = next(e for e in entries if e["model_id"] == "mercury-edit-3")
    assert edit_3["supports_fim"] is True
    assert edit_3["supports_chat_completion"] is False
    assert edit_3["pricing"]["input_per_1m"] == 0.30
    # A multi-segment context cell states no headline window, and no override
    # exists for the new model, so the window stays unset rather than guessed.
    assert edit_3["context_window"] == 0
    assert "context_windows" not in edit_3["extra"]


def test_ensure_page_models_preserved() -> None:
    old_by_id = {
        "mercury-edit-2": {
            "model_id": "mercury-edit-2",
            "extra": {"official_spec_refresh": "documented_official_page"},
        },
        "mercury-2": {
            "model_id": "mercury-2",
            "extra": {"official_spec_refresh": "parsed_official_api"},
        },
    }
    # The page-derived record is still listed: no error.  The API-derived
    # record is not guarded here even though it is absent from the roster.
    _update_inception.ensure_page_models_preserved(["mercury-edit-2"], old_by_id)
    with pytest.raises(RuntimeError, match="mercury-edit-2"):
        _update_inception.ensure_page_models_preserved(["mercury-3"], old_by_id)
