"""Gemini 4 thinking levels are parsed from each page's Thinking badge."""

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _update_google as updater


def _page(model_id: str, badge: str) -> str:
    return (
        f"* Model code\n* `{model_id}`\n"
        "{% section %} [**Thinking**](/docs/thinking) "
        f"{{% badge {badge} /%}} {{% /section %}}"
    )


def test_badge_levels_parse_plain_lists():
    page = _page(
        "gemini-4-hydrogen",
        'label=Supported (low, medium, high, xhigh) type="supported"',
    )
    assert updater.parse_thinking_level_badge(page) == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]


def test_badge_levels_reject_non_level_labels():
    for label in ("Supported (configurable)", "Supported (interleaved reasoning)"):
        page = _page("gemini-4-live", f'label={label} type="supported"')
        assert updater.parse_thinking_level_badge(page) is None


def test_badge_levels_missing_or_unsupported():
    assert updater.parse_thinking_level_badge("no sections here") is None
    page = _page("gemini-4-argon", 'type="not-supported"')
    assert updater.parse_thinking_level_badge(page) is None


def test_badge_applies_only_to_gemini_4_roster():
    badge = 'label=Supported (low, medium, high) type="supported"'
    metadata = updater.parse_model_metadata(
        _page("gemini-4-carbon", badge), "gemini-4-carbon"
    )
    assert metadata["thinking_level_values"] == ["low", "medium", "high"]
    assert metadata["thinking_control"]["values"] == ["low", "medium", "high"]
    # Other generations keep their existing derivations; the badge is
    # not applied to them (gemini-3.7-flash's badge omits "minimal",
    # which its documented prose levels include).
    other = updater.parse_model_metadata(
        _page("gemini-3.7-flash", badge), "gemini-3.7-flash"
    )
    assert "thinking_level_values" not in (other or {})


def test_refresh_preserves_gemini4_levels_when_pages_unreadable(monkeypatch, tmp_path):
    """A run whose model-page fetches all fail must not erase the stored
    Gemini 4 thinking levels (Codex P2 on PR #70)."""
    import copy as _copy

    import _update_google as updater

    data_path = SCRIPTS.parent / "src" / "llmcapa" / "data" / "google.json"
    catalog = json.loads(data_path.read_text(encoding="utf-8"))
    argon = next(
        row for row in catalog["models"] if row["model_id"] == "gemini-4-argon"
    )
    out = tmp_path / "google.json"
    out.write_text(json.dumps({"models": [_copy.deepcopy(argon)]}), encoding="utf-8")

    monkeypatch.setattr(updater, "OUT", out)
    # main() copies OUT over INSTALLED afterwards; keep that copy in tmp too.
    monkeypatch.setattr(updater, "INSTALLED", tmp_path / "installed.json")
    monkeypatch.setattr(updater, "fetch", lambda url: "")
    monkeypatch.setattr(
        updater, "discover_decision_model", lambda html: _copy.deepcopy(argon)
    )
    monkeypatch.setattr(updater, "discover_prices", lambda html: {})
    monkeypatch.setattr(updater, "discover_modality_pricing", lambda html: {})
    monkeypatch.setattr(updater, "discover_model_specs", lambda prices: {})
    monkeypatch.setattr(updater, "discover_metadata", lambda html: ({}, {}))
    monkeypatch.setattr(updater, "discover_audio_specs", lambda models: {})
    monkeypatch.setattr(updater, "fetch_supported_video_mime_types", lambda: None)
    monkeypatch.setattr(updater, "fetch_tool_search_models", lambda: set())
    monkeypatch.setattr(updater, "fetch_interactions_api_models", lambda: set())

    updater.main()

    refreshed = json.loads(out.read_text(encoding="utf-8"))["models"][0]
    assert refreshed["supports_thinking_level"] is True
    assert refreshed["thinking_level_values"] == ["low", "medium", "high"]
    assert refreshed["thinking_control"]["kind"] == "level"
