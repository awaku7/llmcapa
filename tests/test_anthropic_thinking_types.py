from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import _update_anthropic


def _row(name: str, input_price: float = 1.0, output_price: float = 2.0) -> dict:
    return {
        "name": name,
        "input": input_price,
        "output": output_price,
        "cache_5m": None,
        "cache_1h": None,
        "cache_hit": None,
        "deprecated": False,
    }


@pytest.mark.parametrize(
    "display_name",
    [
        "Claude Fable 5",
        "Claude Fable 5.1",
        "Claude Mythos 5",
        "Claude Mythos 5.1",
        "Claude Opus 5",
        "Claude Opus 5.5",
        "Claude Opus 4.7",
        "Claude Opus 4.8",
        "Claude Sonnet 5",
        "Claude Sonnet 5.5",
    ],
)
def test_template_rejects_manual_budget_where_the_table_answers_400(
    display_name: str,
) -> None:
    # The official "Thinking types by model" table answers a 400 error to
    # the "enabled" (manual budget) type on these models, so the generic
    # template default must not survive the reconcile.
    model = _update_anthropic._template(_row(display_name))
    assert model["supports_thinking_budget"] is False
    assert "thinking_budget_values" not in model


@pytest.mark.parametrize(
    "display_name", ["Claude Opus 4.6", "Claude Sonnet 4.6", "Claude Opus 4.5"]
)
def test_template_keeps_manual_budget_where_the_table_allows_it(
    display_name: str,
) -> None:
    # The same table lists the "enabled" type as Extended for these
    # models (deprecated on the 4.6 pair, but still accepted).
    model = _update_anthropic._template(_row(display_name))
    assert model["supports_thinking_budget"] is True
    assert model["thinking_budget_values"]["min"] == 1024


def test_template_leaves_models_the_table_does_not_list() -> None:
    # Models absent from the official table keep the template default;
    # the reconcile must not guess at their thinking types.
    model = _update_anthropic._template(_row("Claude Opus 4.1"))
    assert model["model_id"] == "claude-opus-4-1"
    assert model["model_id"] not in _update_anthropic.THINKING_BUDGET_SUPPORTED
    assert model["supports_thinking_budget"] is True


def test_refresh_repairs_stale_thinking_budget_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "anthropic.json"
    stale_models = [
        {
            "provider": "anthropic",
            "model_id": "claude-opus-5-5",
            "display_name": "Claude Opus 5.5",
            "max_output_tokens": 128_000,
            "supports_reasoning_effort": False,
            "supports_thinking_budget": True,
            "thinking_budget_values": {"min": 1024, "max": 64_000},
            "pricing": {"input_per_1m": 4.0, "output_per_1m": 20.0},
            "extra": {"curated_note": "preserve"},
        },
        {
            "provider": "anthropic",
            "model_id": "claude-opus-4-6",
            "display_name": "Claude Opus 4.6",
            "max_output_tokens": 128_000,
            "supports_reasoning_effort": False,
            "supports_thinking_budget": False,
            "pricing": {"input_per_1m": 5.0, "output_per_1m": 25.0},
            "extra": {},
        },
        {
            # Not on the pricing page anymore: carried forward as-is, so
            # only the final reconcile pass can repair its stale flag.
            "provider": "anthropic",
            "model_id": "claude-sonnet-5",
            "display_name": "Claude Sonnet 5",
            "max_output_tokens": 128_000,
            "supports_reasoning_effort": False,
            "supports_thinking_budget": True,
            "thinking_budget_values": {"min": 1024, "max": 131_072},
            "pricing": {"input_per_1m": 3.0, "output_per_1m": 15.0},
            "extra": {"curated_note": "preserve"},
        },
    ]
    path.write_text(json.dumps({"models": stale_models}), encoding="utf-8")
    monkeypatch.setattr(_update_anthropic, "OUT", path)
    monkeypatch.setattr(_update_anthropic, "fetch", lambda _: "official pricing")
    monkeypatch.setattr(_update_anthropic, "fetch_effort_support", dict)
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
            "toolset": frozenset(),
            "20251124": frozenset(),
            "20250124": frozenset(),
            "20250124_current": frozenset(),
        },
    )
    monkeypatch.setattr(
        _update_anthropic,
        "discover_pricing",
        lambda _: [
            _row("Claude Opus 5.5", 4.0, 20.0),
            _row("Claude Opus 4.6", 5.0, 25.0),
        ],
    )

    refreshed = {model["model_id"]: model for model in _update_anthropic.build()}

    opus55 = refreshed["claude-opus-5-5"]
    assert opus55["supports_thinking_budget"] is False
    assert "thinking_budget_values" not in opus55
    assert opus55["extra"]["curated_note"] == "preserve"

    opus46 = refreshed["claude-opus-4-6"]
    assert opus46["supports_thinking_budget"] is True
    assert opus46["thinking_budget_values"] == {"min": 1024, "max": 128_000}

    sonnet5 = refreshed["claude-sonnet-5"]
    assert sonnet5["supports_thinking_budget"] is False
    assert "thinking_budget_values" not in sonnet5
    assert sonnet5["extra"]["curated_note"] == "preserve"


def test_bundled_catalog_matches_thinking_types_table() -> None:
    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "anthropic.json").read_text(
            encoding="utf-8"
        )
    )
    table = _update_anthropic.THINKING_BUDGET_SUPPORTED
    for record in payload["models"]:
        model_id = record["model_id"]
        # Every bundled model is listed in the official table; a new
        # model must extend the table from the page, not slip past it.
        assert model_id in table, model_id
        assert record["supports_thinking_budget"] is table[model_id], model_id
        if table[model_id]:
            assert "thinking_budget_values" in record, model_id
        else:
            assert "thinking_budget_values" not in record, model_id
