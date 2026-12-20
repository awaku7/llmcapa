from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UPDATER_PATH = ROOT / "scripts" / "_update_fal.py"
_SPEC = importlib.util.spec_from_file_location("fal_updater", UPDATER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
fal_updater = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fal_updater)


def _item(endpoint_id: str, category: str, **metadata_overrides) -> dict:
    metadata = {
        "display_name": endpoint_id.replace("/", " "),
        "category": category,
        "description": "Official endpoint description",
        "status": "active",
        "kind": "inference",
        "model_url": f"https://fal.run/{endpoint_id}",
        "tags": ["official"],
    }
    metadata.update(metadata_overrides)
    return {"endpoint_id": endpoint_id, "metadata": metadata}


def test_build_video_endpoint_maps_documented_task_and_metadata() -> None:
    record = fal_updater.build_record(
        _item("fal-ai/example/text-to-video", "text-to-video"),
        checked_at="2026-11-01",
    )

    assert record is not None
    assert record["provider"] == "fal"
    assert record["model_id"] == "fal-ai/example/text-to-video"
    assert record["input_modalities"] == ["text"]
    assert record["output_modalities"] == ["video"]
    assert record["media_model_type"] == "text-to-video"
    assert record["video"]["text_to_video"] is True
    assert record["context_window"] == record["max_output_tokens"] == 0
    assert record["pricing"] is None
    assert record["supports_chat_completion"] is False
    assert record["supports_function_calling"] is None
    assert record["extra"]["official_description"] == "Official endpoint description"


def test_build_image_input_does_not_infer_image_generation() -> None:
    record = fal_updater.build_record(
        _item("fal-ai/example/image-to-text", "image-to-text"),
        checked_at="2026-11-01",
    )

    assert record is not None
    assert record["input_modalities"] == ["image"]
    assert record["output_modalities"] == ["text"]
    assert record["supports_vision"] is True
    assert record["image"]["generation"] is None
    assert record["image"]["accepts_image_input"] is True


def test_build_spatial_endpoint_does_not_invent_3d_modality() -> None:
    record = fal_updater.build_record(
        _item("fal-ai/example/image-to-3d", "image-to-3d"),
        checked_at="2026-11-01",
    )

    assert record is not None
    assert record["input_modalities"] == ["image"]
    assert record["output_modalities"] == []
    assert record["spatial"]["supports_3d"] is True
    assert "3d" not in record["output_modalities"]


def test_scheduled_retirement_does_not_deprecate_an_active_endpoint() -> None:
    item = _item(
        "fal-ai/example/text-to-video",
        "text-to-video",
        status="active",
    )
    item["retires_at"] = "2027-01-01T00:00:00Z"
    record = fal_updater.build_record(item, checked_at="2026-11-01")

    assert record is not None
    assert record["deprecated"] is False
    assert record["extra"]["retires_at"] == "2027-01-01T00:00:00Z"


def test_non_inference_items_are_ignored() -> None:
    item = _item("fal-ai/example/app", "text-to-text", kind="app")
    assert fal_updater.build_record(item, checked_at="2026-11-01") is None


def test_fetch_inventory_follows_cursor_and_deduplicates_moving_pages(monkeypatch) -> None:
    pages = {
        None: {
            "models": [_item("fal-ai/a", "text-to-image")],
            "has_more": True,
            "next_cursor": "cursor-1",
        },
        "cursor-1": {
            "models": [
                _item("fal-ai/a", "text-to-image"),
                _item("fal-ai/b", "text-to-video"),
            ],
            "has_more": False,
            "next_cursor": None,
        },
    }
    calls = []

    def fake_fetch_page(cursor=None, *, page_size):
        calls.append((cursor, page_size))
        return pages[cursor]

    monkeypatch.setattr(fal_updater, "fetch_page", fake_fetch_page)
    monkeypatch.setattr(fal_updater, "REQUEST_DELAY_SECONDS", 0)

    items = fal_updater.fetch_inventory(page_size=2)
    assert [item["endpoint_id"] for item in items] == ["fal-ai/a", "fal-ai/b"]
    assert calls == [(None, 2), ("cursor-1", 2)]


def test_fetch_inventory_rejects_repeated_cursor(monkeypatch) -> None:
    def fake_fetch_page(cursor=None, *, page_size):
        return {
            "models": [_item("fal-ai/a", "text-to-image")],
            "has_more": True,
            "next_cursor": "same-cursor",
        }

    monkeypatch.setattr(fal_updater, "fetch_page", fake_fetch_page)
    monkeypatch.setattr(fal_updater, "REQUEST_DELAY_SECONDS", 0)
    with pytest.raises(RuntimeError, match="repeated cursor"):
        fal_updater.fetch_inventory(page_size=2)


def test_merge_marks_missing_prior_models_deprecated_and_keeps_current_specs() -> None:
    previous = [
        {
            "provider": "fal",
            "model_id": "fal-ai/gone",
            "context_window": 0,
            "max_output_tokens": 0,
            "deprecated": False,
            "extra": {"review_note": "preserve"},
        }
    ]
    rows = fal_updater.merge_records(
        [_item("fal-ai/new", "text-to-image")],
        previous,
        checked_at="2026-11-01",
    )
    by_id = {row["model_id"]: row for row in rows}
    assert by_id["fal-ai/gone"]["deprecated"] is True
    assert by_id["fal-ai/gone"]["extra"]["not_in_current_official_inventory"] is True
    assert by_id["fal-ai/gone"]["extra"]["review_note"] == "preserve"
    assert by_id["fal-ai/new"]["deprecated"] is False


def test_fetch_inventory_rejects_invalid_page_size() -> None:
    with pytest.raises(ValueError, match="page_size"):
        fal_updater.fetch_inventory(page_size=101)
