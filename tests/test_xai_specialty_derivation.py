"""Tests for deriving xAI Imagine / Voice specialty entries from docs.x.ai."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_xai

OVERVIEW = """\
# Models

### Text API Pricing

| Model | Context | Input / 1M tokens | Cached input / 1M tokens | Output / 1M tokens |
| --- | --- | --- | --- | --- |
| grok-4.7 (< 200k prompt tokens) | 500k | $2.00 | $0.50 | $6.00 |

### Image & Video Pricing

| Model | Cost |
| --- | --- |
| grok-imagine-image | $0.02 / image |
| grok-imagine-image-2.0 | $0.04 / image |
| grok-imagine-video | $0.050 / sec |
| grok-imagine-video-1.5-lite | $0.020 / sec |

### Voice Pricing

| Mode | Cost |
| --- | --- |
| Speech to Speech (grok-voice-3.0) | $0.08 / min ($4.80 / hr)<br />$0.004 / text input |
| Speech to Speech (grok-voice-2.0) — Deprecated | $0.05 / min ($3.00 / hr)<br />$0.004 / text input |
| Speech to Text | $0.10 / hr (REST), $0.20 / hr (Streaming) |
| Text to Speech | $15.00 / 1M chars |

## Which model should I choose?
"""

IMAGE_PAGE = """\
# grok-imagine-image

## At a glance

- **Modalities:** text, image → image
- **Model name:** `grok-imagine-image`
- **Aliases:** `grok-imagine-image-2026-03-02`
- **Batch API:** Supported

## Pricing

- **Output:** $0.02 per image
"""

VIDEO_LITE_PAGE = """\
# grok-imagine-video-1.5-lite

## At a glance

- **Modalities:** text, image → video
- **Model name:** `grok-imagine-video-1.5-lite`
- **Batch API:** Supported

## Pricing

- **Output:** $0.020 per second
"""

GENERATION_GUIDE = """\
### Resolution

You can specify different resolutions of the output image with the `resolution` parameter. Currently supported image resolutions are:

* `1k` (default when omitted)
* `2k`

### Quality
"""


VIDEO_GUIDE = """\
### Resolution

| Resolution | Description |
|------------|-------------|
| `1080p` | Full HD quality |
| `720p` | HD quality |
| `480p` | Standard definition, faster processing (default) |

**Note:** `grok-imagine-video-1.5` renders `1080p` natively for text-to-video and image-to-video; reference-to-video goes up to `720p`. `grok-imagine-video-1.5-lite` reaches 1080p for text-to-video and image-to-video by upscaling 720p. `grok-imagine-video` supports up to 720p.

### Audio
"""


def test_parse_imagine_video_prices_reads_only_the_specialty_table():
    prices = _update_xai.parse_imagine_video_prices(OVERVIEW)
    assert prices == {
        "grok-imagine-image": (0.02, "image"),
        "grok-imagine-image-2.0": (0.04, "image"),
        "grok-imagine-video": (0.05, "second"),
        "grok-imagine-video-1.5-lite": (0.02, "second"),
    }


def test_parse_voice_prices_uses_the_current_speech_to_speech_row():
    prices = _update_xai.parse_voice_prices(OVERVIEW)
    assert prices == {
        "voice_agent_per_hour": 4.80,
        "stt_batch_per_hour": 0.10,
        "stt_stream_per_hour": 0.20,
        "tts_per_1m_chars": 15.00,
    }


def test_parse_specialty_page_splits_modalities():
    page = _update_xai.parse_specialty_page(VIDEO_LITE_PAGE)
    assert page == {
        "model_id": "grok-imagine-video-1.5-lite",
        "input_modalities": ["text", "image"],
        "output_modalities": ["video"],
    }


def test_parse_specialty_page_fails_closed_without_modalities():
    with pytest.raises(ValueError):
        _update_xai.parse_specialty_page("# grok-imagine-video\n")


def test_parse_image_resolutions_uppercases_guide_values():
    assert _update_xai.parse_image_resolutions(GENERATION_GUIDE) == ["1K", "2K"]


def test_parse_video_resolutions_caps_each_model_by_its_note_sentence():
    assert _update_xai.parse_video_resolutions(VIDEO_GUIDE, "grok-imagine-video") == [
        "480p",
        "720p",
    ]
    assert _update_xai.parse_video_resolutions(
        VIDEO_GUIDE, "grok-imagine-video-1.5"
    ) == ["480p", "720p", "1080p"]
    assert _update_xai.parse_video_resolutions(
        VIDEO_GUIDE, "grok-imagine-video-1.5-lite"
    ) == ["480p", "720p", "1080p"]
    assert _update_xai.parse_video_resolutions(VIDEO_GUIDE, "grok-unknown") == []


def _stub_fetch(monkeypatch, pages: dict[str, str | None]):
    monkeypatch.setattr(_update_xai, "_fetch_docs", lambda url: pages.get(url))


def test_fetch_specialty_specs_derives_imagine_and_voice(monkeypatch):
    pages = {
        _update_xai.MODELS_OVERVIEW: OVERVIEW,
        _update_xai.MODEL_PAGE.format(model_id="grok-imagine-image"): IMAGE_PAGE,
        _update_xai.MODEL_PAGE.format(
            model_id="grok-imagine-video-1.5-lite"
        ): VIDEO_LITE_PAGE,
        _update_xai.IMAGE_GENERATION_SOURCE: GENERATION_GUIDE,
        _update_xai.VIDEO_GENERATION_SOURCE: VIDEO_GUIDE,
    }
    _stub_fetch(monkeypatch, pages)
    specs = {spec["model_id"]: spec for spec in _update_xai.fetch_specialty_specs()}
    # Models whose pages cannot be fetched are left out, not guessed.
    assert set(specs) == {
        "grok-imagine-image",
        "grok-imagine-video-1.5-lite",
        "grok-voice-agent",
        "grok-tts",
        "grok-stt-batch",
        "grok-stt-stream",
    }
    image = specs["grok-imagine-image"]
    assert image["display_name"] == "Grok Imagine Image"
    assert image["extra"]["price_per_image"] == 0.02
    assert image["extra"]["resolutions"] == ["1K", "2K"]
    lite = specs["grok-imagine-video-1.5-lite"]
    assert lite["display_name"] == "Grok Imagine Video 1.5 Lite"
    assert lite["extra"]["price_per_second"] == 0.02
    assert lite["extra"]["resolutions"] == ["480p", "720p", "1080p"]
    assert specs["grok-voice-agent"]["extra"]["price_per_hour"] == 4.80
    assert specs["grok-tts"]["extra"]["price_per_1m_chars"] == 15.00


def test_fetch_specialty_specs_returns_nothing_without_the_overview(monkeypatch):
    _stub_fetch(monkeypatch, {})
    assert _update_xai.fetch_specialty_specs() == []


def test_build_retains_previous_specialty_rows_when_docs_are_unreachable(
    monkeypatch, tmp_path
):
    previous_specialty = {
        "provider": "xai",
        "model_id": "grok-tts",
        "display_name": "Grok Text to Speech",
        "supports_chat_completion": False,
        "extra": {"price_per_1m_chars": 15.0, "unit": "1m_chars"},
    }
    previous_chat = {
        "provider": "xai",
        "model_id": "grok-4.7",
        "display_name": "Grok 4.7",
        "supports_chat_completion": True,
        "extra": {},
    }
    out = tmp_path / "xai.json"
    out.write_text(
        json.dumps({"models": [previous_specialty, previous_chat]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(_update_xai, "OUT", out)
    monkeypatch.setattr(_update_xai, "LISTMODELS_FALLBACK", False)
    monkeypatch.setattr(_update_xai, "load_listmodels", list)
    monkeypatch.setattr(_update_xai, "fetch_docs_metadata", lambda ids: {})
    monkeypatch.setattr(_update_xai, "fetch_specialty_specs", list)

    models = _update_xai.build()
    assert [m["model_id"] for m in models] == ["grok-tts"]


def test_fetch_specialty_specs_skips_image_models_without_the_guide(monkeypatch):
    pages = {
        _update_xai.MODELS_OVERVIEW: OVERVIEW,
        _update_xai.MODEL_PAGE.format(model_id="grok-imagine-image"): IMAGE_PAGE,
        _update_xai.MODEL_PAGE.format(
            model_id="grok-imagine-video-1.5-lite"
        ): VIDEO_LITE_PAGE,
        # IMAGE_GENERATION_SOURCE absent: the guide cannot be fetched.
    }
    _stub_fetch(monkeypatch, pages)
    specs = {spec["model_id"] for spec in _update_xai.fetch_specialty_specs()}
    # Image models are left out so build() retains their previous
    # rows (including the confirmed resolution list); the video guide
    # is absent here too, so video models are retained the same way.
    # The rest of the derivation is unaffected.
    assert "grok-imagine-image" not in specs
    assert "grok-imagine-video-1.5-lite" not in specs
    assert "grok-tts" in specs


def test_specialty_row_retains_previous_image_block():
    spec = {
        "model_id": "grok-imagine-image-2.0",
        "display_name": "Grok Imagine Image 2.0",
        "input_modalities": ["text", "image"],
        "output_modalities": ["image"],
        "extra": {"price_per_image": 0.04, "unit": "image", "source": "x"},
    }
    previous = {"image": {"generation": True, "max_outputs": 10}}
    row = _update_xai.specialty_row(spec, previous=previous)
    assert row["image"] == {"generation": True, "max_outputs": 10}
