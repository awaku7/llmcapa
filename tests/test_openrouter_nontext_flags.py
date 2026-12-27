"""OpenRouter chat flags follow the model's output modalities.

Chat Completions and the Responses transport answer with text, so a
model that outputs no text (speech, transcription, video, rerank,
embeddings, 3D) is not a chat model: OpenRouter serves those through
dedicated endpoints. Image-only models are the documented exception —
some of them are served through Chat Completions too, and the models
API does not say which — so they keep the chat flags for now.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

SPEC = importlib.util.spec_from_file_location(
    "_update_openrouter_nontext_tests", SCRIPTS / "_update_openrouter.py"
)
assert SPEC is not None and SPEC.loader is not None
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)

sys.path.insert(0, str(SCRIPTS))
try:
    import update_catalog_from_openrouter as snapshot_updater
finally:
    sys.path.remove(str(SCRIPTS))

CHAT_FLAGS = (
    "supports_chat_completion",
    "supports_responses_api",
    "supports_streaming",
    "supports_function_calling",
    "supports_json_mode",
)


def _raw(model_id: str, output_modalities: list[str]) -> dict:
    return {
        "id": model_id,
        "name": model_id,
        "context_length": 8192,
        "architecture": {
            "input_modalities": ["text"],
            "output_modalities": output_modalities,
            "tokenizer": "Other",
        },
        "pricing": {"prompt": "0.000001", "completion": "0.000002"},
        "top_provider": {"max_completion_tokens": 1024},
        "supported_parameters": ["tools", "response_format"],
    }


@pytest.mark.parametrize(
    "output_modalities",
    [["speech"], ["transcription"], ["video"], ["rerank"], ["embedding"], ["3d"]],
)
def test_nontext_output_models_are_not_chat_models(output_modalities) -> None:
    row = updater.map_model(_raw("example/nontext", output_modalities))
    for flag in CHAT_FLAGS:
        assert row[flag] is False, flag


@pytest.mark.parametrize(
    "output_modalities",
    [["text"], ["image", "text"], ["audio", "text"], ["text", "video"]],
)
def test_text_output_models_stay_chat_models(output_modalities) -> None:
    row = updater.map_model(_raw("example/text", output_modalities))
    assert row["supports_chat_completion"] is True
    assert row["supports_responses_api"] is True
    assert row["supports_streaming"] is True


def test_image_only_models_keep_chat_flags_unverified() -> None:
    # OpenRouter's image guide says some image-only models are served
    # only by the Images API while others also support Chat
    # Completions; the models API does not distinguish them, so the
    # flags stay as they are until that is verifiable per model.
    row = updater.map_model(_raw("example/image", ["image"]))
    assert row["supports_chat_completion"] is True
    assert row["supports_responses_api"] is True


def test_snapshot_mapper_follows_the_same_rule() -> None:
    speech = snapshot_updater.map_record(_raw("example/speech", ["speech"]))
    assert speech["supports_chat_completion"] is False
    assert speech["supports_responses_api"] is False
    assert speech["supports_streaming"] is False
    text = snapshot_updater.map_record(_raw("example/text", ["text"]))
    assert text["supports_chat_completion"] is True


def test_catalog_has_no_chat_flags_on_nontext_openrouter_models() -> None:
    data = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "openrouter.json").read_text(
            encoding="utf-8"
        )
    )
    offenders = []
    for row in data["models"]:
        out = row.get("output_modalities") or []
        if "text" in out or "image" in out:
            continue
        for flag in CHAT_FLAGS:
            if row.get(flag):
                offenders.append((row["model_id"], flag))
    assert offenders == []
