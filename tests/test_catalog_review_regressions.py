"""Regression coverage for documented model rates and input modalities."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_azure_foundry
import _update_deepinfra
import _update_hf_official_orgs
import _update_inception
import _update_tencent
from provider_updates import morph, perplexity

import llmcapa


def test_mercury_3_does_not_treat_free_trial_as_zero_token_price() -> None:
    record = {
        "id": "mercury-3",
        "pricing": {
            "prompt": 0.0,
            "completion": 0.0,
            "input_cache_reads": 0.0,
        },
    }
    model = _update_inception._chat_entry(record, "2026-10-22")
    assert model["pricing"] == {
        "input_per_1m": 0.10,
        "output_per_1m": 0.35,
        "cached_input_per_1m": 0.01,
        "currency": "USD",
    }
    assert model["extra"]["list_pricing"]["input_per_1m"] == 0.20
    assert model["extra"]["free_trial"]["free_tokens"] == 100_000_000

    record["pricing"] = {
        "prompt": 0.33 / 1_000_000,
        "completion": 0.88 / 1_000_000,
        "input_cache_reads": 0.05 / 1_000_000,
    }
    updated = _update_inception._chat_entry(record, "2026-10-22")
    assert updated["pricing"]["input_per_1m"] == 0.33
    assert updated["pricing"]["output_per_1m"] == 0.88
    assert updated["pricing"]["cached_input_per_1m"] == 0.05


def test_mercury_25_pricing_status_matches_current_rates() -> None:
    record = {
        "id": "mercury-2.5",
        "pricing": {
            "prompt": 0.20 / 1_000_000,
            "completion": 0.75 / 1_000_000,
            "input_cache_reads": 0.02 / 1_000_000,
        },
    }
    standard = _update_inception._chat_entry(record, "2026-10-22")
    assert standard["extra"]["pricing_status"] == "standard"
    assert all(
        standard["pricing"][key] == standard["extra"]["list_pricing"][key]
        for key in ("input_per_1m", "cached_input_per_1m", "output_per_1m")
    )

    for field, discounted_value in (
        ("prompt", 0.10 / 1_000_000),
        ("completion", 0.50 / 1_000_000),
        ("input_cache_reads", 0.01 / 1_000_000),
    ):
        discounted = {
            **record,
            "pricing": {**record["pricing"], field: discounted_value},
        }
        promotional = _update_inception._chat_entry(discounted, "2026-10-22")
        assert promotional["extra"]["pricing_status"] == "promotional"


def test_bundled_mercury_25_status_matches_catalog_prices() -> None:
    inception = json.loads(
        (ROOT / "src/llmcapa/data/inception.json").read_text(encoding="utf-8")
    )
    mercury = next(m for m in inception["models"] if m["model_id"] == "mercury-2.5")
    expected = (
        "standard"
        if all(
            mercury["pricing"][key] == mercury["extra"]["list_pricing"][key]
            for key in ("input_per_1m", "cached_input_per_1m", "output_per_1m")
        )
        else "promotional"
    )
    assert mercury["extra"]["pricing_status"] == expected


def test_catalog_refresh_audit_reports_capture_mercury_25_status() -> None:
    reports = ROOT / "docs/catalog_refresh"
    report = json.loads((reports / "latest.json").read_text(encoding="utf-8"))
    inception = next(
        result for result in report["providers"] if result["provider"] == "inception"
    )
    changed = inception["changes"]["modified"]["mercury-2.5"]
    # The status remains "standard" across refreshes; don't require the
    # unchanged status field to appear in the model-level delta.
    assert changed
    assert inception["status"] == "updated"
    markdown = (reports / "latest.md").read_text(encoding="utf-8")
    inception_section = markdown.split("## inception — updated", 1)[1].split(
        "\n## ", 1
    )[0]
    mercury_line = next(
        line
        for line in inception_section.splitlines()
        if line.startswith("- Modified: `mercury-2.5`")
    )
    for field in changed:
        assert f"`{field}`" in mercury_line


def test_ming_audio_modes_survive_hf_inventory_refresh() -> None:
    for suffix in ("flash", "tiny"):
        model_id = f"inclusionAI/Ming-3.0-audio-{suffix}"
        item = {"modelId": model_id, "pipeline_tag": "text-to-speech"}
        model = _update_hf_official_orgs._update_row(
            "inclusionai", "inclusionAI", item, "2026-10-22", None
        )
        assert model["input_modalities"] == ["text", "audio"]
        assert model["output_modalities"] == ["text", "audio"]

    other = _update_hf_official_orgs._update_row(
        "inclusionai",
        "inclusionAI",
        {"modelId": "inclusionAI/ordinary-tts", "pipeline_tag": "text-to-speech"},
        "2026-10-22",
        None,
    )
    assert other["input_modalities"] == ["text"]
    assert other["output_modalities"] == ["audio"]


def test_nemotron_35_embedding_keeps_image_input_and_published_rates() -> None:
    rates = {
        "1B": (0.015, 0.035),
        "8B": (0.035, 0.070),
    }
    for size, (text_rate, image_rate) in rates.items():
        name = f"nvidia/Nemotron-3.5-Embed-{size}-BF16"
        model = _update_deepinfra.model_to_entry(
            {
                "model_name": name,
                "type": "embeddings",
                "tags": ["multimodal"],
                "pricing": {},
            }
        )
        assert model is not None
        assert model["input_modalities"] == ["text", "image"]
        assert model["supports_vision"] is True
        assert model["pricing"]["input_per_1m"] == text_rate
        assert model["extra"]["image_input_per_1m"] == image_rate
        missing_tags = _update_deepinfra.model_to_entry(
            {"model_name": name, "type": "embeddings", "tags": []}
        )
        assert missing_tags is not None
        assert missing_tags["input_modalities"] == ["text", "image"]

    other = _update_deepinfra.model_to_entry(
        {"model_name": "other/embed", "type": "embeddings", "tags": ["multimodal"]}
    )
    assert other is not None
    assert other["input_modalities"] == ["text"]


def test_bundled_review_fixes_are_available_through_registry() -> None:
    inception = json.loads(
        (ROOT / "src/llmcapa/data/inception.json").read_text(encoding="utf-8")
    )
    mercury = next(m for m in inception["models"] if m["model_id"] == "mercury-3")
    assert mercury["pricing"]["input_per_1m"] == 0.10
    assert mercury["extra"]["free_trial"]["free_tokens"] == 100_000_000

    for suffix in ("flash", "tiny"):
        name = f"inclusionAI/Ming-3.0-audio-{suffix}"
        model = llmcapa.get(name, provider="inclusionai")
        assert model is not None
        assert model.supports("audio_input") is True
        assert model.supports("text_output") is True

    for size in ("1B", "8B"):
        name = f"nvidia/Nemotron-3.5-Embed-{size}-BF16"
        model = llmcapa.get(name, provider="deepinfra")
        assert model is not None
        assert model.supports("image_input") is True


def test_hf_image_feature_extraction_maps_modalities() -> None:
    model = _update_hf_official_orgs._new_model(
        "allenai",
        {
            "modelId": "allenai/OlmoEarth-v1_3-Base",
            "pipeline_tag": "image-feature-extraction",
        },
    )
    assert model["input_modalities"] == ["image"]
    assert model["output_modalities"] == ["embedding"]
    assert model["supports_vision"] is True

    other = _update_hf_official_orgs._new_model(
        "allenai",
        {"modelId": "allenai/text-model", "pipeline_tag": "feature-extraction"},
    )
    assert other["input_modalities"] == ["text"]
    assert other["output_modalities"] == ["embedding"]


def test_bundled_olmoearth_image_feature_capabilities() -> None:
    model = llmcapa.get("allenai/OlmoEarth-v1_3-Base", provider="allenai")
    assert model is not None
    assert model.supports("image_input") is True
    assert model.supports("embedding_output") is True


INCEPTION_EFFORTS_PAGE = """\
# Reasoning Efforts

`reasoning_effort` controls how much the model deliberates before answering. It applies to `mercury-3`, `mercury-2.5`, and `mercury-2` on the chat completions endpoint and accepts four values:

| Value | Latency | Best for |
| - | - | - |
| `instant` | Lowest | Voice, realtime turns, high-volume automations |
| `low` | Low | Latency-sensitive chat and tool-calling |
| `medium` | Balanced | General-purpose use |
| `high` | Highest | Complex, multi-step reasoning |
"""

HY3_CARD = """\
    # reasoning_effort: "no_think" (default, direct response), "low", "high" (deep chain-of-thought)
    extra_body={"chat_template_kwargs": {"reasoning_effort": "no_think"}},
"""


def test_inception_reasoning_efforts_parse_from_official_page() -> None:
    efforts = _update_inception.parse_reasoning_efforts(INCEPTION_EFFORTS_PAGE)
    assert efforts == {
        "mercury-3": ["instant", "low", "medium", "high"],
        "mercury-2.5": ["instant", "low", "medium", "high"],
        "mercury-2": ["instant", "low", "medium", "high"],
    }


def test_inception_reasoning_efforts_parse_fails_closed() -> None:
    import pytest

    with pytest.raises(ValueError):
        _update_inception.parse_reasoning_efforts("# Reasoning Efforts\n")


def test_inception_absence_from_api_and_roster_marks_model_deprecated() -> None:
    # Policy (2026-12-20): once the official API and models page have been
    # fetched and parsed, a model listed by neither is retired. The record
    # is carried one last time marked deprecated so the refresh pipeline
    # drops it and records the tombstone.
    previous = {
        "mercury-2": {
            "model_id": "mercury-2",
            "deprecated": False,
            "extra": {"official_spec_refresh": "parsed_official_api"},
        }
    }
    rows = [{"model_id": "mercury-3", "deprecated": False}]

    retired = _update_inception.retire_unlisted_models(
        rows, previous, checked_at="2026-12-20"
    )

    omitted = next(row for row in retired if row["model_id"] == "mercury-2")
    assert omitted["deprecated"] is True
    assert omitted["extra"]["not_listed_in_current_provider_api"] is True
    assert omitted["extra"]["provider_api_checked_at"] == "2026-12-20"


def test_inception_chat_entry_uses_derived_reasoning_efforts() -> None:
    efforts = _update_inception.parse_reasoning_efforts(INCEPTION_EFFORTS_PAGE)
    record = {"id": "mercury-3", "pricing": {"prompt": 0.0, "completion": 0.0}}
    model = _update_inception._chat_entry(record, "2026-10-22", efforts)
    assert model["supports_reasoning"] is True
    assert model["supports_reasoning_effort"] is True
    assert model["reasoning_effort_values"] == [
        "instant",
        "low",
        "medium",
        "high",
    ]
    assert (
        model["extra"]["reasoning_effort_source"]
        == _update_inception.REASONING_EFFORTS_SOURCE
    )

    other = _update_inception._chat_entry(
        {"id": "mercury-decide", "pricing": {"prompt": 0.0, "completion": 0.0}},
        "2026-10-22",
        efforts,
    )
    assert other["supports_reasoning"] is False
    assert other["reasoning_effort_values"] is None


def test_bundled_inception_efforts_match_official_page() -> None:
    inception = json.loads(
        (ROOT / "src/llmcapa/data/inception.json").read_text(encoding="utf-8")
    )
    for model_id in ("mercury-2", "mercury-2.5", "mercury-3"):
        model = next(m for m in inception["models"] if m["model_id"] == model_id)
        assert model["supports_reasoning"] is True
        assert model["reasoning_effort_values"] == [
            "instant",
            "low",
            "medium",
            "high",
        ]


def test_tencent_hy3_efforts_parse_from_model_card(monkeypatch) -> None:
    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _limit):
            return HY3_CARD.encode("utf-8")

    monkeypatch.setattr(_update_tencent, "urlopen", lambda req, timeout: _Response())
    assert _update_tencent.fetch_reasoning_efforts("https://example.invalid/card") == [
        "no_think",
        "low",
        "high",
    ]


def test_bundled_tencent_hy3_efforts_match_model_cards() -> None:
    tencent = json.loads(
        (ROOT / "src/llmcapa/data/tencent.json").read_text(encoding="utf-8")
    )
    for model_id in ("hy3", "hy3-preview"):
        model = next(m for m in tencent["models"] if m["model_id"] == model_id)
        assert model["reasoning_effort_values"] == ["no_think", "low", "high"]
        assert "Tencent-Hunyuan" in model["extra"]["reasoning_effort_source"]


def test_azure_foundry_split_modalities_uses_canonical_spellings() -> None:
    assert _update_azure_foundry.split_modalities("text,embeddings") == [
        "text",
        "embedding",
    ]
    assert _update_azure_foundry.split_modalities(["decisions"]) == ["decision"]
    # The pre-existing document -> file mapping is unchanged.
    assert _update_azure_foundry.split_modalities("document") == ["file"]


def test_morph_modalities_use_canonical_spellings() -> None:
    record = morph._normalize_item(
        {
            "id": "reflex",
            "name": "Reflex",
            "input_modalities": [{"type": "text"}],
            "output_modalities": [{"type": "decisions"}],
        },
        "2026-12-21",
    )
    assert record["output_modalities"] == ["decision"]
    # A decision-modality record also carries a decision block; the API
    # states nothing beyond the type, so the details stay unknown. In
    # particular the boolean details are null, not False: False would
    # assert a negative the API never states (that convention belongs to
    # documented typed-decision APIs such as System One).
    assert record["decision"]["decision"] is True
    assert record["decision"]["question_kinds"] == []
    assert record["decision"]["endpoints"] == []
    assert record["decision"]["free_form_text"] is None
    assert record["decision"]["type_errors_possible"] is None


def test_bundled_morph_decision_details_stay_unknown() -> None:
    morph = json.loads(
        (ROOT / "src/llmcapa/data/morph.json").read_text(encoding="utf-8")
    )
    blocks = [m["decision"] for m in morph["models"] if "decision" in m]
    assert blocks, "expected bundled Morph decision records"
    for block in blocks:
        # The Morph API states only the decision output type; unstated
        # boolean details stay null rather than False.
        assert block["free_form_text"] is None
        assert block["type_errors_possible"] is None


def test_perplexity_embedding_record_uses_canonical_spelling() -> None:
    record = perplexity._new_record(
        {"kind": "embedding", "model_id": "pplx-embed", "display_name": "Pplx Embed"}
    )
    assert record["output_modalities"] == ["embedding"]
