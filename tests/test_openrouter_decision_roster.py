"""OpenRouter updater tests: decision records derive from the official roster.

The Decisions guide documents ``GET /api/v1/models?output_modalities=
decisions`` as the roster query.  Fixtures below are trimmed from the live
roster response captured 2026-12-20.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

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


def test_decision_only_model_is_not_a_chat_model() -> None:
    row = updater.map_model(dict(JEV_113))

    assert row["supports_chat_completion"] is False
    assert row["supports_streaming"] is False
    assert row["supports_function_calling"] is False
    assert row["supports_json_mode"] is False


JEV_114_CHAT = {
    "id": "typesafe/jev-1.14",
    "canonical_slug": "typesafe/jev-1.14-20261001",
    "name": "TypeSafe: Jev 1.14",
    "created": 1791000000,
    "context_length": 262144,
    "architecture": {
        "modality": "text+image->text",
        "input_modalities": ["text", "image"],
        "output_modalities": ["text"],
        "tokenizer": "Other",
        "instruct_type": None,
    },
    "pricing": {"prompt": "0.000000042", "completion": "0.000000042"},
    "top_provider": {
        "context_length": 262144,
        "max_completion_tokens": 235929,
        "is_moderated": False,
    },
    "supported_parameters": [],
    "knowledge_cutoff": None,
    "expiration_date": None,
}

JEV_114_ROSTER = {
    **JEV_114_CHAT,
    "architecture": {
        **JEV_114_CHAT["architecture"],
        "modality": "text+image->decisions",
        "output_modalities": ["decisions"],
    },
}


def test_add_decision_models_merges_the_modality_into_an_existing_record(
    monkeypatch,
) -> None:
    import copy

    monkeypatch.setattr(
        updater,
        "fetch_decision_models",
        lambda: [copy.deepcopy(JEV_114_ROSTER)],
    )
    raw_models = [copy.deepcopy(JEV_114_CHAT)]
    merged = updater.add_decision_models(raw_models)

    assert [m["id"] for m in merged] == ["typesafe/jev-1.14"]
    assert merged[0]["architecture"]["output_modalities"] == ["text", "decisions"]

    row = updater.map_model(merged[0])
    assert row["output_modalities"] == ["text", "decision"]
    assert row["decision"]["decision"] is True
    assert row["decision"]["endpoints"] == [ALPHA]
    # A dual chat+decision model keeps its chat-route flags.
    assert row["supports_chat_completion"] is True
    assert row["supports_streaming"] is True
    assert row["supports_responses_api"] is True


def test_chat_completion_decision_model_keeps_its_chat_flags() -> None:
    raw = {
        "id": "togethercomputer/tev1-4b-experimental",
        "name": "Together: TEV1 4B Experimental",
        "context_length": 32768,
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": ["decisions"],
        },
        "supported_parameters": [],
        "top_provider": {"context_length": 32768, "max_completion_tokens": 4096},
        "pricing": {"prompt": "0", "completion": "0"},
    }
    row = updater.map_model(raw)

    assert row["output_modalities"] == ["decision"]
    assert row["supports_chat_completion"] is True
    assert row["supports_streaming"] is True
    assert row["supports_responses_api"] is True


def test_the_hand_written_decision_route_list_is_gone() -> None:
    assert not hasattr(updater, "DECISION_ROUTES")
    assert not hasattr(updater, "build_decision_routes")


def test_the_retention_of_missing_curated_routes_is_gone() -> None:
    assert not hasattr(updater, "retain_missing_curated_decision_routes")
    assert hasattr(updater, "retire_missing_curated_decision_routes")


CLEF_PREVIOUS = {
    "provider": "openrouter",
    "model_id": "cloudflare/clef",
    "display_name": "Cloudflare: Clef",
    "deprecated": False,
    "decision": {"decision": True},
    "aliases": [],
    "extra": {"source": "https://openrouter.ai/api/v1/models"},
}


def _seed_previous(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "openrouter.json"
    previous = {
        "models": [
            dict(CLEF_PREVIOUS),
            {"model_id": "typesafe/jev-1.13", "deprecated": False, "extra": {}},
        ]
    }
    out.write_text(json.dumps(previous), encoding="utf-8")
    monkeypatch.setattr(updater, "OUT", out)
    monkeypatch.setattr(updater, "INSTALLED", out)
    monkeypatch.setattr(updater, "fetch_models", lambda: [dict(CHAT_MODEL)])
    monkeypatch.setattr(updater, "fetch_frontend_models", list)
    return out


def test_refresh_retires_curated_route_absent_from_every_roster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _seed_previous(tmp_path, monkeypatch)
    monkeypatch.setattr(updater, "fetch_decision_models", lambda: [dict(JEV_113)])

    updater.main()

    catalog = json.loads(out.read_text(encoding="utf-8"))
    by_id = {row["model_id"]: row for row in catalog["models"]}
    # Absent from the API, the frontend list, and the Decisions roster:
    # retired (carried marked deprecated for the refresh pipeline to
    # drop and tombstone), not retained as a live route.
    assert by_id["cloudflare/clef"]["deprecated"] is True
    assert (
        by_id["cloudflare/clef"]["extra"]["not_listed_in_current_provider_refresh"]
        is True
    )
    # Still on the roster: refreshed as a live record.
    assert by_id["typesafe/jev-1.13"]["deprecated"] is False
    assert by_id["typesafe/jev-1.13"]["decision"]["question_kinds"] == [
        "choice",
        "score",
        "noul",
    ]


def test_refresh_failure_retires_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _seed_previous(tmp_path, monkeypatch)
    before = out.read_bytes()

    def failing_roster() -> list[dict]:
        raise RuntimeError("decisions roster fetch failed")

    monkeypatch.setattr(updater, "fetch_decision_models", failing_roster)

    with pytest.raises(RuntimeError, match="decisions roster fetch failed"):
        updater.main()
    # The refresh stopped before any write: the previously cataloged
    # route was not retired on the basis of a failed fetch.
    assert out.read_bytes() == before


def test_plural_modality_spellings_are_normalized() -> None:
    raw = dict(CHAT_MODEL)
    raw["architecture"] = {
        "input_modalities": ["text"],
        "output_modalities": ["embeddings"],
    }

    row = updater.map_model(raw)

    assert row["output_modalities"] == ["embedding"]
    # The embedding classification still applies after normalization.
    assert row["supports_chat_completion"] is False


def test_mixed_decision_spellings_collapse_to_one() -> None:
    raw = dict(GROUNDHOG)
    raw["architecture"] = {
        **GROUNDHOG["architecture"],
        "output_modalities": ["decision", "decisions"],
    }

    row = updater.map_model(raw)

    assert row["output_modalities"] == ["decision"]
    assert row["decision"]["decision"] is True
