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


def _previous_image_record(**flags: bool) -> dict:
    record = {
        "model_id": "vendor/image-only",
        "output_modalities": ["image"],
        "supports_chat_completion": True,
        "supports_responses_api": True,
        "supports_streaming": True,
        "supports_function_calling": True,
        "supports_json_mode": True,
    }
    record.update(flags)
    return record


def test_preserve_keeps_verified_image_flags_when_membership_unavailable() -> None:
    previous = _previous_image_record(
        supports_chat_completion=False,
        supports_responses_api=False,
        supports_streaming=False,
        supports_function_calling=False,
        supports_json_mode=False,
    )
    mapped = updater.map_model(_raw("vendor/image-only", ["image"]))
    assert mapped["supports_chat_completion"] is True  # unverified default
    merged = updater.preserve_openrouter_metadata(mapped, previous)
    for flag in CHAT_FLAGS + ("supports_function_calling", "supports_json_mode"):
        assert merged[flag] is False, flag


def test_preserve_keeps_true_image_flags_when_membership_unavailable() -> None:
    previous = _previous_image_record()
    merged = updater.preserve_openrouter_metadata(
        updater.map_model(_raw("vendor/image-only", ["image"])), previous
    )
    for flag in CHAT_FLAGS:
        assert merged[flag] is True, flag


def test_preserve_does_not_restore_when_membership_was_fetched() -> None:
    previous = _previous_image_record()
    mapped = updater.map_model(
        _raw("vendor/image-only", ["image"]), chat_ids=set(), response_ids=set()
    )
    merged = updater.preserve_openrouter_metadata(
        mapped, previous, chat_ids=set(), response_ids=set()
    )
    for flag in CHAT_FLAGS:
        assert merged[flag] is False, flag


def test_snapshot_preserve_keeps_verified_image_flags() -> None:
    previous = _previous_image_record(
        supports_chat_completion=False,
        supports_responses_api=False,
        supports_streaming=False,
        supports_function_calling=False,
        supports_json_mode=False,
    )
    entry = snapshot_updater.map_record(_raw("vendor/image-only", ["image"]))
    snapshot_updater.preserve_curated_computer_use(entry, previous)
    for flag in CHAT_FLAGS + ("supports_function_calling", "supports_json_mode"):
        assert entry[flag] is False, flag


def test_snapshot_endpoint_fetch_treats_empty_response_as_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return b'{"data": []}'

    monkeypatch.setattr(
        snapshot_updater.urllib.request, "urlopen", lambda *a, **k: _Response()
    )
    assert snapshot_updater.fetch_endpoint_model_ids("/api/v1/chat/completions") is None
