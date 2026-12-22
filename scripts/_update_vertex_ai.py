"""Refresh the Google Cloud Vertex AI Model Garden catalog via the official SDK.

This catalog is separate from google.json and never reads OpenRouter. Install
with: pip install "google-cloud-aiplatform>=1.84"

Model pricing is derived from Google's official Vertex AI pricing page
(PRICING_SOURCE) so rates cannot silently go stale the way hand-carried
values did. When the page cannot be fetched or parsed, existing pricing is
kept unchanged and a warning is printed instead.
"""

from __future__ import annotations

import json
import re
import ssl
from copy import deepcopy
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from _computer_use_metadata import (
    GOOGLE_COMPUTER_USE_MODELS,
    google_computer_use_capability,
)

ROOT = Path(__file__).resolve().parents[1]
GOOGLE = ROOT / "src" / "llmcapa" / "data" / "google.json"
OUT = ROOT / "src" / "llmcapa" / "data" / "vertex-ai.json"
SOURCE = "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models"
THINKING_SOURCE = (
    "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/thinking"
)
INTERACTIONS_API_SOURCE = "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/interactions"
COMPUTER_USE_SOURCE = (
    "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/computer-use"
)
VERTEX_COMPUTER_USE_MODELS = GOOGLE_COMPUTER_USE_MODELS - {"gemini-3.5-flash-lite"}

# Gemini and Lyria models in Vertex AI's official Interactions API support list
# (INTERACTIONS_API_SOURCE, checked 2026-11-27). The catalog provider is
# separate from Google AI Studio, so do not inherit Google's support flags.
VERTEX_INTERACTIONS_API_MODELS = frozenset(
    {
        "gemini-omni-flash-preview",
        "gemini-omni-1.2-flash",
        "gemini-omni-1.1-flash-preview",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-4-argon",
        "gemini-3.8-flash-cyber",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.1-pro-preview",
        "gemini-3.1-flash-lite",
        "lyria-3-clip-preview",
        "lyria-3-pro-preview",
    }
)


def apply_vertex_interactions_api(model: dict) -> None:
    """Set Vertex's documented Interactions API status for supported model families."""
    model_id = str(model.get("model_id", ""))
    model.pop("supports_interactions_api", None)
    if model_id.startswith(("gemini-", "lyria-")):
        model["supports_interactions_api"] = model_id in VERTEX_INTERACTIONS_API_MODELS


PRICING_SOURCE = "https://cloud.google.com/vertex-ai/generative-ai/pricing"

# Sections of the official Vertex AI pricing page whose per-model tables are
# the source of truth for first-party token pricing. Product tables that only
# reference model prices (Agents, CodeMender, AlphaEvolve, tuning, cache
# storage, provisioned throughput) are deliberately excluded.
VERTEX_PRICING_SECTIONS = frozenset(
    {
        "Gemini 4",
        "Gemini 3",
        "Gemini 2.5",
        "Gemini 2.0",
        "Nano Banana",
        "Gemini Robotics",
        "Gemini Omni",
        "Gemini Decision 2 (Preview)",
        "Gemma",
        "MultiModal Embeddings",
        "Other Google models",
    }
)

# The derivation is only trusted when it yields a plausible number of models;
# a drastically changed page layout must not wipe known pricing.
_VERTEX_PRICING_MIN_MODELS = 10


def fetch_pricing_page(url: str = PRICING_SOURCE) -> str:
    """Fetch the official Vertex AI pricing page (with a controlled TLS fallback)."""
    request = Request(url, headers={"User-Agent": "llmcapa-vertex-updater/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8", "replace")
    except (ssl.SSLCertVerificationError, URLError) as exc:
        reason = getattr(exc, "reason", exc)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        # Some corporate MITM certificates are rejected by Python's validator.
        # Keep the fallback explicit and limited to this public pricing fetch.
        context = ssl._create_unverified_context()
        with urlopen(request, context=context, timeout=30) as response:
            return response.read().decode("utf-8", "replace")


def _pricing_cell_text(chunks: list[str]) -> str:
    return re.sub(r"\s+", " ", "".join(chunks)).strip()


class _PricingPageParser(HTMLParser):
    """Collect H2/H3 headings, tables and paragraphs from the pricing page.

    Events are ("h2", title), ("h3", title), ("table", rows) and
    ("p", text), where each table row is a list of cell texts and the
    first row of a table is its header. Paragraphs are only collected
    outside tables, where the page puts its table footnotes.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.events: list = []
        self._heading: list | None = None
        self._table: list | None = None
        self._row: list | None = None
        self._cell: list | None = None
        self._para: list | None = None

    def handle_starttag(self, tag, attrs):
        if self._cell is not None:
            self._cell.append(" ")
        if tag in ("h2", "h3") and self._table is None:
            self._heading = [tag, []]
        elif tag == "table" and self._table is None:
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")
        elif (
            tag == "p"
            and self._table is None
            and self._heading is None
            and self._para is None
        ):
            self._para = []

    def handle_endtag(self, tag):
        if self._heading is not None and tag == self._heading[0]:
            self.events.append((tag, _pricing_cell_text(self._heading[1])))
            self._heading = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(_pricing_cell_text(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.events.append(("table", self._table))
            self._table = None
        elif tag == "p" and self._para is not None:
            self.events.append(("p", _pricing_cell_text(self._para)))
            self._para = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        elif self._heading is not None:
            self._heading[1].append(data)
        elif self._para is not None:
            self._para.append(data)


def _attach_cache_write_dates(items: list) -> list:
    """Pair each table with the cache-write effective date governing it.

    A dated cache-write footnote applies to the tables it follows within
    its block (the page repeats table + footnote per tab panel). Tables
    no such footnote follows get None.
    """
    tables: list = []
    pending: list = []
    for kind, payload in items:
        if kind == "table":
            pending.append(payload)
        else:
            tables.extend((rows, payload) for rows in pending)
            pending = []
    tables.extend((rows, None) for rows in pending)
    return tables


def _pricing_blocks(events: list):
    """Yield (block_key, tables) for allowlisted pricing sections.

    Most sections form one block under their H2 heading. "Other Google
    models" is a collection of unrelated per-model tables, so each of its
    H3 subsections becomes its own block. Each yielded table is paired
    with the effective date of the cache-write footnote that follows it
    in the block (see _attach_cache_write_dates), or None.
    """
    h2 = None
    block_key = None
    items: list = []
    for kind, payload in events:
        if kind == "h2":
            if block_key is not None:
                yield block_key, _attach_cache_write_dates(items)
            h2 = payload
            block_key = h2 if h2 in VERTEX_PRICING_SECTIONS else None
            items = []
        elif kind == "h3" and h2 == "Other Google models":
            if block_key is not None:
                yield block_key, _attach_cache_write_dates(items)
            block_key = f"Other Google models: {payload}"
            items = []
        elif kind == "table" and block_key is not None:
            items.append(("table", payload))
        elif kind == "p" and block_key is not None:
            note_date = _cache_write_effective_date(payload)
            if note_date is not None:
                items.append(("cache_write_from", note_date))
    if block_key is not None:
        yield block_key, _attach_cache_write_dates(items)


def _split_top_level_commas(text: str) -> list[str]:
    parts = []
    depth = 0
    current: list[str] = []
    for index, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        is_date_comma = (
            char == ","
            and "".join(current).rstrip().endswith(tuple("0123456789"))
            and re.match(r"\s*\d{4}\b", text[index + 1 :])
        )
        if char == "," and depth == 0 and not is_date_comma:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


_MONTH_DATE = r"([A-Za-z]+ \d{1,2}, \d{4})"


def _parse_pricing_date(text: str) -> date:
    return datetime.strptime(text, "%B %d, %Y").date()


_CACHE_WRITE_FOOTNOTE = re.compile(
    r"\*+\s*pricing for cache write effective\s+" + _MONTH_DATE, re.IGNORECASE
)


def _cache_write_effective_date(text: str) -> date | None:
    """Read a "Pricing for cache write effective <date>" footnote, if any.

    The pricing page marks not-yet-effective cache write rates with an
    asterisk footnote ("*** Pricing for cache write effective January 12,
    2027"); the returned date is when those rates take effect.
    """
    match = _CACHE_WRITE_FOOTNOTE.search(text)
    return _parse_pricing_date(match.group(1)) if match else None


def _pricing_model_variants(cell: str) -> list[tuple[str, date | None, date | None]]:
    """Split a model cell into (model_id, effective_from, effective_until).

    One cell can name several models ("Gemini Omni Flash, Gemini Omni 1.1
    Flash") and one model can carry a date qualifier ("Gemini 4 Carbon
    (Starting December 1, 2026)", "Gemini 3.8 Flash* through December 31,
    2026"). Parenthesized annotations such as "(Preview)" or "(Nano Banana
    2)" are not part of the model ID.
    """
    variants = []
    for part in _split_top_level_commas(cell):
        name = part.strip()
        effective_from = None
        effective_until = None
        match = re.search(
            r"\(?\s*starting\s+" + _MONTH_DATE + r"\)?", name, re.IGNORECASE
        )
        if match:
            effective_from = _parse_pricing_date(match.group(1))
            name = name[: match.start()] + name[match.end() :]
        match = re.search(
            r"\(?\s*\*?\s*through\s+" + _MONTH_DATE + r"\)?", name, re.IGNORECASE
        )
        if match:
            effective_until = _parse_pricing_date(match.group(1))
            name = name[: match.start()] + name[match.end() :]
        name = re.sub(r"\([^)]*\)", " ", name)
        name = re.sub(r"\[\d+\]", " ", name.replace("*", " "))
        # Keep version dots ("Gemini 2.5 Pro" -> "gemini-2.5-pro").
        model_id = re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-.")
        if model_id:
            variants.append((model_id, effective_from, effective_until))
    return variants


def _parse_price(cell: str) -> float | None:
    match = re.search(r"\$([0-9]+(?:\.[0-9]+)?)", cell.replace(",", ""))
    return float(match.group(1)) if match else None


def _classify_price_columns(headers: list[str], type_idx: int):
    """Map price column indexes to roles and read the long-context threshold.

    Roles: "base" (the standard rate, or the <= threshold tier of a tiered
    table), "long" (the > threshold tier), "cache_read", "cache_write" and
    "batch" (ignored; batch rates are not the catalog's standard pricing).
    """
    roles: dict[int, str] = {}
    scopes: dict[int, str] = {}
    threshold = None
    for idx, header in enumerate(headers):
        if idx <= type_idx:
            continue
        lowered = header.lower()
        if lowered in ("region", "request type") or "price" not in lowered:
            continue
        match = re.search(r"<=\s*(\d+)\s*k", lowered)
        if match:
            threshold = int(match.group(1)) * 1000
        long_tier = bool(re.search(r">\s*\d+\s*k", lowered))
        if "batch" in lowered:
            roles[idx] = "batch"
        elif "cache write" in lowered:
            roles[idx] = "cache_write"
        elif "cached" in lowered or "cache read" in lowered or "cache hit" in lowered:
            roles[idx] = "cache_read_long" if long_tier else "cache_read"
        elif long_tier:
            roles[idx] = "long"
        else:
            roles[idx] = "base"
        if "output" in lowered:
            scopes[idx] = "outputs"
        elif "input" in lowered:
            scopes[idx] = "inputs"
        else:
            scopes[idx] = "both"
    # Column scopes only apply to split tables that carry input prices and
    # output prices in separate columns. Tiered tables put both rows'
    # prices in the same columns, so there every column serves both groups.
    headers_lower = [header.lower() for header in headers]
    split = any(
        "price" in header and "output" in header for header in headers_lower
    ) and any("price" in header and "input" in header for header in headers_lower)
    if not split:
        scopes = {idx: "both" for idx in scopes}
    return roles, scopes, threshold


def _classify_pricing_type(type_label: str) -> tuple[str | None, str | None]:
    """Classify a pricing row's Type cell as (kind, "inputs" | "outputs").

    The base rate comes from the generic input row (the one listing several
    modalities) or the text input row; other modality-specific rows are not
    the standard rate. The base output is the text output row.
    """
    label = re.sub(r"\s+", " ", type_label.lower()).strip().strip("*").strip()
    if label == "input":
        return "generic", "inputs"
    if label == "output":
        return "text", "outputs"
    if "input" in label and "output" not in label:
        if re.match(r"input\s*\(", label) and "text" in label:
            return "generic", "inputs"
        if label in (
            "input text",
            "input: text",
            "text input",
            "input text tokens",
            "input tokens",
        ):
            return "text", "inputs"
        return "modality", "inputs"
    if "output" in label:
        if "text output" in label or label.startswith(("output: text", "output text")):
            return "text", "outputs"
        return "modality", "outputs"
    return None, None


def _pricing_table_entries(
    headers: list[str],
    rows: list[list[str]],
    cache_write_from: date | None = None,
    today: date | None = None,
) -> dict:
    """Parse one model pricing table into raw per-variant price groups.

    Returns {(model_id, effective_from, effective_until): entry} where an
    entry holds the Global price cells grouped by input/output kind.
    Priority and Flex/Batch tab tables label themselves in their price
    headers and are skipped; the Standard table is the catalog's rate.
    When the table's footnote dates its cache write rates after `today`,
    those values are dropped: they are not in effect yet, so the caller
    keeps whatever cache write pricing (if any) it already holds.
    """
    lowered = [header.strip().lower() for header in headers]
    if "type" not in lowered:
        return {}
    if any("priority" in header or "flex" in header for header in lowered):
        return {}
    type_idx = lowered.index("type")
    region_idx = lowered.index("region") if "region" in lowered else None
    request_idx = lowered.index("request type") if "request type" in lowered else None
    roles, scopes, threshold = _classify_price_columns(headers, type_idx)
    if "base" not in roles.values():
        return {}
    entries: dict = {}
    current_variants: list = []
    current_type: str | None = None
    for cells in rows:
        cells = list(cells) + [""] * (len(headers) - len(cells))
        if cells[0].strip():
            current_variants = _pricing_model_variants(cells[0])
            current_type = None
        if not current_variants:
            continue
        if cells[type_idx].strip():
            current_type = cells[type_idx]
        if current_type is None:
            continue
        if request_idx is not None:
            request_type = cells[request_idx].strip().lower()
            if request_type and request_type != "online requests":
                continue
        region = "global"
        if region_idx is not None:
            region_text = re.sub(r"[^a-z]", "", cells[region_idx].lower())
            region = "global" if region_text == "global" else "non-global"
        kind, group = _classify_pricing_type(current_type)
        if kind is None:
            continue
        values = {
            roles[idx]: _parse_price(cells[idx])
            for idx in roles
            if roles[idx] != "batch" and scopes[idx] in (group, "both")
        }
        for variant in current_variants:
            entry = entries.setdefault(
                variant, {"inputs": {}, "outputs": {}, "threshold": threshold}
            )
            entry[group].setdefault(kind, {})[region] = values
    if cache_write_from is not None and today is not None and today < cache_write_from:
        for entry in entries.values():
            for group in (entry["inputs"], entry["outputs"]):
                for kinds in group.values():
                    for values in kinds.values():
                        values.pop("cache_write", None)
    return entries


def _pick_global_price(group: dict, preferred: tuple[str, ...]) -> dict | None:
    for kind in preferred:
        values = group.get(kind, {}).get("global")
        if values is not None:
            return values
    if len(group) == 1:
        return next(iter(group.values())).get("global")
    return None


def _resolve_pricing_entry(entry: dict) -> dict | None:
    """Resolve one model's raw price groups into catalog pricing values."""
    input_values = _pick_global_price(entry["inputs"], ("generic", "text"))
    if input_values is None or input_values.get("base") is None:
        return None
    output_values = _pick_global_price(entry["outputs"], ("text",))
    pricing: dict = {"input_per_1m": input_values["base"]}
    if output_values is not None and output_values.get("base") is not None:
        pricing["output_per_1m"] = output_values["base"]
    pricing["currency"] = "USD"
    if input_values.get("cache_read") is not None:
        pricing["cache_read_per_1m"] = input_values["cache_read"]
    if input_values.get("cache_write") is not None:
        pricing["cache_write_per_1m"] = input_values["cache_write"]
    long_context = None
    if (
        entry.get("threshold")
        and input_values.get("long") is not None
        and output_values is not None
        and output_values.get("long") is not None
    ):
        long_context = {
            "threshold": entry["threshold"],
            "input_per_1m": input_values["long"],
            "output_per_1m": output_values["long"],
        }
    return {"pricing": pricing, "long_context": long_context}


def _select_effective_pricing(options: list, today: date) -> dict | None:
    """Pick the price variant in effect on `today` from dated/undated rows."""
    effective = [
        option
        for option in options
        if (option[0] is None or option[0] <= today)
        and (option[1] is None or today <= option[1])
        and (option[0] is not None or option[1] is not None)
    ]
    if effective:
        effective.sort(
            key=lambda option: (option[0] or date.min, option[1] or date.max)
        )
        return effective[-1][2]
    undated = [option for option in options if option[0] is None and option[1] is None]
    if undated:
        return undated[0][2]
    return None


def parse_vertex_pricing_page(page_html: str, today: date | None = None) -> dict:
    """Derive first-party Vertex AI pricing from the official pricing page.

    Returns {model_id: {"pricing": {...}, "long_context": {...} | None}}.
    Only each section's Standard table is read (tab variants repeat the
    same table signature, so only the first table per signature is used),
    Global rates are taken (matching the standard rates recorded for the
    google provider), and dated price rows are resolved against `today`.
    Cache write rates a section footnote dates in the future are not in
    effect yet and are omitted. Models the page does not list are absent
    from the result.
    """
    today = today or date.today()
    parser = _PricingPageParser()
    parser.feed(page_html)
    candidates: dict[str, list] = {}
    for _block, tables in _pricing_blocks(parser.events):
        seen_signatures: set = set()
        for rows, cache_write_from in tables:
            if not rows:
                continue
            signature = tuple(header.strip().lower() for header in rows[0])
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            entries = _pricing_table_entries(
                rows[0], rows[1:], cache_write_from=cache_write_from, today=today
            )
            for variant, entry in entries.items():
                resolved = _resolve_pricing_entry(entry)
                if resolved is None:
                    continue
                model_id, effective_from, effective_until = variant
                candidates.setdefault(model_id, []).append(
                    (effective_from, effective_until, resolved)
                )
    derived = {}
    for model_id, options in candidates.items():
        chosen = _select_effective_pricing(options, today)
        if chosen is not None:
            derived[model_id] = chosen
    return derived


def discover_vertex_pricing(fetcher=None) -> dict | None:
    """Fetch and parse the official pricing page; None when it is unusable.

    Returning None makes the caller keep every existing pricing value
    (fail closed) instead of overwriting known prices with nothing.
    """
    try:
        page_html = (fetcher or fetch_pricing_page)()
    except Exception as exc:  # noqa: BLE001 - any fetch failure keeps existing pricing
        print(
            "vertex-ai: WARNING: pricing page fetch failed "
            f"({exc}); keeping existing pricing"
        )
        return None
    derived = parse_vertex_pricing_page(page_html)
    if len(derived) < _VERTEX_PRICING_MIN_MODELS:
        print(
            "vertex-ai: WARNING: pricing page yielded too few models "
            f"({len(derived)}); keeping existing pricing"
        )
        return None
    return derived


def apply_vertex_pricing(row: dict, derived: dict) -> bool:
    """Replace a row's pricing with the values derived from the pricing page.

    Rows for models the page does not list keep their existing pricing. A
    derived entry without an output price is only applied to models that
    do not sell text output (embeddings, decision models); for chat models
    a missing output row means the parse is incomplete, so the known
    pricing is kept. Long-context rates are only refreshed on records
    that already track them in extra, following the google.json layout.
    """
    entry = derived.get(row.get("model_id", ""))
    if entry is None:
        return False
    pricing = entry["pricing"]
    if "output_per_1m" not in pricing:
        outputs = row.get("output_modalities") or []
        if outputs != ["embedding"] and "decision" not in row:
            return False
    row["pricing"] = dict(pricing)
    long_context = entry.get("long_context")
    extra = row.get("extra") or {}
    if long_context and "long_context_threshold" in extra:
        extra["long_context_threshold"] = long_context["threshold"]
        extra["long_context_input_per_1m"] = long_context["input_per_1m"]
        extra["long_context_output_per_1m"] = long_context["output_per_1m"]
    return True


# First-party Vertex Gemini controls. These are model-specific and deliberately
# kept separate from OpenAI-compatible reasoning_effort.
VERTEX_GEMINI_SPECS = {
    "gemini-2.5-pro": {
        "parameter": "thinking_budget",
        "supports_thinking_budget": True,
        "thinking_budget_values": {"type": "token_range", "min": 0, "max": 32768},
    },
    "gemini-2.5-flash": {
        "parameter": "thinking_budget",
        "supports_thinking_budget": True,
        "thinking_budget_values": {"type": "token_range", "min": 0, "max": 24576},
    },
    "gemini-2.5-flash-lite": {
        "parameter": "thinking_budget",
        "supports_thinking_budget": True,
        "thinking_budget_values": {"type": "token_range", "min": 512, "max": 24576},
    },
    "gemini-3-pro-preview": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "high"],
    },
    "gemini-3.8-flash": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "medium", "high"],
    },
    "gemini-3-flash-preview": {
        "parameter": "thinking_level",
        "thinking_level_values": ["minimal", "low", "medium", "high"],
    },
    "gemini-4-argon": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "medium", "high"],
    },
    "gemini-4-carbon": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "medium", "high"],
    },
    "gemini-4-hydrogen": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "medium", "high", "xhigh"],
    },
    "gemini-4-neon": {
        "parameter": "thinking_level",
        "thinking_level_values": ["low", "medium", "high", "xhigh"],
    },
}


def _vertex_model_page_spec(
    display_name: str,
    page: str,
    context_window: int,
    max_output_tokens: int,
    input_modalities: list[str],
    output_modalities: list[str],
    **flags,
) -> dict:
    return {
        "display_name": display_name,
        "source": f"https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/{page}",
        "context_window": context_window,
        "max_output_tokens": max_output_tokens,
        "input_modalities": input_modalities,
        "output_modalities": output_modalities,
        **flags,
    }


# Model Garden SDK discovery can lag the official first-party model index.
# Keep the linked model-page IDs explicit and use their pages as the source of
# truth for token limits and modalities.
VERTEX_GEMINI_MODEL_PAGE_SPECS = {
    "gemini-3.1-pro-preview": _vertex_model_page_spec(
        "Gemini 3.1 Pro",
        "3-1-pro",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
    ),
    "gemini-3.6-flash": _vertex_model_page_spec(
        "Gemini 3.6 Flash",
        "3-6-flash",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
    ),
    "gemini-live-2.5-flash-native-audio": _vertex_model_page_spec(
        "Gemini 2.5 Flash with Gemini Live API",
        "2-5-flash-live-api",
        131_072,
        65_536,
        ["text", "image", "audio", "video"],
        ["text", "audio"],
        supports_chat_completion=False,
        supports_function_calling=True,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_realtime=True,
        supports_streaming=True,
    ),
    "gemini-3.5-flash-lite": _vertex_model_page_spec(
        "Gemini 3.5 Flash-Lite",
        "3-5-flash-lite",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
    ),
    "gemini-3.1-flash-lite": _vertex_model_page_spec(
        "Gemini 3.1 Flash-Lite",
        "3-1-flash-lite",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
    ),
    "gemini-nano-banana-2.1": _vertex_model_page_spec(
        "Gemini Nano Banana 2.1",
        "nano-banana-2-1",
        131_072,
        32_768,
        ["text", "image", "video", "file"],
        ["text", "image"],
    ),
    "gemini-3.1-flash-image": _vertex_model_page_spec(
        "Gemini 3.1 Flash Image (Nano Banana 2)",
        "3-1-flash-image",
        131_072,
        32_768,
        ["text", "image", "video", "file"],
        ["text", "image"],
    ),
    "gemini-3.1-flash-lite-image": _vertex_model_page_spec(
        "Gemini 3.1 Flash-Lite Image (Nano Banana 2 Lite)",
        "3-1-flash-lite-image",
        65_536,
        4_096,
        ["text", "image", "video", "file"],
        ["text", "image"],
    ),
    "gemini-3-pro-image": _vertex_model_page_spec(
        "Gemini 3 Pro Image (Nano Banana Pro)",
        "3-pro-image",
        65_536,
        32_768,
        ["text", "image", "file"],
        ["text", "image"],
    ),
    "gemini-2.5-flash-image": _vertex_model_page_spec(
        "Gemini 2.5 Flash Image",
        "2-5-flash-image",
        32_768,
        32_768,
        ["text", "image", "file"],
        ["text", "image"],
    ),
    "gemini-omni-1.2-flash": _vertex_model_page_spec(
        "Gemini Omni 1.2 Flash",
        "omni-1-2-flash",
        131_072,
        260_640,
        ["text", "image", "video"],
        ["text", "video"],
    ),
    "gemini-omni-1.1-flash-preview": _vertex_model_page_spec(
        "Gemini Omni 1.1 Flash Preview",
        "omni-1-1-flash",
        131_072,
        57_920,
        ["text", "image", "video"],
        ["text", "video"],
    ),
    "gemini-omni-flash-preview": _vertex_model_page_spec(
        "Gemini Omni Flash Preview",
        "omni-flash-preview",
        131_072,
        57_920,
        ["text", "image", "video"],
        ["text", "video"],
    ),
    "gemini-3.8-flash": _vertex_model_page_spec(
        "Gemini 3.8 Flash",
        "3-8-flash",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
        supports_reasoning=True,
    ),
    "gemini-3.8-flash-cyber": _vertex_model_page_spec(
        "Gemini 3.8 Flash Cyber",
        "3-8-flash-cyber",
        1_048_576,
        65_536,
        ["text", "image", "audio", "video", "file"],
        ["text"],
        supports_chat_completion=True,
        supports_function_calling=True,
        supports_json_mode=True,
        supports_reasoning=True,
    ),
    "gemini-3.8-live": _vertex_model_page_spec(
        "Gemini 3.8 Live",
        "3-8-live",
        131_072,
        65_536,
        ["text", "image", "audio", "video"],
        ["text", "audio", "video"],
        supports_chat_completion=False,
        supports_function_calling=True,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_realtime=True,
        supports_streaming=True,
    ),
    "gemini-3.8-flash-tts": _vertex_model_page_spec(
        "Gemini 3.8 Flash TTS",
        "3-8-flash-tts",
        8_192,
        16_384,
        ["text"],
        ["audio"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_streaming=True,
    ),
    "gemini-3.8-flash-lite-tts": _vertex_model_page_spec(
        "Gemini 3.8 Flash-Lite TTS",
        "3-8-flash-lite-tts",
        8_192,
        16_384,
        ["text"],
        ["audio"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_streaming=True,
    ),
    "gemini-3.5-transcribe": _vertex_model_page_spec(
        "Gemini 3.5 Transcribe",
        "3-5-transcribe",
        0,
        0,
        ["audio"],
        ["text"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_streaming=False,
    ),
    "gemini-3.5-transcribe-live": _vertex_model_page_spec(
        "Gemini 3.5 Transcribe Live",
        "3-5-transcribe",
        0,
        0,
        ["audio"],
        ["text"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_realtime=True,
        supports_streaming=True,
    ),
    "gemini-3.5-live-translate-preview": _vertex_model_page_spec(
        "Gemini 3.5 Live Translate",
        "3-5-live-translate",
        131_072,
        65_536,
        ["audio"],
        ["text", "audio"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
        supports_realtime=True,
        supports_streaming=True,
    ),
    "gemini-embedding-2": _vertex_model_page_spec(
        "Gemini Embedding 2",
        "embedding-2",
        8_192,
        0,
        ["text", "image", "audio", "video", "file"],
        ["embedding"],
        supports_chat_completion=False,
        supports_function_calling=False,
        supports_json_mode=False,
        supports_reasoning=False,
    ),
    "gemini-robotics-er-2-preview": _vertex_model_page_spec(
        "Gemini Robotics ER 2",
        "robotics-er-2",
        131_072,
        65_536,
        ["text", "image", "audio", "video"],
        ["text"],
        supports_reasoning=True,
    ),
}

VERTEX_GEMINI_MODALITY_OVERRIDES = {
    "gemini-3.8-flash": {
        "input_modalities": ["image", "audio", "video", "file"],
        "source": "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/3-8-flash",
    },
    "gemini-4-argon": {
        "input_modalities": ["image", "audio", "video", "file"],
        "source": "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/4-argon",
    },
    "gemini-4-carbon": {
        "input_modalities": ["image", "audio", "video", "file"],
        "source": "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/4-carbon",
    },
    "gemini-4-hydrogen": {
        "input_modalities": ["image", "audio", "video", "file"],
        "source": "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/4-hydrogen",
    },
    "gemini-4-neon": {
        "input_modalities": ["image", "audio", "video", "file"],
        "source": "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/4-neon",
    },
}

_VERTEX_GEMINI_4_VIDEO_MIME_TYPES = [
    "video/x-flv",
    "video/quicktime",
    "video/mpeg",
    "video/mpegs",
    "video/mpg",
    "video/mp4",
    "video/webm",
    "video/wmv",
    "video/3gpp",
]


def discover_models() -> list[tuple[str, str]]:
    """Return SDK-discoverable Model Garden models as (id, display_name)."""
    try:
        from vertexai import model_garden
    except ImportError as exc:
        raise RuntimeError(
            "Install the maintenance dependency first: "
            'pip install "google-cloud-aiplatform>=1.84"'
        ) from exc

    models = model_garden.list_deployable_models(list_hf_models=True)
    result: dict[str, str] = {}
    for item in models or []:
        if isinstance(item, str):
            model_id, label = item, item
        elif isinstance(item, dict):
            model_id = (
                item.get("model_id")
                or item.get("modelId")
                or item.get("name")
                or item.get("id")
            )
            label = (
                item.get("display_name")
                or item.get("displayName")
                or item.get("name")
                or model_id
            )
        else:
            model_id = next(
                (
                    getattr(item, key, None)
                    for key in ("model_id", "modelId", "name", "id")
                    if getattr(item, key, None)
                ),
                None,
            )
            label = next(
                (
                    getattr(item, key, None)
                    for key in ("display_name", "displayName", "name")
                    if getattr(item, key, None)
                ),
                model_id,
            )
        if model_id:
            result[str(model_id)] = str(label or model_id)
    if len(result) < 20:
        raise RuntimeError(
            f"Vertex AI SDK returned too few deployable models: {len(result)}"
        )
    # The SDK Model Garden listing may omit first-party Gemini IDs even though
    # they are supported by Vertex AI. Keep the official Gemini set explicit
    # so their model-specific thinking controls are not lost.
    for model_id in VERTEX_GEMINI_SPECS:
        result.setdefault(model_id, model_id.replace("-", " ").title())
    # The official model index also documents first-party models that can lag
    # the SDK listing. Add those exact page IDs to keep the catalog complete.
    for model_id, spec in VERTEX_GEMINI_MODEL_PAGE_SPECS.items():
        result.setdefault(model_id, spec["display_name"])
    return sorted(result.items())


def minimal(model_id: str, label: str) -> dict:
    return {
        "provider": "vertex-ai",
        "model_id": model_id,
        "display_name": label,
        "context_window": 0,
        "max_output_tokens": 0,
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "supports_chat_completion": True,
        "supports_streaming": True,
        "supports_function_calling": None,
        "supports_json_mode": None,
        "supports_vision": None,
        "supports_reasoning": None,
        "supports_responses_api": False,
        "pricing": None,
        "deprecated": False,
        "aliases": [],
        "extra": {
            "source": SOURCE,
            "platform": "Google Cloud Vertex AI / Model Garden",
            "spec_status": "sdk_listed_only",
        },
    }


def enrich_thinking(row: dict) -> None:
    """Attach first-party Vertex Gemini thinking controls by model family."""
    model_id = row.get("model_id", "").lower()
    spec = next(
        (
            value
            for key, value in sorted(
                VERTEX_GEMINI_SPECS.items(), key=lambda item: len(item[0]), reverse=True
            )
            if model_id.startswith(key)
        ),
        None,
    )
    if not spec:
        return
    row["supports_reasoning"] = True
    row["supports_reasoning_effort"] = False
    row["reasoning_effort_values"] = None
    row["supports_thinking_level"] = bool(spec.get("thinking_level_values"))
    row["thinking_level_values"] = list(spec.get("thinking_level_values", [])) or None
    if spec.get("supports_thinking_budget"):
        row["supports_thinking_budget"] = True
        row["thinking_budget_values"] = dict(spec["thinking_budget_values"])
    if spec["parameter"] == "thinking_budget":
        row["thinking_control"] = {
            "kind": "budget",
            "parameter": "thinking_budget",
            **row["thinking_budget_values"],
        }
    else:
        row["thinking_control"] = {
            "kind": "level",
            "parameter": "thinking_level",
            "values": list(spec["thinking_level_values"]),
        }
    extra = row.setdefault("extra", {})
    extra["thinking_parameter"] = spec["parameter"]
    if "thinking_level_values" in spec:
        extra["thinking_level_values"] = list(spec["thinking_level_values"])
    extra["thinking_source"] = THINKING_SOURCE


def enrich_vertex_gemini_modalities(row: dict) -> None:
    """Add modality support explicitly documented by Vertex Gemini 4 guides."""
    override = VERTEX_GEMINI_MODALITY_OVERRIDES.get(row.get("model_id", "").lower())
    if not override:
        return
    current = row.get("input_modalities")
    current = current if isinstance(current, list) else []
    row["input_modalities"] = list(
        dict.fromkeys([*current, *override["input_modalities"]])
    )
    if "image" in row["input_modalities"]:
        row["supports_vision"] = True
    if "audio" in override["input_modalities"]:
        row["supports_audio_input"] = True
        row["supports_audio_output"] = bool(
            override.get("supports_audio_output", False)
        )
        row["audio"] = {
            "accepts_audio_input": True,
            "speech_generation": False,
            "speech_understanding": True,
            "supports_streaming": None,
            "supports_realtime": None,
            "source_url": override["source"],
            "status": "documented",
            "endpoints": {"speech_understanding": True},
            "extra": {},
        }
    if "video" in override["input_modalities"]:
        row["video"] = {
            "accepts_video_input": True,
            "generation": False,
            "understanding": True,
            "text_to_video": False,
            "image_to_video": False,
            "video_to_video": False,
            "supports_streaming": None,
            "supports_realtime": None,
            "source_url": override["source"],
            "status": "documented",
            "endpoints": {"understanding": True},
            "input_mime_types": list(_VERTEX_GEMINI_4_VIDEO_MIME_TYPES),
            "extra": {},
        }
    extra = row.setdefault("extra", {})
    extra["vertex_modality_source"] = override["source"]
    if row.get("model_id", "").startswith("gemini-4-"):
        # Vertex model cards document a 65,536-token foreground segment and
        # long decodes up to the unified 1,048,576-token limit.
        extra["long_decode_max_output_tokens"] = 1_048_576
        extra["long_decode_requires_opt_in"] = True


def apply_vertex_gemini_model_page_spec(row: dict) -> None:
    """Apply token and modality facts from a model's official Vertex page."""
    spec = VERTEX_GEMINI_MODEL_PAGE_SPECS.get(row.get("model_id", "").lower())
    if not spec:
        return

    inputs = list(spec["input_modalities"])
    outputs = list(spec["output_modalities"])
    audio_input = "audio" in inputs
    audio_output = "audio" in outputs
    video_input = "video" in inputs
    video_output = "video" in outputs
    row["display_name"] = spec["display_name"]
    row["context_window"] = spec["context_window"]
    row["max_output_tokens"] = spec["max_output_tokens"]
    row["input_modalities"] = inputs
    row["output_modalities"] = outputs
    row["supports_vision"] = "image" in inputs
    row["supports_audio_input"] = audio_input
    row["supports_audio_output"] = audio_output
    row.pop("supports_realtime", None)
    row["supports_google_api"] = True
    row["supports_fim"] = False
    for field in (
        "supports_chat_completion",
        "supports_function_calling",
        "supports_json_mode",
        "supports_reasoning",
        "supports_streaming",
    ):
        if field in spec:
            row[field] = spec[field]

    if audio_input or audio_output:
        endpoints = {}
        if audio_input:
            endpoints["speech_understanding"] = True
        if audio_output:
            endpoints["speech_generation"] = True
        if spec.get("supports_streaming"):
            endpoints["streaming"] = True
        row["audio"] = {
            "accepts_audio_input": audio_input,
            "speech_generation": audio_output,
            "speech_understanding": audio_input,
            "supports_streaming": spec.get("supports_streaming"),
            "supports_realtime": bool(spec.get("supports_realtime", False)),
            "source_url": spec["source"],
            "status": "documented",
            "endpoints": endpoints,
            "extra": {},
        }
    else:
        row.pop("audio", None)

    if video_input or video_output:
        endpoints = {}
        if video_input:
            endpoints["understanding"] = True
        if video_output:
            endpoints["generation"] = True
        if spec.get("supports_streaming"):
            endpoints["streaming"] = True
        row["video"] = {
            "accepts_video_input": video_input,
            "generation": video_output,
            "understanding": video_input,
            "text_to_video": False,
            "image_to_video": False,
            "video_to_video": False,
            "supports_streaming": spec.get("supports_streaming"),
            "supports_realtime": bool(spec.get("supports_realtime", False)),
            "source_url": spec["source"],
            "status": "documented",
            "endpoints": endpoints,
            "input_mime_types": (
                list(_VERTEX_GEMINI_4_VIDEO_MIME_TYPES) if video_input else []
            ),
            "extra": {},
        }
    else:
        row.pop("video", None)

    if spec.get("supports_reasoning") is False:
        row["supports_thinking_level"] = False
        row["thinking_level_values"] = None
        row["supports_thinking_budget"] = False
        row["thinking_budget_values"] = None
        row["thinking_control"] = None

    extra = row.setdefault("extra", {})
    extra["source"] = spec["source"]
    extra["vertex_model_page_source"] = spec["source"]


def enrich_modalities(row: dict) -> None:
    """Add conservative modality hints for SDK records lacking metadata.

    The Model Garden SDK lists deployable IDs but does not expose a modality
    schema for every entry. Existing explicit metadata wins; only obvious
    model-family markers are used for the remainder.
    """
    if row.get("extra", {}).get("spec_status") != "sdk_listed_only":
        return
    name = row["model_id"].lower()
    inputs = {"text"}
    outputs = {"text"}
    if any(k in name for k in ("vision", "image", "paligemma", "pix2struct", "clip")):
        inputs.add("image")
    if any(k in name for k in ("audio", "speech", "whisper", "transcribe")):
        inputs.add("audio")
    if "video" in name:
        inputs.add("video")
    if any(k in name for k in ("embedding", "embed")):
        outputs = {"embedding"}
    if any(k in name for k in ("tts", "text-to-speech", "speech-generation")):
        outputs.add("audio")
    if any(k in name for k in ("image-generation", "text-to-image", "diffusion")):
        outputs.add("image")
    row["input_modalities"] = sorted(inputs)
    row["output_modalities"] = sorted(outputs)
    if row.get("supports_vision") is None and "image" in inputs:
        row["supports_vision"] = True
    row["extra"]["modality_source"] = "conservative_model_id_heuristic"


def main() -> None:
    discovered = discover_models()
    if not discovered:
        raise RuntimeError(
            "Vertex AI SDK returned no models; refusing to overwrite catalog"
        )
    old = json.loads(OUT.read_text(encoding="utf-8"))["models"] if OUT.exists() else []
    old_by_id = {m["model_id"]: m for m in old}
    google_by_id = {
        m["model_id"]: m
        for m in json.loads(GOOGLE.read_text(encoding="utf-8"))["models"]
    }
    # Vertex's official Computer Use guide documents these Gemini model
    # families even when the SDK discovery list has not caught up yet.
    discovered_ids = {model_id for model_id, _ in discovered}
    for model_id in sorted(VERTEX_COMPUTER_USE_MODELS & google_by_id.keys()):
        if model_id not in discovered_ids:
            discovered.append(
                (model_id, google_by_id[model_id].get("display_name", model_id))
            )
            discovered_ids.add(model_id)
    rows = []
    for model_id, label in discovered:
        row = deepcopy(
            old_by_id.get(model_id)
            or google_by_id.get(model_id)
            or minimal(model_id, label)
        )
        row["provider"] = "vertex-ai"
        row.setdefault("extra", {})["source"] = SOURCE
        row["extra"]["platform"] = "Google Cloud Vertex AI / Model Garden"
        enrich_modalities(row)
        enrich_thinking(row)
        enrich_vertex_gemini_modalities(row)
        apply_vertex_gemini_model_page_spec(row)
        apply_vertex_interactions_api(row)
        computer_use = google_computer_use_capability(model_id, "vertex-ai")
        if computer_use is not None and model_id in VERTEX_COMPUTER_USE_MODELS:
            computer_use["source_url"] = COMPUTER_USE_SOURCE
            row["computer_use"] = computer_use
        elif (row.get("computer_use") or {}).get("provider") in {
            "google",
            "vertex-ai",
        }:
            row.pop("computer_use", None)
        rows.append(row)
    derived_pricing = discover_vertex_pricing()
    if derived_pricing:
        applied = sum(apply_vertex_pricing(row, derived_pricing) for row in rows)
        print(
            "vertex-ai: pricing derived from the official pricing page "
            f"for {applied} models"
        )
    OUT.write_text(
        json.dumps({"models": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"vertex-ai.json: {len(rows)} models discovered via Vertex AI SDK")


if __name__ == "__main__":
    main()
