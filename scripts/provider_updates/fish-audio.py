"""Refresh Fish Audio models from Fish Audio's official docs.

Model specs (modalities, capability blocks) are curated from the official
documentation; prices are parsed from the official pricing page at
https://docs.fish.audio/developer-platform/models-pricing/pricing-and-rate-limits
so a refresh picks up price changes, including the ASR rates that change on
2027-01-01 (dated rows are resolved by the run date).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.provider_updates._catalog_io import load_json, save_json
    from scripts.provider_updates._http import fetch_text
except ModuleNotFoundError:  # Running this updater directly by path.
    from _catalog_io import load_json, save_json
    from _http import fetch_text

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "llmcapa" / "data" / "fish-audio.json"
PRICING_SOURCE = (
    "https://docs.fish.audio/developer-platform/models-pricing/pricing-and-rate-limits"
)
PRICING_URL = PRICING_SOURCE + ".md"
MODELS_SOURCE = "https://docs.fish.audio/developer-guide/models-pricing/models-overview"
TTS_SOURCE = "https://docs.fish.audio/features/text-to-speech"
STT_SOURCE = "https://docs.fish.audio/features/speech-to-text"
BASE_URL = "https://api.fish.audio/v1"
# The ASR pricing table switches rates on this date.
ASR_PRICE_CUTOVER = date(2027, 1, 1)

_TTS_AUDIO: dict[str, Any] = {
    "speech_generation": True,
    "voice_cloning": True,
    "word_timestamps": True,
    "output_formats": ["mp3", "wav", "pcm", "opus"],
    "speed_min": 0.5,
    "speed_max": 2.0,
    "supports_streaming": True,
    "endpoints": {"speech_generation": True, "streaming": True},
    "source_url": TTS_SOURCE,
    "status": "documented",
    "extra": {
        "voice_cloning_reference": (
            "10-30 seconds of clean speech recommended for a reference clip"
        )
    },
}

_STT_PRO_AUDIO: dict[str, Any] = {
    "transcription": True,
    "diarization": True,
    "timestamps": True,
    "word_timestamps": True,
    "accepts_audio_input": True,
    "input_formats": ["wav", "mp3", "aac", "m4a", "mp4", "flac", "ogg", "webm", "mov"],
    "max_duration_seconds": 3600,
    "supports_streaming": False,
    "endpoints": {"transcription": True},
    "source_url": STT_SOURCE,
    "status": "documented",
}

_STT_BASE_AUDIO: dict[str, Any] = {
    "transcription": True,
    "diarization": False,
    "timestamps": True,
    "word_timestamps": True,
    "accepts_audio_input": True,
    "input_formats": ["wav", "mp3", "aac", "flac", "ogg"],
    "supports_streaming": False,
    "endpoints": {"transcription": True},
    "source_url": STT_SOURCE,
    "status": "documented",
}

_STT_STREAM_AUDIO: dict[str, Any] = {
    "transcription": True,
    "timestamps": True,
    "accepts_audio_input": True,
    "supports_streaming": True,
    "supports_realtime": True,
    "endpoints": {"transcription": True, "streaming": True, "realtime": True},
    "source_url": STT_SOURCE,
    "status": "documented",
}

# kind -> (input_modalities, output_modalities, audio block template)
_KINDS: dict[str, tuple[list[str], list[str], dict[str, Any] | None]] = {
    "tts": (["text"], ["speech"], _TTS_AUDIO),
    "stt_file_pro": (["audio"], ["text"], _STT_PRO_AUDIO),
    "stt_file": (["audio"], ["text"], _STT_BASE_AUDIO),
    "stt_stream": (["audio"], ["text"], _STT_STREAM_AUDIO),
    "realtime": (
        ["text", "audio"],
        ["text", "audio"],
        {
            "speech_generation": True,
            "speech_understanding": True,
            "accepts_audio_input": True,
            "supports_streaming": True,
            "supports_realtime": True,
            "endpoints": {
                "realtime": True,
                "chat_completions": True,
                "streaming": True,
                "speech_generation": True,
            },
            "source_url": "https://docs.fish.audio/features/fish-realtime",
            "status": "documented",
        },
    ),
    "duplex": (
        ["audio", "text"],
        ["audio", "text"],
        {
            "speech_generation": True,
            "speech_understanding": True,
            "accepts_audio_input": True,
            "supports_streaming": True,
            "supports_realtime": True,
            "endpoints": {"realtime": True, "streaming": True},
            "source_url": "https://docs.fish.audio/features/duplex-api",
            "status": "documented",
        },
    ),
    "voice_design": (
        ["text"],
        ["audio"],
        {"extra": {"api": "voice-design"}, "status": "documented"},
    ),
}

# price_key names the extra/pricing slot the model's parsed price fills.
MODEL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "model_id": "s3-pro",
        "display_name": "S3 Pro",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
    },
    {
        "model_id": "s3-pro-free",
        "display_name": "S3 Pro Free",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
    },
    {
        "model_id": "drama-3",
        "display_name": "Drama 3",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
    },
    {
        "model_id": "s2.1-pro",
        "display_name": "S2.1 Pro",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
    },
    {
        "model_id": "s2-pro",
        "display_name": "S2 Pro",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
    },
    {
        "model_id": "s1",
        "display_name": "S1",
        "kind": "tts",
        "price_key": "price_per_1m_bytes",
        "deprecated": True,
    },
    {
        "model_id": "transcribe-2-pro",
        "display_name": "Transcribe 2 Pro",
        "kind": "stt_file_pro",
        "price_key": "price_per_hour",
    },
    {
        "model_id": "transcribe-1-pro",
        "display_name": "Transcribe 1 Pro",
        "kind": "stt_file_pro",
        "price_key": "price_per_hour",
    },
    {
        "model_id": "transcribe-1",
        "display_name": "Transcribe 1",
        "kind": "stt_file",
        "price_key": "price_per_hour",
        "deprecated": True,
    },
    {
        "model_id": "transcribe-stream-2",
        "display_name": "Transcribe Stream 2",
        "kind": "stt_stream",
        "price_key": "price_per_session_hour",
        "audio_extra": {"diarization": True},
    },
    {
        "model_id": "transcribe-stream-1",
        "display_name": "Transcribe Stream 1",
        "kind": "stt_stream",
        "price_key": "price_per_session_hour",
    },
    {
        "model_id": "realtime-1-mini",
        "display_name": "Realtime 1 Mini",
        "kind": "realtime",
        "price_key": "token_pricing",
    },
    {
        "model_id": "live-3",
        "display_name": "Live 3",
        "kind": "duplex",
        "price_key": "price_per_session_hour",
    },
    {
        "model_id": "voice-design-1",
        "display_name": "Voice Design 1",
        "kind": "voice_design",
        "price_key": "price_per_request",
    },
)


def _section(markdown: str, heading: str) -> str:
    """Return the markdown between *heading* and the next heading of <= level."""
    lines = markdown.splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    start = None
    for index, line in enumerate(lines):
        if line.strip() == heading:
            start = index + 1
            break
    if start is None:
        raise ValueError(f"Fish Audio pricing page is missing section {heading!r}")
    end = len(lines)
    for index in range(start, len(lines)):
        match = re.match(r"^(#+)\s", lines[index])
        if match and len(match.group(1)) <= level:
            end = index
            break
    return "\n".join(lines[start:end])


def _table_rows(section: str) -> list[list[str]]:
    rows = []
    for line in section.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if cells and not all(set(cell) <= {"-", " "} for cell in cells):
                rows.append(cells)
    return rows


def _amount(cell: str) -> float | None:
    match = re.search(r"\\?\$\s*([\d,]+(?:\.\d+)?)", cell)
    return float(match.group(1).replace(",", "")) if match else None


def _row_for(rows: list[list[str]], model_id: str) -> list[str] | None:
    for cells in rows:
        match = re.match(r"^`([^`]+)`", cells[0])
        if match and match.group(1) == model_id:
            return cells
    return None


def parse_pricing(markdown: str, *, today: date) -> dict[str, dict[str, Any]]:
    """Parse per-model prices from the official pricing page markdown.

    Returns a mapping of model_id -> price fields. TTS prices are per
    1M UTF-8 bytes; ASR/duplex/realtime-session prices are per hour with
    the dated column resolved against *today*; the realtime chat
    completions token buckets become a token pricing dict plus audio
    rates. Raises ValueError when a spec model has no parseable price.
    """
    result: dict[str, dict[str, Any]] = {}

    tts_rows = _table_rows(_section(markdown, "### Text-to-Speech (TTS) Models"))
    asr_rows = _table_rows(
        _section(markdown, "### Automatic Speech Recognition (ASR) Models")
    )
    duplex_rows = _table_rows(_section(markdown, "### Duplex API"))
    realtime_rows = _table_rows(_section(markdown, "### Fish Realtime"))
    design_rows = _table_rows(_section(markdown, "### Voice Design"))

    for spec in MODEL_SPECS:
        model_id = str(spec["model_id"])
        price_key = str(spec["price_key"])
        if price_key == "price_per_1m_bytes":
            row = _row_for(tts_rows, model_id)
            value = _amount(row[1]) if row and len(row) > 1 else None
            # Fish retired S1 on 2026-12-31; the official pricing page says
            # S1 requests are served and billed as s3-pro. Keep the legacy
            # catalog row but apply that explicitly documented current rate.
            if (
                value is None
                and model_id == "s1"
                and spec.get("deprecated")
                and re.search(r"S1 was retired", markdown, re.IGNORECASE)
                and re.search(r"served\s+by `s3-pro`", markdown, re.IGNORECASE)
                and re.search(r"billed as `s3-pro`", markdown, re.IGNORECASE)
            ):
                replacement = _row_for(tts_rows, "s3-pro")
                value = _amount(replacement[1]) if replacement and len(replacement) > 1 else None
            if value is None:
                raise ValueError(f"Fish Audio pricing has no TTS price for {model_id}")
            result[model_id] = {"price_per_1m_bytes": value}
        elif price_key in {"price_per_hour", "price_per_session_hour"}:
            if str(spec["kind"]).startswith("stt"):
                row = _row_for(asr_rows, model_id)
                if row is None and model_id == "transcribe-1" and re.search(
                    r"`transcribe-1` was retired", markdown, re.IGNORECASE
                ):
                    result[model_id] = {}
                    continue
                if row is None or len(row) < 2:
                    raise ValueError(
                        f"Fish Audio pricing has no ASR row for {model_id}"
                    )
                cell = (
                    row[2] if len(row) >= 3 and today >= ASR_PRICE_CUTOVER
                    else row[1]
                )
                if "retired" in cell.casefold():
                    result[model_id] = {}
                    continue
                value = _amount(cell)
            else:  # duplex live-3
                row = _row_for(duplex_rows, model_id)
                value = _amount(row[1]) if row and len(row) > 1 else None
            if value is None:
                raise ValueError(f"Fish Audio pricing has no price for {model_id}")
            result[model_id] = {price_key: value}
        elif price_key == "token_pricing":
            row = _row_for(realtime_rows, model_id)
            session = _amount(row[1]) if row and len(row) > 1 else None
            buckets: dict[str, float] = {}
            for cells in realtime_rows:
                label = cells[0].casefold()
                value = _amount(cells[1]) if len(cells) > 1 else None
                if value is None:
                    continue
                if label.startswith("text input"):
                    buckets["input_per_1m"] = value
                elif label.startswith("cached input"):
                    buckets["cached_input_per_1m"] = value
                elif label.startswith("audio input"):
                    buckets["audio_input_per_1m"] = value
                elif label.startswith("text output"):
                    buckets["output_per_1m"] = value
                elif label.startswith("audio output"):
                    buckets["audio_output_per_1m"] = value
            if session is None or len(buckets) != 5:
                raise ValueError(f"Fish Audio pricing is incomplete for {model_id}")
            result[model_id] = {
                "price_per_session_hour": session,
                "token_pricing": buckets,
            }
        elif price_key == "price_per_request":
            row = _row_for(design_rows, model_id)
            value = _amount(row[1]) if row and len(row) > 1 else None
            if value is None:
                raise ValueError(
                    f"Fish Audio pricing has no voice design price for {model_id}"
                )
            result[model_id] = {"price_per_request": value}
    return result


def parse_inventory(
    pricing_markdown: str,
    *,
    today: date | None = None,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Build Fish Audio records from the specs and the official prices."""
    today = today or datetime.now(timezone.utc).date()
    checked_at = checked_at or today.isoformat()
    prices = parse_pricing(pricing_markdown, today=today)

    records = []
    for spec in MODEL_SPECS:
        model_id = str(spec["model_id"])
        kind = str(spec["kind"])
        inputs, outputs, audio_template = _KINDS[kind]
        price = prices[model_id]
        extra: dict[str, Any] = {
            "source": MODELS_SOURCE,
            "pricing_source": PRICING_SOURCE,
            "official_source_checked_at": checked_at,
            "base_url": BASE_URL,
            "auth": "bearer",
            "protocol": "fish-audio",
            "not_listed_in_current_docs": False,
        }
        pricing = None
        if "token_pricing" in price:
            buckets = price["token_pricing"]
            pricing = {
                "input_per_1m": buckets["input_per_1m"],
                "output_per_1m": buckets["output_per_1m"],
                "currency": "USD",
                "cached_input_per_1m": buckets["cached_input_per_1m"],
            }
            extra["audio_input_per_1m"] = buckets["audio_input_per_1m"]
            extra["audio_output_per_1m"] = buckets["audio_output_per_1m"]
            extra["price_per_session_hour"] = price["price_per_session_hour"]
        else:
            extra.update(price)

        record: dict[str, Any] = {
            "provider": "fish-audio",
            "model_id": model_id,
            "display_name": str(spec["display_name"]),
            "context_window": 0,
            "max_output_tokens": 0,
            "input_modalities": list(inputs),
            "output_modalities": list(outputs),
            "supports_function_calling": kind == "realtime",
            "supports_json_mode": False,
            "supports_json_schema": False,
            "supports_streaming": kind in {"tts", "stt_stream", "realtime", "duplex"},
            "supports_vision": False,
            "supports_reasoning": False,
            "supports_chat_completion": kind == "realtime",
            "supports_responses_api": False,
            "deprecated": bool(spec.get("deprecated", False)),
            "aliases": [],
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


_PRICE_KEYS = (
    "price_per_1m_bytes",
    "price_per_hour",
    "price_per_session_hour",
    "price_per_request",
    "audio_input_per_1m",
    "audio_output_per_1m",
)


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
        # Prices are re-derived from the official pricing page on every
        # run. A price key the fresh record no longer carries (e.g. a
        # retired model's dated rate) must not survive from the old one.
        for price_key in _PRICE_KEYS:
            extra.pop(price_key, None)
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


def update_catalog(
    pricing_markdown: str | None = None,
    *,
    today: date | None = None,
    checked_at: str | None = None,
) -> list[dict[str, Any]]:
    """Refresh the Fish Audio provider catalog using only official docs."""
    if pricing_markdown is None:
        pricing_markdown = fetch_text(
            PRICING_URL,
            headers={
                "Accept": "text/markdown,text/plain,*/*",
                "User-Agent": "llmcapa-provider-updater/1.0",
            },
            timeout=30,
            max_bytes=2_000_000,
        )
    today = today or datetime.now(timezone.utc).date()
    checked_at = checked_at or today.isoformat()
    current = parse_inventory(pricing_markdown, today=today, checked_at=checked_at)
    data = load_json(DATA) if DATA.exists() else {"models": []}
    merged = merge_inventory(current, data.get("models") or [], checked_at=checked_at)
    save_json(DATA, {**data, "models": merged})
    print(
        f"fish-audio.json: refreshed {len(current)} official models; total={len(merged)}"
    )
    return merged


def main() -> None:
    update_catalog()


if __name__ == "__main__":
    main()
