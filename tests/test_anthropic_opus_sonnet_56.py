from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import _update_anthropic


@pytest.mark.parametrize(
    ("model_id", "display_name", "input_price", "output_price"),
    [
        ("claude-opus-5-6", "Claude Opus 5.6", 4.0, 20.0),
        ("claude-sonnet-5-6", "Claude Sonnet 5.6", 2.0, 10.0),
    ],
)
def test_anthropic_56_templates_use_official_model_specs(
    model_id: str, display_name: str, input_price: float, output_price: float
) -> None:
    model = _update_anthropic._template(
        {
            "name": display_name,
            "input": input_price,
            "output": output_price,
            "cache_5m": input_price * 1.25,
            "cache_1h": input_price * 2,
            "cache_hit": input_price / 20,
            "deprecated": False,
        }
    )

    assert model["model_id"] == model_id
    assert model["context_window"] == 1_000_000
    assert model["max_output_tokens"] == 128_000
    assert model["knowledge_cutoff"] == "2026-10"
    # The official thinking configuration table answers a 400 to both
    # the "disabled" and the "enabled" (manual budget) thinking types.
    assert model["supports_thinking_budget"] is False
    assert "thinking_budget_values" not in model
    assert model["supports_reasoning_effort"] is True
    assert model["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert model["thinking_control"] == {
        "kind": "effort",
        "parameter": "output_config.effort",
        "values": ["low", "medium", "high", "xhigh", "max"],
        "default": "medium",
        "thinking_type": "adaptive",
    }
    assert model["extra"]["context_window_source"].endswith(
        f"/models/{model_id.removeprefix('claude-')}/overview"
    )
    assert model["extra"]["released"] == "2026-12-21"
    assert model["extra"]["retirement_not_before"] == "2027-12-21"


def test_anthropic_refresh_repairs_stale_56_records(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "anthropic.json"
    stale_models = []
    for model_id, display_name in (
        ("claude-opus-5-6", "Claude Opus 5.6"),
        ("claude-sonnet-5-6", "Claude Sonnet 5.6"),
    ):
        stale_models.append(
            {
                "provider": "anthropic",
                "model_id": model_id,
                "display_name": display_name,
                "context_window": 0,
                "max_output_tokens": 64_000,
                "supports_thinking_budget": True,
                "thinking_budget_values": {"min": 1024, "max": 64_000},
                "extra": {"curated_note": "preserve"},
            }
        )
    path.write_text(json.dumps({"models": stale_models}), encoding="utf-8")
    monkeypatch.setattr(_update_anthropic, "OUT", path)
    monkeypatch.setattr(_update_anthropic, "fetch", lambda _: "official pricing")
    monkeypatch.setattr(
        _update_anthropic,
        "fetch_effort_support",
        lambda: {
            "claude-opus-5-6": ["low", "medium", "high", "xhigh", "max"],
            "claude-sonnet-5-6": ["low", "medium", "high", "xhigh", "max"],
        },
    )
    monkeypatch.setattr(_update_anthropic, "fetch_compaction_support", dict)
    monkeypatch.setattr(_update_anthropic, "fetch_pdf_support", set)
    monkeypatch.setattr(
        _update_anthropic,
        "fetch_pdf_limits",
        lambda: {
            "max_request_mb": 128,
            "max_pages": 600,
            "max_pages_small_context": 100,
        },
    )
    monkeypatch.setattr(
        _update_anthropic,
        "fetch_anthropic_computer_use_models",
        lambda: {
            "toolset": frozenset({"claude-opus-5-6", "claude-sonnet-5-6"}),
            "20251124": frozenset(),
            "20250124": frozenset(),
            "20250124_current": frozenset(),
        },
    )
    monkeypatch.setattr(
        _update_anthropic,
        "discover_pricing",
        lambda _: [
            {
                "name": "Claude Opus 5.6",
                "input": 4.0,
                "output": 20.0,
                "cache_5m": 5.0,
                "cache_1h": 8.0,
                "cache_hit": 0.2,
                "deprecated": False,
            },
            {
                "name": "Claude Sonnet 5.6",
                "input": 2.0,
                "output": 10.0,
                "cache_5m": 2.5,
                "cache_1h": 4.0,
                "cache_hit": 0.1,
                "deprecated": False,
            },
        ],
    )

    refreshed = {model["model_id"]: model for model in _update_anthropic.build()}

    assert set(refreshed) == {"claude-opus-5-6", "claude-sonnet-5-6"}
    for model in refreshed.values():
        assert model["context_window"] == 1_000_000
        assert model["max_output_tokens"] == 128_000
        assert model["knowledge_cutoff"] == "2026-10"
        assert model["supports_thinking_budget"] is False
        assert "thinking_budget_values" not in model
        assert model["thinking_control"]["default"] == "medium"
        assert model["computer_use"]["tool_type"] == "computer_toolset_20260801"
        assert model["extra"]["curated_note"] == "preserve"


def _bundled(provider_file: str) -> dict[str, dict]:
    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / provider_file).read_text(encoding="utf-8")
    )
    return {model["model_id"]: model for model in payload["models"]}


def test_bundled_catalogs_carry_56_records() -> None:
    anthropic = _bundled("anthropic.json")
    for model_id, input_price, output_price in (
        ("claude-opus-5-6", 4.0, 20.0),
        ("claude-sonnet-5-6", 2.0, 10.0),
    ):
        record = anthropic[model_id]
        assert record["context_window"] == 1_000_000
        assert record["max_output_tokens"] == 128_000
        assert record["knowledge_cutoff"] == "2026-10"
        assert record["pricing"]["input_per_1m"] == input_price
        assert record["pricing"]["output_per_1m"] == output_price
        assert record["supports_thinking_budget"] is False
        assert record["supports_tool_search"] is True
        assert record["input_modalities"] == ["text", "image", "file"]

    azure = _bundled("azure_foundry.json")
    for model_id in ("claude-opus-5-6", "claude-sonnet-5-6"):
        record = azure[model_id]
        assert record["provider"] == "azure-foundry"
        assert record["context_window"] == 1_000_000
        assert record["max_output_tokens"] == 128_000
        assert record["azure_lifecycle"] == "GA"
        assert record["extra"]["upstream_provider"] == "anthropic"
