"""Refresh ElevenLabs models from ElevenLabs' official docs.

Model specs (families, prices, capability blocks) are curated from the
official models page and the official API pricing page
(https://elevenlabs.io/pricing/api), both re-checked at intake. The
updater verifies every spec model still appears on the official models
page (the dubbing ids live in the Dubbing API reference instead) and
fails closed when one is missing, so a roster change surfaces instead
of silently keeping stale records.

Prices use the units ElevenLabs bills in: TTS is per character (stored
as price_per_1m_chars, i.e. the per-1,000-characters price x 1000),
Scribe is per audio hour, and Music / Sound Effects / Voice Changer /
Dubbing / Lipsync are per minute. Models whose API price is not
published (eleven_multilingual_v1, scribe_v1, the Text to Voice design
models) carry no price.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.provider_updates._catalog_io import load_json, save_json
    from scripts.provider_updates._http import fetch_text
except ModuleNotFoundError:  # Running this updater directly by path.
    from _catalog_io import load_json, save_json
    from _http import fetch_text

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "llmcapa" / "data" / "elevenlabs.json"
MODELS_SOURCE = "https://elevenlabs.io/docs/overview/models"
MODELS_URL = MODELS_SOURCE + ".md"
DUBBING_SOURCE = "https://elevenlabs.io/docs/api-reference/dubbing/create-project"
DUBBING_URL = DUBBING_SOURCE + ".md"
PRICING_SOURCE = "https://elevenlabs.io/pricing/api"
TTS_SOURCE = "https://elevenlabs.io/docs/api-reference/text-to-speech/convert"
BASE_URL = "https://api.elevenlabs.io/v1"

_TTS_AUDIO: dict[str, Any] = {
    "speech_generation": True,
    "voice_cloning": True,
    "output_formats": ["mp3", "opus", "pcm", "wav", "alaw", "ulaw"],
    "output_sample_rates_hz": [8000, 16000, 22050, 24000, 32000, 44100, 48000],
    "supports_streaming": True,
    "endpoints": {"speech_generation": True, "streaming": True},
    "source_url": TTS_SOURCE,
    "status": "documented",
    "extra": {
        "voice_cloning": (
            "Instant Voice Cloning works from short samples; Professional "
            "Voice Cloning recommends about 30 minutes of clean audio"
        )
    },
}

_SCRIBE_AUDIO: dict[str, Any] = {
    "transcription": True,
    "diarization": True,
    "accepts_audio_input": True,
    "endpoints": {"transcription": True},
    "source_url": MODELS_SOURCE,
    "status": "documented",
}

_SCRIBE_REALTIME_AUDIO: dict[str, Any] = {
    "transcription": True,
    "accepts_audio_input": True,
    "supports_streaming": True,
    "supports_realtime": True,
    "endpoints": {"transcription": True, "streaming": True, "realtime": True},
    "source_url": MODELS_SOURCE,
    "status": "documented",
}

# kind -> (input_modalities, output_modalities, audio block template)
_KINDS: dict[str, tuple[list[str], list[str], dict[str, Any] | None]] = {
    "tts": (["text"], ["speech"], _TTS_AUDIO),
    "scribe": (["audio"], ["text"], _SCRIBE_AUDIO),
    "scribe_realtime": (["audio"], ["text"], _SCRIBE_REALTIME_AUDIO),
    "music": (
        ["text"],
        ["audio"],
        {
            "music_generation": True,
            "speech_generation": False,
            "max_output_duration_seconds": 300,
            "source_url": PRICING_SOURCE,
            "status": "documented",
        },
    ),
    "sound_effects": (
        ["text"],
        ["audio"],
        {
            "sound_effect_generation": True,
            "speech_generation": False,
            "music_generation": False,
            "source_url": PRICING_SOURCE,
            "status": "documented",
        },
    ),
    "voice_changer": (
        ["audio"],
        ["speech"],
        {
            "accepts_audio_input": True,
            "speech_generation": False,
            "supports_streaming": True,
            "source_url": MODELS_SOURCE,
            "status": "documented",
        },
    ),
    "dubbing": (["video", "audio"], ["video", "audio"], None),
    "lipsync": (["video", "audio"], ["video"], None),
    "voice_design": (
        ["text"],
        ["audio"],
        {"extra": {"api": "text-to-voice"}, "status": "documented"},
    ),
    "realtime": (
        ["audio"],
        ["audio"],
        {
            "speech_generation": True,
            "speech_understanding": True,
            "accepts_audio_input": True,
            "supports_streaming": True,
            "supports_realtime": True,
            "endpoints": {
                "realtime": True,
                "streaming": True,
                "speech_generation": True,
            },
            "source_url": MODELS_SOURCE,
            "status": "documented",
        },
    ),
}

# Prices are USD. price_per_1m_chars is the per-1,000-characters price
# from the official pricing page multiplied by 1000.
MODEL_SPECS: tuple[dict[str, Any], ...] = (
    # Text to Speech
    {
        "model_id": "eleven_v4",
        "display_name": "Eleven v4",
        "kind": "tts",
        "price_per_1m_chars": 80.0,
        "max_characters_per_request": 100000,
    },
    {
        "model_id": "eleven_v4_turbo",
        "display_name": "Eleven v4 Turbo",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
    },
    {
        "model_id": "eleven_v3",
        "display_name": "Eleven v3",
        "kind": "tts",
        "price_per_1m_chars": 80.0,
        "max_characters_per_request": 5000,
    },
    {
        "model_id": "eleven_v3_conversational",
        "display_name": "Eleven v3 Conversational",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
    },
    {
        "model_id": "eleven_multilingual_v2",
        "display_name": "Eleven Multilingual v2",
        "kind": "tts",
        "price_per_1m_chars": 80.0,
        "max_characters_per_request": 10000,
    },
    {
        "model_id": "eleven_flash_v2_5",
        "display_name": "Eleven Flash v2.5",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
        "max_characters_per_request": 40000,
    },
    {
        "model_id": "eleven_flash_v2",
        "display_name": "Eleven Flash v2",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
        "max_characters_per_request": 30000,
    },
    {
        "model_id": "eleven_turbo_v2_5",
        "display_name": "Eleven Turbo v2.5",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
    },
    {
        "model_id": "eleven_turbo_v2",
        "display_name": "Eleven Turbo v2",
        "kind": "tts",
        "price_per_1m_chars": 40.0,
    },
    {
        "model_id": "eleven_multilingual_v1",
        "display_name": "Eleven Multilingual v1",
        "kind": "tts",
        "max_characters_per_request": 10000,
    },
    # Speech to Text (Scribe), priced per audio hour
    {
        "model_id": "scribe_v3",
        "display_name": "Scribe v3",
        "kind": "scribe",
        "price_per_hour": 0.20,
        "audio_extra": {"speaker_count_max": 32},
    },
    {
        "model_id": "scribe_v3_live",
        "display_name": "Scribe v3 Live",
        "kind": "scribe_realtime",
        "price_per_hour": 0.22,
        "audio_extra": {"diarization": True},
    },
    {
        "model_id": "scribe_v2",
        "display_name": "Scribe v2",
        "kind": "scribe",
        "price_per_hour": 0.20,
    },
    {
        "model_id": "scribe_v2_medical",
        "display_name": "Scribe v2 Medical",
        "kind": "scribe",
        "price_per_hour": 0.20,
    },
    {
        "model_id": "scribe_v2_realtime",
        "display_name": "Scribe v2 Realtime",
        "kind": "scribe_realtime",
        "price_per_hour": 0.22,
    },
    {"model_id": "scribe_v1", "display_name": "Scribe v1", "kind": "scribe"},
    # Music, priced per generated minute
    {
        "model_id": "music_v2_5",
        "display_name": "Music v2.5",
        "kind": "music",
        "price_per_minute": 0.15,
    },
    {
        "model_id": "music_v2",
        "display_name": "Music v2",
        "kind": "music",
        "price_per_minute": 0.15,
    },
    {
        "model_id": "music_v1",
        "display_name": "Music v1",
        "kind": "music",
        "price_per_minute": 0.15,
        "deprecated": True,
    },
    # Sound Effects, priced per generated minute
    {
        "model_id": "eleven_text_to_sound_v3",
        "display_name": "Eleven Text to Sound v3",
        "kind": "sound_effects",
        "price_per_minute": 0.12,
    },
    {
        "model_id": "eleven_text_to_sound_v2",
        "display_name": "Eleven Text to Sound v2",
        "kind": "sound_effects",
        "price_per_minute": 0.12,
        "deprecated": True,
    },
    # Voice Changer (speech to speech), priced per minute
    {
        "model_id": "eleven_voice_changer_v2",
        "display_name": "Eleven Voice Changer v2",
        "kind": "voice_changer",
        "price_per_minute": 0.12,
    },
    {
        "model_id": "eleven_multilingual_sts_v2",
        "display_name": "Eleven Multilingual STS v2",
        "kind": "voice_changer",
        "price_per_minute": 0.12,
        "aliases": ["eleven_voice_changer_v1_multilingual"],
    },
    {
        "model_id": "eleven_english_sts_v2",
        "display_name": "Eleven English STS v2",
        "kind": "voice_changer",
        "price_per_minute": 0.12,
        "aliases": ["eleven_voice_changer_v1_english"],
    },
    # Dubbing, priced per source minute per target language
    {
        "model_id": "dubbing_v2.5",
        "display_name": "Dubbing v2.5",
        "kind": "dubbing",
        "price_per_minute": 2.20,
        "roster": "dubbing",
    },
    {
        "model_id": "dubbing_v2",
        "display_name": "Dubbing v2",
        "kind": "dubbing",
        "price_per_minute": 2.20,
        "roster": "dubbing",
    },
    {
        "model_id": "dubbing_v1",
        "display_name": "Dubbing v1",
        "kind": "dubbing",
        "price_per_minute": 0.33,
        "roster": "dubbing",
    },
    # Lipsync, priced per minute at up to 1080p
    {
        "model_id": "eleven_lipsync_v1",
        "display_name": "Eleven Lipsync v1",
        "kind": "lipsync",
        "price_per_minute": 3.30,
    },
    # Voice Design (Text to Voice); no published API dollar price
    {
        "model_id": "eleven_ttv_v4",
        "display_name": "Eleven TTV v4",
        "kind": "voice_design",
    },
    {
        "model_id": "eleven_ttv_v3",
        "display_name": "Eleven TTV v3",
        "kind": "voice_design",
    },
    {
        "model_id": "eleven_multilingual_ttv_v2",
        "display_name": "Eleven Multilingual TTV v2",
        "kind": "voice_design",
    },
    # Realtime speech to speech: per-minute connected audio plus LLM tokens
    {
        "model_id": "eleven_realtime_v1_mini",
        "display_name": "Eleven Realtime v1 Mini",
        "kind": "realtime",
        "price_per_minute": 0.08,
        "token_pricing": {"input_per_1m": 0.20, "output_per_1m": 6.00},
    },
    {
        "model_id": "eleven_realtime_v1_max",
        "display_name": "Eleven Realtime v1 Max",
        "kind": "realtime",
        "price_per_minute": 0.08,
        "token_pricing": {"input_per_1m": 1.80, "output_per_1m": 9.00},
    },
)

_PRICE_KEYS = ("price_per_1m_chars", "price_per_hour", "price_per_minute")


def verify_roster(models_markdown: str, dubbing_markdown: str) -> None:
    """Fail closed when a spec model is gone from the official docs."""
    for spec in MODEL_SPECS:
        model_id = str(spec["model_id"])
        page = dubbing_markdown if spec.get("roster") == "dubbing" else models_markdown
        # Match whole identifiers only: a bare substring check would let
        # eleven_v4 pass on the strength of eleven_v4_turbo alone.
        pattern = rf"(?<![A-Za-z0-9_]){re.escape(model_id)}(?![A-Za-z0-9_])"
        if not re.search(pattern, page):
            raise ValueError(
                f"ElevenLabs official docs no longer list {model_id}; "
                "review MODEL_SPECS before refreshing"
            )


def parse_inventory(
    models_markdown: str,
    dubbing_markdown: str,
    *,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Build ElevenLabs records from the specs after roster verification."""
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    verify_roster(models_markdown, dubbing_markdown)

    records = []
    for spec in MODEL_SPECS:
        model_id = str(spec["model_id"])
        kind = str(spec["kind"])
        inputs, outputs, audio_template = _KINDS[kind]
        extra: dict[str, Any] = {
            "source": MODELS_SOURCE,
            "pricing_source": PRICING_SOURCE,
            "official_source_checked_at": checked_at,
            "base_url": BASE_URL,
            "auth": "api-key",
            "protocol": "elevenlabs",
            "not_listed_in_current_docs": False,
        }
        for key in _PRICE_KEYS:
            if key in spec:
                extra[key] = spec[key]
        if "max_characters_per_request" in spec:
            extra["max_characters_per_request"] = spec["max_characters_per_request"]
        pricing = None
        if "token_pricing" in spec:
            pricing = {
                "input_per_1m": spec["token_pricing"]["input_per_1m"],
                "output_per_1m": spec["token_pricing"]["output_per_1m"],
                "currency": "USD",
            }

        record: dict[str, Any] = {
            "provider": "elevenlabs",
            "model_id": model_id,
            "display_name": str(spec["display_name"]),
            "context_window": 0,
            "max_output_tokens": 0,
            "input_modalities": list(inputs),
            "output_modalities": list(outputs),
            "supports_function_calling": False,
            "supports_json_mode": False,
            "supports_json_schema": False,
            "supports_streaming": kind
            in {"tts", "scribe_realtime", "voice_changer", "realtime"},
            "supports_vision": False,
            "supports_reasoning": False,
            "supports_chat_completion": False,
            "supports_responses_api": False,
            "deprecated": bool(spec.get("deprecated", False)),
            "aliases": list(spec.get("aliases") or []),
            "license_type": "api",
            "pricing": pricing,
            "extra": extra,
        }
        if audio_template is not None:
            audio = dict(audio_template)
            audio["checked_at"] = checked_at
            if spec.get("audio_extra"):
                audio.update(spec["audio_extra"])
            record["audio"] = audio
        records.append(record)
    return records


def merge_inventory(
    current: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    *,
    checked_at: str,
) -> list[dict[str, Any]]:
    old_by_id = {
        str(row.get("model_id", "")).casefold(): row
        for row in previous
        if isinstance(row, dict) and row.get("model_id")
    }
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fresh in current:
        model_id = str(fresh["model_id"])
        key = model_id.casefold()
        row = dict(old_by_id.get(key) or {})
        row.update(fresh)
        extra = dict(old_by_id.get(key, {}).get("extra") or {})
        # Spec-stamped values are re-derived on every run. A key the fresh
        # record no longer carries must not survive from the previous one.
        for stale_key in (*_PRICE_KEYS, "max_characters_per_request"):
            extra.pop(stale_key, None)
        extra.update(fresh.get("extra") or {})
        extra["official_source_checked_at"] = checked_at
        row["extra"] = extra
        merged.append(row)
        seen.add(key)
    for old in previous:
        if not isinstance(old, dict):
            continue
        key = str(old.get("model_id", "")).casefold()
        if key and key not in seen:
            row = dict(old)
            extra = dict(row.get("extra") or {})
            extra.update(
                {
                    "official_source_checked_at": checked_at,
                    "not_listed_in_current_docs": True,
                }
            )
            row["extra"] = extra
            merged.append(row)
    return merged


def _fetch(url: str) -> str:
    return fetch_text(
        url,
        headers={
            "Accept": "text/markdown,text/plain,*/*",
            "User-Agent": "llmcapa-provider-updater/1.0",
        },
        timeout=30,
        max_bytes=4_000_000,
    )


def update_catalog(
    models_markdown: str | None = None,
    dubbing_markdown: str | None = None,
    *,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Refresh the ElevenLabs provider catalog using only official docs."""
    if models_markdown is None:
        models_markdown = _fetch(MODELS_URL)
    if dubbing_markdown is None:
        dubbing_markdown = _fetch(DUBBING_URL)
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    current = parse_inventory(models_markdown, dubbing_markdown, checked_at=checked_at)
    data = load_json(DATA) if DATA.exists() else {"models": []}
    merged = merge_inventory(current, data.get("models") or [], checked_at=checked_at)
    save_json(DATA, {**data, "models": merged})
    print(
        f"elevenlabs.json: refreshed {len(current)} official models; total={len(merged)}"
    )
    return merged


def main() -> None:
    update_catalog()


if __name__ == "__main__":
    main()
