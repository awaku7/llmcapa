"""Speech models are findable across the speech/audio modality split.

Some catalogs record speech synthesis under the dedicated ``speech``
output modality; others fold it into the generic ``audio`` output
modality. The ``speech_generation`` feature reads both recordings so a
speech model is findable either way, while ``audio_output`` keeps its
literal meaning.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import llmcapa
from llmcapa import Feature

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data"
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
try:
    SPEC = importlib.util.spec_from_file_location(
        "_audio_capability_postprocess_tests",
        SCRIPTS / "_audio_capability_postprocess.py",
    )
    assert SPEC is not None and SPEC.loader is not None
    audio_postprocess = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(audio_postprocess)
finally:
    sys.path.remove(str(SCRIPTS))

_registry: llmcapa.Registry | None = None


def registry() -> llmcapa.Registry:
    global _registry
    if _registry is None:
        _registry = llmcapa.Registry()
    return _registry


def test_speech_output_records_have_audio_capability() -> None:
    """Leak check: a speech-output record without cap.audio is a miss
    of the audio post-processing step."""
    missing: list[str] = []
    for path in sorted(DATA.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for record in data.get("models", []):
            outputs = {str(x).lower() for x in record.get("output_modalities", [])}
            if "speech" in outputs and record.get("audio") is None:
                missing.append(f"{path.stem}:{record.get('model_id')}")
    assert missing == []


def test_speech_generation_finds_speech_modality_models() -> None:
    cap = registry().get("fish-audio/s3-pro", provider="openrouter")
    assert cap.supports("speech_generation") is True
    assert cap.supports(Feature.LLMC_FEAT_SPEECH_GENERATION) is True
    assert "speech_generation" in cap.features()


def test_speech_generation_finds_audio_modality_tts_models() -> None:
    fal_tts = registry().get("fal-ai/elevenlabs/tts/turbo-v2.5", provider="fal")
    assert fal_tts.supports("speech_generation") is True
    google_tts = registry().get("gemini-2.5-flash-preview-tts", provider="google")
    assert google_tts.supports("speech_generation") is True


def test_audio_output_meaning_is_unchanged() -> None:
    speech = registry().get("fish-audio/s3-pro", provider="openrouter")
    assert speech.supports("audio_output") is False
    assert speech.supports("speech_output") is True
    audio_tts = registry().get("fal-ai/elevenlabs/tts/turbo-v2.5", provider="fal")
    assert audio_tts.supports("audio_output") is True


def test_music_models_are_not_speech_models() -> None:
    music = registry().get("music-3.0", provider="minimax")
    assert music.supports("speech_generation") is False


def test_text_models_do_not_generate_speech() -> None:
    text = registry().get("gpt-5.2", provider="openai")
    assert text.supports("speech_generation") is False


def test_speech_model_cannot_be_replaced_by_a_text_model() -> None:
    speech = registry().get("fish-audio/s3-pro", provider="openrouter")
    text = registry().get("gpt-5.2", provider="openai")
    assert speech.can_be_replaced_by(text) is False


def test_music_derivation_does_not_claim_speech_generation() -> None:
    music = audio_postprocess._generic(
        {
            "model_id": "acme/music-1",
            "input_modalities": ["text"],
            "output_modalities": ["audio"],
        }
    )
    assert music["music_generation"] is True
    assert music["speech_generation"] is False
    tts = audio_postprocess._generic(
        {
            "model_id": "acme/tts-1",
            "input_modalities": ["text"],
            "output_modalities": ["audio"],
        }
    )
    assert tts["speech_generation"] is True


def test_inherited_audio_block_does_not_make_text_models_speak() -> None:
    # gpt-realtime-whisper outputs text only; the registry fills its
    # audio block in from gpt-realtime, but it still cannot speak.
    whisper = registry().get("gpt-realtime-whisper", provider="azure-foundry")
    assert whisper.supports("speech_generation") is False
    realtime = registry().get("gpt-realtime", provider="azure-foundry")
    assert realtime.supports("speech_generation") is True
