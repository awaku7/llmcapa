"""OpenRouter updater tests: decision records derive from the official roster.

The Decisions guide documents ``GET /api/v1/models?output_modalities=
decisions`` as the roster query.  Fixtures below are trimmed from the live
roster response captured 2026-12-20.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPTS = str(Path(__file__).resolve().parents[1] / "scripts")
UPDATER_SPEC = importlib.util.spec_from_file_location(
    "_update_openrouter_roster_tests", Path(SCRIPTS) / "_update_openrouter.py"
)
assert UPDATER_SPEC is not None and UPDATER_SPEC.loader is not None
updater = importlib.util.module_from_spec(UPDATER_SPEC)
UPDATER_SPEC.loader.exec_module(updater)

ALPHA = "https://openrouter.ai/api/alpha/decisions"
SYSTEMONE = "https://openrouter.ai/api/v1/systemone"

JEV_113 = {
    "id": "typesafe/jev-1.13",
    "canonical_slug": "typesafe/jev-1.13-20260917",
    "name": "TypeSafe: Jev 1.13",
    "created": 1789689684,
    "context_length": 262144,
    "architecture": {
        "modality": "text+image->decisions",
        "input_modalities": ["text", "image"],
        "output_modalities": ["decisions"],
        "tokenizer": "Other",
        "instruct_type": None,
    },
    "pricing": {"prompt": "0.000000042", "completion": "0"},
    "top_provider": {
        "context_length": 262144,
        "max_completion_tokens": 235929,
        "is_moderated": False,
    },
    "supported_parameters": [],
    "knowledge_cutoff": None,
    "expiration_date": None,
}

JEV_LATEST = {
    "id": "~typesafe/jev-latest",
    "canonical_slug": "~typesafe/jev-latest",
    "name": "TypeSafe: Jev Latest",
    "created": 1789689685,
    "context_length": 262144,
    "architecture": {
        "modality": "text+image->decisions",
        "input_modalities": ["text", "image"],
        "output_modalities": ["decisions"],
        "tokenizer": "Router",
        "instruct_type": None,
    },
    "pricing": {"prompt": "0.000000021", "completion": "0"},
    "top_provider": {
        "context_length": 262144,
        "max_completion_tokens": 235929,
        "is_moderated": False,
    },
    "supported_parameters": [],
    "knowledge_cutoff": None,
    "expiration_date": None,
}

GROUNDHOG = {
    "id": "baseten/groundhog-1",
    "canonical_slug": "baseten/groundhog-1",
    "name": "Baseten: Groundhog 1",
    "created": 1789000000,
    "context_length": 131072,
    "architecture": {
        "modality": "text+image->decisions",
        "input_modalities": ["text", "image"],
        "output_modalities": ["decisions"],
        "tokenizer": "Other",
        "instruct_type": None,
    },
    "pricing": {"prompt": "0.000000035", "completion": "0"},
    "top_provider": {
        "context_length": 131072,
        "max_completion_tokens": 0,
        "is_moderated": False,
    },
    "supported_parameters": [],
    "knowledge_cutoff": None,
    "expiration_date": None,
}

CHAT_MODEL = {
    "id": "acme/chat-1",
    "name": "Acme: Chat 1",
    "context_length": 8192,
    "architecture": {
        "input_modalities": ["text"],
        "output_modalities": ["text"],
    },
    "supported_parameters": ["tools"],
    "top_provider": {"context_length": 8192, "max_completion_tokens": 1024},
    "pricing": {"prompt": "0.000001", "completion": "0.000002"},
}


def test_jev_113_is_derived_from_the_roster_record() -> None:
    row = updater.map_model(dict(JEV_113))

    assert row["model_id"] == "typesafe/jev-1.13"
    assert row["context_window"] == 262144
    assert row["input_modalities"] == ["text", "image"]
    assert row["output_modalities"] == ["decision"]
    assert row["supports_vision"] is True
    assert row["supports_responses_api"] is False
    assert row["pricing"]["input_per_1m"] == 0.042
    assert row["pricing"]["output_per_1m"] == 0.0
    decision = row["decision"]
    assert decision["question_kinds"] == ["choice", "score", "noul"]
    assert decision["calibrated_confidence"] is True
    assert decision["endpoints"] == [ALPHA, SYSTEMONE]
    assert decision["extra"]["typesafe_sdk_compatibility"] is True
    assert decision["extra"]["endpoint_protocol"] == "openrouter-alpha-decisions"


def test_jev_latest_alias_uses_its_own_roster_values() -> None:
    row = updater.map_model(dict(JEV_LATEST))

    assert row["model_id"] == "~typesafe/jev-latest"
    assert row["output_modalities"] == ["decision"]
    assert row["pricing"]["input_per_1m"] == 0.021
    assert row["decision"]["endpoints"] == [ALPHA, SYSTEMONE]


def test_roster_model_without_curated_detail_gets_a_generic_block() -> None:
    row = updater.map_model(dict(GROUNDHOG))

    assert row["output_modalities"] == ["decision"]
    assert row["supports_responses_api"] is False
    decision = row["decision"]
    assert decision["decision"] is True
    # Not stated by the API, so not invented: kinds stay empty and the
    # upstream protocol is absent rather than guessed.
    assert decision["question_kinds"] == []
    assert decision["endpoints"] == [ALPHA]
    assert "upstream_protocol" not in decision["extra"]
    assert decision["extra"]["upstream_provider"] == "baseten"


def test_chat_model_is_untouched() -> None:
    row = updater.map_model(dict(CHAT_MODEL))

    assert "decision" not in row
    assert row["output_modalities"] == ["text"]
    assert row["supports_responses_api"] is True
    assert row["supports_chat_completion"] is True


def test_add_decision_models_merges_only_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        updater,
        "fetch_decision_models",
        lambda: [dict(JEV_113), dict(GROUNDHOG)],
    )
    raw_models = [dict(JEV_113)]
    merged = updater.add_decision_models(raw_models)

    assert [m["id"] for m in merged] == ["typesafe/jev-1.13", "baseten/groundhog-1"]


def test_the_hand_written_decision_route_list_is_gone() -> None:
    assert not hasattr(updater, "DECISION_ROUTES")
    assert not hasattr(updater, "build_decision_routes")
