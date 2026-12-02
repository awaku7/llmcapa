"""Dedicated-audio specs are derived from official Google model pages."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _load(name: str):
    path = SCRIPTS / f"_{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}_audio", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


updater = _load("update_google")
MODELS = updater.MODEL_DETAILS_SOURCE


def _page(model_id: str, types: str, limits: str, badges: str) -> str:
    return (
        f"## Model\n\n* Model code\n  `{model_id}`\n\n{types}\n\n{limits}\n\n"
        f"## Capabilities\n\n{badges}\n"
    )


def _badge(name: str, supported: bool) -> str:
    kind = "supported" if supported else "not-supported"
    return f'* [**{name}**](/docs/x) {{% badge type="{kind}" /%}}' " {% /section %}"


TTS_PAGE = _page(
    "gemini-2.5-flash-preview-tts",
    "* **Inputs** Text\n* **Output** Audio",
    "* **Input token limit** 8,192\n* **Output token limit** 16,384",
    "\n".join(
        [
            _badge("Audio generation", True),
            _badge("Function calling", False),
            _badge("Structured outputs", False),
            _badge("Thinking", False),
            _badge("Live API", False),
        ]
    ),
)

TRANSCRIBE_PAGE = _page(
    "gemini-3.5-transcribe",
    "* **Inputs** Audio (up to 1 hour)\n* **Output** Text, Word annotations",
    "",
    "\n".join(
        [
            _badge("Audio transcription", True),
            _badge("Function calling", False),
            _badge("Thinking", False),
        ]
    ),
)

NATIVE_AUDIO_PAGE = _page(
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "* **Inputs** Audio, video, text\n* **Output** Audio and text",
    "* **Input token limit** 131,072\n* **Output token limit** 8,192",
    "\n".join(
        [
            _badge("Audio generation", True),
            _badge("Function calling", True),
            _badge("Structured outputs", False),
            _badge("Thinking", True),
            _badge("Live API", True),
        ]
    ),
)

LIVE_TRANSLATE_PAGE = _page(
    "gemini-3.5-live-translate-preview",
    "* **Inputs** Audio (speech)\n"
    "* **Output** Audio (translated speech) and Text (transcript)",
    "* **Input token limit** 131,072\n* **Output token limit** 65,536",
    "\n".join(
        [
            _badge("Audio generation", True),
            _badge("Function calling", False),
            _badge("Structured outputs", False),
            _badge("Thinking", False),
            _badge("Live API", True),
        ]
    ),
)

MUSIC_PAGE = _page(
    "lyria-3-pro-preview",
    "* **Inputs** Text, Image\n* **Output** Audio",
    "* **Input token limit** 32,768\n* **Output token limit** 65,536",
    _badge("Audio generation", True),
)

LIVE_GENERAL_PAGE = _page(
    "gemini-3.8-live",
    "* **Inputs** Text, Image, Audio, Video\n* **Output** Text, Audio",
    "* **Input token limit** 131,072\n* **Output token limit** 65,536",
    "\n".join([_badge("Audio generation", True), _badge("Live API", True)]),
)


def _wrap(markdown: str) -> str:
    return f"<html><noscript><pre>{markdown}</pre></noscript></html>"


def test_parse_tts_spec():
    spec = updater.parse_audio_model_spec(
        TTS_PAGE, "gemini-2.5-flash-preview-tts", "src"
    )
    assert spec is not None
    assert spec["input_modalities"] == ["text"]
    assert spec["output_modalities"] == ["audio"]
    assert spec["context_window"] == 8_192
    assert spec["max_output_tokens"] == 16_384
    assert spec["supports_streaming"] is None
    assert spec["supports_realtime"] is False
    assert spec["supports_chat_completion"] is False
    assert spec["supports_function_calling"] is False


def test_parse_transcribe_spec_keeps_undocumented_limits_unknown():
    spec = updater.parse_audio_model_spec(
        TRANSCRIBE_PAGE, "gemini-3.5-transcribe", "src"
    )
    assert spec is not None
    assert spec["input_modalities"] == ["audio"]
    assert spec["output_modalities"] == ["text"]
    assert spec["context_window"] == 0
    assert spec["max_output_tokens"] == 0
    assert spec["supports_streaming"] is False
    assert spec["supports_realtime"] is False


def test_parse_native_audio_spec():
    spec = updater.parse_audio_model_spec(
        NATIVE_AUDIO_PAGE,
        "gemini-2.5-flash-native-audio-preview-12-2025",
        "src",
    )
    assert spec is not None
    assert spec["input_modalities"] == ["text", "audio", "video"]
    assert spec["output_modalities"] == ["text", "audio"]
    assert spec["context_window"] == 131_072
    assert spec["max_output_tokens"] == 8_192
    assert spec["supports_streaming"] is True
    assert spec["supports_realtime"] is True
    assert spec["supports_chat_completion"] is True
    assert spec["supports_function_calling"] is True
    assert spec["supports_reasoning"] is True
    assert spec["supports_json_mode"] is False


def test_parse_live_translate_spec():
    spec = updater.parse_audio_model_spec(
        LIVE_TRANSLATE_PAGE, "gemini-3.5-live-translate-preview", "src"
    )
    assert spec is not None
    assert spec["input_modalities"] == ["audio"]
    assert spec["output_modalities"] == ["text", "audio"]
    assert spec["context_window"] == 131_072
    assert spec["max_output_tokens"] == 65_536
    assert spec["supports_streaming"] is True
    assert spec["supports_realtime"] is True
    assert spec["supports_chat_completion"] is False


def test_music_and_general_live_models_are_not_dedicated_audio():
    assert (
        updater.parse_audio_model_spec(MUSIC_PAGE, "lyria-3-pro-preview", "s") is None
    )
    assert (
        updater.parse_audio_model_spec(LIVE_GENERAL_PAGE, "gemini-3.8-live", "s")
        is None
    )


def test_discover_audio_specs_with_live_alias():
    pages = {
        f"{MODELS}/gemini-2.5-flash-preview-tts": _wrap(TTS_PAGE),
        f"{MODELS}/gemini-3.5-transcribe": _wrap(TRANSCRIBE_PAGE),
    }
    calls: list[str] = []

    def fetcher(url: str) -> str:
        calls.append(url)
        if url in pages:
            return pages[url]
        raise OSError("not found")

    models = [
        {
            "model_id": "gemini-2.5-flash-preview-tts",
            "input_modalities": ["text"],
            "output_modalities": ["audio"],
        },
        {
            "model_id": "gemini-3.5-transcribe-live",
            "input_modalities": ["audio"],
            "output_modalities": ["text"],
        },
        {
            "model_id": "gemini-2.5-flash",
            "input_modalities": ["text", "image", "audio", "video", "file"],
            "output_modalities": ["text"],
        },
    ]
    specs = updater.discover_audio_specs(models, fetcher=fetcher)
    assert set(specs) == {
        "gemini-2.5-flash-preview-tts",
        "gemini-3.5-transcribe-live",
    }
    live = specs["gemini-3.5-transcribe-live"]
    assert live["supports_streaming"] is True
    assert live["supports_realtime"] is True
    assert live["source"] == f"{MODELS}/gemini-3.5-transcribe"
    # The general model is not a candidate: its page is never fetched.
    assert f"{MODELS}/gemini-2.5-flash" not in calls


def test_discover_audio_specs_live_alias_from_new_record():
    # A record inserted from pricing starts with the template's text-only
    # modalities; the live alias must still resolve via its base page.
    pages = {f"{MODELS}/gemini-3.5-transcribe": _wrap(TRANSCRIBE_PAGE)}

    def fetcher(url: str) -> str:
        if url in pages:
            return pages[url]
        raise OSError("not found")

    models = [
        {
            "model_id": "gemini-3.5-transcribe-live",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
        },
    ]
    specs = updater.discover_audio_specs(models, fetcher=fetcher)
    assert set(specs) == {"gemini-3.5-transcribe-live"}
    live = specs["gemini-3.5-transcribe-live"]
    assert live["input_modalities"] == ["audio"]
    assert live["output_modalities"] == ["text"]
    assert live["supports_streaming"] is True
    assert live["supports_realtime"] is True
    assert live["source"] == f"{MODELS}/gemini-3.5-transcribe"


def test_parse_supported_video_mime_types():
    markdown = (
        '## Supported video formats {% id="supported-formats" %}\n\n'
        "Gemini supports the following video format MIME types:\n\n"
        "* `video/mp4`\n* `video/mpeg`\n* `video/mov`\n\n"
        "## Technical details about videos\n\n* `video/ignored`\n"
    )
    assert updater.parse_supported_video_mime_types(markdown) == [
        "video/mp4",
        "video/mpeg",
        "video/mov",
    ]
    assert updater.parse_supported_video_mime_types("## Other\n") == []


def test_gemini4_metadata_preserves_page_modalities_and_uses_given_mimes():
    row = {
        "model_id": "gemini-4-carbon",
        "input_modalities": ["text", "image", "audio", "video", "file"],
        "output_modalities": ["text"],
        "extra": {},
    }
    updater.apply_gemini4_metadata(row, ["video/mp4"])
    assert row["input_modalities"] == [
        "text",
        "image",
        "audio",
        "video",
        "file",
    ]
    assert row["video"]["input_mime_types"] == ["video/mp4"]
