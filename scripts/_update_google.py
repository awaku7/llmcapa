"""Update google.json using Google's official pricing and model detail pages.

Model IDs and token prices come from the pricing page. Token limits, modalities,
and explicit capability badges come from matching model detail pages. Existing
catalog values are preserved when an official page omits or cannot verify them.
"""

from __future__ import annotations

import json
import re
import shutil
import ssl
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from _computer_use_metadata import (
    GOOGLE_COMPUTER_USE_SOURCE,
    google_computer_use_capability,
    google_computer_use_shutdowns,
    parse_google_computer_use_models,
    parse_google_computer_use_shutdowns,
    register_computer_use_models,
)

WORKDIR = Path(__file__).resolve().parents[1]
OUT = WORKDIR / "src" / "llmcapa" / "data" / "google.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "google.json"
)
SOURCE = "https://ai.google.dev/gemini-api/docs/pricing"
MODEL_DETAILS_SOURCE = "https://ai.google.dev/gemini-api/docs/models"
VIDEO_UNDERSTANDING_SOURCE = "https://ai.google.dev/gemini-api/docs/video-understanding"
DEPRECATIONS_SOURCE = "https://ai.google.dev/gemini-api/docs/deprecations"
MODEL_INDEX_SOURCE = "https://aistudio.google.com/docs/models"
DOCUMENT_PROCESSING_SOURCE = "https://ai.google.dev/gemini-api/docs/document-processing"
# Per-file document limits from the official Document understanding page
# (DOCUMENT_PROCESSING_SOURCE): up to 50 MB per file and 1,000 pages per
# PDF, for inline data and Files API uploads alike (checked 2026-12-13).
DOCUMENT_MAX_INPUT_BYTES = 50_000_000
DOCUMENT_MAX_PAGES = 1000
PRICING_SOURCE = "https://aistudio.google.com/docs/pricing"
# The Gemini 4 text models whose pages carry the family modality
# matrix. Their thinking level values are parsed from each page's
# Thinking badge (see parse_thinking_level_badge); the live and
# translate variants are handled by their own applies and stay out.
GOOGLE_GEMINI_4_MODEL_IDS = frozenset(
    {
        "gemini-4-argon",
        "gemini-4-carbon",
        "gemini-4-hydrogen",
        "gemini-4-neon",
    }
)

GOOGLE_GEMINI_LIVE_VIDEO_SPECS = {
    "gemini-3.8-live": {
        "source": "https://ai.google.dev/gemini-api/docs/live-api/capabilities",
        "input_formats": ["individual JPEG or PNG video frames"],
        "input_mime_types": ["image/jpeg", "image/png"],
        "max_input_fps": 1,
    },
}


def normalize_native_endpoint(model: dict) -> None:
    """Mark Google Gemini entries as using the native Google API."""
    try:
        from _endpoint_refs import resolve_endpoint_ref
    except ImportError:  # package-style imports
        from scripts._endpoint_refs import resolve_endpoint_ref

    extra = model.get("extra") or {}
    endpoints = extra.get("endpoints") or []
    resolved = []
    changed = False
    for endpoint in endpoints:
        current = endpoint
        candidate = endpoint
        if isinstance(endpoint, int):
            candidate = resolve_endpoint_ref(endpoint)
        if isinstance(candidate, dict):
            base_url = str(candidate.get("base_url") or "")
            if "generativelanguage.googleapis.com" in base_url and (
                candidate.get("protocol") != "google-generative-language"
                or candidate.get("auth") != "api-key"
            ):
                updated = dict(candidate)
                updated["protocol"] = "google-generative-language"
                updated["auth"] = "api-key"
                current = updated
                changed = True
        resolved.append(current)
    if endpoints and changed:
        extra["endpoints"] = resolved
        model["extra"] = extra


def fetch(url: str) -> str:
    """Fetch a Google documentation page (with a controlled TLS fallback)."""
    request = Request(url, headers={"User-Agent": "llmcapa-google-updater/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", "replace")
    except (ssl.SSLCertVerificationError, URLError) as exc:
        reason = getattr(exc, "reason", exc)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        # Some corporate MITM certificates are rejected by Python's validator.
        # Keep the fallback explicit and limited to this public documentation fetch.
        context = ssl._create_unverified_context()
        with urlopen(request, context=context, timeout=30) as response:
            return response.read().decode("utf-8", "replace")


def parse_price(cell: str) -> float | None:
    match = re.search(r"\$([0-9]+(?:\.[0-9]+)?)", cell.replace(",", ""))
    return float(match.group(1)) if match else None


def _pricing_table_feature_price(section: str, label: str) -> float | None:
    """Read a paid price from legacy bullet, Markdown-pipe, or HTML table rows."""
    for row in re.split(r"(?m)^\s*---\s*$", section):
        cells = [
            line.strip()[1:].strip()
            for line in row.splitlines()
            if re.match(r"^\s*\*\s+", line)
        ]
        if cells and re.match(rf"{re.escape(label)}\b", cells[0], re.IGNORECASE):
            for cell in reversed(cells[1:]):
                price = parse_price(cell)
                if price is not None:
                    return price

    for line in section.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) > 1 and re.match(
            rf"{re.escape(label)}\b", cells[0], re.IGNORECASE
        ):
            for cell in reversed(cells[1:]):
                price = parse_price(cell)
                if price is not None:
                    return price

    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", section, re.DOTALL | re.IGNORECASE):
        cells = re.findall(
            r"<(?:td|th)\b[^>]*>(.*?)</(?:td|th)>",
            row,
            re.DOTALL | re.IGNORECASE,
        )
        if len(cells) < 2:
            continue
        first = re.sub(r"<[^>]+>", " ", unescape(cells[0])).strip()
        if not re.match(rf"{re.escape(label)}\b", first, re.IGNORECASE):
            continue
        for cell in reversed(cells[1:]):
            text = re.sub(r"<[^>]+>", " ", unescape(cell))
            price = parse_price(text)
            if price is not None:
                return price
    return None


def _markdown_model_sections(markdown: str):
    """Yield model IDs and their pricing-page sections from official Markdown."""
    headings = list(
        re.finditer(
            r'(?m)^##\s+.*?(?:\{%\s*id="(gemini-[^"]+)"\s*%\}|\{#(gemini-[^}]+)\})',
            markdown,
        )
    )
    for index, heading in enumerate(headings):
        end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(markdown)
        )
        yield heading.group(1) or heading.group(2), markdown[heading.start() : end]


def _html_paid_price_cell(section: str, label: str) -> str | None:
    """Return the paid-tier cell text for a feature row in an HTML table."""
    for row in re.finditer(r"<tr[^>]*>(.*?)</tr>", section, re.DOTALL | re.IGNORECASE):
        cells = re.findall(
            r"<t[hd][^>]*>(.*?)</t[hd]>", row.group(1), re.DOTALL | re.IGNORECASE
        )
        if len(cells) < 3:
            continue
        first = re.sub(r"<[^>]+>", "", cells[0]).strip()
        if not re.match(rf"{re.escape(label)}\b", first, re.IGNORECASE):
            continue
        return re.sub(r"<[^>]+>", "", cells[-1]).strip()
    return None


def _standard_price_source(section: str) -> str | None:
    """Return the Standard tier's pricing markup from a model section."""
    tab = re.search(
        r'\{%\s*tab title="Standard"\s*%\}(.*?)\{%\s*/tab\s*%\}',
        section,
        re.DOTALL,
    )
    if tab:
        return tab.group(1)
    tier = re.search(r"(?m)^Standard[ \t]*$", section)
    if tier:
        table = re.search(
            r"<table.*?</table>", section[tier.end() :], re.DOTALL | re.IGNORECASE
        )
        if table:
            return table.group(0)
    if "{% tabs" not in section and re.search(
        r"Paid Tier,\s*per 1M tokens in USD", section, re.IGNORECASE
    ):
        # Some official products publish a single pricing table
        # directly instead of using tier tabs.
        return section
    return None


def _price_as_of(cell: str, today: date) -> float | None:
    """Resolve a price cell to the rate in effect on ``today``.

    Cells may carry dated rates ("$0.75 through December 31, 2026.
    $1.50 starting January 1, 2027."); the rate whose period covers
    ``today`` wins.  Undated cells keep the first stated price.
    """

    def _day(text: str) -> date:
        return datetime.strptime(text, "%B %d, %Y").date()

    starts = [
        (_day(match.group(2)), float(match.group(1)))
        for match in re.finditer(
            r"\$([0-9]+(?:\.[0-9]+)?)(?:\s*\([^)]*\))?\s+starting\s+([A-Z][a-z]+ \d{1,2}, \d{4})",
            cell,
        )
    ]
    throughs = [
        (_day(match.group(2)), float(match.group(1)))
        for match in re.finditer(
            r"\$([0-9]+(?:\.[0-9]+)?)(?:\s*\([^)]*\))?\s+through\s+([A-Z][a-z]+ \d{1,2}, \d{4})",
            cell,
        )
    ]
    if starts:
        started = [(day, price) for day, price in starts if day <= today]
        if started:
            # A cell may state several modalities' rates for the same
            # date; the first stated rate is the base one, matching
            # parse_price's first-price convention.
            latest = max(day for day, _price in started)
            return next(price for day, price in started if day == latest)
        if throughs and today <= throughs[0][0]:
            return throughs[0][1]
        return None
    if throughs:
        return throughs[0][1] if today <= throughs[0][0] else None
    return parse_price(cell)


def _markdown_paid_price_cell(section: str, label: str) -> str | None:
    """Return the paid-tier cell for a feature row in a docs Markdown table."""
    html_cell = _html_paid_price_cell(section, label)
    if html_cell is not None:
        return html_cell
    for row in re.split(r"(?m)^[ \t]*---[ \t]*$", section):
        first_cell = re.search(r"(?m)^[ \t]*\*[ \t]*(.*?)\s*$", row)
        if not first_cell or not re.match(
            rf"{re.escape(label)}\b", first_cell.group(1), re.IGNORECASE
        ):
            continue
        cells = list(re.finditer(r"(?m)^[ \t]*\*[ \t]*", row))
        if len(cells) < 3:
            return None
        return row[cells[2].end() :]
    return None


def discover_prices(
    page_html: str | None = None,
    today: date | None = None,
) -> dict[str, tuple[float, float, int]]:
    """Read model IDs and current token prices from Google's pricing tables."""
    if today is None:
        today = date.today()
    html = page_html if page_html is not None else fetch(SOURCE)
    headings = list(
        re.finditer(
            r'<h2 id="([^"]+)"[^>]*>.*?</h2>\s*<em>.*?<code[^>]*>([^<]+)</code>',
            html,
            re.DOTALL,
        )
    )
    discovered: dict[str, tuple[float, float, int]] = {}

    # Google now publishes the pricing page's source as Markdown embedded in
    # the docs HTML. The older rendered-table markup above is still supported
    # for cached/legacy pages, but does not contain the current Gemini 4 rows.
    if not headings:
        markdown = google_docs_markdown(html)
        sections = list(_markdown_model_sections(markdown))
        for model_id, section in sections:
            price_source = _standard_price_source(section)
            if price_source is None:
                continue

            input_cell = _markdown_paid_price_cell(price_source, "Input price")
            output_cell = _markdown_paid_price_cell(price_source, "Output price")
            inp = _price_as_of(input_cell, today) if input_cell else None
            out = _price_as_of(output_cell, today) if output_cell else None
            if inp is not None and out is not None:
                # Pricing pages do not publish context limits. They are read
                # from each model's official detail page below.
                discovered[model_id] = (inp, out, 0)
        if len(sections) >= 10 and len(discovered) < 10:
            raise ValueError(
                "Google pricing page: parsed "
                f"{len(sections)} model sections but derived prices for only "
                f"{len(discovered)}; the page format may have changed"
            )
        return discovered

    for index, match in enumerate(headings):
        model_id = match.group(2).strip()
        if not model_id.startswith("gemini-"):
            continue
        section_end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(html)
        )
        section = html[match.start() : section_end]

        def paid_price(label: str, source: str = section) -> float | None:
            row = re.search(
                rf"<tr>.*?{label}.*?</tr>", source, re.DOTALL | re.IGNORECASE
            )
            if not row:
                return None
            cells = re.findall(r"<td[^>]*>(.*?)</td>", row.group(0), re.DOTALL)
            return _price_as_of(cells[-1], today) if cells else None

        inp, out = paid_price("Input price"), paid_price("Output price")
        if inp is not None and out is not None:
            # Pricing pages do not publish context limits. They are read
            # from each model's official detail page below.
            discovered[model_id] = (inp, out, 0)
    return discovered


def discover_modality_pricing(
    page_html: str,
) -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    """Extract modality-specific token/minute prices stated in pricing rows.

    The regular catalog pricing fields retain the first token rates for the
    model. This supplements those fields when Google's official page prices
    individual input/output modalities differently.
    """
    markdown = google_docs_markdown(page_html)
    modality_prices: dict[str, dict[str, dict[str, dict[str, float]]]] = {}
    price_pattern = re.compile(
        r"\$([0-9]+(?:\.[0-9]+)?)(?:\s+or\s+\$([0-9]+(?:\.[0-9]+)?)\s*/\s*min)?"
        r"\s*\(([^)]+)\)",
        re.IGNORECASE,
    )
    for model_id, section in _markdown_model_sections(markdown):
        price_source = _standard_price_source(section)
        if price_source is None:
            continue

        for direction, label in (("input", "Input price"), ("output", "Output price")):
            paid_cell = _markdown_paid_price_cell(price_source, label)
            if not paid_cell:
                continue
            for match in price_pattern.finditer(paid_cell):
                token_price = float(match.group(1))
                minute_price = float(match.group(2)) if match.group(2) else None
                modalities = re.split(
                    r"\s*(?:/|,|\band\b)\s*", match.group(3), flags=re.IGNORECASE
                )
                for modality in modalities:
                    modality = modality.strip().lower()
                    if not modality:
                        continue
                    values = {"per_1m_tokens": token_price}
                    if minute_price is not None:
                        values["per_minute"] = minute_price
                    modality_prices.setdefault(model_id, {}).setdefault(direction, {})[
                        modality
                    ] = values
    return modality_prices


def apply_modality_pricing(
    model: dict, details: dict[str, dict[str, dict[str, float]]] | None
) -> None:
    """Attach official modality-specific prices without changing base pricing."""
    if not details:
        return
    extra = model.get("extra") or {}
    extra["pricing_by_modality"] = {**details, "currency": "USD"}
    model["extra"] = extra


def _modalities_from_model_text(value: str) -> list[str]:
    """Normalize documented Google input/output types to catalog modalities."""
    patterns = (
        ("text", r"\btext\b"),
        ("image", r"\bimages?\b"),
        ("audio", r"\baudio\b|\bspeech\b"),
        ("video", r"\bvideo\b"),
        ("file", r"\bpdf\b|\bfile\b"),
    )
    lowered = value.lower()
    return [name for name, pattern in patterns if re.search(pattern, lowered)]


def parse_model_metadata(
    markdown: str, expected_model_id: str
) -> dict[str, Any] | None:
    """Parse limits, modalities, and explicit capability badges from a model page."""
    code_match = re.search(r"(?is)\bModel code\b.*?`([^`]+)`", markdown)
    if not code_match or code_match.group(1).strip() != expected_model_id:
        return None

    metadata: dict[str, Any] = {}
    for label, key in (
        ("Input token limit", "context_window"),
        ("Output token limit", "max_output_tokens"),
    ):
        match = re.search(rf"(?i)\*\*{re.escape(label)}\*\*\s*([\d,]+)", markdown)
        if match:
            metadata[key] = int(match.group(1).replace(",", ""))

    input_match = re.search(r"(?im)^.*?\*\*Inputs\*\*\s*([^\r\n]+)", markdown)
    output_match = re.search(r"(?im)^.*?\*\*Output\*\*\s*([^\r\n]+)", markdown)
    inputs = _modalities_from_model_text(input_match.group(1)) if input_match else []
    outputs = _modalities_from_model_text(output_match.group(1)) if output_match else []
    if inputs:
        metadata["input_modalities"] = inputs
        metadata["supports_vision"] = "image" in inputs
        metadata["supports_audio_input"] = "audio" in inputs
    if outputs:
        metadata["output_modalities"] = outputs
        metadata["supports_audio_output"] = "audio" in outputs

    for label, key in (
        ("Function calling", "supports_function_calling"),
        ("Structured outputs", "supports_json_mode"),
        ("Thinking", "supports_reasoning"),
        ("Live API", "supports_realtime"),
    ):
        supported = _documented_capability(markdown, label)
        if supported is not None:
            metadata[key] = supported
    if metadata.get("supports_realtime"):
        metadata["supports_streaming"] = True
    thinking_level_expressions = re.findall(
        r"\(`thinking_level`\s+set to\s+((?:`[A-Z][A-Z0-9_]*`[\s,]*(?:\bor\b[\s,]*)?)+)\)",
        markdown,
        re.IGNORECASE | re.DOTALL,
    )
    thinking_levels = list(
        dict.fromkeys(
            value.lower()
            for expression in thinking_level_expressions
            for value in re.findall(r"`([A-Z][A-Z0-9_]*)`", expression)
        )
    )
    default_level = re.search(
        r"omit\s+`thinking_level`\s+or\s+set\s+`([A-Z][A-Z0-9_]*)`",
        markdown,
        re.IGNORECASE,
    )
    if default_level:
        default = default_level.group(1).lower()
        thinking_levels = [default, *[x for x in thinking_levels if x != default]]
    if thinking_levels:
        metadata["supports_thinking_level"] = True
        metadata["thinking_level_values"] = thinking_levels
        metadata["thinking_control"] = {
            "kind": "level",
            "parameter": "thinking_level",
            "values": thinking_levels,
            **({"default": default} if default_level else {}),
        }
    elif expected_model_id in GOOGLE_GEMINI_4_MODEL_IDS:
        # The Gemini 4 pages state their levels only in the Thinking
        # badge label, not in the prose the expressions above read.
        badge_levels = parse_thinking_level_badge(markdown)
        if badge_levels:
            metadata["supports_thinking_level"] = True
            metadata["thinking_level_values"] = badge_levels
            metadata["thinking_control"] = {
                "kind": "level",
                "parameter": "thinking_level",
                "values": badge_levels,
            }
    return metadata or None


def parse_model_token_limits(
    markdown: str, expected_model_id: str
) -> dict[str, int] | None:
    """Return only exact token-limit values from a matching Google model page."""
    metadata = parse_model_metadata(markdown, expected_model_id)
    if metadata is None:
        return None
    limits = {
        key: metadata[key]
        for key in ("context_window", "max_output_tokens")
        if key in metadata
    }
    return limits or None


def discover_model_specs(
    model_ids: Iterable[str], *, fetcher=None
) -> dict[str, dict[str, Any]]:
    """Fetch official model pages and return verified model metadata.

    Batch aliases share their base model page. A missing page or undocumented
    value is left unknown rather than being filled with a family-wide guess.
    """
    fetch_page = fetcher or fetch
    requested_ids = [str(model_id) for model_id in model_ids]
    page_ids = list(
        dict.fromkeys(
            model_id.split(":", 1)[0]
            for model_id in requested_ids
            if model_id.startswith("gemini-")
            and not model_id.startswith("gemini-decision-")
        )
    )

    def fetch_limits(model_id: str):
        source = f"{MODEL_DETAILS_SOURCE}/{model_id}"
        try:
            markdown = google_docs_markdown(fetch_page(source))
        except (OSError, TimeoutError, ValueError, ssl.SSLError):
            return model_id, None
        metadata = parse_model_metadata(markdown, model_id)
        if metadata is None:
            return model_id, None
        return model_id, {**metadata, "source_url": source}

    with ThreadPoolExecutor(max_workers=8) as executor:
        fetched = dict(executor.map(fetch_limits, page_ids))

    return {
        requested_id: fetched[requested_id.split(":", 1)[0]]
        for requested_id in requested_ids
        if fetched.get(requested_id.split(":", 1)[0]) is not None
    }


def discover_model_token_limits(
    model_ids: Iterable[str], *, fetcher=None
) -> dict[str, dict[str, int | str]]:
    """Compatibility helper returning only token limits and their source."""
    specs = discover_model_specs(model_ids, fetcher=fetcher)
    return {
        model_id: {
            key: value
            for key, value in spec.items()
            if key in {"context_window", "max_output_tokens", "source_url"}
        }
        for model_id, spec in specs.items()
        if "context_window" in spec or "max_output_tokens" in spec
    }


def apply_model_metadata(model: dict, metadata: dict[str, Any] | None) -> bool:
    """Apply verified model-page values and retain their source in metadata."""
    if not metadata:
        return False
    for key in (
        "context_window",
        "max_output_tokens",
        "input_modalities",
        "output_modalities",
        "supports_vision",
        "supports_audio_input",
        "supports_audio_output",
        "supports_function_calling",
        "supports_json_mode",
        "supports_reasoning",
        "supports_streaming",
        "supports_realtime",
        "supports_thinking_level",
        "thinking_level_values",
        "thinking_control",
    ):
        if key in metadata:
            model[key] = deepcopy(metadata[key])
    extra = model.get("extra") or {}
    extra["model_specs_source"] = metadata.get("source_url")
    extra["model_specs_checked_at"] = datetime.now(timezone.utc).date().isoformat()
    if "supports_realtime" in metadata:
        extra["realtime_api"] = bool(metadata["supports_realtime"])
    model["extra"] = extra
    return True


def apply_model_token_limits(model: dict, limits: dict[str, int | str] | None) -> bool:
    """Apply verified token limits and retain their source in model metadata."""
    return apply_model_metadata(model, limits)


def discover_metadata(html: str) -> tuple[dict[str, dict], dict[str, str]]:
    """Extract non-token prices and shutdown dates from each official model section."""
    headings = list(
        re.finditer(
            r'<h2 id="([^"]+)"[^>]*>.*?</h2>\s*<em>.*?<code[^>]*>([^<]+)</code>',
            html,
            re.DOTALL,
        )
    )
    extras: dict[str, dict] = {}
    deprecations: dict[str, str] = {}
    for index, match in enumerate(headings):
        model_id = match.group(2).strip()
        section_end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(html)
        )
        section = html[match.start() : section_end]
        extra: dict = {"source": SOURCE, "discovered_from": SOURCE}
        for label, key in (
            ("Image output", "image_output_per_1m"),
            ("Video output", "video_output_per_1m"),
        ):
            row = re.search(
                rf"<tr>.*?{label}.*?</tr>", section, re.DOTALL | re.IGNORECASE
            )
            if row:
                cells = re.findall(r"<td[^>]*>(.*?)</td>", row.group(0), re.DOTALL)
                value = parse_price(cells[-1]) if cells else None
                if value is not None:
                    extra[key] = value
        song = re.search(
            r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:per|/)?\s*song", section, re.IGNORECASE
        )
        if song:
            extra.update({"price_per_song": float(song.group(1)), "unit": "song"})
        if len(extra) > 2:
            extras[model_id] = extra
        retired = re.search(
            r"(?:shutdown|shut down|discontinu\w*).*?(20\d{2}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2},? 20\d{2})",
            section,
            re.IGNORECASE | re.DOTALL,
        )
        if retired:
            date = retired.group(1)
            try:
                date = (
                    datetime.strptime(date, "%B %d, %Y")
                    .replace(tzinfo=timezone.utc)
                    .strftime("%Y-%m-%d")
                )
            except ValueError:
                pass
            deprecations[model_id] = date
    return extras, deprecations


def google_docs_markdown(page_html: str) -> str:
    """Extract the public Markdown payload embedded in a Google docs page."""
    match = re.search(
        r"<noscript>\s*<pre>(.*?)</pre>\s*</noscript>",
        page_html,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        raise ValueError("Google docs page has no embedded Markdown content")
    return unescape(match.group(1))


def discover_decision_model_index(
    markdown: str, *, source: str = MODEL_INDEX_SOURCE
) -> tuple[str, str, str]:
    """Find the specialized Decisions API model from Google's official model index."""
    # AI Studio currently renders model tables as standalone Markdown links,
    # while older versions emitted bullet rows and `---` separators. Match
    # either line form and bound each row at the next model link so the
    # Decisions API link inside the description is not mistaken for a row.
    rows = list(re.finditer(r"(?m)^\s*(?:\*\s+)?\[([^\]]+)\]\(([^)]+)\)\s*$", markdown))
    for index, match in enumerate(rows):
        title = match.group(1).strip()
        href = match.group(2).strip()
        if "decision" not in title.casefold() or title.casefold() == "decisions api":
            continue
        if "/models/" not in href.casefold():
            continue
        end = rows[index + 1].start() if index + 1 < len(rows) else len(markdown)
        row = markdown[match.start() : end]
        if "decisions api" not in row.casefold():
            continue
        codes = re.findall(r"`([^`]+)`", row)
        if codes:
            return (
                codes[-1].strip(),
                title,
                urljoin(source, href),
            )
    raise ValueError("official Google model index has no Decisions API model row")


def _markdown_sections(markdown: str) -> list[tuple[str, str]]:
    headings = list(re.finditer(r"(?m)^##\s+(.+)$", markdown))
    sections = []
    for index, heading in enumerate(headings):
        end = (
            headings[index + 1].start() if index + 1 < len(headings) else len(markdown)
        )
        sections.append((heading.group(1), markdown[heading.start() : end]))
    return sections


THINKING_LEVEL_NAMES = frozenset({"minimal", "low", "medium", "high", "xhigh"})


def parse_thinking_level_badge(markdown: str) -> list[str] | None:
    """Read the level list from a model page's Thinking badge label.

    Gemini 4 pages state the values only in the badge label, e.g.
    ``{% badge label=Supported (low, medium, high) type="supported" /%}``.
    Labels that are not a plain level list ("configurable",
    "interleaved reasoning", ...) yield None.
    """
    section = re.search(
        r"\*\*Thinking\*\*(.*?)(?=\{%\s*/section\s*%\})",
        markdown,
        re.DOTALL | re.IGNORECASE,
    )
    if not section:
        return None
    badge = re.search(
        r'{%\s*badge\s+label=Supported \(([^)]*)\)\s+type="supported"\s*/%}',
        section.group(1),
        re.IGNORECASE,
    )
    if not badge:
        return None
    values = [value.strip().lower() for value in badge.group(1).split(",")]
    if not values or any(value not in THINKING_LEVEL_NAMES for value in values):
        return None
    return values


def _documented_capability(markdown: str, name: str) -> bool | None:
    """Read a supported/not-supported badge from the official model page."""
    match = re.search(
        rf"\*\*{re.escape(name)}\*\*(.*?)(?=\{{%\s*/section\s*%\}})",
        markdown,
        re.DOTALL | re.IGNORECASE,
    )
    if match:
        badge = re.search(
            r'\{%\s*badge\b(?=[^%]*\btype="(supported|not-supported)")[^%]*/%\}',
            match.group(1),
            re.IGNORECASE,
        )
        if badge:
            return badge.group(1).lower() == "supported"

    # Current Google model pages render capability tables as linked labels
    # followed by a plain ``supported`` / ``not-supported`` value, rather
    # than the older templated badge markup.
    label = re.search(
        rf"(?mi)^\s*(?:\*\s*)?(?:\[\s*)?\*\*{re.escape(name)}\*\*",
        markdown,
    )
    if not label:
        return None
    first_line = markdown[label.end() :].splitlines()[0]
    first_line = re.sub(r"^\s*\]\([^)]+\)", "", first_line).strip()
    if not first_line:
        for line in markdown[label.end() :].splitlines()[1:]:
            first_line = line.strip()
            if first_line:
                break
    status = first_line.casefold()
    if status == "supported":
        return True
    if status == "not-supported":
        return False
    return None


def _model_page_value(markdown: str, label: str) -> str | None:
    """Read a model-page field whether its value is inline or on the next line."""
    match = re.search(
        rf"(?m)^\s*(?:\*\s*)?\*\*{re.escape(label)}\*\*[ \t]*(.*)$",
        markdown,
        re.IGNORECASE,
    )
    if not match:
        return None
    value = match.group(1).strip()
    if value:
        return value
    for line in markdown[match.end() :].splitlines():
        value = line.strip()
        if not value:
            continue
        if value.startswith(("**", "##")):
            return None
        return value
    return None


def parse_decision_model_docs(
    index_markdown: str,
    model_markdown: str,
    api_markdown: str,
    pricing_markdown: str,
    *,
    index_source: str = MODEL_INDEX_SOURCE,
    pricing_source: str = PRICING_SOURCE,
) -> dict:
    """Build the typed-decision record by parsing Google's official docs."""
    model_id, display_name, model_url = discover_decision_model_index(
        index_markdown, source=index_source
    )
    code_label = re.search(r"\bModel code\b", model_markdown, re.IGNORECASE)
    model_code = (
        re.search(r"`([^`]+)`", model_markdown[code_label.end() :])
        if code_label
        else None
    )
    if not model_code or model_code.group(1).strip() != model_id:
        raise ValueError(
            "Google model page code disagrees with the official model index"
        )

    input_value = _model_page_value(model_markdown, "Inputs")
    output_value = _model_page_value(model_markdown, "Output")
    input_limit = re.search(
        r"\*\*Input token limit\*\*[ \t]*(?:\r?\n[ \t]*)?([\d,]+)",
        model_markdown,
        re.IGNORECASE,
    )
    output_limit = re.search(
        r"\*\*Output token limit\*\*[ \t]*(?:\r?\n[ \t]*)?([\d,]+)",
        model_markdown,
        re.IGNORECASE,
    )
    max_questions = re.search(
        r"up to\s+([\d,]+)\s+questions(?:\s+per request)?",
        model_markdown,
        re.IGNORECASE,
    )
    if not all((input_value, output_value, input_limit, output_limit, max_questions)):
        raise ValueError("Google model page is missing modalities or token limits")

    input_types = input_value
    input_modalities = [
        name
        for name in ("text", "image", "audio", "video")
        if re.search(rf"\b{name}\b", input_types, re.IGNORECASE)
    ]
    accepts_pdf = bool(re.search(r"\bpdf\b", input_types, re.IGNORECASE))
    if accepts_pdf and "file" not in input_modalities:
        input_modalities.append("file")
    if (
        not input_modalities
        or "decision" not in display_name.lower()
        or "probabilit" not in output_value.lower()
    ):
        raise ValueError("Google model page does not describe typed-decision output")
    input_tokens = int(input_limit.group(1).replace(",", ""))
    output_tokens = int(output_limit.group(1).replace(",", ""))
    question_limit = int(max_questions.group(1).replace(",", ""))

    question_kinds: list[str] = []
    answer_fields: list[str] = []
    in_question_table = False
    for line in api_markdown.splitlines():
        if not line.lstrip().startswith("|"):
            if in_question_table:
                break
            continue
        columns = [column.strip() for column in line.strip().strip("|").split("|")]
        if len(columns) != 3:
            continue
        if "question type" in columns[0].lower() and "returns" in columns[2].lower():
            in_question_table = True
            continue
        if not in_question_table:
            continue
        kind = re.search(r"`([^`]+)`", columns[0])
        if not kind:
            continue
        question_kinds.append(kind.group(1))
        answer_fields.extend(re.findall(r"`([^`]+)`", columns[2]))
    question_kinds = list(dict.fromkeys(question_kinds))
    answer_fields = list(dict.fromkeys(answer_fields))
    if not question_kinds or not answer_fields:
        raise ValueError("Decisions API docs lack typed question/answer tables")
    if re.search(r'["\']type["\']\s*:', api_markdown):
        answer_fields.insert(0, "type")

    endpoint_match = re.search(
        r"https://[A-Za-z0-9.-]+/v[0-9]+(?:alpha|beta)?/decisions", api_markdown
    )
    if not endpoint_match:
        raise ValueError("Decisions API docs lack a versioned endpoint URL")
    endpoint = endpoint_match.group(0)
    endpoint_parts = urlsplit(endpoint)
    endpoint_path = endpoint_parts.path
    base_url = endpoint.rsplit("/", 1)[0]
    api_version_match = re.search(r"/(v[0-9]+(?:alpha|beta)?)/", endpoint_path)
    if not api_version_match:
        raise ValueError("could not parse the documented Decisions API version")
    api_version = api_version_match.group(1)

    api_link = re.search(r"\[Decisions API\]\(([^)]+)\)", model_markdown, re.IGNORECASE)
    api_source = urljoin(model_url, api_link.group(1)) if api_link else None
    pricing_match = next(
        (
            (heading, section)
            for heading, section in _markdown_sections(pricing_markdown)
            if model_id in section and re.search(r"Input price", section, re.IGNORECASE)
        ),
        None,
    )
    if not pricing_match:
        raise ValueError("official pricing page has no section for the listed model")
    pricing_heading, pricing_section = pricing_match
    input_price = _pricing_table_feature_price(pricing_section, "Input price")
    if input_price is None:
        raise ValueError(
            "official pricing page has no numeric input price for the model"
        )
    pricing_anchor = re.search(r'\{%\s*id="([^"]+)"\s*%\}', pricing_heading)
    pricing_url = (
        f"{pricing_source}#{pricing_anchor.group(1)}"
        if pricing_anchor
        else pricing_source
    )

    choice_max = re.search(
        r"Evaluates\s+\d+\s+to\s+([\d,]+)\s+options", model_markdown, re.IGNORECASE
    )
    score_max = re.search(
        r"Evaluates\s+\d+\s+to\s+([\d,]+)\s+ordered rubric levels",
        model_markdown,
        re.IGNORECASE,
    )
    checked_at = datetime.now(timezone.utc).date().isoformat()
    thinking = _documented_capability(model_markdown, "Thinking")
    function_calling = _documented_capability(model_markdown, "Function calling")
    structured_outputs = _documented_capability(model_markdown, "Structured outputs")
    text_generation = _documented_capability(model_markdown, "Text generation")
    state_shapes = []
    if re.search(r"\binput\s*=\s*['\"]", api_markdown):
        state_shapes.append("string")
    if re.search(r"\binput\s*=\s*\[", api_markdown):
        state_shapes.append("content_array")

    return {
        "provider": "google",
        "model_id": model_id,
        "display_name": display_name,
        "context_window": input_tokens,
        "max_output_tokens": output_tokens,
        "input_modalities": input_modalities,
        "output_modalities": ["decision"],
        "supports_function_calling": function_calling,
        "supports_json_mode": structured_outputs,
        "supports_json_schema": structured_outputs,
        "supports_streaming": None,
        "supports_vision": "image" in input_modalities,
        "supports_reasoning": None,
        "supports_chat_completion": text_generation,
        "supports_responses_api": None,
        "supports_reasoning_effort": thinking,
        "reasoning_effort_values": None,
        "supports_thinking_budget": thinking,
        "thinking_budget_values": None,
        "supports_thinking_level": thinking,
        "thinking_level_values": None,
        "thinking_control": None,
        "supports_anthropic_api": None,
        "supports_google_api": True,
        "supports_fim": None,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "pricing": {
            "input_per_1m": input_price,
            "output_per_1m": 0.0 if output_tokens == 0 else None,
            "currency": "USD",
        },
        "deprecated": False,
        "aliases": [],
        "extra": {
            "endpoints": [
                {
                    "base_url": base_url,
                    "protocol": "google-generative-language",
                    "auth": "api-key",
                    "source": api_source or model_url,
                }
            ],
            "source": model_url,
            "pricing_source": pricing_url,
        },
        "decision": {
            "decision": True,
            "question_kinds": question_kinds,
            "answer_fields": answer_fields,
            "returns_probabilities": "probabilities" in answer_fields,
            "returns_confidence": "confidence" in answer_fields,
            "calibrated_confidence": None,
            "parallel_questions": bool(
                re.search(r"one forward pass", api_markdown, re.IGNORECASE)
            ),
            "free_form_text": output_tokens > 0,
            "type_errors_possible": None,
            "deterministic": None,
            "state_shapes": state_shapes,
            "max_state_tokens": None,
            "max_total_tokens": input_tokens,
            "output_token_billing": output_tokens > 0,
            "max_questions": question_limit,
            "cardinality_max": None,
            "endpoints": [endpoint],
            "source_url": api_source,
            "checked_at": checked_at,
            "status": "documented",
            "extra": {
                "endpoint_protocol": f"google-gemini-decisions-{api_version}",
                "endpoint_path": endpoint_path,
                "api_version": api_version,
                "max_input_tokens": input_tokens,
                "max_choice_options": (
                    int(choice_max.group(1).replace(",", "")) if choice_max else None
                ),
                "max_score_levels": (
                    int(score_max.group(1).replace(",", "")) if score_max else None
                ),
                "output_tokens": output_tokens,
            },
        },
        "document": {
            "accepts_file": accepts_pdf,
            "input_formats": ["pdf"] if accepts_pdf else [],
            "input_mime_types": ["application/pdf"] if accepts_pdf else [],
            **(
                {
                    "max_input_bytes": DOCUMENT_MAX_INPUT_BYTES,
                    "max_pages": DOCUMENT_MAX_PAGES,
                    "extra": {"limits_source": DOCUMENT_PROCESSING_SOURCE},
                }
                if accepts_pdf
                else {}
            ),
            "source_url": model_url,
            "checked_at": checked_at,
            "status": "documented",
        },
    }


def discover_decision_model(pricing_html: str) -> dict:
    """Discover the Decisions API model entirely from Google's official docs."""
    index_markdown = google_docs_markdown(fetch(MODEL_INDEX_SOURCE))
    model_id, _display_name, model_url = discover_decision_model_index(index_markdown)
    model_markdown = google_docs_markdown(fetch(model_url))
    api_link = re.search(r"\[Decisions API\]\(([^)]+)\)", model_markdown, re.IGNORECASE)
    if not api_link:
        raise ValueError("official model page does not link to the Decisions API docs")
    api_markdown = google_docs_markdown(fetch(urljoin(model_url, api_link.group(1))))
    record = parse_decision_model_docs(
        index_markdown,
        model_markdown,
        api_markdown,
        google_docs_markdown(pricing_html),
    )
    if record["model_id"] != model_id:
        raise ValueError("discovered model ID changed between official docs pages")
    return record


# The Gemini 2.5 Flash model page's Inputs line omits PDF, although the
# official Document understanding page covers the Gemini 2.5 models (it
# documents their per-page token count) and the model's document record
# already accepts files. Keep the modality in step with the document
# record for this page omission (verified 2026-12-13).
DOCUMENT_INPUT_PAGE_OMISSIONS = {"gemini-2.5-flash"}


def apply_document_input_omission(model: dict) -> None:
    """Restore the file modality for a model page that omits PDF input."""
    base_id = str(model.get("model_id", "")).removesuffix(":batch")
    if base_id not in DOCUMENT_INPUT_PAGE_OMISSIONS:
        return
    modalities = list(model.get("input_modalities") or ["text"])
    if "file" not in modalities:
        modalities.append("file")
    model["input_modalities"] = modalities


def template_for(model_id: str) -> dict:
    """Build conservative metadata for a newly documented Gemini model."""
    display = model_id.replace("-", " ").title()
    gemini_4_spec = model_id if model_id in GOOGLE_GEMINI_4_MODEL_IDS else None
    # Gemini's native API exposes thinking_budget for Gemini 2.5 and
    # thinking_level for Gemini 3+. reasoning_effort is an OpenAI parameter,
    # not a native Google API parameter, so it must not be advertised here.
    is_specialized = any(tag in model_id for tag in ("-image", "-tts", "-native-audio"))
    is_gemini_25_thinking = (
        re.match(r"^gemini-2\.5(?:-|$)", model_id) is not None and not is_specialized
    )
    # The official thinking-level matrix differs by Gemini generation.
    # The 3.8 live model does not expose thinking levels; the Gemini 4
    # values are parsed from each model page (parse_model_metadata),
    # so the template leaves them unset.
    modern_level_models = {
        "gemini-3.8-flash",
        "gemini-3.8-live-extended-thinking",
    }
    is_modern_level = model_id in modern_level_models
    is_gemini_3_thinking = (
        re.match(r"^gemini-3(?:\.|-|$)", model_id) is not None
        and not is_specialized
        and not model_id.startswith("gemini-3.8-")
    )
    budget_values = (
        {"type": "token_range", "min": 0, "max": 24576}
        if is_gemini_25_thinking
        else None
    )
    level_values = (
        ["low", "medium", "high"]
        if is_modern_level
        else (["minimal", "low", "medium", "high"] if is_gemini_3_thinking else None)
    )
    control = (
        {
            "kind": "budget",
            "parameter": "thinking_budget",
            **budget_values,
        }
        if budget_values
        else (
            {
                "kind": "level",
                "parameter": "thinking_level",
                "values": level_values,
            }
            if level_values
            else None
        )
    )
    extra = {"source": SOURCE, "discovered_from": SOURCE}
    if gemini_4_spec:
        extra.update(
            {
                "source": f"https://ai.google.dev/gemini-api/docs/models/{model_id}",
                "long_decode_max_output_tokens": 1_048_576,
                "long_decode_requires_opt_in": True,
            }
        )
    return {
        "display_name": display,
        # Modalities are populated from each model's official detail
        # page (apply_model_metadata); the template only sets a default.
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_vision": bool(gemini_4_spec)
        or any(x in model_id for x in ("image", "vision")),
        "supports_reasoning": bool(gemini_4_spec)
        or any(x in model_id for x in ("pro", "flash")),
        "supports_chat_completion": True,
        "supports_reasoning_effort": False,
        "reasoning_effort_values": None,
        "supports_thinking_budget": is_gemini_25_thinking,
        "thinking_budget_values": budget_values,
        "supports_thinking_level": level_values is not None,
        "thinking_level_values": level_values,
        "thinking_control": control,
        # Limits are populated from each model's official detail page. Gemini
        # 4 is the exception because its family specs are explicitly verified.
        "max_output_tokens": 65_536 if gemini_4_spec else 0,
        "extra": extra,
    }


def apply_gemini4_metadata(
    model: dict, video_mime_types: list[str] | None = None
) -> None:
    """Apply the modality matrix from Google's current Gemini 4 model pages."""
    model_id = model.get("model_id", "")
    if model_id not in GOOGLE_GEMINI_4_MODEL_IDS:
        return

    # Modalities verified from the model's own detail page (or already
    # carried in the record) win over the family template defaults.
    preserved_modalities = {
        field: deepcopy(model[field])
        for field in ("input_modalities", "output_modalities")
        if model.get(field)
    }
    # Thinking levels parsed from the model's own page (or already
    # carried in the record) likewise win over the template, which no
    # longer carries per-model values.
    if model.get("thinking_level_values"):
        for field in (
            "supports_thinking_level",
            "thinking_level_values",
            "thinking_control",
        ):
            if field in model:
                preserved_modalities[field] = deepcopy(model[field])
    template = template_for(model_id)
    for field in (
        "input_modalities",
        "output_modalities",
        "supports_function_calling",
        "supports_json_mode",
        "supports_vision",
        "supports_reasoning",
        "supports_chat_completion",
        "supports_reasoning_effort",
        "supports_thinking_budget",
        "thinking_budget_values",
        "supports_thinking_level",
        "thinking_level_values",
        "thinking_control",
        "max_output_tokens",
    ):
        model[field] = deepcopy(template[field])
    model.update(preserved_modalities)
    model["context_window"] = 1_048_576
    model["supports_audio_input"] = True
    model["supports_audio_output"] = False
    model["audio"] = {
        "accepts_audio_input": True,
        "speech_generation": False,
        "speech_understanding": True,
        "supports_streaming": None,
        "supports_realtime": False,
        "source_url": f"https://ai.google.dev/gemini-api/docs/models/{model_id}",
        "status": "documented",
        "endpoints": {"speech_understanding": True},
        "extra": {},
    }
    model["video"] = {
        "accepts_video_input": True,
        "generation": False,
        "understanding": True,
        "text_to_video": False,
        "image_to_video": False,
        "video_to_video": False,
        "supports_streaming": None,
        "supports_realtime": False,
        "source_url": f"https://ai.google.dev/gemini-api/docs/models/{model_id}",
        "status": "documented",
        "endpoints": {"understanding": True},
        "input_mime_types": list(
            video_mime_types or (model.get("video") or {}).get("input_mime_types") or []
        ),
        "extra": {},
    }
    extra = model.get("extra") or {}
    extra.update(template["extra"])
    extra["checked_at"] = datetime.now(timezone.utc).date().isoformat()
    model["extra"] = extra


def apply_google_gemini_live_video_metadata(model: dict) -> None:
    """Record video frames accepted by Google's Gemini Live API."""
    spec = GOOGLE_GEMINI_LIVE_VIDEO_SPECS.get(model.get("model_id", ""))
    if not spec:
        return

    model["input_modalities"] = list(
        dict.fromkeys([*(model.get("input_modalities") or ["text"]), "video"])
    )
    model["supports_audio_input"] = True
    model["supports_audio_output"] = True
    model["video"] = {
        "accepts_video_input": True,
        "generation": False,
        "understanding": True,
        "text_to_video": False,
        "image_to_video": False,
        "video_to_video": False,
        "supports_streaming": True,
        "supports_realtime": True,
        "source_url": spec["source"],
        "status": "documented",
        "endpoints": {
            "understanding": True,
            "streaming": True,
            "realtime": True,
        },
        "input_formats": list(spec["input_formats"]),
        "input_mime_types": list(spec["input_mime_types"]),
        "max_input_fps": spec["max_input_fps"],
        "extra": {"video_transport": "individual image frames"},
    }
    extra = model.get("extra") or {}
    extra["live_video_source"] = spec["source"]
    model["extra"] = extra


def parse_audio_model_spec(
    markdown: str, model_id: str, source: str
) -> dict[str, Any] | None:
    """Build a dedicated-audio spec from a model's official detail page.

    Returns None unless the page verifies as the model's own page and the
    model is a dedicated audio model: text-only input with audio-only
    output and a supported Audio generation badge (text-to-speech),
    audio-only input (transcription / live translation), or an audio
    dialogue model (audio in and out, no image or file input). General
    multimodal and music models are handled by the generic metadata and
    the audio capability postprocess instead.
    """
    metadata = parse_model_metadata(markdown, model_id)
    if metadata is None:
        return None
    inputs = metadata.get("input_modalities") or []
    outputs = metadata.get("output_modalities") or []
    if not inputs or not outputs:
        return None
    is_tts = (
        inputs == ["text"]
        and outputs == ["audio"]
        and _documented_capability(markdown, "Audio generation") is True
    )
    is_audio_input = inputs == ["audio"]
    is_dialogue = (
        "audio" in inputs
        and "audio" in outputs
        and "image" not in inputs
        and "file" not in inputs
    )
    if not (is_tts or is_audio_input or is_dialogue):
        return None
    realtime = _documented_capability(markdown, "Live API") is True
    if realtime:
        streaming: bool | None = True
    elif inputs == ["audio"]:
        streaming = False
    else:
        streaming = None
    return {
        "source": source,
        "input_modalities": list(inputs),
        "output_modalities": list(outputs),
        # A verified page that publishes no token limits means the limits
        # are undocumented (e.g. duration-based); do not inherit generic
        # pricing-page defaults for them.
        "context_window": metadata.get("context_window", 0),
        "max_output_tokens": metadata.get("max_output_tokens", 0),
        "supports_streaming": streaming,
        "supports_realtime": realtime,
        "supports_chat_completion": (
            "text" in inputs
            and "audio" in inputs
            and "text" in outputs
            and "audio" in outputs
        ),
        "supports_function_calling": metadata.get("supports_function_calling", False),
        "supports_json_mode": metadata.get("supports_json_mode", False),
        "supports_reasoning": metadata.get("supports_reasoning", False),
    }


def _fetch_audio_spec(fetcher, page_id: str) -> dict[str, Any] | None:
    source = f"{MODEL_DETAILS_SOURCE}/{page_id}"
    try:
        markdown = google_docs_markdown(fetcher(source))
    except (OSError, TimeoutError, ValueError, ssl.SSLError):
        return None
    return parse_audio_model_spec(markdown, page_id, source)


def discover_audio_specs(
    models: list[dict], *, fetcher=None
) -> dict[str, dict[str, Any]]:
    """Derive dedicated-audio specs from official model detail pages.

    Candidates are picked from each record's documented modalities; every
    candidate is then verified against its own detail page. A "-live"
    variant shares its base model's page (the base page documents it) and
    is always streaming and realtime, so it is always a candidate: a newly
    inserted record still carries the template's text-only modalities and
    its own page cannot supply metadata, so filtering on the record's
    modalities first would skip the base-page fallback below.
    """
    fetch_page = fetcher or fetch
    specs: dict[str, dict[str, Any]] = {}
    for model in models:
        model_id = model.get("model_id", "")
        inputs = model.get("input_modalities") or []
        outputs = model.get("output_modalities") or []
        candidate = (
            outputs == ["audio"]
            or inputs == ["audio"]
            or (
                "audio" in inputs
                and "audio" in outputs
                and "image" not in inputs
                and "file" not in inputs
            )
            or model_id.endswith("-live")
        )
        if not candidate:
            continue
        spec = _fetch_audio_spec(fetch_page, model_id)
        if spec is None and model_id.endswith("-live"):
            spec = _fetch_audio_spec(fetch_page, model_id[: -len("-live")])
            if spec is not None:
                spec = {
                    **spec,
                    "supports_streaming": True,
                    "supports_realtime": True,
                }
        if spec is not None:
            specs[model_id] = spec
    return specs


def parse_supported_video_mime_types(markdown: str) -> list[str]:
    """Read the supported video MIME types from the official guide page."""
    section = re.search(
        r"##\s+Supported video formats(.*?)(?=\n##\s+|\Z)",
        markdown,
        re.DOTALL,
    )
    if not section:
        return []
    return re.findall(r"`(video/[^`]+)`", section.group(1))


def fetch_supported_video_mime_types(*, fetcher=None) -> list[str]:
    """Fetch the supported video MIME types from the official guide page."""
    fetch_page = fetcher or fetch
    try:
        markdown = google_docs_markdown(fetch_page(VIDEO_UNDERSTANDING_SOURCE))
    except (OSError, TimeoutError, ValueError, ssl.SSLError):
        return []
    return parse_supported_video_mime_types(markdown)


def apply_google_gemini_audio_metadata(
    model: dict, spec: dict[str, Any] | None
) -> None:
    """Apply exact audio-model limits and data types from Google model cards."""
    if not spec:
        return

    has_audio_input = "audio" in spec["input_modalities"]
    has_audio_output = "audio" in spec["output_modalities"]
    speech_understanding = spec.get("speech_understanding", has_audio_input)
    model["input_modalities"] = list(spec["input_modalities"])
    model["output_modalities"] = list(spec["output_modalities"])
    model["context_window"] = spec["context_window"]
    model["max_output_tokens"] = spec["max_output_tokens"]
    model["supports_vision"] = False
    model["supports_reasoning"] = spec.get("supports_reasoning", False)
    model["supports_function_calling"] = spec.get("supports_function_calling", False)
    model["supports_json_mode"] = spec.get("supports_json_mode", False)
    model["supports_chat_completion"] = spec.get("supports_chat_completion", False)
    model["supports_streaming"] = spec["supports_streaming"]
    model["supports_realtime"] = spec["supports_realtime"]
    model["supports_audio_input"] = has_audio_input
    model["supports_audio_output"] = has_audio_output
    model["audio"] = {
        "accepts_audio_input": has_audio_input,
        "speech_generation": has_audio_output,
        "speech_understanding": speech_understanding,
        "supports_streaming": spec["supports_streaming"],
        "supports_realtime": spec["supports_realtime"],
        "source_url": spec["source"],
        "status": "documented",
        "endpoints": {
            **({"speech_understanding": True} if speech_understanding else {}),
            **({"speech_generation": True} if has_audio_output else {}),
            **({"streaming": True} if spec["supports_streaming"] else {}),
        },
        "extra": {},
    }
    extra = model.get("extra") or {}
    extra["source"] = spec["source"]
    extra["checked_at"] = datetime.now(timezone.utc).date().isoformat()
    model["extra"] = extra


def base_model(
    model_id: str, template: dict, price_tuple: tuple[float, float, int]
) -> dict:
    inp, out, ctx = price_tuple
    return {
        "provider": "google",
        "model_id": model_id,
        "display_name": template.get("display_name", model_id),
        "context_window": ctx,
        "max_output_tokens": template.get("max_output_tokens", 8192),
        "input_modalities": template.get("input_modalities", ["text"]),
        "output_modalities": template.get("output_modalities", ["text"]),
        "supports_function_calling": template.get("supports_function_calling", True),
        "supports_json_mode": template.get("supports_json_mode", True),
        "supports_streaming": True,
        "supports_vision": template.get("supports_vision", False),
        "supports_reasoning": template.get("supports_reasoning", False),
        "supports_chat_completion": template.get("supports_chat_completion", True),
        "supports_responses_api": False,
        "supports_reasoning_effort": template.get("supports_reasoning_effort", False),
        "supports_thinking_budget": template.get("supports_thinking_budget", False),
        "supports_anthropic_api": False,
        "supports_google_api": True,
        "supports_fim": False,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "pricing": {"input_per_1m": inp, "output_per_1m": out, "currency": "USD"},
        "deprecated": False,
        "aliases": [],
        "reasoning_effort_values": template.get("reasoning_effort_values"),
        "thinking_budget_values": template.get("thinking_budget_values"),
        "supports_thinking_level": template.get("supports_thinking_level", False),
        "thinking_level_values": template.get("thinking_level_values"),
        "thinking_control": template.get("thinking_control"),
        "extra": deepcopy(template.get("extra") or {}),
    }


def reconcile_computer_use(models: list[dict]) -> None:
    """Apply Google's current official Computer Use compatibility list."""
    for model in models:
        model_id = str(model.get("model_id", ""))
        capability = google_computer_use_capability(model_id, "google")
        if capability is not None:
            model["computer_use"] = capability
        elif model_id in google_computer_use_shutdowns():
            model["deprecated"] = True
            extra = model.get("extra") or {}
            extra["computer_use_shutdown_date"] = google_computer_use_shutdowns()[
                model_id
            ]
            extra["computer_use_source_url"] = (
                "https://ai.google.dev/gemini-api/docs/deprecations"
            )
            model["extra"] = extra
            model.pop("computer_use", None)
        elif (model.get("computer_use") or {}).get(
            "source_url"
        ) == "https://ai.google.dev/gemini-api/docs/generate-content/computer-use":
            # The block came from the guide, and the current guide no
            # longer lists this model (any generation, not just
            # gemini-3). Blocks from other sources are custom records
            # and stay untouched.
            model.pop("computer_use", None)


# Tool Retrieval (tool_search) support is documented on Google's official
# Tool Retrieval page. The feature is preview and Interactions API only.
TOOL_RETRIEVAL_SOURCE = "https://ai.google.dev/gemini-api/docs/tool-retrieval"


def parse_tool_search_models(markdown: str) -> set[str]:
    """Extract the Tool Retrieval supported-model list from the docs page.

    Models not listed stay unknown rather than unsupported: the docs list
    is exact, and this catalog also covers surfaces other than the
    Interactions API. If the current page has no such list section, return an
    empty set rather than failing the provider refresh; no support claims are
    then added or removed from the catalog.
    """
    match = re.search(
        r'^##[ \t]+Supported models(?:[ \t]+\{%\s*id="[^"\n]+"\s*%\})?[ \t]*\r?\n'
        r"(.*?)(?=^##[ \t]+|\Z)",
        markdown,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match is None:
        return set()
    models = set(re.findall(r"\(/docs/models/([a-z0-9.\-]+)\)", match.group(1)))
    if not models:
        raise ValueError("Tool Retrieval page lists no supported models")
    return models


def fetch_tool_search_models(fetcher=None) -> set[str]:
    """Fetch and parse the official Tool Retrieval supported-model list."""
    fetch_page = fetcher or fetch
    return parse_tool_search_models(
        google_docs_markdown(fetch_page(TOOL_RETRIEVAL_SOURCE))
    )


# Gemini API models in Google's official Interactions API support table
# (https://ai.google.dev/gemini-api/docs/interactions). Keep this separate
# from supports_google_api: that flag describes the native Google API
# generally, not support for this particular API surface.
INTERACTIONS_API_SOURCE = "https://ai.google.dev/gemini-api/docs/interactions"


def parse_interactions_api_models(markdown: str) -> set[str]:
    """Extract the Interactions API supported models from the docs table.

    The page's "Supported models & agents" table also lists agents; only
    rows typed as models count here.
    """
    match = re.search(
        r"^##\s+Supported models & agents[^\n]*\n(.*?)(?=^##\s+|\Z)",
        markdown,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise ValueError("Interactions page has no Supported models table")
    models = {
        model_id
        for _name, row_type, model_id in re.findall(
            r"\|\s*([^|]+?)\s*\|\s*(Model|Agent)\s*\|\s*`([^`]+)`\s*\|",
            match.group(1),
        )
        if row_type == "Model"
    }
    if not models:
        raise ValueError("Interactions page lists no supported models")
    return models


def fetch_interactions_api_models(fetcher=None) -> set[str]:
    """Fetch and parse the official Interactions API supported-model list."""
    fetch_page = fetcher or fetch
    return parse_interactions_api_models(
        google_docs_markdown(fetch_page(INTERACTIONS_API_SOURCE))
    )


def apply_google_interactions_api(model: dict, supported_models: set[str]) -> None:
    """Set the model-level Interactions API status from Google's support list."""
    model["supports_interactions_api"] = model.get("model_id") in supported_models


def google_tool_search_support(
    model_id: str, supported_models: set[str]
) -> bool | None:
    """Return Tool Retrieval support for a Gemini model id, or None."""
    return True if model_id in supported_models else None


def main() -> None:
    data = json.loads(OUT.read_text(encoding="utf-8"))
    models: list[dict] = data["models"]
    by_id = {m["model_id"]: m for m in models}
    pricing_html = fetch(SOURCE)
    decision_model = discover_decision_model(pricing_html)
    google_prices = discover_prices(pricing_html)
    modality_pricing = discover_modality_pricing(pricing_html)
    model_specs = discover_model_specs(google_prices)
    discovered_extras, discovered_deprecations = discover_metadata(pricing_html)

    updated = 0
    inserted = 0
    specialty = 0
    deprecated_n = 0

    decision_model_id = decision_model["model_id"]
    previous_decision = by_id.get(decision_model_id)
    if previous_decision is None:
        models.append(decision_model)
        by_id[decision_model_id] = decision_model
        inserted += 1
    elif previous_decision != decision_model:
        models[models.index(previous_decision)] = decision_model
        by_id[decision_model_id] = decision_model
        updated += 1

    # Update prices from the pricing page and token limits from each model page.
    for mid, (inp, out, _ctx) in google_prices.items():
        if mid not in by_id:
            continue
        m = by_id[mid]
        m["pricing"] = {"input_per_1m": inp, "output_per_1m": out, "currency": "USD"}
        m["supports_google_api"] = True
        m["supports_responses_api"] = False
        m["supports_fim"] = False
        updated += 1

    # Refresh native Google thinking controls for existing, imported, and
    # batch records too. reasoning_effort is intentionally disabled because
    # this catalog describes the native Google API.
    for model in models:
        tmpl = template_for(model["model_id"])
        model["supports_reasoning_effort"] = False
        model["reasoning_effort_values"] = None
        model["supports_thinking_budget"] = tmpl.get("supports_thinking_budget", False)
        model["thinking_budget_values"] = tmpl.get("thinking_budget_values")
        # Gemini 4 thinking levels are derived from each model's own page
        # (apply_model_metadata below) and the template no longer carries
        # them; resetting them here would erase the stored values whenever
        # a detail page cannot be read on this run.
        if model["model_id"] not in GOOGLE_GEMINI_4_MODEL_IDS:
            model["supports_thinking_level"] = tmpl.get(
                "supports_thinking_level", False
            )
            model["thinking_level_values"] = tmpl.get("thinking_level_values")
            model["thinking_control"] = tmpl.get("thinking_control")

    # Reapply page-derived values after templates so newly parsed model
    # controls are retained on subsequent refreshes too.
    for model in models:
        apply_model_metadata(model, model_specs.get(model.get("model_id", "")))

    # Restore file input for models whose page omits the documented PDF
    # input (see DOCUMENT_INPUT_PAGE_OMISSIONS).
    for model in models:
        apply_document_input_omission(model)

    # Insert missing models that have templates
    for mid in google_prices:
        tmpl = template_for(mid)
        if mid in by_id:
            continue
        new_m = base_model(mid, tmpl, google_prices[mid])
        apply_model_metadata(new_m, model_specs.get(mid))
        models.append(new_m)
        by_id[mid] = new_m
        inserted += 1

    for model in models:
        apply_modality_pricing(model, modality_pricing.get(model.get("model_id", "")))

    # Apply non-token prices discovered from the same official page.
    for mid, extra_patch in discovered_extras.items():
        if mid not in by_id:
            continue
        extra = by_id[mid].get("extra") or {}
        extra.update(extra_patch)
        by_id[mid]["extra"] = extra
        if extra.get("unit") == "song":
            by_id[mid]["pricing"] = {
                "input_per_1m": 0.0,
                "output_per_1m": 0.0,
                "currency": "USD",
            }
            by_id[mid]["supports_chat_completion"] = False
        specialty += 1

    # Apply shutdown dates discovered from official model sections.
    for mid, shutdown in discovered_deprecations.items():
        if mid not in by_id:
            continue
        m = by_id[mid]
        m["deprecated"] = True
        extra = m.get("extra") or {}
        extra["shutdown_date"] = shutdown
        extra["source"] = SOURCE
        m["extra"] = extra
        deprecated_n += 1

    # Flags for all google models
    for m in models:
        m["supports_google_api"] = True
        m.setdefault("supports_responses_api", False)
        m.setdefault("supports_fim", False)

    audio_specs = discover_audio_specs(models)
    video_mime_types = fetch_supported_video_mime_types()
    for model in models:
        apply_gemini4_metadata(model, video_mime_types)
        apply_google_gemini_audio_metadata(
            model, audio_specs.get(model.get("model_id", ""))
        )
        apply_google_gemini_live_video_metadata(model)

    try:
        register_computer_use_models(
            google=parse_google_computer_use_models(
                google_docs_markdown(fetch(GOOGLE_COMPUTER_USE_SOURCE))
            ),
            google_shutdowns=parse_google_computer_use_shutdowns(
                google_docs_markdown(fetch(DEPRECATIONS_SOURCE))
            ),
        )
    except (OSError, ValueError) as exc:
        # The guide could not be read: keep the membership the catalog
        # already records instead of reconciling against a stale list.
        print(f"computer use guide unavailable ({exc}); keeping current models")
        register_computer_use_models(
            google=frozenset(
                model["model_id"]
                for model in models
                if (model.get("computer_use") or {}).get("provider") == "google"
            )
        )
    reconcile_computer_use(models)

    for model in models:
        normalize_native_endpoint(model)

    models.sort(key=lambda x: x["model_id"])
    data["models"] = models
    # Apply Tool Retrieval support to existing and newly inserted rows.
    tool_search_models = fetch_tool_search_models()
    interactions_models = fetch_interactions_api_models()
    for model in models:
        tool_search = google_tool_search_support(model["model_id"], tool_search_models)
        if tool_search is not None:
            model["supports_tool_search"] = tool_search
            # The detail profile is master data in llmcapa._masters,
            # attached at load time; records carry only the flag.
            model.pop("tool_search", None)
        apply_google_interactions_api(model, interactions_models)

    OUT.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if INSTALLED.parent.exists() and OUT.resolve() != INSTALLED.resolve():
        shutil.copy2(OUT, INSTALLED)

    active = sum(1 for m in models if not m.get("deprecated"))
    priced = sum(
        1
        for m in models
        if m.get("pricing") and (m["pricing"].get("input_per_1m") or 0) > 0
    )

    print(
        f"google.json: updated={updated} inserted={inserted} specialty={specialty} "
        f"deprecated_flagged={deprecated_n} total={len(models)} "
        f"(active={active}, token-priced={priced})",
        flush=True,
    )


if __name__ == "__main__":
    main()
