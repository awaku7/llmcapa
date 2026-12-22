"""Inception updater tests: roster-derived records for page-only models."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import _update_inception
import refresh_catalogs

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


def test_page_entry_handles_decides_documented_json_format() -> None:
    # Mercury Decide's roster formats are "Text / JSON / Image": JSON
    # is a documented format but not an input modality, so the page
    # fallback must not abort on it when the API omits the model.
    entries = _update_inception.build_page_entries(
        _roster(), API_IDS - {"mercury-decide"}, "2026-12-20"
    )
    decide = next(e for e in entries if e["model_id"] == "mercury-decide")
    assert decide["input_modalities"] == ["text", "image"]
    assert decide["supports_vision"] is True


def test_page_entry_mercury_25_derives_tracked_list_pricing() -> None:
    rows = _roster()
    row = next(row for row in rows if row["model_id"] == "mercury-2.5")
    entry = _update_inception._page_entry(row, "2026-12-20")
    assert entry["pricing"] == {
        "input_per_1m": 0.2,
        "cached_input_per_1m": 0.02,
        "output_per_1m": 0.75,
        "currency": "USD",
    }
    # The roster publishes Mercury 2.5's rates without a sale marker, so
    # the page path derives the same list pricing and status the chat
    # path derives from the API's rates; the fields must not depend on
    # which source listed the model.
    assert entry["extra"]["list_pricing"] == {
        "input_per_1m": 0.2,
        "cached_input_per_1m": 0.02,
        "output_per_1m": 0.75,
        "currency": "USD",
    }
    assert entry["extra"]["pricing_status"] == "standard"
    assert entry["extra"]["officially_enumerated_billing_fields"] == [
        "list_pricing",
        "pricing_status",
        "pricing_source",
    ]

    discounted = _update_inception._page_entry(
        {**row, "pricing": {"input": 0.10, "cached_input": 0.01, "output": 0.50}},
        "2026-12-20",
    )
    assert discounted["extra"]["list_pricing"]["input_per_1m"] == 0.2
    assert discounted["extra"]["pricing_status"] == "promotional"

    # A page-derived record now validates against a chat-derived previous
    # record without losing the tracked billing fields.
    previous = {
        "models": [
            {
                **entry,
                "extra": {
                    **entry["extra"],
                    "official_spec_refresh": "parsed_official_api",
                },
            }
        ]
    }
    refresh_catalogs.validate_refreshed_catalog(previous, {"models": [entry]})


def test_generated_edit_2_record_matches_the_catalog() -> None:
    catalog = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "inception.json").read_text(
            encoding="utf-8"
        )
    )
    current = next(m for m in catalog["models"] if m["model_id"] == "mercury-edit-2")
    checked_at = current["extra"]["official_source_checked_at"]
    entries = _update_inception.build_page_entries(_roster(), API_IDS, checked_at)
    generated = next(e for e in entries if e["model_id"] == "mercury-edit-2")
    assert generated["extra"]["officially_enumerated_billing_fields"] == [
        "list_pricing",
        "pricing_status",
        "pricing_source",
    ]
    generated_without_marker = {**generated, "extra": dict(generated["extra"])}
    current_without_marker = {**current, "extra": dict(current["extra"])}
    generated_without_marker["extra"].pop("officially_enumerated_billing_fields")
    current_without_marker["extra"].pop("officially_enumerated_billing_fields", None)
    assert generated_without_marker == current_without_marker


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


def test_retire_unlisted_models_marks_absent_records_deprecated() -> None:
    old_by_id = {
        "mercury-edit-2": {
            "model_id": "mercury-edit-2",
            "deprecated": False,
            "extra": {"official_spec_refresh": "documented_official_page"},
        },
        "mercury-2": {
            "model_id": "mercury-2",
            "deprecated": False,
            "extra": {"official_spec_refresh": "parsed_official_api"},
        },
        "mercury-legacy": {
            "model_id": "mercury-legacy",
            "deprecated": True,
            "extra": {},
        },
    }
    rows = [{"model_id": "mercury-3", "deprecated": False}]

    retired = _update_inception.retire_unlisted_models(
        rows, old_by_id, checked_at="2026-12-20"
    )

    by_id = {row["model_id"]: row for row in retired}
    # Absent from both sources: carried one last time, marked deprecated.
    for model_id in ("mercury-edit-2", "mercury-2"):
        assert by_id[model_id]["deprecated"] is True
        assert by_id[model_id]["extra"]["not_listed_in_current_provider_api"] is True
        assert by_id[model_id]["extra"]["provider_api_checked_at"] == "2026-12-20"
    # Already deprecated: not carried again.
    assert "mercury-legacy" not in by_id
    # Listed records are untouched.
    assert by_id["mercury-3"]["deprecated"] is False


EFFORTS_PAGE = """# Reasoning Efforts

It applies to `mercury-3` on the chat completions endpoint and accepts
the following values.

| `low` | Low |
"""

API_PAYLOAD = {
    "data": [
        {
            "id": "mercury-3",
            "name": "Mercury 3",
            "context_length": 1000000,
            "max_output_length": 131072,
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "supported_features": ["tools", "structured_outputs"],
            "pricing": {
                "prompt": 0.0000001,
                "completion": 0.00000035,
                "input_cache_reads": 0.00000001,
            },
        },
        {
            # Mercury Decide is API-listed (it is not a page-only model),
            # so the page entry builder never has to map its formats.
            "id": "mercury-decide",
            "name": "Mercury Decide",
            "context_length": 0,
            "max_output_length": 0,
            "input_modalities": ["text", "image"],
            "output_modalities": ["text"],
            "supported_features": [],
            "pricing": {"prompt": 0.00000002, "completion": 0.0},
        },
    ]
}


def _fake_fetch(url: str, *, json_response: bool = False) -> object:
    if url == _update_inception.MODELS_SOURCE + ".md":
        return MODELS_PAGE
    if url == _update_inception.REASONING_EFFORTS_SOURCE + ".md":
        return EFFORTS_PAGE
    if url == _update_inception.API_SOURCE:
        return API_PAYLOAD
    raise AssertionError(f"unexpected fetch: {url}")


def _seed_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "inception.json"
    previous = {
        "models": [
            {"model_id": "mercury-edit-2", "deprecated": False, "extra": {}},
            {"model_id": "mercury-legacy", "deprecated": False, "extra": {}},
        ]
    }
    data.write_text(json.dumps(previous), encoding="utf-8")
    monkeypatch.setattr(_update_inception, "DATA", data)
    return data


def test_update_catalog_retires_models_absent_from_api_and_roster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _seed_catalog(tmp_path, monkeypatch)
    monkeypatch.setattr(_update_inception, "_fetch", _fake_fetch)

    _update_inception.update_catalog()

    catalog = json.loads(data.read_text(encoding="utf-8"))
    by_id = {row["model_id"]: row for row in catalog["models"]}
    # Still listed (page roster): regenerated, not deprecated.
    assert by_id["mercury-edit-2"]["deprecated"] is False
    # Absent from the API and the roster alike: retired, marked deprecated
    # so the refresh pipeline drops it and records the tombstone.
    assert by_id["mercury-legacy"]["deprecated"] is True
    assert (
        by_id["mercury-legacy"]["extra"]["not_listed_in_current_provider_api"] is True
    )


def test_update_catalog_fetch_failure_retires_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _seed_catalog(tmp_path, monkeypatch)
    before = data.read_bytes()

    def failing_fetch(url: str, *, json_response: bool = False) -> object:
        raise OSError("network down")

    monkeypatch.setattr(_update_inception, "_fetch", failing_fetch)
    with pytest.raises(OSError):
        _update_inception.update_catalog()
    # The catalog is left exactly as it was: no retirement was recorded.
    assert data.read_bytes() == before


def test_update_catalog_unparseable_roster_retires_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _seed_catalog(tmp_path, monkeypatch)
    before = data.read_bytes()

    def garbled_fetch(url: str, *, json_response: bool = False) -> object:
        if url == _update_inception.MODELS_SOURCE + ".md":
            return "# Models\n\nNo table here.\n"
        return _fake_fetch(url, json_response=json_response)

    monkeypatch.setattr(_update_inception, "_fetch", garbled_fetch)
    with pytest.raises(ValueError):
        _update_inception.update_catalog()
    assert data.read_bytes() == before
