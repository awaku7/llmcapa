"""Claude PDF document input, derived from the official PDF support page."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import _update_anthropic

from datetime import date

import llmcapa

PDF_PAGE = """---
title: PDF support
featureMetadata:
  status: stable
  supportedModels:
    - claude-opus-5-5
    - claude-haiku-4-5-20251001
  supportedPlatforms:
    Claude API: stable
---

# PDF support
"""


def test_parse_pdf_models_reads_frontmatter():
    assert _update_anthropic.parse_pdf_models(PDF_PAGE) == {
        "claude-opus-5-5",
        "claude-haiku-4-5-20251001",
    }


def test_parse_pdf_models_fails_closed():
    with pytest.raises(ValueError, match="PDF support"):
        _update_anthropic.parse_pdf_models("no frontmatter here")


def test_fetch_pdf_support_reads_the_official_page():
    pages = {_update_anthropic.PDF_SOURCE + ".md": PDF_PAGE}

    support = _update_anthropic.fetch_pdf_support(fetcher=pages.__getitem__)

    assert support == {"claude-opus-5-5", "claude-haiku-4-5-20251001"}


def test_apply_adds_file_input_by_id_or_alias_and_clears_stale():
    support = {"claude-opus-5-5", "claude-haiku-4-5-20251001"}
    by_id = {"model_id": "claude-opus-5-5", "input_modalities": ["text", "image"]}
    by_alias = {
        "model_id": "claude-haiku-4-5",
        "aliases": ["claude-haiku-4-5-20251001"],
        "input_modalities": ["text", "image"],
    }
    stale = {"model_id": "claude-3-opus", "input_modalities": ["text", "image", "file"]}

    for record in (by_id, by_alias, stale):
        _update_anthropic.apply_pdf_support(record, support)
    _update_anthropic.apply_pdf_support(by_id, support)  # idempotent

    assert by_id["input_modalities"] == ["text", "image", "file"]
    assert by_alias["input_modalities"] == ["text", "image", "file"]
    assert stale["input_modalities"] == ["text", "image"]


@pytest.mark.parametrize(
    "model_id", ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5"]
)
def test_bundled_claude_models_report_file_input(model_id):
    cap = llmcapa.get(model_id, "anthropic")

    assert "file" in cap.input_modalities
    assert cap.supports("file_input") is True


LIMITS_MD = """## Requirements and limitations

| Requirement | Limit |
| --- | --- |
| Maximum request size | 128 MB on the first-party Claude API (varies by platform; see request size limits) |
| Maximum pages per request | 600 (100 when the request's context window is under 1M tokens) |
| PDF format | Standard PDF format only (no passwords or encryption) |
"""


def test_parse_pdf_limits_reads_the_requirements_table():
    limits = _update_anthropic.parse_pdf_limits(LIMITS_MD)

    assert limits == {
        "max_request_mb": 128,
        "max_pages": 600,
        "max_pages_small_context": 100,
    }


def test_parse_pdf_limits_fails_closed():
    with pytest.raises(ValueError):
        _update_anthropic.parse_pdf_limits("## Requirements\n\nNo table here.")


def test_fetch_pdf_limits_uses_the_pdf_support_page():
    limits = _update_anthropic.fetch_pdf_limits(lambda url: LIMITS_MD)

    assert limits["max_pages"] == 600


def test_apply_pdf_document_uses_context_window_for_page_limit():
    support = {"claude-opus-5-5", "claude-haiku-4-5-20251001"}
    limits = {"max_request_mb": 128, "max_pages": 600, "max_pages_small_context": 100}
    big = {"model_id": "claude-opus-5-5", "context_window": 1_048_576}
    small = {
        "model_id": "claude-haiku-4-5",
        "aliases": ["claude-haiku-4-5-20251001"],
        "context_window": 200_000,
    }
    stale = {
        "model_id": "claude-3-opus",
        "context_window": 200_000,
        "document": {"source_url": _update_anthropic.PDF_SOURCE},
    }

    for record in (big, small, stale):
        _update_anthropic.apply_pdf_document(record, support, limits, "2026-12-13")

    assert big["document"]["max_pages"] == 600
    assert big["document"]["input_mime_types"] == ["application/pdf", "text/plain"]
    assert big["document"]["source_url"] == _update_anthropic.PDF_SOURCE
    assert big["document"]["checked_at"] == "2026-12-13"
    # The 128 MB figure is a whole-request limit, never a per-file one.
    assert "max_input_bytes" not in big["document"]
    assert small["document"]["max_pages"] == 100
    assert "document" not in stale


def test_apply_pdf_document_clears_stale_profile_reference():
    # Bundled records store the document as a master profile index; the
    # stale cleanup must resolve the reference before checking its source.
    from llmcapa._masters import CAPABILITY_PROFILES

    profiles = CAPABILITY_PROFILES["document"]
    pdf_ref = next(
        i
        for i, p in enumerate(profiles)
        if p.get("source_url") == _update_anthropic.PDF_SOURCE
    )
    other_ref = next(
        i
        for i, p in enumerate(profiles)
        if p.get("source_url") != _update_anthropic.PDF_SOURCE
    )
    limits = {"max_request_mb": 128, "max_pages": 600, "max_pages_small_context": 100}
    stale = {
        "model_id": "claude-3-opus",
        "context_window": 200_000,
        "document": pdf_ref,
    }
    other = {
        "model_id": "claude-3-opus",
        "context_window": 200_000,
        "document": other_ref,
    }

    _update_anthropic.apply_pdf_document(stale, set(), limits, "2026-12-13")
    _update_anthropic.apply_pdf_document(other, set(), limits, "2026-12-13")

    assert "document" not in stale
    assert other["document"] == other_ref


@pytest.mark.parametrize(
    "model_id,max_pages",
    [
        ("claude-opus-4-5", 100),
        ("claude-opus-4-8", 600),
        ("claude-sonnet-4-6", 600),
        ("claude-haiku-4-5", 100),
        ("claude-fable-5", 600),
    ],
)
def test_bundled_claude_models_carry_document_record(model_id, max_pages):
    cap = llmcapa.get(model_id, "anthropic")

    assert cap.document is not None
    assert cap.document.accepts_file is True
    assert cap.document.accepts_url is True
    assert cap.document.accepts_file_id is True
    assert list(cap.document.input_mime_types) == ["application/pdf", "text/plain"]
    assert cap.document.max_pages == max_pages
    assert (
        cap.document.source_url
        == "https://platform.claude.com/docs/en/build-with-claude/pdf-support"
    )
    assert date.fromisoformat(cap.document.checked_at).isoformat() == cap.document.checked_at
