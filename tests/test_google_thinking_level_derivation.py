"""Gemini 4 thinking levels are parsed from each page's Thinking badge."""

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
