from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

import llmcapa

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "scripts" / "_scrape_huggingface.py"
_SPEC = importlib.util.spec_from_file_location(
    "huggingface_curated_updater", SCRIPT_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
updater = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(updater)


def _hub_record(model_id: str) -> dict:
    return {
        "id": model_id,
        "private": False,
        "pipeline_tag": "text-generation",
        "downloads": 1,
        "likes": 1,
        "tags": ["text-generation", "conversational"],
        "cardData": {
            "language": list(updater.CURATED_MODEL_LANGUAGES[model_id]),
            "license": "apache-2.0",
            "base_model": "publisher/base-model",
        },
    }


def test_curated_fetch_keeps_first_party_models_below_popularity_cutoffs(monkeypatch):
    calls = []

    class Response:
        def __init__(self, model_id):
            self.status_code = 200
            self.headers = {}
            self.model_id = model_id

        def json(self):
            record = _hub_record(self.model_id)
            if self.model_id in updater.CURATED_TASK_OVERRIDES:
                record["pipeline_tag"] = None
                record["cardData"].pop("pipeline_tag", None)
            return record

    class Session:
        def get(self, url, **kwargs):
            model_id = url.removeprefix(updater.API_BASE + "/")
            calls.append((model_id, kwargs))
            return Response(model_id)

        def close(self):
            pass

    monkeypatch.setattr(updater.requests, "Session", Session)
    records = updater.fetch_curated_models()

    assert [record["id"] for record in records] == list(updater.CURATED_MODEL_IDS)
    assert len(calls) == len(updater.CURATED_MODEL_IDS)
    assert all(call[1]["params"] == {"expand": "cardData"} for call in calls)
    for record in records:
        assert record["_llmcapa_curated_native_model"] is True
        assert set(record["_llmcapa_language_tags"]) == set(
            updater.CURATED_MODEL_LANGUAGES[record["id"]]
        )
        assert record["pipeline_tag"] == "text-generation"
        assert "license:apache-2.0" in record["tags"]


def test_curated_fetch_rejects_wrong_upstream_language_metadata(monkeypatch):
    model_id = updater.CURATED_MODEL_IDS[0]

    class Response:
        def __init__(self):
            self.status_code = 200
            self.headers = {}

        def json(self):
            record = _hub_record(model_id)
            record["cardData"]["language"] = ["fr"]
            return record

    class Session:
        def get(self, _url, **_kwargs):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(updater.requests, "Session", Session)
    with pytest.raises(RuntimeError, match="language metadata changed or is missing"):
        updater.fetch_curated_models((model_id,))


def test_curated_merge_adds_pinned_models_and_deduplicates_by_repo_id():
    popular = [
        {"id": "org/popular", "likes": 500, "tags": ["text-generation"]},
        {"id": "elyza/ELYZA-Thinking-1.0-llm-jp-4-33b", "likes": 120, "tags": ["old"]},
    ]
    curated = [
        {
            "id": "elyza/ELYZA-Thinking-1.0-llm-jp-4-33b",
            "likes": 12,
            "tags": ["text-generation", "ja", "en"],
            "_llmcapa_curated_native_model": True,
        },
        {
            "id": "inception42/Jais-2-8B-Chat",
            "likes": 34,
            "tags": ["text-generation", "ar", "en"],
        },
    ]

    merged = updater.merge_curated_models(popular, curated)
    by_id = {row["id"].casefold(): row for row in merged}

    assert len(merged) == 3
    assert by_id["elyza/elyza-thinking-1.0-llm-jp-4-33b"]["likes"] == 12
    assert set(by_id["elyza/elyza-thinking-1.0-llm-jp-4-33b"]["tags"]) == {
        "old",
        "text-generation",
        "ja",
        "en",
    }
    assert by_id["inception42/jais-2-8b-chat"]["id"] == "inception42/Jais-2-8B-Chat"


def test_curated_conversion_preserves_publisher_language_and_reasoning_evidence():
    model_id = "elyza/ELYZA-Thinking-1.0-llm-jp-4-33b"
    raw = _hub_record(model_id)
    raw["_llmcapa_language_tags"] = ["en", "ja"]
    raw["_llmcapa_curated_native_model"] = True
    raw["tags"].extend(["reasoning", "license:apache-2.0"])

    row = updater.convert_to_catalog_format([raw])[0]

    assert row["provider"] == "huggingface"
    assert row["model_id"] == model_id
    assert row["input_modalities"] == ["text"]
    assert row["output_modalities"] == ["text"]
    assert row["license_type"] == "apache-2.0"
    assert row["extra"]["language_tags"] == ["en", "ja"]
    assert row["extra"]["curated_native_language_model"] is True
    assert row["extra"]["model_card_url"] == f"https://huggingface.co/{model_id}"


def test_curated_language_models_are_registered_in_the_bundled_catalog():
    expected_languages = {
        "elyza/ELYZA-Diffusion-Base-1.0-Dream-7B": {"en", "ja"},
        "elyza/ELYZA-Diffusion-Instruct-1.0-Dream-7B": {"en", "ja"},
        "elyza/ELYZA-Thinking-1.0-llm-jp-4-32b-a3b": {"en", "ja"},
        "elyza/ELYZA-Thinking-1.0-llm-jp-4-33b": {"en", "ja"},
        "inception42/Jais-2-70B-Chat": {"ar", "en"},
        "inception42/Jais-2-8B-Chat": {"ar", "en"},
    }
    for model_id, languages in expected_languages.items():
        model = llmcapa.get(model_id, provider="huggingface")
        assert model.provider == "huggingface"
        assert set(model.extra["language_tags"]) == languages
        assert model.context_window == 0
        assert model.max_output_tokens == 0
