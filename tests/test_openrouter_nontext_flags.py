"""OpenRouter chat flags follow the model's output modalities.

Chat Completions and the Responses transport answer with text, so a
model that outputs no text (speech, transcription, video, rerank,
embeddings, 3D) is not a chat model: OpenRouter serves those through
dedicated endpoints. Image-only models cannot be decided from the
output list — some are served only by the Images API, others also
answer Chat Completions — so they are decided by the models API's
endpoints filter (the IDs served through each surface), and keep
their flags unverified when that list was not fetched.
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


def test_image_only_models_keep_chat_flags_when_membership_unknown() -> None:
    # Without the endpoints lists the image flags cannot be verified
    # per model, so they keep their previous value instead of a guess.
    row = updater.map_model(_raw("example/image", ["image"]))
    assert row["supports_chat_completion"] is True
    assert row["supports_responses_api"] is True


def test_image_only_models_follow_endpoints_membership() -> None:
    served = updater.map_model(
        _raw("example/image", ["image"]),
        chat_ids={"example/image"},
        response_ids={"example/image"},
    )
    assert served["supports_chat_completion"] is True
    assert served["supports_responses_api"] is True

    images_only = updater.map_model(
        _raw("example/image", ["image"]), chat_ids=set(), response_ids=set()
    )
    for flag in CHAT_FLAGS:
        assert images_only[flag] is False, flag

    chat_only = updater.map_model(
        _raw("example/image", ["image"]),
        chat_ids={"example/image"},
        response_ids=set(),
    )
    assert chat_only["supports_chat_completion"] is True
    assert chat_only["supports_responses_api"] is False


def test_snapshot_mapper_follows_the_same_rule() -> None:
    speech = snapshot_updater.map_record(_raw("example/speech", ["speech"]))
    assert speech["supports_chat_completion"] is False
    assert speech["supports_responses_api"] is False
    assert speech["supports_streaming"] is False
    # Function calling and JSON mode follow chat here too, even when
    # the API lists tools / response_format among the parameters.
    assert speech["supports_function_calling"] is False
    assert speech["supports_json_mode"] is False
    text = snapshot_updater.map_record(_raw("example/text", ["text"]))
    assert text["supports_chat_completion"] is True
    assert text["supports_function_calling"] is True


def test_snapshot_mapper_image_membership() -> None:
    row = snapshot_updater.map_record(
        _raw("example/image", ["image"]), chat_ids=set(), response_ids=set()
    )
    assert row["supports_chat_completion"] is False
    assert row["supports_responses_api"] is False


def test_catalog_has_no_chat_flags_on_nontext_openrouter_models() -> None:
    data = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "openrouter.json").read_text(
            encoding="utf-8"
        )
    )
    offenders = []
    for row in data["models"]:
        out = row.get("output_modalities") or []
        if "text" in out:
            continue
        for flag in CHAT_FLAGS:
            if row.get(flag):
                offenders.append((row["model_id"], flag))
    assert offenders == []
