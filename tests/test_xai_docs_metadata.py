"""Tests for deriving xAI display/reasoning/cutoff metadata from docs.x.ai."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_xai

PAGE_WITH_EFFORTS = """\
# Grok 4.7

## At a glance

- **Modalities:** text, image → text
- **Context window:** 500,000 tokens
- **Model name:** `grok-4.7`
- **Aliases:** `grok-4.7-latest`
- **Batch API:** Supported

## Capabilities

- **Function calling:** Yes
- **Structured outputs:** Yes
- **Reasoning:** Yes
- **Reasoning efforts (supported):** `low`, `medium`, `high`, `xhigh`
- **Reasoning efforts (default):** `high`
"""

PAGE_WITHOUT_EFFORTS = """\
# Grok 4.20 Multi-Agent Beta

## At a glance

- **Modalities:** text, image → text
- **Context window:** 1,000,000 tokens
- **Model name:** `grok-4.20-multi-agent-0309`
- **Aliases:** `grok-4.20-multi-agent`, `grok-4.20-multi-agent-latest`
- **Batch API:** Supported

## Capabilities

- **Function calling:** Yes
- **Structured outputs:** Yes
- **Reasoning:** Yes
"""

REASONING_PAGE = """\
### Summary table

| Model | `reasoning` parameter | Behavior |
|---|---|---|
| `grok-4.7` | `reasoning.effort`: `"low"` / `"medium"` / `"high"` (default) / `"xhigh"` | Controls reasoning depth (cannot be disabled) |
| `grok-4.20-multi-agent` | `reasoning.effort`: `"low"` / `"medium"` / `"high"` / `"xhigh"` | Controls agent count (4 or 16) |
"""

OVERVIEW_PAGE = """\
> [!NOTE]
>
> The knowledge cut-off date of Grok 4.7 is May 2026.
"""


def test_parse_model_page_with_efforts() -> None:
    page = _update_xai.parse_model_page(PAGE_WITH_EFFORTS)
    assert page["model_id"] == "grok-4.7"
    assert page["display_name"] == "Grok 4.7"
    assert page["reasoning"] is True
    assert page["reasoning_efforts"] == ["low", "medium", "high", "xhigh"]


def test_parse_model_page_without_efforts_line() -> None:
    page = _update_xai.parse_model_page(PAGE_WITHOUT_EFFORTS)
    assert page["display_name"] == "Grok 4.20 Multi-Agent Beta"
    assert page["reasoning_efforts"] is None
    assert "grok-4.20-multi-agent" in page["aliases"]


def test_parse_model_page_fails_closed() -> None:
    with pytest.raises(ValueError):
        _update_xai.parse_model_page("# Grok 9.9\n\nNo structured fields.\n")


def test_parse_reasoning_table() -> None:
    table = _update_xai.parse_reasoning_table(REASONING_PAGE)
    assert table["grok-4.7"] == ["low", "medium", "high", "xhigh"]
    assert table["grok-4.20-multi-agent"] == ["low", "medium", "high", "xhigh"]


def test_parse_knowledge_cutoffs() -> None:
    cutoffs = _update_xai.parse_knowledge_cutoffs(
        OVERVIEW_PAGE, {"Grok 4.7": "grok-4.7"}
    )
    assert cutoffs == {"grok-4.7": "2026-05"}


def test_fetch_docs_metadata_uses_alias_table_and_overview(monkeypatch) -> None:
    pages = {
        _update_xai.MODEL_PAGE.format(model_id="grok-4.7"): PAGE_WITH_EFFORTS,
        _update_xai.MODEL_PAGE.format(
            model_id="grok-4.20-multi-agent-0309"
        ): PAGE_WITHOUT_EFFORTS,
        _update_xai.REASONING_PAGE: REASONING_PAGE,
        _update_xai.MODELS_OVERVIEW: OVERVIEW_PAGE,
    }
    monkeypatch.setattr(_update_xai, "_fetch_docs", pages.get)
    meta = _update_xai.fetch_docs_metadata(
        ["grok-4.7", "grok-4.20-multi-agent-0309", "grok-build-0.1"]
    )
    assert meta["grok-4.7"]["knowledge_cutoff"] == "2026-05"
    assert meta["grok-4.7"]["reasoning_efforts"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    # The model page omits the efforts line; the Reasoning page's table
    # supplies them via the page's declared alias.
    assert meta["grok-4.20-multi-agent-0309"]["reasoning_efforts"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    # No model page: no derived metadata.
    assert "grok-build-0.1" not in meta


def test_text_row_applies_docs_and_previous_fallbacks() -> None:
    entry = {
        "name": "grok-4.20-0309-reasoning",
        "maxPromptLength": 1_000_000,
        "inputModalities": [1, 2],
        "outputModalities": [1],
        "promptTextTokenPrice": 1.25,
        "completionTextTokenPrice": 2.5,
    }
    docs = {
        "display_name": "Grok 4.20",
        "reasoning": True,
        "reasoning_efforts": None,
        "knowledge_cutoff": None,
    }
    row = _update_xai.text_row(entry, docs=docs)
    assert row["display_name"] == "Grok 4.20"
    assert row["supports_reasoning"] is True
    assert row["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in row

    pageless = _update_xai.text_row(
        {**entry, "name": "grok-build-0.1"},
        previous={"display_name": "Grok Build 0.1"},
    )
    assert pageless["display_name"] == "Grok Build 0.1"


def test_bundled_xai_catalog_matches_docs_derivation() -> None:
    rows = json.loads((ROOT / "src/llmcapa/data/xai.json").read_text(encoding="utf-8"))[
        "models"
    ]
    by_id = {row["model_id"]: row for row in rows}

    assert by_id["grok-4.7"]["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    assert by_id["grok-4.7"]["knowledge_cutoff"] == "2026-05"
    assert by_id["grok-4.6"]["display_name"] == "Grok 4.6"
    assert by_id["grok-4.6"]["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    assert by_id["grok-4.5"]["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    assert by_id["grok-4.5"]["knowledge_cutoff"] is None
    assert by_id["grok-4.3"]["reasoning_effort_values"] == [
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    reasoning = by_id["grok-4.20-0309-reasoning"]
    assert reasoning["display_name"] == "Grok 4.20"
    assert reasoning["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in reasoning
    assert (
        by_id["grok-4.20-0309-non-reasoning"]["display_name"]
        == "Grok 4.20 (Non-Reasoning)"
    )
    multi = by_id["grok-4.20-multi-agent-0309"]
    assert multi["display_name"] == "Grok 4.20 Multi-Agent Beta"
    assert multi["reasoning_effort_values"] == ["low", "medium", "high", "xhigh"]
    assert by_id["grok-build-0.1"]["display_name"] == "Grok Build 0.1"


def test_fetch_docs_metadata_marks_unfetched_sources_unknown(monkeypatch) -> None:
    pages = {
        _update_xai.MODEL_PAGE.format(model_id="grok-4.7"): PAGE_WITH_EFFORTS,
        _update_xai.MODEL_PAGE.format(
            model_id="grok-4.20-multi-agent-0309"
        ): PAGE_WITHOUT_EFFORTS,
        # REASONING_PAGE and MODELS_OVERVIEW absent: fetches return None.
    }
    monkeypatch.setattr(_update_xai, "_fetch_docs", pages.get)
    meta = _update_xai.fetch_docs_metadata(["grok-4.7", "grok-4.20-multi-agent-0309"])
    # The 4.7 page states its efforts itself, so they are known even
    # without the shared pages.
    assert meta["grok-4.7"]["reasoning_efforts"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    # The overview was not fetched: the cutoff is unknown, not absent.
    assert "knowledge_cutoff" not in meta["grok-4.7"]
    # The multi-agent efforts live only in the unfetched summary table.
    assert "reasoning_efforts" not in meta["grok-4.20-multi-agent-0309"]


def test_text_row_retains_previous_facts_when_docs_unknown() -> None:
    entry = {
        "name": "grok-4.7",
        "maxPromptLength": 500_000,
        "inputModalities": [1, 2],
        "outputModalities": [1],
        "promptTextTokenPrice": 2,
        "completionTextTokenPrice": 6,
    }
    previous = {
        "display_name": "Grok 4.7",
        "supports_reasoning": True,
        "reasoning_effort_values": ["low", "medium", "high", "xhigh"],
        "knowledge_cutoff": "2026-05",
        "max_output_tokens": 0,
        "extra": {},
    }
    # Docs outage: no docs entry at all.
    row = _update_xai.text_row(entry, previous=previous)
    assert row["supports_reasoning_effort"] is True
    assert row["reasoning_effort_values"] == ["low", "medium", "high", "xhigh"]
    assert row["knowledge_cutoff"] == "2026-05"

    # Page fetched but the shared sources were not: keys are absent and
    # the previous facts are still retained.
    partial_docs = {"display_name": "Grok 4.7", "reasoning": True}
    row = _update_xai.text_row(entry, previous=previous, docs=partial_docs)
    assert row["reasoning_effort_values"] == ["low", "medium", "high", "xhigh"]
    assert row["knowledge_cutoff"] == "2026-05"

    # Fetched sources affirmatively omit the fields: keys present with
    # None clear the previous facts.
    cleared_docs = {
        "display_name": "Grok 4.7",
        "reasoning": True,
        "reasoning_efforts": None,
        "knowledge_cutoff": None,
    }
    row = _update_xai.text_row(entry, previous=previous, docs=cleared_docs)
    assert row["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in row
    assert row["knowledge_cutoff"] is None


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


def test_fetch_docs_retries_incomplete_reads(monkeypatch) -> None:
    import http.client

    calls = {"n": 0}

    def flaky_urlopen(req, timeout=0, context=None):  # noqa: ANN001, ANN202
        calls["n"] += 1
        if calls["n"] < 3:
            raise http.client.IncompleteRead(b"# Grok 4.7\n\n**Model name", None)
        return _FakeResponse(b"# Grok 4.7\n")

    monkeypatch.setattr(_update_xai, "urlopen", flaky_urlopen)
    assert _update_xai._fetch_docs("https://example.invalid/page.md") == "# Grok 4.7\n"
    assert calls["n"] == 3


def test_fetch_docs_gives_up_on_persistent_incomplete_reads(monkeypatch) -> None:
    import http.client

    def always_incomplete(req, timeout=0, context=None):  # noqa: ANN001, ANN202
        raise http.client.IncompleteRead(b"prefix only", None)

    monkeypatch.setattr(_update_xai, "urlopen", always_incomplete)
    assert _update_xai._fetch_docs("https://example.invalid/page.md") is None
