from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _load_provider_updater(name: str):
    path = SCRIPTS / "provider_updates" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_updater_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


FISH_PRICING = r"""
### Text-to-Speech (TTS) Models

| Model Name | Price (USD) |
| - | - |
| `s3-pro` (recommended) | \$15.00 / M UTF-8 bytes |
| `s3-pro-free` | \$0.00 / M UTF-8 bytes |
| `drama-3` | \$50.00 / M UTF-8 bytes |
| `s2.1-pro` | \$15.00 / M UTF-8 bytes |
| `s2-pro` | \$15.00 / M UTF-8 bytes |


### Automatic Speech Recognition (ASR) Models

S1 was retired on December 31, 2026. Requests that specify `s1` are served by `s3-pro` and billed as `s3-pro`, at the same list price.

| Model Name | Price through December 31, 2026 (USD) | Price from January 1, 2027 (USD) |
| - | - | - |
| `transcribe-2-pro` (recommended) | \$0.06 / audio hour (launch price) | \$0.16 / audio hour |
| `transcribe-1-pro` | \$0.36 / audio hour | \$0.36 / audio hour |
| `transcribe-1` | \$0.36 / audio hour | Retired: served and billed as `transcribe-2-pro` |
| `transcribe-stream-2` (Realtime ASR, recommended) | \$0.12 / session hour (launch price) | \$0.26 / session hour |
| Pro speaker diarization (`results.diarization_mode: "pro"` add-on for `transcribe-stream-2`) | +\$0.06 / session hour | +\$0.06 / session hour |
| `transcribe-stream-1` (Realtime ASR) | \$0.36 / session hour | \$0.36 / session hour |

### Duplex API

| Model Name | Price (USD) |
| - | - |
| `live-3` (`wss://api.fish.audio/v1/duplex/converse`) | \$1.00 / session hour |

### Fish Realtime

| Model Name | Price (USD) |
| - | - |
| `realtime-1-mini` (`wss://api.fish.audio/v1/realtime`) | \$1.20 / session hour |

| Model & Token Bucket (`realtime-1-mini`) | Price (USD / 1M tokens) | Notes |
| - | -: | - |
| Text input (uncached) | \$1.00 | Uncached prompt text |
| Cached input (text + audio) | \$0.15 | Prefix cache hits |
| Audio input (uncached) | \$8.00 | Uncached input audio |
| Text output (including reasoning) | \$3.00 | Completion text |
| Audio output | \$20.00 | Reply speech |

### Voice Design

| Model Name | Price (USD) |
| - | - |
| `voice-design-1` | \$0.01 / successful API request |
"""


def test_fish_pricing_current_rates():
    updater = _load_provider_updater("fish-audio")
    prices = updater.parse_pricing(FISH_PRICING, today=date(2026, 12, 28))
    assert prices["s3-pro"] == {"price_per_1m_bytes": 15.0}
    assert prices["s3-pro-free"] == {"price_per_1m_bytes": 0.0}
    assert prices["s1"] == {"price_per_1m_bytes": 15.0}
    assert prices["drama-3"] == {"price_per_1m_bytes": 50.0}
    assert prices["transcribe-2-pro"] == {"price_per_hour": 0.06}
    assert prices["transcribe-stream-2"] == {"price_per_session_hour": 0.12}
    assert prices["live-3"] == {"price_per_session_hour": 1.0}
    assert prices["voice-design-1"] == {"price_per_request": 0.01}
    realtime = prices["realtime-1-mini"]
    assert realtime["price_per_session_hour"] == 1.2
    assert realtime["token_pricing"] == {
        "input_per_1m": 1.0,
        "cached_input_per_1m": 0.15,
        "audio_input_per_1m": 8.0,
        "output_per_1m": 3.0,
        "audio_output_per_1m": 20.0,
    }


def test_fish_pricing_dated_asr_rates_resolve_by_run_date():
    updater = _load_provider_updater("fish-audio")
    prices = updater.parse_pricing(FISH_PRICING, today=date(2027, 2, 1))
    assert prices["transcribe-2-pro"] == {"price_per_hour": 0.16}
    assert prices["transcribe-stream-2"] == {"price_per_session_hour": 0.26}
    # transcribe-1 is retired from 2027: no price of its own anymore.
    assert prices["transcribe-1"] == {}


def test_fish_pricing_missing_model_fails_closed():
    updater = _load_provider_updater("fish-audio")
    broken = FISH_PRICING.replace("`drama-3`", "`drama-x`")
    with pytest.raises(ValueError, match="drama-3"):
        updater.parse_pricing(broken, today=date(2026, 12, 28))


def test_fish_inventory_record_shapes():
    updater = _load_provider_updater("fish-audio")
    records = updater.parse_inventory(
        FISH_PRICING, today=date(2026, 12, 28), checked_at="2026-12-28"
    )
    by_id = {record["model_id"]: record for record in records}
    assert len(records) == 14

    s3 = by_id["s3-pro"]
    assert s3["provider"] == "fish-audio"
    assert s3["pricing"] is None
    assert s3["extra"]["price_per_1m_bytes"] == 15.0
    assert s3["output_modalities"] == ["speech"]
    assert s3["audio"]["voice_cloning"] is True
    assert s3["audio"]["checked_at"] == "2026-12-28"

    realtime = by_id["realtime-1-mini"]
    assert realtime["pricing"]["cached_input_per_1m"] == 0.15
    assert realtime["extra"]["audio_input_per_1m"] == 8.0
    assert realtime["supports_chat_completion"] is True

    assert by_id["s1"]["deprecated"] is True
    assert by_id["transcribe-1"]["deprecated"] is True


def _elevenlabs_pages(updater) -> tuple[str, str]:
    models = "\n".join(
        str(spec["model_id"])
        for spec in updater.MODEL_SPECS
        if spec.get("roster") != "dubbing"
    )
    dubbing = "\n".join(
        str(spec["model_id"])
        for spec in updater.MODEL_SPECS
        if spec.get("roster") == "dubbing"
    )
    return models, dubbing


def test_elevenlabs_inventory_record_shapes():
    updater = _load_provider_updater("elevenlabs")
    models_page, dubbing_page = _elevenlabs_pages(updater)
    records = updater.parse_inventory(
        models_page, dubbing_page, checked_at="2026-12-28"
    )
    by_id = {record["model_id"]: record for record in records}
    assert len(records) == 33

    v4 = by_id["eleven_v4"]
    assert v4["provider"] == "elevenlabs"
    assert v4["pricing"] is None
    # $0.08 per 1,000 characters on the official pricing page.
    assert v4["extra"]["price_per_1m_chars"] == 80.0
    assert v4["extra"]["max_characters_per_request"] == 100000
    assert v4["audio"]["voice_cloning"] is True

    # Unpublished API prices stay absent instead of being guessed.
    assert "price_per_1m_chars" not in by_id["eleven_multilingual_v1"]["extra"]
    assert "price_per_hour" not in by_id["scribe_v1"]["extra"]
    assert "price_per_minute" not in by_id["eleven_ttv_v4"]["extra"]

    assert by_id["scribe_v3"]["extra"]["price_per_hour"] == 0.20
    assert by_id["scribe_v3"]["audio"]["speaker_count_max"] == 32
    assert by_id["music_v2"]["extra"]["price_per_minute"] == 0.15
    assert by_id["dubbing_v2.5"]["extra"]["price_per_minute"] == 2.20
    assert by_id["eleven_multilingual_sts_v2"]["aliases"] == [
        "eleven_voice_changer_v1_multilingual"
    ]

    realtime = by_id["eleven_realtime_v1_max"]
    assert realtime["pricing"] == {
        "input_per_1m": 1.80,
        "output_per_1m": 9.00,
        "currency": "USD",
    }
    assert by_id["music_v1"]["deprecated"] is True
    assert by_id["eleven_text_to_sound_v2"]["deprecated"] is True


def test_elevenlabs_roster_verification_fails_closed():
    updater = _load_provider_updater("elevenlabs")
    models_page, dubbing_page = _elevenlabs_pages(updater)
    with pytest.raises(ValueError, match="eleven_v4"):
        updater.parse_inventory(
            models_page.replace("eleven_v4", "eleven_v9"),
            dubbing_page,
            checked_at="2026-12-28",
        )
    with pytest.raises(ValueError, match="dubbing_v2"):
        updater.parse_inventory(
            models_page,
            dubbing_page.replace("dubbing_v2", "dubbing_v9"),
            checked_at="2026-12-28",
        )


def test_elevenlabs_roster_match_needs_a_whole_identifier():
    updater = _load_provider_updater("elevenlabs")
    models_page, dubbing_page = _elevenlabs_pages(updater)
    # Drop only the standalone eleven_v4 line. eleven_v4_turbo stays on
    # the page, so a substring check would wrongly pass.
    page_without_v4 = models_page.replace("eleven_v4\n", "", 1)
    assert "eleven_v4_turbo" in page_without_v4
    with pytest.raises(ValueError, match="eleven_v4"):
        updater.parse_inventory(page_without_v4, dubbing_page, checked_at="2026-12-28")


def test_fish_merge_drops_stale_price_keys():
    updater = _load_provider_updater("fish-audio")
    previous = updater.parse_inventory(
        FISH_PRICING, today=date(2026, 12, 28), checked_at="2026-12-28"
    )
    for record in previous:
        if record["model_id"] == "s3-pro":
            record["extra"]["curated_note"] = "kept"
    current = updater.parse_inventory(
        FISH_PRICING, today=date(2027, 2, 1), checked_at="2027-02-01"
    )
    merged = {
        record["model_id"]: record
        for record in updater.merge_inventory(
            current, previous, checked_at="2027-02-01"
        )
    }
    # transcribe-1 is retired from 2027: its old hourly rate must not
    # survive the merge under a fresh checked_at.
    assert "price_per_hour" not in merged["transcribe-1"]["extra"]
    # Live prices and unrelated curated keys still carry over.
    assert merged["s3-pro"]["extra"]["price_per_1m_bytes"] == 15.0
    assert merged["s3-pro"]["extra"]["curated_note"] == "kept"
    assert merged["transcribe-2-pro"]["extra"]["price_per_hour"] == 0.16


def test_elevenlabs_merge_drops_stale_price_keys():
    updater = _load_provider_updater("elevenlabs")
    models_page, dubbing_page = _elevenlabs_pages(updater)
    previous = updater.parse_inventory(
        models_page, dubbing_page, checked_at="2026-12-28"
    )
    for record in previous:
        if record["model_id"] == "scribe_v1":
            record["extra"]["price_per_hour"] = 0.20
    current = updater.parse_inventory(
        models_page, dubbing_page, checked_at="2026-12-29"
    )
    merged = {
        record["model_id"]: record
        for record in updater.merge_inventory(
            current, previous, checked_at="2026-12-29"
        )
    }
    # scribe_v1 has no published price; an injected stale one must go.
    assert "price_per_hour" not in merged["scribe_v1"]["extra"]
    assert merged["eleven_v4"]["extra"]["price_per_1m_chars"] == 80.0
