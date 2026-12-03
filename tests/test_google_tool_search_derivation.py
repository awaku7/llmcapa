from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_google

# The Supported models section of Google's official Tool Retrieval page
# (https://ai.google.dev/gemini-api/docs/tool-retrieval), trimmed to the
# parts the parser reads.
TOOL_RETRIEVAL_MARKDOWN = """# Tool retrieval

With small libraries or very long contexts, static loading can cost less.

## Supported models

Tool retrieval is supported on the following models:

* [`gemini-4-carbon`](/docs/models/gemini-4-carbon)
* [`gemini-4-neon`](/docs/models/gemini-4-neon)
* [`gemini-4-hydrogen`](/docs/models/gemini-4-hydrogen)
* [`gemini-4-argon`](/docs/models/gemini-4-argon)
* [`gemini-3.8-flash`](/docs/models/gemini-3.8-flash)
* [`gemini-3.6-flash`](/docs/models/gemini-3.6-flash)

## Common errors

* `tool_search tool must be specified when using defer_loading`
"""

OFFICIAL_MODELS = {
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
    "gemini-4-argon",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
}


def test_parse_tool_search_models_reads_the_official_list() -> None:
    assert _update_google.parse_tool_search_models(TOOL_RETRIEVAL_MARKDOWN) == (
        OFFICIAL_MODELS
    )


def test_parse_tool_search_models_accepts_google_heading_id_attributes() -> None:
    markdown = TOOL_RETRIEVAL_MARKDOWN.replace(
        "## Supported models",
        '## Supported models  {% id="supported-models" %}',
    )
    assert _update_google.parse_tool_search_models(markdown) == OFFICIAL_MODELS


def test_parse_tool_search_models_fails_closed() -> None:
    with pytest.raises(ValueError, match="Supported models"):
        _update_google.parse_tool_search_models("# Tool retrieval\n\nNo list.\n")
    with pytest.raises(ValueError, match="no supported models"):
        _update_google.parse_tool_search_models(
            "## Supported models\n\nNothing here yet.\n"
        )


def test_fetch_tool_search_models_uses_the_docs_page() -> None:
    page_html = (
        "<html><body><noscript><pre>"
        + TOOL_RETRIEVAL_MARKDOWN.replace("<", "&lt;")
        + "</pre></noscript></body></html>"
    )
    seen = []

    def fetcher(url: str) -> str:
        seen.append(url)
        return page_html

    assert _update_google.fetch_tool_search_models(fetcher) == OFFICIAL_MODELS
    assert seen == [_update_google.TOOL_RETRIEVAL_SOURCE]


def test_google_tool_search_support_semantics() -> None:
    supported = _update_google.parse_tool_search_models(TOOL_RETRIEVAL_MARKDOWN)
    assert _update_google.google_tool_search_support("gemini-4-hydrogen", supported)
    assert _update_google.google_tool_search_support("gemini-3.6-flash", supported)
    # Anything else stays unknown, including other Gemini models.
    assert (
        _update_google.google_tool_search_support("gemini-3.7-flash", supported) is None
    )
    assert (
        _update_google.google_tool_search_support("gemini-2.5-pro", supported) is None
    )
