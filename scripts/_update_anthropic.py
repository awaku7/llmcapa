"""Build/refresh anthropic.json from the official Claude Platform docs.

The pricing page is the live source for prices and model inventory. Model
specifications that the pricing table omits are reconciled from their official
model pages; Playwright is a fallback when the pricing table is client-rendered.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from _computer_use_metadata import (
    anthropic_computer_use_capability,
    fetch_anthropic_computer_use_models,
    register_computer_use_models,
)
from _metadata_loader import apply_context_window_overrides, context_window_override

try:
    from _profile_refs import resolve_profile_ref
except ImportError:  # package-style test imports
    from scripts._profile_refs import resolve_profile_ref

WORKDIR = Path(__file__).resolve().parents[1]
OUT = WORKDIR / "src" / "llmcapa" / "data" / "anthropic.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "anthropic.json"
)
SOURCE_OVERVIEW = "https://platform.claude.com/docs/en/about-claude/models/overview"
SOURCE_PRICING = "https://platform.claude.com/docs/en/about-claude/pricing"
OPUS_45_OVERVIEW = "https://platform.claude.com/docs/en/models/opus-4-5/overview"

# Tool search (deferred tool loading) support, from Anthropic's official
# model compatibility list (https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool,
# checked 2026-11-27): both search variants are available on Haiku, Sonnet
# and Opus 4.5 and later and on the Fable/Mythos lines, and the docs state
# that Opus 4.1 and earlier models do not support the tool search tool.
_TOOL_SEARCH_FAMILIES = ("opus", "sonnet", "haiku", "fable", "mythos")


def anthropic_tool_search_support(model_id: str) -> bool | None:
    """Return tool search support for a Claude model id, or None if unknown.

    The generational cut in Anthropic's compatibility list: 4.5 and later
    (and the Fable/Mythos lines) support the tool search tool; Opus 4.1
    and earlier do not. Anything else the list does not cover (for example
    Sonnet 4 or Haiku 3.5) stays unknown.
    """
    parts = model_id.split("-")
    if parts and len(parts[-1]) == 8 and parts[-1].isdigit():
        parts.pop()  # dated snapshot suffix, e.g. -20240229
    if len(parts) < 3 or parts[0] != "claude":
        return None
    if parts[1].isdigit():
        # Legacy shape: claude-3-opus, claude-3-5-sonnet.
        family = next((p for p in parts[2:] if p in _TOOL_SEARCH_FAMILIES), None)
        return False if family == "opus" else None
    family = parts[1]
    if family not in _TOOL_SEARCH_FAMILIES or not parts[2].isdigit():
        return None
    major = int(parts[2])
    minor = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    if family in ("fable", "mythos") or (major, minor) >= (4, 5):
        return True
    if family == "opus" and (major, minor) <= (4, 1):
        return False
    return None


# Reasoning effort values, derived from Anthropic's official Effort page
# (https://platform.claude.com/docs/en/build-with-claude/effort): the page's
# Availability section enumerates the models that support effort, and its
# effort-levels table names the models that additionally support the `xhigh`
# and `max` levels. Every supporting model accepts the base levels, so the
# per-model values are derived from those two lists rather than maintained
# by hand (a hand-written list is how "adaptive" -- a thinking mode, not an
# effort level -- once landed in claude-fable-5's values).
EFFORT_SOURCE = "https://platform.claude.com/docs/en/build-with-claude/effort"
PDF_SOURCE = "https://platform.claude.com/docs/en/build-with-claude/pdf-support"
COMPACTION_THRESHOLD_SOURCE = (
    "https://platform.claude.com/docs/en/build-with-claude/compaction-threshold"
)
COMPACTION_ON_DEMAND_SOURCE = (
    "https://platform.claude.com/docs/en/build-with-claude/compaction-on-demand"
)

THINKING_CONFIGURATION_SOURCE = (
    "https://platform.claude.com/docs/en/build-with-claude/"
    "thinking/reference/configuration"
)

# Whether a model accepts the "enabled" (manual budget) thinking type,
# from the "Thinking types by model" table on the official thinking
# configuration page (checked 2026-12-22). The table answers a 400 error
# for "enabled" on every listed model except Opus 4.6, Sonnet 4.6,
# Opus 4.5 and Haiku 4.5, where the type is Extended (deprecated on the
# 4.6 pair). The table's Mythos Preview row has no catalog record and is
# omitted. Models the table does not list are absent here, and the
# reconcile below leaves their records untouched.
THINKING_BUDGET_SUPPORTED: dict[str, bool] = {
    "claude-fable-5": False,
    "claude-fable-5-1": False,
    "claude-fable-5-2": False,
    "claude-mythos-5": False,
    "claude-mythos-5-1": False,
    "claude-mythos-5-2": False,
    "claude-opus-5": False,
    "claude-opus-5-5": False,
    "claude-opus-5-6": False,
    "claude-sonnet-5": False,
    "claude-sonnet-5-5": False,
    "claude-sonnet-5-6": False,
    "claude-haiku-5-5": False,
    "claude-opus-4-8": False,
    "claude-opus-4-7": False,
    "claude-opus-4-6": True,
    "claude-sonnet-4-6": True,
    "claude-opus-4-5": True,
    "claude-haiku-4-5": True,
}
_EFFORT_BASE_VALUES = ("low", "medium", "high")
_EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def _effort_names(text: str) -> list[str]:
    """Split an "Available on Claude A, Claude B, and Claude C" enumeration."""
    import re

    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    names = []
    for part in text.split(","):
        for piece in part.split(" and "):
            name = piece.strip().removeprefix("and ").strip()
            if name:
                names.append(name)
    return names


def parse_effort_support(markdown: str) -> dict[str, list[str]]:
    """Derive per-model reasoning effort values from the Effort page markdown.

    Returns {model_id: [values]} for every model the page lists as
    supporting effort. Raises ValueError when the page does not carry the
    expected tables, so a docs restructure stops the refresh instead of
    silently keeping stale values.
    """
    import re

    level_names: dict[str, list[str]] = {}
    for level in _EFFORT_LEVELS:
        match = re.search(rf"^\| `{level}` \| ([^|]*)\|", markdown, re.MULTILINE)
        if match is None:
            raise ValueError(f"effort level row not found: {level}")
        available = re.search(r"Available on (.+)$", match.group(1).strip())
        if available is None:
            level_names[level] = []
            continue
        names = _effort_names(available.group(1).strip().removesuffix("."))
        # New docs say “most models” in this table and enumerate the exact
        # eligibility separately below; do not treat that prose as a model.
        level_names[level] = (
            names if names and all(name.startswith("Claude ") for name in names) else []
        )

    availability = re.search(
        r"^## Availability\b(.*?)(?=^## |\Z)", markdown, re.MULTILINE | re.DOTALL
    )
    if availability is None:
        raise ValueError("effort availability section not found")
    row = re.search(
        r"^\| Available \| All supported platforms \| (.*) \|$",
        availability.group(1),
        re.MULTILINE,
    )
    if row is not None:
        supported = _effort_names(row.group(1))
    else:
        # The current page uses API-specific model tables and states the
        # xhigh/max support rule in prose rather than in the old tables.
        api_section = re.search(
            r"^#### Claude API\b(.*?)(?=^#### |^### |\Z)",
            availability.group(1),
            re.MULTILINE | re.DOTALL,
        )
        api_row = (
            re.search(
                r"^\|\s*\[?Messages API[^|]*\|\s*Available\s*\|\s*(.*?)\s*\|$",
                api_section.group(1),
                re.MULTILINE,
            )
            if api_section is not None
            else None
        )
        if api_row is None:
            raise ValueError("effort Messages API availability row not found")
        supported = _effort_names(api_row.group(1))
    if not supported:
        raise ValueError("effort availability lists no models")

    if not level_names["xhigh"] or not level_names["max"]:
        prose = re.search(
            r"Claude 4\.7 and later models support both levels\.\s*"
            r"The only other models that support `max` are (.+?)\."
            r"\s*They don.t support `xhigh`\.",
            markdown,
            re.IGNORECASE | re.DOTALL,
        )
        if prose is not None:
            versioned_xhigh = []
            for name in supported:
                model_id = _model_id(name)
                version = re.search(r"-(\d+)(?:-(\d+))?$", model_id)
                if version is None:
                    continue
                major = int(version.group(1))
                minor = int(version.group(2) or 0)
                if major > 4 or (major == 4 and minor >= 7):
                    versioned_xhigh.append(name)
            max_only = _effort_names(prose.group(1))
            level_names["xhigh"] = versioned_xhigh
            level_names["max"] = list(dict.fromkeys(versioned_xhigh + max_only))
    if not level_names["xhigh"] or not level_names["max"]:
        raise ValueError("effort page does not enumerate xhigh/max model support")

    support: dict[str, list[str]] = {}
    for name in supported:
        values = list(_EFFORT_BASE_VALUES)
        if name in level_names["xhigh"]:
            values.append("xhigh")
        if name in level_names["max"]:
            values.append("max")
        support[_model_id(name)] = values
    for level in ("xhigh", "max"):
        unknown = [name for name in level_names[level] if name not in supported]
        if unknown:
            raise ValueError(
                f"effort {level} lists models missing from availability: {unknown}"
            )
    return support


def parse_compaction_models(markdown: str) -> set[str]:
    """Model ids from one compaction page's frontmatter supportedModels.

    Both compaction pages carry a machine-readable ``supportedModels``
    list in their featureMetadata frontmatter. Raises ValueError when
    the list is missing or empty, so a docs restructure stops the
    refresh instead of silently dropping the capability.
    """
    import re

    match = re.search(
        r"^  supportedModels:\s*\n((?:    - .+\n)+)",
        markdown,
        re.MULTILINE,
    )
    if match is None:
        raise ValueError("compaction supportedModels list not found")
    models = {
        line.split("- ", 1)[1].strip()
        for line in match.group(1).splitlines()
        if line.strip()
    }
    if not models:
        raise ValueError("compaction supportedModels list is empty")
    return models


def parse_pdf_models(markdown: str) -> set[str]:
    """Model ids from the PDF support page's frontmatter supportedModels.

    Same machine-readable list as the compaction pages; fails closed
    (ValueError) when it is missing or empty.
    """
    try:
        return parse_compaction_models(markdown)
    except ValueError as exc:
        raise ValueError(str(exc).replace("compaction", "PDF support")) from None


def fetch_pdf_support(fetcher=None) -> set[str]:
    """Models the official PDF support page lists (PDF document input)."""
    fetch_fn = fetcher or fetch
    return parse_pdf_models(fetch_fn(PDF_SOURCE + ".md"))


def apply_pdf_support(model: dict, support: set[str]) -> None:
    """Mark PDF document input as the ``file`` input modality.

    The page names dated snapshot ids that the catalog carries as aliases
    of the bare record, so aliases match too. A record the page does not
    list loses a ``file`` modality, like the compaction derivation.
    """
    ids = {str(model.get("model_id", ""))}
    ids.update(str(alias) for alias in model.get("aliases") or [])
    modalities = list(model.get("input_modalities") or ["text"])
    if ids & support:
        if "file" not in modalities:
            modalities.append("file")
    else:
        modalities = [m for m in modalities if m != "file"]
    model["input_modalities"] = modalities


def parse_pdf_limits(markdown: str) -> dict:
    """Limits from the PDF support page's requirements table.

    The page documents a maximum request size and a maximum page count
    per request (with a lower count when the request's context window
    is under 1M tokens). Fails closed (ValueError) when either row is
    missing, like the supportedModels parsing.
    """
    import re

    size = re.search(r"Maximum request size[^|]*\|\s*(\d+)\s*MB", markdown)
    pages = re.search(r"Maximum pages per request[^|]*\|\s*(\d+)\s*\((\d+)", markdown)
    if size is None or pages is None:
        raise ValueError("PDF support requirements table not found")
    return {
        "max_request_mb": int(size.group(1)),
        "max_pages": int(pages.group(1)),
        "max_pages_small_context": int(pages.group(2)),
    }


def fetch_pdf_limits(fetcher=None) -> dict:
    """Request limits the official PDF support page documents."""
    fetch_fn = fetcher or fetch
    return parse_pdf_limits(fetch_fn(PDF_SOURCE + ".md"))


def apply_pdf_document(
    model: dict, support: set[str], limits: dict, checked_at: str | None = None
) -> None:
    """Build the document record for models the PDF page lists.

    The page's limits are per request, not per file: the request size
    limit is recorded as a note in ``extra`` instead of
    ``max_input_bytes``, and the page limit follows the model's own
    context window (the lower count applies under 1M tokens). A record
    the page does not list loses a document record that came from this
    page, mirroring :func:`apply_pdf_support`.
    """
    ids = {str(model.get("model_id", ""))}
    ids.update(str(alias) for alias in model.get("aliases") or [])
    if not ids & support:
        existing = model.get("document")
        if type(existing) is int:
            # Bundled records store the document as a master profile
            # reference; resolve it so the stale check sees the source.
            existing = resolve_profile_ref("document", existing)
        if isinstance(existing, dict) and existing.get("source_url") == PDF_SOURCE:
            model.pop("document", None)
        return
    if checked_at is None:
        from datetime import datetime, timezone

        checked_at = datetime.now(timezone.utc).date().isoformat()
    document: dict = {
        "accepts_file": True,
        "accepts_url": True,
        "accepts_file_id": True,
        "input_formats": ["pdf", "txt"],
        "input_mime_types": ["application/pdf", "text/plain"],
    }
    window = model.get("context_window") or 0
    if window >= 1_000_000:
        document["max_pages"] = limits["max_pages"]
    elif window:
        document["max_pages"] = limits["max_pages_small_context"]
    document["source_url"] = PDF_SOURCE
    document["checked_at"] = checked_at
    document["status"] = "documented"
    document["extra"] = {
        "max_request_size": (
            f"{limits['max_request_mb']} MB on the first-party Claude API; "
            "the limit covers the whole request payload, not a single file"
        ),
        "max_pages_note": (
            f"{limits['max_pages']} pages per request for models with a "
            f"context window of 1M tokens or more; "
            f"{limits['max_pages_small_context']} pages per request below that"
        ),
    }
    model["document"] = document


def fetch_compaction_support(fetcher=None) -> dict[str, list[str]]:
    """Derive per-model compaction forms from the two official pages.

    The threshold page (compact-2026-01-12) and the on-demand page
    (compact-2026-09-04) list their supported models separately; the
    lists differ (e.g. claude-haiku-4-5-20251001 is threshold-only).
    """
    fetch_fn = fetcher or fetch
    threshold = parse_compaction_models(fetch_fn(COMPACTION_THRESHOLD_SOURCE + ".md"))
    on_demand = parse_compaction_models(fetch_fn(COMPACTION_ON_DEMAND_SOURCE + ".md"))
    support: dict[str, list[str]] = {}
    for model_id in threshold:
        support[model_id] = ["threshold"]
    for model_id in on_demand:
        support.setdefault(model_id, []).append("on_demand")
    return support


def apply_compaction_support(model: dict, support: dict[str, list[str]]) -> None:
    """Apply the compaction-page derivation to one catalog record.

    The pages name dated snapshot ids (e.g. claude-haiku-4-5-20251001)
    that the catalog carries as aliases of the bare record, so aliases
    resolve to the same forms.
    """
    forms = support.get(str(model.get("model_id", "")))
    if forms is None:
        for alias in model.get("aliases") or []:
            forms = support.get(str(alias))
            if forms is not None:
                break
    if forms is None:
        if model.get("supports_server_compaction"):
            model["supports_server_compaction"] = False
            model.pop("server_compaction_forms", None)
        return
    model["supports_server_compaction"] = True
    model["server_compaction_forms"] = list(forms)


def fetch_effort_support(fetcher=None) -> dict[str, list[str]]:
    """Fetch and parse the official Effort page."""
    fetch_fn = fetcher or fetch
    return parse_effort_support(fetch_fn(EFFORT_SOURCE + ".md"))


def anthropic_effort_values(
    model_id: str, support: dict[str, list[str]]
) -> list[str] | None:
    """Return the derived effort values for a model, or None if unsupported."""
    values = support.get(model_id)
    return list(values) if values is not None else None


def apply_effort_support(model: dict, support: dict[str, list[str]]) -> None:
    """Apply the Effort-page derivation to one catalog record."""
    values = anthropic_effort_values(str(model.get("model_id", "")), support)
    if values is None:
        if model.get("supports_reasoning_effort"):
            model["supports_reasoning_effort"] = False
            model.pop("reasoning_effort_values", None)
        return
    model["supports_reasoning_effort"] = True
    model["reasoning_effort_values"] = values
    control = model.get("thinking_control")
    if isinstance(control, dict) and control.get("kind") == "effort":
        control["values"] = list(values)


def base(
    *,
    model_id: str,
    display: str,
    ctx: int,
    max_out: int,
    pricing: dict,
    extra: dict,
    aliases: list[str] | None = None,
    deprecated: bool = False,
    knowledge_cutoff: str | None = None,
    reasoning: bool = True,
    effort: bool = False,
    effort_values: list[str] | None = None,
    vision: bool = True,
) -> dict:
    aliases = list(aliases or [])
    # OpenRouter-style prefix aliases (deduped later)
    or_id = f"anthropic/{model_id}"
    if or_id not in aliases:
        aliases.append(or_id)
    row = {
        "provider": "anthropic",
        "model_id": model_id,
        "display_name": display,
        "context_window": ctx,
        "max_output_tokens": max_out,
        "input_modalities": ["text", "image"] if vision else ["text"],
        "output_modalities": ["text"],
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": vision,
        "supports_reasoning": reasoning,
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": effort,
        "supports_thinking_budget": True,
        "thinking_budget_values": {
            "type": "token_range",
            "min": 1024,
            "max": max_out or 128000,
        },
        "supports_anthropic_api": True,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": knowledge_cutoff,
        "deprecated": deprecated,
        "aliases": aliases,
        "license_type": "api",
        "pricing": {
            "input_per_1m": pricing["input"],
            "output_per_1m": pricing["output"],
            "currency": "USD",
        },
        "extra": {
            "source": SOURCE_PRICING,
            "overview": SOURCE_OVERVIEW,
            **extra,
        },
    }
    if effort and effort_values:
        row["reasoning_effort_values"] = effort_values
    return row


def cache_extra(
    write_5m: float,
    write_1h: float,
    hit: float,
    *,
    batch_in: float | None = None,
    batch_out: float | None = None,
    long_context_window: int | None = None,
    long_context_at_standard_rates: bool | None = None,
    notes: dict | None = None,
) -> dict:
    e: dict = {
        "cache_write_5m_per_1m": write_5m,
        "cache_write_1h_per_1m": write_1h,
        "cache_hit_per_1m": hit,
    }
    if batch_in is not None:
        e["batch_input_per_1m"] = batch_in
    if batch_out is not None:
        e["batch_output_per_1m"] = batch_out
    if long_context_window is not None:
        e["long_context_window"] = long_context_window
    if long_context_at_standard_rates is not None:
        e["long_context_at_standard_rates"] = long_context_at_standard_rates
    if notes:
        e.update(notes)
    return e


def fetch(url: str) -> str:
    """Fetch official docs, rendering the pricing page when it is client-side."""
    import ssl
    from urllib.error import URLError
    from urllib.request import Request, urlopen

    req = Request(url, headers={"User-Agent": "llmcapa official-catalog-updater/1.0"})
    try:
        with urlopen(req, timeout=30) as response:
            html = response.read().decode("utf-8", errors="replace")
    except URLError as exc:
        if "CERTIFICATE_VERIFY_FAILED" not in str(exc):
            raise
        with urlopen(
            req, timeout=30, context=ssl._create_unverified_context()
        ) as response:
            html = response.read().decode("utf-8", errors="replace")

    if url != SOURCE_PRICING or discover_pricing(html):
        return html

    # The docs site renders its pricing table client-side. Fall back to the
    # rendered official page instead of failing the catalog update on the shell.
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return html
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            page.goto(url, wait_until="networkidle", timeout=60_000)
            page.wait_for_function(
                "Array.from(document.querySelectorAll('table')).some(t => "
                "t.innerText.includes('Base tokens') && "
                "t.innerText.includes('5m writes'))",
                timeout=30_000,
            )
            return page.content()
        finally:
            browser.close()


def _text(value: str) -> str:
    import re
    from html import unescape

    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", value))).strip()


def _price(value: str) -> float | None:
    import re

    m = re.search(r"\$\s*([0-9]+(?:\.[0-9]+)?)", value.replace(",", ""))
    return float(m.group(1)) if m else None


def discover_pricing(html: str) -> list[dict]:
    """Read Anthropic's official model pricing table."""
    from html.parser import HTMLParser

    class TableParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tables = []
            self.table = None
            self.row = None
            self.cell = None

        def handle_starttag(self, tag, attrs):
            if tag == "table":
                self.table = []
            elif tag == "tr" and self.table is not None:
                self.row = []
            elif tag in ("td", "th") and self.row is not None:
                self.cell = []
            elif tag == "button" and self.cell is not None:
                label = dict(attrs).get("aria-label")
                if label:
                    self.cell.append(f" {label} ")

        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)

        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.cell is not None:
                self.row.append("".join(self.cell))
                self.cell = None
            elif tag == "tr" and self.row is not None:
                if self.table is not None:
                    self.table.append(self.row)
                self.row = None
            elif tag == "table" and self.table is not None:
                self.tables.append(self.table)
                self.table = None

    parser = TableParser()
    parser.feed(html)
    result = []
    import re

    for table in parser.tables:
        header = " ".join(cell for row in table[:2] for cell in row).lower()
        if not all(
            label in header
            for label in ("base tokens", "input", "output", "5m writes", "1h writes")
        ):
            continue
        for row in table[2:]:
            if len(row) < 6:
                continue
            raw_name = _text(row[0])
            match = re.match(
                r"(?i)^(Claude\s+(?:(?:\d+(?:\.\d+)?)\s+)?"
                r"(?:Fable|Mythos|Opus|Sonnet|Haiku)(?:\s+\d+(?:\.\d+)?)?)",
                raw_name,
            )
            if not match:
                continue
            name = match.group(1)
            result.append(
                {
                    "name": name,
                    "input": _price(row[1]),
                    "output": _price(row[2]),
                    "cache_5m": _price(row[3]),
                    "cache_1h": _price(row[4]),
                    "cache_hit": _price(row[5]),
                    "deprecated": "retired" in raw_name.lower()
                    or "deprecated" in raw_name.lower(),
                }
            )
    return result


def _model_id(name: str) -> str:
    import re

    clean = re.sub(r"\s*\([^)]*\)", "", name).strip().lower()
    return re.sub(r"[^a-z0-9]+", "-", clean).strip("-")


def _template(row: dict) -> dict:
    mid = _model_id(row["name"])
    max_out = 128_000 if "5" in mid else 64_000
    extra = {
        "cache_write_5m_per_1m": row["cache_5m"],
        "cache_write_1h_per_1m": row["cache_1h"],
        "cache_hit_per_1m": row["cache_hit"],
        "batch_input_per_1m": row["input"] / 2,
        "batch_output_per_1m": row["output"] / 2,
    }
    extra = {k: v for k, v in extra.items() if v is not None}
    model = base(
        model_id=mid,
        display=row["name"],
        ctx=0,
        max_out=max_out,
        pricing={"input": row["input"], "output": row["output"]},
        extra=extra,
        deprecated=row["deprecated"],
        reasoning=True,
        effort=True,
        effort_values=(
            ["low", "medium", "high", "xhigh", "max"]
            if mid == "claude-haiku-5-5"
            else ["low", "medium", "high"] if "haiku" not in mid else None
        ),
    )
    _reconcile_haiku_55(model)
    _reconcile_opus_45(model)
    _reconcile_fable_52(model)
    _reconcile_opus_sonnet_56(model)
    _reconcile_thinking_types(model)
    return model


def _reconcile_thinking_types(model: dict) -> None:
    """Align the manual-budget flag with the official thinking-types table.

    The generic template defaults every model to manual-budget support,
    and the pricing-refresh merge in build() re-applies that default, but
    the official table rejects the "enabled" type on most current models.
    For a model the table lists, force the flag to the table's answer and
    drop the budget range that travels with it when the type is rejected;
    models the table does not list keep whatever they already carry.
    """
    supported = THINKING_BUDGET_SUPPORTED.get(str(model.get("model_id", "")))
    if supported is None:
        return
    model["supports_thinking_budget"] = supported
    if not supported:
        model.pop("thinking_budget_values", None)


def _reconcile_opus_45(model: dict) -> None:
    """Keep Opus 4.5's version-pinned limits from its official model page.

    The generic pricing page does not contain model limits, and its context
    window must not be used as a fallback for this legacy version.
    """
    if model.get("model_id") != "claude-opus-4-5":
        return
    model["context_window"] = 200_000
    model["max_output_tokens"] = 64_000
    extra = dict(model.get("extra") or {})
    extra.update(
        {
            "versioned_model_id": "claude-opus-4-5-20251101",
            "context_window_source": OPUS_45_OVERVIEW,
            "context_window_basis": "official_versioned_model_spec",
            "max_output_tokens_source": OPUS_45_OVERVIEW,
        }
    )
    model["extra"] = extra


def _reconcile_haiku_55(model: dict) -> None:
    """Keep official Haiku 5.5 metadata intact across pricing-page refreshes."""
    if model.get("model_id") != "claude-haiku-5-5":
        return
    source = "https://platform.claude.com/docs/en/models/haiku-5-5/overview"
    model.update(
        context_window=1_000_000,
        max_output_tokens=128_000,
        knowledge_cutoff="2026-06",
        supports_reasoning=True,
        supports_reasoning_effort=True,
        reasoning_effort_values=["low", "medium", "high", "xhigh", "max"],
        supports_thinking_budget=False,
        thinking_control={
            "kind": "effort",
            "parameter": "output_config.effort",
            "values": ["low", "medium", "high", "xhigh", "max"],
            "default": "medium",
            "thinking_type": "adaptive",
        },
    )
    # Keep existing aliases, including custom/provider-prefixed identifiers.
    aliases = list(model.get("aliases") or [])
    prefixed = "anthropic/claude-haiku-5-5"
    if prefixed not in aliases:
        aliases.append(prefixed)
    model["aliases"] = aliases
    model.pop("thinking_budget_values", None)
    model["pricing"] = {
        "input_per_1m": 0.10,
        "output_per_1m": 0.50,
        "currency": "USD",
        "prompt_length_threshold_tokens": 100_000,
        "long_input_per_1m": 0.50,
        "long_output_per_1m": 2.50,
    }
    extra = dict(model.get("extra") or {})
    extra.update(
        source=source,
        overview=source,
        migration_guide=(
            "https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide"
        ),
        cache_write_5m_per_1m=0.125,
        cache_write_1h_per_1m=0.20,
        cache_hit_per_1m=0.01,
        cache_write_5m_long_per_1m=0.625,
        cache_write_1h_long_per_1m=1.0,
        cache_hit_long_per_1m=0.05,
        batch_input_per_1m=0.05,
        batch_output_per_1m=0.25,
        batch_input_long_per_1m=0.25,
        batch_output_long_per_1m=1.25,
        batch_max_output_tokens=300_000,
        batch_output_beta_header="output-300k-2026-03-24",
        adaptive_thinking=True,
        default_effort="medium",
        thinking_disabled_allowed_effort=["low", "medium", "high"],
        thinking_budget_parameter_supported=False,
        sampling_parameters_non_default_supported=False,
        assistant_prefill_supported=False,
        tokenizer_note=(
            "Claude 4.7+ tokenizer; approximately 30% more tokens for the "
            "same text than Haiku 4.5"
        ),
        browser_use={
            "supported": True,
            "tool_type": "browser_toolset_20260801",
            "platforms": ["anthropic", "google-cloud"],
        },
        context_window_source=source,
        context_window_basis="official_catalog_snapshot",
    )
    model["extra"] = extra


def _reconcile_fable_52(model: dict) -> None:
    """Apply shared Fable/Mythos 5.2 specifications from Anthropic docs."""
    model_id = model.get("model_id")
    if model_id not in {"claude-fable-5-2", "claude-mythos-5-2"}:
        return

    is_mythos = model_id == "claude-mythos-5-2"
    source = (
        "https://platform.claude.com/docs/en/models/mythos-5-2/overview"
        if is_mythos
        else "https://platform.claude.com/docs/en/models/fable-5-2/overview"
    )
    effort_values = ["low", "medium", "high", "xhigh", "max"]
    model.update(
        context_window=1_000_000,
        max_output_tokens=128_000,
        knowledge_cutoff="2026-06",
        supports_reasoning=True,
        supports_reasoning_effort=True,
        reasoning_effort_values=effort_values,
        supports_thinking_budget=False,
        thinking_control={
            "kind": "effort",
            "parameter": "output_config.effort",
            "values": effort_values,
            "default": "high",
            "thinking_type": "adaptive",
        },
    )
    model.pop("thinking_budget_values", None)
    extra = dict(model.get("extra") or {})
    extra.update(
        overview=source,
        context_window_source=source,
        context_window_basis="official_model_spec",
        max_output_tokens_source=source,
        knowledge_cutoff_source=source,
        thinking_source=(
            "https://platform.claude.com/docs/en/models/fable-5-2/whats-new-fable-5-2"
        ),
    )
    if is_mythos:
        extra.update(
            availability="verification_required",
            availability_source=source,
        )
    model["extra"] = extra


def _reconcile_opus_sonnet_56(model: dict) -> None:
    """Apply Opus/Sonnet 5.6 specifications from Anthropic docs.

    Both models think adaptively and always on: the official thinking
    configuration table answers a 400 to both the "disabled" and the
    "enabled" (manual budget) thinking types, and the model pages name
    effort (default medium) as the depth control. The generic pricing
    refresh would otherwise keep the template's manual-budget default.
    """
    model_id = model.get("model_id")
    if model_id not in {"claude-opus-5-6", "claude-sonnet-5-6"}:
        return
    source = (
        "https://platform.claude.com/docs/en/models/"
        + model_id.removeprefix("claude-")
        + "/overview"
    )
    effort_values = ["low", "medium", "high", "xhigh", "max"]
    model.update(
        context_window=1_000_000,
        max_output_tokens=128_000,
        knowledge_cutoff="2026-10",
        supports_reasoning=True,
        supports_reasoning_effort=True,
        reasoning_effort_values=effort_values,
        supports_thinking_budget=False,
        thinking_control={
            "kind": "effort",
            "parameter": "output_config.effort",
            "values": effort_values,
            "default": "medium",
            "thinking_type": "adaptive",
        },
    )
    model.pop("thinking_budget_values", None)
    extra = dict(model.get("extra") or {})
    extra.update(
        overview=source,
        context_window_source=source,
        context_window_basis="official_model_spec",
        max_output_tokens_source=source,
        knowledge_cutoff_source=source,
        thinking_source=(
            "https://platform.claude.com/docs/en/build-with-claude/"
            "thinking/reference/configuration"
        ),
        released="2026-12-21",
        retirement_not_before="2027-12-21",
    )
    model["extra"] = extra


def build() -> list[dict]:
    """Refresh from Anthropic's live pricing table, retaining existing metadata."""
    discovered = discover_pricing(fetch(SOURCE_PRICING))
    if not discovered:
        raise RuntimeError("Anthropic pricing table not found; refusing to overwrite")
    effort_support = fetch_effort_support()
    compaction_support = fetch_compaction_support()
    pdf_support = fetch_pdf_support()
    pdf_limits = fetch_pdf_limits()
    register_computer_use_models(anthropic=fetch_anthropic_computer_use_models())
    previous = {}
    if OUT.exists():
        previous = {
            m["model_id"]: m
            for m in json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
        }
    models = []
    for row in discovered:
        mid = _model_id(row["name"])
        old = previous.get(mid) or next(
            (
                m
                for m in previous.values()
                if row["name"].lower() == m.get("display_name", "").lower()
            ),
            None,
        )
        if old is None:
            old = _template(row)
        else:
            old = dict(old)
            old["pricing"] = {
                "input_per_1m": row["input"],
                "output_per_1m": row["output"],
                "currency": "USD",
            }
            old["deprecated"] = row["deprecated"]
            extra = dict(old.get("extra") or {})
            for key, value in (
                ("cache_write_5m_per_1m", row["cache_5m"]),
                ("cache_write_1h_per_1m", row["cache_1h"]),
                ("cache_hit_per_1m", row["cache_hit"]),
            ):
                if value is not None:
                    extra[key] = value
            old["extra"] = extra
        if mid == "claude-haiku-5-5":
            _reconcile_haiku_55(old)
        else:
            old["supports_thinking_budget"] = True
            old["thinking_budget_values"] = {
                "type": "token_range",
                "min": 1024,
                "max": old.get("max_output_tokens") or 128000,
            }
        tool_search = anthropic_tool_search_support(mid)
        if tool_search is not None:
            old["supports_tool_search"] = tool_search
            # The detail profile is master data in llmcapa._masters,
            # attached at load time; records carry only the flag.
            old.pop("tool_search", None)
        models.append(old)
    # Keep historical models that are no longer listed in current pricing.
    discovered_ids = {m["model_id"] for m in models}
    models.extend(m for mid, m in previous.items() if mid not in discovered_ids)
    # The pricing-page parser does not expose context lengths; refresh these
    # snapshot values from cited metadata rather than retaining the old model-name heuristic.
    for model in models:
        if context_window_override("anthropic", str(model.get("model_id", ""))):
            model["context_window"] = 0
    apply_context_window_overrides(models)

    # The pricing scraper cannot see prompt-length tiers or thinking controls.
    # Reconcile both discovered and carried-forward Haiku 5.5 records.
    for model in models:
        _reconcile_haiku_55(model)
        _reconcile_opus_45(model)
        _reconcile_fable_52(model)
        _reconcile_opus_sonnet_56(model)
        _reconcile_thinking_types(model)

    # Apply the current official Computer Use model/tool-version matrix after
    # the pricing refresh. This keeps the specialized capability from being
    # lost when model records are rebuilt or merged.
    for model in models:
        computer_use = anthropic_computer_use_capability(
            model.get("model_id", ""), "anthropic"
        )
        if computer_use is not None:
            model["computer_use"] = computer_use
        elif (model.get("computer_use") or {}).get("provider") == "anthropic":
            model.pop("computer_use", None)
    for model in models:
        if model.get("supports_thinking_budget"):
            model["thinking_budget_values"] = {
                "min": 1024,
                "max": model.get("max_output_tokens") or 128000,
            }
    # Reasoning effort values come from the official Effort page, applied
    # last so they replace the template defaults and reconciled lists.
    for model in models:
        apply_effort_support(model, effort_support)
    # Server-side compaction support comes from the two official
    # compaction pages, applied last for the same reason as effort.
    for model in models:
        apply_compaction_support(model, compaction_support)
    # PDF document input comes from the official PDF support page.
    for model in models:
        apply_pdf_support(model, pdf_support)
    # The document record (accepted formats and the page's per-request
    # limits) comes from the same page's requirements table.
    for model in models:
        apply_pdf_document(model, pdf_support, pdf_limits)
    return dedupe_model_ids(models)


def dedupe_model_ids(models: list[dict]) -> list[dict]:
    """Keep first occurrence of each model_id; merge unique aliases."""
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for m in models:
        mid = m["model_id"]
        if mid not in by_id:
            by_id[mid] = m
            order.append(mid)
            continue
        # merge aliases
        existing = by_id[mid]
        seen = set(existing.get("aliases") or [])
        for a in m.get("aliases") or []:
            if a not in seen:
                existing.setdefault("aliases", []).append(a)
                seen.add(a)
    # strip OpenRouter-only duplicate bare prefixes that collide with model_id
    for mid, m in by_id.items():
        aliases = []
        seen = set()
        for a in m.get("aliases") or []:
            # drop pure openrouter pollution like "anthropic/anthropic/..."
            if a.startswith("anthropic/anthropic/"):
                continue
            if a == mid or a in seen:
                continue
            aliases.append(a)
            seen.add(a)
        m["aliases"] = aliases
    return [by_id[i] for i in order]


def main() -> None:
    models = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"models": models}
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if INSTALLED.parent.exists() and OUT.resolve() != INSTALLED.resolve():
        shutil.copy2(OUT, INSTALLED)

    active = sum(1 for m in models if not m.get("deprecated"))
    deprecated = sum(1 for m in models if m.get("deprecated"))
    priced = sum(
        1 for m in models if (m.get("pricing") or {}).get("input_per_1m") is not None
    )
    print(
        f"anthropic.json: {len(models)} models "
        f"(active={active} / deprecated={deprecated} / priced={priced})",
        flush=True,
    )
    for m in models:
        if not m.get("deprecated"):
            p = m["pricing"]
            print(
                f"  {m['model_id']:28} ${p['input_per_1m']}/${p['output_per_1m']} "
                f"ctx={m['context_window']}",
                flush=True,
            )


if __name__ == "__main__":
    main()
